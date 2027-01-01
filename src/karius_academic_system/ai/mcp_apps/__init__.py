"""KAS v2.0.0 Read-Only MCP Apps Sidecars (`ui://kas/*`, WP-4.1)."""

from __future__ import annotations

from karius_academic_system.ai.mcp_apps.registry import (
    MCP_APP_CSP_HEADER,
    MCP_APP_MIME_TYPE,
    REQUIRED_CSP_DIRECTIVES,
    audit_mcp_app_html,
    build_mcp_app_tool_result,
    list_builtin_mcp_apps,
    read_mcp_app_resource,
)

__all__ = [
    "MCP_APP_CSP_HEADER",
    "MCP_APP_MIME_TYPE",
    "REQUIRED_CSP_DIRECTIVES",
    "audit_mcp_app_html",
    "build_mcp_app_tool_result",
    "list_builtin_mcp_apps",
    "read_mcp_app_resource",
]
