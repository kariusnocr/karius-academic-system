#!/usr/bin/env python3
"""Quét chỉ mục toàn kho (Wave-based BFS, Incremental Crawl, Multilingual & Formula Enrichment — CC <= 18)."""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import contextlib
import datetime as dt
import gzip
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from karius_academic_system import core as sc
from karius_academic_system.core.context import VaultContext
from karius_academic_system.core.local_fs import local_path_from_id
from karius_academic_system.foundation.multilingual import decode_bytes_smart, detect_languages
from karius_academic_system.store.fts import count_formulas, new_doc_uid

_TEXT_SAMPLE_EXTS = frozenset({
    ".md", ".markdown", ".txt", ".tex", ".rst", ".csv", ".tsv", ".html", ".htm",
    ".json", ".yaml", ".yml", ".toml", ".xml", ".py", ".js", ".ts", ".bib",
})
_FATAL_ROOT_TOKENS = (
    "chưa đăng nhập", "no credentials found", "gdrive auth login",
    "403", "404", "not found", "invalid_grant", "hết hạn",
)


def resolve_branch_id(drive: Any, index: dict, branch_path: str, *, ctx: Optional[VaultContext] = None) -> str:
    if branch_path in index and index[branch_path].get("id"):
        return index[branch_path]["id"]
    eff_ctx = ctx if ctx is not None else VaultContext.active()
    parts = branch_path.split("/")
    if parts[0] != eff_ctx.name:
        raise SystemExit(f"Đường dẫn phải bắt đầu bằng {eff_ctx.name}")
    cur_id = eff_ctx.root_id
    for name in parts[1:]:
        found = drive.find_child(cur_id, name, folder_only=True)
        if not found:
            raise SystemExit(f"Không tìm thấy thư mục `{name}` trong đường dẫn {branch_path}")
        cur_id = found["id"]
    return cur_id


def _clean_items(items: List[dict]) -> List[dict]:
    clean: List[dict] = []
    for it in items:
        rec: Dict[str, Any] = {"id": it.get("id"), "name": it.get("name", ""), "mimeType": it.get("mimeType", "")}
        if it.get("size") is not None:
            with contextlib.suppress(TypeError, ValueError):
                rec["size"] = int(it["size"])
        if it.get("modifiedTime"):
            rec["modifiedTime"] = it["modifiedTime"]
        clean.append(rec)
    return clean


def _batch_ls(drive: Any, folder_ids: Sequence[str], workers: int = 32) -> Tuple[Dict[str, List[dict]], Dict[str, str]]:
    if hasattr(drive, "stream_ls"):
        return drive.stream_ls(folder_ids, concurrency=max(8, workers))
    out_map: Dict[str, List[dict]] = {}
    err_map: Dict[str, str] = {}

    def _one(fid: str):
        try:
            return fid, drive.ls(fid), ""
        except Exception as e:
            return fid, None, str(e)

    with cf.ThreadPoolExecutor(max_workers=max(1, min(workers, len(folder_ids)))) as pool:
        for fid, items, err in pool.map(_one, folder_ids):
            if items is not None:
                out_map[fid] = items
            else:
                err_map[fid] = err
    return out_map, err_map


def _batch_info(drive: Any, file_ids: Sequence[str], workers: int = 32) -> Dict[str, dict]:
    if hasattr(drive, "stream_info"):
        return drive.stream_info(file_ids, concurrency=max(8, workers))
    out: Dict[str, dict] = {}
    for fid in file_ids:
        with contextlib.suppress(Exception):
            out[fid] = drive.info(fid)
    return out


def _sample_item_text(
    item_id: str,
    name: str,
    db: sc.StorageDB,
    *,
    local_root: Optional[Path],
    max_sample_bytes: int,
) -> str:
    if local_root is not None and Path(name).suffix.lower() in _TEXT_SAMPLE_EXTS:
        try:
            fpath = local_path_from_id(local_root, item_id)
            if fpath.is_file():
                with fpath.open("rb") as fh:
                    raw = fh.read(max_sample_bytes)
                decoded, _ = decode_bytes_smart(raw)
                if decoded.strip():
                    return decoded
        except Exception:
            pass
    try:
        row = db._conn.execute("SELECT text_content FROM doc_chunks WHERE item_id = ? ORDER BY chunk_index ASC LIMIT 1", (item_id,)).fetchone()
        if row and str(row["text_content"] or "").strip():
            return str(row["text_content"])[:max_sample_bytes]
    except Exception:
        pass
    return name


