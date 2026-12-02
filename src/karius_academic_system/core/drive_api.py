"""Trình điều khiển Google Drive API v3 trực tiếp (OAuth 2.0) chạy độc lập trên Windows/Android.

Cài đặt thư viện phụ thuộc (optional extra `[drive-api]`):
    pip install "karius-academic-system[drive-api]"
Đăng nhập một lần:
    kas auth login --credentials path/to/client_secrets.json
"""

from __future__ import annotations

import base64
import concurrent.futures as cf
import gzip
import hashlib
import html
import http.client
import http.server
import io
import json
import mimetypes
import os
import secrets
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from karius_academic_system.core.config import (
    FOLDER_MIME,
    SHORTCUT_MIME,
    oauth_credentials_path,
    oauth_token_path,
)
from karius_academic_system.core.drive_base import RETRYABLE_ERRORS, DriveError, TokenBucket
from karius_academic_system.core.utils import nfc

DRIVE_SCOPES = ["https://www.googleapis.com/auth/drive"]
ANDROID_OAUTH_REDIRECT_URI = "io.github.kariusnocr.kas:/oauth2redirect"
GOOGLE_AUTH_URI_DEFAULT = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URI_DEFAULT = "https://oauth2.googleapis.com/token"

_EXPORT_MIMES: Dict[str, str] = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "csv": "text/csv",
    "tsv": "text/tab-separated-values",
    "txt": "text/plain",
    "md": "text/markdown",
    "html": "text/html",
}

_SEARCH_TYPE_MIMES: Dict[str, str] = {
    "folder": FOLDER_MIME,
    "document": "application/vnd.google-apps.document",
    "docs": "application/vnd.google-apps.document",
    "spreadsheet": "application/vnd.google-apps.spreadsheet",
    "sheets": "application/vnd.google-apps.spreadsheet",
    "presentation": "application/vnd.google-apps.presentation",
    "slides": "application/vnd.google-apps.presentation",
    "pdf": "application/pdf",
}

_LS_FIELDS = "nextPageToken, files(id, name, mimeType, size, modifiedTime, parents, shortcutDetails)"
_INFO_FIELDS = (
    "id, name, mimeType, size, createdTime, modifiedTime, parents, shared, description, "
    "owners(displayName, emailAddress), permissions(id, role, type), shortcutDetails, capabilities"
)


def is_google_api_installed() -> bool:
    try:
        import google.oauth2.credentials  # noqa: F401
        import googleapiclient.discovery  # noqa: F401
        return True
    except ImportError:
        return False


def _require_google_api() -> Tuple[Any, Any, Any, Any, Any]:
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build
        from googleapiclient.http import MediaFileUpload, MediaIoBaseDownload
    except ImportError as exc:
        raise DriveError(
            "Thiếu thư viện Google Drive API OAuth 2.0. Cài đặt bằng:\n"
            '  pip install "karius-academic-system[drive-api]"'
        ) from exc
    return Credentials, Request, InstalledAppFlow, build, (MediaFileUpload, MediaIoBaseDownload)


def inspect_oauth_credentials(credentials_file: Optional[Path] = None) -> Dict[str, Any]:
    """Phân loại tệp `credentials.json`: `desktop`, `android_native`, `web`, hoặc `unknown`."""
    cpath = Path(credentials_file).expanduser() if credentials_file else oauth_credentials_path()
    out: Dict[str, Any] = {
        "exists": cpath.is_file(),
        "path": str(cpath),
        "client_kind": "unknown",
        "client_id": "",
        "client_secret": "",
        "has_client_secret": False,
        "auth_uri": GOOGLE_AUTH_URI_DEFAULT,
        "token_uri": GOOGLE_TOKEN_URI_DEFAULT,
        "redirect_uris": [],
    }
    if not cpath.is_file():
        return out
    try:
        parsed = json.loads(cpath.read_text(encoding="utf-8"))
    except Exception:
        return out
    if not isinstance(parsed, dict):
        return out
    if isinstance(parsed.get("installed"), dict):
        blk = parsed["installed"]
        secret = str(blk.get("client_secret") or "").strip()
        out["client_kind"] = "desktop" if secret else "android_native"
        out["client_id"] = str(blk.get("client_id") or "").strip()
        out["client_secret"] = secret
        out["has_client_secret"] = bool(secret)
        out["auth_uri"] = str(blk.get("auth_uri") or GOOGLE_AUTH_URI_DEFAULT).strip()
        out["token_uri"] = str(blk.get("token_uri") or GOOGLE_TOKEN_URI_DEFAULT).strip()
        out["redirect_uris"] = [str(u) for u in (blk.get("redirect_uris") or [])]
    elif isinstance(parsed.get("web"), dict):
        blk = parsed["web"]
        secret = str(blk.get("client_secret") or "").strip()
        out["client_kind"] = "web"
        out["client_id"] = str(blk.get("client_id") or "").strip()
        out["client_secret"] = secret
        out["has_client_secret"] = bool(secret)
        out["auth_uri"] = str(blk.get("auth_uri") or GOOGLE_AUTH_URI_DEFAULT).strip()
        out["token_uri"] = str(blk.get("token_uri") or GOOGLE_TOKEN_URI_DEFAULT).strip()
        out["redirect_uris"] = [str(u) for u in (blk.get("redirect_uris") or [])]
    return out


