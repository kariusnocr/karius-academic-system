"""Máy chủ Model Context Protocol (MCP `2026-07-28` / `2025-11-25` / `2024-11-05` — JSON-RPC 2.0) thuần Python cho KAS."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
import time
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union

from karius_academic_system import APP_NAME, __version__
from karius_academic_system import core as sc
from karius_academic_system.ai.mcp_apps.registry import (
    list_builtin_mcp_apps,
    read_mcp_app_resource,
)
from karius_academic_system.ai.mcp_audit import (
    _MCP_AUDIT_SQL,
    _PROGRESSIVE_BOOTSTRAP_NAMES,
    MCP_CAPABILITY_POLICIES,
    MCP_DOMAINS,
    MCP_PROTOCOL_VERSION,
    SUPPORTED_PROTOCOL_VERSIONS,
    _is_mutating_mcp_target,
    _record_mcp_audit,
    _resolve_discovery_mode,
    _resolve_mcp_policy,
    _tool_domain,
    get_mcp_security_status,
    get_progressive_bootstrap_tools,
    list_mcp_audit_log,
    negotiate_protocol_version,
)
from karius_academic_system.ai.mcp_client_config import (
    MCP_DEFAULT_SERVER_NAME,
    generate_mcp_client_config,
    get_mcp_client_paths,
    get_mcp_client_status,
    install_mcp_client,
    uninstall_mcp_client,
)
from karius_academic_system.ai.mcp_jobs import (
    _JOB_ID_RE,
    _MCP_PROGRESS_CALLBACK,
    _MCP_PROGRESS_TOKEN,
    JOB_STATUSES,
    JobCancelledError,
    JobContext,
    ResumableLocalJobRunner,
    _ProgressFn,
    _utc_iso_now,
    build_progress_notification,
    emit_mcp_progress,
    get_active_progress_token,
    get_job_runner,
)
from karius_academic_system.ai.mcp_protocol import (
    McpClientCapabilities,
    McpProtocolSession,
    build_elicitation_request,
    build_sampling_request,
    invoke_client_elicitation,
    invoke_client_sampling,
    parse_client_capabilities,
)
from karius_academic_system.ai.mcp_security import (
    _IPI_INVISIBLE_RE,
    _IPI_PATTERNS,
    classify_mcp_tool_domain,
    fence_untrusted_content,
    scan_untrusted_content_ipi,
)
from karius_academic_system.ai.tools import _TOOL_EXEC_CTX, execute_agent_tool, get_agent_tool_schemas
from karius_academic_system.core.naming_rules import get_active_naming_rules

MULTI_AGENT_WORKFLOW_PRESETS: Dict[str, Dict[str, Any]] = {
    "orchestrator_workers": {"title": "Orchestrator-Workers Parallel Synthesis", "stages": ["planner", "parallel_retrieval_workers", "citation_verifier", "matrix_synthesizer"], "guardrails": ["read_only_workers", "untrusted_vault_fencing", "page_level_citations"]},
    "review_swarm": {"title": "Adversarial Citation & Contradiction Review Swarm", "stages": ["evidence_collector", "contradiction_checker", "coverage_auditor", "final_editor"], "guardrails": ["zero_hallucination", "provenance_lock"]},
    "vault_hygiene_swarm": {"title": "Parallel Vault Hygiene & Naming Audit Swarm", "stages": ["branch_scanner", "rule_validator", "dry_run_planner", "safety_reviewer"], "guardrails": ["dry_run_first", "reversible_rename_manifest"]},
    "study_pipeline": {"title": "Multi-Stage Study Studio Pipeline", "stages": ["source_retriever", "concept_extractor", "citation_fact_checker", "artifact_builder"], "guardrails": ["strict_grounding", "no_outside_extrapolation"]},
    "graph_curator_swarm": {"title": "Second Brain Knowledge Graph Curator Swarm", "stages": ["orphan_detector", "semantic_linker", "contradiction_scanner", "moc_publisher"], "guardrails": ["typed_relations_only", "bidirectional_backlinks"]},
}
_CONTENT_RETURNING_MCP_TOOLS = frozenset({
    "kas_read_document_chunks", "kas_file_read", "kas_hybrid_search", "kas_search", "kas_vault_browse",
    "kas_brain_graphrag", "kas_brain_node_context", "kas_annotations_manage", "kas_experience_manage",
    "kas_web_research", "kas_cross_vault_search", "kas_related_documents", "kas_brain_dataview",
    "kas_studio_ocr", "kas_studio_htr", "kas_studio_transcribe", "kas_studio_translate",
})
_TEMPLATE_URI_RE = re.compile(r"^kas://vault/(?P<slug>[^/]+)/(?P<kind>file|content|annotations|note)/(?P<doc_uid>.+)$")
MAX_STDIO_FRAME_BYTES = 8 * 1024 * 1024
MAX_STDIO_LINE_BYTES = 65536


def _jdump(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2)


def _mcp_resources() -> List[Dict[str, Any]]:
    core = [{"uri": u, "name": n, "description": d, "mimeType": m} for u, n, d, m in (
        ("kas://vaults", "Danh sách kho dữ liệu KAS", "Sổ đăng ký các kho cục bộ và Google Drive đang kết nối trong KAS.", "application/json"),
        ("kas://active/stats", "Thống kê kho đang hoạt động", "Tổng thư mục, tệp tin, dung lượng và phân bố định dạng.", "application/json"),
        ("kas://active/naming-rules", "Quy tắc đặt tên đang áp dụng", "Bộ quy tắc đặt tên hoặc preset đang áp dụng cho kho hiện hành.", "application/json"),
        ("kas://active/rag-status", "Trạng thái Hybrid RAG & Động cơ", "Thống kê tài liệu/phân đoạn/vector trong SQLite và trạng thái động cơ.", "application/json"),
        ("kas://active/knowledge-graph", "Mạng lưới Tri thức Second Brain", "Phân tích sức khỏe Second Brain, PageRank Hubs, Orphans & Cụm tri thức.", "application/json"),
        ("kas://active/mcp-audit", "Nhật ký kiểm toán & bảo mật MCP", "Trạng thái phòng thủ 3 lớp MCP và 25 sự kiện kiểm toán gần nhất.", "application/json"),
        ("kas://experience/lessons", "Kho Kinh nghiệm Tích lũy KAS (Zero-Leak Lessons)", "Bài học kinh nghiệm & sổ tay vận hành đã kiểm duyệt Zero-Leak và bọc an toàn.", "text/markdown"),
    )]
    return [*core, *list_builtin_mcp_apps()]


def _mcp_resource_templates() -> List[Dict[str, Any]]:
    return [{"uriTemplate": u, "name": n, "description": d, "mimeType": m} for u, n, d, m in (
        ("kas://vault/{slug}/file/{doc_uid}", "Siêu dữ liệu tài liệu theo doc_uid", "Đọc thông tin tài liệu theo mã kho và `doc_uid`.", "application/json"),
        ("kas://vault/{slug}/content/{doc_uid}", "Nội dung văn bản trích xuất của tài liệu", "Đọc toàn văn các phân đoạn của tài liệu theo `doc_uid`.", "text/markdown"),
        ("kas://vault/{slug}/annotations/{doc_uid}", "Highlight và ghi chú của tài liệu", "Đọc danh sách highlight/ghi chú gắn với tài liệu.", "application/json"),
        ("kas://vault/{slug}/note/{note_id}", "Ghi chú Second Brain kèm Backlinks", "Đọc Markdown, siêu dữ liệu Zettelkasten, liên kết đi & Backlinks.", "text/markdown"),
        ("kas://experience/context?topic={topic}&limit={limit}", "experience_context", "Ngữ cảnh bài học kinh nghiệm động theo chủ đề (Prompt-Cache Prefix-Stable, lọc OWASP ASI06 & Zero-Leak).", "application/json"),
    )]


def _open_vault_db(slug: str) -> sc.StorageDB:
    from karius_academic_system.core.context import VaultContext

    clean = str(slug or "").strip()
    if not clean or clean == "active":
        return VaultContext.active().open_db()
    if (ctx := VaultContext.get(clean)) is not None:
        return ctx.open_db()
    if (act := sc.active_vault()) and act.slug == clean:
        return sc.StorageDB()
    raise KeyError(f"Không tìm thấy kho `{clean}` cho tài nguyên MCP.")


def _read_template_resource(uri: str, slug: str, kind: str, doc_uid: str) -> Dict[str, Any]:
    with _open_vault_db(slug) as db:
        if kind == "file":
            if not (doc := db.get_document(doc_uid)):
                raise KeyError(f"Không tìm thấy tài liệu `{doc_uid}` trong kho `{slug}`.")
            mime, text = "application/json", _jdump({"vault": slug, "document": doc})
        elif kind == "content":
            doc, chunks = db.get_document(doc_uid), db.get_doc_chunks(doc_uid, limit=200)
            if not doc and not chunks:
                raise KeyError(f"Không có nội dung cho `{doc_uid}` trong kho `{slug}`.")
            parts = [f"# {(doc or {}).get('name') or doc_uid}\n"]
            for ch in chunks:
                loc = ch.get("locator") or (f"page:{ch['page_no']}" if ch.get("page_no") else f"chunk:{ch['chunk_index']}")
                parts.append(f"## [{loc}]{' - ' + ch['heading'] if ch.get('heading') else ''}\n{ch.get('text_content', '')}\n")
            mime, text = "text/markdown", "\n".join(parts).strip()
        elif kind == "note":
            from karius_academic_system.ops.knowledge_graph import KnowledgeGraphEngine

            if not (note := KnowledgeGraphEngine(db).get_note(doc_uid)):
                raise KeyError(f"Không tìm thấy ghi chú `{doc_uid}` trong kho `{slug}`.")
            bl = [f"- [[{b['title']}]] (`{b.get('relation', 'wikilink')}`): {b.get('context_snippet', '')}" for b in (note.get("backlinks") or [])]
            mime, text = "text/markdown", "\n".join([f"# {note['title']}\n", str(note.get("body_md") or "").strip(), *(["\n## Backlinks", *bl] if bl else [])]).strip()
        else:
            anns = db.list_annotations(doc_uid)
            mime, text = "application/json", _jdump({"vault": slug, "doc_uid": doc_uid, "count": len(anns), "annotations": anns})
    fenced_text, sec_meta = fence_untrusted_content(text, source=uri)
    return {"contents": [{"uri": uri, "mimeType": mime, "text": fenced_text, "security": sec_meta}]}


def _screen_json_resource(uri: str, rendered: str, *, extra_sec: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    ipi = scan_untrusted_content_ipi(rendered)
    base_sec = dict(extra_sec or {})
    if ipi.get("ipi_suspected"):
        fenced, fsec = fence_untrusted_content(rendered, source=uri)
        return {"contents": [{"uri": uri, "mimeType": "application/json", "text": fenced, "security": {**base_sec, **fsec, "fenced": True, "ipi_suspected": True}}]}
    return {"contents": [{"uri": uri, "mimeType": "application/json", "text": rendered, "security": {**base_sec, "fenced": False, "ipi_suspected": False}}]}


def _read_experience_context_resource(uri: str) -> Dict[str, Any]:
    from karius_academic_system.ops.experience_store import ExperienceStore

    qs = urllib.parse.parse_qs(urllib.parse.urlparse(uri).query)
    topic = (qs.get("topic") or [""])[0]
    try:
        raw_limit = int((qs.get("limit") or ["5"])[0])
    except (TypeError, ValueError):
        raw_limit = 5
    payload = ExperienceStore().query_experience_context(topic, limit=max(1, min(20, raw_limit)))
    rendered = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True)
    return _screen_json_resource(
        uri,
        rendered,
        extra_sec={"zero_leak": True, "owasp_asi06_filtered": True, "quarantined_blocked": int(payload.get("quarantined_blocked", 0))},
    )


def _read_mcp_resource(uri: str) -> Dict[str, Any]:
    static_tools = {"kas://vaults": "kas_list_vaults", "kas://active/stats": "kas_vault_stats", "kas://active/rag-status": "kas_doctor_report", "kas://active/knowledge-graph": "kas_brain_analytics"}
    if uri in static_tools:
        return {"contents": [{"uri": uri, "mimeType": "application/json", "text": _jdump(execute_agent_tool(static_tools[uri], {}))}]}
    if uri == "kas://active/naming-rules":
        rules, source = get_active_naming_rules()
        return {"contents": [{"uri": uri, "mimeType": "application/json", "text": _jdump({"source": source, "rules": rules.to_dict()})}]}
    if uri == "kas://active/mcp-audit":
        return _screen_json_resource(uri, _jdump({"security": get_mcp_security_status(), "recent_audit": list_mcp_audit_log(limit=25)}))
    if uri == "kas://experience/lessons":
        from karius_academic_system.ops.experience_store import ExperienceStore

        p = ExperienceStore().build_lessons_resource_payload()
        return {"contents": [{"uri": p["uri"], "mimeType": p["mimeType"], "text": p["fenced_text"], "security": p["security"]}]}
    if str(uri or "").startswith("kas://experience/context"):
        return _read_experience_context_resource(uri)
    if str(uri or "").startswith("ui://"):
        if (app_res := read_mcp_app_resource(uri)) is None:
            raise KeyError(f"Không tìm thấy tài nguyên MCP App: {uri}")
        return {"contents": [app_res]}
    if not (m := _TEMPLATE_URI_RE.match(uri or "")):
        raise KeyError(f"Không tìm thấy tài nguyên MCP: {uri}")
    return _read_template_resource(uri, m.group("slug"), m.group("kind"), m.group("doc_uid"))


def _mcp_prompts() -> List[Dict[str, Any]]:
    _a = lambda n, d, req=False: {"name": n, "description": d, "required": req}  # noqa: E731
    specs = (
        ("kas_audit_advisor", "Kiểm toán toàn kho và đề xuất chuẩn hóa tên (`vault_hygiene_swarm`).", [_a("branch", "Nhánh thư mục"), _a("workflow_mode", "single_agent | vault_hygiene_swarm")]),
        ("kas_organize_vault", "Phân tích cấu trúc, dung lượng và gợi ý preset đặt tên.", [_a("workflow_mode", "single_agent | orchestrator_workers")]),
        ("kas_study", "Study Studio: summary, matrix, mindmap hoặc flashcards có trích dẫn.", [_a("kind", "summary | matrix | mindmap | flashcards"), _a("topic", "Chủ đề", True), _a("branch", "Nhánh"), _a("count", "Số thẻ"), _a("workflow_mode", "single_agent | study_pipeline")]),
        ("kas_study_guide", "Tổng hợp hướng dẫn ôn tập (tóm tắt + mind map + flashcards).", [_a("topic", "Chủ đề", True), _a("workflow_mode", "single_agent | study_pipeline")]),
        ("kas_research_synthesis", "Hybrid RAG và lập ma trận so sánh tài liệu (`orchestrator_workers` / `review_swarm`).", [_a("question", "Câu hỏi nghiên cứu", True), _a("workflow_mode", "single_agent | orchestrator_workers | review_swarm"), _a("max_workers", "Số worker tối đa")]),
        ("kas_second_brain_synthesis", "Kiểm toán sức khỏe Second Brain, nối Orphans & tạo MOC (`graph_curator_swarm`).", [_a("topic", "Chủ đề hoặc #tag"), _a("workflow_mode", "single_agent | graph_curator_swarm")]),
    )
    return [{"name": n, "description": d, "arguments": a} for n, d, a in specs]


def _get_mcp_prompt(name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    try:
        max_w = max(1, min(8, int(arguments.get("max_workers") or 3)))
    except (TypeError, ValueError):
        max_w = 3
    mode = str(arguments.get("workflow_mode") or "").strip().lower()
    p = MULTI_AGENT_WORKFLOW_PRESETS.get(mode)
    wf = f"\n\n[Multi-Agent Workflow: {p['title']} (`{mode}`)]\n- Chuỗi giai đoạn: {' -> '.join(p['stages'])} (tối đa {max_w} worker song song).\n- Ràng buộc: {', '.join(p['guardrails'])}. Giữ `read_only`, trích dẫn `[tên_tệp | p.X]` và `<untrusted_vault_data>`." if p else ""
    br, topic, q = (str(arguments.get(k) or "").strip() for k in ("branch", "topic", "question"))
    kind, cnt, t_eff = str(arguments.get("kind") or "summary").strip().lower(), str(arguments.get("count") or "10").strip(), topic or "chủ đề chính"
    catalog = {
        "kas_audit_advisor": ("Tư vấn kiểm toán & chuẩn hóa tên KAS", f"Dùng `kas_vault_stats`, `kas_naming_rules_get` và `kas_audit` {f'trên nhánh `{br}`' if br else 'trên toàn kho'} để đề xuất lộ trình chuẩn hóa."),
        "kas_organize_vault": ("Phân tích & tối ưu tổ chức kho KAS", "Gọi `kas_list_vaults`, `kas_vault_stats` và `kas_list_folder` để đánh giá cấu trúc và gợi ý preset đặt tên."),
        "kas_study": (f"KAS Study ({kind}): {t_eff}", f"Dùng `kas_hybrid_search` và `kas_read_document_chunks` cho `{t_eff}`{f' trong `{br}`' if br else ''}, tổng hợp `{kind}` (count={cnt}) kèm trích dẫn `[tên_tệp | p.X]`."),
        "kas_study_guide": (f"Hướng dẫn ôn tập: {t_eff}", f"Dùng `kas_hybrid_search` và `kas_read_document_chunks` cho `{t_eff}` để lập tóm tắt có trích dẫn, mind map Mermaid và flashcards."),
        "kas_research_synthesis": ("Tổng hợp nghiên cứu Hybrid RAG", f"Gọi `kas_hybrid_search` với `{q}`, mở rộng bằng `kas_related_documents` và `kas_read_document_chunks`, lập ma trận so sánh nguồn kèm số trang."),
        "kas_second_brain_synthesis": ("Tối ưu mạng tri thức Second Brain KAS", f"Gọi `kas_brain_analytics` và `kas_brain_graph`{f' cho `{topic}`' if topic else ''} để nối Orphans/Ghost Topics và tạo MOC bằng `kas_brain_generate_moc`."),
    }
    if name not in catalog:
        raise KeyError(f"Không tìm thấy prompt MCP: {name}")
    desc, txt = catalog[name]
    return {"description": desc, "messages": [{"role": "user", "content": {"type": "text", "text": txt + wf}}]}


def _rpc_error(req_id: Any, code: int, message: str) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def _is_tool_call_read_only(t_name: str, t_schema: Dict[str, Any], t_args: Dict[str, Any]) -> bool:
    action = str(t_args.get("action") or "").strip().lower()
    if t_name == "kas_web_research":
        return not (action == "save_to_vault" or bool(t_args.get("save_snapshot", False)) or bool(str(t_args.get("snapshot_dir") or "").strip()))
    if t_name == "kas_vault_browse":
        return not (action == "import_zotero" and not bool(t_args.get("dry_run", True)))
    if bool((t_schema.get("annotations") or {}).get("readOnlyHint", False)):
        return True
    if t_name == "kas_experience_manage":
        return action in {"get", "list", "search", "list_drafts"} or (action == "sync" and bool(t_args.get("dry_run", True)) and not str(t_args.get("remote_uri") or "").strip())
    if t_name == "kas_brain_systematize":
        return action in {"report", "export_diagram"} or (action == "auto_link" and bool(t_args.get("dry_run", True))) or (action in {"extract_triples", "sync_obsidian"} and bool(t_args.get("dry_run", False)))
    if t_name == "kas_citations_manage":
        return action in {"list", "extract", "export_bibtex"} or (action == "resolve" and not str(t_args.get("save_for") or t_args.get("doc_uid") or "").strip())
    if t_name == "kas_collections_manage":
        return action == "list"
    return t_name in {"kas_studio_visuals", "kas_studio_translate"} and not str(t_args.get("output_path") or "").strip()


def _check_tool_policy(t_name: str, t_schema: Optional[Dict[str, Any]], t_args: Dict[str, Any], params: Dict[str, Any], eff_policy: str) -> Tuple[str, bool]:
    if t_schema is None:
        return "", False
    is_ro, is_dest = _is_tool_call_read_only(t_name, t_schema, t_args), bool((t_schema.get("annotations") or {}).get("destructiveHint", False))
    confirmed = bool(t_args.get("_kas_confirm_write") or params.get("confirmWrite"))
    if eff_policy == "read_only" and not is_ro:
        return f"Chính sách MCP `read_only` chặn thao tác ghi `{t_name}`. Hãy kích hoạt `KAS_MCP_POLICY=scoped_write`.", True
    if eff_policy == "scoped_write" and is_dest and not confirmed:
        return f"Chính sách MCP `scoped_write` yêu cầu xác nhận hai pha (`confirmWrite=true`) cho `{t_name}`.", True
    return "", not is_ro


def _run_tool_with_progress(t_name: str, clean_args: Dict[str, Any], params: Dict[str, Any], progress_sink: Optional[Callable[[Dict[str, Any]], None]], *, eff_policy: str = "read_only") -> Dict[str, Any]:
    raw_pt = (params.get("_meta") or {}).get("progressToken") if isinstance(params.get("_meta"), dict) else None
    prog_token: Optional[Union[str, int]] = raw_pt if isinstance(raw_pt, (str, int)) and not isinstance(raw_pt, bool) else None
    emitted, cb_tok, pt_tok = 0, None, None
    if prog_token is not None and progress_sink is not None:
        _ptok, _psink = prog_token, progress_sink

        def _emit_cb(prog: float, tot: Optional[float], msg: str) -> None:
            nonlocal emitted
            emitted += 1
            _psink(build_progress_notification(_ptok, prog, total=tot, message=msg))

        cb_tok, pt_tok = _MCP_PROGRESS_CALLBACK.set(_emit_cb), _MCP_PROGRESS_TOKEN.set(_ptok)
    prev_policy = getattr(_TOOL_EXEC_CTX, "mcp_policy", None)
    _TOOL_EXEC_CTX.mcp_policy = eff_policy
    try:
        out = execute_agent_tool(t_name, clean_args, enforce_vault_jail=True)
        if prog_token is not None and progress_sink is not None and emitted == 0:
            progress_sink(build_progress_notification(prog_token, 1.0, total=1.0, message=f"Completed {t_name}"))
        return out
    finally:
        _TOOL_EXEC_CTX.mcp_policy = prev_policy
        if cb_tok is not None:
            _MCP_PROGRESS_CALLBACK.reset(cb_tok)
        if pt_tok is not None:
            _MCP_PROGRESS_TOKEN.reset(pt_tok)


def _merge_nested_ipi(out: Any, sec_meta: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(out, dict):
        return sec_meta
    raw_sec = out.get("security")
    raw_chk = out.get("ipi_check")
    nested_sec: Dict[str, Any] = raw_sec if isinstance(raw_sec, dict) else {}
    nested_chk: Dict[str, Any] = raw_chk if isinstance(raw_chk, dict) else {}
    if not (nested_sec.get("ipi_suspected") or nested_chk.get("ipi_suspected")):
        return sec_meta
    pats = list(dict.fromkeys([*(sec_meta.get("matched_patterns") or []), *(nested_sec.get("matched_patterns") or []), *(nested_chk.get("matched_patterns") or [])]))
    return {**sec_meta, "ipi_suspected": True, "matched_patterns": pats}


def _handle_tools_call(params: Dict[str, Any], eff_policy: str, progress_sink: Optional[Callable[[Dict[str, Any]], None]]) -> Dict[str, Any]:
    t_name, t_args = str(params.get("name") or ""), (params["arguments"] if isinstance(params.get("arguments"), dict) else {})
    if t_name == "kas_discover_tools":
        dom = str(t_args.get("domain") or "").strip()
        dt = [t for t in get_agent_tool_schemas() if _tool_domain(str(t["name"])) == dom]
        out: Dict[str, Any] = {"ok": True, "domain": dom, "count": len(dt), "tools": dt} if dom in MCP_DOMAINS else {"ok": False, "error": f"Miền không hợp lệ `{dom}`."}
        _record_mcp_audit("tools/call", t_name, t_args, policy=eff_policy, decision="allowed")
        return {"content": [{"type": "text", "text": _jdump(out)}], "structuredContent": out, "isError": out.get("ok") is False}
    t_schema = next((t for t in get_agent_tool_schemas() if str(t["name"]) == t_name), None)
    denied_reason, is_mut = _check_tool_policy(t_name, t_schema, t_args, params, eff_policy)
    if denied_reason:
        out = {"ok": False, "policy_denied": True, "confirmation_required": True, "policy": eff_policy, "tool": t_name, "error": denied_reason}
        _record_mcp_audit("tools/call", t_name, t_args, policy=eff_policy, decision="denied", detail=denied_reason, is_mutating=is_mut)
        return {"content": [{"type": "text", "text": _jdump(out)}], "structuredContent": out, "isError": True}
    if is_mut and os.environ.get("KAS_MCP_AUDIT_STRICT") == "1":
        with sc.StorageDB() as audit_db, audit_db._lock:
            audit_db._conn.executescript(_MCP_AUDIT_SQL)
    clean_args = {k: v for k, v in t_args.items() if not str(k).startswith("_")}
    out = _run_tool_with_progress(t_name, clean_args, params, progress_sink, eff_policy=eff_policy)
    is_err, rendered, sec_meta, ipi_flag = isinstance(out, dict) and out.get("ok") is False, _jdump(out), None, False
    has_nested_ipi = isinstance(out, dict) and any(
        isinstance(sub := out.get(k), dict) and bool(sub.get("ipi_suspected")) for k in ("security", "ipi_check")
    )
    if not is_err and (t_name in _CONTENT_RETURNING_MCP_TOOLS or has_nested_ipi):
        fenced_text, raw_sec = fence_untrusted_content(rendered, source=f"kas://mcp/tool/{t_name}")
        sec_meta = _merge_nested_ipi(out, raw_sec)
        ipi_flag = bool(sec_meta.get("ipi_suspected"))
        if ipi_flag:
            rendered = fenced_text
    _record_mcp_audit("tools/call", t_name, clean_args, policy=eff_policy, decision="flagged_ipi" if ipi_flag else ("error" if is_err else "allowed"), ipi_flagged=ipi_flag, detail=",".join(sec_meta.get("matched_patterns") or []) if (ipi_flag and sec_meta) else "", is_mutating=is_mut)
    res: Dict[str, Any] = {"content": [{"type": "text", "text": rendered}], "structuredContent": out, "isError": is_err}
    return {**res, "security": sec_meta} if sec_meta is not None else res


def _dispatch_mcp_method(method: str, params: Dict[str, Any], *, eff_policy: str, eff_mode: str, active_domains: Optional[Sequence[str]], progress_sink: Optional[Callable[[Dict[str, Any]], None]], session: Optional[McpProtocolSession] = None, transport: str = "stdio") -> Tuple[bool, Optional[Dict[str, Any]]]:
    if method == "initialize":
        client_caps = parse_client_capabilities(params, transport=transport)
        if session is not None:
            session.update_capabilities(client_caps)
        return True, {"protocolVersion": negotiate_protocol_version(params.get("protocolVersion")), "supportedProtocolVersions": list(SUPPORTED_PROTOCOL_VERSIONS), "capabilities": {"tools": {"listChanged": True}, "resources": {"subscribe": False, "listChanged": False}, "prompts": {"listChanged": False}}, "clientCapabilities": client_caps.to_dict(), "serverInfo": {"name": MCP_DEFAULT_SERVER_NAME, "title": APP_NAME, "version": __version__}, "securityPolicy": {"policy": eff_policy, "discoveryMode": eff_mode, "contentFencing": True, "ipiScanner": True, "auditLog": True, "samplingNegotiated": client_caps.sampling and transport != "http", "elicitationNegotiated": client_caps.elicitation and transport != "http"}}
    if method in {"notifications/initialized", "notifications/cancelled"}:
        return True, None
    if method == "ping":
        return True, {}
    if method == "tools/list":
        doms = params["domains"] if isinstance(params.get("domains"), list) else active_domains
        return True, ({"tools": get_progressive_bootstrap_tools(active_domains=doms), "discoveryMode": "progressive"} if eff_mode == "progressive" else {"tools": get_agent_tool_schemas()})
    if method == "tools/call":
        return True, _handle_tools_call(params, eff_policy, progress_sink)
    if method == "resources/list":
        return True, {"resources": _mcp_resources()}
    if method == "resources/templates/list":
        return True, {"resourceTemplates": _mcp_resource_templates()}
    if method == "resources/read":
        uri = str(params.get("uri") or "")
        result = _read_mcp_resource(uri)
        ipi_f = any(bool((it.get("security") or {}).get("ipi_suspected")) for it in (result.get("contents") or []) if isinstance(it, dict))
        _record_mcp_audit("resources/read", uri, {"uri": uri}, policy=eff_policy, decision="flagged_ipi" if ipi_f else "allowed", ipi_flagged=ipi_f)
        return True, result
    if method == "prompts/list":
        return True, {"prompts": _mcp_prompts()}
    if method == "prompts/get":
        return True, _get_mcp_prompt(str(params.get("name") or ""), params["arguments"] if isinstance(params.get("arguments"), dict) else {})
    return False, None


def handle_mcp_jsonrpc(request: Dict[str, Any], *, policy: Optional[str] = None, discovery_mode: Optional[str] = None, active_domains: Optional[Sequence[str]] = None, default_policy: str = "full_local", progress_sink: Optional[Callable[[Dict[str, Any]], None]] = None, session: Optional[McpProtocolSession] = None, transport: str = "stdio") -> Optional[Dict[str, Any]]:
    if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
        return _rpc_error(None, -32600, "Invalid Request: expected JSON-RPC 2.0 object")
    method, params = str(request.get("method") or ""), (request["params"] if isinstance(request.get("params"), dict) else {})
    req_id, is_notif = request.get("id"), "id" not in request
    eff_policy, eff_mode = _resolve_mcp_policy(policy, default_policy=default_policy), _resolve_discovery_mode(discovery_mode or (str(params["mode"]) if params.get("mode") else None))
    eff_tr = session.transport if session is not None else transport
    try:
        handled, result = _dispatch_mcp_method(method, params, eff_policy=eff_policy, eff_mode=eff_mode, active_domains=active_domains, progress_sink=progress_sink, session=session, transport=eff_tr)
        if not handled:
            return None if is_notif else _rpc_error(req_id, -32601, f"Method not found: {method}")
        return None if (result is None or is_notif) else {"jsonrpc": "2.0", "id": req_id, "result": result}
    except KeyError as exc:
        return None if is_notif else _rpc_error(req_id, -32602, str(exc))
    except Exception as exc:
        return None if is_notif else _rpc_error(req_id, -32603, f"Internal error: {exc}")


def handle_mcp_http(payload: Any, protocol_header: str = "", *, policy: Optional[str] = None, discovery_mode: Optional[str] = None) -> Tuple[int, Any, Dict[str, str]]:
    proto, eff_policy = negotiate_protocol_version(protocol_header), _resolve_mcp_policy(policy, default_policy="read_only")
    headers = {"MCP-Protocol-Version": proto, "X-KAS-MCP-Policy": eff_policy}
    if isinstance(payload, list):
        if not payload:
            return 400, _rpc_error(None, -32600, "Invalid Request: empty JSON-RPC batch"), headers
        resps = [r for it in payload if (r := handle_mcp_jsonrpc(it, policy=eff_policy, discovery_mode=discovery_mode, default_policy="read_only", transport="http")) is not None]
        return (200, resps, headers) if resps else (204, None, headers)
    if isinstance(payload, dict):
        if (resp := handle_mcp_jsonrpc(payload, policy=eff_policy, discovery_mode=discovery_mode, default_policy="read_only", transport="http")) is None:
            return 204, None, headers
        if isinstance(resp.get("result"), dict) and resp["result"].get("protocolVersion"):
            headers["MCP-Protocol-Version"] = str(resp["result"]["protocolVersion"])
        return 200, resp, headers
    return 400, _rpc_error(None, -32600, "Invalid Request: expected JSON object or array"), headers


def verify_mcp_connection(transport: str = "stdio", http_port: int = 8765, timeout: float = 3.0) -> Dict[str, Any]:
    if (tr := str(transport or "stdio").strip().lower()) not in {"stdio", "http", "both"}:
        return {"ok": False, "detail": f"Transport kiểm tra không hỗ trợ: `{tr}`."}
    t0, checks, all_ok = time.perf_counter(), {}, True
    if tr in {"stdio", "both"}:
        s0 = time.perf_counter()
        try:
            _rpc = lambda mid, m, p=None: (handle_mcp_jsonrpc({"jsonrpc": "2.0", "id": mid, "method": m, **({"params": p} if p is not None else {})}) or {}).get("result") or {}  # noqa: E731
            proto = str(_rpc(1, "initialize", {"protocolVersion": MCP_PROTOCOL_VERSION, "clientInfo": {"name": "antigravity-doctor", "version": "1.0"}}).get("protocolVersion", ""))
            tools_cnt, call_ok = len(_rpc(2, "tools/list").get("tools") or []), not bool(_rpc(6, "tools/call", {"name": "kas_list_vaults", "arguments": {}}).get("isError", True))
            s_ok = proto == MCP_PROTOCOL_VERSION and tools_cnt > 0 and call_ok
            checks["stdio"] = {"ok": s_ok, "protocol_version": proto, "tools_count": tools_cnt, "resources_count": len(_rpc(3, "resources/list").get("resources") or []), "templates_count": len(_rpc(4, "resources/templates/list").get("resourceTemplates") or []), "prompts_count": len(_rpc(5, "prompts/list").get("prompts") or []), "sample_tool_ok": call_ok, "latency_ms": round((time.perf_counter() - s0) * 1000, 2)}
            all_ok = all_ok and s_ok
        except Exception as exc:
            all_ok, checks["stdio"] = False, {"ok": False, "error": str(exc), "latency_ms": round((time.perf_counter() - s0) * 1000, 2)}
    if tr in {"http", "both"}:
        h0, ep = time.perf_counter(), f"http://127.0.0.1:{int(http_port)}/mcp"
        try:
            with urllib.request.urlopen(ep, timeout=timeout) as rg:
                info_j = json.loads(rg.read().decode("utf-8"))
            req = urllib.request.Request(ep, data=json.dumps({"jsonrpc": "2.0", "id": 10, "method": "initialize", "params": {"protocolVersion": MCP_PROTOCOL_VERSION}}).encode("utf-8"), headers={"Content-Type": "application/json", "MCP-Protocol-Version": MCP_PROTOCOL_VERSION}, method="POST")
            with urllib.request.urlopen(req, timeout=timeout) as rp:
                rpc_j, hdr_p = json.loads(rp.read().decode("utf-8")), rp.headers.get("MCP-Protocol-Version", "")
            proto = ((rpc_j or {}).get("result") or {}).get("protocolVersion", "")
            checks["http"] = {"ok": proto == MCP_PROTOCOL_VERSION, "endpoint": ep, "protocol_version": proto or info_j.get("protocolVersion", ""), "header_protocol_version": hdr_p, "server_version": info_j.get("version", ""), "latency_ms": round((time.perf_counter() - h0) * 1000, 2)}
            all_ok = all_ok and (proto == MCP_PROTOCOL_VERSION)
        except Exception as exc:
            all_ok, checks["http"] = False, {"ok": False, "endpoint": ep, "error": str(exc), "latency_ms": round((time.perf_counter() - h0) * 1000, 2)}
    return {"ok": all_ok, "transport": tr, "protocol_version": MCP_PROTOCOL_VERSION, "latency_ms": round((time.perf_counter() - t0) * 1000, 2), "checks": checks}


def _read_stdio_frame(stdin: Any) -> Optional[Tuple[bytes, bool]]:
    while (line := stdin.readline(MAX_STDIO_LINE_BYTES)):
        if not (stripped := line.strip()):
            continue
        if stripped.lower().startswith(b"content-length:"):
            try:
                length = int(stripped.split(b":", 1)[1].strip())
            except ValueError:
                continue
            while (hdr := stdin.readline(MAX_STDIO_LINE_BYTES)) and hdr not in (b"\r\n", b"\n"):
                pass
            if length <= 0:
                continue
            if length > MAX_STDIO_FRAME_BYTES:
                return None
            return stdin.read(length), True
        if len(line) >= MAX_STDIO_LINE_BYTES and not line.endswith(b"\n"):
            while (rest := stdin.readline(MAX_STDIO_LINE_BYTES)) and not rest.endswith(b"\n"):
                pass
            continue
        return stripped, False
    return None


def serve_mcp_stdio(*, policy: Optional[str] = None, discovery_mode: Optional[str] = None, enable_sampling: bool = True, enable_elicitation: bool = True) -> int:
    stdin, stdout, lock = sys.stdin.buffer, sys.stdout.buffer, threading.Lock()
    sess_policy, sess_mode = _resolve_mcp_policy(policy, default_policy="read_only"), _resolve_discovery_mode(discovery_mode)
    proto_session = McpProtocolSession(transport="stdio", enable_sampling=enable_sampling, enable_elicitation=enable_elicitation)
    unlocked: List[str] = []

    def _write(msg: Dict[str, Any], framed: bool) -> None:
        raw = json.dumps(msg, ensure_ascii=False).encode("utf-8")
        with lock:
            stdout.write((f"Content-Length: {len(raw)}\r\n\r\n".encode("ascii") + raw) if framed else (raw + b"\n"))
            stdout.flush()

    while (frame := _read_stdio_frame(stdin)) is not None:
        body, framed = frame
        try:
            req = json.loads(body.decode("utf-8"))
        except Exception as exc:
            _write(_rpc_error(None, -32700, f"Parse error: {exc}"), framed=framed)
            continue

        def _emit_prog(notif: Dict[str, Any], _f: bool = framed) -> None:
            _write(notif, framed=_f)

        if (resp := handle_mcp_jsonrpc(req, policy=sess_policy, discovery_mode=sess_mode, active_domains=unlocked, default_policy="read_only", progress_sink=_emit_prog, session=proto_session, transport="stdio")) is not None:
            if isinstance(res_obj := resp.get("result"), dict):
                if (isinstance(res_obj.get("security"), dict) and res_obj["security"].get("ipi_suspected")) or any(isinstance(it, dict) and (it.get("security") or {}).get("ipi_suspected") for it in (res_obj.get("contents") or [])):
                    sess_policy = "read_only"
                sc_obj = res_obj.get("structuredContent")
                if isinstance(sc_obj, dict) and sc_obj.get("ok") and sc_obj.get("domain") in MCP_DOMAINS and str(sc_obj["domain"]) not in unlocked:
                    unlocked.append(str(sc_obj["domain"]))
            _write(resp, framed=framed)
    return 0


def _build_mcp_cli_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Máy chủ MCP 2026-07-28 cho KAS.")
    sub = ap.add_subparsers(dest="sub", required=True)
    specs: Dict[str, List[Tuple[str, Dict[str, Any]]]] = {
        "serve": [("--policy", {"choices": list(MCP_CAPABILITY_POLICIES), "default": None}), ("--progressive", {"action": "store_true"}), ("--discovery", {"choices": ["flat", "progressive"], "default": None})],
        "config": [("--client", {"choices": ["generic", "claude", "cursor", "antigravity", "antigravity-http", "http"], "default": "antigravity"}), ("--transport", {"choices": ["auto", "stdio", "http"], "default": "auto"}), ("--port", {"type": int, "default": 8765}), ("--vault", {"default": ""})],
        "install": [("--client", {"choices": ["antigravity", "antigravity_legacy", "antigravity-http", "cursor", "claude"], "default": "antigravity"}), ("--transport", {"choices": ["stdio", "http"], "default": "stdio"}), ("--port", {"type": int, "default": 8765}), ("--vault", {"default": ""}), ("--path", {"default": ""}), *((fl, {"action": "store_true"}) for fl in ("--all-antigravity", "--no-sync-legacy", "--no-backup", "--dry-run", "--json"))],
        "uninstall": [("--client", {"choices": ["antigravity", "antigravity_legacy", "cursor", "claude"], "default": "antigravity"}), ("--path", {"default": ""}), *((fl, {"action": "store_true"}) for fl in ("--no-backup", "--dry-run", "--json"))],
        "status": [("--port", {"type": int, "default": 8765}), ("--json", {"action": "store_true"})],
        "doctor": [("--transport", {"choices": ["stdio", "http", "both"], "default": "stdio"}), ("--port", {"type": int, "default": 8765}), ("--json", {"action": "store_true"})],
        "tools": [], "templates": [],
        "audit": [("--limit", {"type": int, "default": 50}), ("--decision", {"default": ""}), ("--ipi-only", {"action": "store_true"}), ("--method", {"default": ""}), ("--json", {"action": "store_true"})],
        "security": [("--json", {"action": "store_true"})],
    }
    for cmd, opts in specs.items():
        p = sub.add_parser(cmd)
        for flag, kw in opts:
            p.add_argument(flag, **kw)
    return ap


def _emit_cli(data: Dict[str, Any], as_json: bool, msg: str) -> int:
    print(_jdump(data)) if as_json else sc.log(msg)
    return 0 if data.get("ok", True) else 1


def main(argv: Optional[List[str]] = None) -> int:
    args = _build_mcp_cli_parser().parse_args(argv)
    if args.sub == "serve":
        eff_disc = "progressive" if (args.progressive or args.discovery == "progressive") else (args.discovery or None)
        return serve_mcp_stdio(policy=args.policy, discovery_mode=eff_disc)
    if args.sub == "config":
        print(_jdump(generate_mcp_client_config(client=args.client, http_port=args.port, transport=args.transport, vault=args.vault)))
        return 0
    if args.sub == "install":
        res = install_mcp_client(client=args.client, transport=args.transport, http_port=args.port, vault=args.vault, config_path=args.path or None, sync_legacy=not args.no_sync_legacy, force_legacy=bool(args.all_antigravity), backup=not args.no_backup, dry_run=bool(args.dry_run))
        return _emit_cli(res, args.json, f"[{'OK' if res.get('ok') else 'LỖI'}] {res.get('written_paths') or res.get('detail', '')}")
    if args.sub == "uninstall":
        res = uninstall_mcp_client(client=args.client, config_path=args.path or None, backup=not args.no_backup, dry_run=bool(args.dry_run))
        return _emit_cli(res, args.json, f"[{'OK' if res.get('ok') else 'LỖI'}] {res.get('removed_paths') or res.get('detail', '')}")
    if args.sub == "status":
        st = get_mcp_client_status(http_port=args.port)
        return _emit_cli(st, args.json, f"KAS MCP {st['protocol_version']} | {st['tools_count']} tools | Antigravity={st['antigravity_connected']}")
    if args.sub == "doctor":
        rep = verify_mcp_connection(transport=args.transport, http_port=args.port)
        return _emit_cli(rep, args.json, f"KAS MCP Doctor ({rep['transport']}): {'PASS' if rep['ok'] else 'FAIL'} ({rep['latency_ms']} ms)")
    if args.sub in {"tools", "templates"}:
        for row in ([f"- [{'RO' if (t.get('annotations') or {}).get('readOnlyHint') else 'RW'}] {t['name']:28s} -- {t['description']}" for t in get_agent_tool_schemas()] if args.sub == "tools" else [f"- {tpl['uriTemplate']:42s} -- {tpl['description']}" for tpl in _mcp_resource_templates()]):
            sc.log(row)
        return 0
    res = list_mcp_audit_log(limit=args.limit, decision=args.decision, ipi_only=args.ipi_only, method=args.method) if args.sub == "audit" else get_mcp_security_status()
    return _emit_cli(res, args.json, f"MCP Audit Log: {res['total']} entries (denied={res['denied_count']}, ipi={res['ipi_flagged_count']})" if args.sub == "audit" else f"MCP Security ({res['protocol_version']}): policy={res['active_http_policy']}, discovery={res['discovery_mode']}")


__all__ = [
    "JOB_STATUSES", "JobCancelledError", "JobContext", "MAX_STDIO_FRAME_BYTES", "MAX_STDIO_LINE_BYTES",
    "MCP_CAPABILITY_POLICIES", "MCP_DEFAULT_SERVER_NAME", "MCP_DOMAINS", "MCP_PROTOCOL_VERSION",
    "MULTI_AGENT_WORKFLOW_PRESETS", "McpClientCapabilities", "McpProtocolSession", "ResumableLocalJobRunner",
    "SUPPORTED_PROTOCOL_VERSIONS", "_IPI_INVISIBLE_RE", "_IPI_PATTERNS", "_JOB_ID_RE", "_MCP_AUDIT_SQL",
    "_MCP_PROGRESS_CALLBACK", "_MCP_PROGRESS_TOKEN", "_PROGRESSIVE_BOOTSTRAP_NAMES", "_ProgressFn",
    "_is_mutating_mcp_target", "_record_mcp_audit", "_resolve_discovery_mode", "_resolve_mcp_policy",
    "_tool_domain", "_utc_iso_now", "build_elicitation_request", "build_progress_notification",
    "build_sampling_request", "classify_mcp_tool_domain", "emit_mcp_progress", "fence_untrusted_content",
    "generate_mcp_client_config", "get_active_progress_token", "get_job_runner", "get_mcp_client_paths",
    "get_mcp_client_status", "get_mcp_security_status", "get_progressive_bootstrap_tools",
    "handle_mcp_http", "handle_mcp_jsonrpc", "install_mcp_client", "invoke_client_elicitation",
    "invoke_client_sampling", "list_mcp_audit_log", "main", "negotiate_protocol_version",
    "parse_client_capabilities", "scan_untrusted_content_ipi", "serve_mcp_stdio",
    "uninstall_mcp_client", "verify_mcp_connection",
]
