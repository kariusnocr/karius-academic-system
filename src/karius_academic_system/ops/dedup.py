#!/usr/bin/env python3
"""Rà soát trùng lặp (tái dùng cached SHA-256 từ SQLite), TongQuan trùng, shortcut & rác hệ thống — KAS."""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import re
import time
from collections import defaultdict
from typing import Any, Dict, List, Optional, Set, Tuple

from karius_academic_system import core as sc
from karius_academic_system.core.context import VaultContext
from karius_academic_system.ops._dedup_helpers import (
    build_dedup_report,
    download_and_hash_missing,
    eval_cached_shortcut,
    inspect_shortcut_live,
    load_cached_sha256,
    persist_computed_sha256,
)

_INIT_CFG = sc.load_config()
_Q_CFG = _INIT_CFG.get("quarantine_subfolders", {})
QUARANTINE = {
    "duplicate": _Q_CFG.get("duplicate", "[03] TỆP TRÙNG LẶP"),
    "duplicate_tongquan": _Q_CFG.get("duplicate_tongquan", "[01] TỔNG QUAN TRÙNG LẶP"),
    "broken_shortcut": _Q_CFG.get("broken_shortcut", "[01] SHORTCUT LỖI 404"),
    "redundant_shortcut": _Q_CFG.get("redundant_shortcut", "[02] SHORTCUT ĐÃ SAO CHÉP"),
    "system_junk": _Q_CFG.get("system_junk", "[06] RÁC HỆ THỐNG"),
}

_DEDUP_CFG = _INIT_CFG.get("dedup", {})
EXCLUDE_MARKERS = tuple(_DEDUP_CFG.get("exclude_markers", (
    "[A] STORAGE/[99] KIỂM TRA", "/[00] TỔNG QUAN", ".obsidian", "MÃ NGUỒN PYTHON", "DỰ ÁN SỐ HÓA",
    "[00] TỔNG QUAN/[03] QUẢN LÝ",
)))
DEFAULT_MIN_SUSPECT = int(_DEDUP_CFG.get("min_suspect_bytes", 1024 * 1024))

EXACT_COPY_RE = re.compile(
    r"(,?\s*(?<!phien )(?:ban)\s*\d{1,3}$)|(\(\d{1,3}\)$)|(^copy of\s+)|(\s+copy$)|(^ban sao cua\s+)|(\s*-\s*copy$)",
    re.I,
)
VERSION_MARKER_RE = re.compile(r",?\s*(?:phien ban)\s*(\d{1,3})\s*$", re.I)
PART_MARKER_RE = re.compile(
    r"\b(phan|tap|quyen|chuong|buoi|bai|so|part|vol(?:ume)?|chap(?:ter)?|ep(?:isode)?)\s*(\d+)\b",
    re.I,
)


def excluded(path: str) -> bool:
    return sc.is_quarantine_path(path) or any(m in path for m in EXCLUDE_MARKERS)


def _strip_ascii(text: str) -> str:
    return sc.strip_accents(sc.nfc(text)).lower().strip()


def extract_part_sig(name: str, mime: str = "") -> Tuple[Tuple[str, int], ...]:
    base, _ = sc.split_ext(name, mime)
    return tuple((m.group(1), int(m.group(2))) for m in PART_MARKER_RE.finditer(_strip_ascii(base)))


def has_version_marker(name: str, mime: str = "") -> bool:
    return bool(VERSION_MARKER_RE.search(_strip_ascii(sc.split_ext(name, mime)[0])))


def has_copy_marker(name: str, mime: str = "") -> bool:
    return bool(EXACT_COPY_RE.search(_strip_ascii(sc.split_ext(name, mime)[0])))


def norm_key(name: str, mime: str = "", strip_version: bool = False) -> Tuple[str, str]:
    base, ext = sc.split_ext(name, mime)
    b, prev = _strip_ascii(base), None
    while prev != b:
        prev = b
        b = EXACT_COPY_RE.sub("", b).strip(" ,-_")
        if strip_version:
            b = VERSION_MARKER_RE.sub("", b).strip(" ,-_")
    return re.sub(r"[^a-z0-9]+", "", b), ext.lower()


