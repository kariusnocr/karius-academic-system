#!/usr/bin/env python3
"""Tra cứu tức thì (SQLite-first), kiểm toán tổng quan, kiểm toán quyền & dọn thư mục rỗng — KAS."""

from __future__ import annotations

import argparse
import re
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from karius_academic_system import core as sc
from karius_academic_system.core.context import VaultContext


def _norm_branch(branch: Optional[str], *, ctx: Optional[VaultContext] = None) -> Optional[str]:
    nb = sc.normalize_branch(branch) if branch else None
    root_name = (ctx if ctx is not None else VaultContext.active()).name
    return None if nb == root_name else nb


def load_index_or_sqlite(ctx: Optional[VaultContext] = None) -> Dict[str, Any]:
    """Đọc cây chỉ mục từ SQLite `StorageDB` khi có sẵn, chỉ dự phòng sang JSON cũ nếu DB trống."""
    eff_ctx = ctx if ctx is not None else VaultContext.active()
    try:
        if eff_ctx.has_db():
            with eff_ctx.open_db() as db:
                if db.has_index():
                    return db.export_index_dict()
    except Exception:
        pass
    return sc.load_index()


def get_vault_stats(ctx: Optional[VaultContext] = None) -> Dict[str, Any]:
    """Đọc thống kê kho trực tiếp từ SQLite `StorageDB.stats_summary()` (GROUP BY thuần SQL)."""
    eff_ctx = ctx if ctx is not None else VaultContext.active()
    try:
        if eff_ctx.has_db():
            with eff_ctx.open_db() as db:
                if db.has_index():
                    stats = db.stats_summary()
                    stats["data_source"] = "sqlite"
                    return stats
    except Exception:
        pass
    idx = sc.load_index(required=False) or {}
    total_files = total_bytes = 0
    for _, it in sc.iter_items(idx):
        if it.get("mimeType") != sc.FOLDER_MIME:
            total_files += 1
            total_bytes += int(it.get("size") or 0)
    return {
        "db_path": str(eff_ctx.db_path),
        "total_folders": max(0, len(idx) - 1),
        "total_files": total_files,
        "total_bytes": total_bytes,
        "branches": {},
        "data_source": "json_fallback",
    }


def _row_to_search_hit(row: Dict[str, Any]) -> Dict[str, Any]:
    mime = str(row.get("mime_type") or "")
    is_f = mime == sc.FOLDER_MIME
    fid = str(row.get("id") or row.get("item_id") or "")
    return {
        "id": fid,
        "name": str(row.get("name") or ""),
        "path": str(row.get("parent_path") or ""),
        "mimeType": mime,
        "kind": "Thư mục" if is_f else ("Shortcut" if mime == sc.SHORTCUT_MIME else "Tệp tin"),
        "size": 0 if is_f else int(row.get("size") or 0),
        "modifiedTime": str(row.get("modified_time") or ""),
        "url": sc.drive_url(fid, mime),
    }


_SQLITE_KIND_MIME = {
    "folder": sc.FOLDER_MIME,
    "shortcut": sc.SHORTCUT_MIME,
    "sheet": sc.SHEET_MIME,
    "doc": "application/vnd.google-apps.document",
}


def _build_sqlite_search_where(
    *,
    branch: Optional[str],
    item_id: Optional[str],
    kind: str,
    min_mb: Optional[float],
    max_mb: Optional[float],
    modified_after: Optional[str],
) -> Tuple[List[str], List[Any]]:
    clauses: List[str] = ["1 = 1"]
    params: List[Any] = []
    if nb := _norm_branch(branch):
        clauses.append("(parent_path = ? OR parent_path LIKE ?)")
        params.extend([nb, nb.rstrip("/") + "/%"])
    if item_id:
        clauses.append("id LIKE ?")
        params.append(f"%{item_id}%")
    if kind == "file":
        clauses.append("mime_type != ?")
        params.append(sc.FOLDER_MIME)
    elif kind in _SQLITE_KIND_MIME:
        clauses.append("mime_type = ?")
        params.append(_SQLITE_KIND_MIME[kind])
    if min_mb is not None:
        clauses.append("size >= ?")
        params.append(int(min_mb * 1024 * 1024))
    if max_mb is not None:
        clauses.append("size <= ?")
        params.append(int(max_mb * 1024 * 1024))
    if modified_after:
        clauses.append("modified_time >= ?")
        params.append(modified_after)
    return clauses, params


