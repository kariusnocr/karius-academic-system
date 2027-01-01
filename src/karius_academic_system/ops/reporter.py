#!/usr/bin/env python3
"""Báo cáo thống kê, sức khỏe kho (Health Score) & nhật kí biến động — KAS."""

from __future__ import annotations

import argparse
import datetime as dt
import gzip
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Callable, Dict, List, Optional, Set, Tuple

from karius_academic_system import core as sc
from karius_academic_system.core.context import VaultContext

CATEGORIES: List[Tuple[str, Callable[[str, str], bool]]] = [
    ("Thư mục", lambda m, e: m == sc.FOLDER_MIME),
    ("Shortcut", lambda m, e: m == sc.SHORTCUT_MIME),
    ("Google Docs/Sheets/Slides", lambda m, e: m.startswith("application/vnd.google-apps")),
    ("PDF", lambda m, e: e == "pdf" or m == "application/pdf"),
    ("Sách điện tử (EPUB/MOBI/AZW/DJVU/PRC)", lambda m, e: e in {"epub", "mobi", "azw3", "djvu", "prc"}),
    ("Văn bản Office", lambda m, e: e in {"doc", "docx", "xls", "xlsx", "ppt", "pptx", "odt", "ods", "odp", "rtf"}),
    ("Markdown / Văn bản thô", lambda m, e: e in {"md", "txt", "csv", "tsv", "tex"} or m.startswith("text/")),
    ("Âm thanh", lambda m, e: m.startswith("audio/")),
    ("Video", lambda m, e: m.startswith("video/")),
    ("Hình ảnh", lambda m, e: m.startswith("image/")),
    ("Tệp nén", lambda m, e: e in {"zip", "rar", "7z", "gz", "tar"} or any(k in m for k in ("zip", "rar", "compressed"))),
    ("Mã nguồn / Cấu hình", lambda m, e: e in {"py", "json", "js", "ts", "ipynb", "sh", "yaml", "yml", "xml", "html", "opf"}),
]

_EXCLUDE_DEDUP = tuple(sc.load_config().get("dedup", {}).get(
    "exclude_markers", ("[A] STORAGE/[99] KIỂM TRA", "/[00] TỔNG QUAN", ".obsidian", "MÃ NGUỒN PYTHON", "DỰ ÁN SỐ HÓA")
))
_COPY_RE = re.compile(r"(,?\s*(?<!phien )(?:ban)\s*\d{1,3}$)|(\(\d{1,3}\)$)|(^copy of\s+)|(\s+copy$)", re.I)


def category(it: dict) -> str:
    _, ext = sc.split_ext(it["name"], it["mimeType"])
    ext = ext.lower()
    for name, fn in CATEGORIES:
        if fn(it["mimeType"], ext):
            return name
    return "Khác"


def short(p: str, *, ctx: Optional[VaultContext] = None) -> str:
    root_name = (ctx if ctx is not None else VaultContext.active()).name
    return p.replace(root_name + "/", "") if p != root_name else p


def branch_at(path: str, level: int) -> Optional[str]:
    parts = path.split("/")
    return "/".join(parts[1 : level + 1]) if len(parts) > level else None


