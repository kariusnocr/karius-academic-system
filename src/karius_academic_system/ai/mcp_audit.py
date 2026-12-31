"""MCP 2026-07-28 Audit Logging, Security Status, Policy Resolution & Progressive Discovery Helpers (L5)."""

from __future__ import annotations

import hashlib
import json
import os
import sys
from typing import Any, Dict, List, Optional, Sequence, Set

from karius_academic_system import core as sc
from karius_academic_system.ai.mcp_security import classify_mcp_tool_domain
from karius_academic_system.ai.tools import TOOL_DOMAINS, get_agent_tool_schemas

MCP_PROTOCOL_VERSION = "2026-07-28"
SUPPORTED_PROTOCOL_VERSIONS = ("2026-07-28", "2025-11-25", "2024-11-05")
MCP_CAPABILITY_POLICIES = ("read_only", "scoped_write", "full_local")
MCP_DOMAINS = ("core_vault_rag", "second_brain", "digitizer_studio", "file_studio", "naming_v8", "experience")
_PROGRESSIVE_BOOTSTRAP_NAMES = ("kas_list_vaults", "kas_hybrid_search", "kas_vault_stats")

_MCP_AUDIT_SQL = (
    "CREATE TABLE IF NOT EXISTS mcp_audit_log (audit_id INTEGER PRIMARY KEY AUTOINCREMENT, ts_utc TEXT NOT NULL, "
    "method TEXT NOT NULL, target TEXT NOT NULL, args_sha256 TEXT NOT NULL DEFAULT '', policy TEXT NOT NULL DEFAULT '', "
    "decision TEXT NOT NULL DEFAULT 'allowed', ipi_flagged INTEGER NOT NULL DEFAULT 0, detail TEXT NOT NULL DEFAULT '');"
    "CREATE INDEX IF NOT EXISTS idx_mcp_audit_ts ON mcp_audit_log(ts_utc DESC);"
)


def _tool_domain(tool_name: str) -> str:
    return next(
        (dom for dom, specs in TOOL_DOMAINS.items() if any(str(t.get("name") or "") == tool_name for t in specs)),
        classify_mcp_tool_domain(tool_name),
    )


