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

REPO_ROOT = Path(__file__).resolve().parents[1]

RETIRED_COMMANDS = frozenset(
    {
        "setup",
        "update",
        "uninstall",
        "shell",
        "sh",
        "android",
        "ui",
        "desktop",
        "account",
        "sync",
        "dong-bo",
        "watch",
    }
)

RETIRED_CATEGORY_REMAP: Dict[str, str] = {
    "sync_android": "sync_plugins",
    "ai_mcp": "rag_mcp",
}

REQUIRED_STUDIO_SUBCOMMANDS: Tuple[str, ...] = (
    "web",
    "universal",
)

DEFAULT_ENTRYPOINT_DESCRIPTIONS: Dict[str, Tuple[str, str]] = {
    "kas": (
        "Giao diện dòng lệnh chính của Karius Academic System v{version} ({total_canonical} lệnh chuẩn + {total_aliases} bí danh).",
        "Primary Karius Academic System v{version} CLI ({total_canonical} canonical commands + {total_aliases} aliases).",
    ),
    "kas-mcp": (
        "Điểm vào máy chủ MCP 2026-07-28 thuần Python qua stdio/HTTP cục bộ cho mọi nền tảng AI.",
        "Pure-Python MCP 2026-07-28 stdio and local HTTP server entrypoint for all AI platforms.",
    ),
    "kas-connect": (
        "Trình cài đặt & chẩn đoán kết nối MCP 1 lệnh cho Antigravity, OpenAI Codex, Claude Code/Desktop, Cursor, Gemini CLI và Windsurf.",
        "1-command MCP installer and doctor for Antigravity, OpenAI Codex, Claude Code/Desktop, Cursor, Gemini CLI, and Windsurf.",
    ),
    "kas-studio": (
        "Điểm vào độc lập cho KAS Digitizer Studio (Web/Universal Ingestor, OCR/HTR/Whisper, Deep Video, DOCX/PDF/MD & Second Brain).",
        "Standalone entrypoint for KAS Digitizer Studio (Web/Universal Ingestor, OCR/HTR/Whisper, Deep Video, DOCX/PDF/MD & Second Brain).",
    ),
    "kas-digitizer": (
        "Bí danh điểm vào số hóa tài liệu học thuật trỏ trực tiếp sang KAS Digitizer Studio CLI (`karius_academic_system.studio.cli:main`).",
        "Academic digitization entrypoint aliasing directly to KAS Digitizer Studio CLI (`karius_academic_system.studio.cli:main`).",
    ),
}

DEFAULT_RESOURCE_I18N: Dict[str, Tuple[str, str, str, str]] = {
    "kas://active/mcp-audit": (
        "Nhật ký kiểm toán MCP 2026-07-28",
        "MCP 2026-07-28 Audit Log",
        "Truy xuất các bản ghi kiểm toán lệnh gọi MCP gần nhất từ bảng `mcp_audit_log` trong SQLite.",
        "Retrieve recent immutable MCP tool invocation audit records from SQLite `mcp_audit_log`.",
    ),
    "ui://kas/kg-explorer.html": (
        "Trình khám phá Đồ thị Tri thức (MCP App Chỉ-đọc)",
        "KAS Knowledge Graph Explorer (Read-Only MCP App)",
        "Giao diện sidecar chỉ-đọc (`text/html+mcp`, CSP & WCAG 2.2 AA) duyệt mạng lưới tri thức Second Brain và bộ ba HippoRAG 2.",
        "Read-only interactive sidecar (`text/html+mcp`, strict CSP & WCAG 2.2 AA) exploring the Second Brain Knowledge Graph and HippoRAG 2 triples.",
    ),
    "ui://kas/bilingual-reviewer.html": (
        "Trình đối chiếu Dịch thuật Song ngữ (MCP App Chỉ-đọc)",
        "KAS Bilingual Translation Reviewer (Read-Only MCP App)",
        "Giao diện sidecar chỉ-đọc đối chiếu bản dịch học thuật song ngữ từng đoạn và thuật ngữ khóa AcademicGlossary.",
        "Read-only side-by-side academic bilingual translation and locked AcademicGlossary reviewer sidecar.",
    ),
    "ui://kas/formula-qa.html": (
        "Trình kiểm định Công thức Khoa học (MCP App Chỉ-đọc)",
        "KAS Scientific Formula QA Inspector (Read-Only MCP App)",
        "Giao diện sidecar chỉ-đọc kiểm tra chuyển đổi hai chiều OMML/LaTeX/MathML và kiểm định thứ nguyên đơn vị SI.",
        "Read-only OMML/LaTeX/MathML round-trip fidelity and SI dimensional QA inspector sidecar.",
    ),
    "ui://kas/vault-table.html": (
        "Trình duyệt Bảng Kho Phân diện (MCP App Chỉ-đọc)",
        "KAS Vault Faceted Table Explorer (Read-Only MCP App)",
        "Giao diện sidecar chỉ-đọc duyệt bảng siêu dữ liệu kho SQLite (`schema_v2`) và nguồn gốc lưu trữ FAIR RO-Crate 1.1.",
        "Read-only SQLite faceted vault table (`schema_v2`) and FAIR RO-Crate 1.1 provenance explorer sidecar.",
    ),
}

