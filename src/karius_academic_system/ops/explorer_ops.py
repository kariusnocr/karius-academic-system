"""Thao tác tệp an toàn trong kho (O(1) SQLite Delta + Undo Journal & Pure-SQL Faceted Search) — KAS."""

from __future__ import annotations

import datetime as _dt
import shutil
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union

from karius_academic_system import core as sc
from karius_academic_system.core.context import VaultContext
from karius_academic_system.core.file_types import guess_mime_type
from karius_academic_system.core.local_fs import make_local_id
from karius_academic_system.core.models import UndoAction
from karius_academic_system.ops.explorer import _is_active_local_vault, classify_item, normalize_rel_path

_FORBIDDEN_NAME_CHARS = set('<>:"/\\|?*\x00')
_LEGACY_CAT_EXTS: Dict[str, List[str]] = {
    "pdf": [".pdf"],
    "office": [".docx", ".xlsx", ".pptx", ".doc", ".xls", ".ppt", ".odt", ".ods", ".odp"],
    "text": [".txt", ".md", ".markdown", ".csv", ".tsv", ".log", ".rst", ".rtf", ".org"],
}


def _effective_ctx(ctx: Optional[VaultContext] = None) -> VaultContext:
    return ctx if ctx is not None else VaultContext.active()


def _validate_entry_name(name: str) -> str:
    clean = sc.nfc(str(name or "")).strip()
    if not clean or clean in {".", ".."}:
        raise ValueError("Tên tệp/thư mục không được để trống hoặc là `.` / `..`.")
    if any(ch in _FORBIDDEN_NAME_CHARS for ch in clean):
        raise ValueError(f"Tên chứa ký tự không hợp lệ: `{clean}`")
    return clean


def _resolve_local_target(root: Path, rel_path: str, root_name: str = "") -> Path:
    norm = normalize_rel_path(rel_path, root_name=root_name)
    target = (root / norm).resolve() if norm else root.resolve()
    root_res = root.resolve()
    if target != root_res and root_res not in target.parents:
        raise ValueError(f"Truy cập ngoài phạm vi kho bị chặn: `{rel_path}`")
    return target


def _unique_dest_path(dest_dir: Path, name: str) -> Path:
    cand = dest_dir / name
    if not cand.exists():
        return cand
    for i in range(1, 500):
        alt = dest_dir / f"{cand.stem}_copy{i}{cand.suffix}"
        if not alt.exists():
            return alt
    raise FileExistsError(f"Đích đã tồn tại: {cand}")


def _rel_from_root(root: Path, path: Path) -> str:
    rel = path.resolve().relative_to(root.resolve()).as_posix()
    return "" if rel == "." else rel


