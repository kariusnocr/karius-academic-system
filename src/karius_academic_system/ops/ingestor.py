#!/usr/bin/env python3
"""Tiếp nhận, phân loại (Smart Rules + Naming Taxonomy), chống trùng lặp & nhập dữ liệu mới — KAS."""

from __future__ import annotations

import argparse
import re
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from karius_academic_system import core as sc
from karius_academic_system.core.context import VaultContext
from karius_academic_system.core.naming import (
    infer_category_taxonomy,
    is_tech_exception,
    next_available_stt,
    normalize_catalog_segment,
    safe_fix_name,
    split_ext,
    title_case_vn,
)
from karius_academic_system.ops import smart_rules

_INGEST_VN_PHRASES = [
    (re.compile(r"\bBenh\s+Hen\s+Suyen\b", re.I), "Bệnh Hen Suyễn"),
    (re.compile(r"\bTieng\s+Viet\b", re.I), "Tiếng Việt"),
    (re.compile(r"\bY\s+Hoc\b", re.I), "Y Học"),
    (re.compile(r"\bSuc\s+Khoe\b", re.I), "Sức Khoẻ"),
    (re.compile(r"\bGiai\s+Phau\b", re.I), "Giải Phẫu"),
    (re.compile(r"\bBenh\s+Hoc\b", re.I), "Bệnh Học"),
    (re.compile(r"\bLam\s+Sang\b", re.I), "Lâm Sàng"),
    (re.compile(r"\bNoi\s+Khoa\b", re.I), "Nội Khoa"),
    (re.compile(r"\bNgoai\s+Khoa\b", re.I), "Ngoại Khoa"),
]

_NOISE_SITE_RE = re.compile(
    r"(?:\s*[-–]\s*)?(?:\(\s*)?\b(?:Dantocking\.com|Dantocking|thuvienPDF\.com|Epub\.vn|Nottram\.edu\.vn|z-lib\.org|z-library|libgen\.li|Google\s+Drive)\b(?:\s*\))?",
    re.I,
)


def _norm_key_for_dedup(name: str, mime: str = "") -> Tuple[str, str]:
    base, ext = split_ext(name, mime)
    b = re.sub(r"^(\d{2,4}_)?\d{6}_", "", re.sub(r"^\[\d{1,3}\]\s*", "", sc.strip_accents(sc.nfc(base)).lower().strip()))
    return re.sub(r"[^a-z0-9]+", "", b), f"{re.sub(r'[^a-z0-9]+', '', b.split(' - ', 1)[0].strip())}|{ext.lower()}"


def build_repo_dedup_lookup(index: dict) -> Tuple[Dict[Tuple[str, int], Tuple[str, dict]], Dict[Tuple[str, int], Tuple[str, dict]]]:
    """Xây 2 bảng tra cứu trùng lặp O(1) `(norm_full, size)` và `(norm_main|ext, size)` trên kho hoạt động."""
    by_full: Dict[Tuple[str, int], Tuple[str, dict]] = {}
    by_main: Dict[Tuple[str, int], Tuple[str, dict]] = {}
    for path, it in sc.iter_items(index):
        mime = it.get("mimeType", "")
        sz = int(it.get("size") or 0)
        if sz <= 0 or sc.is_quarantine_path(path) or sc.is_in_tong_quan(path) or mime == sc.FOLDER_MIME or mime in sc.GOOGLE_NATIVE_MIMES:
            continue
        kf, km = _norm_key_for_dedup(it.get("name", ""), mime)
        if kf:
            by_full.setdefault((kf, sz), (path, it))
        if km and not km.startswith("|"):
            by_main.setdefault((km, sz), (path, it))
    return by_full, by_main


def check_duplicate_in_repo(
    name: str,
    mime: str,
    size: Optional[int],
    by_full: Dict[Tuple[str, int], Tuple[str, dict]],
    by_main: Dict[Tuple[str, int], Tuple[str, dict]],
) -> Optional[Tuple[str, dict]]:
    sz = int(size or 0)
    if sz <= 0 or mime == sc.FOLDER_MIME or mime in sc.GOOGLE_NATIVE_MIMES:
        return None
    kf, km = _norm_key_for_dedup(name, mime)
    return by_full.get((kf, sz)) or by_main.get((km, sz))