def build_pkce_pair() -> Tuple[str, str]:
    """Tạo cặp PKCE RFC 7636 (`code_verifier`, `code_challenge` dùng `S256`)."""
    verifier = secrets.token_urlsafe(64)[:96]
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def build_android_custom_scheme_auth_session(
    credentials_file: Optional[Path] = None,
    *,
    redirect_uri: str = ANDROID_OAUTH_REDIRECT_URI,
) -> Dict[str, str]:
    """Khởi tạo phiên Google OAuth 2.0 chuẩn RFC 8252 Custom URI Scheme + PKCE S256 cho Android OAuth Client."""
    info = inspect_oauth_credentials(credentials_file)
    if not info["exists"] or not info["client_id"]:
        raise DriveError("Chưa có tệp `credentials.json` hợp lệ để khởi chạy OAuth.")
    verifier, challenge = build_pkce_pair()
    state = secrets.token_urlsafe(24)
    params = urllib.parse.urlencode(
        {
            "client_id": info["client_id"],
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": " ".join(DRIVE_SCOPES),
            "access_type": "offline",
            "include_granted_scopes": "true",
            "prompt": "consent",
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )
    auth_base = str(info["auth_uri"] or GOOGLE_AUTH_URI_DEFAULT)
    sep = "&" if "?" in auth_base else "?"
    return {
        "auth_url": f"{auth_base}{sep}{params}",
        "state": state,
        "code_verifier": verifier,
        "redirect_uri": redirect_uri,
        "client_id": info["client_id"],
        "client_secret": info["client_secret"],
        "token_uri": str(info["token_uri"] or GOOGLE_TOKEN_URI_DEFAULT),
        "client_kind": str(info["client_kind"]),
    }

def _resolve_ca_bundle() -> Optional[str]:
    """Tìm tệp chứng chỉ CA hợp lệ (`SSL_CERT_FILE`, `HTTPLIB2_CA_CERTS`, hoặc `certifi`) cho HTTPS trên Android 8–16."""
    for env_key in ("SSL_CERT_FILE", "HTTPLIB2_CA_CERTS", "REQUESTS_CA_BUNDLE"):
        val = (os.environ.get(env_key) or "").strip()
        if val and os.path.isfile(val):
            return val
    try:
        import certifi  # type: ignore

        ca_file = certifi.where()
        if ca_file and os.path.isfile(ca_file):
            return ca_file
    except Exception:
        pass
    return None


def _build_ssl_context() -> ssl.SSLContext:
    ca_file = _resolve_ca_bundle()
    if ca_file:
        try:
            return ssl.create_default_context(cafile=ca_file)
        except Exception:
            pass
    return ssl.create_default_context()


def _parse_expiry(raw: Any) -> Optional[datetime]:
    """Chuyển trường `expiry` (ISO-8601 hoặc `datetime`) sang `datetime` naive UTC chuẩn `google-auth`."""
    if raw is None:
        return None
    if isinstance(raw, datetime):
        if raw.tzinfo is not None:
            return raw.astimezone(timezone.utc).replace(tzinfo=None)
        return raw
    txt = str(raw).strip()
    if not txt:
        return None
    try:
        dt = datetime.fromisoformat(txt.replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            return dt.astimezone(timezone.utc).replace(tzinfo=None)
        return dt
    except ValueError:
        return None


def _save_credentials_to_file(creds: Any, token_file: Path) -> Path:
    """Lưu `token.json` tương thích cả Desktop OAuth Client và Android Public PKCE Client (không có `client_secret`)."""
    tpath = Path(token_file).expanduser()
    tpath.parent.mkdir(parents=True, exist_ok=True)

    expiry_iso: Optional[str] = None
    exp = getattr(creds, "expiry", None)
    if isinstance(exp, datetime):
        exp_utc = exp.astimezone(timezone.utc) if exp.tzinfo is not None else exp.replace(tzinfo=timezone.utc)
        expiry_iso = exp_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    elif isinstance(exp, str) and exp.strip():
        expiry_iso = exp.strip()

    scopes_val = getattr(creds, "scopes", None)
    scopes_list = [str(s) for s in scopes_val] if scopes_val else list(DRIVE_SCOPES)
    secret_val = getattr(creds, "client_secret", None)
    refresh_val = getattr(creds, "refresh_token", None)

    payload: Dict[str, Any] = {
        "token": str(getattr(creds, "token", None) or ""),
        "refresh_token": str(refresh_val).strip() if refresh_val else None,
        "token_uri": str(getattr(creds, "token_uri", None) or GOOGLE_TOKEN_URI_DEFAULT),
        "client_id": str(getattr(creds, "client_id", None) or ""),
        "client_secret": str(secret_val).strip() if secret_val else "",
        "scopes": scopes_list,
        "universe_domain": str(getattr(creds, "universe_domain", None) or "googleapis.com"),
        "account": str(getattr(creds, "account", None) or ""),
    }
    if expiry_iso:
        payload["expiry"] = expiry_iso

    tpath.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        tpath.chmod(0o600)
    except OSError:
        pass
    return tpath


def _refresh_public_oauth_token(creds: Any, token_file: Optional[Path] = None) -> None:
    """Làm mới `access_token` bằng `refresh_token` cho Public OAuth Client (Android, không gửi `client_secret`)."""
    refresh_token = str(getattr(creds, "refresh_token", None) or "").strip()
    client_id = str(getattr(creds, "client_id", None) or "").strip()
    token_uri = str(getattr(creds, "token_uri", None) or GOOGLE_TOKEN_URI_DEFAULT).strip()
    if not refresh_token or not client_id:
        raise DriveError(
            "Token Google Drive không có `refresh_token` hoặc `client_id` để làm mới. Vui lòng đăng nhập lại."
        )
    form = {
        "grant_type": "refresh_token",
        "client_id": client_id,
        "refresh_token": refresh_token,
    }
    payload = urllib.parse.urlencode(form).encode("utf-8")
    req = urllib.request.Request(
        token_uri,
        data=payload,
        headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=25, context=_build_ssl_context()) as resp:
            tok_data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")[:400]
        except Exception:
            pass
        raise DriveError(
            f"Google từ chối làm mới token OAuth (HTTP {exc.code}): {err_body or exc.reason}"
        ) from exc
    except Exception as exc:
        raise DriveError(f"Không thể kết nối máy chủ Google OAuth để làm mới token: {exc}") from exc

    new_token = str(tok_data.get("access_token") or "").strip()
    if not new_token:
        raise DriveError(f"Phản hồi làm mới token Google OAuth thiếu `access_token`: {tok_data}")

    creds.token = new_token
    new_refresh = str(tok_data.get("refresh_token") or "").strip()
    if new_refresh:
        try:
            creds._refresh_token = new_refresh
        except Exception:
            pass
    expires_in_raw = tok_data.get("expires_in")
    if expires_in_raw is not None:
        try:
            sec = max(60, int(float(expires_in_raw)) - 30)
            creds.expiry = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(seconds=sec)
        except (TypeError, ValueError):
            pass
    if token_file is not None:
        try:
            _save_credentials_to_file(creds, token_file)
        except OSError:
            pass


def _build_managed_credentials(
    CredentialsCls: Any,
    *,
    token: Optional[str],
    refresh_token: Optional[str],
    token_uri: str,
    client_id: Optional[str],
    client_secret: Optional[str],
    scopes: Sequence[str],
    expiry: Optional[datetime] = None,
    token_file: Optional[Path] = None,
) -> Any:
    """Tạo đối tượng `Credentials` hỗ trợ tự làm mới an toàn cho cả Android Public Client (không `client_secret`) và Desktop Client."""
    clean_secret = (client_secret or "").strip() or None
    if isinstance(CredentialsCls, type):
        class _KASManagedCredentials(CredentialsCls):  # type: ignore[valid-type, misc]
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                super().__init__(*args, **kwargs)
                self._kas_token_file: Optional[Path] = token_file
                self._kas_refresh_lock = threading.Lock()

            def refresh(self, request: Any) -> None:
                old_token = getattr(self, "token", None)
                with self._kas_refresh_lock:
                    # Nếu một luồng song song khác vừa làm mới thành công thì tái sử dụng ngay
                    if self.token and self.token != old_token and not getattr(self, "expired", False):
                        return
                    if not (getattr(self, "client_secret", None) or "").strip():
                        _refresh_public_oauth_token(self, token_file=self._kas_token_file)
                    else:
                        super().refresh(request)
                        if self._kas_token_file is not None:
                            try:
                                _save_credentials_to_file(self, self._kas_token_file)
                            except OSError:
                                pass

        creds = _KASManagedCredentials(
            token=token,
            refresh_token=refresh_token,
            token_uri=token_uri or GOOGLE_TOKEN_URI_DEFAULT,
            client_id=client_id,
            client_secret=clean_secret,
            scopes=list(scopes) if scopes else list(DRIVE_SCOPES),
        )
    else:
        creds = CredentialsCls(
            token=token,
            refresh_token=refresh_token,
            token_uri=token_uri or GOOGLE_TOKEN_URI_DEFAULT,
            client_id=client_id,
            client_secret=clean_secret,
            scopes=list(scopes) if scopes else list(DRIVE_SCOPES),
        )
    if expiry is not None:
        creds.expiry = expiry
    return creds


def _load_credentials_from_file(token_file: Path, scopes: Sequence[str] = DRIVE_SCOPES) -> Any:
    """Nạp `token.json` trực tiếp — tương thích cả Desktop (`client_secret`) và Android Public PKCE (`client_secret` trống/vắng mặt)."""
    Credentials, _, _, _, _ = _require_google_api()
    tpath = Path(token_file).expanduser()
    raw_text = tpath.read_text(encoding="utf-8")
    data = json.loads(raw_text)
    if not isinstance(data, dict):
        raise ValueError("Tệp token.json không phải JSON object hợp lệ.")

    token = str(data.get("token") or data.get("access_token") or "").strip() or None
    refresh_token = str(data.get("refresh_token") or "").strip() or None
    if not token and not refresh_token:
        raise ValueError("Tệp token.json không chứa `token` hoặc `refresh_token`.")

    token_uri = str(data.get("token_uri") or GOOGLE_TOKEN_URI_DEFAULT).strip()
    client_id = str(data.get("client_id") or "").strip() or None
    client_secret = str(data.get("client_secret") or "").strip() or None
    raw_scopes = data.get("scopes")
    if isinstance(raw_scopes, list) and raw_scopes:
        resolved_scopes = [str(s) for s in raw_scopes if str(s).strip()]
    else:
        resolved_scopes = list(scopes)
    expiry = _parse_expiry(data.get("expiry"))

    return _build_managed_credentials(
        Credentials,
        token=token,
        refresh_token=refresh_token,
        token_uri=token_uri,
        client_id=client_id,
        client_secret=client_secret,
        scopes=resolved_scopes,
        expiry=expiry,
        token_file=tpath,
    )


def _refresh_credentials(creds: Any, token_file: Path, request: Any = None) -> None:
    """Làm mới `creds` (tự nhận diện Public Android Client vs Desktop Client) và lưu lại `token.json`."""
    if not (getattr(creds, "client_secret", None) or "").strip():
        _refresh_public_oauth_token(creds, token_file=token_file)
        return
    if request is None:
        _, RequestCls, _, _, _ = _require_google_api()
        request = RequestCls()
    creds.refresh(request)
    _save_credentials_to_file(creds, token_file)


def exchange_oauth_code_for_token(
    *,
    code: str,
    redirect_uri: str,
    client_id: str,
    token_uri: str = GOOGLE_TOKEN_URI_DEFAULT,
    code_verifier: str = "",
    client_secret: str = "",
    token_file: Optional[Path] = None,
) -> Path:
    """Đổi `authorization_code` + PKCE `code_verifier` lấy `access_token`/`refresh_token` qua HTTPS và lưu `token.json`."""
    Credentials, _, _, _, _ = _require_google_api()
    tpath = Path(token_file).expanduser() if token_file else oauth_token_path()
    tpath.parent.mkdir(parents=True, exist_ok=True)

    form: Dict[str, str] = {
        "grant_type": "authorization_code",
        "code": code,
        "client_id": client_id,
        "redirect_uri": redirect_uri,
    }
    if code_verifier:
        form["code_verifier"] = code_verifier
    if client_secret:
        form["client_secret"] = client_secret

    payload = urllib.parse.urlencode(form).encode("utf-8")
    req = urllib.request.Request(
        token_uri or GOOGLE_TOKEN_URI_DEFAULT,
        data=payload,
        headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=25, context=_build_ssl_context()) as resp:
            tok_data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")[:400]
        except Exception:
            pass
        raise DriveError(f"Google từ chối đổi mã xác thực OAuth (HTTP {exc.code}): {err_body or exc.reason}") from exc
    except Exception as exc:
        raise DriveError(f"Không thể kết nối máy chủ token Google OAuth: {exc}") from exc

    access_token = str(tok_data.get("access_token") or "").strip()
    if not access_token:
        raise DriveError(f"Phản hồi OAuth từ Google không chứa `access_token`: {tok_data}")

    refresh_token = str(tok_data.get("refresh_token") or "").strip() or None
    raw_scopes = str(tok_data.get("scope") or "").split()
    expiry_dt: Optional[datetime] = None
    expires_in_raw = tok_data.get("expires_in")
    if expires_in_raw is not None:
        try:
            sec = max(60, int(float(expires_in_raw)) - 30)
            expiry_dt = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(seconds=sec)
        except (TypeError, ValueError):
            expiry_dt = None

    creds = _build_managed_credentials(
        Credentials,
        token=access_token,
        refresh_token=refresh_token,
        token_uri=token_uri or GOOGLE_TOKEN_URI_DEFAULT,
        client_id=client_id,
        client_secret=(client_secret or None),
        scopes=raw_scopes or list(DRIVE_SCOPES),
        expiry=expiry_dt,
        token_file=tpath,
    )
    return _save_credentials_to_file(creds, tpath)


def auth_status(token_file: Optional[Path] = None, credentials_file: Optional[Path] = None) -> Dict[str, Any]:
    """Kiểm tra trạng thái đăng nhập OAuth 2.0 cục bộ."""
    tpath = Path(token_file) if token_file else oauth_token_path()
    cpath = Path(credentials_file) if credentials_file else oauth_credentials_path()
    cinfo = inspect_oauth_credentials(cpath)
    info: Dict[str, Any] = {
        "backend": "api",
        "libs_installed": is_google_api_installed(),
        "credentials_path": str(cpath),
        "credentials_exists": cpath.exists(),
        "client_kind": cinfo["client_kind"],
        "has_client_secret": cinfo["has_client_secret"],
        "token_path": str(tpath),
        "token_exists": tpath.exists(),
        "authenticated": False,
        "expired": False,
        "has_refresh_token": False,
    }
    if not info["libs_installed"] or not tpath.exists():
        return info
    try:
        creds = _load_credentials_from_file(tpath, DRIVE_SCOPES)
        info["expired"] = bool(creds.expired)
        info["has_refresh_token"] = bool(creds.refresh_token)
        info["authenticated"] = bool(creds.valid or (creds.expired and creds.refresh_token))
    except Exception as exc:
        info["error"] = str(exc)
    return info


def _choose_loopback_host(cpath: Path) -> str:
    """Ưu tiên `127.0.0.1` (chuẩn RFC 8252, tránh lỗi IPv6 `::1` trên Android Chrome); giữ `localhost` nếu client `web` yêu cầu."""
    try:
        parsed = json.loads(cpath.read_text(encoding="utf-8"))
        if isinstance(parsed, dict) and "installed" not in parsed and "web" in parsed:
            uris = (parsed.get("web") or {}).get("redirect_uris") or []
            if any("http://localhost" in str(u) for u in uris):
                return "localhost"
    except Exception:
        pass
    return "127.0.0.1"


def _oauth_callback_html(ok: bool, title: str, detail: str) -> bytes:
    accent = "#3fb950" if ok else "#f85149"
    badge = "✓" if ok else "✗"
    auto_close = "<script>setTimeout(function(){try{window.close();}catch(e){}}, 1600);</script>" if ok else ""
    body = (
        "<!doctype html><html lang='vi'><head><meta charset='utf-8'/>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'/>"
        f"<title>{html.escape(title)}</title>"
        "<style>"
        "body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;"
        "background:#0c0e12;color:#e6edf3;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;padding:20px;}"
        ".card{max-width:440px;width:100%;background:#161b22;border:1px solid #30363d;border-radius:16px;padding:24px;text-align:center;}"
        f".ico{{width:52px;height:52px;border-radius:50%;margin:0 auto 14px;display:flex;align-items:center;justify-content:center;"
        f"font-size:26px;font-weight:700;background:{accent}22;color:{accent};border:1px solid {accent}55;}}"
        "h1{margin:0 0 8px;font-size:18px;}p{margin:0;font-size:14px;line-height:1.55;color:#9da7b3;}"
        "</style></head><body><div class='card'>"
        f"<div class='ico'>{badge}</div>"
        f"<h1>{html.escape(title)}</h1>"
        f"<p>{html.escape(detail)}</p>"
        f"</div>{auto_close}</body></html>"
    )
    return body.encode("utf-8")


def _try_open_browser_safely(url: str) -> bool:
    """Cố gắng mở trình duyệt hệ thống mà không bao giờ ném `webbrowser.Error` trên Android/headless."""
    try:
        return bool(webbrowser.open(url, new=1, autoraise=True))
    except Exception:
        return False


def _run_loopback_oauth_flow(
    flow: Any,
    *,
    redirect_host: str = "127.0.0.1",
    port: int = 0,
    open_browser: bool = True,
    on_auth_url: Optional[Callable[[str, bool], None]] = None,
    cancel_event: Optional[threading.Event] = None,
    timeout_seconds: float = 300.0,
) -> Any:
    """Chạy máy chủ loopback OAuth 2.0 cục bộ an toàn trên Android (APK / Termux) và Windows."""
    result: Dict[str, str] = {"code": "", "state": "", "error": ""}
    done_ev = threading.Event()
    expected_state_box: List[str] = [""]

    class _OAuthCallbackHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlsplit(self.path)
            if parsed.path == "/favicon.ico":
                self.send_response(204)
                self.end_headers()
                return
            qs = urllib.parse.parse_qs(parsed.query)
            err = (qs.get("error") or [""])[0].strip()
            code = (qs.get("code") or [""])[0].strip()
            state = (qs.get("state") or [""])[0].strip()

            if err:
                result["error"] = err
                page = _oauth_callback_html(
                    False,
                    "Đăng nhập Google Drive bị hủy hoặc từ chối",
                    f"Google trả về lỗi: {err}. Bạn có thể quay lại ứng dụng KAS và thử lại.",
                )
                self.send_response(400)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(page)))
                self.end_headers()
                self.wfile.write(page)
                done_ev.set()
                return

            if not code:
                page = _oauth_callback_html(
                    False,
                    "Thiếu mã xác thực OAuth",
                    "Yêu cầu phản hồi không chứa tham số `code`. Hãy thử bắt đầu đăng nhập lại từ ứng dụng KAS.",
                )
                self.send_response(400)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(page)))
                self.end_headers()
                self.wfile.write(page)
                return

            exp_state = expected_state_box[0]
            if exp_state and state != exp_state:
                result["error"] = "state_mismatch"
                page = _oauth_callback_html(
                    False,
                    "Sai mã phiên xác thực (CSRF state)",
                    "Phiên đăng nhập không khớp hoặc đã quá hạn. Hãy quay lại KAS và bấm Đăng nhập lại.",
                )
                self.send_response(400)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(page)))
                self.end_headers()
                self.wfile.write(page)
                done_ev.set()
                return

            result["code"] = code
            result["state"] = state
            page = _oauth_callback_html(
                True,
                "Đăng nhập Google Drive thành công!",
                "KAS đã nhận mã xác thực OAuth 2.0. Bạn có thể đóng tab trình duyệt này và quay lại ứng dụng KAS.",
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)
            done_ev.set()

        def log_message(self, format: str, *args: Any) -> None:
            return None

    class _ReusableHTTPServer(http.server.HTTPServer):
        allow_reuse_address = True

    server = _ReusableHTTPServer(("127.0.0.1", int(port or 0)), _OAuthCallbackHandler)
    server.timeout = 0.5
    try:
        bound_port = int(server.server_address[1])
        flow.redirect_uri = f"http://{redirect_host}:{bound_port}/"
        auth_url, state = flow.authorization_url(
            access_type="offline",
            include_granted_scopes="true",
            prompt="consent",
        )
        expected_state_box[0] = str(state or "")

        browser_opened = _try_open_browser_safely(auth_url) if open_browser else False
        if on_auth_url is not None:
            on_auth_url(auth_url, browser_opened)
        elif not browser_opened:
            print(f"Vui lòng mở liên kết sau trên trình duyệt để đăng nhập Google Drive:\n  {auth_url}", flush=True)

        deadline = time.monotonic() + max(5.0, float(timeout_seconds))
        while not done_ev.is_set():
            if cancel_event is not None and cancel_event.is_set():
                raise DriveError("Phiên đăng nhập Google Drive đã bị hủy.")
            if time.monotonic() >= deadline:
                raise DriveError("Quá thời gian chờ đăng nhập Google Drive (5 phút). Vui lòng thử lại.")
            server.handle_request()
    finally:
        try:
            server.server_close()
        except Exception:
            pass

    if result["error"]:
        raise DriveError(f"Xác thực Google Drive không thành công ({result['error']}).")
    if not result["code"]:
        raise DriveError("Không nhận được mã xác thực OAuth từ Google.")

    os.environ.setdefault("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")
    flow.fetch_token(code=result["code"])
    return flow.credentials


