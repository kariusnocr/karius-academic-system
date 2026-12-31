"""CLI command `experience` (`kas experience`): Accumulated Development Experience Store (ADR-006)."""

from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
from typing import List

from karius_academic_system import core as sc
from karius_academic_system.ops.experience_store import CATEGORY_DIRS, VALID_STATUSES, VALID_SYNC_DIRECTIONS, ExperienceStore


def _csv_items(raw: str) -> List[str]:
    return [x.strip() for x in str(raw or "").split(",") if x.strip()]


def _build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="kas experience", description="Kho Kinh nghiệm Tích lũy Zero-Leak (ADR-006).")
    ap.add_argument("--dir", dest="experience_dir", default="", help="Thư mục Kho Kinh nghiệm (tùy chọn)")
    ap.add_argument("--cache-dir", dest="cache_dir", default="", help="Thư mục cache SQLite FTS5 cục bộ (tùy chọn)")
    sub = ap.add_subparsers(dest="action", required=True)

    p_init = sub.add_parser("init", help="Khởi tạo 5 thư mục kinh nghiệm, manifest & bài học Genesis")
    p_init.add_argument("--no-genesis", action="store_true", help="Không nạp sẵn 5 bài học Genesis")
    p_init.add_argument("--json", action="store_true", dest="as_json")

    p_add = sub.add_parser("add", help="Thêm bản ghi kinh nghiệm mới qua Cổng Kiểm duyệt Zero-Leak")
    p_add.add_argument("--category", "-c", choices=list(CATEGORY_DIRS), default="decisions")
    p_add.add_argument("--title", "-t", required=True)
    p_add.add_argument("--body", "-b", required=True)
    p_add.add_argument("--tags", default="", help="Danh sách thẻ cách nhau bằng dấu phẩy")
    p_add.add_argument("--applies-to", dest="applies_to", default="", help="Đường dẫn/mô-đun áp dụng cách nhau bằng dấu phẩy")
    p_add.add_argument("--confidence", type=float, default=0.9)
    p_add.add_argument("--status", choices=sorted(VALID_STATUSES), default="active")
    p_add.add_argument("--json", action="store_true", dest="as_json")

    p_get = sub.add_parser("get", help="Đọc chi tiết một bản ghi kinh nghiệm theo record_id")
    p_get.add_argument("record_id")
    p_get.add_argument("--json", action="store_true", dest="as_json")

    p_ls = sub.add_parser("list", help="Liệt kê các bản ghi kinh nghiệm")
    p_ls.add_argument("--category", "-c", choices=list(CATEGORY_DIRS), default=None)
    p_ls.add_argument("--status", choices=sorted(VALID_STATUSES), default=None)
    p_ls.add_argument("--limit", type=int, default=50)
    p_ls.add_argument("--json", action="store_true", dest="as_json")

    p_sr = sub.add_parser("search", help="Tìm kiếm toàn văn FTS5 trên Kho Kinh nghiệm")
    p_sr.add_argument("query")
    p_sr.add_argument("--category", "-c", choices=list(CATEGORY_DIRS), default=None)
    p_sr.add_argument("--status", choices=sorted(VALID_STATUSES), default=None)
    p_sr.add_argument("--limit", type=int, default=20)
    p_sr.add_argument("--json", action="store_true", dest="as_json")

    p_sy = sub.add_parser("sync", help="Đồng bộ Zero-Leak với kho từ xa (mặc định chạy thử dry-run)")
    p_sy.add_argument("--remote", default="", help="URI kho từ xa (file://, gdrive://, webdav://, s3://, rclone:...)")
    p_sy.add_argument("--direction", choices=sorted(VALID_SYNC_DIRECTIONS), default="bidirectional")
    p_sy.add_argument("--execute", "--thuc-thi", dest="execute", action="store_true", help="Thực thi đồng bộ thật")
    p_sy.add_argument("--json", action="store_true", dest="as_json")

    p_ex = sub.add_parser("export", help="Xuất gói ZIP di động đã kiểm duyệt Zero-Leak (không chứa tệp SQLite)")
    p_ex.add_argument("output", help="Đường dẫn tệp .zip đích")
    p_ex.add_argument("--json", action="store_true", dest="as_json")

    p_dr = sub.add_parser("drafts", help="Xem, phê duyệt hoặc từ chối bản nháp kinh nghiệm (_drafts)")
    grp = p_dr.add_mutually_exclusive_group()
    grp.add_argument("--approve", metavar="DRAFT_ID", default="", help="Phê duyệt và đưa bản nháp vào danh mục hoạt động")
    grp.add_argument("--reject", metavar="DRAFT_ID", default="", help="Từ chối và xóa bản nháp")
    p_dr.add_argument("--json", action="store_true", dest="as_json")

    p_be = sub.add_parser("bench-evo", help="Chạy kiểm chuẩn Evo-Memory Bench (Gate 3: Regret, OWASP ASI06, Merkle 10k)")
    p_be.add_argument("--json", action="store_true", dest="as_json")
    return ap


