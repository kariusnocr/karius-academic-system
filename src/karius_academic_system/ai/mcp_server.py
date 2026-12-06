"""Máy chủ Model Context Protocol (MCP `2026-07-28` / `2025-11-25` / `2024-11-05` — JSON-RPC 2.0) thuần Python cho KAS v2.1.0.

Hỗ trợ:
- Thương lượng phiên bản giao thức `2026-07-28`, `2025-11-25` và tương thích ngược `2024-11-05`.
- Stateless Streamable HTTP (`POST /mcp` và `POST /api/mcp`) + stdio (`kas mcp serve`).
- 19+ công cụ kèm Tool Annotations (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`).
- Resource Templates (`kas://vault/{slug}/file/{doc_uid}`, `.../content/{doc_uid}`, `.../annotations/{doc_uid}`).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from karius_academic_system import APP_NAME, __version__
from karius_academic_system import core as sc
from karius_academic_system.ai.tools import execute_agent_tool, get_agent_tool_schemas
from karius_academic_system.core.naming_rules import get_active_naming_rules

MCP_PROTOCOL_VERSION = "2026-07-28"
SUPPORTED_PROTOCOL_VERSIONS = ("2026-07-28", "2025-11-25", "2024-11-05")
MCP_DEFAULT_SERVER_NAME = "karius-academic-system"

_TEMPLATE_URI_RE = re.compile(r"^kas://vault/(?P<slug>[^/]+)/(?P<kind>file|content|annotations|note)/(?P<doc_uid>.+)$")


def negotiate_protocol_version(requested: Optional[str]) -> str:
    """Thương lượng phiên bản MCP: khớp `2026-07-28`, `2025-11-25`, `2024-11-05`; mặc định mới nhất `2026-07-28`."""
    req = str(requested or "").strip()
    if req in SUPPORTED_PROTOCOL_VERSIONS:
        return req
    return MCP_PROTOCOL_VERSION


def _mcp_resources() -> List[Dict[str, Any]]:
    return [
        {
            "uri": "kas://vaults",
            "name": "Danh sách kho dữ liệu KAS",
            "description": "Sổ đăng ký các kho cục bộ và Google Drive đang kết nối trong KAS.",
            "mimeType": "application/json",
        },
        {
            "uri": "kas://active/stats",
            "name": "Thống kê kho đang hoạt động",
            "description": "Tổng thư mục, tệp tin, dung lượng và phân bố định dạng của kho hiện tại.",
            "mimeType": "application/json",
        },
        {
            "uri": "kas://active/naming-rules",
            "name": "Quy tắc đặt tên đang áp dụng",
            "description": "Bộ quy tắc đặt tên tùy chỉnh hoặc preset đang áp dụng cho kho hiện hành.",
            "mimeType": "application/json",
        },
        {
            "uri": "kas://active/rag-status",
            "name": "Trạng thái Hybrid RAG & Động cơ v2.1",
            "description": "Thống kê số tài liệu/phân đoạn/vector trong SQLite và trạng thái FTS5/sqlite-vec/OCRmyPDF/Whisper.",
            "mimeType": "application/json",
        },
        {
            "uri": "kas://active/knowledge-graph",
            "name": "Mạng lưới Tri thức Second Brain (Knowledge Graph)",
            "description": "Phân tích sức khỏe Second Brain, PageRank Hubs, Nút cô lập (Orphans), Chủ đề mờ & Cụm cộng đồng tri thức.",
            "mimeType": "application/json",
        },
    ]


def _mcp_resource_templates() -> List[Dict[str, Any]]:
    return [
        {
            "uriTemplate": "kas://vault/{slug}/file/{doc_uid}",
            "name": "Siêu dữ liệu tài liệu theo doc_uid",
            "description": "Đọc thông tin tài liệu (tên, đường dẫn, dung lượng, sha256, chunk_count) theo mã kho và `doc_uid` (hoặc `item_id`).",
            "mimeType": "application/json",
        },
        {
            "uriTemplate": "kas://vault/{slug}/content/{doc_uid}",
            "name": "Nội dung văn bản trích xuất của tài liệu",
            "description": "Đọc toàn văn các phân đoạn (kèm số trang, tiêu đề, locator) của tài liệu theo `doc_uid`.",
            "mimeType": "text/markdown",
        },
        {
            "uriTemplate": "kas://vault/{slug}/annotations/{doc_uid}",
            "name": "Highlight và ghi chú của tài liệu",
            "description": "Đọc danh sách highlight/ghi chú học thuật gắn với tài liệu theo `doc_uid`.",
            "mimeType": "application/json",
        },
        {
            "uriTemplate": "kas://vault/{slug}/note/{note_id}",
            "name": "Ghi chú Second Brain kèm Backlinks",
            "description": "Đọc toàn văn Markdown, siêu dữ liệu Zettelkasten, liên kết đi & Backlinks ngữ cảnh của 1 ghi chú theo `note_id` hoặc tiêu đề.",
            "mimeType": "text/markdown",
        },
    ]


def _open_vault_db(slug: str) -> sc.StorageDB:
    from karius_academic_system.core.context import VaultContext

    clean = str(slug or "").strip()
    if not clean or clean == "active":
        return sc.StorageDB()
    ctx = VaultContext.get(clean)
    if ctx is not None:
        return ctx.open_db()
    act = sc.active_vault()
    if act and act.slug == clean:
        return sc.StorageDB()
    raise KeyError(f"Không tìm thấy kho `{clean}` cho tài nguyên MCP.")


def _read_mcp_resource(uri: str) -> Dict[str, Any]:
    if uri == "kas://vaults":
        payload = execute_agent_tool("kas_list_vaults", {})
        mime = "application/json"
        text = json.dumps(payload, ensure_ascii=False, indent=2)
    elif uri == "kas://active/stats":
        payload = execute_agent_tool("kas_vault_stats", {})
        mime = "application/json"
        text = json.dumps(payload, ensure_ascii=False, indent=2)
    elif uri == "kas://active/naming-rules":
        rules, source = get_active_naming_rules()
        payload = {"source": source, "rules": rules.to_dict()}
        mime = "application/json"
        text = json.dumps(payload, ensure_ascii=False, indent=2)
    elif uri == "kas://active/rag-status":
        payload = execute_agent_tool("kas_doctor_report", {})
        mime = "application/json"
        text = json.dumps(payload, ensure_ascii=False, indent=2)
    elif uri == "kas://active/knowledge-graph":
        payload = execute_agent_tool("kas_brain_analytics", {})
        mime = "application/json"
        text = json.dumps(payload, ensure_ascii=False, indent=2)
    else:
        m = _TEMPLATE_URI_RE.match(uri or "")
        if not m:
            raise KeyError(f"Không tìm thấy tài nguyên MCP: {uri}")
        slug = m.group("slug")
        kind = m.group("kind")
        doc_uid = m.group("doc_uid")
        with _open_vault_db(slug) as db:
            if kind == "file":
                doc = db.get_document(doc_uid)
                if not doc:
                    raise KeyError(f"Không tìm thấy tài liệu `{doc_uid}` trong kho `{slug}`.")
                mime = "application/json"
                text = json.dumps({"vault": slug, "document": doc}, ensure_ascii=False, indent=2)
            elif kind == "content":
                doc = db.get_document(doc_uid)
                chunks = db.get_doc_chunks(doc_uid, limit=200)
                if not doc and not chunks:
                    raise KeyError(f"Không có nội dung cho `{doc_uid}` trong kho `{slug}`.")
                title = (doc or {}).get("name") or doc_uid
                parts = [f"# {title}\n"]
                for ch in chunks:
                    loc = ch.get("locator") or (f"page:{ch['page_no']}" if ch.get("page_no") else f"chunk:{ch['chunk_index']}")
                    hd = f" — {ch['heading']}" if ch.get("heading") else ""
                    parts.append(f"## [{loc}]{hd}\n{ch.get('text_content', '')}\n")
                mime = "text/markdown"
                text = "\n".join(parts).strip()
            elif kind == "note":
                from karius_academic_system.ops.knowledge_graph import KnowledgeGraphEngine

                kg = KnowledgeGraphEngine(db)
                note = kg.get_note(doc_uid)
                if not note:
                    raise KeyError(f"Không tìm thấy ghi chú `{doc_uid}` trong kho `{slug}`.")
                parts = [f"# {note['title']}\n", str(note.get("body_md") or "").strip()]
                if note.get("backlinks"):
                    parts.append("\n## Backlinks")
                    for b in note["backlinks"]:
                        parts.append(f"- [[{b['title']}]] (`{b.get('relation', 'wikilink')}`): {b.get('context_snippet', '')}")
                mime = "text/markdown"
                text = "\n".join(parts).strip()
            else:  # annotations
                anns = db.list_annotations(doc_uid)
                mime = "application/json"
                text = json.dumps({"vault": slug, "doc_uid": doc_uid, "count": len(anns), "annotations": anns}, ensure_ascii=False, indent=2)

    return {"contents": [{"uri": uri, "mimeType": mime, "text": text}]}


def _mcp_prompts() -> List[Dict[str, Any]]:
    return [
        {
            "name": "kas_audit_advisor",
            "description": "Kiểm toán toàn kho đang hoạt động và đề xuất kế hoạch chuẩn hóa tên an toàn theo quy tắc hiện hành.",
            "arguments": [
                {"name": "branch", "description": "Tùy chọn nhánh thư mục cần tập trung", "required": False},
            ],
        },
        {
            "name": "kas_organize_vault",
            "description": "Phân tích cấu trúc, dung lượng và gợi ý sắp xếp/chọn preset quy tắc đặt tên tối ưu cho kho hiện hành.",
            "arguments": [],
        },
        {
            "name": "kas_study_guide",
            "description": "Tổng hợp hướng dẫn ôn tập (tóm tắt có trích dẫn + mind map + flashcards) cho một chủ đề trong kho.",
            "arguments": [
                {"name": "topic", "description": "Chủ đề hoặc học phần cần ôn tập", "required": True},
            ],
        },
        {
            "name": "kas_research_synthesis",
            "description": "Tìm kiếm lai Hybrid RAG và lập bảng ma trận so sánh các tài liệu liên quan đến một câu hỏi nghiên cứu.",
            "arguments": [
                {"name": "question", "description": "Câu hỏi nghiên cứu cần tổng hợp tài liệu", "required": True},
            ],
        },
        {
            "name": "kas_second_brain_synthesis",
            "description": "Kiểm toán sức khỏe Second Brain: kết nối các ghi chú cô lập (Orphans), đề xuất MOC và phát hiện cầu nối tri thức mới.",
            "arguments": [
                {"name": "topic", "description": "Chủ đề hoặc thẻ #tag trọng tâm (tùy chọn)", "required": False},
            ],
        },
    ]


def _get_mcp_prompt(name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    if name == "kas_audit_advisor":
        branch = str(arguments.get("branch") or "").strip()
        scope_txt = f"trên nhánh `{branch}`" if branch else "trên toàn bộ kho đang hoạt động"
        return {
            "description": "Tư vấn kiểm toán & chuẩn hóa tên KAS",
            "messages": [
                {
                    "role": "user",
                    "content": {
                        "type": "text",
                        "text": (
                            f"Hãy dùng công cụ `kas_vault_stats`, `kas_naming_rules_get` và `kas_audit` "
                            f"để kiểm tra chất lượng đặt tên {scope_txt}, tổng hợp các nhóm lỗi chính "
                            f"và đề xuất lộ trình chuẩn hóa an toàn (kèm lệnh CLI `kas` tương ứng)."
                        ),
                    },
                }
            ],
        }
    if name == "kas_organize_vault":
        return {
            "description": "Phân tích & gợi ý tối ưu tổ chức kho KAS",
            "messages": [
                {
                    "role": "user",
                    "content": {
                        "type": "text",
                        "text": (
                            "Hãy gọi `kas_list_vaults`, `kas_vault_stats` và `kas_list_folder` ở thư mục gốc "
                            "để đánh giá cấu trúc kho hiện tại, nhận xét điểm mạnh/điểm cần cải thiện "
                            "và gợi ý bộ quy tắc đặt tên (`academic_v6`, `general_clean`, `snake_case_dev`, `kebab_web`) phù hợp nhất."
                        ),
                    },
                }
            ],
        }
    if name == "kas_study_guide":
        topic = str(arguments.get("topic") or "chủ đề chính của kho").strip()
        return {
            "description": f"Hướng dẫn ôn tập học thuật: {topic}",
            "messages": [
                {
                    "role": "user",
                    "content": {
                        "type": "text",
                        "text": (
                            f"Hãy dùng `kas_hybrid_search` và `kas_study_studio` (`summary`, `mindmap`, `flashcards`) "
                            f"cho chủ đề `{topic}` để lập bộ tài liệu ôn tập có trích dẫn nguồn rõ ràng."
                        ),
                    },
                }
            ],
        }
    if name == "kas_research_synthesis":
        question = str(arguments.get("question") or "").strip()
        return {
            "description": "Tổng hợp nghiên cứu qua Hybrid RAG",
            "messages": [
                {
                    "role": "user",
                    "content": {
                        "type": "text",
                        "text": (
                            f"Hãy gọi `kas_hybrid_search` với câu hỏi `{question}`, mở rộng tài liệu bằng `kas_related_documents`, "
                            f"và tạo bảng so sánh bằng `kas_study_studio(kind='matrix')` kèm trích dẫn số trang chính xác."
                        ),
                    },
                }
            ],
        }
    if name == "kas_second_brain_synthesis":
        topic = str(arguments.get("topic") or "").strip()
        focus = f" tập trung vào chủ đề `{topic}`" if topic else ""
        return {
            "description": "Tối ưu & tổng hợp mạng tri thức Second Brain KAS",
            "messages": [
                {
                    "role": "user",
                    "content": {
                        "type": "text",
                        "text": (
                            f"Hãy gọi `kas_brain_analytics` và `kas_brain_graph`{focus} để đánh giá sức khỏe Second Brain, "
                            f"liệt kê các ghi chú cô lập (Orphans) và chủ đề mờ (Ghost Topics) quan trọng nhất, "
                            f"đề xuất các liên kết ngữ nghĩa (`supports`, `contradicts`, `extends`, `part_of`) và tạo một MOC bằng `kas_brain_generate_moc`."
                        ),
                    },
                }
            ],
        }
    raise KeyError(f"Không tìm thấy prompt MCP: {name}")


def _rpc_error(req_id: Any, code: int, message: str) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def handle_mcp_jsonrpc(request: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Xử lý 1 thông điệp JSON-RPC 2.0 chuẩn MCP 2026-07-28 (trả `None` cho notification không cần phản hồi)."""
    if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
        return _rpc_error(None, -32600, "Invalid Request: expected JSON-RPC 2.0 object")

    method = str(request.get("method") or "")
    raw_params = request.get("params")
    params: Dict[str, Any] = raw_params if isinstance(raw_params, dict) else {}
    req_id = request.get("id")
    is_notification = "id" not in request

    try:
        if method == "initialize":
            negotiated = negotiate_protocol_version(params.get("protocolVersion"))
            result: Dict[str, Any] = {
                "protocolVersion": negotiated,
                "supportedProtocolVersions": list(SUPPORTED_PROTOCOL_VERSIONS),
                "capabilities": {
                    "tools": {"listChanged": False},
                    "resources": {"subscribe": False, "listChanged": False},
                    "prompts": {"listChanged": False},
                },
                "serverInfo": {
                    "name": "karius-academic-system",
                    "title": APP_NAME,
                    "version": __version__,
                },
            }
        elif method in {"notifications/initialized", "notifications/cancelled"}:
            return None
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": get_agent_tool_schemas()}
        elif method == "tools/call":
            t_name = str(params.get("name") or "")
            raw_t_args = params.get("arguments")
            t_args: Dict[str, Any] = raw_t_args if isinstance(raw_t_args, dict) else {}
            out = execute_agent_tool(t_name, t_args)
            is_err = isinstance(out, dict) and out.get("ok") is False
            result = {
                "content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False, indent=2)}],
                "structuredContent": out,
                "isError": is_err,
            }
        elif method == "resources/list":
            result = {"resources": _mcp_resources()}
        elif method == "resources/templates/list":
            result = {"resourceTemplates": _mcp_resource_templates()}
        elif method == "resources/read":
            uri = str(params.get("uri") or "")
            result = _read_mcp_resource(uri)
        elif method == "prompts/list":
            result = {"prompts": _mcp_prompts()}
        elif method == "prompts/get":
            p_name = str(params.get("name") or "")
            raw_p_args = params.get("arguments")
            p_args: Dict[str, Any] = raw_p_args if isinstance(raw_p_args, dict) else {}
            result = _get_mcp_prompt(p_name, p_args)
        else:
            if is_notification:
                return None
            return _rpc_error(req_id, -32601, f"Method not found: {method}")
    except KeyError as exc:
        if is_notification:
            return None
        return _rpc_error(req_id, -32602, str(exc))
    except Exception as exc:
        if is_notification:
            return None
        return _rpc_error(req_id, -32603, f"Internal error: {exc}")

    if is_notification:
        return None
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def handle_mcp_http(payload: Any, protocol_header: str = "") -> Tuple[int, Any, Dict[str, str]]:
    """Xử lý yêu cầu Stateless Streamable HTTP chuẩn MCP `2026-07-28` (hỗ trợ cả đơn và batch JSON-RPC)."""
    proto = negotiate_protocol_version(protocol_header)
    headers = {"MCP-Protocol-Version": proto}
    if isinstance(payload, list):
        if not payload:
            return 400, _rpc_error(None, -32600, "Invalid Request: empty JSON-RPC batch"), headers
        responses = []
        for item in payload:
            r = handle_mcp_jsonrpc(item)
            if r is not None:
                responses.append(r)
        if not responses:
            return 202, {"ok": True, "accepted": True}, headers
        return 200, responses, headers
    if isinstance(payload, dict):
        resp = handle_mcp_jsonrpc(payload)
        if resp is None:
            return 202, {"ok": True, "accepted": True}, headers
        if isinstance(resp.get("result"), dict) and resp["result"].get("protocolVersion"):
            headers["MCP-Protocol-Version"] = str(resp["result"]["protocolVersion"])
        return 200, resp, headers
    return 400, _rpc_error(None, -32600, "Invalid Request: expected JSON object or array"), headers


