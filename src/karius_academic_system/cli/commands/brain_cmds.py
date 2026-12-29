"""CLI commands for Pillar 3 Knowledge Network (`brain`, `danh-muc`, `trich-dan`, `tra-cuu`, `sao-chep-di-chuyen`)."""

from __future__ import annotations

import argparse
import json
from typing import List

from karius_academic_system import core as sc
from karius_academic_system.cli.pipelines import invoke_module_in_process
from karius_academic_system.core.context import VaultContext
from karius_academic_system.core.utils import now_utc_iso


def cmd_brain(argv: List[str]) -> int:
    if argv and argv[0] == "systematize":
        ap = argparse.ArgumentParser(prog="kas brain systematize", description="Hệ thống hóa kho tri thức & xuất sơ đồ đồ thị.")
        ap.add_argument("mode", nargs="?", choices=["report", "auto-link", "export-diagram"], default="report")
        ap.add_argument("--doc-uid", dest="doc_uid", default="")
        ap.add_argument("--execute", "--thuc-thi", dest="execute", action="store_true")
        ap.add_argument("--center", default="")
        ap.add_argument("--format", choices=["svg", "mermaid"], default="svg")
        ap.add_argument("--limit", type=int, default=30)
        args = ap.parse_args(argv[1:])
        from karius_academic_system.ops.kg.algorithms import (
            auto_link_document_to_graph,
            export_subgraph_diagram,
            systematization_report,
        )

        with VaultContext.active().open_db() as db:
            if args.mode == "report":
                res = systematization_report(db)
            elif args.mode == "auto-link":
                res = auto_link_document_to_graph(db, args.doc_uid, dry_run=not args.execute, limit=args.limit)
            else:
                res = export_subgraph_diagram(db, center_node=args.center, limit=args.limit, fmt=args.format)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    from karius_academic_system.ops.knowledge_graph import main as brain_main

    return brain_main(argv)


def cmd_danh_muc(argv: List[str]) -> int:
    from karius_academic_system.ops.citations import sync_collection_links
    from karius_academic_system.store.academic_store import AcademicStore

    ap = argparse.ArgumentParser(prog="kas danh-muc", description="Quản lý bộ sưu tập ảo (Collections) & cạnh `part_of`.")
    sub = ap.add_subparsers(dest="action", required=True)
    sub.add_parser("list", help="Liệt kê các bộ sưu tập ảo").add_argument("--json", action="store_true", dest="as_json")

    p_cr = sub.add_parser("create", help="Tạo hoặc cập nhật bộ sưu tập ảo")
    p_cr.add_argument("name")
    p_cr.add_argument("--desc", default="")
    p_cr.add_argument("--json", action="store_true", dest="as_json")

    p_add = sub.add_parser("add", help="Thêm tài liệu vào bộ sưu tập")
    p_add.add_argument("col_id")
    p_add.add_argument("doc_uid")

    p_rm = sub.add_parser("remove", help="Gỡ tài liệu khỏi bộ sưu tập")
    p_rm.add_argument("col_id")
    p_rm.add_argument("doc_uid")

    p_sy = sub.add_parser("sync-links", help="Đồng bộ cạnh `part_of` sang bảng `knowledge_links`")
    p_sy.add_argument("--col-id", dest="col_id", default="")

    args = ap.parse_args(argv)
    with VaultContext.active().open_db() as db:
        astore = AcademicStore(db)
        if args.action == "list":
            cols = astore.list_collections()
            if args.as_json:
                print(json.dumps({"ok": True, "count": len(cols), "collections": cols}, ensure_ascii=False, indent=2))
            else:
                for c in cols:
                    sc.log(f"  - {c['col_id']} | {c['name']} ({c['item_count']} mục)")
            return 0
        if args.action == "create":
            res = astore.upsert_collection(args.name, description=args.desc)
            res["sync"] = sync_collection_links(res["col_id"], db=db)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0
        if args.action == "add":
            uid = astore.resolve_doc_uid(args.doc_uid)
            with db._lock:
                db._conn.execute("INSERT OR IGNORE INTO collection_items(col_id, doc_uid, added_at) VALUES (?, ?, ?)", (args.col_id, uid, now_utc_iso()))
                db._conn.commit()
            print(json.dumps({"ok": True, "col_id": args.col_id, "doc_uid": uid, "sync": sync_collection_links(args.col_id, db=db)}, ensure_ascii=False, indent=2))
            return 0
        if args.action == "remove":
            with db._lock:
                cur = db._conn.execute("DELETE FROM collection_items WHERE col_id = ? AND doc_uid = ?", (args.col_id, args.doc_uid))
                db._conn.commit()
            print(json.dumps({"ok": True, "col_id": args.col_id, "doc_uid": args.doc_uid, "removed": cur.rowcount > 0, "sync": sync_collection_links(args.col_id, db=db)}, ensure_ascii=False, indent=2))
            return 0
        print(json.dumps(sync_collection_links(args.col_id or None, db=db), ensure_ascii=False, indent=2))
        return 0


def cmd_trich_dan(argv: List[str]) -> int:
    from karius_academic_system.ops.citations import main as cite_main

    return cite_main(argv)


def cmd_tra_cuu(argv: List[str]) -> int:
    return invoke_module_in_process("tra-cuu", argv)


def cmd_sao_chep_di_chuyen(argv: List[str]) -> int:
    return invoke_module_in_process("sao-chep-di-chuyen", argv)


__all__ = [
    "cmd_brain",
    "cmd_danh_muc",
    "cmd_sao_chep_di_chuyen",
    "cmd_tra_cuu",
    "cmd_trich_dan",
]
