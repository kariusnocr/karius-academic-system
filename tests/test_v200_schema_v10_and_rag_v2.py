"""Bộ kiểm thử toàn diện cho KAS v2.0.0 — ADR-021 (SQLite WAL Schema v10 & Hybrid RAG v2).

Kiểm chứng:
1. Di trú nguyên tử SQLite WAL `v9 -> v10`: tự động tạo `<db_path>.v9.bak` trước khi chạy DDL,
   bảo toàn 100% dữ liệu v9 (kể cả thẻ `document_tags` v4), xác minh `PRAGMA integrity_check == ok`,
   và đảm bảo idempotent khi mở lại nhiều lần.
2. Kho truy xuất Schema v10 trên `StorageDB`:
   - `media_segments` (`upsert_media_segments`, `get_media_segments`, `search_media_segments`)
   - `document_tags` v10 + tương thích ngược 100% với `AcademicStore` v4 (`set_document_tags`, `get_document_tags`, `find_files_by_tags`)
   - `embedding_spaces` & `chunk_vectors_v2` đa không gian song song (`local_vi_nfc:256` & `ollama:bge-m3:1024`)
3. Hybrid RAG v2 (`src/karius_academic_system/ai/rag.py`):
   - `split_structure_aware_chunks` (Markdown H1–H4, bảng, LaTeX `$$...$$`, mốc cảnh `[HH:MM:SS]`, fallback văn bản thuần)
   - Lập chỉ mục gia tăng theo `chunk_sha256` (bỏ qua phân đoạn không đổi, tái dùng BLOB, đa không gian không xoá nhau)
   - Lọc Tag-Only (`tags`, `exclude_tags`), lọc `source_kinds`, và trích dẫn `[HH:MM:SS]` cho `media_segments` & phân đoạn có mốc thời gian
   - 2-Stage Reranker (xác định tiếng Việt + khớp cụm từ + gia trọng Knowledge Graph + Ollama `bge-reranker-v2-m3` hook + Plugin reranker hook)
4. Bộ kiểm chuẩn `benchmarks/rag_scale_bench.py` (tương thích CLI + đánh giá tiếng Việt có dấu/không dấu `MRR@10`, `nDCG@10`, `Recall@10`, `p50`/`p95`).
"""

from __future__ import annotations

import importlib.util
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from karius_academic_system import core as sc  # noqa: F401
from karius_academic_system.ai import rag
from karius_academic_system.ops.knowledge_graph import KnowledgeGraphEngine
from karius_academic_system.store.academic_store import AcademicStore
from karius_academic_system.store.schema_v1_v9 import (
    _CHUNKS_FTS5_SQL,
    _FTS5_SCHEMA_SQL,
    _NOTES_FTS5_SQL,
    _SCHEMA_SQL,
    _SCHEMA_V2_SQL,
    _SCHEMA_V3_SQL,
    _SCHEMA_V4_SQL,
    _SCHEMA_V5_SQL,
    _SCHEMA_V6_SQL,
    _SCHEMA_V7_SQL,
    _SCHEMA_V8_SQL,
    _SCHEMA_V9_SQL,
)
from karius_academic_system.store.sqlite_store import SCHEMA_VERSION, StorageDB

REPO_ROOT = Path(__file__).resolve().parents[1]


