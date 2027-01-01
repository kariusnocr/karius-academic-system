"""CLI commands for Pillar 3 Knowledge Network (`brain`, `danh-muc`, `trich-dan`, `tra-cuu`, `sao-chep-di-chuyen`)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List

from karius_academic_system import core as sc
from karius_academic_system.cli.pipelines import invoke_module_in_process
from karius_academic_system.core.context import VaultContext
from karius_academic_system.core.utils import now_utc_iso


def _brain_extract_triples(argv: List[str]) -> int:
    from karius_academic_system.ops.kg.triples import index_document_triples

    ap = argparse.ArgumentParser(prog="kas brain extract-triples", description="Trích xuất bộ ba tri thức HippoRAG 2 vào SQLite.")
    ap.add_argument("--backend", choices=["heuristic", "sampling", "ollama"], default="heuristic")
    ap.add_argument("--doc-uid", dest="doc_uid", default="", help="Chỉ trích xuất cho một doc_uid cụ thể")
    ap.add_argument("--limit", type=int, default=100, help="Giới hạn số tài liệu tối đa khi quét kho")
    ap.add_argument("--json", action="store_true", dest="as_json")
    args = ap.parse_args(argv)
    with VaultContext.active().open_db() as db:
        if args.doc_uid:
            chunks = db.get_doc_chunks(args.doc_uid, limit=200)
            text = "\n".join(str(c.get("text_content") or "") for c in chunks).strip()
            res: Dict[str, Any] = (
                index_document_triples(db, args.doc_uid, text, backend=args.backend)
                if text else {"ok": False, "error": f"Không có phân đoạn văn bản cho `{args.doc_uid}`."}
            )
        else:
            with db._lock:
                rows = db._conn.execute("SELECT DISTINCT doc_uid FROM doc_chunks WHERE doc_uid != '' LIMIT ?", (max(1, int(args.limit)),)).fetchall()
            docs_done, ext_n, ups_n, syn_n = 0, 0, 0, 0
            for r in rows:
                uid = str(r["doc_uid"])
                text = "\n".join(str(c.get("text_content") or "") for c in db.get_doc_chunks(uid, limit=200)).strip()
                if not text:
                    continue
                docs_done += 1
                sub_res = index_document_triples(db, uid, text, backend=args.backend)
                ext_n += int(sub_res.get("triples_extracted", 0))
                ups_n += int(sub_res.get("triples_upserted", 0))
                syn_n += int(sub_res.get("synonyms_upserted", 0))
            res = {"ok": True, "backend": args.backend, "documents_processed": docs_done, "triples_extracted": ext_n, "triples_upserted": ups_n, "synonyms_upserted": syn_n}
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ok") else 1


def _brain_sync_obsidian(argv: List[str]) -> int:
    from karius_academic_system.ops.kg.obsidian_sync import sync_obsidian_base, sync_obsidian_canvas
    from karius_academic_system.ops.knowledge_graph import KnowledgeGraphEngine

    ap = argparse.ArgumentParser(prog="kas brain sync-obsidian", description="Đồng bộ 2 chiều Obsidian `.base` và JSON Canvas `.canvas`.")
    ap.add_argument("--bases", default="", help="Đường dẫn tệp Obsidian Bases `.base`")
    ap.add_argument("--canvas", default="", help="Đường dẫn tệp JSON Canvas `.canvas`")
    ap.add_argument("--dry-run", action="store_true", dest="dry_run", help="Chỉ tính hợp nhất, không ghi tệp")
    ap.add_argument("--limit", type=int, default=100, help="Giới hạn nút đồ thị khi đồng bộ canvas")
    ap.add_argument("--json", action="store_true", dest="as_json")
    args = ap.parse_args(argv)
    ctx = VaultContext.active()
    bases_p, canvas_p = str(args.bases or "").strip(), str(args.canvas or "").strip()
    if not bases_p and not canvas_p:
        if ctx.source_kind == "local" and ctx.root:
            root = Path(ctx.root).expanduser().resolve()
            bases_p, canvas_p = str(root / "KAS_Library.base"), str(root / "KAS_Graph.canvas")
        else:
            print(json.dumps({"ok": False, "error": "Cần chỉ định `--bases <path>` và/hoặc `--canvas <path>`."}, ensure_ascii=False, indent=2))
            return 1
    write = not bool(args.dry_run)
    out: Dict[str, Any] = {"ok": True, "dry_run": not write}
    if bases_p:
        out["bases"] = sync_obsidian_base(bases_p, write=write)
    if canvas_p:
        with ctx.open_db() as db, KnowledgeGraphEngine(db) as kg:
            g = kg.build_graph(max_nodes=max(10, min(300, int(args.limit))))
        c_nodes = [{"id": str(n.get("id") or ""), "type": "text", "text": str(n.get("label") or n.get("id") or "")} for n in (g.get("nodes") or [])]
        c_links = [{"source": str(e.get("source") or ""), "target": str(e.get("target") or ""), "relation": str(e.get("relation") or "related")} for e in (g.get("edges") or [])]
        out["canvas"] = sync_obsidian_canvas(canvas_p, nodes=c_nodes, links=c_links, write=write)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out.get("ok") else 1


def _print_brain_help() -> None:
    print(
        "usage: kas brain {stats,graph,daily,rebuild,systematize,extract-triples,sync-obsidian} [options]\n\n"
        "Second Brain & HippoRAG 2 Knowledge Network CLI.\n\n"
        "subcommands:\n"
        "  stats            Thống kê đồ thị tri thức (nút, cạnh, thẻ, sức khỏe)\n"
        "  graph            Xuất cấu trúc đồ thị mạng lưới tri thức\n"
        "  daily            Lấy hoặc tạo ghi chú hằng ngày (Daily Note)\n"
        "  rebuild          Xây dựng lại chỉ mục đồ thị tri thức (--scan-vault)\n"
        "  systematize      Hệ thống hóa kho tri thức (report, auto-link, export-diagram)\n"
        "  extract-triples  Trích xuất bộ ba tri thức HippoRAG 2 vào SQLite\n"
        "  sync-obsidian    Đồng bộ 2 chiều Obsidian .base và JSON Canvas .canvas"
    )


def cmd_brain(argv: List[str]) -> int:
    if argv and argv[0] in {"-h", "--help"}:
        _print_brain_help()
        return 0
    if argv and argv[0] == "extract-triples":
        return _brain_extract_triples(argv[1:])
    if argv and argv[0] == "sync-obsidian":
        return _brain_sync_obsidian(argv[1:])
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
