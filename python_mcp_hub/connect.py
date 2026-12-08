#!/usr/bin/env python3
"""1-Click Connector & Diagnostics for Antigravity, Claude Code, Claude Desktop & Cursor.

Connects any supported AI coding platform directly to `python_mcp_hub/server.py` (100% Python,
reusing all 50 MCP tools + Digitizer Studio + Hybrid RAG + Second Brain + File Studio from
`src/karius_academic_system/` without requiring `pip install`).
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

HUB_DIR = Path(__file__).resolve().parent
REPO_ROOT = HUB_DIR.parent
SRC_DIR = REPO_ROOT / "src"
SERVER_SCRIPT = HUB_DIR / "server.py"
DEFAULT_SERVER_NAME = "karius-academic-system"

if SRC_DIR.is_dir() and str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from karius_academic_system.ai import mcp_server as kas_mcp  # noqa: E402

SUPPORTED_PLATFORMS = (
    "antigravity",
    "claude-code",
    "claude-code-project",
    "claude-desktop",
    "cursor",
    "all",
)


def resolve_platform_config_paths(
    *,
    home_dir: Optional[Path] = None,
    project_dir: Optional[Path] = None,
    platform_name: Optional[str] = None,
) -> Dict[str, Path]:
    """Return canonical MCP JSON configuration file paths for all supported AI Agent platforms."""
    home = Path(home_dir).expanduser() if home_dir is not None else Path.home()
    proj = Path(project_dir).expanduser() if project_dir is not None else Path.cwd()
    plat = (platform_name or sys.platform).lower()

    if plat.startswith("win"):
        appdata = os.environ.get("APPDATA") if home_dir is None else None
        claude_desktop_base = Path(appdata) if appdata else (home / "AppData" / "Roaming")
        claude_desktop_path = claude_desktop_base / "Claude" / "claude_desktop_config.json"
    elif plat == "darwin":
        claude_desktop_path = home / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    else:
        claude_desktop_path = home / ".config" / "Claude" / "claude_desktop_config.json"

    return {
        "antigravity": home / ".gemini" / "antigravity" / "mcp_config.json",
        "antigravity_legacy": home / ".gemini" / "mcp_config.json",
        "claude-code": home / ".claude.json",
        "claude-code-project": proj / ".mcp.json",
        "claude-desktop": claude_desktop_path,
        "cursor": home / ".cursor" / "mcp.json",
    }


def build_server_entry(
    *,
    transport: str = "stdio",
    policy: str = "read_only",
    progressive: bool = False,
    vault: str = "",
    http_port: int = 8765,
    http_token: str = "",
    python_executable: Optional[str] = None,
    platform: str = "antigravity",
) -> Dict[str, Any]:
    """Build a platform-compatible MCP server entry pointing to `python_mcp_hub/server.py`."""
    tr = str(transport or "stdio").strip().lower()
    if tr == "http":
        url = f"http://127.0.0.1:{int(http_port)}/mcp"
        headers: Dict[str, str] = {"MCP-Protocol-Version": kas_mcp.MCP_PROTOCOL_VERSION}
        if http_token.strip():
            headers["Authorization"] = f"Bearer {http_token.strip()}"
        if platform == "antigravity":
            return {"serverUrl": url, "headers": headers}
        return {"type": "http", "url": url, "headers": headers}

    py = str(python_executable or sys.executable or "python3")
    cmd_args: List[str] = [str(SERVER_SCRIPT), "serve", "--stdio", "--policy", policy]
    if progressive:
        cmd_args.append("--progressive")
    if vault.strip():
        cmd_args.extend(["--vault", vault.strip()])

    env_map: Dict[str, str] = {
        "PYTHONUTF8": "1",
        "PYTHONPATH": str(SRC_DIR),
    }
    entry: Dict[str, Any] = {
        "command": py,
        "args": cmd_args,
        "env": env_map,
    }
    if platform in {"claude-code", "claude-code-project"}:
        entry["type"] = "stdio"
    return entry


def build_claude_code_cli_command(
    *,
    server_name: str = DEFAULT_SERVER_NAME,
    scope: str = "user",
    policy: str = "read_only",
    progressive: bool = False,
    vault: str = "",
    python_executable: Optional[str] = None,
) -> str:
    """Return a ready-to-paste `claude mcp add` command for Claude Code CLI."""
    py = str(python_executable or sys.executable or "python3")
    parts = [
        "claude",
        "mcp",
        "add",
        "--transport",
        "stdio",
        "--scope",
        scope,
        "-e",
        "PYTHONUTF8=1",
        "-e",
        f"PYTHONPATH={SRC_DIR}",
        server_name,
        "--",
        py,
        str(SERVER_SCRIPT),
        "serve",
        "--stdio",
        "--policy",
        policy,
    ]
    if progressive:
        parts.append("--progressive")
    if vault.strip():
        parts.extend(["--vault", vault.strip()])
    return " ".join(shlex.quote(p) for p in parts)


def _atomic_write_json(path: Path, data: Dict[str, Any], *, backup: bool = True) -> Optional[Path]:
    path.parent.mkdir(parents=True, exist_ok=True)
    bak: Optional[Path] = None
    if backup and path.exists():
        bak = path.with_name(path.name + ".bak")
        shutil.copy2(path, bak)
    raw = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(raw)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return bak


def _expand_targets(
    platform: str,
    paths: Dict[str, Path],
    *,
    config_path: Optional[Path] = None,
) -> List[Tuple[str, Path]]:
    if config_path is not None:
        return [(platform, config_path.expanduser())]
    if platform == "all":
        return [
            ("antigravity", paths["antigravity"]),
            ("claude-code", paths["claude-code"]),
            ("claude-desktop", paths["claude-desktop"]),
            ("cursor", paths["cursor"]),
        ]
    if platform == "antigravity":
        out = [("antigravity", paths["antigravity"])]
        legacy = paths["antigravity_legacy"]
        if legacy.exists():
            out.append(("antigravity_legacy", legacy))
        return out
    return [(platform, paths[platform])]


def install_platform(
    platform: str,
    *,
    transport: str = "stdio",
    policy: str = "read_only",
    progressive: bool = False,
    vault: str = "",
    http_port: int = 8765,
    http_token: str = "",
    server_name: str = DEFAULT_SERVER_NAME,
    home_dir: Optional[Path] = None,
    project_dir: Optional[Path] = None,
    config_path: Optional[Path] = None,
    python_executable: Optional[str] = None,
    dry_run: bool = False,
    backup: bool = True,
) -> Dict[str, Any]:
    """Atomically install/merge KAS Python MCP Hub into target AI platform JSON configs."""
    paths = resolve_platform_config_paths(home_dir=home_dir, project_dir=project_dir)
    targets = _expand_targets(platform, paths, config_path=config_path)

    written: List[str] = []
    backups: List[str] = []
    entries: Dict[str, Dict[str, Any]] = {}

    for plat_key, target in targets:
        if target.exists():
            try:
                raw_text = target.read_text(encoding="utf-8")
                data = json.loads(raw_text) if raw_text.strip() else {}
            except Exception as exc:
                return {"ok": False, "detail": f"Invalid JSON in existing {target}: {exc}"}
            if not isinstance(data, dict):
                return {"ok": False, "detail": f"Root of {target} must be a JSON object."}
        else:
            data = {}

        servers = data.get("mcpServers")
        if servers is None:
            servers = {}
        elif not isinstance(servers, dict):
            return {"ok": False, "detail": f"`mcpServers` in {target} is not a JSON object."}
        else:
            servers = dict(servers)

        entry = build_server_entry(
            transport=transport,
            policy=policy,
            progressive=progressive,
            vault=vault,
            http_port=http_port,
            http_token=http_token,
            python_executable=python_executable,
            platform=plat_key,
        )
        servers[server_name] = entry
        merged = dict(data)
        merged["mcpServers"] = servers

        if not dry_run:
            bak = _atomic_write_json(target, merged, backup=backup)
            if bak is not None:
                backups.append(str(bak))
        written.append(str(target))
        entries[plat_key] = entry

    return {
        "ok": True,
        "platform": platform,
        "transport": transport,
        "policy": policy,
        "server_name": server_name,
        "dry_run": dry_run,
        "written_paths": written,
        "backups": backups,
        "entries": entries,
    }


def uninstall_platform(
    platform: str,
    *,
    server_name: str = DEFAULT_SERVER_NAME,
    home_dir: Optional[Path] = None,
    project_dir: Optional[Path] = None,
    config_path: Optional[Path] = None,
    dry_run: bool = False,
    backup: bool = True,
) -> Dict[str, Any]:
    """Remove only KAS MCP entry from target configs while preserving all other MCP servers."""
    paths = resolve_platform_config_paths(home_dir=home_dir, project_dir=project_dir)
    targets = _expand_targets(platform, paths, config_path=config_path)

    removed: List[str] = []
    untouched: List[str] = []
    backups: List[str] = []

    for _, target in targets:
        if not target.exists():
            untouched.append(str(target))
            continue
        try:
            raw = target.read_text(encoding="utf-8")
            data = json.loads(raw) if raw.strip() else {}
        except Exception as exc:
            return {"ok": False, "detail": f"Cannot parse {target}: {exc}"}
        if not isinstance(data, dict) or not isinstance(data.get("mcpServers"), dict):
            untouched.append(str(target))
            continue
        if server_name not in data["mcpServers"]:
            untouched.append(str(target))
            continue
        merged = dict(data)
        merged["mcpServers"] = {k: v for k, v in data["mcpServers"].items() if k != server_name}
        if not dry_run:
            bak = _atomic_write_json(target, merged, backup=backup)
            if bak is not None:
                backups.append(str(bak))
        removed.append(str(target))

    return {
        "ok": True,
        "platform": platform,
        "server_name": server_name,
        "removed_paths": removed,
        "untouched_paths": untouched,
        "backups": backups,
    }


def inspect_status(
    *,
    server_name: str = DEFAULT_SERVER_NAME,
    home_dir: Optional[Path] = None,
    project_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Inspect MCP connection status across Antigravity, Claude Code (user & project), Claude Desktop, and Cursor."""
    paths = resolve_platform_config_paths(home_dir=home_dir, project_dir=project_dir)
    out: Dict[str, Dict[str, Any]] = {}
    for key, p in paths.items():
        installed = False
        transport = "none"
        other_servers: List[str] = []
        if p.exists():
            try:
                data = json.loads(p.read_text(encoding="utf-8") or "{}")
                srvs = data.get("mcpServers") if isinstance(data, dict) else None
                if isinstance(srvs, dict):
                    other_servers = sorted(k for k in srvs.keys() if k != server_name)
                    entry = srvs.get(server_name)
                    if isinstance(entry, dict):
                        installed = True
                        transport = "http" if (entry.get("serverUrl") or entry.get("url")) else "stdio"
            except Exception:
                pass
        out[key] = {
            "path": str(p),
            "exists": p.exists(),
            "installed": installed,
            "transport": transport,
            "other_servers": other_servers,
        }
    return {
        "ok": True,
        "protocol_version": kas_mcp.MCP_PROTOCOL_VERSION,
        "server_script": str(SERVER_SCRIPT),
        "tools_count": len(kas_mcp.get_agent_tool_schemas()),
        "platforms": out,
    }