def pick_original(group: List[Tuple[str, dict]]) -> Tuple[str, dict]:
    """Giữ bản: không có dấu hiệu bản sao/phiên bản phụ > sửa đổi sớm nhất > đường dẫn nông nhất > tên ngắn nhất."""
    return sorted(
        group,
        key=lambda x: (
            has_copy_marker(x[1]["name"], x[1].get("mimeType", "")),
            has_version_marker(x[1]["name"], x[1].get("mimeType", "")),
            x[1].get("modifiedTime", "9999"),
            x[0].count("/"),
            len(x[1]["name"]),
            x[1]["id"],
        ),
    )[0]


def _uniform_parts(group: List[Tuple[str, dict]]) -> bool:
    return len({extract_part_sig(it["name"], it.get("mimeType", "")) for _, it in group}) <= 1


def _partition_size_bucket(
    size: int, items: List[Tuple[str, dict]], min_suspect: int
) -> Tuple[List[dict], List[dict], List[dict]]:
    certain: List[dict] = []
    version_dups: List[dict] = []
    suspect: List[dict] = []
    by_key: Dict[Tuple[str, str], List[Tuple[str, dict]]] = defaultdict(list)
    for p, it in items:
        by_key[norm_key(it["name"], it["mimeType"], strip_version=False)].append((p, it))
    leftovers: List[Tuple[str, dict]] = []
    for key, grp in by_key.items():
        if len(grp) > 1 and key[0] and _uniform_parts(grp):
            keep = pick_original(grp)
            certain.append({"size": size, "kind": "duplicate", "keep": keep, "extra": [g for g in grp if g is not keep]})
        else:
            leftovers.extend(grp)

    still_left: List[Tuple[str, dict]] = []
    if len(leftovers) > 1:
        by_ver: Dict[Tuple[str, str], List[Tuple[str, dict]]] = defaultdict(list)
        for p, it in leftovers:
            by_ver[norm_key(it["name"], it["mimeType"], strip_version=True)].append((p, it))
        for key, grp in by_ver.items():
            if len(grp) > 1 and key[0] and any(has_version_marker(it["name"], it["mimeType"]) for _, it in grp) and _uniform_parts(grp):
                keep = pick_original(grp)
                version_dups.append({"size": size, "kind": "version_duplicate", "keep": keep, "extra": [g for g in grp if g is not keep]})
            else:
                still_left.extend(grp)

    if size >= min_suspect and len(still_left) > 1:
        by_ext: Dict[str, List[Tuple[str, dict]]] = defaultdict(list)
        for p, it in still_left:
            by_ext[norm_key(it["name"], it["mimeType"])[1]].append((p, it))
        suspect.extend({"size": size, "items": grp} for grp in by_ext.values() if len(grp) > 1)
    return certain, version_dups, suspect


def find_duplicates(index: dict, branch: Optional[str] = None, min_suspect: int = DEFAULT_MIN_SUSPECT):
    """Trả về `(certain, version_dups, suspect)`."""
    by_size: Dict[int, List[Tuple[str, dict]]] = defaultdict(list)
    for path, it in sc.iter_items(index, branch):
        if it["mimeType"] == sc.FOLDER_MIME or it["mimeType"] in sc.GOOGLE_NATIVE_MIMES or excluded(path):
            continue
        size = int(it.get("size") or 0)
        if size > 0:
            by_size[size].append((path, it))

    certain: List[dict] = []
    version_dups: List[dict] = []
    suspect: List[dict] = []
    for size, items in by_size.items():
        if len(items) < 2:
            continue
        c_b, v_b, s_b = _partition_size_bucket(size, items, min_suspect)
        certain.extend(c_b)
        version_dups.extend(v_b)
        suspect.extend(s_b)

    certain.sort(key=lambda g: -int(g["size"]) * len(g["extra"]))
    version_dups.sort(key=lambda g: -int(g["size"]) * len(g["extra"]))
    suspect.sort(key=lambda g: -int(g["size"]))
    return certain, version_dups, suspect


