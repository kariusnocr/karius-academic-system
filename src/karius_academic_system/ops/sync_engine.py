"""Động cơ Đồng bộ 2 Chiều Thực thụ (`ops/sync_engine.py`) cho Karius Academic System (KAS) v2.3.0.

Hỗ trợ:
1. **Local ↔ Đám mây Bidirectional Sync (`bisync`)**: hoạt động với Google Drive (tận dụng Changes API
   `get_start_page_token`/`list_changes`), WebDAV/Nextcloud, S3/R2/MinIO và rclone thông qua `DriveProtocol`.
2. **PC ↔ Android LAN Delta Sync**: trao đổi manifest nhẹ (`doc_uid` + `sha256`), chỉ truyền các tệp thay đổi,
   hỗ trợ **Offline Pinning** và hợp nhất 2 chiều toàn bộ siêu dữ liệu học thuật (highlight, ghi chú Wikilinks,
   thẻ phân cấp, bộ sưu tập, trích dẫn DOI/ISBN, trạng thái đọc).
3. **3-Way Hash Merge & Giải quyết Xung đột an toàn**: không bao giờ xóa vĩnh viễn tệp người dùng;
   mọi bản ghi đè cục bộ đều sao lưu vào `.kas_quarantine/` và ghi SQLite Undo Journal.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import shutil
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from karius_academic_system import core as sc
from karius_academic_system.core.config import FOLDER_MIME
from karius_academic_system.core.local_fs import make_local_id
from karius_academic_system.core.models import UndoAction
from karius_academic_system.core.utils import now_utc_iso
from karius_academic_system.store.sqlite_store import StorageDB, new_doc_uid
from karius_academic_system.sync.hlc_crdt import SyncOplogEngine

_IGNORED_DIR_NAMES = {".git", ".kas_quarantine", "__pycache__", ".DS_Store", ".Trash"}


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            buf = fh.read(chunk_size)
            if not buf:
                break
            h.update(buf)
    return h.hexdigest()


def md5_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    h = hashlib.md5(usedforsecurity=False)
    with path.open("rb") as fh:
        while True:
            buf = fh.read(chunk_size)
            if not buf:
                break
            h.update(buf)
    return h.hexdigest()


def _safe_rel(raw: str) -> str:
    s = (raw or "").strip().replace("\\", "/").strip("/")
    parts: List[str] = []
    for seg in s.split("/"):
        if not seg or seg == ".":
            continue
        if seg == ".." or "\x00" in seg:
            raise ValueError(f"Đường dẫn đồng bộ không hợp lệ (chặn path traversal): `{raw}`")
        parts.append(seg)
    return "/".join(parts)


def _resolve_under_root(root: Path, rel_path: str) -> Path:
    root_res = root.resolve()
    clean = _safe_rel(rel_path)
    cand = (root_res / clean).resolve() if clean else root_res
    try:
        cand.relative_to(root_res)
    except ValueError as exc:
        raise ValueError(f"Đường dẫn nằm ngoài thư mục gốc kho: `{rel_path}`") from exc
    return cand


def _mtime_iso(path: Path) -> str:
    import datetime as _dt

    return _dt.datetime.fromtimestamp(path.stat().st_mtime, tz=_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _active_local_root() -> Optional[Path]:
    vc = sc.active_vault()
    if vc and vc.source_kind == "local" and vc.root:
        p = Path(vc.root).expanduser()
        if p.is_dir():
            return p.resolve()
    if sc.VAULT_SOURCE_KIND == "local" and sc.VAULT_ROOT:
        p = Path(sc.VAULT_ROOT).expanduser()
        if p.is_dir():
            return p.resolve()
    return None


def _quarantine_backup(local_root: Path, src: Path, reason: str = "sync_backup") -> str:
    """Sao lưu bản cục bộ vào `.kas_quarantine/<reason>/<stamp>/` kèm Undo Journal trước khi ghi đè."""
    if not src.is_file():
        return ""
    q_dir = local_root.resolve() / ".kas_quarantine" / reason / sc.now_stamp()
    q_dir.mkdir(parents=True, exist_ok=True)
    dst = q_dir / src.name
    if dst.exists():
        dst = q_dir / f"{src.stem}_{secrets.token_hex(3)}{src.suffix}"
    shutil.copy2(src, dst)
    rel_dst = dst.resolve().relative_to(local_root.resolve()).as_posix()
    try:
        with StorageDB() as db:
            db.record_undo_batch(
                "sync_backup",
                [
                    UndoAction(
                        op="copy",
                        item_id=make_local_id(local_root, dst),
                        old_name=src.name,
                        new_name=dst.name,
                        old_parent_id=make_local_id(local_root, src.parent),
                        new_parent_id=make_local_id(local_root, q_dir),
                        path=rel_dst,
                    )
                ],
                f"Sao lưu an toàn `{src.name}` trước khi đồng bộ ({reason})",
            )
    except Exception:
        pass
    return rel_dst


# ============================================================================
# 1. SYNC STORE (SQLite Schema v5)
# ============================================================================
class SyncStore:
    """Lớp truy vấn SQLite cho trạng thái đồng bộ 3 chiều, Offline Pinning, xung đột và lịch sử đồng bộ."""

    def __init__(self, db: Optional[StorageDB] = None) -> None:
        self._owns = db is None
        self.db = db if db is not None else StorageDB()

    def close(self) -> None:
        if self._owns:
            self.db.close()

    def __enter__(self) -> "SyncStore":
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

    # -- Peers --------------------------------------------------------------
    def upsert_peer(
        self,
        peer_id: str,
        *,
        peer_name: str = "",
        peer_kind: str = "gdrive",
        endpoint_url: str = "",
        device_id: str = "",
        changes_page_token: Optional[str] = None,
        last_sync_at: Optional[str] = None,
        meta: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        pid = (peer_id or "").strip() or f"peer-{secrets.token_hex(4)}"
        existing = self.get_peer(pid)
        token_val = changes_page_token if changes_page_token is not None else (existing["changes_page_token"] if existing else "")
        sync_val = last_sync_at if last_sync_at is not None else (existing["last_sync_at"] if existing else "")
        meta_json = json.dumps(meta if meta is not None else (existing["meta"] if existing else {}), ensure_ascii=False)
        with self.db._lock:
            self.db._conn.execute(
                "INSERT INTO sync_peers(peer_id, peer_name, peer_kind, endpoint_url, device_id, changes_page_token, last_sync_at, meta_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(peer_id) DO UPDATE SET "
                "peer_name = COALESCE(NULLIF(excluded.peer_name, ''), sync_peers.peer_name), "
                "peer_kind = excluded.peer_kind, "
                "endpoint_url = COALESCE(NULLIF(excluded.endpoint_url, ''), sync_peers.endpoint_url), "
                "device_id = COALESCE(NULLIF(excluded.device_id, ''), sync_peers.device_id), "
                "changes_page_token = excluded.changes_page_token, "
                "last_sync_at = excluded.last_sync_at, "
                "meta_json = excluded.meta_json",
                (pid, peer_name or pid, peer_kind, endpoint_url, device_id, token_val, sync_val, meta_json),
            )
            self.db._conn.commit()
        return self.get_peer(pid) or {"peer_id": pid}

    def get_peer(self, peer_id: str) -> Optional[Dict[str, Any]]:
        with self.db._lock:
            row = self.db._conn.execute("SELECT * FROM sync_peers WHERE peer_id = ?", (peer_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        try:
            d["meta"] = json.loads(d.pop("meta_json") or "{}")
        except Exception:
            d["meta"] = {}
        return d

    def list_peers(self) -> List[Dict[str, Any]]:
        with self.db._lock:
            rows = self.db._conn.execute("SELECT * FROM sync_peers ORDER BY last_sync_at DESC, peer_id ASC").fetchall()
        out = []
        for r in rows:
            d = dict(r)
            try:
                d["meta"] = json.loads(d.pop("meta_json") or "{}")
            except Exception:
                d["meta"] = {}
            out.append(d)
        return out

    # -- Sync states & Offline Pinning --------------------------------------
    def get_states(self, peer_id: str) -> Dict[str, Dict[str, Any]]:
        with self.db._lock:
            rows = self.db._conn.execute("SELECT * FROM sync_states WHERE peer_id = ?", (peer_id,)).fetchall()
        return {str(r["rel_path"]): dict(r) for r in rows}

    def upsert_state(
        self,
        peer_id: str,
        rel_path: str,
        *,
        doc_uid: str = "",
        base_local_sha256: str = "",
        base_remote_id: str = "",
        base_remote_hash: str = "",
        base_remote_mtime: str = "",
        pinned: Optional[bool] = None,
    ) -> None:
        clean = _safe_rel(rel_path)
        now = now_utc_iso()
        with self.db._lock:
            cur = self.db._conn.execute(
                "SELECT pinned FROM sync_states WHERE peer_id = ? AND rel_path = ?",
                (peer_id, clean),
            ).fetchone()
            pin_int = int(bool(pinned)) if pinned is not None else (int(cur["pinned"]) if cur else 0)
            self.db._conn.execute(
                "INSERT INTO sync_states(peer_id, rel_path, doc_uid, base_local_sha256, base_remote_id, "
                "base_remote_hash, base_remote_mtime, pinned, last_synced_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(peer_id, rel_path) DO UPDATE SET "
                "doc_uid = COALESCE(NULLIF(excluded.doc_uid, ''), sync_states.doc_uid), "
                "base_local_sha256 = excluded.base_local_sha256, "
                "base_remote_id = excluded.base_remote_id, "
                "base_remote_hash = excluded.base_remote_hash, "
                "base_remote_mtime = excluded.base_remote_mtime, "
                "pinned = excluded.pinned, "
                "last_synced_at = excluded.last_synced_at",
                (peer_id, clean, doc_uid, base_local_sha256, base_remote_id, base_remote_hash, base_remote_mtime, pin_int, now),
            )
            self.db._conn.commit()

    def set_offline_pin(self, rel_path: str, pinned: bool = True, *, peer_id: str = "default", doc_uid: str = "") -> Dict[str, Any]:
        clean = _safe_rel(rel_path)
        now = now_utc_iso()
        with self.db._lock:
            self.db._conn.execute(
                "INSERT INTO sync_states(peer_id, rel_path, doc_uid, pinned, last_synced_at) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(peer_id, rel_path) DO UPDATE SET pinned = excluded.pinned, "
                "doc_uid = COALESCE(NULLIF(excluded.doc_uid, ''), sync_states.doc_uid)",
                (peer_id, clean, doc_uid, 1 if pinned else 0, now),
            )
            self.db._conn.commit()
        return {"ok": True, "peer_id": peer_id, "rel_path": clean, "pinned": bool(pinned)}

    def list_pinned(self, peer_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with self.db._lock:
            if peer_id:
                rows = self.db._conn.execute(
                    "SELECT * FROM sync_states WHERE pinned = 1 AND peer_id = ? ORDER BY rel_path ASC",
                    (peer_id,),
                ).fetchall()
            else:
                rows = self.db._conn.execute(
                    "SELECT * FROM sync_states WHERE pinned = 1 ORDER BY rel_path ASC"
                ).fetchall()
        return [dict(r) for r in rows]

    # -- Conflicts ----------------------------------------------------------
    def record_conflict(
        self,
        *,
        peer_id: str,
        rel_path: str,
        doc_uid: str = "",
        local_sha256: str = "",
        remote_sha256: str = "",
        local_mtime: str = "",
        remote_mtime: str = "",
        remote_id: str = "",
        reason: str = "both_modified",
    ) -> Dict[str, Any]:
        clean = _safe_rel(rel_path)
        now = now_utc_iso()
        with self.db._lock:
            existing = self.db._conn.execute(
                "SELECT conflict_id FROM sync_conflicts WHERE peer_id = ? AND rel_path = ? AND status = 'open'",
                (peer_id, clean),
            ).fetchone()
            cid = str(existing["conflict_id"]) if existing else f"conf-{secrets.token_hex(6)}"
            self.db._conn.execute(
                "INSERT INTO sync_conflicts(conflict_id, peer_id, rel_path, doc_uid, local_sha256, remote_sha256, "
                "local_mtime, remote_mtime, remote_id, reason, status, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?) "
                "ON CONFLICT(conflict_id) DO UPDATE SET "
                "local_sha256 = excluded.local_sha256, remote_sha256 = excluded.remote_sha256, "
                "local_mtime = excluded.local_mtime, remote_mtime = excluded.remote_mtime, "
                "remote_id = excluded.remote_id, reason = excluded.reason",
                (cid, peer_id, clean, doc_uid, local_sha256, remote_sha256, local_mtime, remote_mtime, remote_id, reason, now),
            )
            self.db._conn.commit()
        return self.get_conflict(cid) or {"conflict_id": cid}

    def get_conflict(self, conflict_id: str) -> Optional[Dict[str, Any]]:
        with self.db._lock:
            row = self.db._conn.execute("SELECT * FROM sync_conflicts WHERE conflict_id = ?", (conflict_id,)).fetchone()
        return dict(row) if row else None

    def list_conflicts(self, *, status: str = "open", peer_id: Optional[str] = None) -> List[Dict[str, Any]]:
        clauses: List[str] = []
        args: List[Any] = []
        if status and status != "all":
            clauses.append("status = ?")
            args.append(status)
        if peer_id:
            clauses.append("peer_id = ?")
            args.append(peer_id)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        with self.db._lock:
            rows = self.db._conn.execute(
                f"SELECT * FROM sync_conflicts{where} ORDER BY created_at DESC",
                tuple(args),
            ).fetchall()
        return [dict(r) for r in rows]

    def mark_conflict_resolved(self, conflict_id: str, resolution: str, backup_path: str = "") -> None:
        with self.db._lock:
            self.db._conn.execute(
                "UPDATE sync_conflicts SET status = 'resolved', resolution = ?, backup_path = ?, resolved_at = ? "
                "WHERE conflict_id = ?",
                (resolution, backup_path, now_utc_iso(), conflict_id),
            )
            self.db._conn.commit()

    # -- Sync runs audit ----------------------------------------------------
    def record_run(
        self,
        *,
        peer_id: str,
        mode: str,
        execute: bool,
        pushed: int,
        pulled: int,
        conflicts: int,
        pinned_synced: int = 0,
        status: str = "ok",
        summary: Optional[Dict[str, Any]] = None,
    ) -> str:
        run_id = f"sync-{secrets.token_hex(6)}"
        now = now_utc_iso()
        with self.db._lock:
            self.db._conn.execute(
                "INSERT INTO sync_runs(run_id, peer_id, mode, execute, pushed, pulled, conflicts, pinned_synced, "
                "status, started_at, finished_at, summary_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    run_id,
                    peer_id,
                    mode,
                    1 if execute else 0,
                    int(pushed),
                    int(pulled),
                    int(conflicts),
                    int(pinned_synced),
                    status,
                    now,
                    now,
                    json.dumps(summary or {}, ensure_ascii=False),
                ),
            )
            self.db._conn.commit()
        return run_id

    def list_runs(self, limit: int = 20) -> List[Dict[str, Any]]:
        with self.db._lock:
            rows = self.db._conn.execute(
                "SELECT * FROM sync_runs ORDER BY started_at DESC LIMIT ?",
                (max(1, int(limit)),),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            try:
                d["summary"] = json.loads(d.pop("summary_json") or "{}")
            except Exception:
                d["summary"] = {}
            out.append(d)
        return out


# ============================================================================
# 2. 3-WAY HASH MERGE PLANNER
# ============================================================================
def _is_path_pinned(rel_path: str, pinned_set: Set[str]) -> bool:
    if rel_path in pinned_set:
        return True
    for pref in pinned_set:
        if pref and rel_path.startswith(pref.rstrip("/") + "/"):
            return True
    return False


def compute_3way_plan(
    local_files: Dict[str, Dict[str, Any]],
    remote_files: Dict[str, Dict[str, Any]],
    states: Dict[str, Dict[str, Any]],
    *,
    pinned_only: bool = False,
    pinned_paths: Optional[Set[str]] = None,
) -> Dict[str, List[Dict[str, Any]]]:
    """Tính kế hoạch đồng bộ 3 chiều `(base, local, remote)` bảo toàn dữ liệu 100%.

    Trả về dict gồm các danh sách hành động:
    `push`, `pull`, `conflicts`, `quarantine_local`, `skipped_unpinned`, `noop`.
    """
    pin_set = set(pinned_paths or set())
    for rp, st in states.items():
        if int(st.get("pinned") or 0) == 1:
            pin_set.add(rp)

    plan: Dict[str, List[Dict[str, Any]]] = {
        "push": [],
        "pull": [],
        "conflicts": [],
        "quarantine_local": [],
        "skipped_unpinned": [],
        "noop": [],
    }

    all_paths = sorted(set(local_files.keys()) | set(remote_files.keys()))
    for rel in all_paths:
        loc = local_files.get(rel)
        rem = remote_files.get(rel)
        base = states.get(rel)
        is_pinned = _is_path_pinned(rel, pin_set)

        loc_sha = str(loc.get("sha256") or "") if loc else ""
        loc_md5 = str(loc.get("md5") or "") if loc else ""
        rem_hash = str(rem.get("sha256") or rem.get("hash") or rem.get("md5") or "") if rem else ""
        rem_mtime = str(rem.get("mtime") or "") if rem else ""

        base_loc = str(base.get("base_local_sha256") or "") if base else ""
        base_rem = str(base.get("base_remote_hash") or "") if base else ""
        base_rem_mtime = str(base.get("base_remote_mtime") or "") if base else ""

        def _same_content() -> bool:
            if not (loc and rem):
                return False
            if loc_sha and rem_hash and loc_sha == rem_hash:
                return True
            if loc_md5 and rem_hash and loc_md5 == rem_hash:
                return True
            return False

        def _remote_changed() -> bool:
            if not base:
                return bool(rem)
            if base_rem and rem_hash:
                return rem_hash != base_rem
            if base_rem_mtime and rem_mtime:
                return rem_mtime != base_rem_mtime
            return False

        def _local_changed() -> bool:
            if not base:
                return bool(loc)
            return bool(base_loc and loc_sha != base_loc)

        # Case 1: Có ở cả hai phía
        if loc and rem:
            if _same_content():
                plan["noop"].append({"rel_path": rel, "pinned": is_pinned, "reason": "identical"})
                continue
            if not base:
                plan["conflicts"].append(
                    {
                        "rel_path": rel,
                        "reason": "both_created",
                        "local": loc,
                        "remote": rem,
                    }
                )
                continue
            l_chg = _local_changed()
            r_chg = _remote_changed()
            if not l_chg and not r_chg:
                plan["noop"].append({"rel_path": rel, "pinned": is_pinned, "reason": "unchanged_since_base"})
            elif l_chg and not r_chg:
                plan["push"].append({"rel_path": rel, "action": "update", "local": loc, "remote": rem, "pinned": is_pinned})
            elif r_chg and not l_chg:
                if pinned_only and not is_pinned:
                    plan["skipped_unpinned"].append({"rel_path": rel, "remote": rem})
                else:
                    plan["pull"].append({"rel_path": rel, "action": "update", "local": loc, "remote": rem, "pinned": is_pinned})
            else:
                plan["conflicts"].append(
                    {
                        "rel_path": rel,
                        "reason": "both_modified",
                        "local": loc,
                        "remote": rem,
                    }
                )
            continue

        # Case 2: Chỉ có ở cục bộ
        if loc and not rem:
            if base and base_loc:
                if _local_changed():
                    plan["conflicts"].append(
                        {"rel_path": rel, "reason": "deleted_remotely_modified_locally", "local": loc, "remote": None}
                    )
                else:
                    plan["quarantine_local"].append({"rel_path": rel, "local": loc, "reason": "removed_remotely"})
            else:
                plan["push"].append({"rel_path": rel, "action": "create", "local": loc, "remote": None, "pinned": is_pinned})
            continue

        # Case 3: Chỉ có ở phía từ xa
        if rem and not loc:
            if base and base_loc:
                if _remote_changed():
                    plan["conflicts"].append(
                        {"rel_path": rel, "reason": "deleted_locally_modified_remotely", "local": None, "remote": rem}
                    )
                else:
                    # Không bao giờ tự xóa tệp trên đám mây nếu không yêu cầu rõ: đánh dấu noop an toàn
                    plan["noop"].append({"rel_path": rel, "pinned": is_pinned, "reason": "local_absent_kept_remote"})
            else:
                if pinned_only and not is_pinned:
                    plan["skipped_unpinned"].append({"rel_path": rel, "remote": rem})
                else:
                    plan["pull"].append({"rel_path": rel, "action": "create", "local": None, "remote": rem, "pinned": is_pinned})

    return plan


# ============================================================================
# 3. SCANNING LOCAL & REMOTE TREES
# ============================================================================
def scan_local_tree(local_root: Path, *, db: Optional[StorageDB] = None) -> Dict[str, Dict[str, Any]]:
    """Quét mọi tệp trong thư mục kho cục bộ, tính SHA-256 + MD5 và gắn `doc_uid` bền vững."""
    root_res = local_root.resolve()
    doc_uid_by_item: Dict[str, str] = {}
    if db is not None:
        try:
            with db._lock:
                for row in db._conn.execute("SELECT item_id, doc_uid FROM documents").fetchall():
                    doc_uid_by_item[str(row["item_id"])] = str(row["doc_uid"])
        except Exception:
            pass

    files: Dict[str, Dict[str, Any]] = {}
    for dirpath, dirnames, filenames in os.walk(root_res):
        dirnames[:] = [d for d in dirnames if d not in _IGNORED_DIR_NAMES and not d.startswith(".kas_")]
        for fn in filenames:
            if fn.startswith(".kas_") or fn in {".DS_Store", "Thumbs.db"}:
                continue
            p = Path(dirpath) / fn
            if not p.is_file():
                continue
            rel = p.resolve().relative_to(root_res).as_posix()
            iid = make_local_id(root_res, p)
            files[rel] = {
                "rel_path": rel,
                "item_id": iid,
                "doc_uid": doc_uid_by_item.get(iid) or new_doc_uid(),
                "sha256": sha256_file(p),
                "md5": md5_file(p),
                "size": p.stat().st_size,
                "mtime": _mtime_iso(p),
            }
    return files


def _remote_fingerprint(item: Dict[str, Any], *, fallback_size: int = 0, fallback_mtime: str = "") -> str:
    h = str(item.get("md5Checksum") or item.get("sha256") or "").strip()
    if h:
        return h
    sz = int(item.get("size") or fallback_size or 0)
    mt = str(item.get("modifiedTime") or fallback_mtime or "")
    return f"sz:{sz}:{mt}"


def scan_remote_tree(remote_backend: Any, remote_root_id: str) -> Dict[str, Dict[str, Any]]:
    """Quét đệ quy mọi tệp trên kho đám mây qua `DriveProtocol` (Drive / WebDAV / S3 / rclone)."""
    files: Dict[str, Dict[str, Any]] = {}
    queue: List[Tuple[str, str]] = [(remote_root_id, "")]
    visited: Set[str] = set()
    while queue:
        fid, prefix = queue.pop(0)
        if fid in visited:
            continue
        visited.add(fid)
        for item in remote_backend.ls(fid):
            nm = str(item.get("name") or "").strip()
            if not nm or nm in _IGNORED_DIR_NAMES or nm.startswith(".kas_"):
                continue
            rel = f"{prefix}/{nm}".strip("/") if prefix else nm
            if item.get("mimeType") == FOLDER_MIME:
                queue.append((str(item["id"]), rel))
            else:
                files[rel] = {
                    "rel_path": rel,
                    "id": str(item["id"]),
                    "name": nm,
                    "hash": _remote_fingerprint(item),
                    "md5": str(item.get("md5Checksum") or ""),
                    "size": int(item.get("size") or 0),
                    "mtime": str(item.get("modifiedTime") or ""),
                }
    return files


def _ensure_remote_parent_id(remote_backend: Any, remote_root_id: str, rel_path: str) -> str:
    parent_rel = rel_path.rsplit("/", 1)[0] if "/" in rel_path else ""
    cur_id = remote_root_id
    if not parent_rel:
        return cur_id
    for part in parent_rel.split("/"):
        if part:
            cur_id = remote_backend.ensure_folder(part, cur_id)
    return cur_id


# ============================================================================
# 4. LOCAL <-> CLOUD BIDIRECTIONAL SYNC (`bisync`)
# ============================================================================
def run_bisync(
    local_root: Path,
    remote_backend: Any,
    remote_root_id: str,
    *,
    peer_id: str = "cloud-default",
    peer_name: str = "",
    execute: bool = False,
    pinned_only: bool = False,
) -> Dict[str, Any]:
    """Chạy đồng bộ 2 chiều Local ↔ Đám mây (Drive Changes API / WebDAV / S3 / rclone) bằng 3-way hash merge."""
    root_res = Path(local_root).expanduser().resolve()
    if not root_res.is_dir():
        return {"ok": False, "error": f"Thư mục kho cục bộ không tồn tại: `{local_root}`"}

    peer_kind = getattr(remote_backend, "backend_name", "gdrive")
    changes_count = 0
    new_page_token = ""

    with StorageDB() as db, SyncStore(db) as store:
        peer = store.upsert_peer(peer_id, peer_name=peer_name or peer_id, peer_kind=peer_kind)
        prev_token = str(peer.get("changes_page_token") or "")

        # Tận dụng Google Drive Changes API nếu backend hỗ trợ (quét tăng cường 1–2 giây)
        if hasattr(remote_backend, "get_start_page_token") and hasattr(remote_backend, "list_changes"):
            try:
                if prev_token:
                    ch_list, next_tok = remote_backend.list_changes(prev_token)
                    changes_count = len(ch_list)
                    new_page_token = next_tok or prev_token
                else:
                    new_page_token = remote_backend.get_start_page_token()
            except Exception:
                new_page_token = prev_token

        local_files = scan_local_tree(root_res, db=db)
        remote_files = scan_remote_tree(remote_backend, remote_root_id)
        states = store.get_states(peer_id)
        pinned_paths = {p["rel_path"] for p in store.list_pinned(peer_id)} | {p["rel_path"] for p in store.list_pinned("default")}

        plan = compute_3way_plan(
            local_files,
            remote_files,
            states,
            pinned_only=pinned_only,
            pinned_paths=pinned_paths,
        )

        pushed: List[str] = []
        pulled: List[str] = []
        quarantined: List[str] = []
        recorded_conflicts: List[Dict[str, Any]] = []
        errors: List[str] = []

        if execute:
            # 1. Đẩy tệp thay đổi cục bộ lên đám mây
            for entry in plan["push"]:
                rel = entry["rel_path"]
                loc = entry["local"]
                rem = entry.get("remote")
                src = _resolve_under_root(root_res, rel)
                try:
                    if rem and rem.get("id"):
                        remote_backend.update(rem["id"], src)
                        rem_id = str(rem["id"])
                    else:
                        parent_id = _ensure_remote_parent_id(remote_backend, remote_root_id, rel)
                        rem_id = str(remote_backend.upload(src, parent_id))
                    try:
                        info = remote_backend.info(rem_id)
                    except Exception:
                        info = {}
                    rem_hash = _remote_fingerprint(info, fallback_size=int(loc["size"]), fallback_mtime=str(loc["mtime"]))
                    rem_mtime = str(info.get("modifiedTime") or loc["mtime"])
                    store.upsert_state(
                        peer_id,
                        rel,
                        doc_uid=loc["doc_uid"],
                        base_local_sha256=loc["sha256"],
                        base_remote_id=rem_id,
                        base_remote_hash=rem_hash,
                        base_remote_mtime=rem_mtime,
                    )
                    pushed.append(rel)
                except Exception as exc:
                    errors.append(f"push {rel}: {exc}")

            # 2. Kéo tệp mới/sửa từ đám mây về cục bộ (luôn sao lưu bản cũ an toàn)
            for entry in plan["pull"]:
                rel = entry["rel_path"]
                rem = entry["remote"]
                dst = _resolve_under_root(root_res, rel)
                try:
                    if dst.is_file():
                        _quarantine_backup(root_res, dst, reason="bisync_pull")
                    remote_backend.download(rem["id"], dst)
                    new_sha = sha256_file(dst)
                    new_md5 = md5_file(dst)
                    store.upsert_state(
                        peer_id,
                        rel,
                        doc_uid=(entry.get("local") or {}).get("doc_uid") or new_doc_uid(),
                        base_local_sha256=new_sha,
                        base_remote_id=str(rem["id"]),
                        base_remote_hash=str(rem.get("hash") or new_md5),
                        base_remote_mtime=str(rem.get("mtime") or _mtime_iso(dst)),
                    )
                    pulled.append(rel)
                except Exception as exc:
                    errors.append(f"pull {rel}: {exc}")

            # 3. Cách ly cục bộ khi tệp đã bị gỡ trên đám mây (không bao giờ xóa vĩnh viễn)
            for entry in plan["quarantine_local"]:
                rel = entry["rel_path"]
                src = _resolve_under_root(root_res, rel)
                try:
                    if src.is_file():
                        _quarantine_backup(root_res, src, reason="bisync_removed_remotely")
                        src.unlink()
                        quarantined.append(rel)
                except Exception as exc:
                    errors.append(f"quarantine {rel}: {exc}")

            # 4. Ghi nhận xung đột 2 chiều để người dùng tự chọn giải pháp
            for c in plan["conflicts"]:
                loc = c.get("local") or {}
                rem = c.get("remote") or {}
                rec = store.record_conflict(
                    peer_id=peer_id,
                    rel_path=c["rel_path"],
                    doc_uid=str(loc.get("doc_uid") or ""),
                    local_sha256=str(loc.get("sha256") or ""),
                    remote_sha256=str(rem.get("hash") or ""),
                    local_mtime=str(loc.get("mtime") or ""),
                    remote_mtime=str(rem.get("mtime") or ""),
                    remote_id=str(rem.get("id") or ""),
                    reason=str(c.get("reason") or "both_modified"),
                )
                recorded_conflicts.append(rec)

            # 5. Cập nhật mốc baseline cho các tệp giống nhau (`noop`)
            for entry in plan["noop"]:
                rel = entry["rel_path"]
                loc = local_files.get(rel)
                rem = remote_files.get(rel)
                if loc and rem:
                    store.upsert_state(
                        peer_id,
                        rel,
                        doc_uid=loc["doc_uid"],
                        base_local_sha256=loc["sha256"],
                        base_remote_id=str(rem["id"]),
                        base_remote_hash=str(rem.get("hash") or loc["md5"]),
                        base_remote_mtime=str(rem.get("mtime") or loc["mtime"]),
                    )

            store.upsert_peer(
                peer_id,
                peer_name=peer_name or peer_id,
                peer_kind=peer_kind,
                changes_page_token=new_page_token or prev_token,
                last_sync_at=now_utc_iso(),
            )

        summary = {
            "peer_id": peer_id,
            "peer_kind": peer_kind,
            "execute": execute,
            "pinned_only": pinned_only,
            "drive_changes_seen": changes_count,
            "plan_counts": {k: len(v) for k, v in plan.items()},
            "pushed": pushed if execute else [x["rel_path"] for x in plan["push"]],
            "pulled": pulled if execute else [x["rel_path"] for x in plan["pull"]],
            "quarantined": quarantined if execute else [x["rel_path"] for x in plan["quarantine_local"]],
            "conflicts": recorded_conflicts if execute else plan["conflicts"],
            "skipped_unpinned": [x["rel_path"] for x in plan["skipped_unpinned"]],
            "errors": errors,
        }
        run_id = store.record_run(
            peer_id=peer_id,
            mode="bisync",
            execute=execute,
            pushed=len(pushed),
            pulled=len(pulled),
            conflicts=len(recorded_conflicts) if execute else len(plan["conflicts"]),
            pinned_synced=sum(1 for x in plan["pull"] if x.get("pinned")),
            status="ok" if not errors else "partial",
            summary=summary,
        )
        return {"ok": not errors, "run_id": run_id, **summary}


def resolve_conflict(
    conflict_id: str,
    strategy: str,
    *,
    local_root: Optional[Path] = None,
    remote_backend: Optional[Any] = None,
    remote_root_id: str = "",
    remote_bytes: Optional[bytes] = None,
) -> Dict[str, Any]:
    """Giải quyết xung đột đồng bộ theo 1 trong 3 chiến lược: `keep_local`, `keep_remote`, `keep_both`."""
    strat = (strategy or "").strip().lower()
    if strat not in {"keep_local", "keep_remote", "keep_both"}:
        return {"ok": False, "error": f"Chiến lược giải quyết xung đột không hợp lệ: `{strategy}`"}

    root = local_root.resolve() if local_root else _active_local_root()
    if root is None:
        return {"ok": False, "error": "Không tìm thấy thư mục kho cục bộ đang hoạt động."}

    with StorageDB() as db, SyncStore(db) as store:
        conf = store.get_conflict(conflict_id)
        if not conf:
            return {"ok": False, "error": f"Không tìm thấy xung đột `{conflict_id}`"}
        rel = conf["rel_path"]
        dst = _resolve_under_root(root, rel)
        peer_id = conf["peer_id"]
        backup_rel = ""
        conflict_copy_rel = ""

        if strat == "keep_local":
            if dst.is_file() and remote_backend is not None:
                rem_id = conf.get("remote_id") or ""
                if rem_id:
                    remote_backend.update(rem_id, dst)
                elif remote_root_id:
                    pid = _ensure_remote_parent_id(remote_backend, remote_root_id, rel)
                    rem_id = str(remote_backend.upload(dst, pid))
                store.upsert_state(
                    peer_id,
                    rel,
                    doc_uid=conf.get("doc_uid") or "",
                    base_local_sha256=sha256_file(dst),
                    base_remote_id=rem_id,
                    base_remote_hash=md5_file(dst),
                    base_remote_mtime=_mtime_iso(dst),
                )
        elif strat == "keep_remote":
            if dst.is_file():
                backup_rel = _quarantine_backup(root, dst, reason="sync_conflicts")
            dst.parent.mkdir(parents=True, exist_ok=True)
            if remote_bytes is not None:
                dst.write_bytes(remote_bytes)
            elif remote_backend is not None and conf.get("remote_id"):
                remote_backend.download(conf["remote_id"], dst)
            if dst.is_file():
                store.upsert_state(
                    peer_id,
                    rel,
                    doc_uid=conf.get("doc_uid") or "",
                    base_local_sha256=sha256_file(dst),
                    base_remote_id=str(conf.get("remote_id") or ""),
                    base_remote_hash=str(conf.get("remote_sha256") or md5_file(dst)),
                    base_remote_mtime=str(conf.get("remote_mtime") or _mtime_iso(dst)),
                )
        elif strat == "keep_both":
            stamp = sc.now_stamp()
            alt = dst.with_name(f"{dst.stem} (conflict {stamp}){dst.suffix}")
            alt.parent.mkdir(parents=True, exist_ok=True)
            if remote_bytes is not None:
                alt.write_bytes(remote_bytes)
            elif remote_backend is not None and conf.get("remote_id"):
                remote_backend.download(conf["remote_id"], alt)
            if alt.is_file():
                conflict_copy_rel = alt.resolve().relative_to(root).as_posix()
            if dst.is_file():
                store.upsert_state(
                    peer_id,
                    rel,
                    doc_uid=conf.get("doc_uid") or "",
                    base_local_sha256=sha256_file(dst),
                    base_remote_id=str(conf.get("remote_id") or ""),
                    base_remote_hash=str(conf.get("remote_sha256") or md5_file(dst)),
                    base_remote_mtime=_mtime_iso(dst),
                )

        store.mark_conflict_resolved(conflict_id, strat, backup_path=backup_rel or conflict_copy_rel)
        return {
            "ok": True,
            "conflict_id": conflict_id,
            "rel_path": rel,
            "resolution": strat,
            "backup_path": backup_rel,
            "conflict_copy_path": conflict_copy_rel,
        }


# ============================================================================
# 5. PC <-> ANDROID LAN DELTA SYNC (TỆP + SIÊU DỮ LIỆU HỌC THUẬT)
# ============================================================================
def export_metadata_bundle(db: Optional[StorageDB] = None) -> Dict[str, Any]:
    """Xuất gói siêu dữ liệu học thuật đầy đủ (Schema v1–v8: highlights, ghi chú 16 cột, thẻ, bộ sưu tập, đồ thị tri thức, Canvas, FSRS & lịch sử tệp) để đồng bộ LAN."""
    owns = db is None
    conn_db = db if db is not None else StorageDB()
    try:
        with conn_db._lock:
            anns = [dict(r) for r in conn_db._conn.execute("SELECT * FROM annotations").fetchall()]
            notes = [dict(r) for r in conn_db._conn.execute("SELECT * FROM notes").fetchall()]
            tags = [dict(r) for r in conn_db._conn.execute("SELECT * FROM tags").fetchall()]
            doc_tags = [
                dict(r)
                for r in conn_db._conn.execute(
                    "SELECT dt.doc_uid, t.name AS tag_name, dt.created_at "
                    "FROM document_tags dt JOIN tags t ON t.tag_id = dt.tag_id"
                ).fetchall()
            ]
            citations = [dict(r) for r in conn_db._conn.execute("SELECT * FROM citations").fetchall()]
            reading = [
                dict(r)
                for r in conn_db._conn.execute(
                    "SELECT doc_uid, item_id, is_starred, reading_status, reading_locator, reading_progress, updated_at "
                    "FROM documents WHERE is_starred = 1 OR reading_status != 'unread' OR reading_progress > 0"
                ).fetchall()
            ]
            collections = [dict(r) for r in conn_db._conn.execute("SELECT * FROM collections").fetchall()]
            collection_items = [dict(r) for r in conn_db._conn.execute("SELECT * FROM collection_items").fetchall()]
            knowledge_links = [dict(r) for r in conn_db._conn.execute("SELECT * FROM knowledge_links").fetchall()]
            canvas_boards = [dict(r) for r in conn_db._conn.execute("SELECT * FROM canvas_boards").fetchall()]
            flashcards = [dict(r) for r in conn_db._conn.execute("SELECT * FROM flashcards").fetchall()]
            flashcard_reviews = [dict(r) for r in conn_db._conn.execute("SELECT * FROM flashcard_reviews").fetchall()]
            file_revisions = [dict(r) for r in conn_db._conn.execute("SELECT * FROM file_revisions").fetchall()]
        return {
            "exported_at": now_utc_iso(),
            "schema_version": 8,
            "annotations": anns,
            "notes": notes,
            "tags": tags,
            "document_tags": doc_tags,
            "citations": citations,
            "reading_states": reading,
            "collections": collections,
            "collection_items": collection_items,
            "knowledge_links": knowledge_links,
            "canvas_boards": canvas_boards,
            "flashcards": flashcards,
            "flashcard_reviews": flashcard_reviews,
            "file_revisions": file_revisions,
        }
    finally:
        if owns:
            conn_db.close()


def _sync_merged_note_fts(conn_db: StorageDB, note_id: str, title: str, aliases_json: str, tags_json: str, body_md: str) -> None:
    """Đồng bộ chỉ mục toàn văn `notes_fts` sau khi hợp nhất ghi chú từ thiết bị khác."""
    try:
        aliases = json.loads(aliases_json or "[]")
        aliases_txt = " ".join(str(x) for x in aliases if x) if isinstance(aliases, list) else ""
    except Exception:
        aliases_txt = ""
    try:
        tags = json.loads(tags_json or "[]")
        tags_txt = " ".join(str(x) for x in tags if x) if isinstance(tags, list) else ""
    except Exception:
        tags_txt = ""
    title_ascii = sc.strip_accents(title).lower()
    body_ascii = sc.strip_accents(body_md).lower()
    conn_db._conn.execute("DELETE FROM notes_fts WHERE note_id = ?", (note_id,))
    conn_db._conn.execute(
        "INSERT INTO notes_fts(note_id, title, title_ascii, aliases, tags, body_ascii) VALUES (?, ?, ?, ?, ?, ?)",
        (note_id, title, title_ascii, aliases_txt, tags_txt, body_ascii),
    )


def _merge_tags_and_doc_tags(conn_db: StorageDB, bundle: Dict[str, Any]) -> Tuple[int, int]:
    tags_merged = 0
    for t in bundle.get("tags") or []:
        nm = str(t.get("name") or "").strip().lower()
        if not nm:
            continue
        conn_db._conn.execute(
            "INSERT INTO tags(name, color, parent_tag, created_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(name) DO NOTHING",
            (nm, str(t.get("color") or "#6366f1"), str(t.get("parent_tag") or ""), str(t.get("created_at") or now_utc_iso())),
        )
        tags_merged += 1
    tag_id_by_name: Dict[str, int] = {
        str(row["name"]): int(row["tag_id"])
        for row in conn_db._conn.execute("SELECT tag_id, name FROM tags").fetchall()
    }
    doc_tags_merged = 0
    for dt in bundle.get("document_tags") or []:
        duid = str(dt.get("doc_uid") or "").strip()
        tnm = str(dt.get("tag_name") or "").strip().lower()
        tid = tag_id_by_name.get(tnm)
        if duid and tid:
            conn_db._conn.execute(
                "INSERT OR IGNORE INTO document_tags(doc_uid, tag_id, created_at) VALUES (?, ?, ?)",
                (duid, tid, str(dt.get("created_at") or now_utc_iso())),
            )
            doc_tags_merged += 1
    return tags_merged, doc_tags_merged


def _merge_annotations(conn_db: StorageDB, rows: List[Dict[str, Any]]) -> int:
    count = 0
    for ann in rows:
        aid = str(ann.get("ann_id") or "").strip()
        if not aid:
            continue
        cur = conn_db._conn.execute("SELECT updated_at FROM annotations WHERE ann_id = ?", (aid,)).fetchone()
        inc_upd = str(ann.get("updated_at") or "")
        if cur is None or inc_upd >= str(cur["updated_at"] or ""):
            locator = str(ann.get("locator") or "").strip()
            if not locator and ann.get("page_no"):
                locator = f"page:{int(ann['page_no'])}"
            note_md = str(ann.get("note_md") if ann.get("note_md") is not None else (ann.get("note_text") or ""))
            conn_db._conn.execute(
                "INSERT INTO annotations(ann_id, doc_uid, item_id, locator, quote_text, note_md, color, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(ann_id) DO UPDATE SET doc_uid=excluded.doc_uid, item_id=excluded.item_id, "
                "locator=excluded.locator, quote_text=excluded.quote_text, note_md=excluded.note_md, "
                "color=excluded.color, updated_at=excluded.updated_at",
                (
                    aid,
                    str(ann.get("doc_uid") or ""),
                    str(ann.get("item_id") or ""),
                    locator,
                    str(ann.get("quote_text") or ""),
                    note_md,
                    str(ann.get("color") or "yellow"),
                    str(ann.get("created_at") or now_utc_iso()),
                    inc_upd or now_utc_iso(),
                ),
            )
            count += 1
    return count


def _merge_notes(conn_db: StorageDB, rows: List[Dict[str, Any]]) -> int:
    count = 0
    for nt in rows:
        nid = str(nt.get("note_id") or "").strip()
        if not nid:
            continue
        cur = conn_db._conn.execute("SELECT updated_at FROM notes WHERE note_id = ?", (nid,)).fetchone()
        inc_upd = str(nt.get("updated_at") or "")
        if cur is None or inc_upd >= str(cur["updated_at"] or ""):
            title = str(nt.get("title") or "")
            body_md = str(nt.get("body_md") or "")
            aliases_json = str(nt.get("aliases_json") or "[]")
            tags_json = str(nt.get("tags_json") or "[]")
            properties_json = str(nt.get("properties_json") or "{}")
            raw_wc = nt.get("word_count")
            word_count = int(raw_wc) if raw_wc is not None else len(body_md.split())
            conn_db._conn.execute(
                "INSERT INTO notes("
                "note_id, doc_uid, title, body_md, links_json, obsidian_rel_path, created_at, updated_at, "
                "note_type, aliases_json, tags_json, properties_json, folder_path, word_count, is_pinned, daily_date"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(note_id) DO UPDATE SET doc_uid=excluded.doc_uid, title=excluded.title, "
                "body_md=excluded.body_md, links_json=excluded.links_json, obsidian_rel_path=excluded.obsidian_rel_path, "
                "updated_at=excluded.updated_at, note_type=excluded.note_type, aliases_json=excluded.aliases_json, "
                "tags_json=excluded.tags_json, properties_json=excluded.properties_json, folder_path=excluded.folder_path, "
                "word_count=excluded.word_count, is_pinned=excluded.is_pinned, daily_date=excluded.daily_date",
                (
                    nid,
                    str(nt.get("doc_uid") or ""),
                    title,
                    body_md,
                    str(nt.get("links_json") or "[]"),
                    str(nt.get("obsidian_rel_path") or ""),
                    str(nt.get("created_at") or now_utc_iso()),
                    inc_upd or now_utc_iso(),
                    str(nt.get("note_type") or "permanent"),
                    aliases_json,
                    tags_json,
                    properties_json,
                    str(nt.get("folder_path") or ""),
                    word_count,
                    int(nt.get("is_pinned") or 0),
                    str(nt.get("daily_date") or ""),
                ),
            )
            _sync_merged_note_fts(conn_db, nid, title, aliases_json, tags_json, body_md)
            count += 1
    return count


def _merge_citations(conn_db: StorageDB, rows: List[Dict[str, Any]]) -> int:
    count = 0
    for cit in rows:
        duid = str(cit.get("doc_uid") or "").strip()
        if not duid:
            continue
        cur = conn_db._conn.execute("SELECT updated_at FROM citations WHERE doc_uid = ?", (duid,)).fetchone()
        inc_upd = str(cit.get("updated_at") or "")
        if cur is None or inc_upd >= str(cur["updated_at"] or ""):
            conn_db._conn.execute(
                "INSERT INTO citations(doc_uid, cite_key, doi, isbn, arxiv_id, title, authors_json, year, venue, publisher, url, bibtex_raw, source_api, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(doc_uid) DO UPDATE SET cite_key=excluded.cite_key, doi=excluded.doi, isbn=excluded.isbn, "
                "arxiv_id=excluded.arxiv_id, title=excluded.title, authors_json=excluded.authors_json, year=excluded.year, "
                "venue=excluded.venue, publisher=excluded.publisher, url=excluded.url, bibtex_raw=excluded.bibtex_raw, "
                "source_api=excluded.source_api, updated_at=excluded.updated_at",
                (
                    duid,
                    str(cit.get("cite_key") or ""),
                    str(cit.get("doi") or ""),
                    str(cit.get("isbn") or ""),
                    str(cit.get("arxiv_id") or ""),
                    str(cit.get("title") or ""),
                    str(cit.get("authors_json") or "[]"),
                    int(cit.get("year") or 0),
                    str(cit.get("venue") or ""),
                    str(cit.get("publisher") or ""),
                    str(cit.get("url") or ""),
                    str(cit.get("bibtex_raw") or ""),
                    str(cit.get("source_api") or ""),
                    inc_upd or now_utc_iso(),
                ),
            )
            count += 1
    return count


def _merge_reading_states(conn_db: StorageDB, rows: List[Dict[str, Any]]) -> int:
    count = 0
    for rs in rows:
        duid = str(rs.get("doc_uid") or "").strip()
        if not duid:
            continue
        cur = conn_db._conn.execute(
            "SELECT is_starred, reading_progress FROM documents WHERE doc_uid = ?",
            (duid,),
        ).fetchone()
        if cur is not None:
            new_star = max(int(cur["is_starred"] or 0), int(rs.get("is_starred") or rs.get("starred") or 0))
            new_prog = max(float(cur["reading_progress"] or 0.0), float(rs.get("reading_progress") or 0.0))
            conn_db._conn.execute(
                "UPDATE documents SET is_starred = ?, reading_status = ?, reading_locator = ?, reading_progress = ?, updated_at = ? WHERE doc_uid = ?",
                (new_star, str(rs.get("reading_status") or "reading"), str(rs.get("reading_locator") or ""), new_prog, now_utc_iso(), duid),
            )
            count += 1
    return count


def _merge_collections(conn_db: StorageDB, col_rows: List[Dict[str, Any]], item_rows: List[Dict[str, Any]]) -> Tuple[int, int]:
    cols_merged = 0
    for col in col_rows:
        col_name = str(col.get("name") or "").strip()
        cid = str(col.get("col_id") or "").strip()
        if not cid:
            if not col_name:
                continue
            cid = "col_" + hashlib.sha1(col_name.lower().encode("utf-8")).hexdigest()[:12]
        cur = conn_db._conn.execute("SELECT updated_at FROM collections WHERE col_id = ?", (cid,)).fetchone()
        inc_upd = str(col.get("updated_at") or "")
        if cur is None or inc_upd >= str(cur["updated_at"] or ""):
            conn_db._conn.execute(
                "INSERT INTO collections(col_id, name, description, filter_json, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(col_id) DO UPDATE SET name=excluded.name, description=excluded.description, "
                "filter_json=excluded.filter_json, updated_at=excluded.updated_at",
                (
                    cid,
                    col_name,
                    str(col.get("description") or ""),
                    str(col.get("filter_json") or "{}"),
                    str(col.get("created_at") or now_utc_iso()),
                    inc_upd or now_utc_iso(),
                ),
            )
            cols_merged += 1

    items_merged = 0
    for ci in item_rows:
        cid = str(ci.get("col_id") or "").strip()
        duid = str(ci.get("doc_uid") or "").strip()
        if cid and duid:
            exists_col = conn_db._conn.execute("SELECT 1 FROM collections WHERE col_id = ?", (cid,)).fetchone()
            if exists_col is not None:
                conn_db._conn.execute(
                    "INSERT OR IGNORE INTO collection_items(col_id, doc_uid, added_at) VALUES (?, ?, ?)",
                    (cid, duid, str(ci.get("added_at") or now_utc_iso())),
                )
                items_merged += 1
    return cols_merged, items_merged


def _merge_knowledge_links(conn_db: StorageDB, rows: List[Dict[str, Any]]) -> int:
    count = 0
    for kl in rows:
        sk = str(kl.get("source_kind") or "").strip()
        sid = str(kl.get("source_id") or "").strip()
        tk = str(kl.get("target_kind") or "").strip()
        tgt_id = str(kl.get("target_id") or "").strip()
        traw = str(kl.get("target_raw") or "")
        rel = str(kl.get("relation") or "wikilink")
        if not (sk and sid and tk):
            continue
        cur = conn_db._conn.execute(
            "SELECT link_id, updated_at FROM knowledge_links "
            "WHERE source_kind = ? AND source_id = ? AND target_kind = ? AND target_id = ? AND target_raw = ? AND relation = ?",
            (sk, sid, tk, tgt_id, traw, rel),
        ).fetchone()
        inc_upd = str(kl.get("updated_at") or "")
        raw_weight = kl.get("weight")
        weight_val = float(raw_weight) if raw_weight is not None else 1.0
        if cur is None:
            conn_db._conn.execute(
                "INSERT INTO knowledge_links("
                "source_kind, source_id, target_kind, target_id, target_raw, target_heading, alias_text, "
                "relation, context_snippet, weight, is_manual, created_at, updated_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    sk,
                    sid,
                    tk,
                    tgt_id,
                    traw,
                    str(kl.get("target_heading") or ""),
                    str(kl.get("alias_text") or ""),
                    rel,
                    str(kl.get("context_snippet") or ""),
                    weight_val,
                    int(kl.get("is_manual") or 0),
                    str(kl.get("created_at") or now_utc_iso()),
                    inc_upd or now_utc_iso(),
                ),
            )
            count += 1
        elif inc_upd >= str(cur["updated_at"] or ""):
            conn_db._conn.execute(
                "UPDATE knowledge_links SET target_heading = ?, alias_text = ?, context_snippet = ?, "
                "weight = ?, is_manual = ?, updated_at = ? WHERE link_id = ?",
                (
                    str(kl.get("target_heading") or ""),
                    str(kl.get("alias_text") or ""),
                    str(kl.get("context_snippet") or ""),
                    weight_val,
                    int(kl.get("is_manual") or 0),
                    inc_upd or now_utc_iso(),
                    int(cur["link_id"]),
                ),
            )
            count += 1
    return count


def _merge_canvas_boards(conn_db: StorageDB, rows: List[Dict[str, Any]]) -> int:
    count = 0
    for cv in rows:
        cvid = str(cv.get("canvas_id") or "").strip()
        if not cvid:
            continue
        cur = conn_db._conn.execute("SELECT updated_at FROM canvas_boards WHERE canvas_id = ?", (cvid,)).fetchone()
        inc_upd = str(cv.get("updated_at") or "")
        if cur is None or inc_upd >= str(cur["updated_at"] or ""):
            conn_db._conn.execute(
                "INSERT INTO canvas_boards(canvas_id, title, description, nodes_json, edges_json, viewport_json, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(canvas_id) DO UPDATE SET title=excluded.title, description=excluded.description, "
                "nodes_json=excluded.nodes_json, edges_json=excluded.edges_json, viewport_json=excluded.viewport_json, "
                "updated_at=excluded.updated_at",
                (
                    cvid,
                    str(cv.get("title") or ""),
                    str(cv.get("description") or ""),
                    str(cv.get("nodes_json") or "[]"),
                    str(cv.get("edges_json") or "[]"),
                    str(cv.get("viewport_json") or "{}"),
                    str(cv.get("created_at") or now_utc_iso()),
                    inc_upd or now_utc_iso(),
                ),
            )
            count += 1
    return count


def _merge_flashcards_and_reviews(
    conn_db: StorageDB,
    card_rows: List[Dict[str, Any]],
    review_rows: List[Dict[str, Any]],
) -> Tuple[int, int]:
    cards_merged = 0
    for fc in card_rows:
        fcid = str(fc.get("card_id") or "").strip()
        if not fcid:
            continue
        cur = conn_db._conn.execute("SELECT updated_at, reps FROM flashcards WHERE card_id = ?", (fcid,)).fetchone()
        inc_upd = str(fc.get("updated_at") or "")
        inc_reps = int(fc.get("reps") or 0)
        if cur is None or inc_upd > str(cur["updated_at"] or "") or (inc_upd == str(cur["updated_at"] or "") and inc_reps >= int(cur["reps"] or 0)):
            conn_db._conn.execute(
                "INSERT INTO flashcards("
                "card_id, source_kind, source_id, deck, card_type, front_md, back_md, tags_json, "
                "stability, difficulty, elapsed_days, scheduled_days, reps, lapses, state, due_at, "
                "last_review_at, suspended, created_at, updated_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(card_id) DO UPDATE SET source_kind=excluded.source_kind, source_id=excluded.source_id, "
                "deck=excluded.deck, card_type=excluded.card_type, front_md=excluded.front_md, back_md=excluded.back_md, "
                "tags_json=excluded.tags_json, stability=excluded.stability, difficulty=excluded.difficulty, "
                "elapsed_days=excluded.elapsed_days, scheduled_days=excluded.scheduled_days, reps=excluded.reps, "
                "lapses=excluded.lapses, state=excluded.state, due_at=excluded.due_at, last_review_at=excluded.last_review_at, "
                "suspended=excluded.suspended, updated_at=excluded.updated_at",
                (
                    fcid,
                    str(fc.get("source_kind") or "manual"),
                    str(fc.get("source_id") or ""),
                    str(fc.get("deck") or "Mặc định"),
                    str(fc.get("card_type") or "qa"),
                    str(fc.get("front_md") or ""),
                    str(fc.get("back_md") or ""),
                    str(fc.get("tags_json") or "[]"),
                    float(fc.get("stability") or 0.0),
                    float(raw_diff) if (raw_diff := fc.get("difficulty")) is not None else 5.0,
                    float(fc.get("elapsed_days") or 0.0),
                    float(fc.get("scheduled_days") or 0.0),
                    inc_reps,
                    int(fc.get("lapses") or 0),
                    str(fc.get("state") or "new"),
                    str(fc.get("due_at") or ""),
                    str(fc.get("last_review_at") or ""),
                    int(fc.get("suspended") or 0),
                    str(fc.get("created_at") or now_utc_iso()),
                    inc_upd or now_utc_iso(),
                ),
            )
            cards_merged += 1

    reviews_merged = 0
    for rv in review_rows:
        fcid = str(rv.get("card_id") or "").strip()
        rev_at = str(rv.get("reviewed_at") or "")
        rating = int(rv.get("rating") or 0)
        if not (fcid and rev_at and rating > 0):
            continue
        exists_card = conn_db._conn.execute("SELECT 1 FROM flashcards WHERE card_id = ?", (fcid,)).fetchone()
        if exists_card is None:
            continue
        dup = conn_db._conn.execute(
            "SELECT 1 FROM flashcard_reviews WHERE card_id = ? AND rating = ? AND reviewed_at = ?",
            (fcid, rating, rev_at),
        ).fetchone()
        if dup is None:
            conn_db._conn.execute(
                "INSERT INTO flashcard_reviews(card_id, rating, prev_state, next_state, scheduled_days, reviewed_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    fcid,
                    rating,
                    str(rv.get("prev_state") or ""),
                    str(rv.get("next_state") or ""),
                    float(rv.get("scheduled_days") or 0.0),
                    rev_at,
                ),
            )
            reviews_merged += 1
    return cards_merged, reviews_merged


def _merge_file_revisions(conn_db: StorageDB, rows: List[Dict[str, Any]]) -> int:
    count = 0
    for fr in rows:
        rvid = str(fr.get("rev_id") or "").strip()
        if not rvid:
            continue
        cur_rv = conn_db._conn.execute(
            "INSERT OR IGNORE INTO file_revisions("
            "rev_id, item_id, rel_path, sha256, size_bytes, mime_type, encoding, snapshot_path, summary, diff_preview, created_at"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                rvid,
                str(fr.get("item_id") or ""),
                str(fr.get("rel_path") or ""),
                str(fr.get("sha256") or ""),
                int(fr.get("size_bytes") or 0),
                str(fr.get("mime_type") or ""),
                str(fr.get("encoding") or "utf-8"),
                str(fr.get("snapshot_path") or ""),
                str(fr.get("summary") or ""),
                str(fr.get("diff_preview") or ""),
                str(fr.get("created_at") or now_utc_iso()),
            ),
        )
        if cur_rv.rowcount > 0:
            count += 1
    return count


def _bundle_list(bundle: Dict[str, Any], key: str) -> List[Dict[str, Any]]:
    raw = bundle.get(key)
    return list(raw) if isinstance(raw, list) else []


def merge_metadata_bundle(bundle: Dict[str, Any], db: Optional[StorageDB] = None) -> Dict[str, Any]:
    """Hợp nhất 2 chiều gói siêu dữ liệu học thuật từ thiết bị LAN (LWW theo `updated_at` + G-Set union không mất dữ liệu, phủ đầy đủ Schema v1–v9)."""
    owns = db is None
    conn_db = db if db is not None else StorageDB()
    try:
        with conn_db._lock:
            tags_n, doc_tags_n = _merge_tags_and_doc_tags(conn_db, bundle)
            cols_n, col_items_n = _merge_collections(conn_db, _bundle_list(bundle, "collections"), _bundle_list(bundle, "collection_items"))
            cards_n, reviews_n = _merge_flashcards_and_reviews(conn_db, _bundle_list(bundle, "flashcards"), _bundle_list(bundle, "flashcard_reviews"))
            merged: Dict[str, int] = {
                "annotations": _merge_annotations(conn_db, _bundle_list(bundle, "annotations")),
                "notes": _merge_notes(conn_db, _bundle_list(bundle, "notes")),
                "tags": tags_n,
                "document_tags": doc_tags_n,
                "citations": _merge_citations(conn_db, _bundle_list(bundle, "citations")),
                "reading_states": _merge_reading_states(conn_db, _bundle_list(bundle, "reading_states")),
                "collections": cols_n,
                "collection_items": col_items_n,
                "knowledge_links": _merge_knowledge_links(conn_db, _bundle_list(bundle, "knowledge_links")),
                "canvas_boards": _merge_canvas_boards(conn_db, _bundle_list(bundle, "canvas_boards")),
                "flashcards": cards_n,
                "flashcard_reviews": reviews_n,
                "file_revisions": _merge_file_revisions(conn_db, _bundle_list(bundle, "file_revisions")),
            }
            conn_db._conn.commit()
        return {"ok": True, "merged": merged}
    finally:
        if owns:
            conn_db.close()


def export_hlc_oplog_delta(
    peer_id: str = "",
    *,
    device_id: str = "kas-local",
    limit: int = 5000,
    db: Optional[StorageDB] = None,
) -> Dict[str, Any]:
    """Xuất lô delta thao tác HLC/CRDT mới hơn mốc ngang hàng `sync_peer_watermarks` (Schema v9 / ADR-03)."""
    owns = db is None
    conn_db = db if db is not None else StorageDB()
    try:
        return SyncOplogEngine(conn_db, device_id=device_id).export_delta_since(peer_id=peer_id, limit=limit)
    finally:
        if owns:
            conn_db.close()


def apply_hlc_oplog_delta(
    bundle: Dict[str, Any],
    *,
    peer_id: str = "",
    device_id: str = "kas-local",
    db: Optional[StorageDB] = None,
) -> Dict[str, Any]:
    """Áp dụng lô delta thao tác HLC/CRDT từ thiết bị ngang hàng bảo đảm Tính hội tụ mạnh cuối cùng (SEC)."""
    owns = db is None
    conn_db = db if db is not None else StorageDB()
    try:
        ops = bundle.get("ops") if isinstance(bundle, dict) else []
        eff_peer = peer_id or str(bundle.get("source_device_id") or "") if isinstance(bundle, dict) else peer_id
        return SyncOplogEngine(conn_db, device_id=device_id).apply_remote_ops(ops or [], peer_id=eff_peer)
    finally:
        if owns:
            conn_db.close()


def append_hlc_oplog_op(
    entity_type: str,
    entity_id: str,
    payload: Optional[Dict[str, Any]] = None,
    *,
    merge_strategy: str = "lww_register",
    is_deleted: bool = False,
    device_id: str = "kas-local",
    apply_materialized: bool = True,
    db: Optional[StorageDB] = None,
) -> Dict[str, Any]:
    """Ghi một thao tác cục bộ gắn nhãn HLC vào `sync_oplog` (Schema v9 / ADR-03)."""
    owns = db is None
    conn_db = db if db is not None else StorageDB()
    try:
        op = SyncOplogEngine(conn_db, device_id=device_id).append_op(
            entity_type,
            entity_id,
            payload,
            merge_strategy=merge_strategy,
            is_deleted=is_deleted,
            apply_materialized=apply_materialized,
        )
        return {"ok": True, "op": op}
    finally:
        if owns:
            conn_db.close()


def hlc_oplog_status(
    peer_id: str = "",
    *,
    device_id: str = "kas-local",
    db: Optional[StorageDB] = None,
) -> Dict[str, Any]:
    """Thống kê trạng thái nhật ký thao tác HLC/CRDT (`sync_oplog`) và mốc đồng bộ ngang hàng (`sync_peer_watermarks`)."""
    owns = db is None
    conn_db = db if db is not None else StorageDB()
    try:
        eng = SyncOplogEngine(conn_db, device_id=device_id)
        with conn_db._lock:
            total_ops = int(conn_db._conn.execute("SELECT COUNT(*) FROM sync_oplog").fetchone()[0] or 0)
            tombstones = int(conn_db._conn.execute("SELECT COUNT(*) FROM sync_oplog WHERE is_deleted = 1").fetchone()[0] or 0)
            by_type = {
                str(r["entity_type"]): int(r["cnt"])
                for r in conn_db._conn.execute(
                    "SELECT entity_type, COUNT(*) AS cnt FROM sync_oplog GROUP BY entity_type ORDER BY entity_type"
                ).fetchall()
            }
            if peer_id.strip():
                wm_rows = conn_db._conn.execute(
                    "SELECT peer_id, last_hlc_wall_ms, last_hlc_logical, last_device_id, updated_at "
                    "FROM sync_peer_watermarks WHERE peer_id = ?",
                    (peer_id.strip(),),
                ).fetchall()
            else:
                wm_rows = conn_db._conn.execute(
                    "SELECT peer_id, last_hlc_wall_ms, last_hlc_logical, last_device_id, updated_at "
                    "FROM sync_peer_watermarks ORDER BY updated_at DESC"
                ).fetchall()
        return {
            "ok": True,
            "schema_version": conn_db.schema_version(),
            "device_id": eng.device_id,
            "clock": {"wall_ms": eng.clock.wall_ms, "logical": eng.clock.logical, "device_id": eng.device_id},
            "total_ops": total_ops,
            "tombstone_ops": tombstones,
            "by_entity_type": by_type,
            "watermarks": [dict(r) for r in wm_rows],
        }
    finally:
        if owns:
            conn_db.close()


def compact_hlc_oplog(
    *,
    keep_tombstone_days: int = 90,
    device_id: str = "kas-local",
    db: Optional[StorageDB] = None,
) -> Dict[str, Any]:
    """Nén an toàn nhật ký `sync_oplog`, giữ nguyên trạng thái thắng cuộc và bia mộ trong cửa sổ an toàn."""
    owns = db is None
    conn_db = db if db is not None else StorageDB()
    try:
        res = SyncOplogEngine(conn_db, device_id=device_id).compact_oplog(keep_tombstone_days=keep_tombstone_days)
        return {"ok": True, **res}
    finally:
        if owns:
            conn_db.close()


def build_lan_manifest(local_root: Optional[Path] = None, *, peer_id: str = "lan-default") -> Dict[str, Any]:
    """Sinh manifest đồng bộ delta cho kho cục bộ hiện tại (PC ↔ Android)."""
    root = local_root.resolve() if local_root else _active_local_root()
    if root is None:
        return {"ok": False, "error": "Chưa chọn kho cục bộ để tạo manifest đồng bộ LAN."}
    with StorageDB() as db, SyncStore(db) as store:
        files = scan_local_tree(root, db=db)
        pins = {p["rel_path"] for p in store.list_pinned(peer_id)} | {p["rel_path"] for p in store.list_pinned("default")}
        for rp, info in files.items():
            info["pinned"] = _is_path_pinned(rp, pins)
        bundle = export_metadata_bundle(db)
        meta_counts = {k: len(v) for k, v in bundle.items() if isinstance(v, list)}
    vc = sc.active_vault()
    return {
        "ok": True,
        "generated_at": now_utc_iso(),
        "vault_slug": vc.slug if vc else sc.VAULT_SLUG,
        "file_count": len(files),
        "files": files,
        "metadata_counts": meta_counts,
    }


def _lan_http_json(
    url: str,
    *,
    method: str = "GET",
    payload: Optional[Dict[str, Any]] = None,
    lan_token: str = "",
    timeout: int = 30,
) -> Dict[str, Any]:
    hdrs: Dict[str, str] = {"User-Agent": "KariusAcademicSystem-Sync/2.3.0"}
    if lan_token:
        hdrs["X-KAS-LAN-Token"] = lan_token
    data = None
    if payload is not None:
        hdrs["Content-Type"] = "application/json"
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _lan_http_bytes(
    url: str,
    *,
    method: str = "GET",
    body: Optional[bytes] = None,
    lan_token: str = "",
    timeout: int = 60,
) -> bytes:
    hdrs: Dict[str, str] = {"User-Agent": "KariusAcademicSystem-Sync/2.3.0"}
    if lan_token:
        hdrs["X-KAS-LAN-Token"] = lan_token
    if body is not None:
        hdrs["Content-Type"] = "application/octet-stream"
    req = urllib.request.Request(url, data=body, headers=hdrs, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def run_lan_delta_sync(
    remote_url: str,
    local_root: Optional[Path] = None,
    *,
    lan_token: str = "",
    peer_id: str = "lan-peer",
    execute: bool = False,
    pinned_only: bool = False,
    sync_metadata: bool = True,
) -> Dict[str, Any]:
    """Chạy đồng bộ 2 chiều PC ↔ Android qua Wi-Fi LAN (chỉ truyền tệp delta `sha256` + hợp nhất siêu dữ liệu học thuật)."""
    base = (remote_url or "").strip().rstrip("/")
    if not (base.startswith("http://") or base.startswith("https://")):
        return {"ok": False, "error": f"URL máy chủ đồng bộ LAN không hợp lệ: `{remote_url}`"}
    root = local_root.resolve() if local_root else _active_local_root()
    if root is None:
        return {"ok": False, "error": "Chưa chọn kho cục bộ để đồng bộ LAN."}

    try:
        remote_manifest = _lan_http_json(f"{base}/api/sync/lan/manifest", lan_token=lan_token)
    except Exception as exc:
        return {"ok": False, "error": f"Không đọc được manifest từ `{base}`: {exc}"}
    if not remote_manifest.get("ok"):
        return {"ok": False, "error": str(remote_manifest.get("error") or "Manifest từ xa không hợp lệ.")}

    with StorageDB() as db, SyncStore(db) as store:
        store.upsert_peer(peer_id, peer_name=base, peer_kind="lan_pc", endpoint_url=base)
        local_files = scan_local_tree(root, db=db)
        remote_files_raw = remote_manifest.get("files") or {}
        remote_files: Dict[str, Dict[str, Any]] = {}
        for rp, info in remote_files_raw.items():
            remote_files[rp] = {
                **info,
                "id": rp,
                "hash": str(info.get("sha256") or info.get("md5") or ""),
            }
        states = store.get_states(peer_id)
        pinned_paths = {p["rel_path"] for p in store.list_pinned(peer_id)} | {p["rel_path"] for p in store.list_pinned("default")}
        for rp, info in remote_files.items():
            if info.get("pinned"):
                pinned_paths.add(rp)

        plan = compute_3way_plan(local_files, remote_files, states, pinned_only=pinned_only, pinned_paths=pinned_paths)
        pushed: List[str] = []
        pulled: List[str] = []
        recorded_conflicts: List[Dict[str, Any]] = []
        errors: List[str] = []
        meta_sync_res: Dict[str, Any] = {}

        if execute:
            # 1. Push local changed/new files to LAN peer
            for entry in plan["push"]:
                rel = entry["rel_path"]
                loc = entry["local"]
                src = _resolve_under_root(root, rel)
                try:
                    q = urllib.parse.urlencode({"path": rel, "sha256": loc["sha256"]})
                    _lan_http_bytes(f"{base}/api/sync/lan/file?{q}", method="POST", body=src.read_bytes(), lan_token=lan_token)
                    store.upsert_state(
                        peer_id,
                        rel,
                        doc_uid=loc["doc_uid"],
                        base_local_sha256=loc["sha256"],
                        base_remote_id=rel,
                        base_remote_hash=loc["sha256"],
                        base_remote_mtime=loc["mtime"],
                    )
                    pushed.append(rel)
                except Exception as exc:
                    errors.append(f"lan_push {rel}: {exc}")

            # 2. Pull remote changed/new files from LAN peer
            for entry in plan["pull"]:
                rel = entry["rel_path"]
                rem = entry["remote"]
                dst = _resolve_under_root(root, rel)
                try:
                    if dst.is_file():
                        _quarantine_backup(root, dst, reason="lan_sync_pull")
                    q = urllib.parse.urlencode({"path": rel})
                    raw = _lan_http_bytes(f"{base}/api/sync/lan/file?{q}", method="GET", lan_token=lan_token)
                    expected_sha = str(rem.get("sha256") or "")
                    actual_sha = hashlib.sha256(raw).hexdigest()
                    if expected_sha and actual_sha != expected_sha:
                        raise RuntimeError(f"Sai chữ ký SHA-256 khi tải `{rel}`")
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    dst.write_bytes(raw)
                    store.upsert_state(
                        peer_id,
                        rel,
                        doc_uid=str(rem.get("doc_uid") or new_doc_uid()),
                        base_local_sha256=actual_sha,
                        base_remote_id=rel,
                        base_remote_hash=actual_sha,
                        base_remote_mtime=str(rem.get("mtime") or _mtime_iso(dst)),
                    )
                    pulled.append(rel)
                except Exception as exc:
                    errors.append(f"lan_pull {rel}: {exc}")

            # 3. Record conflicts
            for c in plan["conflicts"]:
                loc = c.get("local") or {}
                rem = c.get("remote") or {}
                rec = store.record_conflict(
                    peer_id=peer_id,
                    rel_path=c["rel_path"],
                    doc_uid=str(loc.get("doc_uid") or rem.get("doc_uid") or ""),
                    local_sha256=str(loc.get("sha256") or ""),
                    remote_sha256=str(rem.get("sha256") or ""),
                    local_mtime=str(loc.get("mtime") or ""),
                    remote_mtime=str(rem.get("mtime") or ""),
                    remote_id=c["rel_path"],
                    reason=str(c.get("reason") or "both_modified"),
                )
                recorded_conflicts.append(rec)

            # 4. Update noop baselines
            for entry in plan["noop"]:
                rel = entry["rel_path"]
                loc = local_files.get(rel)
                rem = remote_files.get(rel)
                if loc and rem:
                    store.upsert_state(
                        peer_id,
                        rel,
                        doc_uid=loc["doc_uid"],
                        base_local_sha256=loc["sha256"],
                        base_remote_id=rel,
                        base_remote_hash=str(rem.get("sha256") or loc["sha256"]),
                        base_remote_mtime=str(rem.get("mtime") or loc["mtime"]),
                    )

            # 5. Two-way academic metadata sync (annotations, notes, tags, citations, reading states + HLC/CRDT oplog delta)
            oplog_sync_res: Dict[str, Any] = {}
            if sync_metadata:
                try:
                    remote_meta = _lan_http_json(f"{base}/api/sync/lan/metadata", method="GET", lan_token=lan_token)
                    in_res = merge_metadata_bundle(remote_meta, db=db)
                    local_bundle = export_metadata_bundle(db=db)
                    out_res = _lan_http_json(
                        f"{base}/api/sync/lan/metadata",
                        method="POST",
                        payload=local_bundle,
                        lan_token=lan_token,
                    )
                    meta_sync_res = {"pulled": in_res.get("merged", {}), "pushed": out_res.get("merged", {})}
                except Exception as exc:
                    errors.append(f"metadata_sync: {exc}")

                # 5b. Schema v9 HLC/CRDT Oplog delta exchange (tương thích ngược: bỏ qua êm nếu peer cũ chưa có endpoint)
                try:
                    q_oplog = urllib.parse.urlencode({"peer_id": peer_id})
                    remote_delta = _lan_http_json(f"{base}/api/sync/oplog/delta?{q_oplog}", method="GET", lan_token=lan_token)
                    in_op_res = apply_hlc_oplog_delta(remote_delta, peer_id=peer_id, db=db)
                    local_delta = export_hlc_oplog_delta(peer_id=peer_id, db=db)
                    out_op_res = _lan_http_json(
                        f"{base}/api/sync/oplog/apply",
                        method="POST",
                        payload={**local_delta, "peer_id": peer_id},
                        lan_token=lan_token,
                    )
                    oplog_sync_res = {
                        "pulled_ops": int(in_op_res.get("inserted_ops") or 0),
                        "pushed_ops": int(out_op_res.get("inserted_ops") or 0),
                        "materialized_entities": int(in_op_res.get("materialized_entities") or 0),
                    }
                except Exception:
                    oplog_sync_res = {"skipped": True, "reason": "remote_peer_legacy_or_unavailable"}

            store.upsert_peer(peer_id, peer_name=base, peer_kind="lan_pc", endpoint_url=base, last_sync_at=now_utc_iso())

        summary = {
            "peer_id": peer_id,
            "remote_url": base,
            "execute": execute,
            "pinned_only": pinned_only,
            "plan_counts": {k: len(v) for k, v in plan.items()},
            "pushed": pushed if execute else [x["rel_path"] for x in plan["push"]],
            "pulled": pulled if execute else [x["rel_path"] for x in plan["pull"]],
            "conflicts": recorded_conflicts if execute else plan["conflicts"],
            "skipped_unpinned": [x["rel_path"] for x in plan["skipped_unpinned"]],
            "metadata_sync": meta_sync_res,
            "oplog_sync": oplog_sync_res if execute else {},
            "errors": errors,
        }
        run_id = store.record_run(
            peer_id=peer_id,
            mode="lan_delta",
            execute=execute,
            pushed=len(pushed),
            pulled=len(pulled),
            conflicts=len(recorded_conflicts) if execute else len(plan["conflicts"]),
            pinned_synced=sum(1 for x in plan["pull"] if x.get("pinned")),
            status="ok" if not errors else "partial",
            summary=summary,
        )
        return {"ok": not errors, "run_id": run_id, **summary}


def sync_overview() -> Dict[str, Any]:
    """Tổng quan trạng thái đồng bộ 2 chiều (peers, pinned, open conflicts, recent runs, backends)."""
    from karius_academic_system.core.drive_factory import detect_drive_backends

    with SyncStore() as store:
        return {
            "ok": True,
            "peers": store.list_peers(),
            "pinned": store.list_pinned(),
            "open_conflicts": store.list_conflicts(status="open"),
            "recent_runs": store.list_runs(limit=15),
            "backends": detect_drive_backends(),
        }


# ============================================================================
# 6. CLI `kas sync` (`kas dong-bo`)
# ============================================================================
def _run_oplog_cli(args: argparse.Namespace) -> int:
    action = str(args.oplog_cmd)
    if action == "status":
        print(json.dumps(hlc_oplog_status(peer_id=args.peer, device_id=args.device), ensure_ascii=False, indent=2))
        return 0
    if action == "export":
        delta = export_hlc_oplog_delta(peer_id=args.peer, device_id=args.device, limit=args.limit)
        raw = json.dumps(delta, ensure_ascii=False, indent=2)
        if args.out:
            Path(args.out).write_text(raw, encoding="utf-8")
            print(json.dumps({"ok": True, "written": str(args.out), "count": delta["count"]}, ensure_ascii=False, indent=2))
        else:
            print(raw)
        return 0
    if action == "apply":
        bundle = json.loads(Path(args.file).read_text(encoding="utf-8"))
        res = apply_hlc_oplog_delta(bundle, peer_id=args.peer, device_id=args.device)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1
    if action == "compact":
        res = compact_hlc_oplog(keep_tombstone_days=args.keep_days, device_id=args.device)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1
    return 1


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="kas sync", description="Đồng bộ 2 chiều PC ↔ Android LAN & Local ↔ Đám mây (KAS v3.0+ HLC/CRDT).")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status", help="Xem trạng thái thiết bị đồng bộ, tệp ghim và xung đột")

    p_pin = sub.add_parser("pin", help="Ghim hoặc bỏ ghim tệp/thư mục ngoại tuyến")
    p_pin.add_argument("path", help="Đường dẫn tương đối trong kho")
    p_pin.add_argument("--unpin", action="store_true", help="Bỏ ghim")
    p_pin.add_argument("--peer", default="default", help="Mã peer đồng bộ")

    p_lan = sub.add_parser("lan", help="Đồng bộ 2 chiều PC ↔ Android qua Wi-Fi LAN")
    p_lan.add_argument("url", help="URL máy chủ KAS ngang hàng (vd: http://192.168.1.10:8765)")
    p_lan.add_argument("--token", default="", help="Mã xác thực thiết bị LAN (`X-KAS-LAN-Token`)")
    p_lan.add_argument("--pinned-only", action="store_true", help="Chỉ tải tệp đã ghim ngoại tuyến")
    p_lan.add_argument("--thuc-thi", action="store_true", help="Thực thi đồng bộ (mặc định dry-run)")

    p_conf = sub.add_parser("conflicts", help="Liệt kê các xung đột đang mở")
    p_conf.add_argument("--all", action="store_true", help="Hiển thị cả xung đột đã xử lý")

    p_res = sub.add_parser("resolve", help="Giải quyết 1 xung đột đồng bộ")
    p_res.add_argument("conflict_id", help="Mã xung đột (`conf-...`)")
    p_res.add_argument("--strategy", choices=["keep_local", "keep_remote", "keep_both"], required=True)

    p_op = sub.add_parser("oplog", help="Quản trị nhật ký thao tác HLC/CRDT Schema v9 (status/export/apply/compact)")
    op_sub = p_op.add_subparsers(dest="oplog_cmd", required=True)
    p_op_st = op_sub.add_parser("status", help="Xem đồng hồ HLC, tổng số op, bia mộ và mốc peer")
    p_op_st.add_argument("--peer", default="", help="Lọc theo mã peer")
    p_op_st.add_argument("--device", default="kas-local", help="Mã thiết bị cục bộ")
    p_op_ex = op_sub.add_parser("export", help="Xuất delta thao tác HLC/CRDT mới hơn mốc peer")
    p_op_ex.add_argument("--peer", default="", help="Mã peer nhận delta")
    p_op_ex.add_argument("--device", default="kas-local", help="Mã thiết bị cục bộ")
    p_op_ex.add_argument("--limit", type=int, default=5000, help="Giới hạn số thao tác tối đa")
    p_op_ex.add_argument("--out", default="", help="Ghi gói JSON ra tệp (mặc định in stdout)")
    p_op_ap = op_sub.add_parser("apply", help="Áp dụng gói delta JSON từ thiết bị ngang hàng (hội tụ SEC)")
    p_op_ap.add_argument("file", help="Đường dẫn tệp gói delta JSON")
    p_op_ap.add_argument("--peer", default="", help="Mã peer nguồn để cập nhật watermark")
    p_op_ap.add_argument("--device", default="kas-local", help="Mã thiết bị cục bộ")
    p_op_cp = op_sub.add_parser("compact", help="Nén các bản ghi LWW cũ đã bị ghi đè trong sync_oplog")
    p_op_cp.add_argument("--keep-days", type=int, default=90, help="Số ngày giữ lại bia mộ (mặc định 90)")
    p_op_cp.add_argument("--device", default="kas-local", help="Mã thiết bị cục bộ")

    args = ap.parse_args(argv)
    if args.cmd == "status":
        print(json.dumps(sync_overview(), ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "pin":
        with SyncStore() as store:
            res = store.set_offline_pin(args.path, pinned=not args.unpin, peer_id=args.peer)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "lan":
        res = run_lan_delta_sync(args.url, lan_token=args.token, execute=args.thuc_thi, pinned_only=args.pinned_only)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1
    if args.cmd == "conflicts":
        with SyncStore() as store:
            conflicts_list = store.list_conflicts(status="all" if args.all else "open")
        print(json.dumps(conflicts_list, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "resolve":
        res = resolve_conflict(args.conflict_id, args.strategy)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1
    if args.cmd == "oplog":
        return _run_oplog_cli(args)
    return 0
