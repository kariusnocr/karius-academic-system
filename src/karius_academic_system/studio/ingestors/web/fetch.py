"""HTTP/HTTPS Stdlib Fetcher with Redirect-SSRF Guard, DNS Pinning, Robots & ETag (`web/fetch.py`, L3)."""

from __future__ import annotations

import email
import email.policy
import http.client
import ipaddress
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

DEFAULT_USER_AGENT = "KAS-Universal-Ingestor/1.3 (+https://github.com/kariusnocr/karius-academic-system)"
DEFAULT_MAX_WEB_BYTES = 15 * 1024 * 1024
DEFAULT_MAX_REDIRECTS = 5
_REDIRECT_CODES = frozenset({301, 302, 303, 307, 308})
_VALID_TIERS = frozenset({"w0", "w1", "w2", "auto"})
_URL_RE = re.compile(r"^https?://[^\s]+$", re.IGNORECASE)
_META_CHARSET_RE = re.compile(rb'charset=["\']?([A-Za-z0-9._-]+)', re.IGNORECASE)
_TITLE_RE = re.compile(r"<title\b[^>]*>([\s\S]*?)</title>", re.IGNORECASE)
_NUMERIC_LABEL_RE = re.compile(r"^(?:0x[0-9a-f]+|[0-9]+)$", re.IGNORECASE)
_NAT64_WELL_KNOWN_NET = ipaddress.IPv6Network("64:ff9b::/96")
_NAT64_LOCAL_NET = ipaddress.IPv6Network("64:ff9b:1::/48")
WebTransport = Callable[[str, Dict[str, str], int], Tuple[int, str, Dict[str, str], bytes]]


def is_web_url(raw: str) -> bool:
    """Return True if `raw` is a syntactically valid HTTP/HTTPS URL."""
    s = str(raw or "").strip()
    if not _URL_RE.match(s):
        return False
    parsed = urllib.parse.urlparse(s)
    return parsed.scheme.lower() in {"http", "https"} and bool(parsed.netloc)


def _is_noncanonical_ip_literal(host: str) -> bool:
    """Reject decimal (`2130706433`), hex (`0x7f000001`), octal (`0177.0.0.1`), and short (`127.1`) IP literals."""
    labels = host.rstrip(".").split(".")
    if not labels or len(labels) > 4 or not all(_NUMERIC_LABEL_RE.match(lbl) for lbl in labels):
        return False
    if len(labels) < 4:
        return True
    return any(lbl.lower().startswith("0x") or (len(lbl) > 1 and lbl.startswith("0")) for lbl in labels)


def _is_unsafe_ip(ip_str: str) -> bool:
    ip: ipaddress.IPv4Address | ipaddress.IPv6Address = ipaddress.ip_address(ip_str)
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        elif ip in _NAT64_WELL_KNOWN_NET:
            embedded_v4 = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
            if _is_unsafe_ip(str(embedded_v4)):
                return True
        elif ip in _NAT64_LOCAL_NET:
            return True
    return (
        (not ip.is_global)
        or ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    )


def _resolve_and_pin_host(
    hostname: str, *, allow_private_hosts: bool = False, allow_unresolved: bool = False
) -> Tuple[bool, str]:
    """Return `(is_private_or_unsafe, pinned_ip)` failing CLOSED on DNS errors when `allow_private_hosts=False`."""
    host = (hostname or "").strip().lower().strip("[]").rstrip(".")
    if not host or host in {"localhost", "localhost.localdomain"} or host.endswith(".local"):
        return True, ""
    if _is_noncanonical_ip_literal(host):
        return True, ""
    try:
        return _is_unsafe_ip(host), host
    except ValueError:
        pass
    pinned = ""
    try:
        for info in socket.getaddrinfo(host, None):
            addr = str(info[4][0]).split("%", 1)[0]
            if _is_unsafe_ip(addr):
                return True, ""
            pinned = pinned or addr
    except OSError:
        return (False, "") if (allow_private_hosts or allow_unresolved) else (True, "")
    if not pinned and not (allow_private_hosts or allow_unresolved):
        return True, ""
    return False, pinned


