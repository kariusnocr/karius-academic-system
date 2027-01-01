#!/usr/bin/env python3
"""1-Click Connector & Diagnostics for Antigravity, OpenAI Codex, Claude Code, Claude Desktop, Cursor, Gemini CLI & Windsurf.

Connects any supported AI coding/agent platform directly to `python_mcp_hub/server.py` (100% Python,
exposing all 53 lean core MCP 2026-07-28 tools (+ optional plugin tools), 7 resources including `kas://experience/lessons`,
Digitizer Studio, Hybrid RAG v2, Second Brain, Experience Store & File Studio without compilation or external HTTP frameworks).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

HUB_DIR = Path(__file__).resolve().parent
REPO_ROOT = HUB_DIR.parent
SRC_DIR = REPO_ROOT / "src"
SERVER_SCRIPT = HUB_DIR / "server.py"
DEFAULT_SERVER_NAME = "karius-academic-system"

if SRC_DIR.is_dir() and str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import contextlib

from karius_academic_system.ai import mcp_server as kas_mcp  # noqa: E402

TOML_PLATFORMS = frozenset({"codex", "codex-project"})
SUPPORTED_PLATFORMS = (
    "antigravity", "codex", "codex-project", "claude-code", "claude-code-project",
    "claude-desktop", "cursor", "gemini-cli", "windsurf", "all",
)


def resolve_platform_config_paths(
    *, home_dir: Optional[Path] = None, project_dir: Optional[Path] = None, platform_name: Optional[str] = None,
) -> Dict[str, Path]:
    """Return canonical MCP configuration file paths for all supported AI Agent platforms."""
    home = Path(home_dir).expanduser() if home_dir is not None else Path.home()
    proj = Path(project_dir).expanduser() if project_dir is not None else Path.cwd()
    plat = (platform_name or sys.platform).lower()
    if plat.startswith("win"):
        appdata = os.environ.get("APPDATA") if home_dir is None else None
        claude_desktop_path = (Path(appdata) if appdata else (home / "AppData" / "Roaming")) / "Claude" / "claude_desktop_config.json"
    elif plat == "darwin":
        claude_desktop_path = home / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    else:
        claude_desktop_path = home / ".config" / "Claude" / "claude_desktop_config.json"
    return {
        "antigravity": home / ".gemini" / "antigravity" / "mcp_config.json",
        "antigravity_legacy": home / ".gemini" / "config" / "mcp_config.json",
        "codex": home / ".codex" / "config.toml",
        "codex-project": proj / ".codex" / "config.toml",
        "claude-code": home / ".claude.json",
        "claude-code-project": proj / ".mcp.json",
        "claude-desktop": claude_desktop_path,
        "cursor": home / ".cursor" / "mcp.json",
        "gemini-cli": home / ".gemini" / "settings.json",
        "windsurf": home / ".codeium" / "windsurf" / "mcp_config.json",
    }


def _resolve_progressive_flag(progressive: bool = False, discovery: str = "") -> bool:
    return bool(progressive) or str(discovery or "").strip().lower() == "progressive"


def build_server_entry(
    *, transport: str = "stdio", policy: str = "read_only", progressive: bool = False, discovery: str = "",
    vault: str = "", http_port: int = 8765, http_token: str = "",
    python_executable: Optional[str] = None, platform: str = "antigravity",
) -> Dict[str, Any]:
    """Build a platform-compatible MCP server entry pointing to `python_mcp_hub/server.py`."""
    use_progressive = _resolve_progressive_flag(progressive, discovery)
    if str(transport or "stdio").strip().lower() == "http":
        url = f"http://127.0.0.1:{int(http_port)}/mcp"
        headers: Dict[str, str] = {"MCP-Protocol-Version": kas_mcp.MCP_PROTOCOL_VERSION}
        if http_token.strip():
            headers["Authorization"] = f"Bearer {http_token.strip()}"
        if platform == "antigravity":
            return {"serverUrl": url, "headers": headers}
        if platform in TOML_PLATFORMS:
            return {"url": url, "http_headers": headers}
        return {"type": "http", "url": url, "headers": headers}

    cmd_args: List[str] = [str(SERVER_SCRIPT), "serve", "--stdio", "--policy", policy]
    if use_progressive:
        cmd_args.append("--progressive")
    if vault.strip():
        cmd_args.extend(["--vault", vault.strip()])
    entry: Dict[str, Any] = {
        "command": str(python_executable or sys.executable or "python3"),
        "args": cmd_args,
        "env": {"PYTHONUTF8": "1", "PYTHONPATH": str(SRC_DIR)},
    }
    if platform in {"claude-code", "claude-code-project"}:
        entry["type"] = "stdio"
    return entry


def _toml_quote(value: str) -> str:
    return json.dumps(str(value), ensure_ascii=False)


def _toml_key_segment(name: str) -> str:
    return name if re.fullmatch(r"[A-Za-z0-9_-]+", name) else _toml_quote(name)


def render_codex_toml_block(server_name: str, entry: Dict[str, Any]) -> str:
    """Render an OpenAI Codex `[mcp_servers.<name>]` TOML table block."""
    key_seg = _toml_key_segment(server_name)
    lines = [f"[mcp_servers.{key_seg}]"]
    if "url" in entry:
        lines.append(f"url = {_toml_quote(entry['url'])}")
        if isinstance(hdrs := entry.get("http_headers"), dict) and hdrs:
            lines.extend(["", f"[mcp_servers.{key_seg}.http_headers]", *(f"{_toml_key_segment(str(k))} = {_toml_quote(str(v))}" for k, v in hdrs.items())])
    else:
        lines.append(f"command = {_toml_quote(entry['command'])}")
        lines.append(f"args = [{', '.join(_toml_quote(str(a)) for a in (entry.get('args') or []))}]")
        if isinstance(env_map := entry.get("env"), dict) and env_map:
            lines.extend(["", f"[mcp_servers.{key_seg}.env]", *(f"{_toml_key_segment(str(k))} = {_toml_quote(str(v))}" for k, v in env_map.items())])
    return "\n".join(lines) + "\n"


def _strip_codex_server_tables(raw_toml: str, server_name: str) -> Tuple[str, bool]:
    """Remove only `[mcp_servers.<server_name>]` and its subtables while preserving all other TOML content."""
    key_seg, quoted = _toml_key_segment(server_name), _toml_quote(server_name)
    target_prefixes = (f"mcp_servers.{key_seg}", f"mcp_servers.{quoted}", f"mcp_servers.{server_name}")
    out_lines: List[str] = []
    skipping, found = False, False
    header_rx = re.compile(r"^\s*\[([^\[\]]+)\]\s*(?:#.*)?$")
    for line in raw_toml.splitlines(keepends=True):
        if m := header_rx.match(line):
            hdr = m.group(1).strip()
            if any(hdr == p or hdr.startswith(p + ".") for p in target_prefixes):
                skipping, found = True, True
                continue
            skipping = False
        if not skipping:
            out_lines.append(line)
    return re.sub(r"\n{3,}", "\n\n", "".join(out_lines)), found


def build_claude_code_cli_command(
    *, server_name: str = DEFAULT_SERVER_NAME, scope: str = "user", policy: str = "read_only",
    progressive: bool = False, discovery: str = "", vault: str = "", python_executable: Optional[str] = None,
) -> str:
    py = str(python_executable or sys.executable or "python3")
    parts = ["claude", "mcp", "add", "--transport", "stdio", "--scope", scope, "-e", "PYTHONUTF8=1", "-e", f"PYTHONPATH={SRC_DIR}", server_name, "--", py, str(SERVER_SCRIPT), "serve", "--stdio", "--policy", policy]
    if _resolve_progressive_flag(progressive, discovery):
        parts.append("--progressive")
    if vault.strip():
        parts.extend(["--vault", vault.strip()])
    return " ".join(shlex.quote(p) for p in parts)


def build_codex_cli_command(
    *, server_name: str = DEFAULT_SERVER_NAME, policy: str = "read_only",
    progressive: bool = False, discovery: str = "", vault: str = "", python_executable: Optional[str] = None,
) -> str:
    py = str(python_executable or sys.executable or "python3")
    parts = ["codex", "mcp", "add", server_name, "--env", "PYTHONUTF8=1", "--env", f"PYTHONPATH={SRC_DIR}", "--", py, str(SERVER_SCRIPT), "serve", "--stdio", "--policy", policy]
    if _resolve_progressive_flag(progressive, discovery):
        parts.append("--progressive")
    if vault.strip():
        parts.extend(["--vault", vault.strip()])
    return " ".join(shlex.quote(p) for p in parts)


def _atomic_write_text(path: Path, text: str, *, backup: bool = True) -> Optional[Path]:
    path.parent.mkdir(parents=True, exist_ok=True)
    bak = path.with_name(path.name + ".bak") if (backup and path.exists()) else None
    if bak is not None:
        shutil.copy2(path, bak)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        os.replace(tmp_name, path)
    except Exception:
        with contextlib.suppress(OSError):
            os.unlink(tmp_name)
        raise
    return bak


def _atomic_write_json(path: Path, data: Dict[str, Any], *, backup: bool = True) -> Optional[Path]:
    return _atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n", backup=backup)


def _expand_targets(platform: str, paths: Dict[str, Path], *, config_path: Optional[Path] = None) -> List[Tuple[str, Path]]:
    if config_path is not None:
        return [(platform, config_path.expanduser())]
    if platform == "all":
        return [(k, paths[k]) for k in ("antigravity", "codex", "claude-code", "claude-desktop", "cursor", "gemini-cli", "windsurf")]
    if platform == "antigravity":
        out = [("antigravity", paths["antigravity"])]
        if paths["antigravity_legacy"].exists() or paths["antigravity_legacy"].parent.exists():
            out.append(("antigravity_legacy", paths["antigravity_legacy"]))
        return out
    return [(platform, paths[platform])]


def _is_toml_target(plat_key: str, target: Path) -> bool:
    return plat_key in TOML_PLATFORMS or target.suffix.lower() == ".toml"


def _merge_toml_target(target: Path, server_name: str, entry: Dict[str, Any], *, dry_run: bool, backup: bool) -> Tuple[Optional[str], Optional[Path]]:
    existing = target.read_text(encoding="utf-8") if target.exists() else ""
    if existing:
        try:
            tomllib.loads(existing)
        except Exception as exc:
            return f"Invalid TOML in existing {target}: {exc}", None
    cleaned, _ = _strip_codex_server_tables(existing, server_name)
    block = render_codex_toml_block(server_name, entry)
    merged_toml = (cleaned.rstrip() + "\n\n" + block) if cleaned.strip() else block
    try:
        tomllib.loads(merged_toml)
    except Exception as exc:
        return f"Generated invalid TOML for {target}: {exc}", None
    bak = _atomic_write_text(target, merged_toml, backup=backup) if not dry_run else None
    return None, bak


def _merge_json_target(target: Path, server_name: str, entry: Dict[str, Any], *, dry_run: bool, backup: bool) -> Tuple[Optional[str], Optional[Path]]:
    data: Any = {}
    if target.exists():
        try:
            raw_text = target.read_text(encoding="utf-8")
            data = json.loads(raw_text) if raw_text.strip() else {}
        except Exception as exc:
            return f"Invalid JSON in existing {target}: {exc}", None
        if not isinstance(data, dict):
            return f"Root of {target} must be a JSON object.", None
    servers = data.get("mcpServers")
    if servers is not None and not isinstance(servers, dict):
        return f"`mcpServers` in {target} is not a JSON object.", None
    merged = {**data, "mcpServers": {**(servers or {}), server_name: entry}}
    bak = _atomic_write_json(target, merged, backup=backup) if not dry_run else None
    return None, bak


def install_platform(
    platform: str, *, transport: str = "stdio", policy: str = "read_only", progressive: bool = False, discovery: str = "",
    vault: str = "", http_port: int = 8765, http_token: str = "", server_name: str = DEFAULT_SERVER_NAME,
    home_dir: Optional[Path] = None, project_dir: Optional[Path] = None, config_path: Optional[Path] = None,
    python_executable: Optional[str] = None, dry_run: bool = False, backup: bool = True,
) -> Dict[str, Any]:
    """Atomically install/merge KAS Python MCP Hub into target AI platform JSON or TOML configs."""
    use_progressive = _resolve_progressive_flag(progressive, discovery)
    eff_discovery = "progressive" if use_progressive else "flat"
    paths = resolve_platform_config_paths(home_dir=home_dir, project_dir=project_dir)
    written, backups, entries = [], [], {}
    for plat_key, target in _expand_targets(platform, paths, config_path=config_path):
        entry = build_server_entry(transport=transport, policy=policy, progressive=use_progressive, discovery=eff_discovery, vault=vault, http_port=http_port, http_token=http_token, python_executable=python_executable, platform=plat_key)
        err, bak = (_merge_toml_target if _is_toml_target(plat_key, target) else _merge_json_target)(target, server_name, entry, dry_run=dry_run, backup=backup)
        if err:
            return {"ok": False, "detail": err}
        if bak is not None:
            backups.append(str(bak))
        written.append(str(target))
        entries[plat_key] = entry
    return {"ok": True, "platform": platform, "transport": transport, "policy": policy, "discovery": eff_discovery, "server_name": server_name, "dry_run": dry_run, "written_paths": written, "backups": backups, "entries": entries}


def uninstall_platform(
    platform: str, *, server_name: str = DEFAULT_SERVER_NAME, home_dir: Optional[Path] = None,
    project_dir: Optional[Path] = None, config_path: Optional[Path] = None, dry_run: bool = False, backup: bool = True,
) -> Dict[str, Any]:
    """Remove only KAS MCP entry from target configs while preserving all other MCP servers."""
    paths = resolve_platform_config_paths(home_dir=home_dir, project_dir=project_dir)
    removed, untouched, backups = [], [], []
    for plat_key, target in _expand_targets(platform, paths, config_path=config_path):
        if not target.exists():
            untouched.append(str(target))
            continue
        if _is_toml_target(plat_key, target):
            raw_toml = target.read_text(encoding="utf-8")
            try:
                tomllib.loads(raw_toml)
            except Exception as exc:
                return {"ok": False, "detail": f"Cannot parse TOML {target}: {exc}"}
            cleaned, found = _strip_codex_server_tables(raw_toml, server_name)
            if not found:
                untouched.append(str(target))
                continue
            if not dry_run and (bak := _atomic_write_text(target, (cleaned.strip() + "\n") if cleaned.strip() else "", backup=backup)) is not None:
                backups.append(str(bak))
            removed.append(str(target))
            continue
        try:
            raw = target.read_text(encoding="utf-8")
            data = json.loads(raw) if raw.strip() else {}
        except Exception as exc:
            return {"ok": False, "detail": f"Cannot parse {target}: {exc}"}
        if not isinstance(data, dict) or not isinstance(data.get("mcpServers"), dict) or server_name not in data["mcpServers"]:
            untouched.append(str(target))
            continue
        merged = {**data, "mcpServers": {k: v for k, v in data["mcpServers"].items() if k != server_name}}
        if not dry_run and (bak := _atomic_write_json(target, merged, backup=backup)) is not None:
            backups.append(str(bak))
        removed.append(str(target))
    return {"ok": True, "platform": platform, "server_name": server_name, "removed_paths": removed, "untouched_paths": untouched, "backups": backups}


def inspect_status(*, server_name: str = DEFAULT_SERVER_NAME, home_dir: Optional[Path] = None, project_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Inspect MCP connection status across Antigravity, Codex, Claude Code, Claude Desktop, Cursor, Gemini CLI & Windsurf."""
    paths = resolve_platform_config_paths(home_dir=home_dir, project_dir=project_dir)
    out: Dict[str, Dict[str, Any]] = {}
    for key, p in paths.items():
        installed, transport, other_servers = False, "none", []
        if p.exists():
            try:
                parsed = tomllib.loads(p.read_text(encoding="utf-8") or "") if _is_toml_target(key, p) else json.loads(p.read_text(encoding="utf-8") or "{}")
                srvs = (parsed.get("mcp_servers") if _is_toml_target(key, p) else parsed.get("mcpServers")) if isinstance(parsed, dict) else None
                if isinstance(srvs, dict):
                    other_servers = sorted(k for k in srvs if k != server_name)
                    if isinstance(entry := srvs.get(server_name), dict):
                        installed = True
                        transport = "http" if (entry.get("serverUrl") or entry.get("url")) else "stdio"
            except Exception:
                pass
        out[key] = {"path": str(p), "exists": p.exists(), "installed": installed, "transport": transport, "other_servers": other_servers}
    return {"ok": True, "protocol_version": kas_mcp.MCP_PROTOCOL_VERSION, "server_script": str(SERVER_SCRIPT), "tools_count": len(kas_mcp.get_agent_tool_schemas()), "platforms": out}


