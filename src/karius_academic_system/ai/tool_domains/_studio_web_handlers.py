"""MCP Web Research (`kas_web_research`), Pre-Flight & Token-Budget Handler Helpers (`_studio_web_handlers.py`, L5)."""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from karius_academic_system.ai.mcp_security import fence_untrusted_content
from karius_academic_system.ai.token_budget import TokenBudgetPolicy, compress_tool_payload
from karius_academic_system.ai.tool_domains._shared import _resolve_tool_path, open_active_db


def apply_token_budget_if_requested(
    result: Dict[str, Any],
    args: Dict[str, Any],
    *,
    uri_prefix: str = "",
    force: bool = False,
) -> Dict[str, Any]:
    """Compress tool payload when `verbosity`/`max_context_tokens` is requested or forced."""
    if not force and not any(k in args and args[k] is not None and str(args[k]).strip() != "" for k in ("verbosity", "max_context_tokens", "max_tool_output_tokens")):
        return result
    policy = TokenBudgetPolicy.from_args(args)
    compressed = compress_tool_payload(result, policy, resource_uri_prefix=uri_prefix)
    return compressed if isinstance(compressed, dict) else result


def maybe_handle_preflight(source: Any, args: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], Dict[str, Any]]:
    """Run read-only preflight questionnaire or compile `preflight_answers` into pipeline options."""
    preflight_only = bool(args.get("preflight_only", False))
    raw_answers = args.get("preflight_answers")
    if not preflight_only and raw_answers is None:
        return None, {}
    from karius_academic_system.studio.core.preflight import (
        build_preflight_questionnaire,
        compile_answers_to_pipeline_options,
        parse_shorthand_answers,
        questionnaire_to_host_payload,
        questionnaire_to_mcp_elicitation_schema,
    )

    q = build_preflight_questionnaire(source, explicit_args=args)
    if preflight_only:
        return {
            "ok": True,
            "stage": "preflight",
            "questionnaire": questionnaire_to_host_payload(q),
            "elicitation_schema": questionnaire_to_mcp_elicitation_schema(q),
        }, {}
    parsed_ans = parse_shorthand_answers(q, raw_answers) if isinstance(raw_answers, str) else (dict(raw_answers) if isinstance(raw_answers, dict) else {})
    return None, compile_answers_to_pipeline_options(q, parsed_ans)


def _tool_web_research(args: Dict[str, Any]) -> Dict[str, Any]:
    """Tiered W0/W1 academic web browsing and structured scholar API search with token budgeting & IPI fencing."""
    from karius_academic_system.studio.ingestors.web.scholar_search import (
        WebBrowseOptions,
        browse_web_page,
        search_academic_web,
    )

    action = str(args.get("action") or ("search_academic" if args.get("query") and not args.get("url") else "outline")).strip().lower()
    policy = TokenBudgetPolicy.from_args(args)
    allow_egress = bool(args.get("allow_web_egress", False)) and not policy.offline_only
    max_tokens = min(policy.max_context_tokens, max(120, int(args.get("max_tokens") or policy.max_context_tokens)))
    transport = args.get("_transport")

    if action == "search_academic":
        query = str(args.get("query") or "").strip()
        if not query:
            return {"ok": False, "error": "Cần cung cấp `query` cho hành động `search_academic`."}
        raw_provs = args.get("providers") or ["openalex", "arxiv"]
        providers = [str(p).strip() for p in raw_provs] if isinstance(raw_provs, (list, tuple)) else [p.strip() for p in str(raw_provs).split(",") if p.strip()]
        res = search_academic_web(
            query, providers=providers, limit=max(1, min(25, int(args.get("limit") or 10))),
            allow_web_egress=allow_egress, transport=transport,
        )
        return apply_token_budget_if_requested(res, args, uri_prefix="kas://web/search_academic", force=True)

    url = str(args.get("url") or "").strip()
    if not url:
        return {"ok": False, "error": "Cần cung cấp `url` cho `kas_web_research`."}
    raw_allow = args.get("allowed_domains") or []
    raw_deny = args.get("denied_domains") or []
    allowed_domains = tuple(str(d).strip() for d in raw_allow if str(d).strip()) if isinstance(raw_allow, (list, tuple)) else tuple(d.strip() for d in str(raw_allow).split(",") if d.strip())
    denied_domains = tuple(str(d).strip() for d in raw_deny if str(d).strip()) if isinstance(raw_deny, (list, tuple)) else tuple(d.strip() for d in str(raw_deny).split(",") if d.strip())

    opts = WebBrowseOptions(
        allow_web_egress=allow_egress,
        allow_private_hosts=bool(args.get("allow_private_hosts", False)),
        respect_robots=bool(args.get("respect_robots", True)),
        prefer_llms_txt=bool(args.get("prefer_llms_txt", True)),
        use_cache=bool(args.get("use_cache", True)),
        max_tokens=max_tokens,
        allowed_domains=allowed_domains,
        denied_domains=denied_domains,
    )
    save_path: Optional[Path] = None
    if action == "save_to_vault":
        raw_out = str(args.get("output_path") or "").strip()
        if not raw_out:
            return {"ok": False, "error": "Cần cung cấp `output_path` trong kho cho hành động `save_to_vault`."}
        save_path = _resolve_tool_path(raw_out)

    db = None
    with contextlib.suppress(Exception):
        db = open_active_db()
    try:
        res = browse_web_page(
            url, opts, action=action, section_id=str(args.get("section_id") or ""),
            link_id=str(args.get("link_id") or ""), focus_query=str(args.get("focus_query") or args.get("query") or ""),
            save_path=save_path, db=db, transport=transport,
        )
    finally:
        if db is not None:
            with contextlib.suppress(Exception):
                db.close()

    if isinstance(res.get("markdown"), str) and res["markdown"]:
        fenced, sec = fence_untrusted_content(res["markdown"], source=f"kas://web/{action}")
        res["security"] = sec
        if sec.get("ipi_suspected"):
            res["markdown"] = fenced
    return apply_token_budget_if_requested(res, args, uri_prefix=f"kas://web/{action}", force=True)


__all__ = ["_tool_web_research", "apply_token_budget_if_requested", "maybe_handle_preflight"]
