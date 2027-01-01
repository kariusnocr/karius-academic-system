#!/usr/bin/env python3
"""Quản lý sao chép, di chuyển & shortcut chuẩn V6 kèm hoàn tác — KAS."""

from __future__ import annotations

import argparse
import csv
import json
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from karius_academic_system import core as sc
from karius_academic_system.core.context import VaultContext

_OP_ALIASES = {"sao-chep": "copy", "cp": "copy", "copy": "copy", "di-chuyen": "move", "mv": "move", "move": "move", "tao-shortcut": "shortcut", "shortcut": "shortcut", "ln": "shortcut"}


def _folder_context_title(dest_path: str, *, root_name: str = "") -> str:
    rname = root_name or VaultContext.active().name
    if not dest_path or dest_path == rname:
        return "Storage"
    segs = [s for s in dest_path.split("/") if s and s != sc.TONG_QUAN_FOLDER]
    last = segs[-1] if segs else "Storage"
    if last == rname:
        return "Storage"
    clean = re.sub(r"^\[\d{2,3}\]\s*", "", last)
    clean = re.sub(r"^\[([^\]]+)\]\s*(.+)$", lambda m: f"{m.group(1).strip()} - {m.group(2).strip()}", clean)
    clean = re.sub(r"^\[([^\]]+)\]$", r"\1", clean)
    return sc.title_case_vn(re.sub(r"\s*_+\s*", " ", clean).strip())


def format_v6_transfer_name(
    name: str,
    mime: str,
    dest_path: str,
    is_folder: bool,
    existing_dest_items: Optional[Sequence[dict]] = None,
    normalize_v6: bool = True,
    auto_stt: bool = True,
) -> str:
    """Chuẩn hóa tên mục khi sao chép / di chuyển vào `dest_path`."""
    existing = list(existing_dest_items or [])
    clean = sc.safe_fix_name(name, is_folder=is_folder, mime=mime)

    if is_folder:
        if not normalize_v6 and not auto_stt:
            return clean
        m = re.match(r"^\[(\d{2,3})\]\s*(.+)$", clean)
        body = re.sub(r"\s*_+\s*", " ", (m.group(2) if m else re.sub(r"^\[\d{1,3}\]\s*", "", clean)).strip().upper()).strip()
        used = {int(m_ex.group(1)) for it in existing if it.get("mimeType") == sc.FOLDER_MIME and (m_ex := re.match(r"^\[(\d{2,3})\]", it.get("name", "")))}
        if m and (not auto_stt or int(m.group(1)) not in used):
            return f"[{int(m.group(1)):02d}] {body}"
        return f"{sc.next_available_stt(existing)} {body}"

    if not normalize_v6 or sc.is_tech_exception(dest_path, clean) or clean.startswith(("Danh Mục Hệ Thống - ", "Tổng Quan Hệ Thống - ")):
        return clean
    base, ext = sc.split_ext(clean, mime)
    base = re.sub(r"^(\d{2,4}_)?\d{6}_", "", re.sub(r"^\[\d{1,3}\]\s*", "", base).strip()).strip()
    if " - " in base:
        parts = [sc.title_case_vn(p.strip()) for p in base.split(" - ") if p.strip()]
        new_base = " - ".join(parts)
    else:
        new_base = f"{sc.title_case_vn(base)} - {_folder_context_title(dest_path)}"
    return f"{new_base}.{ext.lower()}" if ext else new_base


def _target_rec(fid: str, name: str, path: str, mime: str, size: Optional[int], parent_path: str, parent_id: str) -> Dict[str, Any]:
    return {"id": fid, "name": name, "path": path, "mimeType": mime, "size": size, "parent_path": parent_path, "parent_id": parent_id}


