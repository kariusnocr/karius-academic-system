"""Bộ kiểm thử cho Karius Academic System (KAS) v1.0.0 — Quy tắc Đặt tên tùy chỉnh, Chatbot AI, MCP Server & Gói Windows 1-click."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from karius_academic_system import __version__
from karius_academic_system import core as sc
from karius_academic_system.ai import (
    AIConfig,
    execute_agent_tool,
    generate_mcp_client_config,
    handle_mcp_jsonrpc,
    load_ai_config,
    save_ai_config,
)
from karius_academic_system.cli.main import main as kas_cli
from karius_academic_system.ops import auditor


class TestKASv1NamingRulesAndAI(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self._env_backup = {
            k: os.environ.get(k)
            for k in (
                "KAS_CONFIG_DIR",
                "KAS_DATA_DIR",
                "KAS_ROOT_ID",
                "KAS_ROOT_NAME",
                "KAS_BACKEND",
                "KAS_AI_PROVIDER",
                "KAS_AI_API_KEY",
            )
        }
        os.environ["KAS_CONFIG_DIR"] = str(self.root / "cfg")
        os.environ["KAS_DATA_DIR"] = str(self.root / "data")
        for k in ("KAS_ROOT_ID", "KAS_ROOT_NAME", "KAS_BACKEND", "KAS_AI_PROVIDER", "KAS_AI_API_KEY"):
            os.environ.pop(k, None)

        self.vault_dir = self.root / "KhoKiemThu"
        (self.vault_dir / "Mon Triet Hoc").mkdir(parents=True)
        (self.vault_dir / "Mon Triet Hoc" / "01_bai_tap_AI.PDF").write_text("Noi dung triet hoc", encoding="utf-8")
        (self.vault_dir / "Mon Triet Hoc" / "Copy of Ghi Chu.txt").write_text("ban sao", encoding="utf-8")
        sc.reload_config()

        # Đăng ký kho bằng cú pháp vị trí mới `kas vault add "<Tên>" "<Đường dẫn>"`
        self.assertEqual(kas_cli(["vault", "add", "Kho Kiểm Thử", str(self.vault_dir)]), 0)
        self.assertEqual(kas_cli(["quet"]), 0)

    def tearDown(self) -> None:
        for k, v in self._env_backup.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        sc.reload_config()
        self._tmp.cleanup()

    def test_custom_naming_rules_presets_cli_and_auditor_enforcement(self):
        self.assertGreaterEqual(tuple(int(x) for x in __version__.split(".")[:3]), (1, 0, 0))

        # 1. Preset snake_case_dev chuẩn hóa không dấu + chữ thường + dấu gạch dưới
        p_snake = sc.preview_naming("01_Bài Tập AI.PDF", is_folder=False, rules=sc.preset_rules("snake_case_dev"))
        self.assertEqual(p_snake["suggested"], "01_bai_tap_ai.pdf")
        self.assertFalse(p_snake["compliant"])

        # 2. Preset kebab_web chuẩn hóa gạch ngang
        p_kebab = sc.preview_naming("Tổng Quan Triết Học.MD", is_folder=False, rules=sc.preset_rules("kebab_web"))
        self.assertEqual(p_kebab["suggested"], "tong-quan-triet-hoc.md")

        # 3. Quy tắc tùy biến sâu: kiểu tiền tố thư mục dot_2 + custom_replacements + custom_regex_blacklist
        custom = sc.NamingRuleSet(
            preset="custom",
            folder_require_index_prefix=True,
            folder_index_style="dot_2",
            folder_case="title",
            file_case="title",
            file_separator=" - ",
            file_require_extra_info=False,
            acronyms_upper={"ai": "AI"},
            custom_replacements={"bai tap": "Bài Tập"},
            custom_regex_blacklist=[r"(?i)^copy of"],
        )
        sc.save_naming_rules(custom, scope="vault")
        self.assertTrue(sc.has_custom_naming_rules("vault"))

        p_folder = sc.preview_naming("[1] mon triet hoc", is_folder=True, rules=custom)
        self.assertEqual(p_folder["suggested"], "01. Mon Triet Hoc")

        p_file = sc.preview_naming("01_bai tap_ai.PDF", is_folder=False, rules=custom)
        self.assertEqual(p_file["suggested"], "01 Bài Tập AI.pdf")

        # Kiểm chứng auditor tự áp dụng quy tắc tùy chỉnh của kho (bắt lỗi regex `Copy of` và `THIEU_STT`)
        idx = sc.load_index()
        issues = auditor.audit(idx)
        codes = {i[1] for i in issues}
        self.assertIn("VI_PHAM_REGEX_TUY_CHINH", codes)
        self.assertIn("THIEU_STT", codes)

        plan = auditor.build_fix_plan(idx, None)
        self.assertTrue(any(p["old_name"] == "01_bai_tap_AI.PDF" and p["new_name"].endswith(".pdf") for p in plan))

        # Kiểm chứng CLI `kas rules`
        self.assertEqual(kas_cli(["rules", "presets"]), 0)
        self.assertEqual(kas_cli(["rules", "apply-preset", "kebab_web"]), 0)
        self.assertEqual(kas_cli(["rules", "set", "max_name_length", "90"]), 0)
        loaded_rules, _ = sc.get_active_naming_rules()
        self.assertEqual(loaded_rules.max_name_length, 90)
        self.assertEqual(kas_cli(["rules", "test", "Tài Liệu Học Tập.PDF"]), 0)
        self.assertEqual(kas_cli(["rules", "reset"]), 0)
        self.assertFalse(sc.has_custom_naming_rules("vault"))

    def test_mcp_jsonrpc_server_and_agent_tools(self):
        # 1. Initialize handshake
        init_resp = handle_mcp_jsonrpc({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertEqual(init_resp["result"]["serverInfo"]["version"], __version__)

        # 2. tools/list
        tools_resp = handle_mcp_jsonrpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        tool_names = {t["name"] for t in tools_resp["result"]["tools"]}
        self.assertIn("kas_search", tool_names)
        self.assertIn("kas_audit", tool_names)
        self.assertIn("kas_naming_rules_set", tool_names)

        # 3. tools/call -> kas_search
        call_resp = handle_mcp_jsonrpc(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "kas_search", "arguments": {"query": "triet"}},
            }
        )
        self.assertFalse(call_resp["result"]["isError"])
        self.assertGreaterEqual(call_resp["result"]["structuredContent"]["count"], 1)

        # 4. resources/list & resources/read
        res_list = handle_mcp_jsonrpc({"jsonrpc": "2.0", "id": 4, "method": "resources/list"})
        uris = {r["uri"] for r in res_list["result"]["resources"]}
        self.assertIn("kas://vaults", uris)
        res_read = handle_mcp_jsonrpc(
            {"jsonrpc": "2.0", "id": 5, "method": "resources/read", "params": {"uri": "kas://active/naming-rules"}}
        )
        self.assertIn("general_clean", res_read["result"]["contents"][0]["text"])

        # 5. prompts/list & prompts/get (bao gồm kas_study prompt)
        p_list = handle_mcp_jsonrpc({"jsonrpc": "2.0", "id": 6, "method": "prompts/list"})
        p_names = {p["name"] for p in p_list["result"]["prompts"]}
        self.assertIn("kas_study", p_names)
        p_get = handle_mcp_jsonrpc(
            {"jsonrpc": "2.0", "id": 7, "method": "prompts/get", "params": {"name": "kas_audit_advisor"}}
        )
        self.assertIn("kas_audit", p_get["result"]["messages"][0]["content"]["text"])
        p_study = handle_mcp_jsonrpc(
            {"jsonrpc": "2.0", "id": 8, "method": "prompts/get", "params": {"name": "kas_study", "arguments": {"topic": "Kant", "kind": "flashcards"}}}
        )
        self.assertIn("kas_hybrid_search", p_study["result"]["messages"][0]["content"]["text"])

        # 6. Client config generator
        mcp_cfg = generate_mcp_client_config("claude")
        self.assertIn("karius-academic-system", mcp_cfg["mcpServers"])

    def test_ai_config_persistence_and_direct_agent_tool(self):
        save_ai_config(AIConfig(provider="openai_compat", model="gpt-4o-mini", api_key="sk-test-secret-9999"))
        loaded = load_ai_config()
        self.assertEqual(loaded.provider, "openai_compat")
        self.assertEqual(loaded.model, "gpt-4o-mini")

        out = execute_agent_tool("kas_preview_rename", {"names": ["01_test.PDF"], "preset": "snake_case_dev"})
        self.assertEqual(out["results"][0]["suggested"], "01_test.pdf")



if __name__ == "__main__":
    unittest.main()
