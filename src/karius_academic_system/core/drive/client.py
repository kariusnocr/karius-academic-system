"""Google Drive API v3 OAuth2 authentication, retry/backoff, and core read/list/download/export client."""

from __future__ import annotations

import concurrent.futures as cf
import gzip
import http.client
import io
import json
import ssl
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from karius_academic_system.core.config import FOLDER_MIME, oauth_credentials_path, oauth_token_path
from karius_academic_system.core.drive._helpers import (
    ANDROID_OAUTH_REDIRECT_URI,
    DRIVE_SCOPES,
    GOOGLE_AUTH_URI_DEFAULT,
    GOOGLE_TOKEN_URI_DEFAULT,
    _build_managed_credentials,
    _build_ssl_context,
    _expires_in_to_dt,
    _load_credentials_from_file,
    _parse_expiry,
    _post_oauth_form,
    _refresh_credentials,
    _refresh_public_oauth_token,
    _require_google_api,
    _resolve_ca_bundle,
    _run_loopback_oauth_flow,
    _save_credentials_to_file,
    auth_login,
    auth_logout,
    auth_status,
    build_android_custom_scheme_auth_session,
    build_pkce_pair,
    exchange_oauth_code_for_token,
    inspect_oauth_credentials,
    is_google_api_installed,
)
from karius_academic_system.core.drive.mutations import DriveMutationsMixin
from karius_academic_system.core.drive.sync_delta import DriveSyncDeltaMixin
from karius_academic_system.core.drive_base import RETRYABLE_ERRORS, DriveError, TokenBucket
from karius_academic_system.core.utils import nfc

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
    "GoogleDriveAPIClient", "GoogleDriveBaseClient", "_build_managed_credentials", "_build_ssl_context",
    "_expires_in_to_dt", "_load_credentials_from_file", "_parse_expiry", "_post_oauth_form",
    "_refresh_credentials", "_refresh_public_oauth_token", "_require_google_api", "_resolve_ca_bundle",
    "_run_loopback_oauth_flow", "_save_credentials_to_file", "auth_login", "auth_logout", "auth_status",
    "build_android_custom_scheme_auth_session", "build_pkce_pair", "exchange_oauth_code_for_token",
    "inspect_oauth_credentials", "is_google_api_installed",
]
