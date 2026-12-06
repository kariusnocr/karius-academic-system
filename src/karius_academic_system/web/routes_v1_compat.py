"""Bảng định tuyến tương thích v1 khai báo dùng chung cho FastAPI & `stdlib-http` (`routes_v1_compat.py`).

Toàn bộ 81 tuyến API v1 được khai báo MỘT lần duy nhất (`V1_ROUTES`) và chạy qua cùng một hàm xử lý
trên cả hai máy chủ web, loại bỏ hoàn toàn bản sao thủ công giữa `create_app()` và `create_stdlib_server()`.
"""

from __future__ import annotations

import re
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from karius_academic_system import core as sc
from karius_academic_system.web import lifecycle as lc
from karius_academic_system.web.auth_middleware import lan_device_cookie_header, session_cookie_header
from karius_academic_system.web.v1_handlers_admin import (
    _api_account_delete_data,
    _api_account_login_data,
    _api_account_logout_data,
    _api_account_password_data,
    _api_account_register_data,
    _api_account_update_data,
    _api_agent_execute_data,
    _api_agent_tools_data,
    _api_ai_chat_data,
    _api_ai_config_get_data,
    _api_ai_config_save_data,
    _api_android_info_data,
    _api_android_init_vault_data,
    _api_android_lan_mode_data,
    _api_android_lan_pair_data,
    _api_android_lan_pin_data,
    _api_android_lan_revoke_data,
    _api_console_clear_history_data,
    _api_console_history_data,
    _api_console_job_data,
    _api_console_run_data,
    _api_health_data,
    _api_integrations_connector_add_data,
    _api_integrations_connector_remove_data,
    _api_integrations_github_connect_data,
    _api_integrations_google_callback_data,
    _api_integrations_google_creds_data,
    _api_integrations_google_login_data,
    _api_logs_clear_data,
    _api_logs_client_data,
    _api_logs_list_data,
    _api_mcp_rpc_data,
    _api_rules_get_data,
    _api_rules_preview_data,
    _api_rules_reset_data,
    _api_rules_save_data,
    _api_settings_check_update_data,
    _api_settings_export_data,
    _api_settings_get_data,
    _api_settings_import_data,
    _api_settings_reset_data,
    _api_settings_save_data,
)
from karius_academic_system.web.v1_handlers_ops import (
    _api_audit_data,
    _api_catalog_execute_data,
    _api_catalog_plan_data,
    _api_doctor_data,
    _api_explorer_list_data,
    _api_explorer_open_os_data,
    _api_explorer_preview_data,
    _api_explorer_tree_data,
    _api_junk_data,
    _api_overview_data,
    _api_search_data,
    _api_setup_job_data,
    _api_setup_plan_data,
    _api_setup_run_data,
    _api_task_run_data,
    _api_task_status_data,
    _api_undo_list_data,
    _api_undo_run_data,
    _api_uninstall_plan_data,
    _api_uninstall_run_data,
    _api_update_apply_data,
    _api_update_check_data,
    _api_update_job_data,
    _api_update_skip_data,
    _api_vault_activate_data,
    _api_vault_add_data,
    _api_vault_init_structure_data,
    _api_vault_remove_data,
    _api_vaults_list_data,
)


@dataclass(frozen=True)
class V1Context:
    """Ngữ cảnh HTTP tối thiểu dùng chung cho cả FastAPI và `stdlib-http`."""

    client_ip: str = ""
    session_token: str = ""
    lan_token: str = ""
    server_host: str = "127.0.0.1"
    server_port: int = 8765
    is_stdlib: bool = True


@dataclass(frozen=True)
class V1Response:
    """Phản hồi chuẩn hóa cho tuyến v1 (JSON, tải tệp nhị phân, tệp thô hỗ trợ Range hoặc tín hiệu tắt máy chủ)."""

    status: int
    payload: Any = None
    extra_headers: Tuple[Tuple[str, str], ...] = ()
    raw_bytes: Optional[bytes] = None
    content_type: str = "application/json; charset=utf-8"
    raw_file: Optional[Tuple[Path, str, str]] = None
    shutdown_delay: Optional[float] = None


V1Handler = Callable[[Dict[str, str], Dict[str, str], Dict[str, Any], V1Context], V1Response]


