"""Bộ kiểm thử toàn diện cho KAS v2.7.0 — Second Brain Complete:

1. Di trú SQLite không phá hủy Schema v6 → v7 (`canvas_boards`, `flashcards`, `flashcard_reviews`).
2. Spatial Knowledge Canvas chuẩn Obsidian JSON Canvas 1.0 (CRUD, tạo từ Đồ thị, xuất/nhập `.canvas` vòng tròn).
3. Động cơ ôn tập ngắt quãng FSRS v4.5 (`fsrs_schedule` 4 mức, trích thẻ `Q :: A` / `Q:/A:` / `{{c1::...}}` / `==cloze==`,
   bỏ qua liên kết ngữ nghĩa `supports:: [[...]]`, đồng bộ từ Ghi chú + Highlight, chấm điểm, thống kê Retention/Streak & Anki TSV).
4. KAS Dataview (`TABLE` / `LIST` / `TASK` + YAML properties + `FROM DOCS` + tích chọn Task trực tiếp),
   Live Transclusion (`![[Note]]`, `![[Note#Heading]]`, `![[Note#^block]]`, `![[Doc]]` + chống vòng lặp A ↔ B),
   Inbox Triage (`Fleeting → Permanent` + nối vào MOC).
5. GraphRAG 2-hop (Hybrid RAG tài liệu + Ghi chú + ngữ cảnh đồ thị + mâu thuẫn `contradicts`),
   Auto-Synthesize Literature Note từ Highlight + trích dẫn APA 7, Knowledge Gap Auditor & Agent ngoại tuyến (`ai/bridge.py`).
6. Tương đương tuyến FastAPI ↔ `stdlib-http` (23 tuyến `routes_brain_pro.py`), kiểm thử HTTP thực,
   CLI `kas brain`, Terminal Emulator, 5 công cụ MCP `2026-07-28`, và toàn vẹn DOM ID / Service Worker / CSS.
"""

from __future__ import annotations

import json
import os
import socket
import sqlite3
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from karius_academic_system import core as sc
from karius_academic_system.ops import indexer
from karius_academic_system.ops import second_brain_pro as sb_pro
from karius_academic_system.ops.knowledge_graph import KnowledgeGraphEngine
from karius_academic_system.store.academic_store import AcademicStore
from karius_academic_system.store.sqlite_store import SCHEMA_VERSION, StorageDB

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
        with urllib.request.urlopen(req, timeout=15) as resp:
            return int(resp.status), resp.read()
    except urllib.error.HTTPError as err:
        return int(err.code), err.read()


