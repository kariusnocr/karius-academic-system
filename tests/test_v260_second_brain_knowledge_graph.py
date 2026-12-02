"""Bộ kiểm thử toàn diện cho Hệ thống Second Brain & Mạng lưới Liên kết Tri thức kiểu Obsidian (KAS v2.6.0):

1. Di trú SQLite không phá hủy Schema v5 → v6 (`knowledge_links`, `note_templates`, `graph_views`, `notes_fts`, cột Zettelkasten).
2. Bộ phân tích Markdown Obsidian: YAML frontmatter, `[[Target#Heading|Alias]]`, `![[Embed]]`, liên kết ngữ nghĩa
   (`supports::`, `contradicts::`, `extends::`, `part_of::`, `references::`), `#tag/subtag`, bỏ qua code blocks & trích ngữ cảnh câu.
3. Liên kết 2 chiều, Backlinks ngữ cảnh, Nút mờ (Ghost) tự phân giải khi tạo ghi chú, Đề cập chưa liên kết (Unlinked Mentions)
   + chuyển đổi 1 chạm, Đổi tên an toàn tự động cập nhật mọi `[[Wikilinks]]`, và liên kết tường minh Tài liệu ↔ Tài liệu.
4. Đồ thị Tri thức Toàn cục & Cục bộ (Local Ego-Graph độ sâu 1..3), PageRank Hubs, Phát hiện cụm cộng đồng (Label Propagation),
   Nút cô lập (Orphans), Chủ đề mờ, Điểm Sức khỏe Second Brain, Đường đi ngắn nhất (BFS) & Gợi ý liên kết AI ngoại tuyến.
5. Quy trình Second Brain: Daily Notes tự nối hôm qua/ngày mai, Quick Capture Inbox, Auto-MOC, Templates, Saved Graph Views,
   Rebuild + quét `.md` trong kho, và Nhập/Xuất Obsidian Vault 2 chiều.
6. HTTP API thực (`stdlib-http`) + Tương đương tuyến FastAPI ↔ `stdlib-http`, CLI `kas brain`, Terminal Emulator,
   MCP `2026-07-28` (7 công cụ + Resource + Resource Template + Prompt) và toàn vẹn DOM ID giữa `knowledge_graph.js` & `index.html`.
"""

from __future__ import annotations

import io
import json
import os
import re
import socket
import sqlite3
import tempfile
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from karius_academic_system import core as sc
from karius_academic_system.ai.mcp_server import handle_mcp_jsonrpc
from karius_academic_system.ai.tools import execute_agent_tool, get_agent_tool_schemas
from karius_academic_system.cli.main import main as cli_main
from karius_academic_system.cli.terminal import KAS_SUBCOMMANDS, KAS_TOP_COMMANDS, TerminalSession
from karius_academic_system.ops import indexer
from karius_academic_system.ops.knowledge_graph import (
    BUILTIN_TEMPLATES,
    KnowledgeGraphEngine,
    parse_markdown_knowledge,
    parse_yaml_frontmatter,
)
from karius_academic_system.store.sqlite_store import SCHEMA_VERSION, StorageDB
from karius_academic_system.web import routes_v2
from karius_academic_system.web.app import create_app, start_embedded_server

REPO_ROOT = Path(__file__).resolve().parent.parent


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_req(
    url: str,
    *,
    method: str = "GET",
    body: Optional[Dict[str, Any]] = None,
) -> Tuple[int, bytes]:
    hdrs: Dict[str, str] = {"X-KAS-Requested-With": "fetch"}
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return int(resp.status), resp.read()
    except urllib.error.HTTPError as err:
        return int(err.code), err.read()


