"""Kiểm thử tích hợp gốc Free Claude Code (FCC) + Antigravity CLI (`fcc-agy`) + KAS."""

from __future__ import annotations

import io
import json
import os
import socket
import tempfile
import threading
import unittest
import urllib.request
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from unittest import mock

from karius_academic_system import core as sc
from karius_academic_system.ai import (
    AI_PROVIDERS,
    FCC_DEFAULT_BASE_URL,
    FCC_DEFAULT_MODEL,
    FCC_REPO_URL,
    AIConfig,
    chat_with_agent,
    connect_fcc_to_kas,
    generate_antigravity_fcc_bundle,
    generate_mcp_client_config,
    load_ai_config,
    normalize_fcc_urls,
    probe_fcc_server,
    suggest_name_with_ai,
)
from karius_academic_system.cli.main import main as kas_cli
from karius_academic_system.studio.vision.vision_llm import VisionLLMClient, VisionLLMConfig
from karius_academic_system.web import routes_v2
from karius_academic_system.web.app import create_app, start_embedded_server


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_json(url: str, method: str = "GET", body: Optional[Dict[str, Any]] = None) -> Tuple[int, Any]:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=8) as resp:
        return int(resp.status), json.loads(resp.read().decode("utf-8"))


class _FakeFCCServer:
    """Máy chủ HTTP giả lập các endpoint thực của Alishahryar1/free-claude-code."""

    def __init__(self, *, required_token: str = "") -> None:
        self.required_token = required_token
        self.received_chats: List[Dict[str, Any]] = []
        self.port = _free_port()
        self.root_url = f"http://127.0.0.1:{self.port}"
        parent = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: Any) -> None:
                return

            def _send_json(self, status: int, payload: Dict[str, Any]) -> None:
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _check_auth(self) -> bool:
                if not parent.required_token:
                    return True
                auth = self.headers.get("Authorization") or ""
                if auth == f"Bearer {parent.required_token}":
                    return True
                self._send_json(401, {"error": "Unauthorized"})
                return False

            def do_GET(self) -> None:
                if self.path == "/health":
                    self._send_json(200, {"status": "healthy"})
                    return
                if not self._check_auth():
                    return
                if self.path == "/":
                    self._send_json(
                        200,
                        {
                            "status": "ok",
                            "provider": "nvidia_nim",
                            "model": "nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b",
                        },
                    )
                    return
                if self.path.startswith("/v1/models"):
                    self._send_json(
                        200,
                        {
                            "object": "list",
                            "data": [
                                {
                                    "id": "nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b",
                                    "display_name": "Nemotron 3 Ultra",
                                    "owned_by": "nvidia_nim",
                                },
                                {
                                    "id": "open_router/openrouter/free",
                                    "display_name": "OpenRouter Free",
                                    "owned_by": "open_router",
                                },
                                {
                                    "id": "gemini/models/gemini-2.5-flash",
                                    "display_name": "Gemini 2.5 Flash",
                                    "owned_by": "gemini",
                                },
                            ],
                        },
                    )
                    return
                self._send_json(404, {"error": "Not found"})

            def do_POST(self) -> None:
                if not self._check_auth():
                    return
                length = int(self.headers.get("Content-Length") or "0")
                raw = self.rfile.read(length).decode("utf-8")
                body = json.loads(raw) if raw else {}
                parent.received_chats.append({"path": self.path, "body": body})
                if self.path == "/v1/chat/completions":
                    msgs = body.get("messages") or []
                    # Nếu đây là lượt đầu của agent có tools và chưa có tool result -> gọi kas_vault_stats
                    if body.get("tools") and not any(m.get("role") == "tool" for m in msgs):
                        self._send_json(
                            200,
                            {
                                "choices": [
                                    {
                                        "message": {
                                            "role": "assistant",
                                            "content": None,
                                            "tool_calls": [
                                                {
                                                    "id": "fcc_call_1",
                                                    "type": "function",
                                                    "function": {"name": "kas_vault_stats", "arguments": "{}"},
                                                }
                                            ],
                                        }
                                    }
                                ]
                            },
                        )
                        return
                    # Nếu đây là Naming AI JSON prompt
                    sys_text = str((msgs[0] or {}).get("content") or "") if msgs else ""
                    if "JSON" in sys_text and "category_code" in sys_text:
                        self._send_json(
                            200,
                            {
                                "choices": [
                                    {
                                        "message": {
                                            "role": "assistant",
                                            "content": json.dumps(
                                                {
                                                    "title": "Giáo Trình Triết Học Mác-Lênin",
                                                    "author": "Bộ GDĐT",
                                                    "year": "2025",
                                                    "category_code": "GEN.PHI-00",
                                                    "confidence": 0.94,
                                                    "reasoning": "Chuẩn hóa qua FCC Proxy",
                                                },
                                                ensure_ascii=False,
                                            ),
                                        }
                                    }
                                ]
                            },
                        )
                        return
                    # Vision hoặc câu trả lời cuối cùng
                    self._send_json(
                        200,
                        {
                            "choices": [
                                {
                                    "message": {
                                        "role": "assistant",
                                        "content": "Phản hồi từ Free Claude Code Proxy trên kho KAS.",
                                    }
                                }
                            ]
                        },
                    )
                    return
                self._send_json(404, {"error": "Not found"})

        self._httpd = HTTPServer(("127.0.0.1", self.port), Handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    def __enter__(self) -> "_FakeFCCServer":
        self._thread.start()
        return self

    def __exit__(self, *args: Any) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()


class TestFCCAndAntigravityIntegration(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self._env_backup = {
            k: os.environ.get(k)
            for k in (
                "KAS_CONFIG_DIR",
                "KAS_DATA_DIR",
                "KAS_AI_PROVIDER",
                "KAS_AI_BASE_URL",
                "KAS_AI_MODEL",
                "KAS_AI_API_KEY",
                "KAS_FCC_URL",
                "FCC_BASE_URL",
            )
        }
        os.environ["KAS_CONFIG_DIR"] = str(self.root / "cfg")
        os.environ["KAS_DATA_DIR"] = str(self.root / "data")
        for k in ("KAS_AI_PROVIDER", "KAS_AI_BASE_URL", "KAS_AI_MODEL", "KAS_AI_API_KEY", "KAS_FCC_URL", "FCC_BASE_URL"):
            os.environ.pop(k, None)

        self.vault_dir = self.root / "KhoFCC"
        (self.vault_dir / "[01] HỌC THUẬT").mkdir(parents=True)
        (self.vault_dir / "[01] HỌC THUẬT" / "triet_hoc.md").write_text("# Triết Học\nNội dung mẫu.", encoding="utf-8")
        sc.reload_config()
        self.assertEqual(kas_cli(["vault", "add", "Kho FCC", str(self.vault_dir)]), 0)
        self.assertEqual(kas_cli(["quet"]), 0)

    def tearDown(self) -> None:
        for k, v in self._env_backup.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        sc.reload_config()
        self._tmp.cleanup()

    def test_url_normalization_and_provider_registration(self) -> None:
        self.assertIn("free_claude_code", AI_PROVIDERS)
        self.assertEqual(AI_PROVIDERS["free_claude_code"]["default_base_url"], FCC_DEFAULT_BASE_URL)
        self.assertEqual(AI_PROVIDERS["free_claude_code"]["repo_url"], FCC_REPO_URL)

        u1 = normalize_fcc_urls("http://127.0.0.1:8082")
        u2 = normalize_fcc_urls("http://127.0.0.1:8082/v1/")
        u3 = normalize_fcc_urls("127.0.0.1:8082/v1/chat/completions")
        self.assertEqual(u1["root_url"], "http://127.0.0.1:8082")
        self.assertEqual(u1["openai_base_url"], "http://127.0.0.1:8082/v1")
        self.assertEqual(u2["chat_url"], "http://127.0.0.1:8082/v1/chat/completions")
        self.assertEqual(u3["root_url"], "http://127.0.0.1:8082")

    def test_probe_connect_chat_naming_and_vision_against_live_fake_fcc(self) -> None:
        with _FakeFCCServer() as fcc:
            # 1. Probe FCC server & discover models
            probe = probe_fcc_server(fcc.root_url)
            self.assertTrue(probe["ok"])
            self.assertTrue(probe["healthy"])
            self.assertEqual(probe["models_count"], 3)
            self.assertEqual(probe["active_model"], FCC_DEFAULT_MODEL)
            self.assertIn("open_router/openrouter/free", probe["model_ids"])

            # 2. Connect FCC to KAS (`ai_config.json`)
            conn = connect_fcc_to_kas(fcc.root_url)
            self.assertTrue(conn["ok"])
            self.assertEqual(conn["config"]["provider"], "free_claude_code")
            self.assertEqual(conn["config"]["base_url"], f"{fcc.root_url}/v1")
            self.assertEqual(conn["config"]["model"], FCC_DEFAULT_MODEL)
            self.assertIn("karius-academic-system", conn["antigravity"]["mcpServers"])

            # 3. Chat with KAS Agent using live FCC proxy + tool calling loop
            loaded = load_ai_config()
            self.assertEqual(loaded.provider, "free_claude_code")
            chat_res = chat_with_agent("Thống kê kho giúp tôi", config=loaded)
            self.assertTrue(chat_res["ok"])
            self.assertEqual(chat_res["provider"], "free_claude_code")
            self.assertEqual(chat_res["tool_calls"][0]["tool"], "kas_vault_stats")
            self.assertIn("Free Claude Code Proxy", chat_res["reply"])

            # 4. Naming AI V8 via FCC proxy
            from karius_academic_system.ai import NamingContext

            naming_res = suggest_name_with_ai(
                NamingContext(original_name="01_giao_trinh_triet_hoc_2025.PDF"),
                ai_config=loaded,
                use_llm=True,
            )
            self.assertIn("ai_llm:free_claude_code", naming_res.stages_applied)
            self.assertIn("Triết Học", naming_res.suggested_name)

            # 5. Digitizer Studio VisionLLMClient via FCC proxy
            img_path = self.root / "sample.png"
            img_path.write_bytes(b"\x89PNG\r\n\x1a\nfake-image")
            vclient = VisionLLMClient(
                VisionLLMConfig(
                    provider="free_claude_code",
                    base_url=fcc.root_url,
                    model="gemini/models/gemini-2.5-flash",
                )
            )
            self.assertTrue(vclient.is_configured())
            vres = vclient.analyze_image(img_path, prompt="OCR trang này")
            self.assertTrue(vres["ok"])
            self.assertEqual(vres["provider"], "free_claude_code")
            self.assertIn("Free Claude Code Proxy", vres["text"])

    def test_probe_handles_fcc_proxy_auth(self) -> None:
        with _FakeFCCServer(required_token="fcc-secret-token") as fcc:
            no_auth = probe_fcc_server(fcc.root_url)
            self.assertTrue(no_auth["reachable"])
            self.assertTrue(no_auth["auth_required"])
            self.assertFalse(no_auth["ok"])

            with_auth = probe_fcc_server(fcc.root_url, api_key="fcc-secret-token")
            self.assertTrue(with_auth["ok"])
            self.assertFalse(with_auth["auth_required"])
            self.assertEqual(with_auth["models_count"], 3)

    def test_antigravity_fcc_bundle_cli_and_web_api_parity(self) -> None:
        # 1. Bundle & MCP config client
        bundle = generate_antigravity_fcc_bundle("http://127.0.0.1:8082", kas_http_port=8765)
        self.assertEqual(bundle["antigravity_cli"]["launcher"], "fcc-agy")
        self.assertEqual(bundle["antigravity_cli"]["env"]["GOOGLE_GEMINI_BASE_URL"], "http://127.0.0.1:8082")
        self.assertIn("karius-academic-system", bundle["mcpServers"])

        mcp_bundle = generate_mcp_client_config("antigravity-fcc", http_port=8765)
        self.assertEqual(mcp_bundle["antigravity_cli"]["launcher"], "fcc-agy")

        # 2. CLI `kas ai fcc ...` & `kas mcp config --client antigravity-fcc`
        with _FakeFCCServer() as fcc:
            buf = io.StringIO()
            with redirect_stdout(buf):
                self.assertEqual(kas_cli(["ai", "fcc", "connect", "--url", fcc.root_url]), 0)
            out_conn = json.loads(buf.getvalue())
            self.assertTrue(out_conn["ok"])
            self.assertEqual(out_conn["config"]["provider"], "free_claude_code")

            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                self.assertEqual(kas_cli(["ai", "fcc", "status"]), 0)
            out_st = json.loads(buf2.getvalue())
            self.assertTrue(out_st["kas_connected_to_fcc"])
            self.assertTrue(out_st["fcc"]["ok"])

            buf3 = io.StringIO()
            with redirect_stdout(buf3):
                self.assertEqual(kas_cli(["mcp", "config", "--client", "antigravity-fcc"]), 0)
            out_mcp = json.loads(buf3.getvalue())
            self.assertEqual(out_mcp["antigravity_cli"]["launcher"], "fcc-agy")

            # 3. Live stdlib-http endpoints & FastAPI route registration parity
            port = _free_port()
            _, stop_fn, engine = start_embedded_server("127.0.0.1", port, prefer_stdlib=True)
            self.assertEqual(engine, "stdlib-http")
            try:
                base = f"http://127.0.0.1:{port}"
                st_cfg, cfg_data = _http_json(f"{base}/api/ai/config")
                self.assertEqual(st_cfg, 200)
                self.assertIn("free_claude_code", cfg_data["providers"])
                self.assertIn("antigravity_fcc", cfg_data["mcp"])

                st_probe, probe_data = _http_json(f"{base}/api/ai/fcc/status?base_url={fcc.root_url}")
                self.assertEqual(st_probe, 200)
                self.assertTrue(probe_data["fcc"]["ok"])

                st_conn, conn_data = _http_json(
                    f"{base}/api/ai/fcc/connect",
                    method="POST",
                    body={"base_url": fcc.root_url, "model": "open_router/openrouter/free"},
                )
                self.assertEqual(st_conn, 200)
                self.assertEqual(conn_data["config"]["model"], "open_router/openrouter/free")

                st_agy, agy_data = _http_json(f"{base}/api/ai/fcc/antigravity?base_url={fcc.root_url}&port={port}")
                self.assertEqual(st_agy, 200)
                self.assertEqual(agy_data["bundle"]["antigravity_cli"]["launcher"], "fcc-agy")
            finally:
                stop_fn()

        # Verify routes exist in both FastAPI app and routes_v2 matcher
        app = create_app()
        fastapi_routes = {(m.upper(), getattr(r, "path", "")) for r in app.routes for m in (getattr(r, "methods", None) or set())}
        for method, path in (
            ("GET", "/api/ai/fcc/status"),
            ("POST", "/api/ai/fcc/connect"),
            ("GET", "/api/ai/fcc/antigravity"),
        ):
            self.assertIn((method, path), fastapi_routes)
            self.assertIsNotNone(routes_v2.match(method, path))


if __name__ == "__main__":
    unittest.main()
