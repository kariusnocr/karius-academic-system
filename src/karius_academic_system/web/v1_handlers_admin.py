"""Bộ xử lý quản trị & hệ thống v1 (Health, Android/LAN, Logs, Rules, AI/MCP v1, Settings, Console, Account, Integrations).

Tách từ `web/app.py` (KAS v2.9.1) để dùng chung tuyệt đối giữa FastAPI và `stdlib-http` qua `routes_v1_compat.py`.
"""

from __future__ import annotations

import os
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from karius_academic_system import APP_NAME, APP_SHORT, __version__
from karius_academic_system import core as sc
from karius_academic_system.web import lifecycle as lc
from karius_academic_system.web.v1_handlers_ops import _api_vaults_list_data


def _api_android_info_data(port: int = 8765, listening_host: str = "") -> Dict[str, Any]:
    from karius_academic_system.web import android_bridge

    return android_bridge.detect_android_environment(port=port, listening_host=listening_host)


def _api_android_init_vault_data(body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    from karius_academic_system.web import android_bridge

    try:
        res = android_bridge.bootstrap_android_vault(
            preferred_dir=str(body.get("path") or "").strip(),
            vault_name=str(body.get("name") or "Kho Tài Liệu Android").strip() or "Kho Tài Liệu Android",
            create_starter_files=bool(body.get("create_starter_files", True)),
            force_new=True,
        )
        return 200, res
    except Exception as exc:
        sc.record_exception("android_vault", exc, message=f"Lỗi tạo Kho Android: {exc}", source="web_api")
        return 400, {"detail": str(exc)}


def _api_android_lan_mode_data(
    body: Dict[str, Any],
    *,
    current_host: str = "127.0.0.1",
    port: int = 8765,
    stdlib: bool = True,
    shutdown_cb: Optional[Callable[[], None]] = None,
) -> Tuple[int, Dict[str, Any]]:
    from karius_academic_system.ops import updater
    from karius_academic_system.web import android_bridge

    enabled = bool(body.get("enabled", True))
    want_restart = bool(body.get("restart", True))
    target_host = "0.0.0.0" if enabled else "127.0.0.1"

    st = sc.load_app_settings()
    st.ui_host = target_host
    sc.save_app_settings(st)

    fw_res: Dict[str, Any] = {"attempted": False, "ok": True, "manual_cmd": ""}
    if enabled:
        fw_res = android_bridge.try_open_windows_firewall_ports(http_port=int(port))
        android_bridge.start_lan_discovery_responder(http_port=int(port))
    else:
        android_bridge.stop_lan_discovery_responder()

    flavor = android_bridge.detect_runtime_flavor()
    already_matching = android_bridge.is_lan_host(current_host) == enabled
    restarting = bool(want_restart and flavor != "chaquopy_apk" and not already_matching)

    sc.record_event(
        "INFO",
        "android_lan",
        f"Đã {'BẬT' if enabled else 'TẮT'} chế độ chia sẻ máy chủ PC qua Wi-Fi LAN ({target_host}:{int(port)}).",
        detail=str(fw_res.get("message", "")),
        source="web_api",
    )

    if restarting:

        def _delayed_rebind() -> None:
            time.sleep(0.6)
            updater.schedule_detached_server_restart(
                host=target_host,
                port=int(port),
                stdlib=stdlib,
                reopen_window=(lc.get_runtime_ui_mode() == "pywebview"),
            )
            if callable(shutdown_cb):
                shutdown_cb()

        threading.Thread(target=_delayed_rebind, daemon=True).start()

    info = android_bridge.detect_android_environment(port=int(port), listening_host=target_host)
    return 200, {
        "ok": True,
        "lan_enabled": enabled,
        "target_host": target_host,
        "port": int(port),
        "restarting": restarting,
        "firewall": fw_res,
        "android_info": info,
    }


def _api_logs_list_data(
    *,
    level: str = "",
    category: str = "",
    query: str = "",
    limit: int = 200,
) -> Dict[str, Any]:
    return sc.list_logs(level=level, category=category, query=query, limit=limit)


def _api_logs_client_data(body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    msg = str(body.get("message") or "").strip()
    if not msg:
        return 400, {"detail": "Thiếu nội dung sự kiện nhật kí (`message`)."}
    entry = sc.record_event(
        str(body.get("level") or "ERROR"),
        str(body.get("category") or "client"),
        msg,
        detail=str(body.get("detail") or ""),
        traceback_text=str(body.get("traceback") or ""),
        source=str(body.get("source") or "frontend"),
        meta=body.get("meta") if isinstance(body.get("meta"), dict) else None,
    )
    return 200, {"ok": True, "entry": entry}


def _api_logs_clear_data() -> Dict[str, Any]:
    return sc.clear_logs()


def _api_health_data() -> Dict[str, Any]:
    from karius_academic_system.web import android_bridge

    vc = sc.active_vault()
    flavor = android_bridge.detect_runtime_flavor()
    return {
        "status": "ok",
        "app_name": APP_NAME,
        "app_short": APP_SHORT,
        "version": __version__,
        "boot_id": lc.BOOT_ID,
        "pid": os.getpid(),
        "runtime_flavor": flavor,
        "is_android": flavor in {"chaquopy_apk", "termux"},
        "has_vault": sc.has_configured_vault(),
        "vault_slug": vc.slug if vc else sc.VAULT_SLUG,
        "root_name": sc.ROOT_NAME,
        "root_id": sc.ROOT_ID,
        "vault_mode": sc.effective_vault_mode(),
    }


def _api_rules_get_data() -> Dict[str, Any]:
    rules, source = sc.get_active_naming_rules()
    return {
        "source": source,
        "has_vault_override": sc.has_custom_naming_rules("vault"),
        "has_global_override": sc.has_custom_naming_rules("global"),
        "rules": rules.to_dict(),
        "presets": sc.NAMING_PRESETS,
        "folder_index_styles": sc.FOLDER_INDEX_STYLES,
        "folder_case_options": list(sc.FOLDER_CASE_OPTIONS),
        "file_case_options": list(sc.FILE_CASE_OPTIONS),
    }


def _api_rules_save_data(body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    scope = "global" if str(body.get("scope") or "vault").strip().lower() == "global" else "vault"
    preset = str(body.get("preset") or "").strip()
    raw_rules = body.get("rules")
    if preset and not isinstance(raw_rules, dict):
        if preset not in sc.NAMING_PRESETS:
            return 400, {"detail": f"Preset không tồn tại: `{preset}`."}
        rules, saved = sc.apply_naming_preset(preset, scope=scope)
        return 200, {"ok": True, "scope": scope, "saved_path": str(saved), "data": _api_rules_get_data(), "rules": rules.to_dict()}
    if not isinstance(raw_rules, dict):
        return 400, {"detail": "Thiếu đối tượng `rules` hoặc tên `preset`."}
    rules = sc.NamingRuleSet.from_dict(raw_rules)
    saved = sc.save_naming_rules(rules, scope=scope)
    return 200, {"ok": True, "scope": scope, "saved_path": str(saved), "data": _api_rules_get_data(), "rules": rules.to_dict()}


def _api_rules_reset_data(body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    scope = "global" if str(body.get("scope") or "vault").strip().lower() == "global" else "vault"
    removed = sc.reset_naming_rules(scope=scope)
    return 200, {"ok": True, "scope": scope, "removed": removed, "data": _api_rules_get_data()}


def _api_rules_preview_data(body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    raw_names = body.get("names")
    if isinstance(raw_names, list):
        names = [str(x) for x in raw_names if str(x)]
    else:
        single = str(body.get("name") or "")
        names = [single] if single else []
    if not names:
        return 400, {"detail": "Vui lòng nhập ít nhất một tên tệp hoặc thư mục cần kiểm thử."}
    is_folder = bool(body.get("is_folder", False))
    raw_rules = body.get("rules")
    preset = str(body.get("preset") or "").strip()
    if isinstance(raw_rules, dict):
        rules = sc.NamingRuleSet.from_dict(raw_rules)
    elif preset and preset in sc.NAMING_PRESETS:
        rules = sc.preset_rules(preset)
    else:
        rules, _ = sc.get_active_naming_rules()
    return 200, {
        "ok": True,
        "preset": rules.preset,
        "results": [sc.preview_naming(nm, is_folder=is_folder, rules=rules) for nm in names[:50]],
    }


def _api_ai_config_get_data(port: int = 8765) -> Dict[str, Any]:
    from karius_academic_system.ai import (
        AI_PROVIDERS,
        FCC_DEFAULT_BASE_URL,
        FCC_DEFAULT_MODEL,
        FCC_DEFAULT_ROOT_URL,
        FCC_REPO_URL,
        ai_config_path,
        generate_antigravity_fcc_bundle,
        generate_mcp_client_config,
        get_agent_tool_schemas,
        get_mcp_client_status,
        load_ai_config,
    )
    from karius_academic_system.ai.mcp_server import MCP_PROTOCOL_VERSION, SUPPORTED_PROTOCOL_VERSIONS
    from karius_academic_system.ai.rag import EMBEDDING_PROVIDERS

    cfg = load_ai_config()
    fcc_url = cfg.base_url if cfg.provider == "free_claude_code" else FCC_DEFAULT_ROOT_URL
    fcc_model = cfg.model if cfg.provider == "free_claude_code" else FCC_DEFAULT_MODEL
    return {
        "config_path": str(ai_config_path()),
        "config": cfg.masked_dict(),
        "providers": AI_PROVIDERS,
        "embed_providers": EMBEDDING_PROVIDERS,
        "fcc_defaults": {
            "repo_url": FCC_REPO_URL,
            "root_url": FCC_DEFAULT_ROOT_URL,
            "base_url": FCC_DEFAULT_BASE_URL,
            "model": FCC_DEFAULT_MODEL,
        },
        "mcp": {
            "protocol_version": MCP_PROTOCOL_VERSION,
            "supported_protocol_versions": list(SUPPORTED_PROTOCOL_VERSIONS),
            "tools_count": len(get_agent_tool_schemas()),
            "stdio_command": "kas mcp serve",
            "http_endpoint": f"http://127.0.0.1:{port}/api/mcp",
            "streamable_http_endpoint": f"http://127.0.0.1:{port}/mcp",
            "antigravity_stdio": generate_mcp_client_config(client="antigravity", http_port=port),
            "antigravity_http": generate_mcp_client_config(client="antigravity-http", http_port=port),
            "antigravity": generate_mcp_client_config(client="antigravity", http_port=port),
            "antigravity_fcc": generate_antigravity_fcc_bundle(
                fcc_url,
                fcc_token=cfg.api_key if cfg.provider == "free_claude_code" else "",
                kas_http_port=port,
                model=fcc_model,
            ),
            "claude_desktop": generate_mcp_client_config(client="claude", http_port=port),
            "cursor_antigravity": generate_mcp_client_config(client="cursor", http_port=port),
            "http_client": generate_mcp_client_config(client="http", http_port=port),
            "client_status": get_mcp_client_status(http_port=port),
        },
    }


def _api_ai_config_save_data(body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    from karius_academic_system.ai import AI_PROVIDERS, load_ai_config, normalize_fcc_urls, save_ai_config

    cfg = load_ai_config()
    if body.get("provider"):
        prov = str(body["provider"]).strip()
        if prov not in AI_PROVIDERS:
            return 400, {"detail": f"Provider không hỗ trợ: `{prov}`."}
        cfg.provider = prov
        if not body.get("base_url"):
            cfg.base_url = AI_PROVIDERS[prov]["default_base_url"]
        if not body.get("model"):
            cfg.model = AI_PROVIDERS[prov]["default_model"]
    if "base_url" in body and body["base_url"] is not None:
        cfg.base_url = str(body["base_url"]).strip().rstrip("/")
    if cfg.provider == "free_claude_code":
        cfg.base_url = normalize_fcc_urls(cfg.base_url)["openai_base_url"]
    if "model" in body and body["model"] is not None:
        cfg.model = str(body["model"]).strip()
    if "embed_provider" in body and body["embed_provider"] is not None:
        cfg.embed_provider = str(body["embed_provider"]).strip()
    if "embed_model" in body and body["embed_model"] is not None:
        cfg.embed_model = str(body["embed_model"]).strip()
    if "embed_base_url" in body and body["embed_base_url"] is not None:
        cfg.embed_base_url = str(body["embed_base_url"]).strip().rstrip("/")
    if body.get("clear_api_key"):
        cfg.api_key = ""
    elif body.get("api_key"):
        cfg.api_key = str(body["api_key"]).strip()
    if "system_prompt" in body and body["system_prompt"] is not None:
        cfg.system_prompt = str(body["system_prompt"])
    if "temperature" in body and body["temperature"] is not None:
        cfg.temperature = max(0.0, min(1.5, float(body["temperature"])))
    saved = save_ai_config(cfg)
    return 200, {"ok": True, "saved_path": str(saved), "config": cfg.masked_dict()}


def _api_ai_chat_data(body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    from karius_academic_system.ai import chat_with_agent

    message = str(body.get("message") or "").strip()
    if not message:
        return 400, {"detail": "Vui lòng nhập nội dung câu hỏi cho Trợ Lý AI."}
    history = body.get("history") if isinstance(body.get("history"), list) else None
    scope = body.get("scope") if isinstance(body.get("scope"), dict) else None
    conv_id = str(body.get("conversation_id") or "").strip() or None
    persist = bool(body.get("persist", False))
    use_rag = bool(body.get("use_rag", True))
    try:
        res = chat_with_agent(
            message,
            history=history,
            conversation_id=conv_id,
            scope=scope,
            persist=persist,
            use_rag=use_rag,
        )
        return 200, res
    except Exception as exc:
        return 502, {"ok": False, "detail": str(exc)}


def _api_agent_tools_data() -> Dict[str, Any]:
    from karius_academic_system.ai import get_agent_tool_schemas, get_openai_tools_spec

    return {
        "app": f"{APP_NAME} ({APP_SHORT}) v{__version__}",
        "mcp_tools": get_agent_tool_schemas(),
        "openai_tools": get_openai_tools_spec(),
    }


def _api_agent_execute_data(body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    from karius_academic_system.ai import execute_agent_tool, get_agent_tool_schemas
    from karius_academic_system.ai.mcp_server import _record_mcp_audit, _resolve_mcp_policy

    tool_name = str(body.get("tool") or body.get("name") or "").strip()
    if not tool_name:
        return 400, {"detail": "Thiếu tên công cụ `tool`."}
    raw_args = body.get("arguments")
    tool_args: Dict[str, Any] = raw_args if isinstance(raw_args, dict) else {}

    eff_policy = _resolve_mcp_policy(None, default_policy="read_only")
    schema_map = {str(t["name"]): t for t in get_agent_tool_schemas()}
    t_schema = schema_map.get(tool_name)
    ann = (t_schema.get("annotations") or {}) if t_schema else {}
    is_read_only = bool(ann.get("readOnlyHint", False))
    is_destructive = bool(ann.get("destructiveHint", False))
    confirmed = bool(body.get("confirmWrite") or tool_args.get("_kas_confirm_write"))

    denied_reason = ""
    if t_schema is not None:
        if eff_policy == "read_only" and not is_read_only:
            denied_reason = (
                f"Chính sách MCP `read_only` chặn thực thi ghi `{tool_name}` qua `/api/agent/execute`. "
                "Hãy bật `KAS_MCP_POLICY=scoped_write` nếu cần ghi có kiểm soát."
            )
        elif eff_policy == "scoped_write" and is_destructive and not confirmed:
            denied_reason = (
                f"Chính sách MCP `scoped_write` yêu cầu xác nhận hai pha (`confirmWrite=true`) "
                f"trước khi thực thi công cụ có rủi ro cao `{tool_name}`."
            )
    if denied_reason:
        _record_mcp_audit("api/agent/execute", tool_name, tool_args, policy=eff_policy, decision="denied", detail=denied_reason)
        return 403, {
            "ok": False,
            "policy_denied": True,
            "confirmation_required": True,
            "policy": eff_policy,
            "tool": tool_name,
            "detail": denied_reason,
        }

    clean_args = {k: v for k, v in tool_args.items() if k != "_kas_confirm_write"}
    res = execute_agent_tool(tool_name, clean_args, enforce_vault_jail=True)
    is_err = isinstance(res, dict) and res.get("ok") is False
    _record_mcp_audit("api/agent/execute", tool_name, clean_args, policy=eff_policy, decision="error" if is_err else "allowed")
    return 200, {"ok": not is_err, "tool": tool_name, "result": res}


def _api_mcp_rpc_data(body: Dict[str, Any]) -> Tuple[int, Any]:
    from karius_academic_system.ai import handle_mcp_jsonrpc

    # Bảo đảm điểm cuối `/api/mcp` kế thừa áp dụng cùng mặc định `read_only` như `/mcp` (vá lỗ hổng R-06)
    resp = handle_mcp_jsonrpc(body, default_policy="read_only")
    if resp is None:
        return 200, {"jsonrpc": "2.0", "ok": True}
    return 200, resp


def _api_settings_get_data() -> Dict[str, Any]:
    return {
        "settings": sc.load_app_settings().to_dict(),
        "paths": sc.get_system_paths_info(),
    }


def _api_settings_save_data(body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    nested = body.get("settings")
    raw: Dict[str, Any] = nested if isinstance(nested, dict) else body
    cur = sc.load_app_settings().to_dict()
    cur.update({k: v for k, v in raw.items() if k in cur})
    st = sc.AppSettings.from_dict(cur)
    saved = sc.save_app_settings(st)
    return 200, {"ok": True, "saved_path": str(saved), "settings": st.to_dict(), "paths": sc.get_system_paths_info()}


def _api_settings_reset_data() -> Dict[str, Any]:
    st = sc.reset_app_settings()
    return {"ok": True, "settings": st.to_dict(), "paths": sc.get_system_paths_info()}


def _api_settings_check_update_data() -> Dict[str, Any]:
    return sc.check_latest_release(github_token=sc.get_saved_github_token())


def _api_settings_export_data() -> Dict[str, Any]:
    rules, _ = sc.get_active_naming_rules()
    return {
        "exported_utc": sc.now_utc_iso(),
        "version": __version__,
        "settings": sc.load_app_settings().to_dict(),
        "naming_rules": rules.to_dict(),
        "vaults": _api_vaults_list_data().get("vaults", []),
    }


def _api_settings_import_data(body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    imported: List[str] = []
    if isinstance(body.get("settings"), dict):
        sc.save_app_settings(sc.AppSettings.from_dict(body["settings"]))
        imported.append("settings")
    if isinstance(body.get("naming_rules"), dict):
        sc.save_naming_rules(sc.NamingRuleSet.from_dict(body["naming_rules"]), scope="vault")
        imported.append("naming_rules")
    if not imported:
        return 400, {"detail": "Tệp JSON nhập vào không chứa mục `settings` hoặc `naming_rules` hợp lệ."}
    return 200, {"ok": True, "imported": imported, "data": _api_settings_get_data()}


def _api_console_history_data() -> Dict[str, Any]:
    from karius_academic_system.cli.console import QUICK_COMMANDS, load_command_history

    return {
        "history": list(reversed(load_command_history(limit=50))),
        "quick_commands": QUICK_COMMANDS,
    }


def _api_console_run_data(body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    from karius_academic_system.cli.console import run_console_command_sync, start_console_job

    raw_cmd = str(body.get("command") or "").strip()
    if not raw_cmd:
        return 400, {"detail": "Vui lòng nhập lệnh KAS cần chạy."}
    if bool(body.get("sync", False)):
        res = run_console_command_sync(raw_cmd)
        return (200 if res.get("returncode") != 2 else 400), res
    return start_console_job(raw_cmd)


def _api_console_job_data(job_id: str) -> Tuple[int, Dict[str, Any]]:
    from karius_academic_system.cli.console import get_console_job

    job = get_console_job(job_id)
    if not job:
        return 404, {"detail": "Không tìm thấy phiên chạy lệnh."}
    return 200, job


def _api_console_clear_history_data() -> Dict[str, Any]:
    from karius_academic_system.cli.console import clear_command_history

    clear_command_history()
    return {"ok": True}


def _api_android_lan_pin_data(*, port: int = 8765, rotate: bool = False) -> Dict[str, Any]:
    from karius_academic_system.web import android_bridge

    pin_info = sc.rotate_lan_pairing_pin() if rotate else sc.get_or_create_lan_pairing_pin()
    info = android_bridge.detect_android_environment(port=port)
    lan_urls = info.get("lan_urls") or []
    primary_url = str(lan_urls[0] if lan_urls else f"http://127.0.0.1:{port}").rstrip("/")
    pairing_url = f"{primary_url}/?pair_pin={pin_info['pin']}"
    qr_svg = sc.render_qr_svg(pairing_url, border=2, size_px=184)
    return {
        "ok": True,
        "pin": pin_info["pin"],
        "expires_in_seconds": pin_info["expires_in_seconds"],
        "lan_url": primary_url,
        "pairing_url": pairing_url,
        "qr_svg": qr_svg,
        "lan_sharing_enabled": bool(info.get("lan_sharing_enabled")),
        "paired_devices": sc.list_paired_lan_devices(),
    }


def _api_android_lan_pair_data(
    body: Dict[str, Any],
    *,
    client_ip: str = "",
) -> Tuple[int, Dict[str, Any], Optional[str], int]:
    res = sc.pair_lan_device_with_pin(
        pin=str(body.get("pin") or ""),
        device_name=str(body.get("device_name") or ""),
        client_ip=client_ip,
    )
    if res.get("ok"):
        tok = str(res["token"])
        return (
            200,
            {
                "ok": True,
                "device_name": res.get("device_name", ""),
                "message": res.get("message", "Đã ghép nối thành công."),
                "status": sc.account_status(None, lan_token=tok, client_ip=client_ip),
            },
            tok,
            0,
        )
    if res.get("rate_limited"):
        retry = int(res.get("retry_after") or 60)
        return 429, {"ok": False, "detail": res.get("detail", "Quá nhiều lần thử sai."), "retry_after": retry}, None, retry
    return 401, {"ok": False, "detail": res.get("detail", "Mã PIN không hợp lệ.")}, None, 0


def _api_android_lan_revoke_data(body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    if bool(body.get("all")):
        cnt = sc.revoke_all_paired_lan_devices()
        return 200, {"ok": True, "revoked_count": cnt, "paired_devices": sc.list_paired_lan_devices()}
    did = str(body.get("device_id") or "").strip()
    if not did:
        return 400, {"detail": "Thiếu `device_id` hoặc `all=true`."}
    ok = sc.revoke_paired_lan_device(did)
    return 200, {"ok": ok, "revoked": ok, "paired_devices": sc.list_paired_lan_devices()}


def _api_account_register_data(body: Dict[str, Any]) -> Tuple[int, Dict[str, Any], Optional[str]]:
    try:
        prof, token = sc.register_account(
            username=str(body.get("username") or ""),
            password=str(body.get("password") or ""),
            display_name=str(body.get("display_name") or ""),
            email=str(body.get("email") or ""),
            require_login=bool(body.get("require_login", False)),
            allow_overwrite=False,
        )
        return 200, {"ok": True, "account": prof, "status": sc.account_status(token)}, token
    except PermissionError as exc:
        return 403, {"ok": False, "code": "account_already_exists", "detail": str(exc)}, None
    except ValueError as exc:
        return 400, {"detail": str(exc)}, None


def _api_account_login_data(
    body: Dict[str, Any],
    *,
    client_ip: str = "",
) -> Tuple[int, Dict[str, Any], Optional[str], int]:
    res = sc.authenticate_account_ex(
        username=str(body.get("username") or ""),
        password=str(body.get("password") or ""),
        client_key=client_ip or "local",
    )
    if res.get("rate_limited"):
        retry = int(res.get("retry_after") or 60)
        return 429, {"ok": False, "detail": str(res.get("message") or ""), "retry_after": retry}, None, retry
    token = res.get("token")
    if not res.get("ok") or not token:
        return 401, {"ok": False, "detail": str(res.get("message") or "Đăng nhập thất bại.")}, None, 0
    return (
        200,
        {"ok": True, "message": str(res.get("message") or ""), "status": sc.account_status(token, client_ip=client_ip)},
        str(token),
        0,
    )


def _api_account_logout_data(session_token: str) -> Tuple[int, Dict[str, Any]]:
    sc.destroy_session(session_token)
    return 200, {"ok": True, "status": sc.account_status(None)}


def _api_account_update_data(body: Dict[str, Any], session_token: str) -> Tuple[int, Dict[str, Any]]:
    try:
        prof = sc.update_account_profile(
            display_name=body.get("display_name") if "display_name" in body else None,
            email=body.get("email") if "email" in body else None,
            require_login=body.get("require_login") if "require_login" in body else None,
        )
        return 200, {"ok": True, "account": prof, "status": sc.account_status(session_token)}
    except ValueError as exc:
        return 400, {"detail": str(exc)}


def _api_account_password_data(body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    try:
        sc.change_account_password(
            old_password=str(body.get("old_password") or ""),
            new_password=str(body.get("new_password") or ""),
        )
        return 200, {"ok": True, "message": "Đã đổi mật khẩu tài khoản KAS thành công."}
    except ValueError as exc:
        return 400, {"detail": str(exc)}


def _api_account_delete_data(body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    try:
        removed = sc.delete_account(password=str(body.get("password") or ""))
        return 200, {"ok": True, "removed": removed, "status": sc.account_status(None)}
    except ValueError as exc:
        return 400, {"detail": str(exc)}


def _api_integrations_google_creds_data(body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    try:
        res = sc.save_google_credentials_json(str(body.get("credentials_json") or body.get("path") or ""))
        res["integrations"] = sc.get_all_integrations_summary()
        return 200, res
    except ValueError as exc:
        return 400, {"detail": str(exc)}


def _api_integrations_google_login_data(body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    res = sc.start_google_oauth_login_async(open_browser=bool(body.get("open_browser", True)))
    return (200 if res.get("ok") else 400), res


def _api_integrations_google_callback_data(body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    res = sc.submit_google_oauth_callback(str(body.get("callback_url") or body.get("url") or ""))
    return (200 if res.get("ok") else 400), res


def _api_integrations_github_connect_data(body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    try:
        gh = sc.connect_github_token(str(body.get("token") or ""), verify=bool(body.get("verify", True)))
        return 200, {"ok": True, "github": gh, "integrations": sc.get_all_integrations_summary()}
    except ValueError as exc:
        return 400, {"detail": str(exc)}


def _api_integrations_connector_add_data(body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    try:
        items = sc.add_custom_connector(
            name=str(body.get("name") or ""),
            kind=str(body.get("kind") or "webhook"),
            endpoint_url=str(body.get("endpoint_url") or ""),
            api_key=str(body.get("api_key") or ""),
            notes=str(body.get("notes") or ""),
        )
        return 200, {"ok": True, "connectors": items}
    except ValueError as exc:
        return 400, {"detail": str(exc)}


def _api_integrations_connector_remove_data(body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    items = sc.remove_custom_connector(str(body.get("name") or ""))
    return 200, {"ok": True, "connectors": items}
