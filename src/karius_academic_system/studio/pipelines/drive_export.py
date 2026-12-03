"""Đồng bộ hóa đầu ra số hóa (`.docx`, `.pdf`, `.epub`, báo cáo QA, gói mã nguồn) lên Google Drive (`drive_export.py`).

Nguồn chân lý duy nhất cho cả `studio/` và lớp tương thích ngược `digitizer/drive_sync.py`.
Tích hợp chặt chẽ với cả `gdrive` CLI và trình điều khiển OAuth 2.0 `GoogleDriveAPIClient` của KAS.
"""

from __future__ import annotations

import json
import re
import subprocess
import zipfile
from pathlib import Path
from typing import Dict, Optional, Tuple

from karius_academic_system.core.drive_api import GoogleDriveAPIClient, is_google_api_installed
from karius_academic_system.core.drive_cli import find_gdrive_bin, is_gdrive_cli_available


def normalize_drive_folder_ref(folder_ref: str) -> str:
    """Chuẩn hóa URL thư mục Google Drive hoặc chuỗi ID thành Folder ID thuần."""
    raw = (folder_ref or "").strip()
    if not raw:
        return ""
    m = re.search(r"/folders/([A-Za-z0-9_-]{15,80})", raw)
    if m:
        return m.group(1)
    m_id = re.search(r"[?&]id=([A-Za-z0-9_-]{15,80})", raw)
    if m_id:
        return m_id.group(1)
    return raw


def _extract_drive_id(stdout: str) -> str:
    """Trích xuất chính xác File/Folder ID từ đầu ra lệnh `gdrive` (tránh nhầm với tên tệp dài trong dấu nháy)."""
    text = (stdout or "").strip()
    if not text:
        return ""
    try:
        data = json.loads(text)
        if isinstance(data, dict) and data.get("id"):
            return str(data["id"])
    except Exception:
        pass

    for pat in (
        r"\bID:\s*([A-Za-z0-9_-]{20,60})\b",
        r"/(?:d|folders)/([A-Za-z0-9_-]{20,60})\b",
        r"\bid[\"']?\s*[:=]\s*[\"']?([A-Za-z0-9_-]{20,60})\b",
    ):
        m = re.search(pat, text, flags=re.I)
        if m:
            return m.group(1)

    unquoted = re.sub(r"['\"].*?['\"]", " ", text)
    candidates = re.findall(r"\b([A-Za-z0-9_-]{25,48})\b", unquoted)
    return candidates[-1] if candidates else ""


