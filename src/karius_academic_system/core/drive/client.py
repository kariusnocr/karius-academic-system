"""Google Drive API v3 OAuth2 authentication, retry/backoff, and core read/list/download/export client."""

from __future__ import annotations

import base64
import concurrent.futures as cf
import contextlib
import gzip
import hashlib
import html
import http.client
import http.server
import io
import json
import os
import secrets
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from karius_academic_system.core.config import FOLDER_MIME, oauth_credentials_path, oauth_token_path
from karius_academic_system.core.drive.mutations import DriveMutationsMixin
from karius_academic_system.core.drive.sync_delta import DriveSyncDeltaMixin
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
    "csv": "text/csv", "tsv": "text/tab-separated-values",
    "txt": "text/plain", "md": "text/markdown", "html": "text/html",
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
        raise DriveError('Thiếu thư viện Google Drive API OAuth 2.0. Cài bằng: pip install "karius-academic-system[drive-api]"') from exc
    return Credentials, Request, InstalledAppFlow, build, (MediaFileUpload, MediaIoBaseDownload)


def inspect_oauth_credentials(credentials_file: Optional[Path] = None) -> Dict[str, Any]:
    cpath = Path(credentials_file).expanduser() if credentials_file else oauth_credentials_path()
    out: Dict[str, Any] = {
        "exists": cpath.is_file(), "path": str(cpath), "client_kind": "unknown", "client_id": "",
        "client_secret": "", "has_client_secret": False, "auth_uri": GOOGLE_AUTH_URI_DEFAULT,
        "token_uri": GOOGLE_TOKEN_URI_DEFAULT, "redirect_uris": [],
    }
    if not cpath.is_file():
        return out
    try:
        parsed = json.loads(cpath.read_text(encoding="utf-8"))
    except Exception:
        return out
    is_inst = isinstance(parsed, dict) and isinstance(parsed.get("installed"), dict)
    blk = parsed.get("installed") if is_inst else (parsed.get("web") if isinstance(parsed, dict) else None)
    if isinstance(blk, dict):
        secret = str(blk.get("client_secret") or "").strip()
        out.update(
            client_kind=("desktop" if secret else "android_native") if is_inst else "web",
            client_id=str(blk.get("client_id") or "").strip(), client_secret=secret, has_client_secret=bool(secret),
            auth_uri=str(blk.get("auth_uri") or GOOGLE_AUTH_URI_DEFAULT).strip(),
            token_uri=str(blk.get("token_uri") or GOOGLE_TOKEN_URI_DEFAULT).strip(),
            redirect_uris=[str(u) for u in (blk.get("redirect_uris") or [])],
        )
    return out


def build_pkce_pair() -> Tuple[str, str]:
    verifier = secrets.token_urlsafe(64)[:96]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
    return verifier, challenge


def build_android_custom_scheme_auth_session(
    credentials_file: Optional[Path] = None, *, redirect_uri: str = ANDROID_OAUTH_REDIRECT_URI
) -> Dict[str, str]:
    info = inspect_oauth_credentials(credentials_file)
    if not info["exists"] or not info["client_id"]:
        raise DriveError("Chưa có tệp `credentials.json` hợp lệ để khởi chạy OAuth.")
    verifier, challenge = build_pkce_pair()
    state = secrets.token_urlsafe(24)
    params = urllib.parse.urlencode({
        "client_id": info["client_id"], "redirect_uri": redirect_uri, "response_type": "code",
        "scope": " ".join(DRIVE_SCOPES), "access_type": "offline", "include_granted_scopes": "true",
        "prompt": "consent", "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
    })
    auth_base = str(info["auth_uri"] or GOOGLE_AUTH_URI_DEFAULT)
    return {
        "auth_url": f"{auth_base}{'&' if '?' in auth_base else '?'}{params}", "state": state,
        "code_verifier": verifier, "redirect_uri": redirect_uri, "client_id": info["client_id"],
        "client_secret": info["client_secret"], "token_uri": str(info["token_uri"] or GOOGLE_TOKEN_URI_DEFAULT),
        "client_kind": str(info["client_kind"]),
    }