def enrich_index_metadata(
    index: dict,
    db: sc.StorageDB,
    *,
    local_root: Optional[Path] = None,
    max_sample_bytes: int = 8192,
) -> Dict[str, int]:
    """Detect document language (`foundation.multilingual`) & formula count; write `lang:<iso>` tags and `documents` columns."""
    enriched = tagged = formulas_found = 0
    now = sc.now_utc_iso()
    for _, it in sc.iter_items(index):
        if it.get("mimeType") == sc.FOLDER_MIME:
            continue
        item_id = str(it.get("id") or "").strip()
        name = str(it.get("name") or "")
        if not item_id:
            continue
        sample = _sample_item_text(item_id, name, db, local_root=local_root, max_sample_bytes=max_sample_bytes)
        lang_info = detect_languages(sample)
        primary_lang = str(lang_info.get("primary_lang") or "").strip().lower()
        if primary_lang == "und":
            primary_lang = ""
        f_count = count_formulas(sample)
        sz = int(it.get("size") or 0)
        mt = str(it.get("modifiedTime") or "")
        with db._lock:
            old = db._conn.execute("SELECT doc_uid, formula_count, language FROM documents WHERE item_id = ?", (item_id,)).fetchone()
            eff_f = max(f_count, int(old["formula_count"] or 0)) if old else f_count
            eff_lang = primary_lang or (str(old["language"] or "") if old else "")
            if old:
                db._conn.execute(
                    "UPDATE documents SET language = ?, formula_count = ?, updated_at = ? WHERE item_id = ?",
                    (eff_lang, eff_f, now, item_id),
                )
            else:
                db._conn.execute(
                    "INSERT INTO documents(doc_uid, item_id, size, modified_time, sha256, content_status, "
                    "chunk_count, language, formula_count, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, '', 'metadata_only', 0, ?, ?, ?, ?)",
                    (new_doc_uid(), item_id, sz, mt, eff_lang, eff_f, now, now),
                )
            db._conn.commit()
        enriched += 1
        if f_count > 0:
            formulas_found += f_count
        if primary_lang:
            db.set_document_tags(item_id, [f"lang:{primary_lang}"], source="auto", replace=False)
            tagged += 1
    return {"enriched": enriched, "tagged": tagged, "formulas_found": formulas_found}


def crawl(
    drive: Any,
    start_path: str,
    start_id: str,
    start_depth: int,
    workers: int = 32,
    max_depth: int = 0,
    *,
    db: Optional[sc.StorageDB] = None,
) -> Tuple[Dict[str, dict], Dict[str, dict]]:
    """Quét BFS theo từng đợt (wave-based BFS); nếu truyền `db`, tự đồng bộ & gắn thẻ ngôn ngữ/công thức."""
    result: Dict[str, dict] = {}
    errors: Dict[str, dict] = {}
    total_folders = total_items = 0
    t0 = time.time()
    wave: List[Tuple[str, str, int]] = [(start_path, start_id, start_depth)]
    wave_chunk = 120 if getattr(drive, "backend_name", "") == "api" else 400

    while wave:
        next_wave: List[Tuple[str, str, int]] = []
        for idx in range(0, len(wave), wave_chunk):
            sub_wave = wave[idx : idx + wave_chunk]
            items_map, err_map = _batch_ls(drive, [fid for _, fid, _ in sub_wave], workers=workers)
            for path, fid, depth in sub_wave:
                if fid in err_map and fid not in items_map:
                    errors[path] = {"id": fid, "depth": depth, "error": err_map[fid]}
                    if depth == start_depth:
                        sc.log(f"[LỖI] Không đọc được thư mục gốc `{path}` ({fid}): {err_map[fid]}")
                    continue
                clean = _clean_items(items_map.get(fid, []))
                result[path] = {"id": fid, "depth": depth, "items": clean}
                total_folders += 1
                total_items += len(clean)
                if max_depth == 0 or (depth + 1 - start_depth) < max_depth:
                    next_wave.extend(
                        (f"{path}/{it['name']}", it["id"], depth + 1)
                        for it in clean
                        if it["mimeType"] == sc.FOLDER_MIME
                    )
            el = time.time() - t0
            sc.log(f"  → {sc.fmt_int(total_folders)} thư mục | {sc.fmt_int(total_items)} mục | {total_folders / max(el, 1e-6):.1f} thư mục/giây | tầng kế tiếp: {len(next_wave)}")
        wave = next_wave

    if db is not None and result:
        db.import_index_dict(result)
        local_root = Path(drive.root) if hasattr(drive, "root") and isinstance(drive.root, (Path, str)) else None
        enrich_index_metadata(result, db, local_root=local_root)
    return result, errors


