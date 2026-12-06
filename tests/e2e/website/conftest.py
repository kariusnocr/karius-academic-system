"""Shared Playwright fixtures, static server, network guard, and opaque-box helpers for KAS website E2E tests.

CI Safety:
- CI runs `pytest -m "not e2e"` WITHOUT `playwright` installed.
- Never import `playwright.sync_api` at module top level; runtime imports are guarded via
  `pytest.importorskip("playwright.sync_api")` inside fixtures/helpers and type hints live under `TYPE_CHECKING`.
"""

from __future__ import annotations

import contextlib
import functools
import http.server
import json
import os
import re
import threading
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Iterator

import pytest

if TYPE_CHECKING:
    from playwright.sync_api import Browser, BrowserContext, Locator, Page, Route

# ---------------------------------------------------------------------------
# Repository Paths, Pages, Viewports & User Agents
# ---------------------------------------------------------------------------

REPO_ROOT = Path(__file__).resolve().parents[3]
PAGES = ("index.html", "download.html", "docs.html", "changelog.html")

VIEWPORT_DESKTOP: dict[str, int] = {"width": 1280, "height": 800}
VIEWPORT_TABLET: dict[str, int] = {"width": 768, "height": 1024}
VIEWPORT_MOBILE: dict[str, int] = {"width": 390, "height": 844}