def _resolve_ca_bundle() -> Optional[str]:
    for key in ("SSL_CERT_FILE", "HTTPLIB2_CA_CERTS", "REQUESTS_CA_BUNDLE"):
        if (val := (os.environ.get(key) or "").strip()) and os.path.isfile(val):
            return val
    try:
        import certifi  # type: ignore

        return ca if (ca := certifi.where()) and os.path.isfile(ca) else None
    except Exception:
        return None


def _build_ssl_context() -> ssl.SSLContext:
    try:
        return ssl.create_default_context(cafile=ca) if (ca := _resolve_ca_bundle()) else ssl.create_default_context()
    except Exception:
        return ssl.create_default_context()


def _parse_expiry(raw: Any) -> Optional[datetime]:
    if isinstance(raw, datetime):
        return raw.astimezone(UTC).replace(tzinfo=None) if raw.tzinfo is not None else raw
    try:
        txt = str(raw or "").strip()
        dt = datetime.fromisoformat(txt.replace("Z", "+00:00")) if txt else None
        return (dt.astimezone(UTC).replace(tzinfo=None) if dt.tzinfo is not None else dt) if dt else None
    except ValueError:
        return None


def _expires_in_to_dt(raw: Any) -> Optional[datetime]:
    try:
        return None if raw is None else datetime.now(UTC).replace(tzinfo=None) + timedelta(seconds=max(60, int(float(raw)) - 30))
    except (TypeError, ValueError):
        return None


def _save_credentials_to_file(creds: Any, token_file: Path) -> Path:
    tpath = Path(token_file).expanduser()
    tpath.parent.mkdir(parents=True, exist_ok=True)
    exp, scopes_val = getattr(creds, "expiry", None), getattr(creds, "scopes", None)
    payload: Dict[str, Any] = {
        "token": str(getattr(creds, "token", None) or ""),
        "refresh_token": str(getattr(creds, "refresh_token", None) or "").strip() or None,
        "token_uri": str(getattr(creds, "token_uri", None) or GOOGLE_TOKEN_URI_DEFAULT),
        "client_id": str(getattr(creds, "client_id", None) or ""),
        "client_secret": str(getattr(creds, "client_secret", None) or "").strip(),
        "scopes": [str(s) for s in scopes_val] if scopes_val else list(DRIVE_SCOPES),
        "universe_domain": str(getattr(creds, "universe_domain", None) or "googleapis.com"),
        "account": str(getattr(creds, "account", None) or ""),
    }
    if isinstance(exp, datetime):
        payload["expiry"] = (exp.astimezone(UTC) if exp.tzinfo is not None else exp.replace(tzinfo=UTC)).strftime("%Y-%m-%dT%H:%M:%SZ")
    elif isinstance(exp, str) and exp.strip():
        payload["expiry"] = exp.strip()
    tpath.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    with contextlib.suppress(OSError):
        tpath.chmod(0o600)
    return tpath


def _post_oauth_form(token_uri: str, form: Dict[str, str], err_prefix: str) -> Dict[str, Any]:
    req = urllib.request.Request(
        token_uri or GOOGLE_TOKEN_URI_DEFAULT, data=urllib.parse.urlencode(form).encode("utf-8"),
        headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"}, method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=25, context=_build_ssl_context()) as resp:
            return dict(json.loads(resp.read().decode("utf-8")))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:400] if hasattr(exc, "read") else ""
        raise DriveError(f"{err_prefix} (HTTP {exc.code}): {body or exc.reason}") from exc
    except Exception as exc:
        raise DriveError(f"{err_prefix}: {exc}") from exc


def _refresh_public_oauth_token(creds: Any, token_file: Optional[Path] = None) -> None:
    rt, cid = str(getattr(creds, "refresh_token", None) or "").strip(), str(getattr(creds, "client_id", None) or "").strip()
    if not rt or not cid:
        raise DriveError("Token Google Drive thiếu `refresh_token` hoặc `client_id` để làm mới.")
    tok = _post_oauth_form(str(getattr(creds, "token_uri", None) or GOOGLE_TOKEN_URI_DEFAULT).strip(),
                           {"grant_type": "refresh_token", "client_id": cid, "refresh_token": rt}, "Google từ chối làm mới token OAuth")
    if not (new_tok := str(tok.get("access_token") or "").strip()):
        raise DriveError(f"Phản hồi làm mới token thiếu `access_token`: {tok}")
    creds.token = new_tok
    if str(tok.get("refresh_token") or "").strip():
        creds._refresh_token = str(tok["refresh_token"]).strip()
    if (exp_dt := _expires_in_to_dt(tok.get("expires_in"))) is not None:
        creds.expiry = exp_dt
    if token_file is not None:
        _save_credentials_to_file(creds, token_file)


