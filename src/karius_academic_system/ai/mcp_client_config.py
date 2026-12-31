"""MCP client configuration, status inspection, and install/uninstall helpers (`ai/mcp_client_config.py`, L5)."""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from karius_academic_system.ai.mcp_audit import (
    MCP_PROTOCOL_VERSION,
    SUPPORTED_PROTOCOL_VERSIONS,
)
from karius_academic_system.ai.tools import get_agent_tool_schemas

MCP_DEFAULT_SERVER_NAME = "karius-academic-system"


def _jdump(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2)


def get_mcp_client_paths(home_dir: Optional[Union[str, Path]] = None, platform_name: Optional[str] = None) -> Dict[str, Path]:
    home, plat = Path(home_dir).expanduser() if home_dir is not None else Path.home(), (platform_name or sys.platform).lower()
    base = (Path(os.environ["APPDATA"]) if (home_dir is None and os.environ.get("APPDATA")) else home / "AppData/Roaming") if plat.startswith("win") else (home / ("Library/Application Support" if plat == "darwin" else ".config"))
    return {"antigravity": home / ".gemini/antigravity/mcp_config.json", "antigravity_legacy": home / ".gemini/config/mcp_config.json", "cursor": home / ".cursor/mcp.json", "claude": base / "Claude/claude_desktop_config.json"}


def generate_mcp_client_config(client: str = "generic", http_port: int = 8765, *, transport: str = "auto", vault: str = "", server_name: str = MCP_DEFAULT_SERVER_NAME, python_executable: Optional[str] = None) -> Dict[str, Any]:
    ck, tr, srv, url = str(client or "generic").strip().lower(), str(transport or "auto").strip().lower(), str(server_name or MCP_DEFAULT_SERVER_NAME).strip() or MCP_DEFAULT_SERVER_NAME, f"http://127.0.0.1:{int(http_port)}/mcp"
    if ck == "antigravity-http" or (ck in {"antigravity", "antigravity_legacy"} and tr == "http"):
        return {"mcpServers": {srv: {"serverUrl": url}}}
    if ck == "http" or (tr == "http" and ck not in {"antigravity", "antigravity_legacy"}):
        return {"mcpServers": {srv: {"url": url, "transport": "streamable-http", "protocolVersion": MCP_PROTOCOL_VERSION}}}
    env = {"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", **({"KAS_VAULT": str(vault).strip()} if str(vault or "").strip() else {})}
    return {"mcpServers": {srv: {"command": str(python_executable or sys.executable or "python3"), "args": ["-m", "karius_academic_system", "mcp", "serve"], "env": env}}}


def _read_json_config_object(path: Path) -> Tuple[Optional[Dict[str, Any]], str]:
    try:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw) if raw.strip() else {}
    except Exception as exc:
        return None, f"Không thể phân tích tệp cấu hình `{path}` ({exc})."
    return (data, "") if isinstance(data, dict) else (None, f"Tệp `{path}` không phải JSON object hợp lệ.")


def _inspect_mcp_config_file(path: Path, server_name: str, current_python: str) -> Dict[str, Any]:
    info: Dict[str, Any] = {"path": str(path), "exists": path.exists(), "parent_exists": path.parent.exists(), "valid_json": True, "installed": False, "transport": "none", "entry": None, "python_exists": None, "matches_current_python": None, "other_servers": [], "error": ""}
    if not path.exists():
        return info
    data, err = _read_json_config_object(path)
    if data is None:
        return {**info, "valid_json": False, "error": err}
    if not isinstance(servers := data.get("mcpServers"), dict):
        return info
    info["other_servers"] = sorted(k for k in servers if k != server_name)
    if not isinstance(entry := servers.get(server_name), dict):
        return info
    info["installed"], info["entry"] = True, entry
    if entry.get("serverUrl") or entry.get("url"):
        info["transport"] = "http"
    elif cmd := str(entry.get("command") or "").strip():
        info["transport"], cp = "stdio", Path(cmd)
        if cp.is_absolute():
            info["python_exists"] = cp.exists()
            try:
                info["matches_current_python"] = cp.resolve() == Path(current_python).resolve() if (cp.exists() and Path(current_python).exists()) else (cmd == current_python)
            except OSError:
                info["matches_current_python"] = cmd == current_python
        else:
            info["python_exists"], info["matches_current_python"] = shutil.which(cmd) is not None, False
    return info