def find_duplicate_tongquan(index: dict, branch: Optional[str] = None) -> List[dict]:
    """Tìm các thư mục `[00] TỔNG QUAN` có >1 tệp `TongQuan.md` cùng kích thước."""
    groups: List[dict] = []
    prefix = (branch.rstrip("/") + "/") if branch else ""
    for path, data in sorted(index.items()):
        if (branch and not (path == branch or path.startswith(prefix))) or sc.is_quarantine_path(path) or ".obsidian" in path or "[03] QUẢN LÝ" in path or not path.endswith("/" + sc.TONG_QUAN_FOLDER):
            continue
        tqs = [it for it in data.get("items", []) if it.get("mimeType") != sc.FOLDER_MIME and it.get("name") == "TongQuan.md"]
        if len(tqs) < 2:
            continue
        by_sz: Dict[int, List[Tuple[str, dict]]] = defaultdict(list)
        for it in tqs:
            by_sz[int(it.get("size") or 0)].append((path, it))
        for sz, grp in by_sz.items():
            if len(grp) > 1:
                keep = pick_original(grp)
                groups.append({"size": sz, "kind": "duplicate_tongquan", "keep": keep, "extra": [g for g in grp if g is not keep]})
    return groups


def _evaluate_hashed_group(
    g: dict, hashes: Dict[str, Optional[str]], require_verified: bool
) -> Tuple[Optional[dict], Optional[dict]]:
    _, kit = g["keep"]
    keep_hash = hashes.get(kit["id"])
    if not keep_hash:
        return (g, None) if not require_verified else (None, {"group": g, "reason": "loi_tai_ban_giu"})
    matched_extra, mismatched = [], []
    for ep, eit in g["extra"]:
        ehash = hashes.get(eit["id"])
        if ehash == keep_hash or (ehash is None and not require_verified):
            matched_extra.append((ep, eit))
        elif ehash is None:
            mismatched.append((ep, eit, "loi_tai_ban_phu"))
        else:
            mismatched.append((ep, eit, f"khac_sha256 ({ehash[:12]} != {keep_hash[:12]})"))
    verified = {**g, "extra": matched_extra, "sha256": keep_hash} if matched_extra else None
    rej = {"group": g, "reason": "khac_noi_dung_hoac_loi", "items": mismatched} if mismatched else None
    return verified, rej


def verify_groups_sha256(
    groups: List[dict],
    drive: Optional[sc.DriveProtocol] = None,
    max_mb: float = 50.0,
    workers: int = 12,
    require_verified: bool = True,
    *,
    db: Optional[sc.StorageDB] = None,
    ctx: Optional[VaultContext] = None,
) -> Tuple[List[dict], List[dict]]:
    """Xác minh SHA-256 trước khi cách ly, tái dùng cache `documents.sha256` từ SQLite khi mtime/size không đổi."""
    if not groups:
        return [], []
    max_bytes = int(max_mb * 1024 * 1024)
    to_hash: Dict[str, Tuple[str, dict]] = {}
    verified_groups: List[dict] = []
    rejected: List[dict] = []
    eligible: List[dict] = []

    for g in groups:
        if g["size"] <= 0 or g["size"] > max_bytes:
            (verified_groups.append(g) if not require_verified else rejected.append({"group": g, "reason": f"vuot_gioi_han_{max_mb}MB"}))
            continue
        eligible.append(g)
        kp, kit = g["keep"]
        to_hash[kit["id"]] = (kp, kit)
        for ep, eit in g["extra"]:
            to_hash[eit["id"]] = (ep, eit)

    if not eligible:
        return verified_groups, rejected

    cached = load_cached_sha256(to_hash, db=db, ctx=ctx)
    missing = {fid: pair for fid, pair in to_hash.items() if fid not in cached}
    hashes: Dict[str, Optional[str]] = dict(cached)
    if missing:
        eff_drive = drive or sc.create_drive(retries=4)
        fresh = download_and_hash_missing(missing, eff_drive, workers=workers)
        hashes.update(fresh)
        persist_computed_sha256(missing, fresh, db=db, ctx=ctx)

    for g in eligible:
        ver, rej = _evaluate_hashed_group(g, hashes, require_verified)
        if ver is not None:
            verified_groups.append(ver)
        if rej is not None:
            rejected.append(rej)
    return verified_groups, rejected


def find_shortcuts(index: dict, branch: Optional[str] = None) -> List[Tuple[str, dict]]:
    return [(p, it) for p, it in sc.iter_items(index, branch) if it["mimeType"] == sc.SHORTCUT_MIME and not sc.is_quarantine_path(p)]


