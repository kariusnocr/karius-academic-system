"""Bộ kiểm thử Pha 2 — ADR-03 (SQLite Schema v9 + HLC/CRDT Oplog) & ADR-04 (Fast Vector/vec0 + Edge-Typed PPR + Tách God-Modules)."""

from __future__ import annotations

import ast
import sqlite3
import tempfile
import unittest
from pathlib import Path

from karius_academic_system.ai.rag import LOCAL_EMBED_MODEL, hybrid_search, local_tfidf_embed, pack_vector
from karius_academic_system.ops.graph_ppr import (
    clear_graph_ppr_cache,
    compute_personalized_pagerank,
    get_incremental_graph_cache,
)
from karius_academic_system.ops.knowledge_graph import KnowledgeGraphEngine
from karius_academic_system.ops.second_brain_pro import graph_rag_retrieve
from karius_academic_system.store.sqlite_store import SCHEMA_VERSION, StorageDB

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


class TestPhase2ADR03ADR04(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        clear_graph_ppr_cache()

    def tearDown(self) -> None:
        clear_graph_ppr_cache()
        self._tmp.cleanup()

    # 1. ADR-03 & ADR-021: SQLite WAL Schema v10 migration (fresh + v8 upgrade)
    def test_schema_v9_fresh_and_migration_from_v8(self) -> None:
        db_file = self.root / "kas_v9.db"
        with StorageDB(db_file) as db:
            self.assertEqual(SCHEMA_VERSION, 10)
            self.assertEqual(db.schema_version(), 10)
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

        # Mở lại bằng StorageDB: tự động di trú v8 -> v10 an toàn & bảo toàn nguyên dữ liệu cũ
        with StorageDB(db_file) as db2:
            self.assertEqual(db2.schema_version(), 10)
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
        self.assertEqual(int(raw.execute("PRAGMA user_version").fetchone()[0]), 10)
        raw.close()

    # 2. ADR-04: Fast lightweight iter_chunk_vectors + get_chunks_by_ids + hybrid_search parity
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

    # 4. ADR-04: Kiểm chứng giảm độ phức tạp McCabe V(G) và bảo toàn hành vi `build_graph`
    def test_god_module_complexity_guard_and_build_graph_parity(self) -> None:
        kg_src = (REPO_ROOT / "src" / "karius_academic_system" / "ops" / "knowledge_graph.py").read_text(encoding="utf-8")
        kg_tree = ast.parse(kg_src)
        kg_cls = next(n for n in kg_tree.body if isinstance(n, ast.ClassDef) and n.name == "KnowledgeGraphEngine")
        bg_fn = next(n for n in kg_cls.body if isinstance(n, ast.FunctionDef) and n.name == "build_graph")
        self.assertLess(_mccabe_vg(bg_fn), 25)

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
