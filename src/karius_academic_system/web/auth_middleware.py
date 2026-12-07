"""Tầng xác thực phiên, kiểm soát truy cập Wi-Fi LAN, chống CSRF & tiêu đề bảo mật dùng chung.

Được chia sẻ 100% giữa hai máy chủ `stdlib-http` (Windows SAC-Safe / Android Chaquopy) và `FastAPI`.
"""

from __future__ import annotations

import urllib.parse
from typing import Any, Dict, List, Optional, Tuple

from karius_academic_system import core as sc

PUBLIC_API_PATHS = frozenset(
    {
        "/api/health",
        "/api/account/status",
        "/api/account/login",
        "/api/android/lan-pair",
    }
)

SECURITY_HEADERS: Tuple[Tuple[str, str], ...] = (
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "SAMEORIGIN"),
    ("Referrer-Policy", "same-origin"),
)


def default_security_headers() -> List[Tuple[str, str]]:
    """Trả về danh sách cặp `(header, value)` bảo mật mặc định thống nhất giữa hai engine."""
    return list(SECURITY_HEADERS)


def extract_cookie_value(cookie_header: str, cookie_name: str) -> str:
    for part in (cookie_header or "").split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            if k.strip() == cookie_name:
                return v.strip()
    return ""


def extract_session_token(cookie_header: str = "", header_token: str = "") -> str:
    if header_token:
        return header_token.strip()
    return extract_cookie_value(cookie_header, "kas_session")


def extract_lan_device_token(cookie_header: str = "", header_token: str = "") -> str:
    if header_token:
        return header_token.strip()
    return extract_cookie_value(cookie_header, "kas_lan_device")


_DOCS_API_PATHS = frozenset(
    {
        "/openapi.json",
        "/docs",
        "/docs/oauth2-redirect",
        "/redoc",
    }
)


def check_csrf_origin(host_header: str, origin_header: str = "", referer_header: str = "") -> Optional[str]:
    """Chặn yêu cầu ghi xuyên nguồn (Cross-Origin CSRF) từ trình duyệt bên ngoài, giữ tương thích CLI/same-origin."""
    host = (host_header or "").strip().lower()
    if not host:
        return None
    for label, hdr in (("Origin", origin_header), ("Referer", referer_header)):
        val = (hdr or "").strip()
        if not val:
            continue
        if val.lower() == "null":
            return f"Từ chối yêu cầu xuyên nguồn ({label} `null` không được phép)."
        parsed = urllib.parse.urlparse(val)
        netloc = (parsed.netloc or "").strip().lower()
        if netloc and netloc != host:
            return f"Từ chối yêu cầu xuyên nguồn ({label} `{netloc}` không khớp máy chủ `{host}`)."
    return None


def check_request_access(
    path: str,
    session_token: str,
    *,
    lan_token: str = "",
    client_ip: str = "",
) -> Optional[Tuple[int, Dict[str, Any]]]:
    """Kiểm tra quyền truy cập API cho cả khóa ứng dụng (App Lock) lẫn thiết bị Wi-Fi LAN."""
    if (not path.startswith("/api/") and path != "/mcp" and path not in _DOCS_API_PATHS) or path in PUBLIC_API_PATHS:
        return None

    # Đăng ký tài khoản chỉ được phép khi chưa có tài khoản nào; nếu đã có sẽ trả 403 chống chiếm quyền
    if path == "/api/account/register":
        if sc.has_account():
            return 403, {
                "ok": False,
                "code": "account_already_exists",
                "detail": "Tài khoản KAS đã tồn tại. Không thể đăng ký ghi đè — hãy đăng nhập và đổi mật khẩu hoặc xóa tài khoản trước.",
            }
        if not sc.is_loopback_client(client_ip) and not sc.verify_lan_device_token(lan_token):
            return 401, {
                "detail": "Thiết bị trên mạng Wi-Fi LAN cần nhập mã PIN 6 số trên máy tính để ghép nối trước khi thao tác.",
                "locked": True,
                "lan_pairing_required": True,
            }
        return None

    has_app_sess = sc.verify_session(session_token, expected_scope="app") is not None
    if sc.is_app_lock_enabled():
        if not has_app_sess:
            return 401, {
                "detail": "Phiên làm việc đang bị khóa. Vui lòng đăng nhập tài khoản KAS.",
                "locked": True,
                "lan_pairing_required": False,
            }
        return None

    if not sc.is_loopback_client(client_ip):
        if has_app_sess or sc.verify_lan_device_token(lan_token) is not None:
            return None
        return 401, {
            "detail": "Thiết bị trên mạng Wi-Fi LAN cần ghép nối bằng mã PIN 6 số hoặc quét mã QR trên máy tính.",
            "locked": True,
            "lan_pairing_required": True,
        }
    return None


def is_request_locked(
    path: str,
    session_token: str,
    *,
    lan_token: str = "",
    client_ip: str = "",
) -> bool:
    return check_request_access(path, session_token, lan_token=lan_token, client_ip=client_ip) is not None


def session_cookie_header(token: Optional[str]) -> str:
    if token:
        return f"kas_session={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age=604800"
    return "kas_session=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0"


def lan_device_cookie_header(token: Optional[str]) -> str:
    if token:
        return f"kas_lan_device={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age=2592000"
    return "kas_lan_device=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0"