def _build_managed_credentials(
    CredentialsCls: Any, *, token: Optional[str], refresh_token: Optional[str], token_uri: str,
    client_id: Optional[str], client_secret: Optional[str], scopes: Sequence[str],
    expiry: Optional[datetime] = None, token_file: Optional[Path] = None,
) -> Any:
    kw = dict(token=token, refresh_token=refresh_token, token_uri=token_uri or GOOGLE_TOKEN_URI_DEFAULT,
              client_id=client_id, client_secret=(client_secret or "").strip() or None,
              scopes=list(scopes) if scopes else list(DRIVE_SCOPES))
    if isinstance(CredentialsCls, type):
        class _Managed(CredentialsCls):  # type: ignore[valid-type, misc]
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                super().__init__(*args, **kwargs)
                self._kas_token_file, self._kas_refresh_lock = token_file, threading.Lock()

            def refresh(self, request: Any) -> None:
                old = getattr(self, "token", None)
                with self._kas_refresh_lock:
                    if self.token and self.token != old and not getattr(self, "expired", False):
                        return
                    if not (getattr(self, "client_secret", None) or "").strip():
                        _refresh_public_oauth_token(self, token_file=self._kas_token_file)
                    else:
                        super().refresh(request)
                        if self._kas_token_file is not None:
                            _save_credentials_to_file(self, self._kas_token_file)

        creds = _Managed(**kw)
    else:
        creds = CredentialsCls(**kw)
    if expiry is not None:
        creds.expiry = expiry
    return creds