def _dup_rec(src_id: str, src_name: str, size: Optional[int], match: Tuple[str, dict], from_sc: str = "") -> Dict[str, Any]:
    return {
        "source_id": src_id,
        "source_name": src_name,
        "size": size,
        "existing_path": match[0],
        "existing_name": match[1]["name"],
        "existing_id": match[1]["id"],
        "from_shortcut": from_sc,
    }


def _vault_root_for_index(index: dict, *, ctx: Optional[VaultContext] = None) -> str:
    root_name = (ctx if ctx is not None else VaultContext.active()).name
    if root_name and root_name in index:
        return root_name
    return next((k for k, m in index.items() if isinstance(m, dict) and m.get("depth", k.count("/")) == 0), root_name or "KAS VAULT")


def _match_route_in_index(route: str, rname: str, index: dict) -> str:
    cand = route if route.startswith(rname) else f"{rname}/{route.lstrip('/')}"
    if cand in index:
        return cand
    tbody = re.sub(r"^\[\d{2,3}\]\s*", "", sc.strip_accents(cand.split("/")[-1]).upper())
    hit = next(
        (p for p in index if not sc.is_quarantine_path(p) and not sc.is_in_tong_quan(p) and tbody and tbody in sc.strip_accents(p.split("/")[-1]).upper()),
        None,
    )
    return hit or cand


def auto_classify_destination(name: str, context_hint: str, mime: str, index: dict, explicit_dest: Optional[str] = None) -> str:
    """Xác định nhánh đích thông qua `ops.smart_rules` + `core.naming.infer_category_taxonomy`."""
    if explicit_dest and (norm := sc.normalize_branch(explicit_dest)):
        return norm
    rname = _vault_root_for_index(index)
    _, ext = split_ext(name, mime)
    ext = ext.lower()
    if (ext in {"mp3", "flac", "wav", "m4a", "aac", "ogg"} or mime.startswith("audio/")) and f"{rname}/[05] SƯU TẦM/[04] ÂM NHẠC" in index:
        return f"{rname}/[05] SƯU TẦM/[04] ÂM NHẠC"

    combined = sc.strip_accents(sc.nfc(f"{context_hint} {name}")).lower()
    for kw, targets in (sc.load_config().get("topic_routes") or {}).items():
        if sc.strip_accents(kw).lower() in combined and targets:
            fulls = [r if r.startswith(rname) else f"{rname}/{r.lstrip('/')}" for r in targets]
            return next((f for f in fulls if f in index), fulls[0])

    # 1. Delegate routing to Smart Automation Rules Engine
    try:
        ev = smart_rules.evaluate_file(name, text=context_hint)
        smart_route = str((ev.get("plan") or {}).get("route_folder") or "").strip()
        if smart_route:
            return _match_route_in_index(smart_route, rname, index)
    except Exception:
        pass

    # 2. Canonical taxonomy fallback from `core.naming`
    tax = infer_category_taxonomy(context_hint or "", text_hint=name)
    if tax.get("default_route"):
        return _match_route_in_index(str(tax["default_route"]), rname, index)

    cand = f"{rname}/[05] SƯU TẦM/[01] SÁCH" if ext in {"pdf", "epub", "mobi", "azw3", "djvu", "prc"} else f"{rname}/[05] SƯU TẦM/[02] TÀI LIỆU"
    return cand if (cand in index or sc.effective_vault_mode() != "general") else rname


def _folder_context_label(dest_path: str, *, ctx: Optional[VaultContext] = None) -> str:
    root_name = (ctx if ctx is not None else VaultContext.active()).name
    if not dest_path or dest_path == root_name:
        return normalize_catalog_segment(root_name) or "Kho Dữ Liệu"
    segs = [s for s in dest_path.split("/") if s and s != sc.TONG_QUAN_FOLDER]
    clean = re.sub(r"^\[\d{2,3}\]\s*", "", segs[-1] if segs else (root_name or "Kho Dữ Liệu"))
    clean = re.sub(r"^\[([^\]]+)\]\s*(.+)$", lambda m: f"{m.group(1).strip()} - {m.group(2).strip()}", clean)
    clean = re.sub(r"^\[([^\]]+)\]$", r"\1", clean)
    return title_case_vn(re.sub(r"\s*_+\s*", " ", clean).strip())