@dataclass(frozen=True)
class V1Route:
    method: str
    template: str
    handler: V1Handler
    summary: str = ""

    @property
    def regex(self) -> "re.Pattern[str]":
        pattern = re.sub(
            r"\{(\w+)\}",
            r"(?P<\1>[^/]+)",
            re.escape(self.template).replace(r"\{", "{").replace(r"\}", "}"),
        )
        return re.compile("^" + pattern + "$")

    @property
    def fastapi_path(self) -> str:
        return self.template


def _q_bool(query: Dict[str, str], key: str, default: bool = False) -> bool:
    raw = query.get(key)
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes"}


def _q_int(query: Dict[str, str], key: str, default: int, *, lo: int = 1, hi: int = 10_000) -> int:
    try:
        val = int(query.get(key) or default)
    except (TypeError, ValueError):
        val = default
    return max(lo, min(hi, val))


def _j(code: int, payload: Any, hdrs: Optional[List[Tuple[str, str]]] = None) -> V1Response:
    return V1Response(status=code, payload=payload, extra_headers=tuple(hdrs or ()))


def _ok(payload: Any) -> V1Response:
    return V1Response(status=200, payload=payload)


def _pair(res: Tuple[int, Any]) -> V1Response:
    return V1Response(status=res[0], payload=res[1])


def _param(params: Dict[str, str], key: str) -> str:
    return urllib.parse.unquote(str(params.get(key) or ""))


def _shutdown_for_rebind() -> None:
    lc.trigger_graceful_shutdown(
        delay_sec=0.35,
        close_windows=(lc.get_runtime_ui_mode() == "pywebview"),
    )


# ==================== CÁC HANDLER TƯƠNG THÍCH V1 ====================


def _h_health(p: Dict[str, str], q: Dict[str, str], b: Dict[str, Any], ctx: V1Context) -> V1Response:
    return _ok(_api_health_data())


def _h_android_info(p: Dict[str, str], q: Dict[str, str], b: Dict[str, Any], ctx: V1Context) -> V1Response:
    return _ok(_api_android_info_data(port=ctx.server_port, listening_host=ctx.server_host))


def _h_android_lan_pin_get(p: Dict[str, str], q: Dict[str, str], b: Dict[str, Any], ctx: V1Context) -> V1Response:
    return _ok(_api_android_lan_pin_data(port=ctx.server_port, rotate=False))


def _h_android_lan_pin_post(p: Dict[str, str], q: Dict[str, str], b: Dict[str, Any], ctx: V1Context) -> V1Response:
    return _ok(_api_android_lan_pin_data(port=ctx.server_port, rotate=True))


def _h_android_lan_pair(p: Dict[str, str], q: Dict[str, str], b: Dict[str, Any], ctx: V1Context) -> V1Response:
    code, data, new_tok, retry = _api_android_lan_pair_data(b, client_ip=ctx.client_ip)
    hdrs: List[Tuple[str, str]] = []
    if new_tok:
        hdrs.append(("Set-Cookie", lan_device_cookie_header(new_tok)))
    if retry > 0:
        hdrs.append(("Retry-After", str(retry)))
    return _j(code, data, hdrs)


def _h_android_lan_revoke(p: Dict[str, str], q: Dict[str, str], b: Dict[str, Any], ctx: V1Context) -> V1Response:
    return _pair(_api_android_lan_revoke_data(b))


def _h_android_init_vault(p: Dict[str, str], q: Dict[str, str], b: Dict[str, Any], ctx: V1Context) -> V1Response:
    return _pair(_api_android_init_vault_data(b))


def _h_android_lan_mode(p: Dict[str, str], q: Dict[str, str], b: Dict[str, Any], ctx: V1Context) -> V1Response:
    code, data = _api_android_lan_mode_data(
        b,
        current_host=ctx.server_host,
        port=ctx.server_port,
        stdlib=ctx.is_stdlib,
        shutdown_cb=_shutdown_for_rebind,
    )
    return _j(code, data)


def _h_logs_list(p: Dict[str, str], q: Dict[str, str], b: Dict[str, Any], ctx: V1Context) -> V1Response:
    return _ok(
        _api_logs_list_data(
            level=q.get("level", ""),
            category=q.get("category", ""),
            query=q.get("q", ""),
            limit=_q_int(q, "limit", 200, lo=1, hi=5000),
        )
    )


