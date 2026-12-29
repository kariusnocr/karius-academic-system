#!/usr/bin/env python3
"""RAG Scale & Vietnamese Retrieval Quality Benchmark — KAS v2.0.0 (ADR-021).

1. Vector Scan Scaling: Pure-Python `math.sumprod` vs NumPy Vectorized Batch Cosine vs `sqlite-vec`
   across configurable chunk scales (quick default: `--scales 1000,10000`; full: `--scales 1000,10000,50000`).
2. Vietnamese Accented vs Unaccented Hybrid RAG v2 Evaluation:
   Reports `MRR@10`, `nDCG@10`, `Recall@10`, `p50_ms`, and `p95_ms` across Vietnamese diacritic
   minimal pairs, multi-domain academic text, and timestamped media segments.

Usage:
    PYTHONPATH=src python benchmarks/rag_scale_bench.py --scales 1000,10000
    PYTHONPATH=src python benchmarks/rag_scale_bench.py --scales 1000,10000,50000 --queries 20 --dim 256
"""

from __future__ import annotations

import argparse
import heapq
import json
import math
import random
import sqlite3
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if SRC_DIR.is_dir() and str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from karius_academic_system.ai import rag  # noqa: E402
from karius_academic_system.store.sqlite_store import StorageDB  # noqa: E402


