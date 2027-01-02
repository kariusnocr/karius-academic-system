"""Read-Only MCP Apps Sidecar Registry, HTMLParser CSP/XSS & WCAG 2.2 AA Auditor (KAS v2.0.1)."""

from __future__ import annotations

import html as html_lib
import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

MCP_APP_MIME_TYPE = "text/html+mcp"
SIDECAR_BRIDGE_URI = "ui://kas/sidecar_bridge.js"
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

_FORBIDDEN_TAGS = frozenset({"iframe", "base", "object", "embed", "form"})
_MEDIA_TAGS = frozenset({"img", "video", "audio", "source"})
_CSP_NONE_ONLY_DIRECTIVES: Tuple[str, ...] = ("worker-src", "child-src", "frame-src", "object-src")
_FORBIDDEN_DATA_MIMES: Tuple[str, ...] = (
    "data:text/html",
    "data:image/svg+xml",
    "data:application/xhtml+xml",
    "data:text/javascript",
    "data:application/javascript",
    "data:text/xml",
    "data:application/xml",
)
_SAFE_LOCAL_SRC_RE = re.compile(r"^[A-Za-z0-9._-]+\.js$")
_SHA256_TOKEN_RE = re.compile(r"^'sha256-[A-Za-z0-9+/]+=*'$")
_EXTERNAL_URL_RE = re.compile(r"^(?:https?:|//)", re.IGNORECASE)
_CTRL_WS_RE = re.compile(r"[\x00-\x20]+")
_EVAL_RE = re.compile(r"\beval\s*\(")
_FUNC_CTOR_RE = re.compile(r"\b(?:new\s+)?Function\s*\(")
_INNER_HTML_RE = re.compile(r"\.innerHTML\s*=")
_CLOSE_SCRIPT_WS_RE = re.compile(r"</script\s+>", re.IGNORECASE)


def _normalize_uri_for_check(raw_val: str) -> str:
    unescaped = html_lib.unescape(html_lib.unescape(str(raw_val or "")))
    return _CTRL_WS_RE.sub("", unescaped).lower()


def _parse_csp_directives(csp_raw: str) -> Tuple[Dict[str, Set[str]], List[str]]:
    directives: Dict[str, Set[str]] = {}
    errors: List[str] = []
    for part in csp_raw.split(";"):
        toks = part.strip().split()
        if not toks:
            continue
        dname = toks[0].lower()
        if dname in directives:
            errors.append(f"Duplicate CSP directive: {dname}")
            continue
        directives[dname] = {t if t.startswith("'sha256-") else t.lower() for t in toks[1:]}
    return directives, errors


def _audit_script_tokens(directive: str, toks: Set[str]) -> List[str]:
    violations: List[str] = []
    if not toks:
        return [f"CSP {directive} must not be empty"]
    if "'unsafe-inline'" in toks or "'unsafe-eval'" in toks:
        violations.append(f"CSP {directive} must not allow 'unsafe-inline' or 'unsafe-eval'")
    violations.extend(
        f"CSP {directive} forbids token `{tok}` (only 'self' or sha256 hashes allowed)"
        for tok in sorted(toks)
        if tok != "'self'" and not _SHA256_TOKEN_RE.match(tok)
    )
    return violations


def _audit_csp_list(csp_contents: List[str]) -> List[str]:
    if not csp_contents:
        return ["Missing Content-Security-Policy <meta> tag"]
    if len(csp_contents) > 1:
        return ["Duplicate Content-Security-Policy <meta> tags forbidden"]
    directives, violations = _parse_csp_directives(csp_contents[0])
    if directives.get("default-src") != {"'none'"}:
        violations.append("Missing required CSP directive: default-src 'none'")
    if directives.get("connect-src") != {"'none'"}:
        violations.append("Missing required CSP directive: connect-src 'none'")
    script_toks = directives.get("script-src")
    if not script_toks:
        violations.append("Missing required CSP directive: script-src 'self'")
    else:
        violations.extend(_audit_script_tokens("script-src", script_toks))
    if "script-src-attr" in directives and directives["script-src-attr"] != {"'none'"}:
        violations.append("CSP script-src-attr must equal 'none'")
    if "script-src-elem" in directives:
        violations.extend(_audit_script_tokens("script-src-elem", directives["script-src-elem"]))
    for dname in _CSP_NONE_ONLY_DIRECTIVES:
        if dname in directives and directives[dname] != {"'none'"}:
            violations.append(f"CSP {dname} must equal 'none'")
    return violations