class _IsolatedSecondBrainBase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.cfg_dir = self.base / "cfg"
        self.data_dir = self.base / "data"
        self.vault_dir = self.base / "KhoTriThuc"
        (self.vault_dir / "[01] TRIẾT HỌC").mkdir(parents=True)
        (self.vault_dir / "[02] TRÍ TUỆ NHÂN TẠO").mkdir(parents=True)

        (self.vault_dir / "[01] TRIẾT HỌC" / "Kant_1781_Critique.md").write_text(
            "---\ntype: literature\ntags: [triet-hoc/kant]\n---\n\n# Phê Phán Lý Tính Thuần Túy\nBàn về tiên nghiệm và [[Nhận Thức Luận]].\n",
            encoding="utf-8",
        )
        (self.vault_dir / "[01] TRIẾT HỌC" / "Hume_1748.txt").write_text(
            "David Hume bàn về chủ nghĩa kinh nghiệm và vấn đề quy nạp ảnh hưởng trực tiếp tới Immanuel Kant.",
            encoding="utf-8",
        )
        (self.vault_dir / "[02] TRÍ TUỆ NHÂN TẠO" / "Attention_2017.txt").write_text(
            "Transformer architecture uses self-attention mechanisms for neural sequence modeling.",
            encoding="utf-8",
        )

        self._prev_env = {k: os.environ.get(k) for k in ("KAS_CONFIG_DIR", "KAS_DATA_DIR", "KAS_VAULT")}
        os.environ["KAS_CONFIG_DIR"] = str(self.cfg_dir)
        os.environ["KAS_DATA_DIR"] = str(self.data_dir)
        os.environ.pop("KAS_VAULT", None)

        reg = sc.get_vault_registry()
        vc = reg.add_vault(str(self.vault_dir), slug="sb-test", name="Kho Second Brain", activate=True)
        sc.reload_config("sb-test")

        # Lập chỉ mục kho để tạo bản ghi `items` & `documents`
        backend = sc.create_backend()
        idx, _ = indexer.crawl(backend, vc.name, backend.root_id, 0, workers=2)
        sc.save_index(idx)
        with StorageDB() as db:
            for row in db._conn.execute("SELECT id FROM items WHERE mime_type != 'application/vnd.google-apps.folder'").fetchall():
                db.ensure_doc_uid(row["id"])

    def tearDown(self) -> None:
        from karius_academic_system.core.job_queue import reset_job_queue

        reset_job_queue()
        for k, v in self._prev_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        sc.reload_config()
        self._tmp.cleanup()


class TestV260SchemaMigrationAndMarkdownParser(_IsolatedSecondBrainBase):
    def test_non_destructive_migration_v5_to_v6(self) -> None:
        legacy_db = self.base / "legacy_v5.db"
        conn = sqlite3.connect(str(legacy_db))
        conn.executescript(
            """
            CREATE TABLE notes (
                note_id TEXT PRIMARY KEY,
                doc_uid TEXT NOT NULL DEFAULT '',
                title TEXT NOT NULL,
                body_md TEXT NOT NULL DEFAULT '',
                links_json TEXT NOT NULL DEFAULT '[]',
                obsidian_rel_path TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL DEFAULT ''
            );
            INSERT INTO notes(note_id, doc_uid, title, body_md, links_json, created_at, updated_at)
            VALUES ('note_old_1', '', 'Ghi Chú Cũ V5', 'Liên kết [[Tiên Nghiệm]]', '["Tiên Nghiệm"]', '2026-01-01', '2026-01-01');
            PRAGMA user_version = 5;
            """
        )
        conn.commit()
        conn.close()

        with StorageDB(legacy_db) as db:
            self.assertEqual(db.schema_version(), SCHEMA_VERSION)
            self.assertGreaterEqual(SCHEMA_VERSION, 6)
            ncols = {r[1] for r in db._conn.execute("PRAGMA table_info(notes)").fetchall()}
            for col in ("note_type", "aliases_json", "tags_json", "properties_json", "folder_path", "word_count", "is_pinned", "daily_date"):
                self.assertIn(col, ncols)
            row = db._conn.execute("SELECT title, note_type FROM notes WHERE note_id = 'note_old_1'").fetchone()
            self.assertEqual(row["title"], "Ghi Chú Cũ V5")
            self.assertEqual(row["note_type"], "permanent")

            with KnowledgeGraphEngine(db) as kg:
                tpls = kg.list_templates()
                self.assertEqual(len(tpls), len(BUILTIN_TEMPLATES))

    def test_obsidian_markdown_frontmatter_semantic_wikilinks_and_code_exclusion(self) -> None:
        md = (
            "---\n"
            "type: concept\n"
            "aliases: [Epistemology, Lý thuyết nhận thức]\n"
            "tags:\n"
            "  - triet-hoc/nhan-thuc\n"
            "  - hoc-thuat\n"
            "rating: 5\n"
            "---\n\n"
            "# Nhận Thức Luận\n"
            "Khái niệm này supports:: [[Tiên Nghiệm Tổng Hợp#Chương 1|Tiên nghiệm]] và contradicts:: [[Chủ Nghĩa Duy Nghiệm]].\n"
            "Nhúng đoạn mẫu ![[Bảng So Sánh#^blk-42]] kèm thẻ #triet-hoc/kant và màu không phải thẻ #0ea5e9.\n\n"
            "```python\n"
            "# [[KhongPhaiLink]] và #khongphaitag\n"
            "```\n"
            "Còn đây là inline code `[[BoQuaTrongInlineCode]]`.\n"
        )
        fm, rest = parse_yaml_frontmatter(md)
        self.assertEqual(fm["type"], "concept")
        self.assertEqual(fm["rating"], 5)
        self.assertIn("Epistemology", fm["aliases"])
        self.assertNotIn("---", rest[:20])

        parsed = parse_markdown_knowledge(md)
        self.assertEqual(parsed["note_type"], "concept")
        self.assertIn("Epistemology", parsed["aliases"])
        self.assertIn("triet-hoc/nhan-thuc", parsed["tags"])
        self.assertIn("triet-hoc/kant", parsed["tags"])
        self.assertNotIn("0ea5e9", parsed["tags"])
        self.assertNotIn("khongphaitag", parsed["tags"])

        targets = [l["target"] for l in parsed["parsed_links"]]
        self.assertIn("Tiên Nghiệm Tổng Hợp", targets)
        self.assertIn("Chủ Nghĩa Duy Nghiệm", targets)
        self.assertIn("Bảng So Sánh", targets)
        self.assertNotIn("KhongPhaiLink", targets)
        self.assertNotIn("BoQuaTrongInlineCode", targets)

        by_target = {l["target"]: l for l in parsed["parsed_links"]}
        self.assertEqual(by_target["Tiên Nghiệm Tổng Hợp"]["relation"], "supports")
        self.assertEqual(by_target["Tiên Nghiệm Tổng Hợp"]["heading"], "Chương 1")
        self.assertEqual(by_target["Tiên Nghiệm Tổng Hợp"]["alias"], "Tiên nghiệm")
        self.assertEqual(by_target["Chủ Nghĩa Duy Nghiệm"]["relation"], "contradicts")
        self.assertEqual(by_target["Bảng So Sánh"]["relation"], "embed")
        self.assertTrue(by_target["Bảng So Sánh"]["is_embed"])
        self.assertEqual(by_target["Bảng So Sánh"]["block_id"], "blk-42")
        self.assertTrue(by_target["Tiên Nghiệm Tổng Hợp"]["context_snippet"])