def _check_stdio_entry_health(entry: Dict[str, Any], report: Dict[str, Any]) -> None:
    cmd = str(entry.get("command") or "").strip()
    report["command"] = cmd
    if not cmd:
        report["command_exists"], report["healthy"] = False, False
        report["issues"].append("Missing `command` in stdio MCP entry.")
    else:
        cmd_path = Path(cmd)
        if cmd_path.is_absolute() or any(sep in cmd for sep in ("/", "\\")):
            report["command_exists"] = cmd_path.exists()
            if not cmd_path.exists():
                report["healthy"] = False
                if any(tok in cmd.lower() for tok in (".venv", "venv", "virtualenv", "conda")):
                    report["venv_broken"] = True
                    report["issues"].append(f"Broken virtualenv Python executable: {cmd}")
                else:
                    report["issues"].append(f"Configured command does not exist on disk: {cmd}")
        else:
            report["command_exists"] = shutil.which(cmd) is not None
            if not report["command_exists"]:
                report["healthy"] = False
                report["issues"].append(f"Command `{cmd}` not found on PATH.")
    if isinstance(raw_args := entry.get("args"), list) and (py_targets := [str(a) for a in raw_args if str(a).lower().endswith(".py")]):
        srv_arg = py_targets[0]
        srv_p = Path(srv_arg)
        srv_exists = srv_p.is_file() if srv_p.is_absolute() else (REPO_ROOT / srv_p).is_file()
        report["server_script"], report["server_script_exists"] = srv_arg, srv_exists
        if not srv_exists:
            report["healthy"] = False
            report["issues"].append(f"Configured MCP server script missing: {srv_arg}")
    if isinstance(env_obj := entry.get("env"), dict) and env_obj.get("PYTHONPATH"):
        pypath = str(env_obj["PYTHONPATH"]).strip()
        report["pythonpath"] = pypath
        first_entry = pypath.split(os.pathsep)[0].strip() if pypath else ""
        if first_entry:
            report["pythonpath_exists"] = Path(first_entry).exists()
            if not report["pythonpath_exists"]:
                report["healthy"] = False
                report["issues"].append(f"Configured PYTHONPATH directory does not exist: {first_entry}")