def _is_private_or_loopback_host(hostname: str) -> bool:
    return _resolve_and_pin_host(hostname)[0]


def _domain_matches(host: str, patterns: Sequence[str]) -> bool:
    h = (host or "").strip().lower().rstrip(".")
    return any((pat := str(p or "").strip().lower().lstrip(".").rstrip(".")) and (h == pat or h.endswith("." + pat)) for p in patterns)


def _validate_target_url(
    url: str,
    *,
    allow_private_hosts: bool = False,
    allowed_domains: Optional[Sequence[str]] = None,
    denied_domains: Optional[Sequence[str]] = None,
    allow_unresolved: bool = False,
) -> str:
    clean = str(url or "").strip()
    if not is_web_url(clean):
        raise ValueError(f"URL không hợp lệ (chỉ hỗ trợ http/https): `{clean}`")
    host = (urllib.parse.urlparse(clean).hostname or "").strip().lower()
    if denied_domains and _domain_matches(host, denied_domains):
        raise PermissionError(f"Tên miền `{host}` nằm trong danh sách chặn (`denied_domains`).")
    if allowed_domains and not _domain_matches(host, allowed_domains):
        raise PermissionError(f"Tên miền `{host}` không nằm trong danh sách cho phép (`allowed_domains`).")
    unsafe, pinned_ip = _resolve_and_pin_host(
        host, allow_private_hosts=allow_private_hosts, allow_unresolved=allow_unresolved
    )
    if not allow_private_hosts and unsafe:
        raise PermissionError(f"Từ chối truy cập máy chủ cục bộ/nội bộ `{host}` mặc định để chống SSRF.")
    return pinned_ip


def validate_public_url(
    url: str,
    *,
    allow_private_hosts: bool = False,
    allowed_domains: Optional[Sequence[str]] = None,
    denied_domains: Optional[Sequence[str]] = None,
    allow_unresolved: bool = False,
) -> str:
    """Validate HTTP/HTTPS URL against SSRF private/loopback/link-local/CGNAT hosts and domain policies."""
    return _validate_target_url(
        url,
        allow_private_hosts=allow_private_hosts,
        allowed_domains=allowed_domains,
        denied_domains=denied_domains,
        allow_unresolved=allow_unresolved,
    )


def _resolve_pinned_target(host: str, pin_map: Dict[str, str], allow_private_hosts: bool) -> str:
    host_key = (host or "").strip().lower().strip("[]").rstrip(".")
    target_ip = pin_map.get(host_key)
    if target_ip:
        return target_ip
    unsafe, resolved_ip = _resolve_and_pin_host(host_key, allow_private_hosts=allow_private_hosts)
    if not allow_private_hosts and unsafe:
        raise PermissionError(f"Từ chối kết nối tới `{host}` (chống DNS rebinding / SSRF).")
    return resolved_ip or host


def _make_pinned_http_handler(pin_map: Dict[str, str], allow_private_hosts: bool) -> urllib.request.HTTPHandler:
    class _PinnedHTTPConnection(http.client.HTTPConnection):
        def connect(self) -> None:
            conn_any: Any = self
            target_ip = _resolve_pinned_target(self.host, pin_map, allow_private_hosts)
            self.sock = socket.create_connection((target_ip, self.port), self.timeout, conn_any.source_address)
            if conn_any._tunnel_host:
                conn_any._tunnel()

    class _PinnedHTTPHandler(urllib.request.HTTPHandler):
        def http_open(self, req: urllib.request.Request) -> Any:
            return self.do_open(_PinnedHTTPConnection, req)

    return _PinnedHTTPHandler()


