"""Unit tests for KAS v2.0.0 Plugin API v2.2 (`register_mcp_apps` & `McpAppDescriptor`)."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, Iterator, List

from karius_academic_system.core import plugins as plugins_mod
from karius_academic_system.core.plugins import (
    _CAPABILITY_HOOKS,
    PLUGIN_API_SPEC,
    KasPlugin,
    McpAppDescriptor,
    PluginRegistry,
    doctor_plugins,
)


class _LegacyV21Plugin(KasPlugin):
    """Plugin API v2.1 subclass that does NOT override `register_mcp_apps`."""

    name = "legacy-v21-plugin"
    version = "1.3.0"
    description = "Backward-compatibility v2.1 plugin fixture."
    author = "KAS Test"

    def register_file_parsers(self) -> Dict[str, Any]:
        return {".v21": lambda p: Path(p).read_text(encoding="utf-8")}


class _DuckTypedLegacyPlugin:
    """Older duck-typed plugin without `register_mcp_apps` attribute at all."""

    name = "duck-legacy-plugin"
    version = "1.0.0"

    def register_mcp_tools(self) -> List[Dict[str, Any]]:
        return []


class _ValidV22Plugin(KasPlugin):
    name = "v22-mcp-app-plugin"
    version = "2.0.0"
    description = "Plugin API v2.2 fixture registering read-only MCP Apps."
    author = "KAS Test"

    def __init__(self, descriptors: List[Any]) -> None:
        self._descriptors = descriptors

    def register_mcp_apps(self) -> List[McpAppDescriptor]:
        return self._descriptors


class _BrokenMcpAppsPlugin(KasPlugin):
    name = "broken-mcp-apps-plugin"
    version = "2.0.0"

    def register_mcp_apps(self) -> List[McpAppDescriptor]:
        raise RuntimeError("Simulated plugin failure in register_mcp_apps")


class _BrokenGeneratorPlugin(KasPlugin):
    name = "broken-gen-plugin"
    version = "2.0.0"

    def register_mcp_apps(self) -> Iterator[McpAppDescriptor]:  # type: ignore[override]
        def _gen() -> Iterator[McpAppDescriptor]:
            raise ValueError("Broken generator mid-iteration")
            yield  # pragma: no cover

        return _gen()


class TestPluginApiV22(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self._prev_cfg = os.environ.get("KAS_CONFIG_DIR")
        os.environ["KAS_CONFIG_DIR"] = str(self.root / "cfg")
        self.html_a = self.root / "panel_a.html"
        self.html_a.write_text(
            "<!doctype html><html><head>"
            "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; connect-src 'none'\">"
            "</head><body><h1>Panel A</h1></body></html>",
            encoding="utf-8",
        )
        self.html_b = self.root / "panel_b.html"
        self.html_b.write_text("<!doctype html><html><body>Panel B</body></html>", encoding="utf-8")

    def tearDown(self) -> None:
        if self._prev_cfg is None:
            os.environ.pop("KAS_CONFIG_DIR", None)
        else:
            os.environ["KAS_CONFIG_DIR"] = self._prev_cfg
        self._tmp.cleanup()

    def test_api_spec_version_nine_hooks_and_descriptor_exports(self) -> None:
        self.assertEqual(PLUGIN_API_SPEC, "2.2")
        self.assertEqual(len(_CAPABILITY_HOOKS), 9)
        self.assertEqual(_CAPABILITY_HOOKS[-1], ("mcp_apps", "register_mcp_apps"))
        self.assertIn("McpAppDescriptor", plugins_mod.__all__)

        desc = McpAppDescriptor(
            app_uri="ui://kas/plugin/demo/panel-a",
            title="Demo Panel A",
            html_bundle_path=self.html_a,
            description="Read-only demo view",
        )
        self.assertTrue(desc.read_only)
        self.assertEqual(desc.mime_type, "text/html+mcp")
        self.assertEqual(
            desc.to_dict(),
            {
                "app_uri": "ui://kas/plugin/demo/panel-a",
                "title": "Demo Panel A",
                "html_bundle_path": str(self.html_a),
                "read_only": True,
                "description": "Read-only demo view",
                "mime_type": "text/html+mcp",
            },
        )

    def test_v21_backward_compatibility(self) -> None:
        reg = PluginRegistry()
        legacy = _LegacyV21Plugin()
        self.assertEqual(legacy.register_mcp_apps(), [])

        rec_v21 = reg.register_plugin(legacy)
        rec_duck = reg.register_plugin(_DuckTypedLegacyPlugin())

        self.assertTrue(rec_v21.loaded and rec_v21.enabled)
        self.assertIn("file_parsers", rec_v21.capabilities)
        self.assertNotIn("mcp_apps", rec_v21.capabilities)
        self.assertTrue(rec_duck.loaded and rec_duck.enabled)
        self.assertEqual(reg.collect_mcp_apps(), [])

        diag = doctor_plugins(registry=reg)
        self.assertTrue(diag["ok"])
        self.assertEqual(diag["plugin_api_spec"], "2.2")
        self.assertEqual(diag["hooks_count"], 9)
        self.assertEqual(diag["active_capabilities"]["mcp_apps"], [])

    def test_v22_collect_mcp_apps_dedup_and_disable(self) -> None:
        reg = PluginRegistry()
        desc_a = McpAppDescriptor(
            app_uri="ui://kas/plugin/v22/panel-a",
            title="Panel A",
            html_bundle_path=self.html_a,
            description="Primary panel",
        )
        desc_dup = McpAppDescriptor(
            app_uri="ui://kas/plugin/v22/panel-a",
            title="Duplicate Panel A",
            html_bundle_path=self.html_b,
        )
        desc_b = McpAppDescriptor(
            app_uri="ui://kas/plugin/v22/panel-b",
            title="Panel B",
            html_bundle_path=self.html_b,
        )
        rec = reg.register_plugin(_ValidV22Plugin([desc_a, desc_dup, desc_b]))
        self.assertIn("mcp_apps", rec.capabilities)

        collected = reg.collect_mcp_apps()
        self.assertEqual(len(collected), 2)
        self.assertEqual([a.app_uri for a in collected], ["ui://kas/plugin/v22/panel-a", "ui://kas/plugin/v22/panel-b"])
        self.assertEqual(collected[0].title, "Panel A")
        self.assertEqual(collected[0].html_bundle_path, self.html_a.resolve())
        self.assertTrue(collected[0].read_only)

        diag = doctor_plugins(registry=reg)
        self.assertEqual(
            diag["active_capabilities"]["mcp_apps"],
            ["ui://kas/plugin/v22/panel-a", "ui://kas/plugin/v22/panel-b"],
        )

        # Disabling the plugin hides its MCP apps immediately
        toggled = reg.set_enabled("v22-mcp-app-plugin", False)
        self.assertTrue(toggled["ok"])
        self.assertEqual(reg.collect_mcp_apps(), [])

    def test_security_rejections_and_fault_isolation(self) -> None:
        reg = PluginRegistry()

        non_html = self.root / "script.js"
        non_html.write_text("console.log(1);", encoding="utf-8")
        dir_ending_html = self.root / "folder.html"
        dir_ending_html.mkdir()
        sub_dir = self.root / "sub"
        sub_dir.mkdir()
        traversal_path = sub_dir / ".." / "panel_a.html"

        mixed_descriptors: List[Any] = [
            # Rejected: read_only=False
            McpAppDescriptor(
                app_uri="ui://kas/plugin/sec/writable",
                title="Writable App",
                html_bundle_path=self.html_a,
                read_only=False,
            ),
            # Rejected: non-ui:// scheme (http://, https://, file://, javascript:)
            McpAppDescriptor(
                app_uri="http://evil.example/app",
                title="HTTP App",
                html_bundle_path=self.html_a,
            ),
            McpAppDescriptor(
                app_uri="https://evil.example/app",
                title="HTTPS App",
                html_bundle_path=self.html_a,
            ),
            McpAppDescriptor(
                app_uri="javascript:alert(1)",
                title="JS URI App",
                html_bundle_path=self.html_a,
            ),
            # Rejected: empty ui:// and URI traversal / whitespace
            McpAppDescriptor(
                app_uri="ui://",
                title="Empty URI",
                html_bundle_path=self.html_a,
            ),
            McpAppDescriptor(
                app_uri="ui://kas/../escape",
                title="URI Traversal",
                html_bundle_path=self.html_a,
            ),
            McpAppDescriptor(
                app_uri="ui://kas/plugin/bad uri",
                title="Whitespace URI",
                html_bundle_path=self.html_a,
            ),
            # Rejected: missing .html file
            McpAppDescriptor(
                app_uri="ui://kas/plugin/sec/missing",
                title="Missing HTML",
                html_bundle_path=self.root / "does_not_exist.html",
            ),
            # Rejected: non-.html file
            McpAppDescriptor(
                app_uri="ui://kas/plugin/sec/non-html",
                title="Non HTML",
                html_bundle_path=non_html,
            ),
            # Rejected: directory named *.html
            McpAppDescriptor(
                app_uri="ui://kas/plugin/sec/dir-html",
                title="Dir HTML",
                html_bundle_path=dir_ending_html,
            ),
            # Rejected: path traversal in html_bundle_path
            McpAppDescriptor(
                app_uri="ui://kas/plugin/sec/traversal",
                title="Path Traversal",
                html_bundle_path=traversal_path,
            ),
            # Rejected: empty title & wrong object type
            McpAppDescriptor(
                app_uri="ui://kas/plugin/sec/no-title",
                title="   ",
                html_bundle_path=self.html_a,
            ),
            {"app_uri": "ui://kas/plugin/sec/raw-dict", "title": "Dict"},
            # Accepted: single valid descriptor
            McpAppDescriptor(
                app_uri="ui://kas/plugin/sec/valid",
                title="Valid Read-Only App",
                html_bundle_path=self.html_a,
                read_only=True,
            ),
        ]

        reg.register_plugin(_BrokenMcpAppsPlugin())
        reg.register_plugin(_BrokenGeneratorPlugin())
        reg.register_plugin(_ValidV22Plugin(mixed_descriptors))

        collected = reg.collect_mcp_apps()
        self.assertEqual(len(collected), 1)
        self.assertEqual(collected[0].app_uri, "ui://kas/plugin/sec/valid")
        self.assertEqual(collected[0].html_bundle_path, self.html_a.resolve())
        self.assertTrue(collected[0].read_only)


if __name__ == "__main__":
    unittest.main()
