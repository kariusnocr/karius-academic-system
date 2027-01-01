"""Naming, audit, Zotero bridge, diagnostics & annotation handlers for `core_vault_rag` (L5)."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

from karius_academic_system import __version__
from karius_academic_system import core as sc
from karius_academic_system.ai.tool_domains._shared import (
    _is_vault_jail_enforced,
    _resolve_tool_path,
    active_vault_context,
    open_active_db,
)
from karius_academic_system.core.naming_rules import (
    NAMING_PRESETS,
    NamingRuleSet,
    apply_naming_preset,
    get_active_naming_rules,
    preview_naming,
    save_naming_rules,
)


def _str_list(val: Any) -> Optional[List[str]]:
    if val is None:
        return None
    if isinstance(val, str):
        out = [x.strip() for x in val.split(",") if x.strip()]
        return out or None
    if isinstance(val, list):
        out = [str(x).strip() for x in val if str(x).strip()]
        return out or None
    return None


def _opt_bool(args: Dict[str, Any], key: str) -> Optional[bool]:
    if key not in args or args[key] is None:
        return None
    return bool(args[key])


def _browse_import_zotero(ctx: Any, args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ops.zotero_bridge import ZoteroImportOptions, import_zotero_library

    raw_db = str(args.get("zotero_db_path") or "").strip()
    if not raw_db:
        return {"ok": False, "error": "Thiếu tham số `zotero_db_path` cho action `import_zotero`."}
    att_mode: Literal["link_metadata", "copy_into_vault"] = (
        "copy_into_vault" if str(args.get("attachment_mode") or "").strip() == "copy_into_vault" else "link_metadata"
    )
    if _is_vault_jail_enforced():
        db_path = _resolve_tool_path(raw_db)
        if att_mode == "copy_into_vault":
            raise PermissionError(
                "Từ chối `attachment_mode=copy_into_vault` khi bật VaultRootJail để chặn sao chép tệp ngoài kho."
            )
    else:
        db_path = Path(raw_db)
    opts = ZoteroImportOptions(
        zotero_db_path=db_path,
        collection_filter=tuple(_str_list(args.get("collection_filter")) or ()),
        attachment_mode=att_mode,
        dry_run=bool(args.get("dry_run", True)),
        limit=max(1, min(50000, int(args.get("limit") or 5000))),
    )
    return import_zotero_library(ctx, opts)


def _tool_audit(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ops import auditor

    index = sc.load_index(required=False)
    if not index:
        return {"ok": False, "error": "Chưa có chỉ mục kho để kiểm toán. Hãy chạy `kas quet` trước."}
    branch = sc.normalize_branch(str(args.get("branch") or "").strip() or None)
    max_issues = max(1, min(100, int(args.get("max_issues") or 30)))
    issues = auditor.audit(index, branch=branch, check_structure=True)
    by_sev = Counter(i[0] for i in issues)
    by_code = Counter(i[1] for i in issues)
    rules, source = get_active_naming_rules()
    return {
        "ok": True,
        "vault": active_vault_context().name,
        "rules_preset": rules.preset,
        "rules_source": source,
        "total_findings": len(issues),
        "by_severity": dict(by_sev),
        "top_codes": [{"code": c, "count": n} for c, n in by_code.most_common(15)],
        "sample_issues": [
            {"severity": i[0], "code": i[1], "path": i[2], "name": i[3], "kind": i[5], "description": i[6], "suggestion": i[7]}
            for i in issues[:max_issues]
        ],
        "safe_next_command": "kas kiem-tra --sua-an-toan --thuc-thi" if issues else "",
    }


def _tool_preview_rename(args: Dict[str, Any]) -> Dict[str, Any]:
    raw_names = args.get("names")
    if isinstance(raw_names, str):
        names = [raw_names]
    elif isinstance(raw_names, list):
        names = [str(x) for x in raw_names if str(x).strip()]
    else:
        single = str(args.get("name") or "").strip()
        names = [single] if single else []
    is_folder = bool(args.get("is_folder", False))
    preset = str(args.get("preset") or "").strip()
    rules = NamingRuleSet.from_dict(NAMING_PRESETS[preset]["rules"]) if (preset and preset in NAMING_PRESETS) else get_active_naming_rules()[0]
    return {"preset": rules.preset, "results": [preview_naming(nm, is_folder=is_folder, rules=rules) for nm in names[:50]]}


def _tool_naming_rules_get(args: Dict[str, Any]) -> Dict[str, Any]:
    rules, source = get_active_naming_rules()
    return {
        "source": source,
        "rules": rules.to_dict(),
        "available_presets": {k: {"name": v["name"], "description": v["description"]} for k, v in NAMING_PRESETS.items()},
    }


def _tool_naming_rules_set(args: Dict[str, Any]) -> Dict[str, Any]:
    scope = "global" if str(args.get("scope") or "vault").strip().lower() == "global" else "vault"
    preset = str(args.get("preset") or "").strip()
    updates = args.get("updates")
    if preset and not updates:
        if preset not in NAMING_PRESETS:
            return {"ok": False, "error": f"Preset không hợp lệ: `{preset}`. Hợp lệ: {', '.join(NAMING_PRESETS)}"}
        rules, path = apply_naming_preset(preset, scope=scope)
        return {"ok": True, "scope": scope, "saved_path": str(path), "rules": rules.to_dict()}
    cur, _ = get_active_naming_rules()
    data = cur.to_dict()
    if preset and preset in NAMING_PRESETS:
        data.update(NAMING_PRESETS[preset]["rules"])
    if isinstance(updates, dict):
        data.update(updates)
        if "preset" not in updates and not preset:
            data["preset"] = "custom"
    new_rules = NamingRuleSet.from_dict(data)
    saved = save_naming_rules(new_rules, scope=scope)
    return {"ok": True, "scope": scope, "saved_path": str(saved), "rules": new_rules.to_dict()}


def _tool_undo_list(args: Dict[str, Any]) -> Dict[str, Any]:
    limit = max(1, min(50, int(args.get("limit") or 15)))
    with open_active_db() as db:
        batches = db.list_undo_batches(limit=limit)
    return {"count": len(batches), "batches": batches}


def _detect_v21_engines() -> Dict[str, Any]:
    from karius_academic_system.studio.core.engines import has_python_module
    from karius_academic_system.studio.vision.ocr import ocrmypdf_available

    return {
        "ocrmypdf": ocrmypdf_available(),
        "docling": has_python_module("docling"),
        "markitdown": has_python_module("markitdown"),
        "faster_whisper": has_python_module("faster_whisper"),
        "sqlite_vec": has_python_module("sqlite_vec"),
        "model2vec": has_python_module("model2vec"),
    }


def _tool_doctor_report(args: Dict[str, Any]) -> Dict[str, Any]:
    ctx = active_vault_context()
    with ctx.open_db() as db:
        st = db.stats_summary()
        rag_st = db.rag_stats()
        schema_ver = db.schema_version()
    return {
        "ok": True,
        "version": __version__,
        "vault": ctx.name,
        "db_schema_version": schema_ver,
        "stats": st,
        "rag": rag_st,
        "engines_v21": _detect_v21_engines(),
    }


def _tool_annotations_manage(args: Dict[str, Any]) -> Dict[str, Any]:
    action = str(args.get("action") or "list").strip().lower()
    key = str(args.get("doc_uid") or args.get("item_id") or "").strip()
    with open_active_db() as db:
        if action == "list":
            if not key:
                return {"ok": False, "error": "Thiếu `doc_uid` hoặc `item_id`."}
            anns = db.list_annotations(key)
            return {"ok": True, "count": len(anns), "annotations": anns}
        if action == "add":
            if not key:
                return {"ok": False, "error": "Thiếu `doc_uid` hoặc `item_id`."}
            doc = db.get_document(key)
            doc_uid = str(doc["doc_uid"]) if doc and doc.get("doc_uid") else db.ensure_doc_uid(key)
            item_id = str(doc["item_id"]) if doc and doc.get("item_id") else key
            ann = db.upsert_annotation(
                doc_uid,
                item_id=item_id,
                locator=str(args.get("locator") or ""),
                quote_text=str(args.get("quote_text") or ""),
                note_md=str(args.get("note_md") or ""),
                color=str(args.get("color") or "yellow"),
                ann_id=str(args.get("ann_id") or "") or None,
            )
            return {"ok": True, "annotation": ann}
        if action == "delete":
            aid = str(args.get("ann_id") or "").strip()
            if not aid:
                return {"ok": False, "error": "Thiếu `ann_id` cần xóa."}
            deleted = db.delete_annotation(aid)
            return {"ok": deleted, "deleted": deleted, "ann_id": aid}
    return {"ok": False, "error": f"Hành động không hợp lệ: `{action}`. Hợp lệ: list, add, delete."}


__all__ = [
    "_browse_import_zotero",
    "_detect_v21_engines",
    "_opt_bool",
    "_str_list",
    "_tool_annotations_manage",
    "_tool_audit",
    "_tool_doctor_report",
    "_tool_naming_rules_get",
    "_tool_naming_rules_set",
    "_tool_preview_rename",
    "_tool_undo_list",
]
