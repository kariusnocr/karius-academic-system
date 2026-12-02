"""Các tuyến Web API v2.6.0 cho Hệ thống Second Brain & Mạng lưới Liên kết Tri thức (Obsidian-style Knowledge Graph).

Được nạp tự động vào `web/routes_v2.py` nên đạt tương đương 100% giữa `stdlib-http` (Windows SAC-safe / Android APK) và `FastAPI`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, List, Tuple

from karius_academic_system.ops.knowledge_graph import KnowledgeGraphEngine


def _b(val: str, default: bool = False) -> bool:
    v = (val or "").strip().lower()
    if v in {"1", "true", "yes", "on"}:
        return True
    if v in {"0", "false", "no", "off"}:
        return False
    return default


def _i(val: str, default: int) -> int:
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def _h_brain_graph(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    with KnowledgeGraphEngine() as kg:
        res = kg.build_graph(
            center=query.get("center", ""),
            depth=_i(query.get("depth", "2"), 2),
            include_docs=_b(query.get("include_docs", "true"), True),
            include_notes=_b(query.get("include_notes", "true"), True),
            include_tags=_b(query.get("include_tags", "false"), False),
            include_unresolved=_b(query.get("include_unresolved", "true"), True),
            include_semantic=_b(query.get("include_semantic", "false"), False),
            note_type=query.get("note_type", ""),
            tag=query.get("tag", ""),
            q=query.get("q", ""),
            max_nodes=max(20, min(1000, _i(query.get("max_nodes", "350"), 350))),
        )
    return 200, res


def _h_brain_analytics(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    with KnowledgeGraphEngine() as kg:
        res = kg.analyze_graph()
    return 200, res


def _h_brain_node(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    kind = str(query.get("kind") or "note").strip().lower()
    node_id = str(query.get("id") or "").strip()
    if not node_id:
        return 400, {"ok": False, "detail": "Thiếu tham số `id` của nút tri thức."}
    include_sugg = _b(query.get("suggest", "true"), True)
    with KnowledgeGraphEngine() as kg:
        res = kg.get_node_context(kind, node_id, include_suggestions=include_sugg)
    return 200, res


def _h_brain_path(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    sk = str(query.get("source_kind") or "note").strip()
    sid = str(query.get("source_id") or query.get("from") or "").strip()
    tk = str(query.get("target_kind") or "note").strip()
    tid = str(query.get("target_id") or query.get("to") or "").strip()
    if not sid or not tid:
        return 400, {"ok": False, "detail": "Thiếu `source_id` (`from`) hoặc `target_id` (`to`)."}
    with KnowledgeGraphEngine() as kg:
        res = kg.find_shortest_path(sk, sid, tk, tid, max_hops=max(1, min(12, _i(query.get("max_hops", "8"), 8))))
    return (200 if res.get("ok") else 404), res


def _h_brain_links_list(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    with KnowledgeGraphEngine() as kg:
        links = kg.list_links(
            source_id=query.get("source_id", ""),
            target_id=query.get("target_id", ""),
            relation=query.get("relation", ""),
            manual_only=_b(query.get("manual_only", "false"), False),
            limit=_i(query.get("limit", "300"), 300),
        )
    return 200, {"ok": True, "count": len(links), "links": links}


def _h_brain_links_create(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    try:
        with KnowledgeGraphEngine() as kg:
            res = kg.create_link(
                str(body.get("source_kind") or "note"),
                str(body.get("source_id") or ""),
                str(body.get("target_kind") or "note"),
                str(body.get("target_id") or ""),
                relation=str(body.get("relation") or "references"),
                context_snippet=str(body.get("context_snippet") or ""),
                weight=float(body.get("weight") or 1.2),
            )
        return 200, res
    except ValueError as exc:
        return 400, {"ok": False, "detail": str(exc)}


def _h_brain_links_delete(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    try:
        lid = int(params["link_id"])
    except (KeyError, ValueError):
        return 400, {"ok": False, "detail": "Mã liên kết `link_id` phải là số nguyên."}
    with KnowledgeGraphEngine() as kg:
        ok = kg.delete_link(lid)
    return (200, {"ok": True, "deleted": True, "link_id": lid}) if ok else (404, {"ok": False, "detail": "Không tìm thấy liên kết."})


def _h_brain_convert_mention(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    src_nid = str(body.get("source_note_id") or "").strip()
    target_title = str(body.get("target_title") or "").strip()
    if not src_nid or not target_title:
        return 400, {"ok": False, "detail": "Thiếu `source_note_id` hoặc `target_title`."}
    try:
        with KnowledgeGraphEngine() as kg:
            res = kg.convert_unlinked_mention(src_nid, target_title, matched_term=str(body.get("matched_term") or ""))
        return (200 if res.get("ok") else 404), res
    except (KeyError, ValueError) as exc:
        return 400, {"ok": False, "detail": str(exc)}


def _h_brain_suggest(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    kind = str(query.get("kind") or "note").strip().lower()
    node_id = str(query.get("id") or "").strip()
    if not node_id:
        return 400, {"ok": False, "detail": "Thiếu `id` để gợi ý liên kết."}
    lim = max(1, min(30, _i(query.get("limit", "8"), 8)))
    with KnowledgeGraphEngine() as kg:
        items = kg.suggest_links(kind, node_id, limit=lim)
    return 200, {"ok": True, "count": len(items), "suggestions": items}


def _h_brain_search(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    q = str(query.get("q") or "")
    lim = max(1, min(100, _i(query.get("limit", "25"), 25)))
    with KnowledgeGraphEngine() as kg:
        items = kg.search_entities(
            q,
            limit=lim,
            include_docs=_b(query.get("include_docs", "true"), True),
            include_notes=_b(query.get("include_notes", "true"), True),
        )
    return 200, {"ok": True, "query": q, "count": len(items), "results": items}


def _h_brain_notes_list(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    with KnowledgeGraphEngine() as kg:
        notes = kg.list_notes(
            note_type=query.get("note_type", ""),
            tag=query.get("tag", ""),
            q=query.get("q", ""),
            pinned_only=_b(query.get("pinned", "false"), False),
            doc_uid_or_item_id=query.get("doc_uid", "") or query.get("item_id", ""),
            folder_path=query.get("folder_path", ""),
            limit=_i(query.get("limit", "200"), 200),
        )
    return 200, {"ok": True, "count": len(notes), "notes": notes}


def _h_brain_notes_upsert(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    title = str(body.get("title") or "").strip()
    if not title:
        return 400, {"ok": False, "detail": "Thiếu tiêu đề ghi chú `title`."}
    raw_aliases = body.get("aliases")
    aliases = [str(x) for x in raw_aliases] if isinstance(raw_aliases, list) else None
    raw_tags = body.get("tags")
    tags = [str(x) for x in raw_tags] if isinstance(raw_tags, list) else None
    props = body.get("properties") if isinstance(body.get("properties"), dict) else None
    is_pinned = bool(body["is_pinned"]) if "is_pinned" in body else None
    with KnowledgeGraphEngine() as kg:
        note = kg.upsert_note(
            title,
            str(body.get("body_md") or ""),
            doc_uid_or_item_id=str(body.get("doc_uid") or body.get("item_id") or ""),
            note_type=str(body.get("note_type") or ""),
            aliases=aliases,
            tags=tags,
            properties=props,
            folder_path=str(body.get("folder_path") or ""),
            is_pinned=is_pinned,
            daily_date=str(body.get("daily_date") or ""),
            obsidian_rel_path=str(body.get("obsidian_rel_path") or ""),
            note_id=str(body.get("note_id") or "") or None,
        )
    return 200, {"ok": True, "note": note}


def _h_brain_notes_rename(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    key = str(body.get("note_id") or body.get("old_title") or "").strip()
    new_title = str(body.get("new_title") or "").strip()
    if not key or not new_title:
        return 400, {"ok": False, "detail": "Thiếu `note_id` (hoặc `old_title`) và `new_title`."}
    try:
        with KnowledgeGraphEngine() as kg:
            res = kg.rename_note(key, new_title)
        return 200, res
    except KeyError as exc:
        return 404, {"ok": False, "detail": str(exc)}
    except ValueError as exc:
        return 400, {"ok": False, "detail": str(exc)}


def _h_brain_daily(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    date_str = str(body.get("date") or query.get("date") or "").strip() or None
    try:
        with KnowledgeGraphEngine() as kg:
            res = kg.get_or_create_daily_note(date_str)
        return 200, res
    except ValueError as exc:
        return 400, {"ok": False, "detail": str(exc)}


def _h_brain_capture(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    text = str(body.get("text") or body.get("body_md") or "").strip()
    if not text:
        return 400, {"ok": False, "detail": "Thiếu nội dung `text` cho ghi chú nhanh."}
    raw_tags = body.get("tags")
    tags = [str(x) for x in raw_tags] if isinstance(raw_tags, list) else None
    try:
        with KnowledgeGraphEngine() as kg:
            res = kg.quick_capture(
                text,
                title=str(body.get("title") or ""),
                tags=tags,
                doc_uid_or_item_id=str(body.get("doc_uid") or body.get("item_id") or ""),
            )
        return 200, res
    except ValueError as exc:
        return 400, {"ok": False, "detail": str(exc)}


def _h_brain_moc(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    title = str(body.get("title") or "").strip()
    tag = str(body.get("tag") or "").strip()
    branch = str(body.get("branch") or "").strip()
    topic = str(body.get("topic") or "").strip()
    if not (title or tag or branch or topic):
        return 400, {"ok": False, "detail": "Cần ít nhất một trong các tham số: `title`, `tag`, `branch` hoặc `topic`."}
    with KnowledgeGraphEngine() as kg:
        res = kg.generate_moc_note(title or tag or branch or topic, tag=tag, branch=branch, topic=topic, save=bool(body.get("save", True)))
    return 200, res


def _h_brain_templates_list(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    with KnowledgeGraphEngine() as kg:
        items = kg.list_templates()
    return 200, {"ok": True, "count": len(items), "templates": items}


def _h_brain_templates_save(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    name = str(body.get("name") or "").strip()
    if not name:
        return 400, {"ok": False, "detail": "Thiếu tên mẫu `name`."}
    with KnowledgeGraphEngine() as kg:
        tpl = kg.upsert_template(
            name,
            str(body.get("body_md") or ""),
            note_type=str(body.get("note_type") or "permanent"),
            description=str(body.get("description") or ""),
            template_id=str(body.get("template_id") or "") or None,
        )
    return 200, {"ok": True, "template": tpl}


def _h_brain_rebuild(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    with KnowledgeGraphEngine() as kg:
        res = kg.rebuild_graph(scan_vault_md=bool(body.get("scan_vault_md", False)))
    return 200, res


def _h_brain_obsidian_export(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    out_raw = str(body.get("output_dir") or body.get("path") or "").strip()
    if not out_raw:
        return 400, {"ok": False, "detail": "Thiếu đường dẫn thư mục đích `output_dir`."}
    with KnowledgeGraphEngine() as kg:
        res = kg.export_obsidian_vault(Path(out_raw), include_doc_digests=bool(body.get("include_doc_digests", True)))
    return 200, res


def _h_brain_obsidian_import(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    src_raw = str(body.get("source_dir") or body.get("path") or "").strip()
    if not src_raw:
        return 400, {"ok": False, "detail": "Thiếu đường dẫn thư mục Obsidian `source_dir`."}
    with KnowledgeGraphEngine() as kg:
        res = kg.import_obsidian_vault(Path(src_raw))
    return (200 if res.get("ok") else 404), res


def _h_brain_views_list(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    with KnowledgeGraphEngine() as kg:
        views = kg.list_views()
    return 200, {"ok": True, "count": len(views), "views": views}


def _h_brain_views_save(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    name = str(body.get("name") or "").strip()
    if not name:
        return 400, {"ok": False, "detail": "Thiếu tên góc nhìn `name`."}
    with KnowledgeGraphEngine() as kg:
        res = kg.save_view(
            name,
            filter_spec=body.get("filter") if isinstance(body.get("filter"), dict) else None,
            layout=body.get("layout") if isinstance(body.get("layout"), dict) else None,
            view_id=str(body.get("view_id") or "") or None,
        )
    return 200, res


def build_brain_routes(route_cls: Callable[..., Any]) -> List[Any]:
    return [
        route_cls("GET", "/api/brain/graph", _h_brain_graph, summary="Đồ thị Mạng lưới Tri thức (Global / Local Graph kiểu Obsidian)"),
        route_cls("GET", "/api/brain/analytics", _h_brain_analytics, summary="Phân tích sức khỏe Second Brain (Hubs, Orphans, Ghost Topics, Cộng đồng)"),
        route_cls("GET", "/api/brain/node", _h_brain_node, summary="Chi tiết nút tri thức (Outgoing, Backlinks ngữ cảnh, Unlinked Mentions & Gợi ý AI)"),
        route_cls("GET", "/api/brain/path", _h_brain_path, summary="Tìm đường đi khái niệm ngắn nhất giữa 2 nút tri thức (BFS)"),
        route_cls("GET", "/api/brain/links", _h_brain_links_list, summary="Danh sách các cạnh liên kết có ngữ nghĩa trong Mạng Tri Thức"),
        route_cls("POST", "/api/brain/links", _h_brain_links_create, summary="Tạo cạnh liên kết tường minh có ngữ nghĩa giữa 2 tài liệu/ghi chú"),
        route_cls("DELETE", "/api/brain/links/{link_id}", _h_brain_links_delete, summary="Xóa một cạnh liên kết trong đồ thị"),
        route_cls("POST", "/api/brain/links/convert-mention", _h_brain_convert_mention, summary="Chuyển 1 đề cập chưa liên kết thành [[Wikilink]]"),
        route_cls("GET", "/api/brain/suggest", _h_brain_suggest, summary="Gợi ý liên kết thông minh (TF-IDF Cosine + Thẻ + Lân cận đồ thị)"),
        route_cls("GET", "/api/brain/search", _h_brain_search, summary="Tìm nhanh Ghi chú FTS5 + Tài liệu kho (cung cấp gợi ý [[Wikilinks]])"),
        route_cls("GET", "/api/brain/notes", _h_brain_notes_list, summary="Danh sách ghi chú Second Brain kèm số liên kết đi/đến và phân loại Zettelkasten"),
        route_cls("POST", "/api/brain/notes", _h_brain_notes_upsert, summary="Tạo/cập nhật ghi chú Second Brain (YAML frontmatter, [[Wikilinks]], #tags, aliases)"),
        route_cls("POST", "/api/brain/notes/rename", _h_brain_notes_rename, summary="Đổi tên ghi chú an toàn & tự động cập nhật mọi [[Wikilinks]] liên quan"),
        route_cls("POST", "/api/brain/daily", _h_brain_daily, summary="Mở hoặc tạo Nhật ký Nghiên cứu theo ngày (Daily Note)"),
        route_cls("POST", "/api/brain/capture", _h_brain_capture, summary="Ghi chú nhanh (Quick Capture / Fleeting Inbox)"),
        route_cls("POST", "/api/brain/moc", _h_brain_moc, summary="Tự động tổng hợp Bản đồ Tri thức (Map of Content — MOC)"),
        route_cls("GET", "/api/brain/templates", _h_brain_templates_list, summary="Danh sách mẫu ghi chú học thuật Second Brain"),
        route_cls("POST", "/api/brain/templates", _h_brain_templates_save, summary="Tạo/cập nhật mẫu ghi chú Second Brain"),
        route_cls("POST", "/api/brain/rebuild", _h_brain_rebuild, summary="Xây dựng lại toàn bộ chỉ mục đồ thị tri thức & quét tệp .md trong kho"),
        route_cls("POST", "/api/brain/obsidian/export", _h_brain_obsidian_export, summary="Xuất toàn bộ Second Brain KAS sang thư mục Obsidian Vault"),
        route_cls("POST", "/api/brain/obsidian/import", _h_brain_obsidian_import, summary="Nhập thư mục Obsidian Vault (.md + [[Wikilinks]]) vào KAS Second Brain"),
        route_cls("GET", "/api/brain/views", _h_brain_views_list, summary="Danh sách góc nhìn & bố cục đồ thị đã lưu"),
        route_cls("POST", "/api/brain/views", _h_brain_views_save, summary="Lưu góc nhìn bộ lọc & vị trí nút đã ghim trên đồ thị"),
    ]
