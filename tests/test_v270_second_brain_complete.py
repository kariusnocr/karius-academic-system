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
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from karius_academic_system import core as sc
from karius_academic_system.ai.bridge import _run_builtin_offline_agent
from karius_academic_system.ai.mcp_server import handle_mcp_jsonrpc
from karius_academic_system.ai.tools import execute_agent_tool, get_agent_tool_schemas
from karius_academic_system.cli.main import main as cli_main
from karius_academic_system.cli.terminal import KAS_SUBCOMMANDS, TerminalSession
from karius_academic_system.ops import indexer
from karius_academic_system.ops import second_brain_pro as sb_pro
from karius_academic_system.ops.knowledge_canvas import KnowledgeCanvasEngine
from karius_academic_system.ops.knowledge_graph import KnowledgeGraphEngine
from karius_academic_system.ops.spaced_repetition import (
    SpacedRepetitionEngine,
    extract_cards_from_markdown,
    fsrs_retrievability,
    fsrs_schedule,
    preview_intervals,
)
from karius_academic_system.store.academic_store import AcademicStore
from karius_academic_system.store.sqlite_store import SCHEMA_VERSION, StorageDB
from karius_academic_system.web import routes_v2
from karius_academic_system.web.app import create_app, start_embedded_server
from karius_academic_system.web.routes_brain_pro import build_brain_pro_routes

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
        from karius_academic_system.core.job_queue import reset_job_queue

        reset_job_queue()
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


class TestV270SpatialCanvas(_IsolatedV270Base):
    def test_canvas_crud_from_graph_and_json_canvas_roundtrip(self) -> None:
        with KnowledgeGraphEngine() as kg:
            kg.upsert_note(
                "Kant 1781",
                "Triết học phê phán tổng hợp tiên nghiệm. extends:: [[Hume 1748]] #triet-hoc",
                note_type="permanent",
            )
            kg.upsert_note(
                "Hume 1748",
                "Chủ nghĩa kinh nghiệm và vấn đề quy nạp. #triet-hoc",
                note_type="literature",
            )
            kg.upsert_note(
                "Popper 1934",
                "Tiêu chuẩn khả bác giải quyết quy nạp. contradicts:: [[Hume 1748]] #triet-hoc",
                note_type="permanent",
            )

        with KnowledgeCanvasEngine() as eng:
            # 1. Tạo thủ công & CRUD
            manual = eng.upsert_board(
                "Bảng Nháp Luận Án",
                description="Sắp xếp các trụ cột tri thức",
                nodes=[
                    {"id": "n1", "type": "text", "x": 0, "y": 0, "width": 260, "height": 130, "text": "Luận điểm A", "color": "5"},
                    {"id": "n2", "type": "text", "x": 340, "y": 40, "width": 260, "height": 130, "text": "Phản biện B", "color": "1"},
                ],
                edges=[{"id": "e1", "fromNode": "n1", "toNode": "n2", "label": "contradicts"}],
            )
            self.assertTrue(manual["canvas_id"].startswith("canvas_"))
            self.assertEqual(manual["node_count"], 2)
            self.assertEqual(manual["edge_count"], 1)

            fetched = eng.get_board(manual["canvas_id"])
            self.assertIsNotNone(fetched)
            assert fetched is not None
            self.assertEqual(fetched["title"], "Bảng Nháp Luận Án")

            # 2. Khởi tạo tự động từ Knowledge Graph
            from_graph = eng.create_board_from_graph("Bản Đồ Triết Học", tag="triet-hoc", max_nodes=12)
            self.assertTrue(from_graph["ok"])
            gb = from_graph["board"]
            self.assertGreaterEqual(gb["node_count"], 3)
            self.assertGreaterEqual(gb["edge_count"], 2)

            # 3. Xuất chuẩn Obsidian JSON Canvas 1.0
            exported = eng.export_json_canvas(gb["canvas_id"])
            self.assertTrue(exported["ok"])
            self.assertTrue(exported["filename"].endswith(".canvas"))
            jc = exported["json_canvas"]
            self.assertIn("nodes", jc)
            self.assertIn("edges", jc)
            self.assertGreaterEqual(len(jc["nodes"]), 3)
            for node in jc["nodes"]:
                for key in ("id", "type", "x", "y", "width", "height"):
                    self.assertIn(key, node)

            # 4. Nhập lại từ file `.canvas` (round-trip)
            canvas_file = self.base / "exported.canvas"
            canvas_file.write_text(json.dumps(jc, ensure_ascii=False, indent=2), encoding="utf-8")
            imported = eng.import_json_canvas(file_path=canvas_file, title="Bảng Nhập Lại")
            self.assertTrue(imported["ok"])
            self.assertEqual(imported["board"]["title"], "Bảng Nhập Lại")
            self.assertEqual(imported["board"]["node_count"], gb["node_count"])
            self.assertEqual(imported["board"]["edge_count"], gb["edge_count"])

            # 5. Xóa bảng
            self.assertTrue(eng.delete_board(manual["canvas_id"]))
            self.assertIsNone(eng.get_board(manual["canvas_id"]))