def get_mcp_client_paths(
    home_dir: Optional[Union[str, Path]] = None,
    platform_name: Optional[str] = None,
) -> Dict[str, Path]:
    """Trả về đường dẫn tệp cấu hình MCP chuẩn cho Antigravity (2.0 & Legacy 1.x), Cursor và Claude Desktop."""
    home = Path(home_dir).expanduser() if home_dir is not None else Path.home()
    plat = (platform_name or sys.platform).lower()

    if plat.startswith("win"):
        appdata = os.environ.get("APPDATA") if home_dir is None else None
        claude_base = Path(appdata) if appdata else (home / "AppData" / "Roaming")
        claude_path = claude_base / "Claude" / "claude_desktop_config.json"
    else:
        claude_path = home / ".config" / "Claude" / "claude_desktop_config.json"

    return {
        "antigravity": home / ".gemini" / "config" / "mcp_config.json",
        "antigravity_legacy": home / ".gemini" / "antigravity" / "mcp_config.json",
        "cursor": home / ".cursor" / "mcp.json",
        "claude": claude_path,
    }


def generate_mcp_client_config(
    client: str = "generic",
    http_port: int = 8765,
    *,
    transport: str = "auto",
    vault: str = "",
    server_name: str = MCP_DEFAULT_SERVER_NAME,
    python_executable: Optional[str] = None,
) -> Dict[str, Any]:
    """Sinh đoạn cấu hình JSON sẵn sàng dán vào Antigravity, Claude Desktop, Cursor, Windsurf hoặc client MCP bất kỳ.

    Lưu ý: Antigravity (2.0 / IDE / CLI) dùng khóa `serverUrl` cho máy chủ Streamable HTTP thay vì `url`.
    """
    client_key = str(client or "generic").strip().lower()
    tr = str(transport or "auto").strip().lower()
    srv_name = str(server_name or MCP_DEFAULT_SERVER_NAME).strip() or MCP_DEFAULT_SERVER_NAME

    py_exe = str(python_executable or sys.executable or "python3")
    env: Dict[str, str] = {"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    clean_vault = str(vault or "").strip()
    if clean_vault:
        env["KAS_VAULT"] = clean_vault

    stdio_entry: Dict[str, Any] = {
        "command": py_exe,
        "args": ["-m", "karius_academic_system", "mcp", "serve"],
        "env": env,
    }

    if client_key == "antigravity-http" or (client_key in {"antigravity", "antigravity_legacy"} and tr == "http"):
        return {
            "mcpServers": {
                srv_name: {
                    "serverUrl": f"http://127.0.0.1:{int(http_port)}/mcp",
                }
            }
        }

    if client_key == "http" or (tr == "http" and client_key not in {"antigravity", "antigravity_legacy"}):
        return {
            "mcpServers": {
                srv_name: {
                    "url": f"http://127.0.0.1:{int(http_port)}/mcp",
                    "legacyUrl": f"http://127.0.0.1:{int(http_port)}/api/mcp",
                    "transport": "streamable-http",
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                }
            }
        }

    return {"mcpServers": {srv_name: stdio_entry}}


def _inspect_mcp_config_file(
    path: Path,
    server_name: str,
    current_python: str,
) -> Dict[str, Any]:
    info: Dict[str, Any] = {
        "path": str(path),
        "exists": path.exists(),
        "parent_exists": path.parent.exists(),
        "valid_json": True,
        "installed": False,
        "transport": "none",
        "entry": None,
        "python_exists": None,
        "matches_current_python": None,
        "other_servers": [],
        "error": "",
    }
    if not path.exists():
        return info
    try:
        raw_text = path.read_text(encoding="utf-8")
        data = json.loads(raw_text) if raw_text.strip() else {}
    except Exception as exc:
        info["valid_json"] = False
        info["error"] = f"Tệp JSON không hợp lệ: {exc}"
        return info
    if not isinstance(data, dict):
        info["valid_json"] = False
        info["error"] = "Gốc tệp cấu hình phải là JSON object ({})."
        return info

    servers = data.get("mcpServers")
    if isinstance(servers, dict):
        info["other_servers"] = sorted(k for k in servers.keys() if k != server_name)
        entry = servers.get(server_name)
        if isinstance(entry, dict):
            info["installed"] = True
            info["entry"] = entry
            if entry.get("serverUrl") or entry.get("url"):
                info["transport"] = "http"
            elif entry.get("command"):
                info["transport"] = "stdio"
                cmd = str(entry.get("command") or "").strip()
                cmd_path = Path(cmd)
                if cmd_path.is_absolute():
                    info["python_exists"] = cmd_path.exists()
                    try:
                        info["matches_current_python"] = (
                            cmd_path.resolve() == Path(current_python).resolve()
                            if cmd_path.exists() and Path(current_python).exists()
                            else (cmd == current_python)
                        )
                    except OSError:
                        info["matches_current_python"] = cmd == current_python
                else:
                    info["python_exists"] = shutil.which(cmd) is not None
                    info["matches_current_python"] = False
    return info


def get_mcp_client_status(
    http_port: int = 8765,
    *,
    server_name: str = MCP_DEFAULT_SERVER_NAME,
    home_dir: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Kiểm tra trạng thái kết nối MCP trên Antigravity (2.0 & Legacy), Cursor và Claude Desktop."""
    paths = get_mcp_client_paths(home_dir=home_dir)
    current_python = str(sys.executable or "python3")
    clients: Dict[str, Dict[str, Any]] = {
        key: _inspect_mcp_config_file(p, server_name=server_name, current_python=current_python)
        for key, p in paths.items()
    }
    ag_primary = clients["antigravity"]
    ag_legacy = clients["antigravity_legacy"]
    ag_connected = bool(ag_primary["installed"] or ag_legacy["installed"])
    ag_transport = ag_primary["transport"] if ag_primary["installed"] else ag_legacy["transport"]

    return {
        "ok": True,
        "server_name": server_name,
        "protocol_version": MCP_PROTOCOL_VERSION,
        "supported_protocol_versions": list(SUPPORTED_PROTOCOL_VERSIONS),
        "tools_count": len(get_agent_tool_schemas()),
        "resources_count": len(_mcp_resources()),
        "templates_count": len(_mcp_resource_templates()),
        "prompts_count": len(_mcp_prompts()),
        "python_executable": current_python,
        "http_endpoint": f"http://127.0.0.1:{int(http_port)}/api/mcp",
        "streamable_http_endpoint": f"http://127.0.0.1:{int(http_port)}/mcp",
        "antigravity_connected": ag_connected,
        "antigravity_transport": ag_transport,
        "antigravity_primary_path": str(paths["antigravity"]),
        "antigravity_legacy_path": str(paths["antigravity_legacy"]),
        "clients": clients,
    }


def _atomic_write_json(path: Path, payload: Dict[str, Any], *, backup: bool = True) -> Optional[Path]:
    path.parent.mkdir(parents=True, exist_ok=True)
    backup_path: Optional[Path] = None
    if backup and path.exists():
        backup_path = path.with_name(path.name + ".bak")
        shutil.copy2(path, backup_path)

    content = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return backup_path


def _resolve_install_targets(
    client: str,
    *,
    config_path: Optional[Union[str, Path]] = None,
    sync_legacy: bool = True,
    force_legacy: bool = False,
    home_dir: Optional[Union[str, Path]] = None,
) -> Tuple[str, List[Path]]:
    client_key = str(client or "antigravity").strip().lower()
    if client_key == "antigravity-http":
        client_key = "antigravity"
    if config_path:
        return client_key, [Path(config_path).expanduser()]

    paths = get_mcp_client_paths(home_dir=home_dir)
    if client_key not in paths:
        raise ValueError(
            f"Client MCP không hỗ trợ: `{client}`. Hỗ trợ: antigravity, antigravity_legacy, antigravity-http, cursor, claude."
        )
    if client_key == "antigravity":
        targets = [paths["antigravity"]]
        legacy = paths["antigravity_legacy"]
        if force_legacy or (sync_legacy and (legacy.exists() or legacy.parent.exists())):
            targets.append(legacy)
        return client_key, targets
    return client_key, [paths[client_key]]


def install_mcp_client(
    client: str = "antigravity",
    *,
    transport: str = "stdio",
    http_port: int = 8765,
    vault: str = "",
    server_name: str = MCP_DEFAULT_SERVER_NAME,
    config_path: Optional[Union[str, Path]] = None,
    sync_legacy: bool = True,
    force_legacy: bool = False,
    backup: bool = True,
    dry_run: bool = False,
    home_dir: Optional[Union[str, Path]] = None,
    python_executable: Optional[str] = None,
) -> Dict[str, Any]:
    """Tự động ghi/gộp cấu hình KAS MCP vào `mcp_config.json` của Antigravity (hoặc Cursor/Claude) một cách an toàn."""
    raw_client = str(client or "antigravity").strip().lower()
    tr = str(transport or "stdio").strip().lower()
    if raw_client == "antigravity-http":
        tr = "http"
    if tr not in {"stdio", "http"}:
        return {"ok": False, "detail": f"Transport không hỗ trợ: `{tr}`. Chỉ chấp nhận `stdio` hoặc `http`."}

    try:
        norm_client, targets = _resolve_install_targets(
            raw_client,
            config_path=config_path,
            sync_legacy=sync_legacy,
            force_legacy=force_legacy,
            home_dir=home_dir,
        )
    except ValueError as exc:
        return {"ok": False, "detail": str(exc)}

    srv_name = str(server_name or MCP_DEFAULT_SERVER_NAME).strip() or MCP_DEFAULT_SERVER_NAME
    gen_client = "antigravity-http" if (norm_client in {"antigravity", "antigravity_legacy"} and tr == "http") else (
        "http" if tr == "http" else norm_client
    )
    generated = generate_mcp_client_config(
        client=gen_client,
        http_port=http_port,
        transport=tr,
        vault=vault,
        server_name=srv_name,
        python_executable=python_executable,
    )
    entry = generated["mcpServers"][srv_name]

    prepared: List[Tuple[Path, Dict[str, Any]]] = []
    for target in targets:
        if target.exists():
            try:
                raw_text = target.read_text(encoding="utf-8")
                data = json.loads(raw_text) if raw_text.strip() else {}
            except Exception as exc:
                return {
                    "ok": False,
                    "detail": f"Không thể phân tích tệp cấu hình hiện có `{target}` ({exc}). Đã hủy để bảo vệ cấu hình của bạn.",
                }
            if not isinstance(data, dict):
                return {
                    "ok": False,
                    "detail": f"Tệp `{target}` không phải JSON object hợp lệ. Đã hủy để tránh ghi đè.",
                }
        else:
            data = {}

        servers = data.get("mcpServers")
        if servers is None:
            servers = {}
        elif not isinstance(servers, dict):
            return {
                "ok": False,
                "detail": f"Trường `mcpServers` trong `{target}` không phải JSON object. Đã hủy để tránh ghi đè.",
            }
        else:
            servers = dict(servers)
        servers[srv_name] = entry
        merged = dict(data)
        merged["mcpServers"] = servers
        prepared.append((target, merged))

    written_paths: List[str] = []
    backups: List[str] = []
    for target, merged in prepared:
        if not dry_run:
            bak = _atomic_write_json(target, merged, backup=backup)
            if bak is not None:
                backups.append(str(bak))
        written_paths.append(str(target))

    hint = (
        "Trong Antigravity: mở bảng Agent → biểu tượng '...' → MCP Servers → Manage MCP Servers → Refresh (hoặc khởi động lại Antigravity)."
        if norm_client in {"antigravity", "antigravity_legacy"}
        else f"Khởi động lại {norm_client} để nạp máy chủ MCP `{srv_name}`."
    )
    if tr == "http":
        hint += f" Lưu ý: chế độ HTTP yêu cầu KAS đang chạy tại http://127.0.0.1:{int(http_port)}/mcp (`kas ui` hoặc `kas desktop`)."

    out: Dict[str, Any] = {
        "ok": True,
        "client": norm_client,
        "transport": tr,
        "server_name": srv_name,
        "dry_run": bool(dry_run),
        "written_paths": written_paths,
        "backups": backups,
        "entry": entry,
        "restart_hint": hint,
    }
    if not dry_run:
        out["status"] = get_mcp_client_status(http_port=http_port, server_name=srv_name, home_dir=home_dir)
    return out


def uninstall_mcp_client(
    client: str = "antigravity",
    *,
    server_name: str = MCP_DEFAULT_SERVER_NAME,
    config_path: Optional[Union[str, Path]] = None,
    include_legacy: bool = True,
    backup: bool = True,
    dry_run: bool = False,
    home_dir: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Gỡ mục cấu hình KAS khỏi `mcp_config.json` trong khi giữ nguyên toàn bộ các máy chủ MCP khác."""
    try:
        norm_client, targets = _resolve_install_targets(
            client,
            config_path=config_path,
            sync_legacy=include_legacy,
            force_legacy=False,
            home_dir=home_dir,
        )
    except ValueError as exc:
        return {"ok": False, "detail": str(exc)}

    srv_name = str(server_name or MCP_DEFAULT_SERVER_NAME).strip() or MCP_DEFAULT_SERVER_NAME
    removed_paths: List[str] = []
    untouched_paths: List[str] = []
    backups: List[str] = []

    for target in targets:
        if not target.exists():
            untouched_paths.append(str(target))
            continue
        try:
            raw_text = target.read_text(encoding="utf-8")
            data = json.loads(raw_text) if raw_text.strip() else {}
        except Exception as exc:
            return {"ok": False, "detail": f"Không thể đọc tệp `{target}` ({exc})."}
        if not isinstance(data, dict):
            return {"ok": False, "detail": f"Tệp `{target}` không phải JSON object hợp lệ."}

        servers = data.get("mcpServers")
        if not isinstance(servers, dict) or srv_name not in servers:
            untouched_paths.append(str(target))
            continue

        new_servers = {k: v for k, v in servers.items() if k != srv_name}
        merged = dict(data)
        merged["mcpServers"] = new_servers
        if not dry_run:
            bak = _atomic_write_json(target, merged, backup=backup)
            if bak is not None:
                backups.append(str(bak))
        removed_paths.append(str(target))

    return {
        "ok": True,
        "client": norm_client,
        "server_name": srv_name,
        "dry_run": bool(dry_run),
        "removed_paths": removed_paths,
        "untouched_paths": untouched_paths,
        "backups": backups,
        "status": get_mcp_client_status(server_name=srv_name, home_dir=home_dir) if not dry_run else None,
    }


def verify_mcp_connection(
    transport: str = "stdio",
    http_port: int = 8765,
    timeout: float = 3.0,
) -> Dict[str, Any]:
    """Tự kiểm tra bắt tay MCP 2026-07-28, danh sách công cụ, tài nguyên, prompt và gọi thử công cụ đọc an toàn."""
    tr = str(transport or "stdio").strip().lower()
    if tr not in {"stdio", "http", "both"}:
        return {"ok": False, "detail": f"Transport kiểm tra không hỗ trợ: `{tr}` (dùng stdio, http hoặc both)."}

    t0 = time.perf_counter()
    checks: Dict[str, Any] = {}
    all_ok = True

    if tr in {"stdio", "both"}:
        s_t0 = time.perf_counter()
        try:
            init_r = handle_mcp_jsonrpc(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {"protocolVersion": MCP_PROTOCOL_VERSION, "clientInfo": {"name": "antigravity-doctor", "version": "1.0"}},
                }
            )
            tools_r = handle_mcp_jsonrpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
            res_r = handle_mcp_jsonrpc({"jsonrpc": "2.0", "id": 3, "method": "resources/list"})
            tpl_r = handle_mcp_jsonrpc({"jsonrpc": "2.0", "id": 4, "method": "resources/templates/list"})
            prm_r = handle_mcp_jsonrpc({"jsonrpc": "2.0", "id": 5, "method": "prompts/list"})
            call_r = handle_mcp_jsonrpc(
                {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "kas_list_vaults", "arguments": {}}}
            )

            proto = ((init_r or {}).get("result") or {}).get("protocolVersion", "")
            tools_cnt = len(((tools_r or {}).get("result") or {}).get("tools") or [])
            res_cnt = len(((res_r or {}).get("result") or {}).get("resources") or [])
            tpl_cnt = len(((tpl_r or {}).get("result") or {}).get("resourceTemplates") or [])
            prm_cnt = len(((prm_r or {}).get("result") or {}).get("prompts") or [])
            call_ok = not bool(((call_r or {}).get("result") or {}).get("isError", True))

            stdio_ok = (proto == MCP_PROTOCOL_VERSION) and tools_cnt > 0 and call_ok
            checks["stdio"] = {
                "ok": stdio_ok,
                "protocol_version": proto,
                "tools_count": tools_cnt,
                "resources_count": res_cnt,
                "templates_count": tpl_cnt,
                "prompts_count": prm_cnt,
                "sample_tool_ok": call_ok,
                "latency_ms": round((time.perf_counter() - s_t0) * 1000, 2),
            }
            if not stdio_ok:
                all_ok = False
        except Exception as exc:
            all_ok = False
            checks["stdio"] = {"ok": False, "error": str(exc), "latency_ms": round((time.perf_counter() - s_t0) * 1000, 2)}

    if tr in {"http", "both"}:
        h_t0 = time.perf_counter()
        endpoint = f"http://127.0.0.1:{int(http_port)}/mcp"
        try:
            with urllib.request.urlopen(endpoint, timeout=timeout) as resp_get:
                info_json = json.loads(resp_get.read().decode("utf-8"))
            req_body = json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 10,
                    "method": "initialize",
                    "params": {"protocolVersion": MCP_PROTOCOL_VERSION},
                }
            ).encode("utf-8")
            post_req = urllib.request.Request(
                endpoint,
                data=req_body,
                headers={
                    "Content-Type": "application/json",
                    "MCP-Protocol-Version": MCP_PROTOCOL_VERSION,
                },
                method="POST",
            )
            with urllib.request.urlopen(post_req, timeout=timeout) as resp_post:
                rpc_json = json.loads(resp_post.read().decode("utf-8"))
                hdr_proto = resp_post.headers.get("MCP-Protocol-Version", "")

            proto = ((rpc_json or {}).get("result") or {}).get("protocolVersion", "")
            http_ok = proto == MCP_PROTOCOL_VERSION
            checks["http"] = {
                "ok": http_ok,
                "endpoint": endpoint,
                "protocol_version": proto or info_json.get("protocolVersion", ""),
                "header_protocol_version": hdr_proto,
                "server_version": info_json.get("version", ""),
                "latency_ms": round((time.perf_counter() - h_t0) * 1000, 2),
            }
            if not http_ok:
                all_ok = False
        except Exception as exc:
            all_ok = False
            checks["http"] = {
                "ok": False,
                "endpoint": endpoint,
                "error": str(exc),
                "hint": f"Máy chủ HTTP KAS chưa phản hồi tại {endpoint}. Hãy mở `kas ui` hoặc `kas desktop` trước khi dùng chế độ HTTP.",
                "latency_ms": round((time.perf_counter() - h_t0) * 1000, 2),
            }

    return {
        "ok": all_ok,
        "transport": tr,
        "protocol_version": MCP_PROTOCOL_VERSION,
        "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
        "checks": checks,
    }


