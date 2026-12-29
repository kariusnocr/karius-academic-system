"""Unit tests for Wave 2C: Pillar 3 Auto-Linking, Unified GraphRAG v2, KG Systematization & `ai/rag/` Package Split."""

from __future__ import annotations

import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

from karius_academic_system import core as sc
from karius_academic_system.ai import rag
from karius_academic_system.ai.rag import (
    find_related_documents,
    hybrid_search,
    index_embeddings,
    pack_vector,
    split_structure_aware_chunks,
)
from karius_academic_system.ops import citations, dataview_engine, graph_ppr, reader_notes, second_brain_pro
from karius_academic_system.ops.file_studio_pkg import writers as fs_writers
from karius_academic_system.ops.kg.algorithms import (
    auto_link_document_to_graph,
    export_subgraph_diagram,
    systematization_report,
)
from karius_academic_system.ops.kg.weights import KG_RELATION_WEIGHTS, get_relation_weight
from karius_academic_system.ops.knowledge_graph import KnowledgeGraphEngine
from karius_academic_system.store.academic_store import AcademicStore
from karius_academic_system.store.sqlite_store import StorageDB


def _seed_doc(
    db: StorageDB,
    item_id: str,
    name: str,
    parent_path: str,
    content: str,
    *,
    language: str = "",
    mime_type: str = "text/markdown",
) -> str:
    with db._lock:
        db._conn.execute(
            "INSERT OR REPLACE INTO items(id, parent_path, name, name_ascii, mime_type, size, modified_time) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (item_id, parent_path, name, sc.strip_accents(name).lower(), mime_type, len(content), "2026-12-01T00:00:00Z"),
        )
        db._conn.commit()
    uid = db.ensure_doc_uid(item_id)
    if language:
        with db._lock:
            db._conn.execute("UPDATE documents SET language = ? WHERE doc_uid = ?", (language, uid))
            db._conn.commit()
    if content:
        db.upsert_doc_chunks(item_id, content, chunks=[(1, name, content)])
    return uid