def normalize_ingested_file_name(name: str, mime: str, dest_path: str, source_hint: str = "") -> str:
    """Chuẩn hóa tên tệp mới nhập theo `core.naming`."""
    clean = safe_fix_name(name, is_folder=False, mime=mime)
    if is_tech_exception(dest_path, clean):
        return clean
    base, ext = split_ext(clean, mime)
    base = _NOISE_SITE_RE.sub("", re.sub(r"^(\d{2,4}_)?\d{6}_", "", re.sub(r"^\[\d{1,3}\]\s*", "", base).strip()).strip())
    if ext:
        base = re.sub(rf"\.{re.escape(ext)}\b", "", base, flags=re.I)
    base = re.sub(r"\(\s*\)", "", base)
    if " " not in base and re.search(r"[a-z][A-Z]", base):
        base = re.sub(r"([a-z])([A-Z])", r"\1 \2", base)
    for rx, rep in _INGEST_VN_PHRASES:
        base = rx.sub(rep, base)
    base = re.sub(r"\s{2,}", " ", base).strip(" -_,")

    ctx = _folder_context_label(dest_path)
    hint_clean = title_case_vn(re.sub(r"^\[\d{1,3}\]\s*", "", source_hint.strip())) if source_hint else ""
    if " - " in base:
        parts = [title_case_vn(p.strip()) for p in base.split(" - ") if p.strip()]
        main_title, meta_part = parts[0], ", ".join(parts[1:]) or hint_clean or ctx
    elif m_p := re.match(r"^(.+?)\s*\(([^()]{3,45})\)$", base):
        main_title, author = title_case_vn(m_p.group(1).strip()), title_case_vn(m_p.group(2).strip())
        meta_part = f"{author}, {ctx}" if author.lower() not in ctx.lower() else author
    else:
        main_title = title_case_vn(base)
        meta_part = hint_clean if (hint_clean and hint_clean.lower() != main_title.lower()) else ctx

    final_base = re.sub(r"\s{2,}", " ", re.sub(r"\(\s*\)", "", f"{main_title} - {meta_part}")).strip(" -_,")
    return f"{final_base}.{ext.lower()}" if ext else final_base


def normalize_ingested_folder_name(name: str, existing_dest_items: Sequence[dict]) -> str:
    body = re.sub(r"\s*_+\s*", " ", re.sub(r"^\[\d{1,3}\]\s*", "", sc.nfc(name).strip())).strip().upper()
    stt = next_available_stt(existing_dest_items)
    return f"{stt} {body}" if body else stt


def _crawl_external_drive_folder(drive: sc.DriveProtocol, root_folder_id: str, root_label: str, workers: int = 24) -> Dict[str, dict]:
    tree: Dict[str, dict] = {}
    wave: List[Tuple[str, str, str]] = [("", root_folder_id, root_label)]
    while wave:
        fids = [fid for _, fid, _ in wave]
        items_map = drive.stream_ls(fids, concurrency=max(8, workers))[0] if hasattr(drive, "stream_ls") else {fid: drive.ls(fid) for fid in fids}
        next_wave: List[Tuple[str, str, str]] = []
        for rel_p, fid, label in wave:
            items = items_map.get(fid, [])
            tree[rel_p] = {"id": fid, "name": label, "items": items}
            next_wave.extend(
                (f"{rel_p}/{it['name']}" if rel_p else it["name"], it["id"], it["name"])
                for it in items
                if it.get("mimeType") == sc.FOLDER_MIME and it.get("name") != sc.TONG_QUAN_FOLDER
            )
        wave = next_wave
    return tree


