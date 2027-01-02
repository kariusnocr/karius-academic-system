"""Folder/Item CRUD, O(1) delta sync, SQL GROUP BY stats, batched tags, and documents/chunks repository."""

from __future__ import annotations

import contextlib
import hashlib
import json
import sqlite3
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from karius_academic_system.core.config import FOLDER_MIME
from karius_academic_system.core.utils import nfc, now_utc_iso
from karius_academic_system.store import media_repo
from karius_academic_system.store.fts import (
    build_formula_fts_tokens,
    count_formulas,
    new_doc_uid,
    normalize_fts_text,
    split_text_chunks,
)
from karius_academic_system.store.sqlite_core import SQLiteCore


def _escape_like(val: str) -> str:
    return str(val or "").replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class ItemsRepo:
    """Repository for folders, items, O(1) delta sync, SQL GROUP BY stats, and documents/chunks."""

    def __init__(self, core: SQLiteCore) -> None:
        self._core = core

    @property
    def _conn(self) -> sqlite3.Connection:
        return self._core._conn

    @property
    def _lock(self) -> Any:
        return self._core._lock

    # -- Index import / export ----------------------------------------------
    def import_index_dict(self, index: Dict[str, Dict[str, Any]], rebuild_fts: bool = True) -> Dict[str, int]:
        """Atomically import a full `storage_index` dict into SQLite."""
        folder_rows: List[Tuple[str, str, int, str, str, str]] = []
        item_rows: List[Tuple[str, str, str, str, str, int, str, str]] = []
        fts_rows: List[Tuple[str, str, str, str, str]] = []
        seen_item_ids: set[str] = set()

        for fpath, meta in index.items():
            clean_p = nfc(fpath)
            fid = str(meta.get("id", ""))
            depth = int(meta.get("depth", clean_p.count("/")))
            parent_p = clean_p.rsplit("/", 1)[0] if "/" in clean_p else ""
            name = clean_p.rsplit("/", 1)[-1]
            folder_rows.append((clean_p, fid, depth, parent_p, name, str(meta.get("modifiedTime", "") or "")))

            for it in meta.get("items", []):
                iid = str(it.get("id", ""))
                if not iid or iid in seen_item_ids:
                    continue
                seen_item_ids.add(iid)
                nm = nfc(str(it.get("name", "")))
                nm_ascii = normalize_fts_text(nm)
                mime = str(it.get("mimeType", ""))
                try:
                    sz = int(it.get("size") or 0)
                except (TypeError, ValueError):
                    sz = 0
                mod = str(it.get("modifiedTime", "") or "")
                extra = {k: v for k, v in it.items() if k not in {"id", "name", "mimeType", "size", "modifiedTime"}}
                item_rows.append((iid, clean_p, nm, nm_ascii, mime, sz, mod, json.dumps(extra, ensure_ascii=False)))
                if rebuild_fts:
                    fts_rows.append((iid, nm, nm_ascii, clean_p, ""))

        with self._lock:
            cur = self._conn.cursor()
            cur.execute("BEGIN")
            try:
                cur.execute("DELETE FROM folders")
                cur.execute("DELETE FROM items")
                cur.executemany(
                    "INSERT INTO folders(path, id, depth, parent_path, name, modified_time) VALUES (?, ?, ?, ?, ?, ?)",
                    folder_rows,
                )
                cur.executemany(
                    "INSERT OR REPLACE INTO items(id, parent_path, name, name_ascii, mime_type, size, modified_time, extra_json) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    item_rows,
                )
                if rebuild_fts:
                    kept = {r[0]: r[1] for r in cur.execute("SELECT item_id, keywords FROM items_fts WHERE keywords != ''").fetchall()}
                    cur.execute("DELETE FROM items_fts")
                    cur.executemany(
                        "INSERT INTO items_fts(item_id, name, name_ascii, parent_path, keywords) VALUES (?, ?, ?, ?, ?)",
                        [(a, b, c, d, kept.get(a, e)) for (a, b, c, d, e) in fts_rows],
                    )
                self._relink_orphan_documents(cur)
                cur.execute(
                    "INSERT INTO kv_meta(key, value, updated_at) VALUES (?, ?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                    ("last_import_utc", json.dumps(now_utc_iso()), now_utc_iso()),
                )
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
        return {"folders": len(folder_rows), "items": len(item_rows)}

    def export_index_dict(self, branch: Optional[str] = None) -> Dict[str, Dict[str, Any]]:
        """Export SQLite tables back into the canonical `storage_index` dict."""
        with self._lock:
            if branch:
                prefix_like = _escape_like(branch.rstrip("/")) + "/%"
                f_rows = self._conn.execute(
                    "SELECT path, id, depth FROM folders WHERE path = ? OR path LIKE ? ESCAPE '\\'", (branch, prefix_like)
                ).fetchall()
                i_rows = self._conn.execute(
                    "SELECT id, parent_path, name, mime_type, size, modified_time, extra_json "
                    "FROM items WHERE parent_path = ? OR parent_path LIKE ? ESCAPE '\\'",
                    (branch, prefix_like),
                ).fetchall()
            else:
                f_rows = self._conn.execute("SELECT path, id, depth FROM folders").fetchall()
                i_rows = self._conn.execute(
                    "SELECT id, parent_path, name, mime_type, size, modified_time, extra_json FROM items"
                ).fetchall()

        index: Dict[str, Dict[str, Any]] = {r["path"]: {"id": r["id"], "depth": r["depth"], "items": []} for r in f_rows}
        for r in i_rows:
            parent = r["parent_path"]
            if parent not in index:
                continue
            rec: Dict[str, Any] = {"id": r["id"], "name": r["name"], "mimeType": r["mime_type"]}
            if r["size"]:
                rec["size"] = r["size"]
            if r["modified_time"]:
                rec["modifiedTime"] = r["modified_time"]
            if r["extra_json"] and r["extra_json"] != "{}":
                with contextlib.suppress(Exception):
                    rec.update(json.loads(r["extra_json"]))
            index[parent]["items"].append(rec)
        return index

    def has_index(self) -> bool:
        with self._lock:
            row = self._conn.execute("SELECT COUNT(*) AS c FROM folders").fetchone()
        return bool(row and row["c"] > 0)

    # -- O(1) Delta Sync ----------------------------------------------------
    def upsert_item_delta(self, item_dict: Dict[str, Any], parent_path: str) -> Dict[str, Any]:
        """O(1) incremental upsert of a single file/folder into `items`, `folders`, and `items_fts`."""
        iid = str(item_dict.get("id") or "").strip()
        if not iid:
            raise ValueError("`item_dict['id']` must not be empty for upsert_item_delta.")
        clean_parent = nfc(str(parent_path or "")).strip("/")
        nm = nfc(str(item_dict.get("name") or "")).strip()
        nm_ascii = normalize_fts_text(nm)
        mime = str(item_dict.get("mimeType") or item_dict.get("mime_type") or "")
        try:
            sz = int(item_dict.get("size") or 0)
        except (TypeError, ValueError):
            sz = 0
        mod = str(item_dict.get("modifiedTime") or item_dict.get("modified_time") or "")
        extra = {
            k: v
            for k, v in item_dict.items()
            if k not in {"id", "name", "mimeType", "mime_type", "size", "modifiedTime", "modified_time"}
        }
        is_folder = mime == FOLDER_MIME

        with self._lock:
            cur = self._conn.cursor()
            cur.execute("BEGIN")
            try:
                if clean_parent:
                    p_parent = clean_parent.rsplit("/", 1)[0] if "/" in clean_parent else ""
                    p_name = clean_parent.rsplit("/", 1)[-1]
                    cur.execute(
                        "INSERT OR IGNORE INTO folders(path, id, depth, parent_path, name, modified_time) VALUES (?, ?, ?, ?, ?, '')",
                        (clean_parent, f"dir:{clean_parent}", clean_parent.count("/"), p_parent, p_name),
                    )
                if is_folder and nm:
                    folder_path = f"{clean_parent}/{nm}" if clean_parent else nm
                    cur.execute(
                        "INSERT INTO folders(path, id, depth, parent_path, name, modified_time) VALUES (?, ?, ?, ?, ?, ?) "
                        "ON CONFLICT(path) DO UPDATE SET id=excluded.id, depth=excluded.depth, "
                        "parent_path=excluded.parent_path, name=excluded.name, modified_time=excluded.modified_time",
                        (folder_path, iid, folder_path.count("/"), clean_parent, nm, mod),
                    )
                cur.execute(
                    "INSERT INTO items(id, parent_path, name, name_ascii, mime_type, size, modified_time, extra_json) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(id) DO UPDATE SET parent_path=excluded.parent_path, name=excluded.name, "
                    "name_ascii=excluded.name_ascii, mime_type=excluded.mime_type, size=excluded.size, "
                    "modified_time=excluded.modified_time, extra_json=excluded.extra_json",
                    (iid, clean_parent, nm, nm_ascii, mime, sz, mod, json.dumps(extra, ensure_ascii=False)),
                )
                kw_row = cur.execute("SELECT keywords FROM items_fts WHERE item_id = ?", (iid,)).fetchone()
                kept_kw = str(kw_row["keywords"]) if kw_row and kw_row["keywords"] else ""
                cur.execute("DELETE FROM items_fts WHERE item_id = ?", (iid,))
                cur.execute(
                    "INSERT INTO items_fts(item_id, name, name_ascii, parent_path, keywords) VALUES (?, ?, ?, ?, ?)",
                    (iid, nm, nm_ascii, clean_parent, kept_kw),
                )
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
        return {"ok": True, "id": iid, "parent_path": clean_parent, "name": nm, "is_folder": is_folder}

    @staticmethod
    def _delete_doc_uid_dependents(cur: sqlite3.Cursor, doc_uids: Sequence[str], item_ids: Sequence[str]) -> None:
        iph = ",".join("?" for _ in item_ids)
        with contextlib.suppress(sqlite3.OperationalError):
            cur.execute(f"DELETE FROM annotations WHERE item_id IN ({iph})", item_ids)
        if not doc_uids:
            return
        dph = ",".join("?" for _ in doc_uids)
        for sql, params in (
            (f"DELETE FROM document_tags WHERE doc_uid IN ({dph})", doc_uids),
            (f"DELETE FROM kg_triples WHERE doc_uid IN ({dph})", doc_uids),
            (f"DELETE FROM knowledge_links WHERE (source_kind = 'doc' AND source_id IN ({dph})) OR (target_kind = 'doc' AND target_id IN ({dph}))", [*doc_uids, *doc_uids]),
            (f"DELETE FROM annotations WHERE doc_uid IN ({dph})", doc_uids),
            (f"DELETE FROM collection_items WHERE doc_uid IN ({dph})", doc_uids),
            (f"DELETE FROM citations WHERE doc_uid IN ({dph})", doc_uids),
        ):
            with contextlib.suppress(sqlite3.OperationalError):
                cur.execute(sql, params)

    def _delete_item_cascade(self, cur: sqlite3.Cursor, item_ids: Sequence[str]) -> None:
        for start in range(0, len(item_ids), 400):
            batch = list(item_ids[start : start + 400])
            ph = ",".join("?" for _ in batch)
            doc_uids = [str(r[0]) for r in cur.execute(f"SELECT doc_uid FROM documents WHERE item_id IN ({ph})", batch).fetchall() if r[0]]
            cids = [(int(r[0]),) for r in cur.execute(f"SELECT chunk_id FROM doc_chunks WHERE item_id IN ({ph})", batch).fetchall()]
            if cids:
                if self._core.has_sqlite_vec:
                    with contextlib.suppress(Exception):
                        cur.executemany("DELETE FROM chunks_vec0 WHERE chunk_id = ?", cids)
                cur.executemany("DELETE FROM chunk_vectors_v2 WHERE chunk_id = ?", cids)
            if self._core.has_chunks_fts:
                cur.execute(f"DELETE FROM chunks_fts WHERE item_id IN ({ph})", batch)
            cur.execute(f"DELETE FROM doc_chunks WHERE item_id IN ({ph})", batch)
            cur.execute(f"DELETE FROM documents WHERE item_id IN ({ph})", batch)
            self._delete_doc_uid_dependents(cur, doc_uids, batch)
            cur.execute(f"DELETE FROM media_segments WHERE file_id IN ({ph})", batch)
            cur.execute(f"DELETE FROM document_tags WHERE file_id IN ({ph})", batch)
            cur.execute(f"DELETE FROM items_fts WHERE item_id IN ({ph})", batch)
            cur.execute(f"DELETE FROM items WHERE id IN ({ph})", batch)

    def delete_item_delta(self, item_id_or_path: str) -> Dict[str, Any]:
        """O(1) incremental delete by `item_id` or folder/file path with cascading cleanup."""
        key = nfc(str(item_id_or_path or "")).strip()
        if not key:
            return {"ok": False, "deleted_items": 0, "deleted_folders": 0}
        with self._lock:
            cur = self._conn.cursor()
            cur.execute("BEGIN")
            try:
                target_item_ids: List[str] = []
                folder_paths: List[str] = []
                item_row = cur.execute("SELECT id, parent_path, name, mime_type FROM items WHERE id = ?", (key,)).fetchone()
                if item_row is None and "/" in key:
                    parent_p, base_nm = key.rsplit("/", 1)
                    item_row = cur.execute(
                        "SELECT id, parent_path, name, mime_type FROM items WHERE parent_path = ? AND name = ?",
                        (parent_p, base_nm),
                    ).fetchone()
                if item_row is not None:
                    target_item_ids.append(str(item_row["id"]))
                    if item_row["mime_type"] == FOLDER_MIME:
                        fpath = f"{item_row['parent_path']}/{item_row['name']}" if item_row["parent_path"] else str(item_row["name"])
                        folder_paths.append(fpath)

                clean_path = key.strip("/")
                f_row = cur.execute("SELECT path, id FROM folders WHERE path = ? OR id = ?", (clean_path, key)).fetchone()
                if f_row is not None:
                    folder_paths.append(str(f_row["path"]))
                    if str(f_row["id"]) not in target_item_ids and cur.execute("SELECT 1 FROM items WHERE id = ?", (f_row["id"],)).fetchone():
                        target_item_ids.append(str(f_row["id"]))

                del_folders = 0
                for fp in dict.fromkeys(folder_paths):
                    prefix_like = _escape_like(fp.rstrip("/")) + "/%"
                    desc = cur.execute("SELECT id FROM items WHERE parent_path = ? OR parent_path LIKE ? ESCAPE '\\'", (fp, prefix_like)).fetchall()
                    target_item_ids.extend(str(r[0]) for r in desc)
                    del_folders += max(0, int(cur.execute("DELETE FROM folders WHERE path = ? OR path LIKE ? ESCAPE '\\'", (fp, prefix_like)).rowcount or 0))

                unique_ids = list(dict.fromkeys(target_item_ids))
                self._delete_item_cascade(cur, unique_ids)
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
        return {"ok": True, "deleted_items": len(unique_ids), "deleted_folders": del_folders}

    # -- Fast SQL GROUP BY Stats & Batched Tags -----------------------------
    def stats_summary(self) -> Dict[str, Any]:
        """Fast pure-SQL GROUP BY vault statistics without scanning rows in Python."""
        from karius_academic_system.core import config as _cfg

        with self._lock:
            total_folders = int(self._conn.execute("SELECT COUNT(*) FROM folders").fetchone()[0] or 0)
            agg = self._conn.execute(
                "SELECT COUNT(*) AS cnt, COALESCE(SUM(size), 0) AS total_bytes FROM items WHERE mime_type != ?",
                (FOLDER_MIME,),
            ).fetchone()
            root_row = self._conn.execute("SELECT path FROM folders WHERE depth = 0 LIMIT 1").fetchone()
            eff_root = str(root_row["path"]) if root_row else _cfg.ROOT_NAME
            root_prefix = f"{eff_root}/" if eff_root else ""
            plen = len(root_prefix)
            if root_prefix:
                branch_expr = (
                    "CASE WHEN SUBSTR(parent_path, 1, ?) = ? THEN "
                    "CASE WHEN INSTR(SUBSTR(parent_path, ?), '/') > 0 "
                    "THEN SUBSTR(SUBSTR(parent_path, ?), 1, INSTR(SUBSTR(parent_path, ?), '/') - 1) "
                    "ELSE SUBSTR(parent_path, ?) END ELSE '(gốc)' END"
                )
                params: List[Any] = [plen, root_prefix, plen + 1, plen + 1, plen + 1, plen + 1, FOLDER_MIME, FOLDER_MIME, FOLDER_MIME]
            else:
                branch_expr = (
                    "CASE WHEN INSTR(parent_path, '/') > 0 "
                    "THEN SUBSTR(parent_path, 1, INSTR(parent_path, '/') - 1) ELSE '(gốc)' END"
                )
                params = [FOLDER_MIME, FOLDER_MIME, FOLDER_MIME]
            grouped = self._conn.execute(
                f"SELECT {branch_expr} AS branch, "
                "SUM(CASE WHEN mime_type = ? THEN 1 ELSE 0 END) AS folder_cnt, "
                "SUM(CASE WHEN mime_type != ? THEN 1 ELSE 0 END) AS file_cnt, "
                "COALESCE(SUM(CASE WHEN mime_type != ? THEN size ELSE 0 END), 0) AS bytes_sum "
                "FROM items GROUP BY branch",
                params,
            ).fetchall()
            last_import = self._core.get_meta("last_import_utc", "")

        by_branch = {
            str(r["branch"] or "(gốc)"): {
                "folders": int(r["folder_cnt"] or 0),
                "files": int(r["file_cnt"] or 0),
                "bytes": int(r["bytes_sum"] or 0),
            }
            for r in grouped
        }
        return {
            "db_path": str(self._core.path),
            "db_size_bytes": self._core.path.stat().st_size if self._core.path.exists() else 0,
            "total_folders": max(0, total_folders - 1),
            "total_files": int(agg["cnt"] or 0),
            "total_bytes": int(agg["total_bytes"] or 0),
            "last_import_utc": last_import,
            "branches": by_branch,
        }

    def get_tags_for_files(self, file_ids: Iterable[str]) -> Dict[str, List[str]]:
        """Batched `WHERE file_id IN (...)` unified v4+v10 tag lookup (zero full-table scan)."""
        return media_repo.get_tags_for_files(self._conn, self._lock, file_ids)

    # -- Documents & Chunks -------------------------------------------------
    def _relink_orphan_documents(self, cur: sqlite3.Cursor) -> int:
        orphans = cur.execute(
            "SELECT doc_uid, item_id, size, modified_time, sha256 FROM documents WHERE item_id NOT IN (SELECT id FROM items)"
        ).fetchall()
        relinked = 0
        claimed: set[str] = set()
        for o in orphans:
            if int(o["size"] or 0) <= 0:
                continue
            rows = cur.execute(
                "SELECT id FROM items WHERE size = ? AND modified_time = ? AND id NOT IN (SELECT item_id FROM documents)",
                (o["size"], o["modified_time"]),
            ).fetchall()
            cands = [r["id"] for r in rows if r["id"] not in claimed]
            same = [x for x in orphans if x["size"] == o["size"] and x["modified_time"] == o["modified_time"]]
            if len(cands) == 1 and len(same) == 1:
                new_id = cands[0]
                claimed.add(new_id)
                cur.execute("UPDATE documents SET item_id = ? WHERE doc_uid = ?", (new_id, o["doc_uid"]))
                cur.execute("UPDATE doc_chunks SET item_id = ? WHERE item_id = ?", (new_id, o["item_id"]))
                if self._core.has_chunks_fts:
                    cur.execute("UPDATE chunks_fts SET item_id = ? WHERE item_id = ?", (new_id, o["item_id"]))
                cur.execute("UPDATE annotations SET item_id = ? WHERE doc_uid = ?", (new_id, o["doc_uid"]))
                relinked += 1
        if self._core.has_chunks_fts:
            cur.execute("DELETE FROM chunks_fts WHERE item_id NOT IN (SELECT id FROM items)")
        cur.execute("DELETE FROM chunk_vectors_v2 WHERE chunk_id IN (SELECT chunk_id FROM doc_chunks WHERE item_id NOT IN (SELECT id FROM items))")
        cur.execute("DELETE FROM doc_chunks WHERE item_id NOT IN (SELECT id FROM items)")
        cur.execute("DELETE FROM documents WHERE item_id NOT IN (SELECT id FROM items)")
        return relinked

    def get_doc_uid(self, item_id: str) -> str:
        with self._lock:
            row = self._conn.execute("SELECT doc_uid FROM documents WHERE item_id = ?", (item_id,)).fetchone()
        return str(row["doc_uid"]) if row else ""

    def ensure_doc_uid(self, item_id: str) -> str:
        with self._lock:
            row = self._conn.execute("SELECT doc_uid FROM documents WHERE item_id = ?", (item_id,)).fetchone()
            if row:
                return str(row["doc_uid"])
            item = self._conn.execute("SELECT size, modified_time FROM items WHERE id = ?", (item_id,)).fetchone()
            uid, now = new_doc_uid(), now_utc_iso()
            self._conn.execute(
                "INSERT INTO documents(doc_uid, item_id, size, modified_time, sha256, content_status, chunk_count, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, '', 'metadata_only', 0, ?, ?)",
                (uid, item_id, int(item["size"]) if item else 0, str(item["modified_time"]) if item else "", now, now),
            )
            self._conn.commit()
            return uid

    def get_document(self, doc_uid_or_item_id: str) -> Optional[Dict[str, Any]]:
        key = str(doc_uid_or_item_id or "").strip()
        if not key:
            return None
        with self._lock:
            row = self._conn.execute(
                "SELECT d.doc_uid, d.item_id, d.size, d.modified_time, d.sha256, d.content_status, "
                "d.chunk_count, d.is_starred, d.language, d.formula_count, d.created_at, d.updated_at, "
                "i.name, i.parent_path, i.mime_type, i.extra_json "
                "FROM documents d LEFT JOIN items i ON i.id = d.item_id WHERE d.doc_uid = ? OR d.item_id = ? LIMIT 1",
                (key, key),
            ).fetchone()
            if row:
                return dict(row)
            item = self._conn.execute(
                "SELECT id AS item_id, name, parent_path, mime_type, size, modified_time, extra_json FROM items WHERE id = ? LIMIT 1",
                (key,),
            ).fetchone()
        if item:
            d = dict(item)
            d.setdefault("doc_uid", "")
            d.setdefault("chunk_count", 0)
            return d
        return None

    def get_doc_chunks(self, doc_uid_or_item_id: str, limit: int = 200) -> List[Dict[str, Any]]:
        key = str(doc_uid_or_item_id or "").strip()
        if not key:
            return []
        with self._lock:
            rows = self._conn.execute(
                "SELECT chunk_id, item_id, doc_uid, chunk_index, page_no, heading, locator, "
                "text_content, formula_tokens, embed_model, updated_at "
                "FROM doc_chunks WHERE doc_uid = ? OR item_id = ? ORDER BY chunk_index ASC LIMIT ?",
                (key, key, max(1, int(limit))),
            ).fetchall()
        return [dict(r) for r in rows]

    def _collect_preserved_vectors(
        self, cur: sqlite3.Cursor, item_id: str, now: str
    ) -> Tuple[Dict[str, Tuple[str, bytes]], Dict[str, List[Tuple[str, int, bytes, str]]]]:
        prev_legacy: Dict[str, Tuple[str, bytes]] = {}
        prev_v2: Dict[str, List[Tuple[str, int, bytes, str]]] = {}
        old_rows = cur.execute(
            "SELECT chunk_id, chunk_sha256, embed_model, vector_f32 FROM doc_chunks WHERE item_id = ?", (item_id,)
        ).fetchall()
        old_cids = [int(r["chunk_id"]) for r in old_rows]
        for ocr in old_rows:
            csha = str(ocr["chunk_sha256"] or "")
            if csha and ocr["vector_f32"] is not None and str(ocr["embed_model"] or ""):
                prev_legacy.setdefault(csha, (str(ocr["embed_model"]), bytes(ocr["vector_f32"])))
        if old_cids:
            ph = ",".join("?" for _ in old_cids)
            for vr in cur.execute(
                f"SELECT space_id, dim, vector, chunk_sha256, updated_at FROM chunk_vectors_v2 WHERE chunk_id IN ({ph})",
                old_cids,
            ).fetchall():
                vsha = str(vr["chunk_sha256"] or "")
                if vsha and vr["vector"] is not None:
                    prev_v2.setdefault(vsha, []).append(
                        (str(vr["space_id"]), int(vr["dim"]), bytes(vr["vector"]), str(vr["updated_at"] or now))
                    )
            cur.execute(f"DELETE FROM chunk_vectors_v2 WHERE chunk_id IN ({ph})", old_cids)
        return prev_legacy, prev_v2

    def upsert_doc_chunks(
        self,
        item_id: str,
        text: str,
        *,
        size: Optional[int] = None,
        modified_time: Optional[str] = None,
        sha256: str = "",
        language: str = "",
        chunks: Optional[Sequence[Tuple[Any, ...]]] = None,
    ) -> Dict[str, Any]:
        """Replace document chunks while preserving `doc_uid`, `chunk_sha256` vectors, formula tokens, and FTS5."""
        parts = list(chunks) if chunks is not None else split_text_chunks(text)
        now = now_utc_iso()
        total_formulas = 0
        with self._lock:
            cur = self._conn.cursor()
            row = cur.execute("SELECT name, size, modified_time FROM items WHERE id = ?", (item_id,)).fetchone()
            item_name = str(row["name"]) if row and row["name"] else str(item_id)
            sz = int(size if size is not None else (row["size"] if row else 0) or 0)
            mt = str(modified_time if modified_time is not None else (row["modified_time"] if row else "") or "")
            old = cur.execute("SELECT doc_uid, created_at FROM documents WHERE item_id = ?", (item_id,)).fetchone()
            uid = str(old["doc_uid"]) if old else new_doc_uid()
            cur.execute("BEGIN")
            try:
                prev_legacy, prev_v2 = self._collect_preserved_vectors(cur, item_id, now)
                if self._core.has_chunks_fts:
                    cur.execute("DELETE FROM chunks_fts WHERE item_id = ?", (item_id,))
                cur.execute("DELETE FROM doc_chunks WHERE item_id = ?", (item_id,))
                for idx, raw_part in enumerate(parts):
                    page_no = int(raw_part[0])
                    heading = nfc(str(raw_part[1] or ""))
                    body = nfc(str(raw_part[2] or ""))
                    locator = str(raw_part[3]) if len(raw_part) >= 4 and raw_part[3] else (f"page:{page_no}" if page_no > 0 else "")
                    ascii_txt = normalize_fts_text(body)
                    formula_toks = build_formula_fts_tokens(body)
                    total_formulas += count_formulas(body)
                    chunk_sha = hashlib.sha256(f"{nfc(item_name)}\n{heading}\n{body}".encode()).hexdigest()
                    legacy_hit = prev_legacy.get(chunk_sha)
                    c = cur.execute(
                        "INSERT INTO doc_chunks(item_id, doc_uid, chunk_index, page_no, heading, locator, "
                        "text_content, text_ascii, formula_tokens, chunk_sha256, embed_model, vector_f32, updated_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            item_id, uid, idx, page_no, heading, locator, body, ascii_txt, formula_toks, chunk_sha,
                            legacy_hit[0] if legacy_hit else "", sqlite3.Binary(legacy_hit[1]) if legacy_hit else None, now,
                        ),
                    )
                    new_cid = int(c.lastrowid or 0)
                    if new_cid and chunk_sha in prev_v2:
                        seen_spaces: set[str] = set()
                        for sid, dim_i, vblob, vupd in prev_v2[chunk_sha]:
                            if sid not in seen_spaces:
                                seen_spaces.add(sid)
                                cur.execute(
                                    "INSERT OR REPLACE INTO chunk_vectors_v2(chunk_id, space_id, dim, vector, chunk_sha256, updated_at) "
                                    "VALUES (?, ?, ?, ?, ?, ?)",
                                    (new_cid, sid, dim_i, sqlite3.Binary(vblob), chunk_sha, vupd),
                                )
                    if self._core.has_chunks_fts:
                        cur.execute(
                            "INSERT INTO chunks_fts(chunk_id, item_id, text_ascii, formula_tokens) VALUES (?, ?, ?, ?)",
                            (new_cid, item_id, ascii_txt, formula_toks),
                        )
                cur.execute(
                    "INSERT INTO documents(doc_uid, item_id, size, modified_time, sha256, content_status, "
                    "chunk_count, language, formula_count, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(item_id) DO UPDATE SET size=excluded.size, modified_time=excluded.modified_time, "
                    "sha256=CASE WHEN excluded.sha256 != '' THEN excluded.sha256 ELSE documents.sha256 END, "
                    "content_status=excluded.content_status, chunk_count=excluded.chunk_count, "
                    "language=CASE WHEN excluded.language != '' THEN excluded.language ELSE documents.language END, "
                    "formula_count=excluded.formula_count, updated_at=excluded.updated_at",
                    (uid, item_id, sz, mt, sha256, "ok" if parts else "empty", len(parts), str(language or "").strip().lower(), total_formulas, old["created_at"] if old else now, now),
                )
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
        return {"doc_uid": uid, "chunks": len(parts), "formula_count": total_formulas}

    def delete_doc_chunks(self, item_id: str) -> None:
        with self._lock:
            cids = [(int(r[0]),) for r in self._conn.execute("SELECT chunk_id FROM doc_chunks WHERE item_id = ?", (item_id,)).fetchall()]
            if cids:
                if self._core.has_sqlite_vec:
                    with contextlib.suppress(Exception):
                        self._conn.executemany("DELETE FROM chunks_vec0 WHERE chunk_id = ?", cids)
                self._conn.executemany("DELETE FROM chunk_vectors_v2 WHERE chunk_id = ?", cids)
            if self._core.has_chunks_fts:
                self._conn.execute("DELETE FROM chunks_fts WHERE item_id = ?", (item_id,))
            self._conn.execute("DELETE FROM doc_chunks WHERE item_id = ?", (item_id,))
            self._conn.execute("DELETE FROM documents WHERE item_id = ?", (item_id,))
            self._conn.commit()

    def content_stats(self) -> Dict[str, int]:
        with self._lock:
            d = self._conn.execute("SELECT COUNT(*) AS c FROM documents").fetchone()["c"]
            c = self._conn.execute("SELECT COUNT(*) AS c FROM doc_chunks").fetchone()["c"]
        return {"documents": int(d), "chunks": int(c)}

    def rag_stats(self) -> Dict[str, Any]:
        with self._lock:
            d = self._conn.execute("SELECT COUNT(*) AS c FROM documents").fetchone()["c"]
            c = self._conn.execute("SELECT COUNT(*) AS c FROM doc_chunks").fetchone()["c"]
            e = self._conn.execute("SELECT COUNT(*) AS c FROM doc_chunks WHERE vector_f32 IS NOT NULL").fetchone()["c"]
            models = [r["embed_model"] for r in self._conn.execute("SELECT DISTINCT embed_model FROM doc_chunks WHERE embed_model != ''").fetchall()]
            v2_spaces = media_repo.list_embedding_spaces(self._conn, self._lock)
            media_segs = self._conn.execute("SELECT COUNT(*) AS c FROM media_segments").fetchone()["c"]
        return {
            "documents": int(d), "chunks": int(c), "embedded_chunks": int(e), "embed_models": models,
            "embedding_spaces": v2_spaces, "media_segments": int(media_segs),
            "has_fts5": bool(self._core.has_chunks_fts), "has_sqlite_vec": bool(self._core.has_sqlite_vec),
        }


__all__ = ["ItemsRepo"]