def check_shortcuts(
    shortcuts: List[Tuple[str, dict]], index: dict, workers: int = 12, drive: Optional[sc.DriveProtocol] = None
):
    """Kiểm tra đích shortcut, tận dụng `shortcut_cache.json` theo `modifiedTime` và `stream_info`."""
    drive = drive or sc.create_drive(retries=3)
    cache_p = sc.shortcut_cache_path()
    cache = sc.read_json(cache_p, {}) or {}
    real_ids = {it["id"] for _, it in sc.iter_items(index) if it["mimeType"] != sc.SHORTCUT_MIME}
    real_names: Dict[Tuple[str, Any], Set[str]] = defaultdict(set)
    for _, it in sc.iter_items(index):
        if it["mimeType"] not in (sc.SHORTCUT_MIME, sc.FOLDER_MIME):
            real_names[(norm_key(it["name"], it["mimeType"])[0], it.get("size"))].add(it["id"])

    cached_results: Dict[str, Any] = {}
    need_fetch: List[Tuple[str, dict]] = []
    for pair in shortcuts:
        _, it = pair
        c_entry = cache.get(it["id"])
        res = eval_cached_shortcut(pair, c_entry, real_ids, real_names, norm_key) if (c_entry and c_entry.get("modifiedTime") == it.get("modifiedTime")) else None
        if res is not None:
            cached_results[it["id"]] = res
        else:
            need_fetch.append(pair)

    sc.log(f"Shortcut: {len(cached_results)} lấy từ cache | {len(need_fetch)} cần hỏi Drive")
    sc_info_pre = drive.stream_info([it["id"] for _, it in need_fetch], concurrency=max(16, workers)) if (need_fetch and hasattr(drive, "stream_info")) else {}
    ext_tids = [tid for _, it in need_fetch if (tid := (sc_info_pre.get(it["id"], {}).get("shortcutDetails") or {}).get("targetId", "")) and tid not in real_ids]
    target_info_pre = drive.stream_info(ext_tids, concurrency=max(16, workers)) if (ext_tids and hasattr(drive, "stream_info")) else {}

    fetched_results: Dict[str, Any] = {}
    if need_fetch:
        with cf.ThreadPoolExecutor(max_workers=workers) as pool:
            for pair, st, tid, note, rec in pool.map(
                lambda p: inspect_shortcut_live(p, drive, sc_info_pre, target_info_pre, real_ids, real_names, norm_key),
                need_fetch,
            ):
                fetched_results[pair[1]["id"]] = (pair, st, tid, note)
                if rec is not None:
                    cache[pair[1]["id"]] = rec
        sc.write_json(cache_p, cache, indent=None)

    return [cached_results[it["id"]] if it["id"] in cached_results else fetched_results[it["id"]] for _, it in shortcuts]


def find_empty_folders_detailed(
    index: dict, branch: Optional[str] = None, *, ctx: Optional[VaultContext] = None
) -> List[Tuple[str, str, bool]]:
    root_name = (ctx if ctx is not None else VaultContext.active()).name
    empty_set: Set[str] = set()
    results: List[Tuple[str, str, bool]] = []
    prefix = (branch.rstrip("/") + "/") if branch else ""
    for path in sorted(index.keys(), key=lambda p: (-p.count("/"), p)):
        if path == root_name or excluded(path + "/"):
            continue
        data = index[path]
        items = [it for it in data.get("items", []) if it.get("name") != sc.TONG_QUAN_FOLDER]
        if any(it.get("mimeType") != sc.FOLDER_MIME for it in items):
            continue
        subfolders = [it for it in items if it.get("mimeType") == sc.FOLDER_MIME]
        if not subfolders or all(f"{path}/{sf['name']}" in empty_set for sf in subfolders):
            empty_set.add(path)
            if not branch or path == branch or path.startswith(prefix):
                results.append((path, data.get("id", ""), bool(subfolders)))
    return sorted(results, key=lambda x: x[0])


def find_empty_folders(index: dict, branch: Optional[str] = None) -> List[Tuple[str, str]]:
    return [(p, fid) for p, fid, _ in find_empty_folders_detailed(index, branch)]


