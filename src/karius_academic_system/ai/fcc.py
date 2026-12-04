"""Tích hợp gốc Free Claude Code (FCC) + Antigravity CLI (`fcc-agy`) + KAS MCP Server.

Kho nguồn FCC: https://github.com/Alishahryar1/free-claude-code
Cung cấp:
- Chuẩn hóa URL proxy cục bộ FCC (`http://127.0.0.1:8082` ↔ `/v1`).
- Tự động thăm dò trạng thái máy chủ FCC (`/health`, `/`, `/v1/models?view=messages`)
  và khám phá danh sách model khả dụng (NVIDIA NIM, OpenRouter, Groq, Gemini, DeepSeek, Ollama, ...).
- Kết nối nhanh 1 bước từ FCC vào `ai_config.json` của KAS (Chat/RAG/Naming/Vision-LLM).
- Sinh gói cấu hình hợp nhất kết nối đồng thời **Free Claude Code + Antigravity (`fcc-agy`) + KAS MCP**.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

FCC_REPO_URL = "https://github.com/Alishahryar1/free-claude-code"
FCC_DEFAULT_ROOT_URL = "http://127.0.0.1:8082"
FCC_DEFAULT_BASE_URL = f"{FCC_DEFAULT_ROOT_URL}/v1"
FCC_DEFAULT_MODEL = "nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b"
FCC_ANTIGRAVITY_MIN_VERSION = "1.5.9"


def normalize_fcc_urls(base_url: str = "") -> Dict[str, str]:
    """Chuẩn hóa URL gốc & các endpoint OpenAI / Anthropic / Gemini của máy chủ FCC."""
    raw = str(base_url or os.environ.get("KAS_FCC_URL") or os.environ.get("FCC_BASE_URL") or "").strip()
    if not raw:
        raw = FCC_DEFAULT_ROOT_URL
    if "://" not in raw:
        raw = f"http://{raw}"
    cleaned = raw.rstrip("/")
    for suffix in ("/v1/chat/completions", "/v1/messages", "/v1/responses", "/v1/models", "/v1beta", "/v1"):
        if cleaned.lower().endswith(suffix):
            cleaned = cleaned[: -len(suffix)].rstrip("/")
            break
    root = cleaned or FCC_DEFAULT_ROOT_URL
    return {
        "root_url": root,
        "openai_base_url": f"{root}/v1",
        "health_url": f"{root}/health",
        "models_url": f"{root}/v1/models?view=messages",
        "models_fallback_url": f"{root}/v1/models",
        "chat_url": f"{root}/v1/chat/completions",
        "responses_url": f"{root}/v1/responses",
        "messages_url": f"{root}/v1/messages",
        "gemini_base_url": f"{root}/v1",
        "admin_url": root,
    }


def _http_get_json(url: str, headers: Optional[Dict[str, str]] = None, timeout: float = 4.0) -> Tuple[int, Any, str]:
    req = urllib.request.Request(url, headers={"Accept": "application/json", **(headers or {})}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                return int(resp.status), json.loads(raw), ""
            except json.JSONDecodeError:
                return int(resp.status), {"raw": raw[:300]}, ""
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:300]
        return int(exc.code), None, body or str(exc)
    except urllib.error.URLError as exc:
        return 0, None, str(exc.reason)
    except Exception as exc:
        return 0, None, str(exc)


def _extract_models(payload: Any) -> List[Dict[str, str]]:
    items: List[Any] = []
    if isinstance(payload, dict):
        if isinstance(payload.get("data"), list):
            items = payload["data"]
        elif isinstance(payload.get("models"), list):
            items = payload["models"]
    elif isinstance(payload, list):
        items = payload

    models: List[Dict[str, str]] = []
    seen = set()
    for entry in items:
        if isinstance(entry, str):
            mid = entry.strip()
            display = mid
            owned_by = mid.split("/", 1)[0] if "/" in mid else "fcc"
        elif isinstance(entry, dict):
            mid = str(entry.get("id") or entry.get("name") or "").strip()
            display = str(entry.get("display_name") or entry.get("label") or mid).strip()
            owned_by = str(entry.get("owned_by") or entry.get("provider") or (mid.split("/", 1)[0] if "/" in mid else "fcc")).strip()
        else:
            continue
        if not mid or mid in seen:
            continue
        seen.add(mid)
        provider_prefix = mid.split("/", 1)[0] if "/" in mid else owned_by
        models.append(
            {
                "id": mid,
                "display_name": display or mid,
                "provider": provider_prefix,
                "owned_by": owned_by,
            }
        )
    return models


def probe_fcc_server(
    base_url: str = "",
    *,
    api_key: str = "",
    timeout: float = 4.0,
) -> Dict[str, Any]:
    """Kiểm tra trạng thái máy chủ Free Claude Code (FCC) và tải danh sách model khả dụng."""
    urls = normalize_fcc_urls(base_url)
    auth_headers: Dict[str, str] = {}
    token = str(api_key or "").strip()
    if token:
        auth_headers["Authorization"] = f"Bearer {token}"

    t0 = time.monotonic()
    h_status, h_data, h_err = _http_get_json(urls["health_url"], timeout=timeout)
    latency_ms = round((time.monotonic() - t0) * 1000.0, 1)

    if h_status == 0:
        return {
            "ok": False,
            "reachable": False,
            "healthy": False,
            "auth_required": False,
            "repo_url": FCC_REPO_URL,
            "root_url": urls["root_url"],
            "openai_base_url": urls["openai_base_url"],
            "active_provider": "",
            "active_model": "",
            "recommended_model": FCC_DEFAULT_MODEL,
            "models_count": 0,
            "models": [],
            "model_ids": [],
            "latency_ms": latency_ms,
            "error": f"Không kết nối được tới máy chủ Free Claude Code tại {urls['root_url']} ({h_err}). Hãy khởi động `fcc-server` trước.",
        }

    healthy = h_status == 200 and isinstance(h_data, dict) and str(h_data.get("status") or "").lower() in {"healthy", "ok"}

    # Đọc `/` để biết model & provider đang kích hoạt trong FCC
    r_status, r_data, r_err = _http_get_json(urls["root_url"] + "/", headers=auth_headers, timeout=timeout)
    auth_required = r_status in (401, 403)
    active_model = ""
    active_provider = ""
    if r_status == 200 and isinstance(r_data, dict):
        active_model = str(r_data.get("model") or "").strip()
        active_provider = str(r_data.get("provider") or "").strip()

    # Tải danh sách model từ `/v1/models?view=messages` (fallback `/v1/models`)
    m_status, m_data, m_err = _http_get_json(urls["models_url"], headers=auth_headers, timeout=timeout)
    if m_status not in (200, 401, 403):
        m_status, m_data, m_err = _http_get_json(urls["models_fallback_url"], headers=auth_headers, timeout=timeout)
    if m_status in (401, 403):
        auth_required = True

    models = _extract_models(m_data) if m_status == 200 else []
    model_ids = [m["id"] for m in models]
    recommended = active_model or (model_ids[0] if model_ids else FCC_DEFAULT_MODEL)

    error = ""
    if auth_required:
        error = "Máy chủ FCC đang bật Proxy Authentication. Hãy nhập FCC Bearer Token vào ô API Key."
    elif m_status != 200 and not active_model:
        error = f"FCC phản hồi HTTP {m_status or r_status}: {m_err or r_err}"

    return {
        "ok": bool(healthy or m_status == 200 or r_status == 200) and not auth_required,
        "reachable": True,
        "healthy": healthy,
        "auth_required": auth_required,
        "repo_url": FCC_REPO_URL,
        "root_url": urls["root_url"],
        "openai_base_url": urls["openai_base_url"],
        "active_provider": active_provider,
        "active_model": active_model,
        "recommended_model": recommended,
        "models_count": len(models),
        "models": models,
        "model_ids": model_ids,
        "latency_ms": latency_ms,
        "error": error,
    }


def generate_antigravity_fcc_bundle(
    fcc_url: str = "",
    *,
    fcc_token: str = "",
    kas_http_port: int = 8765,
    transport: str = "stdio",
    model: str = "",
) -> Dict[str, Any]:
    """Sinh cấu hình hợp nhất kết nối Free Claude Code (FCC) + Antigravity CLI (`fcc-agy`) + KAS MCP Server."""
    from karius_academic_system.ai.mcp_server import generate_mcp_client_config

    urls = normalize_fcc_urls(fcc_url)
    mcp_client = "http" if str(transport).strip().lower() == "http" else "antigravity"
    mcp_cfg = generate_mcp_client_config(client=mcp_client, http_port=kas_http_port)
    chosen_model = str(model or FCC_DEFAULT_MODEL).strip()
    has_token = bool(str(fcc_token or "").strip())

    return {
        "name": "Antigravity + Free Claude Code (FCC) + Karius Academic System (KAS)",
        "repo_url": FCC_REPO_URL,
        "mcpServers": mcp_cfg["mcpServers"],
        "fcc": {
            "root_url": urls["root_url"],
            "openai_base_url": urls["openai_base_url"],
            "health_url": urls["health_url"],
            "models_url": urls["models_url"],
            "endpoints": {
                "openai_chat": urls["chat_url"],
                "openai_responses": urls["responses_url"],
                "anthropic_messages": urls["messages_url"],
                "gemini_base": urls["gemini_base_url"],
            },
            "default_model": chosen_model,
        },
        "antigravity_cli": {
            "launcher": "fcc-agy",
            "min_version": FCC_ANTIGRAVITY_MIN_VERSION,
            "env": {
                "GOOGLE_GEMINI_BASE_URL": urls["root_url"],
                "GEMINI_API_KEY": "<FCC_PROXY_TOKEN>" if has_token else "fcc-local-proxy",
            },
            "install_fcc_windows": '& ([scriptblock]::Create((irm "https://raw.githubusercontent.com/Alishahryar1/free-claude-code/main/scripts/install.ps1")))',
            "install_agy_windows": "irm https://antigravity.google/cli/install.ps1 | iex",
            "quickstart_steps": [
                "1. Cài và khởi động Free Claude Code (mở ứng dụng Free Claude Code trên Windows hoặc chạy `fcc-server`), cấu hình API key (NVIDIA NIM / OpenRouter / Groq / Gemini...) trong Admin UI.",
                f"2. Kết nối KAS vào FCC bằng lệnh: `kas ai fcc connect --url {urls['root_url']}` (hoặc bấm nút 'Kết nối nhanh FCC → KAS' trong tab Trợ Lý AI).",
                "3. Dán khối `mcpServers` ở trên vào cấu hình MCP của Antigravity để Antigravity dùng trực tiếp toàn bộ công cụ MCP 2026-07-28 của KAS.",
                "4. Khởi chạy Antigravity CLI qua FCC bằng lệnh `fcc-agy` — Antigravity sẽ tự gọi model qua proxy FCC đồng thời thao tác kho dữ liệu KAS qua MCP.",
            ],
        },
        "kas_ai_config": {
            "provider": "free_claude_code",
            "base_url": urls["openai_base_url"],
            "model": chosen_model,
            "env": {
                "KAS_AI_PROVIDER": "free_claude_code",
                "KAS_AI_BASE_URL": urls["openai_base_url"],
                "KAS_AI_MODEL": chosen_model,
            },
        },
    }


def connect_fcc_to_kas(
    base_url: str = "",
    *,
    model: str = "",
    api_key: Optional[str] = None,
    auto_detect_model: bool = True,
    clear_api_key: bool = False,
    timeout: float = 4.0,
    kas_http_port: int = 8765,
) -> Dict[str, Any]:
    """Thăm dò FCC, chọn model và lưu cấu hình provider `free_claude_code` vào `ai_config.json` của KAS."""
    from karius_academic_system.ai.bridge import load_ai_config, save_ai_config

    cfg = load_ai_config()
    eff_key = "" if clear_api_key else (str(api_key).strip() if api_key else cfg.api_key)
    urls = normalize_fcc_urls(base_url or (cfg.base_url if cfg.provider == "free_claude_code" else ""))

    probe = probe_fcc_server(urls["root_url"], api_key=eff_key, timeout=timeout)
    chosen_model = str(model or "").strip()
    if not chosen_model:
        if auto_detect_model and probe.get("recommended_model"):
            chosen_model = str(probe["recommended_model"])
        elif cfg.provider == "free_claude_code" and cfg.model:
            chosen_model = cfg.model
        else:
            chosen_model = FCC_DEFAULT_MODEL

    cfg.provider = "free_claude_code"
    cfg.base_url = urls["openai_base_url"]
    cfg.model = chosen_model
    cfg.api_key = eff_key
    saved = save_ai_config(cfg)

    return {
        "ok": True,
        "saved_path": str(saved),
        "config": cfg.masked_dict(),
        "probe": probe,
        "antigravity": generate_antigravity_fcc_bundle(
            urls["root_url"],
            fcc_token=eff_key,
            kas_http_port=kas_http_port,
            model=chosen_model,
        ),
    }
