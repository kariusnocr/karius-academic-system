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


def _tool_experience_manage(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ops.experience_store import ExperienceStore

    action = str(args.get("action") or "list").strip().lower()
    exp_dir = str(args.get("experience_dir") or "").strip() or None
    cache_dir = str(args.get("cache_dir") or "").strip() or None
    store = ExperienceStore(experience_dir=exp_dir, cache_dir=cache_dir)

    if action == "init":
        return store.init_store(seed_genesis=bool(args.get("seed_genesis", True)))

    if action == "add":
        category = str(args.get("category") or "decisions").strip()
        title = str(args.get("title") or "").strip()
        body = str(args.get("body") or "").strip()
        if not title or not body:
            return {"ok": False, "error": "Cần cung cấp `title` và `body` khi thêm bài học kinh nghiệm."}
        raw_conf = args.get("confidence")
        conf_val = float(raw_conf) if raw_conf is not None else 0.9
        return store.add_record(
            category,
            title,
            body,
            tags=_str_list(args.get("tags")),
            applies_to=_str_list(args.get("applies_to")),
            confidence=conf_val,
            status=str(args.get("status") or "active"),
            related_ids=_str_list(args.get("related_ids")),
            record_id=str(args.get("record_id") or "").strip() or None,
        )

    if action == "get":
        rid = str(args.get("record_id") or "").strip()
        if not rid:
            return {"ok": False, "error": "Thiếu tham số `record_id`."}
        rec = store.get_record(rid)
        if rec is None:
            return {"ok": False, "error": f"Không tìm thấy bản ghi kinh nghiệm `{rid}`."}
        return {"ok": True, "record": rec.to_dict()}

    if action == "list":
        recs = store.list_records(
            category=str(args.get("category") or "").strip() or None,
            status=str(args.get("status") or "").strip() or None,
            limit=max(1, min(200, int(args.get("limit") or 50))),
        )
        return {"ok": True, "count": len(recs), "records": [r.to_dict() for r in recs]}

    if action == "search":
        hits = store.search(
            str(args.get("query") or ""),
            category=str(args.get("category") or "").strip() or None,
            limit=max(1, min(100, int(args.get("limit") or 20))),
            status=str(args.get("status") or "").strip() or None,
        )
        return {"ok": True, "count": len(hits), "results": hits}

    if action == "sync":
        return store.sync_with_remote(
            remote_uri=str(args.get("remote_uri") or ""),
            direction=str(args.get("direction") or "bidirectional"),
            dry_run=bool(args.get("dry_run", True)),
        )

    if action == "export":
        raw_out = str(args.get("output_path") or "").strip()
        if not raw_out:
            return {"ok": False, "error": "Thiếu tham số `output_path` (.zip) cho hành động `export`."}
        out_p = _resolve_tool_path(raw_out)
        return store.export_bundle(out_p)

    return {
        "ok": False,
        "error": f"Hành động không hợp lệ: `{action}`. Hợp lệ: init, add, get, list, search, sync, export.",
    }


TOOLS: List[Dict[str, Any]] = [
    {
        "name": "kas_experience_manage",
        "description": "Quản lý Kho Kinh nghiệm Tích lũy Zero-Leak (`init`, `add`, `get`, `list`, `search`, `sync` mặc định `dry_run=true`, `export`). Cho phép đọc/tra cứu ở chế độ `read_only`, ghi/đồng bộ thực yêu cầu chính sách ghi.",
        "annotations": _ann("Quản lý Kho Kinh nghiệm Tích lũy Zero-Leak", read_only=False, destructive=False, idempotent=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["init", "add", "get", "list", "search", "sync", "export"],
                    "default": "list",
                },
                "category": {
                    "type": "string",
                    "enum": ["decisions", "postmortems", "playbooks", "lexicons_glossaries", "benchmarks"],
                    "default": "decisions",
                },
                "record_id": {"type": "string", "default": ""},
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