class TestV270SpacedRepetitionFSRS(_IsolatedV270Base):
    def test_fsrs_v45_scheduler_and_markdown_extraction(self) -> None:
        now = datetime(2026, 6, 1, 9, 0, 0, tzinfo=timezone.utc)
        base_card: Dict[str, Any] = {
            "state": "new",
            "stability": 0.0,
            "difficulty": 5.0,
            "reps": 0,
            "lapses": 0,
            "last_review_at": "",
        }
        previews = preview_intervals(base_card, now=now)
        self.assertEqual(set(previews.keys()), {1, 2, 3, 4})
        for r in (1, 2, 3, 4):
            self.assertIsInstance(previews[r], str)
            self.assertTrue(len(previews[r]) > 0)

        # Kiểm tra đơn điệu của khoảng cách ôn lại theo mức 1..4
        s1 = fsrs_schedule(base_card, 1, now=now)
        s2 = fsrs_schedule(base_card, 2, now=now)
        r_good = fsrs_schedule(base_card, 3, now=now)
        s4 = fsrs_schedule(base_card, 4, now=now)
        self.assertLessEqual(s1["scheduled_days"], s2["scheduled_days"])
        self.assertLessEqual(s2["scheduled_days"], r_good["scheduled_days"])
        self.assertLessEqual(r_good["scheduled_days"], s4["scheduled_days"])

        # Đánh giá Good → tăng ổn định & reps
        self.assertEqual(r_good["reps"], 1)
        self.assertEqual(r_good["lapses"], 0)
        self.assertEqual(r_good["state"], "review")
        self.assertGreater(r_good["stability"], 0.0)
        self.assertGreater(r_good["scheduled_days"], 0.0)

        # Kiểm tra retrievability giảm theo thời gian
        r0 = fsrs_retrievability(0.0, r_good["stability"])
        r10 = fsrs_retrievability(10.0, r_good["stability"])
        self.assertAlmostEqual(r0, 1.0, places=4)
        self.assertLess(r10, r0)

        # Đánh giá Again sau review → tăng lapses & chuyển relearning
        r_again = fsrs_schedule(r_good, 1, now=datetime(2026, 6, 5, 9, 0, 0, tzinfo=timezone.utc))
        self.assertEqual(r_again["lapses"], 1)
        self.assertEqual(r_again["state"], "relearning")

        # Trích thẻ từ Markdown (bỏ qua semantic wikilinks & code block)
        sample_md = """
supports:: [[Kant 1781]]
contradicts:: [[Hume 1748]]
extends:: [[Popper 1934]]

Phán đoán tổng hợp tiên nghiệm là gì? :: Là phán đoán vừa mở rộng tri thức vừa tất yếu phổ quát.

Q: Ai đề xuất tiêu chuẩn khả bác?
A: Karl Popper năm 1934.

Trong kiến trúc Transformer, {{c1::Self-Attention}} cho phép mô hình hóa quan hệ tầm xa.

Hume nêu ra ==vấn đề quy nạp== trong nhận thức luận kinh nghiệm.

```python
# Không được trích thẻ trong code block
foo :: bar
```
"""
        extracted = extract_cards_from_markdown("Triết Học Nhận Thức", sample_md)
        types = {c["card_type"] for c in extracted}
        self.assertIn("qa", types)
        self.assertIn("cloze", types)
        self.assertEqual(len(extracted), 4)
        fronts = " ".join(c["front_md"] for c in extracted)
        self.assertNotIn("supports", fronts)
        self.assertNotIn("contradicts", fronts)
        self.assertNotIn("foo", fronts)

    def test_sync_from_vault_review_stats_and_anki_tsv(self) -> None:
        with KnowledgeGraphEngine() as kg:
            kg.upsert_note(
                "Nhận Thức Luận",
                "Khả bác là gì? :: Khả năng một giả thuyết bị bác bỏ bằng thực nghiệm.\n"
                "Định lý {{c1::Bayes}} cập nhật xác suất hậu nghiệm. #triet-hoc",
                note_type="permanent",
            )

        # Thêm highlight trong StorageDB để kiểm tra sync cả annotations
        hume_uid = self.doc_uids["Hume_1748.txt"]
        with StorageDB() as db:
            db.upsert_annotation(
                hume_uid,
                locator="p.12",
                quote_text="David Hume chỉ ra rằng thói quen tâm lý là nền tảng của niềm tin nhân quả.",
                note_md="Điểm cốt lõi đánh thức Kant khỏi giấc ngủ giáo điều.",
            )

        with SpacedRepetitionEngine() as srs:
            first_sync = srs.sync_cards_from_vault(include_annotations=True)
            self.assertTrue(first_sync["ok"])
            self.assertGreaterEqual(first_sync["synced_from_notes"], 2)
            self.assertGreaterEqual(first_sync["synced_from_annotations"], 1)
            self.assertGreaterEqual(first_sync["total_synced"], 3)
            total_after_first = first_sync["stats"]["total_cards"]

            # Idempotent: chạy lần 2 không tạo trùng thẻ mới
            second_sync = srs.sync_cards_from_vault(include_annotations=True)
            self.assertEqual(second_sync["stats"]["total_cards"], total_after_first)

            due = srs.get_due_cards(limit=10)
            self.assertGreaterEqual(len(due), 3)
            self.assertIn("interval_previews", due[0])

            rev = srs.review_card(due[0]["card_id"], 3)
            self.assertTrue(rev["ok"])
            self.assertEqual(rev["rating"], 3)
            self.assertEqual(rev["card"]["reps"], 1)

            stats = srs.study_stats()
            self.assertTrue(stats["ok"])
            self.assertGreaterEqual(stats["total_cards"], 3)
            self.assertEqual(stats["reviewed_today"], 1)
            self.assertEqual(stats["retention_rate"], 100.0)
            self.assertGreaterEqual(stats["streak_days"], 1)

            tsv = srs.export_anki_tsv()
            self.assertIn("\t", tsv)
            self.assertIn("Khả bác", tsv)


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

        # 5. Built-in offline AI Agent (Knowledge Gap Audit + GraphRAG enrichment)
        ans_gaps, trace_gaps, _ = _run_builtin_offline_agent("Hãy kiểm toán lỗ hổng tri thức và cầu nối còn thiếu trong kho")
        self.assertIn("Kiểm toán Second Brain KAS", ans_gaps)
        self.assertTrue(any(t["tool"] == "kas_brain_gaps" for t in trace_gaps))

        ans_q, trace_q, _ = _run_builtin_offline_agent("Kant và Hume tranh luận gì về quan hệ nhân quả?")
        self.assertIn("Tổng hợp GraphRAG", ans_q)
        self.assertTrue(any(t["tool"] == "kas_brain_graphrag" for t in trace_q))