class TestPhase3GraphRAGAutoLink(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        graph_ppr.clear_graph_ppr_cache()

    def tearDown(self) -> None:
        graph_ppr.clear_graph_ppr_cache()
        self._tmp.cleanup()

    def test_unified_kg_relation_weights_single_source_of_truth(self) -> None:
        required = {
            "cites", "annotates", "part_of", "supports", "contradicts", "extends",
            "related", "wikilink", "prevents_bug", "supersedes", "applies_to",
        }
        self.assertTrue(required.issubset(set(KG_RELATION_WEIGHTS.keys())))
        self.assertNotIn("derives_from", KG_RELATION_WEIGHTS)
        self.assertIs(graph_ppr.RELATION_PPR_WEIGHTS, KG_RELATION_WEIGHTS)
        self.assertIs(rag.KG_RELATION_WEIGHTS, KG_RELATION_WEIGHTS)
        self.assertGreater(get_relation_weight("contradicts"), get_relation_weight("supports"))
        self.assertGreater(get_relation_weight("supports"), get_relation_weight("wikilink"))

    def test_autolink_flow_1_annotations_and_flow_3_ppr_projection(self) -> None:
        db_file = self.root / "ann_ppr.db"
        with StorageDB(db_file) as db:
            uid = _seed_doc(db, "it_quantum", "Co_Hoc_Luong_Tu.pdf", "Kho/VatLy", "Ham song Schrodinger va nguyen ly bat dinh.")
            kg = KnowledgeGraphEngine(db)
            note = kg.upsert_note("Heisenberg Uncertainty", "Phan tich bat dang thuc Heisenberg.")

            res = reader_notes.upsert_annotation(
                uid,
                locator="page:12",
                quote_text="Delta x * Delta p >= hbar / 2",
                note_md="supports:: [[Heisenberg Uncertainty]]",
                db=db,
            )
            self.assertTrue(res["ok"])
            aid = res["annotation"]["ann_id"]

            with db._lock:
                ann_edges = db._conn.execute(
                    "SELECT target_kind, target_id, relation FROM knowledge_links WHERE source_kind = 'annotation' AND source_id = ?",
                    (aid,),
                ).fetchall()
            rels = {(str(r["target_kind"]), str(r["target_id"]), str(r["relation"])) for r in ann_edges}
            self.assertIn(("doc", uid, "annotates"), rels)
            self.assertIn(("note", note["note_id"], "supports"), rels)

            # Flow 3: PPR projects annotation->note edge onto doc:<uid> so highlight boosts parent document
            snap = graph_ppr.get_incremental_graph_cache(db)
            ppr_scores = graph_ppr.compute_personalized_pagerank(snap.adj, [f"note:{note['note_id']}"], max_hops=2, top_k=10)
            self.assertIn(f"doc:{uid}", ppr_scores)
            self.assertGreater(ppr_scores[f"doc:{uid}"], 0.0)

            # Deleting annotation removes its knowledge_links cleanly
            del_res = reader_notes.delete_annotation(aid, db=db)
            self.assertTrue(del_res["deleted"])
            with db._lock:
                left = db._conn.execute(
                    "SELECT COUNT(*) FROM knowledge_links WHERE source_kind = 'annotation' AND source_id = ?",
                    (aid,),
                ).fetchone()[0]
            self.assertEqual(left, 0)

    def test_autolink_flow_2_file_studio_md_write_syncs_notes_and_wikilinks(self) -> None:
        vault_root = self.root / "vault"
        vault_root.mkdir(parents=True, exist_ok=True)
        data_dir = self.root / "kas_data"
        data_dir.mkdir(parents=True, exist_ok=True)
        db_file = data_dir / "storage.db"

        with (
            mock.patch.object(sc, "data_dir", return_value=data_dir),
            mock.patch("karius_academic_system.core.config.db_path", return_value=db_file),
            mock.patch("karius_academic_system.store.sqlite_core.db_path", return_value=db_file),
            mock.patch("karius_academic_system.ops.file_studio_pkg._helpers._is_active_local_vault", return_value=(True, vault_root)),
        ):
            with StorageDB(db_file) as db:
                KnowledgeGraphEngine(db).upsert_note("MOC Toan Hoc", "Ban do tri thuc toan hoc.")

            created = fs_writers.create_file_document(
                "Notes/Giai_Tich.md",
                content="---\ntitle: Giai Tich Ham\ntags: [toan/giai-tich]\n---\n\nLien ket part_of:: [[MOC Toan Hoc]]\n",
            )
            self.assertTrue(created["ok"])

            with StorageDB(db_file) as db:
                note_row = db._conn.execute(
                    "SELECT note_id, title, obsidian_rel_path FROM notes WHERE obsidian_rel_path = ?",
                    ("Notes/Giai_Tich.md",),
                ).fetchone()
                self.assertIsNotNone(note_row)
                assert note_row is not None
                self.assertEqual(note_row["title"], "Giai Tich Ham")
                links = db._conn.execute(
                    "SELECT target_kind, relation FROM knowledge_links WHERE source_kind = 'note' AND source_id = ?",
                    (note_row["note_id"],),
                ).fetchall()
                self.assertTrue(any(r["target_kind"] == "note" and r["relation"] == "part_of" for r in links))

            # Non-vault path is safely ignored without raising
            outside = fs_writers._ResolvedTarget(
                is_local=True, source_kind="local", item_id="loc:ext", rel_path="outside.md",
                name="outside.md", ext=".md", mime_type="text/markdown",
                local_path=self.root / "outside.md", vault_root=vault_root,
            )
            with StorageDB(db_file) as db:
                self.assertIsNone(fs_writers._sync_markdown_note_to_kg(db, outside, "doc_ext", "# Outside"))

    def test_autolink_flow_4_citations_and_flow_5_collections(self) -> None:
        db_file = self.root / "cit_col.db"
        with StorageDB(db_file) as db:
            uid_a = _seed_doc(db, "it_a", "Paper_A.pdf", "Kho/AI", "Transformer attention mechanism.")
            uid_b = _seed_doc(db, "it_b", "Paper_B.pdf", "Kho/AI", "Building upon 10.1000/vaswani2017 and [@vaswani2017].")

            sv_a = citations.save_citation(
                uid_a,
                {"title": "Attention Is All You Need", "authors": ["Ashish Vaswani"], "year": 2017, "doi": "10.1000/vaswani2017", "cite_key": "vaswani2017"},
                db=db,
            )
            self.assertTrue(sv_a["ok"])

            with db._lock:
                cites_rows = db._conn.execute(
                    "SELECT source_id, target_kind, target_id, relation FROM knowledge_links WHERE relation = 'cites'"
                ).fetchall()
            edges = {(str(r["source_id"]), str(r["target_kind"]), str(r["target_id"])) for r in cites_rows}
            self.assertIn((uid_b, "doc", uid_a), edges)

            # Flow 5: collection_items -> part_of edges
            astore = AcademicStore(db)
            col = astore.upsert_collection("NLP Core", doc_uids=[uid_a, uid_b])
            col_sync = citations.sync_collection_links(col["col_id"], db=db)
            self.assertTrue(col_sync["ok"])
            self.assertEqual(col_sync["part_of_edges"], 2)
            with db._lock:
                part_rows = db._conn.execute(
                    "SELECT source_id, target_kind, target_id FROM knowledge_links WHERE relation = 'part_of' AND target_kind = 'collection'"
                ).fetchall()
            self.assertEqual({str(r["source_id"]) for r in part_rows}, {uid_a, uid_b})

    def test_kg_systematization_report_autolink_and_svg_diagram(self) -> None:
        db_file = self.root / "sys_kg.db"
        with StorageDB(db_file) as db:
            uid1 = _seed_doc(db, "it_1", "Deep_Learning_Intro.pdf", "Kho/AI/DL", "Neural network backpropagation gradient descent optimization.")
            uid2 = _seed_doc(db, "it_2", "Deep_Learning_Practice.pdf", "Kho/AI/DL", "Neural network gradient descent backpropagation regularization.")
            _seed_doc(db, "it_3", "Orphan_Uncat.pdf", "Kho", "Standalone uncategorized document.")

            astore = AcademicStore(db)
            astore.set_document_tags(uid1, ["ai/deep-learning"])
            astore.set_document_tags(uid2, ["ai/deep-learning"])
            astore.upsert_collection("DL Readings", doc_uids=[uid1, uid2])
            citations.save_citation(uid1, {"title": "DL Intro", "authors": ["Ian Goodfellow"], "year": 2016, "doi": "10.1000/dl1"}, db=db)
            kg = KnowledgeGraphEngine(db)
            kg.upsert_note("Broken Link Note", "Refers to [[Missing Ghost Topic]].")

            rep = systematization_report(db)
            self.assertTrue(rep["ok"])
            self.assertEqual(rep["total_docs"], 3)
            self.assertGreaterEqual(rep["orphan_doc_count"], 1)
            self.assertEqual(rep["untagged_doc_count"], 1)
            self.assertEqual(rep["uncategorized_doc_count"], 1)
            self.assertEqual(rep["broken_wikilink_count"], 1)
            self.assertAlmostEqual(rep["citation_coverage"], round(1 / 3, 4), places=3)
            self.assertAlmostEqual(rep["collection_coverage"], round(2 / 3, 4), places=3)
            self.assertTrue(0 <= rep["health_score"] <= 100)

            # Dry run finds candidate uid1 -> uid2 without mutating DB
            dry = auto_link_document_to_graph(db, uid1, dry_run=True)
            self.assertTrue(dry["ok"])
            self.assertTrue(dry["dry_run"])
            self.assertEqual(dry["applied_count"], 0)
            self.assertTrue(any(c["target_id"] == uid2 for c in dry["candidates"]))

            # Apply inserts link into knowledge_links
            applied = auto_link_document_to_graph(db, uid1, dry_run=False)
            self.assertTrue(applied["ok"])
            self.assertFalse(applied["dry_run"])
            self.assertGreaterEqual(applied["applied_count"], 1)
            with db._lock:
                linked = db._conn.execute(
                    "SELECT COUNT(*) FROM knowledge_links WHERE source_kind = 'doc' AND source_id = ? AND target_kind = 'doc' AND target_id = ?",
                    (uid1, uid2),
                ).fetchone()[0]
            self.assertEqual(linked, 1)

            # Export subgraph diagram produces valid SVG XML + Mermaid
            diag = export_subgraph_diagram(db, center_node=f"doc:{uid1}", limit=20, fmt="svg")
            self.assertTrue(diag["ok"])
            self.assertGreaterEqual(diag["node_count"], 2)
            self.assertIn("<svg", diag["svg"])
            root_el = ET.fromstring(diag["svg"])
            self.assertTrue(root_el.tag.endswith("svg"))
            self.assertTrue(diag["mermaid"])

    def test_rag_formula_preserving_chunking_multispace_related_and_filters(self) -> None:
        long_formula = r"$$\int_{0}^{\infty} \frac{e^{-\alpha x} \sin(\beta x)}{\sqrt{x^2 + \gamma^2}}\,dx = \sum_{n=0}^{\infty} \frac{(-1)^n}{(2n+1)!}$$"
        inline_eq = r"$\nabla \times \mathbf{E} = -\frac{\partial \mathbf{B}}{\partial t}$"
        text = (
            "# Maxwell Equations\n\n"
            + ("Electromagnetic wave propagation in anisotropic media requires careful boundary analysis. " * 4)
            + f"\n\n{long_formula}\n\n"
            + f"Furthermore, Faraday law states {inline_eq} across closed surfaces.\n\n"
            + ("Additional experimental verification across optical frequencies confirms linear superposition. " * 4)
        )
        chunks = split_structure_aware_chunks(text, target=160)
        self.assertGreaterEqual(len(chunks), 2)
        self.assertTrue(any(long_formula in body for _, _, body, _ in chunks))
        self.assertTrue(any(inline_eq in body for _, _, body, _ in chunks))

        db_file = self.root / "rag_v2.db"
        with StorageDB(db_file) as db:
            uid_vi = _seed_doc(db, "it_vi", "Luong_Tu_VI.md", "Kho/Ly", "Hàm sóng lượng tử và phương trình $E = mc^2$.", language="vi")
            uid_en = _seed_doc(db, "it_en", "Quantum_EN.md", "Kho/Phy", "Quantum wavefunction and energy $E = mc^2$ in relativity.", language="en")
            _seed_doc(db, "it_bio", "Biology_EN.md", "Kho/Bio", "Cellular mitosis and DNA replication pathways.", language="en")

            db.set_document_tags("it_vi", ["physics/quantum"])
            db.set_document_tags("it_en", ["physics/quantum"])
            db.set_document_tags("it_bio", ["biology/cell"])

            astore = AcademicStore(db)
            col = astore.upsert_collection("Physics Set", doc_uids=[uid_vi, uid_en])
            index_embeddings(db=db, provider="local_tfidf")

            # Filter by lang + tags + collection_id
            res_en = hybrid_search("wavefunction energy relativity", db=db, lang="en", tags=["physics/quantum"], collection_id=col["col_id"], limit=5)
            self.assertTrue(res_en["ok"])
            self.assertEqual([r["item_id"] for r in res_en["results"]], ["it_en"])

            res_vi = hybrid_search("lượng tử", db=db, lang="vi", limit=5)
            self.assertTrue(res_vi["ok"])
            self.assertEqual([r["item_id"] for r in res_vi["results"]], ["it_vi"])

            # Multi-space find_related_documents using custom 4-dim space in chunk_vectors_v2
            chunks_all = db.iter_chunks()
            cid_by_item = {str(c["item_id"]): int(c["chunk_id"]) for c in chunks_all}
            custom_space = "custom:test:4"
            db.register_embedding_space(custom_space, provider="custom", model="test", dim=4, active=True)
            db.upsert_chunk_vectors_for_space(
                custom_space,
                [
                    (cid_by_item["it_vi"], pack_vector([1.0, 0.0, 0.0, 0.0]), "sha_vi"),
                    (cid_by_item["it_en"], pack_vector([0.98, 0.1, 0.0, 0.0]), "sha_en"),
                    (cid_by_item["it_bio"], pack_vector([0.0, 0.0, 1.0, 0.0]), "sha_bio"),
                ],
                dim=4,
            )
            rel = find_related_documents(uid_vi, db=db, space_id=custom_space, limit=5)
            self.assertTrue(rel["ok"])
            self.assertEqual(rel["space_id"], custom_space)
            self.assertGreaterEqual(rel["count"], 1)
            self.assertEqual(rel["related"][0]["item_id"], "it_en")

    def test_graph_rag_retrieve_uses_sqlite_bm25_and_dataview_compat(self) -> None:
        db_file = self.root / "graphrag_bm25.db"
        with StorageDB(db_file) as db:
            kg = KnowledgeGraphEngine(db)
            n1 = kg.upsert_note("Thermodynamics Entropy", "Boltzmann entropy_unique_741 increases in isolated systems. #physics")
            n2 = kg.upsert_note("Maxwell Demon Paradox", "Information erasure resolves Maxwell demon.")
            kg.create_link("note", n1["note_id"], "note", n2["note_id"], relation="contradicts", context_snippet="Paradox challenge")

            gr = second_brain_pro.graph_rag_retrieve("entropy_unique_741 Boltzmann", db=db, hops=2, limit=5)
            self.assertTrue(gr["ok"])
            self.assertEqual(gr["ranking_algorithm"], "edge_typed_ppr")
            self.assertEqual(gr["notes_retrieval"], "sqlite_fts5_bm25")
            self.assertEqual(gr["note_hits"][0]["note_id"], n1["note_id"])
            self.assertIn("bm25_score", gr["note_hits"][0])
            self.assertGreaterEqual(len(gr["contradictions"]), 1)

            # Dataview engine re-export parity
            self.assertIs(second_brain_pro.run_dataview_query, dataview_engine.run_dataview_query)
            dv = second_brain_pro.run_dataview_query("TABLE note_type, tags\nFROM #physics\nLIMIT 10", db=db)
            self.assertTrue(dv["ok"])
            self.assertEqual(dv["total"], 1)


if __name__ == "__main__":
    unittest.main()
