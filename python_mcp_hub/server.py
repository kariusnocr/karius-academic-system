#!/usr/bin/env python3
"""Standalone Python MCP 2026-07-28 Server for Antigravity, Claude Code, Claude Desktop & Cursor.

Runs 100% in Python (stdlib-only HTTP/stdio transport + legacy `src/karius_academic_system/` core):
- Exposes all 50 KAS MCP tools + `kas_discover_tools` + 6 resources + 4 templates + 5 prompts.
- Zero-bypass 3-layer security: default `read_only`, Untrusted Content Fencing, IPI auto-downgrade,
  and structured audit logging into `mcp_audit_log`.
- Supports BOTH:
  1. `--stdio` (NDJSON & LSP `Content-Length`, zero stdout noise)
  2. `--http` (stdlib Streamable HTTP `/mcp` on loopback 127.0.0.1 with constant-time Bearer auth,
     strict Origin validation rejecting `Origin: null`, RFC 204 No Content empty body, and `Mcp-Session-Id`).
"""

from __future__ import annotations

import argparse
import hmac
import json
import os
import secrets
import sys
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import urlparse

HUB_DIR = Path(__file__).resolve().parent
REPO_ROOT = HUB_DIR.parent
SRC_DIR = REPO_ROOT / "src"
if SRC_DIR.is_dir() and str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from karius_academic_system.ai import mcp_server as kas_mcp  # noqa: E402

DEFAULT_ALLOWED_ORIGINS: Set[str] = {
    "http://127.0.0.1",
    "http://localhost",
    "https://127.0.0.1",
    "https://localhost",
}


class _HttpSessionState:
    """Mutable per-session state for Streamable HTTP supporting persistent IPI auto-downgrade."""

    def __init__(self, session_id: str, policy: str, discovery_mode: str) -> None:
        self.session_id = session_id
        self.policy = policy
        self.discovery_mode = discovery_mode
        self.unlocked_domains: List[str] = []
        self.downgraded_by_ipi = False


def _is_origin_allowed(origin: Optional[str], allowed: Set[str]) -> bool:
    if origin is None:
        return True
    cleaned = origin.strip()
    if not cleaned or cleaned.lower() == "null":
        return False
    parsed = urlparse(cleaned)
    if not parsed.scheme or not parsed.hostname:
        return False
    base = f"{parsed.scheme.lower()}://{parsed.hostname.lower()}"
    return base in allowed or cleaned in allowed


def _select_active_vault(vault_slug: str) -> None:
    slug = (vault_slug or "").strip()
    if not slug:
        return
    os.environ["KAS_VAULT"] = slug
    try:
        from karius_academic_system import core as sc

        sc.set_active_vault(slug)
    except Exception as exc:
        print(f"[kas-mcp-hub] Warning: could not switch vault '{slug}': {exc}", file=sys.stderr)