def _inspect_client_config_health(plat_key: str, path: Path, *, server_name: str = DEFAULT_SERVER_NAME) -> Dict[str, Any]:
    is_toml = _is_toml_target(plat_key, path)
    report: Dict[str, Any] = {
        "platform": plat_key, "path": str(path), "format": "toml" if is_toml else "json", "exists": path.exists(),
        "syntax_valid": True, "installed": False, "transport": "none", "command": "", "command_exists": None,
        "server_script": "", "server_script_exists": None, "pythonpath": "", "pythonpath_exists": None,
        "venv_broken": False, "healthy": True, "issues": [], "remediation": [],
    }
    if not path.exists():
        return report
    raw_text = path.read_text(encoding="utf-8", errors="replace")
    try:
        parsed: Any = (tomllib.loads(raw_text) if is_toml else json.loads(raw_text)) if raw_text.strip() else {}
    except Exception as exc:
        report.update(syntax_valid=False, healthy=False)
        report["issues"].append(f"Invalid {'TOML' if is_toml else 'JSON'} syntax: {exc}")
        report["remediation"].append(f"Fix syntax in {path} (or restore from {path}.bak if present).")
        return report
    if not isinstance(parsed, dict):
        report.update(syntax_valid=False, healthy=False)
        report["issues"].append("Config root must be an object/table.")
        report["remediation"].append(f"Ensure {path} has a valid root object/table.")
        return report
    servers = parsed.get("mcp_servers") if is_toml else parsed.get("mcpServers")
    if not isinstance(servers, dict) or not isinstance(servers.get(server_name), dict):
        return report
    entry = servers[server_name]
    report["installed"] = True
    install_plat = "antigravity" if plat_key == "antigravity_legacy" else plat_key
    reinstall_cmd = f"python3 python_mcp_hub/connect.py install --platform {install_plat} --policy read_only"
    if entry.get("serverUrl") or entry.get("url"):
        report["transport"] = "http"
        url_val = str(entry.get("serverUrl") or entry.get("url") or "").strip()
        parsed_url = urlparse(url_val)
        is_loopback = (
            parsed_url.scheme.lower() in {"http", "https"}
            and (parsed_url.hostname or "").lower() in {"127.0.0.1", "localhost", "::1"}
            and parsed_url.username is None
            and parsed_url.password is None
        )
        if not is_loopback:
            report["healthy"] = False
            report["issues"].append(f"Non-loopback HTTP MCP URL configured: {url_val}")
            report["remediation"].append(reinstall_cmd)
        return report
    report["transport"] = "stdio"
    _check_stdio_entry_health(entry, report)
    if not report["healthy"]:
        report["remediation"].append(reinstall_cmd)
    return report


