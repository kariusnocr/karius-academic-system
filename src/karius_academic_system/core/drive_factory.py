"""Bộ khởi tạo trình điều khiển lưu trữ đa nguồn cho Karius Academic System (KAS): LocalFS, Google Drive API OAuth 2.0 và các Cloud Backends qua plugin (`kas-plugin-cloud-backends`)."""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from karius_academic_system.core import config as cfg
from karius_academic_system.core.drive_api import GoogleDriveAPIClient, auth_status, is_google_api_installed
from karius_academic_system.core.drive_base import DriveError, DriveProtocol
from karius_academic_system.core.local_fs import LocalFSBackend
from karius_academic_system.core.plugins import get_plugin_registry

_CLOUD_BACKEND_INSTALL_HINT = "pip install -e plugins/kas-plugin-cloud-backends"
_CLOUD_CLASS_BY_KIND = {
    "webdav": "WebDAVBackend",
    "s3": "S3Backend",
    "r2": "S3Backend",
    "minio": "S3Backend",
    "rclone": "RcloneBackend",
}


def _resolve_cloud_backend_factory(kind: str) -> Optional[Callable[..., Any]]:
    norm = str(kind or "").strip().lower()
    factory = get_plugin_registry().get_backend_factory(norm)
    if factory is not None:
        return factory
    if norm == "minio":
        factory = get_plugin_registry().get_backend_factory("s3")
        if factory is not None:
            return factory
    cls_name = _CLOUD_CLASS_BY_KIND.get(norm)
    if not cls_name:
        return None
    try:
        mod = importlib.import_module("kas_plugin_cloud_backends.cloud_backends")
        cand = getattr(mod, cls_name, None)
        return cand if callable(cand) else None
    except ImportError:
        return None


def _detect_optional_rclone() -> tuple[bool, list[str]]:
    try:
        mod = importlib.import_module("kas_plugin_cloud_backends.cloud_backends")
        rclone_ok = bool(mod.is_rclone_available())
        remotes = list(mod.list_rclone_remotes()) if rclone_ok else []
        return rclone_ok, remotes
    except Exception:
        return False, []


def detect_drive_backends() -> Dict[str, Any]:
    """Chẩn đoán trạng thái sẵn sàng của mọi trình điều khiển (`local`, `api`, và plugin `webdav`, `s3`, `rclone`)."""
    api_info = auth_status()
    webdav_ok = _resolve_cloud_backend_factory("webdav") is not None
    s3_ok = _resolve_cloud_backend_factory("s3") is not None
    rclone_factory = _resolve_cloud_backend_factory("rclone")
    rclone_bin_ok, rclone_remotes = _detect_optional_rclone() if rclone_factory is not None else (False, [])
    pref = cfg.drive_backend_preference()
    vc = cfg.active_vault()
    local_root = ""
    if vc and vc.source_kind == "local":
        local_root = vc.root
    elif cfg.VAULT_SOURCE_KIND == "local" and cfg.VAULT_ROOT:
        local_root = cfg.VAULT_ROOT

    selected = "none"
    if vc and vc.source_kind in {"webdav", "s3", "rclone"}:
        selected = vc.source_kind
    elif pref in {"webdav", "s3", "rclone"}:
        selected = pref
    elif pref == "local" or (vc and vc.source_kind == "local"):
        selected = "local"
    elif pref == "api" and api_info["libs_installed"] or api_info["authenticated"] or api_info["libs_installed"]:
        selected = "api"
    else:
        selected = "local"

    return {
        "preference": pref,
        "selected": selected,
        "local": {"available": True, "root": local_root},
        "api": api_info,
        "webdav": {
            "available": webdav_ok,
            "engine": "kas-plugin-cloud-backends (stdlib-http-rfc4918)" if webdav_ok else "plugin_not_installed",
        },
        "s3": {
            "available": s3_ok,
            "engine": "kas-plugin-cloud-backends (stdlib-sigv4-s3-r2-minio)" if s3_ok else "plugin_not_installed",
        },
        "rclone": {
            "available": bool(rclone_factory is not None and rclone_bin_ok),
            "plugin_installed": rclone_factory is not None,
            "remotes": rclone_remotes,
        },
    }