def resolve_repo_target(
    spec: str, index: dict, drive: Optional[sc.DriveProtocol] = None, *, ctx: Optional[VaultContext] = None
) -> Dict[str, Any]:
    """Phân giải `spec` (đường dẫn kho, URL Drive, hoặc ID) thành bản ghi mục tiêu."""
    raw = (spec or "").strip()
    if not raw:
        raise ValueError("Đầu vào nguồn/đích trống.")
    eff_ctx = ctx if ctx is not None else VaultContext.active()
    folder_paths, items_by_id = sc.build_id_map(index)
    folder_paths[eff_ctx.root_id] = eff_ctx.name

    norm_p = sc.normalize_branch(raw)
    if norm_p and norm_p in index:
        pp = norm_p.rsplit("/", 1)[0] if "/" in norm_p else ""
        return _target_rec(index[norm_p]["id"], norm_p.split("/")[-1], norm_p, sc.FOLDER_MIME, None, pp, index.get(pp, {}).get("id", ""))
    if norm_p and "/" in norm_p:
        pp, child_name = norm_p.rsplit("/", 1)
        for it in index.get(pp, {}).get("items", []):
            if sc.nfc(it.get("name", "")) == sc.nfc(child_name):
                is_f = it.get("mimeType") == sc.FOLDER_MIME
                return _target_rec(it["id"], it["name"], f"{pp}/{it['name']}" if is_f else pp, it.get("mimeType", ""), it.get("size"), pp, index[pp].get("id", ""))

    cand_id = sc.extract_drive_id(raw)
    if cand_id in items_by_id:
        pp, it = items_by_id[cand_id]
        is_f = it.get("mimeType") == sc.FOLDER_MIME
        return _target_rec(cand_id, it.get("name", ""), f"{pp}/{it['name']}" if is_f else pp, it.get("mimeType", ""), it.get("size"), pp, index.get(pp, {}).get("id", ""))
    if cand_id in folder_paths:
        p = folder_paths[cand_id]
        pp = p.rsplit("/", 1)[0] if "/" in p else ""
        return _target_rec(cand_id, p.split("/")[-1], p, sc.FOLDER_MIME, None, pp, index.get(pp, {}).get("id", ""))
    if drive is not None and re.match(r"^[A-Za-z0-9_-]{10,}$", cand_id):
        info = drive.info(cand_id)
        if info and info.get("id"):
            p_id = (info.get("parents") or [""])[0]
            p_path = folder_paths.get(p_id, "")
            is_f, nm = info.get("mimeType") == sc.FOLDER_MIME, info.get("name", cand_id)
            return _target_rec(info["id"], nm, (f"{p_path}/{nm}" if (is_f and p_path) else (p_path or nm)), info.get("mimeType", ""), int(info["size"]) if info.get("size") else None, p_path, p_id)
    raise ValueError(f"Không tìm thấy mục nguồn/đích: `{spec}`")


def _norm_dup_sig(name: str, mime: str, size: Optional[int]) -> Tuple[str, int]:
    base, ext = sc.split_ext(name, mime)
    return f"{re.sub(r'[^a-z0-9]+', '', sc.strip_accents(sc.nfc(base)).lower())}.{ext.lower()}", int(size or 0)


def _expand_folder_copy_ops(
    src_folder_id: str,
    src_folder_path: str,
    dest_parent_id: str,
    dest_parent_path: str,
    new_folder_name: str,
    index: dict,
    drive: Optional[sc.DriveProtocol],
    normalize_v6: bool,
) -> List[dict]:
    dest_folder_path = f"{dest_parent_path}/{new_folder_name}" if dest_parent_path else new_folder_name
    ops: List[dict] = [{
        "op": "mkdir_copy", "source_id": src_folder_id, "source_name": src_folder_path.split("/")[-1],
        "source_path": src_folder_path, "dest_parent_id": dest_parent_id, "dest_parent_path": dest_parent_path,
        "target_name": new_folder_name, "target_path": dest_folder_path, "mimeType": sc.FOLDER_MIME,
    }]
    children = list(index[src_folder_path].get("items", [])) if src_folder_path in index else (drive.ls(src_folder_id) if drive is not None else [])
    sim: List[dict] = []
    dest_ref = f"$FOLDER:{dest_folder_path}"
    for ch in children:
        ch_mime, ch_name = ch.get("mimeType", ""), ch.get("name", "")
        if ch_mime == sc.FOLDER_MIME:
            sub_name = sc.TONG_QUAN_FOLDER if ch_name == sc.TONG_QUAN_FOLDER else format_v6_transfer_name(ch_name, ch_mime, dest_folder_path, True, sim, normalize_v6, False)
            sim.append({"id": ch["id"], "name": sub_name, "mimeType": sc.FOLDER_MIME})
            ops.extend(_expand_folder_copy_ops(ch["id"], f"{src_folder_path}/{ch_name}" if src_folder_path else ch_name, dest_ref, dest_folder_path, sub_name, index, drive, normalize_v6))
        elif ch_mime == sc.SHORTCUT_MIME:
            ops.append({"op": "shortcut", "source_id": ch["id"], "source_name": ch_name, "source_path": src_folder_path, "dest_parent_id": dest_ref, "dest_parent_path": dest_folder_path, "target_name": ch_name, "mimeType": ch_mime})
        else:
            tname = format_v6_transfer_name(ch_name, ch_mime, dest_folder_path, False, sim, normalize_v6, False)
            sim.append({"id": ch["id"], "name": tname, "mimeType": ch_mime, "size": ch.get("size")})
            ops.append({"op": "copy_file", "source_id": ch["id"], "source_name": ch_name, "source_path": src_folder_path, "dest_parent_id": dest_ref, "dest_parent_path": dest_folder_path, "target_name": tname, "mimeType": ch_mime, "size": ch.get("size")})
    return ops


