"""Unit & benchmark tests for WP-3.2: Late-Interaction Formula & Bilingual Term Reranker (`KAS v1.3.0`)."""

from __future__ import annotations

import math
import tempfile
import time
import unicodedata
import unittest
from pathlib import Path
from typing import Any, Dict, List, Sequence

from karius_academic_system import core as sc
from karius_academic_system.ai.rag import index_embeddings
from karius_academic_system.ai.rag.reranker import (
    DEFAULT_BILINGUAL_GLOSSARY,
    late_interaction_rerank,
    late_interaction_score,
    tokenize_scientific_terms,
)
from karius_academic_system.ai.rag.service import hybrid_search
from karius_academic_system.store.sqlite_store import StorageDB


def _seed_doc(db: StorageDB, item_id: str, name: str, content: str, *, language: str = "vi") -> str:
    with db._lock:
        db._conn.execute(
            "INSERT OR REPLACE INTO items(id, parent_path, name, name_ascii, mime_type, size, modified_time) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (item_id, "Kho/STEM", name, sc.strip_accents(name).lower(), "text/markdown", len(content), "2026-12-31T00:00:00Z"),
        )
        db._conn.commit()
    uid = db.ensure_doc_uid(item_id)
    with db._lock:
        db._conn.execute("UPDATE documents SET language = ? WHERE doc_uid = ?", (language, uid))
        db._conn.commit()
    db.upsert_doc_chunks(item_id, content, chunks=[(1, name, content)])
    return uid


def _ndcg_at_k(ranked_ids: Sequence[str], rel_map: Dict[str, int], k: int = 10) -> float:
    dcg = 0.0
    for idx, doc_id in enumerate(ranked_ids[:k], start=1):
        rel = rel_map.get(doc_id, 0)
        if rel > 0:
            dcg += (2.0**rel - 1.0) / math.log2(idx + 1.0)
    ideal_rels = sorted(rel_map.values(), reverse=True)[:k]
    idcg = sum((2.0**r - 1.0) / math.log2(idx + 1.0) for idx, r in enumerate(ideal_rels, start=1) if r > 0)
    return (dcg / idcg) if idcg > 0.0 else 0.0