def _handle_drafts(store: ExperienceStore, args: argparse.Namespace) -> int:
    try:
        if args.approve:
            res = store.approve_draft(args.approve)
            if args.as_json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                sc.log(f"[EXPERIENCE] Đã phê duyệt bản nháp `{res['draft_id']}` -> `{res['record_id']}` ({res['rel_path']}).")
            return 0
        if args.reject:
            res = store.reject_draft(args.reject)
            if args.as_json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                sc.log(f"[EXPERIENCE] Đã từ chối và xóa bản nháp `{res['draft_id']}`.")
            return 0
    except (KeyError, ValueError) as exc:
        if args.as_json:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        else:
            sc.log(f"[LỖI] {exc}")
        return 1

    drafts = store.list_drafts()
    if args.as_json:
        print(json.dumps({"ok": True, "count": len(drafts), "drafts": drafts}, ensure_ascii=False, indent=2))
    else:
        sc.log(f"[EXPERIENCE] {len(drafts)} bản nháp đang chờ duyệt:")
        for d in drafts:
            sc.log(f"  - [{d['category']}] {d['draft_id']} | {d['title']} (confidence={d['confidence']})")
    return 0


def _handle_init(store: ExperienceStore, args: argparse.Namespace) -> int:
    res = store.init_store(seed_genesis=not args.no_genesis)
    if args.as_json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        sc.log(f"[EXPERIENCE] Khởi tạo thành công tại {res['experience_dir']} ({res['record_count']} bản ghi).")
    return 0


def _handle_add(store: ExperienceStore, args: argparse.Namespace) -> int:
    res = store.add_record(
        args.category,
        args.title,
        args.body,
        tags=_csv_items(args.tags),
        applies_to=_csv_items(args.applies_to),
        confidence=args.confidence,
        status=args.status,
    )
    if args.as_json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        sc.log(f"[EXPERIENCE] Đã lưu `{res['record_id']}` -> {res['rel_path']} (redactions={res['redactions_applied']}).")
    return 0


def _handle_get(store: ExperienceStore, args: argparse.Namespace) -> int:
    rec = store.get_record(args.record_id)
    if rec is None:
        sc.log(f"[LỖI] Không tìm thấy bản ghi `{args.record_id}`.")
        return 1
    if args.as_json:
        print(json.dumps({"ok": True, "record": rec.to_dict()}, ensure_ascii=False, indent=2))
    else:
        sc.log(f"[{rec.category}] {rec.title} ({rec.record_id})\n{rec.body}")
    return 0


def _handle_list(store: ExperienceStore, args: argparse.Namespace) -> int:
    recs = store.list_records(category=args.category, status=args.status, limit=args.limit)
    if args.as_json:
        print(json.dumps({"ok": True, "count": len(recs), "records": [r.to_dict() for r in recs]}, ensure_ascii=False, indent=2))
    else:
        sc.log(f"[EXPERIENCE] {len(recs)} bản ghi:")
        for r in recs:
            sc.log(f"  - [{r.category}] {r.record_id} | {r.title} ({r.status})")
    return 0


def _handle_search(store: ExperienceStore, args: argparse.Namespace) -> int:
    hits = store.search(args.query, category=args.category, limit=args.limit, status=args.status)
    if args.as_json:
        print(json.dumps({"ok": True, "count": len(hits), "results": hits}, ensure_ascii=False, indent=2))
    else:
        sc.log(f"[EXPERIENCE] Tìm thấy {len(hits)} kết quả cho `{args.query}`:")
        for h in hits:
            sc.log(f"  - [{h['category']}] {h['record_id']} | {h['title']}")
    return 0


def _handle_sync(store: ExperienceStore, args: argparse.Namespace) -> int:
    res = store.sync_with_remote(remote_uri=args.remote, direction=args.direction, dry_run=not args.execute)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ok") else 1


def _handle_export(store: ExperienceStore, args: argparse.Namespace) -> int:
    res = store.export_bundle(args.output)
    if args.as_json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        sc.log(f"[EXPERIENCE] Đã xuất {res['exported_count']} bản ghi ra {res['output_path']}.")
    return 0


def _handle_bench_evo(store: ExperienceStore, args: argparse.Namespace) -> int:
    del store
    bench_path = Path(__file__).resolve().parents[4] / "benchmarks" / "evo_memory_bench.py"
    if not bench_path.is_file():
        print(json.dumps({"ok": False, "error": f"Không tìm thấy tệp kiểm chuẩn: {bench_path}"}, ensure_ascii=False, indent=2))
        return 1
    spec = importlib.util.spec_from_file_location("kas_evo_memory_bench", str(bench_path))
    if spec is None or spec.loader is None:
        print(json.dumps({"ok": False, "error": "Không thể nạp mô-đun evo_memory_bench.py"}, ensure_ascii=False, indent=2))
        return 1
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    report = mod.run_evo_memory_benchmark()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report.get("passed") else 1


_ACTION_HANDLERS = {
    "init": _handle_init,
    "add": _handle_add,
    "get": _handle_get,
    "list": _handle_list,
    "search": _handle_search,
    "sync": _handle_sync,
    "export": _handle_export,
    "drafts": _handle_drafts,
    "bench-evo": _handle_bench_evo,
}


def cmd_experience(argv: List[str]) -> int:
    args = _build_parser().parse_args(argv)
    store = ExperienceStore(
        experience_dir=args.experience_dir or None,
        cache_dir=args.cache_dir or None,
    )
    handler = _ACTION_HANDLERS.get(args.action)
    return handler(store, args) if handler is not None else 1


__all__ = ["cmd_experience"]