def _dedup_target_name(tname: str, mime: str, is_f: bool, dest_items: List[dict]) -> str:
    taken = {sc.nfc(it.get("name", "")) for it in dest_items}
    if sc.nfc(tname) not in taken or is_f:
        return tname
    base, ext = sc.split_ext(tname, mime)
    n = 2
    while sc.nfc(tname) in taken:
        tname = f"{base}, Bản {n:02d}.{ext}" if ext else f"{base}, Bản {n:02d}"
        n += 1
    return tname


def _build_transfer_ops(
    op: str, src: dict, dst: dict, tname: str, is_f: bool, norm_v6: bool, index: dict, drive: Optional[sc.DriveProtocol],
) -> List[dict]:
    if op == "copy" and is_f:
        return _expand_folder_copy_ops(src["id"], src["path"], dst["id"], dst["path"], tname, index, drive, norm_v6)
    rec: Dict[str, Any] = {
        "op": "copy_file" if op == "copy" else op, "source_id": src["id"], "source_name": src["name"],
        "source_path": src["parent_path"], "dest_parent_id": dst["id"], "dest_parent_path": dst["path"],
        "target_name": tname, "mimeType": sc.SHORTCUT_MIME if op == "shortcut" else src["mimeType"],
    }
    if op != "shortcut":
        rec["size"] = src.get("size")
    if op == "move":
        rec["old_parent_id"] = src.get("parent_id", "")
    return [rec]


def plan_transfers(specs: Sequence[Dict[str, Any]], index: dict, drive: Optional[sc.DriveProtocol] = None, skip_duplicates: bool = True) -> Tuple[List[dict], List[dict]]:
    """Lập kế hoạch cho danh sách yêu cầu sao chép / di chuyển / shortcut."""
    planned: List[dict] = []
    skipped: List[dict] = []
    dest_items_map: Dict[str, List[dict]] = {}

    def _dest_items(dp: str, did: str) -> List[dict]:
        key = dp or did
        if key not in dest_items_map:
            dest_items_map[key] = [dict(x) for x in index[dp].get("items", [])] if (dp and dp in index) else ([dict(x) for x in drive.ls(did)] if (drive is not None and did) else [])
        return dest_items_map[key]

    for sp in specs:
        op = _OP_ALIASES.get(str(sp.get("op", "copy")).lower())
        if not op:
            raise ValueError(f"Thao tác không hợp lệ: {sp.get('op')}")
        src, dst = resolve_repo_target(sp["source"], index, drive=drive), resolve_repo_target(sp["dest"], index, drive=drive)
        if dst["mimeType"] != sc.FOLDER_MIME:
            raise ValueError(f"Đích phải là một thư mục: `{sp['dest']}`")
        is_f = src["mimeType"] == sc.FOLDER_MIME
        dest_items = _dest_items(dst["path"], dst["id"])
        norm_v6 = bool(sp.get("normalize_v6", False))
        tname = sc.nfc(sp["new_name"].strip()) if sp.get("new_name") else format_v6_transfer_name(
            src["name"], src["mimeType"], dst["path"], is_f, dest_items, norm_v6, bool(sp.get("auto_stt", True)) if is_f else False
        )
        if op == "move" and src.get("parent_id") == dst["id"] and tname == src["name"]:
            skipped.append({"source": src["name"], "dest": dst["path"], "reason": "da_o_thu_muc_dich"})
            continue
        if not is_f and skip_duplicates and op in ("copy", "move"):
            sig = _norm_dup_sig(tname, src["mimeType"], src.get("size"))
            if any(it.get("mimeType") != sc.FOLDER_MIME and _norm_dup_sig(it.get("name", ""), it.get("mimeType", ""), it.get("size")) == sig for it in dest_items):
                skipped.append({"source_id": src["id"], "source": src["name"], "dest": dst["path"], "reason": "trung_tai_dich"})
                continue
        tname = _dedup_target_name(tname, src["mimeType"], is_f, dest_items)
        dest_items.append({"id": src["id"], "name": tname, "mimeType": src["mimeType"], "size": src.get("size")})
        planned.extend(_build_transfer_ops(op, src, dst, tname, is_f, norm_v6, index, drive))
    return planned, skipped


