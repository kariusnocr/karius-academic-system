"""Các tuyến API thống nhất cho Hệ thống Đặt tên Danh mục V8, Chuẩn Quốc tế & Pipeline AI (`web/routes_naming.py`).

Dùng chung cho cả FastAPI và `stdlib-http` thông qua bảng định tuyến `routes_v2.ROUTES` (bảo đảm 100% Route Parity).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Tuple

from karius_academic_system import core as sc


def _h_naming_standards(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    from karius_academic_system.ops.naming_pipeline import pipeline_capabilities

    return 200, pipeline_capabilities()


def _h_naming_ai_suggest(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    from karius_academic_system.ops.naming_pipeline import run_naming_pipeline

    name = str(body.get("name") or "").strip()
    local_raw = str(body.get("local_path") or "").strip()
    local_p = Path(local_raw).expanduser().resolve() if local_raw else None
    if not name and local_p:
        name = local_p.name
    if not name:
        return 400, {"ok": False, "detail": "Thiếu trường `name` hoặc `local_path`."}

    raw_rules = body.get("rules")
    rules_obj = sc.NamingRuleSet.from_dict(raw_rules) if isinstance(raw_rules, dict) else None
    preset = str(body.get("preset") or "").strip() or None
    cat_prof = str(body.get("catalog_profile") or "").strip() or None

    res = run_naming_pipeline(
        name,
        is_folder=bool(body.get("is_folder", False)),
        mime=str(body.get("mime") or ""),
        parent_path=str(body.get("parent_path") or ""),
        local_path=local_p,
        item_id=str(body.get("item_id") or ""),
        text_override=str(body.get("text_override") or ""),
        rules=rules_obj,
        preset=preset,
        catalog_profile=cat_prof,
        use_ai=bool(body.get("use_ai", True)),
        use_content=bool(body.get("use_content", True)),
        use_ocr=bool(body.get("use_ocr", False)),
        lookup_citations=bool(body.get("lookup_citations", False)),
    )
    return 200, {"ok": True, "result": res}


def _h_naming_catalog_plan(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    index = sc.load_index(required=False)
    if not index:
        return 400, {"ok": False, "detail": "Chưa có chỉ mục kho. Hãy chạy quét kho trước."}
    profile = str(body.get("profile") or query.get("profile") or "iso_archival_v8").strip()
    branch = sc.normalize_branch(str(body.get("branch") or query.get("branch") or "").strip() or None)
    limit = max(1, min(500, int(body.get("limit") or query.get("limit") or 100)))
    plan = sc.build_catalog_taxonomy_plan(index, profile=profile, branch=branch)
    plan["total_entries"] = len(plan["entries"])
    plan["entries"] = plan["entries"][:limit]
    return 200, plan


def _h_naming_batch_plan(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    from karius_academic_system.ops.naming_pipeline import execute_batch_naming, plan_batch_naming

    index = sc.load_index(required=False)
    if not index:
        return 400, {"ok": False, "detail": "Chưa có chỉ mục kho. Hãy chạy quét kho trước."}
    plan = plan_batch_naming(
        index,
        branch=str(body.get("branch") or "").strip() or None,
        preset=str(body.get("preset") or "").strip() or None,
        catalog_profile=str(body.get("catalog_profile") or "").strip() or None,
        use_ai=bool(body.get("use_ai", True)),
        use_content=bool(body.get("use_content", True)),
        use_ocr=bool(body.get("use_ocr", False)),
        lookup_citations=bool(body.get("lookup_citations", False)),
        include_folders=bool(body.get("include_folders", True)),
        only_noncompliant=bool(body.get("only_noncompliant", False)),
        max_items=max(1, min(300, int(body.get("max_items") or 60))),
    )
    if bool(body.get("execute", False)):
        exec_res = execute_batch_naming(
            plan,
            index=index,
            execute=True,
            min_confidence=float(body.get("min_confidence", 0.70)),
            skip_review_items=bool(body.get("skip_review_items", False)),
        )
        if exec_res.get("renamed"):
            sc.save_index(index)
        plan["execution"] = exec_res
    return 200, plan


def build_naming_routes(RouteCls: Any) -> List[Any]:
    return [
        RouteCls("GET", "/api/v2/naming/standards", _h_naming_standards, summary="Chuẩn đặt tên quốc tế, hồ sơ danh mục V8 & năng lực Pipeline AI"),
        RouteCls("POST", "/api/v2/naming/ai-suggest", _h_naming_ai_suggest, summary="Đặt tên & phân loại 1 tệp/thư mục qua Pipeline 6 tầng + AI"),
        RouteCls("POST", "/api/v2/naming/catalog-plan", _h_naming_catalog_plan, summary="Lập bản đồ danh mục chuẩn quốc tế V8 (0 va chạm)"),
        RouteCls("POST", "/api/v2/naming/batch-plan", _h_naming_batch_plan, summary="Lập kế hoạch / thực thi đặt tên chuẩn quốc tế + AI theo lô (có Undo)"),
    ]