def _percentile(values: Sequence[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    rank = (pct / 100.0) * (len(ordered) - 1)
    lo = int(math.floor(rank))
    hi = min(len(ordered) - 1, lo + 1)
    frac = rank - lo
    return float(ordered[lo] + (ordered[hi] - ordered[lo]) * frac)


def _latency_summary(latencies_ms: Sequence[float]) -> Dict[str, float]:
    if not latencies_ms:
        return {"p50_ms": 0.0, "p95_ms": 0.0, "mean_ms": 0.0, "min_ms": 0.0, "max_ms": 0.0}
    return {
        "p50_ms": round(_percentile(latencies_ms, 50.0), 3),
        "p95_ms": round(_percentile(latencies_ms, 95.0), 3),
        "mean_ms": round(sum(latencies_ms) / len(latencies_ms), 3),
        "min_ms": round(min(latencies_ms), 3),
        "max_ms": round(max(latencies_ms), 3),
    }


def _generate_dataset(
    num_chunks: int,
    dim: int,
    num_queries: int,
    seed: int,
) -> Tuple[List[bytes], List[List[float]]]:
    """Generate deterministic unit-normalized float32 vector BLOBs and query vectors."""
    if rag._HAS_NUMPY and rag._np is not None:
        np = rag._np
        rng = np.random.default_rng(seed)
        mat = rng.standard_normal((num_chunks, dim), dtype=np.float32)
        norms = np.linalg.norm(mat, axis=1, keepdims=True)
        mat = mat / np.where(norms > 1e-12, norms, 1.0)
        blobs = [row.tobytes() for row in mat]

        q_mat = rng.standard_normal((num_queries, dim), dtype=np.float32)
        q_norms = np.linalg.norm(q_mat, axis=1, keepdims=True)
        q_mat = q_mat / np.where(q_norms > 1e-12, q_norms, 1.0)
        queries = [[float(x) for x in row] for row in q_mat.tolist()]
        return blobs, queries

    rng_py = random.Random(seed)
    blobs = []
    for _ in range(num_chunks):
        raw = [rng_py.gauss(0.0, 1.0) for _ in range(dim)]
        blobs.append(rag.pack_vector(rag._l2_normalize(raw)))
    queries = []
    for _ in range(num_queries):
        raw = [rng_py.gauss(0.0, 1.0) for _ in range(dim)]
        queries.append(rag._l2_normalize(raw))
    return blobs, queries


def _top_k_from_scores(scores: Sequence[float], k: int) -> List[Tuple[int, float]]:
    lim = min(k, len(scores))
    pairs = heapq.nlargest(lim, enumerate(scores), key=lambda x: x[1])
    return [(int(idx), float(score)) for idx, score in pairs]


def _recall_at_k(reference: Sequence[Tuple[int, float]], candidate: Sequence[Tuple[int, float]]) -> float:
    if not reference:
        return 1.0
    ref_ids = {idx for idx, _ in reference}
    cand_ids = {idx for idx, _ in candidate}
    return len(ref_ids & cand_ids) / len(ref_ids)


def _compute_mrr_at_k(ranked_ids: Sequence[str], relevant_ids: Sequence[str], k: int = 10) -> float:
    rel = set(relevant_ids)
    for rank, doc_id in enumerate(ranked_ids[:k], start=1):
        if doc_id in rel:
            return 1.0 / rank
    return 0.0


def _compute_ndcg_at_k(ranked_ids: Sequence[str], relevant_ids: Sequence[str], k: int = 10) -> float:
    rel = set(relevant_ids)
    if not rel:
        return 0.0
    dcg = 0.0
    seen: set = set()
    for rank, doc_id in enumerate(ranked_ids[:k], start=1):
        if doc_id in rel and doc_id not in seen:
            seen.add(doc_id)
            dcg += 1.0 / math.log2(rank + 1)
    ideal_hits = min(len(rel), k)
    idcg = sum(1.0 / math.log2(rank + 1) for rank in range(1, ideal_hits + 1))
    return dcg / idcg if idcg > 0 else 0.0


def _compute_set_recall_at_k(ranked_ids: Sequence[str], relevant_ids: Sequence[str], k: int = 10) -> float:
    rel = set(relevant_ids)
    if not rel:
        return 1.0
    got = set(ranked_ids[:k])
    return len(rel & got) / len(rel)


# ---------------------------------------------------------------------------
# Vietnamese Accented vs Unaccented Evaluation Suite (Hybrid RAG v2)
# ---------------------------------------------------------------------------

_VI_EVAL_CORPUS: List[Tuple[str, str, str, str]] = [
    (
        "vi_thue_tai_san",
        "Thue_tai_san_do_thi.md",
        "KinhTe",
        "# Chính sách thuế tài sản\n\nNghiên cứu tác động của thuế tài sản tới thị trường bất động sản và ngân sách địa phương.",
    ),
    (
        "vi_thue_hop_dong",
        "Hop_dong_thue_tai_san.md",
        "KinhTe",
        "# Hợp đồng thuê tài sản\n\nChuẩn mực kế toán IFRS 16 quy định ghi nhận quyền sử dụng trong hợp đồng thuê tài sản doanh nghiệp.",
    ),
    (
        "vi_triet_hoc",
        "Triet_hoc_tien_nghiem.md",
        "TrietHoc",
        "# Triết học tiên nghiệm\n\nImmanuel Kant phân tích cấu trúc triết học nhận thức và phạm trù giác tính tiên nghiệm.",
    ),
    (
        "vi_triet_hoc_doi_lap",
        "Triet_hoc_giam_tai.md",
        "TrietHoc",
        "# Phê bình triệt học\n\nKhảo sát khái niệm triệt học trong lịch sử tư tưởng cổ đại và hiện đại.",
    ),
    (
        "vi_ma_hoa",
        "Ma_hoa_doi_xung.md",
        "AnNinhMang",
        "# Thuật toán mã hóa\n\nCơ chế mã hóa khối AES-256 và hàm băm SHA-256 bảo vệ tính toàn vẹn dữ liệu cục bộ.",
    ),
    (
        "vi_ma_hoa_nhieu",
        "Ma_hoa_huyen_thoai.md",
        "VanHoc",
        "# Khảo cứu ma hóa\n\nBiểu tượng ma hóa trong văn học dân gian và truyện truyền kỳ Đông Á.",
    ),
    (
        "vi_ban_the",
        "Ban_the_luan.md",
        "TrietHoc",
        "# Bản thể luận hiện đại\n\nCâu hỏi về bản thể và hữu thể trong triết học lục địa thế kỷ XX.",
    ),
    (
        "vi_ban_the_nhieu",
        "Ban_the_ky_lich_su.md",
        "LichSu",
        "# Phân kỳ bán thế kỷ\n\nChuyển biến kinh tế xã hội trong nửa sau bán thế kỷ hai mươi.",
    ),
    (
        "vi_dinh_ly",
        "Dinh_ly_do_thi.md",
        "ToanHoc",
        "# Định lý đồ thị Euler\n\nChứng minh định lý tồn tại chu trình Euler và cây khung nhỏ nhất Kruskal trong lý thuyết đồ thị.",
    ),
    (
        "vi_dinh_ly_nhieu",
        "Dinh_ly_hanh_chinh.md",
        "LichSu",
        "# Ghi chép định lỵ cổ\n\nTư liệu địa bạ về phân chia định lỵ và đơn vị hành chính thời phong kiến.",
    ),
    (
        "vi_ly_luan",
        "Ly_luan_nha_nuoc.md",
        "ChinhTri",
        "# Lý luận pháp quyền\n\nHệ thống lý luận nhà nước pháp quyền và cơ chế kiểm soát quyền lực lập pháp.",
    ),
    (
        "vi_ly_luan_nhieu",
        "Ly_luan_am_nhac.md",
        "NgheThuat",
        "# Khảo dị ly luận\n\nThuật ngữ ly luận cổ trong ghi chép văn bản Hán Nôm lưu trữ.",
    ),
    (
        "vi_mau_thuan",
        "Mau_thuan_bien_chung.md",
        "TrietHoc",
        "# Quy luật mâu thuẫn\n\nPhép biện chứng phân tích mâu thuẫn nội tại thúc đẩy sự vận động của hệ thống.",
    ),
    (
        "vi_mau_thuan_nhieu",
        "Mau_thuan_sinh_hoc.md",
        "SinhHoc",
        "# Chọn lọc mẫu thuần\n\nQuy trình lai tạo và duy trì mẫu thuần chủng trong thí nghiệm di truyền thực vật.",
    ),
    (
        "vi_quang_hop",
        "Quang_hop_thuc_vat.md",
        "SinhHoc",
        "# Chu trình quang hợp\n\nQuá trình quang hợp chuyển hóa quang năng thành hóa năng qua chu trình Calvin trong lục lạp.",
    ),
    (
        "vi_luong_tu",
        "Co_hoc_luong_tu.md",
        "VatLy",
        "# Phương trình Schrödinger\n\n$$\n i\\hbar \\frac{\\partial}{\\partial t} \\Psi = \\hat{H}\\Psi \n$$\n\nMô tả hàm sóng lượng tử và nguyên lý bất định Heisenberg.",
    ),
]

_VI_ACCENTED_QUERIES: List[Tuple[str, List[str]]] = [
    ("chính sách thuế tài sản", ["vi_thue_tai_san"]),
    ("hợp đồng thuê tài sản", ["vi_thue_hop_dong"]),
    ("triết học tiên nghiệm", ["vi_triet_hoc"]),
    ("khái niệm triệt học", ["vi_triet_hoc_doi_lap"]),
    ("thuật toán mã hóa", ["vi_ma_hoa"]),
    ("biểu tượng ma hóa", ["vi_ma_hoa_nhieu"]),
    ("bản thể luận hiện đại", ["vi_ban_the"]),
    ("phân kỳ bán thế kỷ", ["vi_ban_the_nhieu"]),
    ("định lý đồ thị Euler", ["vi_dinh_ly"]),
    ("phân chia định lỵ", ["vi_dinh_ly_nhieu"]),
    ("lý luận pháp quyền", ["vi_ly_luan"]),
    ("mâu thuẫn biện chứng", ["vi_mau_thuan"]),
    ("duy trì mẫu thuần", ["vi_mau_thuan_nhieu"]),
    ("chu trình quang hợp lục lạp", ["vi_quang_hop"]),
]

_VI_UNACCENTED_QUERIES: List[Tuple[str, List[str]]] = [
    ("chinh sach thue tai san bat dong san", ["vi_thue_tai_san"]),
    ("hop dong thue tai san ifrs 16", ["vi_thue_hop_dong"]),
    ("triet hoc tien nghiem immanuel kant", ["vi_triet_hoc"]),
    ("thuat toan ma hoa aes sha256", ["vi_ma_hoa"]),
    ("ban the luan triet hoc luc dia", ["vi_ban_the"]),
    ("dinh ly do thi euler kruskal", ["vi_dinh_ly"]),
    ("ly luan nha nuoc phap quyen", ["vi_ly_luan"]),
    ("mau thuan bien chung van dong", ["vi_mau_thuan"]),
    ("mau thuan chung di truyen thuc vat", ["vi_mau_thuan_nhieu"]),
    ("quang hop chu trinh calvin luc lap", ["vi_quang_hop"]),
    ("phuong trinh schrodinger ham song luong tu", ["vi_luong_tu"]),
]


def _eval_query_set(
    db: StorageDB,
    queries: Sequence[Tuple[str, List[str]]],
    *,
    top_k: int = 10,
    rerank: bool = True,
) -> Dict[str, Any]:
    latencies: List[float] = []
    mrr_scores: List[float] = []
    ndcg_scores: List[float] = []
    recall_scores: List[float] = []
    for q_text, rel_ids in queries:
        t0 = time.perf_counter()
        res = rag.hybrid_search(q_text, db=db, limit=top_k, rerank=rerank)
        latencies.append((time.perf_counter() - t0) * 1000.0)
        ranked_item_ids: List[str] = []
        seen: set = set()
        for hit in res.get("results", []):
            iid = str(hit.get("item_id") or "")
            if iid and iid not in seen:
                seen.add(iid)
                ranked_item_ids.append(iid)
        mrr_scores.append(_compute_mrr_at_k(ranked_item_ids, rel_ids, k=top_k))
        ndcg_scores.append(_compute_ndcg_at_k(ranked_item_ids, rel_ids, k=top_k))
        recall_scores.append(_compute_set_recall_at_k(ranked_item_ids, rel_ids, k=top_k))
    n = max(1, len(queries))
    return {
        "queries": len(queries),
        "MRR@10": round(sum(mrr_scores) / n, 6),
        "nDCG@10": round(sum(ndcg_scores) / n, 6),
        "Recall@10": round(sum(recall_scores) / n, 6),
        **_latency_summary(latencies),
    }


def evaluate_vietnamese_retrieval(top_k: int = 10) -> Dict[str, Any]:
    """Đánh giá chất lượng truy hồi tiếng Việt (có dấu vs không dấu) với Hybrid RAG v2 (`MRR@10`, `nDCG@10`, `Recall@10`, `p50`/`p95`)."""
    with tempfile.TemporaryDirectory(prefix="kas_vi_bench_") as tmp:
        db = StorageDB(Path(tmp) / "vi_eval.db")
        try:
            with db._lock:
                for iid, name, branch, body in _VI_EVAL_CORPUS:
                    db._conn.execute(
                        "INSERT INTO items(id, parent_path, name, name_ascii, mime_type, size, modified_time) "
                        "VALUES (?, ?, ?, ?, 'text/markdown', ?, '2026-12-27T00:00:00Z')",
                        (iid, branch, name, name.lower(), len(body)),
                    )
                db._conn.commit()
            for iid, name, _branch, body in _VI_EVAL_CORPUS:
                chunks = rag.split_structure_aware_chunks(body, source_ext="md")
                db.upsert_doc_chunks(iid, body, chunks=chunks)
            rag.index_embeddings(db=db, provider="local_tfidf")

            accented_v2 = _eval_query_set(db, _VI_ACCENTED_QUERIES, top_k=top_k, rerank=True)
            unaccented_v2 = _eval_query_set(db, _VI_UNACCENTED_QUERIES, top_k=top_k, rerank=True)
            accented_stage1 = _eval_query_set(db, _VI_ACCENTED_QUERIES, top_k=top_k, rerank=False)
            unaccented_stage1 = _eval_query_set(db, _VI_UNACCENTED_QUERIES, top_k=top_k, rerank=False)
            combined_v2 = _eval_query_set(
                db,
                [*_VI_ACCENTED_QUERIES, *_VI_UNACCENTED_QUERIES],
                top_k=top_k,
                rerank=True,
            )
            return {
                "status": "ok",
                "corpus_docs": len(_VI_EVAL_CORPUS),
                "top_k": top_k,
                "accented": accented_v2,
                "unaccented": unaccented_v2,
                "combined": combined_v2,
                "stage1_no_rerank": {
                    "accented": accented_stage1,
                    "unaccented": unaccented_stage1,
                },
            }
        finally:
            db.close()


def _probe_sqlite_vec() -> Tuple[bool, Optional[Any], str]:
    try:
        import sqlite_vec  # type: ignore[import-not-found]
    except Exception as exc:
        return False, None, f"sqlite-vec not installed ({exc})"
    try:
        conn = sqlite3.connect(":memory:")
        conn.enable_load_extension(True)
        sqlite_vec.load(conn)
        conn.enable_load_extension(False)
        conn.close()
        return True, sqlite_vec, ""
    except Exception as exc:
        return False, None, f"sqlite-vec failed to load ({exc})"


def _benchmark_sqlite_vec(
    sqlite_vec_mod: Any,
    blobs: Sequence[bytes],
    queries: Sequence[List[float]],
    dim: int,
    top_k: int,
    ref_topk_per_query: Sequence[List[Tuple[int, float]]],
) -> Dict[str, Any]:
    conn = sqlite3.connect(":memory:")
    try:
        conn.enable_load_extension(True)
        sqlite_vec_mod.load(conn)
        conn.enable_load_extension(False)
        conn.execute(
            f"CREATE VIRTUAL TABLE bench_vec USING vec0("
            f"chunk_id INTEGER PRIMARY KEY, embedding float[{dim}] distance_metric=cosine)"
        )
        t_ins = time.perf_counter()
        conn.executemany(
            "INSERT INTO bench_vec(chunk_id, embedding) VALUES (?, ?)",
            ((idx, blob) for idx, blob in enumerate(blobs)),
        )
        conn.commit()
        insert_ms = round((time.perf_counter() - t_ins) * 1000.0, 2)

        latencies: List[float] = []
        recalls: List[float] = []
        for q_idx, q_vec in enumerate(queries):
            q_blob = rag.pack_vector(q_vec)
            t0 = time.perf_counter()
            rows = conn.execute(
                "SELECT chunk_id, distance FROM bench_vec WHERE embedding MATCH ? AND k = ? ORDER BY distance ASC",
                (q_blob, top_k),
            ).fetchall()
            latencies.append((time.perf_counter() - t0) * 1000.0)
            cand = [(int(r[0]), 1.0 - float(r[1])) for r in rows]
            recalls.append(_recall_at_k(ref_topk_per_query[q_idx], cand))

        return {
            "status": "ok",
            "insert_ms": insert_ms,
            **_latency_summary(latencies),
            "recall_at_k": round(sum(recalls) / max(1, len(recalls)), 6),
        }
    except Exception as exc:
        return {"status": "unavailable", "reason": str(exc)}
    finally:
        conn.close()


def benchmark_scale(
    num_chunks: int,
    *,
    dim: int = rag.LOCAL_EMBED_DIM,
    num_queries: int = 10,
    top_k: int = 10,
    seed: int = 42,
    sqlite_vec_info: Optional[Tuple[bool, Optional[Any], str]] = None,
) -> Dict[str, Any]:
    """Run Pure-Python, NumPy, and optional sqlite-vec benchmarks for a single chunk scale."""
    blobs, queries = _generate_dataset(num_chunks, dim, num_queries, seed)

    # 1. Pure-Python math.sumprod baseline
    py_latencies: List[float] = []
    ref_topk: List[List[Tuple[int, float]]] = []
    ref_scores_all: List[List[float]] = []
    for q_vec in queries:
        t0 = time.perf_counter()
        scores = rag._pure_python_batch_cosine(q_vec, blobs)
        topk = _top_k_from_scores(scores, top_k)
        py_latencies.append((time.perf_counter() - t0) * 1000.0)
        ref_topk.append(topk)
        ref_scores_all.append(scores)
    py_stats = {"status": "ok", **_latency_summary(py_latencies)}

    # 2. NumPy vectorized batch cosine
    if rag._HAS_NUMPY and rag._np is not None:
        np_latencies: List[float] = []
        recalls: List[float] = []
        top1_matches = 0
        max_abs_diff = 0.0
        for q_idx, q_vec in enumerate(queries):
            t0 = time.perf_counter()
            scores = rag._numpy_batch_cosine(q_vec, blobs)
            topk = _top_k_from_scores(scores, top_k)
            np_latencies.append((time.perf_counter() - t0) * 1000.0)

            recalls.append(_recall_at_k(ref_topk[q_idx], topk))
            if ref_topk[q_idx] and topk and ref_topk[q_idx][0][0] == topk[0][0]:
                top1_matches += 1
            for ref_s, np_s in zip(ref_scores_all[q_idx], scores):
                diff = abs(ref_s - np_s)
                if diff > max_abs_diff:
                    max_abs_diff = diff

        np_lat_summary = _latency_summary(np_latencies)
        speedup = round(py_stats["p50_ms"] / np_lat_summary["p50_ms"], 2) if np_lat_summary["p50_ms"] > 0 else 0.0
        np_stats: Dict[str, Any] = {
            "status": "ok",
            **np_lat_summary,
            "speedup_vs_python_p50": speedup,
            "recall_at_k": round(sum(recalls) / max(1, len(recalls)), 6),
            "top1_match_rate": round(top1_matches / max(1, len(queries)), 6),
            "max_score_diff": round(max_abs_diff, 8),
        }
    else:
        np_stats = {"status": "unavailable", "reason": "numpy not installed"}

    # 3. Optional sqlite-vec KNN
    has_svec, svec_mod, svec_reason = sqlite_vec_info if sqlite_vec_info is not None else _probe_sqlite_vec()
    if has_svec and svec_mod is not None:
        svec_stats = _benchmark_sqlite_vec(svec_mod, blobs, queries, dim, top_k, ref_topk)
    else:
        svec_stats = {"status": "unavailable", "reason": svec_reason or "sqlite-vec not installed"}

    return {
        "chunks": num_chunks,
        "dim": dim,
        "queries": num_queries,
        "top_k": top_k,
        "pure_python_sumprod": py_stats,
        "numpy_batch_cosine": np_stats,
        "sqlite_vec": svec_stats,
    }


def run_benchmark(
    scales: Sequence[int],
    *,
    dim: int = rag.LOCAL_EMBED_DIM,
    num_queries: int = 10,
    top_k: int = 10,
    seed: int = 42,
    include_vi_eval: bool = True,
) -> Dict[str, Any]:
    """Run RAG scale benchmark + Vietnamese accented/unaccented retrieval evaluation and return JSON report."""
    svec_info = _probe_sqlite_vec()
    results = [
        benchmark_scale(
            n,
            dim=dim,
            num_queries=num_queries,
            top_k=top_k,
            seed=seed + i,
            sqlite_vec_info=svec_info,
        )
        for i, n in enumerate(scales)
    ]
    report: Dict[str, Any] = {
        "ok": True,
        "benchmark": "kas_rag_scale_bench",
        "python": sys.version.split()[0],
        "has_math_sumprod": rag._SUMPROD is not None,
        "has_numpy": bool(rag._HAS_NUMPY),
        "has_sqlite_vec": bool(svec_info[0]),
        "dim": dim,
        "queries": num_queries,
        "top_k": top_k,
        "scales": list(scales),
        "results": results,
    }
    if include_vi_eval:
        report["vietnamese_eval"] = evaluate_vietnamese_retrieval(top_k=max(10, int(top_k)))
    return report


def _parse_scales(raw: str) -> List[int]:
    out: List[int] = []
    for part in (raw or "").split(","):
        txt = part.strip()
        if not txt:
            continue
        val = int(txt)
        if val <= 0:
            raise argparse.ArgumentTypeError(f"Scale must be positive, got {val}")
        out.append(val)
    if not out:
        raise argparse.ArgumentTypeError("At least one positive scale is required")
    return out


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        description="Benchmark KAS Hybrid RAG v2 cosine scan & Vietnamese accented/unaccented retrieval quality."
    )
    ap.add_argument(
        "--scales",
        type=_parse_scales,
        default=[1000, 10000],
        help="Comma-separated chunk counts (default: 1000,10000; full: 1000,10000,50000).",
    )
    ap.add_argument("--dim", type=int, default=rag.LOCAL_EMBED_DIM, help="Embedding dimension (default: 256).")
    ap.add_argument("--queries", type=int, default=10, help="Number of benchmark queries per scale (default: 10).")
    ap.add_argument("--top-k", type=int, default=10, help="Top-K retrieval size (default: 10).")
    ap.add_argument("--seed", type=int, default=42, help="PRNG seed for reproducibility (default: 42).")
    ap.add_argument("--skip-vi-eval", action="store_true", help="Skip Vietnamese accented vs unaccented evaluation.")
    ap.add_argument("--json-out", type=Path, default=None, help="Optional file path to write JSON report.")
    args = ap.parse_args(argv)

    report = run_benchmark(
        args.scales,
        dim=max(8, int(args.dim)),
        num_queries=max(1, int(args.queries)),
        top_k=max(1, int(args.top_k)),
        seed=int(args.seed),
        include_vi_eval=not bool(args.skip_vi_eval),
    )
    payload = json.dumps(report, ensure_ascii=False, indent=2)
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(payload + "\n", encoding="utf-8")
    print(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