def _h_logs_export(p: Dict[str, str], q: Dict[str, str], b: Dict[str, Any], ctx: V1Context) -> V1Response:
    fname, ctype, raw_bytes = sc.export_logs_bundle(
        fmt=q.get("format", "txt") or "txt",
        level=q.get("level", ""),
        limit=_q_int(q, "limit", 1000, lo=1, hi=10000),
    )
    return V1Response(
        status=200,
        raw_bytes=raw_bytes,
        content_type=ctype,
        extra_headers=(
            ("Content-Disposition", f'attachment; filename="{fname}"'),
            ("X-Content-Type-Options", "nosniff"),
        ),
    )


def _h_logs_client(p: Dict[str, str], q: Dict[str, str], b: Dict[str, Any], ctx: V1Context) -> V1Response:
    return _pair(_api_logs_client_data(b))


def _h_logs_clear(p: Dict[str, str], q: Dict[str, str], b: Dict[str, Any], ctx: V1Context) -> V1Response:
    return _ok(_api_logs_clear_data())


def _h_account_status(p: Dict[str, str], q: Dict[str, str], b: Dict[str, Any], ctx: V1Context) -> V1Response:
    return _ok(sc.account_status(ctx.session_token, lan_token=ctx.lan_token, client_ip=ctx.client_ip))


def _h_account_register(p: Dict[str, str], q: Dict[str, str], b: Dict[str, Any], ctx: V1Context) -> V1Response:
    code, data, new_tok = _api_account_register_data(b)
    hdrs = [("Set-Cookie", session_cookie_header(new_tok))] if (code == 200 and new_tok) else []
    return _j(code, data, hdrs)


def _h_account_login(p: Dict[str, str], q: Dict[str, str], b: Dict[str, Any], ctx: V1Context) -> V1Response:
    code, data, new_tok, retry = _api_account_login_data(b, client_ip=ctx.client_ip)
    hdrs: List[Tuple[str, str]] = []
    if new_tok:
        hdrs.append(("Set-Cookie", session_cookie_header(new_tok)))
    if retry > 0:
        hdrs.append(("Retry-After", str(retry)))
    return _j(code, data, hdrs)


def _h_account_logout(p: Dict[str, str], q: Dict[str, str], b: Dict[str, Any], ctx: V1Context) -> V1Response:
    code, data = _api_account_logout_data(ctx.session_token)
    return _j(code, data, [("Set-Cookie", session_cookie_header(None))])


def _h_account_update(p: Dict[str, str], q: Dict[str, str], b: Dict[str, Any], ctx: V1Context) -> V1Response:
    return _pair(_api_account_update_data(b, ctx.session_token))


def _h_account_password(p: Dict[str, str], q: Dict[str, str], b: Dict[str, Any], ctx: V1Context) -> V1Response:
    return _pair(_api_account_password_data(b))


def _h_account_delete(p: Dict[str, str], q: Dict[str, str], b: Dict[str, Any], ctx: V1Context) -> V1Response:
    code, data = _api_account_delete_data(b)
    hdrs = [("Set-Cookie", session_cookie_header(None))] if code == 200 else []
    return _j(code, data, hdrs)


def _h_search(p: Dict[str, str], q: Dict[str, str], b: Dict[str, Any], ctx: V1Context) -> V1Response:
    query_str = (q.get("q") or "").strip()
    if not query_str:
        return _j(422, {"detail": "Thiếu tham số truy vấn `q`."})
    return _ok(
        _api_search_data(
            query_str,
            branch=q.get("branch") or None,
            limit=_q_int(q, "limit", 50, lo=1, hi=200),
            scope=q.get("scope", "name") or "name",
            all_vaults=_q_bool(q, "all_vaults", False),
        )
    )


def _h_explorer_raw(p: Dict[str, str], q: Dict[str, str], b: Dict[str, Any], ctx: V1Context) -> V1Response:
    from karius_academic_system.ops import explorer

    try:
        fpath, mime, dl_name = explorer.read_raw_local_file(item_id=q.get("id", ""), path=q.get("path", ""))
    except Exception as exc:
        return _j(explorer.safe_error_status(exc), {"detail": str(exc)})
    return V1Response(status=200, raw_file=(fpath, mime, dl_name))


