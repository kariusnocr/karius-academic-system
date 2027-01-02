"""Danh mục công cụ Agent chuẩn hóa JSON Schema cho Karius Academic System (KAS) — dùng chung bởi MCP Server & AI Hosts.

Facade gọn nhẹ lắp ráp 6 miền công cụ từ `karius_academic_system.ai.tool_domains` (khớp 1-1 với `MCP_DOMAINS`)
và giữ nguyên 100% tương thích ngược cho toàn bộ API công khai và nội bộ.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List

from karius_academic_system.ai.tool_domains import (
    _TOOL_EXEC_CTX,
    TOOL_DOMAIN_ORDER,
    TOOL_DOMAINS,
    _ann,
    _is_vault_jail_enforced,
    _resolve_tool_path,
    assemble_core_tools,
    get_domain_tools,
)
from karius_academic_system.ai.tool_domains.core_vault_rag import _detect_v21_engines

_TOOLS: List[Dict[str, Any]] = assemble_core_tools()
_TOOL_MAP: Dict[str, Callable[[Dict[str, Any]], Dict[str, Any]]] = {t["name"]: t["handler"] for t in _TOOLS}


def _all_tools() -> List[Dict[str, Any]]:
    combined = list(_TOOLS)
    seen = {t["name"] for t in combined}
    try:
        from karius_academic_system.core.plugins import get_plugin_registry

        for pt in get_plugin_registry().collect_mcp_tools():
            nm = str(pt.get("name") or "")
            if nm and nm not in seen:
                seen.add(nm)
                combined.append(
                    {
                        "name": nm,
                        "description": str(pt.get("description") or ""),
                        "inputSchema": pt.get("inputSchema") if isinstance(pt.get("inputSchema"), dict) else {"type": "object", "properties": {}},
                        "annotations": pt.get("annotations") if isinstance(pt.get("annotations"), dict) else _ann(nm),
                        "handler": pt["handler"],
                    }
                )
    except Exception:
        pass
    return combined


def get_agent_tool_schemas() -> List[Dict[str, Any]]:
    """Trả về danh sách schema công cụ chuẩn MCP 2026-07-28 (`name`, `description`, `inputSchema`, `annotations`)."""
    return [
        {
            "name": t["name"],
            "description": t["description"],
            "inputSchema": t["inputSchema"],
            "annotations": t["annotations"],
        }
        for t in _all_tools()
    ]


def get_openai_tools_spec() -> List[Dict[str, Any]]:
    """Chuyển đổi sang định dạng OpenAI Function Calling `tools`."""
    return [
        {
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t["description"],
                "parameters": t["inputSchema"],
            },
        }
        for t in _all_tools()
    ]


def execute_agent_tool(
    name: str,
    arguments: Dict[str, Any] | None = None,
    *,
    enforce_vault_jail: bool = False,
) -> Dict[str, Any]:
    """Thực thi an toàn một công cụ KAS Agent (lõi hoặc plugin) theo tên và tham số JSON."""
    tmap = {t["name"]: t["handler"] for t in _all_tools()}
    fn = tmap.get(name)
    if fn is None:
        return {"ok": False, "error": f"Công cụ không tồn tại: `{name}`", "available_tools": sorted(tmap)}
    prev_jail = bool(getattr(_TOOL_EXEC_CTX, "enforce_vault_jail", False))
    _TOOL_EXEC_CTX.enforce_vault_jail = bool(enforce_vault_jail)
    call_args = (
        {k: v for k, v in (arguments or {}).items() if not str(k).startswith("_")}
        if enforce_vault_jail
        else dict(arguments or {})
    )
    try:
        return fn(call_args)
    except PermissionError as exc:
        return {"ok": False, "path_denied": True, "error": str(exc)}
    except Exception as exc:
        return {"ok": False, "error": f"Lỗi khi chạy công cụ `{name}`: {exc}"}
    finally:
        _TOOL_EXEC_CTX.enforce_vault_jail = prev_jail


__all__ = [
    "TOOL_DOMAINS",
    "TOOL_DOMAIN_ORDER",
    "_TOOLS",
    "_TOOL_EXEC_CTX",
    "_TOOL_MAP",
    "_all_tools",
    "_ann",
    "_detect_v21_engines",
    "_is_vault_jail_enforced",
    "_resolve_tool_path",
    "assemble_core_tools",
    "execute_agent_tool",
    "get_agent_tool_schemas",
    "get_domain_tools",
    "get_openai_tools_spec",
]