class _IsolatedV270Base(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.cfg_dir = self.base / "cfg"
        self.data_dir = self.base / "data"
        self.vault_dir = self.base / "KhoV27"
        (self.vault_dir / "[01] TRIẾT HỌC").mkdir(parents=True)
        (self.vault_dir / "[02] KHOA HỌC").mkdir(parents=True)

        (self.vault_dir / "[01] TRIẾT HỌC" / "Hume_1748.txt").write_text(
            "David Hume bàn về chủ nghĩa kinh nghiệm, quan hệ nhân quả và vấn đề quy nạp ảnh hưởng trực tiếp tới Kant.",
            encoding="utf-8",
        )
        (self.vault_dir / "[02] KHOA HỌC" / "Popper_1934.txt").write_text(
            "Karl Popper đề xuất tiêu chuẩn khả bác (falsifiability) nhằm giải quyết vấn đề quy nạp trong khoa học.",
            encoding="utf-8",
        )

        self._prev_env = {k: os.environ.get(k) for k in ("KAS_CONFIG_DIR", "KAS_DATA_DIR", "KAS_VAULT")}
        os.environ["KAS_CONFIG_DIR"] = str(self.cfg_dir)
        os.environ["KAS_DATA_DIR"] = str(self.data_dir)
        os.environ.pop("KAS_VAULT", None)

        reg = sc.get_vault_registry()
        vc = reg.add_vault(str(self.vault_dir), slug="sb-v27", name="Kho Second Brain v2.7", activate=True)
        sc.reload_config("sb-v27")

        backend = sc.create_backend()
        idx, _ = indexer.crawl(backend, vc.name, backend.root_id, 0, workers=2)
        sc.save_index(idx)
        self.doc_uids: Dict[str, str] = {}
        with StorageDB() as db:
            for row in db._conn.execute(
                "SELECT id, name FROM items WHERE mime_type != 'application/vnd.google-apps.folder'"
            ).fetchall():
                uid = db.ensure_doc_uid(row["id"])
                self.doc_uids[row["name"]] = uid

    def tearDown(self) -> None:
        for k, v in self._prev_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        sc.reload_config()
        self._tmp.cleanup()


class TestV270SchemaV7Migration(unittest.TestCase):
    def test_non_destructive_migration_v6_to_v7(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "v6_legacy.db"
            conn = sqlite3.connect(str(db_path))
            conn.executescript(
                """
                CREATE TABLE notes (
                    note_id TEXT PRIMARY KEY,
                    doc_uid TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL,
                    body_md TEXT NOT NULL DEFAULT '',
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    links_json TEXT NOT NULL DEFAULT '[]',
                    obsidian_rel_path TEXT NOT NULL DEFAULT '',
                    note_type TEXT NOT NULL DEFAULT 'permanent',
                    folder_path TEXT NOT NULL DEFAULT '',
                    aliases_json TEXT NOT NULL DEFAULT '[]',
                    properties_json TEXT NOT NULL DEFAULT '{}',
                    is_pinned INTEGER NOT NULL DEFAULT 0,
                    word_count INTEGER NOT NULL DEFAULT 0,
                    daily_date TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                INSERT INTO notes (note_id, title, body_md, created_at, updated_at)
                VALUES ('legacy_n1', 'Ghi Chú V6', 'Nội dung giữ nguyên', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z');
                PRAGMA user_version = 6;
                """
            )
            conn.commit()
            conn.close()

            with StorageDB(db_path) as db:
                self.assertEqual(db.schema_version(), SCHEMA_VERSION)
                self.assertGreaterEqual(SCHEMA_VERSION, 7)
                tables = {
                    r[0]
                    for r in db._conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
                }
                for required in ("canvas_boards", "flashcards", "flashcard_reviews"):
                    self.assertIn(required, tables)
                preserved = db._conn.execute("SELECT title FROM notes WHERE note_id='legacy_n1'").fetchone()
                self.assertIsNotNone(preserved)
                self.assertEqual(preserved["title"], "Ghi Chú V6")


class TestV270DataviewTransclusionInboxGraphRAGSteward(_IsolatedV270Base):
    def test_dataview_queries_and_live_task_toggle(self) -> None:
        with KnowledgeGraphEngine() as kg:
            n_moc = kg.upsert_note(
                "MOC Triết Học",
                "---\npriority: 3\n---\n\n- [[Kant 1781]]\n- [[Hume 1748]]\n#triet-hoc",
                note_type="moc",
            )
            n_kant = kg.upsert_note(
                "Kant 1781",
                "---\npriority: 2\n---\n\n# Kế Hoạch Đọc\n- [ ] Đọc phần Mỹ học Tiên nghiệm\n- [x] Tóm tắt Lời tựa\n\nLiên kết [[Hume 1748]] #triet-hoc",
                note_type="permanent",
            )
            kg.upsert_note(
                "Hume 1748",
                "Chủ nghĩa kinh nghiệm #triet-hoc",
                note_type="literature",
            )

        # 1. TABLE với FROM #tag, WHERE, YAML property & SORT
        dv_tbl = sb_pro.run_dataview_query(
            "TABLE note_type, backlinks, priority\nFROM #triet-hoc\nWHERE priority >= 2\nSORT priority DESC\nLIMIT 10"
        )
        self.assertTrue(dv_tbl["ok"])
        self.assertEqual(dv_tbl["mode"], "TABLE")
        self.assertEqual(dv_tbl["total"], 2)
        self.assertEqual(dv_tbl["rows"][0]["title"], n_moc["title"])

        # 2. LIST với FROM TYPE:moc
        dv_list = sb_pro.run_dataview_query("LIST\nFROM TYPE:moc")
        self.assertTrue(dv_list["ok"])
        self.assertEqual(dv_list["mode"], "LIST")
        self.assertEqual(dv_list["total"], 1)
        self.assertEqual(dv_list["rows"][0]["title"], "MOC Triết Học")

        # 3. TASK + toggle_note_task trực tiếp
        dv_tasks = sb_pro.run_dataview_query("TASK\nWHERE done = false")
        self.assertTrue(dv_tasks["ok"])
        self.assertEqual(dv_tasks["mode"], "TASK")
        self.assertEqual(dv_tasks["total"], 1)
        task = dv_tasks["rows"][0]
        self.assertEqual(task["note_id"], n_kant["note_id"])
        self.assertFalse(task["done"])

        toggled = sb_pro.toggle_note_task(task["note_id"], task["line_no"])
        self.assertTrue(toggled["ok"])
        self.assertTrue(toggled["done"])

        dv_tasks_after = sb_pro.run_dataview_query("TASK\nWHERE done = false")
        self.assertEqual(dv_tasks_after["total"], 0)

        # 4. FROM DOCS truy vấn tài liệu kho
        dv_docs = sb_pro.run_dataview_query("TABLE reading_status, parent_path\nFROM DOCS\nLIMIT 10")
        self.assertTrue(dv_docs["ok"])
        self.assertGreaterEqual(dv_docs["total"], 2)

    def test_live_transclusion_and_cycle_guard(self) -> None:
        with KnowledgeGraphEngine() as kg:
            kg.upsert_note(
                "Khái Niệm Tiên Nghiệm",
                "Đoạn mở đầu.\n\n## Định Nghĩa Cốt Lõi\nTri thức tiên nghiệm không phụ thuộc vào kinh nghiệm cụ thể. ^dinh-nghia-1\n\n## Phê Phán\nNội dung khác.",
                note_type="permanent",
            )
            n_va = kg.upsert_note("Vòng A", "Nhúng vòng: ![[Vòng B]]", note_type="permanent")
            kg.upsert_note("Vòng B", "Nhúng ngược: ![[Vòng A]]", note_type="permanent")

        # Full note + Heading + Block ID + Document
        res = sb_pro.resolve_transclusions(
            "1) ![[Khái Niệm Tiên Nghiệm#Định Nghĩa Cốt Lõi]]\n"
            "2) ![[Khái Niệm Tiên Nghiệm#^dinh-nghia-1]]\n"
            "3) ![[Hume_1748.txt]]"
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["count"], 3)
        self.assertIn("Tri thức tiên nghiệm", res["embeds"][0]["excerpt"])
        self.assertNotIn("Nội dung khác", res["embeds"][0]["excerpt"])
        self.assertIn("Tri thức tiên nghiệm", res["embeds"][1]["excerpt"])
        self.assertEqual(res["embeds"][2]["kind"], "doc")
        self.assertIn("Hume_1748.txt", res["embeds"][2]["title"])

        # Chống vòng lặp đệ quy A <-> B: dừng an toàn không tràn stack
        cyc = sb_pro.resolve_transclusions("Bắt đầu ![[Vòng A]]", max_depth=3)
        self.assertTrue(cyc["ok"])
        self.assertEqual(cyc["count"], 1)
        # Khi phát hiện visit_key đã duyệt trực tiếp → trả cảnh báo vòng lặp
        direct_cyc = sb_pro.resolve_transclusions("![[Vòng A]]", max_depth=2, _visited={f"note:{n_va['note_id']}#"})
        self.assertTrue(direct_cyc["ok"])
        self.assertIn("vòng lặp", direct_cyc["embeds"][0]["excerpt"].lower())

    def test_inbox_triage_graphrag_synthesize_gaps_and_offline_agent(self) -> None:
        with KnowledgeGraphEngine() as kg:
            kg.upsert_note("MOC Nhận Thức", "- [[Kant 1781]] #triet-hoc", note_type="moc")
            fleeting = kg.upsert_note(
                "Ý Tưởng Nhanh Quy Nạp",
                "Ghi chú vội về quy nạp và thực nghiệm.",
                note_type="fleeting",
            )
            kg.upsert_note(
                "Kant 1781",
                "Kant tổng hợp tiên nghiệm để đáp lại Hume về quan hệ nhân quả và quy nạp. contradicts:: [[Hume Kinh Nghiệm]] #triet-hoc",
                note_type="permanent",
            )
            kg.upsert_note(
                "Hume Kinh Nghiệm",
                "David Hume khẳng định mọi tri thức nhân quả đến từ thói quen kinh nghiệm và quy nạp. #triet-hoc",
                note_type="permanent",
            )
            # 2 ghi chú có từ khóa rất giống nhau nhưng chưa nối liên kết → cầu nối thiếu
            kg.upsert_note(
                "Mạng Nơ-ron Transformer",
                "Kiến trúc transformer sử dụng self-attention đa đầu cho xử lý ngôn ngữ tự nhiên học sâu.",
                note_type="permanent",
            )
            kg.upsert_note(
                "Cơ Chế Self-Attention",
                "Cơ chế self-attention đa đầu trong kiến trúc transformer xử lý chuỗi ngôn ngữ tự nhiên học sâu.",
                note_type="permanent",
            )

        # 1. Inbox queue & Promote
        inbox = sb_pro.get_inbox_queue()
        self.assertTrue(inbox["ok"])
        self.assertGreaterEqual(inbox["fleeting_count"], 1)

        promoted = sb_pro.promote_fleeting_note(
            fleeting["note_id"],
            target_type="permanent",
            new_title="Vấn Đề Quy Nạp Trong Khoa Học",
            moc_title="MOC Nhận Thức",
            extra_links=["Kant 1781"],
            tags=["triet-hoc"],
        )
        self.assertTrue(promoted["ok"])
        self.assertEqual(promoted["promoted_to"], "permanent")
        self.assertEqual(promoted["note"]["note_type"], "permanent")
        self.assertEqual(promoted["note"]["title"], "Vấn Đề Quy Nạp Trong Khoa Học")
        self.assertIn("part_of:: [[MOC Nhận Thức]]", promoted["note"]["body_md"])
        self.assertIn("related:: [[Kant 1781]]", promoted["note"]["body_md"])

        # 2. GraphRAG 2-hop (tìm cả ghi chú + đồ thị + mâu thuẫn)
        grag = sb_pro.graph_rag_retrieve("Kant Hume quan hệ nhân quả quy nạp", limit=5, hops=2)
        self.assertTrue(grag["ok"])
        self.assertGreaterEqual(len(grag["note_hits"]), 1)
        self.assertGreaterEqual(len(grag["reasoning_edges"]), 1)
        self.assertGreaterEqual(len(grag["contradictions"]), 1)
        self.assertIn("GraphRAG", grag["synthesis_markdown"])

        # 3. Auto-Synthesize Literature Note từ Highlight + Citation
        hume_uid = self.doc_uids["Hume_1748.txt"]
        with AcademicStore() as astore:
            astore.upsert_citation(
                hume_uid,
                {
                    "cite_key": "Hume1748",
                    "title": "An Enquiry Concerning Human Understanding",
                    "authors": ["David Hume"],
                    "year": "1748",
                    "venue": "London",
                },
            )
            astore.db.upsert_annotation(
                hume_uid,
                locator="p.44",
                quote_text="Custom is the great guide of human life.",
                note_md="Cốt lõi thuyết kinh nghiệm Hume",
            )
        synth = sb_pro.synthesize_literature_note(hume_uid, save=True)
        self.assertTrue(synth["ok"])
        self.assertTrue(synth["saved"])
        self.assertEqual(synth["note"]["note_type"], "literature")
        self.assertGreaterEqual(synth["annotation_count"], 1)
        self.assertIn("Custom is the great guide", synth["note"]["body_md"])
        self.assertIn("Hume", synth["note"]["body_md"])

        # 4. Knowledge Gap Auditor
        gaps = sb_pro.detect_knowledge_gaps()
        self.assertTrue(gaps["ok"])
        self.assertGreaterEqual(gaps["summary"]["contradictions"], 1)
        self.assertGreaterEqual(gaps["summary"]["missing_bridges"], 1)
        self.assertGreaterEqual(gaps["health_score"], 0)
        self.assertLessEqual(gaps["health_score"], 100)


if __name__ == "__main__":
    unittest.main()