def get_mcp_client_status(http_port: int = 8765, *, server_name: str = MCP_DEFAULT_SERVER_NAME, home_dir: Optional[Union[str, Path]] = None) -> Dict[str, Any]:
    from karius_academic_system.ai.mcp_server import _mcp_prompts, _mcp_resource_templates, _mcp_resources

    paths, cur_py = get_mcp_client_paths(home_dir=home_dir), str(sys.executable or "python3")
    clients = {k: _inspect_mcp_config_file(p, server_name=server_name, current_python=cur_py) for k, p in paths.items()}
    ag_p, ag_l = clients["antigravity"], clients["antigravity_legacy"]
    return {
        "ok": True, "server_name": server_name, "protocol_version": MCP_PROTOCOL_VERSION, "supported_protocol_versions": list(SUPPORTED_PROTOCOL_VERSIONS),
        "tools_count": len(get_agent_tool_schemas()), "resources_count": len(_mcp_resources()), "templates_count": len(_mcp_resource_templates()), "prompts_count": len(_mcp_prompts()),
        "python_executable": cur_py, "http_endpoint": f"http://127.0.0.1:{int(http_port)}/api/mcp", "streamable_http_endpoint": f"http://127.0.0.1:{int(http_port)}/mcp",
        "antigravity_connected": bool(ag_p["installed"] or ag_l["installed"]), "antigravity_transport": ag_p["transport"] if ag_p["installed"] else ag_l["transport"],
        "antigravity_primary_path": str(paths["antigravity"]), "antigravity_legacy_path": str(paths["antigravity_legacy"]), "clients": clients,
    }


def _atomic_write_json(path: Path, payload: Dict[str, Any], *, backup: bool = True) -> Optional[Path]:
    path.parent.mkdir(parents=True, exist_ok=True)
    bak = path.with_name(path.name + ".bak") if (backup and path.exists()) else None
    if bak is not None:
        shutil.copy2(path, bak)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(_jdump(payload) + "\n")
        os.replace(tmp_name, path)
    except Exception:
        Path(tmp_name).unlink(missing_ok=True)
        raise
    return bak


def _resolve_install_targets(client: str, *, config_path: Optional[Union[str, Path]] = None, sync_legacy: bool = True, force_legacy: bool = False, home_dir: Optional[Union[str, Path]] = None) -> Tuple[str, List[Path]]:
    ck = "antigravity" if (raw := str(client or "antigravity").strip().lower()) == "antigravity-http" else raw
    if config_path:
        return ck, [Path(config_path).expanduser()]
    paths = get_mcp_client_paths(home_dir=home_dir)
    if ck not in paths:
        raise ValueError(f"Client MCP không hỗ trợ: `{client}`.")
    targets = [paths[ck]]
    if ck == "antigravity" and (force_legacy or (sync_legacy and (paths["antigravity_legacy"].exists() or paths["antigravity_legacy"].parent.exists()))):
        targets.append(paths["antigravity_legacy"])
    return ck, targets