def _mtime_iso(path: Path) -> str:
    try:
        ts = path.stat().st_mtime
        return _dt.datetime.fromtimestamp(ts, tz=_dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    except OSError:
        return sc.now_utc_iso()


def _db_root_name(db: sc.StorageDB, fallback: str) -> str:
    row = db._conn.execute("SELECT path FROM folders WHERE depth = 0 LIMIT 1").fetchone()
    return str(row["path"]) if row and row["path"] else (fallback or sc.ROOT_NAME or "vault")


def _local_item_dict(root: Path, target: Path) -> Dict[str, Any]:
    is_dir = target.is_dir()
    rec: Dict[str, Any] = {
        "id": make_local_id(root, target),
        "name": sc.nfc(target.name),
        "mimeType": sc.FOLDER_MIME if is_dir else guess_mime_type(target.name),
        "modifiedTime": _mtime_iso(target),
    }
    if not is_dir:
        try:
            rec["size"] = int(target.stat().st_size)
        except OSError:
            rec["size"] = 0
    return rec


def _delta_upsert_path(db: sc.StorageDB, root: Path, target: Path, db_root: str) -> None:
    """O(1) incremental SQLite upsert for a single created/modified file or moved/copied subtree."""
    if not target.exists():
        return
    parent_rel = _rel_from_root(root, target.parent)
    parent_path = f"{db_root}/{parent_rel}" if parent_rel else db_root
    db.upsert_item_delta(_local_item_dict(root, target), parent_path)
    if target.is_dir():
        for child in sorted(target.rglob("*")):
            try:
                child_rel_parent = _rel_from_root(root, child.parent)
                c_parent = f"{db_root}/{child_rel_parent}" if child_rel_parent else db_root
                db.upsert_item_delta(_local_item_dict(root, child), c_parent)
            except (OSError, ValueError):
                continue


def _apply_local_delta(
    eff_ctx: VaultContext,
    root: Path,
    *,
    upserts: Sequence[Path] = (),
    deletes: Sequence[str] = (),
) -> None:
    """Apply O(1) incremental SQLite deltas without ever wiping or re-crawling the vault."""
    try:
        with eff_ctx.ensure_db() as db:
            db_root = _db_root_name(db, eff_ctx.name or root.name)
            for item_id in deletes:
                if item_id:
                    db.delete_item_delta(item_id)
            for path in upserts:
                _delta_upsert_path(db, root, path, db_root)
    except Exception:
        pass


def _record_undo(kind: str, actions: Sequence[UndoAction], description: str, ctx: VaultContext) -> str:
    if not actions:
        return ""
    with ctx.ensure_db() as db:
        return db.record_undo_batch(kind, actions, description=description)


def create_folder(parent_rel_path: str, name: str, *, ctx: Optional[VaultContext] = None) -> Dict[str, Any]:
    """Tạo thư mục mới trong kho hiện tại, cập nhật O(1) SQLite delta và ghi Undo Journal."""
    clean_name = _validate_entry_name(name)
    eff_ctx = _effective_ctx(ctx)
    is_local, root = _is_active_local_vault(ctx=eff_ctx if ctx is not None else None)
    if is_local and root is not None:
        parent_dir = _resolve_local_target(root, parent_rel_path, root_name=eff_ctx.name)
        if not parent_dir.is_dir():
            return {"ok": False, "error": f"Thư mục cha không tồn tại: `{parent_rel_path}`"}
        target = parent_dir / clean_name
        if target.exists():
            return {"ok": False, "error": f"Thư mục hoặc tệp đã tồn tại: `{clean_name}`"}
        target.mkdir(parents=False, exist_ok=False)
        rel, tid, pid = _rel_from_root(root, target), make_local_id(root, target), make_local_id(root, parent_dir)
        batch_id = _record_undo(
            "explorer_mkdir",
            [UndoAction(op="mkdir", item_id=tid, new_name=clean_name, new_parent_id=pid, path=rel)],
            f"Tạo thư mục `{rel}`",
            eff_ctx,
        )
        _apply_local_delta(eff_ctx, root, upserts=[target])
        return {"ok": True, "id": tid, "path": rel, "name": clean_name, "undo_batch_id": batch_id}

    drv = sc.create_backend()
    with eff_ctx.ensure_db() as db:
        db_root = _db_root_name(db, eff_ctx.name)
        norm = normalize_rel_path(parent_rel_path, root_name=db_root)
        full_p = f"{db_root}/{norm}" if norm else db_root
        row = db._conn.execute("SELECT id FROM folders WHERE path = ?", (full_p,)).fetchone()
        parent_id = row["id"] if row else (eff_ctx.root if ctx is not None else sc.ROOT_ID)
    new_id = drv.mkdir(clean_name, parent_id)
    with eff_ctx.ensure_db() as db:
        db.upsert_item_delta({"id": new_id, "name": clean_name, "mimeType": sc.FOLDER_MIME, "modifiedTime": sc.now_utc_iso()}, full_p)
    batch_id = _record_undo(
        "explorer_mkdir",
        [UndoAction(op="mkdir", item_id=new_id, new_name=clean_name, new_parent_id=parent_id, path=f"{parent_rel_path}/{clean_name}".strip("/"))],
        f"Tạo thư mục Drive `{clean_name}`",
        eff_ctx,
    )
    return {"ok": True, "id": new_id, "name": clean_name, "parent_id": parent_id, "undo_batch_id": batch_id}


def create_file(
    parent_rel_path: str, name: str, content: Union[str, bytes] = "", *, ctx: Optional[VaultContext] = None
) -> Dict[str, Any]:
    """Tạo tệp mới trong kho cục bộ kèm O(1) SQLite delta và Undo Journal."""
    clean_name = _validate_entry_name(name)
    eff_ctx = _effective_ctx(ctx)
    is_local, root = _is_active_local_vault(ctx=eff_ctx if ctx is not None else None)
    if not (is_local and root is not None):
        return {"ok": False, "error": "Tạo tệp trực tiếp hiện hỗ trợ cho kho cục bộ."}
    parent_dir = _resolve_local_target(root, parent_rel_path, root_name=eff_ctx.name)
    if not parent_dir.is_dir():
        return {"ok": False, "error": f"Thư mục cha không tồn tại: `{parent_rel_path}`"}
    target = parent_dir / clean_name
    if target.exists():
        return {"ok": False, "error": f"Tệp hoặc thư mục đã tồn tại: `{clean_name}`"}
    if isinstance(content, bytes):
        target.write_bytes(content)
    else:
        target.write_text(str(content), encoding="utf-8")
    rel, tid, pid = _rel_from_root(root, target), make_local_id(root, target), make_local_id(root, parent_dir)
    batch_id = _record_undo(
        "explorer_create",
        [UndoAction(op="create", item_id=tid, new_name=clean_name, new_parent_id=pid, path=rel)],
        f"Tạo tệp `{rel}`",
        eff_ctx,
    )
    _apply_local_delta(eff_ctx, root, upserts=[target])
    return {"ok": True, "id": tid, "path": rel, "name": clean_name, "undo_batch_id": batch_id}


def rename_entry(item_id_or_path: str, new_name: str, *, ctx: Optional[VaultContext] = None) -> Dict[str, Any]:
    """Đổi tên một tệp/thư mục an toàn, cập nhật O(1) SQLite delta và ghi Undo Journal."""
    clean_new = _validate_entry_name(new_name)
    eff_ctx = _effective_ctx(ctx)
    is_local, root = _is_active_local_vault(ctx=eff_ctx if ctx is not None else None)
    if is_local and root is not None:
        raw_rel = item_id_or_path[4:] if item_id_or_path.startswith("loc:") else item_id_or_path
        src = _resolve_local_target(root, raw_rel, root_name=eff_ctx.name)
        if not src.exists() or src == root.resolve():
            return {"ok": False, "error": f"Không tìm thấy mục cần đổi tên: `{item_id_or_path}`"}
        dst = src.parent / clean_new
        if dst.exists() and dst != src:
            return {"ok": False, "error": f"Tên đích đã tồn tại: `{clean_new}`"}
        old_id, old_name, pid = make_local_id(root, src), src.name, make_local_id(root, src.parent)
        src.rename(dst)
        new_rel, new_id = _rel_from_root(root, dst), make_local_id(root, dst)
        batch_id = _record_undo(
            "explorer_rename",
            [UndoAction(op="rename", item_id=old_id, old_name=old_name, new_name=clean_new, old_parent_id=pid, path=new_rel)],
            f"Đổi tên `{old_name}` → `{clean_new}`",
            eff_ctx,
        )
        _apply_local_delta(eff_ctx, root, deletes=[old_id], upserts=[dst])
        return {"ok": True, "old_name": old_name, "new_name": clean_new, "id": new_id, "path": new_rel, "undo_batch_id": batch_id}

    drv = sc.create_backend()
    with eff_ctx.ensure_db() as db:
        row = db._conn.execute("SELECT id, name, parent_path, mime_type, size FROM items WHERE id = ?", (item_id_or_path,)).fetchone()
    old_name = row["name"] if row else ""
    drv.rename(item_id_or_path, clean_new)
    if row:
        with eff_ctx.ensure_db() as db:
            db.upsert_item_delta(
                {"id": item_id_or_path, "name": clean_new, "mimeType": row["mime_type"], "size": row["size"], "modifiedTime": sc.now_utc_iso()},
                row["parent_path"],
            )
    batch_id = _record_undo(
        "explorer_rename",
        [UndoAction(op="rename", item_id=item_id_or_path, old_name=old_name, new_name=clean_new, path=row["parent_path"] if row else "")],
        f"Đổi tên `{old_name}` → `{clean_new}`",
        eff_ctx,
    )
    return {"ok": True, "id": item_id_or_path, "old_name": old_name, "new_name": clean_new, "undo_batch_id": batch_id}


def _run_local_batch(
    items: Sequence[str],
    dest_dir: Optional[Path],
    root: Path,
    eff_ctx: VaultContext,
    *,
    undo_kind: str,
    desc_prefix: str,
    result_key: str,
    allow_root_src: bool,
    worker: Callable[[Path, Optional[Path], str], Tuple[Dict[str, str], UndoAction, List[str], List[Path]]],
) -> Dict[str, Any]:
    dest_rel = _rel_from_root(root, dest_dir) if dest_dir is not None else ""
    dest_id = make_local_id(root, dest_dir) if dest_dir is not None else ""
    done: List[Dict[str, str]] = []
    actions: List[UndoAction] = []
    errors: List[str] = []
    delta_deletes: List[str] = []
    delta_upserts: List[Path] = []

    for item in items:
        try:
            raw_rel = item[4:] if item.startswith("loc:") else item
            src = _resolve_local_target(root, raw_rel, root_name=eff_ctx.name)
            if not src.exists() or (not allow_root_src and src == root.resolve()):
                errors.append(f"Không thấy `{item}`")
                continue
            rec, act, dels, ups = worker(src, dest_dir, dest_id)
            done.append(rec)
            actions.append(act)
            delta_deletes.extend(dels)
            delta_upserts.extend(ups)
        except Exception as exc:
            errors.append(f"{item}: {exc}")

    batch_id = _record_undo(undo_kind, actions, f"{desc_prefix} {len(done)} mục → `{dest_rel or '/'}`", eff_ctx)
    if done:
        _apply_local_delta(eff_ctx, root, deletes=delta_deletes, upserts=delta_upserts)
    return {"ok": bool(done) and not errors, result_key: done, "errors": errors, "undo_batch_id": batch_id}


def _require_local_dest(
    items: Sequence[str], dest_rel_path: str, label: str, eff_ctx: VaultContext, explicit_ctx: bool
) -> Tuple[Optional[Path], Optional[Path], Optional[Dict[str, Any]]]:
    is_local, root = _is_active_local_vault(ctx=eff_ctx if explicit_ctx else None)
    if not items:
        return None, None, {"ok": False, "error": f"Chưa chọn mục nào để {label}."}
    if not (is_local and root is not None):
        return None, None, {"ok": False, "error": f"Thao tác {label} trực tiếp hiện hỗ trợ cho kho cục bộ."}
    dest_dir = _resolve_local_target(root, dest_rel_path, root_name=eff_ctx.name)
    if not dest_dir.is_dir():
        return None, None, {"ok": False, "error": f"Thư mục đích không tồn tại: `{dest_rel_path}`"}
    return root, dest_dir, None


def move_entries(items: Sequence[str], dest_rel_path: str, *, ctx: Optional[VaultContext] = None) -> Dict[str, Any]:
    """Di chuyển hàng loạt tệp/thư mục sang thư mục đích kèm O(1) SQLite delta và Undo Journal."""
    eff_ctx = _effective_ctx(ctx)
    root, dest_dir, err = _require_local_dest(items, dest_rel_path, "di chuyển", eff_ctx, ctx is not None)
    if err or root is None or dest_dir is None:
        return err or {"ok": False, "error": "Lỗi nội bộ"}

    def _work(src: Path, dst_dir: Optional[Path], dst_id: str) -> Tuple[Dict[str, str], UndoAction, List[str], List[Path]]:
        assert dst_dir is not None
        if src.is_dir() and (dst_dir == src or src in dst_dir.parents):
            raise ValueError(f"Không thể di chuyển `{src.name}` vào chính nó")
        old_rel, old_id, old_pid = _rel_from_root(root, src), make_local_id(root, src), make_local_id(root, src.parent)
        dst = _unique_dest_path(dst_dir, src.name)
        shutil.move(str(src), str(dst))
        new_rel, new_id = _rel_from_root(root, dst), make_local_id(root, dst)
        act = UndoAction(op="move", item_id=old_id, old_name=src.name, new_name=dst.name, old_parent_id=old_pid, new_parent_id=dst_id, path=new_rel)
        return {"from": old_rel, "to": new_rel, "id": new_id}, act, [old_id], [dst]

    return _run_local_batch(items, dest_dir, root, eff_ctx, undo_kind="explorer_move", desc_prefix="Di chuyển", result_key="moved", allow_root_src=False, worker=_work)


def copy_entries(items: Sequence[str], dest_rel_path: str, *, ctx: Optional[VaultContext] = None) -> Dict[str, Any]:
    """Sao chép hàng loạt tệp/thư mục sang thư mục đích kèm O(1) SQLite delta."""
    eff_ctx = _effective_ctx(ctx)
    root, dest_dir, err = _require_local_dest(items, dest_rel_path, "sao chép", eff_ctx, ctx is not None)
    if err or root is None or dest_dir is None:
        return err or {"ok": False, "error": "Lỗi nội bộ"}

    def _work(src: Path, dst_dir: Optional[Path], dst_id: str) -> Tuple[Dict[str, str], UndoAction, List[str], List[Path]]:
        assert dst_dir is not None
        dst = _unique_dest_path(dst_dir, src.name)
        if src.is_dir():
            if dst == src or src in dst.parents:
                raise ValueError(f"Không thể sao chép thư mục `{src.name}` vào bên trong chính nó")
            shutil.copytree(src, dst)
        else:
            shutil.copy2(src, dst)
        new_rel, new_id = _rel_from_root(root, dst), make_local_id(root, dst)
        act = UndoAction(op="copy", item_id=new_id, old_name=src.name, new_name=dst.name, new_parent_id=dst_id, path=new_rel)
        return {"from": _rel_from_root(root, src), "to": new_rel, "id": new_id}, act, [], [dst]

    return _run_local_batch(items, dest_dir, root, eff_ctx, undo_kind="explorer_copy", desc_prefix="Sao chép", result_key="copied", allow_root_src=True, worker=_work)


def quarantine_entries(items: Sequence[str], *, ctx: Optional[VaultContext] = None) -> Dict[str, Any]:
    """Cách ly an toàn vào `.kas_quarantine/<timestamp>/` kèm O(1) SQLite delta & Undo Journal."""
    eff_ctx = _effective_ctx(ctx)
    is_local, root = _is_active_local_vault(ctx=eff_ctx if ctx is not None else None)
    if not items:
        return {"ok": False, "error": "Chưa chọn mục nào để cách ly."}
    if not (is_local and root is not None):
        return {"ok": False, "error": "Cách ly trực tiếp hiện hỗ trợ cho kho cục bộ."}
    q_dir = root.resolve() / ".kas_quarantine" / sc.now_stamp()
    q_dir.mkdir(parents=True, exist_ok=True)

    def _work(src: Path, dst_dir: Optional[Path], dst_id: str) -> Tuple[Dict[str, str], UndoAction, List[str], List[Path]]:
        assert dst_dir is not None
        old_rel, old_id, old_pid = _rel_from_root(root, src), make_local_id(root, src), make_local_id(root, src.parent)
        dst = _unique_dest_path(dst_dir, src.name)
        shutil.move(str(src), str(dst))
        new_rel = _rel_from_root(root, dst)
        act = UndoAction(op="quarantine_move", item_id=old_id, old_name=src.name, new_name=dst.name, old_parent_id=old_pid, new_parent_id=dst_id, path=new_rel)
        return {"from": old_rel, "to": new_rel}, act, [old_id], []

    res = _run_local_batch(items, q_dir, root, eff_ctx, undo_kind="explorer_quarantine", desc_prefix="Cách ly an toàn", result_key="quarantined", allow_root_src=False, worker=_work)
    res["quarantine_dir"] = _rel_from_root(root, q_dir)
    return res


def delete_entries(items: Sequence[str], *, ctx: Optional[VaultContext] = None) -> Dict[str, Any]:
    """Xóa tệp/thư mục trong kho cục bộ và gỡ bỏ O(1) delta khỏi SQLite."""
    eff_ctx = _effective_ctx(ctx)
    is_local, root = _is_active_local_vault(ctx=eff_ctx if ctx is not None else None)
    if not items:
        return {"ok": False, "error": "Chưa chọn mục nào để xóa."}
    if not (is_local and root is not None):
        return {"ok": False, "error": "Xóa trực tiếp hiện hỗ trợ cho kho cục bộ."}

    def _work(src: Path, _dst_dir: Optional[Path], _dst_id: str) -> Tuple[Dict[str, str], UndoAction, List[str], List[Path]]:
        old_rel, old_id, old_pid = _rel_from_root(root, src), make_local_id(root, src), make_local_id(root, src.parent)
        if src.is_dir():
            shutil.rmtree(src)
        else:
            src.unlink()
        act = UndoAction(op="delete", item_id=old_id, old_name=src.name, old_parent_id=old_pid, path=old_rel)
        return {"deleted": old_rel, "id": old_id}, act, [old_id], []

    return _run_local_batch(items, None, root, eff_ctx, undo_kind="explorer_delete", desc_prefix="Xóa", result_key="deleted", allow_root_src=False, worker=_work)


def _merge_tag_args(tag: str, tags: Optional[Union[str, Sequence[str]]]) -> Optional[List[str]]:
    out: List[str] = []
    if tag.strip():
        out.append(tag.strip())
    if isinstance(tags, str):
        out.extend(v.strip() for v in tags.split(",") if v.strip())
    elif tags:
        out.extend(str(v).strip() for v in tags if str(v).strip())
    return list(dict.fromkeys(out)) or None


def _resolve_category_filters(
    category: str, ext: Optional[Union[str, Sequence[str]]], ext_category: str, mime_type: str
) -> Tuple[Optional[Union[str, Sequence[str]]], str, str]:
    eff_ext, eff_cat, eff_mime = ext, ext_category.strip().lower(), mime_type.strip()
    cat_f = category.strip().lower()
    if cat_f and not eff_cat:
        if cat_f in _LEGACY_CAT_EXTS and eff_ext is None:
            eff_ext = _LEGACY_CAT_EXTS[cat_f]
        elif cat_f == "gdoc" and not eff_mime:
            eff_mime = "application/vnd.google-apps."
        else:
            eff_cat = cat_f
    return eff_ext, eff_cat, eff_mime


def faceted_search(
    *,
    q: str = "",
    query: str = "",
    category: str = "",
    branch: str = "",
    folder_prefix: str = "",
    tag: str = "",
    tags: Optional[Union[str, Sequence[str]]] = None,
    exclude_tags: Optional[Union[str, Sequence[str]]] = None,
    ext: Optional[Union[str, Sequence[str]]] = None,
    ext_category: str = "",
    mime_type: str = "",
    lang: str = "",
    collection_id: str = "",
    author: str = "",
    year: Optional[int] = None,
    starred: Optional[bool] = None,
    is_starred: Optional[bool] = None,
    reading_status: str = "",
    has_ocr: Optional[bool] = None,
    has_citation: Optional[bool] = None,
    has_notes: Optional[bool] = None,
    has_formulas: Optional[bool] = None,
    indexed_status: str = "",
    min_size: Optional[int] = None,
    max_size: Optional[int] = None,
    modified_after: str = "",
    modified_before: str = "",
    sort_by: str = "modified",
    sort_dir: str = "desc",
    limit: int = 100,
    offset: int = 0,
    ctx: Optional[VaultContext] = None,
) -> Dict[str, Any]:
    """Tìm kiếm & lọc đa chiều thuần SQL (không còn giới hạn 1.000 dòng)."""
    eff_ctx = _effective_ctx(ctx)
    eff_query = (query or q).strip()
    eff_prefix = folder_prefix.strip() or (sc.normalize_branch(branch) or branch if branch.strip() else "")
    eff_tags = _merge_tag_args(tag, tags)
    eff_starred = is_starred if is_starred is not None else starred
    eff_indexed = indexed_status.strip() or (("indexed" if has_ocr else "unindexed") if has_ocr is not None else "")
    eff_ext, eff_ext_cat, eff_mime = _resolve_category_filters(category, ext, ext_category, mime_type)
    eff_sort_dir = sort_dir if sort_dir else ("asc" if sort_by == "name" else "desc")
    needs_post = (has_citation is not None) or bool(modified_after.strip()) or bool(modified_before.strip())
    lim = max(1, int(limit or 100))
    off = max(0, int(offset or 0))

    with eff_ctx.open_db() as db:
        raw = db.faceted_search(
            query=eff_query,
            folder_prefix=eff_prefix,
            ext=eff_ext,
            ext_category=eff_ext_cat,
            mime_type=eff_mime,
            tags=eff_tags,
            exclude_tags=exclude_tags,
            lang=lang,
            collection_id=collection_id,
            author=author,
            year=year,
            reading_status=reading_status,
            is_starred=eff_starred,
            has_notes=has_notes,
            has_formulas=has_formulas,
            indexed_status=eff_indexed,
            min_size=min_size,
            max_size=max_size,
            sort_by=sort_by,
            sort_dir=eff_sort_dir,
            limit=max(lim, 100_000) if needs_post else lim,
            offset=0 if needs_post else off,
        )

    items: List[Dict[str, Any]] = []
    for it in raw["items"]:
        cat, file_ext = classify_item(it["name"], it.get("mime_type", ""))
        sz = int(it.get("size") or 0)
        mt = str(it.get("modified_time") or "")
        it["category"] = cat
        it["ext"] = file_ext
        it["size_human"] = sc.human_size(sz)
        it["has_ocr"] = int(it.get("chunk_count") or 0) > 0
        it["has_citation"] = bool(it.get("cite_key") or it.get("doi"))
        if has_citation is not None and bool(it["has_citation"]) != has_citation:
            continue
        if modified_after and mt < modified_after:
            continue
        if modified_before and mt > modified_before:
            continue
        items.append(it)

    if needs_post:
        total = len(items)
        page_items = items[off : off + lim]
    else:
        total = int(raw["total"])
        page_items = items

    facets = dict(raw.get("facets") or {})
    facets.setdefault("category", dict(Counter(it["category"] for it in page_items).most_common()))
    facets.setdefault("tags", dict(Counter(t for it in page_items for t in it.get("tags") or []).most_common(30)))
    return {
        "ok": True,
        "total": total,
        "limit": lim,
        "offset": off,
        "shown": len(page_items),
        "items": page_items,
        "facets": facets,
    }
