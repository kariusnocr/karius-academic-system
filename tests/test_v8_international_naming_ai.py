"""Bộ kiểm thử toàn diện cho Hệ thống Đặt tên Danh mục V8, Chuẩn Quốc tế & Pipeline AI 6 tầng (KAS V8)."""

from __future__ import annotations

import io
import json
import os
import socket
import tempfile
import unittest
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from karius_academic_system import core as sc
from karius_academic_system.ai import AIConfig, chat_with_agent, execute_agent_tool, handle_mcp_jsonrpc, save_ai_config
from karius_academic_system.ai.naming_ai import NamingContext, suggest_name_with_ai
from karius_academic_system.cli.main import main as kas_cli
from karius_academic_system.ops import smart_rules
from karius_academic_system.ops.naming_pipeline import (
    execute_batch_naming,
    pipeline_capabilities,
    plan_batch_naming,
    run_naming_pipeline,
)
from karius_academic_system.web.app import start_embedded_server


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_json(url: str, method: str = "GET", body: dict | None = None):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=10) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


class TestV8InternationalNamingCatalogAndAI(unittest.TestCase):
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

        self.vault_dir = self.root / "KhoHocThuat"
        (self.vault_dir / "[01] HỌC THUẬT" / "[01] ĐẠI HỌC" / "[01] TRIẾT HỌC" / "[01] HANDOUT").mkdir(parents=True)
        (self.vault_dir / "[01] HỌC THUẬT" / "[02] CAO HỌC" / "[01] HANDOUT").mkdir(parents=True)
        (self.vault_dir / "[05] SƯU TẦM" / "[01] SÁCH" / "[01] TRIẾT HỌC").mkdir(parents=True)

        (self.vault_dir / "[05] SƯU TẦM" / "[01] SÁCH" / "[01] TRIẾT HỌC" / "Copy of 01_giao_trinh_triet_hoc_16-11-2026_ver2.PDF").write_text(
            "---\ntitle: Giáo Trình Triết Học Đại Cương\nauthor: Nguyễn Vũ Hảo\ndate: 16-11-2026\n---\n# Giáo Trình Triết Học Đại Cương\nNội dung siêu hình học và nhận thức luận.",
            encoding="utf-8",
        )
        (self.vault_dir / "[01] HỌC THUẬT" / "[01] ĐẠI HỌC" / "[01] TRIẾT HỌC" / "note_spinoza.md").write_text(
            "---\ntitle: Ethics Demonstrated in Geometric Order\nauthor: Baruch Spinoza\nyear: 1677\n---\n# Ethics\nDOI: 10.1000/spinoza.1677\nPhilosophy treatise.",
            encoding="utf-8",
        )
        sc.reload_config()
        self.assertEqual(kas_cli(["vault", "add", "Kho Học Thuật", str(self.vault_dir)]), 0)
        self.assertEqual(kas_cli(["quet"]), 0)

    def tearDown(self) -> None:
        for k, v in self._env_backup.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        sc.reload_config()
        self._tmp.cleanup()

    def test_international_rules_ntfs_posix_iso8601_semver_and_utf8_cap(self) -> None:
        # 1. Windows reserved device name & trailing dot & zero-width char protection
        rules_v8 = sc.preset_rules("kas_v8_international")
        p_con = sc.preview_naming("CON.pdf", is_folder=False, rules=rules_v8)
        self.assertFalse(p_con["compliant"])
        self.assertIn("TEN_CAM_WINDOWS", {i["code"] for i in p_con["issues"]})
        self.assertFalse(sc.is_windows_reserved_name(p_con["suggested"]))

        p_zw = sc.preview_naming("Tai\u200bLieu .pdf", is_folder=False, rules=rules_v8)
        codes_zw = {i["code"] for i in p_zw["issues"]}
        self.assertIn("KY_TU_DIEU_KHIEN", codes_zw)
        self.assertNotIn("\u200b", p_zw["suggested"])

        # 2. ISO 8601 date + SemVer normalization
        p_iso_ver = sc.preview_naming("Báo Cáo Nghiên Cứu - Karius, 16-11-2026, Phiên Bản 2.1.PDF", is_folder=False, rules=rules_v8)
        self.assertIn("2026-11-16", p_iso_ver["suggested"])
        self.assertIn("v2.1", p_iso_ver["suggested"])
        self.assertTrue(p_iso_ver["suggested"].endswith(".pdf"))

        # 3. ISO 15489 / POSIX portable strict archival preset
        rules_iso = sc.preset_rules("iso_8601_archival")
        p_arch = sc.preview_naming("261019_Giáo Trình Triết Học_ver3.PDF", is_folder=False, rules=rules_iso)
        self.assertTrue(p_arch["suggested"].startswith("2026-10-19_"))
        self.assertIn("v3.0", p_arch["suggested"])
        self.assertRegex(p_arch["suggested"], r"^[A-Za-z0-9._-]+$")

        # 4. UTF-8 byte length safety for long Vietnamese names
        long_vn = "Nghiên Cứu Triết Học Phương Đông Và Phương Tây Cổ Đại " * 8 + ".pdf"
        norm_long = sc.normalize_name_with_rules(long_vn, is_folder=False, rules=rules_v8)
        self.assertLessEqual(sc.utf8_byte_length(norm_long), rules_v8.max_utf8_bytes)
        self.assertTrue(norm_long.endswith(".pdf"))

        # 5. Structured metadata template rendering across APA & FAIR presets
        apa = sc.render_name_from_metadata(
            {"title": "Critique of Pure Reason", "author": "Immanuel Kant", "year": "1781"},
            ext="pdf",
            rules=sc.preset_rules("academic_citation_apa"),
        )
        self.assertEqual(apa, "Immanuel Kant (1781) - Critique of Pure Reason.pdf")

        fair = sc.render_name_from_metadata(
            {"title": "Nghiên Cứu Khí Hậu", "date_iso": "2026-11-21", "category_code": "sci", "version": "v1.2"},
            ext="csv",
            rules=sc.preset_rules("fair_research_data"),
        )
        self.assertEqual(fair, "2026-11-21-sci-nghien-cuu-khi-hau-v1.2.csv")

    def test_rebuilt_catalog_v8_profiles_taxonomy_and_zero_collision(self) -> None:
        idx = sc.load_index()
        # Kiểm chứng tất cả 5 hồ sơ danh mục V8 đều 0 va chạm ngay cả khi có 2 thư mục `[01] HANDOUT` trùng tên!
        for profile in sc.CATALOG_NAMING_PROFILES:
            plan = sc.build_catalog_taxonomy_plan(idx, profile=profile)
            self.assertTrue(plan["ok"])
            self.assertEqual(plan["summary"]["collisions"], 0, f"Va chạm tên ở hồ sơ {profile}")
            self.assertGreaterEqual(plan["summary"]["eligible_catalogs"], 4)
            handouts = [e for e in plan["entries"] if "HANDOUT" in e["folder_path"]]
            self.assertEqual(len(handouts), 2)
            self.assertNotEqual(handouts[0]["v8_title"], handouts[1]["v8_title"])

        # Kiểm chứng suy luận phân loại quốc tế DDC + Johnny.Decimal + ISO Code
        tax = sc.infer_category_taxonomy("Kho Học Thuật/[05] SƯU TẦM/[01] SÁCH/[01] TRIẾT HỌC")
        self.assertEqual(tax["area_code"], "COL")
        self.assertEqual(tax["domain_code"], "PHI")
        self.assertEqual(tax["ddc"], "100")
        self.assertEqual(tax["johnny_decimal"], "51.01")
        self.assertEqual(tax["iso_code"], "COL.PHI-01.01")

    def test_six_stage_naming_pipeline_metadata_diacritics_citations_and_batch_undo(self) -> None:
        # 1. Pipeline trên tệp thực tế (đọc YAML frontmatter + khử Copy of + chuẩn ISO 8601 + SemVer + DDC)
        md_file = self.vault_dir / "[01] HỌC THUẬT" / "[01] ĐẠI HỌC" / "[01] TRIẾT HỌC" / "note_spinoza.md"
        res_apa = run_naming_pipeline(
            md_file.name,
            local_path=md_file,
            parent_path="Kho Học Thuật/[01] HỌC THUẬT/[01] ĐẠI HỌC/[01] TRIẾT HỌC",
            preset="academic_citation_apa",
            use_ai=True,
            use_content=True,
        )
        self.assertIn("hygiene_structure", res_apa["stages_applied"])
        self.assertIn("content_metadata", res_apa["stages_applied"])
        self.assertIn("identifier_extract", res_apa["stages_applied"])
        self.assertIn("10.1000/spinoza.1677", res_apa["identifiers"]["doi"])
        self.assertIn("Baruch Spinoza (1677)", res_apa["suggested_name"])
        self.assertEqual(res_apa["ddc"], "100")
        self.assertTrue(res_apa["suggested_name"].endswith(".md"))

        # 2. Khôi phục dấu tiếng Việt cho tên không dấu + giữ nguyên tiếng Anh
        res_vi = run_naming_pipeline(
            "Copy of 01_giao_trinh_triet_hoc_16-11-2026_ver2.PDF",
            parent_path="Kho Học Thuật/[05] SƯU TẦM/[01] SÁCH/[01] TRIẾT HỌC",
            preset="kas_v8_international",
            use_ai=True,
            use_content=False,
        )
        self.assertIn("vn_diacritic_restore", res_vi["stages_applied"])
        self.assertIn("Giáo Trình Triết Học", res_vi["suggested_name"])
        self.assertIn("2026-11-16", res_vi["suggested_name"])
        self.assertIn("v2.0", res_vi["suggested_name"])
        self.assertTrue(res_vi["suggested_name"].endswith(".pdf"))

        # 3. Lập kế hoạch lô + Thực thi thật trên kho Local FS + ghi Sổ cái Hoàn tác (Undo Journal)
        idx = sc.load_index()
        plan = plan_batch_naming(idx, preset="kas_v8_international", include_folders=False, max_items=20)
        self.assertTrue(plan["ok"])
        self.assertGreaterEqual(plan["summary"]["changed_count"], 1)

        ex = execute_batch_naming(plan, index=idx, execute=True, min_confidence=0.60)
        self.assertTrue(ex["ok"])
        self.assertGreaterEqual(ex["renamed"], 1)
        self.assertTrue(ex["batch_id"])

        with sc.StorageDB() as db:
            batches = db.list_undo_batches(limit=5)
            self.assertTrue(any(b["batch_id"] == ex["batch_id"] and b["kind"] == "ai_naming_v8" for b in batches))

    def test_llm_naming_guardrail_cache_and_fallback(self) -> None:
        # Cấu hình provider OpenAI-compat và mock LLM trả về JSON chứa ký tự cấm & mất đuôi tệp -> Guardrail phải sửa sạch!
        save_ai_config(AIConfig(provider="openai_compat", base_url="https://api.example.test/v1", model="gpt-4o-mini", api_key="sk-test"))
        mock_resp = {
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {
                                "title": "Siêu Hình Học: Tập 1?",
                                "author": "Aristotle",
                                "date_iso": "2026-11-21",
                                "year": "2026",
                                "version": "v1.0",
                                "doc_type": "book",
                                "language": "vi",
                                "category_code": "COL.PHI-01",
                                "category_name": "Triết Học",
                                "tags": ["triet-hoc", "aristotle"],
                                "suggested_stem": "Siêu Hình Học: Tập 1? - Aristotle, 2026-11-21, v1.0",
                                "confidence": 0.94,
                                "reasoning": "Chuẩn hóa từ siêu dữ liệu và ngữ cảnh thư mục Triết học.",
                            },
                            ensure_ascii=False,
                        )
                    }
                }
            ]
        }
        ctx = NamingContext(
            original_name="sieu_hinh_hoc_aristotle.PDF",
            ext="pdf",
            cleaned_stem="sieu hinh hoc aristotle",
            parent_path="Kho Học Thuật/[05] SƯU TẦM/[01] SÁCH/[01] TRIẾT HỌC",
        )
        rules_v8 = sc.preset_rules("kas_v8_international")
        with mock.patch("karius_academic_system.ai.naming_ai._http_post_json", return_value=mock_resp) as m_post:
            r1 = suggest_name_with_ai(ctx, rules=rules_v8, use_llm=True, use_cache=True)
            r2 = suggest_name_with_ai(ctx, rules=rules_v8, use_llm=True, use_cache=True)
            self.assertEqual(m_post.call_count, 1)  # Lần 2 dùng SHA-256 cache!

        self.assertEqual(r1.provider, "openai_compat")
        self.assertTrue(r2.cached)
        self.assertNotIn(":", r1.suggested_name)
        self.assertNotIn("?", r1.suggested_name)
        self.assertTrue(r1.suggested_name.endswith(".pdf"))
        self.assertTrue(r1.compliant)

        # Kiểm chứng dự phòng tự động về Offline Hybrid khi LLM gặp lỗi mạng
        with mock.patch("karius_academic_system.ai.naming_ai._http_post_json", side_effect=RuntimeError("timeout")):
            r_fb = suggest_name_with_ai(ctx, rules=rules_v8, use_llm=True, use_cache=False)
        self.assertEqual(r_fb.provider, "builtin_offline")
        self.assertTrue(r_fb.suggested_name.endswith(".pdf"))
        self.assertTrue(any("ai_llm_fallback" in st for st in r_fb.stages_applied))

    def test_cli_mcp_chatbot_smart_rules_and_web_api_v2_naming(self) -> None:
        # 1. CLI `kas dat-ten` & `kas rules catalog-profiles`
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(kas_cli(["dat-ten", "chuan", "--json"]), 0)
        caps = json.loads(buf.getvalue())
        self.assertIn("kas_v8_international", caps["presets"])
        self.assertIn("iso_archival_v8", caps["catalog_profiles"])
        self.assertEqual(len(caps["processors"]), 6)

        buf2 = io.StringIO()
        with redirect_stdout(buf2):
            self.assertEqual(kas_cli(["dat-ten", "thu", "01_bai_tap_triet_hoc_16-11-2026.PDF", "--preset", "kas_v8_international", "--json"]), 0)
        one = json.loads(buf2.getvalue())
        self.assertIn("2026-11-16", one["suggested_name"])
        self.assertEqual(kas_cli(["dat-ten", "danh-muc", "--profile", "johnny_decimal_v8"]), 0)
        self.assertEqual(kas_cli(["rules", "catalog-profiles"]), 0)
        self.assertEqual(kas_cli(["rules", "test", "01_giao_trinh_triet_hoc.PDF", "--ai"]), 0)

        # 2. MCP Tools + Offline AI Chatbot
        tools_resp = handle_mcp_jsonrpc({"jsonrpc": "2.0", "id": 10, "method": "tools/list"})
        tnames = {t["name"] for t in tools_resp["result"]["tools"]}
        self.assertIn("kas_ai_suggest_name", tnames)
        self.assertIn("kas_catalog_taxonomy_plan", tnames)
        self.assertIn("kas_naming_pipeline_batch", tnames)

        tool_out = execute_agent_tool("kas_ai_suggest_name", {"name": "01_triet_hoc_16-11-2026.PDF", "preset": "iso_8601_archival"})
        self.assertTrue(tool_out["ok"])
        self.assertTrue(tool_out["result"]["suggested_name"].startswith("2026-11-16_"))

        chat_res = chat_with_agent("đặt tên ai cho 01_giao_trinh_triet_hoc_16-11-2026.PDF")
        self.assertEqual(chat_res["tool_calls"][0]["tool"], "kas_ai_suggest_name")

        # 3. Smart Rules tích hợp `ai_naming: True`
        custom_sr = [
            {
                "id": "sr_ai_v8",
                "name": "Chuẩn hóa AI V8",
                "enabled": True,
                "priority": 1,
                "conditions": {"ext_in": ["pdf"]},
                "actions": {"ai_naming": True, "naming_preset": "kas_v8_international"},
            }
        ]
        ev = smart_rules.evaluate_file("Copy of giao_trinh_triet_hoc_16-11-2026_ver2.PDF", rules=custom_sr)
        self.assertTrue(ev["plan"]["ai_naming"])
        self.assertIn("ai_naming_pipeline", ev["plan"]["steps"])
        self.assertIn("2026-11-16", ev["plan"]["suggested_name"])

        # 4. Web API v2 endpoints trên máy chủ HTTP thực
        port = _free_port()
        _, stop_srv, _ = start_embedded_server(host="127.0.0.1", port=port, prefer_stdlib=True)
        try:
            st, d_std = _http_json(f"http://127.0.0.1:{port}/api/v2/naming/standards")
            self.assertEqual(st, 200)
            self.assertIn("iso_8601_archival", d_std["presets"])

            st, d_ai = _http_json(
                f"http://127.0.0.1:{port}/api/v2/naming/ai-suggest",
                method="POST",
                body={"name": "Copy of 01_triet_hoc_16-11-2026_ver2.PDF", "preset": "kas_v8_international"},
            )
            self.assertEqual(st, 200)
            self.assertIn("2026-11-16", d_ai["result"]["suggested_name"])

            st, d_cat = _http_json(
                f"http://127.0.0.1:{port}/api/v2/naming/catalog-plan",
                method="POST",
                body={"profile": "bilingual_academic_v8"},
            )
            self.assertEqual(st, 200)
            self.assertEqual(d_cat["summary"]["collisions"], 0)

            st, d_batch = _http_json(
                f"http://127.0.0.1:{port}/api/v2/naming/batch-plan",
                method="POST",
                body={"preset": "kas_v8_international", "execute": False, "max_items": 10},
            )
            self.assertEqual(st, 200)
            self.assertTrue(d_batch["ok"])
        finally:
            stop_srv()


if __name__ == "__main__":
    unittest.main()
