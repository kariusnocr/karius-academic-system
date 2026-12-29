"""Kiểm thử toàn diện tích hợp Antigravity ↔ KAS MCP 2026-07-28 (CLI, Auto-Installer, Doctor & Web API Parity)."""

from __future__ import annotations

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
from typing import Any, Dict, Optional, Tuple

from karius_academic_system.ai import (
    generate_mcp_client_config,
    get_mcp_client_paths,
    get_mcp_client_status,
    install_mcp_client,
    mcp_server,
    uninstall_mcp_client,
)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_json(url: str, method: str = "GET", body: Optional[Dict[str, Any]] = None) -> Tuple[int, Dict[str, Any]]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            return exc.code, json.loads(raw)
        except Exception:
            return exc.code, {"raw": raw}


class TestAntigravityMcpConfigAndInstaller(unittest.TestCase):
    def test_generate_config_antigravity_stdio_and_http_server_url(self) -> None:
        cfg_stdio = generate_mcp_client_config("antigravity", vault="hoc-thuat")
        entry = cfg_stdio["mcpServers"]["karius-academic-system"]
        self.assertEqual(entry["args"], ["-m", "karius_academic_system", "mcp", "serve"])
        self.assertEqual(entry["env"]["PYTHONUTF8"], "1")
        self.assertEqual(entry["env"]["PYTHONIOENCODING"], "utf-8")
        self.assertEqual(entry["env"]["KAS_VAULT"], "hoc-thuat")

        # Antigravity Streamable HTTP MUST use serverUrl (not url)
        cfg_http = generate_mcp_client_config("antigravity-http", http_port=9123)
        entry_http = cfg_http["mcpServers"]["karius-academic-system"]
        self.assertEqual(entry_http, {"serverUrl": "http://127.0.0.1:9123/mcp"})
        self.assertNotIn("url", entry_http)

        # Generic HTTP client retains backward-compatible keys
        cfg_generic_http = generate_mcp_client_config("http", http_port=9123)
        entry_gen = cfg_generic_http["mcpServers"]["karius-academic-system"]
        self.assertEqual(entry_gen["url"], "http://127.0.0.1:9123/mcp")
        self.assertEqual(entry_gen["transport"], "streamable-http")

    def test_get_mcp_client_paths_windows_and_posix(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            win_paths = get_mcp_client_paths(home_dir=tmp, platform_name="win32")
            self.assertTrue(str(win_paths["antigravity"]).endswith(os.path.join(".gemini", "antigravity", "mcp_config.json")))
            self.assertTrue(str(win_paths["antigravity_legacy"]).endswith(os.path.join(".gemini", "config", "mcp_config.json")))
            self.assertTrue(str(win_paths["claude"]).endswith(os.path.join("AppData", "Roaming", "Claude", "claude_desktop_config.json")))

            posix_paths = get_mcp_client_paths(home_dir=tmp, platform_name="linux")
            self.assertTrue(str(posix_paths["cursor"]).endswith(os.path.join(".cursor", "mcp.json")))

    def test_connect_and_mcp_server_paths_parity(self) -> None:
        from python_mcp_hub import connect as hub_connect

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            for plat in ("win32", "darwin", "linux"):
                connect_paths = hub_connect.resolve_platform_config_paths(home_dir=home, platform_name=plat)
                mcp_paths = get_mcp_client_paths(home_dir=home, platform_name=plat)
                self.assertEqual(connect_paths["antigravity"], mcp_paths["antigravity"])
                self.assertEqual(connect_paths["antigravity_legacy"], mcp_paths["antigravity_legacy"])
                self.assertEqual(connect_paths["cursor"], mcp_paths["cursor"])
                self.assertEqual(connect_paths["claude-desktop"], mcp_paths["claude"])

    def test_install_merge_backup_legacy_sync_and_uninstall(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            # Pre-populate canonical Antigravity config with another server & custom key
            primary = home / ".gemini" / "antigravity" / "mcp_config.json"
            primary.parent.mkdir(parents=True, exist_ok=True)
            primary.write_text(
                json.dumps(
                    {
                        "customFlag": True,
                        "mcpServers": {
                            "github": {"serverUrl": "https://api.githubcopilot.com/mcp/"},
                        },
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
            # Create legacy .gemini/config directory so auto-sync triggers
            legacy_dir = home / ".gemini" / "config"
            legacy_dir.mkdir(parents=True, exist_ok=True)

            # Dry-run should not modify anything
            dry = install_mcp_client("antigravity", home_dir=home, dry_run=True)
            self.assertTrue(dry["ok"])
            self.assertTrue(dry["dry_run"])
            self.assertEqual(len(dry["written_paths"]), 2)
            self.assertFalse((legacy_dir / "mcp_config.json").exists())

            # Real install merges safely, creates .bak, and syncs legacy path
            res = install_mcp_client("antigravity", transport="stdio", vault="kho-chinh", home_dir=home)
            self.assertTrue(res["ok"])
            self.assertEqual(len(res["written_paths"]), 2)
            self.assertEqual(len(res["backups"]), 1)
            self.assertTrue(Path(res["backups"][0]).exists())

            merged_primary = json.loads(primary.read_text(encoding="utf-8"))
            self.assertTrue(merged_primary["customFlag"])
            self.assertIn("github", merged_primary["mcpServers"])
            self.assertIn("karius-academic-system", merged_primary["mcpServers"])
            self.assertEqual(merged_primary["mcpServers"]["karius-academic-system"]["env"]["KAS_VAULT"], "kho-chinh")

            merged_legacy = json.loads((legacy_dir / "mcp_config.json").read_text(encoding="utf-8"))
            self.assertIn("karius-academic-system", merged_legacy["mcpServers"])

            # Status reports connected
            st = get_mcp_client_status(home_dir=home)
            self.assertTrue(st["antigravity_connected"])
            self.assertEqual(st["antigravity_transport"], "stdio")
            self.assertGreaterEqual(st["tools_count"], 45)
            self.assertEqual(st["clients"]["antigravity"]["other_servers"], ["github"])

            # Upgrade to HTTP transport (serverUrl)
            res_http = install_mcp_client("antigravity-http", http_port=8877, home_dir=home)
            self.assertTrue(res_http["ok"])
            self.assertEqual(res_http["transport"], "http")
            self.assertEqual(res_http["entry"], {"serverUrl": "http://127.0.0.1:8877/mcp"})
            self.assertEqual(res_http["status"]["antigravity_transport"], "http")

            # Uninstall removes ONLY KAS and keeps github & customFlag intact
            un = uninstall_mcp_client("antigravity", home_dir=home)
            self.assertTrue(un["ok"])
            self.assertEqual(len(un["removed_paths"]), 2)
            after = json.loads(primary.read_text(encoding="utf-8"))
            self.assertTrue(after["customFlag"])
            self.assertIn("github", after["mcpServers"])
            self.assertNotIn("karius-academic-system", after["mcpServers"])
            self.assertFalse(un["status"]["antigravity_connected"])

    def test_install_refuses_to_overwrite_corrupted_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad_cfg = Path(tmp) / "mcp_config.json"
            bad_cfg.write_text("{ broken json", encoding="utf-8")
            res = install_mcp_client("antigravity", config_path=bad_cfg)
            self.assertFalse(res["ok"])
            self.assertIn("Không thể phân tích", res["detail"])
            self.assertEqual(bad_cfg.read_text(encoding="utf-8"), "{ broken json")

    def test_cli_subcommands_install_status_doctor_uninstall(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            custom_cfg = Path(tmp) / "ag_mcp.json"

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = mcp_server.main(["install", "--client", "antigravity", "--path", str(custom_cfg), "--json"])
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertTrue(payload["ok"])
            self.assertTrue(custom_cfg.exists())

            buf_cfg = io.StringIO()
            with redirect_stdout(buf_cfg):
                rc_cfg = mcp_server.main(["config", "--client", "antigravity-http", "--port", "8765"])
            self.assertEqual(rc_cfg, 0)
            cfg_out = json.loads(buf_cfg.getvalue())
            self.assertEqual(cfg_out["mcpServers"]["karius-academic-system"]["serverUrl"], "http://127.0.0.1:8765/mcp")

            buf_doc = io.StringIO()
            with redirect_stdout(buf_doc):
                rc_doc = mcp_server.main(["doctor", "--transport", "stdio", "--json"])
            self.assertEqual(rc_doc, 0)
            doc_out = json.loads(buf_doc.getvalue())
            self.assertTrue(doc_out["ok"])
            self.assertEqual(doc_out["checks"]["stdio"]["protocol_version"], "2026-07-28")
            self.assertGreaterEqual(doc_out["checks"]["stdio"]["tools_count"], 45)

            buf_un = io.StringIO()
            with redirect_stdout(buf_un):
                rc_un = mcp_server.main(["uninstall", "--client", "antigravity", "--path", str(custom_cfg), "--json"])
            self.assertEqual(rc_un, 0)
            self.assertTrue(json.loads(buf_un.getvalue())["ok"])


if __name__ == "__main__":
    unittest.main()