def quarantine_moves(
    certain: List[dict],
    version_dups: Optional[List[dict]] = None,
    dup_tongquan: Optional[List[dict]] = None,
    sc_results=None,
) -> List[dict]:
    moves: List[dict] = []
    for grp_list, kind in ((certain or [], "duplicate"), (version_dups or [], "duplicate"), (dup_tongquan or [], "duplicate_tongquan")):
        for g in grp_list:
            for p, it in g["extra"]:
                rec = {"id": it["id"], "name": it["name"], "from_path": p, "kind": kind, "subkind": g.get("kind", kind), "keep_id": g["keep"][1]["id"], "keep_path": g["keep"][0]}
                if g.get("sha256"):
                    rec["sha256"] = g["sha256"]
                moves.append(rec)
    for (p, it), status, tid, note in sc_results or []:
        if status == "broken":
            moves.append({"id": it["id"], "name": it["name"], "from_path": p, "kind": "broken_shortcut", "note": note})
        elif status == "redundant":
            moves.append({"id": it["id"], "name": it["name"], "from_path": p, "kind": "redundant_shortcut", "note": note, "target_id": tid})
    return moves


def check_capabilities(moves: List[dict], drive: Optional[sc.DriveProtocol] = None, workers: int = 12) -> Tuple[List[dict], List[dict]]:
    if not moves:
        return [], []
    drive = drive or sc.create_drive(retries=3)
    allowed, blocked = [], []
    caps_map = drive.stream_capabilities([m["id"] for m in moves], "canMoveItemOutOfDrive,canEdit", concurrency=max(16, workers)) if hasattr(drive, "stream_capabilities") else {}

    def one(m: dict):
        caps = caps_map.get(m["id"])
        if caps is None:
            try:
                caps = drive.capabilities(m["id"], "canMoveItemOutOfDrive,canEdit")
            except sc.DriveError as e:
                return m, True, f"skip_check:{str(e)[:80]}"
        if caps and caps.get("canMoveItemOutOfDrive") is False:
            return m, False, "canMoveItemOutOfDrive=False (khác chủ sở hữu/thiếu quyền)"
        if caps and "canMoveItemOutOfDrive" not in caps and caps.get("canEdit") is False:
            return m, False, "canEdit=False"
        return m, True, ""

    with cf.ThreadPoolExecutor(max_workers=min(workers, len(moves))) as pool:
        for m, ok, note in pool.map(one, moves):
            (allowed.append(m) if ok else blocked.append({**m, "permission_error": note}))
    return allowed, blocked


def _resolve_quarantine_destinations(
    drive: sc.DriveProtocol, kinds_needed: Set[str], *, ctx: Optional[VaultContext] = None
) -> Dict[str, str]:
    eff_ctx = ctx if ctx is not None else VaultContext.active()
    kiem_tra = sc.quarantine_root_id() or (drive.ensure_folder(sc.QUARANTINE_FOLDER, eff_ctx.root_id) if eff_ctx.root_id else "")
    dest: Dict[str, str] = {}
    for k in ("duplicate", "broken_shortcut", "redundant_shortcut", "system_junk"):
        if k in kinds_needed or (k == "duplicate" and "duplicate_tongquan" in kinds_needed):
            dest[k] = drive.ensure_folder(QUARANTINE[k], kiem_tra)
    if "duplicate_tongquan" in kinds_needed:
        dest["duplicate_tongquan"] = drive.ensure_folder(QUARANTINE["duplicate_tongquan"], dest["duplicate"])
    return dest


def _record_quarantine_results(
    moved_ids: Set[str],
    allowed: List[dict],
    undo_actions: List[sc.UndoAction],
    index: dict,
    ctx: Optional[VaultContext],
) -> None:
    if undo_actions:
        try:
            eff_ctx = ctx if ctx is not None else VaultContext.active()
            with eff_ctx.ensure_db() as db:
                db.record_undo_batch(kind="quarantine", actions=undo_actions, description=f"Cách ly {len(undo_actions)} mục vào {sc.KIEM_TRA_FOLDER}")
                for fid in moved_ids:
                    db.delete_item_delta(fid)
        except Exception:
            pass
    if moved_ids:
        for fp in {m["from_path"] for m in allowed if m["id"] in moved_ids}:
            if fp in index and isinstance(index[fp].get("items"), list):
                index[fp]["items"] = [it for it in index[fp]["items"] if it.get("id") not in moved_ids]
        sc.save_index(index)