class TestLateInteractionReranker(unittest.TestCase):
    def test_nfc_safety_preserves_subscripts_superscripts_and_symbols(self) -> None:
        raw_query = "H₂O acceleration m·s⁻² angle α constant ℏ"
        tokens = tokenize_scientific_terms(raw_query)
        texts = {t.text for t in tokens}
        self.assertIn("H₂O", texts)
        self.assertIn("m·s⁻²", texts)
        self.assertIn("α", texts)
        self.assertIn("ℏ", texts)
        # Verify strictly NFC (not NFKC-corrupted into H2O / m·s-2)
        for tok in tokens:
            self.assertEqual(tok.text, unicodedata.normalize("NFC", tok.text))
        self.assertNotIn("H2O", texts)

        cands = [
            {"id": "d_chem", "text": "Water H₂O enthalpy and acceleration m·s⁻² with α and ℏ constants.", "score": 0.5},
            {"id": "d_noise", "text": "General historical essay about economics and literature.", "score": 0.5},
        ]
        reranked = late_interaction_rerank(raw_query, cands, alpha=0.5)
        self.assertEqual(reranked[0]["id"], "d_chem")
        matched = reranked[0]["matched_formula_terms"]
        self.assertIn("H₂O", matched)
        self.assertIn("m·s⁻²", matched)
        self.assertIn("α", matched)
        self.assertIn("ℏ", matched)

    def test_latex_to_unicode_and_si_unit_equivalence(self) -> None:
        s_maxwell = late_interaction_score(
            r"\nabla \cdot \mathbf{E}",
            "Gauss law for electric fields states ∇ · E = ρ / ε₀ in vacuum.",
        )
        s_distractor = late_interaction_score(
            r"\nabla \cdot \mathbf{E}",
            "Basic introduction to cellular biology and protein synthesis.",
        )
        self.assertGreater(s_maxwell, 0.85)
        self.assertLess(s_distractor, 0.15)

        s_hbar = late_interaction_score(r"\hbar \psi", "Schrodinger equation uses ℏ and wavefunction ψ.")
        self.assertGreater(s_hbar, 0.85)

        s_chem = late_interaction_score(r"\ce{H2O} kJ/mol", "Enthalpy of formation for H₂O is -285.8 kJ·mol⁻¹.")
        self.assertGreater(s_chem, 0.85)

        s_unit = late_interaction_score("gravity m/s²", "Standard Earth gravity equals 9.81 m·s⁻² at sea level.")
        self.assertGreater(s_unit, 0.80)

        s_rel = late_interaction_score("E=mc^2", "Mass-energy equivalence E = mc² in special relativity.")
        self.assertGreater(s_rel, 0.85)

    def test_vietnamese_diacritic_fidelity_beats_unaccented_noise(self) -> None:
        query = "phương trình đạo hàm lượng tử"
        score_exact_nfc = late_interaction_score(query, "Giải phương trình đạo hàm trong cơ học lượng tử.")
        score_unaccented = late_interaction_score(query, "Giai phuong trinh dao ham trong co hoc luong tu.")
        score_unrelated = late_interaction_score(query, "Phân tích tài chính và kế toán doanh nghiệp.")
        self.assertGreater(score_exact_nfc, score_unaccented)
        self.assertGreater(score_unaccented, 0.70)
        self.assertLess(score_unrelated, 0.15)

    def test_bilingual_vn_en_glossary_and_custom_glossary(self) -> None:
        self.assertIn("đồ thị tri thức", DEFAULT_BILINGUAL_GLOSSARY)
        cands = [
            {"id": "d_generic_1", "text": "Introduction to database indexing and B-tree storage engines.", "score": 0.5},
            {"id": "d_kg_en", "text": "Knowledge graph reasoning with entity triples and semantic citation paths.", "score": 0.5},
            {"id": "d_generic_2", "text": "Overview of operating system scheduling and memory paging.", "score": 0.5},
        ]
        reranked = late_interaction_rerank("đồ thị tri thức ngữ nghĩa trích dẫn", cands, alpha=0.5)
        self.assertEqual(reranked[0]["id"], "d_kg_en")
        self.assertGreater(reranked[0]["late_interaction_score"], 0.80)
        self.assertLess(reranked[-1]["late_interaction_score"], 0.15)

        # Reverse EN -> VN direction
        score_en_to_vn = late_interaction_score(
            "thermodynamics neural network",
            "Ứng dụng mạng nơ-ron mô phỏng nhiệt động lực học phân tử.",
        )
        self.assertGreater(score_en_to_vn, 0.80)

        # Custom bilingual glossary override
        score_custom = late_interaction_score(
            "quang phổ hồng ngoại",
            "Infrared spectroscopy characterizes vibrational modes of molecules.",
            bilingual_glossary={"quang phổ hồng ngoại": "infrared spectroscopy"},
        )
        self.assertGreater(score_custom, 0.80)

    def test_morphological_trigram_and_proximity_bonus(self) -> None:
        s_morph = late_interaction_score("differential equation", "Solving partial differential equations numerically.")
        self.assertGreater(s_morph, 0.75)

        s_close = late_interaction_score(
            r"\hbar \nabla \psi",
            "Equation starts with ℏ ∇ ψ directly adjacent for fast convergence.",
        )
        filler = " ".join(f"fillerword{i}" for i in range(40))
        s_far = late_interaction_score(
            r"\hbar \nabla \psi",
            f"Symbol ℏ appears here {filler} then ∇ appears {filler} and finally ψ at the end.",
        )
        self.assertGreater(s_close, s_far)

    def test_ndcg_at_10_lift_and_latency_benchmark_6_queries_30_candidates(self) -> None:
        distractors: List[Dict[str, Any]] = [
            {
                "id": f"dist_{i}",
                "text": f"Administrative seminar note {i} covering campus library hours, calendar policies, and archival workflows.",
                "score": 0.5,
            }
            for i in range(26)
        ]

        benchmark_queries: List[tuple[str, List[Dict[str, Any]], Dict[str, int]]] = [
            (
                r"\nabla \cdot \mathbf{E} điện từ",
                [
                    {"id": "rel_maxwell_1", "text": "Maxwell electromagnetic Gauss law: ∇ · E = ρ / ε₀.", "score": 0.5},
                    {"id": "rel_maxwell_2", "text": "Electromagnetic field divergence ∇ · E in dielectric media.", "score": 0.5},
                    {"id": "semi_maxwell", "text": "General survey of classical physics and waves.", "score": 0.5},
                    {"id": "noise_maxwell", "text": "Unrelated botany taxonomy review.", "score": 0.5},
                ],
                {"rel_maxwell_1": 3, "rel_maxwell_2": 2, "semi_maxwell": 1},
            ),
            (
                r"phương trình lượng tử \hbar \psi",
                [
                    {"id": "rel_qm_1", "text": "Quantum Schrodinger equation iℏ ∂ψ/∂t = Hψ for bound states.", "score": 0.5},
                    {"id": "rel_qm_2", "text": "Phương trình hàm sóng lượng tử với hằng số ℏ và ψ.", "score": 0.5},
                    {"id": "semi_qm", "text": "Introductory quantum mechanics lecture overview.", "score": 0.5},
                    {"id": "noise_qm", "text": "Medieval history of maritime trade routes.", "score": 0.5},
                ],
                {"rel_qm_1": 3, "rel_qm_2": 3, "semi_qm": 1},
            ),
            (
                "đồ thị tri thức ngữ nghĩa trích dẫn",
                [
                    {"id": "rel_kg_1", "text": "Knowledge graph semantic citation network with PageRank traversal.", "score": 0.5},
                    {"id": "rel_kg_2", "text": "Xây dựng đồ thị tri thức cho tìm kiếm ngữ nghĩa và trích dẫn khoa học.", "score": 0.5},
                    {"id": "semi_kg", "text": "Citation indexing guidelines for academic journals.", "score": 0.5},
                    {"id": "noise_kg", "text": "Soil moisture dynamics in tropical agriculture.", "score": 0.5},
                ],
                {"rel_kg_1": 3, "rel_kg_2": 3, "semi_kg": 1},
            ),
            (
                r"\ce{H2O} nhiệt động lực học kJ/mol",
                [
                    {"id": "rel_th_1", "text": "Thermodynamics of H₂O phase transitions with enthalpy 40.7 kJ·mol⁻¹.", "score": 0.5},
                    {"id": "rel_th_2", "text": "Nhiệt động lực học phản ứng phân ly H₂O đo theo kJ/mol.", "score": 0.5},
                    {"id": "semi_th", "text": "Heat capacity tables for liquid solvents.", "score": 0.5},
                    {"id": "noise_th", "text": "Macroeconomic inflation forecasting models.", "score": 0.5},
                ],
                {"rel_th_1": 3, "rel_th_2": 3, "semi_th": 1},
            ),
            (
                r"tích phân đạo hàm \int \sum",
                [
                    {"id": "rel_calc_1", "text": "Riemann integral ∫ and infinite series ∑ with derivative convergence tests.", "score": 0.5},
                    {"id": "rel_calc_2", "text": "Ứng dụng tích phân ∫ và đạo hàm trong giải tích số.", "score": 0.5},
                    {"id": "semi_calc", "text": "Calculus exercises on limits and continuity.", "score": 0.5},
                    {"id": "noise_calc", "text": "Urban transportation zoning regulations.", "score": 0.5},
                ],
                {"rel_calc_1": 3, "rel_calc_2": 3, "semi_calc": 1},
            ),
            (
                "mạng nơ-ron ma trận xác suất E=mc^2",
                [
                    {"id": "rel_ml_1", "text": "Neural network probability matrix models applied to relativity E = mc² datasets.", "score": 0.5},
                    {"id": "rel_ml_2", "text": "Huấn luyện mạng nơ-ron với ma trận xác suất và phương trình E=mc^2.", "score": 0.5},
                    {"id": "semi_ml", "text": "Linear algebra matrix multiplication benchmarks.", "score": 0.5},
                    {"id": "noise_ml", "text": "Architectural acoustics in concert halls.", "score": 0.5},
                ],
                {"rel_ml_1": 3, "rel_ml_2": 3, "semi_ml": 1},
            ),
        ]

        baseline_ndcgs: List[float] = []
        reranked_ndcgs: List[float] = []
        latencies_ms: List[float] = []

        for query, specific_cands, rel_map in benchmark_queries:
            # Place distractors ahead of relevant docs with identical flat baseline scores (0.5)
            pool = [dict(d) for d in distractors] + [dict(c) for c in specific_cands]
            self.assertEqual(len(pool), 30)
            baseline_ndcgs.append(_ndcg_at_k([c["id"] for c in pool], rel_map, k=10))

            t0 = time.perf_counter()
            out = late_interaction_rerank(query, pool, top_k=10, alpha=0.45)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            latencies_ms.append(elapsed_ms)
            reranked_ndcgs.append(_ndcg_at_k([c["id"] for c in out], rel_map, k=10))

        mean_base = sum(baseline_ndcgs) / len(baseline_ndcgs)
        mean_reranked = sum(reranked_ndcgs) / len(reranked_ndcgs)
        max_latency_ms = max(latencies_ms)

        self.assertGreater(mean_reranked, mean_base + 0.50)
        self.assertGreaterEqual(mean_reranked, 0.90)
        self.assertLess(max_latency_ms, 20.0)

    def test_hybrid_search_wires_late_interaction_and_multi_hop_triples_safely(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_file = Path(tmp) / "rag_v130.db"
            with StorageDB(db_file) as db:
                uid_kg = _seed_doc(
                    db,
                    "it_kg_en",
                    "Knowledge_Graph_EN.md",
                    "Knowledge graph semantic reasoning and citation retrieval with ∇ · E and H₂O.",
                    language="en",
                )
                uid_qm = _seed_doc(
                    db,
                    "it_qm_vi",
                    "Luong_Tu_VI.md",
                    "Cơ học lượng tử hàm sóng ψ và hằng số Planck ℏ trong phương trình Schrodinger.",
                    language="vi",
                )
                _seed_doc(
                    db,
                    "it_misc",
                    "General_Notes.md",
                    "Administrative meeting notes and general library schedule.",
                    language="en",
                )
                index_embeddings(db=db, provider="local_tfidf")

                # 1. Backward compatible when late_interaction=False (default)
                res_default = hybrid_search("lượng tử Schrodinger", db=db, limit=5)
                self.assertTrue(res_default["ok"])
                self.assertFalse(res_default["late_interaction"])
                self.assertFalse(res_default["multi_hop_triples"])
                self.assertEqual(res_default["results"][0]["item_id"], "it_qm_vi")
                self.assertNotIn("late_interaction_score", res_default["results"][0])

                # 2. late_interaction=True attaches late_interaction_score & matched_formula_terms
                res_li = hybrid_search(r"lượng tử \hbar \psi", db=db, limit=5, late_interaction=True)
                self.assertTrue(res_li["ok"])
                self.assertTrue(res_li["late_interaction"])
                self.assertEqual(res_li["results"][0]["item_id"], "it_qm_vi")
                self.assertIn("late_interaction_score", res_li["results"][0])
                self.assertIn("matched_formula_terms", res_li["results"][0])
                self.assertGreater(res_li["results"][0]["late_interaction_score"], 0.70)

                # 3. multi_hop_triples=True with 0 rows in kg_triples -> graceful no-op fallback
                res_mh_empty = hybrid_search("Knowledge graph", db=db, limit=5, multi_hop_triples=True)
                self.assertTrue(res_mh_empty["ok"])
                self.assertTrue(res_mh_empty["multi_hop_triples"])
                self.assertFalse(res_mh_empty["multi_hop_triples_applied"])
                self.assertGreaterEqual(res_mh_empty["count"], 1)

                # 4. Populate kg_triples and verify multi_hop_triples=True boosts linked doc cleanly
                with db._lock:
                    db._conn.execute(
                        "INSERT INTO kg_triples(head_entity, relation, tail_entity, doc_uid, confidence) "
                        "VALUES (?, ?, ?, ?, ?)",
                        ("knowledge graph", "uses", "semantic reasoning", uid_kg, 0.95),
                    )
                    db._conn.execute(
                        "INSERT INTO kg_triples(head_entity, relation, tail_entity, doc_uid, confidence) "
                        "VALUES (?, ?, ?, ?, ?)",
                        ("semantic reasoning", "links_to", "schrodinger", uid_qm, 0.90),
                    )
                    db._conn.commit()
                res_mh = hybrid_search("Knowledge graph", db=db, limit=5, multi_hop_triples=True, late_interaction=True)
                self.assertTrue(res_mh["ok"])
                self.assertTrue(res_mh["multi_hop_triples_applied"])
                self.assertEqual(res_mh["results"][0]["item_id"], "it_kg_en")
                self.assertIn("multi_hop_score", res_mh["results"][0])


if __name__ == "__main__":
    unittest.main()
