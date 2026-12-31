#!/usr/bin/env python3
"""
KIỂM TRA QUY ƯỚC ĐẶT TÊN — [A] STORAGE (CHUẨN V6/V8, CC <= 18)
=============================================================
Rà soát toàn bộ chỉ mục theo `Tổng Quan Hệ Thống - Quy Ước Đặt Tên.md` & `NamingRuleSet`.
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import re
import time
from collections import Counter, defaultdict
from typing import Any, Dict, List, Optional, Tuple

from karius_academic_system import core as sc
from karius_academic_system.core.context import VaultContext

RE_STT = re.compile(r"^\[(\d{2,3})\]")
_OS_JUNK_FILES = frozenset({".ds_store", "thumbs.db", "desktop.ini"})
_OS_JUNK_FOLDERS = frozenset({"MACOSX", "__MACOSX"})


def _skip_quarantine(path: str, branch: Optional[str]) -> bool:
    return sc.is_quarantine_path(path) and not (branch and sc.is_quarantine_path(branch))


def _evaluate_item_issues(
    it: Dict[str, Any], path: str, *, custom_rules: Any, academic_mode: bool
) -> List[Tuple[str, str, str]]:
    is_folder = it["mimeType"] == sc.FOLDER_MIME
    name = it["name"]
    body_up = re.sub(r"^\[\d{1,3}\]\s*", "", sc.nfc(name)).strip().upper()
    if is_folder and body_up in _OS_JUNK_FOLDERS:
        return [("CẢNH BÁO", "RAC_HE_THONG", "Thư mục rác hệ điều hành (MACOSX)")]
    if not is_folder and name.lower() in _OS_JUNK_FILES:
        return [("CẢNH BÁO", "RAC_HE_THONG", "Tệp rác siêu dữ liệu hệ điều hành")]
    if custom_rules is not None:
        return sc.evaluate_name_with_rules(
            name, is_folder=is_folder, mime=it["mimeType"], parent_path=path, rules=custom_rules
        )
    if is_folder:
        return sc.check_folder_name(name, path) if academic_mode else []
    found = sc.check_file_name(name, it["mimeType"], path)
    return found if academic_mode else [x for x in found if x[0] == "LỖI"]


def _suggest_item_fix(it: Dict[str, Any], *, custom_rules: Any, academic_mode: bool) -> str:
    is_folder = it["mimeType"] == sc.FOLDER_MIME
    if custom_rules is not None:
        return sc.normalize_name_with_rules(it["name"], is_folder=is_folder, mime=it["mimeType"], rules=custom_rules)
    return sc.safe_fix_name(it["name"], is_folder, it["mimeType"]) if academic_mode else ""


def _audit_duplicate_names(path: str, items: List[Dict[str, Any]]) -> List[Tuple[Any, ...]]:
    out: List[Tuple[Any, ...]] = []
    names = Counter(sc.nfc(it["name"]) for it in items)
    for nm, cnt in names.items():
        if cnt <= 1:
            continue
        out.extend(
            (
                "LỖI",
                "TRUNG_TEN",
                path,
                it["name"],
                it["id"],
                "Thư mục" if it["mimeType"] == sc.FOLDER_MIME else "Tệp tin",
                f"{cnt} mục cùng tên trong một thư mục",
                "",
            )
            for it in items
            if sc.nfc(it["name"]) == nm
        )
    return out


def _audit_subfolder_stts(path: str, data: Dict[str, Any], items: List[Dict[str, Any]]) -> List[Tuple[Any, ...]]:
    out: List[Tuple[Any, ...]] = []
    stts: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
    for it in items:
        if it["mimeType"] != sc.FOLDER_MIME:
            continue
        if m := RE_STT.match(it["name"]):
            stts[int(m.group(1))].append(it)
    for stt, group in stts.items():
        if len(group) > 1 and stt != 0:
            out.extend(
                ("CẢNH BÁO", "TRUNG_STT", path, it["name"], it["id"], "Thư mục", f"STT [{stt:02d}] bị dùng {len(group)} lần", "")
                for it in group
            )
    nums = sorted(n for n in stts if 0 < n < 90)
    if nums and not sc.is_in_danh_sach_tree(path):
        missing = sorted(set(range(1, nums[-1] + 1)) - set(nums))
        if missing:
            out.append(("GỢI Ý", "NHAY_STT", path, "", data.get("id", ""), "Thư mục", "Thiếu STT: " + ", ".join(f"[{n:02d}]" for n in missing[:15]), ""))
    return out


def _audit_tong_quan(
    path: str, data: Dict[str, Any], items: List[Dict[str, Any]], index: Dict[str, Any], *, root_name: str = ""
) -> List[Tuple[Any, ...]]:
    rname = root_name or VaultContext.active().name
    is_tq = path.split("/")[-1] == sc.TONG_QUAN_FOLDER
    if sc.is_in_tong_quan(path) and not is_tq:
        return []
    if is_tq:
        parent_path = path.rsplit("/", 1)[0] if "/" in path else rname
        if sc.is_in_tong_quan(parent_path):
            return []
        expected_sheet = sc.normalize_sheet_title(parent_path)
        cat_path = sc.catalog_folder_for_path(parent_path)
        cat_items = index.get(cat_path, {}).get("items", []) if cat_path != path else []
        has_sheet = any(
            it.get("mimeType") == sc.SHEET_MIME and it["name"].startswith("Danh Mục Hệ Thống - ")
            for it in [*items, *cat_items]
        )
        if not has_sheet and sc.should_have_catalog(parent_path, index).include:
            return [("CẢNH BÁO", "THIEU_DANH_MUC", path, "", data.get("id", ""), "Thư mục", f"Thiếu bảng `{expected_sheet}`", "")]
        return []
    if items and path != rname:
        has_tq = any(it["name"] == sc.TONG_QUAN_FOLDER and it["mimeType"] == sc.FOLDER_MIME for it in items)
        if not has_tq and not sc.is_excluded_catalog_folder(path):
            return [("GỢI Ý", "THIEU_TONG_QUAN", path, "", data.get("id", ""), "Thư mục", "Thư mục chưa có `[00] TỔNG QUAN`", "")]
    return []


def audit(
    index: Dict[str, Any],
    branch: Optional[str] = None,
    check_structure: bool = True,
    vault_mode: Optional[str] = None,
    rules: Any = None,
    *,
    ctx: Optional[VaultContext] = None,
) -> List[Tuple[Any, ...]]:
    """Rà soát toàn bộ chỉ mục và trả về danh sách phát hiện `(mức độ, mã, đường dẫn cha, tên, id, loại, mô tả, đề xuất)`."""
    root_name = (ctx if ctx is not None else VaultContext.active()).name
    issues: List[Tuple[Any, ...]] = []
    eff_mode = vault_mode or sc.effective_vault_mode()
    if eff_mode == "auto":
        eff_mode, _ = sc.detect_vault_layout(index, root_name=root_name)
    academic_mode = eff_mode != "general"
    custom_rules = rules
    if custom_rules is None and sc.has_custom_naming_rules():
        custom_rules, _ = sc.get_active_naming_rules(vault_mode=eff_mode)

    for path, data in index.items():
        if branch and not (path == branch or path.startswith(branch.rstrip("/") + "/")):
            continue
        if _skip_quarantine(path, branch):
            continue
        items = data.get("items", [])
        for it in items:
            found = _evaluate_item_issues(it, path, custom_rules=custom_rules, academic_mode=academic_mode)
            if not found:
                continue
            suggestion = _suggest_item_fix(it, custom_rules=custom_rules, academic_mode=academic_mode)
            kind_lbl = "Thư mục" if it["mimeType"] == sc.FOLDER_MIME else "Tệp tin"
            for sev, code, desc in found:
                issues.append((sev, code, path, it["name"], it["id"], kind_lbl, desc, suggestion if suggestion != it["name"] else ""))

        if not check_structure or ".obsidian" in path:
            continue
        issues.extend(_audit_duplicate_names(path, items))
        if academic_mode:
            issues.extend(_audit_subfolder_stts(path, data, items))
            issues.extend(_audit_tong_quan(path, data, items, index, root_name=root_name))
    return issues


def build_report(issues, index, branch, min_sev, *, ctx: Optional[VaultContext] = None):
    root_name = (ctx if ctx is not None else VaultContext.active()).name
    sev_rank = sc.SEVERITY_ORDER
    shown = [i for i in issues if sev_rank[i[0]] <= sev_rank[min_sev]]
    total_items = sum(
        len(d.get("items", [])) for p, d in index.items()
        if (not branch or p == branch or p.startswith(branch + "/")) and not _skip_quarantine(p, branch)
    )
    bad_ids = {i[4] for i in shown if i[0] == "LỖI"}
    by_code = Counter((i[0], i[1]) for i in shown)
    by_root: Counter[str] = Counter()
    for i in shown:
        parts = i[2].split("/")
        by_root[parts[1] if len(parts) > 1 else "(gốc)"] += 1

    lines = [
        "# BÁO CÁO KIỂM TRA QUY ƯỚC ĐẶT TÊN — CHUẨN V6", "",
        f"- **Thời gian:** {sc.today_vn()}",
        f"- **Phạm vi:** `{branch or root_name}`" + ("" if branch else f" *(không tính vùng cách ly `{sc.QUARANTINE_FOLDER}`)*"),
        f"- **Tổng số mục đã rà soát:** `{sc.fmt_int(total_items)}`",
        f"- **Số mục có LỖI:** `{sc.fmt_int(len(bad_ids))}` (tỷ lệ đạt chuẩn ≈ **{100 - 100 * len(bad_ids) / max(total_items, 1):.2f}%**)",
        f"- **Tổng số phát hiện (từ mức {min_sev} trở lên):** `{sc.fmt_int(len(shown))}`", "",
        "## 1. Thống kê theo mã lỗi", "",
        sc.md_table(["Mức độ", "Mã", "Số lượng"], [(s, f"`{c}`", sc.fmt_int(n)) for (s, c), n in sorted(by_code.items(), key=lambda x: (sev_rank[x[0][0]], -x[1]))], ["l", "l", "r"]), "",
        "## 2. Thống kê theo nhánh gốc", "",
        sc.md_table(["Nhánh", "Số phát hiện"], [(f"`{k}`", sc.fmt_int(v)) for k, v in by_root.most_common()], ["l", "r"]), "",
        "## 3. Ví dụ tiêu biểu (tối đa 15 mục mỗi mã)", "",
    ]
    per_code: Dict[str, List[Tuple[Any, ...]]] = defaultdict(list)
    for i in shown:
        if len(per_code[i[1]]) < 15:
            per_code[i[1]].append(i)
    for (sev, code), _ in sorted(by_code.items(), key=lambda x: (sev_rank[x[0][0]], -x[1])):
        lines += [
            f"### `{code}` ({sev})", "",
            sc.md_table(["Tên hiện tại", "Thư mục cha", "Mô tả", "Đề xuất an toàn"], [(f"`{i[3]}`" if i[3] else "—", f"`{i[2].replace(root_name + '/', '')}`", i[6], f"`{i[7]}`" if i[7] else "—") for i in per_code[code]]),
            "",
        ]
    lines += ["---", "", "> Lỗi cơ học sửa an toàn bằng `--sua-an-toan --thuc-thi`."]
    return "\n".join(lines), shown


def build_fix_plan(index, branch, rules=None):
    plan = []
    custom_rules = rules
    if custom_rules is None and sc.has_custom_naming_rules():
        custom_rules, _ = sc.get_active_naming_rules()
    for path, data in index.items():
        if branch and not (path == branch or path.startswith(branch.rstrip("/") + "/")):
            continue
        if _skip_quarantine(path, branch) or ".obsidian" in path:
            continue
        items = data.get("items", [])
        taken = {sc.nfc(it["name"]) for it in items}
        for it in items:
            is_folder = it["mimeType"] == sc.FOLDER_MIME
            if it["name"].startswith(".") or (
                not is_folder
                and (
                    sc.is_tech_exception(path, it["name"])
                    or it["name"].startswith("Danh Mục Hệ Thống - ")
                    or re.match(r"^[A-Za-zÀ-ỹ]+_\d{6,8}_", it["name"])
                )
            ):
                continue
            new = sc.normalize_name_with_rules(it["name"], is_folder=is_folder, mime=it["mimeType"], rules=custom_rules) if custom_rules is not None else sc.safe_fix_name(it["name"], is_folder, it["mimeType"])
            if not new or new == it["name"] or (sc.nfc(new) in taken and sc.nfc(new) != sc.nfc(it["name"])):
                continue
            taken.add(sc.nfc(new))
            plan.append({"id": it["id"], "path": path, "old_name": it["name"], "new_name": new, "kind": "folder" if is_folder else "file"})
    return plan


def execute_plan(plan, index, workers=8, chunk=8):
    drive = sc.create_drive()
    log_path = sc.data_dir() / "executed_safe_fixes.json"
    executed = sc.read_json(log_path, {}) or {}
    pending = [p for p in plan if executed.get(p["id"], {}).get("new_name") != p["new_name"]]
    sc.log(f"Đã làm trước đó: {len(plan) - len(pending)} | Cần thực hiện: {len(pending)}")
    chunks = [pending[i : i + chunk] for i in range(0, len(pending), chunk)]
    _, by_id = sc.build_id_map(index)
    ok = fail = 0
    t0 = time.time()
    with cf.ThreadPoolExecutor(max_workers=workers) as pool:
        futs = {pool.submit(drive.batch_rename, [(p["id"], p["new_name"]) for p in ch]): ch for ch in chunks}
        for n, fut in enumerate(cf.as_completed(futs), 1):
            plan_by_id = {p["id"]: p for p in futs[fut]}
            for fid, success, err in fut.result():
                p = plan_by_id[fid]
                if success:
                    ok += 1
                    executed[fid] = {"old_name": p["old_name"], "new_name": p["new_name"], "ts": int(time.time())}
                    if fid in by_id:
                        by_id[fid][1]["name"] = p["new_name"]
                else:
                    fail += 1
                    sc.log(f"  ! {p['old_name']} → {p['new_name']}: {err[:150]}")
            if n % 25 == 0 or n == len(chunks):
                sc.write_json(log_path, executed)
                sc.log(f"  → {ok + fail}/{len(pending)} | thành công {ok} | lỗi {fail} | {(ok + fail) / max(time.time() - t0, 1e-6):.1f} mục/giây")
    sc.write_json(log_path, executed)
    sc.save_index(index)
    sc.log(f"Hoàn tất: {ok} thành công, {fail} lỗi.")


def main():
    ap = argparse.ArgumentParser(description="Kiểm tra quy ước đặt tên Chuẩn V6/V8 cho [A] STORAGE.")
    ap.add_argument("--nhanh", help="Chỉ kiểm tra một nhánh, ví dụ \"[01] HỌC THUẬT\"")
    ap.add_argument("--muc-do", choices=["LỖI", "CẢNH BÁO", "GỢI Ý"], default="GỢI Ý")
    ap.add_argument("--bo-qua-cau-truc", action="store_true")
    ap.add_argument("--sua-an-toan", action="store_true")
    ap.add_argument("--thuc-thi", action="store_true")
    ap.add_argument("--dong-y", action="store_true")
    ap.add_argument("--tai-len", action="store_true")
    ap.add_argument("--luong", type=int, default=8)
    args = ap.parse_args()

    index = sc.load_index()
    root_name = VaultContext.active().name
    branch = sc.normalize_branch(args.nhanh)
    if branch == root_name:
        branch = None

    sc.log("Đang rà soát chỉ mục...")
    issues = audit(index, branch, check_structure=not args.bo_qua_cau_truc)
    issues.sort(key=lambda i: (sc.SEVERITY_ORDER[i[0]], i[1], i[2], i[3]))
    report, shown = build_report(issues, index, branch, args.muc_do)

    base = f"Báo Cáo Kiểm Tra Quy Ước - Storage, {sc.today_vn()}"
    md_path = sc.reports_dir() / f"{base}.md"
    csv_path = sc.reports_dir() / f"{base}.csv"
    md_path.write_text(report, encoding="utf-8")
    sc.write_csv(csv_path, ["Mức độ", "Mã", "Thư mục cha", "Tên", "ID", "Loại", "Mô tả", "Đề xuất an toàn", "URL"], [(*i, sc.drive_url(i[4], sc.FOLDER_MIME if i[5] == "Thư mục" else "")) for i in shown])
    cnt = Counter(i[0] for i in shown)
    sc.log(f"Phát hiện: {cnt.get('LỖI', 0)} LỖI | {cnt.get('CẢNH BÁO', 0)} CẢNH BÁO | {cnt.get('GỢI Ý', 0)} GỢI Ý")
    sc.log(f"Báo cáo: {md_path}\nChi tiết: {csv_path}")

    if args.tai_len:
        fid = sc.publish_file(sc.create_drive(), md_path, sc.nhat_ki_id())
        sc.log(f"Đã tải báo cáo lên [02] NHẬT KÍ: {sc.drive_url(fid)}")

    if args.sua_an_toan:
        plan = build_fix_plan(index, branch)
        plan_path = sc.data_dir() / "planned_safe_fixes.json"
        sc.write_json(plan_path, plan)
        kinds = Counter(p["kind"] for p in plan)
        sc.log(f"\nKế hoạch sửa an toàn: {len(plan)} mục ({kinds.get('folder', 0)} thư mục, {kinds.get('file', 0)} tệp) → {plan_path}")
        if args.thuc_thi and plan and sc.confirm(f"Áp dụng {len(plan)} thao tác đổi tên lên Drive?", args.dong_y):
            execute_plan(plan, index, workers=args.luong)


if __name__ == "__main__":
    main()
