"""Bộ khởi tạo trình điều khiển lưu trữ đa nguồn cho Karius Academic System (KAS): LocalFS, Google Drive API OAuth 2.0 và gdrive CLI."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

from karius_academic_system.core import config as cfg
from karius_academic_system.core.cloud_backends import (
    RcloneBackend,
    S3Backend,
    WebDAVBackend,
    is_rclone_available,
    list_rclone_remotes,
)
from karius_academic_system.core.drive_api import GoogleDriveAPIClient, auth_status, is_google_api_installed
from karius_academic_system.core.drive_base import DriveError, DriveProtocol
from karius_academic_system.core.drive_cli import (
    GDriveCLIClient,
    find_gdrive_bin,
    is_gdrive_cli_authenticated,
    is_gdrive_cli_available,
)
from karius_academic_system.core.local_fs import LocalFSBackend


def detect_drive_backends() -> Dict[str, Any]:
    """Chẩn đoán trạng thái sẵn sàng của mọi trình điều khiển (`local`, `cli`, `api`, `webdav`, `s3`, `rclone`)."""
    cli_ok = is_gdrive_cli_available()
    cli_bin = ""
    if cli_ok:
        try:
            cli_bin = find_gdrive_bin()
        except DriveError:
            cli_ok = False
    cli_authed = bool(cli_ok and is_gdrive_cli_authenticated())
    api_info = auth_status()
    rclone_ok = is_rclone_available()
    rclone_remotes = list_rclone_remotes() if rclone_ok else []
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
    elif pref == "cli" and cli_ok:
        selected = "cli"
    elif pref == "api" and api_info["libs_installed"]:
        selected = "api"
    elif api_info["authenticated"]:
        selected = "api"
    elif cli_authed:
        selected = "cli"
    elif api_info["libs_installed"]:
        selected = "api"
    elif cli_ok:
        selected = "cli"
    else:
        selected = "local"

    return {
        "preference": pref,
        "selected": selected,
        "local": {"available": True, "root": local_root},
        "cli": {"available": cli_ok, "authenticated": cli_authed, "bin": cli_bin},
        "api": api_info,
        "webdav": {"available": True, "engine": "stdlib-http-rfc4918"},
        "s3": {"available": True, "engine": "stdlib-sigv4-s3-r2-minio"},
        "rclone": {"available": rclone_ok, "remotes": rclone_remotes},
    }


def create_backend(
    backend: Optional[str] = None,
    *,
    root_dir: Optional[Path | str] = None,
    **kwargs: Any,
) -> DriveProtocol:
    """Khởi tạo trình điều khiển lưu trữ phù hợp (`local` | `cli` | `api` | `webdav` | `s3` | `rclone` | `auto`)."""
    vc = cfg.active_vault()
    choice = (backend or cfg.drive_backend_preference() or "auto").strip().lower()

    if choice == "webdav" or (choice == "auto" and vc and vc.source_kind == "webdav"):
        target = str(root_dir or (vc.root if vc else "")).strip()
        if not target:
            raise DriveError("Chưa cấu hình URL WebDAV/Nextcloud cho kho.")
        return WebDAVBackend(target, **kwargs)

    if choice in {"s3", "r2", "minio"} or (choice == "auto" and vc and vc.source_kind == "s3"):
        target = str(root_dir or (vc.root if vc else "")).strip()
        if not target:
            raise DriveError("Chưa cấu hình đường dẫn `s3://bucket/prefix` cho kho.")
        return S3Backend(target, **kwargs)

    if choice == "rclone" or (choice == "auto" and vc and vc.source_kind == "rclone"):
        target = str(root_dir or (vc.root if vc else "")).strip()
        if not target:
            raise DriveError("Chưa cấu hình định danh `rclone:remote:path` cho kho.")
        return RcloneBackend(target, **kwargs)

    if choice == "local" or (root_dir is not None) or (choice == "auto" and vc and vc.source_kind == "local"):
        local_target: Path | str = root_dir or (vc.root if vc and vc.source_kind == "local" else cfg.VAULT_ROOT)
        if not local_target:
            raise DriveError(
                "Chưa cấu hình thư mục kho cục bộ. Thêm kho bằng: `kas vault add <tên> --nguon <đường_dẫn>`"
            )
        return LocalFSBackend(local_target)

    if choice in {"cli", "gdrive-cli"}:
        return GDriveCLIClient(**kwargs)
    if choice in {"api", "gdrive-api"}:
        return GoogleDriveAPIClient(**kwargs)
    if choice != "auto":
        raise DriveError(
            f"Backend lưu trữ không hợp lệ: `{choice}` (hỗ trợ `auto`, `local`, `cli`, `api`, `webdav`, `s3`, `rclone`)."
        )

    api_info = auth_status()
    if api_info.get("authenticated"):
        return GoogleDriveAPIClient(**kwargs)
    if is_gdrive_cli_authenticated():
        return GDriveCLIClient(**kwargs)
    if api_info.get("libs_installed") or is_google_api_installed():
        return GoogleDriveAPIClient(**kwargs)
    if is_gdrive_cli_available():
        return GDriveCLIClient(**kwargs)
    raise DriveError(
        "Không tìm thấy trình điều khiển Google Drive nào sẵn sàng.\n"
        "- Với thư mục cục bộ: dùng `kas vault add <tên> --nguon <đường_dẫn_thư_mục>` (chạy 100% ngoại tuyến).\n"
        "- Với WebDAV/S3/rclone: dùng `kas vault add <tên> --nguon webdav://...|s3://...|rclone:remote:path`.\n"
        "- Với Google Drive trên máy cá nhân: cài `google-api-python-client google-auth-oauthlib` và đăng nhập tại mục Tài khoản & Tích hợp (hoặc chạy `kas auth login`).\n"
        "- Trên cloud VM: bảo đảm CLI `gdrive` nằm trong PATH hoặc đặt `GDRIVE_BIN`."
    )


create_drive = create_backend
