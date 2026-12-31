"""Miền công cụ `core_vault_rag` (18 công cụ): quản lý kho, duyệt SQLite-first, FTS5, Hybrid RAG v2 & chẩn đoán."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

from karius_academic_system import APP_NAME, __version__
from karius_academic_system import core as sc
from karius_academic_system.ai.tool_domains._shared import _ann, active_vault_context, open_active_db
from karius_academic_system.core.naming_rules import (
    NAMING_PRESETS,
    NamingRuleSet,
    apply_naming_preset,
    get_active_naming_rules,
    preview_naming,
    save_naming_rules,
)

DOMAIN_NAME = "core_vault_rag"

_FACET_KEYS = (
    "query", "ext_category", "tags", "exclude_tags", "lang",
    "has_formulas", "collection_id", "reading_status", "is_starred", "has_notes",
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


def _tool_list_vaults(args: Dict[str, Any]) -> Dict[str, Any]:
    reg = sc.get_vault_registry()
    act = sc.active_vault()
    return {
        "app": f"{APP_NAME} v{__version__}",
        "active_slug": act.slug if act else reg.active_slug,
        "registry_path": str(reg.path),
        "vaults": [v.to_dict() for v in reg.list_vaults()],
    }


def _tool_switch_vault(args: Dict[str, Any]) -> Dict[str, Any]:
    slug = str(args.get("slug") or "").strip()
    if not slug:
        return {"ok": False, "error": "Thiếu tham số `slug` của kho cần chuyển."}
    try:
        vc = sc.activate_vault(slug, persist=bool(args.get("persist", True)))
        return {"ok": True, "active_vault": vc.to_dict()}
    except KeyError as exc:
        return {"ok": False, "error": str(exc)}


def _tool_vault_stats(args: Dict[str, Any]) -> Dict[str, Any]:
    ctx = active_vault_context()
    with ctx.open_db() as db:
        st = db.stats_summary()
    return {
        "vault": ctx.config.to_dict() if ctx.config else ctx.to_dict(),
        "stats": st,
    }


def _tool_search(args: Dict[str, Any]) -> Dict[str, Any]:
    query = str(args.get("query") or "").strip()
    limit = max(1, min(100, int(args.get("limit") or 20)))
    if not query:
        return {"query": "", "count": 0, "results": []}
    scope = str(args.get("scope") or "name")
    with open_active_db() as db:
        rows = [] if scope == "content" else db.search_fts(query, limit=limit)
        if scope in {"content", "all"}:
            seen = {r["id"] for r in rows}
            rows += [r for r in db.search_content_fts(query, limit=limit) if r["id"] not in seen]
    return {"query": query, "scope": scope, "count": len(rows[:limit]), "results": rows[:limit]}


def _tool_list_folder(args: Dict[str, Any]) -> Dict[str, Any]:
    """Liệt kê trực tiếp thư mục từ SQLite `folders`/`items` (không gọi `export_index_dict()`)."""
    req_path = str(args.get("path") or "").strip().strip("/")
    limit = max(1, min(200, int(args.get("limit") or 60)))
    with open_active_db() as db:
        if not db.has_index():
            return {"ok": False, "error": "Chưa có chỉ mục kho trong SQLite. Hãy chạy `kas quet` trước."}
        with db._lock:
            root_row = db._conn.execute("SELECT path FROM folders WHERE depth = 0 LIMIT 1").fetchone()
            root_path = str(root_row["path"]) if root_row else active_vault_context().name
            target = req_path or root_path
            hit = db._conn.execute("SELECT path FROM folders WHERE path = ? LIMIT 1", (target,)).fetchone()
            if hit is None and root_path and not target.startswith(root_path + "/"):
                cand = f"{root_path}/{target}"
                hit = db._conn.execute("SELECT path FROM folders WHERE path = ? LIMIT 1", (cand,)).fetchone()
                if hit is not None:
                    target = cand
            if hit is None:
                sugg_rows = db._conn.execute(
                    "SELECT path FROM folders WHERE LOWER(path) LIKE ? ORDER BY path ASC LIMIT 20",
                    (f"%{target.lower()}%",),
                ).fetchall()
                return {
                    "ok": False,
                    "error": f"Không thấy thư mục `{target}` trong chỉ mục SQLite.",
                    "suggestions": [str(r["path"]) for r in sugg_rows],
                }
            total_cnt = int(
                db._conn.execute("SELECT COUNT(*) FROM items WHERE parent_path = ?", (target,)).fetchone()[0] or 0
            )
            rows = db._conn.execute(
                "SELECT id, name, mime_type, size, modified_time FROM items WHERE parent_path = ? "
                "ORDER BY CASE WHEN mime_type = ? THEN 0 ELSE 1 END, name_ascii ASC LIMIT ?",
                (target, sc.FOLDER_MIME, limit),
            ).fetchall()
    return {
        "ok": True,
        "path": target,
        "total_items": total_cnt,
        "shown": len(rows),
        "items": [
            {
                "name": str(r["name"]),
                "id": str(r["id"]),
                "is_folder": str(r["mime_type"]) == sc.FOLDER_MIME,
                "size": int(r["size"] or 0),
                "modifiedTime": str(r["modified_time"] or ""),
            }
            for r in rows
        ],
    }


def _browse_import_zotero(ctx: Any, args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ops.zotero_bridge import ZoteroImportOptions, import_zotero_library

    raw_db = str(args.get("zotero_db_path") or "").strip()
    if not raw_db:
        return {"ok": False, "error": "Thiếu tham số `zotero_db_path` cho action `import_zotero`."}
    att_mode: Literal["link_metadata", "copy_into_vault"] = (
        "copy_into_vault" if str(args.get("attachment_mode") or "").strip() == "copy_into_vault" else "link_metadata"
    )
    opts = ZoteroImportOptions(
        zotero_db_path=Path(raw_db),
        collection_filter=tuple(_str_list(args.get("collection_filter")) or ()),
        attachment_mode=att_mode,
        dry_run=bool(args.get("dry_run", True)),
        limit=max(1, min(50000, int(args.get("limit") or 5000))),
    )
    return import_zotero_library(ctx, opts)


def _tool_vault_browse(args: Dict[str, Any]) -> Dict[str, Any]:
    """Duyệt thư mục SQLite-first & tìm kiếm đa chiều thuần SQL (`faceted_search`)."""
    from karius_academic_system.ops import explorer, explorer_ops

    ctx = active_vault_context()
    if str(args.get("action") or "").strip().lower() == "import_zotero":
        return _browse_import_zotero(ctx, args)
    folder_path = str(args.get("folder_path") or "").strip()
    sort_by = str(args.get("sort_by") or "modified").strip()
    limit = max(1, min(500, int(args.get("limit") or 100)))
    offset = max(0, int(args.get("offset") or 0))
    has_filters = any(
        args.get(k) not in (None, "", [])
        for k in _FACET_KEYS
    )
    if not has_filters and str(args.get("mode") or "").strip().lower() != "search":
        res = explorer.browse_folder(
            folder_path,
            sort_by="name" if sort_by == "modified" else sort_by,
            order=str(args.get("sort_dir") or "asc"),
            ctx=ctx,
        )
        entries = list(res.get("entries") or [])
        sliced = entries[offset : offset + limit]
        res["entries"] = sliced
        res["limit"] = limit
        res["offset"] = offset
        res["shown"] = len(sliced)
        res["total"] = len(entries)
        return res

    folder_prefix = ""
    if folder_path:
        with ctx.open_db() as db:
            root_row = db._conn.execute("SELECT path FROM folders WHERE depth = 0 LIMIT 1").fetchone()
            db_root = str(root_row["path"]) if root_row else ctx.name
        clean_fp = folder_path.strip("/")
        folder_prefix = clean_fp if (not db_root or clean_fp == db_root or clean_fp.startswith(db_root + "/")) else f"{db_root}/{clean_fp}"

    return explorer_ops.faceted_search(
        query=str(args.get("query") or ""),
        folder_prefix=folder_prefix,
        ext_category=str(args.get("ext_category") or ""),
        tags=_str_list(args.get("tags")),
        exclude_tags=_str_list(args.get("exclude_tags")),
        lang=str(args.get("lang") or ""),
        has_formulas=_opt_bool(args, "has_formulas"),
        collection_id=str(args.get("collection_id") or ""),
        reading_status=str(args.get("reading_status") or ""),
        is_starred=_opt_bool(args, "is_starred"),
        has_notes=_opt_bool(args, "has_notes"),
        sort_by=sort_by,
        sort_dir=str(args.get("sort_dir") or "desc"),
        limit=limit,
        offset=offset,
        ctx=ctx,
    )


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


def _tool_hybrid_search(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ai.rag import hybrid_search

    query = str(args.get("query") or "").strip()
    limit = max(1, min(50, int(args.get("limit") or 10)))
    branch = str(args.get("branch") or "").strip() or None
    item_ids = _str_list(args.get("item_ids"))
    rrf_k = max(1, int(args.get("rrf_k") or 60))
    return hybrid_search(
        query,
        limit=limit,
        branch=branch,
        item_ids=item_ids,
        rrf_k=rrf_k,
        tags=_str_list(args.get("tags")),
        exclude_tags=_str_list(args.get("exclude_tags")),
        lang=str(args.get("lang") or "").strip() or None,
        source_kinds=_str_list(args.get("source_kinds")),
        collection_id=str(args.get("collection_id") or "").strip() or None,
        rerank=bool(args.get("rerank", True)),
    )


def _tool_related_documents(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ai.rag import find_related_documents

    key = str(args.get("doc_uid") or args.get("item_id") or "").strip()
    limit = max(1, min(20, int(args.get("limit") or 6)))
    return find_related_documents(key, limit=limit)


def _tool_read_document_chunks(args: Dict[str, Any]) -> Dict[str, Any]:
    key = str(args.get("doc_uid") or args.get("item_id") or "").strip()
    limit = max(1, min(200, int(args.get("limit") or 40)))
    if not key:
        return {"ok": False, "error": "Thiếu `doc_uid` hoặc `item_id`."}
    with open_active_db() as db:
        doc = db.get_document(key)
        chunks = db.get_doc_chunks(key, limit=limit)
    if not doc and not chunks:
        return {"ok": False, "error": f"Không tìm thấy tài liệu hoặc nội dung cho `{key}`."}
    return {"ok": True, "document": doc, "chunk_count": len(chunks), "chunks": chunks}


def _tool_rag_index_embeddings(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ai.rag import index_embeddings

    provider = str(args.get("provider") or "local_tfidf").strip()
    model = str(args.get("model") or "").strip()
    force = bool(args.get("force", False))
    branch = str(args.get("branch") or "").strip() or None
    return index_embeddings(provider=provider, model=model, force=force, branch=branch)


def _tool_cross_vault_search(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.core.context import cross_vault_search

    query = str(args.get("query") or "").strip()
    scope = str(args.get("scope") or "all").strip()
    limit = max(1, min(100, int(args.get("limit") or 30)))
    if not query:
        return {"ok": True, "query": "", "count": 0, "results": []}
    return cross_vault_search(query, scope=scope, limit=limit)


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


TOOLS: List[Dict[str, Any]] = [
    {
        "name": "kas_list_vaults",
        "description": "Liệt kê toàn bộ các kho dữ liệu (Local Folder và Google Drive) đã kết nối với Karius Academic System (KAS) cùng kho đang kích hoạt.",
        "annotations": _ann("Liệt kê kho dữ liệu KAS", read_only=True),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "handler": _tool_list_vaults,
    },
    {
        "name": "kas_switch_vault",
        "description": "Chuyển đổi kho dữ liệu đang hoạt động trong KAS sang mã kho `slug` được chỉ định.",
        "annotations": _ann("Chuyển kho dữ liệu đang hoạt động", read_only=False, destructive=False, idempotent=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "slug": {"type": "string", "description": "Mã slug của kho (lấy từ kas_list_vaults)"},
                "persist": {"type": "boolean", "description": "Lưu làm kho mặc định trong vaults.toml", "default": True},
            },
            "required": ["slug"],
        },
        "handler": _tool_switch_vault,
    },
    {
        "name": "kas_vault_stats",
        "description": "Lấy thống kê tổng quan kho đang hoạt động (tổng thư mục, tổng tệp, dung lượng, phân bố loại định dạng, thời điểm quét gần nhất).",
        "annotations": _ann("Thống kê tổng quan kho", read_only=True),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "handler": _tool_vault_stats,
    },
    {
        "name": "kas_search",
        "description": "Tìm kiếm toàn văn siêu tốc (SQLite FTS5) trong kho hiện tại: theo tên tệp/thư mục/đường dẫn (scope=name), theo nội dung tài liệu (scope=content) hoặc cả hai (scope=all).",
        "annotations": _ann("Tìm kiếm FTS5 theo tên và nội dung", read_only=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Từ khóa cần tìm kiếm (hỗ trợ 16 hệ chữ & tiếng Việt có/không dấu)"},
                "limit": {"type": "integer", "description": "Số kết quả tối đa (1..100)", "default": 20},
                "scope": {"type": "string", "enum": ["name", "content", "all"], "default": "name"},
            },
            "required": ["query"],
        },
        "handler": _tool_search,
    },
    {
        "name": "kas_list_folder",
        "description": "Liệt kê trực tiếp tệp và thư mục con từ chỉ mục SQLite của kho đang hoạt động.",
        "annotations": _ann("Liệt kê mục trong thư mục (SQLite)", read_only=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Đường dẫn thư mục (bỏ trống để xem thư mục gốc của kho)"},
                "limit": {"type": "integer", "description": "Số mục tối đa trả về (1..200)", "default": 60},
            },
        },
        "handler": _tool_list_folder,
    },
    {
        "name": "kas_vault_browse",
        "description": "Duyệt thư mục SQLite-first giàu siêu dữ liệu và lọc đa chiều thuần SQL (zero 1,000-row cap) theo thư mục, loại tệp, thẻ, ngôn ngữ, công thức, bộ sưu tập & trạng thái đọc.",
        "annotations": _ann("Duyệt kho & tìm kiếm đa chiều thuần SQL", read_only=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "folder_path": {"type": "string", "default": "", "description": "Đường dẫn thư mục tương đối hoặc tiền tố thư mục"},
                "query": {"type": "string", "default": "", "description": "Từ khóa tìm kiếm tên/nội dung/công thức"},
                "ext_category": {"type": "string", "default": "", "description": "Nhóm định dạng (document, pdf, code, image, audio, video, data...)"},
                "tags": {"type": "array", "items": {"type": "string"}, "description": "Lọc tài liệu chứa các thẻ này"},
                "exclude_tags": {"type": "array", "items": {"type": "string"}, "description": "Loại trừ tài liệu chứa các thẻ này"},
                "lang": {"type": "string", "default": "", "description": "Mã ngôn ngữ ISO (vd: vi, en, ja, fr)"},
                "has_formulas": {"type": "boolean", "description": "Lọc tài liệu có chứa công thức toán/lý/hóa"},
                "collection_id": {"type": "string", "default": "", "description": "Lọc theo mã bộ sưu tập ảo"},
                "reading_status": {"type": "string", "default": "", "description": "unread | reading | done | reference"},
                "is_starred": {"type": "boolean", "description": "Chỉ lấy tài liệu đánh dấu sao"},
                "has_notes": {"type": "boolean", "description": "Chỉ lấy tài liệu có ghi chú/highlight"},
                "sort_by": {"type": "string", "default": "modified", "description": "modified | name | size | year | reading_progress | formula_count"},
                "sort_dir": {"type": "string", "enum": ["asc", "desc"], "default": "desc"},
                "limit": {"type": "integer", "default": 100},
                "offset": {"type": "integer", "default": 0},
                "action": {"type": "string", "enum": ["browse", "import_zotero"], "default": "browse", "description": "Chế độ: duyệt/lọc kho (`browse`) hoặc cầu nối Zotero 7 (`import_zotero`)"},
                "zotero_db_path": {"type": "string", "default": "", "description": "Đường dẫn tệp `zotero.sqlite` khi `action=import_zotero`"},
                "collection_filter": {"type": "array", "items": {"type": "string"}, "description": "Lọc tên bộ sưu tập Zotero"},
                "attachment_mode": {"type": "string", "enum": ["link_metadata", "copy_into_vault"], "default": "link_metadata", "description": "Chế độ tệp đính kèm Zotero"},
                "dry_run": {"type": "boolean", "default": True, "description": "Chạy thử chỉ-đọc mặc định (`true`) khi nhập Zotero"},
            },
        },
        "handler": _tool_vault_browse,
    },
    {
        "name": "kas_audit",
        "description": "Chạy kiểm toán quy ước đặt tên (chỉ đọc, an toàn tuyệt đối) theo bộ quy tắc tùy chỉnh của kho hiện tại.",
        "annotations": _ann("Kiểm toán quy tắc đặt tên", read_only=True),
        "inputSchema": {"type": "object", "properties": {"branch": {"type": "string"}, "max_issues": {"type": "integer", "default": 30}}},
        "handler": _tool_audit,
    },
    {
        "name": "kas_preview_rename",
        "description": "Kiểm tra & xem trước tên sau khi chuẩn hóa theo quy tắc đặt tên đang bật hoặc theo một preset cụ thể (chỉ đọc).",
        "annotations": _ann("Xem trước chuẩn hóa tên", read_only=True),
        "inputSchema": {"type": "object", "properties": {"names": {"type": "array", "items": {"type": "string"}}, "is_folder": {"type": "boolean", "default": False}, "preset": {"type": "string", "default": ""}}, "required": ["names"]},
        "handler": _tool_preview_rename,
    },
    {
        "name": "kas_naming_rules_get",
        "description": "Đọc bộ quy tắc đặt tên đang áp dụng cho kho hiện tại cùng danh sách các preset có sẵn.",
        "annotations": _ann("Đọc quy tắc đặt tên", read_only=True),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "handler": _tool_naming_rules_get,
    },
    {
        "name": "kas_naming_rules_set",
        "description": "Áp dụng preset hoặc tùy chỉnh chi tiết quy tắc đặt tên cho kho hiện hành (`vault`) hoặc toàn cục (`global`).",
        "annotations": _ann("Cập nhật quy tắc đặt tên", read_only=False, destructive=False, idempotent=True),
        "inputSchema": {"type": "object", "properties": {"scope": {"type": "string", "enum": ["vault", "global"], "default": "vault"}, "preset": {"type": "string"}, "updates": {"type": "object"}}},
        "handler": _tool_naming_rules_set,
    },
    {
        "name": "kas_undo_list",
        "description": "Xem danh sách các lô thao tác gần đây trong Sổ cái Hoàn tác Hợp nhất của kho hiện tại.",
        "annotations": _ann("Liệt kê sổ cái hoàn tác", read_only=True),
        "inputSchema": {"type": "object", "properties": {"limit": {"type": "integer", "default": 15}}},
        "handler": _tool_undo_list,
    },
    {
        "name": "kas_hybrid_search",
        "description": "Tìm kiếm lai Hybrid RAG v2 (FTS5 BM25 16 hệ chữ + công thức + Multi-Space Vector KNN + PPR RRF + Reranker) hỗ trợ đầy đủ bộ lọc thẻ, ngôn ngữ, nguồn & bộ sưu tập.",
        "annotations": _ann("Tìm kiếm lai Hybrid RAG v2 (BM25 + Vector RRF + Rerank)", read_only=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Câu hỏi hoặc cụm khái niệm cần tìm ngữ nghĩa & từ khóa"},
                "limit": {"type": "integer", "default": 10},
                "branch": {"type": "string", "description": "Tùy chọn giới hạn trong một nhánh thư mục"},
                "item_ids": {"type": "array", "items": {"type": "string"}},
                "tags": {"type": "array", "items": {"type": "string"}, "description": "Lọc tài liệu chứa các thẻ này"},
                "exclude_tags": {"type": "array", "items": {"type": "string"}, "description": "Loại trừ tài liệu chứa các thẻ này"},
                "lang": {"type": "string", "description": "Lọc theo mã ngôn ngữ ISO (vd: vi, en, ja)"},
                "source_kinds": {"type": "array", "items": {"type": "string"}, "description": "Lọc loại nguồn (document, transcript, media_segment...)"},
                "collection_id": {"type": "string", "description": "Lọc trong một bộ sưu tập ảo"},
                "rerank": {"type": "boolean", "default": True, "description": "Bật bộ xếp hạng lại Stage 2 Reranker"},
                "rrf_k": {"type": "integer", "default": 60},
            },
            "required": ["query"],
        },
        "handler": _tool_hybrid_search,
    },
    {
        "name": "kas_related_documents",
        "description": "Tìm 'Tài liệu liên quan' (See Also) tương đồng ngữ nghĩa với một tài liệu theo `doc_uid` hoặc `item_id`.",
        "annotations": _ann("Tìm tài liệu liên quan (See Also)", read_only=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "doc_uid": {"type": "string"},
                "item_id": {"type": "string"},
                "limit": {"type": "integer", "default": 6},
            },
        },
        "handler": _tool_related_documents,
    },
    {
        "name": "kas_read_document_chunks",
        "description": "Đọc các phân đoạn văn bản đã trích xuất (kèm số trang, tiêu đề, locator) của một tài liệu theo `doc_uid` hoặc `item_id`.",
        "annotations": _ann("Đọc nội dung phân đoạn tài liệu", read_only=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "doc_uid": {"type": "string"},
                "item_id": {"type": "string"},
                "limit": {"type": "integer", "default": 40},
            },
        },
        "handler": _tool_read_document_chunks,
    },
    {
        "name": "kas_rag_index_embeddings",
        "description": "Tạo hoặc cập nhật vector embeddings trong SQLite `doc_chunks` / `chunk_vectors_v2` phục vụ Hybrid RAG v2 & See Also.",
        "annotations": _ann("Tạo chỉ mục vector Hybrid RAG", read_only=False, destructive=False, idempotent=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "provider": {"type": "string", "enum": ["local_tfidf", "ollama", "openai_compat", "gemini", "model2vec"], "default": "local_tfidf"},
                "model": {"type": "string"},
                "branch": {"type": "string"},
                "force": {"type": "boolean", "default": False},
            },
        },
        "handler": _tool_rag_index_embeddings,
    },
    {
        "name": "kas_cross_vault_search",
        "description": "Tìm kiếm hợp nhất xuyên toàn bộ các kho Local và Google Drive đã kết nối trong KAS.",
        "annotations": _ann("Tìm kiếm xuyên nhiều kho dữ liệu", read_only=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "scope": {"type": "string", "enum": ["name", "content", "all"], "default": "all"},
                "limit": {"type": "integer", "default": 30},
            },
            "required": ["query"],
        },
        "handler": _tool_cross_vault_search,
    },
    {
        "name": "kas_doctor_report",
        "description": "Chẩn đoán nhanh hệ thống KAS: thống kê kho, trạng thái chỉ mục RAG/FTS5/`sqlite-vec` và các động cơ tùy chọn.",
        "annotations": _ann("Báo cáo chẩn đoán hệ thống & động cơ", read_only=True),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "handler": _tool_doctor_report,
    },
    {
        "name": "kas_annotations_manage",
        "description": "Quản lý ghi chú & highlight (`list` / `add` / `delete`) gắn với tài liệu theo `doc_uid` hoặc `item_id`.",
        "annotations": _ann("Quản lý highlight & ghi chú tài liệu", read_only=False, destructive=True, idempotent=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["list", "add", "delete"], "default": "list"},
                "doc_uid": {"type": "string"},
                "item_id": {"type": "string"},
                "ann_id": {"type": "string"},
                "locator": {"type": "string"},
                "quote_text": {"type": "string"},
                "note_md": {"type": "string"},
                "color": {"type": "string", "default": "yellow"},
            },
            "required": ["action"],
        },
        "handler": _tool_annotations_manage,
    },
]

__all__ = ["DOMAIN_NAME", "TOOLS", "_detect_v21_engines"]