class TestV270ParityHttpCliMcpAndFrontend(_IsolatedV270Base):
    def test_route_parity_fastapi_and_stdlib(self) -> None:
        pro_routes = build_brain_pro_routes(routes_v2.Route)
        self.assertEqual(len(pro_routes), 23)

        app = create_app()
        fastapi_paths = {
            (m.upper(), r.path)
            for r in app.routes
            if hasattr(r, "methods") and hasattr(r, "path")
            for m in (r.methods or set())
        }
        for rt in pro_routes:
            self.assertIn(
                (rt.method.upper(), rt.fastapi_path),
                fastapi_paths,
                f"Thiếu tuyến FastAPI: {rt.method} {rt.template}",
            )
            sample_path = re.sub(r"\{[^}]+\}", "demo_id", rt.template)
            matched = routes_v2.match(rt.method, sample_path)
            self.assertIsNotNone(matched, f"stdlib-http không khớp: {rt.method} {sample_path}")
            assert matched is not None
            self.assertEqual(matched[0].template, rt.template)

    def test_live_http_api_v270_end_to_end(self) -> None:
        with KnowledgeGraphEngine() as kg:
            n1 = kg.upsert_note(
                "Lý Thuyết Thông Tin",
                "Entropy Shannon là gì? :: Độ bất định trung bình của nguồn tin.\n- [ ] Tính entropy nhị phân\n#khoa-hoc",
                note_type="fleeting",
            )
            kg.upsert_note("MOC Khoa Học", "- [[Lý Thuyết Thông Tin]] #khoa-hoc", note_type="moc")

        port = _free_port()
        _, stop_fn, engine = start_embedded_server("127.0.0.1", port, prefer_stdlib=True)
        self.assertEqual(engine, "stdlib-http")
        base = f"http://127.0.0.1:{port}"
        try:
            # Static asset check
            st, js_body = _http_req(f"{base}/static/js/second_brain_pro.js")
            self.assertEqual(st, 200)
            self.assertIn(b"initSecondBrainProUi", js_body)

            # Canvas from graph + export + import
            st, raw = _http_req(f"{base}/api/brain/canvases/from-graph", method="POST", body={"title": "Canvas HTTP"})
            self.assertEqual(st, 200)
            cid = json.loads(raw)["board"]["canvas_id"]

            st, raw = _http_req(f"{base}/api/brain/canvases/{cid}/export")
            self.assertEqual(st, 200)
            jc = json.loads(raw)["json_canvas"]

            st, raw = _http_req(
                f"{base}/api/brain/canvases/import",
                method="POST",
                body={"title": "Imported HTTP", "json_canvas": jc},
            )
            self.assertEqual(st, 200)
            self.assertTrue(json.loads(raw)["ok"])

            # FSRS sync + due + review + stats + tsv
            st, raw = _http_req(f"{base}/api/brain/cards/sync", method="POST", body={"include_annotations": True})
            self.assertEqual(st, 200)
            self.assertGreaterEqual(json.loads(raw)["total_synced"], 1)

            st, raw = _http_req(f"{base}/api/brain/cards/due")
            self.assertEqual(st, 200)
            card_id = json.loads(raw)["cards"][0]["card_id"]

            st, raw = _http_req(f"{base}/api/brain/cards/{card_id}/review", method="POST", body={"rating": 3})
            self.assertEqual(st, 200)
            self.assertTrue(json.loads(raw)["ok"])

            st, raw = _http_req(f"{base}/api/brain/cards/stats")
            self.assertEqual(st, 200)
            self.assertEqual(json.loads(raw)["reviewed_today"], 1)

            st, raw = _http_req(f"{base}/api/brain/cards/export-tsv")
            self.assertEqual(st, 200)
            self.assertIn("Entropy Shannon", json.loads(raw)["tsv"])

            # Dataview + Task toggle
            st, raw = _http_req(f"{base}/api/brain/dataview", method="POST", body={"query": "TASK\nWHERE done = false"})
            self.assertEqual(st, 200)
            t_row = json.loads(raw)["rows"][0]
            st, raw = _http_req(
                f"{base}/api/brain/tasks/toggle",
                method="POST",
                body={"note_id": t_row["note_id"], "line_no": t_row["line_no"]},
            )
            self.assertEqual(st, 200)
            self.assertTrue(json.loads(raw)["done"])

            # Live Transclusion
            st, raw = _http_req(f"{base}/api/brain/transclude", method="POST", body={"body_md": "![[Lý Thuyết Thông Tin]]"})
            self.assertEqual(st, 200)
            self.assertEqual(json.loads(raw)["count"], 1)

            # Inbox + Promote
            st, raw = _http_req(f"{base}/api/brain/inbox")
            self.assertEqual(st, 200)
            self.assertGreaterEqual(json.loads(raw)["fleeting_count"], 1)

            st, raw = _http_req(
                f"{base}/api/brain/inbox/promote",
                method="POST",
                body={"note_id": n1["note_id"], "target_type": "permanent", "moc_title": "MOC Khoa Học"},
            )
            self.assertEqual(st, 200)
            self.assertEqual(json.loads(raw)["note"]["note_type"], "permanent")

            # GraphRAG + Synthesize + Gaps
            st, raw = _http_req(f"{base}/api/brain/graphrag", method="POST", body={"query": "Entropy Shannon"})
            self.assertEqual(st, 200)
            self.assertGreaterEqual(len(json.loads(raw)["note_hits"]), 1)

            hume_uid = self.doc_uids["Hume_1748.txt"]
            st, raw = _http_req(f"{base}/api/brain/synthesize-doc", method="POST", body={"doc_uid": hume_uid, "save": True})
            self.assertEqual(st, 200)
            self.assertTrue(json.loads(raw)["ok"])

            st, raw = _http_req(f"{base}/api/brain/gaps")
            self.assertEqual(st, 200)
            self.assertIn("health_score", json.loads(raw))
        finally:
            stop_fn()

    def test_cli_terminal_mcp_and_frontend_integrity(self) -> None:
        with KnowledgeGraphEngine() as kg:
            kg.upsert_note(
                "Học Máy Cơ Bản",
                "Overfitting là gì? :: Mô hình học thuộc nhiễu tập huấn luyện. #ai",
                note_type="permanent",
            )

        # 1. CLI `kas brain canvas|cards|query|graphrag|gaps|synthesize`
        for cmd in (
            ["brain", "canvas", "from-graph", "--title", "CLI Canvas"],
            ["brain", "cards", "sync"],
            ["brain", "cards", "stats"],
            ["brain", "query", "TABLE note_type, tags\nFROM #ai"],
            ["brain", "graphrag", "Overfitting"],
            ["brain", "gaps", "--json"],
            ["brain", "synthesize", self.doc_uids["Popper_1934.txt"]],
        ):
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main(cmd)
            self.assertEqual(rc, 0, f"CLI thất bại với {cmd}: {buf.getvalue()}")
            self.assertTrue(buf.getvalue().strip())

        # 2. Terminal Emulator autocomplete & execution
        for sub in ("canvas", "cards", "query", "graphrag", "gaps", "synthesize"):
            self.assertIn(sub, KAS_SUBCOMMANDS["brain"])
        ts = TerminalSession("v27-test", mode="kas")
        out_gaps = ts.execute_sync("brain gaps")
        self.assertEqual(out_gaps["returncode"], 0)

        # 3. MCP 2026-07-28 (5 công cụ v2.7.0)
        v27_tools = {
            "kas_brain_graphrag",
            "kas_brain_dataview",
            "kas_brain_gaps",
            "kas_brain_cards_sync",
            "kas_brain_canvas_from_graph",
        }
        schema_names = {s["name"] for s in get_agent_tool_schemas()}
        self.assertTrue(v27_tools.issubset(schema_names))

        mcp_list = handle_mcp_jsonrpc({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
        assert mcp_list is not None
        mcp_names = {t["name"] for t in mcp_list["result"]["tools"]}
        self.assertTrue(v27_tools.issubset(mcp_names))

        for tname, targs in (
            ("kas_brain_graphrag", {"query": "Overfitting"}),
            ("kas_brain_dataview", {"query": "TABLE note_type\nFROM #ai"}),
            ("kas_brain_gaps", {}),
            ("kas_brain_cards_sync", {"include_annotations": True}),
            ("kas_brain_canvas_from_graph", {"title": "MCP Canvas"}),
        ):
            res = execute_agent_tool(tname, targs)
            self.assertTrue(res.get("ok"), f"Tool {tname} lỗi: {res}")
            rpc = handle_mcp_jsonrpc(
                {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": tname, "arguments": targs}}
            )
            assert rpc is not None
            self.assertNotIn("error", rpc)
            self.assertFalse(rpc["result"].get("isError"))

        # 4. Toàn vẹn DOM ID, Service Worker & CSS
        static_dir = REPO_ROOT / "src" / "karius_academic_system" / "web" / "static"
        html = (static_dir / "index.html").read_text(encoding="utf-8")
        js = (static_dir / "js" / "second_brain_pro.js").read_text(encoding="utf-8")
        sw = (static_dir / "sw.js").read_text(encoding="utf-8")
        css = (static_dir / "styles.css").read_text(encoding="utf-8")

        ids_in_html = set(re.findall(r'\bid="([^"]+)"', html))
        ids_used_in_js = set(re.findall(r"getElementById\(['\"]([^'\"]+)['\"]\)", js))
        missing = ids_used_in_js - ids_in_html
        self.assertEqual(missing, set(), f"Thiếu DOM ID trong index.html cho second_brain_pro.js: {missing}")
        self.assertIn("/static/js/second_brain_pro.js", sw)
        for forbidden_hex in ("#6366f1", "#8b5cf6", "#a855f7", "#4f46e5"):
            self.assertNotIn(forbidden_hex, css.lower())


if __name__ == "__main__":
    unittest.main()
