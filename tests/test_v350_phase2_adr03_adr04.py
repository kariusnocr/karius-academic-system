"""Bộ kiểm thử Pha 2 — ADR-03 (SQLite Schema v9 + HLC/CRDT Oplog) & ADR-04 (Fast Vector/vec0 + Edge-Typed PPR + Tách God-Modules)."""

from __future__ import annotations

import ast
import json
import random
import sqlite3
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, List

from karius_academic_system.ai.rag import LOCAL_EMBED_MODEL, hybrid_search, local_tfidf_embed, pack_vector
from karius_academic_system.ops.graph_ppr import (
    clear_graph_ppr_cache,
    compute_personalized_pagerank,
    get_incremental_graph_cache,
)
from karius_academic_system.ops.knowledge_graph import KnowledgeGraphEngine
from karius_academic_system.ops.second_brain_pro import graph_rag_retrieve
from karius_academic_system.ops.sync_engine import apply_hlc_oplog_delta, export_hlc_oplog_delta
from karius_academic_system.store.sqlite_store import SCHEMA_VERSION, StorageDB
from karius_academic_system.sync import HLCTimestamp, HybridLogicalClock, SyncOplogEngine

REPO_ROOT = Path(__file__).resolve().parents[1]


def _mccabe_vg(func_node: ast.AST) -> int:
    """Tính độ phức tạp vòng McCabe V(G) chuẩn trên nút AST hàm/phương thức."""
    vg = 1
    for node in ast.walk(func_node):
        if isinstance(node, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.With, ast.AsyncWith, ast.IfExp)):
            vg += 1
        elif isinstance(node, ast.BoolOp):
            vg += max(0, len(node.values) - 1)
        elif isinstance(node, ast.comprehension):
            vg += 1 + len(node.ifs)
    return vg


def _canonical_replica_snapshot(db: StorageDB) -> str:
    """Trích xuất ảnh chụp chuẩn hóa tất cả bảng đồng bộ để kiểm chứng hội tụ bit-for-bit (SEC)."""
    with db._lock:
        notes = [
            dict(r)
            for r in db._conn.execute(
                "SELECT note_id, doc_uid, title, body_md, note_type, aliases_json, tags_json, properties_json, folder_path, is_pinned, daily_date "
                "FROM notes ORDER BY note_id"
            ).fetchall()
        ]
        anns = [
            dict(r)
            for r in db._conn.execute(
                "SELECT ann_id, doc_uid, item_id, locator, quote_text, note_md, color FROM annotations ORDER BY ann_id"
            ).fetchall()
        ]
        cols = [
            dict(r)
            for r in db._conn.execute("SELECT col_id, name, description, filter_json FROM collections ORDER BY col_id").fetchall()
        ]
        citems = [
            dict(r)
            for r in db._conn.execute("SELECT col_id, doc_uid FROM collection_items ORDER BY col_id, doc_uid").fetchall()
        ]
        klinks = [
            dict(r)
            for r in db._conn.execute(
                "SELECT source_kind, source_id, target_kind, target_id, target_raw, relation, weight "
                "FROM knowledge_links ORDER BY source_kind, source_id, target_kind, target_id, target_raw, relation"
            ).fetchall()
        ]
        canvases = [
            dict(r)
            for r in db._conn.execute(
                "SELECT canvas_id, title, description, nodes_json, edges_json FROM canvas_boards ORDER BY canvas_id"
            ).fetchall()
        ]
        cards = [
            dict(r)
            for r in db._conn.execute(
                "SELECT card_id, deck, front_md, back_md, reps, lapses, state, ROUND(stability, 4) AS s, ROUND(difficulty, 4) AS d, due_at "
                "FROM flashcards ORDER BY card_id"
            ).fetchall()
        ]
        reviews = [
            dict(r)
            for r in db._conn.execute(
                "SELECT card_id, rating, reviewed_at FROM flashcard_reviews ORDER BY card_id, reviewed_at, rating"
            ).fetchall()
        ]
        revs = [
            dict(r)
            for r in db._conn.execute(
                "SELECT rev_id, rel_path, sha256, size_bytes FROM file_revisions ORDER BY rev_id"
            ).fetchall()
        ]
    return json.dumps(
        {
            "notes": notes,
            "annotations": anns,
            "collections": cols,
            "collection_items": citems,
            "knowledge_links": klinks,
            "canvas_boards": canvases,
            "flashcards": cards,
            "flashcard_reviews": reviews,
            "file_revisions": revs,
        },
        ensure_ascii=False,
        sort_keys=True,
    )