def _search_sqlite(
    db: sc.StorageDB,
    *,
    query: Optional[str],
    regex_pat: Optional[str],
    item_id: Optional[str],
    branch: Optional[str],
    kind: str,
    exts: Optional[Sequence[str]],
    min_mb: Optional[float],
    max_mb: Optional[float],
    modified_after: Optional[str],
    include_quarantine: bool,
    limit: int,
) -> List[Dict[str, Any]]:
    q_tokens = sc.strip_accents(sc.nfc(query)).lower().split() if query else []
    rx = re.compile(regex_pat, re.I) if regex_pat else None
    ext_set = {e.lower().lstrip(".") for e in (exts or []) if e.strip()}
    clauses, params = _build_sqlite_search_where(
        branch=branch,
        item_id=item_id,
        kind=kind,
        min_mb=min_mb,
        max_mb=max_mb,
        modified_after=modified_after,
    )
    rows = db._conn.execute(
        f"SELECT id, parent_path, name, mime_type, size, modified_time FROM items WHERE {' AND '.join(clauses)}",
        params,
    ).fetchall()
    matches: List[Dict[str, Any]] = []
    for r in rows:
        path, name, mime = str(r["parent_path"] or ""), str(r["name"] or ""), str(r["mime_type"] or "")
        if not include_quarantine and sc.is_quarantine_path(path):
            continue
        if ext_set and sc.split_ext(name, mime)[1].lower() not in ext_set:
            continue
        full_text = f"{path}/{name}"
        if rx and not rx.search(full_text):
            continue
        if q_tokens and not all(tok in sc.strip_accents(sc.nfc(full_text)).lower() for tok in q_tokens):
            continue
        matches.append(_row_to_search_hit(dict(r)))
        if limit > 0 and len(matches) >= limit:
            break
    return matches


def search_index(
    index: Optional[dict] = None,
    query: Optional[str] = None,
    regex_pat: Optional[str] = None,
    item_id: Optional[str] = None,
    branch: Optional[str] = None,
    kind: str = "all",
    exts: Optional[Sequence[str]] = None,
    min_mb: Optional[float] = None,
    max_mb: Optional[float] = None,
    modified_after: Optional[str] = None,
    include_quarantine: bool = False,
    limit: int = 100,
    ctx: Optional[VaultContext] = None,
) -> List[Dict[str, Any]]:
    """Tìm kiếm nhanh trực tiếp trên SQLite `StorageDB` (hoặc trên `index` truyền vào)."""
    if index is None:
        eff_ctx = ctx if ctx is not None else VaultContext.active()
        if eff_ctx.has_db():
            with eff_ctx.open_db() as db:
                if db.has_index():
                    return _search_sqlite(
                        db, query=query, regex_pat=regex_pat, item_id=item_id, branch=branch,
                        kind=kind, exts=exts, min_mb=min_mb, max_mb=max_mb,
                        modified_after=modified_after, include_quarantine=include_quarantine, limit=limit,
                    )
        index = sc.load_index()

    q_tokens = sc.strip_accents(sc.nfc(query)).lower().split() if query else []
    rx = re.compile(regex_pat, re.I) if regex_pat else None
    ext_set = {e.lower().lstrip(".") for e in (exts or []) if e.strip()}
    min_b = int(min_mb * 1024 * 1024) if min_mb is not None else None
    max_b = int(max_mb * 1024 * 1024) if max_mb is not None else None

    matches: List[Dict[str, Any]] = []
    for path, it in sc.iter_items(index, _norm_branch(branch)):
        if not include_quarantine and sc.is_quarantine_path(path):
            continue
        mime, name, fid, mod = it.get("mimeType", ""), it.get("name", ""), it.get("id", ""), it.get("modifiedTime", "")
        is_f = mime == sc.FOLDER_MIME
        sz = 0 if is_f else int(it.get("size") or 0)
        if (
            (item_id and item_id not in fid)
            or (kind == "folder" and not is_f)
            or (kind == "file" and is_f)
            or (kind == "shortcut" and mime != sc.SHORTCUT_MIME)
            or (kind == "sheet" and mime != sc.SHEET_MIME)
            or (kind == "doc" and mime != "application/vnd.google-apps.document")
            or (ext_set and sc.split_ext(name, mime)[1].lower() not in ext_set)
            or (min_b is not None and sz < min_b)
            or (max_b is not None and sz > max_b)
            or (modified_after and mod < modified_after)
        ):
            continue
        full_text = f"{path}/{name}"
        if rx and not rx.search(full_text):
            continue
        if q_tokens and not all(tok in sc.strip_accents(sc.nfc(full_text)).lower() for tok in q_tokens):
            continue
        matches.append({
            "id": fid,
            "name": name,
            "path": path,
            "mimeType": mime,
            "kind": "Thư mục" if is_f else ("Shortcut" if mime == sc.SHORTCUT_MIME else "Tệp tin"),
            "size": sz,
            "modifiedTime": mod,
            "url": sc.drive_url(fid, mime),
        })
        if limit > 0 and len(matches) >= limit:
            break
    return matches


