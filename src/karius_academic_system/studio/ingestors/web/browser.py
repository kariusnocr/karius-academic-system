"""Optional Tier W2 Headless Playwright JS Engine, Math DOM Recovery & Archival Snapshots (`web/browser.py`, L3)."""

from __future__ import annotations

import hashlib
import html as html_lib
import importlib.util
import json
import re
import unicodedata
import urllib.parse
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, FrozenSet, List, Optional, Sequence, Tuple

from karius_academic_system.studio.ingestors.web.fetch import (
    DEFAULT_USER_AGENT,
    check_robots_allowed,
    is_web_url,
    validate_public_url,
)

PLAYWRIGHT_INSTALL_HINT = 'pip install "karius-academic-system[web-js]" && playwright install chromium'
BLOCKED_RESOURCE_TYPES: FrozenSet[str] = frozenset({"image", "media", "font", "stylesheet"})
ALLOWED_GUIDED_ACTIONS: FrozenSet[str] = frozenset({"click_expand", "wait_selector", "scroll_bottom", "extract_accessibility_tree"})
AD_TRACKER_DOMAINS: FrozenSet[str] = frozenset(
    {
        "doubleclick.net", "googlesyndication.com", "googleadservices.com", "google-analytics.com",
        "googletagmanager.com", "adservice.google.com", "connect.facebook.net", "facebook.net",
        "hotjar.com", "segment.io", "mixpanel.com", "scorecardresearch.com", "quantserve.com",
        "taboola.com", "outbrain.com", "criteo.com", "amazon-adsystem.com", "ads.twitter.com", "analytics.tiktok.com",
    }
)