def auth_login(
    credentials_file: Optional[Path] = None,
    token_file: Optional[Path] = None,
    port: int = 0,
    open_browser: bool = True,
    *,
    on_auth_url: Optional[Callable[[str, bool], None]] = None,
    cancel_event: Optional[threading.Event] = None,
    timeout_seconds: float = 300.0,
) -> Path:
    """Chạy luồng đăng nhập OAuth 2.0 trên trình duyệt cục bộ (tương thích Android/Desktop/Headless) và lưu `token.json`."""
    _, Request, InstalledAppFlow, _, _ = _require_google_api()
    cpath = Path(credentials_file).expanduser() if credentials_file else oauth_credentials_path()
    tpath = Path(token_file).expanduser() if token_file else oauth_token_path()
    tpath.parent.mkdir(parents=True, exist_ok=True)

    creds = None
    if tpath.exists():
        try:
            creds = _load_credentials_from_file(tpath, DRIVE_SCOPES)
        except Exception:
            creds = None

    if creds and creds.expired and creds.refresh_token:
        try:
            _refresh_credentials(creds, tpath, request=Request())
        except Exception:
            creds = None

    if not creds or not creds.valid:
        if not cpath.exists():
            raise DriveError(
                f"Không tìm thấy tệp OAuth Client Secrets tại `{cpath}`.\n"
                "Hãy tải `credentials.json` (Desktop app) từ Google Cloud Console rồi chạy:\n"
                "  kas auth login --credentials /đường/dẫn/credentials.json"
            )
        flow = InstalledAppFlow.from_client_secrets_file(str(cpath), DRIVE_SCOPES)
        redirect_host = _choose_loopback_host(cpath)
        creds = _run_loopback_oauth_flow(
            flow,
            redirect_host=redirect_host,
            port=port,
            open_browser=open_browser,
            on_auth_url=on_auth_url,
            cancel_event=cancel_event,
            timeout_seconds=timeout_seconds,
        )

    return _save_credentials_to_file(creds, tpath)


