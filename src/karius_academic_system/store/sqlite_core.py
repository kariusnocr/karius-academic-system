"""SQLite WAL connection core, PRAGMAs, Genesis schema bootstrap, `maintain_db()`, annotations, AI chats & Undo Journal."""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import os
import secrets
import shutil
import sqlite3
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from karius_academic_system.core.config import db_path
from karius_academic_system.core.models import UndoAction
from karius_academic_system.core.utils import now_stamp, now_utc_iso
from karius_academic_system.store.fts import new_doc_uid
from karius_academic_system.store.schema_v1 import auto_upgrade_legacy_db, get_schema_version


class SQLiteCore:
    """Core SQLite WAL connection manager, schema lifecycle, DB maintenance, annotations, chats, and Undo Journal."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = Path(path) if path else db_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path), timeout=15.0, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        try:
            self._configure_pragmas()
            self.has_fts5 = True
            self.has_chunks_fts = False
            self.has_notes_fts = False
            self.has_sqlite_vec = self._try_load_sqlite_vec()
            self._init_schema()
        except Exception:
            self._conn.close()
            raise

    def _configure_pragmas(self) -> None:
        for pragma in (
            "PRAGMA journal_mode = WAL",
            "PRAGMA synchronous = NORMAL",
            "PRAGMA foreign_keys = ON",
            "PRAGMA busy_timeout = 5000",
            "PRAGMA temp_store = MEMORY",
            "PRAGMA cache_size = -16384",
        ):
            self._conn.execute(pragma)

    def _try_load_sqlite_vec(self) -> bool:
        try:
            import sqlite_vec  # type: ignore

            self._conn.enable_load_extension(True)
            sqlite_vec.load(self._conn)
            self._conn.enable_load_extension(False)
            return True
        except Exception:
            with contextlib.suppress(Exception):
                self._conn.enable_load_extension(False)
            return False

    def _init_schema(self) -> None:
        with self._lock:
            self.has_fts5, self.has_chunks_fts, self.has_notes_fts = auto_upgrade_legacy_db(
                self._conn, db_file=self.path
            )
            self._conn.commit()

    def schema_version(self) -> int:
        with self._lock:
            return get_schema_version(self._conn)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def __enter__(self) -> "SQLiteCore":
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

    # -- KV metadata --------------------------------------------------------
    def set_meta(self, key: str, value: Any) -> None:
        payload = json.dumps(value, ensure_ascii=False)
        with self._lock:
            self._conn.execute(
                "INSERT INTO kv_meta(key, value, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                (key, payload, now_utc_iso()),
            )
            self._conn.commit()

    def get_meta(self, key: str, default: Any = None) -> Any:
        with self._lock:
            row = self._conn.execute("SELECT value FROM kv_meta WHERE key = ?", (key,)).fetchone()
        if not row:
            return default
        try:
            return json.loads(row["value"])
        except Exception:
            return default

    # -- Maintenance & Orphan Cleanup ---------------------------------------
    def _table_exists(self, table_name: str) -> bool:
        return bool(
            self._conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table_name,)).fetchone()
        )

    def maintain_db(self, *, vacuum: bool = False) -> Dict[str, Any]:
        """Clean orphaned rows across auxiliary tables, run `PRAGMA optimize`, and optionally `VACUUM`."""
        removed: Dict[str, int] = {}
        with self._lock:
            cur = self._conn.cursor()
            cur.execute("BEGIN")
            try:
                if self.has_sqlite_vec and self._table_exists("chunks_vec0"):
                    try:
                        c = cur.execute("DELETE FROM chunks_vec0 WHERE chunk_id NOT IN (SELECT chunk_id FROM doc_chunks)")
                        removed["chunks_vec0"] = max(0, int(c.rowcount or 0))
                    except sqlite3.OperationalError:
                        removed["chunks_vec0"] = 0
                else:
                    removed["chunks_vec0"] = 0

                if self._table_exists("chunk_vectors_v2"):
                    c = cur.execute("DELETE FROM chunk_vectors_v2 WHERE chunk_id NOT IN (SELECT chunk_id FROM doc_chunks)")
                    removed["chunk_vectors_v2"] = max(0, int(c.rowcount or 0))
                if self.has_chunks_fts and self._table_exists("chunks_fts"):
                    c = cur.execute("DELETE FROM chunks_fts WHERE chunk_id NOT IN (SELECT chunk_id FROM doc_chunks)")
                    removed["chunks_fts"] = max(0, int(c.rowcount or 0))

                cleanup_sql = {
                    "citations": "DELETE FROM citations WHERE doc_uid != '' AND doc_uid NOT IN (SELECT doc_uid FROM documents)",
                    "annotations": (
                        "DELETE FROM annotations WHERE (doc_uid != '' AND doc_uid NOT IN (SELECT doc_uid FROM documents)) "
                        "AND (item_id = '' OR item_id NOT IN (SELECT id FROM items))"
                    ),
                    "collection_items": "DELETE FROM collection_items WHERE doc_uid NOT IN (SELECT doc_uid FROM documents)",
                    "media_segments": "DELETE FROM media_segments WHERE file_id NOT IN (SELECT id FROM items)",
                    "knowledge_links": (
                        "DELETE FROM knowledge_links WHERE "
                        "(source_kind = 'note' AND source_id NOT IN (SELECT note_id FROM notes)) "
                        "OR (source_kind = 'doc' AND source_id NOT IN (SELECT doc_uid FROM documents)) "
                        "OR (target_kind = 'note' AND target_id NOT IN (SELECT note_id FROM notes)) "
                        "OR (target_kind = 'doc' AND target_id NOT IN (SELECT doc_uid FROM documents))"
                    ),
                    "document_tags": (
                        "DELETE FROM document_tags WHERE "
                        "(doc_uid != '' AND file_id = '' AND doc_uid NOT IN (SELECT doc_uid FROM documents)) "
                        "OR (file_id != '' AND doc_uid = '' AND file_id NOT IN (SELECT id FROM items)) "
                        "OR (doc_uid != '' AND file_id != '' AND doc_uid NOT IN (SELECT doc_uid FROM documents) "
                        "AND file_id NOT IN (SELECT id FROM items))"
                    ),
                }
                for key, sql in cleanup_sql.items():
                    removed[key] = max(0, int(cur.execute(sql).rowcount or 0))
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise

            self._conn.execute("PRAGMA optimize")
            vacuumed = False
            if vacuum:
                self._conn.execute("VACUUM")
                vacuumed = True

        return {"ok": True, "removed": removed, "total_removed": sum(removed.values()), "vacuumed": vacuumed}

    # -- Annotations --------------------------------------------------------
    def list_annotations(self, doc_uid_or_item_id: str) -> List[Dict[str, Any]]:
        key = str(doc_uid_or_item_id or "").strip()
        if not key:
            return []
        with self._lock:
            rows = self._conn.execute(
                "SELECT ann_id, doc_uid, item_id, locator, quote_text, note_md, color, created_at, updated_at "
                "FROM annotations WHERE doc_uid = ? OR item_id = ? ORDER BY updated_at DESC",
                (key, key),
            ).fetchall()
        return [dict(r) for r in rows]

    def upsert_annotation(
        self,
        doc_uid: str,
        *,
        item_id: str = "",
        locator: str = "",
        quote_text: str = "",
        note_md: str = "",
        color: str = "yellow",
        ann_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        aid = str(ann_id or "").strip() or f"ann_{new_doc_uid()}"
        now = now_utc_iso()
        with self._lock:
            old = self._conn.execute("SELECT created_at FROM annotations WHERE ann_id = ?", (aid,)).fetchone()
            created = old["created_at"] if old else now
            self._conn.execute(
                "INSERT INTO annotations(ann_id, doc_uid, item_id, locator, quote_text, note_md, color, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(ann_id) DO UPDATE SET locator=excluded.locator, quote_text=excluded.quote_text, "
                "note_md=excluded.note_md, color=excluded.color, updated_at=excluded.updated_at",
                (aid, doc_uid, item_id, locator, quote_text, note_md, color or "yellow", created, now),
            )
            self._conn.commit()
        return {
            "ann_id": aid, "doc_uid": doc_uid, "item_id": item_id, "locator": locator,
            "quote_text": quote_text, "note_md": note_md, "color": color or "yellow",
            "created_at": created, "updated_at": now,
        }

    def delete_annotation(self, ann_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM annotations WHERE ann_id = ?", (ann_id,))
            self._conn.commit()
        return cur.rowcount > 0

    # -- AI Conversations ---------------------------------------------------
    def create_conversation(
        self, title: str = "", scope: Optional[Dict[str, Any]] = None, conv_id: Optional[str] = None
    ) -> Dict[str, Any]:
        cid = str(conv_id or "").strip() or f"conv_{new_doc_uid()}"
        now = now_utc_iso()
        sc_json = json.dumps(scope or {}, ensure_ascii=False)
        with self._lock:
            self._conn.execute(
                "INSERT OR IGNORE INTO ai_conversations(conv_id, title, scope_json, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                (cid, (title or "Hội thoại mới")[:120], sc_json, now, now),
            )
            self._conn.commit()
            row = self._conn.execute(
                "SELECT conv_id, title, scope_json, created_at, updated_at FROM ai_conversations WHERE conv_id = ?",
                (cid,),
            ).fetchone()
        out = dict(row) if row else {"conv_id": cid, "title": title, "scope_json": sc_json, "created_at": now, "updated_at": now}
        try:
            out["scope"] = json.loads(out.pop("scope_json", "{}") or "{}")
        except Exception:
            out["scope"] = {}
        return out

    def append_conversation_message(
        self,
        conv_id: str,
        role: str,
        content: str,
        *,
        citations: Optional[List[Dict[str, Any]]] = None,
        tool_calls: Optional[List[Dict[str, Any]]] = None,
        title_if_empty: str = "",
    ) -> Dict[str, Any]:
        now = now_utc_iso()
        with self._lock:
            exists = self._conn.execute("SELECT title FROM ai_conversations WHERE conv_id = ?", (conv_id,)).fetchone()
            if not exists:
                self._conn.execute(
                    "INSERT INTO ai_conversations(conv_id, title, scope_json, created_at, updated_at) VALUES (?, ?, '{}', ?, ?)",
                    (conv_id, (title_if_empty or content[:64] or "Hội thoại mới")[:120], now, now),
                )
            elif title_if_empty and exists["title"] in {"", "Hội thoại mới"}:
                self._conn.execute("UPDATE ai_conversations SET title = ?, updated_at = ? WHERE conv_id = ?", (title_if_empty[:120], now, conv_id))
            else:
                self._conn.execute("UPDATE ai_conversations SET updated_at = ? WHERE conv_id = ?", (now, conv_id))
            cur = self._conn.execute(
                "INSERT INTO ai_messages(conv_id, role, content, citations_json, tool_calls_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (conv_id, role, content, json.dumps(citations or [], ensure_ascii=False), json.dumps(tool_calls or [], ensure_ascii=False), now),
            )
            self._conn.commit()
            mid = cur.lastrowid
        return {
            "msg_id": mid, "conv_id": conv_id, "role": role, "content": content,
            "citations": citations or [], "tool_calls": tool_calls or [], "created_at": now,
        }

    def list_conversations(self, limit: int = 40) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT c.conv_id, c.title, c.scope_json, c.created_at, c.updated_at, "
                "(SELECT COUNT(*) FROM ai_messages m WHERE m.conv_id = c.conv_id) AS message_count "
                "FROM ai_conversations c ORDER BY c.updated_at DESC LIMIT ?",
                (max(1, int(limit)),),
            ).fetchall()
        out: List[Dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            try:
                d["scope"] = json.loads(d.pop("scope_json", "{}") or "{}")
            except Exception:
                d["scope"] = {}
            out.append(d)
        return out

    def get_conversation(self, conv_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT conv_id, title, scope_json, created_at, updated_at FROM ai_conversations WHERE conv_id = ?",
                (conv_id,),
            ).fetchone()
            if not row:
                return None
            msgs = self._conn.execute(
                "SELECT msg_id, role, content, citations_json, tool_calls_json, created_at FROM ai_messages WHERE conv_id = ? ORDER BY msg_id ASC",
                (conv_id,),
            ).fetchall()
        out = dict(row)
        try:
            out["scope"] = json.loads(out.pop("scope_json", "{}") or "{}")
        except Exception:
            out["scope"] = {}
        out["messages"] = []
        for m in msgs:
            md = dict(m)
            for jf, key in (("citations_json", "citations"), ("tool_calls_json", "tool_calls")):
                try:
                    md[key] = json.loads(md.pop(jf, "[]") or "[]")
                except Exception:
                    md[key] = []
            out["messages"].append(md)
        return out

    def delete_conversation(self, conv_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM ai_conversations WHERE conv_id = ?", (conv_id,))
            self._conn.commit()
        return cur.rowcount > 0

    # -- Unified Undo Journal -----------------------------------------------
    def record_undo_batch(
        self, kind: str, actions: Sequence[UndoAction], description: str = "", batch_id: Optional[str] = None
    ) -> str:
        bid = batch_id or f"{kind}_{now_stamp()}"
        now = now_utc_iso()
        with self._lock:
            cur = self._conn.cursor()
            cur.execute("BEGIN")
            try:
                cur.execute(
                    "INSERT OR REPLACE INTO undo_batches(batch_id, kind, description, created_at, undone_at, action_count) "
                    "VALUES (?, ?, ?, ?, '', ?)",
                    (bid, kind, description, now, len(actions)),
                )
                cur.execute("DELETE FROM undo_actions WHERE batch_id = ?", (bid,))
                cur.executemany(
                    "INSERT INTO undo_actions(batch_id, op, item_id, old_name, new_name, old_parent_id, new_parent_id, path, extra_json) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [(bid, a.op, a.item_id, a.old_name, a.new_name, a.old_parent_id, a.new_parent_id, a.path, json.dumps(a.extra, ensure_ascii=False)) for a in actions],
                )
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
        return bid

    def list_undo_batches(self, limit: int = 30) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT batch_id, kind, description, created_at, undone_at, action_count FROM undo_batches ORDER BY created_at DESC LIMIT ?",
                (max(1, int(limit)),),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_undo_batch(self, batch_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            b = self._conn.execute(
                "SELECT batch_id, kind, description, created_at, undone_at, action_count FROM undo_batches WHERE batch_id = ?",
                (batch_id,),
            ).fetchone()
            if not b:
                return None
            acts = self._conn.execute(
                "SELECT seq, op, item_id, old_name, new_name, old_parent_id, new_parent_id, path, extra_json "
                "FROM undo_actions WHERE batch_id = ? ORDER BY seq DESC",
                (batch_id,),
            ).fetchall()
        out = dict(b)
        out["actions"] = [dict(a) for a in acts]
        return out

    @staticmethod
    def _resolve_undo_item_id(act: Dict[str, Any]) -> str:
        iid = str(act.get("item_id") or "")
        if not iid.startswith("loc:"):
            return iid
        op = act.get("op", "")
        if op in {"rename", "catalog_rename"} and act.get("new_name"):
            parent = str(act.get("old_parent_id") or "")
            if parent.startswith("loc:"):
                rel_p = parent[4:].strip("/")
                return f"loc:{rel_p}/{act['new_name']}" if rel_p and rel_p != "." else f"loc:{act['new_name']}"
            parts = iid[4:].strip("/").rsplit("/", 1)
            return f"loc:{parts[0]}/{act['new_name']}" if len(parts) == 2 else f"loc:{act['new_name']}"
        if op in {"move", "catalog_prune", "quarantine_move", "archive_legacy_module"} and act.get("new_parent_id"):
            np = str(act["new_parent_id"])
            if np.startswith("loc:"):
                rel_p = np[4:].strip("/")
                nm = act.get("new_name") or act.get("old_name") or ""
                if nm:
                    return f"loc:{rel_p}/{nm}" if rel_p and rel_p != "." else f"loc:{nm}"
        return iid

    def _revert_single_action(self, drive: Any, act: Dict[str, Any], iid: str) -> bool:
        op = act["op"]
        if op in {"rename", "catalog_rename"} and act["old_name"]:
            drive.rename(iid, act["old_name"])
            return True
        if op in {"move", "catalog_prune", "quarantine_move", "archive_legacy_module"} and act["old_parent_id"]:
            drive.move(iid, act["old_parent_id"])
            if act["old_name"] and act["new_name"] and act["old_name"] != act["new_name"]:
                post_move_id = iid
                if iid.startswith("loc:") and str(act["old_parent_id"]).startswith("loc:"):
                    rel_p = str(act["old_parent_id"])[4:].strip("/")
                    post_move_id = f"loc:{rel_p}/{act['new_name']}" if rel_p and rel_p != "." else f"loc:{act['new_name']}"
                drive.rename(post_move_id, act["old_name"])
            return True
        if op == "file_edit":
            raw_extra = act.get("extra")
            extra: Dict[str, Any] = raw_extra if isinstance(raw_extra, dict) else json.loads(str(act.get("extra_json") or "{}"))
            snap_str = str(extra.get("snapshot_path") or "").strip()
            snap_path = Path(snap_str) if snap_str else None
            if not snap_path or not snap_path.is_file():
                raise FileNotFoundError(f"Missing snapshot backup for undo: {snap_str}")
            local_dest = str(extra.get("local_path") or "").strip()
            if local_dest:
                dest_p = Path(local_dest)
                dest_p.parent.mkdir(parents=True, exist_ok=True)
                tmp_p = dest_p.with_name(f".{dest_p.name}.kas_undo_tmp")
                tmp_p.write_bytes(snap_path.read_bytes())
                os.replace(tmp_p, dest_p)
            elif iid and hasattr(drive, "update"):
                drive.update(iid, snap_path, mime_type=str(extra.get("mime_type") or "") or None)
            else:
                raise RuntimeError("Unable to determine restore target for file_edit undo.")
            return True
        if op == "file_create":
            raw_extra2 = act.get("extra")
            extra2: Dict[str, Any] = raw_extra2 if isinstance(raw_extra2, dict) else json.loads(str(act.get("extra_json") or "{}"))
            local_dest = str(extra2.get("local_path") or "").strip()
            if local_dest:
                dest_p = Path(local_dest)
                if dest_p.exists():
                    qdir = dest_p.parent / ".kas_quarantine"
                    qdir.mkdir(parents=True, exist_ok=True)
                    os.replace(dest_p, qdir / f"undo_{now_stamp()}_{dest_p.name}")
            elif iid and hasattr(drive, "trash"):
                drive.trash(iid)
            return True
        return False

    def undo_batch(self, drive: Any, batch_id: str, execute: bool = False) -> Dict[str, Any]:
        """Atomically undo a batch in reverse order (LIFO)."""
        batch = self.get_undo_batch(batch_id)
        if not batch:
            return {"ok": False, "error": f"Không tìm thấy lô `{batch_id}`", "reverted": 0, "total": 0}
        if batch["undone_at"]:
            return {"ok": False, "error": f"Lô `{batch_id}` đã được hoàn tác lúc {batch['undone_at']}", "reverted": 0, "total": batch["action_count"]}
        reverted, errors = 0, []
        for act in batch["actions"]:
            iid = self._resolve_undo_item_id(act)
            if not execute:
                reverted += 1
                continue
            try:
                if self._revert_single_action(drive, act, iid):
                    reverted += 1
            except Exception as exc:
                errors.append(f"{iid}: {exc}")
        if execute and not errors:
            with self._lock:
                self._conn.execute("UPDATE undo_batches SET undone_at = ? WHERE batch_id = ?", (now_utc_iso(), batch_id))
                self._conn.commit()
        return {"ok": not errors, "batch_id": batch_id, "execute": execute, "reverted": reverted, "total": len(batch["actions"]), "errors": errors}


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(65536):
            h.update(chunk)
    return h.hexdigest()


def _verify_sqlite_integrity(db_file: Path) -> str:
    conn = sqlite3.connect(str(db_file), timeout=15.0)
    try:
        rows = conn.execute("PRAGMA integrity_check").fetchall()
    finally:
        conn.close()
    results = [str(r[0]) for r in rows if r]
    if results != ["ok"]:
        raise ValueError(f"SQLite PRAGMA integrity_check failed for `{db_file}`: {results}")
    return "ok"


def _sqlite_backup_file(src_file: Path, dst_file: Path) -> None:
    src_conn = sqlite3.connect(str(src_file), timeout=15.0)
    try:
        dst_conn = sqlite3.connect(str(dst_file), timeout=15.0)
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
    finally:
        src_conn.close()


def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
    tmp = path.parent / f".{path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp"
    try:
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)


def snapshot_database(src_db: Path, out_path: Path) -> Dict[str, Any]:
    """Create an online SQLite snapshot via `sqlite3.Connection.backup()`, verify integrity, and write `.sha256.json`."""
    src = Path(src_db).expanduser().resolve()
    dest = Path(out_path).expanduser().resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Source SQLite database not found: `{src}`")
    if src == dest:
        raise ValueError("Snapshot output path must differ from source database path.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_db = dest.parent / f".{dest.name}.{os.getpid()}.{secrets.token_hex(4)}.snap.tmp"
    try:
        _sqlite_backup_file(src, tmp_db)
        integrity = _verify_sqlite_integrity(tmp_db)
        digest = _sha256_file(tmp_db)
        size_bytes = int(tmp_db.stat().st_size)
        os.replace(tmp_db, dest)
    finally:
        with contextlib.suppress(OSError):
            tmp_db.unlink(missing_ok=True)

    created_at = now_utc_iso()
    sidecar_path = dest.with_name(f"{dest.name}.sha256.json")
    sidecar_payload: Dict[str, Any] = {
        "snapshot_file": dest.name,
        "snapshot_path": str(dest),
        "source_db": str(src),
        "sha256": digest,
        "size_bytes": size_bytes,
        "integrity_check": integrity,
        "created_at": created_at,
    }
    _atomic_write_json(sidecar_path, sidecar_payload)
    return {
        "ok": True,
        "source_db": str(src),
        "snapshot_path": str(dest),
        "sidecar_path": str(sidecar_path),
        "sha256": digest,
        "size_bytes": size_bytes,
        "integrity_check": integrity,
        "created_at": created_at,
    }


def _resolve_expected_sha256(snap: Path, expected_sha256: str) -> str:
    explicit = str(expected_sha256 or "").strip().lower()
    if explicit:
        return explicit
    sidecar = snap.with_name(f"{snap.name}.sha256.json")
    if not sidecar.is_file():
        return ""
    try:
        data = json.loads(sidecar.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ValueError(f"Corrupt snapshot checksum sidecar `{sidecar}`: {exc}") from exc
    digest = str((data if isinstance(data, dict) else {}).get("sha256") or "").strip().lower()
    if not digest:
        raise ValueError(f"Missing `sha256` field in snapshot sidecar `{sidecar}`.")
    return digest


def _backup_existing_target(target: Path) -> str:
    if not target.is_file():
        return ""
    bak = target.with_name(f"{target.name}.pre_restore.bak")
    tmp_bak = target.parent / f".{bak.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp"
    try:
        try:
            _sqlite_backup_file(target, tmp_bak)
        except sqlite3.DatabaseError:
            shutil.copy2(target, tmp_bak)
        os.replace(tmp_bak, bak)
    finally:
        with contextlib.suppress(OSError):
            tmp_bak.unlink(missing_ok=True)
    return str(bak)


def restore_database(snapshot_path: Path, target_db: Path, *, expected_sha256: str = "") -> Dict[str, Any]:
    """Verify snapshot SHA-256 + integrity, back up target to `.pre_restore.bak`, and restore atomically."""
    snap = Path(snapshot_path).expanduser().resolve()
    target = Path(target_db).expanduser().resolve()
    if not snap.is_file():
        raise FileNotFoundError(f"Snapshot database not found: `{snap}`")
    if snap == target:
        raise ValueError("Restore target path must differ from snapshot path.")

    actual_sha256 = _sha256_file(snap)
    eff_expected = _resolve_expected_sha256(snap, expected_sha256)
    if eff_expected and not hmac.compare_digest(actual_sha256, eff_expected):
        raise ValueError(f"Snapshot SHA-256 mismatch: expected {eff_expected}, got {actual_sha256}")

    integrity = _verify_sqlite_integrity(snap)
    target.parent.mkdir(parents=True, exist_ok=True)
    backup_path = _backup_existing_target(target)

    tmp_restore = target.parent / f".{target.name}.{os.getpid()}.{secrets.token_hex(4)}.restore.tmp"
    try:
        _sqlite_backup_file(snap, tmp_restore)
        _verify_sqlite_integrity(tmp_restore)
        for suffix in ("-wal", "-shm"):
            with contextlib.suppress(OSError):
                Path(f"{target}{suffix}").unlink(missing_ok=True)
        os.replace(tmp_restore, target)
    finally:
        with contextlib.suppress(OSError):
            tmp_restore.unlink(missing_ok=True)

    return {
        "ok": True,
        "snapshot_path": str(snap),
        "target_db": str(target),
        "backup_path": backup_path,
        "sha256": actual_sha256,
        "sha256_verified": bool(eff_expected),
        "integrity_check": integrity,
        "restored_at": now_utc_iso(),
    }


__all__ = ["SQLiteCore", "restore_database", "snapshot_database"]