def _plan_remote_folder(
    drive: sc.DriveProtocol,
    tid: str,
    tname: str,
    index: dict,
    by_full: Dict[Tuple[str, int], Tuple[str, dict]],
    by_main: Dict[Tuple[str, int], Tuple[str, dict]],
    dest_sim_items: Dict[str, List[dict]],
    explicit_dest: Optional[str],
    flatten_into_dest: bool,
    from_sc_id: str = "",
    from_sc_name: str = "",
) -> Tuple[str, List[dict], List[dict]]:
    ext_tree = _crawl_external_drive_folder(drive, tid, tname)
    dest_branch = auto_classify_destination(tname, tname, sc.FOLDER_MIME, index, explicit_dest)
    ops: List[dict] = []
    dups: List[dict] = []
    rel_map: Dict[str, str] = {"": dest_branch}

    def _sim(dp: str) -> List[dict]:
        return dest_sim_items.setdefault(dp, [dict(x) for x in index.get(dp, {}).get("items", [])])

    for rel_p in sorted(ext_tree.keys(), key=lambda k: (k.count("/"), k)):
        node = ext_tree[rel_p]
        if rel_p and not flatten_into_dest:
            parent_dest = rel_map.get(rel_p.rsplit("/", 1)[0] if "/" in rel_p else "", dest_branch)
            sim_p = _sim(parent_dest)
            fv6 = normalize_ingested_folder_name(node["name"], sim_p)
            rel_map[rel_p] = f"{parent_dest}/{fv6}"
            sim_p.append({"id": f"new_{rel_p}", "name": fv6, "mimeType": sc.FOLDER_MIME})
            ops.append({"op": "ensure_folder", "source_id": node["id"], "source_name": node["name"], "dest_parent_path": parent_dest, "target_name": fv6, "target_path": rel_map[rel_p], "from_shortcut_id": from_sc_id})
        else:
            rel_map[rel_p] = dest_branch

        cur_dest = rel_map[rel_p]
        sim_c = _sim(cur_dest)
        taken = {sc.nfc(x.get("name", "")) for x in sim_c}
        for ch in node.get("items", []):
            ch_mime = ch.get("mimeType", "")
            if ch_mime == sc.FOLDER_MIME:
                continue
            ch_name, ch_sz = ch.get("name", ""), (int(ch["size"]) if ch.get("size") is not None else None)
            if dm := check_duplicate_in_repo(ch_name, ch_mime, ch_sz, by_full, by_main):
                dups.append(_dup_rec(ch["id"], ch_name, ch_sz, dm, tname))
                continue
            v6 = normalize_ingested_file_name(ch_name, ch_mime, cur_dest, source_hint=tname)
            if sc.nfc(v6) in taken:
                bp, ep = split_ext(v6, ch_mime)
                seq = 2
                while sc.nfc(v6) in taken:
                    v6 = f"{bp}, Bản {seq:02d}.{ep}" if ep else f"{bp}, Bản {seq:02d}"
                    seq += 1
            taken.add(sc.nfc(v6))
            sim_c.append({"id": ch["id"], "name": v6, "mimeType": ch_mime, "size": ch_sz})
            if ch_sz and ch_sz > 0:
                kf, km = _norm_key_for_dedup(v6, ch_mime)
                by_full[(kf, ch_sz)] = by_main[(km, ch_sz)] = (cur_dest, {"id": ch["id"], "name": v6})
            ops.append({"op": "copy_remote_file", "source_id": ch["id"], "source_name": ch_name, "dest_parent_path": cur_dest, "target_name": v6, "mimeType": ch_mime, "size": ch_sz, "from_shortcut_id": from_sc_id, "from_shortcut_name": from_sc_name})
    return dest_branch, ops, dups


