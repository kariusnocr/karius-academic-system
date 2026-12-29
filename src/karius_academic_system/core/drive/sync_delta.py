"""Google Drive Changes API (`pageToken`), bulk listing, search, and incremental delta sync."""

from __future__ import annotations

import concurrent.futures as cf
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional, Sequence, Tuple

from karius_academic_system.core.config import FOLDER_MIME
from karius_academic_system.core.drive_base import DriveError

_STREAM_LS_BATCH_SIZE = 20
_LS_FIELDS = "nextPageToken, files(id, name, mimeType, size, modifiedTime, parents, shortcutDetails)"
_CHANGES_FIELDS = (
    "nextPageToken, newStartPageToken, "
    "changes(fileId, removed, file(id, name, mimeType, size, modifiedTime, parents, trashed))"
)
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


class DriveSyncDeltaMixin:
    """Mixin implementing Changes API `pageToken`, incremental delta sync, bulk stream_ls, and search."""

    _service_factory: Optional[Callable[[], Any]]

    if TYPE_CHECKING:
        def _service(self) -> Any: ...
        def _exec(self, fn: Callable[[], Any], op_name: str = "api") -> Any: ...
        def _rest_get_json(self, path: str, params: Dict[str, Any], *, timeout: float = 25.0) -> Dict[str, Any]: ...
        def _get_pool(self, workers: int) -> cf.ThreadPoolExecutor: ...
        def _ls_query(self, q: str, op_name: str = "ls") -> List[dict]: ...
        def ls(self, folder_id: str) -> List[dict]: ...
        def info(self, file_id: str) -> dict: ...
        def capabilities(self, file_id: str, fields: str = "canMoveItemOutOfDrive,canEdit,canTrash") -> dict: ...

    @staticmethod
    def _escape_q(val: str) -> str:
        return val.replace("\\", "\\\\").replace("'", "\\'")

    def _ls_batch_parents(self, batch_ids: Sequence[str]) -> Tuple[Dict[str, List[dict]], Dict[str, str]]:
        if len(batch_ids) == 1:
            fid = batch_ids[0]
            try:
                return {fid: self.ls(fid)}, {}
            except DriveError as exc:
                return {}, {fid: str(exc)}
        clauses = " or ".join(f"'{self._escape_q(fid)}' in parents" for fid in batch_ids)
        try:
            items = self._ls_query(f"({clauses}) and trashed = false", "stream_ls_batch")
            grouped: Dict[str, List[dict]] = {fid: [] for fid in batch_ids}
            for it in items:
                for pid in it.get("parents") or []:
                    if pid in grouped:
                        grouped[pid].append(it)
            return grouped, {}
        except DriveError:
            out_map: Dict[str, List[dict]] = {}
            err_map: Dict[str, str] = {}
            for fid in batch_ids:
                try:
                    out_map[fid] = self.ls(fid)
                except DriveError as exc:
                    err_map[fid] = str(exc)
            return out_map, err_map

    def stream_ls(
        self, folder_ids: Sequence[str], concurrency: int = 16, timeout: int = 600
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

            def _one(fid: str) -> Tuple[str, Optional[List[dict]], str]:
                try:
                    return fid, self.ls(fid), ""
                except DriveError as exc:
                    return fid, None, str(exc)

            pool = self._get_pool(max(1, min(int(concurrency), 12, len(unique_ids))))
            for fid, items, err in pool.map(_one, unique_ids):
                if items is not None:
                    out_map[fid] = items
                else:
                    err_map[fid] = err
            return out_map, err_map

        batches = [unique_ids[i : i + _STREAM_LS_BATCH_SIZE] for i in range(0, len(unique_ids), _STREAM_LS_BATCH_SIZE)]
        if len(batches) == 1:
            return self._ls_batch_parents(batches[0])
        pool = self._get_pool(max(1, min(int(concurrency), 10, len(batches))))
        for b_out, b_err in pool.map(self._ls_batch_parents, batches):
            out_map.update(b_out)
            err_map.update(b_err)
        return out_map, err_map

    def _stream_fetch_dict(
        self, file_ids: Sequence[str], fetcher: Callable[[str], dict], concurrency: int = 16
    ) -> Dict[str, dict]:
        unique_ids = list(dict.fromkeys(fid for fid in file_ids if fid))
        if not unique_ids:
            return {}

        def _one(fid: str) -> Tuple[str, Optional[dict]]:
            try:
                return fid, fetcher(fid)
            except DriveError:
                return fid, None

        with cf.ThreadPoolExecutor(max_workers=max(1, min(int(concurrency), 16, len(unique_ids)))) as pool:
            return {fid: data for fid, data in pool.map(_one, unique_ids) if isinstance(data, dict)}

    def stream_info(self, file_ids: Sequence[str], concurrency: int = 16, timeout: int = 600) -> Dict[str, dict]:
        return self._stream_fetch_dict(file_ids, self.info, concurrency=concurrency)

    def stream_capabilities(
        self, file_ids: Sequence[str], fields: str = "canMoveItemOutOfDrive,canEdit,canTrash", concurrency: int = 16, timeout: int = 600
    ) -> Dict[str, dict]:
        return self._stream_fetch_dict(file_ids, lambda fid: self.capabilities(fid, fields), concurrency=concurrency)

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

            def _call(pt: Optional[str] = page_token, ps: int = page_size) -> Any:
                return (
                    self._service().files().list(
                        q=q, orderBy="modifiedTime desc", pageSize=ps, pageToken=pt, fields=_LS_FIELDS,
                        supportsAllDrives=True, includeItemsFromAllDrives=True,
                    ).execute()
                )

            res = self._exec(_call, "search") or {}
            collected.extend(res.get("files") or [])
            page_token = res.get("nextPageToken")
            if not page_token:
                break
        return collected[:target_max]

    def get_start_page_token(self) -> str:
        """Fetch current Drive `startPageToken` to anchor incremental change tracking."""
        if self._service_factory is None:
            def _call() -> Any:
                return self._rest_get_json("/drive/v3/changes/startPageToken", {"supportsAllDrives": "true"})
        else:
            def _call() -> Any:
                return self._service().changes().getStartPageToken(supportsAllDrives=True).execute()
        res = self._exec(_call, "changes.getStartPageToken") or {}
        return str(res.get("startPageToken") or "")

    def list_changes(self, page_token: str, max_pages: int = 50) -> Tuple[List[dict], str]:
        """List all Drive changes since `page_token` and return `(changes, next_start_page_token)`."""
        changes: List[dict] = []
        token: Optional[str] = page_token
        new_start = page_token
        pages = 0
        while token and pages < max_pages:
            pages += 1

            def _call(pt: Optional[str] = token) -> Any:
                return (
                    self._service().changes().list(
                        pageToken=pt, pageSize=1000, fields=_CHANGES_FIELDS,
                        supportsAllDrives=True, includeItemsFromAllDrives=True, includeRemoved=True,
                    ).execute()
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

    def sync_delta(self, page_token: Optional[str] = None, *, max_pages: int = 50) -> Dict[str, Any]:
        """Run an incremental Changes API sync step and partition into upserted vs removed items."""
        tok = str(page_token or "").strip()
        if not tok:
            return {
                "ok": True, "initialized": True, "page_token": self.get_start_page_token(),
                "changes": [], "upserted": [], "removed": [],
            }
        changes, next_token = self.list_changes(tok, max_pages=max_pages)
        return {
            "ok": True, "initialized": False, "page_token": next_token, "changes": changes,
            "upserted": [c for c in changes if not c.get("removed")],
            "removed": [c for c in changes if c.get("removed")],
        }


__all__ = ["DriveSyncDeltaMixin"]
