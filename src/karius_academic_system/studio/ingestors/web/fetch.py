"""HTTP/HTTPS Stdlib Fetcher with Redirect-SSRF Guard, DNS Pinning, Robots & ETag (`web/fetch.py`, L3)."""

from __future__ import annotations

import email
import email.policy
import gzip
import ipaddress
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
import zlib
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

DEFAULT_USER_AGENT = "KAS-Universal-Ingestor/1.3 (+https://github.com/kariusnocr/karius-academic-system)"
DEFAULT_MAX_WEB_BYTES = 15 * 1024 * 1024
DEFAULT_MAX_REDIRECTS = 5
_REDIRECT_CODES = frozenset({301, 302, 303, 307, 308})
_URL_RE = re.compile(r"^https?://[^\s]+$", re.IGNORECASE)
_META_CHARSET_RE = re.compile(rb'charset=["\']?([A-Za-z0-9._-]+)', re.IGNORECASE)
WebTransport = Callable[[str, Dict[str, str], int], Tuple[int, str, Dict[str, str], bytes]]


def is_web_url(raw: str) -> bool:
    """Return True if `raw` is a syntactically valid HTTP/HTTPS URL."""
    s = str(raw or "").strip()
    if not _URL_RE.match(s):
        return False
    parsed = urllib.parse.urlparse(s)
    return parsed.scheme.lower() in {"http", "https"} and bool(parsed.netloc)


def _is_unsafe_ip(ip_str: str) -> bool:
    ip = ipaddress.ip_address(ip_str)
    return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified


def _resolve_and_pin_host(hostname: str) -> Tuple[bool, str]:
    """Return `(is_private_or_unsafe, pinned_ip)` verifying all resolved addresses against SSRF."""
    host = (hostname or "").strip().lower().strip("[]")
    if not host or host in {"localhost", "localhost.localdomain"} or host.endswith(".local"):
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
        return False, ""
    return False, pinned


def _is_private_or_loopback_host(hostname: str) -> bool:
    return _resolve_and_pin_host(hostname)[0]


def _domain_matches(host: str, patterns: Sequence[str]) -> bool:
    h = (host or "").strip().lower().rstrip(".")
    return any((pat := str(p or "").strip().lower().lstrip(".").rstrip(".")) and (h == pat or h.endswith("." + pat)) for p in patterns)