def install_mcp_client(client: str = "antigravity", *, transport: str = "stdio", http_port: int = 8765, vault: str = "", server_name: str = MCP_DEFAULT_SERVER_NAME, config_path: Optional[Union[str, Path]] = None, sync_legacy: bool = True, force_legacy: bool = False, backup: bool = True, dry_run: bool = False, home_dir: Optional[Union[str, Path]] = None, python_executable: Optional[str] = None) -> Dict[str, Any]:
    raw_c = str(client or "antigravity").strip().lower()
    tr = "http" if raw_c == "antigravity-http" else str(transport or "stdio").strip().lower()
    if tr not in {"stdio", "http"}:
        return {"ok": False, "detail": f"Transport không hỗ trợ: `{tr}`."}
    try:
        norm_c, targets = _resolve_install_targets(raw_c, config_path=config_path, sync_legacy=sync_legacy, force_legacy=force_legacy, home_dir=home_dir)
    except ValueError as exc:
        return {"ok": False, "detail": str(exc)}
    srv = str(server_name or MCP_DEFAULT_SERVER_NAME).strip() or MCP_DEFAULT_SERVER_NAME
    gen_c = "antigravity-http" if (norm_c in {"antigravity", "antigravity_legacy"} and tr == "http") else ("http" if tr == "http" else norm_c)
    entry = generate_mcp_client_config(client=gen_c, http_port=http_port, transport=tr, vault=vault, server_name=srv, python_executable=python_executable)["mcpServers"][srv]
    prepared: List[Tuple[Path, Dict[str, Any]]] = []
    for target in targets:
        data, err = _read_json_config_object(target) if target.exists() else ({}, "")
        if data is None or (data.get("mcpServers") is not None and not isinstance(data.get("mcpServers"), dict)):
            return {"ok": False, "detail": err or f"Trường `mcpServers` trong `{target}` không hợp lệ."}
        prepared.append((target, {**data, "mcpServers": {**(data.get("mcpServers") or {}), srv: entry}}))
    written, backups = [str(t) for t, _ in prepared], []
    if not dry_run:
        backups = [str(b) for t, m in prepared if (b := _atomic_write_json(t, m, backup=backup)) is not None]
    out: Dict[str, Any] = {"ok": True, "client": norm_c, "transport": tr, "server_name": srv, "dry_run": bool(dry_run), "written_paths": written, "backups": backups, "entry": entry, "restart_hint": "Refresh MCP Servers."}
    return {**out, "status": get_mcp_client_status(http_port=http_port, server_name=srv, home_dir=home_dir)} if not dry_run else out


def uninstall_mcp_client(client: str = "antigravity", *, server_name: str = MCP_DEFAULT_SERVER_NAME, config_path: Optional[Union[str, Path]] = None, include_legacy: bool = True, backup: bool = True, dry_run: bool = False, home_dir: Optional[Union[str, Path]] = None) -> Dict[str, Any]:
    try:
        norm_c, targets = _resolve_install_targets(client, config_path=config_path, sync_legacy=include_legacy, force_legacy=False, home_dir=home_dir)
    except ValueError as exc:
        return {"ok": False, "detail": str(exc)}
    srv, removed, untouched, backups = str(server_name or MCP_DEFAULT_SERVER_NAME).strip() or MCP_DEFAULT_SERVER_NAME, [], [], []
    for target in targets:
        if not target.exists():
            untouched.append(str(target))
            continue
        data, err = _read_json_config_object(target)
        if data is None:
            return {"ok": False, "detail": err}
        servers = data.get("mcpServers")
        if not isinstance(servers, dict) or srv not in servers:
            untouched.append(str(target))
            continue
        if not dry_run and (bak := _atomic_write_json(target, {**data, "mcpServers": {k: v for k, v in servers.items() if k != srv}}, backup=backup)) is not None:
            backups.append(str(bak))
        removed.append(str(target))
    return {"ok": True, "client": norm_c, "server_name": srv, "dry_run": bool(dry_run), "removed_paths": removed, "untouched_paths": untouched, "backups": backups, "status": get_mcp_client_status(server_name=srv, home_dir=home_dir) if not dry_run else None}


__all__ = [
    "MCP_DEFAULT_SERVER_NAME",
    "_atomic_write_json",
    "_inspect_mcp_config_file",
    "_read_json_config_object",
    "_resolve_install_targets",
    "generate_mcp_client_config",
    "get_mcp_client_paths",
    "get_mcp_client_status",
    "install_mcp_client",
    "uninstall_mcp_client",
]