def _make_pinned_https_handler(pin_map: Dict[str, str], allow_private_hosts: bool) -> urllib.request.HTTPSHandler:
    class _PinnedHTTPSConnection(http.client.HTTPSConnection):
        def connect(self) -> None:
            conn_any: Any = self
            target_ip = _resolve_pinned_target(self.host, pin_map, allow_private_hosts)
            self.sock = socket.create_connection((target_ip, self.port), self.timeout, conn_any.source_address)
            tunnel_host = conn_any._tunnel_host
            server_hostname = tunnel_host if tunnel_host else self.host
            if tunnel_host:
                conn_any._tunnel()
            self.sock = conn_any._context.wrap_socket(self.sock, server_hostname=server_hostname)

    class _PinnedHTTPSHandler(urllib.request.HTTPSHandler):
        def https_open(self, req: urllib.request.Request) -> Any:
            return self.do_open(_PinnedHTTPSConnection, req)

    return _PinnedHTTPSHandler()


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Redirect handler enforcing SSRF, domain policy, DNS pinning, header stripping, and max hops on 3xx."""

    def __init__(
        self,
        *,
        allow_private_hosts: bool = False,
        max_redirects: int = DEFAULT_MAX_REDIRECTS,
        allowed_domains: Optional[Sequence[str]] = None,
        denied_domains: Optional[Sequence[str]] = None,
        pin_map: Optional[Dict[str, str]] = None,
    ) -> None:
        super().__init__()
        self.allow_private_hosts, self.max_redirects = allow_private_hosts, max(0, int(max_redirects))
        self.allowed_domains, self.denied_domains = tuple(allowed_domains or ()), tuple(denied_domains or ())
        self.pin_map: Dict[str, str] = pin_map if pin_map is not None else {}
        self.redirect_chain: List[str] = []
        self.last_pinned_ip: str = ""

    def redirect_request(self, req: Any, fp: Any, code: int, msg: Any, headers: Any, newurl: str) -> Any:
        if code not in _REDIRECT_CODES:
            raise urllib.error.HTTPError(req.full_url, code, str(msg), headers, fp)
        if len(self.redirect_chain) >= self.max_redirects:
            raise PermissionError(f"Vượt quá giới hạn chuyển hướng tối đa ({self.max_redirects} bước) tại `{req.full_url}`.")
        target = urllib.parse.urljoin(req.full_url, str(newurl or "").strip())
        self.last_pinned_ip = _validate_target_url(target, allow_private_hosts=self.allow_private_hosts, allowed_domains=self.allowed_domains, denied_domains=self.denied_domains)
        if self.last_pinned_ip:
            host_key = (urllib.parse.urlparse(target).hostname or "").strip().lower().strip("[]").rstrip(".")
            if host_key:
                self.pin_map[host_key] = self.last_pinned_ip
        self.redirect_chain.append(target)
        new_req = super().redirect_request(req, fp, code, msg, headers, target)
        if new_req is not None and urllib.parse.urlparse(req.full_url)[:2] != urllib.parse.urlparse(target)[:2]:
            for hdr in ("Authorization", "Cookie", "Proxy-Authorization"):
                new_req.remove_header(hdr)
        return new_req


@dataclass
class WebFetchResult:
    """Raw HTTP fetch payload and transport metadata."""

    requested_url: str
    final_url: str
    status_code: int
    content_type: str
    charset: str
    raw_bytes: bytes
    text: str
    headers: Dict[str, str] = field(default_factory=dict)
    not_modified: bool = False
    redirect_chain: List[str] = field(default_factory=list)
    pinned_ip: str = ""
    tier_used: str = "w1"
    spa_detected: bool = False
    w2_available: bool = False
    snapshot_info: Optional[Dict[str, Any]] = None
    accessibility_tree: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "requested_url": self.requested_url, "final_url": self.final_url, "status_code": self.status_code,
            "content_type": self.content_type, "charset": self.charset, "size_bytes": len(self.raw_bytes),
            "not_modified": self.not_modified, "redirect_chain": list(self.redirect_chain), "headers": dict(self.headers),
            "tier_used": self.tier_used, "spa_detected": self.spa_detected, "w2_available": self.w2_available,
            "snapshot_info": self.snapshot_info,
        }


def _decode_web_bytes(raw: bytes, content_type: str = "") -> Tuple[str, str]:
    charset = ""
    if m := re.search(r"charset=([A-Za-z0-9._-]+)", content_type or "", re.IGNORECASE):
        charset = m.group(1).strip().strip("\"'")
    if not charset and (m_meta := _META_CHARSET_RE.search(raw[:4096])):
        charset = m_meta.group(1).decode("ascii", errors="ignore").strip()
    for enc in (charset, "utf-8", "utf-8-sig", "cp1258", "latin-1"):
        if enc:
            try:
                return raw.decode(enc), enc
            except (LookupError, UnicodeDecodeError):
                continue
    return raw.decode("utf-8", errors="replace"), "utf-8"


def _decompress_bounded(raw: bytes, wbits: int, max_bytes: int) -> Optional[bytes]:
    decomp = zlib.decompressobj(wbits)
    try:
        out = decomp.decompress(raw, max_bytes + 1)
        if len(out) > max_bytes or decomp.unconsumed_tail:
            return out[:max_bytes]
        rem = max_bytes - len(out)
        if rem > 0:
            out += decomp.flush(rem)
        return out[:max_bytes]
    except zlib.error:
        return None


def _maybe_decompress(raw: bytes, content_encoding: str, *, max_bytes: int = DEFAULT_MAX_WEB_BYTES) -> bytes:
    limit = max(1, int(max_bytes))
    enc = (content_encoding or "").lower().strip()
    if "gzip" in enc or raw[:2] == b"\x1f\x8b":
        res = _decompress_bounded(raw, 16 + zlib.MAX_WBITS, limit)
        return res if res is not None else raw[:limit]
    if "deflate" in enc:
        for wbits in (zlib.MAX_WBITS, -zlib.MAX_WBITS):
            res = _decompress_bounded(raw, wbits, limit)
            if res is not None:
                return res
    return raw[:limit]


def _fetch_via_transport(
    clean_url: str, req_headers: Dict[str, str], timeout_sec: int, transport: WebTransport, *,
    allow_private_hosts: bool, max_redirects: int, allowed_domains: Optional[Sequence[str]], denied_domains: Optional[Sequence[str]],
) -> Tuple[int, str, Dict[str, str], bytes, List[str], str]:
    cur_url, pinned_ip = clean_url, ""
    chain: List[str] = []
    for _ in range(max(0, int(max_redirects)) + 1):
        status_code, final_url, resp_headers, raw = transport(cur_url, dict(req_headers), timeout_sec)
        low_headers = {k.lower(): v for k, v in resp_headers.items()}
        if status_code in _REDIRECT_CODES and low_headers.get("location"):
            if len(chain) >= max_redirects:
                raise PermissionError(f"Vượt quá giới hạn chuyển hướng tối đa ({max_redirects} bước) tại `{cur_url}`.")
            next_url = urllib.parse.urljoin(cur_url, low_headers["location"].strip())
            pinned_ip = _validate_target_url(next_url, allow_private_hosts=allow_private_hosts, allowed_domains=allowed_domains, denied_domains=denied_domains, allow_unresolved=True)
            chain.append(next_url)
            cur_url = next_url
            continue
        if final_url and final_url != cur_url:
            pinned_ip = _validate_target_url(final_url, allow_private_hosts=allow_private_hosts, allowed_domains=allowed_domains, denied_domains=denied_domains, allow_unresolved=True)
        return status_code, final_url or cur_url, low_headers, raw, chain, pinned_ip
    raise PermissionError(f"Vượt quá giới hạn chuyển hướng tối đa ({max_redirects} bước) tại `{clean_url}`.")


def check_robots_allowed(
    url: str, *, user_agent: str = DEFAULT_USER_AGENT, timeout_sec: int = 10, allow_private_hosts: bool = False,
    allowed_domains: Optional[Sequence[str]] = None, denied_domains: Optional[Sequence[str]] = None, transport: Optional[WebTransport] = None,
) -> bool:
    """Check `robots.txt` permission via stdlib `urllib.robotparser` (defaults to True when absent)."""
    clean = str(url or "").strip()
    _validate_target_url(clean, allow_private_hosts=allow_private_hosts, allowed_domains=allowed_domains, denied_domains=denied_domains, allow_unresolved=(transport is not None))
    parsed = urllib.parse.urlparse(clean)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    try:
        res = fetch_web_url(robots_url, timeout_sec=timeout_sec, max_bytes=512 * 1024, user_agent=user_agent, allow_private_hosts=allow_private_hosts, allowed_domains=allowed_domains, denied_domains=denied_domains, respect_robots=False, transport=transport)
    except Exception:
        return True
    if res.status_code != 200 or not res.text.strip():
        return True
    rp = urllib.robotparser.RobotFileParser()
    rp.set_url(robots_url)
    rp.parse(res.text.splitlines())
    return bool(rp.can_fetch(user_agent, clean))


def _extract_quick_title(html: str) -> str:
    m = _TITLE_RE.search(html or "")
    return " ".join(m.group(1).split()).strip() if m else ""


def _build_w2_fetch_result(clean_url: str, w2_res: Dict[str, Any], *, pinned_ip: str, spa_detected: bool) -> WebFetchResult:
    html_text = str(w2_res.get("html") or "")
    raw_bytes = html_text.encode("utf-8")
    ct = str(w2_res.get("content_type") or "text/html; charset=utf-8")
    return WebFetchResult(
        clean_url,
        str(w2_res.get("final_url") or clean_url),
        int(w2_res.get("status_code") or 200),
        ct,
        "utf-8",
        raw_bytes,
        html_text,
        {"content-type": ct},
        False,
        [],
        pinned_ip,
        tier_used="w2",
        spa_detected=spa_detected,
        w2_available=True,
        snapshot_info=w2_res.get("snapshot"),
        accessibility_tree=list(w2_res.get("accessibility_tree") or []),
    )


def _try_fetch_w2(
    clean_url: str,
    *,
    timeout_sec: int,
    allow_private_hosts: bool,
    allowed_domains: Optional[Sequence[str]],
    denied_domains: Optional[Sequence[str]],
    respect_robots: bool,
    snapshot_dir: Optional[Path],
    capture_mhtml: bool,
    guided_actions: Optional[List[Dict[str, Any]]],
    browser_runner: Any,
    allow_network: bool,
) -> Dict[str, Any]:
    from karius_academic_system.studio.ingestors.web.browser import fetch_url_w2

    return fetch_url_w2(
        clean_url,
        allow_network=allow_network,
        snapshot_dir=snapshot_dir,
        capture_mhtml=capture_mhtml,
        guided_actions=guided_actions,
        browser_runner=browser_runner,
        timeout_sec=float(timeout_sec),
        allow_private_hosts=allow_private_hosts,
        allowed_domains=allowed_domains,
        denied_domains=denied_domains,
        respect_robots=respect_robots,
    )


def _maybe_escalate_and_snapshot(
    w1_result: WebFetchResult,
    *,
    eff_tier: str,
    pinned_ip: str,
    timeout_sec: int,
    allow_private_hosts: bool,
    allowed_domains: Optional[Sequence[str]],
    denied_domains: Optional[Sequence[str]],
    respect_robots: bool,
    snapshot_dir: Optional[Path],
    capture_mhtml: bool,
    guided_actions: Optional[List[Dict[str, Any]]],
    browser_runner: Any,
    transport: Optional[WebTransport],
) -> WebFetchResult:
    from karius_academic_system.studio.ingestors.web.browser import (
        is_playwright_available,
        is_spa_empty_shell,
        save_archival_snapshot,
    )

    is_html = "html" in (w1_result.content_type or "").lower()
    pw_avail = is_playwright_available()
    spa = is_spa_empty_shell(w1_result.text) if is_html else False
    w1_result.spa_detected = spa
    w1_result.w2_available = pw_avail or (browser_runner is not None)

    can_run_w2 = browser_runner is not None or (pw_avail and transport is None)
    if eff_tier == "auto" and spa and can_run_w2:
        w2_res = _try_fetch_w2(
            w1_result.final_url,
            timeout_sec=timeout_sec,
            allow_private_hosts=allow_private_hosts,
            allowed_domains=allowed_domains,
            denied_domains=denied_domains,
            respect_robots=respect_robots,
            snapshot_dir=snapshot_dir,
            capture_mhtml=capture_mhtml,
            guided_actions=guided_actions,
            browser_runner=browser_runner,
            allow_network=(transport is None),
        )
        if w2_res.get("ok"):
            return _build_w2_fetch_result(w1_result.requested_url, w2_res, pinned_ip=pinned_ip, spa_detected=True)

    if snapshot_dir is not None and not w1_result.not_modified:
        w1_result.snapshot_info = save_archival_snapshot(
            snapshot_dir,
            url=w1_result.final_url,
            content=w1_result.text,
            title=_extract_quick_title(w1_result.text),
            tier=w1_result.tier_used,
            content_type=w1_result.content_type,
            is_mhtml=False,
        )
    return w1_result


def _fetch_via_urllib(
    clean_url: str,
    req_headers: Dict[str, str],
    *,
    timeout_sec: int,
    max_bytes: int,
    pinned_ip: str,
    allow_private_hosts: bool,
    max_redirects: int,
    allowed_domains: Optional[Sequence[str]],
    denied_domains: Optional[Sequence[str]],
) -> Tuple[int, str, Dict[str, str], bytes, List[str], str]:
    pin_map: Dict[str, str] = {}
    init_host = (urllib.parse.urlparse(clean_url).hostname or "").strip().lower().strip("[]").rstrip(".")
    if init_host and pinned_ip:
        pin_map[init_host] = pinned_ip
    handler = _SafeRedirectHandler(
        allow_private_hosts=allow_private_hosts,
        max_redirects=max_redirects,
        allowed_domains=allowed_domains,
        denied_domains=denied_domains,
        pin_map=pin_map,
    )
    opener = urllib.request.build_opener(
        handler,
        _make_pinned_http_handler(pin_map, allow_private_hosts),
        _make_pinned_https_handler(pin_map, allow_private_hosts),
    )
    req = urllib.request.Request(clean_url, headers=req_headers, method="GET")
    try:
        with opener.open(req, timeout=timeout_sec) as resp:
            status_code, final_url = int(getattr(resp, "status", 200) or 200), str(resp.geturl() or clean_url)
            low_headers = {k.lower(): v for k, v in resp.headers.items()}
            raw = resp.read(max(1024, int(max_bytes)) + 1)[: max(1024, int(max_bytes))]
    except urllib.error.HTTPError as exc:
        if exc.code == 304:
            lh = {k.lower(): v for k, v in (exc.headers.items() if exc.headers else [])}
            return 304, clean_url, lh, b"", list(handler.redirect_chain), handler.last_pinned_ip or pinned_ip
        raise
    return status_code, final_url, low_headers, raw, list(handler.redirect_chain), handler.last_pinned_ip or pinned_ip


def fetch_web_url(
    url: str, *, timeout_sec: int = 25, max_bytes: int = DEFAULT_MAX_WEB_BYTES, user_agent: str = DEFAULT_USER_AGENT,
    headers: Optional[Dict[str, str]] = None, allow_private_hosts: bool = False, max_redirects: int = DEFAULT_MAX_REDIRECTS,
    allowed_domains: Optional[Sequence[str]] = None, denied_domains: Optional[Sequence[str]] = None,
    etag: str = "", if_modified_since: str = "", respect_robots: bool = False, transport: Optional[WebTransport] = None,
    tier: str = "auto", snapshot_dir: Optional[Path] = None, capture_mhtml: bool = True,
    guided_actions: Optional[List[Dict[str, Any]]] = None, browser_runner: Any = None,
) -> WebFetchResult:
    """Fetch an HTTP/HTTPS URL with Redirect-SSRF guard, DNS pinning, robots, ETag & optional W2 SPA escalation."""
    clean_url = str(url or "").strip()
    eff_tier = str(tier or "auto").strip().lower()
    if eff_tier not in _VALID_TIERS:
        raise ValueError(f"Tier không hợp lệ (`{tier}`). Chỉ hỗ trợ: {sorted(_VALID_TIERS)}.")
    pinned_ip = _validate_target_url(
        clean_url, allow_private_hosts=allow_private_hosts, allowed_domains=allowed_domains,
        denied_domains=denied_domains, allow_unresolved=(transport is not None or browser_runner is not None),
    )
    if eff_tier == "w2":
        w2_res = _try_fetch_w2(
            clean_url, timeout_sec=timeout_sec, allow_private_hosts=allow_private_hosts, allowed_domains=allowed_domains,
            denied_domains=denied_domains, respect_robots=respect_robots, snapshot_dir=snapshot_dir,
            capture_mhtml=capture_mhtml, guided_actions=guided_actions, browser_runner=browser_runner, allow_network=(transport is None),
        )
        if w2_res.get("ok"):
            return _build_w2_fetch_result(clean_url, w2_res, pinned_ip=pinned_ip, spa_detected=False)
    if respect_robots and not check_robots_allowed(clean_url, user_agent=user_agent, timeout_sec=min(10, timeout_sec), allow_private_hosts=allow_private_hosts, allowed_domains=allowed_domains, denied_domains=denied_domains, transport=transport):
        raise PermissionError(f"Truy cập `{clean_url}` bị từ chối bởi chính sách `robots.txt`.")
    req_headers: Dict[str, str] = {"User-Agent": user_agent, "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8", "Accept-Encoding": "gzip, deflate", "Accept-Language": "vi,en-US;q=0.9,en;q=0.8", **(headers or {})}
    if etag:
        req_headers["If-None-Match"] = str(etag).strip()
    if if_modified_since:
        req_headers["If-Modified-Since"] = str(if_modified_since).strip()
    if transport is not None:
        status_code, final_url, low_headers, raw, redirect_chain, hop_ip = _fetch_via_transport(clean_url, req_headers, timeout_sec, transport, allow_private_hosts=allow_private_hosts, max_redirects=max_redirects, allowed_domains=allowed_domains, denied_domains=denied_domains)
        pinned_ip = hop_ip or pinned_ip
    else:
        status_code, final_url, low_headers, raw, redirect_chain, pinned_ip = _fetch_via_urllib(
            clean_url, req_headers, timeout_sec=timeout_sec, max_bytes=max_bytes, pinned_ip=pinned_ip,
            allow_private_hosts=allow_private_hosts, max_redirects=max_redirects, allowed_domains=allowed_domains, denied_domains=denied_domains,
        )
    if status_code == 304:
        return WebFetchResult(clean_url, final_url, 304, low_headers.get("content-type", ""), "utf-8", b"", "", low_headers, True, redirect_chain, pinned_ip)
    raw = _maybe_decompress(raw, low_headers.get("content-encoding", ""), max_bytes=max_bytes)
    ct = low_headers.get("content-type", "text/html; charset=utf-8")
    text, charset = _decode_web_bytes(raw, ct)
    res = WebFetchResult(clean_url, final_url, status_code, ct, charset, raw, text, low_headers, False, redirect_chain, pinned_ip, tier_used="w0" if eff_tier == "w0" else "w1")
    if eff_tier in {"auto", "w2"} or snapshot_dir is not None:
        return _maybe_escalate_and_snapshot(
            res, eff_tier=eff_tier, pinned_ip=pinned_ip, timeout_sec=timeout_sec, allow_private_hosts=allow_private_hosts,
            allowed_domains=allowed_domains, denied_domains=denied_domains, respect_robots=respect_robots,
            snapshot_dir=snapshot_dir, capture_mhtml=capture_mhtml, guided_actions=guided_actions,
            browser_runner=browser_runner, transport=transport,
        )
    return res


def _extract_html_from_mhtml(raw_mhtml: str) -> Tuple[str, str]:
    """Extract primary HTML body and snapshot base URL from MHTML/MHT multipart content."""
    msg = email.message_from_bytes(raw_mhtml.encode("utf-8", errors="replace"), policy=email.policy.default)
    base_url = str(msg.get("Snapshot-Content-Location") or msg.get("Content-Location") or "").strip()
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() in {"text/html", "application/xhtml+xml"}:
                payload = part.get_payload(decode=True)
                if isinstance(payload, (bytes, bytearray)):
                    return payload.decode(part.get_content_charset() or "utf-8", errors="replace"), str(part.get("Content-Location") or base_url)
                return str(part.get_content() or ""), str(part.get("Content-Location") or base_url)
    return raw_mhtml, base_url