class TestPhase2ADR03ADR04(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        clear_graph_ppr_cache()

    def tearDown(self) -> None:
        clear_graph_ppr_cache()
        self._tmp.cleanup()

    # 1. ADR-03: SQLite WAL Schema v9 migration (fresh + v7/v8 upgrade)
    def test_schema_v9_fresh_and_migration_from_v8(self) -> None:
        db_file = self.root / "kas_v9.db"
        with StorageDB(db_file) as db:
            self.assertEqual(SCHEMA_VERSION, 9)
            self.assertEqual(db.schema_version(), 9)
            tables = {
                r[0]
                for r in db._conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            self.assertTrue({"sync_oplog", "sync_peer_watermarks", "mcp_audit_log"}.issubset(tables))

            # Chèn dữ liệu mẫu và giả lập hạ phiên bản về v8 (xóa 3 bảng v9) để kiểm chứng nâng cấp không mất dữ liệu
            db._conn.execute(
                "INSERT INTO notes(note_id, title, body_md, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                ("n_keep", "Ghi chú bảo toàn", "Nội dung trước migration", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
            )
            db._conn.execute("DROP TABLE sync_oplog")
            db._conn.execute("DROP TABLE sync_peer_watermarks")
            db._conn.execute("DROP TABLE mcp_audit_log")
            db._conn.execute("PRAGMA user_version = 8")
            db._conn.commit()

        # Mở lại bằng StorageDB: tự động di trú v8 -> v9 an toàn & bảo toàn nguyên dữ liệu cũ
        with StorageDB(db_file) as db2:
            self.assertEqual(db2.schema_version(), 9)
            tables2 = {
                r[0]
                for r in db2._conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            self.assertTrue({"sync_oplog", "sync_peer_watermarks", "mcp_audit_log"}.issubset(tables2))
            kept = db2._conn.execute("SELECT title FROM notes WHERE note_id = 'n_keep'").fetchone()
            self.assertIsNotNone(kept)
            self.assertEqual(kept["title"], "Ghi chú bảo toàn")

        # Mở lại lần thứ 3: bảo đảm idempotent 100%
        raw = sqlite3.connect(str(db_file))
        self.assertEqual(int(raw.execute("PRAGMA user_version").fetchone()[0]), 9)
        raw.close()

    # 2. ADR-03: HybridLogicalClock monotonicity & 300s clock skew causality
    def test_hlc_monotonicity_and_300s_skew_causality(self) -> None:
        base_ms = 1_765_000_000_000
        pc = HybridLogicalClock("win-pc")
        android = HybridLogicalClock("android-pixel")

        t1 = pc.tick(now_ms=base_ms)
        # Đồng hồ PC tụt ngược 60 giây: HLC vẫn phải tăng nghiêm ngặt qua logical counter
        t2 = pc.tick(now_ms=base_ms - 60_000)
        self.assertIsInstance(t1, HLCTimestamp)
        self.assertGreater(t2, t1)
        self.assertEqual(t2.wall_ms, base_ms)
        self.assertEqual(t2.logical, t1.logical + 1)

        # Android chạy nhanh hơn PC +300 giây (+300_000 ms)
        t_android = android.tick(now_ms=base_ms + 300_000)
        t_pc_after = pc.receive(t_android.wall_ms, t_android.logical, now_ms=base_ms)
        # Quan hệ nhân quả t_android -> t_pc_after luôn được bảo toàn bất chấp lệch 300s
        self.assertGreater(t_pc_after, t_android)
        self.assertEqual(t_pc_after.wall_ms, t_android.wall_ms)
        self.assertEqual(t_pc_after.logical, t_android.logical + 1)

    # 3. ADR-03: CRDT Oplog 20-permutation SEC + Tombstones + G-Set FSRS replay + Watermarks + Compaction
    def test_crdt_oplog_20_permutations_sec_tombstones_and_fsrs_replay(self) -> None:
        base_ms = 1_765_100_000_000
        src_pc = self.root / "src_pc.db"
        src_and = self.root / "src_and.db"

        all_ops: List[Dict[str, Any]] = []
        with StorageDB(src_pc) as db_pc, StorageDB(src_and) as db_and:
            eng_pc = SyncOplogEngine(db_pc, "device-pc")
            eng_and = SyncOplogEngine(db_and, "device-android")

            # Ghi chú sống (sửa đồng thời từ PC và Android; Android lệch +120s nhưng PC nhận rồi sửa sau)
            op_n1_pc = eng_pc.append_op(
                "note",
                "n_sec_1",
                {
                    "title": "Học máy v1",
                    "body_md": "Bản nháp từ PC",
                    "note_type": "permanent",
                    "tags_json": json.dumps(["ml/core"]),
                    "aliases_json": json.dumps(["ML"]),
                    "properties_json": json.dumps({"status": "draft"}),
                    "folder_path": "AI/Notes",
                    "is_pinned": 1,
                },
                now_ms=base_ms,
            )
            op_n1_and = eng_and.append_op(
                "note",
                "n_sec_1",
                {
                    "title": "Học máy v2 (Android)",
                    "body_md": "Bản cập nhật từ Android có dấu tiếng Việt chuẩn NFC",
                    "note_type": "moc",
                    "tags_json": json.dumps(["ml/core", "vietnamese"]),
                    "aliases_json": json.dumps(["ML", "HocMay"]),
                    "properties_json": json.dumps({"status": "reviewed"}),
                    "folder_path": "AI/MOC",
                    "is_pinned": 1,
                },
                now_ms=base_ms + 120_000,
            )

            # Ghi chú bị xóa bằng Tombstone (tạo lúc t0, xóa lúc t+5000, không được hồi sinh dù t0 đến sau!)
            op_n_del_create = eng_pc.append_op(
                "note",
                "n_deleted",
                {"title": "Ghi chú sẽ bị xóa", "body_md": "Không được hồi sinh"},
                now_ms=base_ms + 1_000,
            )
            op_n_del_tomb = eng_pc.append_op(
                "note",
                "n_deleted",
                {},
                is_deleted=True,
                now_ms=base_ms + 5_000,
            )

            # Annotation + Collection + CollectionItem + KnowledgeLink + CanvasBoard + FileRevision
            op_ann = eng_pc.append_op(
                "annotation",
                "ann_1",
                {"doc_uid": "doc_01", "item_id": "item_01", "locator": "page:12", "quote_text": "Trích dẫn", "note_md": "Bình chú", "color": "blue"},
                now_ms=base_ms + 2_000,
            )
            op_col = eng_pc.append_op(
                "collection",
                "col_ai",
                {"name": "Nghiên cứu AI", "description": "Bộ sưu tập lõi"},
                now_ms=base_ms + 2_100,
            )
            op_ci = eng_pc.append_op(
                "collection_item",
                "col_ai::doc_01",
                {"col_id": "col_ai", "doc_uid": "doc_01"},
                now_ms=base_ms + 2_200,
            )
            op_kl = eng_pc.append_op(
                "knowledge_link",
                "note:n_sec_1->doc:doc_01:supports",
                {
                    "source_kind": "note",
                    "source_id": "n_sec_1",
                    "target_kind": "doc",
                    "target_id": "doc_01",
                    "target_raw": "doc_01",
                    "relation": "supports",
                    "weight": 1.2,
                },
                now_ms=base_ms + 2_300,
            )
            op_cv = eng_pc.append_op(
                "canvas_board",
                "cv_1",
                {"title": "Sơ đồ kiến trúc", "nodes_json": '[{"id":"a"}]', "edges_json": "[]"},
                now_ms=base_ms + 2_400,
            )
            op_rev = eng_pc.append_op(
                "file_revision",
                "rev_001",
                {"item_id": "item_01", "rel_path": "notes/a.md", "sha256": "abc123", "size_bytes": 420},
                merge_strategy="gset_append",
                now_ms=base_ms + 2_500,
            )

            # Flashcard + 3 lần ôn tập phân tán (2 trên PC, 1 trên Android) -> G-Set + FSRS replay tiền định
            op_fc = eng_pc.append_op(
                "flashcard",
                "fc_01",
                {"deck": "Toán học", "front_md": "Định lý Bayes?", "back_md": "P(A|B) = P(B|A)P(A)/P(B)"},
                now_ms=base_ms + 3_000,
            )
            op_rv1 = eng_pc.append_op(
                "flashcard_review",
                "rv_fc01_1",
                {"card_id": "fc_01", "rating": 3, "reviewed_at": "2026-11-01T08:00:00Z"},
                merge_strategy="gset_append",
                now_ms=base_ms + 3_100,
            )
            op_rv2 = eng_and.append_op(
                "flashcard_review",
                "rv_fc01_2",
                {"card_id": "fc_01", "rating": 4, "reviewed_at": "2026-11-04T09:00:00Z"},
                merge_strategy="gset_append",
                now_ms=base_ms + 3_200,
            )
            op_rv3 = eng_pc.append_op(
                "flashcard_review",
                "rv_fc01_3",
                {"card_id": "fc_01", "rating": 3, "reviewed_at": "2026-11-12T10:00:00Z"},
                merge_strategy="gset_append",
                now_ms=base_ms + 3_300,
            )

            all_ops = [
                op_n1_pc,
                op_n1_and,
                op_n_del_create,
                op_n_del_tomb,
                op_ann,
                op_col,
                op_ci,
                op_kl,
                op_cv,
                op_rev,
                op_fc,
                op_rv1,
                op_rv2,
                op_rv3,
            ]

            # Kiểm chứng watermark & delta sync qua bridge `export_hlc_oplog_delta` / `apply_hlc_oplog_delta`
            delta_pc = export_hlc_oplog_delta(peer_id="device-android", device_id="device-pc", db=db_pc)
            self.assertTrue(delta_pc["ok"])
            self.assertGreaterEqual(delta_pc["count"], 10)
            res_apply = apply_hlc_oplog_delta(delta_pc, peer_id="device-pc", device_id="device-android", db=db_and)
            self.assertTrue(res_apply["ok"])
            self.assertEqual(res_apply["inserted_ops"], delta_pc["count"])
            # Áp lại lần 2 -> 100% lũy đẳng (0 chèn mới)
            res_dup = apply_hlc_oplog_delta(delta_pc, peer_id="device-pc", device_id="device-android", db=db_and)
            self.assertEqual(res_dup["inserted_ops"], 0)
            self.assertEqual(res_dup["duplicate_ops"], delta_pc["count"])

        # Thử nghiệm 20 hoán vị ngẫu nhiên + 20% gói lặp trên 20 bản sao độc lập -> phải hội tụ 100% (SEC)
        rng = random.Random(20261205)
        snapshots: List[str] = []
        for idx in range(20):
            stream = list(all_ops)
            dup_count = max(1, int(len(stream) * 0.20))
            stream.extend(rng.sample(all_ops, k=dup_count))
            rng.shuffle(stream)

            rep_path = self.root / f"replica_{idx}.db"
            with StorageDB(rep_path) as rep_db:
                eng = SyncOplogEngine(rep_db, f"replica-{idx}")
                res = eng.apply_remote_ops(stream, peer_id="hub")
                self.assertTrue(res["ok"])
                self.assertEqual(res["inserted_ops"], len(all_ops))
                self.assertEqual(res["duplicate_ops"], dup_count)

                # Xác nhận bia mộ ngăn hồi sinh tuyệt đối
                deleted_note = rep_db._conn.execute("SELECT 1 FROM notes WHERE note_id = 'n_deleted'").fetchone()
                self.assertIsNone(deleted_note)
                # Xác nhận ghi chú thắng cuộc giữ đủ siêu dữ liệu 16 cột
                win_note = rep_db._conn.execute("SELECT title, note_type, folder_path FROM notes WHERE note_id = 'n_sec_1'").fetchone()
                self.assertEqual(win_note["title"], "Học máy v2 (Android)")
                self.assertEqual(win_note["note_type"], "moc")
                self.assertEqual(win_note["folder_path"], "AI/MOC")
                # Xác nhận FSRS replay tiền định với đúng 3 lượt ôn tập duy nhất
                fc_row = rep_db._conn.execute("SELECT reps, stability FROM flashcards WHERE card_id = 'fc_01'").fetchone()
                self.assertEqual(int(fc_row["reps"]), 3)
                self.assertGreater(float(fc_row["stability"]), 0.0)
                rv_cnt = int(rep_db._conn.execute("SELECT COUNT(*) FROM flashcard_reviews WHERE card_id = 'fc_01'").fetchone()[0])
                self.assertEqual(rv_cnt, 3)

                snapshots.append(_canonical_replica_snapshot(rep_db))

                # Kiểm chứng nén nhật ký an toàn `compact_oplog` trên bản sao cuối
                if idx == 19:
                    comp = eng.compact_oplog()
                    self.assertGreaterEqual(comp["removed_superseded"], 2)  # bản nháp cũ của n_sec_1 & n_deleted bị dọn
                    # Trạng thái hiện thực hóa không đổi sau compaction
                    self.assertEqual(_canonical_replica_snapshot(rep_db), snapshots[0])

        self.assertEqual(len(set(snapshots)), 1, "20 bản sao nhận hoán vị ngẫu nhiên + gói lặp phải hội tụ 100% bit-for-bit!")

    # 4. ADR-04: Fast lightweight iter_chunk_vectors + get_chunks_by_ids + hybrid_search parity
    def test_lightweight_vector_scan_and_hybrid_search_parity(self) -> None:
        db_file = self.root / "kas_rag_fast.db"
        with StorageDB(db_file) as db:
            docs = [
                ("it_1", "Thuế_tài_sản.md", "KinhTe", "Chính sách thuế tài sản và tác động tới thị trường bất động sản đô thị."),
                ("it_2", "Thuê_tài_sản.md", "KinhTe", "Hợp đồng thuê tài sản doanh nghiệp và chuẩn mực kế toán IFRS 16."),
                ("it_3", "Toán_rời_rạc.md", "ToanHoc", "Đồ thị Euler, cây khung nhỏ nhất Kruskal và thuật toán Dijkstra."),
                ("it_4", "Chưa_nhúng.md", "ToanHoc", "Không gian Hilbert và phép chiếu trực giao trong giải tích hàm."),
            ]
            vec_updates = []
            for iid, name, branch, content in docs:
                with db._lock:
                    db._conn.execute(
                        "INSERT INTO items(id, parent_path, name, name_ascii, mime_type, size, modified_time) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (iid, branch, name, name.lower(), "text/markdown", len(content), "2026-12-01T00:00:00Z"),
                    )
                    db._conn.commit()
                db.upsert_doc_chunks(iid, content, chunks=[(1, name, content)])
                rows = db.iter_chunks(item_ids=[iid])
                # Giữ it_4 chưa nạp vector_f32 để kiểm chứng nhánh fallback hỗn hợp
                if iid != "it_4":
                    cid = int(rows[0]["chunk_id"])
                    vec_updates.append((cid, LOCAL_EMBED_MODEL, pack_vector(local_tfidf_embed(f"{name}\n{name}\n{content}"))))
            db.update_chunk_vectors(vec_updates)

            # Kiểm tra `iter_chunk_vectors` trả tuple 3 phần tử gọn nhẹ
            raw_all = db.iter_chunk_vectors()
            self.assertEqual(len(raw_all), 4)
            self.assertIsInstance(raw_all[0], tuple)
            self.assertEqual(len(raw_all[0]), 3)

            raw_toan = db.iter_chunk_vectors(branch="ToanHoc")
            self.assertEqual(len(raw_toan), 2)

            # Kiểm tra `get_chunks_by_ids` nạp chính xác chỉ các ID yêu cầu
            hydrated = db.get_chunks_by_ids([raw_all[0][0], raw_all[2][0]])
            self.assertEqual(len(hydrated), 2)
            self.assertIn("text_content", hydrated[raw_all[0][0]])

            # Kiểm tra `hybrid_search` bảo toàn phân biệt thanh điệu tiếng Việt (Thuế vs Thuê) & lọc nhánh
            res_thue = hybrid_search("thuế tài sản bất động sản", db=db, limit=3)
            self.assertTrue(res_thue["ok"])
            self.assertGreaterEqual(res_thue["count"], 1)
            self.assertEqual(res_thue["results"][0]["item_id"], "it_1")

            # Kiểm tra fallback với phân đoạn chưa nhúng vector (`it_4`) trong nhánh `ToanHoc`
            res_hilbert = hybrid_search("không gian Hilbert giải tích hàm", db=db, branch="ToanHoc", limit=3)
            self.assertTrue(res_hilbert["ok"])
            self.assertEqual(res_hilbert["results"][0]["item_id"], "it_4")

    # 5. ADR-04: Edge-Typed PPR ưu tiên `contradicts` > `supports` > `wikilink` + Incremental Graph Cache
    def test_edge_typed_ppr_and_incremental_graph_cache(self) -> None:
        db_file = self.root / "kas_ppr.db"
        with StorageDB(db_file) as db:
            kg = KnowledgeGraphEngine(db)
            n_seed = kg.upsert_note(title="Khung Kiến trúc Quorum Alpha", body_md="Giao thức đồng thuận bất đồng bộ paxos_quorum_771.")
            n_contra = kg.upsert_note(title="Phản biện Y", body_md="Phân tích giới hạn FLP trong môi trường mạng mất gói.")
            n_supp = kg.upsert_note(title="Bổ trợ Z", body_md="Thực nghiệm độ trễ Raft trên cụm năm nút.")
            n_weak = kg.upsert_note(title="Ghi chú liên quan W", body_md="Tổng hợp tài liệu tham khảo hệ phân tán.")

            kg.create_link("note", n_seed["note_id"], "note", n_contra["note_id"], relation="contradicts", context_snippet="Phản biện trực tiếp", weight=1.0)
            kg.create_link("note", n_seed["note_id"], "note", n_supp["note_id"], relation="supports", context_snippet="Ủng hộ thực nghiệm", weight=1.0)
            kg.create_link("note", n_seed["note_id"], "note", n_weak["note_id"], relation="wikilink", context_snippet="Liên kết thường", weight=1.0)

            # Kiểm chứng cache gia tăng hit & tự động vô hiệu hóa khi DB thay đổi
            snap1 = get_incremental_graph_cache(db)
            snap2 = get_incremental_graph_cache(db)
            self.assertIs(snap1, snap2)

            ppr = compute_personalized_pagerank(snap1.adj, [f"note:{n_seed['note_id']}"], max_hops=2, top_k=10)
            sc_contra = ppr[f"note:{n_contra['note_id']}"]
            sc_supp = ppr[f"note:{n_supp['note_id']}"]
            sc_weak = ppr[f"note:{n_weak['note_id']}"]
            self.assertGreater(sc_contra, sc_supp)
            self.assertGreater(sc_supp, sc_weak)

            # Kiểm chứng `graph_rag_retrieve` sử dụng `edge_typed_ppr` và mở rộng đúng thứ tự ưu tiên PPR
            gr = graph_rag_retrieve("paxos_quorum_771 Khung Kiến trúc Quorum Alpha", hops=2, db=db)
            self.assertTrue(gr["ok"])
            self.assertEqual(gr["ranking_algorithm"], "edge_typed_ppr")
            self.assertGreaterEqual(len(gr["contradictions"]), 1)
            self.assertGreaterEqual(len(gr["expanded_nodes"]), 3)
            self.assertIn("ppr_score", gr["expanded_nodes"][0])
            self.assertIn("hop", gr["expanded_nodes"][0])
            self.assertEqual(gr["expanded_nodes"][0]["label"], "Phản biện Y")
            self.assertEqual(gr["expanded_nodes"][1]["label"], "Bổ trợ Z")
            self.assertEqual(gr["expanded_nodes"][2]["label"], "Ghi chú liên quan W")

            # Thêm ghi chú mới -> chữ ký SQLite đổi -> bộ đệm phải tái tạo tự động
            kg.upsert_note(title="Ghi chú phát sinh mới", body_md="Kiểm tra vô hiệu hóa bộ đệm.")
            snap3 = get_incremental_graph_cache(db)
            self.assertIsNot(snap3, snap1)

    # 6. ADR-04: Kiểm chứng giảm độ phức tạp McCabe V(G) và bảo toàn hành vi `build_graph`
    def test_god_module_complexity_guard_and_build_graph_parity(self) -> None:
        sync_src = (REPO_ROOT / "src" / "karius_academic_system" / "ops" / "sync_engine.py").read_text(encoding="utf-8")
        sync_tree = ast.parse(sync_src)
        merge_fn = next(n for n in sync_tree.body if isinstance(n, ast.FunctionDef) and n.name == "merge_metadata_bundle")
        self.assertLess(_mccabe_vg(merge_fn), 15)

        kg_src = (REPO_ROOT / "src" / "karius_academic_system" / "ops" / "knowledge_graph.py").read_text(encoding="utf-8")
        kg_tree = ast.parse(kg_src)
        kg_cls = next(n for n in kg_tree.body if isinstance(n, ast.ClassDef) and n.name == "KnowledgeGraphEngine")
        bg_fn = next(n for n in kg_cls.body if isinstance(n, ast.FunctionDef) and n.name == "build_graph")
        self.assertLess(_mccabe_vg(bg_fn), 25)

        hlc_src = (REPO_ROOT / "src" / "karius_academic_system" / "sync" / "hlc_crdt.py").read_text(encoding="utf-8")
        hlc_tree = ast.parse(hlc_src)
        hlc_cls = next(n for n in hlc_tree.body if isinstance(n, ast.ClassDef) and n.name == "SyncOplogEngine")
        mat_fn = next(n for n in hlc_cls.body if isinstance(n, ast.FunctionDef) and n.name == "_materialize_entity")
        self.assertLess(_mccabe_vg(mat_fn), 15)

        # Kiểm chứng `build_graph` đủ chế độ global, local ego, tags, semantic, query
        db_file = self.root / "kas_bg.db"
        with StorageDB(db_file) as db:
            kg = KnowledgeGraphEngine(db)
            n1 = kg.upsert_note(title="Thuật toán đồ thị", body_md="Liên kết [[Cây khung nhỏ nhất]] #toan/dothi")
            n2 = kg.upsert_note(title="Cây khung nhỏ nhất", body_md="Thuật toán Kruskal và Prim cho đồ thị có trọng số #toan/dothi")
            g_global = kg.build_graph(include_docs=True, include_notes=True, include_tags=True, include_semantic=True)
            self.assertTrue(g_global["ok"])
            self.assertEqual(g_global["mode"], "global")
            self.assertGreaterEqual(g_global["stats"]["note_nodes"], 2)
            self.assertGreaterEqual(g_global["stats"]["tag_nodes"], 1)

            g_local = kg.build_graph(center=f"note:{n1['note_id']}", depth=1)
            self.assertEqual(g_local["mode"], "local")
            self.assertEqual(g_local["center"], f"note:{n1['note_id']}")
            node_ids = {nd["id"] for nd in g_local["nodes"]}
            self.assertIn(f"note:{n2['note_id']}", node_ids)

            g_q = kg.build_graph(q="Kruskal")
            self.assertTrue(g_q["ok"])


if __name__ == "__main__":
    unittest.main()
