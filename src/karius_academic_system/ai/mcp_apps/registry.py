"""Read-Only MCP Apps Sidecar Registry, CSP/XSS & WCAG 2.2 AA Auditor (KAS v2.0.0, WP-4.1)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

MCP_APP_MIME_TYPE = "text/html+mcp"
MCP_APP_CSP_HEADER = (
    "default-src 'none'; img-src data: blob:; style-src 'self' 'unsafe-inline'; "
    "script-src 'self'; connect-src 'none'"
)
REQUIRED_CSP_DIRECTIVES: Tuple[str, ...] = (
    "default-src 'none'",
    "connect-src 'none'",
    "script-src 'self'",
)

_APPS_DIR = Path(__file__).resolve().parent

_BUILTIN_SPECS: Tuple[Tuple[str, str, str, str, str], ...] = (
    (
        "kg-explorer",
        "kg-explorer.html",
        "ui://kas/kg-explorer.html",
        "KAS Knowledge Graph Explorer",
        "Interactive read-only Knowledge Graph and HippoRAG 2 triple explorer sidecar.",
    ),
    (
        "bilingual-reviewer",
        "bilingual-reviewer.html",
        "ui://kas/bilingual-reviewer.html",
        "KAS Bilingual Translation Reviewer",
        "Side-by-side read-only bilingual academic translation and locked glossary reviewer sidecar.",
    ),
    (
        "formula-qa",
        "formula-qa.html",
        "ui://kas/formula-qa.html",
        "KAS Scientific Formula QA Inspector",
        "Read-only OMML/LaTeX/MathML round-trip and SI dimensional QA inspector sidecar.",
    ),
    (
        "vault-table",
        "vault-table.html",
        "ui://kas/vault-table.html",
        "KAS Vault Faceted Table Explorer",
        "Read-only SQLite faceted vault table and RO-Crate 1.1 provenance explorer sidecar.",
    ),
)

_BUILTIN_BY_URI: Dict[str, Tuple[str, str, str, str, str]] = {s[2]: s for s in _BUILTIN_SPECS}
_BUILTIN_BY_ID: Dict[str, Tuple[str, str, str, str, str]] = {s[0]: s for s in _BUILTIN_SPECS}

_META_TAG_RE = re.compile(r"<meta\b[^>]*>", re.IGNORECASE | re.DOTALL)
_ATTR_RE = re.compile(r'([a-zA-Z0-9_-]+)\s*=\s*(?:"([^"]*)"|\'([^\']*)\'|([^\s"\'=<>`]+))')
_SCRIPT_BLOCK_RE = re.compile(r"<script\b([^>]*)>(.*?)</script>", re.IGNORECASE | re.DOTALL)
_INLINE_HANDLER_RE = re.compile(r"(?<![A-Za-z0-9_-])on[a-z]{2,20}\s*=", re.IGNORECASE)
_JS_URI_RE = re.compile(r"javascript\s*:", re.IGNORECASE)
_EVAL_RE = re.compile(r"\beval\s*\(")
_FUNC_CTOR_RE = re.compile(r"\b(?:new\s+)?Function\s*\(")
_INNER_HTML_RE = re.compile(r"\.innerHTML\s*=")
_EXT_SCRIPT_RE = re.compile(r"""<script\b[^>]*\bsrc\s*=\s*["']?\s*(?:https?:|//)""", re.IGNORECASE)
_EXT_LINK_RE = re.compile(r"""<link\b[^>]*\bhref\s*=\s*["']?\s*(?:https?:|//)""", re.IGNORECASE)
_EXT_MEDIA_RE = re.compile(r"""<(?:img|iframe)\b[^>]*\bsrc\s*=\s*["']?\s*(?:https?:|//)""", re.IGNORECASE)
_SAFE_LOCAL_SRC_RE = re.compile(r"^[A-Za-z0-9._-]+\.js$")
_HTML_LANG_RE = re.compile(r"""<html\b[^>]*\blang\s*=\s*["'][A-Za-z0-9-]+["']""", re.IGNORECASE)
_MAIN_TAG_RE = re.compile(r"<main\b", re.IGNORECASE)
_ARIA_LABEL_RE = re.compile(r"\baria-label\s*=", re.IGNORECASE)
_ARIA_LIVE_RE = re.compile(r"\baria-live\s*=", re.IGNORECASE)


def _parse_attrs(raw_attrs: str) -> Dict[str, str]:
    attrs: Dict[str, str] = {}
    for m in _ATTR_RE.finditer(raw_attrs):
        val = m.group(2) if m.group(2) is not None else (m.group(3) if m.group(3) is not None else (m.group(4) or ""))
        attrs[m.group(1).lower()] = val.strip()
    return attrs


def _extract_csp_content(html: str) -> Optional[str]:
    for m in _META_TAG_RE.finditer(html):
        attrs = _parse_attrs(m.group(0))
        if attrs.get("http-equiv", "").lower() == "content-security-policy":
            return attrs.get("content", "")
    return None


