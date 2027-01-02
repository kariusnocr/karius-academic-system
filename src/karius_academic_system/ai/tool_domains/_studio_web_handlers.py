"""MCP Web Research (`kas_web_research`), Pre-Flight & Token-Budget Handler Helpers (`_studio_web_handlers.py`, L5)."""

from __future__ import annotations

import contextlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from karius_academic_system.ai.mcp_security import fence_untrusted_content, scan_untrusted_content_ipi
from karius_academic_system.ai.token_budget import TokenBudgetPolicy, compress_tool_payload
from karius_academic_system.ai.tool_domains._shared import (
    _TOOL_EXEC_CTX,
    _is_vault_jail_enforced,
    _resolve_tool_path,
    active_vault_context,
    open_active_db,
)
from karius_academic_system.foundation.multilingual import detect_multilingual_ipi
from karius_academic_system.foundation.token_utils import estimate_tokens, truncate_to_token_budget

_VALID_WEB_TIERS = frozenset({"w0", "w1", "w2", "auto"})


def _extract_internal_callable(args: Dict[str, Any], key: str) -> Any:
    """Only accept test/internal callable injections when NOT running under MCP vault jail."""
    if _is_vault_jail_enforced():
        return None
    raw_val = args.get(key)
    return raw_val if callable(raw_val) else None


def _current_mcp_policy() -> str:
    return str(getattr(_TOOL_EXEC_CTX, "mcp_policy", "") or "").strip().lower()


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


def _parse_domain_list(raw: Any) -> Tuple[str, ...]:
    if isinstance(raw, (list, tuple)):
        return tuple(str(d).strip() for d in raw if str(d).strip())
    return tuple(d.strip() for d in str(raw or "").split(",") if d.strip())


def _resolve_snapshot_dir(args: Dict[str, Any], *, save_snapshot: bool) -> Optional[Path]:
    raw_dir = str(args.get("snapshot_dir") or "").strip()
    if raw_dir:
        return _resolve_tool_path(raw_dir)
    if save_snapshot:
        ctx = active_vault_context()
        base = Path(ctx.root) if (ctx.source_kind == "local" and ctx.root) else Path(ctx.data_dir)
        return _resolve_tool_path(str(base / "web_snapshots"))
    return None


def _format_w2_action_result(
    w2_res: Dict[str, Any],
    *,
    action: str,
    section_id: str,
    focus_query: str,
    max_tokens: int,
    save_path: Optional[Path],
) -> Dict[str, Any]:
    from karius_academic_system.studio.ingestors.web.parser import (
        _split_doc_sections,
        build_web_outline,
        extract_focused_markdown,
        extract_web_content,
    )

    final_url = str(w2_res.get("final_url") or w2_res.get("requested_url") or "")
    doc, ext = extract_web_content(str(w2_res.get("html") or ""), base_url=final_url, content_type=str(w2_res.get("content_type") or "text/html"))
    outline = build_web_outline(doc, ext, fetched_via="playwright_w2")
    ipi = detect_multilingual_ipi(ext.plain_text or doc.plain_text())
    common: Dict[str, Any] = {
        "tier_used": "w2",
        "accessibility_tree": w2_res.get("accessibility_tree") or [],
        "table_screenshots": w2_res.get("table_screenshots") or [],
        "snapshot": w2_res.get("snapshot"),
        "ipi_check": ipi,
    }
    if action == "outline":
        return {"ok": True, "action": action, "outline": outline, **common}
    if action == "read_section":
        secs, wanted = _split_doc_sections(doc), str(section_id or "").strip().lower()
        picked = next((s for i, s in enumerate(secs, 1) if (not wanted and i == 1) or str(s.get("section_id") or "").lower() == wanted or str(i) == wanted), None)
        if picked is None:
            return {"ok": False, "action": action, "error": f"Không tìm thấy mục `{section_id}`.", "available_sections": [s["section_id"] for s in secs], **common}
        md = truncate_to_token_budget(str(picked.get("markdown") or ""), max_tokens, suffix="\n[... truncated]")
        return {"ok": True, "action": action, "url": final_url, "section_id": picked["section_id"], "heading": picked["heading"], "token_count": estimate_tokens(md), "markdown": md, **common}
    if action == "search_in_page":
        focused = extract_focused_markdown(doc, focus_query=focus_query, max_tokens=max_tokens)
        return {"ok": True, "action": action, "url": final_url, "focus_query": focus_query, "token_count": estimate_tokens(focused), "markdown": focused, **common}
    if action == "save_to_vault":
        focused = extract_focused_markdown(doc, focus_query=focus_query, max_tokens=max_tokens)
        title = str(outline.get("title") or ext.title).replace('"', "'")
        content = f'---\ntitle: "{title}"\nsource_url: "{final_url}"\nfetched_via: "playwright_w2"\nfetched_at: "{datetime.now(UTC).isoformat()}"\n---\n\n{focused}\n'
        saved = ""
        if save_path is not None:
            dest = Path(save_path).expanduser().resolve()
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(content, encoding="utf-8")
            saved = str(dest)
        return {"ok": True, "action": action, "saved_path": saved, "token_count": estimate_tokens(content), "outline": outline, **common}
    return {"ok": True, "action": action, "outline": outline, **common}