def plan_ingest_from_staging(index: dict, drive: sc.DriveProtocol, explicit_dest: Optional[str] = None, flatten_into_dest: bool = False) -> Dict[str, Any]:
    """Quét khu tiếp nhận `[04] NHẬP DỮ LIỆU`, phân giải shortcut và lập kế hoạch nhập chống trùng."""
    staging_id = sc.ingest_folder_id()
    by_full, by_main = build_repo_dedup_lookup(index)
    planned_ops: List[dict] = []
    dups: List[dict] = []
    shortcuts: List[dict] = []
    dest_sim: Dict[str, List[dict]] = {}

    for item in drive.ls(staging_id):
        name, mime, fid = item.get("name", ""), item.get("mimeType", ""), item.get("id", "")
        if name == sc.TONG_QUAN_FOLDER or name.startswith(("Tổng Quan Hệ Thống - ", "Danh Mục Hệ Thống - ")):
            continue
        if mime == sc.SHORTCUT_MIME:
            det = drive.info(fid).get("shortcutDetails") or {}
            tid = det.get("targetId", "")
            if not tid:
                continue
            tinfo = drive.info(tid)
            tname, tmime = (tinfo.get("name") or name).strip(), tinfo.get("mimeType") or det.get("targetMimeType", "")
            if tmime == sc.FOLDER_MIME:
                dest_b, f_ops, f_dups = _plan_remote_folder(drive, tid, tname, index, by_full, by_main, dest_sim, explicit_dest, flatten_into_dest, fid, name)
                planned_ops.extend(f_ops)
                dups.extend(f_dups)
                copied_n, dup_n = sum(1 for o in f_ops if o["op"] == "copy_remote_file"), len(f_dups)
            else:
                tsz = int(tinfo["size"]) if tinfo.get("size") is not None else None
                dest_b = auto_classify_destination(tname, name, tmime, index, explicit_dest)
                if dm := check_duplicate_in_repo(tname, tmime, tsz, by_full, by_main):
                    dups.append(_dup_rec(tid, tname, tsz, dm, name))
                    copied_n, dup_n = 0, 1
                else:
                    planned_ops.append({"op": "copy_remote_file", "source_id": tid, "source_name": tname, "dest_parent_path": dest_b, "target_name": normalize_ingested_file_name(tname, tmime, dest_b), "mimeType": tmime, "size": tsz, "from_shortcut_id": fid, "from_shortcut_name": name})
                    copied_n, dup_n = 1, 0
            shortcuts.append({"shortcut_id": fid, "shortcut_name": name, "target_id": tid, "target_name": tname, "target_mime": tmime, "dest_branch": dest_b, "files_to_copy": copied_n, "duplicates_skipped": dup_n})
            planned_ops.append({"op": "archive_ingested_shortcut", "source_id": fid, "source_name": name.strip(), "target_id": tid})
        elif mime != sc.FOLDER_MIME:
            fsize = int(item["size"]) if item.get("size") is not None else None
            if dm := check_duplicate_in_repo(name, mime, fsize, by_full, by_main):
                dups.append(_dup_rec(fid, name, fsize, dm, "(trực tiếp trong [04] NHẬP DỮ LIỆU)"))
                planned_ops.append({"op": "quarantine_duplicate_staging_file", "source_id": fid, "source_name": name})
            else:
                dest_b = auto_classify_destination(name, "", mime, index, explicit_dest)
                planned_ops.append({"op": "move_staging_file", "source_id": fid, "source_name": name, "dest_parent_path": dest_b, "target_name": normalize_ingested_file_name(name, mime, dest_b), "mimeType": mime, "size": fsize})

    return {"source_mode": "staging", "staging_id": staging_id, "shortcuts_resolved": shortcuts, "planned_ops": planned_ops, "duplicates_skipped": dups}


def plan_ingest_from_local(local_source: Path, index: dict, explicit_dest: Optional[str] = None) -> Dict[str, Any]:
    """Lập kế hoạch nhập tệp hoặc cây thư mục từ máy cục bộ vào kho."""
    src = Path(local_source).expanduser().resolve()
    if not src.exists():
        raise SystemExit(f"Đường dẫn cục bộ không tồn tại: {src}")
    by_full, by_main = build_repo_dedup_lookup(index)
    dest_b = auto_classify_destination(src.name, src.parent.name if src.is_file() else src.name, "" if src.is_file() else sc.FOLDER_MIME, index, explicit_dest)
    files = [src] if src.is_file() else [p for p in sorted(src.rglob("*")) if p.is_file() and not p.name.startswith(".") and "__pycache__" not in p.parts]
    ops, dups = [], []
    for p in files:
        fsize = p.stat().st_size
        if dm := check_duplicate_in_repo(p.name, "", fsize, by_full, by_main):
            dups.append(_dup_rec(str(p), p.name, fsize, dm, "(máy cục bộ)" if src.is_file() else str(src.name)))
        else:
            ops.append({"op": "upload_local_file", "local_path": str(p), "source_name": p.name, "dest_parent_path": dest_b, "target_name": normalize_ingested_file_name(p.name, "", dest_b, source_hint="" if src.is_file() else p.parent.name), "size": fsize})
    return {"source_mode": "local", "local_source": str(src), "shortcuts_resolved": [], "planned_ops": ops, "duplicates_skipped": dups}