_SCRIPT_STYLE_RE = re.compile(r"<(script|style|noscript|template|svg)\b[^>]*>[\s\S]*?</\1>", re.IGNORECASE)
_COMMENT_RE = re.compile(r"<!--[\s\S]*?-->")
_TAG_RE = re.compile(r"<[^>]+>")
_SCRIPT_TAG_RE = re.compile(r"<script\b[^>]*>", re.IGNORECASE)
_SPA_EMPTY_ROOT_RE = re.compile(
    r"<(?:div|main|section)\b[^>]*\bid\s*=\s*['\"](?:root|app|__next|__nuxt|svelte|mount)['\"][^>]*>\s*</(?:div|main|section)>"
    r"|<app-root\b[^>]*>\s*</app-root>",
    re.IGNORECASE,
)
_SPA_ENABLE_JS_RE = re.compile(
    r"(?:enable\s+javascript|javascript\s+is\s+required|requires\s+javascript|turn\s+on\s+javascript|"
    r"please\s+enable\s+js|you\s+need\s+to\s+enable\s+javascript|javascript\s+must\s+be\s+enabled)",
    re.IGNORECASE,
)
_SPA_BUNDLE_HINT_RE = re.compile(
    r"(?:type\s*=\s*['\"]module['\"]|__NEXT_DATA__|__NUXT__|webpackChunk|/@vite/client|react-dom|vue\.runtime)",
    re.IGNORECASE,
)
_KATEX_DISPLAY_RE = re.compile(
    r"<(?P<tag>span|div)\b[^>]*\bclass\s*=\s*['\"][^'\"]*\bkatex-display\b[^'\"]*['\"][^>]*>"
    r"[\s\S]*?<annotation\b[^>]*encoding\s*=\s*['\"][^'\"]*tex[^'\"]*['\"][^>]*>(?P<tex>[\s\S]*?)</annotation>"
    r"[\s\S]*?</(?P=tag)>",
    re.IGNORECASE,
)
_KATEX_INLINE_RE = re.compile(
    r"<(?P<tag>span|div)\b[^>]*\bclass\s*=\s*['\"][^'\"]*\bkatex\b[^'\"]*['\"][^>]*>"
    r"[\s\S]*?<annotation\b[^>]*encoding\s*=\s*['\"][^'\"]*tex[^'\"]*['\"][^>]*>(?P<tex>[\s\S]*?)</annotation>"
    r"[\s\S]*?</(?P=tag)>",
    re.IGNORECASE,
)
_MATHML_ANNOT_RE = re.compile(
    r"<math\b(?P<attrs>[^>]*)>[\s\S]*?<annotation\b[^>]*encoding\s*=\s*['\"][^'\"]*tex[^'\"]*['\"][^>]*>"
    r"(?P<tex>[\s\S]*?)</annotation>[\s\S]*?</math>",
    re.IGNORECASE,
)
_STANDALONE_ANNOT_RE = re.compile(
    r"<annotation\b[^>]*encoding\s*=\s*['\"][^'\"]*tex[^'\"]*['\"][^>]*>(?P<tex>[\s\S]*?)</annotation>",
    re.IGNORECASE,
)
_MATHJAX_SCRIPT_RE = re.compile(
    r"<script\b(?P<attrs>[^>]*\btype\s*=\s*['\"]math/tex[^'\"]*['\"][^>]*)>(?P<tex>[\s\S]*?)</script>",
    re.IGNORECASE,
)
_DATA_TEX_RE = re.compile(
    r"<(?P<tag>span|div|mjx-container|math)\b(?P<attrs>[^>]*\bdata-tex\s*=\s*(?P<q>['\"])(?P<tex>.*?)(?P=q)[^>]*)>"
    r"[\s\S]*?</(?P=tag)>",
    re.IGNORECASE,
)
_VOID_HTML_TAGS = frozenset({"area", "br", "col", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"})
_DROP_HTML_TAGS = frozenset({"iframe", "object", "embed", "base"})
_SAFE_DATA_SCRIPT_TYPES = ("application/ld+json", "math/tex")
_CTRL_WS_RE = re.compile(r"[\x00-\x20]+")
_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
_SLUG_SAFE_RE = re.compile(r"[^a-zA-Z0-9._-]+")
_MAX_SELECTOR_LEN = 200
_MAX_GUIDED_ACTIONS = 20


def is_playwright_available() -> bool:
    """Return True if optional `playwright` package is installed without importing it (0 ms cold impact)."""
    try:
        return importlib.util.find_spec("playwright") is not None
    except (ImportError, ValueError, ModuleNotFoundError):
        return False


def is_blocked_tracker_url(url: str, extra_blocked_domains: Optional[Sequence[str]] = None) -> bool:
    """Return True if `url` targets a known ad/tracker domain."""
    host = (urllib.parse.urlparse(str(url or "").strip()).hostname or "").lower().rstrip(".")
    if not host:
        return False
    blocked = set(AD_TRACKER_DOMAINS)
    if extra_blocked_domains:
        blocked.update(str(d or "").strip().lower().lstrip(".").rstrip(".") for d in extra_blocked_domains if str(d or "").strip())
    return any(host == dom or host.endswith("." + dom) for dom in blocked)


def is_spa_empty_shell(html: str, extracted_text: str = "") -> bool:
    """Detect JS-only SPA shells (React/Next/Vue/Angular) that require W2 headless rendering."""
    raw = str(html or "")
    if not raw.strip():
        return False
    visible = " ".join(str(extracted_text or "").split())
    if not visible:
        cleaned = _COMMENT_RE.sub(" ", _SCRIPT_STYLE_RE.sub(" ", raw))
        visible = " ".join(html_lib.unescape(_TAG_RE.sub(" ", cleaned)).split())
    if len(visible) >= 220:
        return False
    if _SPA_EMPTY_ROOT_RE.search(raw) or (_SPA_ENABLE_JS_RE.search(raw) and len(visible) < 180):
        return True
    script_count = len(_SCRIPT_TAG_RE.findall(raw))
    if len(visible) < 180 and script_count >= 2:
        return True
    return len(visible) < 120 and script_count >= 1 and bool(_SPA_BUNDLE_HINT_RE.search(raw))


def _format_canonical_latex(raw_tex: str, *, display: bool) -> str:
    """Unescape and NFC-normalize extracted TeX into canonical `$...$` or `$$...$$` (NEVER NFKC)."""
    cleaned = unicodedata.normalize("NFC", html_lib.unescape(str(raw_tex or "")).strip())
    if not cleaned:
        return ""
    return f"$$ {cleaned} $$" if display else f"${cleaned}$"


def extract_math_from_dom_html(html: str) -> str:
    """Recover KaTeX (`<annotation encoding="application/x-tex">`) and MathJax (`<script type="math/tex">` / `data-tex`) into canonical `$...$` / `$$...$$` (NFC-safe)."""
    text = str(html or "")
    if not text:
        return ""
    out = _KATEX_DISPLAY_RE.sub(lambda m: _format_canonical_latex(m.group("tex"), display=True), text)
    out = _KATEX_INLINE_RE.sub(lambda m: _format_canonical_latex(m.group("tex"), display=False), out)
    out = _MATHML_ANNOT_RE.sub(
        lambda m: _format_canonical_latex(m.group("tex"), display=bool(re.search(r"display\s*=\s*['\"]block['\"]", m.group("attrs") or "", re.IGNORECASE))),
        out,
    )
    out = _STANDALONE_ANNOT_RE.sub(lambda m: _format_canonical_latex(m.group("tex"), display=False), out)
    out = _MATHJAX_SCRIPT_RE.sub(lambda m: _format_canonical_latex(m.group("tex"), display="mode=display" in (m.group("attrs") or "").lower()), out)
    out = _DATA_TEX_RE.sub(
        lambda m: _format_canonical_latex(
            m.group("tex"),
            display=any(tok in (m.group("attrs") or "").lower() for tok in ('display="true"', "display='true'", 'display="block"', "katex-display")),
        ),
        out,
    )
    return unicodedata.normalize("NFC", out)


def validate_guided_actions(guided_actions: Optional[Sequence[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """Validate read-only guided navigation actions; reject arbitrary JS eval, form submission, or credential exfiltration."""
    if not guided_actions:
        return []
    if len(guided_actions) > _MAX_GUIDED_ACTIONS:
        raise PermissionError(f"Too many guided actions ({len(guided_actions)} > {_MAX_GUIDED_ACTIONS}).")
    validated: List[Dict[str, Any]] = []
    for idx, raw in enumerate(guided_actions):
        if not isinstance(raw, dict):
            raise ValueError(f"Guided action at index {idx} must be a dict.")
        act_type = str(raw.get("type") or raw.get("action") or "").strip().lower()
        if act_type not in ALLOWED_GUIDED_ACTIONS:
            raise PermissionError(
                f"Disallowed guided action `{act_type}` at index {idx}. Only allowlisted read-only actions are permitted: {sorted(ALLOWED_GUIDED_ACTIONS)}."
            )
        clean_act: Dict[str, Any] = {"type": act_type}
        if act_type in {"click_expand", "wait_selector"}:
            selector = str(raw.get("selector") or "").strip()
            if not selector or len(selector) > _MAX_SELECTOR_LEN:
                raise ValueError(f"Action `{act_type}` requires a valid CSS selector (1..{_MAX_SELECTOR_LEN} chars).")
            if any(bad in selector.lower() for bad in ("javascript:", "expression(", "<script")):
                raise PermissionError(f"Unsafe selector rejected for `{act_type}`: `{selector}`.")
            clean_act["selector"] = selector
            if raw.get("timeout_ms") is not None:
                clean_act["timeout_ms"] = max(250, min(15000, int(raw["timeout_ms"])))
        elif act_type == "scroll_bottom":
            clean_act["max_steps"] = max(1, min(10, int(raw.get("max_steps") or 3)))
        validated.append(clean_act)
    return validated


def should_allow_browser_request(
    request_url: str, resource_type: str = "document", *, allow_private_hosts: bool = False,
    allowed_domains: Optional[Sequence[str]] = None, denied_domains: Optional[Sequence[str]] = None,
    blocked_resource_types: Optional[Sequence[str]] = None, extra_blocked_domains: Optional[Sequence[str]] = None,
    allow_unresolved_dns: bool = False,
) -> Tuple[bool, str]:
    """Playwright route guard enforcing SSRF checks, resource-type filtering, and ad/tracker blocking."""
    clean_url, rtype = str(request_url or "").strip(), str(resource_type or "document").strip().lower()
    if clean_url.startswith(("data:", "blob:", "about:")):
        return (rtype == "document" and clean_url == "about:blank"), "disallowed_scheme"
    if not is_web_url(clean_url):
        return False, "invalid_or_non_http_url"
    eff_blocked = BLOCKED_RESOURCE_TYPES if blocked_resource_types is None else frozenset(str(x).lower() for x in blocked_resource_types)
    if rtype in eff_blocked:
        return False, f"blocked_resource_type:{rtype}"
    if is_blocked_tracker_url(clean_url, extra_blocked_domains=extra_blocked_domains):
        return False, "blocked_tracker_domain"
    try:
        validate_public_url(clean_url, allow_private_hosts=allow_private_hosts, allowed_domains=allowed_domains, denied_domains=denied_domains, allow_unresolved=allow_unresolved_dns)
    except (ValueError, PermissionError):
        return False, "ssrf_or_domain_blocked"
    return True, "ok"


def summarize_accessibility_tree(snapshot: Any, *, max_nodes: int = 120, max_depth: int = 6) -> List[Dict[str, Any]]:
    """Compact an Accessibility Tree snapshot into a low-token list of semantic nodes."""
    if not snapshot:
        return []
    nodes: List[Dict[str, Any]] = []
    cap, depth_cap = max(1, int(max_nodes)), max(1, int(max_depth))

    def _walk(item: Any, depth: int) -> None:
        if len(nodes) >= cap or depth > depth_cap:
            return
        if isinstance(item, list):
            for child in item:
                _walk(child, depth)
            return
        if not isinstance(item, dict):
            return
        role = str(item.get("role") or "").strip()
        name = " ".join(str(item.get("name") or "").split()).strip()[:200]
        value = " ".join(str(item.get("value") or "").split()).strip()[:120]
        if role and (name or value) and role.lower() not in {"generic", "none", "presentation"}:
            entry: Dict[str, Any] = {"role": role, "name": name, "depth": depth}
            if value:
                entry["value"] = value
            if item.get("level") is not None:
                entry["level"] = int(item["level"])
            nodes.append(entry)
        for child in item.get("children") or []:
            _walk(child, depth + 1)

    _walk(snapshot, 0)
    return nodes


class _ArchivalHTMLSanitizer(HTMLParser):
    """Stdlib HTMLParser sanitizer stripping active scripts, frames, objects, base, on* handlers & js URIs."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self._out: List[str] = []
        self._drop_stack: List[str] = []

    @staticmethod
    def _is_unsafe_attr(key: str, val: str) -> bool:
        if (key.startswith("on") and len(key) >= 3) or key == "srcdoc":
            return True
        norm = _CTRL_WS_RE.sub("", html_lib.unescape(html_lib.unescape(val))).lower()
        return any(s in norm for s in ("javascript:", "vbscript:", "data:text/html"))

    def handle_starttag(self, tag: str, attrs: Sequence[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if self._drop_stack:
            if t == self._drop_stack[-1] and t not in _VOID_HTML_TAGS:
                self._drop_stack.append(t)
            return
        amap = {(k or "").lower(): (v or "") for k, v in attrs}
        if t in _DROP_HTML_TAGS or (t == "meta" and amap.get("http-equiv", "").strip().lower() == "refresh"):
            if t not in _VOID_HTML_TAGS and t != "base":
                self._drop_stack.append(t)
            return
        if t == "script":
            stype = amap.get("type", "").strip().lower()
            if amap.get("src") or not any(stype.startswith(p) for p in _SAFE_DATA_SCRIPT_TYPES):
                self._drop_stack.append("script")
                return
        safe_attrs = [
            (f' {k}="{html_lib.escape(raw_v or "", quote=True)}"' if raw_v is not None else f" {k}")
            for raw_k, raw_v in attrs if (k := (raw_k or "").strip()) and not self._is_unsafe_attr(k.lower(), raw_v or "")
        ]
        self._out.append(f"<{tag}{''.join(safe_attrs)}>")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if self._drop_stack:
            if t == self._drop_stack[-1]:
                self._drop_stack.pop()
            return
        if t not in _VOID_HTML_TAGS and t not in _DROP_HTML_TAGS:
            self._out.append(f"</{tag}>")

    def handle_data(self, data: str) -> None:
        if not self._drop_stack:
            self._out.append(data)

    def handle_entityref(self, name: str) -> None:
        if not self._drop_stack:
            self._out.append(f"&{name};")

    def handle_charref(self, name: str) -> None:
        if not self._drop_stack:
            self._out.append(f"&#{name};")

    def handle_decl(self, decl: str) -> None:
        if not self._drop_stack:
            self._out.append(f"<!{decl}>")


def _sanitize_archival_html(raw_html: str) -> str:
    """Strip executable `<script>`, `<iframe>`, `<object>`, `<base>`, `on*`, and `javascript:` via HTMLParser."""
    sanitizer = _ArchivalHTMLSanitizer()
    sanitizer.feed(str(raw_html or ""))
    sanitizer.close()
    return unicodedata.normalize("NFC", "".join(sanitizer._out))


def _snapshot_stem_for_url(url: str, digest_hex: str) -> str:
    parsed = urllib.parse.urlparse(str(url or ""))
    host = _SLUG_SAFE_RE.sub("_", (parsed.hostname or "page").strip().lower()).strip("._-") or "page"
    path_slug = _SLUG_SAFE_RE.sub("_", (parsed.path or "").strip("/")).strip("._-")
    base = f"{host}_{path_slug}" if path_slug else host
    return f"{base[:64]}_{digest_hex[:12]}"


def save_archival_snapshot(
    snapshot_dir: Path | str,
    *,
    url: str,
    content: str | bytes,
    title: str = "",
    tier: str = "w2",
    content_type: str = "text/html; charset=utf-8",
    is_mhtml: bool = False,
    fetched_at: Optional[str] = None,
    extra_meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Save self-contained `.mhtml` or sanitized archival `.html` plus SHA-256 verified `.meta.json` sidecar."""
    dest_dir = Path(snapshot_dir).expanduser().resolve()
    dest_dir.mkdir(parents=True, exist_ok=True)
    if is_mhtml:
        payload_bytes = content if isinstance(content, (bytes, bytearray)) else str(content or "").encode("utf-8", errors="replace")
        ext, eff_ct = ".mhtml", content_type or "multipart/related"
    else:
        raw_str = content.decode("utf-8", errors="replace") if isinstance(content, (bytes, bytearray)) else str(content or "")
        payload_bytes = _sanitize_archival_html(raw_str).encode("utf-8")
        ext, eff_ct = ".html", content_type or "text/html; charset=utf-8"

    sha256_hex = hashlib.sha256(payload_bytes).hexdigest()
    stem = _snapshot_stem_for_url(url, sha256_hex)
    snap_path, meta_path = dest_dir / f"{stem}{ext}", dest_dir / f"{stem}.meta.json"
    snap_path.write_bytes(payload_bytes)
    meta: Dict[str, Any] = {
        "url": str(url or "").strip(),
        "fetched_at": fetched_at or datetime.now(UTC).isoformat(),
        "sha256": sha256_hex,
        "tier": str(tier or "w2").strip().lower(),
        "title": unicodedata.normalize("NFC", str(title or "").strip()),
        "content_type": eff_ct,
        "format": "mhtml" if is_mhtml else "html",
        "snapshot_file": snap_path.name,
        "size_bytes": len(payload_bytes),
    }
    if extra_meta:
        meta["extra"] = dict(extra_meta)
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {
        "snapshot_path": str(snap_path), "meta_path": str(meta_path), "format": meta["format"],
        "sha256": sha256_hex, "size_bytes": len(payload_bytes), "meta": meta,
    }


def _execute_playwright_action(page: Any, action: Dict[str, Any], default_timeout_ms: int) -> Dict[str, Any]:
    act_type, t_ms = action["type"], int(action.get("timeout_ms") or default_timeout_ms)
    if act_type == "click_expand":
        page.locator(action["selector"]).first.click(timeout=t_ms)
        return {"type": act_type, "selector": action["selector"], "status": "ok"}
    if act_type == "wait_selector":
        page.wait_for_selector(action["selector"], timeout=t_ms)
        return {"type": act_type, "selector": action["selector"], "status": "ok"}
    if act_type == "scroll_bottom":
        steps = int(action.get("max_steps") or 3)
        for _ in range(steps):
            page.keyboard.press("End")
            page.wait_for_timeout(200)
        return {"type": act_type, "steps": steps, "status": "ok"}
    return {"type": act_type, "status": "ok"}


def _capture_playwright_mhtml(context: Any, page: Any) -> str:
    try:
        cdp = context.new_cdp_session(page)
        return str((cdp.send("Page.captureSnapshot", {"format": "mhtml"}) or {}).get("data") or "")
    except Exception:
        return ""


def _capture_playwright_tables(page: Any, snapshot_dir: Optional[Path]) -> List[str]:
    if snapshot_dir is None:
        return []
    out_dir = Path(snapshot_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    saved: List[str] = []
    try:
        tables = page.locator("table")
        for idx in range(min(5, int(tables.count()))):
            dest = out_dir / f"table_{idx + 1}.png"
            tables.nth(idx).screenshot(path=str(dest))
            saved.append(str(dest))
    except Exception:
        return saved
    return saved


def _run_playwright_browser(url: str, run_config: Dict[str, Any]) -> Dict[str, Any]:
    """Execute headless Chromium via lazy-imported Playwright with strict SSRF & resource-blocking route guard."""
    from playwright.sync_api import sync_playwright  # type: ignore[import-not-found]

    timeout_ms = max(1000, int(float(run_config.get("timeout_sec") or 20.0) * 1000))
    route_guard = run_config["route_guard"]
    blocked_count, executed_actions = 0, []

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            context = browser.new_context(
                user_agent=DEFAULT_USER_AGENT, java_script_enabled=True, service_workers="block"
            )
            blocked_redirect: List[str] = []

            def _on_route(route: Any) -> None:
                nonlocal blocked_count
                req = route.request
                allowed, _reason = route_guard(str(req.url), str(req.resource_type))
                if not allowed:
                    blocked_count += 1
                    route.abort("blockedbyclient")
                else:
                    route.continue_()

            def _on_response(response: Any) -> None:
                if int(getattr(response, "status", 0) or 0) in _REDIRECT_STATUSES:
                    loc = str((getattr(response, "headers", None) or {}).get("location") or "").strip()
                    if loc:
                        target = urllib.parse.urljoin(str(getattr(response, "url", "") or url), loc)
                        allowed, _reason = route_guard(target, "document")
                        if not allowed:
                            blocked_redirect.append(target)

            context.route("**/*", _on_route)
            context.on("response", _on_response)
            page = context.new_page()
            resp = page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            if blocked_redirect:
                raise PermissionError(f"Blocked unsafe 3xx redirect in W2 browser: `{blocked_redirect[0]}`")
            status_code = int(resp.status) if resp is not None else 200
            resp_ct = str(resp.headers.get("content-type") or "text/html; charset=utf-8") if resp is not None else "text/html; charset=utf-8"

            a11y_raw: Any = None
            a11y_mod = getattr(page, "accessibility", None)
            for act in run_config.get("guided_actions") or []:
                if act["type"] == "extract_accessibility_tree":
                    a11y_raw = a11y_mod.snapshot() if a11y_mod is not None else None
                    executed_actions.append({"type": "extract_accessibility_tree", "status": "ok"})
                else:
                    executed_actions.append(_execute_playwright_action(page, act, min(timeout_ms, 8000)))
            if a11y_raw is None and a11y_mod is not None:
                a11y_raw = a11y_mod.snapshot()

            snap_dir_raw = run_config.get("snapshot_dir")
            return {
                "final_url": str(page.url or url),
                "status_code": status_code,
                "title": str(page.title() or ""),
                "content_type": resp_ct,
                "html": str(page.content() or ""),
                "mhtml": _capture_playwright_mhtml(context, page) if run_config.get("capture_mhtml") else "",
                "accessibility_tree": a11y_raw,
                "executed_actions": executed_actions,
                "table_screenshots": _capture_playwright_tables(page, Path(snap_dir_raw)) if run_config.get("capture_table_screenshots") and snap_dir_raw else [],
                "blocked_requests_count": blocked_count,
            }
        finally:
            browser.close()


def _fallback_payload(url: str, *, reason: str, pw_available: bool, error: str) -> Dict[str, Any]:
    return {
        "ok": False, "tier": "w2", "url": url, "fallback_to": "w1", "reason": reason,
        "playwright_available": pw_available, "install_hint": PLAYWRIGHT_INSTALL_HINT, "error": error,
    }


def fetch_url_w2(
    url: str,
    *,
    allow_network: bool = False,
    snapshot_dir: Optional[Path] = None,
    capture_mhtml: bool = True,
    guided_actions: Optional[List[Dict[str, Any]]] = None,
    browser_runner: Any = None,
    timeout_sec: float = 20.0,
    allow_private_hosts: bool = False,
    allowed_domains: Optional[Sequence[str]] = None,
    denied_domains: Optional[Sequence[str]] = None,
    respect_robots: bool = True,
    blocked_resource_types: Optional[Sequence[str]] = None,
    capture_table_screenshots: bool = False,
    _allow_unresolved_dns: bool = False,
) -> Dict[str, Any]:
    """Render a JS/SPA page via optional Tier W2 Playwright with SSRF guard, math recovery & archival snapshot."""
    clean_url, allow_unresolved = str(url or "").strip(), (browser_runner is not None or bool(_allow_unresolved_dns))
    validate_public_url(clean_url, allow_private_hosts=allow_private_hosts, allowed_domains=allowed_domains, denied_domains=denied_domains, allow_unresolved=allow_unresolved)
    validated_actions = validate_guided_actions(guided_actions)
    pw_available = is_playwright_available()

    if browser_runner is None:
        if not allow_network:
            return _fallback_payload(clean_url, reason="network_disabled", pw_available=pw_available, error="Tier W2 network access is disabled (`allow_network=False`).")
        if not pw_available:
            return _fallback_payload(clean_url, reason="playwright_not_installed", pw_available=False, error=f"Playwright is not installed. Install with: {PLAYWRIGHT_INSTALL_HINT}")
        if respect_robots and not check_robots_allowed(clean_url, allow_private_hosts=allow_private_hosts, allowed_domains=allowed_domains, denied_domains=denied_domains):
            raise PermissionError(f"Access to `{clean_url}` is disallowed by `robots.txt`.")

    eff_blocked = tuple(BLOCKED_RESOURCE_TYPES if blocked_resource_types is None else blocked_resource_types)
    run_config: Dict[str, Any] = {
        "guided_actions": validated_actions, "timeout_sec": float(timeout_sec), "capture_mhtml": bool(capture_mhtml),
        "blocked_resource_types": sorted(eff_blocked), "capture_table_screenshots": bool(capture_table_screenshots),
        "snapshot_dir": str(snapshot_dir) if snapshot_dir is not None else None,
        "route_guard": lambda req_url, resource_type="document": should_allow_browser_request(
            req_url, resource_type, allow_private_hosts=allow_private_hosts, allowed_domains=allowed_domains,
            denied_domains=denied_domains, blocked_resource_types=eff_blocked, allow_unresolved_dns=allow_unresolved,
        ),
    }
    raw_result = browser_runner(clean_url, run_config) if browser_runner is not None else _run_playwright_browser(clean_url, run_config)
    if not isinstance(raw_result, dict):
        raise ValueError("W2 browser_runner must return a dict payload.")

    final_url = str(raw_result.get("final_url") or clean_url).strip()
    validate_public_url(final_url, allow_private_hosts=allow_private_hosts, allowed_domains=allowed_domains, denied_domains=denied_domains, allow_unresolved=allow_unresolved)
    raw_html = str(raw_result.get("html") or "")
    math_html = extract_math_from_dom_html(raw_html)
    title = unicodedata.normalize("NFC", str(raw_result.get("title") or "").strip())
    content_type = str(raw_result.get("content_type") or "text/html; charset=utf-8")
    mhtml_payload = str(raw_result.get("mhtml") or "")

    snapshot_info: Optional[Dict[str, Any]] = None
    if snapshot_dir is not None:
        use_mhtml = bool(capture_mhtml and mhtml_payload.strip())
        snapshot_info = save_archival_snapshot(
            snapshot_dir, url=final_url, content=mhtml_payload if use_mhtml else math_html, title=title, tier="w2",
            content_type="multipart/related" if use_mhtml else content_type, is_mhtml=use_mhtml,
        )

    return {
        "ok": True, "tier": "w2", "requested_url": clean_url, "final_url": final_url,
        "status_code": int(raw_result.get("status_code") or 200), "title": title, "content_type": content_type,
        "html": math_html, "raw_html_length": len(raw_html),
        "accessibility_tree": summarize_accessibility_tree(raw_result.get("accessibility_tree")),
        "guided_actions_executed": list(raw_result.get("executed_actions") or validated_actions),
        "table_screenshots": list(raw_result.get("table_screenshots") or []),
        "snapshot": snapshot_info, "blocked_requests_count": int(raw_result.get("blocked_requests_count") or 0),
        "playwright_available": pw_available,
    }


__all__ = [
    "AD_TRACKER_DOMAINS", "ALLOWED_GUIDED_ACTIONS", "BLOCKED_RESOURCE_TYPES", "PLAYWRIGHT_INSTALL_HINT",
    "extract_math_from_dom_html", "fetch_url_w2", "is_blocked_tracker_url", "is_playwright_available",
    "is_spa_empty_shell", "save_archival_snapshot", "should_allow_browser_request",
    "summarize_accessibility_tree", "validate_guided_actions",
]