def _maybe_save_w1_snapshot(
    res: Dict[str, Any],
    *,
    url: str,
    tier_used: str,
    snapshot_dir: Optional[Path],
    transport: Any,
    opts: Any,
) -> None:
    if snapshot_dir is None or not res.get("ok") or res.get("snapshot"):
        return
    from karius_academic_system.studio.ingestors.web.browser import save_archival_snapshot
    from karius_academic_system.studio.ingestors.web.fetch import fetch_web_url

    title = str((res.get("outline") or {}).get("title") or res.get("heading") or "")
    if opts.allow_web_egress or transport is not None:
        with contextlib.suppress(Exception):
            fetched = fetch_web_url(
                url,
                tier="w1",
                allow_private_hosts=opts.allow_private_hosts,
                allowed_domains=opts.allowed_domains or None,
                denied_domains=opts.denied_domains or None,
                respect_robots=opts.respect_robots,
                transport=transport,
                snapshot_dir=snapshot_dir,
            )
            if fetched.snapshot_info:
                res["snapshot"] = fetched.snapshot_info
                return
    body_text = str(res.get("markdown") or (res.get("outline") or {}).get("description") or title)
    res["snapshot"] = save_archival_snapshot(
        snapshot_dir,
        url=url,
        content=f"<html><head><title>{title}</title></head><body><pre>{body_text}</pre></body></html>",
        title=title,
        tier=tier_used,
        content_type="text/html; charset=utf-8",
        is_mhtml=False,
    )


def _run_web_tier_dispatch(
    url: str,
    opts: Any,
    args: Dict[str, Any],
    *,
    action: str,
    tier: str,
    save_snapshot: bool,
    save_path: Optional[Path],
    max_tokens: int,
) -> Dict[str, Any]:
    from karius_academic_system.studio.ingestors.web.browser import fetch_url_w2
    from karius_academic_system.studio.ingestors.web.scholar_search import browse_web_page

    transport = _extract_internal_callable(args, "_transport")
    browser_runner = _extract_internal_callable(args, "_browser_runner")
    guided_actions = args.get("guided_actions")
    snapshot_dir = _resolve_snapshot_dir(args, save_snapshot=save_snapshot)
    focus_query = str(args.get("focus_query") or args.get("query") or "")
    section_id = str(args.get("section_id") or "")

    w2_fallback_meta: Dict[str, Any] = {}
    if tier == "w2":
        w2_res = fetch_url_w2(
            url,
            allow_network=opts.allow_web_egress,
            snapshot_dir=snapshot_dir,
            capture_mhtml=bool(args.get("capture_mhtml", True)),
            guided_actions=guided_actions,
            browser_runner=browser_runner,
            allow_private_hosts=opts.allow_private_hosts,
            allowed_domains=opts.allowed_domains or None,
            denied_domains=opts.denied_domains or None,
            respect_robots=opts.respect_robots,
            _allow_unresolved_dns=(transport is not None),
        )
        if w2_res.get("ok"):
            out = _format_w2_action_result(
                w2_res,
                action=action,
                section_id=section_id,
                focus_query=focus_query,
                max_tokens=max_tokens,
                save_path=save_path,
            )
            out["tier_requested"] = "w2"
            return out
        if not opts.allow_web_egress and transport is None:
            return {**w2_res, "tier_requested": "w2"}
        w2_fallback_meta = {
            "w2_fallback": True,
            "w2_reason": str(w2_res.get("reason") or ""),
            "w2_install_hint": str(w2_res.get("install_hint") or ""),
        }

    db = None
    if _current_mcp_policy() != "read_only":
        with contextlib.suppress(Exception):
            db = open_active_db()
    try:
        res = browse_web_page(
            url,
            opts,
            action=action,
            section_id=section_id,
            link_id=str(args.get("link_id") or ""),
            focus_query=focus_query,
            save_path=save_path,
            db=db,
            transport=transport,
        )
    finally:
        if db is not None:
            with contextlib.suppress(Exception):
                db.close()

    res["tier_requested"] = tier
    res.setdefault("tier_used", "w0" if "w0" in str((res.get("outline") or {}).get("fetched_via") or "") else "w1")
    if w2_fallback_meta:
        res.update(w2_fallback_meta)
    _maybe_save_w1_snapshot(res, url=url, tier_used=str(res["tier_used"]), snapshot_dir=snapshot_dir, transport=transport, opts=opts)
    return res