def _find_child_id_via_cli(gdrive_bin: str, parent_id: str, name: str, only_folder: bool = False) -> str:
    proc_ls = subprocess.run(
        [gdrive_bin, "readonly", "ls", parent_id, "--json"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if proc_ls.returncode == 0 and proc_ls.stdout.strip():
        try:
            items = json.loads(proc_ls.stdout)
            files_list = items.get("files", items) if isinstance(items, dict) else items
            if isinstance(files_list, list):
                for item in files_list:
                    if not isinstance(item, dict) or item.get("name") != name:
                        continue
                    if only_folder and "folder" not in str(item.get("mimeType", "")).lower():
                        continue
                    if not only_folder and "folder" in str(item.get("mimeType", "")).lower():
                        continue
                    return str(item["id"])
        except Exception:
            pass
    return ""


def ensure_drive_folder(name: str, parent_id: str) -> Tuple[str, str]:
    """Tìm thư mục con trùng tên trong `parent_id` hoặc tạo mới nếu chưa tồn tại."""
    norm_parent = normalize_drive_folder_ref(parent_id)
    if is_gdrive_cli_available():
        gdrive_bin = find_gdrive_bin()
        existing = _find_child_id_via_cli(gdrive_bin, norm_parent, name, only_folder=True)
        if existing:
            return existing, f"https://drive.google.com/drive/folders/{existing}"

        proc_mk = subprocess.run(
            [gdrive_bin, "mutate", "mkdir", name, "--parent", norm_parent],
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )
        fid = _find_child_id_via_cli(gdrive_bin, norm_parent, name, only_folder=True) or _extract_drive_id(
            f"{proc_mk.stdout}\n{proc_mk.stderr}"
        )
        return fid, f"https://drive.google.com/drive/folders/{fid}"

    if is_google_api_installed():
        api = GoogleDriveAPIClient()
        fid = api.ensure_folder(name, norm_parent)
        return fid, f"https://drive.google.com/drive/folders/{fid}"

    raise RuntimeError(
        "Chưa có kết nối Google Drive khả dụng (`gdrive` CLI hoặc OAuth 2.0 `kas auth login`). "
        "Dùng cờ `--no-upload` nếu chỉ xuất cục bộ."
    )


def upload_or_update_drive_file(
    local_path: Path,
    parent_folder_id: str,
    mime_type: Optional[str] = None,
) -> Tuple[str, str]:
    """Tải tệp lên thư mục Google Drive (nếu đã có tệp cùng tên thì cập nhật tại chỗ để giữ nguyên File ID)."""
    norm_parent = normalize_drive_folder_ref(parent_folder_id)
    local_p = Path(local_path)

    if is_gdrive_cli_available():
        gdrive_bin = find_gdrive_bin()
        existing_id = _find_child_id_via_cli(gdrive_bin, norm_parent, local_p.name, only_folder=False)
        if existing_id:
            cmd = [gdrive_bin, "mutate", "update", existing_id, str(local_p)]
            if mime_type:
                cmd.extend(["--mime-type", mime_type])
            subprocess.run(cmd, capture_output=True, text=True, timeout=180, check=True)
            fid = existing_id
        else:
            cmd = [gdrive_bin, "mutate", "upload", str(local_p), "--parent", norm_parent]
            if mime_type:
                cmd.extend(["--mime-type", mime_type])
            proc_up = subprocess.run(cmd, capture_output=True, text=True, timeout=180, check=True)
            fid = _find_child_id_via_cli(gdrive_bin, norm_parent, local_p.name, only_folder=False) or _extract_drive_id(
                f"{proc_up.stdout}\n{proc_up.stderr}"
            )
        url = f"https://drive.google.com/file/d/{fid}/view" if fid else ""
        return fid, url

    if is_google_api_installed():
        api = GoogleDriveAPIClient()
        found = api.find_child(norm_parent, local_p.name, folder_only=False)
        if found and found.get("id"):
            fid = str(found["id"])
            api.update(fid, local_p, mime_type=mime_type)
        else:
            fid = api.upload(local_p, norm_parent, mime_type=mime_type)
        url = f"https://drive.google.com/file/d/{fid}/view" if fid else ""
        return fid, url

    raise RuntimeError(
        "Chưa có kết nối Google Drive khả dụng (`gdrive` CLI hoặc OAuth 2.0 `kas auth login`). "
        "Dùng cờ `--no-upload` nếu chỉ xuất cục bộ."
    )


def package_source_code_zip(code_root: Path, out_zip: Path, *, archive_prefix: str = "digitizer") -> Path:
    """Đóng gói mã nguồn các chương trình con thành tệp `.zip` gọn sạch để lưu trữ & tái sử dụng."""
    code_root = Path(code_root).resolve()
    out_zip = Path(out_zip)
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    skip_dirs = {"__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache", ".git", "build", "dist", ".venv", "venv"}

    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(code_root.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(code_root)
            if any(part in skip_dirs or part.endswith(".egg-info") for part in rel.parts):
                continue
            zf.write(p, arcname=f"{archive_prefix}/{rel.as_posix()}")
    return out_zip


def initialize_project_drive_folders(
    parent_drive_id: str,
    root_folder_name: str,
) -> Dict[str, str]:
    """Khởi tạo cấu trúc 3 thư mục chuẩn hoá cho dự án số hóa trên Google Drive."""
    norm_parent = normalize_drive_folder_ref(parent_drive_id)
    root_id, root_url = ensure_drive_folder(root_folder_name, norm_parent)
    units_id, _ = ensure_drive_folder("01_Don_Vi_Noi_Dung_DOCX", root_id)
    master_id, _ = ensure_drive_folder("02_Ban_Tong_Hop_Hoan_Chinh", root_id)
    code_id, _ = ensure_drive_folder("03_Ma_Nguon_Chuong_Trinh_Con", root_id)
    return {
        "root_id": root_id,
        "root_url": root_url,
        "units_id": units_id,
        "master_id": master_id,
        "code_id": code_id,
    }
