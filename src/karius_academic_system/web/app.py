"""Ứng dụng Web Dashboard cục bộ (`kas ui`) — Karius Academic System (KAS) (FastAPI + máy chủ thuần Python an toàn Smart App Control).

Toàn bộ 251 tuyến API được định tuyến qua bảng khai báo dùng chung (`routes_v1_compat.py` + `routes_v2.py`),
bảo đảm tương đương 100% giữa FastAPI và `stdlib-http` (Windows 11 SAC-Safe & Android Chaquopy).
"""

import argparse
import http.server
import json
import threading
import time
import urllib.parse
import webbrowser
from typing import Any, Callable, Dict, List, Optional, Tuple

from karius_academic_system import APP_NAME, APP_SHORT, __version__
from karius_academic_system import core as sc
from karius_academic_system.core.job_queue import get_event_bus
from karius_academic_system.web import lifecycle as lc
from karius_academic_system.web import routes_v1_compat as _rv1
from karius_academic_system.web import routes_v2 as _rv2
from karius_academic_system.web.auth_middleware import (
    SECURITY_HEADERS as _SECURITY_HEADERS,
)
from karius_academic_system.web.auth_middleware import (
    check_csrf_origin as _check_csrf_origin,
)
from karius_academic_system.web.auth_middleware import (
    check_request_access as _check_request_access,
)
from karius_academic_system.web.auth_middleware import (
    extract_lan_device_token as _extract_lan_device_token,
)
from karius_academic_system.web.auth_middleware import (
    extract_session_token as _extract_session_token,
)
from karius_academic_system.web.static_assets import (
    read_static_asset as _read_static_asset,
)
from karius_academic_system.web.static_assets import (
    render_index_html as _render_index_html,
)
from karius_academic_system.web.static_assets import (
    safe_raw_headers as _safe_raw_headers,
)
from karius_academic_system.web.static_assets import (
    stream_raw_file_to_stdlib as _stream_raw_file_to_stdlib,
)
from karius_academic_system.web.v1_handlers_ops import (  # noqa: F401
    _api_task_run_data,
    _api_task_status_data,
)

__all__ = [
    "create_app",
    "create_stdlib_server",
    "run_web_server",
    "start_embedded_server",
    "_check_request_access",
    "_read_static_asset",
    "_api_task_run_data",
    "_api_task_status_data",
]