def _scan_folder_health(
    path: str,
    items: List[dict],
    err_ids: Set[str],
    warn_ids: Set[str],
    by_size_key: defaultdict[Tuple[int, str, str], List[int]],
) -> Tuple[int, int, int, int, int]:
    trung_ten = sum(c for c in Counter(sc.nfc(it.get("name", "")) for it in items).values() if c > 1) if ".obsidian" not in path else 0
    tq_dups = 0
    if path.endswith("/" + sc.TONG_QUAN_FOLDER):
        tqs = sum(1 for it in items if it.get("mimeType") != sc.FOLDER_MIME and it.get("name") == "TongQuan.md")
        tq_dups = max(0, tqs - 1)
    shortcuts = total_bytes = 0
    skip_dedup = any(m in path for m in _EXCLUDE_DEDUP)
    for it in items:
        mime = it.get("mimeType", "")
        is_f = mime == sc.FOLDER_MIME
        if mime == sc.SHORTCUT_MIME:
            shortcuts += 1
        elif not is_f:
            sz = int(it.get("size") or 0)
            total_bytes += sz
            if sz > 0 and mime not in sc.GOOGLE_NATIVE_MIMES and not skip_dedup:
                base, ext = sc.split_ext(it["name"], mime)
                b = _COPY_RE.sub("", sc.strip_accents(sc.nfc(base)).lower().strip()).strip(" ,-_")
                if k := re.sub(r"[^a-z0-9]+", "", b):
                    by_size_key[(sz, k, ext.lower())].append(sz)
        for sev, _, _ in (sc.check_folder_name(it["name"], path) if is_f else sc.check_file_name(it["name"], mime, path)):
            (err_ids if sev == "LỖI" else warn_ids if sev == "CẢNH BÁO" else set()).add(it["id"])
    return len(items), trung_ten, tq_dups, shortcuts, total_bytes


def _count_empty_folders(index: dict, root_name: str) -> int:
    empty_set: Set[str] = set()
    for path in sorted(index.keys(), key=lambda p: (-p.count("/"), p)):
        if path == root_name or any(m in (path + "/") for m in _EXCLUDE_DEDUP):
            continue
        direct = [it for it in index[path].get("items", []) if it.get("name") != sc.TONG_QUAN_FOLDER]
        if any(it.get("mimeType") != sc.FOLDER_MIME for it in direct):
            continue
        subs = [it for it in direct if it.get("mimeType") == sc.FOLDER_MIME]
        if not subs or all(f"{path}/{sf['name']}" in empty_set for sf in subs):
            empty_set.add(path)
    return len(empty_set)


def compute_health_metrics(index: dict) -> dict:
    """Tính các chỉ số Sức khỏe Kho (0–100) trên phần kho hoạt động."""
    tot_items = quarantined_items = trung_ten = tq_dups = shortcuts = total_bytes = 0
    err_ids: Set[str] = set()
    warn_ids: Set[str] = set()
    by_size_key: defaultdict[Tuple[int, str, str], List[int]] = defaultdict(list)

    for path, data in index.items():
        items = data.get("items", [])
        if sc.is_quarantine_path(path):
            quarantined_items += sum(1 for it in items if it.get("mimeType") != sc.FOLDER_MIME)
            continue
        cnt, tt, tqd, sh, tb = _scan_folder_health(path, items, err_ids, warn_ids, by_size_key)
        tot_items, trung_ten, tq_dups, shortcuts, total_bytes = tot_items + cnt, trung_ten + tt, tq_dups + tqd, shortcuts + sh, total_bytes + tb

    dup_groups = sum(1 for g in by_size_key.values() if len(g) > 1)
    dup_extra = sum(len(g) - 1 for g in by_size_key.values() if len(g) > 1)
    dup_waste = sum(g[0] * (len(g) - 1) for g in by_size_key.values() if len(g) > 1)
    empty_folders = _count_empty_folders(index, VaultContext.active().name)
    sc_cache = sc.read_json(sc.shortcut_cache_path(), {}) or {}
    broken_sc = sum(1 for v in sc_cache.values() if v.get("targetStatus") in ("broken", "trashed"))

    v6_rate = 1.0 - (len(err_ids) / max(tot_items, 1))
    score = round(
        45.0 * v6_rate
        + 25.0 * (1.0 - min(1.0, (trung_ten / max(tot_items, 1)) * 8.0))
        + 15.0 * (1.0 - min(1.0, (dup_waste / max(total_bytes, 1)) * 15.0))
        + 15.0 * (1.0 - min(1.0, ((empty_folders + broken_sc) / max(len(index), 1)) * 5.0)),
        1,
    )
    return {
        "score": score, "total_items": tot_items, "quarantined_items": quarantined_items,
        "total_folders": len(index), "total_bytes": total_bytes, "error_items": len(err_ids),
        "warning_items": len(warn_ids), "v6_pct": round(100.0 * v6_rate, 2),
        "trung_ten_items": trung_ten, "tongquan_dup_pairs": tq_dups, "dup_groups": dup_groups,
        "dup_extra_files": dup_extra, "dup_waste_bytes": dup_waste, "shortcuts": shortcuts,
        "cached_broken_shortcuts": broken_sc, "empty_folders": empty_folders,
    }


