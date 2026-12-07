"""Danh mục công cụ Agent chuẩn hóa JSON Schema cho Karius Academic System (KAS) — dùng chung bởi MCP Server, Chatbot AI & HTTP API."""

from __future__ import annotations

import threading
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Dict, List

from karius_academic_system import APP_NAME, __version__
from karius_academic_system import core as sc
from karius_academic_system.core.naming_rules import (
    NAMING_PRESETS,
    NamingRuleSet,
    apply_naming_preset,
    get_active_naming_rules,
    preview_naming,
    save_naming_rules,
)

_TOOL_EXEC_CTX = threading.local()


def _is_vault_jail_enforced() -> bool:
    return bool(getattr(_TOOL_EXEC_CTX, "enforce_vault_jail", False))


def _resolve_tool_path(raw: str, *, allow_data_dir: bool = True) -> Path:
    """Chuẩn hóa đường dẫn đầu vào công cụ Agent/MCP; giam chặt trong thư mục kho hoặc thư mục dữ liệu khi bật vault jail."""
    cleaned = str(raw or "").strip()
    if not cleaned:
        raise ValueError("Đường dẫn tệp/thư mục không được để trống.")
    target = Path(cleaned).expanduser().resolve()
    if not _is_vault_jail_enforced():
        return target

    allowed_roots: List[Path] = []
    vc = sc.active_vault()
    if vc and vc.source_kind == "local" and vc.root:
        allowed_roots.append(Path(vc.root).expanduser().resolve())
    elif sc.VAULT_SOURCE_KIND == "local" and sc.VAULT_ROOT:
        allowed_roots.append(Path(sc.VAULT_ROOT).expanduser().resolve())
    if allow_data_dir:
        try:
            slug = vc.slug if vc else sc.VAULT_SLUG
            allowed_roots.append(sc.data_dir_for(slug, create=False).expanduser().resolve())
        except Exception:
            pass
    if not allowed_roots:
        raise PermissionError("Chưa cấu hình kho cục bộ hợp lệ để kiểm soát phạm vi đường dẫn MCP.")
    for root in allowed_roots:
        try:
            target.relative_to(root)
            return target
        except ValueError:
            continue
    raise PermissionError(f"Từ chối đường dẫn nằm ngoài phạm vi kho/dữ liệu KAS được phép: `{cleaned}`")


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
    vc = sc.active_vault()
    with sc.StorageDB() as db:
        st = db.stats_summary()
    return {
        "vault": vc.to_dict() if vc else {"name": sc.ROOT_NAME, "root": sc.ROOT_ID, "mode": sc.effective_vault_mode()},
        "stats": st,
    }


def _tool_search(args: Dict[str, Any]) -> Dict[str, Any]:
    query = str(args.get("query") or "").strip()
    limit = max(1, min(100, int(args.get("limit") or 20)))
    if not query:
        return {"query": "", "count": 0, "results": []}
    scope = str(args.get("scope") or "name")
    with sc.StorageDB() as db:
        rows = [] if scope == "content" else db.search_fts(query, limit=limit)
        if scope in {"content", "all"}:
            seen = {r["id"] for r in rows}
            rows += [r for r in db.search_content_fts(query, limit=limit) if r["id"] not in seen]
    return {"query": query, "scope": scope, "count": len(rows[:limit]), "results": rows[:limit]}