UA_WINDOWS = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
UA_LINUX = (
    "Mozilla/5.0 (X11; Linux x86_64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
UA_ANDROID = (
    "Mozilla/5.0 (Linux; Android 14; Pixel 8) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36"
)
UA_MACOS = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

# ---------------------------------------------------------------------------
# Verified KAS v2.9.0 Ground-Truth Constants (from Release v2.9.0 & KAS Source)
# ---------------------------------------------------------------------------

from karius_academic_system import __version__ as KAS_VERSION

EXPECTED_V290_TAG = f"v{KAS_VERSION}"

ANDROID_PACKAGE_ID = "io.github.kariusnocr.kas"
ANDROID_CERT_SHA1 = "FF:D4:BA:CE:3C:48:C1:53:AF:BC:44:B3:AD:FE:6D:5C:31:8B:61:BC"
ANDROID_CERT_SHA256 = (
    "EC:65:9D:B8:08:53:33:6C:CE:BA:66:46:F2:3F:19:21:D6:2F:12:D3:DB:8B:6C:08:BE:7F:1F:51:14:1E:A0:96"
)

VERIFIED_V290_SHA256: dict[str, str] = {
    "kas-windows-sac-safe.zip": "4d02261e4f7a020acbdc7de96de7118e5cfbc1d3cb9da32cade9e91ce954baa7",
    "kas-windows-x64.exe": "ba994b4eb7238ae47f1422d2270d550dc2f61af17a30838bff8337ba6c39f4e1",
    "kas-android.apk": "bcff66a1cdcf2852290a636c5cd9fb97afd09c1fee13c7a4050eee326acf45ff",
    f"karius_academic_system-{KAS_VERSION}-py3-none-any.whl": (
        "710fa0ccf80c604f6861dff6014df029fbe81181530f520d7c167e4fe34f4a42"
    ),
    f"karius_academic_system-{KAS_VERSION}.tar.gz": (
        "6f070f0c15be03fae7914bce94183c04d7edd47566d02e9d3cb4e85c5927bd2b"
    ),
}

V6_PRESET_IDS: tuple[str, ...] = (
    "academic_v6",
    "general_clean",
    "snake_case_dev",
    "kebab_web",
)

VERIFIED_MCP_TOOLS: tuple[str, ...] = (
    "kas_list_vaults",
    "kas_switch_vault",
    "kas_vault_stats",
    "kas_search",
    "kas_list_folder",
    "kas_audit",
    "kas_preview_rename",
    "kas_naming_rules_get",
    "kas_naming_rules_set",
    "kas_undo_list",
    "kas_hybrid_search",
    "kas_related_documents",
    "kas_read_document_chunks",
    "kas_rag_index_embeddings",
    "kas_study_studio",
    "kas_cross_vault_search",
    "kas_jobs_status",
    "kas_doctor_report",
    "kas_annotations_manage",
    "kas_studio_engines",
    "kas_studio_ocr",
    "kas_studio_htr",
    "kas_studio_transcribe",
    "kas_studio_analyze_media",
    "kas_studio_build_document",
    "kas_studio_pipeline",
    "kas_studio_batch_project",
    "kas_studio_review_apply",
    "kas_studio_export_second_brain",
    "kas_studio_lexicon",
    "kas_ai_suggest_name",
    "kas_catalog_taxonomy_plan",
    "kas_naming_pipeline_batch",
    "kas_brain_graph",
    "kas_brain_analytics",
    "kas_brain_node_context",
    "kas_brain_upsert_note",
    "kas_brain_create_link",
    "kas_brain_shortest_path",
    "kas_brain_generate_moc",
    "kas_brain_graphrag",
    "kas_brain_dataview",
    "kas_brain_gaps",
    "kas_brain_cards_sync",
    "kas_brain_canvas_from_graph",
    "kas_file_read",
    "kas_file_create",
    "kas_file_write",
    "kas_file_replace",
    "kas_file_revisions",
)

VERIFIED_MCP_TEMPLATES: tuple[str, ...] = (
    "kas://vault/{slug}/file/{doc_uid}",
    "kas://vault/{slug}/content/{doc_uid}",
    "kas://vault/{slug}/annotations/{doc_uid}",
    "kas://vault/{slug}/note/{note_id}",
)

VERIFIED_V7_AUDIT_CODES: tuple[str, ...] = (
    "DANH_MUC_RAC_KY_THUAT",
    "DANH_MUC_MO_COI",
    "DANH_MUC_TRUNG_TEN",
    "DANH_MUC_SAI_TEN",
    "DANH_MUC_CO_THE_TINH_GON",
)

VERIFIED_PLUGIN_HOOKS: tuple[str, ...] = (
    "register_file_parsers",
    "register_smart_rules",
    "register_mcp_tools",
    "register_web_routes",
    "register_backends",
)

MOCK_V2100_SHA256: dict[str, str] = {
    "kas-windows-sac-safe.zip": "1111111111111111111111111111111111111111111111111111111111111111",
    "kas-windows-x64.exe": "2222222222222222222222222222222222222222222222222222222222222222",
    "kas-android.apk": "4444444444444444444444444444444444444444444444444444444444444444",
    "karius_academic_system-2.10.0-py3-none-any.whl": (
        "5555555555555555555555555555555555555555555555555555555555555555"
    ),
    "karius_academic_system-2.10.0.tar.gz": (
        "6666666666666666666666666666666666666666666666666666666666666666"
    ),
}

# ---------------------------------------------------------------------------
# Mock GitHub Release Payload Builders (for deterministic live-API tests)
# ---------------------------------------------------------------------------


def build_mock_v2100_sha256sums() -> str:
    """Return a valid SHA256SUMS.txt payload matching `MOCK_V2100_SHA256`."""
    return "\n".join(f"{digest}  {name}" for name, digest in MOCK_V2100_SHA256.items()) + "\n"


def build_mock_v2100_release() -> dict[str, Any]:
    """Return a rich GitHub Releases API payload for mocked `v2.10.0`."""
    base_dl = "https://github.com/kariusnocr/karius-academic-system/releases/download/v2.10.0"
    assets: list[dict[str, Any]] = []
    sizes = {
        "kas-windows-sac-safe.zip": 1_140_000,
        "kas-windows-x64.exe": 60_000_000,
        "kas-android.apk": 79_200_000,
        "karius_academic_system-2.10.0-py3-none-any.whl": 1_140_000,
        "karius_academic_system-2.10.0.tar.gz": 1_190_000,
    }
    for name, digest in MOCK_V2100_SHA256.items():
        assets.append(
            {
                "name": name,
                "size": sizes[name],
                "digest": f"sha256:{digest}",
                "sha256": digest,
                "browser_download_url": f"{base_dl}/{name}",
            }
        )
    sums_text = build_mock_v2100_sha256sums()
    assets.append(
        {
            "name": "SHA256SUMS.txt",
            "size": len(sums_text.encode("utf-8")),
            "browser_download_url": f"{base_dl}/SHA256SUMS.txt",
        }
    )
    return {
        "tag_name": "v2.10.0",
        "name": "KAS v2.10.0 — Live Mock Release",
        "published_at": "2026-12-20T10:00:00Z",
        "html_url": "https://github.com/kariusnocr/karius-academic-system/releases/tag/v2.10.0",
        "draft": False,
        "prerelease": False,
        "body": (
            "## KAS v2.10.0\n"
            "- Live GitHub Releases API integration test payload.\n"
            "- Enhanced Digitizer Studio, Second Brain GraphRAG, and KAS File Studio workflows.\n"
        ),
        "assets": assets,
    }


def build_mock_releases_list() -> list[dict[str, Any]]:
    """Return a GitHub `/releases` array containing mocked `v2.10.0` and `v2.9.0`."""
    return [
        build_mock_v2100_release(),
        {
            "tag_name": "v2.9.0",
            "name": "KAS v2.9.0 — KAS Digitizer Studio Complete",
            "published_at": "2026-12-03T06:29:58Z",
            "html_url": "https://github.com/kariusnocr/karius-academic-system/releases/tag/v2.9.0",
            "draft": False,
            "prerelease": False,
            "body": "Official KAS v2.9.0 release with KAS Digitizer Studio Complete, Workbench UI, Batch/Checkpoint, EPUB 3.3, LaTeX, Second Brain Exporter, and 50 MCP tools.",
            "assets": [],
        },
    ]


# ---------------------------------------------------------------------------
# Static HTTP Server with Explicit UTF-8 / ES Module MIME Types
# ---------------------------------------------------------------------------


class _QuietWebsiteHandler(http.server.SimpleHTTPRequestHandler):
    """Quiet static file handler with explicit MIME types for ES Modules & UTF-8 assets."""

    extensions_map = {
        **http.server.SimpleHTTPRequestHandler.extensions_map,
        "": "text/plain; charset=utf-8",
        ".html": "text/html; charset=utf-8",
        ".htm": "text/html; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".js": "application/javascript; charset=utf-8",
        ".mjs": "application/javascript; charset=utf-8",
        ".json": "application/json; charset=utf-8",
        ".svg": "image/svg+xml",
        ".xml": "application/xml; charset=utf-8",
        ".txt": "text/plain; charset=utf-8",
        ".webmanifest": "application/manifest+json; charset=utf-8",
        ".png": "image/png",
        ".ico": "image/x-icon",
    }

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return


class _ReusableThreadingHTTPServer(http.server.ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


class StaticWebsiteServer:
    """Thread-backed local HTTP server bound to `127.0.0.1:0` (ephemeral free port)."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root).resolve()
        self._server: _ReusableThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.url: str = ""

    def start(self) -> str:
        if not self.root.is_dir():
            raise FileNotFoundError(f"Website directory does not exist: {self.root}")
        handler = functools.partial(_QuietWebsiteHandler, directory=str(self.root))
        self._server = _ReusableThreadingHTTPServer(("127.0.0.1", 0), handler)
        host, port = self._server.server_address[:2]
        self.url = f"http://{host}:{port}"
        self._thread = threading.Thread(target=self._server.serve_forever, name="kas-website-http", daemon=True)
        self._thread.start()
        return self.url

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None

    def __enter__(self) -> str:
        return self.start()

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.stop()


@contextlib.contextmanager
def start_static_server(root: Path) -> Iterator[str]:
    """Context manager that serves `root` over HTTP on an ephemeral localhost port."""
    server = StaticWebsiteServer(root)
    url = server.start()
    try:
        yield url
    finally:
        server.stop()


# ---------------------------------------------------------------------------
# Deterministic Clipboard Spy Init Script
# ---------------------------------------------------------------------------

_CLIPBOARD_SPY_SCRIPT = """
(() => {
  window.__kasCopiedTexts = [];
  const recordCopy = (value) => {
    window.__kasCopiedTexts.push(String(value ?? ''));
  };
  const mockClipboard = {
    writeText: async (text) => {
      recordCopy(text);
      return undefined;
    },
    readText: async () => {
      return window.__kasCopiedTexts.length
        ? window.__kasCopiedTexts[window.__kasCopiedTexts.length - 1]
        : '';
    },
  };
  try {
    Object.defineProperty(navigator, 'clipboard', {
      value: mockClipboard,
      configurable: true,
      writable: true,
    });
  } catch (_err) {
    // Fallback if clipboard is non-configurable in a future Chromium build
  }
  const origExecCommand = document.execCommand ? document.execCommand.bind(document) : null;
  document.execCommand = (cmd, showUI, value) => {
    if (String(cmd).toLowerCase() === 'copy') {
      const active = document.activeElement;
      if (active && (active.tagName === 'TEXTAREA' || active.tagName === 'INPUT') && active.value) {
        recordCopy(active.value);
      } else {
        const sel = window.getSelection ? window.getSelection().toString() : '';
        if (sel) recordCopy(sel);
      }
      return true;
    }
    return origExecCommand ? origExecCommand(cmd, showUI, value) : false;
  };
})();
"""


# ---------------------------------------------------------------------------
# PageGuard: Network Interception + Error Recording + Clean Assertions
# ---------------------------------------------------------------------------


@dataclass
class PageGuard:
    """Wraps a Playwright `BrowserContext` + `Page` with deterministic routes and error guards."""

    context: BrowserContext
    page: Page
    base_url: str
    github_mode: str = "fallback_403"
    page_errors: list[str] = field(default_factory=list)
    local_http_errors: list[tuple[int, str]] = field(default_factory=list)
    console_errors: list[str] = field(default_factory=list)
    github_requests: list[str] = field(default_factory=list)
    skip_auto_clean_check: bool = False

    def set_github_mode(self, mode: str) -> None:
        """Dynamically change how `api.github.com` requests are handled within this context."""
        self.github_mode = mode

    def _attach_listeners(self) -> None:
        def _handle_fonts_css(route: Route) -> None:
            route.fulfill(status=200, content_type="text/css; charset=utf-8", body="")

        def _handle_fonts_bin(route: Route) -> None:
            route.fulfill(status=200, content_type="application/octet-stream", body=b"")

        def _handle_github_api(route: Route) -> None:
            url = route.request.url
            self.github_requests.append(url)
            mode = self.github_mode
            if mode == "fallback_403":
                route.fulfill(
                    status=403,
                    content_type="application/json; charset=utf-8",
                    body=json.dumps({"message": "API rate limit exceeded (mocked for deterministic E2E)"}),
                )
            elif mode == "fallback_500":
                route.fulfill(
                    status=500,
                    content_type="application/json; charset=utf-8",
                    body=json.dumps({"message": "Internal Server Error (mocked)"}),
                )
            elif mode == "abort":
                route.abort("failed")
            elif mode == "mock_v2100":
                path = urllib.parse.urlparse(url).path.rstrip("/")
                if path.endswith("/releases/latest"):
                    route.fulfill(
                        status=200,
                        content_type="application/json; charset=utf-8",
                        body=json.dumps(build_mock_v2100_release()),
                    )
                elif path.endswith("/releases"):
                    route.fulfill(
                        status=200,
                        content_type="application/json; charset=utf-8",
                        body=json.dumps(build_mock_releases_list()),
                    )
                else:
                    route.fulfill(
                        status=404,
                        content_type="application/json; charset=utf-8",
                        body=json.dumps({"message": "Not Found"}),
                    )
            else:
                route.abort("failed")

        def _handle_mock_sums(route: Route) -> None:
            if self.github_mode == "mock_v2100":
                route.fulfill(
                    status=200,
                    content_type="text/plain; charset=utf-8",
                    body=build_mock_v2100_sha256sums(),
                )
            else:
                route.abort("failed")

        self.context.route("https://fonts.googleapis.com/**", _handle_fonts_css)
        self.context.route("https://fonts.gstatic.com/**", _handle_fonts_bin)
        self.context.route("https://api.github.com/**", _handle_github_api)
        self.context.route(
            "https://github.com/kariusnocr/karius-academic-system/releases/download/v2.10.0/SHA256SUMS.txt",
            _handle_mock_sums,
        )

        self.page.on("pageerror", lambda exc: self.page_errors.append(str(exc)))

        def _on_response(resp: Any) -> None:
            if resp.url.startswith(self.base_url) and resp.status >= 400:
                self.local_http_errors.append((int(resp.status), str(resp.url)))

        self.page.on("response", _on_response)

        def _on_console(msg: Any) -> None:
            if msg.type != "error":
                return
            text = str(msg.text)
            loc_url = ""
            with contextlib.suppress(Exception):
                loc = msg.location
                if isinstance(loc, dict):
                    loc_url = str(loc.get("url") or "")
            # Never suppress console.error messages emitted by local website scripts.
            # Filter ONLY Chromium's network resource-load errors tied to intentionally
            # mocked `api.github.com` 403/500/abort scenarios.
            is_local_script = bool(loc_url) and loc_url.startswith(self.base_url)
            if (
                not is_local_script
                and self.github_mode in {"fallback_403", "fallback_500", "abort"}
                and text.startswith("Failed to load resource")
                and (
                    loc_url.startswith("https://api.github.com/")
                    or (loc_url == "" and not self.local_http_errors and bool(self.github_requests))
                )
            ):
                return
            self.console_errors.append(f"{text} ({loc_url})" if loc_url else text)

        self.page.on("console", _on_console)

    def goto(self, page_path: str = "index.html", *, wait_hydrated: bool = True) -> Page:
        """Navigate to a website page and wait for ES modules and network idle."""
        target = f"{self.base_url}/{page_path.lstrip('/')}" if page_path else self.base_url
        resp = self.page.goto(target, wait_until="networkidle")
        assert resp is not None, f"Navigation to {target} returned no HTTP response"
        assert resp.status == 200, f"Expected HTTP 200 for {target}, got {resp.status}"
        if wait_hydrated:
            self.page.wait_for_function("document.readyState === 'complete'", timeout=5000)
            # Allow ES modules and initial async data fetches (e.g., release-fallback.json) to settle.
            self.page.wait_for_timeout(150)
        return self.page

    def copied_texts(self) -> list[str]:
        """Return all strings copied via `navigator.clipboard.writeText` or `execCommand('copy')`."""
        return list(self.page.evaluate("() => Array.isArray(window.__kasCopiedTexts) ? window.__kasCopiedTexts : []"))

    def assert_clean(self) -> None:
        """Fail if any uncaught JS exception, local >=400 HTTP response, or unexpected console error occurred."""
        assert self.page_errors == [], f"Uncaught JS pageerror(s): {self.page_errors}"
        assert self.local_http_errors == [], f"Local HTTP >=400 error(s): {self.local_http_errors}"
        assert self.console_errors == [], f"Unexpected console.error(s): {self.console_errors}"


# ---------------------------------------------------------------------------
# Pytest Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def website_dir() -> Path:
    """Resolve `website/` root (overrideable via `KAS_WEBSITE_DIR` for isolated smoke probes)."""
    env_override = os.environ.get("KAS_WEBSITE_DIR")
    target = Path(env_override).resolve() if env_override else (REPO_ROOT / "website")
    if not target.is_dir():
        pytest.fail(f"Website directory not found: {target}. Build website/ before running website E2E tests.")
    return target


@pytest.fixture(scope="session")
def website_url(website_dir: Path) -> Iterator[str]:
    """Serve `website/` on an ephemeral localhost port for the entire E2E session."""
    with start_static_server(website_dir) as url:
        yield url


@pytest.fixture(scope="session")
def browser() -> Iterator[Browser]:
    """Launch a single headless Chromium browser for the E2E test session."""
    playwright_sync = pytest.importorskip("playwright.sync_api")
    with playwright_sync.sync_playwright() as pw:
        launched = pw.chromium.launch(headless=True)
        try:
            yield launched
        finally:
            launched.close()


@pytest.fixture()
def website_page(
    browser: Browser,
    website_url: str,
) -> Iterator[Callable[..., PageGuard]]:
    """Factory fixture creating isolated `PageGuard` instances with auto-clean teardown."""
    created: list[PageGuard] = []

    def _open(
        *,
        viewport: dict[str, int] | None = None,
        user_agent: str | None = None,
        color_scheme: str | None = None,
        github_mode: str = "fallback_403",
        install_clipboard_spy: bool = True,
        init_scripts: list[str] | None = None,
    ) -> PageGuard:
        ctx_kwargs: dict[str, Any] = {
            "viewport": viewport if viewport is not None else dict(VIEWPORT_DESKTOP),
        }
        if user_agent is not None:
            ctx_kwargs["user_agent"] = user_agent
        if color_scheme is not None:
            ctx_kwargs["color_scheme"] = color_scheme

        context = browser.new_context(**ctx_kwargs)
        if install_clipboard_spy:
            context.add_init_script(_CLIPBOARD_SPY_SCRIPT)
        for script in init_scripts or []:
            context.add_init_script(script)

        page = context.new_page()
        guard = PageGuard(
            context=context,
            page=page,
            base_url=website_url,
            github_mode=github_mode,
        )
        guard._attach_listeners()
        created.append(guard)
        return guard

    try:
        yield _open
    finally:
        errors: list[AssertionError] = []
        for guard in created:
            if not guard.skip_auto_clean_check:
                try:
                    guard.assert_clean()
                except AssertionError as exc:
                    errors.append(exc)
            with contextlib.suppress(Exception):
                guard.context.close()
        if errors:
            raise errors[0]


# ---------------------------------------------------------------------------
# Resilient Opaque-Box UI, Color, Network & Domain Helpers
# ---------------------------------------------------------------------------


def http_get(url: str, timeout: float = 5.0) -> tuple[int, dict[str, str], bytes]:
    """Perform a simple HTTP GET returning `(status_code, headers_lower, body_bytes)`."""
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            headers = {k.lower(): v for k, v in resp.headers.items()}
            return int(resp.status), headers, resp.read()
    except urllib.error.HTTPError as err:
        headers = {k.lower(): v for k, v in err.headers.items()} if err.headers else {}
        return int(err.code), headers, err.read()


def parse_rgb(color_str: str) -> tuple[int, int, int, float]:
    """Parse CSS `rgb(r, g, b)` or `rgba(r, g, b, a)` into `(r, g, b, alpha)`."""
    match = re.match(
        r"rgba?\(\s*(\d+(?:\.\d+)?)\s*,\s*(\d+(?:\.\d+)?)\s*,\s*(\d+(?:\.\d+)?)(?:\s*,\s*(\d+(?:\.\d+)?))?\s*\)",
        color_str.strip(),
    )
    if not match:
        raise ValueError(f"Unsupported CSS color format: {color_str!r}")
    r = int(round(float(match.group(1))))
    g = int(round(float(match.group(2))))
    b = int(round(float(match.group(3))))
    a = float(match.group(4)) if match.group(4) is not None else 1.0
    return r, g, b, a


def relative_luminance(rgb: tuple[int, int, int]) -> float:
    """Compute WCAG 2.1 relative luminance in `[0.0, 1.0]`."""

    def _lin(channel: int) -> float:
        c = channel / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = rgb
    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def get_body_bg_rgb(page: Page) -> tuple[int, int, int]:
    """Return effective computed background `(r, g, b)` of `body` (falling back to `html`)."""
    raw = page.evaluate(
        """() => {
            const bodyBg = getComputedStyle(document.body).backgroundColor;
            if (bodyBg && bodyBg !== 'rgba(0, 0, 0, 0)' && bodyBg !== 'transparent') return bodyBg;
            return getComputedStyle(document.documentElement).backgroundColor;
        }"""
    )
    r, g, b, _ = parse_rgb(str(raw))
    return r, g, b


def get_body_luminance(page: Page) -> float:
    """Return WCAG relative luminance of the page's computed background color."""
    return relative_luminance(get_body_bg_rgb(page))


def is_purple_hue(rgb: tuple[int, int, int]) -> bool:
    """Return True if an RGB color falls in the saturated violet/purple cliché range (hue 255°-315°)."""
    r, g, b = (c / 255.0 for c in rgb)
    mx, mn = max(r, g, b), min(r, g, b)
    delta = mx - mn
    if delta < 0.08:
        return False
    sat = delta / mx if mx > 0 else 0.0
    if sat < 0.35:
        return False
    if mx == r:
        hue = (60 * ((g - b) / delta)) % 360
    elif mx == g:
        hue = (60 * ((b - r) / delta) + 120) % 360
    else:
        hue = (60 * ((r - g) / delta) + 240) % 360
    return 255.0 <= hue <= 315.0


def wait_for_i18n_ready(page: Page, timeout_ms: int = 5000) -> None:
    """Wait until `window.KASI18n` is mounted and ready."""
    page.wait_for_function(
        "() => Boolean(window.KASI18n && typeof window.KASI18n.getLang === 'function')",
        timeout=timeout_ms,
    )


def get_tab_items(container: Locator) -> Locator:
    """Return interactive tab controls inside `container` without assuming private CSS classes."""
    role_tabs = container.locator('[role="tab"]')
    if role_tabs.count() > 0:
        return role_tabs
    buttons = container.locator("button")
    if buttons.count() > 0:
        return buttons
    return container.locator("a")


def read_text_or_value(locator: Locator) -> str:
    """Read `.input_value()` for form inputs or `.inner_text()` for display elements."""
    tag = str(locator.evaluate("el => el.tagName.toLowerCase()"))
    if tag in {"input", "textarea", "select"}:
        return locator.input_value().strip()
    return locator.inner_text().strip()


def select_v6_preset(page: Page, preset_id: str) -> None:
    """Select one of the 4 verified Chuẩn V6 presets on `#v6PresetSelect`."""
    ctrl = page.locator("#v6PresetSelect")
    tag = str(ctrl.evaluate("el => el.tagName.toLowerCase()"))
    if tag == "select":
        ctrl.select_option(value=preset_id)
    else:
        opt = ctrl.locator(f'[data-preset="{preset_id}"], [data-value="{preset_id}"], button:has-text("{preset_id}")').first
        opt.click()
    page.wait_for_timeout(80)


def toggle_v6_type(page: Page, target: str) -> None:
    """Switch `#v6TypeToggle` to `'file'` or `'folder'` resiliently across button/checkbox/select/group controls."""
    assert target in {"file", "folder"}
    ctrl = page.locator("#v6TypeToggle")
    info = ctrl.evaluate(
        """el => ({
            tag: el.tagName.toLowerCase(),
            type: (el.getAttribute('type') || '').toLowerCase(),
            checked: Boolean(el.checked),
            ariaPressed: el.getAttribute('aria-pressed'),
            dataType: (el.dataset.type || el.dataset.mode || el.dataset.kind || el.dataset.value || '').toLowerCase(),
            text: (el.textContent || '').trim().toLowerCase(),
            childControls: Array.from(el.querySelectorAll('button, input[type="radio"], [role="tab"], [role="radio"]')).map((c, idx) => ({
                idx,
                tag: c.tagName.toLowerCase(),
                value: (c.value || c.dataset.type || c.dataset.mode || c.dataset.kind || c.dataset.value || '').toLowerCase(),
                text: (c.textContent || '').trim().toLowerCase(),
                ariaLabel: (c.getAttribute('aria-label') || '').toLowerCase(),
            })),
        })"""
    )

    folder_tokens = ("folder", "dir", "thư mục", "thu muc")
    file_tokens = ("file", "tệp", "tep")
    wanted_tokens = folder_tokens if target == "folder" else file_tokens

    # Case 1: Container holding 2+ child buttons/radios
    if info["childControls"]:
        for child in info["childControls"]:
            haystack = f"{child['value']} {child['text']} {child['ariaLabel']}"
            if any(tok in haystack for tok in wanted_tokens):
                ctrl.locator('button, input[type="radio"], [role="tab"], [role="radio"]').nth(child["idx"]).click()
                page.wait_for_timeout(80)
                return

    # Case 2: <select>
    if info["tag"] == "select":
        options = ctrl.locator("option")
        for idx in range(options.count()):
            opt = options.nth(idx)
            val = (opt.get_attribute("value") or "").lower()
            txt = opt.inner_text().lower()
            if any(tok in f"{val} {txt}" for tok in wanted_tokens):
                ctrl.select_option(index=idx)
                page.wait_for_timeout(80)
                return

    # Case 3: <input type="checkbox"> (either #v6TypeToggle itself or nested inside a wrapper)
    checkbox: Locator | None = None
    if info["tag"] == "input" and info["type"] == "checkbox":
        checkbox = ctrl
    elif not info["childControls"] and ctrl.locator('input[type="checkbox"]').count() == 1:
        checkbox = ctrl.locator('input[type="checkbox"]').first

    if checkbox is not None:
        desired_checked = target == "folder"
        if bool(checkbox.is_checked()) != desired_checked:
            if checkbox.is_visible():
                checkbox.click()
            else:
                cb_id = checkbox.get_attribute("id") or ""
                clicked_label = False
                if cb_id:
                    assoc_label = page.locator(f'label[for="{cb_id}"]').first
                    if assoc_label.count() > 0 and assoc_label.is_visible():
                        assoc_label.click()
                        clicked_label = True
                if not clicked_label:
                    parent_label = checkbox.locator("xpath=ancestor::label[1]")
                    if parent_label.count() > 0 and parent_label.is_visible():
                        parent_label.click()
                        clicked_label = True
                if bool(checkbox.is_checked()) != desired_checked:
                    if desired_checked:
                        checkbox.check(force=True)
                    else:
                        checkbox.uncheck(force=True)
            page.wait_for_timeout(80)
        return

    # Case 4: Single toggle <button>
    current_mode = ""
    if info["dataType"] in {"file", "folder"}:
        current_mode = info["dataType"]
    elif info["ariaPressed"] in {"true", "false"}:
        # aria-pressed="true" indicates folder mode (toggled on from default file mode)
        current_mode = "folder" if info["ariaPressed"] == "true" else "file"
    else:
        if any(tok in info["text"] for tok in folder_tokens) and not any(tok in info["text"] for tok in file_tokens):
            current_mode = "folder"
        elif any(tok in info["text"] for tok in file_tokens) and not any(tok in info["text"] for tok in folder_tokens):
            current_mode = "file"
        else:
            # Indeterminate single button (e.g. "Tệp / Thư mục" with no data-type/aria-pressed):
            # assume default "file" mode so requesting "file" does not accidentally flip to "folder".
            current_mode = "file"

    if current_mode != target:
        ctrl.click()
        page.wait_for_timeout(80)


def expand_all_accordions(container: Locator) -> None:
    """Expand any collapsed `<details>` or `[aria-expanded='false']` controls inside `container`."""
    all_details = container.locator("details")
    for idx in range(all_details.count()):
        item = all_details.nth(idx)
        if item.get_attribute("open") is None:
            with contextlib.suppress(Exception):
                item.locator("> summary").first.click(timeout=2000)

    all_aria = container.locator("[aria-expanded]")
    for idx in range(all_aria.count()):
        ctrl = all_aria.nth(idx)
        if ctrl.get_attribute("aria-expanded") == "false":
            with contextlib.suppress(Exception):
                ctrl.click(timeout=2000)


def get_enclosing_section(locator: Locator, page: Page) -> Locator:
    """Return the enclosing `<section>` (or self), falling back to `<main>` then `<body>`."""
    sec = locator.locator("xpath=ancestor-or-self::section[1]")
    if sec.count() > 0:
        return sec
    main = locator.locator("xpath=ancestor::main[1]")
    if main.count() > 0:
        return main
    return page.locator("body")


def select_sha_asset(page: Page, asset_name: str, *, timeout_ms: int = 5000) -> str:
    """Wait for `#shaAssetSelect` hydration, select the option matching `asset_name`, and return its value/label."""
    page.wait_for_function(
        "() => document.querySelectorAll('#shaAssetSelect option').length >= 5",
        timeout=timeout_ms,
    )
    select = page.locator("#shaAssetSelect")
    options = select.locator("option")
    target_lower = asset_name.lower()
    available: list[str] = []
    for idx in range(options.count()):
        opt = options.nth(idx)
        val = (opt.get_attribute("value") or "").strip()
        txt = opt.inner_text().strip()
        available.append(f"{val!r} ({txt!r})")
        if target_lower in val.lower() or target_lower in txt.lower():
            select.select_option(index=idx)
            page.wait_for_timeout(80)
            return val if val else txt
    raise AssertionError(f"Asset {asset_name!r} not selectable in #shaAssetSelect (options: {available})")


def click_nav_link_and_wait(
    page: Page,
    link: Locator,
    expected_fragment: str | None = None,
) -> None:
    """Click a navigation link, wait reliably for full document navigation + networkidle, and await i18n hydration."""
    with page.expect_navigation(wait_until="networkidle"):
        link.click()
    page.wait_for_function("document.readyState === 'complete'", timeout=5000)
    if expected_fragment is not None:
        parsed = urllib.parse.urlparse(page.url)
        if expected_fragment == "index.html":
            assert parsed.path in {"", "/"} or "index.html" in page.url, (
                f"Expected navigation to homepage ('/' or 'index.html'), got {page.url!r}"
            )
        else:
            assert expected_fragment in page.url, (
                f"Expected {expected_fragment!r} in URL after navigation, got {page.url!r}"
            )
    wait_for_i18n_ready(page)
    page.wait_for_timeout(100)


def has_vietnamese_diacritics(text: str) -> bool:
    """Return True if `text` contains Vietnamese accented letters or `đ`/`Đ`."""
    if "đ" in text.lower():
        return True
    decomposed = unicodedata.normalize("NFD", text)
    return any(unicodedata.category(ch) == "Mn" for ch in decomposed)


def assert_no_horizontal_overflow(page: Page, *, context_label: str = "") -> None:
    """Assert the document does not overflow the viewport horizontally."""
    metrics = page.evaluate(
        "() => ({ scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth })"
    )
    assert metrics["scrollWidth"] <= metrics["innerWidth"] + 1, (
        f"Horizontal overflow detected {context_label}: "
        f"scrollWidth={metrics['scrollWidth']} > innerWidth={metrics['innerWidth']}"
    )