def _load_credentials_from_file(token_file: Path, scopes: Sequence[str] = DRIVE_SCOPES) -> Any:
    tpath = Path(token_file).expanduser()
    data = json.loads(tpath.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Tệp token.json không phải JSON object hợp lệ.")
    token = str(data.get("token") or data.get("access_token") or "").strip() or None
    refresh_token = str(data.get("refresh_token") or "").strip() or None
    if not token and not refresh_token:
        raise ValueError("Tệp token.json không chứa `token` hoặc `refresh_token`.")
    raw_sc = data.get("scopes")
    return _build_managed_credentials(
        _require_google_api()[0], token=token, refresh_token=refresh_token,
        token_uri=str(data.get("token_uri") or GOOGLE_TOKEN_URI_DEFAULT).strip(),
        client_id=str(data.get("client_id") or "").strip() or None,
        client_secret=str(data.get("client_secret") or "").strip() or None,
        scopes=[str(s) for s in raw_sc if str(s).strip()] if isinstance(raw_sc, list) and raw_sc else list(scopes),
        expiry=_parse_expiry(data.get("expiry")), token_file=tpath,
    )


def _refresh_credentials(creds: Any, token_file: Path, request: Any = None) -> None:
    if not (getattr(creds, "client_secret", None) or "").strip():
        _refresh_public_oauth_token(creds, token_file=token_file)
        return
    creds.refresh(request if request is not None else _require_google_api()[1]())
    _save_credentials_to_file(creds, token_file)


def exchange_oauth_code_for_token(
    *, code: str, redirect_uri: str, client_id: str, token_uri: str = GOOGLE_TOKEN_URI_DEFAULT,
    code_verifier: str = "", client_secret: str = "", token_file: Optional[Path] = None,
) -> Path:
    tpath = Path(token_file).expanduser() if token_file else oauth_token_path()
    tpath.parent.mkdir(parents=True, exist_ok=True)
    form = {"grant_type": "authorization_code", "code": code, "client_id": client_id, "redirect_uri": redirect_uri}
    if code_verifier:
        form["code_verifier"] = code_verifier
    if client_secret:
        form["client_secret"] = client_secret
    tok = _post_oauth_form(token_uri, form, "Google từ chối đổi mã xác thực OAuth")
    if not (access_token := str(tok.get("access_token") or "").strip()):
        raise DriveError(f"Phản hồi OAuth từ Google thiếu `access_token`: {tok}")
    creds = _build_managed_credentials(
        _require_google_api()[0], token=access_token, refresh_token=str(tok.get("refresh_token") or "").strip() or None,
        token_uri=token_uri or GOOGLE_TOKEN_URI_DEFAULT, client_id=client_id, client_secret=(client_secret or None),
        scopes=str(tok.get("scope") or "").split() or list(DRIVE_SCOPES), expiry=_expires_in_to_dt(tok.get("expires_in")), token_file=tpath,
    )
    return _save_credentials_to_file(creds, tpath)


def auth_status(token_file: Optional[Path] = None, credentials_file: Optional[Path] = None) -> Dict[str, Any]:
    tpath = Path(token_file) if token_file else oauth_token_path()
    cpath = Path(credentials_file) if credentials_file else oauth_credentials_path()
    cinfo = inspect_oauth_credentials(cpath)
    info: Dict[str, Any] = {
        "backend": "api", "libs_installed": is_google_api_installed(), "credentials_path": str(cpath),
        "credentials_exists": cpath.exists(), "client_kind": cinfo["client_kind"],
        "has_client_secret": cinfo["has_client_secret"], "token_path": str(tpath), "token_exists": tpath.exists(),
        "authenticated": False, "expired": False, "has_refresh_token": False,
    }
    if info["libs_installed"] and tpath.exists():
        try:
            creds = _load_credentials_from_file(tpath, DRIVE_SCOPES)
            info.update(expired=bool(creds.expired), has_refresh_token=bool(creds.refresh_token), authenticated=bool(creds.valid or (creds.expired and creds.refresh_token)))
        except Exception as exc:
            info["error"] = str(exc)
    return info


def _run_loopback_oauth_flow(
    flow: Any, *, redirect_host: str = "127.0.0.1", port: int = 0, open_browser: bool = True,
    on_auth_url: Optional[Callable[[str, bool], None]] = None, cancel_event: Optional[threading.Event] = None,
    timeout_seconds: float = 300.0,
) -> Any:
    result, done_ev, exp_state = {"code": "", "error": ""}, threading.Event(), [""]

    class _Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlsplit(self.path)
            if parsed.path == "/favicon.ico":
                self.send_response(204)
                self.end_headers()
                return
            qs = urllib.parse.parse_qs(parsed.query)
            err, code, state = (qs.get("error") or [""])[0].strip(), (qs.get("code") or [""])[0].strip(), (qs.get("state") or [""])[0].strip()
            ok = not err and bool(code) and (not exp_state[0] or state == exp_state[0])
            result["code" if ok else "error"] = code if ok else (err or ("state_mismatch" if code else "missing_code"))
            if ok or err or (exp_state[0] and state != exp_state[0]):
                done_ev.set()
            page = f"<!doctype html><html><body><h3>{html.escape('Google Drive authenticated.' if ok else result['error'])}</h3></body></html>".encode()
            self.send_response(200 if ok else 400)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)

        def log_message(self, format: str, *args: Any) -> None:
            return None

    srv = http.server.HTTPServer(("127.0.0.1", int(port or 0)), _Handler)
    srv.allow_reuse_address, srv.timeout = True, 0.5
    try:
        flow.redirect_uri = f"http://{redirect_host}:{int(srv.server_address[1])}/"
        auth_url, state = flow.authorization_url(access_type="offline", include_granted_scopes="true", prompt="consent")
        exp_state[0] = str(state or "")
        opened = bool(open_browser and webbrowser.open(auth_url, new=1, autoraise=True)) if open_browser else False
        if on_auth_url is not None:
            on_auth_url(auth_url, opened)
        elif not opened:
            print(f"Open URL to authenticate Google Drive:\n  {auth_url}", flush=True)
        deadline = time.monotonic() + max(5.0, float(timeout_seconds))
        while not done_ev.is_set():
            if cancel_event is not None and cancel_event.is_set():
                raise DriveError("Phiên đăng nhập Google Drive đã bị hủy.")
            if time.monotonic() >= deadline:
                raise DriveError("Quá thời gian chờ đăng nhập Google Drive.")
            srv.handle_request()
    finally:
        srv.server_close()
    if result["error"] or not result["code"]:
        raise DriveError(f"Xác thực Google Drive không thành công ({result['error'] or 'no_code'}).")
    os.environ.setdefault("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")
    flow.fetch_token(code=result["code"])
    return flow.credentials