def run_doctor_all_installed(
    *, server_name: str = DEFAULT_SERVER_NAME, home_dir: Optional[Path] = None,
    project_dir: Optional[Path] = None, platform_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Audit every supported AI client config present on disk for syntax, Python/venv & server.py path integrity."""
    paths = resolve_platform_config_paths(home_dir=home_dir, project_dir=project_dir, platform_name=platform_name)
    clients: Dict[str, Dict[str, Any]] = {}
    remediation_commands: List[str] = []
    checked = installed = healthy = broken = 0
    for plat_key, cfg_path in paths.items():
        if not cfg_path.exists():
            continue
        checked += 1
        info = _inspect_client_config_health(plat_key, cfg_path, server_name=server_name)
        clients[plat_key] = info
        installed += 1 if info["installed"] else 0
        if info["healthy"]:
            healthy += 1
        else:
            broken += 1
            remediation_commands.extend(cmd for cmd in info["remediation"] if cmd not in remediation_commands)
    return {"ok": broken == 0, "mode": "all_installed", "server_name": server_name, "checked_count": checked, "installed_count": installed, "healthy_count": healthy, "broken_count": broken, "clients": clients, "remediation_commands": remediation_commands}


def run_doctor(
    *, timeout: float = 10.0, all_installed: bool = False, discovery: str = "flat", server_name: str = DEFAULT_SERVER_NAME,
    home_dir: Optional[Path] = None, project_dir: Optional[Path] = None, platform_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Run a live subprocess MCP 2026-07-28 stdio handshake & tool/resource verification against `server.py`."""
    eff_discovery = "progressive" if str(discovery or "").strip().lower() == "progressive" else "flat"
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONPATH": str(SRC_DIR)}
    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": kas_mcp.MCP_PROTOCOL_VERSION, "capabilities": {"sampling": {}, "elicitation": {}}}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {"include_all": True}},
        {"jsonrpc": "2.0", "id": 3, "method": "resources/list", "params": {}},
        {"jsonrpc": "2.0", "id": 4, "method": "prompts/list", "params": {}},
        {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "kas_list_vaults", "arguments": {}}},
    ]
    cmd = [sys.executable, str(SERVER_SCRIPT), "serve", "--stdio", "--policy", "read_only", "--discovery", eff_discovery]
    proc = subprocess.run(
        cmd,
        input="\n".join(json.dumps(r) for r in requests) + "\n",
        capture_output=True, text=True, env=env, timeout=timeout, check=False,
    )
    if proc.returncode != 0:
        return {"ok": False, "detail": f"server.py exited with {proc.returncode}: {proc.stderr.strip()}"}

    by_id = {r.get("id"): r for ln in proc.stdout.splitlines() if ln.strip() and isinstance((r := json.loads(ln.strip())), dict)}
    init_res = (by_id.get(1) or {}).get("result") or {}
    init_proto = init_res.get("protocolVersion")
    tools = ((by_id.get(2) or {}).get("result") or {}).get("tools") or []
    resources = ((by_id.get(3) or {}).get("result") or {}).get("resources") or []
    prompts = ((by_id.get(4) or {}).get("result") or {}).get("prompts") or []
    call_res = (by_id.get(5) or {}).get("result") or {}
    call_ok = bool(call_res and not call_res.get("isError"))

    expected_tools = len(kas_mcp.get_progressive_bootstrap_tools()) if eff_discovery == "progressive" else len(kas_mcp.get_agent_tool_schemas())
    expected_resources = len(kas_mcp._mcp_resources())
    expected_prompts = len(kas_mcp._mcp_prompts())
    has_exp_resource = any(str(r.get("uri") or "") == "kas://experience/lessons" for r in resources if isinstance(r, dict))
    tools_ok = (len(tools) == expected_tools) if eff_discovery == "progressive" else (len(tools) == expected_tools and len(tools) >= 50)
    ok = (
        init_proto == kas_mcp.MCP_PROTOCOL_VERSION
        and tools_ok
        and len(resources) == expected_resources
        and has_exp_resource
        and len(prompts) == expected_prompts
        and call_ok
    )
    result: Dict[str, Any] = {
        "ok": ok, "protocol_version": init_proto, "discovery_mode": eff_discovery, "tools_count": len(tools),
        "resources_count": len(resources), "prompts_count": len(prompts),
        "sample_call_ok": call_ok, "has_experience_lessons_resource": has_exp_resource,
        "client_capabilities_negotiated": init_res.get("clientCapabilities") or {},
        "server_script": str(SERVER_SCRIPT),
    }
    if all_installed:
        installed_diag = run_doctor_all_installed(server_name=server_name, home_dir=home_dir, project_dir=project_dir, platform_name=platform_name)
        result.update(installed_clients=installed_diag, remediation_commands=installed_diag["remediation_commands"], ok=bool(ok and installed_diag["ok"]))
    return result


