"""Miền công cụ `experience` (1 công cụ): Kho Kinh nghiệm Tích lũy Zero-Leak (ADR-006)."""

from __future__ import annotations

from typing import Any, Dict, List

from karius_academic_system.ai.tool_domains._shared import _ann, _resolve_tool_path

DOMAIN_NAME = "experience"


def _str_list(val: Any) -> List[str]:
    if isinstance(val, str):
        return [x.strip() for x in val.split(",") if x.strip()]
    if isinstance(val, list):
        return [str(x).strip() for x in val if str(x).strip()]
    return []


def _handle_draft_action(store: Any, action: str, args: Dict[str, Any]) -> Dict[str, Any]:
    if action == "list_drafts":
        drafts = store.list_drafts()
        return {"ok": True, "count": len(drafts), "drafts": drafts}
    if action == "propose_draft":
        title = str(args.get("title") or "").strip()
        body = str(args.get("body") or "").strip()
        if not title or not body:
            return {"ok": False, "error": "Cần cung cấp `title` và `body` khi đề xuất bản nháp kinh nghiệm."}
        raw_conf = args.get("confidence")
        conf_val = float(raw_conf) if raw_conf is not None else 0.75
        try:
            return store.propose_draft(
                title=title,
                category=str(args.get("category") or "decisions").strip(),
                body=body,
                tags=_str_list(args.get("tags")),
                source=str(args.get("source") or "").strip(),
                confidence=conf_val,
            )
        except ValueError as exc:
            msg = str(exc)
            return {"ok": False, "blocked": ("ipi" in msg.lower() or "secret" in msg.lower()), "error": msg}
    did = str(args.get("draft_id") or args.get("record_id") or "").strip()
    if not did:
        return {"ok": False, "error": f"Thiếu tham số `draft_id` cho hành động `{action}`."}
    try:
        if action == "approve_draft":
            return store.approve_draft(did)
        return store.reject_draft(did)
    except (KeyError, ValueError) as exc:
        msg = str(exc)
        return {"ok": False, "blocked": "ipi" in msg.lower(), "error": msg}


def _handle_add_record(store: Any, args: Dict[str, Any]) -> Dict[str, Any]:
    title = str(args.get("title") or "").strip()
    body = str(args.get("body") or "").strip()
    if not title or not body:
        return {"ok": False, "error": "Cần cung cấp `title` và `body` khi thêm bài học kinh nghiệm."}
    raw_conf = args.get("confidence")
    return store.add_record(
        str(args.get("category") or "decisions").strip(),
        title,
        body,
        tags=_str_list(args.get("tags")),
        applies_to=_str_list(args.get("applies_to")),
        confidence=float(raw_conf) if raw_conf is not None else 0.9,
        status=str(args.get("status") or "active"),
        related_ids=_str_list(args.get("related_ids")),
        record_id=str(args.get("record_id") or "").strip() or None,
    )


def _handle_get_record(store: Any, args: Dict[str, Any]) -> Dict[str, Any]:
    rid = str(args.get("record_id") or "").strip()
    if not rid:
        return {"ok": False, "error": "Thiếu tham số `record_id`."}
    rec = store.get_record(rid)
    if rec is None:
        return {"ok": False, "error": f"Không tìm thấy bản ghi kinh nghiệm `{rid}`."}
    return {"ok": True, "record": rec.to_dict()}


def _handle_list_records(store: Any, args: Dict[str, Any]) -> Dict[str, Any]:
    recs = store.list_records(
        category=str(args.get("category") or "").strip() or None,
        status=str(args.get("status") or "").strip() or None,
        limit=max(1, min(200, int(args.get("limit") or 50))),
    )
    return {"ok": True, "count": len(recs), "records": [r.to_dict() for r in recs]}


def _handle_search_records(store: Any, args: Dict[str, Any]) -> Dict[str, Any]:
    hits = store.search(
        str(args.get("query") or ""),
        category=str(args.get("category") or "").strip() or None,
        limit=max(1, min(100, int(args.get("limit") or 20))),
        status=str(args.get("status") or "").strip() or None,
    )
    return {"ok": True, "count": len(hits), "results": hits}