def _validate_target_url(
    url: str, *, allow_private_hosts: bool = False, allowed_domains: Optional[Sequence[str]] = None, denied_domains: Optional[Sequence[str]] = None
) -> str:
    clean = str(url or "").strip()
    if not is_web_url(clean):
        raise ValueError(f"URL không hợp lệ (chỉ hỗ trợ http/https): `{clean}`")
    host = (urllib.parse.urlparse(clean).hostname or "").strip().lower()
    if denied_domains and _domain_matches(host, denied_domains):
        raise PermissionError(f"Tên miền `{host}` nằm trong danh sách chặn (`denied_domains`).")
    if allowed_domains and not _domain_matches(host, allowed_domains):
        raise PermissionError(f"Tên miền `{host}` không nằm trong danh sách cho phép (`allowed_domains`).")
    unsafe, pinned_ip = _resolve_and_pin_host(host)
    if not allow_private_hosts and unsafe:
        raise PermissionError(f"Từ chối truy cập máy chủ cục bộ/nội bộ `{host}` mặc định để chống SSRF.")
    return pinned_ip


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Redirect handler enforcing SSRF, domain policy, header stripping, and max hops on 301/302/303/307/308."""

    def __init__(
        self, *, allow_private_hosts: bool = False, max_redirects: int = DEFAULT_MAX_REDIRECTS,
        allowed_domains: Optional[Sequence[str]] = None, denied_domains: Optional[Sequence[str]] = None,
    ) -> None:
        super().__init__()
        self.allow_private_hosts, self.max_redirects = allow_private_hosts, max(0, int(max_redirects))
        self.allowed_domains, self.denied_domains = tuple(allowed_domains or ()), tuple(denied_domains or ())
        self.redirect_chain: List[str] = []
        self.last_pinned_ip: str = ""

    def redirect_request(self, req: Any, fp: Any, code: int, msg: Any, headers: Any, newurl: str) -> Any:
        if code not in _REDIRECT_CODES:
            raise urllib.error.HTTPError(req.full_url, code, str(msg), headers, fp)
        if len(self.redirect_chain) >= self.max_redirects:
            raise PermissionError(f"Vượt quá giới hạn chuyển hướng tối đa ({self.max_redirects} bước) tại `{req.full_url}`.")
        target = urllib.parse.urljoin(req.full_url, str(newurl or "").strip())
        self.last_pinned_ip = _validate_target_url(target, allow_private_hosts=self.allow_private_hosts, allowed_domains=self.allowed_domains, denied_domains=self.denied_domains)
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

    def to_dict(self) -> Dict[str, Any]:
        return {
            "requested_url": self.requested_url, "final_url": self.final_url, "status_code": self.status_code,
            "content_type": self.content_type, "charset": self.charset, "size_bytes": len(self.raw_bytes),
            "not_modified": self.not_modified, "redirect_chain": list(self.redirect_chain), "headers": dict(self.headers),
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


def _maybe_decompress(raw: bytes, content_encoding: str) -> bytes:
    enc = (content_encoding or "").lower().strip()
    if "gzip" in enc or raw[:2] == b"\x1f\x8b":
        try:
            return gzip.decompress(raw)
        except OSError:
            return raw
    if "deflate" in enc:
        for wbits in (zlib.MAX_WBITS, -zlib.MAX_WBITS):
            try:
                return zlib.decompress(raw, wbits)
            except zlib.error:
                continue
    return raw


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
            pinned_ip = _validate_target_url(next_url, allow_private_hosts=allow_private_hosts, allowed_domains=allowed_domains, denied_domains=denied_domains)
            chain.append(next_url)
            cur_url = next_url
            continue
        if final_url and final_url != cur_url:
            pinned_ip = _validate_target_url(final_url, allow_private_hosts=allow_private_hosts, allowed_domains=allowed_domains, denied_domains=denied_domains)
        return status_code, final_url or cur_url, low_headers, raw, chain, pinned_ip
    raise PermissionError(f"Vượt quá giới hạn chuyển hướng tối đa ({max_redirects} bước) tại `{clean_url}`.")


def check_robots_allowed(
    url: str, *, user_agent: str = DEFAULT_USER_AGENT, timeout_sec: int = 10, allow_private_hosts: bool = False,
    allowed_domains: Optional[Sequence[str]] = None, denied_domains: Optional[Sequence[str]] = None, transport: Optional[WebTransport] = None,
) -> bool:
    """Check `robots.txt` permission via stdlib `urllib.robotparser` (defaults to True when absent)."""
    clean = str(url or "").strip()
    _validate_target_url(clean, allow_private_hosts=allow_private_hosts, allowed_domains=allowed_domains, denied_domains=denied_domains)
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


def fetch_web_url(
    url: str, *, timeout_sec: int = 25, max_bytes: int = DEFAULT_MAX_WEB_BYTES, user_agent: str = DEFAULT_USER_AGENT,
    headers: Optional[Dict[str, str]] = None, allow_private_hosts: bool = False, max_redirects: int = DEFAULT_MAX_REDIRECTS,
    allowed_domains: Optional[Sequence[str]] = None, denied_domains: Optional[Sequence[str]] = None,
    etag: str = "", if_modified_since: str = "", respect_robots: bool = False, transport: Optional[WebTransport] = None,
) -> WebFetchResult:
    """Fetch an HTTP/HTTPS URL in pure stdlib with Redirect-SSRF guard, DNS pinning, robots & ETag."""
    clean_url = str(url or "").strip()
    pinned_ip = _validate_target_url(clean_url, allow_private_hosts=allow_private_hosts, allowed_domains=allowed_domains, denied_domains=denied_domains)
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
        handler = _SafeRedirectHandler(allow_private_hosts=allow_private_hosts, max_redirects=max_redirects, allowed_domains=allowed_domains, denied_domains=denied_domains)
        req = urllib.request.Request(clean_url, headers=req_headers, method="GET")
        try:
            with urllib.request.build_opener(handler).open(req, timeout=timeout_sec) as resp:
                status_code, final_url = int(getattr(resp, "status", 200) or 200), str(resp.geturl() or clean_url)
                low_headers = {k.lower(): v for k, v in resp.headers.items()}
                raw = resp.read(max(1024, int(max_bytes)) + 1)[: max(1024, int(max_bytes))]
        except urllib.error.HTTPError as exc:
            if exc.code == 304:
                lh = {k.lower(): v for k, v in (exc.headers.items() if exc.headers else [])}
                return WebFetchResult(clean_url, clean_url, 304, lh.get("content-type", ""), "utf-8", b"", "", lh, True, list(handler.redirect_chain), handler.last_pinned_ip or pinned_ip)
            raise
        redirect_chain, pinned_ip = list(handler.redirect_chain), handler.last_pinned_ip or pinned_ip
    if status_code == 304:
        return WebFetchResult(clean_url, final_url, 304, low_headers.get("content-type", ""), "utf-8", b"", "", low_headers, True, redirect_chain, pinned_ip)
    raw = _maybe_decompress(raw, low_headers.get("content-encoding", ""))
    ct = low_headers.get("content-type", "text/html; charset=utf-8")
    text, charset = _decode_web_bytes(raw, ct)
    return WebFetchResult(clean_url, final_url, status_code, ct, charset, raw, text, low_headers, False, redirect_chain, pinned_ip)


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
