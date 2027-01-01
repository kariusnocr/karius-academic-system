"""WP-4.1 tests: 4 Read-Only MCP Apps Sidecars, CSP/XSS & WCAG 2.2 AA Auditor, and MCP JSON-RPC wiring."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List

import pytest

from karius_academic_system.ai import mcp_server as kas_mcp
from karius_academic_system.ai.mcp_apps import (
    MCP_APP_MIME_TYPE,
    REQUIRED_CSP_DIRECTIVES,
    audit_mcp_app_html,
    build_mcp_app_tool_result,
    list_builtin_mcp_apps,
    read_mcp_app_resource,
)
from karius_academic_system.ai.tools import assemble_core_tools

APPS_DIR = Path(__file__).resolve().parents[1] / "src" / "karius_academic_system" / "ai" / "mcp_apps"
EXPECTED_APP_URIS = (
    "ui://kas/kg-explorer.html",
    "ui://kas/bilingual-reviewer.html",
    "ui://kas/formula-qa.html",
    "ui://kas/vault-table.html",
)
EXPECTED_HTML_FILES = (
    "kg-explorer.html",
    "bilingual-reviewer.html",
    "formula-qa.html",
    "vault-table.html",
)

_MINIMAL_SAFE_HTML = (
    '<!DOCTYPE html><html lang="en"><head>'
    '<meta http-equiv="Content-Security-Policy" '
    'content="default-src \'none\'; img-src data: blob:; style-src \'self\' \'unsafe-inline\'; '
    'script-src \'self\'; connect-src \'none\'">'
    "<style>:focus-visible { outline: 2px solid #000; }</style>"
    '</head><body><main role="main" aria-label="Demo"><div aria-live="polite">OK</div></main>'
    '<script type="application/json" id="kas-app-manifest">{"appId":"demo"}</script>'
    '<script src="sidecar_bridge.js" defer></script></body></html>'
)


def _rpc(method: str, params: Dict[str, Any] | None = None, *, policy: str = "read_only") -> Dict[str, Any]:
    req: Dict[str, Any] = {"jsonrpc": "2.0", "id": 1, "method": method}
    if params is not None:
        req["params"] = params
    resp = kas_mcp.handle_mcp_jsonrpc(req, policy=policy)
    assert resp is not None
    return resp


def test_builtin_sidecars_exist_and_pass_csp_xss_wcag_audit() -> None:
    for fname in EXPECTED_HTML_FILES:
        html_path = APPS_DIR / fname
        assert html_path.is_file(), f"Missing sidecar HTML: {html_path}"
        html = html_path.read_text(encoding="utf-8")
        report = audit_mcp_app_html(html)
        assert report["ok"] is True, f"{fname} audit failed: {report}"
        assert report["violations"] == []
        assert report["wcag_ok"] is True
        assert report["wcag_issues"] == []
        assert "prefers-color-scheme: dark" in html
        assert "http://" not in html and "https://" not in html
        for directive in REQUIRED_CSP_DIRECTIVES:
            assert directive in html


def test_sidecar_bridge_js_syntax_and_safety() -> None:
    bridge = APPS_DIR / "sidecar_bridge.js"
    assert bridge.is_file()
    source = bridge.read_text(encoding="utf-8")
    for forbidden in ("eval(", "new Function(", ".innerHTML", "fetch(", "XMLHttpRequest", "WebSocket"):
        assert forbidden not in source, f"Forbidden pattern in sidecar_bridge.js: {forbidden}"

    node_exe = shutil.which("node")
    if node_exe:
        proc = subprocess.run([node_exe, "--check", str(bridge)], capture_output=True, text=True, check=False)
        assert proc.returncode == 0, proc.stderr


@pytest.mark.parametrize(
    ("mutated_html", "expected_substr"),
    [
        (_MINIMAL_SAFE_HTML.replace("<main ", '<main onclick="alert(1)" '), "inline event handler"),
        (_MINIMAL_SAFE_HTML.replace("OK", '<a href="javascript:alert(1)">bad</a>'), "javascript:"),
        (_MINIMAL_SAFE_HTML.replace("OK", "eval(payload)"), "eval()"),
        (_MINIMAL_SAFE_HTML.replace("OK", "new Function('return 1')"), "Function()"),
        (_MINIMAL_SAFE_HTML.replace("connect-src 'none'", ""), "connect-src 'none'"),
        (_MINIMAL_SAFE_HTML.replace("script-src 'self'", "script-src 'self' 'unsafe-inline'"), "unsafe-inline"),
        (_MINIMAL_SAFE_HTML.replace('src="sidecar_bridge.js"', 'src="https://cdn.example.com/app.js"'), "external CDN"),
        (_MINIMAL_SAFE_HTML.replace("</head>", '<link rel="stylesheet" href="https://cdn.example.com/a.css"></head>'), "external CDN"),
        (_MINIMAL_SAFE_HTML.replace("</body>", "<script>alert(1)</script></body>"), "Executable inline"),
    ],
)
def test_audit_mcp_app_html_rejects_unsafe_patterns(mutated_html: str, expected_substr: str) -> None:
    report = audit_mcp_app_html(mutated_html)
    assert report["ok"] is False
    assert report["violations"], f"Expected violation matching {expected_substr!r}"
    assert any(expected_substr.lower() in v.lower() for v in report["violations"]), report["violations"]


def test_audit_mcp_app_html_detects_wcag_gaps() -> None:
    no_wcag = (
        '<!DOCTYPE html><html><head>'
        '<meta http-equiv="Content-Security-Policy" '
        'content="default-src \'none\'; style-src \'self\' \'unsafe-inline\'; script-src \'self\'; connect-src \'none\'">'
        "</head><body><div>Bare</div></body></html>"
    )
    report = audit_mcp_app_html(no_wcag)
    assert report["violations"] == []
    assert report["wcag_ok"] is False
    assert report["ok"] is False
    assert len(report["wcag_issues"]) >= 3


def test_list_read_and_build_tool_result_for_all_builtin_apps() -> None:
    apps = list_builtin_mcp_apps()
    uris = [a["uri"] for a in apps]
    for expected_uri in EXPECTED_APP_URIS:
        assert expected_uri in uris

    for app in apps:
        if app["uri"] in EXPECTED_APP_URIS:
            assert app["mimeType"] == MCP_APP_MIME_TYPE
            assert app["annotations"]["readOnlyHint"] is True
            assert app["annotations"]["destructiveHint"] is False

    for app_id, expected_uri in (
        ("kg-explorer", "ui://kas/kg-explorer.html"),
        ("bilingual-reviewer", "ui://kas/bilingual-reviewer.html"),
        ("formula-qa", "ui://kas/formula-qa.html"),
        ("vault-table", "ui://kas/vault-table.html"),
    ):
        res = read_mcp_app_resource(expected_uri)
        assert res is not None
        assert res["uri"] == expected_uri
        assert res["mimeType"] == MCP_APP_MIME_TYPE
        assert res["_meta"]["ui"]["resourceUri"] == expected_uri
        assert res["_meta"]["ui"]["readOnly"] is True

        embedded = build_mcp_app_tool_result(app_id, {"sample": 42})
        assert embedded["type"] == "resource"
        assert embedded["resource"]["uri"] == expected_uri
        assert embedded["resource"]["mimeType"] == MCP_APP_MIME_TYPE
        assert embedded["_meta"]["ui"]["resourceUri"] == expected_uri
        assert embedded["_meta"]["ui"]["data"] == {"sample": 42}

    assert read_mcp_app_resource("ui://kas/does-not-exist.html") is None
    with pytest.raises(KeyError):
        build_mcp_app_tool_result("unknown-sidecar", {})


def test_plugin_mcp_apps_hook_integration_and_csp_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    from karius_academic_system.core import plugins as kas_plugins

    class _FakeRegistry:
        def collect_mcp_apps(self) -> List[Dict[str, Any]]:
            return [
                {
                    "uri": "ui://kas/plugin/demo/safe-viewer.html",
                    "app_id": "safe-viewer",
                    "name": "Demo Safe Viewer",
                    "description": "Plugin read-only viewer",
                    "plugin": "demo-plugin",
                    "html": _MINIMAL_SAFE_HTML,
                },
                {
                    "uri": "ui://kas/plugin/demo/unsafe-viewer.html",
                    "app_id": "unsafe-viewer",
                    "name": "Demo Unsafe Viewer",
                    "html": '<html lang="en"><body><button onclick="evil()">x</button></body></html>',
                },
            ]

    monkeypatch.setattr(kas_plugins, "get_plugin_registry", lambda: _FakeRegistry())
    uris = {a["uri"] for a in list_builtin_mcp_apps()}
    assert "ui://kas/plugin/demo/safe-viewer.html" in uris

    safe_res = read_mcp_app_resource("ui://kas/plugin/demo/safe-viewer.html")
    assert safe_res is not None
    assert safe_res["mimeType"] == MCP_APP_MIME_TYPE
    assert safe_res["_meta"]["ui"]["resourceUri"] == "ui://kas/plugin/demo/safe-viewer.html"

    with pytest.raises(ValueError, match="failed CSP/XSS audit"):
        read_mcp_app_resource("ui://kas/plugin/demo/unsafe-viewer.html")


def test_mcp_jsonrpc_resources_list_and_read_sidecars() -> None:
    assert len(assemble_core_tools()) == 54

    res_list = _rpc("resources/list")["result"]["resources"]
    by_uri = {r["uri"]: r for r in res_list}

    # Existing 7 kas:// resources remain intact
    kas_uris = [u for u in by_uri if u.startswith("kas://")]
    assert len(kas_uris) == 7
    assert "kas://experience/lessons" in by_uri

    # All 4 ui://kas/*.html sidecars exposed with text/html+mcp
    for uri in EXPECTED_APP_URIS:
        assert uri in by_uri
        assert by_uri[uri]["mimeType"] == MCP_APP_MIME_TYPE

        read_resp = _rpc("resources/read", {"uri": uri})
        assert "error" not in read_resp
        item = read_resp["result"]["contents"][0]
        assert item["uri"] == uri
        assert item["mimeType"] == MCP_APP_MIME_TYPE
        assert item["_meta"]["ui"]["resourceUri"] == uri
        assert item["_meta"]["ui"]["readOnly"] is True
        assert "<!DOCTYPE html>" in item["text"]

    # Unknown ui:// URI returns JSON-RPC -32602
    missing = _rpc("resources/read", {"uri": "ui://kas/missing-sidecar.html"})
    assert missing["error"]["code"] == -32602
