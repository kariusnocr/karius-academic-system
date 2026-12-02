"""Quản lý Tài khoản Đăng nhập Phần mềm (Local Auth & App Lock) và Kết nối Dịch vụ Bên thứ 3 (Google Drive, GitHub, AI, Webhook/Connector)."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import shutil
import sqlite3
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from karius_academic_system import APP_SHORT, __version__
from karius_academic_system.core import config as _cfg
from karius_academic_system.core.drive_api import (
    ANDROID_OAUTH_REDIRECT_URI,
    auth_login,
    auth_logout,
    auth_status,
    build_android_custom_scheme_auth_session,
    exchange_oauth_code_for_token,
    inspect_oauth_credentials,
)
from karius_academic_system.core.utils import now_utc_iso

_PBKDF2_ITERATIONS = 200_000
_SESSION_TTL_SECONDS = 7 * 24 * 3600
_LAN_DEVICE_TTL_SECONDS = 30 * 24 * 3600
_LAN_PIN_TTL_SECONDS = 600
_RATE_LIMIT_MAX_FAILS = 5
_RATE_LIMIT_WINDOW_SECONDS = 300

_SESSIONS_LOCK = threading.Lock()
_RATE_LIMIT_LOCK = threading.Lock()
_RATE_LIMIT_BUCKETS: Dict[Tuple[str, str], List[float]] = {}
_LAN_PIN_LOCK = threading.Lock()
_LAN_PIN_STATE: Dict[str, Any] = {
    "pin": "",
    "created_at": 0.0,
    "expires_at": 0.0,
    "config_dir": "",
}

_GOOGLE_OAUTH_LOCK = threading.Lock()
_GOOGLE_OAUTH_CANCEL_EVENT: Optional[threading.Event] = None
_PENDING_ANDROID_OAUTH: Optional[Dict[str, str]] = None
_GOOGLE_OAUTH_STATE: Dict[str, Any] = {
    "status": "idle",
    "message": "",
    "auth_url": "",
    "flow_mode": "",
    "client_kind": "",
    "redirect_uri": "",
    "browser_opened": False,
    "started_utc": "",
    "finished_utc": "",
}


def account_path() -> Path:
    return _cfg.user_config_dir() / "account.json"


def sessions_db_path() -> Path:
    return _cfg.user_config_dir() / "sessions.db"


def integrations_path() -> Path:
    return _cfg.user_config_dir() / "integrations.json"


def _write_secret_json(path: Path, payload: Dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    tmp.replace(path)
    return path


def _read_json_dict(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


def _mask_secret(secret: str) -> str:
    s = (secret or "").strip()
    if len(s) > 8:
        return f"{s[:4]}***{s[-4:]}"
    return "***" if s else ""


def _hash_token(token: str) -> str:
    return hashlib.sha256((token or "").encode("utf-8")).hexdigest()


def _open_sessions_db() -> sqlite3.Connection:
    p = sessions_db_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    is_new = not p.exists()
    conn = sqlite3.connect(str(p), timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS sessions (
            token_hash TEXT PRIMARY KEY,
            device_id TEXT NOT NULL,
            username TEXT NOT NULL,
            scope TEXT NOT NULL DEFAULT 'app',
            device_name TEXT NOT NULL DEFAULT '',
            client_ip TEXT NOT NULL DEFAULT '',
            created_at REAL NOT NULL,
            expires_at REAL NOT NULL,
            last_seen_at REAL NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_scope ON sessions(scope)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_exp ON sessions(expires_at)")
    conn.commit()
    if is_new:
        try:
            os.chmod(p, 0o600)
        except OSError:
            pass
    return conn


def _hash_password(password: str, salt_hex: Optional[str] = None) -> Tuple[str, str]:
    salt = bytes.fromhex(salt_hex) if salt_hex else secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ITERATIONS)
    return salt.hex(), dk.hex()


def _verify_password(password: str, salt_hex: str, expected_hash: str) -> bool:
    if not salt_hex or not expected_hash:
        return False
    _, actual = _hash_password(password, salt_hex=salt_hex)
    return hmac.compare_digest(actual, expected_hash)


def _public_account_view(acc: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if not acc or not acc.get("username"):
        return None
    return {
        "username": acc.get("username", ""),
        "display_name": acc.get("display_name") or acc.get("username", ""),
        "email": acc.get("email", ""),
        "require_login": bool(acc.get("require_login", False)),
        "created_utc": acc.get("created_utc", ""),
        "last_login_utc": acc.get("last_login_utc", ""),
    }


def load_account() -> Dict[str, Any]:
    return _read_json_dict(account_path())


def has_account() -> bool:
    acc = load_account()
    return bool(acc.get("username") and acc.get("password_hash"))


def is_app_lock_enabled() -> bool:
    acc = load_account()
    return bool(acc.get("username") and acc.get("password_hash") and acc.get("require_login"))


def is_loopback_client(client_ip: str) -> bool:
    """Trả `True` nếu địa chỉ máy khách thuộc loopback cục bộ (`127.0.0.1`, `::1`, `testclient`)."""
    raw = (client_ip or "").strip().lower()
    if not raw or raw in {"localhost", "testclient"}:
        return True
    if raw.startswith("::ffff:"):
        raw = raw[len("::ffff:") :]
    if "%" in raw:
        raw = raw.split("%", 1)[0]
    try:
        return ipaddress.ip_address(raw).is_loopback
    except ValueError:
        return False


def check_rate_limit(scope: str, client_key: str) -> Tuple[bool, int]:
    """Kiểm tra giới hạn tốc độ thử sai (`5 lần / 300s`). Trả `(allowed, retry_after_sec)`."""
    now = time.monotonic()
    key = (scope, (client_key or "local").strip().lower())
    with _RATE_LIMIT_LOCK:
        hits = [ts for ts in _RATE_LIMIT_BUCKETS.get(key, []) if now - ts < _RATE_LIMIT_WINDOW_SECONDS]
        if hits:
            _RATE_LIMIT_BUCKETS[key] = hits
        else:
            _RATE_LIMIT_BUCKETS.pop(key, None)
        if len(hits) >= _RATE_LIMIT_MAX_FAILS:
            retry_after = max(1, int(_RATE_LIMIT_WINDOW_SECONDS - (now - hits[0])))
            return False, retry_after
        return True, 0


def record_auth_failure(scope: str, client_key: str) -> None:
    now = time.monotonic()
    key = (scope, (client_key or "local").strip().lower())
    with _RATE_LIMIT_LOCK:
        hits = [ts for ts in _RATE_LIMIT_BUCKETS.get(key, []) if now - ts < _RATE_LIMIT_WINDOW_SECONDS]
        hits.append(now)
        _RATE_LIMIT_BUCKETS[key] = hits


def clear_rate_limit(scope: str, client_key: str) -> None:
    key = (scope, (client_key or "local").strip().lower())
    with _RATE_LIMIT_LOCK:
        _RATE_LIMIT_BUCKETS.pop(key, None)


def reset_rate_limits() -> None:
    with _RATE_LIMIT_LOCK:
        _RATE_LIMIT_BUCKETS.clear()


def create_session(
    username: str,
    *,
    scope: str = "app",
    device_name: str = "",
    client_ip: str = "",
    ttl_seconds: Optional[int] = None,
) -> str:
    token = secrets.token_urlsafe(32)
    token_hash = _hash_token(token)
    device_id = secrets.token_hex(6)
    now = time.time()
    ttl = int(ttl_seconds if ttl_seconds is not None else (_LAN_DEVICE_TTL_SECONDS if scope == "lan_device" else _SESSION_TTL_SECONDS))
    with _SESSIONS_LOCK:
        conn = _open_sessions_db()
        try:
            conn.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))
            conn.execute(
                """
                INSERT INTO sessions(token_hash, device_id, username, scope, device_name, client_ip, created_at, expires_at, last_seen_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (token_hash, device_id, username, scope, device_name.strip()[:80], client_ip.strip()[:64], now, now + ttl, now),
            )
            conn.commit()
        finally:
            conn.close()
    return token