def create_backend(
    backend: Optional[str] = None,
    *,
    root_dir: Optional[Path | str] = None,
    **kwargs: Any,
) -> DriveProtocol:
    """Khởi tạo trình điều khiển lưu trữ phù hợp (`local` | `api` | `webdav` | `s3` | `rclone` | `auto`)."""
    vc = cfg.active_vault()
    choice = (backend or cfg.drive_backend_preference() or "auto").strip().lower()

    if choice == "webdav" or (choice == "auto" and vc and vc.source_kind == "webdav"):
        target = str(root_dir or (vc.root if vc else "")).strip()
        if not target:
            raise DriveError("Chưa cấu hình URL WebDAV/Nextcloud cho kho.")
        factory = _resolve_cloud_backend_factory("webdav")
        if factory is None:
            raise DriveError(
                f"Backend `webdav` yêu cầu plugin `kas-plugin-cloud-backends`. "
                f"Hãy cài đặt bằng: `{_CLOUD_BACKEND_INSTALL_HINT}`"
            )
        return factory(target, **kwargs)

    if choice in {"s3", "r2", "minio"} or (choice == "auto" and vc and vc.source_kind == "s3"):
        target = str(root_dir or (vc.root if vc else "")).strip()
        if not target:
            raise DriveError("Chưa cấu hình đường dẫn `s3://bucket/prefix` cho kho.")
        kind_key = choice if choice in {"s3", "r2", "minio"} else "s3"
        factory = _resolve_cloud_backend_factory(kind_key)
        if factory is None:
            raise DriveError(
                f"Backend `{kind_key}` yêu cầu plugin `kas-plugin-cloud-backends`. "
                f"Hãy cài đặt bằng: `{_CLOUD_BACKEND_INSTALL_HINT}`"
            )
        return factory(target, **kwargs)

    if choice == "rclone" or (choice == "auto" and vc and vc.source_kind == "rclone"):
        target = str(root_dir or (vc.root if vc else "")).strip()
        if not target:
            raise DriveError("Chưa cấu hình định danh `rclone:remote:path` cho kho.")
        factory = _resolve_cloud_backend_factory("rclone")
        if factory is None:
            raise DriveError(
                f"Backend `rclone` yêu cầu plugin `kas-plugin-cloud-backends`. "
                f"Hãy cài đặt bằng: `{_CLOUD_BACKEND_INSTALL_HINT}`"
            )
        return factory(target, **kwargs)

    if choice == "local" or (root_dir is not None) or (choice == "auto" and vc and vc.source_kind == "local"):
        local_target: Path | str = root_dir or (vc.root if vc and vc.source_kind == "local" else cfg.VAULT_ROOT)
        if not local_target:
            raise DriveError(
                "Chưa cấu hình thư mục kho cục bộ. Thêm kho bằng: `kas vault add <tên> --nguon <đường_dẫn>`"
            )
        return LocalFSBackend(local_target)

    if choice in {"api", "gdrive-api"}:
        return GoogleDriveAPIClient(**kwargs)
    if choice != "auto":
        raise DriveError(
            f"Backend lưu trữ không hợp lệ: `{choice}` (hỗ trợ `auto`, `local`, `api`, `webdav`, `s3`, `rclone`)."
        )

    api_info = auth_status()
    if api_info.get("authenticated") or api_info.get("libs_installed") or is_google_api_installed():
        return GoogleDriveAPIClient(**kwargs)
    raise DriveError(
        "Không tìm thấy trình điều khiển Google Drive nào sẵn sàng.\n"
        "- Với thư mục cục bộ: dùng `kas vault add <tên> --nguon <đường_dẫn_thư_mục>` (chạy 100% ngoại tuyến).\n"
        f"- Với WebDAV/S3/rclone: cài `{_CLOUD_BACKEND_INSTALL_HINT}` rồi dùng `kas vault add <tên> --nguon webdav://...|s3://...|rclone:remote:path`.\n"
        "- Với Google Drive: cài `google-api-python-client google-auth-oauthlib` và đăng nhập bằng `kas auth login`."
    )


create_drive = create_backend
