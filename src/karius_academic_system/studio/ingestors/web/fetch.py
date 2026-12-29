"""HTTP/HTTPS Stdlib Fetcher with SSRF Protection, Charset Detection & MHTML Unpacking (`web/fetch.py`, L3)."""

from __future__ import annotations

import email
import email.policy
import gzip
import ipaddress
import re
import socket
import urllib.parse
import urllib.request
import zlib
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional, Tuple

DEFAULT_USER_AGENT = "KAS-Universal-Ingestor/1.3 (+https://github.com/kariusnocr/karius-academic-system)"
DEFAULT_MAX_WEB_BYTES = 15 * 1024 * 1024  # 15 MiB

_URL_RE = re.compile(r"^https?://[^\s]+$", re.IGNORECASE)
_META_CHARSET_RE = re.compile(rb'charset=["\']?([A-Za-z0-9._-]+)', re.IGNORECASE)


def is_web_url(raw: str) -> bool:
    """Return True if `raw` is a syntactically valid HTTP/HTTPS URL."""
    s = str(raw or "").strip()
    if not _URL_RE.match(s):
        return False
    parsed = urllib.parse.urlparse(s)
    return parsed.scheme.lower() in {"http", "https"} and bool(parsed.netloc)


def _is_private_or_loopback_host(hostname: str) -> bool:
    host = (hostname or "").strip().lower().strip("[]")
    if not host or host in {"localhost", "localhost.localdomain"} or host.endswith(".local"):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast
    except ValueError:
        pass
    try:
        for info in socket.getaddrinfo(host, None):
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                return True
    except OSError:
        return False
    return False


@dataclass
class WebFetchResult:
    """Raw HTTP fetch payload."""

    requested_url: str
    final_url: str
    status_code: int
    content_type: str
    charset: str
    raw_bytes: bytes
    text: str
    headers: Dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "requested_url": self.requested_url,
            "final_url": self.final_url,
            "status_code": self.status_code,
            "content_type": self.content_type,
            "charset": self.charset,
            "size_bytes": len(self.raw_bytes),
            "headers": dict(self.headers),
        }


def _decode_web_bytes(raw: bytes, content_type: str = "") -> Tuple[str, str]:
    charset = ""
    if m := re.search(r"charset=([A-Za-z0-9._-]+)", content_type or "", re.IGNORECASE):
        charset = m.group(1).strip().strip("\"'")
    if not charset and (m_meta := _META_CHARSET_RE.search(raw[:4096])):
        charset = m_meta.group(1).decode("ascii", errors="ignore").strip()
    for enc in (charset, "utf-8", "utf-8-sig", "cp1258", "latin-1"):
        if not enc:
            continue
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


def fetch_web_url(
    url: str,
    *,
    timeout_sec: int = 25,
    max_bytes: int = DEFAULT_MAX_WEB_BYTES,
    user_agent: str = DEFAULT_USER_AGENT,
    headers: Optional[Dict[str, str]] = None,
    allow_private_hosts: bool = False,
    transport: Optional[Callable[[str, Dict[str, str], int], Tuple[int, str, Dict[str, str], bytes]]] = None,
) -> WebFetchResult:
    """Fetch an HTTP/HTTPS URL in pure stdlib with gzip/deflate, charset detection & SSRF guard."""
    clean_url = str(url or "").strip()
    if not is_web_url(clean_url):
        raise ValueError(f"URL không hợp lệ (chỉ hỗ trợ http/https): `{clean_url}`")
    parsed = urllib.parse.urlparse(clean_url)
    if not allow_private_hosts and _is_private_or_loopback_host(parsed.hostname or ""):
        raise PermissionError(
            f"Từ chối truy cập máy chủ cục bộ/nội bộ `{parsed.hostname}` mặc định để chống SSRF. "
            "Truyền `allow_private_hosts=True` nếu đây là dịch vụ lab nội bộ có chủ đích."
        )
    req_headers: Dict[str, str] = {
        "User-Agent": user_agent,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Encoding": "gzip, deflate",
        "Accept-Language": "vi,en-US;q=0.9,en;q=0.8",
        **(headers or {}),
    }
    if transport is not None:
        status_code, final_url, resp_headers, raw = transport(clean_url, req_headers, timeout_sec)
        low_headers = {k.lower(): v for k, v in resp_headers.items()}
    else:
        req = urllib.request.Request(clean_url, headers=req_headers, method="GET")
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            status_code = int(getattr(resp, "status", 200) or 200)
            final_url = str(resp.geturl() or clean_url)
            low_headers = {k.lower(): v for k, v in resp.headers.items()}
            cap = max(1024, int(max_bytes))
            raw = resp.read(cap + 1)[:cap]

    raw = _maybe_decompress(raw, low_headers.get("content-encoding", ""))
    ct = low_headers.get("content-type", "text/html; charset=utf-8")
    text, charset = _decode_web_bytes(raw, ct)
    return WebFetchResult(clean_url, final_url, status_code, ct, charset, raw, text, low_headers)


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