class _McpAppHtmlAuditor(HTMLParser):
    """Strict stdlib HTMLParser auditor for CSP, XSS, dangerous elements, and WCAG 2.2 AA."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.violations: List[str] = []
        self._seen_violations: Set[str] = set()
        self.csp_contents: List[str] = []
        self.has_html_lang = False
        self.has_main = False
        self.has_aria_label = False
        self.has_aria_live = False
        self.has_focus_visible = False
        self._in_script = False
        self._script_attrs: Dict[str, str] = {}
        self._script_buf: List[str] = []
        self._in_style = False

    def _add(self, msg: str) -> None:
        if msg not in self._seen_violations:
            self._seen_violations.add(msg)
            self.violations.append(msg)

    def _check_attr_value(self, key: str, val: str) -> None:
        if key.startswith("on") and len(key) >= 3:
            self._add("Forbidden inline event handler attribute (on*=)")
        if key == "srcdoc":
            self._add("Forbidden srcdoc attribute")
        norm = _normalize_uri_for_check(val)
        if "javascript:" in norm:
            self._add("Forbidden javascript: URI scheme")
        if "vbscript:" in norm:
            self._add("Forbidden vbscript: URI scheme")
        for bad_mime in _FORBIDDEN_DATA_MIMES:
            if bad_mime in norm:
                self._add(f"Forbidden {bad_mime} URI scheme")

    def _inspect_tag_attrs(self, t: str, amap: Dict[str, str]) -> None:
        if t == "html" and amap.get("lang"):
            self.has_html_lang = True
        elif t == "main":
            self.has_main = True
        elif t in _FORBIDDEN_TAGS:
            self._add(f"Forbidden <{t}> element in read-only MCP App")
        elif t == "meta":
            he = amap.get("http-equiv", "").lower()
            if he == "content-security-policy":
                self.csp_contents.append(amap.get("content", ""))
            elif he == "refresh":
                self._add("Forbidden <meta http-equiv='refresh'> directive")
        elif t == "link" and _EXTERNAL_URL_RE.match(amap.get("href", "")):
            self._add("Forbidden external CDN <link href=...>")
        elif t in _MEDIA_TAGS and _EXTERNAL_URL_RE.match(amap.get("src", "")):
            self._add("Forbidden external media/iframe src URL")
        elif t == "script":
            self._enter_script(amap)
        elif t == "style":
            self._in_style = True

    def _enter_script(self, amap: Dict[str, str]) -> None:
        if self._in_script:
            self._add("Nested or unclosed <script> tag")
        self._in_script, self._script_attrs, self._script_buf = True, amap, []
        src = amap.get("src", "")
        if src:
            if _EXTERNAL_URL_RE.match(src):
                self._add("Forbidden external CDN <script src=...>")
            elif not _SAFE_LOCAL_SRC_RE.match(src):
                self._add(f"Unsafe script src path: {src}")

    def handle_startendtag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        if tag.lower() == "script":
            self._add("Forbidden self-closing <script /> tag")
            for raw_k, raw_v in attrs:
                self._check_attr_value((raw_k or "").lower().strip(), (raw_v or "").strip())
            return
        super().handle_startendtag(tag, attrs)

    def handle_starttag(self, tag: str, attrs: Sequence[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        amap: Dict[str, str] = {}
        for raw_k, raw_v in attrs:
            k = (raw_k or "").lower().strip()
            v = (raw_v or "").strip()
            amap[k] = v
            self._check_attr_value(k, v)
            if k == "aria-label" and v:
                self.has_aria_label = True
            elif k == "aria-live" and v:
                self.has_aria_live = True
        self._inspect_tag_attrs(t, amap)

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "script" and self._in_script:
            body = "".join(self._script_buf).strip()
            stype = self._script_attrs.get("type", "").lower()
            src = self._script_attrs.get("src", "")
            if src:
                if body:
                    self._add("External <script src=...> tag must not contain inline body")
            elif stype != "application/json":
                self._add("Executable inline <script> block forbidden under script-src 'self'")
            self._in_script, self._script_attrs, self._script_buf = False, {}, []
        elif t == "style":
            self._in_style = False

    def handle_data(self, data: str) -> None:
        if self._in_script:
            self._script_buf.append(data)
        elif self._in_style and ":focus-visible" in data:
            self.has_focus_visible = True
        if _EVAL_RE.search(data):
            self._add("Forbidden eval() call")
        if _FUNC_CTOR_RE.search(data):
            self._add("Forbidden Function() constructor")
        if _INNER_HTML_RE.search(data):
            self._add("Forbidden innerHTML assignment")

    def handle_comment(self, data: str) -> None:
        # HTML comments are completely ignored so commented <meta> tags cannot spoof CSP.
        return

    def finalize(self) -> None:
        if self._in_script:
            self._add("Unclosed <script> tag forbidden")


def _extract_csp_content(html: str) -> Optional[str]:
    auditor = _McpAppHtmlAuditor()
    auditor.feed(str(html or ""))
    auditor.close()
    return auditor.csp_contents[0] if len(auditor.csp_contents) == 1 else None


def audit_mcp_app_html(html: str) -> Dict[str, Any]:
    """Audit an MCP App HTML bundle for strict CSP/XSS isolation and WCAG 2.2 AA structure."""
    text = str(html or "")
    auditor = _McpAppHtmlAuditor()
    auditor.feed(text)
    auditor.close()
    auditor.finalize()

    violations = [*_audit_csp_list(auditor.csp_contents), *auditor.violations]
    if _CLOSE_SCRIPT_WS_RE.search(text):
        msg = "Forbidden malformed </script > closing tag"
        if msg not in violations:
            violations.append(msg)

    wcag_checks: Tuple[Tuple[bool, str], ...] = (
        (auditor.has_html_lang, "Missing <html lang=...> attribute"),
        (auditor.has_main, "Missing <main> landmark"),
        (auditor.has_aria_label, "Missing aria-label attribute"),
        (auditor.has_focus_visible, "Missing :focus-visible keyboard focus outline"),
        (auditor.has_aria_live, "Missing aria-live status region"),
    )
    wcag_issues = [msg for ok_flag, msg in wcag_checks if not ok_flag]
    wcag_ok = len(wcag_issues) == 0
    return {
        "ok": len(violations) == 0 and wcag_ok,
        "violations": violations,
        "wcag_ok": wcag_ok,
        "wcag_issues": wcag_issues,
    }


def _normalize_plugin_app_entry(item: Any) -> Optional[Dict[str, Any]]:
    if isinstance(item, dict):
        if "read_only" in item and item["read_only"] is not True:
            return None
        uri = str(item.get("uri") or item.get("app_uri") or "").strip()
        if not uri:
            return None
        out = dict(item)
        out["uri"] = uri
        if "html_path" not in out and "html_bundle_path" in out:
            out["html_path"] = out["html_bundle_path"]
        if "name" not in out and "title" in out:
            out["name"] = out["title"]
        return out
    if hasattr(item, "app_uri") and hasattr(item, "html_bundle_path"):
        if getattr(item, "read_only", False) is not True:
            return None
        uri = str(getattr(item, "app_uri", "") or "").strip()
        if not uri:
            return None
        return {
            "uri": uri,
            "name": str(getattr(item, "title", "") or "").strip(),
            "html_path": getattr(item, "html_bundle_path", None),
            "description": str(getattr(item, "description", "") or "").strip(),
            "mime_type": str(getattr(item, "mime_type", MCP_APP_MIME_TYPE) or MCP_APP_MIME_TYPE),
            "read_only": True,
            "plugin": "plugin",
        }
    return None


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
    raw_items: Sequence[Any] = list(collected.values()) if isinstance(collected, dict) else (collected if isinstance(collected, list) else [])
    return [norm for item in raw_items if (norm := _normalize_plugin_app_entry(item)) is not None]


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


def _is_safe_plugin_html_path(raw_path: Any) -> Optional[Path]:
    from karius_academic_system.core.plugins import _resolve_valid_html_bundle

    candidate = raw_path if isinstance(raw_path, Path) else Path(str(raw_path))
    return _resolve_valid_html_bundle(candidate)


def _resolve_plugin_app_html(entry: Dict[str, Any]) -> Optional[str]:
    if isinstance(entry.get("html"), str) and entry["html"].strip():
        return entry["html"]
    if isinstance(entry.get("content"), str) and entry["content"].strip():
        return entry["content"]
    renderer = entry.get("renderer")
    if callable(renderer):
        rendered = renderer()
        return str(rendered) if isinstance(rendered, str) else None
    html_path = entry.get("html_path") or entry.get("html_bundle_path")
    if html_path:
        safe_path = _is_safe_plugin_html_path(html_path)
        if safe_path is not None:
            return safe_path.read_text(encoding="utf-8")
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
    """Read and audit a built-in or plugin `ui://` MCP App HTML resource (plus `sidecar_bridge.js`)."""
    clean_uri = str(uri or "").strip()
    if clean_uri == SIDECAR_BRIDGE_URI:
        js_file = _APPS_DIR / "sidecar_bridge.js"
        if not js_file.is_file():
            return None
        return {
            "uri": SIDECAR_BRIDGE_URI,
            "mimeType": "text/javascript",
            "text": js_file.read_text(encoding="utf-8"),
            "_meta": {"ui": {"resourceUri": SIDECAR_BRIDGE_URI, "readOnly": True}},
        }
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
    "SIDECAR_BRIDGE_URI",
    "audit_mcp_app_html",
    "build_mcp_app_tool_result",
    "list_builtin_mcp_apps",
    "read_mcp_app_resource",
]