def _ensure_branch_path_on_drive(
    drive: sc.DriveProtocol, index: dict, branch_path: str, *, ctx: Optional[VaultContext] = None
) -> str:
    if branch_path in index and index[branch_path].get("id"):
        return index[branch_path]["id"]
    eff_ctx = ctx if ctx is not None else VaultContext.active()
    parts = [p for p in branch_path.split("/") if p]
    if not parts or parts[0] != eff_ctx.name:
        raise ValueError(f"Đường dẫn đích phải bắt đầu bằng {eff_ctx.name}: {branch_path}")
    cur_path, cur_id = eff_ctx.name, eff_ctx.root_id
    for seg in parts[1:]:
        nxt = f"{cur_path}/{seg}"
        cur_id = index[nxt]["id"] if (nxt in index and index[nxt].get("id")) else drive.ensure_folder(seg, cur_id)
        index.setdefault(nxt, {"id": cur_id, "depth": nxt.count("/"), "items": []})
        cur_path = nxt
    return cur_id


def _transfer_ingest_file(step: Dict[str, Any], index: dict, drive: sc.DriveProtocol) -> Dict[str, Any]:
    kind = step["op"]
    dpid = _ensure_branch_path_on_drive(drive, index, step["dest_parent_path"])
    if kind == "copy_remote_file":
        cid = drive.copy(step["source_id"], step["target_name"], dpid)
    elif kind == "move_staging_file":
        drive.move(step["source_id"], dpid)
        if step["target_name"] != step["source_name"]:
            drive.rename(step["source_id"], step["target_name"])
        cid = step["source_id"]
    else:
        with tempfile.TemporaryDirectory(prefix="ingest_up_") as td:
            staged = Path(td) / step["target_name"]
            staged.write_bytes(Path(step["local_path"]).read_bytes())
            cid = drive.upload(staged, dpid)
    if cid:
        index[step["dest_parent_path"]].setdefault("items", []).append(
            {"id": cid, "name": step["target_name"], "mimeType": step.get("mimeType", ""), "size": step.get("size"), "modifiedTime": sc.now_utc_iso()}
        )
    return {**step, "dest_parent_id": dpid, "created_id": cid, "ts": int(time.time())}


def _init_created_tong_quan(drive: sc.DriveProtocol, index: dict, created_branches: Set[str]) -> None:
    for bp in sorted(created_branches):
        if not (fid := index.get(bp, {}).get("id")):
            continue
        try:
            tq_id = drive.ensure_folder(sc.TONG_QUAN_FOLDER, fid)
            ctx = _folder_context_label(bp)
            doc_name = f"Tổng Quan Hệ Thống - {ctx}.md"
            with tempfile.TemporaryDirectory(prefix="tq_init_") as td:
                mf = Path(td) / doc_name
                mf.write_text(f"# TỔNG QUAN HỆ THỐNG — {ctx.upper()}\n\n- **Nhánh:** `{bp}` | **ID:** `{fid}` | **Ngày:** {sc.today_vn()}\n", encoding="utf-8")
                sc.publish_file(drive, mf, tq_id, name=doc_name)
        except sc.DriveError:
            pass