def verify_session(token: Optional[str], *, expected_scope: Optional[str] = "app") -> Optional[Dict[str, Any]]:
    if not token:
        return None
    token_hash = _hash_token(token)
    now = time.time()
    with _SESSIONS_LOCK:
        if not sessions_db_path().exists():
            return None
        conn = _open_sessions_db()
        try:
            row = conn.execute("SELECT * FROM sessions WHERE token_hash = ?", (token_hash,)).fetchone()
            if not row:
                return None
            if float(row["expires_at"]) < now:
                conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))
                conn.commit()
                return None
            if expected_scope and str(row["scope"]) != expected_scope:
                return None
            return {
                "device_id": str(row["device_id"]),
                "username": str(row["username"]),
                "scope": str(row["scope"]),
                "device_name": str(row["device_name"]),
                "client_ip": str(row["client_ip"]),
                "created_at": float(row["created_at"]),
                "expires_at": float(row["expires_at"]),
            }
        finally:
            conn.close()


def verify_lan_device_token(token: Optional[str]) -> Optional[Dict[str, Any]]:
    return verify_session(token, expected_scope="lan_device")


def destroy_session(token: Optional[str]) -> bool:
    if not token:
        return False
    token_hash = _hash_token(token)
    with _SESSIONS_LOCK:
        if not sessions_db_path().exists():
            return False
        conn = _open_sessions_db()
        try:
            cur = conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def destroy_all_sessions(*, scope: Optional[str] = None) -> None:
    with _SESSIONS_LOCK:
        if not sessions_db_path().exists():
            return
        conn = _open_sessions_db()
        try:
            if scope:
                conn.execute("DELETE FROM sessions WHERE scope = ?", (scope,))
            else:
                conn.execute("DELETE FROM sessions")
            conn.commit()
        finally:
            conn.close()