def create_streamable_http_server(
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    bearer_token: str = "",
    default_policy: str = "read_only",
    discovery_mode: str = "full",
    allowed_origins: Optional[Set[str]] = None,
) -> Tuple[ThreadingHTTPServer, str]:
    """Create a stdlib-only MCP 2026-07-28 Streamable HTTP server bound to loopback."""
    eff_token = (bearer_token or "").strip() or secrets.token_urlsafe(24)
    eff_policy = kas_mcp._resolve_mcp_policy(default_policy, default_policy="read_only")
    eff_mode = "progressive" if str(discovery_mode).strip().lower() == "progressive" else "full"
    eff_origins = set(allowed_origins) if allowed_origins is not None else set(DEFAULT_ALLOWED_ORIGINS)

    sessions: Dict[str, _HttpSessionState] = {}
    sessions_lock = threading.Lock()

    class KasMcpHttpHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            # Never pollute stdout; suppress noisy default logs unless verbose.
            if os.environ.get("KAS_MCP_VERBOSE") == "1":
                sys.stderr.write(f"[kas-mcp-http] {format % args}\n")

        def _send_json(
            self,
            status: int,
            payload: Any,
            extra_headers: Optional[Dict[str, str]] = None,
        ) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("MCP-Protocol-Version", kas_mcp.MCP_PROTOCOL_VERSION)
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(raw)

        def _send_no_content(self, extra_headers: Optional[Dict[str, str]] = None) -> None:
            self.send_response(HTTPStatus.NO_CONTENT)
            self.send_header("Content-Length", "0")
            self.send_header("MCP-Protocol-Version", kas_mcp.MCP_PROTOCOL_VERSION)
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()

        def _check_security_headers(self) -> bool:
            origin = self.headers.get("Origin")
            if not _is_origin_allowed(origin, eff_origins):
                self._send_json(
                    HTTPStatus.FORBIDDEN,
                    {"error_code": "FORBIDDEN_ORIGIN", "error_message": "Origin is not allowed."},
                )
                return False

            auth = (self.headers.get("Authorization") or "").strip()
            expected = f"Bearer {eff_token}"
            if not hmac.compare_digest(auth.encode("utf-8"), expected.encode("utf-8")):
                self._send_json(
                    HTTPStatus.UNAUTHORIZED,
                    {"error_code": "UNAUTHORIZED", "error_message": "Valid Bearer token required."},
                )
                return False
            return True

        def do_GET(self) -> None:  # noqa: N802
            if urlparse(self.path).path != "/mcp":
                self._send_json(HTTPStatus.NOT_FOUND, {"error_code": "NOT_FOUND"})
                return
            if not self._check_security_headers():
                return
            with sessions_lock:
                active = len(sessions)
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "server": "karius-academic-system-python-hub",
                    "protocolVersion": kas_mcp.MCP_PROTOCOL_VERSION,
                    "default_policy": eff_policy,
                    "active_sessions": active,
                },
            )

        def do_DELETE(self) -> None:  # noqa: N802
            if urlparse(self.path).path != "/mcp":
                self._send_json(HTTPStatus.NOT_FOUND, {"error_code": "NOT_FOUND"})
                return
            if not self._check_security_headers():
                return
            sid = (self.headers.get("Mcp-Session-Id") or "").strip()
            with sessions_lock:
                removed = sessions.pop(sid, None) if sid else None
            if removed is not None:
                self._send_no_content()
            else:
                self._send_json(HTTPStatus.NOT_FOUND, {"error_code": "SESSION_NOT_FOUND"})

        def do_POST(self) -> None:  # noqa: N802
            if urlparse(self.path).path != "/mcp":
                self._send_json(HTTPStatus.NOT_FOUND, {"error_code": "NOT_FOUND"})
                return
            if not self._check_security_headers():
                return

            try:
                content_len = int(self.headers.get("Content-Length") or "0")
            except ValueError:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error_code": "INVALID_CONTENT_LENGTH"})
                return
            if content_len <= 0 or content_len > 8 * 1024 * 1024:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error_code": "INVALID_BODY_SIZE"})
                return

            raw_body = self.rfile.read(content_len)
            try:
                payload = json.loads(raw_body.decode("utf-8"))
            except Exception:
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}},
                )
                return
            if not isinstance(payload, dict):
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Expected JSON object"}},
                )
                return

            sid = (self.headers.get("Mcp-Session-Id") or "").strip()
            with sessions_lock:
                if sid:
                    session = sessions.get(sid)
                    if session is None:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error_code": "SESSION_NOT_FOUND"})
                        return
                else:
                    sid = f"mcp_{secrets.token_hex(16)}"
                    session = _HttpSessionState(sid, eff_policy, eff_mode)
                    sessions[sid] = session

            resp = kas_mcp.handle_mcp_jsonrpc(
                payload,
                policy=session.policy,
                discovery_mode=session.discovery_mode,
                active_domains=session.unlocked_domains,
                default_policy="read_only",
            )

            # Enforce persistent IPI auto-downgrade & progressive domain unlock across HTTP calls.
            if isinstance(resp, dict):
                res_obj = resp.get("result")
                if isinstance(res_obj, dict):
                    if isinstance(res_obj.get("security"), dict) and res_obj["security"].get("ipi_suspected"):
                        session.policy = "read_only"
                        session.downgraded_by_ipi = True
                    for item in res_obj.get("contents") or []:
                        if isinstance(item, dict) and (item.get("security") or {}).get("ipi_suspected"):
                            session.policy = "read_only"
                            session.downgraded_by_ipi = True
                    sc_obj = res_obj.get("structuredContent")
                    if isinstance(sc_obj, dict) and sc_obj.get("ok") and sc_obj.get("domain") in kas_mcp.MCP_DOMAINS:
                        dom = str(sc_obj["domain"])
                        if dom not in session.unlocked_domains:
                            session.unlocked_domains.append(dom)

            extra = {
                "Mcp-Session-Id": session.session_id,
                "X-KAS-MCP-Policy": session.policy,
            }
            if resp is None:
                # RFC HTTP compliance: 204 No Content with ZERO body bytes for notifications.
                self._send_no_content(extra_headers=extra)
                return

            self._send_json(HTTPStatus.OK, resp, extra_headers=extra)

    httpd = ThreadingHTTPServer((host, int(port)), KasMcpHttpHandler)
    return httpd, eff_token


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="kas-python-mcp-hub",
        description="Dedicated Python MCP 2026-07-28 Server for Antigravity, Claude Code, Claude Desktop & Cursor.",
    )
    sub = ap.add_subparsers(dest="command", required=True)

    p_serve = sub.add_parser("serve", help="Run the Python KAS MCP 2026-07-28 server (stdio or Streamable HTTP).")
    mode = p_serve.add_mutually_exclusive_group()
    mode.add_argument("--stdio", action="store_true", help="Serve over stdin/stdout (default; NDJSON & LSP Content-Length).")
    mode.add_argument("--http", action="store_true", help="Serve Streamable HTTP on loopback /mcp endpoint (stdlib-only).")
    p_serve.add_argument("--host", default="127.0.0.1", help="HTTP bind host (default: 127.0.0.1).")
    p_serve.add_argument("--port", type=int, default=8765, help="HTTP bind port (default: 8765).")
    p_serve.add_argument("--token", default="", help="Bearer token for --http (or set KAS_MCP_TOKEN env var).")
    p_serve.add_argument(
        "--policy",
        choices=list(kas_mcp.MCP_CAPABILITY_POLICIES),
        default="read_only",
        help="MCP capability policy (default: read_only).",
    )
    p_serve.add_argument(
        "--progressive",
        action="store_true",
        help="Enable progressive tool discovery via kas_discover_tools.",
    )
    p_serve.add_argument("--vault", "--kho", dest="vault", default="", help="Optional active vault slug.")

    return ap


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "serve":
        _select_active_vault(args.vault)
        discovery = "progressive" if args.progressive else "full"
        if args.http:
            token = (args.token or os.environ.get("KAS_MCP_TOKEN") or "").strip()
            httpd, eff_token = create_streamable_http_server(
                host=args.host,
                port=args.port,
                bearer_token=token,
                default_policy=args.policy,
                discovery_mode=discovery,
            )
            raw_host, actual_port = httpd.server_address[:2]
            actual_host = raw_host.decode("ascii", errors="replace") if isinstance(raw_host, bytes) else str(raw_host)
            token_note = "(from env/flag)" if token else f"(ephemeral: {eff_token[:6]}...)"
            print(
                f"[kas-mcp-hub] Streamable HTTP MCP 2026-07-28 listening on "
                f"http://{actual_host}:{actual_port}/mcp | policy={args.policy} | token={token_note}",
                file=sys.stderr,
                flush=True,
            )
            try:
                httpd.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                httpd.server_close()
            return 0

        # Default: stdio transport (Antigravity / Claude Code / Claude Desktop / Cursor)
        return int(kas_mcp.serve_mcp_stdio(policy=args.policy, discovery_mode=discovery))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
