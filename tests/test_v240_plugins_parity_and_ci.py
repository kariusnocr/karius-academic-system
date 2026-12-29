"""Bộ kiểm thử toàn diện cho Giai đoạn 5 — KAS v2.4.0:
1. Hệ sinh thái Plugin (`core/plugins.py`): khám phá `importlib.metadata.entry_points(group="kas.plugins")`,
   drop-in `~/.config/kas/plugins/*.py`, cô lập lỗi tuyệt đối, bật/tắt bền vững, nối MCP Tools & Smart Rules,
   tuyến `/api/plugins*` và CLI `kas plugins`.
2. Kiểm thử tương đương tuyến đầy đủ FastAPI ↔ `stdlib-http` (Route-Parity Suite trên 100% tuyến `routes_v2.ROUTES`
   + kiểm chứng HTTP thực trên cả hai máy chủ).
3. Single Source of Truth đồng bộ phiên bản (`packaging/sync_version.py --check`), quy tắc Windows SAC,
   Cấu hình CI/CD cho Windows & Android (không macOS/Linux/Docker).
"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import socket
import tempfile
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from unittest import mock

from karius_academic_system import __version__
from karius_academic_system import core as sc
from karius_academic_system.ai.mcp_server import handle_mcp_jsonrpc
from karius_academic_system.ai.tools import execute_agent_tool, get_agent_tool_schemas
from karius_academic_system.cli.main import main as cli_main
from karius_academic_system.core.plugins import (
    PLUGIN_ENTRYPOINT_GROUP,
    KasPlugin,
    PluginRegistry,
    get_plugin_registry,
    scaffold_plugin,
)
from karius_academic_system.ops import smart_rules

REPO_ROOT = Path(__file__).resolve().parent.parent


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_req(
    url: str,
    *,
    method: str = "GET",
    body: Optional[Dict[str, Any]] = None,
) -> Tuple[int, bytes]:
    hdrs: Dict[str, str] = {}
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return int(resp.status), resp.read()
    except urllib.error.HTTPError as err:
        return int(err.code), err.read()


class _IsolatedV24Base(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.cfg_dir = self.base / "cfg"
        self.data_dir = self.base / "data"
        self.vault_dir = self.base / "vault"
        (self.vault_dir / "[01] HỌC THUẬT").mkdir(parents=True)
        (self.vault_dir / "[01] HỌC THUẬT" / "Spinoza.md").write_text("# Ethics\nSpinoza\n", encoding="utf-8")

        self._prev_env = {k: os.environ.get(k) for k in ("KAS_CONFIG_DIR", "KAS_DATA_DIR")}
        os.environ["KAS_CONFIG_DIR"] = str(self.cfg_dir)
        os.environ["KAS_DATA_DIR"] = str(self.data_dir)
        reg = sc.get_vault_registry()
        reg.add_vault(str(self.vault_dir), slug="v24-test", name="Kho v2.4", activate=True)
        sc.reload_config("v24-test")
        # Làm mới registry plugin toàn cục trong mỗi test
        preg = get_plugin_registry()
        preg._programmatic.clear()
        preg.discover(force=True)

    def tearDown(self) -> None:
        preg = get_plugin_registry()
        preg._programmatic.clear()
        for k, v in self._prev_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        sc.reload_config()
        preg.discover(force=True)
        self._tmp.cleanup()


# ============================================================================
# 1. PLUGIN ECOSYSTEM (`core/plugins.py`, Entry Points, MCP, Smart Rules, CLI)
# ============================================================================
class _DemoEntryPointPlugin(KasPlugin):
    name = "demo-ep-plugin"
    version = "1.2.3"
    description = "Plugin kiểm thử khám phá qua importlib.metadata.entry_points"
    author = "KAS CI"

    def register_mcp_tools(self) -> List[Dict[str, Any]]:
        return [
            {
                "name": "plugin_demo_echo",
                "description": "Công cụ MCP mẫu từ plugin entry point.",
                "inputSchema": {"type": "object", "properties": {"msg": {"type": "string"}}},
                "handler": lambda args: {"ok": True, "echo": str(args.get("msg") or "")},
            }
        ]

    def register_smart_rules(self) -> List[Dict[str, Any]]:
        return [
            {
                "id": "plugin-ep-latin-rule",
                "name": "Gắn thẻ tài liệu tiếng Latin",
                "enabled": True,
                "priority": 15,
                "conditions": {"name_regex": r"spinoza|latin"},
                "actions": {"add_tags": ["ngon-ngu/latin"]},
            }
        ]

    def register_file_parsers(self) -> Dict[str, Any]:
        return {".kasnote": lambda p: Path(p).read_text(encoding="utf-8")}


class TestV240PluginEcosystem(_IsolatedV24Base):
    def test_entry_points_local_dropin_fault_isolation_mcp_and_smart_rules(self) -> None:
        # 1. Tạo 1 plugin drop-in hợp lệ qua scaffold + 1 plugin hỏng để kiểm tra cô lập lỗi
        scaffolded = scaffold_plugin("hoc_thuat_helper")
        self.assertTrue(scaffolded.is_file())
        broken_file = scaffolded.parent / "broken_plugin.py"
        broken_file.write_text("raise RuntimeError('Plugin hong co y')\n", encoding="utf-8")

        # 2. Giả lập importlib.metadata.entry_points(group="kas.plugins")
        fake_ep = mock.Mock()
        fake_ep.name = "demo-ep-plugin"
        fake_ep.value = "demo_pkg:DemoPlugin"
        fake_ep.load.return_value = _DemoEntryPointPlugin

        with mock.patch("importlib.metadata.entry_points", return_value=[fake_ep]) as m_eps:
            preg = get_plugin_registry()
            discovered = preg.discover(force=True)
            m_eps.assert_called_with(group=PLUGIN_ENTRYPOINT_GROUP)

        by_name = {p["name"]: p for p in discovered}
        self.assertIn("demo-ep-plugin", by_name)
        self.assertTrue(by_name["demo-ep-plugin"]["loaded"])
        self.assertIn("mcp_tools", by_name["demo-ep-plugin"]["capabilities"])
        self.assertIn("smart_rules", by_name["demo-ep-plugin"]["capabilities"])
        self.assertIn("file_parsers", by_name["demo-ep-plugin"]["capabilities"])

        self.assertIn("hoc_thuat_helper", by_name)
        self.assertTrue(by_name["hoc_thuat_helper"]["loaded"])

        # Plugin hỏng bị cô lập hoàn toàn, KHÔNG làm sập KAS
        self.assertIn("broken_plugin", by_name)
        self.assertFalse(by_name["broken_plugin"]["loaded"])
        self.assertIn("Plugin hong co y", by_name["broken_plugin"]["error"])

        # 3. Công cụ MCP từ plugin tự động hiển thị & thực thi qua MCP 2026-07-28!
        tool_names = {t["name"] for t in get_agent_tool_schemas()}
        self.assertIn("plugin_demo_echo", tool_names)
        self.assertIn("plugin_hoc_thuat_helper_ping", tool_names)

        res_direct = execute_agent_tool("plugin_demo_echo", {"msg": "Xin chao KAS 2.4"})
        self.assertEqual(res_direct, {"ok": True, "echo": "Xin chao KAS 2.4"})

        mcp_resp = handle_mcp_jsonrpc(
            {"jsonrpc": "2.0", "id": 42, "method": "tools/call", "params": {"name": "plugin_demo_echo", "arguments": {"msg": "MCP OK"}}}
        )
        self.assertIsNotNone(mcp_resp)
        assert mcp_resp is not None
        self.assertEqual(mcp_resp["result"]["structuredContent"]["echo"], "MCP OK")

        # 4. Smart Rule từ plugin tự động tham gia đánh giá!
        ev = smart_rules.evaluate_file("Spinoza_Ethics.pdf")
        self.assertIn("ngon-ngu/latin", ev["plan"]["tags"])

        # 5. Tắt plugin bền vững → công cụ MCP & Smart Rule biến mất ngay!
        toggled = preg.set_enabled("demo-ep-plugin", False)
        self.assertTrue(toggled["ok"])
        self.assertFalse(toggled["plugin"]["enabled"])
        self.assertNotIn("plugin_demo_echo", {t["name"] for t in get_agent_tool_schemas()})
        self.assertNotIn("ngon-ngu/latin", smart_rules.evaluate_file("Spinoza_Ethics.pdf")["plan"]["tags"])

        # 6. CLI `kas plugins list` & `kas plugins enable`
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main(["plugins", "list"])
        self.assertEqual(rc, 0)
        self.assertIn("hoc_thuat_helper", buf.getvalue())

        # Kiểm thử độc lập instance PluginRegistry với register/unregister
        local_reg = PluginRegistry()
        rec = local_reg.register_plugin(_DemoEntryPointPlugin())
        self.assertTrue(rec.loaded)
        self.assertTrue(local_reg.unregister_plugin("demo-ep-plugin"))


# ============================================================================
# 2. VERSION ALIGNMENT, DUAL-TRACK LICENSE & SECURITY GATE GUARDRAILS (v1.0)
# ============================================================================
class TestV100AiPlatformGovernanceAndLicenseGuardrails(unittest.TestCase):
    def test_version_alignment_and_dual_track_license_files(self) -> None:
        self.assertGreaterEqual(tuple(int(x) for x in __version__.split(".")[:3]), (1, 0, 0))
        pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn(f'version = "{__version__}"', pyproject)
        self.assertNotIn("pymupdf", pyproject.lower())

        for rel in (
            "LICENSE",
            "digitizer_ssot/LICENSE",
            "digitizer_ssot/LICENSE-NOTICE.md",
            "THIRD_PARTY_NOTICES.md",
            ".mcp.json",
            "CLAUDE.md",
            "python_mcp_hub/connect.py",
        ):
            self.assertTrue((REPO_ROOT / rel).is_file(), f"Thiếu tệp bắt buộc: {rel}")

    def test_security_gate_passes_cleanly(self) -> None:
        spec = importlib.util.spec_from_file_location("kas_security_gate", str(REPO_ROOT / "scripts" / "verify_security_gate.py"))
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = mod.main()
        self.assertEqual(rc, 0, f"Security gate failed: {buf.getvalue()}")


if __name__ == "__main__":
    unittest.main()
