"""Rclone CLI Adapter Backend (OneDrive, Dropbox, MEGA, SFTP, Box, pCloud)."""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from karius_academic_system.core.config import FOLDER_MIME
from karius_academic_system.core.drive_base import DriveError
from kas_plugin_cloud_backends._common import (
    RCLONE_ID_PREFIX,
    _guess_mime,
    _matches_search_filter,
    _sanitize_rel_path,
)


def find_rclone_bin() -> str:
    env_bin = (os.environ.get("RCLONE_BIN") or "").strip()
    if env_bin and Path(env_bin).is_file():
        return env_bin
    found = shutil.which("rclone")
    if found:
        return found
    raise DriveError("Không tìm thấy lệnh `rclone` trong PATH. Cài đặt tại https://rclone.org hoặc đặt biến `RCLONE_BIN`.")


def is_rclone_available() -> bool:
    try:
        find_rclone_bin()
        return True
    except DriveError:
        return False


def list_rclone_remotes() -> List[str]:
    """Liệt kê danh sách các remote đã cấu hình trong `rclone` (vd: `onedrive:`, `dropbox:`, `mega:`)."""
    try:
        rbin = find_rclone_bin()
        proc = subprocess.run([rbin, "listremotes"], capture_output=True, text=True, timeout=15)
        if proc.returncode != 0:
            return []
        return [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
    except Exception:
        return []


def _resolve_safe_local_path(local_path: Path) -> Path:
    """Resolve local filesystem paths so no relative path starting with `-` is ever passed to rclone."""
    return Path(local_path).expanduser().resolve()


class RcloneBackend:
    """Adapter bọc `rclone` CLI theo `DriveProtocol` (mở khóa OneDrive, Dropbox, MEGA, SFTP...)."""

    backend_name = "rclone"

    def __init__(self, spec: str, *, rclone_bin: Optional[str] = None, timeout: int = 120) -> None:
        raw = (spec or "").strip()
        if raw.startswith("rclone:"):
            raw = raw[7:].strip()
        if ":" not in raw:
            raise DriveError(f"Định danh rclone không hợp lệ (cần dạng `rclone:ten_remote:thu_muc`): `{spec}`")
        remote, path = raw.split(":", 1)
        clean_remote = remote.strip()
        if not clean_remote or clean_remote.startswith("-"):
            raise DriveError(f"Tên remote rclone không hợp lệ: `{spec}`")
        self.remote = clean_remote
        self.base_path = _sanitize_rel_path(path)
        self.rclone_bin = rclone_bin or find_rclone_bin()
        self.timeout = max(10, int(timeout))
        self.root_id = f"{RCLONE_ID_PREFIX}."

    def _remote_spec(self, rel: str = "") -> str:
        clean = _sanitize_rel_path(rel, RCLONE_ID_PREFIX)
        joined = f"{self.base_path}/{clean}".strip("/") if self.base_path else clean
        return f"{self.remote}:{joined}"

    def _run(self, args: List[str]) -> str:
        proc = subprocess.run(
            [self.rclone_bin, *args],
            capture_output=True,
            text=True,
            timeout=self.timeout,
        )
        if proc.returncode != 0:
            raise DriveError(f"Lỗi rclone (`{' '.join(args[:3])}`): {(proc.stderr or proc.stdout).strip()[:300]}")
        return proc.stdout

    def ls(self, folder_id: str) -> List[dict]:
        rel = _sanitize_rel_path(folder_id, RCLONE_ID_PREFIX)
        out_raw = self._run(["lsjson", "--hash", self._remote_spec(rel)])
        rows = json.loads(out_raw or "[]")
        entries: List[dict] = []
        for row in rows:
            nm = str(row.get("Name") or "")
            if not nm:
                continue
            is_dir = bool(row.get("IsDir"))
            child_rel = f"{rel}/{nm}".strip("/")
            hashes = row.get("Hashes") or {}
            md5 = str(hashes.get("md5") or hashes.get("MD5") or hashes.get("sha1") or "")
            rec: Dict[str, Any] = {
                "id": f"{RCLONE_ID_PREFIX}{child_rel}",
                "name": nm,
                "mimeType": FOLDER_MIME if is_dir else (str(row.get("MimeType") or "") or _guess_mime(nm, False)),
                "modifiedTime": str(row.get("ModTime") or ""),
                "md5Checksum": md5,
                "parents": [f"{RCLONE_ID_PREFIX}{rel or '.'}"],
                "rel_path": child_rel,
            }
            if not is_dir:
                rec["size"] = str(int(row.get("Size") or 0))
            entries.append(rec)
        entries.sort(key=lambda x: (0 if x.get("mimeType") == FOLDER_MIME else 1, str(x.get("name", "")).lower()))
        return entries

    def stream_ls(
        self, folder_ids: Sequence[str], concurrency: int = 4, timeout: int = 600
    ) -> Tuple[Dict[str, List[dict]], Dict[str, str]]:
        ok: Dict[str, List[dict]] = {}
        err: Dict[str, str] = {}
        for fid in folder_ids:
            try:
                ok[fid] = self.ls(fid)
            except Exception as exc:
                err[fid] = str(exc)
        return ok, err

    def info(self, file_id: str) -> dict:
        rel = _sanitize_rel_path(file_id, RCLONE_ID_PREFIX)
        if not rel:
            return {"id": self.root_id, "name": self.remote, "mimeType": FOLDER_MIME, "modifiedTime": ""}
        out_raw = self._run(["lsjson", "--stat", "--hash", self._remote_spec(rel)])
        row = json.loads(out_raw or "{}")
        is_dir = bool(row.get("IsDir"))
        nm = str(row.get("Name") or rel.rsplit("/", 1)[-1])
        parent_rel = rel.rsplit("/", 1)[0] if "/" in rel else ""
        hashes = row.get("Hashes") or {}
        rec: Dict[str, Any] = {
            "id": f"{RCLONE_ID_PREFIX}{rel}",
            "name": nm,
            "mimeType": FOLDER_MIME if is_dir else (str(row.get("MimeType") or "") or _guess_mime(nm, False)),
            "modifiedTime": str(row.get("ModTime") or ""),
            "md5Checksum": str(hashes.get("md5") or hashes.get("MD5") or ""),
            "parents": [f"{RCLONE_ID_PREFIX}{parent_rel or '.'}"],
            "rel_path": rel,
        }
        if not is_dir:
            rec["size"] = str(int(row.get("Size") or 0))
        return rec

    def stream_info(self, file_ids: Sequence[str], concurrency: int = 4, timeout: int = 600) -> Dict[str, dict]:
        out: Dict[str, dict] = {}
        for fid in file_ids:
            with contextlib.suppress(Exception):
                out[fid] = self.info(fid)
        return out

    def capabilities(self, file_id: str, fields: str = "canMoveItemOutOfDrive,canEdit,canTrash") -> dict:
        return {"id": file_id, "capabilities": {"canMoveItemOutOfDrive": True, "canEdit": True, "canTrash": True}}

    def stream_capabilities(
        self,
        file_ids: Sequence[str],
        fields: str = "canMoveItemOutOfDrive,canEdit,canTrash",
        concurrency: int = 4,
        timeout: int = 600,
    ) -> Dict[str, dict]:
        return {fid: self.capabilities(fid, fields=fields) for fid in file_ids}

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
        rel = _sanitize_rel_path(parent_id or "", RCLONE_ID_PREFIX)
        rows = json.loads(self._run(["lsjson", "-R", self._remote_spec(rel)]) or "[]")
        results: List[dict] = []
        for row in rows:
            nm = str(row.get("Name") or "")
            is_dir = bool(row.get("IsDir"))
            p = str(row.get("Path") or nm)
            full_rel = f"{rel}/{p}".strip("/") if rel else p
            entry: Dict[str, Any] = {
                "id": f"{RCLONE_ID_PREFIX}{full_rel}",
                "name": nm,
                "mimeType": FOLDER_MIME if is_dir else _guess_mime(nm, False),
                "size": str(int(row.get("Size") or 0)),
                "modifiedTime": str(row.get("ModTime") or ""),
                "rel_path": full_rel,
            }
            if not _matches_search_filter(
                entry, name_exact=name_exact, name_contains=name_contains, file_type=file_type
            ):
                continue
            results.append(entry)
            if len(results) >= max_results:
                break
        return results

    def download(self, file_id: str, out: Path) -> Path:
        rel = _sanitize_rel_path(file_id, RCLONE_ID_PREFIX)
        resolved_out = _resolve_safe_local_path(out)
        resolved_out.parent.mkdir(parents=True, exist_ok=True)
        self._run(["copyto", self._remote_spec(rel), str(resolved_out)])
        return resolved_out

    def export(self, file_id: str, out: Path, fmt: str) -> Path:
        return self.download(file_id, out)

    def find_child(self, parent_id: str, name: str, folder_only: bool = False) -> Optional[dict]:
        for item in self.ls(parent_id):
            if item.get("name") == name:
                if folder_only and item.get("mimeType") != FOLDER_MIME:
                    continue
                return item
        return None

    def mkdir(self, name: str, parent_id: str) -> str:
        rel = f"{_sanitize_rel_path(parent_id, RCLONE_ID_PREFIX)}/{_sanitize_rel_path(name)}".strip("/")
        self._run(["mkdir", self._remote_spec(rel)])
        return f"{RCLONE_ID_PREFIX}{rel}"

    def ensure_folder(self, name: str, parent_id: str) -> str:
        existing = self.find_child(parent_id, name, folder_only=True)
        return str(existing["id"]) if existing else self.mkdir(name, parent_id)

    def upload(self, local: Path, parent_id: str, mime_type: Optional[str] = None) -> str:
        src = _resolve_safe_local_path(local)
        rel = f"{_sanitize_rel_path(parent_id, RCLONE_ID_PREFIX)}/{src.name}".strip("/")
        self._run(["copyto", str(src), self._remote_spec(rel)])
        return f"{RCLONE_ID_PREFIX}{rel}"

    def update(self, file_id: str, local: Path, mime_type: Optional[str] = None) -> None:
        src = _resolve_safe_local_path(local)
        rel = _sanitize_rel_path(file_id, RCLONE_ID_PREFIX)
        self._run(["copyto", str(src), self._remote_spec(rel)])

    def rename(self, file_id: str, new_name: str) -> None:
        rel = _sanitize_rel_path(file_id, RCLONE_ID_PREFIX)
        parent_rel = rel.rsplit("/", 1)[0] if "/" in rel else ""
        dst_rel = f"{parent_rel}/{_sanitize_rel_path(new_name)}".strip("/")
        self._run(["moveto", self._remote_spec(rel), self._remote_spec(dst_rel)])

    def move(self, file_id: str, new_parent_id: str) -> None:
        rel = _sanitize_rel_path(file_id, RCLONE_ID_PREFIX)
        dst_rel = f"{_sanitize_rel_path(new_parent_id, RCLONE_ID_PREFIX)}/{rel.rsplit('/', 1)[-1]}".strip("/")
        self._run(["moveto", self._remote_spec(rel), self._remote_spec(dst_rel)])

    def copy(self, file_id: str, new_name: str, parent_id: Optional[str] = None) -> str:
        rel = _sanitize_rel_path(file_id, RCLONE_ID_PREFIX)
        dst_parent = _sanitize_rel_path(parent_id, RCLONE_ID_PREFIX) if parent_id else (rel.rsplit("/", 1)[0] if "/" in rel else "")
        dst_rel = f"{dst_parent}/{_sanitize_rel_path(new_name)}".strip("/")
        self._run(["copyto", self._remote_spec(rel), self._remote_spec(dst_rel)])
        return f"{RCLONE_ID_PREFIX}{dst_rel}"

    def create_shortcut(self, target_id: str, parent_id: str, shortcut_name: Optional[str] = None) -> str:
        raise DriveError("Rclone backend chưa hỗ trợ tạo shortcut đám mây trực tiếp.")

    def batch_rename(self, items: List[Tuple[str, str]]) -> List[Tuple[str, bool, str]]:
        out = []
        for fid, nm in items:
            try:
                self.rename(fid, nm)
                out.append((fid, True, ""))
            except Exception as exc:
                out.append((fid, False, str(exc)))
        return out

    def batch_move(self, items: List[Tuple[str, str]], workers: int = 4) -> List[Tuple[str, bool, str]]:
        out = []
        for fid, dst in items:
            try:
                self.move(fid, dst)
                out.append((fid, True, ""))
            except Exception as exc:
                out.append((fid, False, str(exc)))
        return out

    def batch_copy(self, items: List[Tuple[str, str, str]], workers: int = 4) -> List[Tuple[str, str, bool, str]]:
        out = []
        for fid, nm, pid in items:
            try:
                nid = self.copy(fid, nm, pid)
                out.append((fid, nid, True, ""))
            except Exception as exc:
                out.append((fid, "", False, str(exc)))
        return out


__all__ = ["RcloneBackend", "find_rclone_bin", "is_rclone_available", "list_rclone_remotes"]