def _tool_list_folder(args: Dict[str, Any]) -> Dict[str, Any]:
    req_path = str(args.get("path") or "").strip()
    limit = max(1, min(200, int(args.get("limit") or 60)))
    index = sc.load_index(required=False)
    if not index:
        return {"ok": False, "error": "Chưa có chỉ mục kho. Hãy chạy `kas quet` trước."}
    target = req_path or sc.ROOT_NAME
    if target not in index and sc.ROOT_NAME and f"{sc.ROOT_NAME}/{target.lstrip('/')}" in index:
        target = f"{sc.ROOT_NAME}/{target.lstrip('/')}"
    if target not in index:
        # Tìm gần đúng theo tiền tố/tên
        low = target.lower()
        matches = [p for p in sorted(index) if low in p.lower()][:20]
        return {"ok": False, "error": f"Không thấy thư mục `{target}` trong chỉ mục.", "suggestions": matches}
    data = index[target]
    items = data.get("items", [])[:limit]
    return {
        "ok": True,
        "path": target,
        "total_items": len(data.get("items", [])),
        "shown": len(items),
        "items": [
            {
                "name": it.get("name"),
                "id": it.get("id"),
                "is_folder": it.get("mimeType") == sc.FOLDER_MIME,
                "size": int(it.get("size") or 0),
                "modifiedTime": it.get("modifiedTime", ""),
            }
            for it in items
        ],
    }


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
        "vault": sc.ROOT_NAME,
        "rules_preset": rules.preset,
        "rules_source": source,
        "total_findings": len(issues),
        "by_severity": dict(by_sev),
        "top_codes": [{"code": c, "count": n} for c, n in by_code.most_common(15)],
        "sample_issues": [
            {
                "severity": i[0],
                "code": i[1],
                "path": i[2],
                "name": i[3],
                "kind": i[5],
                "description": i[6],
                "suggestion": i[7],
            }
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
    if preset and preset in NAMING_PRESETS:
        rules = NamingRuleSet.from_dict(NAMING_PRESETS[preset]["rules"])
    else:
        rules, _ = get_active_naming_rules()
    return {
        "preset": rules.preset,
        "results": [preview_naming(nm, is_folder=is_folder, rules=rules) for nm in names[:50]],
    }


def _tool_naming_rules_get(args: Dict[str, Any]) -> Dict[str, Any]:
    rules, source = get_active_naming_rules()
    return {
        "source": source,
        "rules": rules.to_dict(),
        "available_presets": {
            k: {"name": v["name"], "description": v["description"]} for k, v in NAMING_PRESETS.items()
        },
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
    with sc.StorageDB() as db:
        batches = db.list_undo_batches(limit=limit)
    return {"count": len(batches), "batches": batches}


def _tool_hybrid_search(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ai.rag import hybrid_search

    query = str(args.get("query") or "").strip()
    limit = max(1, min(50, int(args.get("limit") or 10)))
    branch = str(args.get("branch") or "").strip() or None
    raw_ids = args.get("item_ids")
    item_ids = [str(x) for x in raw_ids] if isinstance(raw_ids, list) else None
    rrf_k = max(1, int(args.get("rrf_k") or 60))
    return hybrid_search(query, limit=limit, branch=branch, item_ids=item_ids, rrf_k=rrf_k)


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
    with sc.StorageDB() as db:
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


def _tool_study_studio(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ai.study_studio import run_study_studio

    kind = str(args.get("kind") or "summary").strip()
    topic = str(args.get("topic") or "").strip()
    branch = str(args.get("branch") or "").strip() or None
    raw_ids = args.get("item_ids")
    item_ids = [str(x) for x in raw_ids] if isinstance(raw_ids, list) else None
    count = max(1, min(40, int(args.get("count") or 10)))
    return run_study_studio(kind, item_ids=item_ids, branch=branch, topic=topic, count=count)


def _tool_cross_vault_search(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.core.context import cross_vault_search

    query = str(args.get("query") or "").strip()
    scope = str(args.get("scope") or "all").strip()
    limit = max(1, min(100, int(args.get("limit") or 30)))
    if not query:
        return {"ok": True, "query": "", "count": 0, "results": []}
    return cross_vault_search(query, scope=scope, limit=limit)


def _tool_jobs_status(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.core.job_queue import get_job_queue

    q = get_job_queue()
    jid = str(args.get("job_id") or "").strip()
    if jid:
        job = q.get(jid)
        return {"ok": bool(job), "job": job} if job else {"ok": False, "error": f"Không thấy tác vụ `{jid}`."}
    limit = max(1, min(100, int(args.get("limit") or 20)))
    status = str(args.get("status") or "").strip()
    jobs = q.list(limit=limit, status=status)
    return {"ok": True, "count": len(jobs), "jobs": jobs}


def _tool_doctor_report(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.media.transcriber import detect_v21_engines

    with sc.StorageDB() as db:
        st = db.stats_summary()
        rag_st = db.rag_stats()
        schema_ver = db.schema_version()
    return {
        "ok": True,
        "version": __version__,
        "vault": sc.ROOT_NAME,
        "db_schema_version": schema_ver,
        "stats": st,
        "rag": rag_st,
        "engines_v21": detect_v21_engines(),
    }


def _tool_annotations_manage(args: Dict[str, Any]) -> Dict[str, Any]:
    action = str(args.get("action") or "list").strip().lower()
    key = str(args.get("doc_uid") or args.get("item_id") or "").strip()
    with sc.StorageDB() as db:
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


def _ann(
    title: str,
    *,
    read_only: bool = True,
    destructive: bool = False,
    idempotent: bool = True,
    open_world: bool = False,
) -> Dict[str, Any]:
    return {
        "title": title,
        "readOnlyHint": read_only,
        "destructiveHint": destructive,
        "idempotentHint": idempotent,
        "openWorldHint": open_world,
    }


_TOOLS: List[Dict[str, Any]] = [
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
        "description": "Tìm kiếm toàn văn siêu tốc (SQLite FTS5) trong kho hiện tại: theo tên tệp/thư mục/đường dẫn (scope=name), theo NỘI DUNG tài liệu đã trích xuất (scope=content) hoặc cả hai (scope=all).",
        "annotations": _ann("Tìm kiếm FTS5 theo tên và nội dung", read_only=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Từ khóa cần tìm kiếm (hỗ trợ tiếng Việt có hoặc không dấu)"},
                "limit": {"type": "integer", "description": "Số kết quả tối đa (1..100)", "default": 20},
                "scope": {"type": "string", "enum": ["name", "content", "all"], "description": "Phạm vi tìm kiếm", "default": "name"},
            },
            "required": ["query"],
        },
        "handler": _tool_search,
    },
    {
        "name": "kas_list_folder",
        "description": "Liệt kê các tệp và thư mục con bên trong một đường dẫn cụ thể của kho đang hoạt động.",
        "annotations": _ann("Liệt kê mục trong thư mục", read_only=True),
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
        "name": "kas_audit",
        "description": "Chạy kiểm toán quy ước đặt tên (chỉ đọc, an toàn tuyệt đối) theo bộ quy tắc tùy chỉnh của kho hiện tại và trả về thống kê cùng ví dụ vi phạm.",
        "annotations": _ann("Kiểm toán quy tắc đặt tên", read_only=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "branch": {"type": "string", "description": "Tùy chọn: chỉ kiểm toán một nhánh thư mục con"},
                "max_issues": {"type": "integer", "description": "Số ví dụ vi phạm tối đa trả về (1..100)", "default": 30},
            },
        },
        "handler": _tool_audit,
    },
    {
        "name": "kas_preview_rename",
        "description": "Kiểm tra & xem trước tên sau khi chuẩn hóa theo quy tắc đặt tên đang bật hoặc theo một preset cụ thể (chỉ đọc, không sửa tệp thật).",
        "annotations": _ann("Xem trước chuẩn hóa tên", read_only=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "names": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Danh sách tên tệp hoặc thư mục cần kiểm thử",
                },
                "is_folder": {"type": "boolean", "description": "True nếu là tên thư mục, False nếu là tên tệp", "default": False},
                "preset": {"type": "string", "description": "Tùy chọn preset thử nghiệm: academic_v6, general_clean, snake_case_dev, kebab_web"},
            },
            "required": ["names"],
        },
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
        "description": "Áp dụng preset hoặc tùy chỉnh chi tiết quy tắc đặt tên cho kho hiện hành (`vault`) hoặc mặc định toàn cục (`global`).",
        "annotations": _ann("Cập nhật quy tắc đặt tên", read_only=False, destructive=False, idempotent=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "scope": {"type": "string", "enum": ["vault", "global"], "default": "vault"},
                "preset": {"type": "string", "description": "Tên preset: academic_v6, general_clean, snake_case_dev, kebab_web"},
                "updates": {"type": "object", "description": "Các trường quy tắc muốn ghi đè (vd: folder_case, file_case, lowercase_extension, max_name_length...)"},
            },
        },
        "handler": _tool_naming_rules_set,
    },
    {
        "name": "kas_undo_list",
        "description": "Xem danh sách các lô thao tác gần đây trong Sổ cái Hoàn tác Hợp nhất của kho hiện tại.",
        "annotations": _ann("Liệt kê sổ cái hoàn tác", read_only=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "description": "Số lô gần nhất (1..50)", "default": 15},
            },
        },
        "handler": _tool_undo_list,
    },
    {
        "name": "kas_hybrid_search",
        "description": "Tìm kiếm lai Hybrid RAG (FTS5 BM25 + Vector KNN hợp nhất bằng Reciprocal Rank Fusion k=60) trả về phân đoạn kèm số trang, locator và trích dẫn nguồn.",
        "annotations": _ann("Tìm kiếm lai Hybrid RAG (BM25 + Vector RRF)", read_only=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Câu hỏi hoặc cụm khái niệm cần tìm ngữ nghĩa & từ khóa"},
                "limit": {"type": "integer", "description": "Số đoạn kết quả tối đa (1..50)", "default": 10},
                "branch": {"type": "string", "description": "Tùy chọn giới hạn trong một nhánh thư mục"},
                "item_ids": {"type": "array", "items": {"type": "string"}, "description": "Tùy chọn giới hạn trong danh sách item_id/doc_uid"},
                "rrf_k": {"type": "integer", "description": "Hằng số k của Reciprocal Rank Fusion", "default": 60},
            },
            "required": ["query"],
        },
        "handler": _tool_hybrid_search,
    },
    {
        "name": "kas_related_documents",
        "description": "Tìm 'Tài liệu liên quan' (See Also kiểu DEVONthink) tương đồng ngữ nghĩa với một tài liệu theo `doc_uid` hoặc `item_id`.",
        "annotations": _ann("Tìm tài liệu liên quan (See Also)", read_only=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "doc_uid": {"type": "string", "description": "Định danh bền vững doc_uid của tài liệu"},
                "item_id": {"type": "string", "description": "Hoặc item_id của tài liệu"},
                "limit": {"type": "integer", "description": "Số tài liệu liên quan tối đa (1..20)", "default": 6},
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
                "doc_uid": {"type": "string", "description": "Định danh bền vững doc_uid"},
                "item_id": {"type": "string", "description": "Hoặc item_id của tài liệu"},
                "limit": {"type": "integer", "description": "Số phân đoạn tối đa (1..200)", "default": 40},
            },
        },
        "handler": _tool_read_document_chunks,
    },
    {
        "name": "kas_rag_index_embeddings",
        "description": "Tạo hoặc cập nhật vector embeddings trong SQLite `doc_chunks` phục vụ Hybrid RAG & See Also (hỗ trợ local_tfidf ngoại tuyến, ollama, openai_compat, gemini).",
        "annotations": _ann("Tạo chỉ mục vector Hybrid RAG", read_only=False, destructive=False, idempotent=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "provider": {"type": "string", "enum": ["local_tfidf", "ollama", "openai_compat", "gemini", "model2vec"], "default": "local_tfidf"},
                "model": {"type": "string", "description": "Tên mô hình embedding (tùy chọn)"},
                "branch": {"type": "string", "description": "Chỉ lập chỉ mục trong nhánh thư mục này"},
                "force": {"type": "boolean", "description": "Tính lại cả những đoạn đã có vector", "default": False},
            },
        },
        "handler": _tool_rag_index_embeddings,
    },
    {
        "name": "kas_study_studio",
        "description": "Study Studio học thuật 1 chạm: tạo Tóm tắt có trích dẫn (`summary`), Ma trận so sánh + CSV (`matrix`), Mind Map Mermaid (`mindmap`), hoặc Flashcards/Quiz + Anki TSV (`flashcards`).",
        "annotations": _ann("Study Studio tổng hợp học thuật", read_only=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["summary", "matrix", "mindmap", "flashcards"], "default": "summary"},
                "topic": {"type": "string", "description": "Chủ đề trọng tâm (tùy chọn)"},
                "branch": {"type": "string", "description": "Giới hạn trong một nhánh thư mục"},
                "item_ids": {"type": "array", "items": {"type": "string"}, "description": "Danh sách tệp chọn để tổng hợp"},
                "count": {"type": "integer", "description": "Số thẻ Flashcards cần sinh (1..40)", "default": 10},
            },
            "required": ["kind"],
        },
        "handler": _tool_study_studio,
    },
    {
        "name": "kas_cross_vault_search",
        "description": "Tìm kiếm hợp nhất xuyên toàn bộ các kho Local và Google Drive đã kết nối trong KAS (theo tên, nội dung hoặc cả hai).",
        "annotations": _ann("Tìm kiếm xuyên nhiều kho dữ liệu", read_only=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Từ khóa cần tìm trên mọi kho"},
                "scope": {"type": "string", "enum": ["name", "content", "all"], "default": "all"},
                "limit": {"type": "integer", "description": "Số kết quả tối đa (1..100)", "default": 30},
            },
            "required": ["query"],
        },
        "handler": _tool_cross_vault_search,
    },
    {
        "name": "kas_jobs_status",
        "description": "Xem danh sách hoặc kiểm tra trạng thái, tiến độ của các tác vụ nền trong hàng đợi `JobQueue`.",
        "annotations": _ann("Trạng thái hàng đợi tác vụ nền", read_only=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "job_id": {"type": "string", "description": "Mã tác vụ cụ thể (bỏ trống để liệt kê gần nhất)"},
                "status": {"type": "string", "description": "Lọc theo trạng thái (queued, running, done, failed, cancelled)"},
                "limit": {"type": "integer", "default": 20},
            },
        },
        "handler": _tool_jobs_status,
    },
    {
        "name": "kas_doctor_report",
        "description": "Chẩn đoán nhanh hệ thống KAS: thống kê kho, trạng thái chỉ mục RAG/FTS5/`sqlite-vec` và động cơ tùy chọn (`ocrmypdf`, `docling`, `markitdown`, `faster_whisper`).",
        "annotations": _ann("Báo cáo chẩn đoán hệ thống & động cơ v2.1", read_only=True),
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
                "doc_uid": {"type": "string", "description": "Định danh doc_uid"},
                "item_id": {"type": "string", "description": "Hoặc item_id"},
                "ann_id": {"type": "string", "description": "Mã ghi chú (khi cập nhật hoặc xóa)"},
                "locator": {"type": "string", "description": "Vị trí trích dẫn (vd: page:3 hoặc epubcfi(...))"},
                "quote_text": {"type": "string", "description": "Đoạn văn bản được highlight"},
                "note_md": {"type": "string", "description": "Nội dung ghi chú Markdown"},
                "color": {"type": "string", "default": "yellow"},
            },
            "required": ["action"],
        },
        "handler": _tool_annotations_manage,
    },
    {
        "name": "kas_studio_engines",
        "description": "Kiểm tra các động cơ OCR, HTR chữ viết tay, gỡ băng ghi âm (ASR), phân tích ảnh/video & xuất bản PDF/DOCX/PPTX của KAS Digitizer Studio.",
        "annotations": _ann("Kiểm tra động cơ Digitizer Studio", read_only=True, destructive=False, idempotent=True),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "handler": lambda args: _tool_studio_engines(args),
    },
    {
        "name": "kas_studio_ocr",
        "description": "Số hóa OCR đa động cơ (bố cục 2 cột, tiền xử lý, chuẩn hóa tiếng Việt) cho ảnh, thư mục ảnh hoặc PDF.",
        "annotations": _ann("Số hóa OCR đa động cơ", read_only=True, destructive=False, idempotent=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "source_path": {"type": "string", "description": "Đường dẫn ảnh, thư mục ảnh hoặc tệp PDF"},
                "engine": {"type": "string", "default": "auto"},
                "lang": {"type": "string", "default": "auto"},
            },
            "required": ["source_path"],
        },
        "handler": lambda args: _tool_studio_ocr(args),
    },
    {
        "name": "kas_studio_htr",
        "description": "Nhận dạng chữ viết tay (HTR) kèm tẩy dòng kẻ vở, tách dòng và lập hàng đợi rà soát các từ mờ.",
        "annotations": _ann("Nhận dạng chữ viết tay HTR", read_only=True, destructive=False, idempotent=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "source_path": {"type": "string", "description": "Đường dẫn ảnh hoặc thư mục trang viết tay"},
                "engine": {"type": "string", "default": "auto"},
            },
            "required": ["source_path"],
        },
        "handler": lambda args: _tool_studio_htr(args),
    },
    {
        "name": "kas_studio_transcribe",
        "description": "Gỡ băng ghi âm/video hoặc chuẩn hóa phụ đề SRT/VTT kèm phân tách diễn giả và chia chương mục.",
        "annotations": _ann("Gỡ băng ghi âm & phân tách người nói", read_only=True, destructive=False, idempotent=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "source_path": {"type": "string", "description": "Đường dẫn tệp âm thanh, video hoặc .srt/.vtt"},
                "engine": {"type": "string", "default": "auto"},
                "language": {"type": "string", "default": "vi"},
                "diarize": {"type": "boolean", "default": True},
            },
            "required": ["source_path"],
        },
        "handler": lambda args: _tool_studio_transcribe(args),
    },
    {
        "name": "kas_studio_analyze_media",
        "description": "Phân tích chuyên sâu ảnh (EXIF, độ nét, dHash/pHash, xác suất viết tay) hoặc video (slide chuyển cảnh thích ứng).",
        "annotations": _ann("Phân tích ảnh & video nâng cao", read_only=True, destructive=False, idempotent=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "source_path": {"type": "string", "description": "Đường dẫn tệp ảnh hoặc video"},
                "kind": {"type": "string", "default": "auto"},
            },
            "required": ["source_path"],
        },
        "handler": lambda args: _tool_studio_analyze_media(args),
    },
    {
        "name": "kas_studio_build_document",
        "description": "Xây dựng tài liệu Word (.docx), PDF Unicode (.pdf), PowerPoint (.pptx), Markdown, HTML, SRT/VTT từ bất kỳ nguồn hoặc JSON IR.",
        "annotations": _ann("Xây dựng tài liệu đa định dạng", read_only=False, destructive=False, idempotent=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "source_path": {"type": "string", "description": "Tệp nguồn đầu vào"},
                "output_path": {"type": "string", "description": "Đường dẫn tệp đầu ra (.docx/.pdf/.pptx/.md/.html/.srt/.vtt/.json)"},
                "format": {"type": "string", "default": "auto"},
                "title": {"type": "string", "default": ""},
                "preset": {"type": "string", "default": "academic_vn"},
                "theme": {"type": "string", "default": "academic_navy"},
            },
            "required": ["source_path", "output_path"],
        },
        "handler": lambda args: _tool_studio_build_document(args),
    },
    {
        "name": "kas_studio_pipeline",
        "description": "Chạy trọn quy trình KAS Digitizer Studio: Số hóa → Chuẩn hóa → Kiểm định QA → Xuất đồng thời nhiều định dạng (.docx, .pdf, .pptx, .epub, .tex, .md, second_brain).",
        "annotations": _ann("Chạy quy trình số hóa & xuất bản tổng thể", read_only=False, destructive=False, idempotent=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "source_path": {"type": "string", "description": "Đường dẫn nguồn đầu vào"},
                "output_dir": {"type": "string", "description": "Thư mục lưu kết quả"},
                "formats": {"type": "array", "items": {"type": "string"}, "default": ["docx", "pdf", "pptx", "md"]},
                "title": {"type": "string", "default": ""},
                "mode": {"type": "string", "default": "auto"},
                "watermark": {"type": "string", "default": ""},
                "latex_template": {"type": "string", "default": "article_vn"},
            },
            "required": ["source_path", "output_dir"],
        },
        "handler": lambda args: _tool_studio_pipeline(args),
    },
    {
        "name": "kas_studio_batch_project",
        "description": "Tạo, liệt kê, chạy hoặc tiếp tục (resume) dự án số hóa hàng loạt nhiều tệp hoặc sách dài cuốn chiếu có checkpoint.",
        "annotations": _ann("Quản lý dự án số hóa hàng loạt & sách cuốn chiếu", read_only=False, destructive=False, idempotent=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["list", "create_batch", "create_book", "run", "merge"], "default": "list"},
                "project_id": {"type": "string", "default": ""},
                "name": {"type": "string", "default": ""},
                "sources": {"type": "array", "items": {"type": "string"}},
                "source_path": {"type": "string", "default": ""},
                "output_dir": {"type": "string", "default": ""},
                "formats": {"type": "array", "items": {"type": "string"}, "default": ["docx", "pdf", "md"]},
                "max_pages_per_unit": {"type": "integer", "default": 50},
                "resume": {"type": "boolean", "default": True},
                "merge_outputs": {"type": "boolean", "default": False},
            },
        },
        "handler": lambda args: _tool_studio_batch_project(args),
    },
    {
        "name": "kas_studio_review_apply",
        "description": "Xem danh sách hàng đợi hậu kiểm HTR/OCR hoặc áp dụng chỉnh sửa vào `.kasdoc.json`, tự học vào Từ điển cá nhân & tái xuất.",
        "annotations": _ann("Hậu kiểm HTR/OCR & học Từ điển cá nhân", read_only=False, destructive=False, idempotent=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "ir_path": {"type": "string", "description": "Đường dẫn tệp `.kasdoc.json` hoặc nguồn"},
                "corrections": {"type": "array", "items": {"type": "object"}},
                "learn_lexicon": {"type": "boolean", "default": True},
                "reexport_formats": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["ir_path"],
        },
        "handler": lambda args: _tool_studio_review_apply(args),
    },
    {
        "name": "kas_studio_export_second_brain",
        "description": "Xuất tài liệu số hóa từ Digitizer Studio sang gói KAS Second Brain (MOC + chương [[Wikilinks]] + FSRS Flashcards + JSON Canvas 1.0).",
        "annotations": _ann("Xuất tài liệu sang KAS Second Brain", read_only=False, destructive=False, idempotent=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "source_path": {"type": "string"},
                "output_dir": {"type": "string"},
                "title": {"type": "string", "default": ""},
                "create_canvas": {"type": "boolean", "default": True},
                "create_flashcards": {"type": "boolean", "default": True},
                "register_in_db": {"type": "boolean", "default": True},
            },
            "required": ["source_path", "output_dir"],
        },
        "handler": lambda args: _tool_studio_export_second_brain(args),
    },
    {
        "name": "kas_studio_lexicon",
        "description": "Xem, thêm hoặc xóa quy tắc trong Từ điển sửa lỗi OCR/HTR/ASR cá nhân (PersonalLexicon).",
        "annotations": _ann("Quản lý Từ điển sửa lỗi Studio cá nhân", read_only=False, destructive=False, idempotent=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["list", "add", "remove"], "default": "list"},
                "wrong": {"type": "string", "default": ""},
                "right": {"type": "string", "default": ""},
                "is_regex": {"type": "boolean", "default": False},
            },
        },
        "handler": lambda args: _tool_studio_lexicon(args),
    },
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
        "handler": lambda args: _tool_ai_suggest_name(args),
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
        "handler": lambda args: _tool_catalog_taxonomy_plan(args),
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
        "handler": lambda args: _tool_naming_pipeline_batch(args),
    },
    {
        "name": "kas_brain_graph",
        "description": "Đọc Đồ thị Mạng lưới Tri thức (Global hoặc Local Ego-Graph kiểu Obsidian) kèm PageRank, Cụm cộng đồng & Liên kết ngữ nghĩa.",
        "annotations": _ann("Đọc Đồ thị Tri thức Second Brain", read_only=True, destructive=False, idempotent=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "center": {"type": "string", "description": "Tùy chọn nút trung tâm cho Local Graph (note_id, doc_uid hoặc tiêu đề)", "default": ""},
                "depth": {"type": "integer", "description": "Độ sâu duyệt Local Graph (1..3)", "default": 2},
                "include_docs": {"type": "boolean", "default": True},
                "include_tags": {"type": "boolean", "default": False},
                "include_unresolved": {"type": "boolean", "default": True},
                "include_semantic": {"type": "boolean", "default": False},
                "tag": {"type": "string", "default": ""},
                "q": {"type": "string", "default": ""},
                "max_nodes": {"type": "integer", "default": 200},
            },
        },
        "handler": lambda args: _tool_brain_graph(args),
    },
    {
        "name": "kas_brain_analytics",
        "description": "Phân tích sức khỏe Second Brain: Điểm sức khỏe (0–100), PageRank Hubs, Nút cô lập (Orphans), Ngõ cụt, Chủ đề mờ cần viết (Ghost Topics).",
        "annotations": _ann("Phân tích sức khỏe Second Brain", read_only=True, destructive=False, idempotent=True),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "handler": lambda args: _tool_brain_analytics(args),
    },
    {
        "name": "kas_brain_node_context",
        "description": "Xem ngữ cảnh đầy đủ của 1 Ghi chú hoặc Tài liệu: Outgoing Links, Backlinks kèm đoạn trích, Đề cập chưa liên kết & Gợi ý liên kết AI.",
        "annotations": _ann("Ngữ cảnh nút tri thức & Backlinks", read_only=True, destructive=False, idempotent=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "description": "note | doc | unresolved", "default": "note"},
                "id": {"type": "string", "description": "note_id, doc_uid hoặc tiêu đề"},
            },
            "required": ["id"],
        },
        "handler": lambda args: _tool_brain_node_context(args),
    },
    {
        "name": "kas_brain_upsert_note",
        "description": "Tạo hoặc cập nhật ghi chú Second Brain chuẩn Obsidian (hỗ trợ YAML frontmatter, [[Wikilinks]], supports:: [[X]], #tags, aliases).",
        "annotations": _ann("Tạo/cập nhật ghi chú Second Brain", read_only=False, destructive=False, idempotent=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Tiêu đề ghi chú"},
                "body_md": {"type": "string", "description": "Nội dung Markdown hỗ trợ [[Wikilinks]] & YAML frontmatter", "default": ""},
                "note_type": {"type": "string", "description": "permanent | literature | fleeting | moc | daily | concept", "default": "permanent"},
                "doc_uid": {"type": "string", "description": "Gắn với doc_uid hoặc item_id tài liệu kho (tùy chọn)", "default": ""},
                "tags": {"type": "array", "items": {"type": "string"}},
                "aliases": {"type": "array", "items": {"type": "string"}},
                "note_id": {"type": "string", "default": ""},
            },
            "required": ["title"],
        },
        "handler": lambda args: _tool_brain_upsert_note(args),
    },
    {
        "name": "kas_brain_create_link",
        "description": "Tạo cạnh liên kết tường minh có ngữ nghĩa (`references`, `supports`, `contradicts`, `extends`, `part_of`, `annotates`, `cites`) giữa 2 tài liệu hoặc ghi chú.",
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
        "handler": lambda args: _tool_brain_create_link(args),
    },
    {
        "name": "kas_brain_shortest_path",
        "description": "Tìm đường đi khái niệm ngắn nhất (BFS) nối giữa 2 ghi chú hoặc tài liệu bất kỳ trong Mạng Tri Thức KAS.",
        "annotations": _ann("Tìm đường đi ngắn nhất trong đồ thị tri thức", read_only=True, destructive=False, idempotent=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "source_id": {"type": "string", "description": "ID hoặc tiêu đề nút nguồn"},
                "target_id": {"type": "string", "description": "ID hoặc tiêu đề nút đích"},
                "source_kind": {"type": "string", "default": "note"},
                "target_kind": {"type": "string", "default": "note"},
            },
            "required": ["source_id", "target_id"],
        },
        "handler": lambda args: _tool_brain_shortest_path(args),
    },
    {
        "name": "kas_brain_generate_moc",
        "description": "Tự động tổng hợp Bản đồ Tri thức (Map of Content — MOC) gom mọi ghi chú và tài liệu theo `#tag`, nhánh thư mục hoặc chủ đề.",
        "annotations": _ann("Tự động sinh Bản đồ Tri thức (MOC)", read_only=False, destructive=False, idempotent=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Tiêu đề MOC"},
                "tag": {"type": "string", "default": ""},
                "branch": {"type": "string", "default": ""},
                "topic": {"type": "string", "default": ""},
                "save": {"type": "boolean", "default": True},
            },
            "required": ["title"],
        },
        "handler": lambda args: _tool_brain_generate_moc(args),
    },
    {
        "name": "kas_brain_graphrag",
        "description": "Truy vấn GraphRAG kết hợp Hybrid RAG (tài liệu kho) + Ghi chú Second Brain + mở rộng 2-hop trên Mạng Tri Thức & phát hiện mâu thuẫn.",
        "annotations": _ann("Truy vấn GraphRAG 2-hop", read_only=True, destructive=False, idempotent=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Câu hỏi nghiên cứu hoặc chủ đề cần tổng hợp"},
                "limit": {"type": "integer", "default": 6},
                "hops": {"type": "integer", "default": 2},
                "branch": {"type": "string", "default": ""},
            },
            "required": ["query"],
        },
        "handler": lambda args: _tool_brain_graphrag(args),
    },
    {
        "name": "kas_brain_dataview",
        "description": "Chạy truy vấn động kiểu Obsidian Dataview (`TABLE` / `LIST` / `TASK`, `FROM`, `WHERE`, `SORT`, `LIMIT`) trên ghi chú và tài liệu kho.",
        "annotations": _ann("Truy vấn động KAS Dataview", read_only=True, destructive=False, idempotent=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Câu truy vấn Dataview, vd: TABLE note_type, backlinks WHERE backlinks >= 1 SORT backlinks DESC"},
            },
            "required": ["query"],
        },
        "handler": lambda args: _tool_brain_dataview(args),
    },
    {
        "name": "kas_brain_gaps",
        "description": "Kiểm toán lỗ hổng tri thức Second Brain: mâu thuẫn `contradicts`, cầu nối ngữ nghĩa chưa liên kết, chủ đề mờ, Inbox tồn đọng & thẻ FSRS quá hạn.",
        "annotations": _ann("Kiểm toán lỗ hổng tri thức Second Brain", read_only=True, destructive=False, idempotent=True),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "handler": lambda args: _tool_brain_gaps(args),
    },
    {
        "name": "kas_brain_cards_sync",
        "description": "Tự động đồng bộ Flashcards FSRS v4.5 (`Q :: A`, `Q:/A:`, `==cloze==`, `{{c1::...}}` & Highlight) từ toàn bộ Second Brain và trả thống kê ôn tập.",
        "annotations": _ann("Đồng bộ thẻ ôn tập FSRS", read_only=False, destructive=False, idempotent=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "include_annotations": {"type": "boolean", "default": True},
            },
        },
        "handler": lambda args: _tool_brain_cards_sync(args),
    },
    {
        "name": "kas_brain_canvas_from_graph",
        "description": "Khởi tạo bảng Knowledge Canvas không gian chuẩn Obsidian JSON Canvas 1.0 từ một cụm Đồ thị Tri thức.",
        "annotations": _ann("Sinh bảng Knowledge Canvas từ Đồ thị", read_only=False, destructive=False, idempotent=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "default": ""},
                "center": {"type": "string", "default": ""},
                "depth": {"type": "integer", "default": 2},
                "tag": {"type": "string", "default": ""},
                "max_nodes": {"type": "integer", "default": 24},
            },
        },
        "handler": lambda args: _tool_brain_canvas_from_graph(args),
    },
    # -- KAS File Studio (v2.8.0): Đọc & Chỉnh sửa Tệp Đa định dạng ---------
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
        "handler": lambda args: _tool_file_read(args),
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
        "handler": lambda args: _tool_file_create(args),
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
        "handler": lambda args: _tool_file_write(args),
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
        "handler": lambda args: _tool_file_replace(args),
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
        "handler": lambda args: _tool_file_revisions(args),
    },
]