def _expected_overview_md_name(folder_path: str, *, root_name: str = "") -> str:
    rname = root_name or VaultContext.active().name
    if folder_path == rname:
        return "Tổng Quan Hệ Thống - Quy Ước Đặt Tên.md"
    clean = re.sub(r"^\[\d{2,3}\]\s*", "", folder_path.split("/")[-1])
    clean = re.sub(r"^\[([^\]]+)\]\s*(.+)$", lambda m: f"{m.group(1).strip()} - {m.group(2).strip()}", clean)
    clean = re.sub(r"^\[([^\]]+)\]$", r"\1", clean)
    clean = re.sub(r"\.(pdf|docx?|xlsx?|pptx?)$", "", clean, flags=re.I)
    clean = re.sub(r"\s*_+\s*", " ", clean).strip()
    return f"Tổng Quan Hệ Thống - {sc.title_case_vn(clean)}.md"


def audit_tong_quan_coverage(
    index: dict, branch: Optional[str] = None, max_depth: Optional[int] = None, *, ctx: Optional[VaultContext] = None
) -> List[Dict[str, Any]]:
    """Rà soát độ phủ bộ 3 `[00] TỔNG QUAN`, `Tổng Quan Hệ Thống - *.md` và bảng Danh mục."""
    eff_ctx = ctx if ctx is not None else VaultContext.active()
    nb = _norm_branch(branch, ctx=eff_ctx)
    prefix = nb.rstrip("/") + "/" if nb else ""
    gaps: List[Dict[str, Any]] = []
    for path, data in sorted(index.items(), key=lambda kv: (kv[0].count("/"), kv[0])):
        if (
            (max_depth is not None and path.count("/") > max_depth)
            or (nb and not (path == nb or path.startswith(prefix)))
            or path.endswith("/" + sc.TONG_QUAN_FOLDER)
            or sc.is_in_tong_quan(path)
            or ".obsidian" in path
            or (sc.is_quarantine_path(path) and path.count("/") > 1)
        ):
            continue
        items = data.get("items", [])
        if not items and path != eff_ctx.name:
            continue
        tq_item = next((it for it in items if it.get("name") == sc.TONG_QUAN_FOLDER and it.get("mimeType") == sc.FOLDER_MIME), None)
        tq_path = f"{path}/{sc.TONG_QUAN_FOLDER}"
        tq_items = index.get(tq_path, {}).get("items", []) if tq_item else []
        cat_path = sc.catalog_folder_for_path(path)
        cat_items = index.get(cat_path, {}).get("items", []) if cat_path != tq_path else []
        expected_md, expected_sheet = _expected_overview_md_name(path, root_name=eff_ctx.name), sc.normalize_sheet_title(path)
        has_md = any(it.get("mimeType") != sc.FOLDER_MIME and (sc.nfc(it.get("name", "")) == sc.nfc(expected_md) or it.get("name", "").startswith("Tổng Quan Hệ Thống - ")) for it in tq_items)
        has_sheet = any(it.get("mimeType") == sc.SHEET_MIME and it.get("name", "").startswith("Danh Mục Hệ Thống - ") for it in [*tq_items, *cat_items])
        if not tq_item or not has_md or not has_sheet:
            gaps.append({
                "path": path, "folder_id": data.get("id", ""), "tq_id": tq_item["id"] if tq_item else "",
                "has_tq_folder": bool(tq_item), "has_overview_md": has_md, "has_sheet": has_sheet,
                "expected_md": expected_md, "expected_sheet": expected_sheet,
            })
    return gaps