def _snapshot_trend(limit: int = 5) -> List[Tuple[str, str, str, str, str, str]]:
    rows: List[Tuple[str, str, str, str, str, str]] = []
    for sp in sorted(sc.snapshots_dir().glob("storage_index_*.json*"))[-limit:]:
        try:
            meta, idx = load_snapshot(sp)
            hm = compute_health_metrics(idx)
            rows.append((
                str(meta.get("scanned_iso") or meta.get("scanned_at") or sp.name),
                sc.fmt_int(hm["total_folders"]), sc.fmt_int(hm["total_items"] - hm["total_folders"]),
                sc.human_size(hm["total_bytes"]), f"{hm['v6_pct']:.2f}%", f"{hm['score']:.1f}/100",
            ))
        except Exception:
            continue
    return rows


def stats_report(index: dict, recent_days: int, top_n: int) -> str:
    lvl1: defaultdict[str, List[int]] = defaultdict(lambda: [0, 0, 0])
    lvl2: defaultdict[str, List[int]] = defaultdict(lambda: [0, 0, 0])
    cats: defaultdict[str, List[int]] = defaultdict(lambda: [0, 0])
    files: List[Tuple[int, str, dict]] = []
    folder_size: defaultdict[str, int] = defaultdict(int)
    recent: List[Tuple[str, str, dict]] = []
    cutoff = (dt.datetime.now(dt.UTC) - dt.timedelta(days=recent_days)).strftime("%Y-%m-%dT%H:%M:%S")
    tot_f = tot_d = tot_b = 0

    for path, it in sc.iter_items(index):
        full, is_dir = f"{path}/{it['name']}", it["mimeType"] == sc.FOLDER_MIME
        size = 0 if is_dir else int(it.get("size") or 0)
        c = category(it)
        cats[c][0] += 1
        cats[c][1] += size
        for lvl, bucket in ((1, lvl1), (2, lvl2)):
            b = branch_at(full if is_dir else path, lvl)
            if b is not None and not (is_dir and full.count("/") == lvl):
                bucket[b][0 if is_dir else 1] += 1
                bucket[b][2] += size
        if is_dir:
            tot_d += 1
            continue
        tot_f, tot_b = tot_f + 1, tot_b + size
        files.append((size, path, it))
        p = path
        while True:
            folder_size[p] += size
            if "/" not in p:
                break
            p = p.rsplit("/", 1)[0]
        if it.get("modifiedTime", "") >= cutoff and not sc.is_in_tong_quan(path):
            recent.append((it["modifiedTime"], path, it))

    files.sort(key=lambda x: -x[0])
    recent.sort(key=lambda x: x[0], reverse=True)
    heavy = sorted(((s, p) for p, s in folder_size.items() if p.count("/") >= 2), reverse=True)
    hm = compute_health_metrics(index)
    grade = "Xuất sắc" if hm["score"] >= 90 else ("Tốt" if hm["score"] >= 75 else "Cần tối ưu")

    lines = [
        "# BÁO CÁO THỐNG KÊ VÀ SỨC KHỎE KHO — STORAGE", "",
        f"- **Thời gian:** {sc.today_vn()} | **Thư mục:** `{sc.fmt_int(tot_d)}` | **Tệp:** `{sc.fmt_int(tot_f)}` | **Dung lượng:** `{sc.human_size(tot_b)}`",
        f"- **Health Score:** **`{hm['score']:.1f}/100`** (*{grade}*) | Chuẩn V6: `{hm['v6_pct']:.2f}%` | Lỗi: `{hm['error_items']}` | Trùng tên: `{hm['trung_ten_items']}` | Trùng lặp: `{hm['dup_groups']}` nhóm (`{sc.human_size(hm['dup_waste_bytes'])}`) | Rỗng: `{hm['empty_folders']}`",
        "",
    ]
    trend = _snapshot_trend(5)
    if trend:
        lines.extend(["## Xu hướng", "", sc.md_table(["Mốc (UTC)", "Thư mục", "Tệp", "Dung lượng", "V6", "Health Score"], trend, ["l", "r", "r", "r", "r", "r"]), ""])
    lines.extend([
        "## 1. Nhánh cấp 1", "",
        sc.md_table(["Nhánh", "Thư mục", "Tệp", "Dung lượng"], [(f"`{k}`", sc.fmt_int(v[0]), sc.fmt_int(v[1]), sc.human_size(v[2])) for k, v in sorted(lvl1.items())], ["l", "r", "r", "r"]), "",
        "## 2. Nhánh cấp 2", "",
        sc.md_table(["Nhánh", "Thư mục", "Tệp", "Dung lượng"], [(f"`{k}`", sc.fmt_int(v[0]), sc.fmt_int(v[1]), sc.human_size(v[2])) for k, v in sorted(lvl2.items())], ["l", "r", "r", "r"]), "",
        "## 3. Nhóm định dạng", "",
        sc.md_table(["Nhóm", "Số lượng", "Dung lượng"], [(k, sc.fmt_int(v[0]), sc.human_size(v[1])) for k, v in sorted(cats.items(), key=lambda x: -x[1][1])], ["l", "r", "r"]), "",
        f"## 4. Top {top_n} tệp lớn nhất", "",
        sc.md_table(["Dung lượng", "Tệp", "Thư mục"], [(sc.human_size(s), f"[{it['name']}]({sc.drive_url(it['id'], it['mimeType'])})", f"`{short(p)}`") for s, p, it in files[:top_n]], ["r", "l", "l"]), "",
        f"## 5. Top {top_n} thư mục nặng nhất", "",
        sc.md_table(["Dung lượng", "Thư mục"], [(sc.human_size(s), f"`{short(p)}`") for s, p in heavy[:top_n]], ["r", "l"]), "",
        f"## 6. Cập nhật trong {recent_days} ngày ({sc.fmt_int(len(recent))} tệp)", "",
        sc.md_table(["Thời điểm (UTC)", "Tệp", "Thư mục"], [(t[:16].replace("T", " "), f"`{it['name']}`", f"`{short(p)}`") for t, p, it in recent[:100]]) if recent else "_Không có._",
    ])
    return "\n".join(lines)