def _fence_outline_fields(outline: Dict[str, Any], source: str) -> Tuple[bool, list[str]]:
    _, sec_out = fence_untrusted_content(json.dumps(outline, ensure_ascii=False), source=f"{source}/outline")
    if not sec_out.get("ipi_suspected"):
        return False, []
    for field in ("title", "description"):
        if isinstance(outline.get(field), str) and outline[field]:
            outline[field], _ = fence_untrusted_content(outline[field], source=f"{source}/outline/{field}")
    for sec_item in outline.get("sections") or []:
        if isinstance(sec_item, dict):
            for sk in ("heading", "preview", "snippet"):
                if isinstance(sec_item.get(sk), str) and sec_item[sk]:
                    sec_item[sk], _ = fence_untrusted_content(sec_item[sk], source=f"{source}/outline/{sk}")
    return True, [str(p) for p in (sec_out.get("matched_patterns") or [])]


def _collect_pre_budget_ipi(res: Dict[str, Any]) -> Tuple[bool, list[str]]:
    """Capture IPI findings before token truncation so truncated tails still trigger fencing."""
    patterns: list[str] = []
    suspected = False
    if isinstance(res.get("ipi_check"), dict) and res["ipi_check"].get("ipi_suspected"):
        suspected = True
        patterns.extend(str(p) for p in (res["ipi_check"].get("matched_patterns") or []))
    for field in ("markdown", "outline", "results"):
        val = res.get(field)
        if not val:
            continue
        blob = val if isinstance(val, str) else json.dumps(val, ensure_ascii=False)
        chk = scan_untrusted_content_ipi(blob)
        if chk.get("ipi_suspected"):
            suspected = True
            patterns.extend(str(p) for p in (chk.get("matched_patterns") or []))
    return suspected, list(dict.fromkeys(patterns))


def _fence_web_result_payload(
    res: Dict[str, Any],
    action: str,
    *,
    pre_ipi: bool = False,
    pre_patterns: Optional[list[str]] = None,
) -> None:
    """Screen & fence web outputs against Indirect Prompt Injection AFTER token budgeting."""
    merged_patterns: list[str] = list(pre_patterns or [])
    ipi_suspected = bool(pre_ipi)
    fenced_any = False
    source = f"kas://web/{action}"

    if isinstance(res.get("markdown"), str) and res["markdown"]:
        fenced_md, sec_md = fence_untrusted_content(res["markdown"], source=source)
        fenced_any = True
        if sec_md.get("ipi_suspected") or pre_ipi:
            ipi_suspected = True
            res["markdown"] = fenced_md
            merged_patterns.extend(str(p) for p in (sec_md.get("matched_patterns") or []))

    if isinstance(res.get("outline"), dict):
        fenced_any = True
        out_ipi, out_pats = _fence_outline_fields(res["outline"], source)
        if out_ipi:
            ipi_suspected = True
            merged_patterns.extend(out_pats)

    if isinstance(res.get("ipi_check"), dict) and res["ipi_check"].get("ipi_suspected"):
        ipi_suspected = True
        merged_patterns.extend(str(p) for p in (res["ipi_check"].get("matched_patterns") or []))

    if fenced_any or ipi_suspected:
        res["security"] = {
            "fenced": fenced_any,
            "source": source,
            "ipi_suspected": ipi_suspected,
            "matched_patterns": list(dict.fromkeys(merged_patterns)),
        }


