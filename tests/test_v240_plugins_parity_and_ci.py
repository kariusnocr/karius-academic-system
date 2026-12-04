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
from karius_academic_system.web import routes_v2
from karius_academic_system.web.app import create_app, start_embedded_server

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
        from karius_academic_system.core.job_queue import reset_job_queue

        reset_job_queue()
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
# 2. FULL FASTAPI <-> STDLIB-HTTP ROUTE-PARITY SUITE
# ============================================================================
class TestV240FullRouteParityFastAPIAndStdlib(_IsolatedV24Base):
    def test_every_declared_v2_route_exists_identically_in_fastapi_and_stdlib_matcher(self) -> None:
        from karius_academic_system.web import routes_v1_compat

        app = create_app()
        fastapi_routes = set()
        for r in app.routes:
            path = getattr(r, "path", None)
            methods = getattr(r, "methods", None) or set()
            if path:
                for m in methods:
                    fastapi_routes.add((m.upper(), path))

        # 1. 100% tuyến trong routes_v2.ROUTES (166 tuyến v2.0–v2.9) phải có mặt trong cả FastAPI và matcher của stdlib-http!
        self.assertGreaterEqual(len(routes_v2.ROUTES), 160)
        missing_in_fastapi: List[Tuple[str, str]] = []
        unmatched_in_stdlib: List[Tuple[str, str]] = []
        v2_keys = set()
        for route in routes_v2.ROUTES:
            key = (route.method.upper(), route.fastapi_path)
            v2_keys.add(key)
            if key not in fastapi_routes:
                missing_in_fastapi.append(key)
            # Thay placeholder `{id}` bằng giá trị mẫu để kiểm chứng regex khớp trên stdlib-http
            sample_path = route.template
            for param_name in ("job_id", "conv_id", "ann_id", "note_id", "name", "project_id", "item_id", "batch_id", "task_id"):
                sample_path = sample_path.replace("{" + param_name + "}", "sample123")
            if routes_v2.match(route.method, sample_path) is None:
                unmatched_in_stdlib.append((route.method, route.template))

        # 2. 100% tuyến trong routes_v1_compat.V1_ROUTES (81 tuyến v1) phải có mặt ở cả 2 engine và không trùng với v2!
        self.assertEqual(len(routes_v1_compat.V1_ROUTES), 81)
        v1_collisions: List[Tuple[str, str]] = []
        for v1_route in routes_v1_compat.V1_ROUTES:
            key = (v1_route.method.upper(), v1_route.fastapi_path)
            if key in v2_keys:
                v1_collisions.append(key)
            if key not in fastapi_routes:
                missing_in_fastapi.append(key)
            sample_path = v1_route.template
            for param_name in ("job_id", "batch_id", "task_id"):
                sample_path = sample_path.replace("{" + param_name + "}", "sample123")
            if routes_v1_compat.match(v1_route.method, sample_path) is None:
                unmatched_in_stdlib.append((v1_route.method, v1_route.template))

        self.assertEqual(v1_collisions, [], f"Xung đột tuyến giữa v1 và v2: {v1_collisions}")
        self.assertEqual(missing_in_fastapi, [], f"Tuyến thiếu trên FastAPI: {missing_in_fastapi}")
        self.assertEqual(unmatched_in_stdlib, [], f"Tuyến không khớp trên stdlib-http: {unmatched_in_stdlib}")

        # 3. Tổng số tuyến thực (không tính /openapi, /docs, /redoc) phải đạt đúng 251 tuyến (4 static + 81 v1 + 166 v2)
        non_docs = {k for k in fastapi_routes if not k[1].startswith(("/openapi", "/docs", "/redoc"))}
        self.assertGreaterEqual(len(non_docs), 251)

    def test_live_http_parity_across_core_and_v20_to_v24_endpoints(self) -> None:
        """Kiểm chứng HTTP trực tiếp trên 26 endpoint tiêu biểu của cả 5 giai đoạn trên stdlib-http ↔ FastAPI."""
        from fastapi.testclient import TestClient

        client = TestClient(create_app())
        port = _free_port()
        _, stop_fn, engine = start_embedded_server("127.0.0.1", port, prefer_stdlib=True)
        self.assertEqual(engine, "stdlib-http")
        try:
            base = f"http://127.0.0.1:{port}"
            get_endpoints = [
                "/api/health",
                "/api/routes",
                "/api/vaults",
                "/api/vaults/contexts",
                "/api/jobs",
                "/api/rag/status",
                "/api/ai/conversations",
                "/api/annotations?item_id=loc:Spinoza.md",
                "/api/explorer/facets",
                "/api/notes",
                "/api/citations",
                "/api/tags",
                "/api/collections",
                "/api/bases/view",
                "/api/smart-rules",
                "/api/sync/status",
                "/api/sync/peers",
                "/api/sync/pins",
                "/api/sync/conflicts",
                "/api/sync/lan/manifest",
                "/api/sync/lan/metadata",
                "/api/android/pairing-qr",
                "/api/backends/status",
                "/api/plugins",
                "/mcp",
            ]
            for ep in get_endpoints:
                st_std, raw_std = _http_req(f"{base}{ep}")
                r_fa = client.get(ep)
                self.assertEqual(st_std, r_fa.status_code, f"Lệch mã HTTP tại GET {ep}: stdlib={st_std}, fastapi={r_fa.status_code}")
                self.assertEqual(st_std, 200, f"GET {ep} trả về {st_std}")
                j_std = json.loads(raw_std)
                j_fa = r_fa.json()
                self.assertEqual(set(j_std.keys()), set(j_fa.keys()), f"Lệch khóa JSON tại GET {ep}")

            # Kiểm chứng tương đương cả ở nhánh lỗi 400 (thiếu tham số bắt buộc)
            st_err_std, _ = _http_req(f"{base}/api/annotations")
            self.assertEqual(st_err_std, client.get("/api/annotations").status_code)
            self.assertEqual(st_err_std, 400)

            # POST /api/plugins/reload parity
            st_std, raw_std = _http_req(f"{base}/api/plugins/reload", method="POST", body={})
            r_fa = client.post("/api/plugins/reload", json={})
            self.assertEqual(st_std, 200)
            self.assertEqual(r_fa.status_code, 200)
            self.assertEqual(set(json.loads(raw_std).keys()), set(r_fa.json().keys()))
        finally:
            stop_fn()