def generate_overview_markdown(folder_path: str, index: dict) -> str:
    """Sinh nội dung gọn chuẩn cho `Tổng Quan Hệ Thống - <Tên Thư Mục>.md`."""
    data = index.get(folder_path, {})
    items = [it for it in data.get("items", []) if it.get("name") != sc.TONG_QUAN_FOLDER]
    subfolders = [it for it in items if it.get("mimeType") == sc.FOLDER_MIME]
    files = [it for it in items if it.get("mimeType") != sc.FOLDER_MIME]
    md_title = _expected_overview_md_name(folder_path).replace(".md", "").upper()
    lines = [
        f"# {md_title}", "",
        f"- **Đường dẫn:** `{folder_path}` | **ID:** `{data.get('id', '')}` | **Cập nhật:** {sc.today_vn()}",
        f"- **Thư mục con:** `{len(subfolders)}` | **Tệp trực tiếp:** `{len(files)}` | **Dung lượng:** `{sc.human_size(sum(int(it.get('size') or 0) for it in files))}`",
        "",
    ]
    if subfolders:
        lines.extend(["## Thư mục con", *(f"- `{sf['name']}` (`{sf['id']}`)" for sf in sorted(subfolders, key=lambda x: x["name"])), ""])
    if files:
        lines.extend(["## Tệp tiêu biểu", *(f"- `{fl['name']}` ({sc.human_size(fl.get('size'))})" for fl in sorted(files, key=lambda x: x["name"])[:50]), ""])
    return "\n".join(lines)


def heal_tong_quan_coverage(gaps: Sequence[Dict[str, Any]], index: dict, drive: Optional[sc.DriveProtocol] = None) -> Dict[str, int]:
    """Tự động bù đắp `[00] TỔNG QUAN` và `Tổng Quan Hệ Thống - *.md` còn thiếu."""
    drive = drive or sc.create_drive()
    created_folders = created_mds = errors = 0
    for g in gaps:
        path, fid, tq_id = g["path"], g["folder_id"], g["tq_id"]
        if not fid:
            continue
        tq_path = f"{path}/{sc.TONG_QUAN_FOLDER}"
        try:
            if not tq_id:
                tq_id = drive.ensure_folder(sc.TONG_QUAN_FOLDER, fid)
                created_folders += 1
                index[path].setdefault("items", []).append({"id": tq_id, "name": sc.TONG_QUAN_FOLDER, "mimeType": sc.FOLDER_MIME, "modifiedTime": sc.now_utc_iso()})
                index.setdefault(tq_path, {"id": tq_id, "depth": tq_path.count("/"), "items": []})
            if not g["has_overview_md"]:
                md_name, md_content = g["expected_md"], generate_overview_markdown(path, index)
                with tempfile.TemporaryDirectory(prefix="heal_tq_") as td:
                    tmp_md = Path(td) / md_name
                    tmp_md.write_text(md_content, encoding="utf-8")
                    md_id = sc.publish_file(drive, tmp_md, tq_id, name=md_name)
                created_mds += 1
                tq_items = index.setdefault(tq_path, {"id": tq_id, "depth": tq_path.count("/"), "items": []}).setdefault("items", [])
                if not any(it.get("id") == md_id for it in tq_items):
                    tq_items.append({"id": md_id, "name": md_name, "mimeType": "text/markdown", "size": len(md_content.encode("utf-8")), "modifiedTime": sc.now_utc_iso()})
        except sc.DriveError as e:
            errors += 1
            sc.log(f"  ! Lỗi bù đắp [00] TỔNG QUAN tại `{path}`: {str(e)[:180]}")
    if created_folders or created_mds:
        sc.save_index(index)
    return {"created_tq_folders": created_folders, "created_overview_mds": created_mds, "errors": errors}


