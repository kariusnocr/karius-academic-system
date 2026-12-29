"""Đăng ký 6 miền công cụ Agent/MCP khớp 1-1 với `MCP_DOMAINS` theo thứ tự xác định."""

from __future__ import annotations

from typing import Any, Dict, List, Tuple

from karius_academic_system.ai.tool_domains import (
    core_vault_rag,
    digitizer_studio,
    experience,
    file_studio,
    naming_v8,
    second_brain,
)
from karius_academic_system.ai.tool_domains._shared import (
    _TOOL_EXEC_CTX,
    _ann,
    _is_vault_jail_enforced,
    _resolve_tool_path,
    active_vault_context,
    open_active_db,
)

TOOL_DOMAIN_ORDER: Tuple[str, ...] = (
    "core_vault_rag",
    "second_brain",
    "digitizer_studio",
    "file_studio",
    "naming_v8",
    "experience",
)

TOOL_DOMAINS: Dict[str, List[Dict[str, Any]]] = {
    core_vault_rag.DOMAIN_NAME: core_vault_rag.TOOLS,
    second_brain.DOMAIN_NAME: second_brain.TOOLS,
    digitizer_studio.DOMAIN_NAME: digitizer_studio.TOOLS,
    file_studio.DOMAIN_NAME: file_studio.TOOLS,
    naming_v8.DOMAIN_NAME: naming_v8.TOOLS,
    experience.DOMAIN_NAME: experience.TOOLS,
}


def get_domain_tools(domain: str) -> List[Dict[str, Any]]:
    """Trả về bản sao danh sách định nghĩa công cụ của một miền hợp lệ."""
    return list(TOOL_DOMAINS.get(str(domain or "").strip(), ()))


def assemble_core_tools() -> List[Dict[str, Any]]:
    """Tổng hợp toàn bộ công cụ lõi (53 công cụ) theo thứ tự xác định của `TOOL_DOMAIN_ORDER`."""
    assembled: List[Dict[str, Any]] = []
    for domain in TOOL_DOMAIN_ORDER:
        assembled.extend(TOOL_DOMAINS[domain])
    return assembled


__all__ = [
    "TOOL_DOMAINS",
    "TOOL_DOMAIN_ORDER",
    "_TOOL_EXEC_CTX",
    "_ann",
    "_is_vault_jail_enforced",
    "_resolve_tool_path",
    "active_vault_context",
    "assemble_core_tools",
    "core_vault_rag",
    "digitizer_studio",
    "experience",
    "file_studio",
    "get_domain_tools",
    "naming_v8",
    "open_active_db",
    "second_brain",
]
