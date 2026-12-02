"""Các tuyến Web API v2.7.0 cho Second Brain Complete: Knowledge Canvas (JSON Canvas 1.0), FSRS Flashcards,
KAS Dataview, Live Transclusion, Inbox Triage, GraphRAG & Knowledge Steward.

Được nạp tự động vào `web/routes_v2.py` để bảo đảm tương đương 100% giữa `FastAPI` và `stdlib-http`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, List, Tuple

from karius_academic_system.ops import second_brain_pro as sb_pro
from karius_academic_system.ops.knowledge_canvas import KnowledgeCanvasEngine
from karius_academic_system.ops.spaced_repetition import SpacedRepetitionEngine


def _i(val: str, default: int) -> int:
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


# -- 1. Spatial Knowledge Canvas (Obsidian JSON Canvas 1.0) -----------------
def _h_canvas_list(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    with KnowledgeCanvasEngine() as eng:
        boards = eng.list_boards(limit=_i(query.get("limit", "100"), 100))
    return 200, {"ok": True, "count": len(boards), "boards": boards}


def _h_canvas_upsert(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    title = str(body.get("title") or "").strip()
    if not title:
        return 400, {"ok": False, "detail": "Thiếu tên bảng Canvas `title`."}
    nodes = body.get("nodes") if isinstance(body.get("nodes"), list) else []
    edges = body.get("edges") if isinstance(body.get("edges"), list) else []
    vp = body.get("viewport") if isinstance(body.get("viewport"), dict) else None
    with KnowledgeCanvasEngine() as eng:
        board = eng.upsert_board(
            title,
            description=str(body.get("description") or ""),
            nodes=nodes,
            edges=edges,
            viewport=vp,
            canvas_id=str(body.get("canvas_id") or "") or None,
        )
    return 200, {"ok": True, "board": board}


def _h_canvas_get(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    with KnowledgeCanvasEngine() as eng:
        board = eng.get_board(params["canvas_id"])
    return (200, {"ok": True, "board": board}) if board else (404, {"ok": False, "detail": "Không tìm thấy bảng Canvas."})


def _h_canvas_delete(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    with KnowledgeCanvasEngine() as eng:
        ok = eng.delete_board(params["canvas_id"])
    return (200, {"ok": True, "deleted": True}) if ok else (404, {"ok": False, "detail": "Không tìm thấy bảng Canvas."})


def _h_canvas_from_graph(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    with KnowledgeCanvasEngine() as eng:
        res = eng.create_board_from_graph(
            str(body.get("title") or ""),
            center=str(body.get("center") or ""),
            depth=int(body.get("depth") or 2),
            tag=str(body.get("tag") or ""),
            max_nodes=int(body.get("max_nodes") or 24),
        )
    return 200, res


def _h_canvas_export(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    with KnowledgeCanvasEngine() as eng:
        res = eng.export_json_canvas(params["canvas_id"])
    return (200 if res.get("ok") else 404), res


def _h_canvas_import(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    raw_data = body.get("json_canvas") if isinstance(body.get("json_canvas"), dict) else None
    raw_path = str(body.get("path") or "").strip()
    if raw_data is None and not raw_path:
        return 400, {"ok": False, "detail": "Cần cung cấp `json_canvas` (JSON Canvas 1.0) hoặc `path` tệp `.canvas`."}
    with KnowledgeCanvasEngine() as eng:
        res = eng.import_json_canvas(
            data=raw_data,
            file_path=Path(raw_path) if raw_path else None,
            title=str(body.get("title") or ""),
        )
    return (200 if res.get("ok") else 400), res


# -- 2. FSRS v4.5 Spaced Repetition Flashcards ------------------------------
def _h_cards_list(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    with SpacedRepetitionEngine() as srs:
        cards = srs.list_cards(
            deck=query.get("deck", ""),
            source_id=query.get("source_id", ""),
            state=query.get("state", ""),
            limit=_i(query.get("limit", "200"), 200),
        )
    return 200, {"ok": True, "count": len(cards), "cards": cards}


def _h_cards_upsert(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    try:
        raw_tags = body.get("tags")
        tags = [str(x) for x in raw_tags] if isinstance(raw_tags, list) else None
        with SpacedRepetitionEngine() as srs:
            card = srs.upsert_card(
                str(body.get("front_md") or ""),
                str(body.get("back_md") or ""),
                deck=str(body.get("deck") or "Mặc định"),
                card_type=str(body.get("card_type") or "qa"),
                source_kind=str(body.get("source_kind") or "manual"),
                source_id=str(body.get("source_id") or ""),
                tags=tags,
                card_id=str(body.get("card_id") or "") or None,
            )
        return 200, {"ok": True, "card": card}
    except ValueError as exc:
        return 400, {"ok": False, "detail": str(exc)}


def _h_cards_delete(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    with SpacedRepetitionEngine() as srs:
        ok = srs.delete_card(params["card_id"])
    return (200, {"ok": True, "deleted": True}) if ok else (404, {"ok": False, "detail": "Không tìm thấy thẻ ôn tập."})


def _h_cards_due(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    with SpacedRepetitionEngine() as srs:
        due = srs.get_due_cards(deck=query.get("deck", ""), limit=_i(query.get("limit", "25"), 25))
    return 200, {"ok": True, "count": len(due), "cards": due}


def _h_cards_review(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    try:
        rating = int(body.get("rating") or 0)
        with SpacedRepetitionEngine() as srs:
            res = srs.review_card(params["card_id"], rating)
        return 200, res
    except KeyError as exc:
        return 404, {"ok": False, "detail": str(exc)}
    except ValueError as exc:
        return 400, {"ok": False, "detail": str(exc)}


def _h_cards_sync(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    with SpacedRepetitionEngine() as srs:
        res = srs.sync_cards_from_vault(include_annotations=bool(body.get("include_annotations", True)))
    return 200, res


def _h_cards_stats(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    with SpacedRepetitionEngine() as srs:
        res = srs.study_stats()
    return 200, res


def _h_cards_export_tsv(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    with SpacedRepetitionEngine() as srs:
        tsv = srs.export_anki_tsv(deck=query.get("deck", ""))
    return 200, {"ok": True, "filename": "kas_flashcards_anki.tsv", "tsv": tsv}


# -- 3. KAS Dataview, Live Transclusion, Inbox Triage & Tasks ---------------
def _h_dataview_run(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    q = str(body.get("query") or query.get("q") or "").strip()
    if not q:
        return 200, {"ok": True, "presets": sb_pro.DATAVIEW_PRESETS}
    res = sb_pro.run_dataview_query(q)
    return (200 if res.get("ok") else 400), res


def _h_transclude(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    res = sb_pro.resolve_transclusions(str(body.get("body_md") or ""), max_depth=max(1, min(3, int(body.get("max_depth") or 2))))
    return 200, res


def _h_inbox_list(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    res = sb_pro.get_inbox_queue(limit=_i(query.get("limit", "40"), 40))
    return 200, res


def _h_inbox_promote(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    nid = str(body.get("note_id") or "").strip()
    if not nid:
        return 400, {"ok": False, "detail": "Thiếu `note_id` cần chuyển hóa."}
    raw_links = body.get("extra_links")
    extra_links = [str(x) for x in raw_links] if isinstance(raw_links, list) else None
    raw_tags = body.get("tags")
    tags = [str(x) for x in raw_tags] if isinstance(raw_tags, list) else None
    res = sb_pro.promote_fleeting_note(
        nid,
        target_type=str(body.get("target_type") or "permanent"),
        new_title=str(body.get("new_title") or ""),
        moc_title=str(body.get("moc_title") or ""),
        extra_links=extra_links,
        tags=tags,
        folder_path=str(body.get("folder_path") or "Zettelkasten"),
    )
    return (200 if res.get("ok") else 404), res


def _h_tasks_toggle(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    nid = str(body.get("note_id") or "").strip()
    line_no = int(body.get("line_no") or 0)
    if not nid or line_no <= 0:
        return 400, {"ok": False, "detail": "Thiếu `note_id` hoặc `line_no` hợp lệ."}
    res = sb_pro.toggle_note_task(nid, line_no)
    return (200 if res.get("ok") else 400), res


# -- 4. GraphRAG, Literature Auto-Synthesis & Knowledge Gap Auditor ---------
def _h_graphrag(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    q = str(body.get("query") or query.get("q") or "").strip()
    if not q:
        return 400, {"ok": False, "detail": "Thiếu câu hỏi truy vấn `query`."}
    res = sb_pro.graph_rag_retrieve(
        q,
        limit=max(1, min(20, int(body.get("limit") or 6))),
        hops=max(1, min(3, int(body.get("hops") or 2))),
        branch=str(body.get("branch") or "").strip() or None,
    )
    return 200, res


def _h_synthesize_doc(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    key = str(body.get("doc_uid") or body.get("item_id") or "").strip()
    if not key:
        return 400, {"ok": False, "detail": "Thiếu `doc_uid` hoặc `item_id` tài liệu cần tổng hợp."}
    res = sb_pro.synthesize_literature_note(key, save=bool(body.get("save", True)))
    return (200 if res.get("ok") else 404), res


def _h_knowledge_gaps(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    return 200, sb_pro.detect_knowledge_gaps()


def build_brain_pro_routes(route_cls: Callable[..., Any]) -> List[Any]:
    return [
        # Spatial Knowledge Canvas (JSON Canvas 1.0)
        route_cls("GET", "/api/brain/canvases", _h_canvas_list, summary="Danh sách bảng Knowledge Canvas không gian"),
        route_cls("POST", "/api/brain/canvases", _h_canvas_upsert, summary="Tạo/cập nhật bảng Knowledge Canvas không gian"),
        route_cls("POST", "/api/brain/canvases/from-graph", _h_canvas_from_graph, summary="Khởi tạo bảng Canvas từ cụm Đồ thị Tri thức"),
        route_cls("POST", "/api/brain/canvases/import", _h_canvas_import, summary="Nhập tệp `.canvas` chuẩn Obsidian JSON Canvas 1.0"),
        route_cls("GET", "/api/brain/canvases/{canvas_id}", _h_canvas_get, summary="Đọc chi tiết 1 bảng Knowledge Canvas"),
        route_cls("DELETE", "/api/brain/canvases/{canvas_id}", _h_canvas_delete, summary="Xóa 1 bảng Knowledge Canvas"),
        route_cls("GET", "/api/brain/canvases/{canvas_id}/export", _h_canvas_export, summary="Xuất bảng Canvas sang chuẩn JSON Canvas 1.0 (.canvas)"),
        # FSRS v4.5 Spaced Repetition Flashcards
        route_cls("GET", "/api/brain/cards", _h_cards_list, summary="Danh sách thẻ ghi nhớ FSRS"),
        route_cls("POST", "/api/brain/cards", _h_cards_upsert, summary="Tạo/cập nhật thẻ ghi nhớ FSRS"),
        route_cls("GET", "/api/brain/cards/due", _h_cards_due, summary="Lấy hàng đợi thẻ đến hạn ôn tập FSRS kèm dự báo 4 mức"),
        route_cls("POST", "/api/brain/cards/sync", _h_cards_sync, summary="Tự động đồng bộ Flashcards từ ghi chú & highlight trong kho"),
        route_cls("GET", "/api/brain/cards/stats", _h_cards_stats, summary="Thống kê độ bền trí nhớ FSRS (Retention %, Streak, Decks)"),
        route_cls("GET", "/api/brain/cards/export-tsv", _h_cards_export_tsv, summary="Xuất bộ thẻ ôn tập sang Anki TSV"),
        route_cls("POST", "/api/brain/cards/{card_id}/review", _h_cards_review, summary="Chấm điểm ôn tập FSRS (1=Quên, 2=Khó, 3=Tốt, 4=Dễ)"),
        route_cls("DELETE", "/api/brain/cards/{card_id}", _h_cards_delete, summary="Xóa 1 thẻ ghi nhớ FSRS"),
        # KAS Dataview, Live Transclusion, Inbox Triage & Tasks
        route_cls("POST", "/api/brain/dataview", _h_dataview_run, summary="Chạy truy vấn động KAS Dataview (TABLE / LIST / TASK)"),
        route_cls("POST", "/api/brain/transclude", _h_transclude, summary="Phân giải nội dung nhúng thật ![[Note#Heading]] / ![[Doc]]"),
        route_cls("GET", "/api/brain/inbox", _h_inbox_list, summary="Hàng đợi xử lý Inbox (Fleeting & Orphan Notes)"),
        route_cls("POST", "/api/brain/inbox/promote", _h_inbox_promote, summary="Chuyển hóa Ghi chú nhanh thành Zettelkasten & nối vào MOC"),
        route_cls("POST", "/api/brain/tasks/toggle", _h_tasks_toggle, summary="Đánh dấu hoàn thành/chưa xong checkbox task ngay trong ghi chú"),
        # GraphRAG, Auto-Synthesize Literature Note & Knowledge Gaps
        route_cls("POST", "/api/brain/graphrag", _h_graphrag, summary="Truy vấn GraphRAG (Hybrid RAG + Ghi chú + Mở rộng 2-hop Knowledge Graph)"),
        route_cls("POST", "/api/brain/synthesize-doc", _h_synthesize_doc, summary="Tự tổng hợp Literature Note từ Highlight, Trích dẫn & Gợi ý liên kết"),
        route_cls("GET", "/api/brain/gaps", _h_knowledge_gaps, summary="Kiểm toán lỗ hổng tri thức (Mâu thuẫn, Cầu nối thiếu, Ghost Topics, Inbox, FSRS)"),
    ]