def _build_cli_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="kas-connect", description="1-Click Python MCP Hub Connector for Antigravity, OpenAI Codex, Claude Code, Claude Desktop, Cursor, Gemini CLI & Windsurf.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for cmd_name, help_text, aliases in (
        ("install", "Atomically install KAS Python MCP Hub into target AI platform config.", []),
        ("config", "Print ready-to-paste JSON/TOML config (and CLI add commands).", ["print"]),
    ):
        p = sub.add_parser(cmd_name, aliases=aliases, help=help_text)
        p.add_argument("--platform", "--client", dest="platform", choices=list(SUPPORTED_PLATFORMS), default="antigravity")
        p.add_argument("--transport", choices=["stdio", "http"], default="stdio")
        p.add_argument("--policy", choices=list(kas_mcp.MCP_CAPABILITY_POLICIES), default="read_only")
        p.add_argument("--progressive", action="store_true", help="Alias for --discovery progressive (~92.5% startup token reduction).")
        p.add_argument("--discovery", choices=["flat", "progressive"], default="", help="Tool discovery mode (`progressive` recommended to save ~92.5% startup tokens).")
        p.add_argument("--vault", "--kho", dest="vault", default="")
        p.add_argument("--http-port", type=int, default=8765)
        p.add_argument("--http-token", default="")
        p.add_argument("--server-name", default=DEFAULT_SERVER_NAME)
        p.add_argument("--project-dir", default="")
        if cmd_name == "install":
            p.add_argument("--config-path", default="")
            p.add_argument("--dry-run", action="store_true")
    p_un = sub.add_parser("uninstall", help="Remove KAS entry from target AI platform config.")
    p_un.add_argument("--platform", "--client", dest="platform", choices=list(SUPPORTED_PLATFORMS), default="antigravity")
    p_un.add_argument("--server-name", default=DEFAULT_SERVER_NAME)
    p_un.add_argument("--project-dir", default="")
    p_un.add_argument("--config-path", default="")
    p_un.add_argument("--dry-run", action="store_true")
    sub.add_parser("status", help="Inspect installation status across all supported AI platforms.").add_argument("--project-dir", default="")
    p_doc = sub.add_parser("doctor", help="Run live MCP 2026-07-28 stdio handshake & tool verification.")
    p_doc.add_argument("--all-installed", action="store_true")
    p_doc.add_argument("--discovery", choices=["flat", "progressive"], default="flat", help="Verify handshake in `flat` or `progressive` discovery mode.")
    p_doc.add_argument("--project-dir", default="")
    p_doc.add_argument("--server-name", default=DEFAULT_SERVER_NAME)
    return ap