def retry_errors(drive: Any, errors: Dict[str, dict], workers: int):
    merged, still = {}, {}
    for path, e in errors.items():
        sub, err2 = crawl(drive, path, e["id"], e["depth"], workers=max(4, workers // 4))
        merged.update(sub)
        still.update(err2)
    return merged, still


def _infer_since_iso(old_index: dict, old_meta: Optional[dict], overlap_sec: int = 90) -> Optional[str]:
    meta_iso = (old_meta or {}).get("scanned_iso") or ""
    mods = [it.get("modifiedTime", "") for _, it in sc.iter_items(old_index) if it.get("modifiedTime")]
    candidates = [x for x in (meta_iso, max(mods) if mods else "") if x]
    if not candidates:
        return None
    try:
        parsed = dt.datetime.fromisoformat(max(candidates).replace("Z", "+00:00"))
        return (parsed - dt.timedelta(seconds=overlap_sec)).strftime("%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return None


def _safe_start_token(drive: Any) -> str:
    try:
        return str(drive.get_start_page_token() or "")
    except Exception:
        return ""


def _drop_subtree(index: dict, prefix_path: str) -> None:
    sub_prefix = prefix_path.rstrip("/") + "/"
    for k in [p for p in list(index.keys()) if p == prefix_path or p.startswith(sub_prefix)]:
        index.pop(k, None)


def _fetch_changes(
    drive: Any, since_iso: Optional[str], token: str, state: Optional[Dict[str, str]], cap: int
) -> Tuple[Optional[List[dict]], bool, bool]:
    """Return `(changed_list, use_cap, force_full)`."""
    if token and hasattr(drive, "list_changes"):
        try:
            changed, next_token = drive.list_changes(token)
            if state is not None:
                state["change_token"] = next_token
            sc.log(f"Drive Changes API: {len(changed)} biến động kể từ lần quét trước.")
            return (changed, False, len(changed) > cap * 4)
        except sc.DriveError as exc:
            sc.log(f"Mốc Changes không dùng được ({str(exc)[:120]}) → dự phòng dò theo thời gian.")
            if state is not None and hasattr(drive, "get_start_page_token"):
                state["change_token"] = _safe_start_token(drive)
    if not since_iso:
        return None, False, True
    sc.log(f"Đang dò biến động trên Drive từ mốc `{since_iso}Z`...")
    changed = drive.search(modified_after=since_iso, include_trashed=True, max_results=cap)
    over_cap = len(changed) >= cap or (len(changed) >= 100 and not any(c.get("modifiedTime") for c in changed))
    return changed, True, over_cap


def _resolve_affected_paths(
    drive: Any, old_index: dict, changed: List[dict], workers: int, *, ctx: Optional[VaultContext] = None
) -> List[str]:
    eff_ctx = ctx if ctx is not None else VaultContext.active()
    folder_paths, items_by_id = sc.build_id_map(old_index)
    folder_paths[eff_ctx.root_id] = eff_ctx.name
    affected: Set[str] = set()
    info_cache: Dict[str, dict] = _batch_info(drive, [c["id"] for c in changed if c.get("id")], workers=workers)

    def get_info(fid: str) -> dict:
        if fid not in info_cache:
            try:
                info_cache[fid] = drive.info(fid)
            except Exception:
                info_cache[fid] = {}
        return info_cache[fid]

    for ch in changed:
        fid = ch["id"]
        if fid in items_by_id:
            affected.add(items_by_id[fid][0])
        if fid in folder_paths:
            affected.add(folder_paths[fid])
        cur_parents = get_info(fid).get("parents") or []
        for _ in range(12):
            if not cur_parents:
                break
            matched = [pid for pid in cur_parents if pid in folder_paths]
            if matched:
                affected.update(folder_paths[pid] for pid in matched)
                break
            unknown = [pid for pid in cur_parents if pid not in info_cache]
            if unknown:
                info_cache.update(_batch_info(drive, unknown, workers=workers))
            cur_parents = [pp for pid in cur_parents for pp in (get_info(pid).get("parents") or [])]
    return sorted([p for p in affected if p in old_index], key=lambda p: p.count("/"))


def _apply_incremental_updates(
    drive: Any, old_index: dict, valid_affected: List[str], workers: int
) -> Tuple[dict, dict, int]:
    new_index = dict(old_index)
    errors: Dict[str, dict] = {}
    scanned_count = 0
    for p in valid_affected:
        if p not in new_index:
            continue
        fid = new_index[p]["id"]
        depth = new_index[p].get("depth", p.count("/"))
        old_subs = {it["id"]: it["name"] for it in new_index[p].get("items", []) if it.get("mimeType") == sc.FOLDER_MIME}
        try:
            clean = _clean_items(drive.ls(fid))
        except sc.DriveError as e:
            errors[p] = {"id": fid, "depth": depth, "error": str(e)}
            continue
        new_index[p] = {"id": fid, "depth": depth, "items": clean}
        scanned_count += 1
        new_subs = {it["id"]: it["name"] for it in clean if it.get("mimeType") == sc.FOLDER_MIME}
        for sf_id, old_nm in old_subs.items():
            if sf_id not in new_subs or new_subs[sf_id] != old_nm:
                _drop_subtree(new_index, f"{p}/{old_nm}")
        for sf_id, new_nm in new_subs.items():
            child_p = f"{p}/{new_nm}"
            if sf_id not in old_subs or old_subs[sf_id] != new_nm or child_p not in new_index:
                sub_fresh, sub_err = crawl(drive, child_p, sf_id, depth + 1, workers=min(16, workers))
                new_index.update(sub_fresh)
                errors.update(sub_err)
                scanned_count += len(sub_fresh)
    return new_index, errors, scanned_count


def incremental_crawl(
    drive: Any,
    old_index: dict,
    old_meta: Optional[dict],
    workers: int = 32,
    threshold_folders: int = 200,
    overlap_sec: int = 90,
    state: Optional[Dict[str, str]] = None,
    *,
    ctx: Optional[VaultContext] = None,
) -> Tuple[dict, dict, int, bool]:
    """Quét tăng cường những thư mục bị thay đổi sau lần quét trước."""
    eff_ctx = ctx if ctx is not None else VaultContext.active()
    since_iso = _infer_since_iso(old_index, old_meta, overlap_sec)
    token = str((old_meta or {}).get("drive_change_token") or "")
    if state is not None and hasattr(drive, "get_start_page_token") and not token:
        state["change_token"] = _safe_start_token(drive)
    if not old_index or (not since_iso and not token):
        fresh, errs = crawl(drive, eff_ctx.name, eff_ctx.root_id, 0, workers=workers)
        return fresh, errs, len(fresh), True

    changed, _, force_full = _fetch_changes(drive, since_iso, token, state, cap=500)
    if force_full:
        fresh, errs = crawl(drive, eff_ctx.name, eff_ctx.root_id, 0, workers=workers)
        return fresh, errs, len(fresh), True
    if not changed:
        return dict(old_index), {}, 0, False

    valid_affected = _resolve_affected_paths(drive, old_index, changed, workers=workers, ctx=eff_ctx)
    if not valid_affected:
        return dict(old_index), {}, 0, False
    if len(valid_affected) > threshold_folders:
        fresh, errs = crawl(drive, eff_ctx.name, eff_ctx.root_id, 0, workers=workers)
        return fresh, errs, len(fresh), True

    new_index, errors, scanned_count = _apply_incremental_updates(drive, old_index, valid_affected, workers=workers)
    return new_index, errors, scanned_count, False


def refresh_shortcut_cache(drive: Any, index: dict, workers: int = 32) -> int:
    cache_p = sc.shortcut_cache_path()
    cache = sc.read_json(cache_p, {}) or {}
    shortcuts = [(p, it) for p, it in sc.iter_items(index) if it.get("mimeType") == sc.SHORTCUT_MIME]
    todo = [(p, it) for p, it in shortcuts if cache.get(it["id"], {}).get("modifiedTime") != it.get("modifiedTime")]
    if not todo:
        return 0
    sc_infos = _batch_info(drive, [it["id"] for _, it in todo], workers=workers)
    target_ids = [tid for _, it in todo if (tid := (sc_infos.get(it["id"], {}).get("shortcutDetails") or {}).get("targetId", ""))]
    target_infos = _batch_info(drive, target_ids, workers=workers) if target_ids else {}

    for _, it in todo:
        sid = it["id"]
        info_opt = sc_infos.get(sid)
        if not info_opt:
            cache[sid] = {"modifiedTime": it.get("modifiedTime"), "error": "info_failed"}
            continue
        det = info_opt.get("shortcutDetails") or {}
        tid = det.get("targetId", "")
        rec: Dict[str, Any] = {"modifiedTime": it.get("modifiedTime"), "targetId": tid, "targetMimeType": det.get("targetMimeType", "")}
        if not tid:
            rec["targetStatus"] = "unknown"
        else:
            tinfo = target_infos.get(tid)
            if tinfo is None:
                try:
                    tinfo = drive.info(tid)
                except sc.DriveError as e:
                    msg = str(e)
                    rec["targetStatus"] = "broken" if ("404" in msg or "notFound" in msg or "File not found" in msg) else "error"
                    rec["error"] = msg[:200]
            if tinfo is not None:
                rec.update(
                    targetName=tinfo.get("name", ""),
                    targetSize=int(tinfo["size"]) if tinfo.get("size") else None,
                    targetTrashed=bool(tinfo.get("trashed")),
                    targetMime=tinfo.get("mimeType", ""),
                    targetStatus="trashed" if tinfo.get("trashed") else "ok",
                )
        cache[sid] = rec

    live_ids = {it["id"] for _, it in shortcuts}
    sc.write_json(cache_p, {k: v for k, v in cache.items() if k in live_ids}, indent=None)
    return len(todo)


def save_snapshot(index: dict, meta: dict) -> Path:
    snap = sc.snapshots_dir() / f"storage_index_{sc.now_stamp()}.json.gz"
    with gzip.open(snap, "wt", encoding="utf-8") as f:
        json.dump({"meta": meta, "folders": index}, f, ensure_ascii=False)
    return snap


def summarize(index: dict, branch: Optional[str] = None):
    n_folders = n_files = total = 0
    by_root: Dict[str, List[int]] = {}
    for path, it in sc.iter_items(index, branch):
        parts = path.split("/")
        root = parts[1] if len(parts) > 1 else (it["name"] if it["mimeType"] == sc.FOLDER_MIME else "(gốc)")
        st = by_root.setdefault(root, [0, 0, 0])
        if it["mimeType"] == sc.FOLDER_MIME:
            n_folders += 1
            st[0] += 1
        else:
            n_files += 1
            st[1] += 1
            sz = int(it.get("size") or 0)
            st[2] += sz
            total += sz
    return n_folders, n_files, total, by_root


def _execute_scan(
    drive: Any,
    args: argparse.Namespace,
    old_index: dict,
    old_meta: dict,
    scan_state: Dict[str, str],
    *,
    ctx: Optional[VaultContext] = None,
) -> Tuple[dict, dict, int, str, str]:
    eff_ctx = ctx if ctx is not None else VaultContext.active()
    inc_cfg = sc.load_config().get("incremental_scan", {})
    branch = sc.normalize_branch(args.nhanh)
    if args.tang_cuong and not args.toan_bo and not branch and args.do_sau == 0:
        new_index, errors, scanned_cnt, fell_back = incremental_crawl(
            drive,
            old_index,
            old_meta,
            workers=args.luong,
            threshold_folders=args.nguong_tang_cuong,
            overlap_sec=int(inc_cfg.get("lookback_overlap_seconds", 90)),
            state=scan_state,
            ctx=eff_ctx,
        )
        return new_index, errors, scanned_cnt, ("full" if fell_back else "incremental"), (branch or eff_ctx.name)

    if branch and branch != eff_ctx.name:
        start_id, start_depth, scan_mode = resolve_branch_id(drive, old_index, branch, ctx=eff_ctx), branch.count("/"), "branch"
    else:
        branch, start_id, start_depth, scan_mode = eff_ctx.name, eff_ctx.root_id, 0, "full"

    fresh, errors = crawl(drive, branch, start_id, start_depth, workers=args.luong, max_depth=args.do_sau)
    if errors:
        root_err = str((errors.get(branch) or {}).get("error") or "").lower()
        if not (not fresh and any(tok in root_err for tok in _FATAL_ROOT_TOKENS)):
            more, errors = retry_errors(drive, errors, args.luong)
            fresh.update(more)
    if branch == eff_ctx.name and args.do_sau == 0:
        new_index = fresh
    else:
        prefix = branch + "/"
        new_index = {k: v for k, v in old_index.items() if not (k == branch or k.startswith(prefix))}
        new_index.update(fresh)
    return new_index, errors, len(fresh), scan_mode, branch


def _build_arg_parser() -> argparse.ArgumentParser:
    inc_cfg = sc.load_config().get("incremental_scan", {})
    ap = argparse.ArgumentParser(description="Quét chỉ mục toàn kho dữ liệu (KAS v1.0).")
    ap.add_argument("--nhanh", help="Chỉ quét lại một nhánh con trong kho")
    ap.add_argument("--tang-cuong", action="store_true", help="Quét tăng cường chỉ các thư mục thay đổi")
    ap.add_argument("--toan-bo", action="store_true", help="Ép quét lại toàn bộ kho")
    ap.add_argument("--kem-shortcut", action="store_true", help="Làm mới bộ đệm đích shortcut")
    ap.add_argument("--nguong-tang-cuong", type=int, default=int(inc_cfg.get("full_scan_threshold_folders", 200)))
    ap.add_argument("--luong", type=int, default=int(inc_cfg.get("stream_concurrency", 32)))
    ap.add_argument("--do-sau", type=int, default=0)
    ap.add_argument("--khong-chup", action="store_true")
    ap.add_argument("--dau-ra")
    return ap


def main(argv: Optional[List[str]] = None) -> None:
    args = _build_arg_parser().parse_args(argv)
    eff_ctx = VaultContext.active()
    if not eff_ctx.root_id:
        raise SystemExit("Chưa chọn kho dữ liệu. Hãy dùng `kas vault add <tên_kho> --nguon <đường_dẫn>`.")

    drive = sc.create_drive()
    try:
        out_path = Path(args.dau_ra) if args.dau_ra else sc.index_path()
        meta_path = sc.data_dir() / "storage_index_meta.json"
        old_index = sc.load_index(out_path, required=False)
        old_meta = sc.read_json(meta_path, {}) or {}
        sc.log(sc.describe())

        t0 = time.time()
        scan_state: Dict[str, str] = {}
        if hasattr(drive, "get_start_page_token") and not (args.tang_cuong and not args.toan_bo and not args.nhanh and args.do_sau == 0):
            scan_state["change_token"] = _safe_start_token(drive)

        new_index, errors, scanned_cnt, scan_mode, eff_branch = _execute_scan(
            drive, args, old_index, old_meta, scan_state, ctx=eff_ctx
        )
        elapsed = time.time() - t0
        sc.save_index(new_index, out_path)
        sc.sync_known_ids_from_index(new_index)
        try:
            local_root = Path(drive.root) if hasattr(drive, "root") and isinstance(drive.root, (Path, str)) else None
            with sc.StorageDB() as db:
                enrich_index_metadata(new_index, db, local_root=local_root)
        except Exception:
            pass
        if (vc := sc.active_vault()) is not None:
            with contextlib.suppress(Exception):
                sc.get_vault_registry().update_vault(vc.slug, last_scan_utc=sc.now_utc_iso())
        nf, nfl, total, by_root = summarize(new_index)
        meta: Dict[str, Any] = {
            "root_name": eff_ctx.name, "root_id": eff_ctx.root_id, "vault_slug": eff_ctx.slug,
            "vault_mode": sc.effective_vault_mode(), "branch": eff_branch, "mode": scan_mode,
            "scanned_at": sc.now_stamp(), "scanned_iso": sc.now_utc_iso(), "folders_scanned": scanned_cnt,
            "errors": errors, "elapsed_sec": round(elapsed, 1),
            "totals": {"folders": nf, "files": nfl, "bytes": total},
        }
        if new_token := (scan_state.get("change_token") or old_meta.get("drive_change_token") or ""):
            meta["drive_change_token"] = new_token
        sc.write_json(meta_path, meta)
        if args.kem_shortcut:
            refresh_shortcut_cache(drive, new_index, workers=args.luong)
        snap = None if args.khong_chup else save_snapshot(new_index, meta)
        sc.log(f"\n=== KẾT QUẢ QUÉT ===\nChế độ: {scan_mode} | Thời gian: {elapsed:.1f}s | {sc.fmt_int(nf)} thư mục, {sc.fmt_int(nfl)} tệp, {sc.human_size(total)}")
        for root, (a, b, c) in sorted(by_root.items()):
            sc.log(f"  - {root}: {sc.fmt_int(a)} thư mục, {sc.fmt_int(b)} tệp, {sc.human_size(c)}")
        if snap:
            sc.log(f"Ảnh chụp: {snap}")
        if errors:
            sys.exit(2)
    finally:
        if hasattr(drive, "close"):
            with contextlib.suppress(Exception):
                drive.close()


if __name__ == "__main__":
    main()
