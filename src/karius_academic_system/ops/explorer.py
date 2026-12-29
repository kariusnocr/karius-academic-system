"""Bộ trợ giúp đường dẫn, phân loại tệp và duyệt thư mục SQLite-enriched cho Kho KAS (Explorer v2)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from karius_academic_system import core as sc
from karius_academic_system.core.context import VaultContext
from karius_academic_system.core.file_types import classify_extension
from karius_academic_system.core.local_fs import LOCAL_ID_PREFIX, LocalFSBackend, local_path_from_id

_OFFICE_DOC_EXTS = frozenset({"docx", "doc", "odt"})
_TEXT_EXTRA_EXTS = frozenset({"csv", "tsv", "rst", "rtf", "org"})
_CODE_EXTRA_EXTS = frozenset({"tex", "bib"})


def classify_item(name: str, mime_type: str = "", is_folder: bool = False) -> Tuple[str, str]:
    """Phân loại mục thành `(category, ext)` dựa trên `core.file_types.classify_extension`."""
    if is_folder or mime_type == sc.FOLDER_MIME:
        return "folder", ""
    _, ext = sc.split_ext(name, mime_type)
    ext = ext.lower()
    if mime_type in sc.GOOGLE_NATIVE_MIMES:
        return "gdoc", ext
    if ext == "pdf" or mime_type == "application/pdf":
        return "pdf", "pdf"
    cat = classify_extension(name)
    if cat in {"image", "audio", "video", "ebook", "archive", "code"}:
        return cat, ext
    if cat in {"markdown", "text", "subtitle"} or ext in _TEXT_EXTRA_EXTS:
        return "text", ext
    if cat in {"spreadsheet", "presentation"} or (cat == "document" and ext in _OFFICE_DOC_EXTS):
        return "office", ext
    if cat in {"data", "web"} or ext in _CODE_EXTRA_EXTS:
        return "code", ext
    for prefix in ("image", "audio", "video", "text"):
        if mime_type.startswith(f"{prefix}/"):
            return prefix, ext
    return "other", ext


def normalize_rel_path(raw_path: str, root_name: str = "") -> str:
    """Chuẩn hóa đường dẫn tương đối bên trong kho (chặn tuyệt đối `..` và bỏ tiền tố `root_name`)."""
    txt = sc.nfc(str(raw_path or "")).replace("\\", "/").strip("/")
    if not txt or txt == ".":
        return ""
    rname = sc.nfc(root_name or sc.ROOT_NAME or "").strip("/")
    if rname:
        if txt == rname:
            return ""
        if txt.startswith(rname + "/"):
            txt = txt[len(rname) + 1 :]
    parts = [p for p in txt.split("/") if p and p != "."]
    if any(p == ".." for p in parts):
        raise ValueError(f"Đường dẫn không hợp lệ (chứa `..`): `{raw_path}`")
    return "/".join(parts)


def build_breadcrumbs(rel_path: str, root_name: str) -> List[Dict[str, str]]:
    crumbs = [{"name": root_name or "Kho gốc", "path": ""}]
    acc: List[str] = []
    for part in (rel_path.split("/") if rel_path else []):
        acc.append(part)
        crumbs.append({"name": part, "path": "/".join(acc)})
    return crumbs


def _resolve_context(ctx: Optional[VaultContext] = None) -> Optional[VaultContext]:
    if ctx is not None:
        return ctx
    if not sc.has_configured_vault():
        return None
    return VaultContext.active()


def _is_active_local_vault(ctx: Optional[VaultContext] = None) -> Tuple[bool, Optional[Path]]:
    if ctx is not None:
        if ctx.source_kind == "local" and ctx.root:
            p = Path(ctx.root).expanduser()
            if p.is_dir():
                return True, p.resolve()
        return False, None
    vc = sc.active_vault()
    raw = vc.root if (vc is not None and vc.source_kind == "local") else (sc.VAULT_ROOT if sc.VAULT_SOURCE_KIND == "local" else "")
    if raw:
        p = Path(raw).expanduser()
        if p.is_dir():
            return True, p.resolve()
    return False, None


def _ensure_db_populated(db: sc.StorageDB) -> bool:
    if db.has_index():
        return True
    try:
        idx = sc.load_index(required=False)
        if idx:
            db.import_index_dict(idx)
            return True
    except Exception:
        pass
    return False


def _child_counts(db: Any, paths: List[str]) -> Dict[str, Tuple[int, int]]:
    """Đếm (thư mục con, tệp con) của nhiều thư mục bằng truy vấn `GROUP BY` theo lô."""
    out: Dict[str, Tuple[int, int]] = {p: (0, 0) for p in paths}
    for start in range(0, len(paths), 500):
        chunk = paths[start : start + 500]
        marks = ",".join("?" for _ in chunk)
        folders = {
            r["parent_path"]: int(r["c"])
            for r in db._conn.execute(
                f"SELECT parent_path, COUNT(*) AS c FROM folders WHERE parent_path IN ({marks}) GROUP BY parent_path",
                chunk,
            )
        }
        files = {
            r["parent_path"]: int(r["c"])
            for r in db._conn.execute(
                f"SELECT parent_path, COUNT(*) AS c FROM items WHERE parent_path IN ({marks}) AND mime_type != ? GROUP BY parent_path",
                [*chunk, sc.FOLDER_MIME],
            )
        }
        for p in chunk:
            out[p] = (folders.get(p, 0), files.get(p, 0))
    return out


def _local_dir_child_counts(target_dir: Path) -> Tuple[int, int]:
    """Đếm nhanh số thư mục con và tệp con trực tiếp trên ổ đĩa cục bộ."""
    folders = files = 0
    try:
        with os.scandir(target_dir) as it:
            for entry in it:
                try:
                    if entry.is_dir(follow_symlinks=False):
                        folders += 1
                    else:
                        files += 1
                except OSError:
                    continue
    except OSError:
        return 0, 0
    return folders, files


def _enrich_entries_with_sqlite(
    entries: List[Dict[str, Any]],
    db: Optional[sc.StorageDB],
    *,
    local_root: Optional[Path] = None,
    db_root: str = "",
) -> None:
    """Gắn siêu dữ liệu học thuật từ SQLite (batched O(1) query) cho cả Local và Cloud."""
    file_entries = [e for e in entries if not e["is_folder"]]
    folder_entries = [e for e in entries if e["is_folder"]]

    doc_meta: Dict[str, Dict[str, Any]] = {}
    tags_map: Dict[str, List[str]] = {}
    if db is not None and file_entries:
        file_ids = [e["id"] for e in file_entries]
        for start in range(0, len(file_ids), 500):
            chunk = file_ids[start : start + 500]
            marks = ",".join("?" for _ in chunk)
            rows = db._conn.execute(
                "SELECT item_id, doc_uid, reading_status, is_starred, language, formula_count "
                f"FROM documents WHERE item_id IN ({marks})",
                chunk,
            ).fetchall()
            for r in rows:
                doc_meta[str(r["item_id"])] = {
                    "doc_uid": str(r["doc_uid"] or ""),
                    "reading_status": str(r["reading_status"] or "unread"),
                    "is_starred": bool(r["is_starred"]),
                    "language": str(r["language"] or ""),
                    "formula_count": int(r["formula_count"] or 0),
                }
        tags_map = db.get_tags_for_files(file_ids)

    for e in file_entries:
        meta = doc_meta.get(e["id"])
        e["doc_uid"] = meta["doc_uid"] if meta else ""
        e["reading_status"] = meta["reading_status"] if meta else "unread"
        e["is_starred"] = meta["is_starred"] if meta else False
        e["language"] = meta["language"] if meta else ""
        e["formula_count"] = meta["formula_count"] if meta else 0
        e["tags"] = tags_map.get(e["id"], [])

    if folder_entries and local_root is not None:
        db_counts: Dict[str, Tuple[int, int]] = {}
        eff_root = db_root
        if db is not None and db.has_index():
            if not eff_root:
                rrow = db._conn.execute("SELECT path FROM folders WHERE depth = 0 LIMIT 1").fetchone()
                eff_root = str(rrow["path"]) if rrow else ""
            full_paths = [f"{eff_root}/{e['path']}" if eff_root else e["path"] for e in folder_entries]
            db_counts = _child_counts(db, full_paths)
        for e in folder_entries:
            fp = f"{eff_root}/{e['path']}" if eff_root else e["path"]
            if fp in db_counts and (db_counts[fp][0] > 0 or db_counts[fp][1] > 0):
                cf, cfl = db_counts[fp]
            else:
                cf, cfl = _local_dir_child_counts(local_root / e["path"])
            e["child_folders"] = int(cf)
            e["child_files"] = int(cfl)


def resolve_local_target(*, item_id: str = "", path: str = "", ctx: Optional[VaultContext] = None) -> Tuple[Path, Path]:
    """Giải mã đường dẫn mục cục bộ an toàn (chặn tuyệt đối path traversal & symlink escape)."""
    is_local, local_root = _is_active_local_vault(ctx=ctx)
    if not is_local or local_root is None:
        raise PermissionError("Kho hiện tại không phải kho cục bộ.")
    root_name = (ctx.name if ctx is not None else sc.ROOT_NAME) or ""
    if item_id:
        resolved = local_path_from_id(local_root, item_id)
    else:
        rel = normalize_rel_path(path, root_name=root_name)
        resolved = local_path_from_id(local_root, f"{LOCAL_ID_PREFIX}{rel}" if rel else f"{LOCAL_ID_PREFIX}.")
    try:
        resolved.resolve().relative_to(local_root.resolve())
    except ValueError as exc:
        raise PermissionError(f"Đường dẫn nằm ngoài phạm vi kho cục bộ: `{item_id or path}`") from exc
    return local_root, resolved


def _sort_and_filter(
    entries: List[Dict[str, Any]], *, sort_by: str = "name", order: str = "asc", filter_q: str = ""
) -> List[Dict[str, Any]]:
    q = sc.strip_accents(str(filter_q or "").strip()).lower()
    if q:
        entries = [e for e in entries if q in sc.strip_accents(e["name"]).lower() or q in str(e.get("ext") or "").lower()]
    rev = str(order or "asc").lower() == "desc"
    kn = str(sort_by or "name").lower()

    def _key(it: Dict[str, Any]) -> Tuple[Any, ...]:
        low = sc.strip_accents(it["name"]).lower()
        if kn == "size":
            return (int(it.get("size") or 0), low)
        if kn in {"modified", "date", "time"}:
            return (str(it.get("modified_time") or ""), low)
        if kn in {"type", "ext", "category"}:
            return (str(it.get("ext") or it.get("category") or ""), low)
        return (low, it["name"].lower())

    return sorted([e for e in entries if e["is_folder"]], key=_key, reverse=rev) + sorted(
        [e for e in entries if not e["is_folder"]], key=_key, reverse=rev
    )


def _make_entry(
    item_id: str,
    name: str,
    path: str,
    parent_path: str,
    mime_type: str,
    size: int,
    modified_time: str,
    *,
    is_folder: bool = False,
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    cat, ext = classify_item(name, mime_type, is_folder=is_folder)
    out: Dict[str, Any] = {
        "id": item_id,
        "name": name,
        "path": path,
        "parent_path": parent_path,
        "is_folder": is_folder,
        "mime_type": mime_type,
        "category": cat,
        "ext": ext,
        "size": size,
        "size_human": "—" if is_folder else sc.human_size(size),
        "modified_time": modified_time,
    }
    if extra:
        out.update(extra)
    return out


def _browse_response(
    *,
    has_vault: bool,
    source_kind: str = "",
    data_source: str = "none",
    root_name: str = "",
    current_path: str = "",
    current_id: Optional[str] = None,
    entries: Optional[List[Dict[str, Any]]] = None,
    ordered: Optional[List[Dict[str, Any]]] = None,
    needs_scan: bool = False,
) -> Dict[str, Any]:
    raw_entries = entries or []
    shown_entries = ordered if ordered is not None else raw_entries
    total_bytes = sum(int(e["size"] or 0) for e in raw_entries if not e["is_folder"])
    out: Dict[str, Any] = {
        "ok": True,
        "has_vault": has_vault,
        "source_kind": source_kind,
        "data_source": data_source,
        "root_name": root_name,
        "current_path": current_path,
        "parent_path": current_path.rsplit("/", 1)[0] if "/" in current_path else ("" if current_path else None),
        "breadcrumbs": build_breadcrumbs(current_path, root_name) if root_name else [],
        "stats": {
            "folders": sum(1 for e in raw_entries if e["is_folder"]),
            "files": sum(1 for e in raw_entries if not e["is_folder"]),
            "total_items": len(raw_entries),
            "shown_items": len(shown_entries),
            "bytes": total_bytes,
            "size_human": sc.human_size(total_bytes),
        },
        "entries": shown_entries,
    }
    if current_id is not None:
        out["current_id"] = current_id
    if needs_scan:
        out["needs_scan"] = True
    return out


def _browse_local(
    local_root: Path,
    eff_ctx: VaultContext,
    root_name: str,
    rel_path: str,
    *,
    sort_by: str,
    order: str,
    filter_q: str,
) -> Dict[str, Any]:
    backend = LocalFSBackend(local_root)
    item_id = f"{LOCAL_ID_PREFIX}{rel_path}" if rel_path else backend.root_id
    target = backend.resolve_path(item_id)
    if not target.exists() or not target.is_dir():
        raise FileNotFoundError(f"Thư mục không tồn tại trong kho cục bộ: `{rel_path or '/'}`")
    entries = [
        _make_entry(
            raw["id"],
            nm := sc.nfc(str(raw.get("name") or "")),
            f"{rel_path}/{nm}" if rel_path else nm,
            rel_path,
            str(raw.get("mimeType") or ""),
            int(raw.get("size") or 0),
            str(raw.get("modifiedTime") or ""),
            is_folder=(raw.get("mimeType") == sc.FOLDER_MIME),
        )
        for raw in backend.ls(item_id)
    ]
    if eff_ctx.has_db():
        with eff_ctx.open_db() as db:
            _enrich_entries_with_sqlite(entries, db, local_root=local_root, db_root=root_name)
    else:
        _enrich_entries_with_sqlite(entries, None, local_root=local_root, db_root=root_name)
    return _browse_response(
        has_vault=True,
        source_kind="local",
        data_source="local_live",
        root_name=root_name,
        current_path=rel_path,
        current_id=item_id,
        entries=entries,
        ordered=_sort_and_filter(entries, sort_by=sort_by, order=order, filter_q=filter_q),
    )


def browse_folder(
    path: str = "",
    *,
    sort_by: str = "name",
    order: str = "asc",
    filter_q: str = "",
    ctx: Optional[VaultContext] = None,
) -> Dict[str, Any]:
    """Liệt kê thư mục con và tệp tin tại `path` trong kho, giàu siêu dữ liệu học thuật SQLite."""
    eff_ctx = _resolve_context(ctx)
    if eff_ctx is None:
        return _browse_response(has_vault=False)

    root_name = eff_ctx.name or sc.ROOT_NAME or "Kho gốc"
    rel_path = normalize_rel_path(path, root_name=root_name)
    is_local, local_root = _is_active_local_vault(ctx=eff_ctx)

    if is_local and local_root is not None:
        return _browse_local(
            local_root, eff_ctx, root_name, rel_path, sort_by=sort_by, order=order, filter_q=filter_q
        )

    source_kind = eff_ctx.source_kind or sc.VAULT_SOURCE_KIND or "gdrive"
    fallback_root_id = eff_ctx.root if ctx is not None else sc.ROOT_ID
    with eff_ctx.open_db() as db:
        if not _ensure_db_populated(db):
            return _browse_response(
                has_vault=True,
                source_kind=source_kind,
                data_source="empty_index",
                root_name=root_name,
                current_id=fallback_root_id,
                needs_scan=True,
            )
        root_row = db._conn.execute("SELECT path, id FROM folders WHERE depth = 0 LIMIT 1").fetchone()
        db_root, db_root_id = (root_row["path"], root_row["id"]) if root_row else (root_name, fallback_root_id)
        norm_rel = normalize_rel_path(rel_path, root_name=db_root)
        full_p = f"{db_root}/{norm_rel}" if norm_rel else db_root
        cur_row = db._conn.execute("SELECT path, id FROM folders WHERE path = ?", (full_p,)).fetchone()
        if not cur_row:
            raise FileNotFoundError(f"Không tìm thấy thư mục trong chỉ mục: `{norm_rel or '/'}`")
        sub_folders = db._conn.execute(
            "SELECT path, id, name, modified_time FROM folders WHERE parent_path = ?", (full_p,)
        ).fetchall()
        sub_items = db._conn.execute(
            "SELECT id, name, mime_type, size, modified_time FROM items WHERE parent_path = ?", (full_p,)
        ).fetchall()
        counts_sub = _child_counts(db, [r["path"] for r in sub_folders])
        folder_names, seen_ids = {r["name"] for r in sub_folders}, {r["id"] for r in sub_folders}
        entries = [
            _make_entry(
                sf["id"],
                sf["name"],
                normalize_rel_path(sf["path"], root_name=db_root),
                norm_rel,
                sc.FOLDER_MIME,
                0,
                sf["modified_time"] or "",
                is_folder=True,
                extra={
                    "child_folders": int(counts_sub.get(sf["path"], (0, 0))[0]),
                    "child_files": int(counts_sub.get(sf["path"], (0, 0))[1]),
                    "url": sc.drive_url(sf["id"], sc.FOLDER_MIME),
                },
            )
            for sf in sub_folders
        ]
        for it in sub_items:
            is_dir = it["mime_type"] == sc.FOLDER_MIME
            if is_dir and (it["id"] in seen_ids or it["name"] in folder_names):
                continue
            entries.append(
                _make_entry(
                    it["id"],
                    it["name"],
                    f"{norm_rel}/{it['name']}" if norm_rel else it["name"],
                    norm_rel,
                    it["mime_type"],
                    int(it["size"] or 0),
                    it["modified_time"] or "",
                    is_folder=is_dir,
                    extra={"url": sc.drive_url(it["id"], it["mime_type"])},
                )
            )
        _enrich_entries_with_sqlite(entries, db)

    return _browse_response(
        has_vault=True,
        source_kind=source_kind,
        data_source="sqlite_index",
        root_name=db_root,
        current_path=norm_rel,
        current_id=cur_row["id"] or db_root_id,
        entries=entries,
        ordered=_sort_and_filter(entries, sort_by=sort_by, order=order, filter_q=filter_q),
    )


__all__ = [
    "_child_counts",
    "_is_active_local_vault",
    "browse_folder",
    "build_breadcrumbs",
    "classify_item",
    "normalize_rel_path",
    "resolve_local_target",
]