def run_doctor(*, timeout: float = 10.0) -> Dict[str, Any]:
    """Run a live subprocess MCP 2026-07-28 stdio handshake & tool verification against `server.py`."""
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONPATH"] = str(SRC_DIR)

    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": kas_mcp.MCP_PROTOCOL_VERSION}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {"include_all": True}},
        {"jsonrpc": "2.0", "id": 3, "method": "resources/list", "params": {}},
        {"jsonrpc": "2.0", "id": 4, "method": "prompts/list", "params": {}},
        {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "kas_list_vaults", "arguments": {}}},
    ]
    stdin_payload = "\n".join(json.dumps(r) for r in requests) + "\n"

    proc = subprocess.run(
        [sys.executable, str(SERVER_SCRIPT), "serve", "--stdio", "--policy", "read_only"],
        input=stdin_payload,
        capture_output=True,
        text=True,
        env=env,
        timeout=timeout,
        check=False,
    )
    if proc.returncode != 0:
        return {"ok": False, "detail": f"server.py exited with {proc.returncode}: {proc.stderr.strip()}"}

    lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
    responses = [json.loads(ln) for ln in lines]
    by_id = {r.get("id"): r for r in responses if isinstance(r, dict)}

    init_proto = ((by_id.get(1) or {}).get("result") or {}).get("protocolVersion")
    tools = ((by_id.get(2) or {}).get("result") or {}).get("tools") or []
    resources = ((by_id.get(3) or {}).get("result") or {}).get("resources") or []
    prompts = ((by_id.get(4) or {}).get("result") or {}).get("prompts") or []
    call_res = (by_id.get(5) or {}).get("result") or {}
    call_ok = bool(call_res and not call_res.get("isError"))

    ok = (
        init_proto == kas_mcp.MCP_PROTOCOL_VERSION
        and len(tools) == 50
        and len(resources) == 6
        and len(prompts) == 5
        and call_ok
    )
    return {
        "ok": ok,
        "protocol_version": init_proto,
        "tools_count": len(tools),
        "resources_count": len(resources),
        "prompts_count": len(prompts),
        "sample_call_ok": call_ok,
        "server_script": str(SERVER_SCRIPT),
    }


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        prog="kas-python-mcp-connect",
        description="1-Click Python MCP Hub Connector for Antigravity, Claude Code, Claude Desktop & Cursor.",
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    for cmd_name, help_text in (
        ("install", "Atomically install KAS Python MCP Hub into target AI platform config."),
        ("config", "Print ready-to-paste JSON config (and `claude mcp add` CLI command)."),
    ):
        p = sub.add_parser(cmd_name, help=help_text)
        p.add_argument("--platform", choices=list(SUPPORTED_PLATFORMS), default="antigravity")
        p.add_argument("--transport", choices=["stdio", "http"], default="stdio")
        p.add_argument("--policy", choices=list(kas_mcp.MCP_CAPABILITY_POLICIES), default="read_only")
        p.add_argument("--progressive", action="store_true")
        p.add_argument("--vault", "--kho", dest="vault", default="")
        p.add_argument("--http-port", type=int, default=8765)
        p.add_argument("--http-token", default="")
        p.add_argument("--server-name", default=DEFAULT_SERVER_NAME)
        p.add_argument("--project-dir", default="")
        if cmd_name == "install":
            p.add_argument("--config-path", default="")
            p.add_argument("--dry-run", action="store_true")

    p_un = sub.add_parser("uninstall", help="Remove KAS entry from target AI platform config.")
    p_un.add_argument("--platform", choices=list(SUPPORTED_PLATFORMS), default="antigravity")
    p_un.add_argument("--server-name", default=DEFAULT_SERVER_NAME)
    p_un.add_argument("--project-dir", default="")
    p_un.add_argument("--config-path", default="")
    p_un.add_argument("--dry-run", action="store_true")

    p_st = sub.add_parser("status", help="Inspect installation status across all supported AI platforms.")
    p_st.add_argument("--project-dir", default="")

    sub.add_parser("doctor", help="Run live MCP 2026-07-28 stdio handshake & 50-tool verification.")

    args = ap.parse_args(argv)
    proj_dir = Path(args.project_dir) if getattr(args, "project_dir", "") else None

    if args.cmd == "install":
        res = install_platform(
            args.platform,
            transport=args.transport,
            policy=args.policy,
            progressive=args.progressive,
            vault=args.vault,
            http_port=args.http_port,
            http_token=args.http_token,
            server_name=args.server_name,
            project_dir=proj_dir,
            config_path=Path(args.config_path) if args.config_path else None,
            dry_run=args.dry_run,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    if args.cmd == "config":
        plat = "claude-code" if args.platform == "all" else args.platform
        entry = build_server_entry(
            transport=args.transport,
            policy=args.policy,
            progressive=args.progressive,
            vault=args.vault,
            http_port=args.http_port,
            http_token=args.http_token,
            platform=plat,
        )
        payload: Dict[str, Any] = {"mcpServers": {args.server_name: entry}}
        if plat in {"claude-code", "claude-code-project"} and args.transport == "stdio":
            payload["claude_cli_command"] = build_claude_code_cli_command(
                server_name=args.server_name,
                scope="project" if plat == "claude-code-project" else "user",
                policy=args.policy,
                progressive=args.progressive,
                vault=args.vault,
            )
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "uninstall":
        res = uninstall_platform(
            args.platform,
            server_name=args.server_name,
            project_dir=proj_dir,
            config_path=Path(args.config_path) if args.config_path else None,
            dry_run=args.dry_run,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    if args.cmd == "status":
        print(json.dumps(inspect_status(project_dir=proj_dir), ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "doctor":
        res = run_doctor()
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