class TestV260KnowledgeGraphAndSecondBrainWorkflows(_IsolatedSecondBrainBase):
    def test_bidirectional_links_ghost_resolution_unlinked_mentions_and_safe_rename(self) -> None:
        with KnowledgeGraphEngine() as kg:
            # 1. Tạo ghi chú A trỏ tới nút mờ [[Tiên Nghiệm]] (chưa tồn tại) và tài liệu kho [[Hume_1748]]
            n_a = kg.upsert_note(
                "Nhận Thức Luận",
                "---\ntype: permanent\naliases: [Epistemology]\ntags: [triet-hoc]\n---\n"
                "Luận điểm này extends:: [[Tiên Nghiệm]] và references:: [[Hume_1748]].",
            )
            ctx_a = kg.get_node_context("note", n_a["note_id"])
            kinds = {l["target_label"]: l["target_kind"] for l in ctx_a["outgoing_links"]}
            self.assertEqual(kinds.get("Tiên Nghiệm"), "unresolved")
            self.assertTrue(any(l["target_kind"] == "doc" for l in ctx_a["outgoing_links"]))

            # 2. Tạo ghi chú [[Tiên Nghiệm]] → cạnh mờ trước đó TỰ ĐỘNG phân giải thành nút note thật!
            n_b = kg.upsert_note(
                "Tiên Nghiệm",
                "Khái niệm cốt lõi trong Nhận Thức Luận của Kant, không dùng ngoặc vuông để thử Unlinked Mentions.",
                note_type="concept",
                tags=["triet-hoc"],
            )
            ctx_b = kg.get_node_context("note", n_b["note_id"])
            self.assertEqual(len(ctx_b["backlinks"]), 1)
            self.assertEqual(ctx_b["backlinks"][0]["title"], "Nhận Thức Luận")
            self.assertEqual(ctx_b["backlinks"][0]["relation"], "extends")
            self.assertIn("Tiên Nghiệm", ctx_b["backlinks"][0]["context_snippet"])

            # 3. Đề cập chưa liên kết (Unlinked Mentions): `Tiên Nghiệm` nhắc "Nhận Thức Luận" chưa có [[...]]
            ctx_a2 = kg.get_node_context("note", n_a["note_id"])
            self.assertTrue(any(m["source_note_id"] == n_b["note_id"] for m in ctx_a2["unlinked_mentions"]))
            conv = kg.convert_unlinked_mention(n_b["note_id"], "Nhận Thức Luận")
            self.assertTrue(conv["ok"])
            self.assertIn("[[Nhận Thức Luận]]", conv["note"]["body_md"])

            # 4. Đổi tên an toàn (Safe Rename) tự động cập nhật mọi [[Tiên Nghiệm]] trong ghi chú A!
            ren = kg.rename_note(n_b["note_id"], "Tri Thức Tiên Nghiệm")
            self.assertTrue(ren["ok"])
            self.assertEqual(ren["updated_notes_count"], 1)
            reloaded_a = kg.get_note(n_a["note_id"])
            assert reloaded_a is not None
            self.assertIn("[[Tri Thức Tiên Nghiệm]]", reloaded_a["body_md"])
            self.assertNotIn("[[Tiên Nghiệm]]", reloaded_a["body_md"])

    def test_global_local_graph_analytics_shortest_path_doc_links_and_ai_suggestions(self) -> None:
        with KnowledgeGraphEngine() as kg:
            # Cụm 1: Triết học
            n1 = kg.upsert_note("Triết Học Kant", "supports:: [[Đạo Đức Nghĩa Vụ]] và [[Nhận Thức Tiên Nghiệm]] #triet-hoc", note_type="moc")
            n2 = kg.upsert_note("Đạo Đức Nghĩa Vụ", "part_of:: [[Triết Học Kant]] #triet-hoc", note_type="permanent")
            n3 = kg.upsert_note("Nhận Thức Tiên Nghiệm", "extends:: [[Cầu Nối AI Và Triết Học]] #triet-hoc", note_type="permanent")
            # Cầu nối giữa 2 cụm
            n4 = kg.upsert_note("Cầu Nối AI Và Triết Học", "references:: [[Cơ Chế Self-Attention]] #triet-hoc #ai", note_type="permanent")
            # Cụm 2: AI
            n5 = kg.upsert_note("Cơ Chế Self-Attention", "Kiến trúc Transformer học biểu diễn ngữ nghĩa vector #ai #transformer", note_type="concept")
            # Một ghi chú AI chưa nối để kiểm chứng AI Suggestion
            n6 = kg.upsert_note("Transformer Ngữ Nghĩa", "Mô hình Transformer dùng self-attention để học biểu diễn vector ngữ nghĩa sâu #ai #transformer", note_type="permanent")
            # Một ghi chú cô lập (Orphan)
            n_orphan = kg.upsert_note("Ghi Chú Cô Lập", "Nội dung riêng biệt chưa nối vào đâu cả.", note_type="fleeting")

            # Tạo cạnh tường minh doc ↔ doc
            with self.db_or_new(kg) as db:
                docs = db._conn.execute("SELECT doc_uid FROM documents ORDER BY doc_uid LIMIT 2").fetchall()
            self.assertGreaterEqual(len(docs), 2)
            lnk = kg.create_link("doc", docs[0]["doc_uid"], "doc", docs[1]["doc_uid"], relation="supports", context_snippet="Liên kết trực tiếp 2 tài liệu kho")
            self.assertTrue(lnk["ok"])
            self.assertGreater(lnk["link"]["link_id"], 0)

            # Global Graph + Tag hubs + Semantic edges
            g_all = kg.build_graph(include_docs=True, include_tags=True, include_semantic=True)
            self.assertTrue(g_all["ok"])
            self.assertEqual(g_all["mode"], "global")
            self.assertGreaterEqual(g_all["stats"]["note_nodes"], 7)
            self.assertGreater(g_all["stats"]["tag_nodes"], 0)
            self.assertTrue(any(e["is_semantic"] for e in g_all["edges"]))

            # Local Graph quanh n1 ở độ sâu 1
            g_loc = kg.build_graph(center=f"note:{n1['note_id']}", depth=1)
            self.assertEqual(g_loc["mode"], "local")
            loc_ids = {n["raw_id"] for n in g_loc["nodes"]}
            self.assertIn(n1["note_id"], loc_ids)
            self.assertIn(n2["note_id"], loc_ids)
            self.assertNotIn(n_orphan["note_id"], loc_ids)

            # Đường đi ngắn nhất (Shortest Path BFS): n2 → n1 → n3 → n4 → n5 (4 bước)
            sp = kg.find_shortest_path("note", n2["note_id"], "note", n5["note_id"])
            self.assertTrue(sp["ok"] and sp["found"])
            self.assertEqual(sp["hops"], 4)
            self.assertEqual(sp["nodes"][0]["label"], "Đạo Đức Nghĩa Vụ")
            self.assertEqual(sp["nodes"][-1]["label"], "Cơ Chế Self-Attention")

            # Phân tích sức khỏe Second Brain
            ana = kg.analyze_graph()
            self.assertTrue(ana["ok"])
            self.assertGreater(ana["health_score"], 0)
            self.assertLessEqual(ana["health_score"], 100)
            orphan_ids = {o["id"] for o in ana["orphans"]}
            self.assertIn(n_orphan["note_id"], orphan_ids)
            self.assertTrue(len(ana["top_hubs"]) >= 3)

            # Gợi ý liên kết AI ngoại tuyến cho n6 phải tìm ra n5 (`Cơ Chế Self-Attention`)!
            suggs = kg.suggest_links("note", n6["note_id"], limit=5)
            self.assertTrue(any(s["id"] == n5["note_id"] for s in suggs))

            # Xóa liên kết thủ công
            self.assertTrue(kg.delete_link(int(lnk["link"]["link_id"])))
            self.assertEqual(n3["note_id"] != n4["note_id"], True)

    @staticmethod
    def db_or_new(kg: KnowledgeGraphEngine) -> Any:
        class _Ctx:
            def __enter__(self) -> StorageDB:
                return kg.db

            def __exit__(self, *args: Any) -> None:
                return None

        return _Ctx()

    def test_daily_notes_capture_moc_views_rebuild_and_obsidian_roundtrip(self) -> None:
        with KnowledgeGraphEngine() as kg:
            # 1. Daily Note (tạo mới + mở lại idempotent)
            d1 = kg.get_or_create_daily_note("2026-12-02")
            self.assertTrue(d1["ok"] and d1["created"])
            self.assertIn("[[Nhật Ký 2026-12-01]]", d1["note"]["body_md"])
            self.assertIn("[[Nhật Ký 2026-12-03]]", d1["note"]["body_md"])
            d2 = kg.get_or_create_daily_note("2026-12-02")
            self.assertFalse(d2["created"])
            self.assertEqual(d1["note"]["note_id"], d2["note"]["note_id"])

            # 2. Quick Capture + Auto-MOC
            cap = kg.quick_capture("Ý tưởng về [[Nhận Thức Luận]] và #triet-hoc/kant", tags=["triet-hoc/kant"])
            self.assertEqual(cap["note"]["note_type"], "fleeting")
            moc = kg.generate_moc_note("Triết Học Kant", tag="triet-hoc/kant", save=True)
            self.assertTrue(moc["ok"] and moc["saved"])
            self.assertEqual(moc["note"]["note_type"], "moc")

            # 3. Rebuild + quét tệp .md trong kho cục bộ (`Kant_1781_Critique.md`)
            reb = kg.rebuild_graph(scan_vault_md=True)
            self.assertTrue(reb["ok"])
            self.assertGreaterEqual(reb["imported_vault_md"], 1)

            # 4. Saved Graph Views & Custom Templates
            sv = kg.save_view("Góc nhìn Triết học", filter_spec={"tag": "triet-hoc"}, layout={"note:1": {"x": 10, "y": 20}})
            self.assertTrue(sv["ok"])
            self.assertEqual(len(kg.list_views()), 1)
            self.assertTrue(kg.delete_view(sv["view_id"]))

            tpl = kg.upsert_template("Mẫu Tổng Hợp Bài Báo", "## Abstract\n- [[MOC]]", note_type="literature")
            self.assertEqual(tpl["name"], "Mẫu Tổng Hợp Bài Báo")

            # 5. Xuất & Nhập 2 chiều Obsidian Vault
            obs_dir = self.base / "ObsidianExport"
            exp = kg.export_obsidian_vault(obs_dir)
            self.assertTrue(exp["ok"])
            self.assertGreaterEqual(exp["written_count"], 4)
            self.assertTrue((obs_dir / ".kas_knowledge_graph.json").is_file())

            # Nhập vào một CSDL mới hoàn toàn để kiểm tra round-trip
            fresh_db = self.base / "fresh_import.db"
            with StorageDB(fresh_db) as db2, KnowledgeGraphEngine(db2) as kg2:
                imp = kg2.import_obsidian_vault(obs_dir)
                self.assertTrue(imp["ok"])
                self.assertGreaterEqual(imp["imported_count"], 3)
                self.assertGreaterEqual(len(kg2.list_notes()), 3)


