"""Miền công cụ `file_studio` (5 công cụ): đọc, tạo, ghi an toàn, tìm & thay thế và lịch sử phiên bản tệp đa định dạng."""

from __future__ import annotations

from typing import Any, Dict, List

from karius_academic_system.ai.tool_domains._shared import _ann

DOMAIN_NAME = "file_studio"


def _tool_file_read(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ops import file_studio as fs

    return fs.open_file_document(
        item_id=str(args.get("item_id") or ""),
        path=str(args.get("path") or ""),
        page=max(1, int(args.get("page") or 1)),
        sheet=str(args.get("sheet") or ""),
    )


def _tool_file_create(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ops import file_studio as fs

    return fs.create_file_document(
        str(args.get("path") or ""),
        content=args.get("content") if "content" in args else None,
        template=str(args.get("template") or ""),
        overwrite=bool(args.get("overwrite", False)),
    )


def _tool_file_write(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ops import file_studio as fs

    raw_hdrs = args.get("headers")
    raw_rows = args.get("rows")
    return fs.save_file_document(
        item_id=str(args.get("item_id") or ""),
        path=str(args.get("path") or ""),
        content=args.get("content") if "content" in args else None,
        headers=[str(x) for x in raw_hdrs] if isinstance(raw_hdrs, list) else None,
        rows=raw_rows if isinstance(raw_rows, list) else None,
        sheet_name=str(args.get("sheet_name") or ""),
        docx_preset=str(args.get("docx_preset") or "academic_vn"),
        expected_sha256=str(args.get("expected_sha256") or ""),
        force=bool(args.get("force", False)),
        summary=str(args.get("summary") or ""),
    )


def _tool_file_replace(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ops import file_studio as fs

    return fs.replace_in_file(
        item_id=str(args.get("item_id") or ""),
        path=str(args.get("path") or ""),
        find=str(args.get("find") or ""),
        replace=str(args.get("replace") or ""),
        regex=bool(args.get("regex", False)),
        case_sensitive=bool(args.get("case_sensitive", False)),
        dry_run=bool(args.get("dry_run", True)),
        force=True,
    )


def _tool_file_revisions(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ops import file_studio as fs

    rev_id = str(args.get("restore_rev_id") or "").strip()
    if rev_id:
        return fs.restore_file_revision(rev_id)
    return fs.list_file_revisions(
        item_id=str(args.get("item_id") or ""),
        path=str(args.get("path") or ""),
        limit=int(args.get("limit") or 30),
    )


TOOLS: List[Dict[str, Any]] = [
    {
        "name": "kas_file_read",
        "description": "Đọc toàn văn hoặc phân trang tệp đa định dạng trong kho (Markdown, Code, JSON/YAML/XML, CSV/TSV/XLSX, Word .docx, PDF, EPUB, PPTX, ZIP) kèm mục lục, metadata & SHA-256.",
        "annotations": _ann("Đọc tệp đa định dạng (File Studio)", read_only=True, destructive=False, idempotent=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Đường dẫn tương đối của tệp trong kho"},
                "item_id": {"type": "string", "description": "Hoặc mã định danh item_id của tệp"},
                "page": {"type": "integer", "default": 1, "description": "Trang PDF / Chương EPUB / Slide PPTX"},
                "sheet": {"type": "string", "default": "", "description": "Tên sheet khi mở .xlsx"},
            },
        },
        "handler": _tool_file_read,
    },
    {
        "name": "kas_file_create",
        "description": "Tạo tệp mới trong kho KAS (`.md`, `.txt`, `.json`, `.yaml`, `.csv`, `.xlsx`, `.docx`, mã nguồn...) kèm mẫu khởi tạo & Sổ cái Hoàn tác.",
        "annotations": _ann("Tạo tệp mới trong kho", read_only=False, destructive=False, idempotent=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Đường dẫn tệp mới trong kho (vd: GhiChu/moi.md)"},
                "content": {"type": "string", "description": "Nội dung tệp (với .docx hỗ trợ Markdown)"},
                "template": {"type": "string", "default": "", "description": "Mẫu nhanh: markdown, docx, csv, xlsx, json, yaml, python, bibtex, txt"},
                "overwrite": {"type": "boolean", "default": False},
            },
            "required": ["path"],
        },
        "handler": _tool_file_create,
    },
    {
        "name": "kas_file_write",
        "description": "Chỉnh sửa & lưu tệp an toàn (Text/MD/Code/JSON/YAML/CSV/TSV/XLSX/DOCX) có kiểm tra xung đột `expected_sha256`, tự chụp Snapshot lịch sử & ghi Undo Journal.",
        "annotations": _ann("Chỉnh sửa & lưu tệp an toàn", read_only=False, destructive=False, idempotent=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Đường dẫn tương đối của tệp trong kho"},
                "item_id": {"type": "string", "description": "Hoặc mã định danh item_id"},
                "content": {"type": "string", "description": "Nội dung mới (với .docx là Markdown có cấu trúc)"},
                "headers": {"type": "array", "items": {"type": "string"}, "description": "Danh sách tiêu đề cột (cho .csv/.tsv/.xlsx)"},
                "rows": {"type": "array", "items": {"type": "array", "items": {"type": "string"}}, "description": "Các hàng dữ liệu bảng"},
                "sheet_name": {"type": "string", "default": ""},
                "docx_preset": {"type": "string", "default": "academic_vn"},
                "expected_sha256": {"type": "string", "default": ""},
                "force": {"type": "boolean", "default": False},
                "summary": {"type": "string", "default": ""},
            },
        },
        "handler": _tool_file_write,
    },
    {
        "name": "kas_file_replace",
        "description": "Tìm & thay thế hàng loạt trong tệp (hỗ trợ Regex); mặc định `dry_run=true` trả về Diff xem trước, đặt `dry_run=false` để lưu kèm Snapshot.",
        "annotations": _ann("Tìm & thay thế trong tệp", read_only=False, destructive=False, idempotent=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Đường dẫn tệp trong kho"},
                "item_id": {"type": "string", "default": ""},
                "find": {"type": "string", "description": "Chuỗi hoặc biểu thức cần tìm"},
                "replace": {"type": "string", "description": "Chuỗi thay thế"},
                "regex": {"type": "boolean", "default": False},
                "case_sensitive": {"type": "boolean", "default": False},
                "dry_run": {"type": "boolean", "default": True},
            },
            "required": ["find", "replace"],
        },
        "handler": _tool_file_replace,
    },
    {
        "name": "kas_file_revisions",
        "description": "Xem danh sách lịch sử phiên bản (Snapshots) của 1 tệp hoặc khôi phục về `restore_rev_id`.",
        "annotations": _ann("Lịch sử phiên bản & khôi phục tệp", read_only=False, destructive=False, idempotent=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "default": ""},
                "item_id": {"type": "string", "default": ""},
                "restore_rev_id": {"type": "string", "default": "", "description": "Nếu cung cấp sẽ khôi phục tệp về phiên bản snapshot này"},
                "limit": {"type": "integer", "default": 30},
            },
        },
        "handler": _tool_file_revisions,
    },
]

__all__ = ["DOMAIN_NAME", "TOOLS"]