def execute_moves(
    moves: List[dict],
    index: dict,
    workers: int = 8,
    drive: Optional[sc.DriveProtocol] = None,
    *,
    ctx: Optional[VaultContext] = None,
) -> List[dict]:
    """Thực thi cách ly bản trùng, ghi SQLite Undo Journal và cập nhật O(1) SQLite delta."""
    drive = drive or sc.create_drive()
    log_path = sc.data_dir() / "quarantine_log.json"
    qlog = sc.read_json(log_path, []) or []
    done_ids = {e["id"] for e in qlog if not e.get("restored")}
    pending = [m for m in moves if m["id"] not in done_ids]
    if not pending:
        return []

    allowed, blocked = check_capabilities(pending, drive=drive, workers=max(8, workers))
    if blocked:
        sc.write_json(sc.data_dir() / "quarantine_permissions_blocked.json", blocked)
    if not allowed:
        return blocked

    dest = _resolve_quarantine_destinations(drive, {m["kind"] for m in allowed}, ctx=ctx)
    by_id = {m["id"]: m for m in allowed}
    moved_ids: Set[str] = set()
    undo_actions: List[sc.UndoAction] = []
    for fid, success, err in drive.batch_move([(m["id"], dest[m["kind"]]) for m in allowed], workers=workers):
        m = by_id[fid]
        if success:
            moved_ids.add(fid)
            from_id = m.get("from_parent_id") or index.get(m["from_path"], {}).get("id") or ""
            qlog.append({**m, "from_id": from_id, "to_id": dest[m["kind"]], "ts": int(time.time())})
            undo_actions.append(
                sc.UndoAction(
                    op="quarantine_move", item_id=fid, old_name=m["name"], new_name=m["name"],
                    old_parent_id=from_id, new_parent_id=dest[m["kind"]], path=m.get("from_path", ""),
                    extra={"kind": m["kind"], "subkind": m.get("subkind", m["kind"])},
                )
            )
        elif "403" in err or "insufficientFilePermissions" in err or "cannotMove" in err:
            blocked.append({**m, "permission_error": f"KHONG_CO_QUYEN: {err[:160]}"})
    sc.write_json(log_path, qlog)
    _record_quarantine_results(moved_ids, allowed, undo_actions, index, ctx)
    return blocked


def undo_moves(assume_yes: bool, drive: Optional[sc.DriveProtocol] = None) -> None:
    log_path = sc.data_dir() / "quarantine_log.json"
    qlog = sc.read_json(log_path, []) or []
    todo = [e for e in qlog if not e.get("restored") and e.get("from_id")]
    if not todo or not sc.confirm(f"Đưa {len(todo)} mục về vị trí cũ?", assume_yes):
        return
    drive = drive or sc.create_drive()
    by_id = {e["id"]: e for e in todo}
    now_ts, done = int(time.time()), 0
    for fid, success, _ in drive.batch_move([(e["id"], e["from_id"]) for e in todo], workers=8):
        if success:
            by_id[fid]["restored"] = now_ts
            done += 1
    sc.write_json(log_path, qlog)
    sc.log(f"Đã hoàn tác {done}/{len(todo)} mục.")


def short(p: str, *, ctx: Optional[VaultContext] = None) -> str:
    root_name = (ctx if ctx is not None else VaultContext.active()).name
    return p.replace(root_name + "/", "")


def build_report(
    branch: Optional[str],
    certain: List[dict],
    version_dups: List[dict],
    dup_tongquan: List[dict],
    suspect: List[dict],
    shortcuts: List[Tuple[str, dict]],
    sc_results: Any,
    empty: List[Tuple[str, str, bool]],
    blocked: Optional[List[dict]] = None,
) -> str:
    return build_dedup_report(branch, certain, version_dups, dup_tongquan, suspect, shortcuts, sc_results, empty, short, blocked)