def auth_logout(token_file: Optional[Path] = None) -> bool:
    """Xóa tệp `token.json` cục bộ."""
    tpath = Path(token_file).expanduser() if token_file else oauth_token_path()
    if tpath.exists():
        tpath.unlink()
        return True
    return False


_DISCOVERY_DOC_LOCK = threading.Lock()
_DISCOVERY_DOC_CACHE: Optional[str] = None
_STREAM_LS_BATCH_SIZE = 20


def _get_cached_discovery_doc(timeout: float = 25.0) -> Optional[str]:
    """Tải và lưu đệm tài liệu Discovery của Google Drive API v3 một lần duy nhất cho toàn tiến trình."""
    global _DISCOVERY_DOC_CACHE
    if _DISCOVERY_DOC_CACHE is not None:
        return _DISCOVERY_DOC_CACHE
    with _DISCOVERY_DOC_LOCK:
        if _DISCOVERY_DOC_CACHE is not None:
            return _DISCOVERY_DOC_CACHE
        req = urllib.request.Request(
            "https://www.googleapis.com/discovery/v1/apis/drive/v3/rest",
            headers={"Accept": "application/json", "Accept-Encoding": "gzip"},
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=_build_ssl_context()) as resp:
                raw = resp.read()
                if "gzip" in str(resp.headers.get("Content-Encoding") or "").lower() and raw:
                    raw = gzip.decompress(raw)
                doc = raw.decode("utf-8")
                if doc.startswith("{"):
                    _DISCOVERY_DOC_CACHE = doc
                    return doc
        except Exception:
            return None
    return None


