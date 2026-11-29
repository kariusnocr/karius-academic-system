"""Các tuyến Web API v2.2.0 cho Không gian Học thuật (Explorer đọc–ghi, Facets, Reader/Notes, Citations, Tags/Bases & Smart Rules).

Được nạp tự động vào `web/routes_v2.py` nên chạy đồng nhất 100% trên cả `stdlib-http` (Windows SAC-safe) và `FastAPI`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from karius_academic_system.ops import citations as cite_ops
from karius_academic_system.ops import explorer_ops as exp_ops
from karius_academic_system.ops import reader_notes, smart_rules
from karius_academic_system.store.academic_store import AcademicStore


def _parse_bool_opt(val: str) -> Optional[bool]:
    v = (val or "").strip().lower()
    if v in {"1", "true", "yes"}:
        return True
    if v in {"0", "false", "no"}:
        return False
    return None


# -- Explorer v2 (Đọc–Ghi + Faceted Search + Thumbnail) ---------------------
def _h_exp_mkdir(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    try:
        res = exp_ops.create_folder(str(body.get("parent_path") or ""), str(body.get("name") or ""))
        return (200 if res.get("ok") else 400), res
    except ValueError as exc:
        return 400, {"ok": False, "detail": str(exc)}


def _h_exp_rename(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    try:
        key = str(body.get("id") or body.get("path") or "").strip()
        res = exp_ops.rename_entry(key, str(body.get("new_name") or ""))
        return (200 if res.get("ok") else 400), res
    except ValueError as exc:
        return 400, {"ok": False, "detail": str(exc)}


def _h_exp_move(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    raw_items = body.get("items")
    items: List[Any] = raw_items if isinstance(raw_items, list) else []
    res = exp_ops.move_entries([str(x) for x in items], str(body.get("dest_path") or ""))
    return (200 if res.get("ok") else 400), res


def _h_exp_copy(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    raw_items = body.get("items")
    items: List[Any] = raw_items if isinstance(raw_items, list) else []
    res = exp_ops.copy_entries([str(x) for x in items], str(body.get("dest_path") or ""))
    return (200 if res.get("ok") else 400), res


def _h_exp_quarantine(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    raw_items = body.get("items")
    items: List[Any] = raw_items if isinstance(raw_items, list) else []
    res = exp_ops.quarantine_entries([str(x) for x in items])
    return (200 if res.get("ok") else 400), res


def _h_exp_facets(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    def _opt_int(k: str) -> Optional[int]:
        raw = query.get(k, "")
        return int(raw) if raw and raw.isdigit() else None

    res = exp_ops.faceted_search(
        q=query.get("q", ""),
        category=query.get("category", ""),
        branch=query.get("branch", ""),
        tag=query.get("tag", ""),
        starred=_parse_bool_opt(query.get("starred", "")),
        reading_status=query.get("reading_status", ""),
        has_ocr=_parse_bool_opt(query.get("has_ocr", "")),
        has_citation=_parse_bool_opt(query.get("has_citation", "")),
        min_size=_opt_int("min_size"),
        max_size=_opt_int("max_size"),
        modified_after=query.get("modified_after", ""),
        modified_before=query.get("modified_before", ""),
        sort_by=query.get("sort_by", "modified") or "modified",
        limit=_opt_int("limit") or 100,
    )
    return 200, res


def handle_thumb_binary(query: Dict[str, str]) -> Tuple[int, bytes, str]:
    """Trả dữ liệu ảnh JPEG thumbnail trực tiếp cho `<img src='/api/explorer/thumb?id=...'>`."""
    key = str(query.get("id") or query.get("path") or "").strip()
    if not key:
        return 400, b'{"ok":false,"detail":"Thieu id hoac path"}', "application/json; charset=utf-8"
    try:
        sz = max(64, min(640, int(query.get("size") or "320")))
    except ValueError:
        sz = 320
    res = exp_ops.get_or_create_thumbnail(key, max_size=sz)
    if not res.get("ok"):
        return 404, b'{"ok":false,"detail":"Khong tao duoc thumbnail"}', "application/json; charset=utf-8"
    p = Path(res["thumb_path"])
    return 200, p.read_bytes(), str(res.get("mime_type") or "image/jpeg")


# -- Reader Studio, Trạng thái đọc & Ghi chú Obsidian ([[Wikilinks]]) -------
def _h_reader_state(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    key = str(body.get("doc_uid") or body.get("item_id") or "").strip()
    if not key:
        return 400, {"ok": False, "detail": "Thiếu `doc_uid` hoặc `item_id`."}
    try:
        with AcademicStore() as astore:
            res = astore.update_reading_state(
                key,
                status=body.get("reading_status") if "reading_status" in body else body.get("status"),
                locator=body.get("reading_locator") if "reading_locator" in body else body.get("locator"),
                progress=body.get("reading_progress") if "reading_progress" in body else body.get("progress"),
            )
        return 200, res
    except ValueError as exc:
        return 400, {"ok": False, "detail": str(exc)}


def _h_reader_export_md(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    key = str(query.get("doc_uid") or query.get("item_id") or "").strip()
    if not key:
        return 400, {"ok": False, "detail": "Thiếu `doc_uid` hoặc `item_id`."}
    res = reader_notes.export_document_annotations_markdown(key)
    return (200 if res.get("ok") else 404), res


def _h_notes_list(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    key = str(query.get("doc_uid") or query.get("item_id") or "").strip()
    with AcademicStore() as astore:
        notes = astore.list_notes(doc_uid_or_item_id=key)
    return 200, {"ok": True, "count": len(notes), "notes": notes}


def _h_notes_upsert(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    title = str(body.get("title") or "").strip()
    if not title:
        return 400, {"ok": False, "detail": "Thiếu tiêu đề ghi chú `title`."}
    with AcademicStore() as astore:
        note = astore.upsert_note(
            title,
            str(body.get("body_md") or ""),
            doc_uid_or_item_id=str(body.get("doc_uid") or body.get("item_id") or ""),
            obsidian_rel_path=str(body.get("obsidian_rel_path") or ""),
            note_id=str(body.get("note_id") or "") or None,
        )
    return 200, {"ok": True, "note": note}


def _h_notes_get(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    with AcademicStore() as astore:
        note = astore.get_note(params["note_id"])
    return (200, {"ok": True, "note": note}) if note else (404, {"ok": False, "detail": "Không tìm thấy ghi chú."})


def _h_notes_delete(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    with AcademicStore() as astore:
        deleted = astore.delete_note(params["note_id"])
    return (200, {"ok": True, "deleted": True}) if deleted else (404, {"ok": False, "detail": "Không tìm thấy ghi chú."})


# -- Trích dẫn học thuật (DOI / ISBN / arXiv / BibTeX / RIS / APA7 / IEEE) --
def _h_citations_list(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    key = str(query.get("doc_uid") or query.get("item_id") or "").strip()
    with AcademicStore() as astore:
        if key:
            cit = astore.get_citation(key)
            return 200, {"ok": True, "citation": cit}
        cits = astore.list_citations()
    return 200, {"ok": True, "count": len(cits), "citations": cits}


def _h_citations_lookup(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    res = cite_ops.resolve_citation(
        doi=str(body.get("doi") or ""),
        isbn=str(body.get("isbn") or ""),
        arxiv_id=str(body.get("arxiv_id") or ""),
        text=str(body.get("text") or ""),
    )
    if res.get("ok") and body.get("save_for"):
        with AcademicStore() as astore:
            res["saved"] = astore.upsert_citation(str(body["save_for"]), res["citation"])
    return (200 if res.get("ok") else 404), res


def _h_citations_save(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    key = str(body.get("doc_uid") or body.get("item_id") or "").strip()
    if not key:
        return 400, {"ok": False, "detail": "Thiếu `doc_uid` hoặc `item_id`."}
    norm = cite_ops._normalize_citation(body)
    with AcademicStore() as astore:
        saved = astore.upsert_citation(key, norm)
    return 200, {"ok": True, "citation": saved}


def _h_citations_export(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    fmt = str(query.get("format") or "bibtex").strip()
    key = str(query.get("doc_uid") or query.get("item_id") or "").strip()
    with AcademicStore() as astore:
        if key:
            c = astore.get_citation(key)
            cits = [c] if c else []
        else:
            cits = astore.list_citations()
    try:
        out = cite_ops.export_citations(cits, fmt=fmt)
        return 200, {"ok": True, "format": fmt, "count": len(cits), "output": out}
    except ValueError as exc:
        return 400, {"ok": False, "detail": str(exc)}


# -- Thẻ phân cấp, Sao, Bộ sưu tập ảo & Smart Views (Bases) -----------------
def _h_tags_list(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    with AcademicStore() as astore:
        tags = astore.list_tags()
    return 200, {"ok": True, "count": len(tags), "tags": tags}


def _h_tags_upsert(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    try:
        with AcademicStore() as astore:
            tag = astore.upsert_tag(str(body.get("name") or ""), color=str(body.get("color") or "#6366f1"))
        return 200, {"ok": True, "tag": tag}
    except ValueError as exc:
        return 400, {"ok": False, "detail": str(exc)}


def _h_doc_tags_set(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    key = str(body.get("doc_uid") or body.get("item_id") or "").strip()
    if not key:
        return 400, {"ok": False, "detail": "Thiếu `doc_uid` hoặc `item_id`."}
    raw_tags = body.get("tags")
    tag_list = [str(x) for x in raw_tags] if isinstance(raw_tags, list) else []
    with AcademicStore() as astore:
        if body.get("remove"):
            res = astore.remove_document_tag(key, str(body["remove"]))
        else:
            res = astore.set_document_tags(key, tag_list, replace=bool(body.get("replace", False)))
    return 200, res


def _h_doc_star(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    key = str(body.get("doc_uid") or body.get("item_id") or "").strip()
    if not key:
        return 400, {"ok": False, "detail": "Thiếu `doc_uid` hoặc `item_id`."}
    with AcademicStore() as astore:
        res = astore.set_starred(key, bool(body.get("starred", True)))
    return 200, res


def _h_collections_list(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    with AcademicStore() as astore:
        cols = astore.list_collections()
    return 200, {"ok": True, "count": len(cols), "collections": cols}


def _h_collections_upsert(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    name = str(body.get("name") or "").strip()
    if not name:
        return 400, {"ok": False, "detail": "Thiếu tên bộ sưu tập `name`."}
    with AcademicStore() as astore:
        res = astore.upsert_collection(
            name,
            description=str(body.get("description") or ""),
            filter_spec=body.get("filter") if isinstance(body.get("filter"), dict) else None,
            doc_uids=body.get("doc_uids") if isinstance(body.get("doc_uids"), list) else None,
            col_id=str(body.get("col_id") or "") or None,
        )
    return 200, res


def _h_bases_view(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    with AcademicStore() as astore:
        res = astore.bases_view(
            mode=query.get("mode", "table") or "table",
            branch=query.get("branch", "") or None,
            tag=query.get("tag", "") or None,
            starred_only=bool(_parse_bool_opt(query.get("starred", ""))),
            reading_status=query.get("reading_status", "") or None,
            limit=int(query.get("limit", "200") or "200"),
        )
    return 200, res


# -- Smart Automation Rules Engine ------------------------------------------
def _h_smart_rules_get(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    return 200, {"ok": True, "path": str(smart_rules.smart_rules_path()), "rules": smart_rules.load_smart_rules()}


def _h_smart_rules_save(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    rules = body.get("rules")
    if not isinstance(rules, list):
        return 400, {"ok": False, "detail": "Thiếu danh sách `rules`."}
    saved = smart_rules.save_smart_rules(rules)
    return 200, {"ok": True, "path": str(saved), "rules": smart_rules.load_smart_rules()}


def _h_smart_rules_eval(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    fname = str(body.get("filename") or "").strip()
    if not fname:
        return 400, {"ok": False, "detail": "Thiếu `filename` cần đánh giá."}
    res = smart_rules.evaluate_file(
        fname,
        text=str(body.get("text") or ""),
        size_bytes=int(body.get("size_bytes") or 0),
        rel_folder=str(body.get("rel_folder") or ""),
    )
    return 200, res


def _h_smart_rules_run(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    target = str(body.get("path") or body.get("id") or "").strip()
    if not target:
        return 400, {"ok": False, "detail": "Thiếu `path` hoặc `id` tệp cần chạy Smart Rules."}
    res = smart_rules.run_smart_rules_on_file(
        target,
        text=str(body.get("text") or ""),
        execute=bool(body.get("execute", False)),
        lookup_online=bool(body.get("lookup_online", False)),
        run_ocr=bool(body.get("run_ocr", False)),
    )
    return (200 if res.get("ok") else 400), res


def build_academic_routes(route_cls: Callable[..., Any]) -> List[Any]:
    return [
        # Explorer v2 Read–Write + Facets + Thumbnail + Dropzone Upload
        route_cls("POST", "/api/explorer/mkdir", _h_exp_mkdir, summary="Tạo thư mục mới (ghi Undo Journal)"),
        route_cls("POST", "/api/explorer/rename", _h_exp_rename, summary="Đổi tên tệp/thư mục an toàn (ghi Undo Journal)"),
        route_cls("POST", "/api/explorer/move", _h_exp_move, summary="Di chuyển hàng loạt tệp/thư mục (ghi Undo Journal)"),
        route_cls("POST", "/api/explorer/copy", _h_exp_copy, summary="Sao chép hàng loạt tệp/thư mục"),
        route_cls("POST", "/api/explorer/quarantine", _h_exp_quarantine, summary="Cách ly an toàn (không xóa vĩnh viễn, có Undo)"),
        route_cls("POST", "/api/explorer/upload-to", None, stream="upload_to", summary="Tải tệp kéo-thả vào thư mục đang duyệt"),
        route_cls("GET", "/api/explorer/thumb", None, stream="thumb", summary="Tạo & phục vụ ảnh thumbnail JPEG nền"),
        route_cls("GET", "/api/explorer/facets", _h_exp_facets, summary="Tìm kiếm & lọc đa chiều (Faceted Search)"),
        # Reader Studio & Ghi chú [[Wikilinks]] + Backlinks
        route_cls("POST", "/api/reader/state", _h_reader_state, summary="Lưu trạng thái & vị trí đọc dở của tài liệu"),
        route_cls("GET", "/api/reader/export-md", _h_reader_export_md, summary="Xuất highlight & ghi chú chuẩn Obsidian Markdown"),
        route_cls("GET", "/api/notes", _h_notes_list, summary="Danh sách ghi chú Markdown [[Wikilinks]]"),
        route_cls("POST", "/api/notes", _h_notes_upsert, summary="Tạo/cập nhật ghi chú Markdown (tự tách [[Wikilinks]])"),
        route_cls("GET", "/api/notes/{note_id}", _h_notes_get, summary="Đọc ghi chú kèm danh sách Backlinks"),
        route_cls("DELETE", "/api/notes/{note_id}", _h_notes_delete, summary="Xóa ghi chú"),
        # Trích dẫn DOI / ISBN / arXiv / BibTeX / RIS / APA7 / IEEE / Chicago
        route_cls("GET", "/api/citations", _h_citations_list, summary="Liệt kê hoặc xem trích dẫn học thuật"),
        route_cls("POST", "/api/citations/lookup", _h_citations_lookup, summary="Tra cứu DOI/ISBN/arXiv qua CrossRef/OpenAlex/OpenLibrary/arXiv"),
        route_cls("POST", "/api/citations/save", _h_citations_save, summary="Lưu siêu dữ liệu trích dẫn gắn với tài liệu"),
        route_cls("GET", "/api/citations/export", _h_citations_export, summary="Xuất trích dẫn (BibTeX / RIS / CSL-JSON / APA7 / IEEE / Chicago)"),
        # Thẻ phân cấp, Yêu thích, Bộ sưu tập ảo & Smart Views (Bases)
        route_cls("GET", "/api/tags", _h_tags_list, summary="Danh sách thẻ phân cấp & số lượng tài liệu"),
        route_cls("POST", "/api/tags", _h_tags_upsert, summary="Tạo/cập nhật thẻ phân cấp"),
        route_cls("POST", "/api/documents/tags", _h_doc_tags_set, summary="Gắn hoặc gỡ thẻ cho tài liệu"),
        route_cls("POST", "/api/documents/star", _h_doc_star, summary="Đánh dấu/bỏ yêu thích tài liệu"),
        route_cls("GET", "/api/collections", _h_collections_list, summary="Danh sách bộ sưu tập ảo"),
        route_cls("POST", "/api/collections", _h_collections_upsert, summary="Tạo/cập nhật bộ sưu tập ảo"),
        route_cls("GET", "/api/bases/view", _h_bases_view, summary="Smart Views (Bases: Table / Gallery / Kanban trạng thái đọc)"),
        # Smart Automation Rules
        route_cls("GET", "/api/smart-rules", _h_smart_rules_get, summary="Đọc danh sách Smart Automation Rules"),
        route_cls("POST", "/api/smart-rules", _h_smart_rules_save, summary="Lưu danh sách Smart Automation Rules"),
        route_cls("POST", "/api/smart-rules/evaluate", _h_smart_rules_eval, summary="Chạy thử đánh giá Smart Rules trên 1 tệp"),
        route_cls("POST", "/api/smart-rules/run", _h_smart_rules_run, summary="Thực thi chuỗi Smart Rules (dry-run hoặc có Undo Journal)"),
    ]