DEFAULT_RESOURCE_TEMPLATE_I18N: Dict[str, Tuple[str, str, str, str]] = {
    "kas://experience/context?topic={topic}&limit={limit}": (
        "Ngữ cảnh Kinh nghiệm Động (Prompt-Cache & ASI06 Safe)",
        "Dynamic Experience Context (Prompt-Cache & ASI06 Safe)",
        "Tải bài học kinh nghiệm theo chủ đề với thứ tự tiền tố ổn định, lọc Zero-Leak và chặn bản ghi cách ly ASI06.",
        "Load topic-filtered experience lessons with stable prompt-cache prefix ordering, Zero-Leak redaction, and ASI06 quarantine filtering.",
    ),
}

DEFAULT_EXPERIENCE_COMMAND: Dict[str, Any] = {
    "cmd": "experience",
    "aliases": ["kinh-nghiem"],
    "category": "rag_mcp",
    "read_only": False,
    "syntax": "kas experience {init,add,list,get,search,sync,export,drafts,bench-evo} [options]",
    "subcommands": ["init", "add", "list", "get", "search", "sync", "export", "drafts", "bench-evo"],
    "example": "kas experience search \"omml\" && kas experience bench-evo",
    "desc_vi": (
        "Kho Kinh nghiệm Tích lũy (Zero-Leak + OWASP ASI06): quản lý bài học Markdown+YAML, nháp phê duyệt (`drafts`), "
        "đồng bộ HLC + Merkle-DAG và kiểm chuẩn `bench-evo` (`Evo-Memory Bench`)."
    ),
    "desc_en": (
        "Accumulated Experience Vault (Zero-Leak + OWASP ASI06): manage Markdown+YAML lessons, draft approvals (`drafts`), "
        "HLC + Merkle-DAG multi-device sync, and `bench-evo` (`Evo-Memory Bench`) evaluation."
    ),
}

DEFAULT_PROMPT_I18N: Dict[str, Tuple[str, str]] = {
    "kas_study": (
        "Tạo bộ học liệu có nguồn dẫn (tóm tắt, bảng so sánh, sơ đồ khái niệm, thẻ ôn tập) cho chủ đề học thuật trong kho.",
        "Generate cited study materials (summary, comparison matrix, concept map, flashcards) for a vault topic.",
    ),
}

