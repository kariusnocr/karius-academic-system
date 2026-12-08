"""End-to-end tests for the dedicated Python AI-Agent Hub (`python_mcp_hub/`).

Verifies:
1. Live subprocess `python_mcp_hub/server.py serve --stdio` over BOTH NDJSON and LSP Content-Length framing
   (MCP 2026-07-28 handshake, 50 canonical tools, 6 resources, 5 prompts, read_only policy enforcement).
2. Live `python_mcp_hub/server.py serve --http` stdlib Streamable HTTP server
   (Bearer auth, Origin: null -> 403, Mcp-Session-Id lifecycle, RFC 204 empty body on notifications, DELETE /mcp).
3. `python_mcp_hub/connect.py` 1-click install / status / config / uninstall / doctor across
   Antigravity, Claude Code (`~/.claude.json` & `.mcp.json`), Claude Desktop, and Cursor without clobbering
   pre-existing MCP servers.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

from python_mcp_hub import connect as hub_connect
from python_mcp_hub import server as hub_server

REPO_ROOT = Path(__file__).resolve().parents[1]
SERVER_SCRIPT = REPO_ROOT / "python_mcp_hub" / "server.py"


def test_python_mcp_hub_stdio_ndjson_and_lsp_framing() -> None:
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONPATH"] = str(REPO_ROOT / "src")

    init_msg = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2026-07-28"},
        }
    )
    list_msg = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/list",
            "params": {"include_all": True},
        }
    )
    denied_write_msg = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "kas_file_write",
                "arguments": {"path": "blocked.txt", "content": "x"},
            },
        }
    )

    # Mix LSP Content-Length (msg 1) and NDJSON (msgs 2 & 3) in one real subprocess session.
    lsp_frame = f"Content-Length: {len(init_msg.encode('utf-8'))}\r\n\r\n{init_msg}"
    stdin_payload = f"{lsp_frame}{list_msg}\n{denied_write_msg}\n".encode("utf-8")

    proc = subprocess.run(
        [sys.executable, str(SERVER_SCRIPT), "serve", "--stdio", "--policy", "read_only"],
        input=stdin_payload,
        capture_output=True,
        env=env,
        timeout=15,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr.decode("utf-8", errors="replace")
    raw_out = proc.stdout
    assert b"Content-Length:" in raw_out

    # Properly parse LSP Content-Length frame (msg 1) followed by NDJSON lines (msgs 2 & 3).
    hdr_end = raw_out.index(b"\r\n\r\n")
    cl_len = int(raw_out[:hdr_end].decode("ascii").split(":", 1)[1].strip())
    body_start = hdr_end + 4
    msg1 = json.loads(raw_out[body_start : body_start + cl_len].decode("utf-8"))
    rest_lines = [
        ln for ln in raw_out[body_start + cl_len :].decode("utf-8").splitlines() if ln.strip()
    ]
    parsed = [msg1, *(json.loads(ln) for ln in rest_lines)]
    by_id = {m.get("id"): m for m in parsed}
    assert by_id[1]["result"]["protocolVersion"] == "2026-07-28"
    tool_names = {t["name"] for t in by_id[2]["result"]["tools"]}
    assert len(tool_names) == 50
    assert {"kas_hybrid_search", "kas_studio_ocr", "kas_brain_graph"} <= tool_names
    assert by_id[3]["result"]["isError"] is True


def test_python_mcp_hub_streamable_http_security_and_sessions() -> None:
    token = "test-hub-secret-token-123"
    httpd, eff_token = hub_server.create_streamable_http_server(
        host="127.0.0.1",
        port=0,
        bearer_token=token,
        default_policy="read_only",
    )
    assert eff_token == token
    port = httpd.server_address[1]
    base_url = f"http://127.0.0.1:{port}/mcp"

    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        # 1. Origin: null MUST be rejected with 403 Forbidden
        req_bad_origin = urllib.request.Request(
            base_url,
            data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
                "Origin": "null",
            },
            method="POST",
        )
        try:
            urllib.request.urlopen(req_bad_origin, timeout=5)
            raise AssertionError("Expected 403 Forbidden for Origin: null")
        except urllib.error.HTTPError as exc:
            assert exc.code == 403

        # 2. Missing/wrong Bearer token MUST return 401 Unauthorized
        req_unauth = urllib.request.Request(
            base_url,
            data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": "Bearer wrong"},
            method="POST",
        )
        try:
            urllib.request.urlopen(req_unauth, timeout=5)
            raise AssertionError("Expected 401 Unauthorized")
        except urllib.error.HTTPError as exc:
            assert exc.code == 401

        # 3. Initialize session -> returns Mcp-Session-Id and MCP 2026-07-28
        req_init = urllib.request.Request(
            base_url,
            data=json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {"protocolVersion": "2026-07-28"},
                }
            ).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
                "Origin": "http://127.0.0.1",
            },
            method="POST",
        )
        with urllib.request.urlopen(req_init, timeout=5) as resp:
            assert resp.status == 200
            session_id = resp.headers.get("Mcp-Session-Id")
            assert session_id and session_id.startswith("mcp_")
            body = json.loads(resp.read().decode("utf-8"))
            assert body["result"]["protocolVersion"] == "2026-07-28"

        # 4. Notification MUST return strict RFC 204 No Content with ZERO body bytes
        req_notif = urllib.request.Request(
            base_url,
            data=json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
                "Mcp-Session-Id": session_id,
            },
            method="POST",
        )
        with urllib.request.urlopen(req_notif, timeout=5) as resp:
            assert resp.status == 204
            assert resp.read() == b""

        # 5. DELETE /mcp terminates the session cleanly
        req_del = urllib.request.Request(
            base_url,
            headers={"Authorization": f"Bearer {token}", "Mcp-Session-Id": session_id},
            method="DELETE",
        )
        with urllib.request.urlopen(req_del, timeout=5) as resp:
            assert resp.status == 204
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_python_mcp_hub_connect_install_status_uninstall_and_doctor(tmp_path: Path) -> None:
    fake_home = tmp_path / "home"
    fake_project = tmp_path / "project"
    fake_home.mkdir()
    fake_project.mkdir()

    # Seed pre-existing third-party server in Claude Code ~/.claude.json to verify non-destructive merge!
    claude_user_cfg = fake_home / ".claude.json"
    claude_user_cfg.write_text(
        json.dumps({"mcpServers": {"github-other": {"type": "stdio", "command": "npx"}}}),
        encoding="utf-8",
    )

    # 1. Install across ALL platforms + project-level Claude Code (.mcp.json)
    res_all = hub_connect.install_platform(
        "all",
        policy="read_only",
        home_dir=fake_home,
        project_dir=fake_project,
    )
    assert res_all["ok"] is True
    assert len(res_all["written_paths"]) == 4

    res_proj = hub_connect.install_platform(
        "claude-code-project",
        policy="safe_write",
        progressive=True,
        home_dir=fake_home,
        project_dir=fake_project,
    )
    assert res_proj["ok"] is True

    # Verify backup created & pre-existing third-party server preserved in ~/.claude.json
    assert (fake_home / ".claude.json.bak").exists()
    claude_data = json.loads(claude_user_cfg.read_text(encoding="utf-8"))
    assert "github-other" in claude_data["mcpServers"]
    assert "karius-academic-system" in claude_data["mcpServers"]
    assert claude_data["mcpServers"]["karius-academic-system"]["type"] == "stdio"
    assert claude_data["mcpServers"]["karius-academic-system"]["env"]["PYTHONPATH"] == str(REPO_ROOT / "src")

    # Verify project .mcp.json has --progressive & safe_write
    proj_data = json.loads((fake_project / ".mcp.json").read_text(encoding="utf-8"))
    proj_args = proj_data["mcpServers"]["karius-academic-system"]["args"]
    assert "--progressive" in proj_args
    assert "safe_write" in proj_args

    # 2. Status reports installed across Antigravity, Claude Code (user + project), Claude Desktop, Cursor
    st = hub_connect.inspect_status(home_dir=fake_home, project_dir=fake_project)
    assert st["ok"] is True
    assert st["tools_count"] == 50
    for plat in ("antigravity", "claude-code", "claude-code-project", "claude-desktop", "cursor"):
        assert st["platforms"][plat]["installed"] is True

    # 3. Claude Code CLI command helper
    cli_cmd = hub_connect.build_claude_code_cli_command(policy="read_only", progressive=True)
    assert "claude mcp add --transport stdio" in cli_cmd
    assert "server.py" in cli_cmd

    # 4. Uninstall Claude Code removes ONLY KAS, keeping github-other intact
    un_res = hub_connect.uninstall_platform("claude-code", home_dir=fake_home, project_dir=fake_project)
    assert un_res["ok"] is True
    after_un = json.loads(claude_user_cfg.read_text(encoding="utf-8"))
    assert "github-other" in after_un["mcpServers"]
    assert "karius-academic-system" not in after_un["mcpServers"]

    # 5. Live doctor verifies full 50-tool MCP 2026-07-28 stdio handshake!
    doc = hub_connect.run_doctor()
    assert doc["ok"] is True, doc
    assert doc["protocol_version"] == "2026-07-28"
    assert doc["tools_count"] == 50
    assert doc["resources_count"] == 6
    assert doc["prompts_count"] == 5
    assert doc["sample_call_ok"] is True