def get_or_create_lan_pairing_pin(*, ttl_seconds: int = _LAN_PIN_TTL_SECONDS, force_new: bool = False) -> Dict[str, Any]:
    """Lấy hoặc xoay mã PIN 6 chữ số để ghép nối điện thoại/thiết bị trên mạng Wi-Fi LAN."""
    now = time.time()
    cfg_dir = str(_cfg.user_config_dir())
    with _LAN_PIN_LOCK:
        expired = now >= float(_LAN_PIN_STATE.get("expires_at") or 0.0)
        same_cfg = _LAN_PIN_STATE.get("config_dir") == cfg_dir
        if force_new or expired or not _LAN_PIN_STATE.get("pin") or not same_cfg:
            pin = f"{secrets.randbelow(1_000_000):06d}"
            _LAN_PIN_STATE.update(
                {
                    "pin": pin,
                    "created_at": now,
                    "expires_at": now + max(60, int(ttl_seconds)),
                    "config_dir": cfg_dir,
                }
            )
        remaining = max(0, int(float(_LAN_PIN_STATE["expires_at"]) - now))
        return {
            "pin": str(_LAN_PIN_STATE["pin"]),
            "expires_in_seconds": remaining,
            "expires_at": float(_LAN_PIN_STATE["expires_at"]),
        }


def rotate_lan_pairing_pin(*, ttl_seconds: int = _LAN_PIN_TTL_SECONDS) -> Dict[str, Any]:
    return get_or_create_lan_pairing_pin(ttl_seconds=ttl_seconds, force_new=True)


def pair_lan_device_with_pin(
    pin: str,
    *,
    device_name: str = "",
    client_ip: str = "",
) -> Dict[str, Any]:
    """Xác thực mã PIN 6 số và cấp phiên ghép nối lâu dài (`lan_device`) cho thiết bị trên LAN."""
    rate_key = client_ip or "lan"
    allowed, retry_after = check_rate_limit("lan_pair", rate_key)
    if not allowed:
        return {
            "ok": False,
            "rate_limited": True,
            "retry_after": retry_after,
            "detail": f"Thử sai mã PIN quá nhiều lần. Vui lòng thử lại sau {retry_after} giây.",
        }

    supplied = "".join(ch for ch in str(pin or "").strip() if ch.isdigit())
    cur = get_or_create_lan_pairing_pin()
    expected = cur["pin"]
    if len(supplied) != 6 or not hmac.compare_digest(supplied, expected):
        record_auth_failure("lan_pair", rate_key)
        return {
            "ok": False,
            "rate_limited": False,
            "detail": "Mã PIN ghép nối 6 chữ số không chính xác hoặc đã hết hạn.",
        }

    clear_rate_limit("lan_pair", rate_key)
    label = (device_name or "").strip() or (f"Thiết bị LAN ({client_ip})" if client_ip else "Thiết bị Wi-Fi LAN")
    token = create_session(
        username="lan_device",
        scope="lan_device",
        device_name=label,
        client_ip=client_ip,
    )
    return {
        "ok": True,
        "token": token,
        "device_name": label,
        "message": f"Đã ghép nối thiết bị `{label}` thành công.",
    }


def list_paired_lan_devices() -> List[Dict[str, Any]]:
    now = time.time()
    with _SESSIONS_LOCK:
        if not sessions_db_path().exists():
            return []
        conn = _open_sessions_db()
        try:
            conn.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))
            conn.commit()
            rows = conn.execute(
                "SELECT device_id, device_name, client_ip, created_at, expires_at FROM sessions WHERE scope = 'lan_device' ORDER BY created_at DESC"
            ).fetchall()
            return [
                {
                    "device_id": str(r["device_id"]),
                    "device_name": str(r["device_name"] or "Thiết bị LAN"),
                    "client_ip": str(r["client_ip"] or ""),
                    "created_at": float(r["created_at"]),
                    "expires_at": float(r["expires_at"]),
                }
                for r in rows
            ]
        finally:
            conn.close()


