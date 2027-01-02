"""SQLite snapshot/restore, integrity check, and Undo action revert helpers for `store.sqlite_core` (L2)."""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import os
import secrets
import shutil
import sqlite3
from pathlib import Path
from typing import Any, Dict

from karius_academic_system.core.utils import now_stamp, now_utc_iso


def _parse_action_extra(act: Dict[str, Any]) -> Dict[str, Any]:
    raw_extra = act.get("extra")
    if isinstance(raw_extra, dict):
        return raw_extra
    return dict(json.loads(str(act.get("extra_json") or "{}")))


def _revert_move_action(drive: Any, act: Dict[str, Any], iid: str) -> bool:
    drive.move(iid, act["old_parent_id"])
    if act["old_name"] and act["new_name"] and act["old_name"] != act["new_name"]:
        post_move_id = iid
        if iid.startswith("loc:") and str(act["old_parent_id"]).startswith("loc:"):
            rel_p = str(act["old_parent_id"])[4:].strip("/")
            post_move_id = f"loc:{rel_p}/{act['new_name']}" if rel_p and rel_p != "." else f"loc:{act['new_name']}"
        drive.rename(post_move_id, act["old_name"])
    return True


def _revert_file_edit_action(drive: Any, act: Dict[str, Any], iid: str) -> bool:
    extra = _parse_action_extra(act)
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


def _revert_file_create_action(drive: Any, act: Dict[str, Any], iid: str) -> bool:
    extra = _parse_action_extra(act)
    local_dest = str(extra.get("local_path") or "").strip()
    if local_dest:
        dest_p = Path(local_dest)
        if dest_p.exists():
            qdir = dest_p.parent / ".kas_quarantine"
            qdir.mkdir(parents=True, exist_ok=True)
            os.replace(dest_p, qdir / f"undo_{now_stamp()}_{dest_p.name}")
    elif iid and hasattr(drive, "trash"):
        drive.trash(iid)
    return True


def revert_single_undo_action(drive: Any, act: Dict[str, Any], iid: str) -> bool:
    """Revert a single recorded UndoAction against `drive` or local filesystem."""
    op = act["op"]
    if op in {"rename", "catalog_rename"} and act["old_name"]:
        drive.rename(iid, act["old_name"])
        return True
    if op in {"move", "catalog_prune", "quarantine_move", "archive_legacy_module"} and act["old_parent_id"]:
        return _revert_move_action(drive, act, iid)
    if op == "file_edit":
        return _revert_file_edit_action(drive, act, iid)
    if op == "file_create":
        return _revert_file_create_action(drive, act, iid)
    return False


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
        try:
            os.replace(tmp_restore, target)
        except PermissionError:
            _sqlite_backup_file(tmp_restore, target)
            _verify_sqlite_integrity(target)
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


__all__ = [
    "_atomic_write_json",
    "_backup_existing_target",
    "_resolve_expected_sha256",
    "_sha256_file",
    "_sqlite_backup_file",
    "_verify_sqlite_integrity",
    "restore_database",
    "revert_single_undo_action",
    "snapshot_database",
]
