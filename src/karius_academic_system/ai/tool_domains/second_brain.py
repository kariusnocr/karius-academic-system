"""Miền công cụ `second_brain` (13 công cụ): Knowledge Graph, GraphRAG v2, MOC, Dataview, Citations, Collections & Systematization."""

from __future__ import annotations

from typing import Any, Dict, List

from karius_academic_system.ai.tool_domains._shared import _ann, _resolve_tool_path, open_active_db
from karius_academic_system.core.utils import now_utc_iso

DOMAIN_NAME = "second_brain"


def _tool_brain_graph(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ops.knowledge_graph import KnowledgeGraphEngine

    with open_active_db() as db, KnowledgeGraphEngine(db) as kg:
        return kg.build_graph(
            center=str(args.get("center") or ""),
            depth=int(args.get("depth") or 2),
            include_docs=bool(args.get("include_docs", True)),
            include_tags=bool(args.get("include_tags", False)),
            include_unresolved=bool(args.get("include_unresolved", True)),
            include_semantic=bool(args.get("include_semantic", False)),
            tag=str(args.get("tag") or ""),
            q=str(args.get("q") or ""),
            max_nodes=int(args.get("max_nodes") or 200),
        )


def _tool_brain_analytics(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ops.knowledge_graph import KnowledgeGraphEngine

    with open_active_db() as db, KnowledgeGraphEngine(db) as kg:
        return kg.analyze_graph()


def _tool_brain_node_context(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ops.knowledge_graph import KnowledgeGraphEngine

    kind = str(args.get("kind") or "note").strip().lower()
    nid = str(args.get("id") or "").strip()
    if not nid:
        return {"ok": False, "error": "Thiếu tham số `id`."}
    with open_active_db() as db, KnowledgeGraphEngine(db) as kg:
        if kind == "note":
            n = kg.get_note(nid)
            if n:
                nid = str(n["note_id"])
        return kg.get_node_context(kind, nid, include_suggestions=True)


def _tool_brain_upsert_note(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ops.knowledge_graph import KnowledgeGraphEngine

    title = str(args.get("title") or "").strip()
    if not title:
        return {"ok": False, "error": "Thiếu tham số `title`."}
    raw_tags = args.get("tags")
    tags = [str(x) for x in raw_tags] if isinstance(raw_tags, list) else None
    raw_aliases = args.get("aliases")
    aliases = [str(x) for x in raw_aliases] if isinstance(raw_aliases, list) else None
    with open_active_db() as db, KnowledgeGraphEngine(db) as kg:
        note = kg.upsert_note(
            title,
            str(args.get("body_md") or ""),
            doc_uid_or_item_id=str(args.get("doc_uid") or ""),
            note_type=str(args.get("note_type") or ""),
            tags=tags,
            aliases=aliases,
            note_id=str(args.get("note_id") or "") or None,
        )
    return {"ok": True, "note": note}


def _tool_brain_create_link(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ops.knowledge_graph import KnowledgeGraphEngine

    with open_active_db() as db, KnowledgeGraphEngine(db) as kg:
        return kg.create_link(
            str(args.get("source_kind") or "note"),
            str(args.get("source_id") or ""),
            str(args.get("target_kind") or "note"),
            str(args.get("target_id") or ""),
            relation=str(args.get("relation") or "references"),
            context_snippet=str(args.get("context_snippet") or ""),
        )


def _tool_brain_shortest_path(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ops.knowledge_graph import KnowledgeGraphEngine

    with open_active_db() as db, KnowledgeGraphEngine(db) as kg:
        return kg.find_shortest_path(
            str(args.get("source_kind") or "note"),
            str(args.get("source_id") or ""),
            str(args.get("target_kind") or "note"),
            str(args.get("target_id") or ""),
        )


def _tool_brain_generate_moc(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ops.knowledge_graph import KnowledgeGraphEngine

    with open_active_db() as db, KnowledgeGraphEngine(db) as kg:
        return kg.generate_moc_note(
            str(args.get("title") or "MOC"),
            tag=str(args.get("tag") or ""),
            branch=str(args.get("branch") or ""),
            topic=str(args.get("topic") or ""),
            save=bool(args.get("save", True)),
        )


def _tool_brain_graphrag(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ops.second_brain_pro import graph_rag_retrieve

    with open_active_db() as db:
        return graph_rag_retrieve(
            str(args.get("query") or ""),
            limit=int(args.get("limit") or 6),
            hops=int(args.get("hops") or 2),
            branch=str(args.get("branch") or "").strip() or None,
            db=db,
        )


def _tool_brain_dataview(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ops.second_brain_pro import run_dataview_query

    return run_dataview_query(str(args.get("query") or ""))


def _tool_brain_gaps(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ops.second_brain_pro import detect_knowledge_gaps

    with open_active_db() as db:
        return detect_knowledge_gaps(db=db)


def _tool_citations_manage(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ops import citations as cit_mod
    from karius_academic_system.store.academic_store import AcademicStore

    action = str(args.get("action") or "list").strip().lower()
    with open_active_db() as db:
        astore = AcademicStore(db)
        if action == "list":
            cits = astore.list_citations(limit=max(1, min(500, int(args.get("limit") or 200))))
            return {"ok": True, "count": len(cits), "citations": cits}
        if action == "extract":
            ids = cit_mod.extract_identifiers(str(args.get("text") or ""))
            return {"ok": True, "identifiers": ids}
        if action == "save":
            target = str(args.get("doc_uid") or args.get("item_id") or "").strip()
            cit_data = args.get("citation")
            if not target or not isinstance(cit_data, dict):
                return {"ok": False, "error": "Cần cung cấp `doc_uid` (hoặc `item_id`) và đối tượng `citation`."}
            return cit_mod.save_citation(target, cit_data, db=db)
        if action == "resolve":
            return cit_mod.resolve_citation(
                doi=str(args.get("doi") or ""),
                isbn=str(args.get("isbn") or ""),
                arxiv_id=str(args.get("arxiv_id") or ""),
                text=str(args.get("text") or ""),
                save_for=str(args.get("save_for") or args.get("doc_uid") or ""),
                db=db,
            )
        if action == "export_bibtex":
            cits = astore.list_citations(limit=max(1, min(500, int(args.get("limit") or 200))))
            fmt = str(args.get("format") or "bibtex").strip().lower()
            return {"ok": True, "format": fmt, "count": len(cits), "content": cit_mod.export_citations(cits, fmt=fmt)}
        if action == "sync_links":
            target_opt = str(args.get("doc_uid") or args.get("item_id") or "").strip() or None
            return cit_mod.sync_citation_links(target_opt, db=db)
    return {"ok": False, "error": f"Hành động không hợp lệ: `{action}`. Hợp lệ: list, extract, save, resolve, export_bibtex, sync_links."}


def _tool_collections_manage(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ops.citations import sync_collection_links
    from karius_academic_system.store.academic_store import AcademicStore

    action = str(args.get("action") or "list").strip().lower()
    with open_active_db() as db:
        astore = AcademicStore(db)
        if action == "list":
            cols = astore.list_collections()
            return {"ok": True, "count": len(cols), "collections": cols}
        if action == "create":
            name = str(args.get("name") or "").strip()
            if not name:
                return {"ok": False, "error": "Thiếu tham số `name` của bộ sưu tập."}
            raw_docs = args.get("doc_uids")
            doc_uids = [str(x) for x in raw_docs] if isinstance(raw_docs, list) else None
            res = astore.upsert_collection(
                name,
                description=str(args.get("description") or ""),
                filter_spec=args.get("filter_spec") if isinstance(args.get("filter_spec"), dict) else None,
                doc_uids=doc_uids,
                col_id=str(args.get("col_id") or "") or None,
            )
            res["sync"] = sync_collection_links(res["col_id"], db=db)
            return res
        if action == "add_item":
            cid = str(args.get("col_id") or "").strip()
            doc_key = str(args.get("doc_uid") or args.get("item_id") or "").strip()
            if not cid or not doc_key:
                return {"ok": False, "error": "Cần cung cấp `col_id` và `doc_uid` (hoặc `item_id`)."}
            uid = astore.resolve_doc_uid(doc_key)
            with db._lock:
                db._conn.execute(
                    "INSERT OR IGNORE INTO collection_items(col_id, doc_uid, added_at) VALUES (?, ?, ?)",
                    (cid, uid, now_utc_iso()),
                )
                db._conn.commit()
            return {"ok": True, "col_id": cid, "doc_uid": uid, "sync": sync_collection_links(cid, db=db)}
        if action == "remove_item":
            cid = str(args.get("col_id") or "").strip()
            doc_key = str(args.get("doc_uid") or args.get("item_id") or "").strip()
            if not cid or not doc_key:
                return {"ok": False, "error": "Cần cung cấp `col_id` và `doc_uid` (hoặc `item_id`)."}
            doc = db.get_document(doc_key)
            uid = str(doc["doc_uid"]) if doc and doc.get("doc_uid") else doc_key
            with db._lock:
                cur = db._conn.execute("DELETE FROM collection_items WHERE col_id = ? AND doc_uid = ?", (cid, uid))
                db._conn.commit()
            return {"ok": True, "col_id": cid, "doc_uid": uid, "removed": cur.rowcount > 0, "sync": sync_collection_links(cid, db=db)}
        if action == "sync_links":
            return sync_collection_links(str(args.get("col_id") or "").strip() or None, db=db)
    return {"ok": False, "error": f"Hành động không hợp lệ: `{action}`. Hợp lệ: list, create, add_item, remove_item, sync_links."}


def _systematize_extract_triples(db: Any, args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ops.kg.triples import extract_triples_from_text, index_document_triples

    backend = str(args.get("backend") or "heuristic").strip().lower()
    dry_run = bool(args.get("dry_run", False))
    raw_text = str(args.get("text") or "").strip()
    doc_key = str(args.get("doc_uid") or args.get("item_id") or "").strip()
    if raw_text:
        uid = doc_key or "inline"
        if dry_run:
            triples = extract_triples_from_text(raw_text, doc_uid=uid, backend=backend)
            return {"ok": True, "dry_run": True, "doc_uid": uid, "backend": backend, "triples_extracted": len(triples), "triples": [t.to_dict() for t in triples]}
        return index_document_triples(db, uid, raw_text, backend=backend)
    if doc_key:
        chunks = db.get_doc_chunks(doc_key, limit=200)
        joined = "\n".join(str(c.get("text_content") or "") for c in chunks).strip()
        if not joined:
            return {"ok": False, "error": f"Không có nội dung phân đoạn cho `{doc_key}`."}
        if dry_run:
            triples = extract_triples_from_text(joined, doc_uid=doc_key, backend=backend)
            return {"ok": True, "dry_run": True, "doc_uid": doc_key, "backend": backend, "triples_extracted": len(triples), "triples": [t.to_dict() for t in triples]}
        return index_document_triples(db, doc_key, joined, backend=backend)
    limit = max(1, min(200, int(args.get("limit") or 30)))
    with db._lock:
        rows = db._conn.execute("SELECT DISTINCT doc_uid FROM doc_chunks WHERE doc_uid != '' LIMIT ?", (limit,)).fetchall()
    total_ext, total_ups, total_syn, docs_done = 0, 0, 0, 0
    for r in rows:
        uid = str(r["doc_uid"])
        joined = "\n".join(str(c.get("text_content") or "") for c in db.get_doc_chunks(uid, limit=200)).strip()
        if not joined:
            continue
        docs_done += 1
        if dry_run:
            total_ext += len(extract_triples_from_text(joined, doc_uid=uid, backend=backend))
        else:
            res = index_document_triples(db, uid, joined, backend=backend)
            total_ext += int(res.get("triples_extracted", 0))
            total_ups += int(res.get("triples_upserted", 0))
            total_syn += int(res.get("synonyms_upserted", 0))
    return {"ok": True, "dry_run": dry_run, "backend": backend, "documents_processed": docs_done, "triples_extracted": total_ext, "triples_upserted": total_ups, "synonyms_upserted": total_syn}


def _systematize_sync_obsidian(db: Any, args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ops.kg.obsidian_sync import sync_obsidian_base, sync_obsidian_canvas
    from karius_academic_system.ops.knowledge_graph import KnowledgeGraphEngine

    raw_base = str(args.get("bases_path") or args.get("base_path") or "").strip()
    raw_canvas = str(args.get("canvas_path") or "").strip()
    if not raw_base and not raw_canvas:
        return {"ok": False, "error": "Cần cung cấp `bases_path` và/hoặc `canvas_path` cho `sync_obsidian`."}
    write = not bool(args.get("dry_run", False))
    out: Dict[str, Any] = {"ok": True, "dry_run": not write}
    if raw_base:
        out["bases"] = sync_obsidian_base(_resolve_tool_path(raw_base), write=write)
    if raw_canvas:
        with KnowledgeGraphEngine(db) as kg:
            g = kg.build_graph(max_nodes=max(10, min(300, int(args.get("limit") or 100))))
        c_nodes = [{"id": str(n.get("id") or ""), "type": "text", "text": str(n.get("label") or n.get("id") or "")} for n in (g.get("nodes") or [])]
        c_links = [{"source": str(e.get("source") or ""), "target": str(e.get("target") or ""), "relation": str(e.get("relation") or "related")} for e in (g.get("edges") or [])]
        out["canvas"] = sync_obsidian_canvas(_resolve_tool_path(raw_canvas), nodes=c_nodes, links=c_links, write=write)
    return out


def _tool_brain_systematize(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ops.kg.algorithms import (
        auto_link_document_to_graph,
        export_subgraph_diagram,
        systematization_report,
    )

    action = str(args.get("action") or "report").strip().lower()
    with open_active_db() as db:
        if action == "report":
            return systematization_report(db)
        if action == "auto_link":
            doc_key = str(args.get("doc_uid") or args.get("item_id") or "").strip()
            if not doc_key:
                return {"ok": False, "error": "Thiếu `doc_uid` (hoặc `item_id`) cho `auto_link`."}
            return auto_link_document_to_graph(
                db,
                doc_key,
                dry_run=bool(args.get("dry_run", True)),
                min_score=float(args.get("min_score") or 0.15),
                limit=int(args.get("limit") or 10),
            )
        if action == "export_diagram":
            return export_subgraph_diagram(
                db,
                center_node=str(args.get("center_node") or ""),
                limit=int(args.get("limit") or 30),
                fmt=str(args.get("format") or "svg"),
                theme=str(args.get("theme") or "paper"),
            )
        if action == "extract_triples":
            return _systematize_extract_triples(db, args)
        if action == "sync_obsidian":
            return _systematize_sync_obsidian(db, args)
    return {"ok": False, "error": f"Hành động không hợp lệ: `{action}`. Hợp lệ: report, auto_link, export_diagram, extract_triples, sync_obsidian."}


TOOLS: List[Dict[str, Any]] = [
    {
        "name": "kas_brain_graph",
        "description": "Đọc Đồ thị Mạng lưới Tri thức (Global hoặc Local Ego-Graph) kèm PageRank, Cụm cộng đồng & Liên kết ngữ nghĩa.",
        "annotations": _ann("Đọc Đồ thị Tri thức Second Brain", read_only=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "center": {"type": "string", "default": ""},
                "depth": {"type": "integer", "default": 2},
                "include_docs": {"type": "boolean", "default": True},
                "include_tags": {"type": "boolean", "default": False},
                "include_unresolved": {"type": "boolean", "default": True},
                "include_semantic": {"type": "boolean", "default": False},
                "tag": {"type": "string", "default": ""},
                "q": {"type": "string", "default": ""},
                "max_nodes": {"type": "integer", "default": 200},
            },
        },
        "handler": _tool_brain_graph,
    },
    {
        "name": "kas_brain_analytics",
        "description": "Phân tích sức khỏe Second Brain: Điểm sức khỏe (0-100), PageRank Hubs, Orphans, Ngõ cụt & Ghost Topics.",
        "annotations": _ann("Phân tích sức khỏe Second Brain", read_only=True),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "handler": _tool_brain_analytics,
    },
    {
        "name": "kas_brain_node_context",
        "description": "Xem ngữ cảnh đầy đủ của 1 Ghi chú hoặc Tài liệu: Outgoing Links, Backlinks, Unlinked Mentions & Gợi ý liên kết AI.",
        "annotations": _ann("Ngữ cảnh nút tri thức & Backlinks", read_only=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "default": "note"},
                "id": {"type": "string"},
            },
            "required": ["id"],
        },
        "handler": _tool_brain_node_context,
    },
    {
        "name": "kas_brain_upsert_note",
        "description": "Tạo hoặc cập nhật ghi chú Second Brain chuẩn Obsidian (YAML frontmatter, [[Wikilinks]], typed relations, #tags).",
        "annotations": _ann("Tạo/cập nhật ghi chú Second Brain", read_only=False, destructive=False, idempotent=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "body_md": {"type": "string", "default": ""},
                "note_type": {"type": "string", "default": "permanent"},
                "doc_uid": {"type": "string", "default": ""},
                "tags": {"type": "array", "items": {"type": "string"}},
                "aliases": {"type": "array", "items": {"type": "string"}},
                "note_id": {"type": "string", "default": ""},
            },
            "required": ["title"],
        },
        "handler": _tool_brain_upsert_note,
    },
    {
        "name": "kas_brain_create_link",
        "description": "Tạo cạnh liên kết ngữ nghĩa (`references`, `supports`, `contradicts`, `extends`, `part_of`, `annotates`, `cites`) giữa 2 tài liệu/ghi chú.",
        "annotations": _ann("Tạo liên kết ngữ nghĩa giữa tài liệu/ghi chú", read_only=False, destructive=False, idempotent=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "source_kind": {"type": "string", "default": "note"},
                "source_id": {"type": "string"},
                "target_kind": {"type": "string", "default": "note"},
                "target_id": {"type": "string"},
                "relation": {"type": "string", "default": "references"},
                "context_snippet": {"type": "string", "default": ""},
            },
            "required": ["source_id", "target_id"],
        },
        "handler": _tool_brain_create_link,
    },
    {
        "name": "kas_brain_shortest_path",
        "description": "Tìm đường đi khái niệm ngắn nhất (BFS) nối giữa 2 ghi chú hoặc tài liệu bất kỳ.",
        "annotations": _ann("Tìm đường đi ngắn nhất trong đồ thị tri thức", read_only=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "source_id": {"type": "string"},
                "target_id": {"type": "string"},
                "source_kind": {"type": "string", "default": "note"},
                "target_kind": {"type": "string", "default": "note"},
            },
            "required": ["source_id", "target_id"],
        },
        "handler": _tool_brain_shortest_path,
    },
    {
        "name": "kas_brain_generate_moc",
        "description": "Tự động tổng hợp Bản đồ Tri thức (Map of Content - MOC) theo `#tag`, nhánh thư mục hoặc chủ đề.",
        "annotations": _ann("Tự động sinh Bản đồ Tri thức (MOC)", read_only=False, destructive=False, idempotent=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "tag": {"type": "string", "default": ""},
                "branch": {"type": "string", "default": ""},
                "topic": {"type": "string", "default": ""},
                "save": {"type": "boolean", "default": True},
            },
            "required": ["title"],
        },
        "handler": _tool_brain_generate_moc,
    },
    {
        "name": "kas_brain_graphrag",
        "description": "Truy vấn GraphRAG v2 kết hợp Hybrid RAG + SQLite bm25(notes_fts) + mở rộng Edge-Typed PPR 2-hop & phát hiện mâu thuẫn.",
        "annotations": _ann("Truy vấn GraphRAG v2 2-hop", read_only=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "limit": {"type": "integer", "default": 6},
                "hops": {"type": "integer", "default": 2},
                "branch": {"type": "string", "default": ""},
            },
            "required": ["query"],
        },
        "handler": _tool_brain_graphrag,
    },
    {
        "name": "kas_brain_dataview",
        "description": "Chạy truy vấn động kiểu Obsidian Dataview (`TABLE` / `LIST` / `TASK`, `FROM`, `WHERE`, `SORT`, `LIMIT`).",
        "annotations": _ann("Truy vấn động KAS Dataview", read_only=True),
        "inputSchema": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        },
        "handler": _tool_brain_dataview,
    },
    {
        "name": "kas_brain_gaps",
        "description": "Kiểm toán lỗ hổng tri thức Second Brain: mâu thuẫn, cầu nối thiếu, chủ đề mờ & Inbox tồn đọng.",
        "annotations": _ann("Kiểm toán lỗ hổng tri thức Second Brain", read_only=True),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "handler": _tool_brain_gaps,
    },
    {
        "name": "kas_citations_manage",
        "description": "Quản lý trích dẫn học thuật (`list`, `extract`, `save`, `resolve`, `export_bibtex`, `sync_links`) cho DOI/ISBN/arXiv và tự đồng bộ cạnh `cites` vào đồ thị tri thức.",
        "annotations": _ann("Quản lý trích dẫn học thuật & đồng bộ cạnh cites", read_only=False, destructive=False, idempotent=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["list", "extract", "save", "resolve", "export_bibtex", "sync_links"], "default": "list"},
                "doc_uid": {"type": "string", "default": ""},
                "item_id": {"type": "string", "default": ""},
                "doi": {"type": "string", "default": ""},
                "isbn": {"type": "string", "default": ""},
                "arxiv_id": {"type": "string", "default": ""},
                "text": {"type": "string", "default": ""},
                "save_for": {"type": "string", "default": ""},
                "citation": {"type": "object"},
                "format": {"type": "string", "enum": ["bibtex", "ris", "csl", "apa", "ieee", "chicago"], "default": "bibtex"},
                "limit": {"type": "integer", "default": 200},
            },
            "required": ["action"],
        },
        "handler": _tool_citations_manage,
    },
    {
        "name": "kas_collections_manage",
        "description": "Quản lý bộ sưu tập ảo (`list`, `create`, `add_item`, `remove_item`, `sync_links`) và tự đồng bộ cạnh `part_of` vào đồ thị tri thức.",
        "annotations": _ann("Quản lý bộ sưu tập ảo & cạnh part_of", read_only=False, destructive=False, idempotent=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["list", "create", "add_item", "remove_item", "sync_links"], "default": "list"},
                "col_id": {"type": "string", "default": ""},
                "name": {"type": "string", "default": ""},
                "description": {"type": "string", "default": ""},
                "doc_uid": {"type": "string", "default": ""},
                "item_id": {"type": "string", "default": ""},
                "doc_uids": {"type": "array", "items": {"type": "string"}},
                "filter_spec": {"type": "object"},
            },
            "required": ["action"],
        },
        "handler": _tool_collections_manage,
    },
    {
        "name": "kas_brain_systematize",
        "description": "Hệ thống hóa kho tri thức: báo cáo (`report`), tự động liên kết (`auto_link`), xuất sơ đồ (`export_diagram`), trích xuất bộ ba HippoRAG 2 (`extract_triples`) & đồng bộ Obsidian `.base`/`.canvas` (`sync_obsidian`).",
        "annotations": _ann("Hệ thống hóa kho tri thức, HippoRAG 2 & Obsidian Sync", read_only=False, destructive=False, idempotent=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["report", "auto_link", "export_diagram", "extract_triples", "sync_obsidian"], "default": "report"},
                "doc_uid": {"type": "string", "default": ""},
                "item_id": {"type": "string", "default": ""},
                "text": {"type": "string", "default": ""},
                "backend": {"type": "string", "enum": ["heuristic", "sampling", "ollama"], "default": "heuristic"},
                "bases_path": {"type": "string", "default": ""},
                "canvas_path": {"type": "string", "default": ""},
                "dry_run": {"type": "boolean", "default": True},
                "min_score": {"type": "number", "default": 0.15},
                "center_node": {"type": "string", "default": ""},
                "format": {"type": "string", "enum": ["svg", "mermaid"], "default": "svg"},
                "theme": {"type": "string", "enum": ["paper", "ink"], "default": "paper"},
                "limit": {"type": "integer", "default": 30},
            },
            "required": ["action"],
        },
        "handler": _tool_brain_systematize,
    },
]

__all__ = ["DOMAIN_NAME", "TOOLS"]