def find_system_junk(index: dict, branch: Optional[str] = None) -> List[dict]:
    junk: List[dict] = []
    junk_files = {".ds_store", "thumbs.db", "desktop.ini"}
    prefix = branch.rstrip("/") + "/" if branch else ""
    for path, data in sorted(index.items()):
        if (branch and not (path == branch or path.startswith(prefix))) or sc.is_quarantine_path(path) or sc.is_in_danh_sach_tree(path):
            continue
        for it in data.get("items", []):
            name, mime = sc.nfc(it.get("name", "")).strip(), it.get("mimeType", "")
            body = re.sub(r"^\[\d{1,3}\]\s*", "", name).strip()
            if mime == sc.FOLDER_MIME and body.upper() in {"MACOSX", "__MACOSX"}:
                junk.append({"kind": "system_junk", "subkind": "macosx_folder", "id": it["id"], "name": name, "from_path": path, "from_parent_id": data.get("id", ""), "note": "Thư mục rác macOS"})
            elif mime != sc.FOLDER_MIME and name.lower() in junk_files:
                junk.append({"kind": "system_junk", "subkind": "os_junk_file", "id": it["id"], "name": name, "from_path": path, "from_parent_id": data.get("id", ""), "note": "Tệp rác hệ điều hành"})
    return junk


def main(argv: Optional[List[str]] = None) -> None:
    ap = argparse.ArgumentParser(description="Rà soát trùng lặp, rác hệ thống và shortcut hỏng — KAS.")
    ap.add_argument("--nhanh")
    ap.add_argument("--kiem-tra-shortcut", action="store_true")
    ap.add_argument("--gom-phien-ban", action="store_true")
    ap.add_argument("--gom-tong-quan-trung", action="store_true")
    ap.add_argument("--don-rac-he-thong", action="store_true")
    ap.add_argument("--xac-minh-noi-dung", action="store_true")
    ap.add_argument("--toi-da-hash-mb", type=float, default=50.0)
    ap.add_argument("--chi-trung-lap", action="store_true")
    ap.add_argument("--thuc-thi", action="store_true")
    ap.add_argument("--hoan-tac", action="store_true")
    ap.add_argument("--dong-y", action="store_true")
    ap.add_argument("--tai-len", action="store_true")
    ap.add_argument("--luong", type=int, default=12)
    args = ap.parse_args(argv)
    if args.hoan_tac:
        undo_moves(args.dong_y)
        return
    index = sc.load_index()
    root_name = VaultContext.active().name
    branch = sc.normalize_branch(args.nhanh)
    branch = None if branch == root_name else branch
    certain, version_dups, suspect = find_duplicates(index, branch)
    dup_tongquan = find_duplicate_tongquan(index, branch)
    shortcuts = find_shortcuts(index, branch)
    system_junk = find_system_junk(index, branch)
    sc_results = check_shortcuts(shortcuts, index, workers=args.luong) if (args.kiem_tra_shortcut and shortcuts) else None

    active_certain, active_ver, active_tq = certain, (version_dups if args.gom_phien_ban else []), (dup_tongquan if args.gom_tong_quan_trung else [])
    if args.xac_minh_noi_dung:
        drive = sc.create_drive()
        if active_ver:
            active_ver, _ = verify_groups_sha256(active_ver, drive=drive, max_mb=args.toi_da_hash_mb, workers=args.luong, require_verified=True)
        if active_certain:
            active_certain, _ = verify_groups_sha256(active_certain, drive=drive, max_mb=args.toi_da_hash_mb, workers=args.luong, require_verified=False)
        if active_tq:
            active_tq, _ = verify_groups_sha256(active_tq, drive=drive, max_mb=5.0, workers=min(16, max(8, args.luong)), require_verified=True)

    empty = find_empty_folders_detailed(index, branch)
    moves = quarantine_moves(active_certain, version_dups=active_ver, dup_tongquan=active_tq, sc_results=None if args.chi_trung_lap else sc_results)
    if args.don_rac_he_thong and system_junk:
        moves.extend(system_junk)

    md = sc.reports_dir() / f"Báo Cáo Rà Soát Trùng Lặp - Storage, {sc.today_vn()}.md"
    md.write_text(build_report(branch, certain, version_dups, dup_tongquan, suspect, shortcuts, sc_results, empty), encoding="utf-8")
    sc.write_json(sc.data_dir() / "planned_quarantine.json", moves)
    if args.tai_len:
        sc.publish_file(sc.create_drive(), md, sc.nhat_ki_id())
    if args.thuc_thi and moves and sc.confirm(f"Di chuyển {len(moves)} mục vào {sc.QUARANTINE_FOLDER}?", args.dong_y):
        execute_moves(moves, index, workers=min(10, args.luong))


if __name__ == "__main__":
    main()
