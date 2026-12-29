"""Phân hệ kết nối AI Agent (MCP 2026-07-28 JSON-RPC 2.0 + Hybrid RAG + AI Naming) cho Karius Academic System (KAS)."""

from karius_academic_system.ai.mcp_server import (
    generate_mcp_client_config,
    get_mcp_client_paths,
    get_mcp_client_status,
    handle_mcp_jsonrpc,
    install_mcp_client,
    serve_mcp_stdio,
    uninstall_mcp_client,
    verify_mcp_connection,
)
from karius_academic_system.ai.naming_ai import (
    AIConfig,
    AINamingResult,
    NamingContext,
    load_ai_config,
    save_ai_config,
    suggest_name_with_ai,
)
from karius_academic_system.ai.tools import (
    execute_agent_tool,
    get_agent_tool_schemas,
    get_openai_tools_spec,
)

__all__ = [
    "AIConfig",
    "AINamingResult",
    "NamingContext",
    "load_ai_config",
    "save_ai_config",
    "suggest_name_with_ai",
    "generate_mcp_client_config",
    "get_mcp_client_paths",
    "get_mcp_client_status",
    "install_mcp_client",
    "uninstall_mcp_client",
    "verify_mcp_connection",
    "handle_mcp_jsonrpc",
    "serve_mcp_stdio",
    "execute_agent_tool",
    "get_agent_tool_schemas",
    "get_openai_tools_spec",
]