def audit_permissions(index: dict, drive: sc.DriveProtocol, branch: Optional[str] = None, limit: int = 500, workers: int = 32) -> Tuple[List[dict], int]:
    """Kiểm tra hàng loạt quyền `canMoveItemOutOfDrive,canEdit`."""
    candidates: List[Tuple[str, dict]] = []
    for path, it in sc.iter_items(index, _norm_branch(branch)):
        if it.get("mimeType") == sc.FOLDER_MIME and it.get("name") == sc.TONG_QUAN_FOLDER:
            continue
        candidates.append((path, it))
        if limit > 0 and len(candidates) >= limit:
            break
    fids = [it["id"] for _, it in candidates]
    caps_map = drive.stream_capabilities(fids, "canMoveItemOutOfDrive,canEdit", concurrency=max(8, workers)) if hasattr(drive, "stream_capabilities") else {fid: drive.capabilities(fid, "canMoveItemOutOfDrive,canEdit") for fid in fids}
    restricted = [
        {"id": it["id"], "name": it["name"], "path": path, "mimeType": it.get("mimeType", ""), "canMoveItemOutOfDrive": cm, "canEdit": ce}
        for path, it in candidates
        if (cm := caps_map.get(it["id"], {}).get("canMoveItemOutOfDrive", True)) is False or (ce := caps_map.get(it["id"], {}).get("canEdit", True)) is False
    ]
    return restricted, len(candidates)


def find_empty_folders_bottom_up(
    index: dict, branch: Optional[str] = None, *, ctx: Optional[VaultContext] = None
) -> List[Dict[str, Any]]:
    """Tìm các thư mục rỗng (kể cả rỗng lồng nhau bottom-up)."""
    eff_ctx = ctx if ctx is not None else VaultContext.active()
    nb = _norm_branch(branch, ctx=eff_ctx)
    prefix = nb.rstrip("/") + "/" if nb else ""
    empty_set: Set[str] = set()
    details: Dict[str, bool] = {}
    for path in sorted(index.keys(), key=lambda p: (-p.count("/"), p)):
        if path == eff_ctx.name or sc.is_quarantine_path(path) or sc.is_in_tong_quan(path) or ".obsidian" in path:
            continue
        items = [it for it in index[path].get("items", []) if it.get("name") != sc.TONG_QUAN_FOLDER]
        if any(it.get("mimeType") != sc.FOLDER_MIME for it in items):
            continue
        subs = [it for it in items if it.get("mimeType") == sc.FOLDER_MIME]
        if not subs or all(f"{path}/{sf['name']}" in empty_set for sf in subs):
            empty_set.add(path)
            details[path] = bool(subs)
    return [
        {
            "path": path,
            "id": index[path].get("id", ""),
            "parent_path": (pp := path.rsplit("/", 1)[0] if "/" in path else ""),
            "parent_id": index.get(pp, {}).get("id", ""),
            "is_nested": details[path],
            "is_top_empty": pp not in empty_set,
        }
        for path in sorted(empty_set)
        if not nb or path == nb or path.startswith(prefix)
    ]


def quarantine_empty_folders(empty_list: Sequence[Dict[str, Any]], index: dict, drive: Optional[sc.DriveProtocol] = None) -> int:
    """Di chuyển các nhánh thư mục rỗng gốc (`is_top_empty=True`) vào vùng cách ly."""
    drive = drive or sc.create_drive()
    top_items = [e for e in empty_list if e.get("is_top_empty") and e.get("id")]
    if not top_items:
        return 0
    dest_id = drive.ensure_folder(sc.load_config().get("quarantine_subfolders", {}).get("empty_folder", "[05] THƯ MỤC RỖNG"), sc.quarantine_root_id())
    moved_ops: List[Dict[str, Any]] = []
    for e in top_items:
        try:
            drive.move(e["id"], dest_id)
            nm = e["path"].split("/")[-1]
            moved_ops.append({"op": "move", "source_id": e["id"], "source_name": nm, "source_path": e["parent_path"], "old_parent_id": e["parent_id"], "dest_parent_id": dest_id, "target_name": nm, "ts": int(time.time())})
            if e["parent_path"] in index:
                index[e["parent_path"]]["items"] = [it for it in index[e["parent_path"]].get("items", []) if it.get("id") != e["id"]]
            for k in [p for p in list(index.keys()) if p == e["path"] or p.startswith(e["path"] + "/")]:
                index.pop(k, None)
        except sc.DriveError as err:
            sc.log(f"  ! Không thể di chuyển thư mục rỗng `{e['path']}`: {str(err)[:180]}")
    if moved_ops:
        sc.save_index(index)
        tlog = sc.read_json(sc.transfer_log_path(), []) or []
        tlog.append({"batch_id": f"empty_{sc.now_stamp()}", "created_iso": sc.now_utc_iso(), "operations": moved_ops, "restored": False})
        sc.write_json(sc.transfer_log_path(), tlog, indent=1)
    return len(moved_ops)