def revoke_paired_lan_device(device_id: str) -> bool:
    did = (device_id or "").strip()
    if not did:
        return False
    with _SESSIONS_LOCK:
        if not sessions_db_path().exists():
            return False
        conn = _open_sessions_db()
        try:
            cur = conn.execute("DELETE FROM sessions WHERE scope = 'lan_device' AND device_id = ?", (did,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def revoke_all_paired_lan_devices() -> int:
    with _SESSIONS_LOCK:
        if not sessions_db_path().exists():
            return 0
        conn = _open_sessions_db()
        try:
            cur = conn.execute("DELETE FROM sessions WHERE scope = 'lan_device'")
            conn.commit()
            return int(cur.rowcount or 0)
        finally:
            conn.close()


def account_status(
    session_token: Optional[str] = None,
    *,
    lan_token: Optional[str] = None,
    client_ip: str = "",
) -> Dict[str, Any]:
    acc = load_account()
    has_acc = bool(acc.get("username") and acc.get("password_hash"))
    req_login = bool(has_acc and acc.get("require_login", False))
    sess = verify_session(session_token, expected_scope="app")
    authenticated = bool(sess and sess.get("username") == acc.get("username")) if has_acc else False
    is_lan = not is_loopback_client(client_ip)
    lan_paired = bool(authenticated or verify_lan_device_token(lan_token)) if is_lan else True
    lan_pairing_required = bool(is_lan and not req_login and not lan_paired)
    locked = (req_login and not authenticated) or lan_pairing_required
    return {
        "has_account": has_acc,
        "require_login": req_login,
        "authenticated": authenticated,
        "locked": locked,
        "is_lan_client": is_lan,
        "lan_paired": lan_paired,
        "lan_pairing_required": lan_pairing_required,
        "paired_devices_count": len(list_paired_lan_devices()),
        "account": _public_account_view(acc),
        "account_path": str(account_path()),
    }


def register_account(
    username: str,
    password: str,
    *,
    display_name: str = "",
    email: str = "",
    require_login: bool = False,
    allow_overwrite: bool = False,
) -> Tuple[Dict[str, Any], str]:
    if has_account() and not allow_overwrite:
        raise PermissionError(
            "Tài khoản KAS đã tồn tại. Vui lòng đăng nhập và dùng chức năng Đổi mật khẩu hoặc Xóa tài khoản trước khi đăng ký mới."
        )
    uname = (username or "").strip()
    if len(uname) < 2:
        raise ValueError("Tên đăng nhập phải có ít nhất 2 ký tự.")
    if len(password or "") < 4:
        raise ValueError("Mật khẩu phải có ít nhất 4 ký tự.")
    salt_hex, hash_hex = _hash_password(password)
    now_iso = now_utc_iso()
    record = {
        "username": uname,
        "display_name": (display_name or uname).strip(),
        "email": (email or "").strip(),
        "require_login": bool(require_login),
        "password_salt": salt_hex,
        "password_hash": hash_hex,
        "created_utc": now_iso,
        "last_login_utc": now_iso,
    }
    _write_secret_json(account_path(), record)
    destroy_all_sessions(scope="app")
    token = create_session(uname, scope="app")
    return _public_account_view(record) or {}, token


def authenticate_account_ex(
    username: str,
    password: str,
    *,
    client_key: str = "local",
) -> Dict[str, Any]:
    allowed, retry_after = check_rate_limit("login", client_key)
    if not allowed:
        return {
            "ok": False,
            "rate_limited": True,
            "retry_after": retry_after,
            "message": f"Quá nhiều lần đăng nhập sai. Vui lòng thử lại sau {retry_after} giây.",
            "token": None,
        }
    acc = load_account()
    if not acc.get("username") or not acc.get("password_hash"):
        return {
            "ok": False,
            "rate_limited": False,
            "retry_after": 0,
            "message": "Chưa có tài khoản KAS nào được tạo trên máy này.",
            "token": None,
        }
    uname = (username or "").strip()
    if uname.lower() != str(acc["username"]).lower():
        record_auth_failure("login", client_key)
        return {
            "ok": False,
            "rate_limited": False,
            "retry_after": 0,
            "message": "Tên đăng nhập không đúng.",
            "token": None,
        }
    if not _verify_password(password or "", str(acc.get("password_salt", "")), str(acc.get("password_hash", ""))):
        record_auth_failure("login", client_key)
        return {
            "ok": False,
            "rate_limited": False,
            "retry_after": 0,
            "message": "Mật khẩu không đúng.",
            "token": None,
        }
    clear_rate_limit("login", client_key)
    acc["last_login_utc"] = now_utc_iso()
    _write_secret_json(account_path(), acc)
    token = create_session(str(acc["username"]), scope="app", client_ip=client_key)
    return {
        "ok": True,
        "rate_limited": False,
        "retry_after": 0,
        "message": "Đăng nhập thành công.",
        "token": token,
    }


def authenticate_account(username: str, password: str, *, client_key: str = "local") -> Tuple[bool, str, Optional[str]]:
    res = authenticate_account_ex(username, password, client_key=client_key)
    return bool(res["ok"]), str(res["message"]), res["token"]


def update_account_profile(
    *,
    display_name: Optional[str] = None,
    email: Optional[str] = None,
    require_login: Optional[bool] = None,
) -> Dict[str, Any]:
    acc = load_account()
    if not acc.get("username"):
        raise ValueError("Chưa có tài khoản KAS. Hãy đăng ký tài khoản trước.")
    if display_name is not None and display_name.strip():
        acc["display_name"] = display_name.strip()
    if email is not None:
        acc["email"] = email.strip()
    if require_login is not None:
        acc["require_login"] = bool(require_login)
    _write_secret_json(account_path(), acc)
    return _public_account_view(acc) or {}


def change_account_password(old_password: str, new_password: str) -> None:
    acc = load_account()
    if not acc.get("username"):
        raise ValueError("Chưa có tài khoản KAS.")
    if not _verify_password(old_password or "", str(acc.get("password_salt", "")), str(acc.get("password_hash", ""))):
        raise ValueError("Mật khẩu hiện tại không chính xác.")
    if len(new_password or "") < 4:
        raise ValueError("Mật khẩu mới phải có ít nhất 4 ký tự.")
    salt_hex, hash_hex = _hash_password(new_password)
    acc["password_salt"] = salt_hex
    acc["password_hash"] = hash_hex
    _write_secret_json(account_path(), acc)


def delete_account(password: str = "") -> bool:
    acc = load_account()
    if not acc.get("username"):
        return False
    if acc.get("password_hash") and not _verify_password(
        password or "", str(acc.get("password_salt", "")), str(acc.get("password_hash", ""))
    ):
        raise ValueError("Mật khẩu xác nhận không đúng.")
    p = account_path()
    if p.exists():
        p.unlink()
    destroy_all_sessions(scope="app")
    return True


# ==================== KẾT NỐI DỊCH VỤ BÊN THỨ 3 ====================


def _load_integrations() -> Dict[str, Any]:
    data = _read_json_dict(integrations_path())
    data.setdefault("github", {})
    data.setdefault("connectors", [])
    return data


def _save_integrations(data: Dict[str, Any]) -> Path:
    return _write_secret_json(integrations_path(), data)


def save_google_credentials_json(raw_json_or_path: str) -> Dict[str, Any]:
    """Lưu tệp `credentials.json` OAuth 2.0 (chấp nhận dán JSON trực tiếp hoặc đường dẫn tệp trên máy)."""
    raw = (raw_json_or_path or "").strip()
    if not raw:
        raise ValueError("Vui lòng dán nội dung JSON hoặc chọn tệp `credentials.json` từ Google Cloud Console.")
    if raw.startswith("{"):
        text = raw
    else:
        src = Path(raw).expanduser()
        if not src.is_file():
            raise ValueError(f"Không tìm thấy tệp credentials tại: `{src}`")
        text = src.read_text(encoding="utf-8")
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Nội dung `credentials.json` không phải JSON hợp lệ: {exc}") from exc
    if not isinstance(parsed, dict) or ("installed" not in parsed and "web" not in parsed):
        raise ValueError("Tệp `credentials.json` không đúng chuẩn Google OAuth Client (thiếu khóa `installed` hoặc `web`).")
    client_block = parsed.get("installed") or parsed.get("web") or {}
    if not client_block.get("client_id"):
        raise ValueError("Thiếu trường `client_id` trong `credentials.json`.")
    dest = _cfg.oauth_credentials_path()
    _write_secret_json(dest, parsed)
    cinfo = inspect_oauth_credentials(dest)
    client_kind = str(cinfo.get("client_kind") or "unknown")
    note = ""
    if client_kind == "android_native":
        note = (
            "Phát hiện OAuth Client loại Android (không có client_secret). "
            "Trên Android APK, KAS sẽ tự dùng Custom URI Scheme `io.github.kariusnocr.kas:/oauth2redirect` + PKCE — "
            "hãy đảm bảo bạn đã bật `Enable custom URI scheme` trong Advanced settings trên Google Cloud Console "
            "(hoặc dùng loại Desktop app để không cần bật thêm)."
        )
    elif client_kind == "desktop":
        note = "Phát hiện OAuth Client loại Desktop app (Loopback 127.0.0.1 — dùng chung ổn định cho cả PC và Android)."
    elif client_kind == "web":
        note = "Phát hiện OAuth Client loại Web — khuyên dùng loại Desktop app (hoặc Android trên APK) để tránh lỗi redirect_uri."
    return {
        "ok": True,
        "credentials_path": str(dest),
        "client_id_masked": _mask_secret(str(client_block.get("client_id", ""))),
        "project_id": str(client_block.get("project_id", "")),
        "client_kind": client_kind,
        "note": note,
    }


def _is_android_apk_runtime() -> bool:
    try:
        from karius_academic_system.web.android_bridge import detect_runtime_flavor

        return detect_runtime_flavor() == "chaquopy_apk"
    except Exception:
        return False


def start_google_oauth_login_async(open_browser: bool = True) -> Dict[str, Any]:
    """Khởi chạy đăng nhập Google Drive OAuth 2.0 (tự chọn Custom URI Scheme + PKCE cho Android Client hoặc Loopback cho Desktop Client)."""
    global _GOOGLE_OAUTH_CANCEL_EVENT, _PENDING_ANDROID_OAUTH
    st = auth_status()
    if not st["libs_installed"]:
        return {
            "ok": False,
            "status": "error",
            "message": "Thiếu thư viện Google Drive API. Hãy cài bằng: pip install google-api-python-client google-auth-oauthlib",
        }
    if not st["credentials_exists"]:
        return {
            "ok": False,
            "status": "error",
            "message": f"Chưa có tệp credentials.json tại {st['credentials_path']}. Hãy tải lên hoặc dán credentials.json trước.",
        }

    is_android_apk = _is_android_apk_runtime()
    cinfo = inspect_oauth_credentials()
    client_kind = str(cinfo.get("client_kind") or "unknown")

    # 1. Android OAuth Client (`installed` không có `client_secret`) -> Google CHẶN loopback!
    if client_kind == "android_native":
        if not is_android_apk:
            return {
                "ok": False,
                "status": "error",
                "client_kind": client_kind,
                "message": (
                    "Tệp credentials.json hiện tại là loại Android OAuth Client (không có client_secret) — "
                    "Google chặn luồng loopback trên PC/Termux. Hãy tạo OAuth Client loại 'Desktop app' trên Google Cloud Console rồi nạp lại."
                ),
            }
        try:
            sess = build_android_custom_scheme_auth_session(redirect_uri=ANDROID_OAUTH_REDIRECT_URI)
        except Exception as exc:
            return {"ok": False, "status": "error", "client_kind": client_kind, "message": f"Lỗi khởi tạo OAuth Android: {exc}"}

        with _GOOGLE_OAUTH_LOCK:
            if _GOOGLE_OAUTH_CANCEL_EVENT is not None:
                _GOOGLE_OAUTH_CANCEL_EVENT.set()
                _GOOGLE_OAUTH_CANCEL_EVENT = None
            _PENDING_ANDROID_OAUTH = sess
            _GOOGLE_OAUTH_STATE.update(
                {
                    "status": "running",
                    "message": (
                        "Đang mở Chrome đăng nhập bằng Android Custom URI Scheme (`io.github.kariusnocr.kas:/oauth2redirect` + PKCE). "
                        "Lưu ý: Cần bật 'Enable custom URI scheme' trong Google Cloud Console (hoặc dùng Desktop app client)."
                    ),
                    "auth_url": sess["auth_url"],
                    "flow_mode": "android_custom_scheme",
                    "client_kind": client_kind,
                    "redirect_uri": sess["redirect_uri"],
                    "browser_opened": False,
                    "started_utc": now_utc_iso(),
                    "finished_utc": "",
                }
            )
            return {"ok": True, **dict(_GOOGLE_OAUTH_STATE)}

    # 2. Desktop / Web OAuth Client -> Luồng Loopback 127.0.0.1 an toàn trên cả PC và Android Chrome
    server_open_browser = bool(open_browser) and not is_android_apk
    cancel_ev = threading.Event()
    ready_ev = threading.Event()

    with _GOOGLE_OAUTH_LOCK:
        if _GOOGLE_OAUTH_CANCEL_EVENT is not None:
            _GOOGLE_OAUTH_CANCEL_EVENT.set()
        _GOOGLE_OAUTH_CANCEL_EVENT = cancel_ev
        _PENDING_ANDROID_OAUTH = None
        _GOOGLE_OAUTH_STATE.update(
            {
                "status": "running",
                "message": (
                    "Đang mở trình duyệt ngoài trên Android để đăng nhập Google OAuth 2.0..."
                    if is_android_apk
                    else "Đang khởi tạo phiên đăng nhập Google OAuth 2.0..."
                ),
                "auth_url": "",
                "flow_mode": "loopback",
                "client_kind": client_kind,
                "redirect_uri": "",
                "browser_opened": False,
                "started_utc": now_utc_iso(),
                "finished_utc": "",
            }
        )

    def _on_auth_url(url: str, opened: bool) -> None:
        with _GOOGLE_OAUTH_LOCK:
            if _GOOGLE_OAUTH_CANCEL_EVENT is not cancel_ev:
                return
            _GOOGLE_OAUTH_STATE["auth_url"] = url
            _GOOGLE_OAUTH_STATE["browser_opened"] = bool(opened)
            if opened:
                _GOOGLE_OAUTH_STATE["message"] = (
                    "Đã mở trình duyệt đăng nhập Google OAuth 2.0 — vui lòng chọn tài khoản Google và cấp quyền..."
                )
            else:
                _GOOGLE_OAUTH_STATE["message"] = (
                    "Đã tạo liên kết đăng nhập Google — hãy hoàn tất trên trình duyệt vừa mở rồi quay lại KAS."
                )
        ready_ev.set()

    def _worker() -> None:
        try:
            tpath = auth_login(
                open_browser=server_open_browser,
                on_auth_url=_on_auth_url,
                cancel_event=cancel_ev,
            )
            with _GOOGLE_OAUTH_LOCK:
                if _GOOGLE_OAUTH_CANCEL_EVENT is not cancel_ev:
                    return
                _GOOGLE_OAUTH_STATE.update(
                    {
                        "status": "done",
                        "message": f"Đăng nhập Google Drive OAuth 2.0 thành công! Đã lưu token tại {tpath}.",
                        "auth_url": "",
                        "finished_utc": now_utc_iso(),
                    }
                )
        except Exception as exc:
            with _GOOGLE_OAUTH_LOCK:
                if _GOOGLE_OAUTH_CANCEL_EVENT is not cancel_ev:
                    return
                _GOOGLE_OAUTH_STATE.update(
                    {
                        "status": "error",
                        "message": f"Lỗi đăng nhập Google Drive: {exc}",
                        "finished_utc": now_utc_iso(),
                    }
                )
        finally:
            ready_ev.set()

    threading.Thread(target=_worker, daemon=True).start()
    ready_ev.wait(timeout=3.0)
    with _GOOGLE_OAUTH_LOCK:
        return {"ok": True, **dict(_GOOGLE_OAUTH_STATE)}


def submit_google_oauth_callback(callback_url: str) -> Dict[str, Any]:
    """Hoàn tất phiên Google OAuth 2.0 Android Custom URI Scheme khi `MainActivity` nhận `io.github.kariusnocr.kas:/oauth2redirect?...`."""
    global _PENDING_ANDROID_OAUTH
    import urllib.parse

    raw_url = (callback_url or "").strip()
    if not raw_url:
        return {"ok": False, "status": "error", "message": "Thiếu URL phản hồi OAuth."}

    parsed = urllib.parse.urlsplit(raw_url)
    qs = urllib.parse.parse_qs(parsed.query)
    err = (qs.get("error") or [""])[0].strip()
    code = (qs.get("code") or [""])[0].strip()
    state = (qs.get("state") or [""])[0].strip()

    with _GOOGLE_OAUTH_LOCK:
        sess = dict(_PENDING_ANDROID_OAUTH) if _PENDING_ANDROID_OAUTH else None

    if not sess:
        msg = "Không có phiên đăng nhập Google OAuth Android nào đang chờ xử lý."
        with _GOOGLE_OAUTH_LOCK:
            _GOOGLE_OAUTH_STATE.update({"status": "error", "message": msg, "finished_utc": now_utc_iso()})
        return {"ok": False, "status": "error", "message": msg}

    if err:
        msg = f"Đăng nhập Google Drive bị hủy hoặc từ chối ({err})."
        with _GOOGLE_OAUTH_LOCK:
            _PENDING_ANDROID_OAUTH = None
            _GOOGLE_OAUTH_STATE.update({"status": "error", "message": msg, "auth_url": "", "finished_utc": now_utc_iso()})
        return {"ok": False, "status": "error", "message": msg}

    if not code:
        msg = "URL phản hồi từ Google không chứa mã xác thực `code`."
        with _GOOGLE_OAUTH_LOCK:
            _GOOGLE_OAUTH_STATE.update({"status": "error", "message": msg, "finished_utc": now_utc_iso()})
        return {"ok": False, "status": "error", "message": msg}

    expected_state = str(sess.get("state") or "")
    if expected_state and state != expected_state:
        msg = "Sai mã phiên xác thực OAuth (CSRF state_mismatch). Vui lòng bấm Đăng nhập lại."
        with _GOOGLE_OAUTH_LOCK:
            _PENDING_ANDROID_OAUTH = None
            _GOOGLE_OAUTH_STATE.update({"status": "error", "message": msg, "auth_url": "", "finished_utc": now_utc_iso()})
        return {"ok": False, "status": "error", "message": msg}

    try:
        tpath = exchange_oauth_code_for_token(
            code=code,
            redirect_uri=str(sess.get("redirect_uri") or ANDROID_OAUTH_REDIRECT_URI),
            client_id=str(sess.get("client_id") or ""),
            token_uri=str(sess.get("token_uri") or ""),
            code_verifier=str(sess.get("code_verifier") or ""),
            client_secret=str(sess.get("client_secret") or ""),
        )
        msg = f"Đăng nhập Google Drive OAuth 2.0 thành công! Đã lưu token tại {tpath}."
        with _GOOGLE_OAUTH_LOCK:
            _PENDING_ANDROID_OAUTH = None
            _GOOGLE_OAUTH_STATE.update({"status": "done", "message": msg, "auth_url": "", "finished_utc": now_utc_iso()})
        return {"ok": True, "status": "done", "message": msg, "token_path": str(tpath), "auth": auth_status()}
    except Exception as exc:
        msg = f"Lỗi đổi mã xác thực Google Drive: {exc}"
        with _GOOGLE_OAUTH_LOCK:
            _PENDING_ANDROID_OAUTH = None
            _GOOGLE_OAUTH_STATE.update({"status": "error", "message": msg, "auth_url": "", "finished_utc": now_utc_iso()})
        return {"ok": False, "status": "error", "message": msg}


def get_google_oauth_login_state() -> Dict[str, Any]:
    with _GOOGLE_OAUTH_LOCK:
        state = dict(_GOOGLE_OAUTH_STATE)
    state["auth"] = auth_status()
    return state


def disconnect_google_drive() -> Dict[str, Any]:
    global _GOOGLE_OAUTH_CANCEL_EVENT, _PENDING_ANDROID_OAUTH
    removed = auth_logout()
    with _GOOGLE_OAUTH_LOCK:
        if _GOOGLE_OAUTH_CANCEL_EVENT is not None:
            _GOOGLE_OAUTH_CANCEL_EVENT.set()
            _GOOGLE_OAUTH_CANCEL_EVENT = None
        _PENDING_ANDROID_OAUTH = None
        _GOOGLE_OAUTH_STATE.update(
            {
                "status": "idle",
                "message": "Đã đăng xuất Google Drive.",
                "auth_url": "",
                "flow_mode": "",
                "client_kind": "",
                "redirect_uri": "",
                "browser_opened": False,
                "finished_utc": now_utc_iso(),
            }
        )
    return {"ok": True, "removed": removed, "auth": auth_status()}


def connect_github_token(token: str, *, verify: bool = True) -> Dict[str, Any]:
    """Kết nối tài khoản GitHub bằng Personal Access Token (kiểm chứng trực tiếp qua GitHub API)."""
    tok = (token or "").strip()
    if len(tok) < 8:
        raise ValueError("GitHub Personal Access Token quá ngắn hoặc không hợp lệ.")
    user_info: Dict[str, Any] = {"login": "", "name": "", "html_url": "", "scopes": ""}
    if verify:
        req = urllib.request.Request(
            "https://api.github.com/user",
            headers={
                "Authorization": f"Bearer {tok}",
                "User-Agent": f"{APP_SHORT}/{__version__}",
                "Accept": "application/vnd.github+json",
            },
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                body = json.loads(resp.read().decode("utf-8"))
                user_info["login"] = str(body.get("login") or "")
                user_info["name"] = str(body.get("name") or user_info["login"])
                user_info["html_url"] = str(body.get("html_url") or "")
                user_info["scopes"] = str(resp.headers.get("X-OAuth-Scopes") or "")
        except urllib.error.HTTPError as exc:
            raise ValueError(f"Token GitHub không hợp lệ hoặc bị từ chối (HTTP {exc.code}).") from exc
        except Exception as exc:
            raise ValueError(f"Không thể xác thực với GitHub API: {exc}") from exc

    data = _load_integrations()
    data["github"] = {
        "token": tok,
        "login": user_info["login"],
        "name": user_info["name"],
        "html_url": user_info["html_url"],
        "scopes": user_info["scopes"],
        "connected_utc": now_utc_iso(),
    }
    _save_integrations(data)
    return get_github_integration_status()


def disconnect_github() -> Dict[str, Any]:
    data = _load_integrations()
    data["github"] = {}
    _save_integrations(data)
    return get_github_integration_status()


def get_saved_github_token() -> str:
    data = _load_integrations()
    return str((data.get("github") or {}).get("token") or os.environ.get("GITHUB_TOKEN") or "")


def get_github_integration_status() -> Dict[str, Any]:
    data = _load_integrations()
    gh_saved = data.get("github") or {}
    has_pat = bool(gh_saved.get("token"))
    gh_cli_bin = shutil.which("gh") or ""
    gh_cli_logged_in = False
    gh_cli_user = ""
    if gh_cli_bin and not has_pat:
        try:
            proc = subprocess.run([gh_cli_bin, "api", "user", "--jq", ".login"], capture_output=True, text=True, timeout=3)
            if proc.returncode == 0 and proc.stdout.strip():
                gh_cli_logged_in = True
                gh_cli_user = proc.stdout.strip()
        except Exception:
            pass
    return {
        "connected": has_pat or gh_cli_logged_in,
        "method": "pat" if has_pat else ("gh_cli" if gh_cli_logged_in else "none"),
        "login": str(gh_saved.get("login") or gh_cli_user),
        "name": str(gh_saved.get("name") or gh_cli_user),
        "html_url": str(gh_saved.get("html_url") or ""),
        "token_masked": _mask_secret(str(gh_saved.get("token") or "")),
        "connected_utc": str(gh_saved.get("connected_utc") or ""),
        "gh_cli_installed": bool(gh_cli_bin),
    }


def add_custom_connector(
    name: str,
    kind: str,
    endpoint_url: str,
    *,
    api_key: str = "",
    notes: str = "",
) -> List[Dict[str, Any]]:
    nm = (name or "").strip()
    url = (endpoint_url or "").strip()
    if not nm or not url:
        raise ValueError("Cần nhập đầy đủ tên kết nối và đường dẫn Endpoint URL.")
    data = _load_integrations()
    connectors = [c for c in (data.get("connectors") or []) if c.get("name") != nm]
    connectors.append(
        {
            "name": nm,
            "kind": (kind or "webhook").strip(),
            "endpoint_url": url,
            "api_key": (api_key or "").strip(),
            "notes": (notes or "").strip(),
            "added_utc": now_utc_iso(),
        }
    )
    data["connectors"] = connectors
    _save_integrations(data)
    return list_custom_connectors()


def remove_custom_connector(name: str) -> List[Dict[str, Any]]:
    data = _load_integrations()
    data["connectors"] = [c for c in (data.get("connectors") or []) if c.get("name") != name]
    _save_integrations(data)
    return list_custom_connectors()


def list_custom_connectors() -> List[Dict[str, Any]]:
    data = _load_integrations()
    out: List[Dict[str, Any]] = []
    for c in data.get("connectors") or []:
        out.append(
            {
                "name": c.get("name", ""),
                "kind": c.get("kind", "webhook"),
                "endpoint_url": c.get("endpoint_url", ""),
                "has_api_key": bool(c.get("api_key")),
                "api_key_masked": _mask_secret(str(c.get("api_key") or "")),
                "notes": c.get("notes", ""),
                "added_utc": c.get("added_utc", ""),
            }
        )
    return out


def get_all_integrations_summary() -> Dict[str, Any]:
    from karius_academic_system.ai import load_ai_config

    ai_cfg = load_ai_config()
    return {
        "google_drive": get_google_oauth_login_state(),
        "github": get_github_integration_status(),
        "ai_provider": ai_cfg.masked_dict(),
        "connectors": list_custom_connectors(),
    }