def _create_genuine_v9_database(db_path: Path) -> None:
    """Tạo một tệp SQLite thực ở đúng Schema v9 với dữ liệu học thuật & thẻ v4 trước khi nâng cấp lên v10."""
    conn = sqlite3.connect(str(db_path))
    try:
        for script in (
            _SCHEMA_SQL,
            _FTS5_SCHEMA_SQL,
            _SCHEMA_V2_SQL,
            _SCHEMA_V3_SQL,
            _SCHEMA_V4_SQL,
            _SCHEMA_V5_SQL,
            _SCHEMA_V6_SQL,
            _SCHEMA_V7_SQL,
            _SCHEMA_V8_SQL,
            _SCHEMA_V9_SQL,
            _CHUNKS_FTS5_SQL,
            _NOTES_FTS5_SQL,
        ):
            conn.executescript(script)
        conn.execute("INSERT INTO folders(path, id, depth, name) VALUES ('Kho', 'root', 0, 'Kho')")
        conn.execute(
            "INSERT INTO items(id, parent_path, name, name_ascii, mime_type, size, modified_time) "
            "VALUES ('it_v9', 'Kho', 'GiaoTrinh.pdf', 'giaotrinh.pdf', 'application/pdf', 1024, '2026-12-01T00:00:00Z')"
        )
        conn.execute(
            "INSERT INTO documents(doc_uid, item_id, size, modified_time, sha256, content_status, chunk_count, created_at, updated_at) "
            "VALUES ('uid_v9_001', 'it_v9', 1024, '2026-12-01T00:00:00Z', 'abc', 'ok', 1, '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')"
        )
        conn.execute(
            "INSERT INTO doc_chunks(item_id, doc_uid, chunk_index, page_no, heading, text_content, text_ascii, locator, updated_at) "
            "VALUES ('it_v9', 'uid_v9_001', 0, 1, 'Chương 1', 'Nội dung giáo trình v9 được bảo toàn nguyên vẹn.', 'noi dung giao trinh v9 duoc bao toan nguyen ven.', 'page:1', '2026-12-01T00:00:00Z')"
        )
        conn.execute(
            "INSERT INTO tags(tag_id, name, color, parent_tag, created_at) VALUES (1, 'hoc-thuat/toan', '#6366f1', 'hoc-thuat', '2026-12-01T00:00:00Z')"
        )
        conn.execute(
            "INSERT INTO document_tags(doc_uid, tag_id, created_at) VALUES ('uid_v9_001', 1, '2026-12-01T00:00:00Z')"
        )
        conn.execute("PRAGMA user_version = 9")
        conn.commit()
    finally:
        conn.close()


