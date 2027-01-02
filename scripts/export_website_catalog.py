#!/usr/bin/env python3
"""Synchronize `website/data/cli-commands.json` and `website/data/mcp-tools.json` from Python SSOT.

Inspects:
- `pyproject.toml` (`[project].version`, `[project.scripts]`)
- `src/karius_academic_system/__init__.py` (`__version__`)
- `src/karius_academic_system/cli/main.py` & `src/karius_academic_system/studio/cli.py`
- `src/karius_academic_system/ai/tools.py` & `src/karius_academic_system/ai/mcp_server.py`
- `python_mcp_hub/connect.py`

Modes:
- `--check`: Compare generated catalogs against existing JSON files and exit non-zero on drift.
- `--write`: Atomically update `website/data/cli-commands.json` and `website/data/mcp-tools.json`.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import re
import sys
import tempfile
import tomllib
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

from _website_catalog_data import (  # noqa: E402
    DEFAULT_ENTRYPOINT_DESCRIPTIONS,
    DEFAULT_EXPERIENCE_COMMAND,
    DEFAULT_PROMPT_I18N,
    DEFAULT_RESOURCE_I18N,
    DEFAULT_RESOURCE_TEMPLATE_I18N,
    MCP_POLICY_NOTE,
    REQUIRED_STUDIO_SUBCOMMANDS,
    RETIRED_CATEGORY_REMAP,
    RETIRED_COMMANDS,
    apply_command_overrides,
    clean_retired_prose,
    sync_categories,
    sync_entrypoints,
    sync_single_client_config,
    sync_transports,
)

REPO_ROOT = Path(__file__).resolve().parents[1]

__all__ = [
    "DEFAULT_ENTRYPOINT_DESCRIPTIONS", "DEFAULT_EXPERIENCE_COMMAND", "DEFAULT_PROMPT_I18N",
    "DEFAULT_RESOURCE_I18N", "DEFAULT_RESOURCE_TEMPLATE_I18N", "MCP_POLICY_NOTE", "REPO_ROOT",
    "REQUIRED_STUDIO_SUBCOMMANDS", "RETIRED_CATEGORY_REMAP", "RETIRED_COMMANDS",
    "build_cli_commands_catalog", "build_mcp_tools_catalog", "check_or_write_catalogs",
    "main", "read_init_version", "read_pyproject",
]


def _ensure_repo_on_syspath(repo_root: Path) -> None:
    src_dir = repo_root / "src"
    for entry in (str(src_dir), str(repo_root)):
        if entry not in sys.path:
            sys.path.insert(0, entry)


def read_pyproject(repo_root: Path) -> Dict[str, Any]:
    raw = (repo_root / "pyproject.toml").read_text(encoding="utf-8")
    return tomllib.loads(raw)


def read_init_version(repo_root: Path) -> str:
    init_py = (repo_root / "src" / "karius_academic_system" / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'^__version__\s*=\s*["\']([^"\']+)["\']', init_py, re.MULTILINE)
    if not match:
        raise ValueError("Unable to parse __version__ from src/karius_academic_system/__init__.py")
    return match.group(1)


def _introspect_core_mcp_tools(repo_root: Path) -> List[Dict[str, Any]]:
    _ensure_repo_on_syspath(repo_root)
    from karius_academic_system.ai import tools as kas_tools

    get_mcp_tools = getattr(kas_tools, "get_mcp_tools", None)
    raw_tools = get_mcp_tools(include_plugins=False) if callable(get_mcp_tools) else kas_tools.assemble_core_tools()

    normalized: List[Dict[str, Any]] = []
    for item in raw_tools:
        annotations = copy.deepcopy(item.get("annotations") or {})
        normalized.append(
            {
                "name": str(item["name"]),
                "description": str(item.get("description") or ""),
                "annotations": annotations,
                "inputSchema": copy.deepcopy(item.get("inputSchema") or {"type": "object", "properties": {}}),
                "read_only": bool(annotations.get("readOnlyHint", False)),
            }
        )
    return normalized


def _introspect_mcp_server_metadata(repo_root: Path) -> Dict[str, Any]:
    _ensure_repo_on_syspath(repo_root)
    from karius_academic_system.ai import mcp_server as kas_mcp

    return {
        "protocol_version": str(getattr(kas_mcp, "MCP_PROTOCOL_VERSION", "2026-07-28")),
        "supported_protocol_versions": list(
            getattr(kas_mcp, "SUPPORTED_PROTOCOL_VERSIONS", ("2026-07-28", "2025-11-25", "2024-11-05"))
        ),
        "resources": list(kas_mcp._mcp_resources()),
        "resource_templates": list(kas_mcp._mcp_resource_templates()),
        "prompts": list(kas_mcp._mcp_prompts()),
    }


def _introspect_studio_subcommands(repo_root: Path) -> List[str]:
    _ensure_repo_on_syspath(repo_root)
    from karius_academic_system.studio.cli import build_parser

    parser = build_parser()
    canonical: List[str] = []
    seen_parsers: set[int] = set()
    for action in parser._actions:
        choices = getattr(action, "choices", None)
        if isinstance(choices, dict):
            for name, subparser in choices.items():
                pid = id(subparser)
                if pid not in seen_parsers:
                    seen_parsers.add(pid)
                    canonical.append(str(name))
    for req in REQUIRED_STUDIO_SUBCOMMANDS:
        if req not in canonical:
            canonical.append(req)
    return canonical


def _introspect_cli_main_commands(repo_root: Path) -> set[str]:
    main_py = (repo_root / "src" / "karius_academic_system" / "cli" / "main.py").read_text(encoding="utf-8")
    return set(re.findall(r'"([a-z][a-z0-9-]*)"', main_py))


def _introspect_connect_platforms(repo_root: Path) -> Tuple[str, ...]:
    _ensure_repo_on_syspath(repo_root)
    from python_mcp_hub import connect as kas_connect

    return tuple(getattr(kas_connect, "SUPPORTED_PLATFORMS", ()))


def _sync_client_configs(existing_configs: Dict[str, Any], repo_root: Path) -> Dict[str, Any]:
    """Ensure client_configs pass `serve --stdio --policy read_only` and `read_only` default env."""
    _ = _introspect_connect_platforms(repo_root)
    updated: Dict[str, Any] = copy.deepcopy(existing_configs)
    for cfg_entry in updated.values():
        if isinstance(cfg_entry, dict):
            sync_single_client_config(cfg_entry)
    return updated


def _sync_mcp_tools(core_tools: Sequence[Dict[str, Any]], existing_tools: Sequence[Any]) -> List[Dict[str, Any]]:
    by_name = {str(t["name"]): t for t in existing_tools if isinstance(t, dict) and t.get("name")}
    out: List[Dict[str, Any]] = []
    for tool in core_tools:
        name = tool["name"]
        prev = by_name.get(name, {})
        ann_title = str(tool["annotations"].get("title") or name)
        out.append(
            {
                "name": name,
                "title_vi": str(prev.get("title_vi") or ann_title),
                "title_en": str(prev.get("title_en") or ann_title),
                "desc_vi": str(prev.get("desc_vi") or tool["description"] or ann_title),
                "desc_en": str(prev.get("desc_en") or tool["description"] or ann_title),
                "annotations": tool["annotations"],
                "inputSchema": tool["inputSchema"],
                "read_only": tool["read_only"],
            }
        )
    return out


def _sync_mcp_uri_entries(
    items: Sequence[Dict[str, Any]],
    existing_items: Sequence[Any],
    *,
    key_field: str,
    defaults: Dict[str, Tuple[str, str, str, str]],
) -> List[Dict[str, Any]]:
    by_key = {str(r[key_field]): r for r in existing_items if isinstance(r, dict) and r.get(key_field)}
    synced: List[Dict[str, Any]] = []
    for item in items:
        key = str(item[key_field])
        prev = by_key.get(key, {})
        d_i18n = defaults.get(key)
        synced.append(
            {
                key_field: key,
                "mimeType": str(item.get("mimeType") or prev.get("mimeType") or "application/json"),
                "name_vi": str(prev.get("name_vi") or (d_i18n[0] if d_i18n else item.get("name", key))),
                "name_en": str(prev.get("name_en") or (d_i18n[1] if d_i18n else item.get("name", key))),
                "desc_vi": str(prev.get("desc_vi") or (d_i18n[2] if d_i18n else item.get("description", ""))),
                "desc_en": str(prev.get("desc_en") or (d_i18n[3] if d_i18n else item.get("description", ""))),
            }
        )
    return synced


def _sync_mcp_prompts(prompts: Sequence[Dict[str, Any]], existing_prompts: Sequence[Any]) -> List[Dict[str, Any]]:
    by_name = {str(p["name"]): p for p in existing_prompts if isinstance(p, dict) and p.get("name")}
    synced: List[Dict[str, Any]] = []
    for prompt in prompts:
        pname = str(prompt["name"])
        prev = by_name.get(pname, {})
        default_p = DEFAULT_PROMPT_I18N.get(pname)
        synced.append(
            {
                "name": pname,
                "arguments": copy.deepcopy(prompt.get("arguments") or []),
                "desc_vi": str(prev.get("desc_vi") or (default_p[0] if default_p else prompt.get("description", ""))),
                "desc_en": str(prev.get("desc_en") or (default_p[1] if default_p else prompt.get("description", ""))),
            }
        )
    return synced


def build_mcp_tools_catalog(repo_root: Path) -> Dict[str, Any]:
    pyproject = read_pyproject(repo_root)
    version = str(pyproject["project"]["version"])
    existing_path = repo_root / "website" / "data" / "mcp-tools.json"
    existing: Dict[str, Any] = (
        json.loads(existing_path.read_text(encoding="utf-8")) if existing_path.is_file() else {}
    )

    core_tools = _introspect_core_mcp_tools(repo_root)
    srv_meta = _introspect_mcp_server_metadata(repo_root)

    server_info = copy.deepcopy(existing.get("server_info") or {})
    server_info["name"] = str(server_info.get("name") or "karius-academic-system")
    server_info["title"] = str(server_info.get("title") or "Karius Academic System")
    server_info["version"] = version

    return {
        "protocol_version": srv_meta["protocol_version"],
        "supported_protocol_versions": srv_meta["supported_protocol_versions"],
        "server_info": server_info,
        "policy_note": copy.deepcopy(MCP_POLICY_NOTE),
        "capabilities": copy.deepcopy(
            existing.get("capabilities")
            or {
                "tools": {"listChanged": False},
                "resources": {"subscribe": False, "listChanged": False},
                "prompts": {"listChanged": False},
            }
        ),
        "transports": sync_transports(copy.deepcopy(existing.get("transports") or [])),
        "client_configs": _sync_client_configs(existing.get("client_configs") or {}, repo_root),
        "tools": _sync_mcp_tools(core_tools, existing.get("tools") or []),
        "resources": _sync_mcp_uri_entries(
            srv_meta["resources"], existing.get("resources") or [], key_field="uri", defaults=DEFAULT_RESOURCE_I18N
        ),
        "resource_templates": _sync_mcp_uri_entries(
            srv_meta["resource_templates"],
            existing.get("resource_templates") or [],
            key_field="uriTemplate",
            defaults=DEFAULT_RESOURCE_TEMPLATE_I18N,
        ),
        "prompts": _sync_mcp_prompts(srv_meta["prompts"], existing.get("prompts") or []),
    }


def build_cli_commands_catalog(repo_root: Path) -> Dict[str, Any]:
    pyproject = read_pyproject(repo_root)
    version = str(pyproject["project"]["version"])
    scripts_map: Dict[str, str] = dict(pyproject["project"].get("scripts") or {})
    studio_subcommands = _introspect_studio_subcommands(repo_root)
    active_cli_commands = _introspect_cli_main_commands(repo_root)

    existing_path = repo_root / "website" / "data" / "cli-commands.json"
    existing: Dict[str, Any] = (
        json.loads(existing_path.read_text(encoding="utf-8")) if existing_path.is_file() else {}
    )

    synced_commands: List[Dict[str, Any]] = []
    for raw_cmd in existing.get("commands") or []:
        if not isinstance(raw_cmd, dict):
            continue
        cmd_name = str(raw_cmd.get("cmd") or "").strip()
        if not cmd_name or cmd_name in RETIRED_COMMANDS or cmd_name not in active_cli_commands:
            continue
        item = copy.deepcopy(raw_cmd)
        cat = str(item.get("category") or "system_plugins")
        item["category"] = RETIRED_CATEGORY_REMAP.get(cat, cat)
        item["desc_vi"] = clean_retired_prose(str(item.get("desc_vi") or ""), version)
        item["desc_en"] = clean_retired_prose(str(item.get("desc_en") or ""), version)
        apply_command_overrides(item, studio_subcommands, version=version)
        synced_commands.append(item)

    if not any(c.get("cmd") == "experience" for c in synced_commands):
        synced_commands.append(copy.deepcopy(DEFAULT_EXPERIENCE_COMMAND))

    valid_cmd_names = {c["cmd"] for c in synced_commands}
    raw_aliases = dict(existing.get("aliases") or {})
    raw_aliases.setdefault("kinh-nghiem", "experience")
    synced_aliases = {
        str(k): str(v)
        for k, v in raw_aliases.items()
        if str(k) not in RETIRED_COMMANDS and str(v) in valid_cmd_names
    }

    total_canonical = len(synced_commands)
    total_aliases = len(synced_aliases)
    return {
        "version": version,
        "total_canonical": total_canonical,
        "total_aliases": total_aliases,
        "entrypoints": sync_entrypoints(
            scripts_map,
            existing.get("entrypoints") or [],
            version=version,
            total_canonical=total_canonical,
            total_aliases=total_aliases,
        ),
        "global_flags": copy.deepcopy(existing.get("global_flags") or []),
        "aliases": synced_aliases,
        "categories": sync_categories(existing.get("categories") or []),
        "commands": synced_commands,
    }


def _format_json(data: Dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def _atomic_write_text(target: Path, content: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        os.replace(tmp_path, target)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def _summarize_json_drift(label: str, current: Dict[str, Any], expected: Dict[str, Any]) -> List[str]:
    diffs: List[str] = []
    for key in sorted(set(current.keys()) | set(expected.keys())):
        if current.get(key) == expected.get(key):
            continue
        if key == "entrypoints":
            cur_ep = {e.get("name"): e.get("target") for e in current.get(key, []) if isinstance(e, dict)}
            exp_ep = {e.get("name"): e.get("target") for e in expected.get(key, []) if isinstance(e, dict)}
            diffs.append(f"{label}.{key}: current={cur_ep} != expected={exp_ep}")
        elif key == "categories":
            cur_c = [c.get("id") for c in current.get(key, []) if isinstance(c, dict)]
            exp_c = [c.get("id") for c in expected.get(key, []) if isinstance(c, dict)]
            diffs.append(f"{label}.{key}: current={cur_c} != expected={exp_c}")
        elif key in {"tools", "commands", "resources", "prompts"}:
            diffs.append(
                f"{label}.{key}: content drift "
                f"(current_len={len(current.get(key) or [])}, expected_len={len(expected.get(key) or [])})"
            )
        else:
            diffs.append(f"{label}.{key}: drift detected")
    return diffs


def check_or_write_catalogs(repo_root: Path, *, write: bool = False) -> Tuple[int, List[str]]:
    pyproject_ver = str(read_pyproject(repo_root)["project"]["version"])
    init_ver = read_init_version(repo_root)
    if pyproject_ver != init_ver:
        return (
            1,
            [
                f"Version mismatch between pyproject.toml ({pyproject_ver}) "
                f"and src/karius_academic_system/__init__.py ({init_ver})"
            ],
        )

    targets = (
        ("website/data/cli-commands.json", repo_root / "website" / "data" / "cli-commands.json", build_cli_commands_catalog(repo_root)),
        ("website/data/mcp-tools.json", repo_root / "website" / "data" / "mcp-tools.json", build_mcp_tools_catalog(repo_root)),
    )

    if write:
        changed: List[str] = []
        for label, path, payload in targets:
            rendered = _format_json(payload)
            current_raw = path.read_text(encoding="utf-8") if path.is_file() else ""
            if current_raw.replace("\r\n", "\n") != rendered:
                _atomic_write_text(path, rendered)
                changed.append(label)
        return 0, changed

    diffs: List[str] = []
    for label, path, payload in targets:
        if not path.is_file():
            diffs.append(f"{label}: file missing")
            continue
        current = json.loads(path.read_text(encoding="utf-8"))
        if current != payload:
            diffs.extend(_summarize_json_drift(label, current, payload))
    return (0 if not diffs else 1), diffs


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Synchronize website/data/cli-commands.json and website/data/mcp-tools.json from Python SSOT."
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="Check for catalog drift without modifying files")
    mode.add_argument("--write", action="store_true", help="Atomically write synchronized JSON catalogs")
    parser.add_argument(
        "--repo-root",
        default=str(REPO_ROOT),
        help="Repository root directory (default: detected KAS root)",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    root = Path(args.repo_root).expanduser().resolve()
    rc, messages = check_or_write_catalogs(root, write=bool(args.write))

    if args.write:
        if rc != 0:
            for msg in messages:
                print(f"[ERROR] {msg}", file=sys.stderr)
            return rc
        print(f"[UPDATED] Synchronized website catalogs: {', '.join(messages)}" if messages else "[OK] Website catalogs are already synchronized.")
        return 0

    if rc == 0:
        print("[PASS] Website catalogs (cli-commands.json, mcp-tools.json) match Python SSOT.")
        return 0

    print("[DRIFT] Website catalog drift detected (run with --write to synchronize):", file=sys.stderr)
    for msg in messages:
        print(f"  - {msg}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