def _tool_web_research(args: Dict[str, Any]) -> Dict[str, Any]:
    """Tiered W0/W1/W2 academic web browsing and structured scholar API search with token budgeting & IPI fencing."""
    from karius_academic_system.studio.ingestors.web.scholar_search import WebBrowseOptions, search_academic_web

    action = str(args.get("action") or ("search_academic" if args.get("query") and not args.get("url") else "outline")).strip().lower()
    tier = str(args.get("tier") or "auto").strip().lower()
    if tier not in _VALID_WEB_TIERS:
        return {"ok": False, "error": f"Invalid `tier`: `{tier}`. Expected one of: {sorted(_VALID_WEB_TIERS)}."}

    policy = TokenBudgetPolicy.from_args(args)
    allow_egress = bool(args.get("allow_web_egress", False)) and not policy.offline_only
    max_tokens = min(policy.max_context_tokens, max(120, int(args.get("max_tokens") or policy.max_context_tokens)))
    transport = _extract_internal_callable(args, "_transport")

    if action == "search_academic":
        query = str(args.get("query") or "").strip()
        if not query:
            return {"ok": False, "error": "Cần cung cấp `query` cho hành động `search_academic`."}
        raw_provs = args.get("providers") or ["openalex", "arxiv"]
        providers = [str(p).strip() for p in raw_provs] if isinstance(raw_provs, (list, tuple)) else [p.strip() for p in str(raw_provs).split(",") if p.strip()]
        res = search_academic_web(
            query,
            providers=providers,
            limit=max(1, min(25, int(args.get("limit") or 10))),
            allow_web_egress=allow_egress,
            transport=transport,
        )
        pre_ipi, pre_pats = _collect_pre_budget_ipi(res)
        budgeted = apply_token_budget_if_requested(res, args, uri_prefix="kas://web/search_academic", force=True)
        if pre_ipi:
            _fence_web_result_payload(budgeted, action, pre_ipi=pre_ipi, pre_patterns=pre_pats)
        return budgeted

    url = str(args.get("url") or "").strip()
    if not url:
        return {"ok": False, "error": "Cần cung cấp `url` cho `kas_web_research`."}

    jailed = _is_vault_jail_enforced()
    req_private = bool(args.get("allow_private_hosts", False))
    if jailed and _current_mcp_policy() != "full_local":
        if req_private:
            return {"ok": False, "policy_denied": True, "error": "Từ chối `allow_private_hosts=True` qua MCP để chống SSRF."}
        eff_allow_private = False
    else:
        eff_allow_private = req_private

    opts = WebBrowseOptions(
        allow_web_egress=allow_egress,
        allow_private_hosts=eff_allow_private,
        respect_robots=bool(args.get("respect_robots", True)),
        prefer_llms_txt=bool(args.get("prefer_llms_txt", True)),
        use_cache=bool(args.get("use_cache", True)),
        max_tokens=max_tokens,
        allowed_domains=_parse_domain_list(args.get("allowed_domains")),
        denied_domains=_parse_domain_list(args.get("denied_domains")),
    )
    save_path: Optional[Path] = None
    if action == "save_to_vault":
        raw_out = str(args.get("output_path") or "").strip()
        if not raw_out:
            return {"ok": False, "error": "Cần cung cấp `output_path` trong kho cho hành động `save_to_vault`."}
        save_path = _resolve_tool_path(raw_out)

    res = _run_web_tier_dispatch(
        url,
        opts,
        args,
        action=action,
        tier=tier,
        save_snapshot=bool(args.get("save_snapshot", False)),
        save_path=save_path,
        max_tokens=max_tokens,
    )
    pre_ipi, pre_pats = _collect_pre_budget_ipi(res)
    budgeted = apply_token_budget_if_requested(res, args, uri_prefix=f"kas://web/{action}", force=True)
    _fence_web_result_payload(budgeted, action, pre_ipi=pre_ipi, pre_patterns=pre_pats)
    return budgeted


__all__ = ["_tool_web_research", "apply_token_budget_if_requested", "maybe_handle_preflight"]