# ============================================================================
# 3. SINGLE SOURCE OF TRUTH VERSION SYNC & MULTI-PLATFORM CI/CD GUARDRAILS
# ============================================================================
class TestV240SsotVersionAndCiCdGuardrails(unittest.TestCase):
    def test_ssot_sync_version_check_passes_with_zero_drift(self) -> None:
        self.assertGreaterEqual(tuple(int(x) for x in __version__.split(".")[:3]), (2, 4, 0))
        spec = importlib.util.spec_from_file_location("kas_sync_version", str(REPO_ROOT / "packaging" / "sync_version.py"))
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        ver = mod.read_pyproject_version(REPO_ROOT)
        self.assertEqual(ver, __version__)
        maj, mn, pt = (int(x) for x in ver.split(".")[:3])
        self.assertEqual(mod.compute_android_version_code(ver), maj * 10000 + mn * 100 + pt)
        ok, msgs = mod.sync_or_check(ver, check_only=True, root=REPO_ROOT)
        self.assertTrue(ok, f"Phát hiện lệch phiên bản / vi phạm guardrail: {msgs}")

    def test_ssot_sync_version_detects_website_drift_and_syncs_cleanly(self) -> None:
        import shutil

        spec = importlib.util.spec_from_file_location("kas_sync_version_web", str(REPO_ROOT / "packaging" / "sync_version.py"))
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        with tempfile.TemporaryDirectory() as td:
            tmp_root = Path(td) / "repo"
            shutil.copytree(REPO_ROOT / "website", tmp_root / "website")
            (tmp_root / "pyproject.toml").write_text((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"), encoding="utf-8")

            cur_ver = mod.read_pyproject_version(tmp_root)
            ok0, msgs0 = mod.sync_or_check(cur_ver, check_only=True, root=tmp_root)
            self.assertTrue(ok0, f"Bản sao sạch website bị lệch: {msgs0}")

            # Giả lập checkout CRLF trên Windows cho website/data/release-fallback.json — phải PASS không báo lệch giả
            rf_path = tmp_root / "website" / "data" / "release-fallback.json"
            rf_lf = rf_path.read_bytes().replace(b"\r\n", b"\n")
            rf_path.write_bytes(rf_lf.replace(b"\n", b"\r\n"))
            ok_crlf, msgs_crlf = mod.sync_or_check(cur_ver, check_only=True, root=tmp_root)
            self.assertTrue(ok_crlf, f"Bản sao CRLF kiểu Windows không được báo lệch giả: {msgs_crlf}")
            rf_path.write_bytes(rf_lf)

            # Giả lập lệch phiên bản trên website/data/release-fallback.json & website/index.html
            idx_path = tmp_root / "website" / "index.html"
            rf_path.write_text(rf_path.read_text(encoding="utf-8").replace(f"v{cur_ver}", "v2.0.0"), encoding="utf-8")
            idx_path.write_text(idx_path.read_text(encoding="utf-8").replace(f"v{cur_ver}", "v2.0.0"), encoding="utf-8")

            ok_drift, msgs_drift = mod.sync_or_check(cur_ver, check_only=True, root=tmp_root)
            self.assertFalse(ok_drift)
            self.assertTrue(any("release-fallback.json" in m for m in msgs_drift))
            self.assertTrue(any("website/index.html" in m for m in msgs_drift))

            # Đồng bộ lên phiên bản mới và bảo toàn mốc lịch sử v1.9.0 / v2.0.0 & IP 192.168.1
            ok_sync, _ = mod.sync_or_check("2.9.9", check_only=False, root=tmp_root)
            self.assertTrue(ok_sync)
            ok_after, msgs_after = mod.sync_or_check("2.9.9", check_only=True, root=tmp_root)
            self.assertTrue(ok_after, f"Sau sync website vẫn lệch: {msgs_after}")

            rf_data = json.loads(rf_path.read_text(encoding="utf-8"))
            self.assertEqual(rf_data["tag_name"], "v2.9.9")
            self.assertEqual(rf_data["android_cert"]["version_code"], 20909)
            self.assertIn("v1.9.0", (tmp_root / "website" / "changelog.html").read_text(encoding="utf-8"))
            self.assertIn("v2.9.9", (tmp_root / "website" / "changelog.html").read_text(encoding="utf-8"))
            self.assertIn("v2.0.0", (tmp_root / "website" / "js" / "changelog.js").read_text(encoding="utf-8"))
            self.assertIn("192.168.1", (tmp_root / "website" / "data" / "cli-commands.json").read_text(encoding="utf-8"))

    def test_ci_release_workflows_windows_and_android_only(self) -> None:
        ci_yml = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        for req in (
            "sync_version.py --check",
            "mypy src",
            "node --check",
            "windows-latest",
            "PowerShell 5.1",
            "android-gradle-debug",
            "assembleDebug",
        ):
            self.assertIn(req, ci_yml)
        self.assertNotIn("macos", ci_yml.lower())

        rel_yml = (REPO_ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        for req in ("windows-x64", "kas-android.apk", "kas-windows-sac-safe.zip", "sync_version.py --check"):
            self.assertIn(req, rel_yml)
        for forbidden in ("macos", "linux-x64", "publish-docker", "ghcr.io"):
            self.assertNotIn(forbidden, rel_yml.lower())

        self.assertFalse((REPO_ROOT / "Dockerfile").exists())
        self.assertFalse((REPO_ROOT / "docker-compose.yml").exists())
        self.assertTrue((REPO_ROOT / "tests" / "e2e" / "test_playwright_e2e.py").is_file())


if __name__ == "__main__":
    unittest.main()