MCP_POLICY_NOTE = {
    "default_policy": "read_only",
    "opt_in_policies": ["scoped_write", "full_local"],
    "desc_vi": (
        "Mặc định bảo mật 3 lớp là `KAS_MCP_POLICY=read_only` (chỉ đọc an toàn). "
        "Chỉ chuyển sang `scoped_write` hoặc `full_local` khi người dùng chủ động bật quyền ghi cục bộ."
    ),
    "desc_en": (
        "The 3-layer security default is `KAS_MCP_POLICY=read_only` (safe read-only mode). "
        "Switch to `scoped_write` or `full_local` only when explicitly opting into local write tools."
    ),
}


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
        read_only = bool(annotations.get("readOnlyHint", False))
        normalized.append(
            {
                "name": str(item["name"]),
                "description": str(item.get("description") or ""),
                "annotations": annotations,
                "inputSchema": copy.deepcopy(item.get("inputSchema") or {"type": "object", "properties": {}}),
                "read_only": read_only,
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


def _sync_transports(existing_transports: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    updated: List[Dict[str, Any]] = copy.deepcopy(list(existing_transports))
    for entry in updated:
        if not isinstance(entry, dict):
            continue
        tid = str(entry.get("id") or "")
        if tid == "stdio":
            entry["command"] = "python3 python_mcp_hub/server.py serve --stdio --policy read_only"
        elif tid == "cli-connect":
            entry["command"] = "python3 python_mcp_hub/connect.py install --platform all"
    return updated


def _sync_client_configs(existing_configs: Dict[str, Any], repo_root: Path) -> Dict[str, Any]:
    """Ensure client_configs pass `serve --stdio --policy read_only` and `read_only` default env."""
    _ = _introspect_connect_platforms(repo_root)
    updated: Dict[str, Any] = copy.deepcopy(existing_configs)

    for cfg_entry in updated.values():
        if not isinstance(cfg_entry, dict):
            continue
        if isinstance(cfg_entry.get("config"), dict):
            servers = cfg_entry["config"].get("mcpServers")
            if isinstance(servers, dict):
                kas_srv = servers.get("karius-academic-system")
                if isinstance(kas_srv, dict):
                    args = kas_srv.get("args")
                    if isinstance(args, list) and args:
                        kas_srv["args"] = [str(args[0]), "serve", "--stdio", "--policy", "read_only"]
                    env_map = kas_srv.get("env")
                    if isinstance(env_map, dict):
                        env_map["KAS_MCP_POLICY"] = "read_only"
        if isinstance(cfg_entry.get("raw"), str):
            raw_toml = cfg_entry["raw"]
            raw_toml = re.sub(
                r'args\s*=\s*\[[^\]]*server\.py[^\]]*\]',
                'args = ["python_mcp_hub/server.py", "serve", "--stdio", "--policy", "read_only"]',
                raw_toml,
            )
            raw_toml = re.sub(
                r'KAS_MCP_POLICY\s*=\s*"[^"]*"[^\n]*',
                'KAS_MCP_POLICY = "read_only"  # default read_only; set "full_local" only for opt-in writes',
                raw_toml,
            )
            cfg_entry["raw"] = raw_toml

    return updated


def build_mcp_tools_catalog(repo_root: Path) -> Dict[str, Any]:
    pyproject = read_pyproject(repo_root)
    version = str(pyproject["project"]["version"])
    existing_path = repo_root / "website" / "data" / "mcp-tools.json"
    existing: Dict[str, Any] = (
        json.loads(existing_path.read_text(encoding="utf-8")) if existing_path.is_file() else {}
    )

    core_tools = _introspect_core_mcp_tools(repo_root)
    srv_meta = _introspect_mcp_server_metadata(repo_root)

    existing_tools_by_name = {
        str(t["name"]): t for t in existing.get("tools", []) if isinstance(t, dict) and t.get("name")
    }

    synced_tools: List[Dict[str, Any]] = []
    for tool in core_tools:
        name = tool["name"]
        prev = existing_tools_by_name.get(name, {})
        ann_title = str(tool["annotations"].get("title") or name)
        desc_vi = str(prev.get("desc_vi") or tool["description"] or ann_title)
        desc_en = str(prev.get("desc_en") or tool["description"] or ann_title)
        title_vi = str(prev.get("title_vi") or ann_title)
        title_en = str(prev.get("title_en") or ann_title)
        synced_tools.append(
            {
                "name": name,
                "title_vi": title_vi,
                "title_en": title_en,
                "desc_vi": desc_vi,
                "desc_en": desc_en,
                "annotations": tool["annotations"],
                "inputSchema": tool["inputSchema"],
                "read_only": tool["read_only"],
            }
        )

    existing_res_by_uri = {
        str(r["uri"]): r for r in existing.get("resources", []) if isinstance(r, dict) and r.get("uri")
    }
    synced_resources: List[Dict[str, Any]] = []
    for res in srv_meta["resources"]:
        uri = str(res["uri"])
        prev = existing_res_by_uri.get(uri, {})
        default_i18n = DEFAULT_RESOURCE_I18N.get(uri)
        name_vi = str(prev.get("name_vi") or (default_i18n[0] if default_i18n else res.get("name", uri)))
        name_en = str(prev.get("name_en") or (default_i18n[1] if default_i18n else res.get("name", uri)))
        desc_vi = str(prev.get("desc_vi") or (default_i18n[2] if default_i18n else res.get("description", "")))
        desc_en = str(prev.get("desc_en") or (default_i18n[3] if default_i18n else res.get("description", "")))
        synced_resources.append(
            {
                "uri": uri,
                "mimeType": str(res.get("mimeType") or prev.get("mimeType") or "application/json"),
                "name_vi": name_vi,
                "name_en": name_en,
                "desc_vi": desc_vi,
                "desc_en": desc_en,
            }
        )

    existing_tpl_by_uri = {
        str(r["uriTemplate"]): r
        for r in existing.get("resource_templates", [])
        if isinstance(r, dict) and r.get("uriTemplate")
    }
    synced_templates: List[Dict[str, Any]] = []
    for tpl in srv_meta["resource_templates"]:
        uri_tpl = str(tpl["uriTemplate"])
        prev = existing_tpl_by_uri.get(uri_tpl, {})
        default_tpl = DEFAULT_RESOURCE_TEMPLATE_I18N.get(uri_tpl)
        synced_templates.append(
            {
                "uriTemplate": uri_tpl,
                "mimeType": str(tpl.get("mimeType") or prev.get("mimeType") or "application/json"),
                "name_vi": str(prev.get("name_vi") or (default_tpl[0] if default_tpl else tpl.get("name", uri_tpl))),
                "name_en": str(prev.get("name_en") or (default_tpl[1] if default_tpl else tpl.get("name", uri_tpl))),
                "desc_vi": str(prev.get("desc_vi") or (default_tpl[2] if default_tpl else tpl.get("description", ""))),
                "desc_en": str(prev.get("desc_en") or (default_tpl[3] if default_tpl else tpl.get("description", ""))),
            }
        )

    existing_prompts_by_name = {
        str(p["name"]): p for p in existing.get("prompts", []) if isinstance(p, dict) and p.get("name")
    }
    synced_prompts: List[Dict[str, Any]] = []
    for prompt in srv_meta["prompts"]:
        pname = str(prompt["name"])
        prev = existing_prompts_by_name.get(pname, {})
        default_p = DEFAULT_PROMPT_I18N.get(pname)
        synced_prompts.append(
            {
                "name": pname,
                "arguments": copy.deepcopy(prompt.get("arguments") or []),
                "desc_vi": str(prev.get("desc_vi") or (default_p[0] if default_p else prompt.get("description", ""))),
                "desc_en": str(prev.get("desc_en") or (default_p[1] if default_p else prompt.get("description", ""))),
            }
        )

    server_info = copy.deepcopy(existing.get("server_info") or {})
    server_info["name"] = str(server_info.get("name") or "karius-academic-system")
    server_info["title"] = str(server_info.get("title") or "Karius Academic System")
    server_info["version"] = version

    out: Dict[str, Any] = {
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
        "transports": _sync_transports(existing.get("transports") or []),
        "client_configs": _sync_client_configs(existing.get("client_configs") or {}, repo_root),
        "tools": synced_tools,
        "resources": synced_resources,
        "resource_templates": synced_templates,
        "prompts": synced_prompts,
    }
    return out


def _clean_retired_prose(text: str, version: str) -> str:
    cleaned = text
    cleaned = re.sub(r"PC\s*(?:↔|<->)\s*Android\s+Wi-Fi\s+LAN", "Local <-> Cloud & LAN", cleaned)
    cleaned = re.sub(r"\bAndroid\s+Wi-Fi\s+LAN\b", "LAN", cleaned)
    cleaned = re.sub(r"\(v3\.0\.0\)", f"(v{version})", cleaned)
    return cleaned


def _sync_categories(existing_categories: Sequence[Dict[str, Any]]) -> List[Dict[str, str]]:
    out: List[Dict[str, str]] = []
    seen: set[str] = set()
    for cat in existing_categories:
        cid = str(cat.get("id") or "")
        if not cid:
            continue
        if cid == "sync_android":
            cid = "sync_plugins"
            label_vi = "Đồng Bộ, GitHub & Plugin Mở Rộng"
            label_en = "Sync, GitHub & Optional Plugins"
        elif cid == "second_brain_files":
            label_vi = "Second Brain & File Studio"
            label_en = "Second Brain & File Studio"
        elif cid == "system_plugins":
            label_vi = "Hệ Thống, Chẩn Đoán & Plugin"
            label_en = "System, Diagnostics & Plugins"
        else:
            label_vi = str(cat.get("label_vi") or cid)
            label_en = str(cat.get("label_en") or cid)
        if cid not in seen:
            seen.add(cid)
            out.append({"id": cid, "label_vi": label_vi, "label_en": label_en})
    return out


def _ensure_subcommands(item: Dict[str, Any], required: Sequence[str]) -> List[str]:
    subs = list(item.get("subcommands") or [])
    for name in required:
        if name not in subs:
            subs.append(name)
    item["subcommands"] = subs
    return subs


def _apply_command_overrides(item: Dict[str, Any], studio_subcommands: Sequence[str]) -> None:
    cmd_name = str(item.get("cmd") or "")
    if cmd_name == "studio":
        item["subcommands"] = list(studio_subcommands)
        item["syntax"] = f"kas studio {{{','.join(studio_subcommands)}}} <input> [options]"
        item["desc_vi"] = (
            "KAS Digitizer Studio: Web/HTML/RSS/Atom & Playwright W2 (`web`), bộ nạp đa nguồn (`universal`), "
            "OCR/VLM/HTR/Whisper & khớp slide, OMML v2 + SI, dịch IR kèm Translation Memory (`translate --use-tm`), "
            "dự án Batch/Book và xuất bản 16+ định dạng chuẩn hóa."
        )
        item["desc_en"] = (
            "KAS Digitizer Studio: Web/HTML/RSS/Atom & Tier W2 Playwright (`web`), universal ingestor (`universal`), "
            "OCR/VLM/HTR/Whisper & slide alignment, OMML v2 + SI checks, IR translation with Translation Memory (`translate --use-tm`), "
            "Batch/Book checkpoints, and 16+ canonical output formats."
        )
    elif cmd_name == "vault":
        subs = _ensure_subcommands(item, ("init", "import-zotero", "sync-merkle", "export-archive"))
        item["syntax"] = f"kas vault {{{','.join(subs)}}} [options]"
        item["desc_vi"] = (
            "Quản lý đa kho dữ liệu SQLite WAL (`schema_v2`, nâng cấp không mất dữ liệu `v1.x -> v2.0`), "
            "cầu nối Zotero 7 (`import-zotero`), đồng bộ đa thiết bị HLC + Merkle-DAG (`sync-merkle`) và xuất gói lưu trữ FAIR RO-Crate 1.1 (`export-archive --format ro-crate`)."
        )
        item["desc_en"] = (
            "Manage multiple SQLite WAL storage vaults (`schema_v2` with lossless `v1.x -> v2.0` auto-upgrade), "
            "Zotero 7 read-only bridge (`import-zotero`), HLC + Merkle-DAG multi-device sync (`sync-merkle`), and FAIR RO-Crate 1.1 archival exit (`export-archive --format ro-crate`)."
        )
    elif cmd_name == "db":
        subs = ["sync", "stats", "search", "index-content", "maintain", "snapshot", "restore"]
        item["subcommands"] = subs
        item["syntax"] = (
            "kas db {sync,stats,search,index-content,maintain,snapshot,restore} "
            "[--nhanh <branch>] [--gioi-han 30] [--noi-dung] [--tat-ca-kho] [--vacuum]"
        )
    elif cmd_name == "mcp":
        item["desc_vi"] = (
            "Máy chủ MCP 2026-07-28 (stdio + Loopback HTTP `/mcp` + tùy chọn OAuth 2.1 + PKCE `S256` / RFC 9728 / RFC 8707 Team Gateway), "
            "4 MCP Apps Sidecars chỉ-đọc (`ui://kas/*`), Sampling/Elicitation/Progressive và phòng thủ 3 lớp không đường tắt."
        )
        item["desc_en"] = (
            "MCP 2026-07-28 server (stdio + loopback HTTP `/mcp` + opt-in OAuth 2.1 + PKCE `S256` / RFC 9728 / RFC 8707 Team Gateway), "
            "4 read-only MCP Apps sidecars (`ui://kas/*`), Sampling/Elicitation/Progressive disclosure, and zero-bypass 3-layer defense."
        )
    elif cmd_name == "brain":
        subs = ["stats", "graph", "daily", "rebuild", "systematize", "extract-triples", "sync-obsidian"]
        item["subcommands"] = subs
        item["syntax"] = f"kas brain {{{','.join(subs)}}} [options]"
        item["example"] = "kas brain stats && kas brain extract-triples && kas brain sync-obsidian --dry-run"
        item["desc_vi"] = (
            "Hệ sinh thái Second Brain & HippoRAG 2: mạng lưới tri thức [[Wikilinks]], trích xuất bộ ba thực thể "
            "(`extract-triples`), GraphRAG 2-hop + MaxSim reranker, Dataview, đồng bộ 2 chiều Obsidian `.base`/`.canvas` (`sync-obsidian`)."
        )
        item["desc_en"] = (
            "Second Brain & HippoRAG 2 engine: [[Wikilinks]] Knowledge Graph, academic triple extraction (`extract-triples`), "
            "2-hop GraphRAG + MaxSim reranker, Dataview, and bidirectional Obsidian `.base`/`.canvas` sync (`sync-obsidian`)."
        )
    elif cmd_name == "experience":
        subs = ["init", "add", "list", "get", "search", "sync", "export", "drafts", "bench-evo"]
        item["subcommands"] = subs
        item["syntax"] = f"kas experience {{{','.join(subs)}}} [options]"
        item["desc_vi"] = DEFAULT_EXPERIENCE_COMMAND["desc_vi"]
        item["desc_en"] = DEFAULT_EXPERIENCE_COMMAND["desc_en"]
    elif cmd_name == "plugins":
        subs = _ensure_subcommands(item, ("doctor",))
        item["syntax"] = f"kas plugins {{{','.join(subs)}}} [name]"
        item["desc_vi"] = (
            "Quản lý hệ sinh thái Plugin API v2.2 (9 hooks gồm `register_mcp_apps` chỉ-đọc `ui://...`): "
            "liệt kê, bật/tắt, tạo khung SDK (`scaffold`) và chẩn đoán (`doctor`) cho 2 plugin chính thức cùng plugin cộng đồng."
        )
        item["desc_en"] = (
            "Manage Plugin API v2.2 ecosystem (9 fault-isolated hooks including read-only `register_mcp_apps` for `ui://...`): "
            "list, enable/disable, scaffold SDK plugins, and run `doctor` across the 2 official plugins and community extensions."
        )
    elif cmd_name == "connect":
        item["subcommands"] = ["install", "status", "doctor", "uninstall", "config"]
        item["syntax"] = (
            "kas connect {install,status,doctor,uninstall,config} "
            "[--platform antigravity|codex|claude-code|claude-desktop|cursor|gemini-cli|windsurf|all] [--all-installed]"
        )
        item["example"] = "kas connect install --platform all && kas connect doctor"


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

    existing_cmds = existing.get("commands") or []
    synced_commands: List[Dict[str, Any]] = []
    for raw_cmd in existing_cmds:
        if not isinstance(raw_cmd, dict):
            continue
        cmd_name = str(raw_cmd.get("cmd") or "").strip()
        if not cmd_name or cmd_name in RETIRED_COMMANDS or cmd_name not in active_cli_commands:
            continue
        item = copy.deepcopy(raw_cmd)
        cat = str(item.get("category") or "system_plugins")
        item["category"] = RETIRED_CATEGORY_REMAP.get(cat, cat)
        item["desc_vi"] = _clean_retired_prose(str(item.get("desc_vi") or ""), version)
        item["desc_en"] = _clean_retired_prose(str(item.get("desc_en") or ""), version)
        _apply_command_overrides(item, studio_subcommands)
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

    existing_ep_by_name = {
        str(e["name"]): e for e in existing.get("entrypoints", []) if isinstance(e, dict) and e.get("name")
    }
    synced_entrypoints: List[Dict[str, str]] = []
    for ep_name, ep_target in scripts_map.items():
        prev = existing_ep_by_name.get(ep_name, {})
        default_vi, default_en = DEFAULT_ENTRYPOINT_DESCRIPTIONS.get(
            ep_name,
            (f"Điểm vào CLI `{ep_name}` của Karius Academic System v{{version}}.", f"CLI entrypoint `{ep_name}` for Karius Academic System v{{version}}."),
        )
        if ep_name in {"kas", "kas-digitizer", "kas-studio"}:
            desc_vi = default_vi.format(
                version=version,
                total_canonical=total_canonical,
                total_aliases=total_aliases,
            )
            desc_en = default_en.format(
                version=version,
                total_canonical=total_canonical,
                total_aliases=total_aliases,
            )
        else:
            desc_vi = str(prev.get("desc_vi") or default_vi.format(version=version))
            desc_en = str(prev.get("desc_en") or default_en.format(version=version))
        synced_entrypoints.append(
            {
                "name": ep_name,
                "target": ep_target,
                "desc_vi": desc_vi,
                "desc_en": desc_en,
            }
        )

    out: Dict[str, Any] = {
        "version": version,
        "total_canonical": total_canonical,
        "total_aliases": total_aliases,
        "entrypoints": synced_entrypoints,
        "global_flags": copy.deepcopy(existing.get("global_flags") or []),
        "aliases": synced_aliases,
        "categories": _sync_categories(existing.get("categories") or []),
        "commands": synced_commands,
    }
    return out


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
    all_keys = sorted(set(current.keys()) | set(expected.keys()))
    for key in all_keys:
        if current.get(key) != expected.get(key):
            if key == "entrypoints":
                cur_ep = {e.get("name"): e.get("target") for e in current.get(key, []) if isinstance(e, dict)}
                exp_ep = {e.get("name"): e.get("target") for e in expected.get(key, []) if isinstance(e, dict)}
                diffs.append(f"{label}.{key}: current={cur_ep} != expected={exp_ep}")
            elif key == "categories":
                cur_c = [c.get("id") for c in current.get(key, []) if isinstance(c, dict)]
                exp_c = [c.get("id") for c in expected.get(key, []) if isinstance(c, dict)]
                diffs.append(f"{label}.{key}: current={cur_c} != expected={exp_c}")
            elif key in {"tools", "commands", "resources", "prompts"}:
                cur_len = len(current.get(key) or [])
                exp_len = len(expected.get(key) or [])
                diffs.append(f"{label}.{key}: content drift (current_len={cur_len}, expected_len={exp_len})")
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

    cli_expected = build_cli_commands_catalog(repo_root)
    mcp_expected = build_mcp_tools_catalog(repo_root)

    targets = (
        ("website/data/cli-commands.json", repo_root / "website" / "data" / "cli-commands.json", cli_expected),
        ("website/data/mcp-tools.json", repo_root / "website" / "data" / "mcp-tools.json", mcp_expected),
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
        if messages:
            print(f"[UPDATED] Synchronized website catalogs: {', '.join(messages)}")
        else:
            print("[OK] Website catalogs are already synchronized.")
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