def _execute_move_step(
    step: dict,
    dest_pid: str,
    caps_map: Dict[str, dict],
    index: dict,
    drive: sc.DriveProtocol,
) -> Tuple[Optional[dict], Optional[dict]]:
    fid = step["source_id"]
    caps = caps_map.get(fid, {})
    if caps and (caps.get("canMoveItemOutOfDrive") is False or ("canMoveItemOutOfDrive" not in caps and caps.get("canEdit") is False)):
        return None, {**step, "permission_error": "KHONG_CO_QUYEN (canMoveItemOutOfDrive/canEdit=False)"}
    old_pid = step.get("old_parent_id") or index.get(step["source_path"], {}).get("id", "")
    if dest_pid and dest_pid != old_pid:
        drive.move(fid, dest_pid)
    if step["target_name"] != step["source_name"]:
        drive.rename(fid, step["target_name"])
    moved_item: Optional[dict] = None
    if step["source_path"] in index:
        src_items = index[step["source_path"]].get("items", [])
        moved_item = next((dict(it) for it in src_items if it.get("id") == fid), None)
        index[step["source_path"]]["items"] = [it for it in src_items if it.get("id") != fid]
    moved_item = {**(moved_item or {"id": fid, "mimeType": step["mimeType"], "size": step.get("size")}), "name": step["target_name"], "modifiedTime": sc.now_utc_iso()}
    if step["dest_parent_path"] in index:
        index[step["dest_parent_path"]].setdefault("items", []).append(moved_item)
    if step["mimeType"] == sc.FOLDER_MIME:
        old_sub, new_sub = f"{step['source_path']}/{step['source_name']}", f"{step['dest_parent_path']}/{step['target_name']}"
        for k in [p for p in list(index.keys()) if p == old_sub or p.startswith(old_sub + "/")]:
            nk = new_sub + k[len(old_sub):]
            ent = index.pop(k)
            ent["depth"] = nk.count("/")
            index[nk] = ent
    return {**step, "old_parent_id": old_pid, "dest_parent_id": dest_pid, "ts": int(time.time())}, None


def _execute_transfer_step(
    step: dict,
    dest_pid: str,
    created_folders: Dict[str, str],
    caps_map: Dict[str, dict],
    index: dict,
    drive: sc.DriveProtocol,
) -> Tuple[Optional[dict], Optional[dict]]:
    kind = step["op"]
    if kind == "mkdir_copy":
        nid = drive.ensure_folder(step["target_name"], dest_pid)
        created_folders[step["target_path"]] = nid
        if step["dest_parent_path"] in index:
            items = index[step["dest_parent_path"]].setdefault("items", [])
            if not any(it.get("id") == nid for it in items):
                items.append({"id": nid, "name": step["target_name"], "mimeType": sc.FOLDER_MIME, "modifiedTime": sc.now_utc_iso()})
        index.setdefault(step["target_path"], {"id": nid, "depth": step["target_path"].count("/"), "items": []})
        return {**step, "dest_parent_id": dest_pid, "created_id": nid, "ts": int(time.time())}, None
    if kind in ("copy_file", "shortcut"):
        nid = drive.copy(step["source_id"], step["target_name"], dest_pid) if kind == "copy_file" else drive.create_shortcut(step["source_id"], dest_pid, shortcut_name=step["target_name"])
        if step["dest_parent_path"] in index and nid:
            entry = {"id": nid, "name": step["target_name"], "mimeType": step["mimeType"], "modifiedTime": sc.now_utc_iso()}
            if kind == "copy_file":
                entry["size"] = step.get("size")
            index[step["dest_parent_path"]].setdefault("items", []).append(entry)
        return {**step, "dest_parent_id": dest_pid, "created_id": nid, "ts": int(time.time())}, None
    if kind == "move":
        return _execute_move_step(step, dest_pid, caps_map, index, drive)
    return None, None