def _audit_csp(html: str) -> List[str]:
    csp_raw = _extract_csp_content(html)
    if csp_raw is None:
        return ["Missing Content-Security-Policy <meta> tag"]
    normalized = " ".join(csp_raw.lower().split())
    violations = [
        f"Missing required CSP directive: {directive}"
        for directive in REQUIRED_CSP_DIRECTIVES
        if directive.lower() not in normalized
    ]
    for part in normalized.split(";"):
        tok = part.strip()
        if tok.startswith("script-src ") and ("'unsafe-inline'" in tok or "'unsafe-eval'" in tok):
            violations.append("CSP script-src must not allow 'unsafe-inline' or 'unsafe-eval'")
    return violations


def _audit_unsafe_patterns(html: str) -> List[str]:
    checks: Tuple[Tuple[re.Pattern[str], str], ...] = (
        (_INLINE_HANDLER_RE, "Forbidden inline event handler attribute (on*=)"),
        (_JS_URI_RE, "Forbidden javascript: URI scheme"),
        (_EVAL_RE, "Forbidden eval() call"),
        (_FUNC_CTOR_RE, "Forbidden Function() constructor"),
        (_INNER_HTML_RE, "Forbidden innerHTML assignment"),
        (_EXT_SCRIPT_RE, "Forbidden external CDN <script src=...>"),
        (_EXT_LINK_RE, "Forbidden external CDN <link href=...>"),
        (_EXT_MEDIA_RE, "Forbidden external media/iframe src URL"),
    )
    return [msg for pat, msg in checks if pat.search(html)]


def _audit_script_blocks(html: str) -> List[str]:
    violations: List[str] = []
    for m in _SCRIPT_BLOCK_RE.finditer(html):
        attrs = _parse_attrs(m.group(1))
        body = m.group(2).strip()
        stype = attrs.get("type", "").lower()
        src = attrs.get("src", "")
        if stype == "application/json" and not src:
            continue
        if src:
            if not _SAFE_LOCAL_SRC_RE.match(src):
                violations.append(f"Unsafe script src path: {src}")
            if body:
                violations.append("External <script src=...> tag must not contain inline body")
            continue
        violations.append("Executable inline <script> block forbidden under script-src 'self'")
    return violations


def _audit_wcag(html: str) -> List[str]:
    checks: Tuple[Tuple[bool, str], ...] = (
        (bool(_HTML_LANG_RE.search(html)), "Missing <html lang=...> attribute"),
        (bool(_MAIN_TAG_RE.search(html)), "Missing <main> landmark"),
        (bool(_ARIA_LABEL_RE.search(html)), "Missing aria-label attribute"),
        (":focus-visible" in html, "Missing :focus-visible keyboard focus outline"),
        (bool(_ARIA_LIVE_RE.search(html)), "Missing aria-live status region"),
    )
    return [msg for ok_flag, msg in checks if not ok_flag]


def audit_mcp_app_html(html: str) -> Dict[str, Any]:
    """Audit an MCP App HTML bundle for strict CSP/XSS isolation and WCAG 2.2 AA structure."""
    text = str(html or "")
    violations = [*_audit_csp(text), *_audit_unsafe_patterns(text), *_audit_script_blocks(text)]
    wcag_issues = _audit_wcag(text)
    wcag_ok = len(wcag_issues) == 0
    return {
        "ok": len(violations) == 0 and wcag_ok,
        "violations": violations,
        "wcag_ok": wcag_ok,
        "wcag_issues": wcag_issues,
    }


def _collect_plugin_apps_raw() -> List[Dict[str, Any]]:
    try:
        from karius_academic_system.core.plugins import get_plugin_registry

        registry = get_plugin_registry()
        collector = getattr(registry, "collect_mcp_apps", None)
        if not callable(collector):
            return []
        collected = collector()
    except Exception:
        return []
    if isinstance(collected, dict):
        return [v for v in collected.values() if isinstance(v, dict)]
    if isinstance(collected, list):
        return [v for v in collected if isinstance(v, dict)]
    return []


def _format_descriptor(app_id: str, uri: str, name: str, description: str, *, source: str = "builtin") -> Dict[str, Any]:
    return {
        "uri": uri,
        "name": name,
        "description": description,
        "mimeType": MCP_APP_MIME_TYPE,
        "annotations": {"readOnlyHint": True, "destructiveHint": False},
        "_meta": {
            "ui": {
                "resourceUri": uri,
                "appId": app_id,
                "readOnly": True,
                "source": source,
            }
        },
    }


