"""Tuyến API Terminal Emulator tương tác (`/api/terminal/*`) dùng chung cho cả stdlib-http và FastAPI."""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Tuple

from karius_academic_system.cli.terminal import get_terminal_manager, is_http_host_terminal_enabled

_HOST_SHELL_DISABLED_DETAIL = (
    "Chế độ OS shell (`host`) qua HTTP bị tắt mặc định để chống RCE. "
    "Hãy dùng chế độ `kas`, mở trực tiếp `kas shell --host` trên máy, hoặc bật tường minh `KAS_ALLOW_HTTP_HOST_TERMINAL=1`."
)


def _h_terminal_list(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    mgr = get_terminal_manager()
    if query.get("ensure", "1") != "0" and not mgr.list_sessions():
        mgr.ensure_default_session()
    caps = dict(mgr.capabilities())
    caps["http_host_enabled"] = is_http_host_terminal_enabled()
    return 200, {
        "ok": True,
        "sessions": mgr.list_sessions(),
        "capabilities": caps,
    }


def _h_terminal_create(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    mgr = get_terminal_manager()
    mode = str(body.get("mode") or "kas").strip().lower()
    if mode == "host" and not is_http_host_terminal_enabled():
        return 403, {"ok": False, "code": "host_shell_disabled", "detail": _HOST_SHELL_DISABLED_DETAIL}
    title = str(body.get("title") or "").strip()
    sess = mgr.create_session(mode=mode, title=title)
    return 201, {
        "ok": True,
        "session": sess.snapshot(since=0),
        "sessions": mgr.list_sessions(),
    }


def _h_terminal_get(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    mgr = get_terminal_manager()
    sid = str(params.get("name") or "").strip()
    sess = mgr.get_session(sid)
    if sess is None:
        return 404, {"ok": False, "detail": f"Không tìm thấy phiên Terminal `{sid}`."}
    try:
        since = max(0, int(query.get("since", "0") or "0"))
    except ValueError:
        since = 0
    return 200, {"ok": True, "session": sess.snapshot(since=since)}


def _h_terminal_exec(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    mgr = get_terminal_manager()
    sid = str(params.get("name") or "").strip()
    sess = mgr.get_session(sid)
    if sess is None:
        return 404, {"ok": False, "detail": f"Không tìm thấy phiên Terminal `{sid}`."}
    raw_cmd = str(body.get("command") or "")
    if bool(body.get("sync", False)):
        res = sess.execute_sync(raw_cmd)
        return (200 if res.get("ok") else 200), res
    return sess.execute_async(raw_cmd)


def _h_terminal_interrupt(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    mgr = get_terminal_manager()
    sid = str(params.get("name") or "").strip()
    sess = mgr.get_session(sid)
    if sess is None:
        return 404, {"ok": False, "detail": f"Không tìm thấy phiên Terminal `{sid}`."}
    res = sess.interrupt()
    return 200, {**res, "session": sess.snapshot(since=0)}


def _h_terminal_complete(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    mgr = get_terminal_manager()
    sid = str(params.get("name") or "").strip()
    sess = mgr.get_session(sid)
    if sess is None:
        return 404, {"ok": False, "detail": f"Không tìm thấy phiên Terminal `{sid}`."}
    line = str(body.get("line") or "")
    return 200, {"ok": True, **sess.complete(line)}


def _h_terminal_mode(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    mgr = get_terminal_manager()
    sid = str(params.get("name") or "").strip()
    sess = mgr.get_session(sid)
    if sess is None:
        return 404, {"ok": False, "detail": f"Không tìm thấy phiên Terminal `{sid}`."}
    if bool(body.get("clear", False)):
        sess.clear_buffer()
        return 200, {"ok": True, "session": sess.snapshot(since=0)}
    new_mode = str(body.get("mode") or "").strip().lower()
    if not new_mode:
        return 400, {"ok": False, "detail": "Thiếu tham số `mode` (`kas` hoặc `host`) hoặc `clear: true`."}
    if new_mode == "host" and not is_http_host_terminal_enabled():
        return 403, {"ok": False, "code": "host_shell_disabled", "detail": _HOST_SHELL_DISABLED_DETAIL}
    res = sess.set_mode(new_mode)
    return (200 if res.get("ok") else 400), res


def _h_terminal_delete(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    mgr = get_terminal_manager()
    sid = str(params.get("name") or "").strip()
    ok = mgr.close_session(sid)
    if not ok:
        return 404, {"ok": False, "detail": f"Không tìm thấy phiên Terminal `{sid}`."}
    return 200, {"ok": True, "closed": sid, "sessions": mgr.list_sessions()}


def build_terminal_routes(route_cls: Callable[..., Any]) -> List[Any]:
    """Khai báo toàn bộ tuyến `/api/terminal/*` tương thích 100% cả stdlib-http và FastAPI."""
    return [
        route_cls("GET", "/api/terminal/sessions", _h_terminal_list, summary="Danh sách phiên Terminal Emulator & khả năng shell"),
        route_cls("POST", "/api/terminal/sessions", _h_terminal_create, summary="Tạo phiên Terminal Emulator mới (`kas` hoặc `host`)"),
        route_cls("GET", "/api/terminal/sessions/{name}", _h_terminal_get, summary="Đọc trạng thái & luồng ANSI mới của phiên Terminal"),
        route_cls("POST", "/api/terminal/sessions/{name}/exec", _h_terminal_exec, summary="Thực thi lệnh trong phiên Terminal Emulator"),
        route_cls("POST", "/api/terminal/sessions/{name}/interrupt", _h_terminal_interrupt, summary="Gửi Ctrl+C dừng tác vụ đang chạy trong Terminal"),
        route_cls("POST", "/api/terminal/sessions/{name}/complete", _h_terminal_complete, summary="Gợi ý Tab Autocomplete theo ngữ cảnh cho Terminal"),
        route_cls("POST", "/api/terminal/sessions/{name}/mode", _h_terminal_mode, summary="Đổi chế độ `kas`/`host` hoặc xóa màn hình Terminal"),
        route_cls("DELETE", "/api/terminal/sessions/{name}", _h_terminal_delete, summary="Đóng một phiên Terminal Emulator"),
    ]