def main() -> None:
    ap = argparse.ArgumentParser(description="Tra cứu tức thì & Kiểm toán kho KAS (SQLite-first).")
    ap.add_argument("lenh", choices=["tim-kiem", "kiem-toan-tong-quan", "kiem-toan-quyen", "don-thu-muc-rong"])
    ap.add_argument("--tu-khoa")
    ap.add_argument("--regex")
    ap.add_argument("--id", dest="item_id")
    ap.add_argument("--nhanh")
    ap.add_argument("--loai", choices=["all", "folder", "file", "shortcut", "sheet", "doc"], default="all")
    ap.add_argument("--duoi")
    ap.add_argument("--min-mb", type=float)
    ap.add_argument("--max-mb", type=float)
    ap.add_argument("--tu-ngay")
    ap.add_argument("--ke-ca-kiem-tra", action="store_true")
    ap.add_argument("--gioi-han", type=int, default=100)
    ap.add_argument("--do-sau-toi-da", type=int, default=None)
    ap.add_argument("--xuat-csv")
    ap.add_argument("--bu-dap", action="store_true")
    ap.add_argument("--thuc-thi", action="store_true")
    ap.add_argument("--dong-y", action="store_true")
    ap.add_argument("--tai-len", action="store_true")
    args = ap.parse_args()

    if args.lenh == "tim-kiem":
        res = search_index(
            None,
            query=args.tu_khoa,
            regex_pat=args.regex,
            item_id=args.item_id,
            branch=args.nhanh,
            kind=args.loai,
            exts=[x.strip() for x in args.duoi.split(",")] if args.duoi else None,
            min_mb=args.min_mb,
            max_mb=args.max_mb,
            modified_after=args.tu_ngay,
            include_quarantine=args.ke_ca_kiem_tra,
            limit=args.gioi_han,
        )
        sc.log(f"Tìm thấy {len(res)} kết quả.")
        for i, r in enumerate(res[:30], 1):
            sc.log(f"  {i:02d}. [{r['kind']}] `{r['name']}` ({r['id']}) — {r['path']}")
        if args.xuat_csv:
            sc.write_csv(Path(args.xuat_csv), ["Loại", "Tên", "Thư mục cha", "ID", "Dung lượng (B)", "Cập nhật", "URL"], [(r["kind"], r["name"], r["path"], r["id"], r["size"], r["modifiedTime"], r["url"]) for r in res])
        return

    index = load_index_or_sqlite()
    if args.lenh == "kiem-toan-tong-quan":
        gaps = audit_tong_quan_coverage(index, branch=args.nhanh, max_depth=args.do_sau_toi_da)
        sc.log(f"Kiểm toán tổng quan: {len(gaps)} thư mục chưa đủ bộ 3.")
        if args.bu_dap and gaps and args.thuc_thi:
            need = [g for g in gaps if not g["has_tq_folder"] or not g["has_overview_md"]]
            if need and sc.confirm(f"Bù đắp [00] TỔNG QUAN cho {len(need)} thư mục?", args.dong_y):
                sc.log(str(heal_tong_quan_coverage(need, index)))
    elif args.lenh == "kiem-toan-quyen":
        restricted, checked = audit_permissions(index, sc.create_drive(), branch=args.nhanh, limit=args.gioi_han)
        sc.log(f"Kiểm tra quyền {checked} mục -> {len(restricted)} mục bị hạn chế.")
    elif args.lenh == "don-thu-muc-rong":
        empty = find_empty_folders_bottom_up(index, branch=args.nhanh)
        top_cnt = sum(1 for e in empty if e["is_top_empty"])
        sc.log(f"Thư mục rỗng: {len(empty)} ({top_cnt} nhánh gốc).")
        if args.thuc_thi and top_cnt and sc.confirm(f"Cách ly {top_cnt} nhánh thư mục rỗng?", args.dong_y):
            sc.log(f"Đã cách ly {quarantine_empty_folders(empty, index)}/{top_cnt} nhánh.")