def _tool_studio_engines(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.studio.core.engines import detect_all_engines

    return {"ok": True, "engines": detect_all_engines()}


def _tool_studio_ocr(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.studio.vision.ocr import ocr_image_to_document, ocr_pdf_to_document

    src = _resolve_tool_path(str(args["source_path"]))
    eng = str(args.get("engine") or "auto")
    lang = str(args.get("lang") or "auto")
    if src.suffix.lower() == ".pdf":
        doc, pages = ocr_pdf_to_document(src, engine=eng, lang=lang)
    else:
        doc, pages = ocr_image_to_document(src, engine=eng, lang=lang)
    return {"ok": True, "doc_id": doc.doc_id, "pages": len(pages), "words": doc.word_count(), "preview": doc.plain_text()[:1500]}


def _tool_studio_htr(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.studio.vision.htr import recognize_handwriting

    src = _resolve_tool_path(str(args["source_path"]))
    doc, pages = recognize_handwriting(src, engine=str(args.get("engine") or "auto"))
    return {"ok": True, "doc_id": doc.doc_id, "pages": [p.to_dict() for p in pages], "preview": doc.plain_text()[:1500]}


def _tool_studio_transcribe(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.studio.audio.transcriber import transcribe_audio_file

    src = _resolve_tool_path(str(args["source_path"]))
    doc, tr = transcribe_audio_file(
        src,
        engine=str(args.get("engine") or "auto"),
        language=str(args.get("language") or "vi") or None,
        diarize=bool(args.get("diarize", True)),
    )
    return {"ok": True, "doc_id": doc.doc_id, "transcription": tr.to_dict(), "preview": doc.plain_text()[:1500]}


def _tool_studio_analyze_media(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.studio.media.image_analyzer import analyze_image_file
    from karius_academic_system.studio.media.video_analyzer import analyze_video_file

    src = _resolve_tool_path(str(args["source_path"]))
    kind = str(args.get("kind") or "auto").lower()
    if kind == "video" or src.suffix.lower() in {".mp4", ".mkv", ".mov", ".avi", ".webm", ".ts"}:
        return {"ok": True, "kind": "video", "analysis": analyze_video_file(src).to_dict()}
    return {"ok": True, "kind": "image", "analysis": analyze_image_file(src).to_dict()}


def _tool_studio_build_document(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.studio.builders import export_document
    from karius_academic_system.studio.pipelines.qa import audit_canonical_document
    from karius_academic_system.studio.pipelines.studio import ingest_to_canonical

    src = _resolve_tool_path(str(args["source_path"]))
    out = _resolve_tool_path(str(args["output_path"]))
    doc, _ = ingest_to_canonical(src, title=str(args.get("title") or ""))
    built = export_document(
        doc,
        out,
        fmt=str(args.get("format") or "auto"),
        preset=str(args.get("preset") or "academic_vn"),
        theme=str(args.get("theme") or "academic_navy"),
    )
    qa = audit_canonical_document(doc, artifact_paths=[built])
    return {"ok": True, "output_path": str(built), "qa": qa.to_dict()}


def _tool_studio_pipeline(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.studio.pipelines.studio import run_studio_pipeline

    res = run_studio_pipeline(
        _resolve_tool_path(str(args["source_path"])),
        _resolve_tool_path(str(args["output_dir"])),
        formats=list(args.get("formats") or ["docx", "pdf", "pptx", "md"]),
        title=str(args.get("title") or ""),
        force_mode=str(args.get("mode") or "auto"),
        watermark=str(args.get("watermark") or ""),
        latex_template=str(args.get("latex_template") or "article_vn"),
    )
    return {"ok": True, "result": res.to_dict()}


def _tool_studio_batch_project(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.studio.pipelines.project import StudioProjectManager

    mgr = StudioProjectManager()
    action = str(args.get("action") or "list").lower().strip()
    if action == "list":
        return {"ok": True, "projects": mgr.list_projects()}
    if action == "create_batch":
        srcs = [_resolve_tool_path(str(s)) for s in (args.get("sources") or []) if str(s).strip()]
        if not srcs and args.get("source_path"):
            srcs = [_resolve_tool_path(str(args["source_path"]))]
        out_raw = str(args.get("output_dir") or "").strip()
        proj = mgr.create_batch_project(
            name=str(args.get("name") or "Dự án Hàng loạt"),
            sources=srcs,
            output_dir=_resolve_tool_path(out_raw) if out_raw else None,
            formats=list(args.get("formats") or ["docx", "pdf", "md"]),
        )
        return {"ok": True, "project": proj.to_dict()}
    if action == "create_book":
        src_p = _resolve_tool_path(str(args.get("source_path") or ""))
        out_raw = str(args.get("output_dir") or "").strip()
        proj = mgr.create_rolling_book_project(
            name=str(args.get("name") or src_p.stem),
            source_path=src_p,
            max_pages_per_unit=max(1, int(args.get("max_pages_per_unit") or 50)),
            output_dir=_resolve_tool_path(out_raw) if out_raw else None,
            formats=list(args.get("formats") or ["docx", "pdf", "epub", "md"]),
        )
        return {"ok": True, "project": proj.to_dict()}
    if action == "run":
        pid = str(args.get("project_id") or "").strip()
        return mgr.run_project(
            pid,
            resume=bool(args.get("resume", True)),
            merge_outputs=bool(args.get("merge_outputs", False)),
        )
    if action == "merge":
        pid = str(args.get("project_id") or "").strip()
        proj_opt = mgr.get_project(pid)
        if proj_opt is None:
            return {"ok": False, "error": f"Không tìm thấy dự án: {pid}"}
        return mgr.merge_project_documents(proj_opt, formats=args.get("formats"))
    return {"ok": False, "error": f"Hành động không hợp lệ: {action}"}


def _tool_studio_review_apply(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.studio.builders import export_document
    from karius_academic_system.studio.core.ir import CanonicalDocument
    from karius_academic_system.studio.pipelines.studio import ingest_to_canonical
    from karius_academic_system.studio.vision.htr import apply_review_corrections, extract_review_queue

    p = _resolve_tool_path(str(args["ir_path"]))
    doc = CanonicalDocument.load(p) if p.suffix.lower() == ".json" else ingest_to_canonical(p)[0]
    corrs = args.get("corrections")
    if not corrs:
        q = extract_review_queue(doc)
        return {"ok": True, "count": len(q), "review_queue": q}
    res = apply_review_corrections(doc, corrs, learn_lexicon=bool(args.get("learn_lexicon", True)))
    if p.suffix.lower() == ".json":
        doc.save(p)
    reexported: Dict[str, str] = {}
    for fmt in args.get("reexport_formats") or []:
        fc = str(fmt).lower().lstrip(".")
        reexported[fc] = str(export_document(doc, p.with_suffix(f".{fc}"), fmt=fc))
    return {"ok": True, "review": res, "reexported": reexported}


def _tool_studio_export_second_brain(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.studio.builders.second_brain_exporter import export_to_second_brain
    from karius_academic_system.studio.core.ir import CanonicalDocument
    from karius_academic_system.studio.pipelines.studio import ingest_to_canonical

    src = _resolve_tool_path(str(args["source_path"]))
    out_dir = _resolve_tool_path(str(args["output_dir"]))
    doc = CanonicalDocument.load(src) if src.suffix.lower() == ".json" else ingest_to_canonical(src, title=str(args.get("title") or ""))[0]
    return export_to_second_brain(
        doc,
        out_dir,
        create_canvas=bool(args.get("create_canvas", True)),
        create_flashcards=bool(args.get("create_flashcards", True)),
        register_in_db=bool(args.get("register_in_db", True)),
    )


def _tool_studio_lexicon(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.studio.core.normalizer import PersonalLexicon

    lex = PersonalLexicon()
    action = str(args.get("action") or "list").lower().strip()
    if action == "add":
        changed = lex.add_rule(str(args.get("wrong") or ""), str(args.get("right") or ""), is_regex=bool(args.get("is_regex", False)))
        return {"ok": True, "changed": changed, "lexicon": lex.to_dict()}
    if action == "remove":
        changed = lex.remove_rule(str(args.get("wrong") or ""), is_regex=bool(args.get("is_regex", False)))
        return {"ok": True, "changed": changed, "lexicon": lex.to_dict()}
    return {"ok": True, "lexicon": lex.to_dict()}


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


def _tool_brain_graph(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ops.knowledge_graph import KnowledgeGraphEngine

    with KnowledgeGraphEngine() as kg:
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

    with KnowledgeGraphEngine() as kg:
        return kg.analyze_graph()


def _tool_brain_node_context(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ops.knowledge_graph import KnowledgeGraphEngine

    kind = str(args.get("kind") or "note").strip().lower()
    nid = str(args.get("id") or "").strip()
    if not nid:
        return {"ok": False, "error": "Thiếu tham số `id`."}
    with KnowledgeGraphEngine() as kg:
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
    with KnowledgeGraphEngine() as kg:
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

    with KnowledgeGraphEngine() as kg:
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

    with KnowledgeGraphEngine() as kg:
        return kg.find_shortest_path(
            str(args.get("source_kind") or "note"),
            str(args.get("source_id") or ""),
            str(args.get("target_kind") or "note"),
            str(args.get("target_id") or ""),
        )


def _tool_brain_generate_moc(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ops.knowledge_graph import KnowledgeGraphEngine

    with KnowledgeGraphEngine() as kg:
        return kg.generate_moc_note(
            str(args.get("title") or "MOC"),
            tag=str(args.get("tag") or ""),
            branch=str(args.get("branch") or ""),
            topic=str(args.get("topic") or ""),
            save=bool(args.get("save", True)),
        )


def _tool_brain_graphrag(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ops.second_brain_pro import graph_rag_retrieve

    return graph_rag_retrieve(
        str(args.get("query") or ""),
        limit=int(args.get("limit") or 6),
        hops=int(args.get("hops") or 2),
        branch=str(args.get("branch") or "").strip() or None,
    )


def _tool_brain_dataview(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ops.second_brain_pro import run_dataview_query

    return run_dataview_query(str(args.get("query") or ""))


def _tool_brain_gaps(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ops.second_brain_pro import detect_knowledge_gaps

    return detect_knowledge_gaps()


def _tool_brain_cards_sync(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ops.spaced_repetition import SpacedRepetitionEngine

    with SpacedRepetitionEngine() as srs:
        return srs.sync_cards_from_vault(include_annotations=bool(args.get("include_annotations", True)))


def _tool_brain_canvas_from_graph(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ops.knowledge_canvas import KnowledgeCanvasEngine

    with KnowledgeCanvasEngine() as eng:
        return eng.create_board_from_graph(
            str(args.get("title") or ""),
            center=str(args.get("center") or ""),
            depth=int(args.get("depth") or 2),
            tag=str(args.get("tag") or ""),
            max_nodes=int(args.get("max_nodes") or 24),
        )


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


_TOOL_MAP: Dict[str, Callable[[Dict[str, Any]], Dict[str, Any]]] = {t["name"]: t["handler"] for t in _TOOLS}


def _all_tools() -> List[Dict[str, Any]]:
    combined = list(_TOOLS)
    seen = {t["name"] for t in combined}
    try:
        from karius_academic_system.core.plugins import get_plugin_registry

        for pt in get_plugin_registry().collect_mcp_tools():
            nm = str(pt.get("name") or "")
            if nm and nm not in seen:
                seen.add(nm)
                combined.append(
                    {
                        "name": nm,
                        "description": str(pt.get("description") or ""),
                        "inputSchema": pt.get("inputSchema") if isinstance(pt.get("inputSchema"), dict) else {"type": "object", "properties": {}},
                        "annotations": pt.get("annotations") if isinstance(pt.get("annotations"), dict) else _ann(nm),
                        "handler": pt["handler"],
                    }
                )
    except Exception:
        pass
    return combined


def get_agent_tool_schemas() -> List[Dict[str, Any]]:
    """Trả về danh sách schema công cụ chuẩn MCP 2026-07-28 (`name`, `description`, `inputSchema`, `annotations`)."""
    return [
        {
            "name": t["name"],
            "description": t["description"],
            "inputSchema": t["inputSchema"],
            "annotations": t["annotations"],
        }
        for t in _all_tools()
    ]


def get_openai_tools_spec() -> List[Dict[str, Any]]:
    """Chuyển đổi sang định dạng OpenAI Function Calling `tools`."""
    return [
        {
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t["description"],
                "parameters": t["inputSchema"],
            },
        }
        for t in _all_tools()
    ]


def execute_agent_tool(
    name: str,
    arguments: Dict[str, Any] | None = None,
    *,
    enforce_vault_jail: bool = False,
) -> Dict[str, Any]:
    """Thực thi an toàn một công cụ KAS Agent (lõi hoặc plugin) theo tên và tham số JSON."""
    tmap = {t["name"]: t["handler"] for t in _all_tools()}
    fn = tmap.get(name)
    if fn is None:
        return {"ok": False, "error": f"Công cụ không tồn tại: `{name}`", "available_tools": sorted(tmap)}
    prev_jail = bool(getattr(_TOOL_EXEC_CTX, "enforce_vault_jail", False))
    _TOOL_EXEC_CTX.enforce_vault_jail = bool(enforce_vault_jail)
    try:
        return fn(dict(arguments or {}))
    except PermissionError as exc:
        return {"ok": False, "path_denied": True, "error": str(exc)}
    except Exception as exc:
        return {"ok": False, "error": f"Lỗi khi chạy công cụ `{name}`: {exc}"}
    finally:
        _TOOL_EXEC_CTX.enforce_vault_jail = prev_jail