def _handle_export_bundle(store: Any, args: Dict[str, Any]) -> Dict[str, Any]:
    raw_out = str(args.get("output_path") or "").strip()
    if not raw_out:
        return {"ok": False, "error": "Thiếu tham số `output_path` (.zip) cho hành động `export`."}
    return store.export_bundle(_resolve_tool_path(raw_out))


_CORE_EXPERIENCE_ACTIONS = {
    "init": lambda store, args: store.init_store(seed_genesis=bool(args.get("seed_genesis", True))),
    "add": _handle_add_record,
    "get": _handle_get_record,
    "list": _handle_list_records,
    "search": _handle_search_records,
    "sync": lambda store, args: store.sync_with_remote(
        remote_uri=str(args.get("remote_uri") or ""),
        direction=str(args.get("direction") or "bidirectional"),
        dry_run=bool(args.get("dry_run", True)),
    ),
    "export": _handle_export_bundle,
}


def _tool_experience_manage(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ops.experience_store import ExperienceStore

    action = str(args.get("action") or "list").strip().lower()
    exp_dir = str(args.get("experience_dir") or "").strip() or None
    cache_dir = str(args.get("cache_dir") or "").strip() or None
    store = ExperienceStore(experience_dir=exp_dir, cache_dir=cache_dir)

    if handler := _CORE_EXPERIENCE_ACTIONS.get(action):
        return handler(store, args)
    if action in {"propose_draft", "list_drafts", "approve_draft", "reject_draft"}:
        return _handle_draft_action(store, action, args)
    return {
        "ok": False,
        "error": (
            f"Hành động không hợp lệ: `{action}`. Hợp lệ: init, add, get, list, search, sync, export, "
            "propose_draft, list_drafts, approve_draft, reject_draft."
        ),
    }


TOOLS: List[Dict[str, Any]] = [
    {
        "name": "kas_experience_manage",
        "description": "Quản lý Kho Kinh nghiệm Tích lũy Zero-Leak (`init`, `add`, `get`, `list`, `search`, `sync` mặc định `dry_run=true`, `export`, `propose_draft`, `list_drafts`, `approve_draft`, `reject_draft`). Cho phép đọc/tra cứu ở chế độ `read_only`, ghi/đồng bộ thực yêu cầu chính sách ghi.",
        "annotations": _ann("Quản lý Kho Kinh nghiệm Tích lũy Zero-Leak", read_only=False, destructive=False, idempotent=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": [
                        "init",
                        "add",
                        "get",
                        "list",
                        "search",
                        "sync",
                        "export",
                        "propose_draft",
                        "list_drafts",
                        "approve_draft",
                        "reject_draft",
                    ],
                    "default": "list",
                },
                "category": {
                    "type": "string",
                    "enum": ["decisions", "postmortems", "playbooks", "lexicons_glossaries", "benchmarks"],
                    "default": "decisions",
                },
                "record_id": {"type": "string", "default": ""},
                "draft_id": {"type": "string", "default": ""},
                "source": {"type": "string", "default": ""},
                "title": {"type": "string", "default": ""},
                "body": {"type": "string", "default": ""},
                "query": {"type": "string", "default": ""},
                "tags": {"type": "array", "items": {"type": "string"}},
                "applies_to": {"type": "array", "items": {"type": "string"}},
                "confidence": {"type": "number", "default": 0.9},
                "status": {"type": "string", "enum": ["active", "superseded"], "default": "active"},
                "related_ids": {"type": "array", "items": {"type": "string"}},
                "seed_genesis": {"type": "boolean", "default": True},
                "remote_uri": {"type": "string", "default": ""},
                "direction": {"type": "string", "enum": ["bidirectional", "push", "pull"], "default": "bidirectional"},
                "dry_run": {"type": "boolean", "default": True},
                "output_path": {"type": "string", "default": ""},
                "limit": {"type": "integer", "default": 50},
                "experience_dir": {"type": "string", "default": ""},
                "cache_dir": {"type": "string", "default": ""},
            },
            "required": ["action"],
        },
        "handler": _tool_experience_manage,
    },
]

__all__ = ["DOMAIN_NAME", "TOOLS"]