def serve_mcp_stdio() -> int:
    """Chạy máy chủ MCP JSON-RPC 2.0 qua `stdin`/`stdout` (hỗ trợ cả NDJSON và Content-Length LSP framing)."""
    stdin = sys.stdin.buffer
    stdout = sys.stdout.buffer

    def _write_msg(msg: Dict[str, Any], framed: bool) -> None:
        raw = json.dumps(msg, ensure_ascii=False).encode("utf-8")
        if framed:
            header = f"Content-Length: {len(raw)}\r\n\r\n".encode("ascii")
            stdout.write(header + raw)
        else:
            stdout.write(raw + b"\n")
        stdout.flush()

    while True:
        line = stdin.readline()
        if not line:
            break
        stripped = line.strip()
        if not stripped:
            continue

        framed = False
        if stripped.lower().startswith(b"content-length:"):
            framed = True
            try:
                length = int(stripped.split(b":", 1)[1].strip())
            except ValueError:
                continue
            while True:
                hdr = stdin.readline()
                if not hdr or hdr in (b"\r\n", b"\n"):
                    break
            body = stdin.read(length)
        else:
            body = stripped

        try:
            req = json.loads(body.decode("utf-8"))
        except Exception as exc:
            _write_msg(_rpc_error(None, -32700, f"Parse error: {exc}"), framed=framed)
            continue

        resp = handle_mcp_jsonrpc(req)
        if resp is not None:
            _write_msg(resp, framed=framed)
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="Máy chủ MCP 2026-07-28 (Model Context Protocol) cho Karius Academic System (KAS).")
    sub = ap.add_subparsers(dest="sub", required=True)
    sub.add_parser("serve", help="Khởi động MCP Server (JSON-RPC 2.0 qua stdio)")

    p_cfg = sub.add_parser("config", help="In cấu hình JSON kết nối Antigravity / Claude Desktop / Cursor / AI Agent")
    p_cfg.add_argument(
        "--client",
        choices=["generic", "claude", "cursor", "antigravity", "antigravity-http", "http"],
        default="antigravity",
    )
    p_cfg.add_argument("--transport", choices=["auto", "stdio", "http"], default="auto")
    p_cfg.add_argument("--port", type=int, default=8765)
    p_cfg.add_argument("--vault", default="", help="Gắn cố định một kho KAS (tùy chọn, ghi vào biến KAS_VAULT)")

    p_inst = sub.add_parser("install", help="Tự động ghi/gộp cấu hình KAS MCP vào Antigravity, Cursor hoặc Claude Desktop")
    p_inst.add_argument(
        "--client",
        choices=["antigravity", "antigravity_legacy", "antigravity-http", "cursor", "claude"],
        default="antigravity",
    )
    p_inst.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    p_inst.add_argument("--port", type=int, default=8765)
    p_inst.add_argument("--vault", default="", help="Gắn cố định một kho KAS (tùy chọn)")
    p_inst.add_argument("--path", default="", help="Đường dẫn tệp mcp_config.json tùy chỉnh")
    p_inst.add_argument("--all-antigravity", action="store_true", help="Ghi đồng thời cả ~/.gemini/config và ~/.gemini/antigravity")
    p_inst.add_argument("--no-sync-legacy", action="store_true", help="Chỉ ghi ~/.gemini/config/mcp_config.json")
    p_inst.add_argument("--no-backup", action="store_true", help="Không tạo tệp sao lưu .bak")
    p_inst.add_argument("--dry-run", action="store_true", help="Xem trước thay đổi mà không ghi xuống đĩa")
    p_inst.add_argument("--json", action="store_true", help="Xuất kết quả dạng JSON")

    p_uninst = sub.add_parser("uninstall", help="Gỡ cấu hình KAS MCP khỏi Antigravity, Cursor hoặc Claude Desktop")
    p_uninst.add_argument(
        "--client",
        choices=["antigravity", "antigravity_legacy", "cursor", "claude"],
        default="antigravity",
    )
    p_uninst.add_argument("--path", default="", help="Đường dẫn tệp cấu hình tùy chỉnh")
    p_uninst.add_argument("--no-backup", action="store_true")
    p_uninst.add_argument("--dry-run", action="store_true")
    p_uninst.add_argument("--json", action="store_true")

    p_st = sub.add_parser("status", help="Kiểm tra trạng thái kết nối MCP với Antigravity, Cursor và Claude Desktop")
    p_st.add_argument("--port", type=int, default=8765)
    p_st.add_argument("--json", action="store_true")

    p_doc = sub.add_parser("doctor", help="Kiểm chứng bắt tay MCP 2026-07-28 và gọi thử công cụ KAS")
    p_doc.add_argument("--transport", choices=["stdio", "http", "both"], default="stdio")
    p_doc.add_argument("--port", type=int, default=8765)
    p_doc.add_argument("--json", action="store_true")

    sub.add_parser("tools", help="Liệt kê các công cụ MCP mà KAS cung cấp cho Agent")
    sub.add_parser("templates", help="Liệt kê các Resource Templates chuẩn MCP 2026-07-28")
    args = ap.parse_args(argv)

    if args.sub == "serve":
        return serve_mcp_stdio()
    if args.sub == "config":
        print(
            json.dumps(
                generate_mcp_client_config(
                    client=args.client,
                    http_port=args.port,
                    transport=args.transport,
                    vault=args.vault,
                ),
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    if args.sub == "install":
        res = install_mcp_client(
            client=args.client,
            transport=args.transport,
            http_port=args.port,
            vault=args.vault,
            config_path=args.path or None,
            sync_legacy=not args.no_sync_legacy,
            force_legacy=bool(args.all_antigravity),
            backup=not args.no_backup,
            dry_run=bool(args.dry_run),
        )
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        elif res.get("ok"):
            prefix = "[XEM TRƯỚC] " if res.get("dry_run") else "[OK] "
            sc.log(f"{prefix}Đã cấu hình KAS MCP ({res['transport']}) cho `{res['client']}`:")
            for wp in res.get("written_paths") or []:
                sc.log(f"  • Tệp cấu hình: {wp}")
            for bp in res.get("backups") or []:
                sc.log(f"  • Bản sao lưu:  {bp}")
            sc.log(f"  → {res.get('restart_hint', '')}")
        else:
            sc.log(f"[LỖI] {res.get('detail', 'Không thể ghi cấu hình MCP.')}")
        return 0 if res.get("ok") else 1
    if args.sub == "uninstall":
        res = uninstall_mcp_client(
            client=args.client,
            config_path=args.path or None,
            backup=not args.no_backup,
            dry_run=bool(args.dry_run),
        )
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        elif res.get("ok"):
            if res.get("removed_paths"):
                sc.log(f"[OK] Đã gỡ cấu hình KAS khỏi: {', '.join(res['removed_paths'])}")
            else:
                sc.log(f"[INFO] Không tìm thấy mục `{res['server_name']}` trong cấu hình `{args.client}`.")
        else:
            sc.log(f"[LỖI] {res.get('detail', 'Không thể gỡ cấu hình MCP.')}")
        return 0 if res.get("ok") else 1
    if args.sub == "status":
        st = get_mcp_client_status(http_port=args.port)
        if args.json:
            print(json.dumps(st, ensure_ascii=False, indent=2))
        else:
            ag_state = f"ĐÃ KẾT NỐI ({st['antigravity_transport']})" if st["antigravity_connected"] else "CHƯA KẾT NỐI"
            sc.log(
                f"KAS MCP {st['protocol_version']} | {st['tools_count']} công cụ | "
                f"{st['resources_count']} tài nguyên | {st['templates_count']} mẫu kas:// | {st['prompts_count']} prompts"
            )
            sc.log(f"Antigravity: {ag_state}")
            for key, info in st["clients"].items():
                mark = "✓" if info["installed"] else "·"
                tr_txt = f" [{info['transport']}]" if info["installed"] else ""
                err_txt = f" (LỖI: {info['error']})" if info["error"] else ""
                sc.log(f"  {mark} {key:20s}{tr_txt:8s} — {info['path']}{err_txt}")
        return 0
    if args.sub == "doctor":
        rep = verify_mcp_connection(transport=args.transport, http_port=args.port)
        if args.json:
            print(json.dumps(rep, ensure_ascii=False, indent=2))
        else:
            sc.log(f"KAS MCP Doctor ({rep['transport']}) — {'ĐẠT' if rep['ok'] else 'CHƯA ĐẠT'} ({rep['latency_ms']} ms)")
            for k, chk in rep.get("checks", {}).items():
                if chk.get("ok"):
                    sc.log(f"  [OK] {k}: giao thức={chk.get('protocol_version')} ({chk.get('latency_ms')} ms)")
                else:
                    sc.log(f"  [LỖI] {k}: {chk.get('error', 'Thất bại')} {chk.get('hint', '')}".strip())
        return 0 if rep.get("ok") else 1
    if args.sub == "tools":
        for t in get_agent_tool_schemas():
            ann = t.get("annotations") or {}
            ro = "RO" if ann.get("readOnlyHint") else "RW"
            sc.log(f"• [{ro}] {t['name']:26s} — {t['description']}")
        return 0
    if args.sub == "templates":
        for tpl in _mcp_resource_templates():
            sc.log(f"• {tpl['uriTemplate']:42s} — {tpl['description']}")
        return 0
    return 0