def list_builtin_mcp_apps() -> List[Dict[str, Any]]:
    """Return MCP resource descriptors for the 4 built-in read-only sidecars plus plugin MCP Apps."""
    apps: List[Dict[str, Any]] = [
        _format_descriptor(app_id, uri, name, desc, source="builtin")
        for app_id, _fname, uri, name, desc in _BUILTIN_SPECS
    ]
    seen_uris = set(_BUILTIN_BY_URI.keys())
    for raw in _collect_plugin_apps_raw():
        uri = str(raw.get("uri") or "").strip()
        if not uri.startswith("ui://") or uri in seen_uris:
            continue
        seen_uris.add(uri)
        app_id = str(raw.get("app_id") or raw.get("id") or uri.rsplit("/", 1)[-1]).strip()
        name = str(raw.get("name") or raw.get("title") or app_id).strip()
        desc = str(raw.get("description") or f"Read-only plugin MCP App ({app_id}).").strip()
        apps.append(_format_descriptor(app_id, uri, name, desc, source=str(raw.get("plugin") or "plugin")))
    return apps


def _resolve_plugin_app_html(entry: Dict[str, Any]) -> Optional[str]:
    if isinstance(entry.get("html"), str) and entry["html"].strip():
        return entry["html"]
    if isinstance(entry.get("content"), str) and entry["content"].strip():
        return entry["content"]
    renderer = entry.get("renderer")
    if callable(renderer):
        rendered = renderer()
        return str(rendered) if isinstance(rendered, str) else None
    html_path = entry.get("html_path")
    if html_path:
        path = Path(str(html_path))
        if path.is_file():
            return path.read_text(encoding="utf-8")
    return None


def _build_resource_payload(uri: str, html: str, *, require_wcag: bool = True) -> Dict[str, Any]:
    audit = audit_mcp_app_html(html)
    if audit["violations"]:
        raise ValueError(f"MCP App `{uri}` failed CSP/XSS audit: {'; '.join(audit['violations'])}")
    if require_wcag and not audit["wcag_ok"]:
        raise ValueError(f"MCP App `{uri}` failed WCAG 2.2 AA audit: {'; '.join(audit['wcag_issues'])}")
    csp_val = _extract_csp_content(html) or MCP_APP_CSP_HEADER
    return {
        "uri": uri,
        "mimeType": MCP_APP_MIME_TYPE,
        "text": html,
        "_meta": {
            "ui": {
                "resourceUri": uri,
                "readOnly": True,
                "csp": csp_val,
                "wcagOk": audit["wcag_ok"],
            }
        },
    }


def read_mcp_app_resource(uri: str) -> Optional[Dict[str, Any]]:
    """Read and audit a built-in or plugin `ui://` MCP App HTML resource."""
    clean_uri = str(uri or "").strip()
    if clean_uri in _BUILTIN_BY_URI:
        _app_id, fname, canonical_uri, _name, _desc = _BUILTIN_BY_URI[clean_uri]
        html_file = _APPS_DIR / fname
        if not html_file.is_file():
            return None
        return _build_resource_payload(canonical_uri, html_file.read_text(encoding="utf-8"), require_wcag=True)

    for raw in _collect_plugin_apps_raw():
        if str(raw.get("uri") or "").strip() != clean_uri:
            continue
        html = _resolve_plugin_app_html(raw)
        if html is None:
            return None
        return _build_resource_payload(clean_uri, html, require_wcag=False)
    return None


def _resolve_app_uri(app_id: str) -> Optional[str]:
    clean = str(app_id or "").strip()
    if not clean:
        return None
    if clean.startswith("ui://"):
        return clean
    stem = clean[:-5] if clean.endswith(".html") else clean
    if stem in _BUILTIN_BY_ID:
        return _BUILTIN_BY_ID[stem][2]
    for item in list_builtin_mcp_apps():
        meta_ui = (item.get("_meta") or {}).get("ui") or {}
        if meta_ui.get("appId") in {clean, stem}:
            return str(item["uri"])
    return None


def build_mcp_app_tool_result(app_id: str, data: Dict[str, Any]) -> Dict[str, Any]:
    """Build an MCP 2026-07-28 embedded `text/html+mcp` resource payload for a tool result."""
    uri = _resolve_app_uri(app_id)
    if uri is None:
        raise KeyError(f"Unknown MCP App id: {app_id}")
    res = read_mcp_app_resource(uri)
    if res is None:
        raise KeyError(f"MCP App resource unavailable: {uri}")
    safe_data = dict(data) if isinstance(data, dict) else {}
    return {
        "type": "resource",
        "resource": {
            "uri": uri,
            "mimeType": MCP_APP_MIME_TYPE,
            "text": res["text"],
        },
        "_meta": {
            "ui": {
                "resourceUri": uri,
                "readOnly": True,
                "data": safe_data,
            }
        },
    }


__all__ = [
    "MCP_APP_CSP_HEADER",
    "MCP_APP_MIME_TYPE",
    "REQUIRED_CSP_DIRECTIVES",
    "audit_mcp_app_html",
    "build_mcp_app_tool_result",
    "list_builtin_mcp_apps",
    "read_mcp_app_resource",
]