def execute_transfer_plan(planned: List[dict], index: dict, drive: Optional[sc.DriveProtocol] = None, workers: int = 8) -> Dict[str, Any]:
    """Thực thi kế hoạch chuyển/sao chép/shortcut, cập nhật index và ghi lô hoàn tác."""
    drive = drive or sc.create_drive()
    batch_id = f"tr_{sc.now_stamp()}"
    created_folders: Dict[str, str] = {}
    executed: List[dict] = []
    blocked: List[dict] = []
    failed: List[dict] = []

    move_ids = [op["source_id"] for op in planned if op["op"] == "move"]
    caps_map = (
        drive.stream_capabilities(move_ids, "canMoveItemOutOfDrive,canEdit", concurrency=max(8, workers))
        if move_ids and hasattr(drive, "stream_capabilities")
        else {fid: drive.capabilities(fid, "canMoveItemOutOfDrive,canEdit") for fid in move_ids}
    )

    for step in planned:
        dest_pid = step["dest_parent_id"]
        if isinstance(dest_pid, str) and dest_pid.startswith("$FOLDER:"):
            dest_pid = created_folders.get(dest_pid[8:], "")
            if not dest_pid:
                failed.append({**step, "error": f"Thư mục cha `{step['dest_parent_id'][8:]}` chưa tạo được"})
                continue
        try:
            exec_rec, blk_rec = _execute_transfer_step(step, dest_pid, created_folders, caps_map, index, drive)
            if blk_rec is not None:
                blocked.append(blk_rec)
            elif exec_rec is not None:
                executed.append(exec_rec)
        except sc.DriveError as e:
            failed.append({**step, "error": str(e)[:250]})

    if executed:
        sc.save_index(index)
        tlog = sc.read_json(sc.transfer_log_path(), []) or []
        tlog.append({"batch_id": batch_id, "created_iso": sc.now_utc_iso(), "operations": executed, "restored": False})
        sc.write_json(sc.transfer_log_path(), tlog, indent=1)
    return {"batch_id": batch_id, "executed": executed, "blocked": blocked, "failed": failed}


def undo_transfer_batch(batch_id: Optional[str] = None, drive: Optional[sc.DriveProtocol] = None, index: Optional[dict] = None, assume_yes: bool = False) -> int:
    """Hoàn tác một lô trong `transfer_log.json`."""
    log_p = sc.transfer_log_path()
    tlog = sc.read_json(log_p, []) or []
    cands = [b for b in tlog if not b.get("restored") and (not batch_id or b.get("batch_id") == batch_id)]
    if not cands:
        sc.log("Không tìm thấy lô thao tác nào cần hoàn tác.")
        return 0
    batch = cands[-1]
    ops = list(reversed(batch.get("operations", [])))
    if not sc.confirm(f"Hoàn tác lô `{batch['batch_id']}` ({len(ops)} thao tác)?", assume_yes):
        return 0
    drive = drive or sc.create_drive()
    q_dup_id = drive.ensure_folder(sc.load_config().get("quarantine_subfolders", {}).get("duplicate", "[03] TỆP TRÙNG LẶP"), sc.quarantine_root_id())
    reverted = 0
    for op in ops:
        try:
            if op.get("op") == "move":
                if op.get("old_parent_id") and op["old_parent_id"] != op.get("dest_parent_id"):
                    drive.move(op["source_id"], op["old_parent_id"])
                if op.get("source_name") and op["source_name"] != op.get("target_name"):
                    drive.rename(op["source_id"], op["source_name"])
                reverted += 1
            elif op.get("op") in ("copy_file", "shortcut", "mkdir_copy") and op.get("created_id"):
                drive.move(op["created_id"], q_dup_id)
                reverted += 1
        except sc.DriveError as e:
            sc.log(f"  ! Lỗi hoàn tác {op.get('target_name')}: {str(e)[:180]}")
    batch["restored"], batch["restored_iso"] = True, sc.now_utc_iso()
    sc.write_json(log_p, tlog, indent=1)
    return reverted


