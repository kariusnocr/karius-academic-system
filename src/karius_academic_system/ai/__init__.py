"""Phân hệ kết nối AI Chatbot & Agent (MCP JSON-RPC 2.0 + Multi-Provider LLM Tool Calling) cho Karius Academic System (KAS)."""

from karius_academic_system.ai.bridge import (
    AI_PROVIDERS,
    AIConfig,
    ai_config_path,
    chat_with_agent,
    load_ai_config,
    save_ai_config,
)
from karius_academic_system.ai.fcc import (
    FCC_DEFAULT_BASE_URL,
    FCC_DEFAULT_MODEL,
    FCC_DEFAULT_ROOT_URL,
    FCC_REPO_URL,
    connect_fcc_to_kas,
    generate_antigravity_fcc_bundle,
    normalize_fcc_urls,
    probe_fcc_server,
)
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
    AINamingResult,
    NamingContext,
    suggest_name_with_ai,
)
from karius_academic_system.ai.tools import (
    execute_agent_tool,
    get_agent_tool_schemas,
    get_openai_tools_spec,
)

__all__ = [
    "AIConfig",
    "AI_PROVIDERS",
    "AINamingResult",
    "FCC_DEFAULT_BASE_URL",
    "FCC_DEFAULT_MODEL",
    "FCC_DEFAULT_ROOT_URL",
    "FCC_REPO_URL",
    "NamingContext",
    "ai_config_path",
    "load_ai_config",
    "save_ai_config",
    "chat_with_agent",
    "connect_fcc_to_kas",
    "generate_antigravity_fcc_bundle",
    "normalize_fcc_urls",
    "probe_fcc_server",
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