class TestSchemaV10MigrationAndRepositories(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="kas_v10_store_")
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_v9_to_v10_atomic_migration_creates_backup_and_preserves_data(self) -> None:
        db_file = self.root / "kas.db"
        bak_file = self.root / "kas.db.v9.bak"
        _create_genuine_v9_database(db_file)
        self.assertFalse(bak_file.exists())

        with StorageDB(db_file) as db:
            self.assertEqual(SCHEMA_VERSION, 10)
            self.assertEqual(db.schema_version(), 10)
            self.assertTrue(bak_file.is_file(), "Bắt buộc tạo tệp sao lưu `kas.db.v9.bak` trước khi nâng cấp v9 -> v10")

            # Xác minh bản sao lưu `.v9.bak` vẫn ở đúng phiên bản 9 và nguyên vẹn
            bak_conn = sqlite3.connect(str(bak_file))
            try:
                self.assertEqual(int(bak_conn.execute("PRAGMA user_version").fetchone()[0]), 9)
                self.assertEqual(bak_conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            finally:
                bak_conn.close()

            # Xác minh đầy đủ bảng v10 & chỉ mục
            tables = {
                r[0]
                for r in db._conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            self.assertTrue({"media_segments", "document_tags", "embedding_spaces", "chunk_vectors_v2"}.issubset(tables))
            self.assertEqual(db._conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")

            # Xác minh dữ liệu cũ v9 & thẻ v4 được bảo toàn nguyên vẹn cả trên AcademicStore lẫn StorageDB v10
            astore = AcademicStore(db)
            v4_tags = astore.get_document_tags("uid_v9_001")
            self.assertEqual([t["name"] for t in v4_tags], ["hoc-thuat/toan"])

            v10_tags = db.get_document_tags("it_v9")
            self.assertIn("hoc-thuat/toan", [t["tag"] for t in v10_tags])

            # Ghi thêm thẻ mới từ cả AcademicStore (v4) và StorageDB (v10) mà không xung đột
            astore.set_document_tags("it_v9", ["on-thi"])
            db.set_document_tags("it_v9", ["ai_verified", {"tag": "mature_fiction", "source": "classifier", "confidence": 0.92}])

            all_v10 = db.get_document_tags("it_v9")
            tag_names = {t["tag"] for t in all_v10}
            self.assertTrue({"hoc-thuat/toan", "on-thi", "ai_verified", "mature_fiction"}.issubset(tag_names))

            all_v4 = {t["name"] for t in astore.get_document_tags("it_v9")}
            self.assertEqual(all_v4, {"hoc-thuat/toan", "on-thi"})

        # Mở lại lần 2: idempotent và không ghi đè bản backup v9 hiện hữu
        bak_mtime_before = bak_file.stat().st_mtime_ns
        with StorageDB(db_file) as db2:
            self.assertEqual(db2.schema_version(), 10)
            self.assertEqual(bak_file.stat().st_mtime_ns, bak_mtime_before)

    def test_media_segments_tags_and_multi_space_vector_repositories(self) -> None:
        db_file = self.root / "kas_repos.db"
        with StorageDB(db_file) as db:
            with db._lock:
                db._conn.execute(
                    "INSERT INTO items(id, parent_path, name, name_ascii, mime_type, size, modified_time) "
                    "VALUES ('vid_1', 'BaiGiang', 'GiaiTich_Bai1.mp4', 'giaitich_bai1.mp4', 'video/mp4', 99000, '2026-12-27T00:00:00Z')"
                )
                db._conn.commit()

            # 1. Media Segments CRUD + Search
            up = db.upsert_media_segments(
                "vid_1",
                [
                    {
                        "segment_idx": 0,
                        "start_sec": 0.0,
                        "end_sec": 45.0,
                        "transcript": "Giới thiệu đạo hàm riêng và định lý Schwarz trong giải tích nhiều biến.",
                        "visual_summary": "Bảng đen trình bày công thức đạo hàm cấp hai.",
                        "anatomy": {"scene_type": "lecture", "has_equations": True},
                        "keyframe_relpath": "keyframes/vid_1_000.jpg",
                    },
                    {
                        "segment_idx": 1,
                        "start_sec": 75.0,
                        "end_sec": 130.0,
                        "transcript": "Ứng dụng tích phân bội trong tính thể tích khối cầu.",
                        "visual_summary": "Hình vẽ 3D hệ tọa độ cầu.",
                        "anatomy": {"scene_type": "diagram", "objects": ["sphere"]},
                        "keyframe_relpath": "keyframes/vid_1_001.jpg",
                    },
                ],
            )
            self.assertTrue(up["ok"])
            self.assertEqual(up["count"], 2)

            segs = db.get_media_segments("vid_1")
            self.assertEqual(len(segs), 2)
            self.assertEqual(segs[1]["timestamp_label"], "[00:01:15]")
            self.assertEqual(segs[1]["anatomy"]["scene_type"], "diagram")

            window = db.get_media_segments("vid_1", start_sec=70.0, end_sec=140.0)
            self.assertEqual(len(window), 1)
            self.assertEqual(window[0]["segment_idx"], 1)

            hits_vi = db.search_media_segments("đạo hàm riêng Schwarz")
            self.assertEqual(len(hits_vi), 1)
            self.assertEqual(hits_vi[0]["segment_idx"], 0)

            hits_ascii = db.search_media_segments("tich phan boi the tich")
            self.assertGreaterEqual(len(hits_ascii), 1)
            self.assertEqual(hits_ascii[0]["segment_idx"], 1)
            self.assertEqual(hits_ascii[0]["timestamp_label"], "[00:01:15]")

            # 2. Document Tags v10 + `find_files_by_tags`
            db.set_document_tags("vid_1", ["toan-hoc/giai-tich", "video-lecture"], source="auto", confidence=0.95)
            db.set_document_tags("vid_1", ["verified"], source="user", confidence=1.0)
            db.set_document_tags("doc_2", ["toan-hoc/dai-so", "explicit_adult"], source="auto", confidence=0.88)

            self.assertEqual(db.find_files_by_tags(["toan-hoc"]), ["doc_2", "vid_1"])
            self.assertEqual(db.find_files_by_tags(["toan-hoc"], exclude_tags=["explicit_adult"]), ["vid_1"])
            self.assertEqual(db.find_files_by_tags(["video-lecture", "verified"], match_all=True), ["vid_1"])
            self.assertEqual(db.find_files_by_tags(["verified"], source="user"), ["vid_1"])

            # 3. Embedding Spaces & Multi-Space Vectors (`chunk_vectors_v2`)
            s1 = db.register_embedding_space(
                "local_vi_nfc:256",
                provider="local_tfidf",
                model="local_vi_nfc:256",
                dim=256,
                active=True,
            )
            s2 = db.register_embedding_space(
                "ollama:bge-m3:1024",
                provider="ollama",
                model="ollama:bge-m3",
                dim=1024,
                active=False,
            )
            self.assertTrue(s1["active"])
            self.assertFalse(s2["active"])
            self.assertEqual(db.get_active_embedding_space()["space_id"], "local_vi_nfc:256")
            self.assertEqual(len(db.list_embedding_spaces()), 2)

            db.upsert_doc_chunks("vid_1", "Đoạn nội dung kiểm thử đa không gian vector.")
            cid = int(db.get_doc_chunks("vid_1")[0]["chunk_id"])

            v_local = rag.pack_vector([0.5] * 256)
            v_bge = rag.pack_vector([0.25] * 1024)
            self.assertTrue(db.upsert_chunk_vector_for_space(cid, "local_vi_nfc:256", v_local, dim=256, chunk_sha256="sha1"))
            self.assertTrue(db.upsert_chunk_vector_for_space(cid, "ollama:bge-m3:1024", v_bge, dim=1024, chunk_sha256="sha1"))

            # Cả 2 không gian cùng tồn tại độc lập mà không ghi đè nhau
            vecs_local = db.get_chunk_vectors_for_space("local_vi_nfc:256")
            vecs_bge = db.get_chunk_vectors_for_space("ollama:bge-m3:1024")
            self.assertEqual(len(vecs_local), 1)
            self.assertEqual(vecs_local[0]["dim"], 256)
            self.assertEqual(len(vecs_bge), 1)
            self.assertEqual(vecs_bge[0]["dim"], 1024)


class TestHybridRagV2Features(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="kas_rag_v2_")
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_structure_aware_chunking_headings_tables_latex_scenes_and_fallback(self) -> None:
        # 1. Markdown có H1–H4, bảng, khối công thức LaTeX `$$...$$`, và mốc cảnh `[HH:MM:SS]`
        structured_md = (
            "# Chương 1: Cơ Học Lượng Tử\n\n"
            "## 1.1 Phương trình sóng\n\n"
            "$$\n"
            "i\\hbar \\frac{\\partial}{\\partial t} \\Psi(r, t) = \\hat{H} \\Psi(r, t)\n"
            "$$\n\n"
            "### Bảng hằng số vật lý\n\n"
            "| Ký hiệu | Tên gọi | Giá trị |\n"
            "| --- | --- | --- |\n"
            "| h | Hằng số Planck | 6.626e-34 |\n"
            "| c | Tốc độ ánh sáng | 2.998e8 |\n\n"
            "[00:02:15] Giảng viên giải thích ý nghĩa xác suất của hàm sóng.\n\n"
            "[00:05:40] Minh họa thí nghiệm khe đôi Young.\n"
        )
        chunks = rag.split_structure_aware_chunks(structured_md, source_ext="md", target=280)
        self.assertGreaterEqual(len(chunks), 4)

        # Kiểm tra khối LaTeX nguyên vẹn (không bị cắt giữa cặp `$$`)
        math_chunks = [c for c in chunks if "\\Psi(r, t)" in c[2]]
        self.assertEqual(len(math_chunks), 1)
        self.assertEqual(math_chunks[0][2].count("$$"), 2)
        self.assertIn("Chương 1: Cơ Học Lượng Tử", math_chunks[0][1])

        # Kiểm tra bảng Markdown nguyên vẹn (giữ đủ tiêu đề + dòng ngăn cách + 2 dòng dữ liệu)
        table_chunks = [c for c in chunks if "Hằng số Planck" in c[2]]
        self.assertEqual(len(table_chunks), 1)
        self.assertIn("| --- | --- | --- |", table_chunks[0][2])
        self.assertIn("Tốc độ ánh sáng", table_chunks[0][2])

        # Kiểm tra mốc cảnh `[HH:MM:SS]` tách riêng và có `locator` chuẩn `time:HH:MM:SS`
        scene_locators = [c[3] for c in chunks if c[3].startswith("time:")]
        self.assertIn("time:00:02:15", scene_locators)
        self.assertIn("time:00:05:40", scene_locators)

        # 2. Văn bản thuần không chứa cấu trúc -> fallback sạch về `split_text_chunks`
        plain = "Đoạn văn bản thuần thứ nhất về kiến trúc lưu trữ.\n\nĐoạn văn bản thuần thứ hai không có bảng hay công thức."
        plain_chunks = rag.split_structure_aware_chunks(plain, source_ext="txt")
        self.assertEqual(len(plain_chunks), 1)
        self.assertEqual(plain_chunks[0][3], "chunk:0")

    def test_incremental_chunk_sha256_indexing_and_multi_space_coexistence(self) -> None:
        db_file = self.root / "kas_inc.db"
        with StorageDB(db_file) as db:
            with db._lock:
                db._conn.execute(
                    "INSERT INTO items(id, parent_path, name, name_ascii, mime_type, size, modified_time) "
                    "VALUES ('d1', 'Docs', 'Notes.md', 'notes.md', 'text/markdown', 400, '2026-12-27T00:00:00Z')"
                )
                db._conn.commit()
            db.upsert_doc_chunks(
                "d1",
                "",
                chunks=[
                    (0, "Phần 1", "Nội dung ổn định phần một về SQLite WAL.", "chunk:0"),
                    (0, "Phần 2", "Nội dung ban đầu phần hai sẽ chỉnh sửa.", "chunk:1"),
                ],
            )

            # Lần 1: nhúng mới toàn bộ 2 phân đoạn vào `local_vi_nfc:256`
            r1 = rag.index_embeddings(db=db, provider="local_tfidf")
            self.assertEqual(r1["embedded_new_chunks"], 2)
            self.assertEqual(r1["skipped_chunks"], 0)
            self.assertEqual(r1["space_id"], rag.LOCAL_EMBED_MODEL)

            # Lần 2 không đổi nội dung: bỏ qua 100% (0 phân đoạn cần tính lại embedding)
            r2 = rag.index_embeddings(db=db, provider="local_tfidf")
            self.assertEqual(r2["embedded_new_chunks"], 0)
            self.assertEqual(r2["skipped_chunks"], 2)

            # Chỉnh sửa chỉ phân đoạn 2, giữ nguyên phân đoạn 1 -> chỉ tính lại 1 phân đoạn thay đổi
            db.upsert_doc_chunks(
                "d1",
                "",
                chunks=[
                    (0, "Phần 1", "Nội dung ổn định phần một về SQLite WAL.", "chunk:0"),
                    (0, "Phần 2", "Nội dung mới cập nhật phần hai về Hybrid RAG v2.", "chunk:1"),
                ],
            )
            r3 = rag.index_embeddings(db=db, provider="local_tfidf")
            self.assertEqual(r3["embedded_new_chunks"], 1)
            self.assertEqual(r3["skipped_chunks"], 1)

            # Nhúng thêm không gian thứ 2 (`ollama:bge-m3:1024`) mà KHÔNG xoá không gian `local_vi_nfc:256`
            fake_bge = {"embeddings": [[1.0] + [0.0] * 1023, [0.0, 1.0] + [0.0] * 1022]}
            with mock.patch("karius_academic_system.ai.rag._post_json", return_value=fake_bge):
                r4 = rag.index_embeddings(
                    db=db,
                    provider="ollama",
                    model="bge-m3",
                    space_id="ollama:bge-m3:1024",
                )
            self.assertTrue(r4["ok"])
            self.assertEqual(r4["space_id"], "ollama:bge-m3:1024")
            self.assertEqual(r4["dim"], 1024)
            self.assertEqual(len(db.get_chunk_vectors_for_space("local_vi_nfc:256")), 2)
            self.assertEqual(len(db.get_chunk_vectors_for_space("ollama:bge-m3:1024")), 2)

            # Truy vấn trực tiếp trên không gian `ollama:bge-m3:1024`
            fake_q = {"embeddings": [[0.0, 1.0] + [0.0] * 1022]}
            with mock.patch("karius_academic_system.ai.rag._post_json", return_value=fake_q):
                hs_bge = rag.hybrid_search(
                    "Hybrid RAG v2",
                    db=db,
                    space_id="ollama:bge-m3:1024",
                    limit=2,
                )
            self.assertTrue(hs_bge["ok"])
            self.assertEqual(hs_bge["space_id"], "ollama:bge-m3:1024")
            self.assertGreaterEqual(hs_bge["count"], 1)

    def test_tag_only_source_kind_filtering_and_timestamp_citations(self) -> None:
        db_file = self.root / "kas_filters.db"
        with StorageDB(db_file) as db:
            with db._lock:
                rows = [
                    ("f_pdf", "HocThuat", "TrietHoc.pdf", "triethoc.pdf", "application/pdf"),
                    ("f_adult", "LuuTru", "TuLieu18Plus.md", "tulieu18plus.md", "text/markdown"),
                    ("f_vid", "BaiGiang", "KyThuatSoHoa.mp4", "kythuatsohoa.mp4", "video/mp4"),
                ]
                for iid, pp, nm, nma, mime in rows:
                    db._conn.execute(
                        "INSERT INTO items(id, parent_path, name, name_ascii, mime_type, size, modified_time) "
                        "VALUES (?, ?, ?, ?, ?, 1000, '2026-12-27T00:00:00Z')",
                        (iid, pp, nm, nma, mime),
                    )
                db._conn.commit()

            db.upsert_doc_chunks("f_pdf", "Nghiên cứu triết học nghệ thuật và tư liệu lịch sử cổ điển.")
            db.upsert_doc_chunks("f_adult", "Tư liệu nghiên cứu nghệ thuật hình thể và văn học người lớn không kiểm duyệt.")
            db.upsert_doc_chunks(
                "f_vid",
                "",
                chunks=rag.split_structure_aware_chunks(
                    "[00:03:20] Hướng dẫn kỹ thuật số hóa tài liệu nghiên cứu nghệ thuật bằng camera độ phân giải cao.",
                    source_ext="mp4",
                ),
            )
            db.upsert_media_segments(
                "f_vid",
                [
                    {
                        "segment_idx": 0,
                        "start_sec": 200.0,
                        "end_sec": 260.0,
                        "transcript": "Hướng dẫn kỹ thuật số hóa tài liệu nghiên cứu nghệ thuật.",
                        "visual_summary": "Khung hình bàn scan và bảng cân bằng trắng.",
                        "anatomy": {"topic": "digitization"},
                    }
                ],
            )
            db.set_document_tags("f_pdf", ["academic", "general"])
            db.set_document_tags("f_adult", ["explicit_adult", "art_archive"])
            db.set_document_tags("f_vid", ["academic", "video_tutorial"])
            rag.index_embeddings(db=db, provider="local_tfidf")

            # 1. Không truyền bộ lọc thẻ -> Zero-Censorship: trả đầy đủ cả tài liệu gắn nhãn `explicit_adult`
            all_res = rag.hybrid_search("nghiên cứu nghệ thuật", db=db, limit=10)
            found_all = {r["item_id"] for r in all_res["results"]}
            self.assertIn("f_adult", found_all)
            self.assertIn("f_pdf", found_all)

            # 2. Lọc dương tính `tags=["explicit_adult"]` -> chỉ trả tài liệu gắn nhãn đó
            adult_only = rag.hybrid_search("nghiên cứu nghệ thuật", db=db, tags=["explicit_adult"], limit=10)
            self.assertEqual({r["item_id"] for r in adult_only["results"]}, {"f_adult"})

            # 3. Lọc loại trừ `exclude_tags=["explicit_adult"]` -> loại `f_adult`, giữ lại `f_pdf` & `f_vid`
            safe_only = rag.hybrid_search("nghiên cứu nghệ thuật", db=db, exclude_tags=["explicit_adult"], limit=10)
            safe_ids = {r["item_id"] for r in safe_only["results"]}
            self.assertNotIn("f_adult", safe_ids)
            self.assertIn("f_pdf", safe_ids)

            # 4. Lọc theo `source_kinds=["video"]` & kiểm chứng trích dẫn mốc `[HH:MM:SS]`
            vid_only = rag.hybrid_search("số hóa tài liệu nghệ thuật", db=db, source_kinds=["video"], limit=5)
            self.assertGreaterEqual(vid_only["count"], 1)
            self.assertTrue(all(r["source_kind"] == "video" for r in vid_only["results"]))
            top_vid = vid_only["results"][0]
            self.assertEqual(top_vid["timestamp_label"], "[00:03:20]")
            self.assertEqual(top_vid["timestamp_start"], 200.0)
            self.assertIn("[00:03:20]", top_vid["citation_label"])

    def test_two_stage_reranker_vietnamese_kg_ollama_and_plugin_hooks(self) -> None:
        db_file = self.root / "kas_rerank.db"
        with StorageDB(db_file) as db:
            with db._lock:
                for iid, nm in (("d_thue", "Thue_tai_san.md"), ("d_thue_hd", "HopDong_thue.md"), ("d_kg", "Thue_KG.md")):
                    db._conn.execute(
                        "INSERT INTO items(id, parent_path, name, name_ascii, mime_type, size, modified_time) "
                        "VALUES (?, 'KinhTe', ?, ?, 'text/markdown', 500, '2026-12-27T00:00:00Z')",
                        (iid, nm, nm.lower()),
                    )
                db._conn.commit()
            r_thue = db.upsert_doc_chunks("d_thue", "Phân tích chính sách thuế tài sản và tác động tới thị trường nhà ở.")
            db.upsert_doc_chunks("d_thue_hd", "Phân tích hợp đồng thuê tài sản doanh nghiệp theo chuẩn IFRS 16.")
            r_kg = db.upsert_doc_chunks("d_kg", "Báo cáo tổng hợp chính sách thuế tài sản quốc tế.")
            rag.index_embeddings(db=db, provider="local_tfidf")

            # Thêm liên kết Knowledge Graph cho `d_kg` để xác minh KG boost khi điểm cơ sở sát nhau
            kg = KnowledgeGraphEngine(db)
            for idx in range(4):
                kg.create_link("doc", r_kg["doc_uid"], "note", f"note_ref_{idx}", relation="supports", weight=1.5)

            # 1. Stage 2 Deterministic Vietnamese Reranker phân biệt sắc nét "thuế tài sản" vs "thuê tài sản"
            res_thue = rag.hybrid_search("thuế tài sản", db=db, limit=3, rerank=True)
            self.assertEqual(res_thue["reranker"], "vietnamese_deterministic")
            self.assertIn("rerank_score", res_thue["results"][0])
            self.assertIn("stage1_score", res_thue["results"][0])
            self.assertNotEqual(res_thue["results"][0]["item_id"], "d_thue_hd")
            # Tài liệu `d_kg` có liên kết KG mạnh đạt điểm rerank > stage1
            kg_hit = next(r for r in res_thue["results"] if r["item_id"] == "d_kg")
            self.assertGreater(kg_hit["rerank_score"], kg_hit["stage1_score"])

            res_thue_hd = rag.hybrid_search("hợp đồng thuê tài sản", db=db, limit=3, rerank=True)
            self.assertEqual(res_thue_hd["results"][0]["item_id"], "d_thue_hd")

            # 2. Hook Ollama `bge-reranker-v2-m3` cục bộ
            fake_ollama_resp = {
                "results": [
                    {"index": 0, "relevance_score": 0.15},
                    {"index": 1, "relevance_score": 0.98},
                    {"index": 2, "relevance_score": 0.40},
                ]
            }
            with mock.patch("karius_academic_system.ai.rag._post_json", return_value=fake_ollama_resp):
                ol_res = rag.hybrid_search("thuế tài sản", db=db, limit=3, rerank=True, reranker="ollama:bge-reranker-v2-m3")
            self.assertEqual(ol_res["reranker"], "ollama:bge-reranker-v2-m3")
            self.assertIn("ollama_rerank_score", ol_res["results"][0])
            self.assertAlmostEqual(ol_res["results"][0]["ollama_rerank_score"], 0.98, places=4)

            # 3. Hook Plugin Reranker động qua `get_plugin_registry().get_rag_rerankers()`
            def _custom_plugin_rerank(query: str, hits: list[dict]) -> list[dict]:
                # Đưa `d_thue` lên hạng #1 với điểm tuỳ chỉnh
                reordered = sorted(hits, key=lambda h: (h.get("item_id") == "d_thue", h.get("rerank_score", 0.0)), reverse=True)
                for h in reordered:
                    h["rerank_score"] = round(float(h.get("rerank_score", 0.0)) + (1.0 if h.get("item_id") == "d_thue" else 0.0), 6)
                return reordered

            def _broken_plugin_rerank(query: str, hits: list[dict]) -> list[dict]:
                raise RuntimeError("Lỗi giả lập trong plugin ngoài")

            fake_reg = mock.MagicMock()
            fake_reg.get_rag_rerankers.return_value = {
                "broken_plugin": _broken_plugin_rerank,
                "boost_thue": _custom_plugin_rerank,
            }
            with mock.patch("karius_academic_system.core.plugins.get_plugin_registry", return_value=fake_reg):
                pl_res = rag.hybrid_search("thuế tài sản", db=db, limit=3, rerank=True, reranker="boost_thue")
            self.assertEqual(pl_res["results"][0]["item_id"], "d_thue")
            self.assertEqual(pl_res["reranker"], "plugin:boost_thue")
            self.assertEqual(r_thue["doc_uid"], pl_res["results"][0]["doc_uid"])


class TestRagScaleBenchmarkV2(unittest.TestCase):
    def test_benchmark_reports_vietnamese_accented_and_unaccented_metrics(self) -> None:
        bench_path = REPO_ROOT / "benchmarks" / "rag_scale_bench.py"
        spec = importlib.util.spec_from_file_location("kas_rag_scale_bench_test", str(bench_path))
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        report = mod.run_benchmark([200], num_queries=3, top_k=10, include_vi_eval=True)
        self.assertTrue(report["ok"])
        self.assertEqual(report["scales"], [200])
        vi = report["vietnamese_eval"]
        self.assertEqual(vi["status"], "ok")
        for split in ("accented", "unaccented", "combined"):
            sec = vi[split]
            for metric in ("MRR@10", "nDCG@10", "Recall@10", "p50_ms", "p95_ms"):
                self.assertIn(metric, sec)
            self.assertGreaterEqual(sec["MRR@10"], 0.85, f"{split} MRR@10 thấp hơn ngưỡng: {sec}")
            self.assertGreaterEqual(sec["nDCG@10"], 0.85, f"{split} nDCG@10 thấp hơn ngưỡng: {sec}")
            self.assertGreaterEqual(sec["Recall@10"], 0.90, f"{split} Recall@10 thấp hơn ngưỡng: {sec}")


if __name__ == "__main__":
    unittest.main()
