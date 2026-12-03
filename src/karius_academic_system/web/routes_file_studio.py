"""Các tuyến Web API v2.8.0 cho KAS File Studio (Đọc & Chỉnh sửa Tệp Đa định dạng, Diff, Tìm/Thay thế,
Định dạng/Kiểm cú pháp, Lịch sử Phiên bản + Khôi phục & Chuyển đổi định dạng).

Được nạp tự động vào `web/routes_v2.py` để bảo đảm tương đương 100% giữa `FastAPI` và `stdlib-http`.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Tuple

from karius_academic_system.ops import file_studio as fs


def _i(val: Any, default: int) -> int:
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def _h_file_open(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    try:
        res = fs.open_file_document(
            item_id=query.get("id", "") or query.get("item_id", ""),
            path=query.get("path", ""),
            page=max(1, _i(query.get("page", "1"), 1)),
            sheet=query.get("sheet", ""),
            inner_path=query.get("inner_path", ""),
            max_rows=max(1, min(fs.MAX_TABLE_ROWS, _i(query.get("max_rows", "500"), 500))),
        )
        return 200, res
    except FileNotFoundError as exc:
        return 404, {"ok": False, "detail": str(exc)}
    except (ValueError, IsADirectoryError) as exc:
        return 400, {"ok": False, "detail": str(exc)}


def _h_file_create(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    try:
        rel_path = str(body.get("path") or "").strip()
        raw_hdrs = body.get("headers")
        raw_rows = body.get("rows")
        res = fs.create_file_document(
            rel_path,
            content=body.get("content") if "content" in body else None,
            template=str(body.get("template") or ""),
            headers=[str(x) for x in raw_hdrs] if isinstance(raw_hdrs, list) else None,
            rows=raw_rows if isinstance(raw_rows, list) else None,
            docx_preset=str(body.get("docx_preset") or "academic_vn"),
            overwrite=bool(body.get("overwrite", False)),
        )
        return 200, res
    except FileExistsError as exc:
        return 409, {"ok": False, "detail": str(exc)}
    except ValueError as exc:
        return 400, {"ok": False, "detail": str(exc)}


def _h_file_save(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    try:
        raw_hdrs = body.get("headers")
        raw_rows = body.get("rows")
        res = fs.save_file_document(
            item_id=str(body.get("id") or body.get("item_id") or ""),
            path=str(body.get("path") or ""),
            content=body.get("content") if "content" in body else None,
            headers=[str(x) for x in raw_hdrs] if isinstance(raw_hdrs, list) else None,
            rows=raw_rows if isinstance(raw_rows, list) else None,
            sheet_name=str(body.get("sheet_name") or ""),
            docx_preset=str(body.get("docx_preset") or "academic_vn"),
            line_ending=str(body.get("line_ending") or "preserve"),
            expected_sha256=str(body.get("expected_sha256") or ""),
            force=bool(body.get("force", False)),
            summary=str(body.get("summary") or ""),
        )
        if res.get("conflict"):
            return 409, res
        return 200, res
    except FileNotFoundError as exc:
        return 404, {"ok": False, "detail": str(exc)}
    except (ValueError, IsADirectoryError) as exc:
        return 400, {"ok": False, "detail": str(exc)}


def _h_file_diff(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    try:
        res = fs.diff_file_document(
            item_id=str(body.get("id") or body.get("item_id") or ""),
            path=str(body.get("path") or ""),
            proposed_content=str(body.get("content") or ""),
        )
        return 200, res
    except FileNotFoundError as exc:
        return 404, {"ok": False, "detail": str(exc)}
    except ValueError as exc:
        return 400, {"ok": False, "detail": str(exc)}


def _h_file_search(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    try:
        res = fs.search_in_file(
            item_id=str(body.get("id") or body.get("item_id") or ""),
            path=str(body.get("path") or ""),
            query=str(body.get("query") or ""),
            regex=bool(body.get("regex", False)),
            case_sensitive=bool(body.get("case_sensitive", False)),
            limit=max(1, min(500, _i(body.get("limit"), 120))),
        )
        return (200 if res.get("ok") else 400), res
    except FileNotFoundError as exc:
        return 404, {"ok": False, "detail": str(exc)}
    except ValueError as exc:
        return 400, {"ok": False, "detail": str(exc)}


def _h_file_replace(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    try:
        res = fs.replace_in_file(
            item_id=str(body.get("id") or body.get("item_id") or ""),
            path=str(body.get("path") or ""),
            find=str(body.get("find") or ""),
            replace=str(body.get("replace") or ""),
            regex=bool(body.get("regex", False)),
            case_sensitive=bool(body.get("case_sensitive", False)),
            expected_sha256=str(body.get("expected_sha256") or ""),
            force=bool(body.get("force", False)),
            dry_run=bool(body.get("dry_run", True)),
        )
        if res.get("conflict"):
            return 409, res
        return (200 if res.get("ok") else 400), res
    except FileNotFoundError as exc:
        return 404, {"ok": False, "detail": str(exc)}
    except ValueError as exc:
        return 400, {"ok": False, "detail": str(exc)}


def _h_file_format(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    res = fs.validate_and_format_content(
        str(body.get("content") or ""),
        ext=str(body.get("ext") or ""),
        action=str(body.get("action") or "format"),
    )
    return 200, res


def _h_file_revisions_list(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    res = fs.list_file_revisions(
        item_id=query.get("id", "") or query.get("item_id", ""),
        path=query.get("path", ""),
        limit=_i(query.get("limit", "50"), 50),
    )
    return 200, res


def _h_file_revision_get(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    res = fs.get_file_revision(params["rev_id"])
    return (200 if res.get("ok") else 404), res


def _h_file_revision_restore(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    res = fs.restore_file_revision(params["rev_id"])
    return (200 if res.get("ok") else 404), res


def _h_file_convert(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    try:
        res = fs.convert_file_format(
            item_id=str(body.get("id") or body.get("item_id") or ""),
            path=str(body.get("path") or ""),
            target_format=str(body.get("target_format") or "md"),
            output_path=str(body.get("output_path") or ""),
            docx_preset=str(body.get("docx_preset") or "academic_vn"),
        )
        return (200 if res.get("ok") else 400), res
    except FileNotFoundError as exc:
        return 404, {"ok": False, "detail": str(exc)}
    except ValueError as exc:
        return 400, {"ok": False, "detail": str(exc)}


def _h_file_recent(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    return 200, fs.list_recent_files(limit=_i(query.get("limit", "25"), 25))


def _h_file_templates(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    return 200, {"ok": True, "count": len(fs.FILE_TEMPLATES), "templates": fs.FILE_TEMPLATES}


def build_file_studio_routes(route_cls: Callable[..., Any]) -> List[Any]:
    return [
        route_cls("GET", "/api/files/open", _h_file_open, summary="Mở & đọc tệp đa định dạng (phân trang, cấu trúc, bảng, DOCX, PDF, EPUB, PPTX, ZIP)"),
        route_cls("POST", "/api/files/create", _h_file_create, summary="Tạo tệp mới trong kho (MD/TXT/JSON/YAML/CSV/XLSX/DOCX/Code) kèm Undo Journal"),
        route_cls("POST", "/api/files/save", _h_file_save, summary="Lưu chỉnh sửa tệp an toàn (Kiểm tra SHA-256, Snapshot, Ghi nguyên tử & Undo Journal)"),
        route_cls("POST", "/api/files/diff", _h_file_diff, summary="Xem trước Diff thống nhất trước khi lưu tệp"),
        route_cls("POST", "/api/files/search", _h_file_search, summary="Tìm kiếm trong nội dung tệp (hỗ trợ Regex, số dòng/trang/chương/slide)"),
        route_cls("POST", "/api/files/replace", _h_file_replace, summary="Tìm & thay thế hàng loạt trong tệp (dry-run hoặc lưu kèm Snapshot)"),
        route_cls("POST", "/api/files/format", _h_file_format, summary="Kiểm tra cú pháp & định dạng/thu gọn (JSON, XML, Python AST, CSV/TSV, YAML)"),
        route_cls("GET", "/api/files/recent", _h_file_recent, summary="Danh sách tệp chỉnh sửa & truy cập gần đây"),
        route_cls("GET", "/api/files/templates", _h_file_templates, summary="Danh sách mẫu tạo tệp nhanh"),
        route_cls("POST", "/api/files/convert", _h_file_convert, summary="Chuyển đổi định dạng tệp (md↔docx, md→html, csv↔tsv↔xlsx↔json, pdf/epub→md)"),
        route_cls("GET", "/api/files/revisions", _h_file_revisions_list, summary="Lịch sử phiên bản (Snapshots) của tệp"),
        route_cls("GET", "/api/files/revisions/{rev_id}", _h_file_revision_get, summary="Xem chi tiết nội dung & diff của 1 snapshot"),
        route_cls("POST", "/api/files/revisions/{rev_id}/restore", _h_file_revision_restore, summary="Khôi phục tệp về phiên bản snapshot đã chọn"),
    ]