def get_progressive_bootstrap_tools(active_domains: Optional[Sequence[str]] = None) -> List[Dict[str, Any]]:
    all_schemas = get_agent_tool_schemas()
    by_name = {str(t["name"]): t for t in all_schemas}
    meta: Dict[str, Any] = {
        "name": "kas_discover_tools",
        "description": f"Khám phá và nạp động nhóm công cụ KAS theo miền ({', '.join(MCP_DOMAINS)}).",
        "inputSchema": {
            "type": "object",
            "properties": {"domain": {"type": "string", "enum": list(MCP_DOMAINS)}, "intent": {"type": "string"}},
            "required": ["domain"],
        },
        "annotations": {
            "title": "Khám phá công cụ theo miền",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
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
    return next(
        (not bool((ts.get("annotations") or {}).get("readOnlyHint", False)) for ts in get_agent_tool_schemas() if str(ts.get("name") or "") == target),
        False,
    )


def _record_mcp_audit(
    method: str,
    target: str,
    args_obj: Any,
    *,
    policy: str,
    decision: str,
    ipi_flagged: bool = False,
    detail: str = "",
    is_mutating: Optional[bool] = None,
) -> None:
    mutating = _is_mutating_mcp_target(method, target) if is_mutating is None else bool(is_mutating)
    try:
        digest = hashlib.sha256(json.dumps(args_obj, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:24]
        with sc.StorageDB() as db, db._lock:
            db._conn.executescript(_MCP_AUDIT_SQL)
            db._conn.execute(
                "INSERT INTO mcp_audit_log(ts_utc, method, target, args_sha256, policy, decision, ipi_flagged, detail) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (sc.now_utc_iso(), method, target[:240], digest, policy, decision, int(bool(ipi_flagged)), detail[:400]),
            )
            db._conn.commit()
    except Exception as exc:
        print(f"[kas-mcp-audit] Warning: audit write failed for {method}:{target}: {exc}", file=sys.stderr)
        if os.environ.get("KAS_MCP_AUDIT_STRICT") == "1" and decision == "allowed" and mutating:
            raise


def list_mcp_audit_log(
    *, limit: int = 100, decision: str = "", ipi_only: bool = False, method: str = "", db: Optional[Any] = None
) -> Dict[str, Any]:
    owns, conn_db = db is None, db if db is not None else sc.StorageDB()
    try:
        clauses, params = ["1=1"], []
        for cond, val in (("decision = ?", decision.strip()), ("method = ?", method.strip())):
            if val:
                clauses.append(cond)
                params.append(val)
        if ipi_only:
            clauses.append("ipi_flagged = 1")
        sql = (
            "SELECT audit_id, ts_utc, method, target, args_sha256, policy, decision, ipi_flagged, detail "
            f"FROM mcp_audit_log WHERE {' AND '.join(clauses)} ORDER BY audit_id DESC LIMIT ?"
        )
        with conn_db._lock:
            conn_db._conn.executescript(_MCP_AUDIT_SQL)
            rows = conn_db._conn.execute(sql, [*params, max(1, min(1000, int(limit or 100)))]).fetchall()
            tot, den, ipi = (
                int(conn_db._conn.execute(q).fetchone()[0] or 0)
                for q in (
                    "SELECT COUNT(*) FROM mcp_audit_log",
                    "SELECT COUNT(*) FROM mcp_audit_log WHERE decision = 'denied'",
                    "SELECT COUNT(*) FROM mcp_audit_log WHERE ipi_flagged = 1",
                )
            )
        return {
            "ok": True,
            "total": tot,
            "denied_count": den,
            "ipi_flagged_count": ipi,
            "count": len(rows),
            "entries": [dict(r) for r in rows],
        }
    finally:
        if owns:
            conn_db.close()


def get_mcp_security_status(
    *, policy: Optional[str] = None, discovery_mode: Optional[str] = None, db: Optional[Any] = None
) -> Dict[str, Any]:
    full_t, boot_t = get_agent_tool_schemas(), get_progressive_bootstrap_tools()
    full_c, boot_c, aud = (
        len(json.dumps(full_t, ensure_ascii=False)),
        len(json.dumps(boot_t, ensure_ascii=False)),
        list_mcp_audit_log(limit=10, db=db),
    )
    return {
        "ok": True,
        "protocol_version": MCP_PROTOCOL_VERSION,
        "active_http_policy": _resolve_mcp_policy(policy, default_policy="read_only"),
        "supported_policies": list(MCP_CAPABILITY_POLICIES),
        "discovery_mode": _resolve_discovery_mode(discovery_mode),
        "supported_discovery_modes": ["flat", "progressive"],
        "domains": list(MCP_DOMAINS),
        "full_tool_count": len(full_t),
        "bootstrap_tool_count": len(boot_t),
        "progressive_token_reduction_pct": round(100.0 * (1.0 - (boot_c / max(1, full_c))), 2),
        "content_fencing_enabled": True,
        "ipi_scanner_enabled": True,
        "audit": {"total": aud["total"], "denied_count": aud["denied_count"], "ipi_flagged_count": aud["ipi_flagged_count"]},
    }


def negotiate_protocol_version(requested: Optional[str]) -> str:
    return req if (req := str(requested or "").strip()) in SUPPORTED_PROTOCOL_VERSIONS else MCP_PROTOCOL_VERSION


__all__ = [
    "MCP_CAPABILITY_POLICIES",
    "MCP_DOMAINS",
    "MCP_PROTOCOL_VERSION",
    "SUPPORTED_PROTOCOL_VERSIONS",
    "_MCP_AUDIT_SQL",
    "_PROGRESSIVE_BOOTSTRAP_NAMES",
    "_is_mutating_mcp_target",
    "_record_mcp_audit",
    "_resolve_discovery_mode",
    "_resolve_mcp_policy",
    "_tool_domain",
    "get_mcp_security_status",
    "get_progressive_bootstrap_tools",
    "list_mcp_audit_log",
    "negotiate_protocol_version",
]