def load_batch_manifest(manifest_file: Path) -> List[Dict[str, Any]]:
    p = Path(manifest_file)
    if not p.exists():
        raise SystemExit(f"Không tìm thấy tệp kịch bản: {p}")
    if p.suffix.lower() == ".json":
        data = json.loads(p.read_text(encoding="utf-8"))
        return list(data["operations"] if isinstance(data, dict) and "operations" in data else data)
    with open(p, encoding="utf-8-sig", newline="") as f:
        return [
            {
                "op": r.get("op") or r.get("thao_tac") or "copy",
                "source": r.get("source") or r.get("nguon") or "",
                "dest": r.get("dest") or r.get("dich") or "",
                "new_name": r.get("new_name") or r.get("ten_moi") or None,
                "normalize_v6": str(r.get("normalize_v6", "true")).lower() in ("1", "true", "yes", "co"),
                "auto_stt": str(r.get("auto_stt", "true")).lower() in ("1", "true", "yes", "co"),
            }
            for r in csv.DictReader(f)
        ]


def main() -> None:
    ap = argparse.ArgumentParser(description="Sao chép, di chuyển & shortcut chuẩn V6 cho KAS.")
    ap.add_argument("lenh", choices=["sao-chep", "di-chuyen", "tao-shortcut", "lo-kich-ban", "hoan-tac", "lich-su"])
    ap.add_argument("--nguon", nargs="+")
    ap.add_argument("--dich")
    ap.add_argument("--ten-moi")
    ap.add_argument("--kich-ban")
    ap.add_argument("--chuan-hoa-ten", action="store_true")
    ap.add_argument("--tu-danh-stt", action="store_true", default=True)
    ap.add_argument("--cho-phep-trung", action="store_true")
    ap.add_argument("--lo-id")
    ap.add_argument("--thuc-thi", action="store_true")
    ap.add_argument("--dong-y", action="store_true")
    ap.add_argument("--luong", type=int, default=8)
    args = ap.parse_args()

    if args.lenh == "lich-su":
        for b in (sc.read_json(sc.transfer_log_path(), []) or [])[-10:]:
            sc.log(f"• {b['batch_id']} | {b.get('created_iso')} | {len(b.get('operations', []))} ops | {'RESTORED' if b.get('restored') else 'ACTIVE'}")
        return
    if args.lenh == "hoan-tac":
        if args.thuc_thi:
            undo_transfer_batch(batch_id=args.lo_id, assume_yes=args.dong_y)
        else:
            sc.log("(Chạy thử hoàn tác — thêm --thuc-thi để áp dụng.)")
        return

    index, drive = sc.load_index(), sc.create_drive()
    if args.lenh == "lo-kich-ban":
        if not args.kich_ban:
            raise SystemExit("Thiếu `--kich-ban`.")
        specs = load_batch_manifest(Path(args.kich_ban))
    else:
        if not args.nguon or not args.dich:
            raise SystemExit("Cần đủ `--nguon` và `--dich`.")
        specs = [{"op": args.lenh, "source": s, "dest": args.dich, "new_name": args.ten_moi, "normalize_v6": args.chuan_hoa_ten, "auto_stt": args.tu_danh_stt} for s in args.nguon]

    planned, skipped = plan_transfers(specs, index, drive=drive, skip_duplicates=not args.cho_phep_trung)
    sc.write_json(sc.data_dir() / "planned_transfers.json", {"planned": planned, "skipped": skipped})
    sc.log(f"Kế hoạch: {len(planned)} thao tác (bỏ qua {len(skipped)}).")
    if args.thuc_thi and planned and sc.confirm(f"Thực thi {len(planned)} thao tác?", args.dong_y):
        res = execute_transfer_plan(planned, index, drive=drive, workers=args.luong)
        sc.log(f"Hoàn tất `{res['batch_id']}`: ok={len(res['executed'])}, blocked={len(res['blocked'])}, failed={len(res['failed'])}.")