def execute_ingest_plan(plan_bundle: Dict[str, Any], index: dict, drive: Optional[sc.DriveProtocol] = None, init_tong_quan: bool = True) -> Dict[str, Any]:
    """Thực thi kế hoạch nhập dữ liệu mới và cập nhật chỉ mục + `ingest_log.json`."""
    drive = drive or sc.create_drive()
    batch_id = f"ing_{sc.now_stamp()}"
    executed: List[dict] = []
    failed: List[dict] = []
    created_branches: Set[str] = set()
    q_sub = sc.load_config().get("quarantine_subfolders", {})
    sc_dir_id: Optional[str] = None
    dup_dir_id: Optional[str] = None

    for step in plan_bundle.get("planned_ops", []):
        kind = step["op"]
        try:
            if kind == "ensure_folder":
                pid = _ensure_branch_path_on_drive(drive, index, step["dest_parent_path"])
                nid = drive.ensure_folder(step["target_name"], pid)
                index.setdefault(step["target_path"], {"id": nid, "depth": step["target_path"].count("/"), "items": []})
                p_items = index.setdefault(step["dest_parent_path"], {"id": pid, "depth": step["dest_parent_path"].count("/"), "items": []}).setdefault("items", [])
                if not any(x.get("id") == nid for x in p_items):
                    p_items.append({"id": nid, "name": step["target_name"], "mimeType": sc.FOLDER_MIME, "modifiedTime": sc.now_utc_iso()})
                created_branches.add(step["target_path"])
                executed.append({**step, "created_id": nid, "ts": int(time.time())})
            elif kind in ("copy_remote_file", "move_staging_file", "upload_local_file"):
                executed.append(_transfer_ingest_file(step, index, drive))
            elif kind == "archive_ingested_shortcut":
                sc_dir_id = sc_dir_id or drive.ensure_folder(q_sub.get("redundant_shortcut", "[02] SHORTCUT ĐÃ SAO CHÉP"), sc.quarantine_root_id())
                drive.move(step["source_id"], sc_dir_id)
                executed.append({**step, "old_parent_id": sc.ingest_folder_id(), "dest_parent_id": sc_dir_id, "ts": int(time.time())})
            elif kind == "quarantine_duplicate_staging_file":
                dup_dir_id = dup_dir_id or drive.ensure_folder(q_sub.get("duplicate", "[03] TỆP TRÙNG LẶP"), sc.quarantine_root_id())
                drive.move(step["source_id"], dup_dir_id)
                executed.append({**step, "old_parent_id": sc.ingest_folder_id(), "dest_parent_id": dup_dir_id, "ts": int(time.time())})
        except sc.DriveError as e:
            failed.append({**step, "error": str(e)[:250]})

    if init_tong_quan:
        _init_created_tong_quan(drive, index, created_branches)

    if executed:
        sc.save_index(index)
        ilog = sc.read_json(sc.ingest_log_path(), []) or []
        ilog.append({"batch_id": batch_id, "created_iso": sc.now_utc_iso(), "executed": executed, "restored": False})
        sc.write_json(sc.ingest_log_path(), ilog, indent=1)
    return {"batch_id": batch_id, "executed": executed, "failed": failed}