def create_stdlib_server(host: str = "127.0.0.1", port: int = 8765) -> http.server.ThreadingHTTPServer:
    """
    Khởi tạo máy chủ HTTP thuần thư viện chuẩn Python (`http.server.ThreadingHTTPServer`).
    Không nạp bất kỳ tệp `.pyd`/`.dll` ngoài nào — chạy hoàn hảo trên Windows 11 bật Smart App Control.
    """

    class _DashboardHandler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _session_token(self) -> str:
            return _extract_session_token(
                cookie_header=str(self.headers.get("Cookie") or ""),
                header_token=str(self.headers.get("X-KAS-Session") or ""),
            )

        def _lan_token(self) -> str:
            return _extract_lan_device_token(
                cookie_header=str(self.headers.get("Cookie") or ""),
                header_token=str(self.headers.get("X-KAS-LAN-Token") or ""),
            )

        def _client_ip(self) -> str:
            addr = getattr(self, "client_address", None)
            return str(addr[0]) if isinstance(addr, tuple) and addr else ""

        def _server_host_port(self) -> Tuple[str, int]:
            srv_addr = getattr(self.server, "server_address", ("127.0.0.1", 8765))
            if isinstance(srv_addr, tuple) and len(srv_addr) >= 2:
                return str(srv_addr[0]), int(srv_addr[1])
            return "127.0.0.1", 8765

        def _send_bytes(
            self,
            status: int,
            body: bytes,
            content_type: str,
            extra_headers: Optional[List[Tuple[str, str]]] = None,
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            sent_keys = {hk.lower() for hk, _ in (extra_headers or [])}
            for sk, sv in _SECURITY_HEADERS:
                if sk.lower() not in sent_keys:
                    self.send_header(sk, sv)
            for hk, hv in extra_headers or []:
                self.send_header(hk, hv)
            self.end_headers()
            self.wfile.write(body)

        def _send_json(
            self,
            status: int,
            payload: Any,
            extra_headers: Optional[List[Tuple[str, str]]] = None,
        ) -> None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self._send_bytes(status, data, "application/json; charset=utf-8", extra_headers=extra_headers)

        def _read_json_any(self) -> Any:
            raw_len = int(self.headers.get("Content-Length") or "0")
            if raw_len <= 0:
                return {}
            raw = self.rfile.read(min(raw_len, 4 * 1024 * 1024))
            try:
                return json.loads(raw.decode("utf-8"))
            except Exception:
                return {}

        def _read_json_body(self) -> Dict[str, Any]:
            parsed = self._read_json_any()
            return parsed if isinstance(parsed, dict) else {}

        def _serve_sse_chunks(self, gen: Any) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.send_header("X-Accel-Buffering", "no")
            for sk, sv in _SECURITY_HEADERS:
                self.send_header(sk, sv)
            self.end_headers()
            self.close_connection = True
            try:
                for chunk in gen:
                    self.wfile.write(chunk)
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                return

        def _serve_sse(self, last_event_id: Optional[int]) -> None:
            """Phát luồng SSE (`/api/events`) cho tới khi máy khách ngắt kết nối."""
            from karius_academic_system.web import streaming

            self._serve_sse_chunks(streaming.sse_stream(_rv2.event_bus(), last_event_id=last_event_id))

        def _send_v1_response(self, res: _rv1.V1Response) -> None:
            if res.raw_file is not None:
                fpath, mime, dl_name = res.raw_file
                _stream_raw_file_to_stdlib(self, fpath, mime, dl_name, str(self.headers.get("Range") or ""))
                return
            extra = list(res.extra_headers) if res.extra_headers else None
            if res.raw_bytes is not None:
                self._send_bytes(res.status, res.raw_bytes, res.content_type, extra_headers=extra)
            else:
                self._send_json(res.status, res.payload, extra_headers=extra)
            if res.shutdown_delay is not None:
                lc.trigger_graceful_shutdown(delay_sec=res.shutdown_delay, close_windows=True)

        def _dispatch_v1(self, method: str, path: str, qs: Dict[str, List[str]], body: Any) -> bool:
            found = _rv1.match(method, path)
            if not found:
                return False
            route, params = found
            flat = {k: v[0] for k, v in qs.items() if v}
            srv_host, srv_port = self._server_host_port()
            ctx = _rv1.V1Context(
                client_ip=self._client_ip(),
                session_token=self._session_token(),
                lan_token=self._lan_token(),
                server_host=srv_host,
                server_port=srv_port,
                is_stdlib=True,
            )
            res = _rv1.dispatch(route, params, flat, body if isinstance(body, dict) else {}, ctx)
            self._send_v1_response(res)
            return True

        def _dispatch_v2(self, method: str, path: str, qs: Dict[str, List[str]], body: Any) -> bool:
            """Chuyển yêu cầu cho bảng định tuyến khai báo dùng chung (`web/routes_v2.py`); trả về True nếu đã xử lý."""
            found = _rv2.match(method, path)
            if not found:
                return False
            route, params = found
            flat = {k: v[0] for k, v in qs.items() if v}
            if route.stream == "sse":
                last = self.headers.get("Last-Event-ID") or flat.get("last_event_id") or ""
                self._serve_sse(int(last) if str(last).isdigit() else None)
                return True
            if route.stream == "ai_sse":
                self._serve_sse_chunks(_rv2.handle_ai_chat_stream(body if isinstance(body, dict) else {}))
                return True
            if route.stream == "mcp":
                proto = str(self.headers.get("MCP-Protocol-Version") or "")
                disc = str(self.headers.get("X-KAS-MCP-Discovery") or flat.get("discovery") or "").strip()
                code, data, extra_hdrs = _rv2.handle_mcp_streamable_http(
                    body,
                    protocol_header=proto,
                    discovery_mode=disc or None,
                )
                self._send_json(code, data, extra_headers=list(extra_hdrs.items()))
                return True
            if route.stream == "thumb":
                code, raw_bytes, ctype = _rv2.handle_thumb(flat)
                self._send_bytes(code, raw_bytes, ctype)
                return True
            if route.stream == "lan_file_get":
                code, raw_bytes, ctype = _rv2.handle_lan_file_get(flat)
                self._send_bytes(code, raw_bytes, ctype)
                return True
            if route.stream == "lan_file_put":
                clen = max(0, int(self.headers.get("Content-Length") or "0"))
                code, data = _rv2.handle_lan_file_put(flat, self.rfile.read(clen) if clen else b"")
                self._send_json(code, data)
                return True
            if route.stream == "upload_to":
                code, data = _rv2.handle_upload_to(
                    flat.get("path", ""),
                    self.rfile.read,
                    str(self.headers.get("Content-Type") or ""),
                    int(self.headers.get("Content-Length") or "0"),
                )
                self._send_json(code, data)
                return True
            if route.stream == "upload":
                code, data = _rv2.handle_upload(
                    self.rfile.read,
                    str(self.headers.get("Content-Type") or ""),
                    int(self.headers.get("Content-Length") or "0"),
                )
                self._send_json(code, data)
                return True
            code, data = _rv2.dispatch(route, params, flat, body if isinstance(body, dict) else {})
            self._send_json(code, data)
            return True

        def _serve_static_or_pwa(self, path: str) -> bool:
            if path in {"/", "/index.html"}:
                self._send_bytes(200, _render_index_html().encode("utf-8"), "text/html; charset=utf-8")
                return True
            if path == "/manifest.webmanifest":
                asset = _read_static_asset("manifest.webmanifest")
                self._send_bytes(200, asset[0], asset[1]) if asset else self._send_json(404, {"detail": "Không tìm thấy manifest.webmanifest"})
                return True
            if path == "/sw.js":
                asset = _read_static_asset("sw.js")
                if asset:
                    self._send_bytes(200, asset[0], asset[1], extra_headers=[("Service-Worker-Allowed", "/")])
                else:
                    self._send_json(404, {"detail": "Không tìm thấy sw.js"})
                return True
            if path.startswith("/static/"):
                asset = _read_static_asset(urllib.parse.unquote(path[len("/static/") :]))
                self._send_bytes(200, asset[0], asset[1]) if asset else self._send_json(404, {"detail": f"Không tìm thấy tệp tĩnh: {path}"})
                return True
            return False

        def _check_guard(self, path: str, *, check_csrf: bool) -> bool:
            if check_csrf and (path.startswith("/api/") or path == "/mcp"):
                csrf_err = _check_csrf_origin(
                    host_header=str(self.headers.get("Host") or ""),
                    origin_header=str(self.headers.get("Origin") or ""),
                    referer_header=str(self.headers.get("Referer") or ""),
                )
                if csrf_err:
                    self._send_json(403, {"ok": False, "code": "csrf_origin_mismatch", "detail": csrf_err})
                    return False
            denied = _check_request_access(
                path,
                self._session_token(),
                lan_token=self._lan_token(),
                client_ip=self._client_ip(),
            )
            if denied is not None:
                self._send_json(denied[0], denied[1])
                return False
            return True

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path, qs = parsed.path, urllib.parse.parse_qs(parsed.query)
            try:
                if self._serve_static_or_pwa(path) or not self._check_guard(path, check_csrf=False):
                    return
                if self._dispatch_v2("GET", path, qs, {}) or self._dispatch_v1("GET", path, qs, {}):
                    return
                self._send_json(404, {"detail": f"Không tìm thấy đường dẫn: {path}"})
            except Exception as exc:
                sc.record_exception("web_http", exc, message=f"HTTP GET 500 tại {path}: {exc}", source="stdlib-http")
                self._send_json(500, {"detail": str(exc)})

        def do_DELETE(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path, qs = parsed.path, urllib.parse.parse_qs(parsed.query)
            try:
                if not self._check_guard(path, check_csrf=True):
                    return
                if path == "/mcp":
                    self._send_json(204, {"ok": True})
                    return
                if self._dispatch_v2("DELETE", path, qs, {}) or self._dispatch_v1("DELETE", path, qs, {}):
                    return
                self._send_json(404, {"detail": f"Không tìm thấy đường dẫn DELETE {path}"})
            except Exception as exc:
                self._send_json(500, {"detail": str(exc)})

        def do_POST(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path, qs = parsed.path, urllib.parse.parse_qs(parsed.query)
            if path in {"/api/upload", "/api/explorer/upload-to", "/api/sync/lan/file"}:
                body: Any = {}
            elif path == "/mcp":
                body = self._read_json_any()
            else:
                body = self._read_json_body()
            try:
                if not self._check_guard(path, check_csrf=True):
                    return
                if self._dispatch_v2("POST", path, qs, body) or self._dispatch_v1("POST", path, qs, body):
                    return
                self._send_json(404, {"detail": f"Không tìm thấy đường dẫn: {path}"})
            except Exception as exc:
                sc.record_exception("web_http", exc, message=f"HTTP POST 500 tại {path}: {exc}", source="stdlib-http")
                self._send_json(500, {"detail": str(exc)})

    http.server.ThreadingHTTPServer.allow_reuse_address = True
    httpd = http.server.ThreadingHTTPServer((host, port), _DashboardHandler)

    def _stop_this_httpd() -> None:
        get_event_bus().close()
        try:
            httpd.shutdown()
            httpd.server_close()
        except Exception:
            pass

    lc.register_shutdown_hook(_stop_this_httpd)
    httpd._kas_stop_hook = _stop_this_httpd  # type: ignore[attr-defined]
    return httpd


def create_app() -> Any:
    """Khởi tạo ứng dụng FastAPI phục vụ giao diện quản trị cục bộ `kas ui`."""
    try:
        from fastapi import FastAPI, HTTPException, Request
        from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
    except (ImportError, OSError) as exc:
        raise RuntimeError(
            'Thiếu thư viện Web UI hoặc DLL bị chặn bởi Smart App Control. Dùng máy chủ thuần Python (`kas ui --stdlib`).'
        ) from exc

    from starlette.concurrency import run_in_threadpool
    from starlette.responses import StreamingResponse

    from karius_academic_system.web import android_bridge
    from karius_academic_system.web import streaming as _streaming

    app = FastAPI(
        title=f"{APP_NAME} ({APP_SHORT})",
        version=__version__,
        description="Hệ thống quản trị tri thức, đa kho dữ liệu, cài đặt, dòng lệnh, tài khoản, kết nối bên thứ 3 & AI/MCP Agent.",
    )

    def _req_client_ip(request: Request) -> str:
        return str(request.client.host) if request.client and request.client.host else ""

    def _req_tok(request: Request) -> str:
        return _extract_session_token(
            cookie_header=request.headers.get("cookie", ""),
            header_token=request.headers.get("x-kas-session", ""),
        )

    def _req_lan_tok(request: Request) -> str:
        return _extract_lan_device_token(
            cookie_header=request.headers.get("cookie", ""),
            header_token=request.headers.get("x-kas-lan-token", ""),
        )

    @app.middleware("http")
    async def kas_auth_guard(request: Request, call_next: Any) -> Any:
        path = request.url.path
        if request.method.upper() in {"POST", "PUT", "PATCH", "DELETE"} and (path.startswith("/api/") or path == "/mcp"):
            csrf_err = _check_csrf_origin(
                host_header=request.headers.get("host", ""),
                origin_header=request.headers.get("origin", ""),
                referer_header=request.headers.get("referer", ""),
            )
            if csrf_err:
                resp: Any = JSONResponse({"ok": False, "code": "csrf_origin_mismatch", "detail": csrf_err}, status_code=403)
                for sk, sv in _SECURITY_HEADERS:
                    resp.headers.setdefault(sk, sv)
                return resp

        denied = _check_request_access(
            path,
            _req_tok(request),
            lan_token=_req_lan_tok(request),
            client_ip=_req_client_ip(request),
        )
        if denied is not None:
            resp = JSONResponse(denied[1], status_code=denied[0])
            for sk, sv in _SECURITY_HEADERS:
                resp.headers.setdefault(sk, sv)
            return resp
        resp = await call_next(request)
        for sk, sv in _SECURITY_HEADERS:
            resp.headers.setdefault(sk, sv)
        return resp

    @app.get("/", response_class=HTMLResponse)
    def index_page() -> HTMLResponse:
        return HTMLResponse(_render_index_html())

    @app.get("/manifest.webmanifest")
    def pwa_manifest() -> Response:
        asset = _read_static_asset("manifest.webmanifest")
        if asset is None:
            raise HTTPException(status_code=404, detail="Không tìm thấy manifest.webmanifest")
        return Response(content=asset[0], media_type=asset[1], headers={"Cache-Control": "no-store"})

    @app.get("/sw.js")
    def pwa_service_worker() -> Response:
        asset = _read_static_asset("sw.js")
        if asset is None:
            raise HTTPException(status_code=404, detail="Không tìm thấy sw.js")
        return Response(
            content=asset[0],
            media_type=asset[1],
            headers={"Cache-Control": "no-store", "Service-Worker-Allowed": "/"},
        )

    @app.get("/static/{filename:path}")
    def static_asset(filename: str) -> Response:
        asset = _read_static_asset(filename)
        if asset is None:
            raise HTTPException(status_code=404, detail=f"Không tìm thấy tệp tĩnh: /static/{filename}")
        return Response(content=asset[0], media_type=asset[1], headers={"Cache-Control": "no-store"})

    def _register_v1_route(route: _rv1.V1Route) -> None:
        async def _endpoint(request: Request) -> Response:
            body: Dict[str, Any] = {}
            if request.method.upper() in {"POST", "PUT", "PATCH"}:
                try:
                    parsed_body = await request.json()
                    body = parsed_body if isinstance(parsed_body, dict) else {}
                except Exception:
                    body = {}
            cur_host, cur_port = android_bridge.get_active_server_binding()
            srv_host = cur_host or (request.url.hostname or "127.0.0.1")
            srv_port = int(cur_port or request.url.port or 8765)
            ctx = _rv1.V1Context(
                client_ip=_req_client_ip(request),
                session_token=_req_tok(request),
                lan_token=_req_lan_tok(request),
                server_host=srv_host,
                server_port=srv_port,
                is_stdlib=False,
            )
            res = await run_in_threadpool(
                _rv1.dispatch,
                route,
                dict(request.path_params),
                dict(request.query_params),
                body,
                ctx,
            )
            if res.shutdown_delay is not None:
                lc.trigger_graceful_shutdown(delay_sec=res.shutdown_delay, close_windows=True)
            if res.raw_file is not None:
                fpath, mime, dl_name = res.raw_file
                hdrs = dict(_safe_raw_headers(dl_name, mime))
                hdrs["Cache-Control"] = "no-store"
                return FileResponse(path=str(fpath), media_type=mime, headers=hdrs)
            extra_map = dict(res.extra_headers)
            if res.raw_bytes is not None:
                extra_map.setdefault("Cache-Control", "no-store")
                return Response(content=res.raw_bytes, status_code=res.status, media_type=res.content_type, headers=extra_map)
            return JSONResponse(res.payload, status_code=res.status, headers=extra_map or None)

        app.add_api_route(route.fastapi_path, _endpoint, methods=[route.method], name=f"v1 {route.method} {route.template}")

    def _register_v2_route(route: _rv2.Route) -> None:
        async def _endpoint(request: Request) -> Response:
            import tempfile

            flat = dict(request.query_params)
            if route.stream == "sse":
                last = request.headers.get("last-event-id") or flat.get("last_event_id") or ""
                gen = _streaming.sse_stream(_rv2.event_bus(), last_event_id=int(last) if str(last).isdigit() else None)
                return StreamingResponse(
                    gen,
                    media_type="text/event-stream",
                    headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
                )
            if route.stream == "ai_sse":
                try:
                    parsed_body = await request.json()
                    bdict = parsed_body if isinstance(parsed_body, dict) else {}
                except Exception:
                    bdict = {}
                return StreamingResponse(
                    _rv2.handle_ai_chat_stream(bdict),
                    media_type="text/event-stream",
                    headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
                )
            if route.stream == "mcp":
                try:
                    raw_payload = await request.json()
                except Exception:
                    raw_payload = {}
                proto = request.headers.get("mcp-protocol-version", "")
                disc = (request.headers.get("x-kas-mcp-discovery", "") or flat.get("discovery", "")).strip()
                code, data, extra_hdrs = await run_in_threadpool(
                    lambda: _rv2.handle_mcp_streamable_http(raw_payload, proto, discovery_mode=disc or None)
                )
                return JSONResponse(data, status_code=code, headers=extra_hdrs)
            if route.stream == "thumb":
                code, raw_bytes, ctype = await run_in_threadpool(_rv2.handle_thumb, flat)
                return Response(content=raw_bytes, status_code=code, media_type=ctype)
            if route.stream == "lan_file_get":
                code, raw_bytes, ctype = await run_in_threadpool(_rv2.handle_lan_file_get, flat)
                return Response(content=raw_bytes, status_code=code, media_type=ctype)
            if route.stream == "lan_file_put":
                raw_payload = await request.body()
                code, data = await run_in_threadpool(_rv2.handle_lan_file_put, flat, raw_payload)
                return JSONResponse(data, status_code=code)
            if route.stream in {"upload", "upload_to"}:
                clen = int(request.headers.get("content-length") or "0")
                if clen > _streaming.DEFAULT_MAX_UPLOAD_BYTES:
                    return JSONResponse({"ok": False, "code": "too_large", "detail": "Tệp quá lớn."}, status_code=413)
                spool = tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024)
                try:
                    received = 0
                    async for chunk in request.stream():
                        received += len(chunk)
                        if received > _streaming.DEFAULT_MAX_UPLOAD_BYTES:
                            return JSONResponse({"ok": False, "code": "too_large", "detail": "Tệp quá lớn."}, status_code=413)
                        spool.write(chunk)
                    spool.seek(0)
                    if route.stream == "upload_to":
                        code, data = await run_in_threadpool(
                            _rv2.handle_upload_to, flat.get("path", ""), spool.read, request.headers.get("content-type", ""), received
                        )
                    else:
                        code, data = await run_in_threadpool(
                            _rv2.handle_upload, spool.read, request.headers.get("content-type", ""), received
                        )
                finally:
                    spool.close()
                return JSONResponse(data, status_code=code)
            body: Dict[str, Any] = {}
            if request.method.upper() in {"POST", "PUT", "PATCH"}:
                try:
                    parsed_body = await request.json()
                    body = parsed_body if isinstance(parsed_body, dict) else {}
                except Exception:
                    body = {}
            code, data = await run_in_threadpool(_rv2.dispatch, route, dict(request.path_params), flat, body)
            return JSONResponse(data, status_code=code)

        app.add_api_route(route.fastapi_path, _endpoint, methods=[route.method], name=f"v2 {route.method} {route.template}")

    for _v1_route in _rv1.V1_ROUTES:
        _register_v1_route(_v1_route)
    for _v2_route in _rv2.ROUTES:
        _register_v2_route(_v2_route)

    return app


def start_embedded_server(
    host: str = "127.0.0.1",
    port: int = 8765,
    prefer_stdlib: bool = False,
) -> Tuple[threading.Thread, Callable[[], None], str]:
    """Khởi chạy máy chủ nền trả về `(thread, stop_fn, engine_name)` (tự dự phòng `--stdlib` trên Windows SAC)."""
    from karius_academic_system.web import android_bridge

    sc.refresh_system_path()
    sc.install_global_exception_hooks()
    if not prefer_stdlib:
        try:
            import uvicorn

            app = create_app()
            get_event_bus().reopen()
            config = uvicorn.Config(app, host=host, port=port, log_level="warning", timeout_graceful_shutdown=3)
            server = uvicorn.Server(config)

            def _stop_uvicorn() -> None:
                get_event_bus().close()
                android_bridge.stop_lan_discovery_responder()
                server.should_exit = True
                lc.unregister_shutdown_hook(_stop_uvicorn)

            app.state.stop_callback = _stop_uvicorn
            lc.register_shutdown_hook(_stop_uvicorn)
            th = threading.Thread(target=server.run, daemon=True)
            th.start()
            deadline = time.monotonic() + 5.0
            while not server.started and th.is_alive() and time.monotonic() < deadline:
                time.sleep(0.05)
            if server.started:
                android_bridge.set_active_server_binding(host, port)
                if android_bridge.is_lan_host(host):
                    android_bridge.start_lan_discovery_responder(http_port=port)
                return th, _stop_uvicorn, "fastapi+uvicorn"
            lc.unregister_shutdown_hook(_stop_uvicorn)
        except (ImportError, OSError, RuntimeError):
            pass

    get_event_bus().reopen()
    httpd = create_stdlib_server(host=host, port=port)
    actual_port = int(httpd.server_address[1])
    android_bridge.set_active_server_binding(host, actual_port)
    if android_bridge.is_lan_host(host):
        android_bridge.start_lan_discovery_responder(http_port=actual_port)

    th = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True)
    th.start()

    def _stop() -> None:
        get_event_bus().close()
        android_bridge.stop_lan_discovery_responder()
        hook = getattr(httpd, "_kas_stop_hook", None)
        if callable(hook):
            lc.unregister_shutdown_hook(hook)
        try:
            httpd.shutdown()
            httpd.server_close()
        except Exception:
            pass

    return th, _stop, "stdlib-http"


def run_web_server(argv: Optional[List[str]] = None) -> int:
    st = sc.load_app_settings()
    ap = argparse.ArgumentParser(prog="kas ui", description=f"Khởi chạy giao diện Web Dashboard {APP_NAME} ({APP_SHORT}).")
    ap.add_argument("--host", default=st.ui_host, help=f"Địa chỉ lắng nghe (mặc định {st.ui_host})")
    ap.add_argument("--port", type=int, default=st.ui_port, help=f"Cổng HTTP (mặc định {st.ui_port})")
    ap.add_argument("--open", action="store_true", dest="open_browser", help="Tự mở trình duyệt sau khi khởi chạy")
    ap.add_argument("--stdlib", action="store_true", help="Dùng máy chủ HTTP thuần Python (không nạp .pyd/.dll ngoài)")
    args = ap.parse_args(argv)

    lc.set_process_exit_allowed(True)
    sc.install_global_exception_hooks()
    browser_host = "127.0.0.1" if (args.host or "") in {"", "0.0.0.0", "::"} else args.host
    url = f"http://{browser_host}:{args.port}"
    th, stop_fn, engine = start_embedded_server(host=args.host, port=args.port, prefer_stdlib=args.stdlib)
    lc.register_runtime(host=args.host, port=args.port, stdlib=(engine == "stdlib-http"), mode="ui")
    sc.log(f"{APP_NAME} ({APP_SHORT}) UI v{__version__} ({engine}) đang chạy tại {url} (bind={args.host}:{args.port})")
    try:
        from karius_academic_system.ops.updater import maybe_start_background_update_check

        maybe_start_background_update_check()
    except Exception:
        pass
    if args.open_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        while th.is_alive():
            time.sleep(0.35)
    except KeyboardInterrupt:
        sc.log("Đang dừng máy chủ Web UI...")
        stop_fn()
    finally:
        lc.clear_runtime(only_if_self=True)
    return 0
