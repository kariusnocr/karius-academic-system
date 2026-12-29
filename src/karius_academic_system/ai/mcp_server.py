"""Máy chủ Model Context Protocol (MCP `2026-07-28` / `2025-11-25` / `2024-11-05` — JSON-RPC 2.0) thuần Python cho KAS."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple, Union

from karius_academic_system import APP_NAME, __version__
from karius_academic_system import core as sc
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
from karius_academic_system.ai.mcp_security import (
    _IPI_INVISIBLE_RE,
    _IPI_PATTERNS,
    classify_mcp_tool_domain,
    fence_untrusted_content,
    scan_untrusted_content_ipi,
)
from karius_academic_system.ai.tools import TOOL_DOMAINS, execute_agent_tool, get_agent_tool_schemas
from karius_academic_system.core.naming_rules import get_active_naming_rules

MCP_PROTOCOL_VERSION = "2026-07-28"
SUPPORTED_PROTOCOL_VERSIONS = ("2026-07-28", "2025-11-25", "2024-11-05")
MCP_DEFAULT_SERVER_NAME = "karius-academic-system"
MCP_CAPABILITY_POLICIES = ("read_only", "scoped_write", "full_local")
MCP_DOMAINS = ("core_vault_rag", "second_brain", "digitizer_studio", "file_studio", "naming_v8", "experience")
_PROGRESSIVE_BOOTSTRAP_NAMES = ("kas_list_vaults", "kas_hybrid_search", "kas_vault_stats")
MULTI_AGENT_WORKFLOW_PRESETS: Dict[str, Dict[str, Any]] = {
    "orchestrator_workers": {"title": "Orchestrator-Workers Parallel Synthesis", "stages": ["planner", "parallel_retrieval_workers", "citation_verifier", "matrix_synthesizer"], "guardrails": ["read_only_workers", "untrusted_vault_fencing", "page_level_citations"]},
    "review_swarm": {"title": "Adversarial Citation & Contradiction Review Swarm", "stages": ["evidence_collector", "contradiction_checker", "coverage_auditor", "final_editor"], "guardrails": ["zero_hallucination", "provenance_lock"]},
    "vault_hygiene_swarm": {"title": "Parallel Vault Hygiene & Naming Audit Swarm", "stages": ["branch_scanner", "rule_validator", "dry_run_planner", "safety_reviewer"], "guardrails": ["dry_run_first", "reversible_rename_manifest"]},
    "study_pipeline": {"title": "Multi-Stage Study Studio Pipeline", "stages": ["source_retriever", "concept_extractor", "citation_fact_checker", "artifact_builder"], "guardrails": ["strict_grounding", "no_outside_extrapolation"]},
    "graph_curator_swarm": {"title": "Second Brain Knowledge Graph Curator Swarm", "stages": ["orphan_detector", "semantic_linker", "contradiction_scanner", "moc_publisher"], "guardrails": ["typed_relations_only", "bidirectional_backlinks"]},
}
_CONTENT_RETURNING_MCP_TOOLS = frozenset({"kas_read_document_chunks", "kas_file_read", "kas_hybrid_search", "kas_search", "kas_vault_browse", "kas_brain_graphrag", "kas_brain_node_context", "kas_annotations_manage", "kas_experience_manage"})
_TEMPLATE_URI_RE = re.compile(r"^kas://vault/(?P<slug>[^/]+)/(?P<kind>file|content|annotations|note)/(?P<doc_uid>.+)$")
_MCP_AUDIT_SQL = (
    "CREATE TABLE IF NOT EXISTS mcp_audit_log (audit_id INTEGER PRIMARY KEY AUTOINCREMENT, ts_utc TEXT NOT NULL, "
    "method TEXT NOT NULL, target TEXT NOT NULL, args_sha256 TEXT NOT NULL DEFAULT '', policy TEXT NOT NULL DEFAULT '', "
    "decision TEXT NOT NULL DEFAULT 'allowed', ipi_flagged INTEGER NOT NULL DEFAULT 0, detail TEXT NOT NULL DEFAULT '');"
    "CREATE INDEX IF NOT EXISTS idx_mcp_audit_ts ON mcp_audit_log(ts_utc DESC);"
)


def _jdump(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2)


def _tool_domain(tool_name: str) -> str:
    return next((dom for dom, specs in TOOL_DOMAINS.items() if any(str(t.get("name") or "") == tool_name for t in specs)), classify_mcp_tool_domain(tool_name))


def get_progressive_bootstrap_tools(active_domains: Optional[Sequence[str]] = None) -> List[Dict[str, Any]]:
    all_schemas = get_agent_tool_schemas()
    by_name = {str(t["name"]): t for t in all_schemas}
    meta: Dict[str, Any] = {
        "name": "kas_discover_tools",
        "description": f"Khám phá và nạp động nhóm công cụ KAS theo miền ({', '.join(MCP_DOMAINS)}).",
        "inputSchema": {"type": "object", "properties": {"domain": {"type": "string", "enum": list(MCP_DOMAINS)}, "intent": {"type": "string"}}, "required": ["domain"]},
        "annotations": {"title": "Khám phá công cụ theo miền", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    }
    selected: List[Dict[str, Any]] = [meta, *(by_name[b] for b in _PROGRESSIVE_BOOTSTRAP_NAMES if b in by_name)]
    seen: Set[str] = {str(t["name"]) for t in selected}
    if wanted := {str(d).strip() for d in (active_domains or []) if str(d).strip() in MCP_DOMAINS}:
        selected.extend(t for t in all_schemas if str(t["name"]) not in seen and _tool_domain(str(t["name"])) in wanted)
    return selected


def _resolve_mcp_policy(policy: Optional[str], *, default_policy: str = "full_local") -> str:
    raw = str(policy or os.environ.get("KAS_MCP_POLICY") or default_policy).strip().lower()
    return raw if raw in MCP_CAPABILITY_POLICIES else default_policy


def _resolve_discovery_mode(mode: Optional[str]) -> str:
    return "progressive" if str(mode or os.environ.get("KAS_MCP_DISCOVERY_MODE") or "flat").strip().lower() == "progressive" else "flat"


def _is_mutating_mcp_target(method: str, target: str) -> bool:
    if method != "tools/call" or not target or target == "kas_discover_tools":
        return False
    return next((not bool((ts.get("annotations") or {}).get("readOnlyHint", False)) for ts in get_agent_tool_schemas() if str(ts.get("name") or "") == target), False)


def _record_mcp_audit(method: str, target: str, args_obj: Any, *, policy: str, decision: str, ipi_flagged: bool = False, detail: str = "", is_mutating: Optional[bool] = None) -> None:
    mutating = _is_mutating_mcp_target(method, target) if is_mutating is None else bool(is_mutating)
    try:
        digest = hashlib.sha256(json.dumps(args_obj, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:24]
        with sc.StorageDB() as db, db._lock:
            db._conn.executescript(_MCP_AUDIT_SQL)
            db._conn.execute("INSERT INTO mcp_audit_log(ts_utc, method, target, args_sha256, policy, decision, ipi_flagged, detail) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (sc.now_utc_iso(), method, target[:240], digest, policy, decision, int(bool(ipi_flagged)), detail[:400]))
            db._conn.commit()
    except Exception as exc:
        print(f"[kas-mcp-audit] Warning: audit write failed for {method}:{target}: {exc}", file=sys.stderr)
        if os.environ.get("KAS_MCP_AUDIT_STRICT") == "1" and decision == "allowed" and mutating:
            raise


def list_mcp_audit_log(*, limit: int = 100, decision: str = "", ipi_only: bool = False, method: str = "", db: Optional[Any] = None) -> Dict[str, Any]:
    owns, conn_db = db is None, db if db is not None else sc.StorageDB()
    try:
        clauses, params = ["1=1"], []
        for cond, val in (("decision = ?", decision.strip()), ("method = ?", method.strip())):
            if val:
                clauses.append(cond)
                params.append(val)
        if ipi_only:
            clauses.append("ipi_flagged = 1")
        sql = f"SELECT audit_id, ts_utc, method, target, args_sha256, policy, decision, ipi_flagged, detail FROM mcp_audit_log WHERE {' AND '.join(clauses)} ORDER BY audit_id DESC LIMIT ?"
        with conn_db._lock:
            conn_db._conn.executescript(_MCP_AUDIT_SQL)
            rows = conn_db._conn.execute(sql, [*params, max(1, min(1000, int(limit or 100)))]).fetchall()
            tot, den, ipi = (int(conn_db._conn.execute(q).fetchone()[0] or 0) for q in ("SELECT COUNT(*) FROM mcp_audit_log", "SELECT COUNT(*) FROM mcp_audit_log WHERE decision = 'denied'", "SELECT COUNT(*) FROM mcp_audit_log WHERE ipi_flagged = 1"))
        return {"ok": True, "total": tot, "denied_count": den, "ipi_flagged_count": ipi, "count": len(rows), "entries": [dict(r) for r in rows]}
    finally:
        if owns:
            conn_db.close()


def get_mcp_security_status(*, policy: Optional[str] = None, discovery_mode: Optional[str] = None, db: Optional[Any] = None) -> Dict[str, Any]:
    full_t, boot_t = get_agent_tool_schemas(), get_progressive_bootstrap_tools()
    full_c, boot_c, aud = len(json.dumps(full_t, ensure_ascii=False)), len(json.dumps(boot_t, ensure_ascii=False)), list_mcp_audit_log(limit=10, db=db)
    return {
        "ok": True, "protocol_version": MCP_PROTOCOL_VERSION, "active_http_policy": _resolve_mcp_policy(policy, default_policy="read_only"),
        "supported_policies": list(MCP_CAPABILITY_POLICIES), "discovery_mode": _resolve_discovery_mode(discovery_mode),
        "supported_discovery_modes": ["flat", "progressive"], "domains": list(MCP_DOMAINS),
        "full_tool_count": len(full_t), "bootstrap_tool_count": len(boot_t),
        "progressive_token_reduction_pct": round(100.0 * (1.0 - (boot_c / max(1, full_c))), 2),
        "content_fencing_enabled": True, "ipi_scanner_enabled": True,
        "audit": {"total": aud["total"], "denied_count": aud["denied_count"], "ipi_flagged_count": aud["ipi_flagged_count"]},
    }


def negotiate_protocol_version(requested: Optional[str]) -> str:
    return req if (req := str(requested or "").strip()) in SUPPORTED_PROTOCOL_VERSIONS else MCP_PROTOCOL_VERSION


def _mcp_resources() -> List[Dict[str, Any]]:
    return [{"uri": u, "name": n, "description": d, "mimeType": m} for u, n, d, m in (
        ("kas://vaults", "Danh sách kho dữ liệu KAS", "Sổ đăng ký các kho cục bộ và Google Drive đang kết nối trong KAS.", "application/json"),
        ("kas://active/stats", "Thống kê kho đang hoạt động", "Tổng thư mục, tệp tin, dung lượng và phân bố định dạng.", "application/json"),
        ("kas://active/naming-rules", "Quy tắc đặt tên đang áp dụng", "Bộ quy tắc đặt tên hoặc preset đang áp dụng cho kho hiện hành.", "application/json"),
        ("kas://active/rag-status", "Trạng thái Hybrid RAG & Động cơ", "Thống kê tài liệu/phân đoạn/vector trong SQLite và trạng thái động cơ.", "application/json"),
        ("kas://active/knowledge-graph", "Mạng lưới Tri thức Second Brain", "Phân tích sức khỏe Second Brain, PageRank Hubs, Orphans & Cụm tri thức.", "application/json"),
        ("kas://active/mcp-audit", "Nhật ký kiểm toán & bảo mật MCP", "Trạng thái phòng thủ 3 lớp MCP và 25 sự kiện kiểm toán gần nhất.", "application/json"),
        ("kas://experience/lessons", "Kho Kinh nghiệm Tích lũy KAS (Zero-Leak Lessons)", "Bài học kinh nghiệm & sổ tay vận hành đã kiểm duyệt Zero-Leak và bọc an toàn.", "text/markdown"),
    )]


def _mcp_resource_templates() -> List[Dict[str, Any]]:
    return [{"uriTemplate": u, "name": n, "description": d, "mimeType": m} for u, n, d, m in (
        ("kas://vault/{slug}/file/{doc_uid}", "Siêu dữ liệu tài liệu theo doc_uid", "Đọc thông tin tài liệu theo mã kho và `doc_uid`.", "application/json"),
        ("kas://vault/{slug}/content/{doc_uid}", "Nội dung văn bản trích xuất của tài liệu", "Đọc toàn văn các phân đoạn của tài liệu theo `doc_uid`.", "text/markdown"),
        ("kas://vault/{slug}/annotations/{doc_uid}", "Highlight và ghi chú của tài liệu", "Đọc danh sách highlight/ghi chú gắn với tài liệu.", "application/json"),
        ("kas://vault/{slug}/note/{note_id}", "Ghi chú Second Brain kèm Backlinks", "Đọc Markdown, siêu dữ liệu Zettelkasten, liên kết đi & Backlinks.", "text/markdown"),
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
            return {"contents": [{"uri": uri, "mimeType": "application/json", "text": _jdump({"vault": slug, "document": doc})}]}
        if kind == "content":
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


def _read_mcp_resource(uri: str) -> Dict[str, Any]:
    static_tools = {"kas://vaults": "kas_list_vaults", "kas://active/stats": "kas_vault_stats", "kas://active/rag-status": "kas_doctor_report", "kas://active/knowledge-graph": "kas_brain_analytics"}
    if uri in static_tools:
        return {"contents": [{"uri": uri, "mimeType": "application/json", "text": _jdump(execute_agent_tool(static_tools[uri], {}))}]}
    if uri == "kas://active/naming-rules":
        rules, source = get_active_naming_rules()
        return {"contents": [{"uri": uri, "mimeType": "application/json", "text": _jdump({"source": source, "rules": rules.to_dict()})}]}
    if uri == "kas://active/mcp-audit":
        return {"contents": [{"uri": uri, "mimeType": "application/json", "text": _jdump({"security": get_mcp_security_status(), "recent_audit": list_mcp_audit_log(limit=25)})}]}
    if uri == "kas://experience/lessons":
        from karius_academic_system.ops.experience_store import ExperienceStore

        p = ExperienceStore().build_lessons_resource_payload()
        return {"contents": [{"uri": p["uri"], "mimeType": p["mimeType"], "text": p["fenced_text"], "security": p["security"]}]}
    if not (m := _TEMPLATE_URI_RE.match(uri or "")):
        raise KeyError(f"Không tìm thấy tài nguyên MCP: {uri}")
    return _read_template_resource(uri, m.group("slug"), m.group("kind"), m.group("doc_uid"))


def _mcp_prompts() -> List[Dict[str, Any]]:
    _a = lambda n, d, req=False: {"name": n, "description": d, "required": req}  # noqa: E731
    return [
        {"name": "kas_audit_advisor", "description": "Kiểm toán toàn kho và đề xuất chuẩn hóa tên (`vault_hygiene_swarm`).", "arguments": [_a("branch", "Nhánh thư mục"), _a("workflow_mode", "single_agent | vault_hygiene_swarm")]},
        {"name": "kas_organize_vault", "description": "Phân tích cấu trúc, dung lượng và gợi ý preset đặt tên.", "arguments": [_a("workflow_mode", "single_agent | orchestrator_workers")]},
        {"name": "kas_study", "description": "Study Studio: summary, matrix, mindmap hoặc flashcards có trích dẫn.", "arguments": [_a("kind", "summary | matrix | mindmap | flashcards"), _a("topic", "Chủ đề", True), _a("branch", "Nhánh"), _a("count", "Số thẻ"), _a("workflow_mode", "single_agent | study_pipeline")]},
        {"name": "kas_study_guide", "description": "Tổng hợp hướng dẫn ôn tập (tóm tắt + mind map + flashcards).", "arguments": [_a("topic", "Chủ đề", True), _a("workflow_mode", "single_agent | study_pipeline")]},
        {"name": "kas_research_synthesis", "description": "Hybrid RAG và lập ma trận so sánh tài liệu (`orchestrator_workers` / `review_swarm`).", "arguments": [_a("question", "Câu hỏi nghiên cứu", True), _a("workflow_mode", "single_agent | orchestrator_workers | review_swarm"), _a("max_workers", "Số worker tối đa")]},
        {"name": "kas_second_brain_synthesis", "description": "Kiểm toán sức khỏe Second Brain, nối Orphans & tạo MOC (`graph_curator_swarm`).", "arguments": [_a("topic", "Chủ đề hoặc #tag"), _a("workflow_mode", "single_agent | graph_curator_swarm")]},
    ]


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
    if bool((t_schema.get("annotations") or {}).get("readOnlyHint", False)):
        return True
    action = str(t_args.get("action") or "").strip().lower()
    if t_name == "kas_experience_manage":
        return action in {"get", "list", "search"} or (action == "sync" and bool(t_args.get("dry_run", True)))
    if t_name == "kas_brain_systematize":
        return action in {"report", "export_diagram"} or (action == "auto_link" and bool(t_args.get("dry_run", True)))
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


def _run_tool_with_progress(t_name: str, clean_args: Dict[str, Any], params: Dict[str, Any], progress_sink: Optional[Callable[[Dict[str, Any]], None]]) -> Dict[str, Any]:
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
    try:
        out = execute_agent_tool(t_name, clean_args, enforce_vault_jail=True)
        if prog_token is not None and progress_sink is not None and emitted == 0:
            progress_sink(build_progress_notification(prog_token, 1.0, total=1.0, message=f"Completed {t_name}"))
        return out
    finally:
        if cb_tok is not None:
            _MCP_PROGRESS_CALLBACK.reset(cb_tok)
        if pt_tok is not None:
            _MCP_PROGRESS_TOKEN.reset(pt_tok)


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
    clean_args = {k: v for k, v in t_args.items() if k != "_kas_confirm_write"}
    out = _run_tool_with_progress(t_name, clean_args, params, progress_sink)
    is_err, rendered, sec_meta, ipi_flag = isinstance(out, dict) and out.get("ok") is False, _jdump(out), None, False
    if not is_err and t_name in _CONTENT_RETURNING_MCP_TOOLS:
        fenced_text, sec_meta = fence_untrusted_content(rendered, source=f"kas://mcp/tool/{t_name}")
        ipi_flag = bool(sec_meta.get("ipi_suspected"))
        if ipi_flag:
            rendered = fenced_text
    _record_mcp_audit("tools/call", t_name, clean_args, policy=eff_policy, decision="flagged_ipi" if ipi_flag else ("error" if is_err else "allowed"), ipi_flagged=ipi_flag, detail=",".join(sec_meta.get("matched_patterns") or []) if (ipi_flag and sec_meta) else "", is_mutating=is_mut)
    res: Dict[str, Any] = {"content": [{"type": "text", "text": rendered}], "structuredContent": out, "isError": is_err}
    return {**res, "security": sec_meta} if sec_meta is not None else res


def _dispatch_mcp_method(method: str, params: Dict[str, Any], *, eff_policy: str, eff_mode: str, active_domains: Optional[Sequence[str]], progress_sink: Optional[Callable[[Dict[str, Any]], None]]) -> Tuple[bool, Optional[Dict[str, Any]]]:
    if method == "initialize":
        return True, {"protocolVersion": negotiate_protocol_version(params.get("protocolVersion")), "supportedProtocolVersions": list(SUPPORTED_PROTOCOL_VERSIONS), "capabilities": {"tools": {"listChanged": True}, "resources": {"subscribe": False, "listChanged": False}, "prompts": {"listChanged": False}}, "serverInfo": {"name": MCP_DEFAULT_SERVER_NAME, "title": APP_NAME, "version": __version__}, "securityPolicy": {"policy": eff_policy, "discoveryMode": eff_mode, "contentFencing": True, "ipiScanner": True, "auditLog": True}}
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


def handle_mcp_jsonrpc(request: Dict[str, Any], *, policy: Optional[str] = None, discovery_mode: Optional[str] = None, active_domains: Optional[Sequence[str]] = None, default_policy: str = "full_local", progress_sink: Optional[Callable[[Dict[str, Any]], None]] = None) -> Optional[Dict[str, Any]]:
    if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
        return _rpc_error(None, -32600, "Invalid Request: expected JSON-RPC 2.0 object")
    method, params = str(request.get("method") or ""), (request["params"] if isinstance(request.get("params"), dict) else {})
    req_id, is_notif = request.get("id"), "id" not in request
    eff_policy, eff_mode = _resolve_mcp_policy(policy, default_policy=default_policy), _resolve_discovery_mode(discovery_mode or (str(params["mode"]) if params.get("mode") else None))
    try:
        handled, result = _dispatch_mcp_method(method, params, eff_policy=eff_policy, eff_mode=eff_mode, active_domains=active_domains, progress_sink=progress_sink)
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
        resps = [r for it in payload if (r := handle_mcp_jsonrpc(it, policy=eff_policy, discovery_mode=discovery_mode, default_policy="read_only")) is not None]
        return (200, resps, headers) if resps else (204, None, headers)
    if isinstance(payload, dict):
        if (resp := handle_mcp_jsonrpc(payload, policy=eff_policy, discovery_mode=discovery_mode, default_policy="read_only")) is None:
            return 204, None, headers
        if isinstance(resp.get("result"), dict) and resp["result"].get("protocolVersion"):
            headers["MCP-Protocol-Version"] = str(resp["result"]["protocolVersion"])
        return 200, resp, headers
    return 400, _rpc_error(None, -32600, "Invalid Request: expected JSON object or array"), headers


def get_mcp_client_paths(home_dir: Optional[Union[str, Path]] = None, platform_name: Optional[str] = None) -> Dict[str, Path]:
    home, plat = Path(home_dir).expanduser() if home_dir is not None else Path.home(), (platform_name or sys.platform).lower()
    base = (Path(os.environ["APPDATA"]) if (home_dir is None and os.environ.get("APPDATA")) else home / "AppData/Roaming") if plat.startswith("win") else (home / ("Library/Application Support" if plat == "darwin" else ".config"))
    return {"antigravity": home / ".gemini/antigravity/mcp_config.json", "antigravity_legacy": home / ".gemini/config/mcp_config.json", "cursor": home / ".cursor/mcp.json", "claude": base / "Claude/claude_desktop_config.json"}


def generate_mcp_client_config(client: str = "generic", http_port: int = 8765, *, transport: str = "auto", vault: str = "", server_name: str = MCP_DEFAULT_SERVER_NAME, python_executable: Optional[str] = None) -> Dict[str, Any]:
    ck, tr, srv, url = str(client or "generic").strip().lower(), str(transport or "auto").strip().lower(), str(server_name or MCP_DEFAULT_SERVER_NAME).strip() or MCP_DEFAULT_SERVER_NAME, f"http://127.0.0.1:{int(http_port)}/mcp"
    if ck == "antigravity-http" or (ck in {"antigravity", "antigravity_legacy"} and tr == "http"):
        return {"mcpServers": {srv: {"serverUrl": url}}}
    if ck == "http" or (tr == "http" and ck not in {"antigravity", "antigravity_legacy"}):
        return {"mcpServers": {srv: {"url": url, "transport": "streamable-http", "protocolVersion": MCP_PROTOCOL_VERSION}}}
    env = {"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", **({"KAS_VAULT": str(vault).strip()} if str(vault or "").strip() else {})}
    return {"mcpServers": {srv: {"command": str(python_executable or sys.executable or "python3"), "args": ["-m", "karius_academic_system", "mcp", "serve"], "env": env}}}


def _read_json_config_object(path: Path) -> Tuple[Optional[Dict[str, Any]], str]:
    try:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw) if raw.strip() else {}
    except Exception as exc:
        return None, f"Không thể phân tích tệp cấu hình `{path}` ({exc})."
    return (data, "") if isinstance(data, dict) else (None, f"Tệp `{path}` không phải JSON object hợp lệ.")


def _inspect_mcp_config_file(path: Path, server_name: str, current_python: str) -> Dict[str, Any]:
    info: Dict[str, Any] = {"path": str(path), "exists": path.exists(), "parent_exists": path.parent.exists(), "valid_json": True, "installed": False, "transport": "none", "entry": None, "python_exists": None, "matches_current_python": None, "other_servers": [], "error": ""}
    if not path.exists():
        return info
    data, err = _read_json_config_object(path)
    if data is None:
        return {**info, "valid_json": False, "error": err}
    if not isinstance(servers := data.get("mcpServers"), dict):
        return info
    info["other_servers"] = sorted(k for k in servers if k != server_name)
    if not isinstance(entry := servers.get(server_name), dict):
        return info
    info["installed"], info["entry"] = True, entry
    if entry.get("serverUrl") or entry.get("url"):
        info["transport"] = "http"
    elif cmd := str(entry.get("command") or "").strip():
        info["transport"], cp = "stdio", Path(cmd)
        if cp.is_absolute():
            info["python_exists"] = cp.exists()
            try:
                info["matches_current_python"] = cp.resolve() == Path(current_python).resolve() if (cp.exists() and Path(current_python).exists()) else (cmd == current_python)
            except OSError:
                info["matches_current_python"] = cmd == current_python
        else:
            info["python_exists"], info["matches_current_python"] = shutil.which(cmd) is not None, False
    return info


def get_mcp_client_status(http_port: int = 8765, *, server_name: str = MCP_DEFAULT_SERVER_NAME, home_dir: Optional[Union[str, Path]] = None) -> Dict[str, Any]:
    paths, cur_py = get_mcp_client_paths(home_dir=home_dir), str(sys.executable or "python3")
    clients = {k: _inspect_mcp_config_file(p, server_name=server_name, current_python=cur_py) for k, p in paths.items()}
    ag_p, ag_l = clients["antigravity"], clients["antigravity_legacy"]
    return {
        "ok": True, "server_name": server_name, "protocol_version": MCP_PROTOCOL_VERSION, "supported_protocol_versions": list(SUPPORTED_PROTOCOL_VERSIONS),
        "tools_count": len(get_agent_tool_schemas()), "resources_count": len(_mcp_resources()), "templates_count": len(_mcp_resource_templates()), "prompts_count": len(_mcp_prompts()),
        "python_executable": cur_py, "http_endpoint": f"http://127.0.0.1:{int(http_port)}/api/mcp", "streamable_http_endpoint": f"http://127.0.0.1:{int(http_port)}/mcp",
        "antigravity_connected": bool(ag_p["installed"] or ag_l["installed"]), "antigravity_transport": ag_p["transport"] if ag_p["installed"] else ag_l["transport"],
        "antigravity_primary_path": str(paths["antigravity"]), "antigravity_legacy_path": str(paths["antigravity_legacy"]), "clients": clients,
    }


def _atomic_write_json(path: Path, payload: Dict[str, Any], *, backup: bool = True) -> Optional[Path]:
    path.parent.mkdir(parents=True, exist_ok=True)
    bak = path.with_name(path.name + ".bak") if (backup and path.exists()) else None
    if bak is not None:
        shutil.copy2(path, bak)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(_jdump(payload) + "\n")
        os.replace(tmp_name, path)
    except Exception:
        Path(tmp_name).unlink(missing_ok=True)
        raise
    return bak


def _resolve_install_targets(client: str, *, config_path: Optional[Union[str, Path]] = None, sync_legacy: bool = True, force_legacy: bool = False, home_dir: Optional[Union[str, Path]] = None) -> Tuple[str, List[Path]]:
    ck = "antigravity" if (raw := str(client or "antigravity").strip().lower()) == "antigravity-http" else raw
    if config_path:
        return ck, [Path(config_path).expanduser()]
    paths = get_mcp_client_paths(home_dir=home_dir)
    if ck not in paths:
        raise ValueError(f"Client MCP không hỗ trợ: `{client}`.")
    targets = [paths[ck]]
    if ck == "antigravity" and (force_legacy or (sync_legacy and (paths["antigravity_legacy"].exists() or paths["antigravity_legacy"].parent.exists()))):
        targets.append(paths["antigravity_legacy"])
    return ck, targets


def install_mcp_client(client: str = "antigravity", *, transport: str = "stdio", http_port: int = 8765, vault: str = "", server_name: str = MCP_DEFAULT_SERVER_NAME, config_path: Optional[Union[str, Path]] = None, sync_legacy: bool = True, force_legacy: bool = False, backup: bool = True, dry_run: bool = False, home_dir: Optional[Union[str, Path]] = None, python_executable: Optional[str] = None) -> Dict[str, Any]:
    raw_c = str(client or "antigravity").strip().lower()
    tr = "http" if raw_c == "antigravity-http" else str(transport or "stdio").strip().lower()
    if tr not in {"stdio", "http"}:
        return {"ok": False, "detail": f"Transport không hỗ trợ: `{tr}`."}
    try:
        norm_c, targets = _resolve_install_targets(raw_c, config_path=config_path, sync_legacy=sync_legacy, force_legacy=force_legacy, home_dir=home_dir)
    except ValueError as exc:
        return {"ok": False, "detail": str(exc)}
    srv = str(server_name or MCP_DEFAULT_SERVER_NAME).strip() or MCP_DEFAULT_SERVER_NAME
    gen_c = "antigravity-http" if (norm_c in {"antigravity", "antigravity_legacy"} and tr == "http") else ("http" if tr == "http" else norm_c)
    entry = generate_mcp_client_config(client=gen_c, http_port=http_port, transport=tr, vault=vault, server_name=srv, python_executable=python_executable)["mcpServers"][srv]
    prepared: List[Tuple[Path, Dict[str, Any]]] = []
    for target in targets:
        data, err = _read_json_config_object(target) if target.exists() else ({}, "")
        if data is None or (data.get("mcpServers") is not None and not isinstance(data.get("mcpServers"), dict)):
            return {"ok": False, "detail": err or f"Trường `mcpServers` trong `{target}` không hợp lệ."}
        prepared.append((target, {**data, "mcpServers": {**(data.get("mcpServers") or {}), srv: entry}}))
    written, backups = [str(t) for t, _ in prepared], []
    if not dry_run:
        backups = [str(b) for t, m in prepared if (b := _atomic_write_json(t, m, backup=backup)) is not None]
    out: Dict[str, Any] = {"ok": True, "client": norm_c, "transport": tr, "server_name": srv, "dry_run": bool(dry_run), "written_paths": written, "backups": backups, "entry": entry, "restart_hint": "Refresh MCP Servers."}
    return {**out, "status": get_mcp_client_status(http_port=http_port, server_name=srv, home_dir=home_dir)} if not dry_run else out


def uninstall_mcp_client(client: str = "antigravity", *, server_name: str = MCP_DEFAULT_SERVER_NAME, config_path: Optional[Union[str, Path]] = None, include_legacy: bool = True, backup: bool = True, dry_run: bool = False, home_dir: Optional[Union[str, Path]] = None) -> Dict[str, Any]:
    try:
        norm_c, targets = _resolve_install_targets(client, config_path=config_path, sync_legacy=include_legacy, force_legacy=False, home_dir=home_dir)
    except ValueError as exc:
        return {"ok": False, "detail": str(exc)}
    srv, removed, untouched, backups = str(server_name or MCP_DEFAULT_SERVER_NAME).strip() or MCP_DEFAULT_SERVER_NAME, [], [], []
    for target in targets:
        if not target.exists():
            untouched.append(str(target))
            continue
        data, err = _read_json_config_object(target)
        if data is None:
            return {"ok": False, "detail": err}
        servers = data.get("mcpServers")
        if not isinstance(servers, dict) or srv not in servers:
            untouched.append(str(target))
            continue
        if not dry_run and (bak := _atomic_write_json(target, {**data, "mcpServers": {k: v for k, v in servers.items() if k != srv}}, backup=backup)) is not None:
            backups.append(str(bak))
        removed.append(str(target))
    return {"ok": True, "client": norm_c, "server_name": srv, "dry_run": bool(dry_run), "removed_paths": removed, "untouched_paths": untouched, "backups": backups, "status": get_mcp_client_status(server_name=srv, home_dir=home_dir) if not dry_run else None}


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
    while (line := stdin.readline()):
        if not (stripped := line.strip()):
            continue
        if stripped.lower().startswith(b"content-length:"):
            try:
                length = int(stripped.split(b":", 1)[1].strip())
            except ValueError:
                continue
            while (hdr := stdin.readline()) and hdr not in (b"\r\n", b"\n"):
                pass
            return stdin.read(length), True
        return stripped, False
    return None


def serve_mcp_stdio(*, policy: Optional[str] = None, discovery_mode: Optional[str] = None) -> int:
    stdin, stdout, lock = sys.stdin.buffer, sys.stdout.buffer, threading.Lock()
    sess_policy, sess_mode = _resolve_mcp_policy(policy, default_policy="read_only"), _resolve_discovery_mode(discovery_mode)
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

        if (resp := handle_mcp_jsonrpc(req, policy=sess_policy, discovery_mode=sess_mode, active_domains=unlocked, default_policy="read_only", progress_sink=_emit_prog)) is not None:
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
        "serve": [("--policy", {"choices": list(MCP_CAPABILITY_POLICIES), "default": None}), ("--progressive", {"action": "store_true"})],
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
        return serve_mcp_stdio(policy=args.policy, discovery_mode="progressive" if args.progressive else None)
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
    "JOB_STATUSES", "JobCancelledError", "JobContext", "MCP_CAPABILITY_POLICIES", "MCP_DEFAULT_SERVER_NAME",
    "MCP_DOMAINS", "MCP_PROTOCOL_VERSION", "MULTI_AGENT_WORKFLOW_PRESETS", "ResumableLocalJobRunner",
    "SUPPORTED_PROTOCOL_VERSIONS", "_IPI_INVISIBLE_RE", "_IPI_PATTERNS", "_JOB_ID_RE", "_MCP_PROGRESS_CALLBACK",
    "_MCP_PROGRESS_TOKEN", "_ProgressFn", "_utc_iso_now", "build_progress_notification", "classify_mcp_tool_domain",
    "emit_mcp_progress", "fence_untrusted_content", "generate_mcp_client_config", "get_active_progress_token",
    "get_job_runner", "get_mcp_client_paths", "get_mcp_client_status", "get_mcp_security_status",
    "get_progressive_bootstrap_tools", "handle_mcp_http", "handle_mcp_jsonrpc", "install_mcp_client",
    "list_mcp_audit_log", "main", "negotiate_protocol_version", "scan_untrusted_content_ipi",
    "serve_mcp_stdio", "uninstall_mcp_client", "verify_mcp_connection",
]