def auth_login(
    credentials_file: Optional[Path] = None, token_file: Optional[Path] = None, port: int = 0, open_browser: bool = True,
    *, on_auth_url: Optional[Callable[[str, bool], None]] = None, cancel_event: Optional[threading.Event] = None,
    timeout_seconds: float = 300.0,
) -> Path:
    _, Request, InstalledAppFlow, _, _ = _require_google_api()
    cpath = Path(credentials_file).expanduser() if credentials_file else oauth_credentials_path()
    tpath = Path(token_file).expanduser() if token_file else oauth_token_path()
    tpath.parent.mkdir(parents=True, exist_ok=True)
    creds = None
    if tpath.exists():
        try:
            creds = _load_credentials_from_file(tpath, DRIVE_SCOPES)
            if creds.expired and creds.refresh_token:
                _refresh_credentials(creds, tpath, request=Request())
        except Exception:
            creds = None
    if not creds or not creds.valid:
        if not cpath.exists():
            raise DriveError(f"Không tìm thấy tệp OAuth Client Secrets tại `{cpath}`.")
        cinfo = inspect_oauth_credentials(cpath)
        host = "localhost" if (cinfo["client_kind"] == "web" and any("http://localhost" in u for u in cinfo["redirect_uris"])) else "127.0.0.1"
        creds = _run_loopback_oauth_flow(InstalledAppFlow.from_client_secrets_file(str(cpath), DRIVE_SCOPES), redirect_host=host, port=port, open_browser=open_browser, on_auth_url=on_auth_url, cancel_event=cancel_event, timeout_seconds=timeout_seconds)
    return _save_credentials_to_file(creds, tpath)


def auth_logout(token_file: Optional[Path] = None) -> bool:
    tpath = Path(token_file).expanduser() if token_file else oauth_token_path()
    if tpath.exists():
        tpath.unlink()
        return True
    return False


