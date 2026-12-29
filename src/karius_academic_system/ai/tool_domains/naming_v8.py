"""Miền công cụ `naming_v8` (3 công cụ): AI Naming Pipeline 6 tầng, bản đồ danh mục V8 chuẩn quốc tế & lập kế hoạch hàng loạt."""

from __future__ import annotations

from typing import Any, Dict, List

from karius_academic_system import core as sc
from karius_academic_system.ai.tool_domains._shared import _ann, _resolve_tool_path

DOMAIN_NAME = "naming_v8"


def _tool_ai_suggest_name(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ops.naming_pipeline import run_naming_pipeline

    name = str(args.get("name") or "").strip()
    local_raw = str(args.get("local_path") or "").strip()
    local_p = _resolve_tool_path(local_raw) if local_raw else None
    if not name and local_p:
        name = local_p.name
    if not name:
        return {"ok": False, "error": "Thiếu tham số `name` hoặc `local_path`."}
    res = run_naming_pipeline(
        name,
        is_folder=bool(args.get("is_folder", False)),
        parent_path=str(args.get("parent_path") or "").strip(),
        local_path=local_p,
        text_override=str(args.get("text_override") or ""),
        preset=str(args.get("preset") or "").strip() or None,
        catalog_profile=str(args.get("catalog_profile") or "").strip() or None,
        use_ai=bool(args.get("use_ai", True)),
        use_ocr=bool(args.get("use_ocr", False)),
        lookup_citations=bool(args.get("lookup_citations", False)),
    )
    return {"ok": True, "result": res}


def _tool_catalog_taxonomy_plan(args: Dict[str, Any]) -> Dict[str, Any]:
    index = sc.load_index(required=False)
    if not index:
        return {"ok": False, "error": "Chưa có chỉ mục kho. Hãy chạy `kas quet` trước."}
    profile = str(args.get("profile") or "iso_archival_v8").strip()
    branch = sc.normalize_branch(str(args.get("branch") or "").strip() or None)
    limit = max(1, min(300, int(args.get("limit") or 50)))
    plan = sc.build_catalog_taxonomy_plan(index, profile=profile, branch=branch)
    plan["entries"] = plan["entries"][:limit]
    return plan


def _tool_naming_pipeline_batch(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ops.naming_pipeline import plan_batch_naming

    index = sc.load_index(required=False)
    if not index:
        return {"ok": False, "error": "Chưa có chỉ mục kho. Hãy chạy `kas quet` trước."}
    return plan_batch_naming(
        index,
        branch=str(args.get("branch") or "").strip() or None,
        preset=str(args.get("preset") or "").strip() or None,
        catalog_profile=str(args.get("catalog_profile") or "").strip() or None,
        use_ai=bool(args.get("use_ai", True)),
        only_noncompliant=bool(args.get("only_noncompliant", False)),
        max_items=max(1, min(200, int(args.get("max_items") or 40))),
    )


TOOLS: List[Dict[str, Any]] = [
    {
        "name": "kas_ai_suggest_name",
        "description": "Chạy Pipeline xử lý 6 tầng + AI đặt tên chuẩn quốc tế (ISO 8601, ISO 15489, Johnny.Decimal, FAIR, APA, KAS V8) kèm phân loại danh mục DDC/ISO và điểm tin cậy.",
        "annotations": _ann("Đặt tên & phân loại bằng AI Pipeline", read_only=True, destructive=False, idempotent=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Tên tệp hoặc thư mục cần chuẩn hóa"},
                "local_path": {"type": "string", "description": "Đường dẫn tệp cục bộ (tùy chọn để đọc nội dung/EXIF/ID3/OCR)", "default": ""},
                "is_folder": {"type": "boolean", "default": False},
                "parent_path": {"type": "string", "default": ""},
                "preset": {"type": "string", "description": "Preset chuẩn quốc tế (kas_v8_international, iso_8601_archival, johnny_decimal, fair_research_data, academic_citation_apa, academic_v6...)", "default": ""},
                "catalog_profile": {"type": "string", "default": ""},
                "use_ai": {"type": "boolean", "default": True},
                "use_ocr": {"type": "boolean", "default": False},
                "lookup_citations": {"type": "boolean", "default": False},
                "text_override": {"type": "string", "default": ""},
            },
            "required": ["name"],
        },
        "handler": _tool_ai_suggest_name,
    },
    {
        "name": "kas_catalog_taxonomy_plan",
        "description": "Lập bản đồ đặt tên danh mục thế hệ mới V8 (0 trùng tên) kèm mã phân loại quốc tế ISO 15489, DDC & Johnny.Decimal cho toàn kho hoặc 1 nhánh.",
        "annotations": _ann("Lập bản đồ danh mục V8 chuẩn quốc tế", read_only=True, destructive=False, idempotent=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "profile": {
                    "type": "string",
                    "description": "Hồ sơ danh mục: academic_v7 | iso_archival_v8 | johnny_decimal_v8 | bilingual_academic_v8 | posix_flat_v8",
                    "default": "iso_archival_v8",
                },
                "branch": {"type": "string", "default": ""},
                "limit": {"type": "integer", "default": 50},
            },
        },
        "handler": _tool_catalog_taxonomy_plan,
    },
    {
        "name": "kas_naming_pipeline_batch",
        "description": "Lập kế hoạch đặt tên chuẩn quốc tế + AI hàng loạt (chỉ đọc dry-run) cho một nhánh hoặc toàn bộ kho đang hoạt động.",
        "annotations": _ann("Kế hoạch đặt tên AI hàng loạt (chỉ đọc)", read_only=True, destructive=False, idempotent=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "branch": {"type": "string", "default": ""},
                "preset": {"type": "string", "default": ""},
                "catalog_profile": {"type": "string", "default": ""},
                "use_ai": {"type": "boolean", "default": True},
                "only_noncompliant": {"type": "boolean", "default": False},
                "max_items": {"type": "integer", "default": 40},
            },
        },
        "handler": _tool_naming_pipeline_batch,
    },
]

__all__ = ["DOMAIN_NAME", "TOOLS"]
