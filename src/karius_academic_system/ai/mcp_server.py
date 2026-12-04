"""Máy chủ Model Context Protocol (MCP `2026-07-28` / `2025-11-25` / `2024-11-05` — JSON-RPC 2.0) thuần Python cho KAS v2.1.0.

Hỗ trợ:
- Thương lượng phiên bản giao thức `2026-07-28`, `2025-11-25` và tương thích ngược `2024-11-05`.
- Stateless Streamable HTTP (`POST /mcp` và `POST /api/mcp`) + stdio (`kas mcp serve`).
- 19+ công cụ kèm Tool Annotations (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`).
- Resource Templates (`kas://vault/{slug}/file/{doc_uid}`, `.../content/{doc_uid}`, `.../annotations/{doc_uid}`).
"""

from __future__ import annotations

import json
import re
import sys
from typing import Any, Dict, List, Optional, Tuple

from karius_academic_system import APP_NAME, __version__
from karius_academic_system import core as sc
from karius_academic_system.ai.tools import execute_agent_tool, get_agent_tool_schemas
from karius_academic_system.core.naming_rules import get_active_naming_rules

MCP_PROTOCOL_VERSION = "2026-07-28"
SUPPORTED_PROTOCOL_VERSIONS = ("2026-07-28", "2025-11-25", "2024-11-05")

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


def generate_mcp_client_config(client: str = "generic", http_port: int = 8765) -> Dict[str, Any]:
    """Sinh đoạn cấu hình JSON sẵn sàng dán vào Claude Desktop, Cursor, Windsurf, Antigravity hoặc client MCP bất kỳ."""
    if client == "antigravity-fcc":
        from karius_academic_system.ai.fcc import generate_antigravity_fcc_bundle

        return generate_antigravity_fcc_bundle(kas_http_port=http_port)
    py_exe = sys.executable or "python3"
    stdio_entry = {
        "command": py_exe,
        "args": ["-m", "karius_academic_system", "mcp", "serve"],
        "env": {"PYTHONUTF8": "1"},
    }
    if client == "http":
        return {
            "mcpServers": {
                "karius-academic-system": {
                    "url": f"http://127.0.0.1:{http_port}/mcp",
                    "legacyUrl": f"http://127.0.0.1:{http_port}/api/mcp",
                    "transport": "streamable-http",
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                }
            }
        }
    return {"mcpServers": {"karius-academic-system": stdio_entry}}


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
    p_cfg = sub.add_parser("config", help="In cấu hình JSON kết nối Claude Desktop / Cursor / Antigravity / FCC / AI Agent")
    p_cfg.add_argument("--client", choices=["generic", "claude", "cursor", "antigravity", "antigravity-fcc", "http"], default="generic")
    p_cfg.add_argument("--port", type=int, default=8765)
    sub.add_parser("tools", help="Liệt kê các công cụ MCP mà KAS cung cấp cho Agent")
    sub.add_parser("templates", help="Liệt kê các Resource Templates chuẩn MCP 2026-07-28")
    args = ap.parse_args(argv)

    if args.sub == "serve":
        return serve_mcp_stdio()
    if args.sub == "config":
        print(json.dumps(generate_mcp_client_config(client=args.client, http_port=args.port), ensure_ascii=False, indent=2))
        return 0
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
