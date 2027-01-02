#!/usr/bin/env python3
"""Standalone Python MCP 2026-07-28 Server for Antigravity, Claude Code, Claude Desktop & Cursor.

Runs 100% in Python (stdlib-only HTTP/stdio transport + `src/karius_academic_system/` core):
- Exposes all 53 lean core KAS MCP tools (+ optional plugin tools) + `kas_discover_tools` + 7 resources (including `kas://experience/lessons`) + 4 templates + 6 prompts.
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
import time
from collections import OrderedDict
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import urlparse

HUB_DIR = Path(__file__).resolve().parent
REPO_ROOT = HUB_DIR.parent
SRC_DIR = REPO_ROOT / "src"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if SRC_DIR.is_dir() and str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import contextlib

from karius_academic_system.ai import mcp_server as kas_mcp  # noqa: E402
from karius_academic_system.ai.mcp_server import (  # noqa: E402
    JobContext,
    ResumableLocalJobRunner,
    build_progress_notification,
    emit_mcp_progress,
    get_job_runner,
)
from python_mcp_hub.oauth2_guard import (  # noqa: E402
    PROTECTED_RESOURCE_METADATA_PATH,
    OAuth2AuthResult,
    OAuth2TeamConfig,
    build_protected_resource_metadata,
    check_required_scope,
    extract_bearer_token,
    required_scope_for_mcp_method,
    token_grants_write,
    verify_oauth2_bearer_token,
)

DEFAULT_ALLOWED_ORIGINS: Set[str] = {
    "http://127.0.0.1",
    "http://localhost",
    "https://127.0.0.1",
    "https://localhost",
}

MAX_HTTP_SESSIONS = 256
SESSION_TTL_SECONDS = 3600.0


class _HttpSessionState:
    """Mutable per-session state for Streamable HTTP supporting persistent IPI auto-downgrade."""

    def __init__(
        self,
        session_id: str,
        policy: str,
        discovery_mode: str,
        *,
        owner_subject: str = "",
        enable_sampling: bool = True,
        enable_elicitation: bool = True,
    ) -> None:
        self.session_id = session_id
        self.policy = policy
        self.discovery_mode = discovery_mode
        self.owner_subject = owner_subject
        self.lock = threading.Lock()
        self.unlocked_domains: List[str] = []
        self.downgraded_by_ipi = False
        self.request_count = 0
        self.protocol_session = kas_mcp.McpProtocolSession(
            transport="http", enable_sampling=enable_sampling, enable_elicitation=enable_elicitation
        )
        self.last_seen: float = time.monotonic()


def _is_origin_allowed(origin: Optional[str], allowed: Set[str]) -> bool:
    if origin is None:
        return True
    cleaned = origin.strip()
    if not cleaned or cleaned.lower() == "null":
        return False
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        return False
    if parsed.username is not None or parsed.password is not None:
        return False
    if parsed.path or parsed.params or parsed.query or parsed.fragment:
        return False
    base = f"{parsed.scheme.lower()}://{parsed.hostname.lower()}"
    return base in allowed or cleaned in allowed


def _well_known_metadata_paths(cfg: OAuth2TeamConfig) -> Set[str]:
    paths = {PROTECTED_RESOURCE_METADATA_PATH}
    res_path = (urlparse(cfg.resource_uri).path or "").rstrip("/")
    if res_path and res_path != "/":
        paths.add(f"{PROTECTED_RESOURCE_METADATA_PATH}{res_path}")
    return paths


def _select_active_vault(vault_slug: str) -> None:
    slug = (vault_slug or "").strip()
    if not slug:
        return
    os.environ["KAS_VAULT"] = slug
    try:
        from karius_academic_system.core.config import activate_vault

        activate_vault(slug)
    except Exception as exc:
        print(f"[kas-mcp-hub] Warning: could not switch vault '{slug}': {exc}", file=sys.stderr)


def _is_payload_read_only(payload: Dict[str, Any]) -> bool:
    method = str(payload.get("method") or "").strip()
    if method != "tools/call":
        return True
    params = payload.get("params")
    if not isinstance(params, dict):
        return True
    t_name = str(params.get("name") or "").strip()
    if not t_name or t_name == "kas_discover_tools":
        return True
    t_args = params["arguments"] if isinstance(params.get("arguments"), dict) else {}
    t_schema = next((t for t in kas_mcp.get_agent_tool_schemas() if str(t["name"]) == t_name), None)
    if t_schema is None:
        return True
    return bool(kas_mcp._is_tool_call_read_only(t_name, t_schema, t_args))


class _KasMcpHttpServer(ThreadingHTTPServer):
    """Loopback ThreadingHTTPServer holding session & policy state cleanly."""

    def __init__(
        self,
        server_address: Tuple[str, int],
        *,
        bearer_token: str,
        default_policy: str,
        discovery_mode: str,
        allowed_origins: Set[str],
        max_sessions: int,
        session_ttl_seconds: float,
        enable_sampling: bool = True,
        enable_elicitation: bool = True,
        oauth2_config: Optional[OAuth2TeamConfig] = None,
    ) -> None:
        self.eff_token = bearer_token
        self.eff_policy = default_policy
        self.eff_mode = discovery_mode
        self.eff_origins = allowed_origins
        self.eff_max_sessions = max_sessions
        self.eff_session_ttl = session_ttl_seconds
        self.eff_enable_sampling = bool(enable_sampling)
        self.eff_enable_elicitation = bool(enable_elicitation)
        self.eff_oauth2: Optional[OAuth2TeamConfig] = oauth2_config if (oauth2_config and oauth2_config.enabled) else None
        self.sessions: OrderedDict[str, _HttpSessionState] = OrderedDict()
        self.sessions_lock = threading.Lock()
        super().__init__(server_address, _KasMcpHttpHandler)

    def evict_expired_sessions(self, now: float) -> None:
        for k in [k for k, st in self.sessions.items() if (now - st.last_seen) >= self.eff_session_ttl]:
            self.sessions.pop(k, None)

    def _evict_one_session(self) -> None:
        if not self.sessions:
            return
        newest = next(reversed(self.sessions))
        victim = next((k for k, s in self.sessions.items() if k != newest and s.request_count <= 1 and not s.downgraded_by_ipi), None)
        if victim is None and self.eff_max_sessions > 2:
            victim = next((k for k, s in self.sessions.items() if s.request_count <= 1 and not s.downgraded_by_ipi), None)
        if victim is None:
            victim = next((k for k, s in self.sessions.items() if not s.downgraded_by_ipi), None)
        self.sessions.pop(victim, None) if victim is not None else self.sessions.popitem(last=False)

    def acquire_session(self, sid: str, *, owner_subject: str = "") -> Optional[_HttpSessionState]:
        with self.sessions_lock:
            now = time.monotonic()
            self.evict_expired_sessions(now)
            if sid:
                session = self.sessions.get(sid)
                if session is None:
                    return None
                session.last_seen = now
                session.request_count += 1
                self.sessions.move_to_end(sid)
                return session
            while len(self.sessions) >= self.eff_max_sessions:
                self._evict_one_session()
            new_sid = f"mcp_{secrets.token_hex(16)}"
            session = _HttpSessionState(
                new_sid, self.eff_policy, self.eff_mode, owner_subject=owner_subject,
                enable_sampling=self.eff_enable_sampling, enable_elicitation=self.eff_enable_elicitation,
            )
            session.last_seen = now
            session.request_count = 1
            self.sessions[new_sid] = session
            return session


def _update_session_from_response(session: _HttpSessionState, resp: Optional[Dict[str, Any]]) -> None:
    if not isinstance(resp, dict) or not isinstance(res_obj := resp.get("result"), dict):
        return
    if isinstance(res_obj.get("security"), dict) and res_obj["security"].get("ipi_suspected"):
        session.policy, session.downgraded_by_ipi = "read_only", True
    for item in res_obj.get("contents") or []:
        if isinstance(item, dict) and (item.get("security") or {}).get("ipi_suspected"):
            session.policy, session.downgraded_by_ipi = "read_only", True
    sc_obj = res_obj.get("structuredContent")
    if isinstance(sc_obj, dict) and sc_obj.get("ok") and sc_obj.get("domain") in kas_mcp.MCP_DOMAINS:
        dom = str(sc_obj["domain"])
        if dom not in session.unlocked_domains:
            session.unlocked_domains.append(dom)


class _KasMcpHttpHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: _KasMcpHttpServer  # type: ignore[assignment]

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        if os.environ.get("KAS_MCP_VERBOSE") == "1":
            sys.stderr.write(f"[kas-mcp-http] {format % args}\n")

    def _send_json(self, status: int, payload: Any, extra_headers: Optional[Dict[str, str]] = None) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("MCP-Protocol-Version", kas_mcp.MCP_PROTOCOL_VERSION)
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def _send_no_content(self, extra_headers: Optional[Dict[str, str]] = None) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_header("Content-Length", "0")
        self.send_header("MCP-Protocol-Version", kas_mcp.MCP_PROTOCOL_VERSION)
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()

    def _send_sse_events(self, events: List[Dict[str, Any]], extra_headers: Optional[Dict[str, str]] = None) -> None:
        raw = "".join(f"event: message\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n" for ev in events).encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("MCP-Protocol-Version", kas_mcp.MCP_PROTOCOL_VERSION)
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def _drain_small_body(self) -> None:
        try:
            cl = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            cl = 0
        if 0 < cl <= 65536:
            with contextlib.suppress(OSError):
                self.rfile.read(cl)

    def _check_origin(self, *, drain_body: bool = False) -> bool:
        if not _is_origin_allowed(self.headers.get("Origin"), self.server.eff_origins):
            if drain_body:
                self._drain_small_body()
            self.close_connection = True
            self._send_json(
                HTTPStatus.FORBIDDEN,
                {"error_code": "FORBIDDEN_ORIGIN", "error_message": "Origin is not allowed."},
                extra_headers={"Connection": "close"},
            )
            return False
        return True

    def _send_oauth2_error(self, auth_res: OAuth2AuthResult, *, drain_body: bool = False) -> None:
        if drain_body:
            self._drain_small_body()
        self.close_connection = True
        headers = {"Connection": "close"}
        if auth_res.www_authenticate:
            headers["WWW-Authenticate"] = auth_res.www_authenticate
        self._send_json(
            auth_res.status,
            {"error": auth_res.error, "error_description": auth_res.error_description},
            extra_headers=headers,
        )

    def _authenticate_request(self, *, required_scope: str = "vault:read", drain_body: bool = False) -> Optional[OAuth2AuthResult]:
        if not self._check_origin(drain_body=drain_body):
            return None
        if self.server.eff_oauth2 is not None:
            token = extract_bearer_token(self.headers.get("Authorization"))
            auth_res = verify_oauth2_bearer_token(token, self.server.eff_oauth2, required_scope=required_scope)
            if not auth_res.ok:
                self._send_oauth2_error(auth_res, drain_body=drain_body)
                return None
            return auth_res
        auth = (self.headers.get("Authorization") or "").strip()
        expected = f"Bearer {self.server.eff_token}"
        if not hmac.compare_digest(auth.encode("utf-8"), expected.encode("utf-8")):
            if drain_body:
                self._drain_small_body()
            self.close_connection = True
            self._send_json(
                HTTPStatus.UNAUTHORIZED,
                {"error_code": "UNAUTHORIZED", "error_message": "Valid Bearer token required."},
                extra_headers={"Connection": "close"},
            )
            return None
        return OAuth2AuthResult(ok=True, status=200)

    def _enforce_oauth2_post_scope(self, auth_res: OAuth2AuthResult, payload: Dict[str, Any]) -> bool:
        if self.server.eff_oauth2 is None:
            return True
        raw_params = payload.get("params")
        req_scope = required_scope_for_mcp_method(
            str(payload.get("method") or ""),
            raw_params if isinstance(raw_params, dict) else None,
            is_read_only_call=_is_payload_read_only(payload),
        )
        scoped = check_required_scope(auth_res, self.server.eff_oauth2, req_scope)
        if not scoped.ok:
            self._send_oauth2_error(scoped)
            return False
        return True

    def _resolve_request_policy(self, session: _HttpSessionState, auth_res: OAuth2AuthResult) -> str:
        if session.downgraded_by_ipi:
            return "read_only"
        if self.server.eff_oauth2 is not None and not token_grants_write(auth_res.scopes):
            return "read_only"
        return session.policy

    def _read_post_json(self) -> Optional[Dict[str, Any]]:
        try:
            content_len = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error_code": "INVALID_CONTENT_LENGTH"})
            return None
        if content_len <= 0 or content_len > 8 * 1024 * 1024:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error_code": "INVALID_BODY_SIZE"})
            return None
        try:
            payload = json.loads(self.rfile.read(content_len).decode("utf-8"))
        except Exception:
            self._send_json(HTTPStatus.BAD_REQUEST, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
            return None
        if not isinstance(payload, dict):
            self._send_json(HTTPStatus.BAD_REQUEST, {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Expected JSON object"}})
            return None
        return payload

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if self.server.eff_oauth2 is not None and path in _well_known_metadata_paths(self.server.eff_oauth2):
            if not self._check_origin():
                return
            self._send_json(HTTPStatus.OK, build_protected_resource_metadata(self.server.eff_oauth2))
            return
        if path != "/mcp":
            self._send_json(HTTPStatus.NOT_FOUND, {"error_code": "NOT_FOUND"})
            return
        if self._authenticate_request(required_scope="vault:read") is None:
            return
        with self.server.sessions_lock:
            self.server.evict_expired_sessions(time.monotonic())
            active = len(self.server.sessions)
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True, "server": "karius-academic-system-python-hub",
                "protocolVersion": kas_mcp.MCP_PROTOCOL_VERSION, "default_policy": self.server.eff_policy,
                "discovery_mode": self.server.eff_mode, "enable_sampling": self.server.eff_enable_sampling,
                "enable_elicitation": self.server.eff_enable_elicitation, "active_sessions": active,
                "oauth2_enabled": self.server.eff_oauth2 is not None,
            },
        )

    def _session_owner_matches(self, session: _HttpSessionState, auth_res: OAuth2AuthResult) -> bool:
        if self.server.eff_oauth2 is None:
            return True
        if not session.owner_subject:
            return True
        return hmac.compare_digest(session.owner_subject.encode("utf-8"), (auth_res.subject or "").encode("utf-8"))

    def do_DELETE(self) -> None:  # noqa: N802
        if urlparse(self.path).path != "/mcp":
            self._send_json(HTTPStatus.NOT_FOUND, {"error_code": "NOT_FOUND"})
            return
        auth_res = self._authenticate_request(required_scope="vault:read")
        if auth_res is None:
            return
        sid = (self.headers.get("Mcp-Session-Id") or "").strip()
        with self.server.sessions_lock:
            existing = self.server.sessions.get(sid) if sid else None
            if existing is not None and not self._session_owner_matches(existing, auth_res):
                self._send_json(HTTPStatus.FORBIDDEN, {"error_code": "SESSION_OWNER_MISMATCH"})
                return
            removed = self.server.sessions.pop(sid, None) if sid else None
        if removed is not None:
            self._send_no_content()
        else:
            self._send_json(HTTPStatus.NOT_FOUND, {"error_code": "SESSION_NOT_FOUND"})

    def do_POST(self) -> None:  # noqa: N802
        if urlparse(self.path).path != "/mcp":
            self._drain_small_body()
            self._send_json(HTTPStatus.NOT_FOUND, {"error_code": "NOT_FOUND"})
            return
        auth_res = self._authenticate_request(required_scope="", drain_body=True)
        if auth_res is None:
            return
        if (payload := self._read_post_json()) is None:
            return
        if not self._enforce_oauth2_post_scope(auth_res, payload):
            return
        session = self.server.acquire_session(
            (self.headers.get("Mcp-Session-Id") or "").strip(),
            owner_subject=auth_res.subject if self.server.eff_oauth2 is not None else "",
        )
        if session is None:
            self._send_json(HTTPStatus.NOT_FOUND, {"error_code": "SESSION_NOT_FOUND"})
            return
        if not self._session_owner_matches(session, auth_res):
            self._send_json(HTTPStatus.FORBIDDEN, {"error_code": "SESSION_OWNER_MISMATCH"})
            return

        progress_events: List[Dict[str, Any]] = []
        with session.lock:
            eff_policy = self._resolve_request_policy(session, auth_res)
            resp = kas_mcp.handle_mcp_jsonrpc(
                payload, policy=eff_policy, discovery_mode=session.discovery_mode,
                active_domains=session.unlocked_domains, default_policy="read_only", progress_sink=progress_events.append,
                session=session.protocol_session, transport="http",
            )
            _update_session_from_response(session, resp)
            resp_policy = "read_only" if (session.downgraded_by_ipi or eff_policy == "read_only") else session.policy
        extra = {"Mcp-Session-Id": session.session_id, "X-KAS-MCP-Policy": resp_policy}
        if progress_events:
            extra["X-KAS-Progress-Events"] = str(len(progress_events))
        if resp is None:
            self._send_no_content(extra_headers=extra)
            return
        if "text/event-stream" in (self.headers.get("Accept") or "").lower() and progress_events:
            self._send_sse_events([*progress_events, resp], extra_headers=extra)
            return
        self._send_json(HTTPStatus.OK, resp, extra_headers=extra)


def create_streamable_http_server(
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    bearer_token: str = "",
    default_policy: str = "read_only",
    discovery_mode: str = "full",
    allowed_origins: Optional[Set[str]] = None,
    max_sessions: int = MAX_HTTP_SESSIONS,
    session_ttl_seconds: float = SESSION_TTL_SECONDS,
    enable_sampling: bool = True,
    enable_elicitation: bool = True,
    oauth2_config: Optional[OAuth2TeamConfig] = None,
) -> Tuple[ThreadingHTTPServer, str]:
    """Create a stdlib-only MCP 2026-07-28 Streamable HTTP server bound to loopback."""
    eff_token = (bearer_token or "").strip() or secrets.token_urlsafe(24)
    httpd = _KasMcpHttpServer(
        (host, int(port)),
        bearer_token=eff_token,
        default_policy=kas_mcp._resolve_mcp_policy(default_policy, default_policy="read_only"),
        discovery_mode="progressive" if str(discovery_mode).strip().lower() == "progressive" else "full",
        allowed_origins=set(allowed_origins) if allowed_origins is not None else set(DEFAULT_ALLOWED_ORIGINS),
        max_sessions=max(1, int(max_sessions)),
        session_ttl_seconds=max(0.0, float(session_ttl_seconds)),
        enable_sampling=enable_sampling,
        enable_elicitation=enable_elicitation,
        oauth2_config=oauth2_config,
    )
    return httpd, eff_token


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="kas-python-mcp-hub", description="Dedicated Python MCP 2026-07-28 Server for Antigravity, Claude Code, Claude Desktop & Cursor.")
    sub = ap.add_subparsers(dest="command", required=True)
    p_serve = sub.add_parser("serve", help="Run the Python KAS MCP 2026-07-28 server (stdio or Streamable HTTP).")
    mode = p_serve.add_mutually_exclusive_group()
    mode.add_argument("--stdio", action="store_true")
    mode.add_argument("--http", action="store_true")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8765)
    p_serve.add_argument("--token", default="")
    p_serve.add_argument("--policy", choices=list(kas_mcp.MCP_CAPABILITY_POLICIES), default="read_only")
    p_serve.add_argument("--progressive", action="store_true")
    p_serve.add_argument("--discovery", choices=["flat", "progressive"], default="")
    p_serve.add_argument("--sampling", action=argparse.BooleanOptionalAction, default=True)
    p_serve.add_argument("--elicitation", action=argparse.BooleanOptionalAction, default=True)
    p_serve.add_argument("--oauth2-team-gateway", action="store_true", default=False)
    p_serve.add_argument("--oauth2-issuer", default="")
    p_serve.add_argument("--oauth2-resource-uri", default="")
    p_serve.add_argument("--vault", "--kho", dest="vault", default="")
    return ap


def _build_oauth2_config_from_args(args: argparse.Namespace) -> Optional[OAuth2TeamConfig]:
    if not bool(getattr(args, "oauth2_team_gateway", False)):
        return None
    issuer = str(getattr(args, "oauth2_issuer", "") or "").strip()
    if not issuer:
        raise ValueError("--oauth2-issuer must be non-empty when --oauth2-team-gateway is enabled.")
    res_uri = str(getattr(args, "oauth2_resource_uri", "") or "").strip() or f"http://{args.host}:{args.port}/mcp"
    return OAuth2TeamConfig(
        enabled=True,
        resource_uri=res_uri,
        authorization_servers=(issuer,),
        expected_issuer=issuer,
    )


def main(argv: Optional[List[str]] = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    if not raw_argv:
        raw_argv = ["serve", "--stdio", "--policy", "read_only"]
    elif raw_argv[0].startswith("-") and raw_argv[0] not in {"-h", "--help"}:
        raw_argv = ["serve", *raw_argv]
    args = build_parser().parse_args(raw_argv)
    if args.command == "serve":
        _select_active_vault(args.vault)
        discovery = "progressive" if (args.progressive or args.discovery == "progressive") else "full"
        if args.http:
            token = (args.token or os.environ.get("KAS_MCP_TOKEN") or "").strip()
            try:
                oauth2_cfg = _build_oauth2_config_from_args(args)
            except ValueError as exc:
                print(f"[kas-mcp-hub] Error: {exc}", file=sys.stderr)
                return 2
            httpd, eff_token = create_streamable_http_server(
                host=args.host, port=args.port, bearer_token=token, default_policy=args.policy, discovery_mode=discovery,
                enable_sampling=bool(args.sampling), enable_elicitation=bool(args.elicitation),
                oauth2_config=oauth2_cfg,
            )
            raw_host, actual_port = httpd.server_address[:2]
            actual_host = raw_host.decode("ascii", errors="replace") if isinstance(raw_host, bytes) else str(raw_host)
            auth_note = "oauth2-team-gateway" if oauth2_cfg else ("(from env/flag)" if token else f"(ephemeral: {eff_token[:6]}...)")
            print(f"[kas-mcp-hub] Streamable HTTP MCP 2026-07-28 listening on http://{actual_host}:{actual_port}/mcp | policy={args.policy} | discovery={discovery} | auth={auth_note}", file=sys.stderr, flush=True)
            try:
                httpd.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                httpd.server_close()
            return 0
        return int(
            kas_mcp.serve_mcp_stdio(
                policy=args.policy, discovery_mode=discovery,
                enable_sampling=bool(args.sampling), enable_elicitation=bool(args.elicitation),
            )
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "DEFAULT_ALLOWED_ORIGINS", "JobContext", "MAX_HTTP_SESSIONS", "OAuth2TeamConfig",
    "ResumableLocalJobRunner", "SESSION_TTL_SECONDS", "build_parser", "build_progress_notification",
    "create_streamable_http_server", "emit_mcp_progress", "get_job_runner", "main",
]