def _h_uninstall_run(p: Dict[str, str], q: Dict[str, str], b: Dict[str, Any], ctx: V1Context) -> V1Response:
    code, data, should_stop = _api_uninstall_run_data(b, port=ctx.server_port)
    return V1Response(status=code, payload=data, shutdown_delay=0.45 if should_stop else None)


def _h_update_apply(p: Dict[str, str], q: Dict[str, str], b: Dict[str, Any], ctx: V1Context) -> V1Response:
    code, data = _api_update_apply_data(
        b,
        host=ctx.server_host,
        port=ctx.server_port,
        stdlib=ctx.is_stdlib,
        shutdown_cb=_shutdown_for_rebind,
    )
    return _j(code, data)


def _h_undo_run(p: Dict[str, str], q: Dict[str, str], b: Dict[str, Any], ctx: V1Context) -> V1Response:
    bid = _param(p, "batch_id")
    ex = _q_bool(q, "execute", False) or bool(b.get("execute", False))
    return _pair(_api_undo_run_data(bid, execute=ex))


def _h_shutdown(p: Dict[str, str], q: Dict[str, str], b: Dict[str, Any], ctx: V1Context) -> V1Response:
    return V1Response(
        status=200,
        payload={"ok": True, "closing": True, "message": "Đang tắt máy chủ cục bộ..."},
        shutdown_delay=0.35,
    )


# ==================== BẢNG 81 TUYẾN V1 DÙNG CHUNG ====================