class GoogleDriveAPIClient:
    """Client Google Drive API v3 chạy độc lập (OAuth 2.0), tương thích 100% `DriveProtocol`."""

    backend_name: str = "api"

    def __init__(
        self,
        token_file: Optional[Path] = None,
        credentials_file: Optional[Path] = None,
        retries: int = 4,
        rate_per_sec: float = 20.0,
        service_factory: Optional[Callable[[], Any]] = None,
    ) -> None:
        self.token_file = Path(token_file).expanduser() if token_file else oauth_token_path()
        self.credentials_file = Path(credentials_file).expanduser() if credentials_file else oauth_credentials_path()
        self.retries = max(1, int(retries))
        self.bucket = TokenBucket(rate_per_sec=rate_per_sec, burst=max(20.0, rate_per_sec * 2))
        self._service_factory = service_factory
        self._local = threading.local()
        self._creds: Any = None
        self._token_mtime: float = -1.0
        self._cred_lock = threading.Lock()
        self._ssl_ctx: Optional[ssl.SSLContext] = None
        self._pool: Optional[cf.ThreadPoolExecutor] = None
        self._pool_workers: int = 0
        self._pool_lock = threading.Lock()

    def close(self) -> None:
        """Đóng pool luồng làm việc & kết nối HTTPS giữ sống khi kết thúc quét."""
        with self._pool_lock:
            pool = self._pool
            self._pool = None
            self._pool_workers = 0
        if pool is not None:
            try:
                pool.shutdown(wait=False, cancel_futures=False)
            except Exception:
                pass
        conn = getattr(self._local, "https_conn", None)
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
            self._local.https_conn = None

    def _get_ssl_ctx(self) -> ssl.SSLContext:
        if self._ssl_ctx is None:
            self._ssl_ctx = _build_ssl_context()
        return self._ssl_ctx

    def _get_pool(self, workers: int) -> cf.ThreadPoolExecutor:
        target = max(1, min(int(workers), 12))
        with self._pool_lock:
            if self._pool is not None and self._pool_workers >= target:
                return self._pool
            if self._pool is not None:
                try:
                    self._pool.shutdown(wait=False)
                except Exception:
                    pass
            self._pool = cf.ThreadPoolExecutor(max_workers=target, thread_name_prefix="kas-drive")
            self._pool_workers = target
            return self._pool

    def _load_credentials(self, *, force_refresh: bool = False) -> Any:
        with self._cred_lock:
            if not self.token_file.exists():
                raise DriveError(
                    f"Chưa đăng nhập Google Drive OAuth 2.0 (`{self.token_file}` chưa tồn tại). "
                    "Hãy vào mục Tài khoản & Tích hợp → Google Drive OAuth 2.0 để đăng nhập hoặc chạy `kas auth login`."
                )
            try:
                cur_mtime = self.token_file.stat().st_mtime
            except OSError:
                cur_mtime = -1.0

            if (
                not force_refresh
                and self._creds is not None
                and getattr(self._creds, "valid", False)
                and cur_mtime == self._token_mtime
            ):
                return self._creds

            _, Request, _, _, _ = _require_google_api()
            try:
                creds = _load_credentials_from_file(self.token_file, DRIVE_SCOPES)
            except Exception as exc:
                raise DriveError(f"Không thể đọc token Google Drive OAuth (`{self.token_file}`): {exc}") from exc

            if (force_refresh or creds.expired or not creds.valid) and creds.refresh_token:
                _refresh_credentials(creds, self.token_file, request=Request())
            if not creds.valid:
                raise DriveError("Token OAuth 2.0 đã hết hạn và không thể làm mới. Hãy đăng nhập Google Drive lại.")
            self._creds = creds
            try:
                self._token_mtime = self.token_file.stat().st_mtime
            except OSError:
                self._token_mtime = cur_mtime
            return creds

    def _rest_get_json(self, path: str, params: Dict[str, Any], *, timeout: float = 25.0) -> Dict[str, Any]:
        """Gọi trực tiếp Google Drive REST API v3 qua HTTPS Keep-Alive + nén gzip (không cần tải Discovery 250 KB)."""
        clean_params = {k: str(v) for k, v in params.items() if v is not None and str(v) != ""}
        qs = urllib.parse.urlencode(clean_params)
        full_path = f"{path}?{qs}" if qs else path

        refreshed = False
        reconnected = False
        while True:
            creds = self._load_credentials()
            token = str(getattr(creds, "token", None) or "").strip()
            headers = {
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
                "Accept-Encoding": "gzip",
                "Connection": "keep-alive",
                "User-Agent": "KAS-Drive-API/2.4",
            }
            conn: Optional[http.client.HTTPSConnection] = getattr(self._local, "https_conn", None)
            reused = conn is not None
            if conn is None:
                conn = http.client.HTTPSConnection("www.googleapis.com", 443, timeout=timeout, context=self._get_ssl_ctx())
                self._local.https_conn = conn

            try:
                conn.request("GET", full_path, headers=headers)
                resp = conn.getresponse()
                raw = resp.read()
            except (http.client.HTTPException, OSError, EOFError) as exc:
                try:
                    conn.close()
                except Exception:
                    pass
                self._local.https_conn = None
                if reused and not reconnected:
                    reconnected = True
                    continue
                raise RuntimeError(f"Lỗi kết nối HTTPS Google Drive (timeout/connection reset): {exc}") from exc

            if str(resp.getheader("Connection") or "").lower() == "close":
                try:
                    conn.close()
                except Exception:
                    pass
                self._local.https_conn = None

            if "gzip" in str(resp.getheader("Content-Encoding") or "").lower() and raw:
                try:
                    raw = gzip.decompress(raw)
                except Exception:
                    pass

            if resp.status == 401 and not refreshed:
                refreshed = True
                self._load_credentials(force_refresh=True)
                continue

            if resp.status >= 400:
                err_txt = raw.decode("utf-8", errors="replace")[:500]
                raise RuntimeError(f"HttpError {resp.status}: {err_txt or resp.reason}")

            if not raw:
                return {}
            parsed = json.loads(raw.decode("utf-8"))
            return parsed if isinstance(parsed, dict) else {}

    def _service(self) -> Any:
        svc = getattr(self._local, "service", None)
        if svc is not None:
            return svc
        if self._service_factory is not None:
            svc = self._service_factory()
        else:
            _, _, _, build, _ = _require_google_api()
            creds = self._load_credentials()
            ca_bundle = _resolve_ca_bundle()
            authed_http = None
            if ca_bundle:
                try:
                    import google_auth_httplib2  # type: ignore
                    import httplib2  # type: ignore

                    base_http = httplib2.Http(ca_certs=ca_bundle, timeout=30)
                    authed_http = google_auth_httplib2.AuthorizedHttp(creds, http=base_http)
                except Exception:
                    authed_http = None

            cached_doc = _get_cached_discovery_doc()
            if cached_doc is not None:
                try:
                    from googleapiclient.discovery import build_from_document  # type: ignore

                    if authed_http is not None:
                        svc = build_from_document(cached_doc, http=authed_http)
                    else:
                        svc = build_from_document(cached_doc, credentials=creds)
                except Exception:
                    svc = None
            if svc is None:
                if authed_http is not None:
                    svc = build("drive", "v3", http=authed_http, cache_discovery=False)
                else:
                    svc = build("drive", "v3", credentials=creds, cache_discovery=False)
        self._local.service = svc
        return svc

    def _exec(self, fn: Callable[[], Any], op_name: str = "api") -> Any:
        last_err = ""
        refreshed_once = False
        for attempt in range(self.retries):
            self.bucket.acquire()
            try:
                return fn()
            except Exception as exc:
                last_err = str(exc)
                low = last_err.lower()
                if (
                    not refreshed_once
                    and self._service_factory is None
                    and any(tok in low for tok in ("401", "invalid credentials", "unauthorized"))
                ):
                    refreshed_once = True
                    try:
                        self._load_credentials(force_refresh=True)
                        self._local.service = None
                        continue
                    except Exception:
                        pass
                if any(k.lower() in low for k in RETRYABLE_ERRORS):
                    time.sleep(min(20, 1.2 * (2 ** attempt)))
                    continue
                raise DriveError(f"Lỗi Google Drive API ({op_name}): {last_err[:800]}") from exc
        raise DriveError(f"Lỗi Google Drive API ({op_name}) sau {self.retries} lần thử: {last_err[:800]}")

    @staticmethod
    def _escape_q(val: str) -> str:
        return val.replace("\\", "\\\\").replace("'", "\\'")

    def _ls_query(self, q: str, op_name: str = "ls") -> List[dict]:
        """Thực thi `files.list` phân trang tự động (ưu tiên REST Keep-Alive + gzip khi chạy thật)."""
        out: List[dict] = []
        page_token: Optional[str] = None
        while True:
            if self._service_factory is None:
                def _call(pt=page_token):
                    return self._rest_get_json(
                        "/drive/v3/files",
                        {
                            "q": q,
                            "pageSize": 1000,
                            "pageToken": pt,
                            "fields": _LS_FIELDS,
                            "supportsAllDrives": "true",
                            "includeItemsFromAllDrives": "true",
                        },
                    )
            else:
                def _call(pt=page_token):
                    return (
                        self._service()
                        .files()
                        .list(
                            q=q,
                            pageSize=1000,
                            pageToken=pt,
                            fields=_LS_FIELDS,
                            supportsAllDrives=True,
                            includeItemsFromAllDrives=True,
                        )
                        .execute()
                    )

            res = self._exec(_call, op_name) or {}
            out.extend(res.get("files") or [])
            page_token = res.get("nextPageToken")
            if not page_token:
                break
        return out

    def ls(self, folder_id: str) -> List[dict]:
        q = f"'{self._escape_q(folder_id)}' in parents and trashed = false"
        return self._ls_query(q, "ls")

    def _ls_batch_parents(self, batch_ids: Sequence[str]) -> Tuple[Dict[str, List[dict]], Dict[str, str]]:
        """Gộp tối đa 20 thư mục trong 1 truy vấn `('id1' in parents or ...)` để tăng tốc quét Drive 15–20 lần."""
        if len(batch_ids) == 1:
            fid = batch_ids[0]
            try:
                return {fid: self.ls(fid)}, {}
            except DriveError as exc:
                return {}, {fid: str(exc)}

        parent_clauses = " or ".join(f"'{self._escape_q(fid)}' in parents" for fid in batch_ids)
        q = f"({parent_clauses}) and trashed = false"
        try:
            items = self._ls_query(q, "stream_ls_batch")
            grouped: Dict[str, List[dict]] = {fid: [] for fid in batch_ids}
            for it in items:
                parents = it.get("parents") or []
                for pid in parents:
                    if pid in grouped:
                        grouped[pid].append(it)
            return grouped, {}
        except DriveError:
            # Nếu 1 thư mục trong lô bị lỗi quyền/ID, tự hạ cấp về quét từng thư mục để không mất dữ liệu các thư mục khác
            out_map: Dict[str, List[dict]] = {}
            err_map: Dict[str, str] = {}
            for fid in batch_ids:
                try:
                    out_map[fid] = self.ls(fid)
                except DriveError as exc:
                    err_map[fid] = str(exc)
            return out_map, err_map

    def stream_ls(
        self,
        folder_ids: Sequence[str],
        concurrency: int = 16,
        timeout: int = 600,
    ) -> Tuple[Dict[str, List[dict]], Dict[str, str]]:
        unique_ids = list(dict.fromkeys(fid for fid in folder_ids if fid))
        if not unique_ids:
            return {}, {}
        out_map: Dict[str, List[dict]] = {}
        err_map: Dict[str, str] = {}

        if self._service_factory is not None or len(unique_ids) == 1:
            if len(unique_ids) == 1:
                fid = unique_ids[0]
                try:
                    return {fid: self.ls(fid)}, {}
                except DriveError as exc:
                    return {}, {fid: str(exc)}

            def _one(fid: str):
                try:
                    return fid, self.ls(fid), ""
                except DriveError as exc:
                    return fid, None, str(exc)

            workers = max(1, min(int(concurrency), 12, len(unique_ids)))
            pool = self._get_pool(workers)
            for fid, items, err in pool.map(_one, unique_ids):
                if items is not None:
                    out_map[fid] = items
                else:
                    err_map[fid] = err
            return out_map, err_map

        batches = [
            unique_ids[i : i + _STREAM_LS_BATCH_SIZE]
            for i in range(0, len(unique_ids), _STREAM_LS_BATCH_SIZE)
        ]
        if len(batches) == 1:
            return self._ls_batch_parents(batches[0])

        workers = max(1, min(int(concurrency), 10, len(batches)))
        pool = self._get_pool(workers)
        for b_out, b_err in pool.map(self._ls_batch_parents, batches):
            out_map.update(b_out)
            err_map.update(b_err)
        return out_map, err_map

    def stream_info(
        self,
        file_ids: Sequence[str],
        concurrency: int = 16,
        timeout: int = 600,
    ) -> Dict[str, dict]:
        unique_ids = list(dict.fromkeys(fid for fid in file_ids if fid))
        if not unique_ids:
            return {}
        out_map: Dict[str, dict] = {}

        def _one(fid: str):
            try:
                return fid, self.info(fid)
            except DriveError:
                return fid, None

        workers = max(1, min(int(concurrency), 16, len(unique_ids)))
        with cf.ThreadPoolExecutor(max_workers=workers) as pool:
            for fid, data in pool.map(_one, unique_ids):
                if isinstance(data, dict):
                    out_map[fid] = data
        return out_map

    def stream_capabilities(
        self,
        file_ids: Sequence[str],
        fields: str = "canMoveItemOutOfDrive,canEdit,canTrash",
        concurrency: int = 16,
        timeout: int = 600,
    ) -> Dict[str, dict]:
        unique_ids = list(dict.fromkeys(fid for fid in file_ids if fid))
        if not unique_ids:
            return {}
        out_map: Dict[str, dict] = {}

        def _one(fid: str):
            try:
                return fid, self.capabilities(fid, fields)
            except DriveError:
                return fid, None

        workers = max(1, min(int(concurrency), 16, len(unique_ids)))
        with cf.ThreadPoolExecutor(max_workers=workers) as pool:
            for fid, data in pool.map(_one, unique_ids):
                if isinstance(data, dict):
                    out_map[fid] = data
        return out_map

    def search(
        self,
        modified_after: Optional[str] = None,
        modified_before: Optional[str] = None,
        parent_id: Optional[str] = None,
        name_exact: Optional[str] = None,
        name_contains: Optional[str] = None,
        file_type: Optional[str] = None,
        include_trashed: bool = False,
        max_results: int = 1000,
    ) -> List[dict]:
        clauses: List[str] = []
        if not include_trashed:
            clauses.append("trashed = false")
        if modified_after:
            clauses.append(f"modifiedTime > '{self._escape_q(modified_after)}'")
        if modified_before:
            clauses.append(f"modifiedTime < '{self._escape_q(modified_before)}'")
        if parent_id:
            clauses.append(f"'{self._escape_q(parent_id)}' in parents")
        if name_exact:
            clauses.append(f"name = '{self._escape_q(name_exact)}'")
        if name_contains:
            clauses.append(f"name contains '{self._escape_q(name_contains)}'")
        if file_type:
            mime = _SEARCH_TYPE_MIMES.get(file_type.lower(), file_type)
            clauses.append(f"mimeType = '{self._escape_q(mime)}'")
        q = " and ".join(clauses) if clauses else "trashed = false"

        target_max = 1000 if max_results <= 0 else int(max_results)
        collected: List[dict] = []
        page_token: Optional[str] = None
        while len(collected) < target_max:
            page_size = min(1000, target_max - len(collected))

            def _call(pt=page_token, ps=page_size):
                return (
                    self._service()
                    .files()
                    .list(
                        q=q,
                        orderBy="modifiedTime desc",
                        pageSize=ps,
                        pageToken=pt,
                        fields=_LS_FIELDS,
                        supportsAllDrives=True,
                        includeItemsFromAllDrives=True,
                    )
                    .execute()
                )

            res = self._exec(_call, "search") or {}
            collected.extend(res.get("files") or [])
            page_token = res.get("nextPageToken")
            if not page_token:
                break
        return collected[:target_max]

    def get_start_page_token(self) -> str:
        """Lấy mốc `changes` hiện tại của Drive (dùng làm điểm bắt đầu theo dõi biến động tăng cường)."""
        if self._service_factory is None:
            def _call():
                return self._rest_get_json("/drive/v3/changes/startPageToken", {"supportsAllDrives": "true"})
        else:
            def _call():
                return self._service().changes().getStartPageToken(supportsAllDrives=True).execute()

        res = self._exec(_call, "changes.getStartPageToken") or {}
        return str(res.get("startPageToken") or "")

    def list_changes(self, page_token: str, max_pages: int = 50) -> Tuple[List[dict], str]:
        """
        Liệt kê biến động kể từ `page_token` bằng Drive Changes API (chính xác, không bị trần 500 kết quả như `search`).
        Trả về `(changes, next_start_page_token)`; mỗi phần tử có `id`, `removed`, và các trường tệp (nếu còn tồn tại).
        """
        changes: List[dict] = []
        token: Optional[str] = page_token
        new_start = page_token
        pages = 0
        while token and pages < max_pages:
            pages += 1

            def _call(pt=token):
                return (
                    self._service()
                    .changes()
                    .list(
                        pageToken=pt,
                        pageSize=1000,
                        fields="nextPageToken, newStartPageToken, changes(fileId, removed, file(id, name, mimeType, size, modifiedTime, parents, trashed))",
                        supportsAllDrives=True,
                        includeItemsFromAllDrives=True,
                        includeRemoved=True,
                    )
                    .execute()
                )

            res = self._exec(_call, "changes.list") or {}
            for ch in res.get("changes") or []:
                f = dict(ch.get("file") or {})
                fid = ch.get("fileId") or f.get("id") or ""
                if not fid:
                    continue
                f["id"] = fid
                f["removed"] = bool(ch.get("removed") or f.get("trashed"))
                changes.append(f)
            if res.get("newStartPageToken"):
                new_start = str(res["newStartPageToken"])
                break
            token = res.get("nextPageToken")
            if token:
                new_start = str(token)
        else:
            if token:
                raise DriveError("Quá nhiều trang biến động — cần quét toàn kho.")
        return changes, new_start

    def info(self, file_id: str) -> dict:
        if self._service_factory is None:
            safe_id = urllib.parse.quote(file_id, safe="")

            def _call():
                return self._rest_get_json(
                    f"/drive/v3/files/{safe_id}",
                    {"fields": _INFO_FIELDS, "supportsAllDrives": "true"},
                )
        else:
            def _call():
                return self._service().files().get(fileId=file_id, fields=_INFO_FIELDS, supportsAllDrives=True).execute()

        return self._exec(_call, "info") or {}

    def capabilities(self, file_id: str, fields: str = "canMoveItemOutOfDrive,canEdit,canTrash") -> dict:
        def _call():
            return (
                self._service()
                .files()
                .get(fileId=file_id, fields="capabilities", supportsAllDrives=True)
                .execute()
            )

        res = self._exec(_call, "capabilities") or {}
        caps = res.get("capabilities") or {}
        if fields:
            wanted = {f.strip() for f in fields.split(",") if f.strip()}
            return {k: v for k, v in caps.items() if k in wanted}
        return dict(caps)

    def download(self, file_id: str, out: Path) -> Path:
        out_p = Path(out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        if self._service_factory is None:
            _, _, _, _, (_, MediaIoBaseDownload) = _require_google_api()
        else:
            MediaIoBaseDownload = None

        def _call():
            req = self._service().files().get_media(fileId=file_id, supportsAllDrives=True)
            if MediaIoBaseDownload is None:
                data = req.execute()
                out_p.write_bytes(data if isinstance(data, (bytes, bytearray)) else bytes(data))
                return
            with open(out_p, "wb") as fh:
                downloader = MediaIoBaseDownload(fh, req)
                done = False
                while not done:
                    _, done = downloader.next_chunk()

        self._exec(_call, "download")
        return out_p

    def export(self, file_id: str, out: Path, fmt: str) -> Path:
        out_p = Path(out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        mime = _EXPORT_MIMES.get(fmt.lower(), fmt)

        def _call():
            data = self._service().files().export(fileId=file_id, mimeType=mime).execute()
            if isinstance(data, str):
                out_p.write_text(data, encoding="utf-8")
            elif isinstance(data, (bytes, bytearray)):
                out_p.write_bytes(bytes(data))
            elif isinstance(data, io.BytesIO):
                out_p.write_bytes(data.getvalue())
            else:
                out_p.write_bytes(bytes(data))

        self._exec(_call, "export")
        return out_p

    def find_child(self, parent_id: str, name: str, folder_only: bool = False) -> Optional[dict]:
        target = nfc(name)
        for it in self.ls(parent_id):
            if nfc(it.get("name", "")) == target and (not folder_only or it.get("mimeType") == FOLDER_MIME):
                return it
        return None

    def mkdir(self, name: str, parent_id: str) -> str:
        body = {"name": name, "mimeType": FOLDER_MIME, "parents": [parent_id]}

        def _call():
            return self._service().files().create(body=body, fields="id", supportsAllDrives=True).execute()

        res = self._exec(_call, "mkdir") or {}
        fid = res.get("id", "")
        if not fid:
            raise DriveError(f"Không xác định được ID thư mục vừa tạo: {name}")
        return fid

    def ensure_folder(self, name: str, parent_id: str) -> str:
        found = self.find_child(parent_id, name, folder_only=True)
        return found["id"] if found else self.mkdir(name, parent_id)

    def upload(self, local: Path, parent_id: str, mime_type: Optional[str] = None) -> str:
        local_p = Path(local)
        guessed, _ = mimetypes.guess_type(str(local_p))
        use_mime = mime_type or guessed or "application/octet-stream"
        body: Dict[str, Any] = {"name": local_p.name, "parents": [parent_id]}
        if mime_type:
            body["mimeType"] = mime_type

        if self._service_factory is None:
            _, _, _, _, (MediaFileUpload, _) = _require_google_api()
            media = MediaFileUpload(str(local_p), mimetype=use_mime, resumable=True)
        else:
            media = str(local_p)

        def _call():
            return (
                self._service()
                .files()
                .create(body=body, media_body=media, fields="id", supportsAllDrives=True)
                .execute()
            )

        res = self._exec(_call, "upload") or {}
        return str(res.get("id", ""))

    def update(self, file_id: str, local: Path, mime_type: Optional[str] = None) -> None:
        local_p = Path(local)
        guessed, _ = mimetypes.guess_type(str(local_p))
        use_mime = mime_type or guessed or "application/octet-stream"
        body: Dict[str, Any] = {}
        if mime_type:
            body["mimeType"] = mime_type

        if self._service_factory is None:
            _, _, _, _, (MediaFileUpload, _) = _require_google_api()
            media = MediaFileUpload(str(local_p), mimetype=use_mime, resumable=True)
        else:
            media = str(local_p)

        def _call():
            return (
                self._service()
                .files()
                .update(fileId=file_id, body=body, media_body=media, fields="id", supportsAllDrives=True)
                .execute()
            )

        self._exec(_call, "update")

    def rename(self, file_id: str, new_name: str) -> None:
        def _call():
            return (
                self._service()
                .files()
                .update(fileId=file_id, body={"name": new_name}, fields="id, name", supportsAllDrives=True)
                .execute()
            )

        self._exec(_call, "rename")

    def move(self, file_id: str, new_parent_id: str) -> None:
        meta = self.info(file_id)
        prev_parents = ",".join(meta.get("parents") or [])

        def _call():
            return (
                self._service()
                .files()
                .update(
                    fileId=file_id,
                    addParents=new_parent_id,
                    removeParents=prev_parents,
                    fields="id, parents",
                    supportsAllDrives=True,
                )
                .execute()
            )

        self._exec(_call, "move")

    def copy(self, file_id: str, new_name: str, parent_id: Optional[str] = None) -> str:
        body: Dict[str, Any] = {"name": new_name}
        if parent_id:
            body["parents"] = [parent_id]

        def _call():
            return self._service().files().copy(fileId=file_id, body=body, fields="id", supportsAllDrives=True).execute()

        res = self._exec(_call, "copy") or {}
        return str(res.get("id", ""))

    def create_shortcut(self, target_id: str, parent_id: str, shortcut_name: Optional[str] = None) -> str:
        name = shortcut_name
        if not name:
            meta = self.info(target_id)
            name = meta.get("name") or target_id
        body = {
            "name": name,
            "mimeType": SHORTCUT_MIME,
            "parents": [parent_id],
            "shortcutDetails": {"targetId": target_id},
        }

        def _call():
            return self._service().files().create(body=body, fields="id", supportsAllDrives=True).execute()

        res = self._exec(_call, "create_shortcut") or {}
        return str(res.get("id", ""))

    def batch_rename(self, items: List[Tuple[str, str]], workers: int = 8) -> List[Tuple[str, bool, str]]:
        if not items:
            return []

        def _one(pair: Tuple[str, str]) -> Tuple[str, bool, str]:
            fid, nm = pair
            try:
                self.rename(fid, nm)
                return fid, True, ""
            except DriveError as exc:
                return fid, False, str(exc)

        with cf.ThreadPoolExecutor(max_workers=max(1, min(workers, len(items)))) as pool:
            return list(pool.map(_one, items))

    def batch_move(self, items: List[Tuple[str, str]], workers: int = 8) -> List[Tuple[str, bool, str]]:
        if not items:
            return []

        def _one(pair: Tuple[str, str]) -> Tuple[str, bool, str]:
            fid, dest = pair
            try:
                self.move(fid, dest)
                return fid, True, ""
            except DriveError as exc:
                return fid, False, str(exc)

        with cf.ThreadPoolExecutor(max_workers=max(1, min(workers, len(items)))) as pool:
            return list(pool.map(_one, items))

    def batch_copy(
        self,
        items: List[Tuple[str, str, str]],
        workers: int = 8,
    ) -> List[Tuple[str, str, bool, str]]:
        if not items:
            return []

        def _one(triple: Tuple[str, str, str]) -> Tuple[str, str, bool, str]:
            src_id, new_name, dest_id = triple
            try:
                new_id = self.copy(src_id, new_name, dest_id)
                return src_id, new_id, True, ""
            except DriveError as exc:
                return src_id, "", False, str(exc)

        with cf.ThreadPoolExecutor(max_workers=max(1, min(workers, len(items)))) as pool:
            return list(pool.map(_one, items))