def load_snapshot(path: Path | str) -> Tuple[dict, dict]:
    p = Path(path)
    with (gzip.open if p.suffix == ".gz" else open)(p, "rt", encoding="utf-8") as f:
        data = json.load(f)
    return (data.get("meta", {}), data["folders"]) if isinstance(data, dict) and "folders" in data else ({}, data)


def flatten(index: dict) -> Dict[str, Tuple[str, dict]]:
    return {it["id"]: (path, it) for path, it in sc.iter_items(index)}


def diff_report(a_path: Path | str, b_path: Path | str) -> Tuple[str, Tuple[int, int, int, int], List[Tuple]]:
    _, ia = load_snapshot(a_path)
    _, ib = load_snapshot(b_path)
    fa, fb = flatten(ia), flatten(ib)
    added = sorted((fb[k] for k in fb.keys() - fa.keys()), key=lambda x: (x[0], x[1]["name"]))
    removed = sorted((fa[k] for k in fa.keys() - fb.keys()), key=lambda x: (x[0], x[1]["name"]))
    renamed, moved = [], []
    for k in fa.keys() & fb.keys():
        (pa, ita), (pb, itb) = fa[k], fb[k]
        if ita["name"] != itb["name"]:
            renamed.append((pb, ita["name"], itb["name"], itb))
        if ia.get(pa, {}).get("id") != ib.get(pb, {}).get("id"):
            moved.append((pa, pb, itb))
    renamed.sort(key=lambda x: (x[0], x[2]))
    moved.sort(key=lambda x: (x[1], x[2]["name"]))

    def _kind(it: dict) -> str:
        return "Thư mục" if it["mimeType"] == sc.FOLDER_MIME else "Tệp tin"

    csv_rows: List[Tuple] = [
        *[("THÊM MỚI", _kind(it), "", it["name"], "", p, it["id"], it.get("size") or 0) for p, it in added],
        *[("MẤT / CHUYỂN RA NGOÀI", _kind(it), it["name"], "", p, "", it["id"], it.get("size") or 0) for p, it in removed],
        *[("ĐỔI TÊN", _kind(it), o, n, p, p, it["id"], it.get("size") or 0) for p, o, n, it in renamed],
        *[("DI CHUYỂN", _kind(it), it["name"], it["name"], pa, pb, it["id"], it.get("size") or 0) for pa, pb, it in moved],
    ]
    size_delta = sum((it.get("size") or 0) for _, it in added) - sum((it.get("size") or 0) for _, it in removed)
    md = "\n".join([
        "# NHẬT KÍ BIẾN ĐỘNG KHO — STORAGE", "",
        f"- **Lập ngày:** {sc.today_vn()} | **Trước:** `{Path(a_path).name}` | **Sau:** `{Path(b_path).name}`",
        f"- **Thêm:** `{len(added)}` | **Mất:** `{len(removed)}` | **Đổi tên:** `{len(renamed)}` | **Di chuyển:** `{len(moved)}` | **Delta:** `{'+' if size_delta >= 0 else '-'}{sc.human_size(abs(size_delta))}`",
        f"- **Tổng dòng CSV:** `{len(csv_rows)}`",
    ])
    return md, (len(added), len(removed), len(renamed), len(moved)), csv_rows