V1_ROUTES: List[V1Route] = [
    V1Route("GET", "/api/health", _h_health, "Trạng thái máy chủ và kho đang kích hoạt"),
    V1Route("GET", "/api/android/info", _h_android_info, "Thông tin môi trường Android & địa chỉ Wi-Fi LAN"),
    V1Route("GET", "/api/android/lan-pin", _h_android_lan_pin_get, "Lấy mã PIN/QR ghép nối Wi-Fi LAN"),
    V1Route("POST", "/api/android/lan-pin", _h_android_lan_pin_post, "Xoay vòng mã PIN ghép nối Wi-Fi LAN"),
    V1Route("POST", "/api/android/lan-pair", _h_android_lan_pair, "Ghép nối thiết bị Wi-Fi LAN bằng mã PIN"),
    V1Route("POST", "/api/android/lan-devices/revoke", _h_android_lan_revoke, "Thu hồi phiên thiết bị Wi-Fi LAN"),
    V1Route("POST", "/api/android/init-vault", _h_android_init_vault, "Khởi tạo nhanh kho cục bộ Android"),
    V1Route("POST", "/api/android/lan-mode", _h_android_lan_mode, "Bật/tắt chia sẻ máy chủ qua Wi-Fi LAN"),
    V1Route("GET", "/api/logs", _h_logs_list, "Danh sách nhật kí sự cố và hệ thống"),
    V1Route("GET", "/api/logs/export", _h_logs_export, "Xuất gói nhật kí tải về"),
    V1Route("POST", "/api/logs/client", _h_logs_client, "Ghi nhận sự kiện lỗi từ giao diện Web"),
    V1Route("POST", "/api/logs/clear", _h_logs_clear, "Xóa sạch nhật kí hệ thống"),
    V1Route("GET", "/api/account/status", _h_account_status, "Trạng thái tài khoản & khóa ứng dụng"),
    V1Route("POST", "/api/account/register", _h_account_register, "Đăng ký tài khoản khóa ứng dụng cục bộ"),
    V1Route("POST", "/api/account/login", _h_account_login, "Đăng nhập mở khóa phiên làm việc"),
    V1Route("POST", "/api/account/logout", _h_account_logout, "Đăng xuất phiên làm việc"),
    V1Route("POST", "/api/account/update", _h_account_update, "Cập nhật hồ sơ & bật/tắt khóa ứng dụng"),
    V1Route("POST", "/api/account/password", _h_account_password, "Đổi mật khẩu tài khoản cục bộ"),
    V1Route("POST", "/api/account/delete", _h_account_delete, "Xóa tài khoản cục bộ"),
    V1Route("GET", "/api/integrations", lambda p, q, b, ctx: _ok(sc.get_all_integrations_summary()), "Tổng quan kết nối bên thứ ba"),
    V1Route("POST", "/api/integrations/google/credentials", lambda p, q, b, ctx: _pair(_api_integrations_google_creds_data(b)), "Lưu Google OAuth credentials"),
    V1Route("POST", "/api/integrations/google/login", lambda p, q, b, ctx: _pair(_api_integrations_google_login_data(b)), "Khởi chạy đăng nhập Google OAuth"),
    V1Route("POST", "/api/integrations/google/oauth-callback", lambda p, q, b, ctx: _pair(_api_integrations_google_callback_data(b)), "Xử lý Google OAuth callback"),
    V1Route("GET", "/api/integrations/google/login-status", lambda p, q, b, ctx: _ok(sc.get_google_oauth_login_state()), "Trạng thái luồng đăng nhập Google OAuth"),
    V1Route("POST", "/api/integrations/google/logout", lambda p, q, b, ctx: _ok(sc.disconnect_google_drive()), "Ngắt kết nối Google Drive"),
    V1Route("POST", "/api/integrations/github/connect", lambda p, q, b, ctx: _pair(_api_integrations_github_connect_data(b)), "Kết nối mã thông báo GitHub"),
    V1Route("POST", "/api/integrations/github/disconnect", lambda p, q, b, ctx: _ok({"ok": True, "github": sc.disconnect_github()}), "Ngắt kết nối GitHub"),
    V1Route("POST", "/api/integrations/connectors/add", lambda p, q, b, ctx: _pair(_api_integrations_connector_add_data(b)), "Thêm kết nối tùy chỉnh"),
    V1Route("POST", "/api/integrations/connectors/remove", lambda p, q, b, ctx: _pair(_api_integrations_connector_remove_data(b)), "Xóa kết nối tùy chỉnh"),
    V1Route("GET", "/api/settings", lambda p, q, b, ctx: _ok(_api_settings_get_data()), "Đọc cấu hình ứng dụng"),
    V1Route("POST", "/api/settings", lambda p, q, b, ctx: _pair(_api_settings_save_data(b)), "Lưu cấu hình ứng dụng"),
    V1Route("POST", "/api/settings/reset", lambda p, q, b, ctx: _ok(_api_settings_reset_data()), "Khôi phục cấu hình mặc định"),
    V1Route("GET", "/api/settings/check-update", lambda p, q, b, ctx: _ok(_api_settings_check_update_data()), "Kiểm tra bản phát hành mới (settings)"),
    V1Route("GET", "/api/settings/export", lambda p, q, b, ctx: _ok(_api_settings_export_data()), "Xuất cấu hình & quy tắc đặt tên"),
    V1Route("POST", "/api/settings/import", lambda p, q, b, ctx: _pair(_api_settings_import_data(b)), "Nhập cấu hình & quy tắc đặt tên"),
    V1Route("GET", "/api/console/history", lambda p, q, b, ctx: _ok(_api_console_history_data()), "Lịch sử dòng lệnh tích hợp"),
    V1Route("POST", "/api/console/run", lambda p, q, b, ctx: _pair(_api_console_run_data(b)), "Chạy lệnh KAS trong Console"),
    V1Route("GET", "/api/console/jobs/{job_id}", lambda p, q, b, ctx: _pair(_api_console_job_data(_param(p, "job_id"))), "Chi tiết phiên lệnh Console"),
    V1Route("POST", "/api/console/history/clear", lambda p, q, b, ctx: _ok(_api_console_clear_history_data()), "Xóa lịch sử Console"),
    V1Route("GET", "/api/vaults", lambda p, q, b, ctx: _ok(_api_vaults_list_data()), "Danh sách kho dữ liệu đã đăng ký"),
    V1Route("POST", "/api/vaults/add", lambda p, q, b, ctx: _pair(_api_vault_add_data(b)), "Thêm kho dữ liệu mới"),
    V1Route("POST", "/api/vaults/activate", lambda p, q, b, ctx: _pair(_api_vault_activate_data(b)), "Chuyển kho đang hoạt động"),
    V1Route("POST", "/api/vaults/remove", lambda p, q, b, ctx: _pair(_api_vault_remove_data(b)), "Gỡ kho khỏi danh sách"),
    V1Route("POST", "/api/vaults/init-structure", lambda p, q, b, ctx: _pair(_api_vault_init_structure_data(b)), "Khởi tạo khung thư mục học thuật V7"),
    V1Route("GET", "/api/rules", lambda p, q, b, ctx: _ok(_api_rules_get_data()), "Đọc bộ quy tắc đặt tên"),
    V1Route("POST", "/api/rules", lambda p, q, b, ctx: _pair(_api_rules_save_data(b)), "Lưu bộ quy tắc đặt tên"),
    V1Route("POST", "/api/rules/reset", lambda p, q, b, ctx: _pair(_api_rules_reset_data(b)), "Đặt lại quy tắc đặt tên"),
    V1Route("POST", "/api/rules/preview", lambda p, q, b, ctx: _pair(_api_rules_preview_data(b)), "Xem trước kết quả chuẩn hóa tên"),
    V1Route("GET", "/api/ai/config", lambda p, q, b, ctx: _ok(_api_ai_config_get_data(port=ctx.server_port)), "Đọc cấu hình AI & thông tin MCP"),
    V1Route("POST", "/api/ai/config", lambda p, q, b, ctx: _pair(_api_ai_config_save_data(b)), "Lưu cấu hình AI"),
    V1Route("POST", "/api/ai/chat", lambda p, q, b, ctx: _pair(_api_ai_chat_data(b)), "Trò chuyện AI (JSON sync)"),
    V1Route("GET", "/api/agent/tools", lambda p, q, b, ctx: _ok(_api_agent_tools_data()), "Danh sách công cụ AI Agent / MCP"),
    V1Route("POST", "/api/agent/execute", lambda p, q, b, ctx: _pair(_api_agent_execute_data(b)), "Thực thi trực tiếp một công cụ AI Agent"),
    V1Route("POST", "/api/mcp", lambda p, q, b, ctx: _pair(_api_mcp_rpc_data(b)), "Điểm cuối JSON-RPC MCP kế thừa"),
    V1Route("GET", "/api/overview", lambda p, q, b, ctx: _ok(_api_overview_data()), "Thống kê tổng quan kho"),
    V1Route("GET", "/api/search", _h_search, "Tìm kiếm FTS5 theo tên và nội dung"),
    V1Route(
        "GET",
        "/api/explorer/list",
        lambda p, q, b, ctx: _pair(
            _api_explorer_list_data(
                path=q.get("path", ""),
                sort_by=q.get("sort", "name") or "name",
                order=q.get("order", "asc") or "asc",
                filter_q=q.get("q", ""),
            )
        ),
        "Liệt kê tệp/thư mục trong Vault Explorer",
    ),
    V1Route("GET", "/api/explorer/tree", lambda p, q, b, ctx: _pair(_api_explorer_tree_data(path=q.get("path", ""))), "Cây thư mục Vault Explorer"),
    V1Route(
        "GET",
        "/api/explorer/preview",
        lambda p, q, b, ctx: _pair(
            _api_explorer_preview_data(
                item_id=q.get("id", ""),
                path=q.get("path", ""),
                fetch_drive=_q_bool(q, "fetch_drive", False),
            )
        ),
        "Xem trước nội dung tệp",
    ),
    V1Route("GET", "/api/explorer/raw", _h_explorer_raw, "Đọc luồng nhị phân tệp cục bộ (hỗ trợ Range)"),
    V1Route("POST", "/api/explorer/open-os", lambda p, q, b, ctx: _pair(_api_explorer_open_os_data(b)), "Mở tệp/thư mục bằng ứng dụng hệ điều hành"),
    V1Route(
        "GET",
        "/api/audit",
        lambda p, q, b, ctx: _ok(_api_audit_data(branch=q.get("branch") or None, limit=_q_int(q, "limit", 100, lo=1, hi=500))),
        "Kiểm toán lỗi đặt tên & cấu trúc",
    ),
    V1Route(
        "GET",
        "/api/catalog-v7/plan",
        lambda p, q, b, ctx: _ok(
            _api_catalog_plan_data(
                mode=q.get("mode", "smart") or "smart",
                branch=q.get("branch") or None,
                limit=_q_int(q, "limit", 100, lo=1, hi=500),
            )
        ),
        "Lập kế hoạch chuẩn hóa danh mục V7",
    ),
    V1Route(
        "POST",
        "/api/catalog-v7/execute",
        lambda p, q, b, ctx: _ok(
            _api_catalog_execute_data(
                mode=str(b.get("mode", "smart")),
                branch=b.get("branch"),
                apply_prunes=bool(b.get("apply_prunes", True)),
                confirm=bool(b.get("confirm", False)),
            )
        ),
        "Thực thi kế hoạch chuẩn hóa danh mục V7",
    ),
    V1Route(
        "GET",
        "/api/junk",
        lambda p, q, b, ctx: _ok(_api_junk_data(branch=q.get("branch") or None, limit=_q_int(q, "limit", 100, lo=1, hi=500))),
        "Phát hiện tệp rác hệ thống",
    ),
    V1Route("GET", "/api/doctor", lambda p, q, b, ctx: _ok(_api_doctor_data()), "Chẩn đoán môi trường KAS"),
    V1Route("GET", "/api/setup/plan", lambda p, q, b, ctx: _ok(_api_setup_plan_data()), "Kế hoạch cài đặt công cụ phụ trợ"),
    V1Route("POST", "/api/setup/run", lambda p, q, b, ctx: _pair(_api_setup_run_data(b)), "Khởi chạy cài đặt công cụ phụ trợ"),
    V1Route("GET", "/api/setup/jobs/{job_id}", lambda p, q, b, ctx: _pair(_api_setup_job_data(_param(p, "job_id"))), "Trạng thái tiến trình cài đặt"),
    V1Route(
        "GET",
        "/api/uninstall/plan",
        lambda p, q, b, ctx: _ok(
            _api_uninstall_plan_data(
                remove_config=_q_bool(q, "remove_config", False),
                remove_data=_q_bool(q, "remove_data", False),
                remove_tools=_q_bool(q, "remove_tools", False),
            )
        ),
        "Kế hoạch gỡ cài đặt an toàn",
    ),
    V1Route("POST", "/api/uninstall/run", _h_uninstall_run, "Thực thi gỡ cài đặt an toàn"),
    V1Route("GET", "/api/update/status", lambda p, q, b, ctx: _ok(_api_update_check_data(force=False)), "Trạng thái cập nhật hiện tại"),
    V1Route("GET", "/api/update/check", lambda p, q, b, ctx: _ok(_api_update_check_data(force=_q_bool(q, "force", True))), "Kiểm tra bản cập nhật mới"),
    V1Route("POST", "/api/update/apply", _h_update_apply, "Áp dụng cập nhật hoặc rollback"),
    V1Route("GET", "/api/update/jobs/{job_id}", lambda p, q, b, ctx: _pair(_api_update_job_data(_param(p, "job_id"))), "Trạng thái tiến trình cập nhật"),
    V1Route("POST", "/api/update/skip", lambda p, q, b, ctx: _ok(_api_update_skip_data(b)), "Bỏ qua nhắc cập nhật cho một phiên bản"),
    V1Route("GET", "/api/undo/batches", lambda p, q, b, ctx: _ok(_api_undo_list_data()), "Danh sách lô hoàn tác"),
    V1Route("POST", "/api/undo/{batch_id}", _h_undo_run, "Hoàn tác một lô thay đổi"),
    V1Route(
        "POST",
        "/api/tasks/run",
        lambda p, q, b, ctx: _pair(_api_task_run_data(str(b.get("command") or ""), b.get("args") if isinstance(b.get("args"), list) else None)),
        "Chạy tác vụ CLI trực tiếp từ Web UI",
    ),
    V1Route("GET", "/api/tasks/{task_id}", lambda p, q, b, ctx: _pair(_api_task_status_data(_param(p, "task_id"))), "Đọc đầu ra tác vụ trực tiếp"),
    V1Route("POST", "/api/shutdown", _h_shutdown, "Tắt máy chủ cục bộ an toàn"),
]


def match(method: str, path: str) -> Optional[Tuple[V1Route, Dict[str, str]]]:
    m_up = method.upper()
    for r in V1_ROUTES:
        if r.method != m_up:
            continue
        m = r.regex.match(path)
        if m:
            return r, m.groupdict()
    return None


def dispatch(
    route: V1Route,
    params: Dict[str, str],
    query: Dict[str, str],
    body: Dict[str, Any],
    ctx: V1Context,
) -> V1Response:
    return route.handler(params, query, body, ctx)
