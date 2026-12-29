"""Google Drive API v3 mutation operations: upload, mkdir, rename, move, copy, quarantine/trash, batch ops."""

from __future__ import annotations

import concurrent.futures as cf
import mimetypes
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional, Tuple

from karius_academic_system.core.config import FOLDER_MIME, SHORTCUT_MIME
from karius_academic_system.core.drive_base import DriveError


def _require_media_upload() -> Any:
    try:
        from googleapiclient.http import MediaFileUpload
    except ImportError as exc:
        raise DriveError(
            "Thiếu thư viện Google Drive API OAuth 2.0. Cài đặt bằng:\n"
            '  pip install "karius-academic-system[drive-api]"'
        ) from exc
    return MediaFileUpload


class DriveMutationsMixin:
    """Mixin implementing Drive v3 write/mutation operations for `GoogleDriveAPIClient`."""

    _service_factory: Optional[Callable[[], Any]]

    if TYPE_CHECKING:
        def _service(self) -> Any: ...
        def _exec(self, fn: Callable[[], Any], op_name: str = "api") -> Any: ...
        def info(self, file_id: str) -> dict: ...
        def find_child(self, parent_id: str, name: str, folder_only: bool = False) -> Optional[dict]: ...

    def mkdir(self, name: str, parent_id: str) -> str:
        """Create a folder inside `parent_id` and return its new Drive ID."""
        body = {"name": name, "mimeType": FOLDER_MIME, "parents": [parent_id]}

        def _call() -> Any:
            return self._service().files().create(body=body, fields="id", supportsAllDrives=True).execute()

        res = self._exec(_call, "mkdir") or {}
        fid = str(res.get("id", ""))
        if not fid:
            raise DriveError(f"Không xác định được ID thư mục vừa tạo: {name}")
        return fid

    def ensure_folder(self, name: str, parent_id: str) -> str:
        """Return existing child folder ID or create it inside `parent_id`."""
        found = self.find_child(parent_id, name, folder_only=True)
        return str(found["id"]) if found else self.mkdir(name, parent_id)

    def upload(self, local: Path, parent_id: str, mime_type: Optional[str] = None) -> str:
        """Upload a local file to `parent_id` and return the created Drive file ID."""
        local_p = Path(local)
        guessed, _ = mimetypes.guess_type(str(local_p))
        use_mime = mime_type or guessed or "application/octet-stream"
        body: Dict[str, Any] = {"name": local_p.name, "parents": [parent_id]}
        if mime_type:
            body["mimeType"] = mime_type

        if self._service_factory is None:
            media_cls = _require_media_upload()
            media: Any = media_cls(str(local_p), mimetype=use_mime, resumable=True)
        else:
            media = str(local_p)

        def _call() -> Any:
            return (
                self._service()
                .files()
                .create(body=body, media_body=media, fields="id", supportsAllDrives=True)
                .execute()
            )

        res = self._exec(_call, "upload") or {}
        return str(res.get("id", ""))

    def update(self, file_id: str, local: Path, mime_type: Optional[str] = None) -> None:
        """Overwrite an existing Drive file's binary content from a local file."""
        local_p = Path(local)
        guessed, _ = mimetypes.guess_type(str(local_p))
        use_mime = mime_type or guessed or "application/octet-stream"
        body: Dict[str, Any] = {}
        if mime_type:
            body["mimeType"] = mime_type

        if self._service_factory is None:
            media_cls = _require_media_upload()
            media: Any = media_cls(str(local_p), mimetype=use_mime, resumable=True)
        else:
            media = str(local_p)

        def _call() -> Any:
            return (
                self._service()
                .files()
                .update(fileId=file_id, body=body, media_body=media, fields="id", supportsAllDrives=True)
                .execute()
            )

        self._exec(_call, "update")

    def rename(self, file_id: str, new_name: str) -> None:
        """Rename a Drive file or folder in place."""
        def _call() -> Any:
            return (
                self._service()
                .files()
                .update(fileId=file_id, body={"name": new_name}, fields="id, name", supportsAllDrives=True)
                .execute()
            )

        self._exec(_call, "rename")

    def move(self, file_id: str, new_parent_id: str) -> None:
        """Move a Drive file or folder to `new_parent_id`."""
        meta = self.info(file_id)
        prev_parents = ",".join(meta.get("parents") or [])

        def _call() -> Any:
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
        """Copy a Drive file to `new_name` (optionally into `parent_id`)."""
        body: Dict[str, Any] = {"name": new_name}
        if parent_id:
            body["parents"] = [parent_id]

        def _call() -> Any:
            return self._service().files().copy(fileId=file_id, body=body, fields="id", supportsAllDrives=True).execute()

        res = self._exec(_call, "copy") or {}
        return str(res.get("id", ""))

    def create_shortcut(self, target_id: str, parent_id: str, shortcut_name: Optional[str] = None) -> str:
        """Create a Drive shortcut pointing to `target_id` inside `parent_id`."""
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

        def _call() -> Any:
            return self._service().files().create(body=body, fields="id", supportsAllDrives=True).execute()

        res = self._exec(_call, "create_shortcut") or {}
        return str(res.get("id", ""))

    def trash(self, file_id: str) -> None:
        """Move a Drive file or folder to Trash (reversible quarantine)."""
        def _call() -> Any:
            return (
                self._service()
                .files()
                .update(fileId=file_id, body={"trashed": True}, fields="id, trashed", supportsAllDrives=True)
                .execute()
            )

        self._exec(_call, "trash")

    def delete(self, file_id: str, *, permanent: bool = False) -> None:
        """Quarantine to Trash by default; permanently delete only when `permanent=True`."""
        if not permanent:
            self.trash(file_id)
            return

        def _call() -> Any:
            return self._service().files().delete(fileId=file_id, supportsAllDrives=True).execute()

        self._exec(_call, "delete")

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


__all__ = ["DriveMutationsMixin"]
