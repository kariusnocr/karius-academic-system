"""Theo dõi biến động kho dữ liệu định kỳ & cảnh báo tức thì Chuẩn V6 / Danh Mục V7 (`kas watch`)."""

from __future__ import annotations

import argparse
import time
from typing import Any, Dict, List, Optional

from karius_academic_system import core as sc


def _item_matches_branch(
    it: Dict[str, Any],
    branch: str,
    folder_paths_by_id: Dict[str, str],
) -> bool:
    """Kiểm tra một mục có thuộc nhánh `branch` hay không (hỗ trợ cả LocalFS `local://` và Drive index)."""
    b_norm = sc.nfc(branch).strip("/")
    if not b_norm:
        return True
    root_name = sc.nfc(sc.ROOT_NAME or "").strip("/")
    b_rel = b_norm
    if root_name and b_norm.startswith(root_name + "/"):
        b_rel = b_norm[len(root_name) + 1 :]
    elif root_name and b_norm == root_name:
        return True

    candidates: List[str] = []
    item_id = str(it.get("id") or "")
    for pref in ("loc:", "local://"):
        if item_id.startswith(pref):
            rel = sc.nfc(item_id[len(pref) :]).strip("/")
            if rel and rel != ".":
                candidates.append(rel)
                if root_name:
                    candidates.append(f"{root_name}/{rel}")
            break

    for key in ("path", "parent_path", "parentPath"):
        val = str(it.get(key) or "").strip("/")
        if val:
            candidates.append(sc.nfc(val))

    for pid in it.get("parents") or []:
        p_path = folder_paths_by_id.get(str(pid), "")
        if p_path:
            candidates.append(sc.nfc(p_path).strip("/"))
            if it.get("name"):
                candidates.append(f"{sc.nfc(p_path).strip('/')}/{sc.nfc(str(it['name']))}")

    if not candidates:
        return False
    for c in candidates:
        if c == b_norm or c.startswith(b_norm + "/") or c == b_rel or c.startswith(b_rel + "/"):
            return True
    return False


def poll_once(
    drive: Any,
    since_iso: str,
    branch: Optional[str] = None,
    auto_audit: bool = True,
) -> Dict[str, Any]:
    """Dò các mục thay đổi trên kho sau mốc `since_iso` (tôn trọng `--nhanh`) và kiểm tra theo quy tắc đặt tên đang dùng."""
    items = drive.search(modified_after=since_iso, max_results=200) or []
    branch_norm = sc.normalize_branch(branch) if branch else None
    folder_paths_by_id: Dict[str, str] = {}
    if branch_norm:
        try:
            idx = sc.load_index(required=False)
            if idx:
                folder_paths_by_id, _ = sc.build_id_map(idx)
        except Exception:
            folder_paths_by_id = {}

    rules, _ = sc.get_active_naming_rules()
    matched_items: List[Dict[str, Any]] = []
    violations: List[Dict[str, Any]] = []
    max_mod = since_iso
    for it in items:
        mt = it.get("modifiedTime") or ""
        if mt > max_mod:
            max_mod = mt
        if branch_norm and not _item_matches_branch(it, branch_norm, folder_paths_by_id):
            continue
        matched_items.append(it)
        if not auto_audit:
            continue
        is_f = it.get("mimeType") == sc.FOLDER_MIME
        name = it.get("name", "")
        if rules.preset == "academic_v6":
            found = sc.check_folder_name(name, "") if is_f else sc.check_file_name(name, it.get("mimeType", ""), "")
        else:
            found = sc.evaluate_name_with_rules(name, is_folder=is_f, rules=rules, mime=it.get("mimeType", ""))
        for sev, code, desc in found:
            if sev in {"LỖI", "CẢNH BÁO"}:
                violations.append({
                    "id": it.get("id", ""),
                    "name": name,
                    "severity": sev,
                    "code": code,
                    "description": desc,
                    "modifiedTime": mt,
                })
    return {
        "checked_utc": sc.now_utc_iso(),
        "since_iso": since_iso,
        "next_cursor_iso": max_mod,
        "branch": branch_norm or "",
        "changed_count": len(matched_items),
        "violations": violations,
    }


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Theo dõi biến động kho [A] STORAGE và cảnh báo Chuẩn V6.")
    ap.add_argument("--chu-ki", type=int, default=300, help="Chu kì kiểm tra theo giây (mặc định 300s)")
    ap.add_argument("--mot-lan", action="store_true", help="Chỉ chạy 1 lượt rồi thoát")
    ap.add_argument("--tu-moc", help="Mốc thời gian ISO UTC bắt đầu dò (mặc định: hiện tại)")
    ap.add_argument("--nhanh", help="Giới hạn nhánh")
    args = ap.parse_args(argv)

    drive = sc.create_drive()
    cursor = args.tu_moc or sc.now_utc_iso()
    branch = sc.normalize_branch(args.nhanh)
    sc.log(f"Đang theo dõi biến động kho từ mốc {cursor} (chu kì={args.chu_ki}s)...")

    while True:
        res = poll_once(drive, cursor, branch=branch)
        cursor = res["next_cursor_iso"]
        if res["changed_count"]:
            sc.log(f"[{res['checked_utc']}] Phát hiện {res['changed_count']} mục thay đổi | {len(res['violations'])} cảnh báo Chuẩn V6")
            for v in res["violations"][:15]:
                sc.log(f"  [{v['severity']}] {v['code']}: {v['name']} — {v['description']}")
        else:
            sc.log(f"[{res['checked_utc']}] Không có biến động mới.")
        if args.mot_lan:
            return 0
        time.sleep(max(10, args.chu_ki))


if __name__ == "__main__":
    raise SystemExit(main())