def main() -> None:
    ap = argparse.ArgumentParser(description="Báo cáo thống kê, sức khỏe kho & nhật kí biến động.")
    ap.add_argument("--gan-day", type=int, default=7)
    ap.add_argument("--top", type=int, default=30)
    ap.add_argument("--so-sanh", nargs=2, metavar=("TRUOC", "SAU"))
    ap.add_argument("--bo-qua-bien-dong", action="store_true")
    ap.add_argument("--tai-len", action="store_true")
    args = ap.parse_args()

    outputs: List[Path] = []
    stats_md = sc.reports_dir() / f"Báo Cáo Thống Kê Kho - Storage, {sc.today_vn()}.md"
    stats_md.write_text(stats_report(sc.load_index(), args.gan_day, args.top), encoding="utf-8")
    outputs.append(stats_md)
    sc.log(f"Báo cáo thống kê: {stats_md}")

    if not args.bo_qua_bien_dong:
        snaps = sorted(sc.snapshots_dir().glob("storage_index_*.json*"))
        a, b = tuple(args.so_sanh) if args.so_sanh else ((snaps[-2], snaps[-1]) if len(snaps) >= 2 else (None, None))
        if a and b:
            md, counts, csv_rows = diff_report(a, b)
            diff_md = sc.reports_dir() / f"Nhật Kí Biến Động Kho - Storage, {sc.today_vn()}.md"
            diff_csv = sc.reports_dir() / f"Nhật Kí Biến Động Kho - Storage, {sc.today_vn()}.csv"
            diff_md.write_text(md, encoding="utf-8")
            sc.write_csv(diff_csv, ["Loại biến động", "Phân loại", "Tên cũ", "Tên mới", "Thư mục cũ", "Thư mục mới", "ID", "Dung lượng (B)"], csv_rows)
            outputs.extend([diff_md, diff_csv])
            sc.log(f"Nhật kí biến động: {diff_md} (+{counts[0]}/-{counts[1]}/ren {counts[2]}/mv {counts[3]})")

    if args.tai_len:
        drive = sc.create_drive()
        for p in outputs:
            sc.log(f"Đã đăng: {p.name} → {sc.drive_url(sc.publish_file(drive, p, sc.nhat_ki_id()))}")