def build_ingest_report(
    plan_bundle: Dict[str, Any], exec_result: Optional[Dict[str, Any]] = None, *, ctx: Optional[VaultContext] = None
) -> str:
    root_name = (ctx if ctx is not None else VaultContext.active()).name
    scs, ops, dups = plan_bundle.get("shortcuts_resolved", []), plan_bundle.get("planned_ops", []), plan_bundle.get("duplicates_skipped", [])
    copy_ops = [o for o in ops if o["op"] in ("copy_remote_file", "move_staging_file", "upload_local_file")]
    lines = [
        "# BÁO CÁO TIẾP NHẬN & NHẬP DỮ LIỆU MỚI — STORAGE",
        "",
        f"- **Thời gian:** {sc.today_vn()} | **Nguồn:** `{plan_bundle.get('source_mode')}`",
        f"- **Shortcut:** `{len(scs)}` | **Tệp mới:** `{len(copy_ops)}` | **Trùng bỏ qua:** `{len(dups)}`",
    ]
    if exec_result:
        lines.append(f"- **Thực thi (`{exec_result['batch_id']}`):** `{len(exec_result['executed'])}` ok, `{len(exec_result['failed'])}` lỗi")
    if copy_ops:
        lines.extend(["", "## Tệp mới nhập (tối đa 100)", "", sc.md_table(["Gốc", "Chuẩn V6", "Nhánh đích", "Dung lượng"], [(f"`{o['source_name']}`", f"`{o['target_name']}`", f"`{o['dest_parent_path'].replace(root_name + '/', '')}`", sc.human_size(o.get("size"))) for o in copy_ops[:100]], ["l", "l", "l", "r"])])
    if dups:
        lines.extend(["", "## Tệp trùng bỏ qua (tối đa 100)", "", sc.md_table(["Nguồn", "Dung lượng", "Bản đã có"], [(f"`{d['source_name']}`", sc.human_size(d.get("size")), f"`{d['existing_path']}/{d['existing_name']}`") for d in dups[:100]], ["l", "r", "l"])])
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description="Tiếp nhận, phân loại & nhập dữ liệu mới vào kho KAS.")
    ap.add_argument("--tu-khu-nhap", action="store_true")
    ap.add_argument("--nguon-drive")
    ap.add_argument("--nguon-cuc-bo")
    ap.add_argument("--dich")
    ap.add_argument("--gop-phang", action="store_true")
    ap.add_argument("--khong-tao-tong-quan", action="store_true")
    ap.add_argument("--tai-len", action="store_true")
    ap.add_argument("--thuc-thi", action="store_true")
    ap.add_argument("--dong-y", action="store_true")
    args = ap.parse_args()

    index, drive = sc.load_index(), sc.create_drive()
    if args.nguon_cuc_bo:
        bundle = plan_ingest_from_local(Path(args.nguon_cuc_bo), index, explicit_dest=args.dich)
    elif args.nguon_drive:
        tid = sc.extract_drive_id(args.nguon_drive)
        tinfo = drive.info(tid)
        tname, tmime = tinfo.get("name", tid).strip(), tinfo.get("mimeType", "")
        by_full, by_main = build_repo_dedup_lookup(index)
        if tmime == sc.FOLDER_MIME:
            _, ops, dups = _plan_remote_folder(drive, tid, tname, index, by_full, by_main, {}, args.dich, True)
        else:
            tsz = int(tinfo["size"]) if tinfo.get("size") is not None else None
            dest_b = auto_classify_destination(tname, tname, tmime, index, args.dich)
            dm = check_duplicate_in_repo(tname, tmime, tsz, by_full, by_main)
            ops, dups = ([], [_dup_rec(tid, tname, tsz, dm)]) if dm else ([{"op": "copy_remote_file", "source_id": tid, "source_name": tname, "dest_parent_path": dest_b, "target_name": normalize_ingested_file_name(tname, tmime, dest_b), "mimeType": tmime, "size": tsz}], [])
        bundle = {"source_mode": f"drive:{tid}", "shortcuts_resolved": [], "planned_ops": ops, "duplicates_skipped": dups}
    else:
        bundle = plan_ingest_from_staging(index, drive, explicit_dest=args.dich, flatten_into_dest=args.gop_phang)

    sc.write_json(sc.data_dir() / "planned_ingest.json", bundle, indent=2)
    exec_res = execute_ingest_plan(bundle, index, drive=drive, init_tong_quan=not args.khong_tao_tong_quan) if (args.thuc_thi and bundle["planned_ops"] and sc.confirm(f"Thực thi {len(bundle['planned_ops'])} thao tác nhập?", args.dong_y)) else None
    md_out = sc.reports_dir() / f"Báo Cáo Nhập Dữ Liệu Mới - Storage, {sc.today_vn()}.md"
    md_out.write_text(build_ingest_report(bundle, exec_res), encoding="utf-8")
    sc.log(f"Báo cáo nhập dữ liệu: {md_out} (ops={len(bundle['planned_ops'])}, dups={len(bundle['duplicates_skipped'])})")
    if args.tai_len:
        sc.log(f"Đã tải lên: {sc.drive_url(sc.publish_file(drive, md_out, sc.nhat_ki_id()))}")