class GoogleDriveBaseClient:
    """Base Google Drive API v3 client: OAuth2, retry/backoff, and core read/list/download/export."""

    backend_name: str = "api"

    def __init__(
        self, token_file: Optional[Path] = None, credentials_file: Optional[Path] = None,
        retries: int = 4, rate_per_sec: float = 20.0, service_factory: Optional[Callable[[], Any]] = None,
    ) -> None:
        self.token_file = Path(token_file).expanduser() if token_file else oauth_token_path()
        self.credentials_file = Path(credentials_file).expanduser() if credentials_file else oauth_credentials_path()
        self.retries = max(1, int(retries))
        self.bucket = TokenBucket(rate_per_sec=rate_per_sec, burst=max(20.0, rate_per_sec * 2))
        self._service_factory, self._local, self._creds = service_factory, threading.local(), None
        self._token_mtime, self._cred_lock = -1.0, threading.Lock()
        self._ssl_ctx: Optional[ssl.SSLContext] = None
        self._pool: Optional[cf.ThreadPoolExecutor] = None
        self._pool_workers, self._pool_lock = 0, threading.Lock()

    def _close_https(self) -> None:
        if (conn := getattr(self._local, "https_conn", None)) is not None:
            conn.close()
            self._local.https_conn = None

    def close(self) -> None:
        with self._pool_lock:
            pool, self._pool, self._pool_workers = self._pool, None, 0
        if pool is not None:
            pool.shutdown(wait=False, cancel_futures=False)
        self._close_https()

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
                self._pool.shutdown(wait=False)
            self._pool, self._pool_workers = cf.ThreadPoolExecutor(max_workers=target, thread_name_prefix="kas-drive"), target
            return self._pool

    def _load_credentials(self, *, force_refresh: bool = False) -> Any:
        with self._cred_lock:
            if not self.token_file.exists():
                raise DriveError(f"Chưa đăng nhập Google Drive OAuth 2.0 (`{self.token_file}` chưa tồn tại).")
            cur_mtime = self.token_file.stat().st_mtime
            if not force_refresh and self._creds is not None and getattr(self._creds, "valid", False) and cur_mtime == self._token_mtime:
                return self._creds
            try:
                creds = _load_credentials_from_file(self.token_file, DRIVE_SCOPES)
            except Exception as exc:
                raise DriveError(f"Không thể đọc token Google Drive OAuth: {exc}") from exc
            if (force_refresh or creds.expired or not creds.valid) and creds.refresh_token:
                _refresh_credentials(creds, self.token_file, request=_require_google_api()[1]())
            if not creds.valid:
                raise DriveError("Token OAuth 2.0 đã hết hạn và không thể làm mới.")
            self._creds, self._token_mtime = creds, self.token_file.stat().st_mtime
            return creds

    def _rest_get_json(self, path: str, params: Dict[str, Any], *, timeout: float = 25.0) -> Dict[str, Any]:
        qs = urllib.parse.urlencode({k: str(v) for k, v in params.items() if v is not None and str(v) != ""})
        full_path, refreshed, reconnected = (f"{path}?{qs}" if qs else path), False, False
        while True:
            token = str(getattr(self._load_credentials(), "token", None) or "").strip()
            headers = {"Authorization": f"Bearer {token}", "Accept": "application/json", "Accept-Encoding": "gzip", "Connection": "keep-alive", "User-Agent": "KAS-Drive-API/1.0"}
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
                self._close_https()
                if reused and not reconnected:
                    reconnected = True
                    continue
                raise RuntimeError(f"HTTPS connection error: {exc}") from exc
            if str(resp.getheader("Connection") or "").lower() == "close":
                self._close_https()
            if "gzip" in str(resp.getheader("Content-Encoding") or "").lower() and raw:
                raw = gzip.decompress(raw)
            if resp.status == 401 and not refreshed:
                refreshed = True
                self._load_credentials(force_refresh=True)
                continue
            if resp.status >= 400:
                raise RuntimeError(f"HttpError {resp.status}: {raw.decode('utf-8', errors='replace')[:500] or resp.reason}")
            return dict(json.loads(raw.decode("utf-8"))) if raw else {}

    def _service(self) -> Any:
        if (svc := getattr(self._local, "service", None)) is not None:
            return svc
        if self._service_factory is not None:
            svc = self._service_factory()
        else:
            build, creds, authed_http = _require_google_api()[3], self._load_credentials(), None
            if ca_bundle := _resolve_ca_bundle():
                try:
                    import google_auth_httplib2  # type: ignore
                    import httplib2  # type: ignore

                    authed_http = google_auth_httplib2.AuthorizedHttp(creds, http=httplib2.Http(ca_certs=ca_bundle, timeout=30))
                except Exception:
                    authed_http = None
            svc = build("drive", "v3", http=authed_http, cache_discovery=False) if authed_http is not None else build("drive", "v3", credentials=creds, cache_discovery=False)
        self._local.service = svc
        return svc

    def _exec(self, fn: Callable[[], Any], op_name: str = "api") -> Any:
        last_err, refreshed_once = "", False
        for attempt in range(self.retries):
            self.bucket.acquire()
            try:
                return fn()
            except Exception as exc:
                last_err, low = str(exc), str(exc).lower()
                if not refreshed_once and self._service_factory is None and any(t in low for t in ("401", "invalid credentials", "unauthorized")):
                    refreshed_once = True
                    self._load_credentials(force_refresh=True)
                    self._local.service = None
                    continue
                if any(k.lower() in low for k in RETRYABLE_ERRORS):
                    time.sleep(min(20, 1.2 * (2 ** attempt)))
                    continue
                raise DriveError(f"Lỗi Google Drive API ({op_name}): {last_err[:800]}") from exc
        raise DriveError(f"Lỗi Google Drive API ({op_name}) sau {self.retries} lần thử: {last_err[:800]}")

    def _ls_query(self, q: str, op_name: str = "ls") -> List[dict]:
        out: List[dict] = []
        page_token: Optional[str] = None
        while True:
            pt = page_token
            if self._service_factory is None:
                def _call(token: Optional[str] = pt) -> Any:
                    return self._rest_get_json("/drive/v3/files", {"q": q, "pageSize": 1000, "pageToken": token, "fields": _LS_FIELDS, "supportsAllDrives": "true", "includeItemsFromAllDrives": "true"})
            else:
                def _call(token: Optional[str] = pt) -> Any:
                    return self._service().files().list(q=q, pageSize=1000, pageToken=token, fields=_LS_FIELDS, supportsAllDrives=True, includeItemsFromAllDrives=True).execute()
            res = self._exec(_call, op_name) or {}
            out.extend(res.get("files") or [])
            if not (page_token := res.get("nextPageToken")):
                break
        return out

    def ls(self, folder_id: str) -> List[dict]:
        esc = folder_id.replace("\\", "\\\\").replace("'", "\\'")
        return self._ls_query(f"'{esc}' in parents and trashed = false", "ls")

    def info(self, file_id: str) -> dict:
        if self._service_factory is None:
            safe_id = urllib.parse.quote(file_id, safe="")
            return self._exec(lambda: self._rest_get_json(f"/drive/v3/files/{safe_id}", {"fields": _INFO_FIELDS, "supportsAllDrives": "true"}), "info") or {}
        return self._exec(lambda: self._service().files().get(fileId=file_id, fields=_INFO_FIELDS, supportsAllDrives=True).execute(), "info") or {}

    def capabilities(self, file_id: str, fields: str = "canMoveItemOutOfDrive,canEdit,canTrash") -> dict:
        caps = (self._exec(lambda: self._service().files().get(fileId=file_id, fields="capabilities", supportsAllDrives=True).execute(), "capabilities") or {}).get("capabilities") or {}
        return {k: v for k, v in caps.items() if k in {f.strip() for f in fields.split(",") if f.strip()}} if fields else dict(caps)

    def download(self, file_id: str, out: Path) -> Path:
        out_p = Path(out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        media_dl = _require_google_api()[4][1] if self._service_factory is None else None

        def _call() -> None:
            req = self._service().files().get_media(fileId=file_id, supportsAllDrives=True)
            if media_dl is None:
                data = req.execute()
                out_p.write_bytes(data if isinstance(data, (bytes, bytearray)) else bytes(data))
                return
            with open(out_p, "wb") as fh:
                downloader, done = media_dl(fh, req), False
                while not done:
                    _, done = downloader.next_chunk()

        self._exec(_call, "download")
        return out_p

    def export(self, file_id: str, out: Path, fmt: str) -> Path:
        out_p = Path(out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        mime = _EXPORT_MIMES.get(fmt.lower(), fmt)

        def _call() -> None:
            data = self._service().files().export(fileId=file_id, mimeType=mime).execute()
            out_p.write_text(data, encoding="utf-8") if isinstance(data, str) else out_p.write_bytes(data.getvalue() if isinstance(data, io.BytesIO) else bytes(data))

        self._exec(_call, "export")
        return out_p

    def find_child(self, parent_id: str, name: str, folder_only: bool = False) -> Optional[dict]:
        target = nfc(name)
        return next((it for it in self.ls(parent_id) if nfc(it.get("name", "")) == target and (not folder_only or it.get("mimeType") == FOLDER_MIME)), None)


class GoogleDriveAPIClient(DriveMutationsMixin, DriveSyncDeltaMixin, GoogleDriveBaseClient):
    """Unified Google Drive API v3 client implementing 100% of `DriveProtocol`."""


__all__ = [
    "ANDROID_OAUTH_REDIRECT_URI", "DRIVE_SCOPES", "GOOGLE_AUTH_URI_DEFAULT", "GOOGLE_TOKEN_URI_DEFAULT",
    "GoogleDriveAPIClient", "GoogleDriveBaseClient", "auth_login", "auth_logout", "auth_status",
    "build_android_custom_scheme_auth_session", "build_pkce_pair", "exchange_oauth_code_for_token",
    "inspect_oauth_credentials", "is_google_api_installed",
]