class TestV260WebApiParityCliMcpAndFrontend(_IsolatedSecondBrainBase):
    def test_brain_routes_fastapi_and_stdlib_http_live_end_to_end(self) -> None:
        # 1. Xác minh 100% tuyến /api/brain/* có mặt đồng thời trong FastAPI & routes_v2.match
        brain_routes = [r for r in routes_v2.ROUTES if r.template.startswith("/api/brain/")]
        self.assertGreaterEqual(len(brain_routes), 22)
        app = create_app()
        fa_set = {(m.upper(), getattr(r, "path", "")) for r in app.routes for m in (getattr(r, "methods", None) or set())}
        for r in brain_routes:
            self.assertIn((r.method.upper(), r.fastapi_path), fa_set, f"Thiếu tuyến FastAPI: {r.method} {r.template}")
            sample = r.template.replace("{link_id}", "123")
            self.assertIsNotNone(routes_v2.match(r.method, sample), f"Không khớp stdlib: {r.method} {r.template}")

        # 2. Kiểm thử HTTP thực trên máy chủ stdlib-http
        port = _free_port()
        _, stop_fn, engine = start_embedded_server("127.0.0.1", port, prefer_stdlib=True)
        self.assertEqual(engine, "stdlib-http")
        try:
            base = f"http://127.0.0.1:{port}"
            st, raw = _http_req(
                f"{base}/api/brain/notes",
                method="POST",
                body={"title": "Hệ Thống Second Brain", "body_md": "supports:: [[Đồ Thị Tri Thức]] #second-brain", "note_type": "permanent"},
            )
            self.assertEqual(st, 200)
            n1 = json.loads(raw)["note"]

            st2, raw2 = _http_req(
                f"{base}/api/brain/notes",
                method="POST",
                body={"title": "Đồ Thị Tri Thức", "body_md": "Kết nối với Hệ Thống Second Brain #second-brain", "note_type": "moc"},
            )
            self.assertEqual(st2, 200)
            n2 = json.loads(raw2)["note"]

            for ep in (
                "/api/brain/graph?include_docs=true&include_unresolved=true",
                "/api/brain/analytics",
                f"/api/brain/node?kind=note&id={n2['note_id']}",
                f"/api/brain/path?from={n1['note_id']}&to={n2['note_id']}",
                "/api/brain/search?q=Second",
                "/api/brain/notes",
                "/api/brain/templates",
                "/api/brain/views",
                "/api/brain/links",
                f"/api/brain/suggest?kind=note&id={n1['note_id']}",
                "/static/js/knowledge_graph.js",
            ):
                code, _ = _http_req(f"{base}{ep}")
                self.assertEqual(code, 200, f"GET {ep} trả về HTTP {code}")

            # POST daily, capture, moc, rename
            st_d, raw_d = _http_req(f"{base}/api/brain/daily", method="POST", body={"date": "2026-12-02"})
            self.assertEqual(st_d, 200)
            self.assertTrue(json.loads(raw_d)["ok"])

            st_c, raw_c = _http_req(f"{base}/api/brain/capture", method="POST", body={"text": "Ý tưởng nhanh [[Đồ Thị Tri Thức]]"})
            self.assertEqual(st_c, 200)
            self.assertTrue(json.loads(raw_c)["ok"])

            st_r, raw_r = _http_req(
                f"{base}/api/brain/notes/rename",
                method="POST",
                body={"note_id": n2["note_id"], "new_title": "Đồ Thị Tri Thức KAS"},
            )
            self.assertEqual(st_r, 200)
            self.assertGreaterEqual(json.loads(raw_r)["updated_notes_count"], 1)
        finally:
            stop_fn()

    def test_cli_terminal_and_mcp_2026_07_28_second_brain(self) -> None:
        # 1. CLI `kas brain`
        for argv in (
            ["brain", "note", "add", "Tư Duy Hệ Thống", "--body", "extends:: [[Zettelkasten]] #he-thong"],
            ["brain", "note", "add", "Zettelkasten", "--body", "Phương pháp ghi chú nguyên tử #he-thong"],
            ["brain", "daily", "--date", "2026-12-02"],
            ["brain", "capture", "Ghi nhanh về [[Zettelkasten]]"],
            ["brain", "moc", "Hệ Thống", "--tag", "he-thong"],
            ["brain", "stats"],
            ["brain", "graph", "--json"],
            ["brain", "path", "Tư Duy Hệ Thống", "Zettelkasten"],
            ["brain", "note", "list"],
        ):
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main(argv)
            self.assertEqual(rc, 0, f"CLI thất bại với {argv}: {buf.getvalue()}")

        # 2. Embedded Terminal Emulator autocomplete & execution
        self.assertIn("brain", KAS_TOP_COMMANDS)
        self.assertIn("brain", KAS_SUBCOMMANDS)
        sess = TerminalSession("sb-term-1", mode="kas")
        res_term = sess.execute_sync("brain stats")
        self.assertEqual(res_term["returncode"], 0)
        self.assertIn("SECOND BRAIN", res_term["output"])

        # 3. MCP 2026-07-28: 7 công cụ Second Brain + Resource + Template + Prompt
        tool_names = {t["name"] for t in get_agent_tool_schemas()}
        for expected_tool in (
            "kas_brain_graph",
            "kas_brain_analytics",
            "kas_brain_node_context",
            "kas_brain_upsert_note",
            "kas_brain_create_link",
            "kas_brain_shortest_path",
            "kas_brain_generate_moc",
        ):
            self.assertIn(expected_tool, tool_names)

        up = execute_agent_tool("kas_brain_upsert_note", {"title": "Ghi Chú MCP", "body_md": "supports:: [[Zettelkasten]] #mcp"})
        self.assertTrue(up["ok"])
        mcp_nid = up["note"]["note_id"]

        r_res = handle_mcp_jsonrpc({"jsonrpc": "2.0", "id": 1, "method": "resources/read", "params": {"uri": "kas://active/knowledge-graph"}})
        assert r_res is not None
        self.assertIn("health_score", r_res["result"]["contents"][0]["text"])

        r_tpl = handle_mcp_jsonrpc(
            {"jsonrpc": "2.0", "id": 2, "method": "resources/read", "params": {"uri": f"kas://vault/active/note/{mcp_nid}"}}
        )
        assert r_tpl is not None
        self.assertIn("Ghi Chú MCP", r_tpl["result"]["contents"][0]["text"])

        r_prm = handle_mcp_jsonrpc(
            {"jsonrpc": "2.0", "id": 3, "method": "prompts/get", "params": {"name": "kas_second_brain_synthesis", "arguments": {"topic": "triet-hoc"}}}
        )
        assert r_prm is not None
        self.assertIn("kas_brain_analytics", r_prm["result"]["messages"][0]["content"]["text"])

    def test_frontend_knowledge_graph_dom_ids_and_sw_cache_integrity(self) -> None:
        static_dir = REPO_ROOT / "src" / "karius_academic_system" / "web" / "static"
        html = (static_dir / "index.html").read_text(encoding="utf-8")
        kg_js = (static_dir / "js" / "knowledge_graph.js").read_text(encoding="utf-8")
        sw_js = (static_dir / "sw.js").read_text(encoding="utf-8")

        html_ids = set(re.findall(r'\bid="([A-Za-z0-9_-]+)"', html))
        kg_ids = set(re.findall(r"""getElementById\(['"]([A-Za-z0-9_-]+)['"]\)""", kg_js))
        missing = sorted(kg_ids - html_ids)
        self.assertEqual(missing, [], f"Thiếu DOM ID trong index.html cho knowledge_graph.js: {missing}")
        self.assertIn("/static/js/knowledge_graph.js", sw_js)
        self.assertIn('data-tab="brain"', html)
        self.assertIn('id="tab-brain"', html)


if __name__ == "__main__":
    unittest.main()