def main(argv: Optional[List[str]] = None) -> int:
    args = _build_cli_parser().parse_args(argv)
    proj_dir = Path(args.project_dir) if getattr(args, "project_dir", "") else None
    if args.cmd == "install":
        res = install_platform(args.platform, transport=args.transport, policy=args.policy, progressive=args.progressive, discovery=args.discovery, vault=args.vault, http_port=args.http_port, http_token=args.http_token, server_name=args.server_name, project_dir=proj_dir, config_path=Path(args.config_path) if args.config_path else None, dry_run=args.dry_run)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1
    if args.cmd in {"config", "print"}:
        plat = "claude-code" if args.platform == "all" else args.platform
        entry = build_server_entry(transport=args.transport, policy=args.policy, progressive=args.progressive, discovery=args.discovery, vault=args.vault, http_port=args.http_port, http_token=args.http_token, platform=plat)
        if plat in TOML_PLATFORMS:
            payload: Dict[str, Any] = {"format": "toml", "toml": render_codex_toml_block(args.server_name, entry)}
            if args.transport == "stdio":
                payload["codex_cli_command"] = build_codex_cli_command(server_name=args.server_name, policy=args.policy, progressive=args.progressive, discovery=args.discovery, vault=args.vault)
        else:
            payload = {"mcpServers": {args.server_name: entry}}
            if plat in {"claude-code", "claude-code-project"} and args.transport == "stdio":
                payload["claude_cli_command"] = build_claude_code_cli_command(server_name=args.server_name, scope="project" if plat == "claude-code-project" else "user", policy=args.policy, progressive=args.progressive, discovery=args.discovery, vault=args.vault)
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "uninstall":
        res = uninstall_platform(args.platform, server_name=args.server_name, project_dir=proj_dir, config_path=Path(args.config_path) if args.config_path else None, dry_run=args.dry_run)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1
    if args.cmd == "status":
        print(json.dumps(inspect_status(project_dir=proj_dir), ensure_ascii=False, indent=2))
        return 0
    res = run_doctor(all_installed=bool(getattr(args, "all_installed", False)), discovery=str(getattr(args, "discovery", "flat") or "flat"), server_name=getattr(args, "server_name", DEFAULT_SERVER_NAME), project_dir=proj_dir)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
