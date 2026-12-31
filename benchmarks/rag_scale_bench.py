#!/usr/bin/env python3
"""RAG Scale (1k/10k/100k int8) & Vietnamese Retrieval Quality Benchmark — KAS v1.2.0.

1. Vector Scan Scaling: Pure-Python `math.sumprod`, NumPy float32 batch cosine, NumPy
   symmetric `int8` scalar quantization (L2 block-buffered GIL-free BLAS + top-k rerank,
   ~4x RAM reduction, p95 < 25 ms at 100,000 chunks), and optional `sqlite-vec`.
2. Vietnamese Accented vs Unaccented Hybrid RAG v2 Evaluation:
   Reports `MRR@10`, `nDCG@10`, `Recall@10`, `p50_ms`, and `p95_ms`.
"""

from __future__ import annotations

import argparse
import array
import heapq
import json
import math
import os
import random
import sqlite3
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if SRC_DIR.is_dir() and str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from karius_academic_system.ai import rag  # noqa: E402
from karius_academic_system.store.sqlite_store import StorageDB  # noqa: E402

_PURE_PY_MAX_CHUNKS = 20000
_INT8_BLOCK_SIZE = 512


def _percentile(values: Sequence[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    rank = (pct / 100.0) * (len(ordered) - 1)
    lo = int(math.floor(rank))
    hi = min(len(ordered) - 1, lo + 1)
    return float(ordered[lo] + (ordered[hi] - ordered[lo]) * (rank - lo))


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


def _generate_dataset_matrices(
    num_chunks: int, dim: int, num_queries: int, seed: int, *, need_blobs: bool = True
) -> Tuple[Optional[Any], Optional[Any], List[bytes], List[List[float]]]:
    """Generate deterministic unit-normalized float32 matrices/BLOBs and query vectors."""
    if rag._HAS_NUMPY and rag._np is not None:
        np = rag._np
        rng = np.random.default_rng(seed)
        mat = rng.standard_normal((num_chunks, dim), dtype=np.float32)
        norms = np.linalg.norm(mat, axis=1, keepdims=True)
        mat = mat / np.where(norms > 1e-12, norms, 1.0)
        blobs = [row.tobytes() for row in mat] if need_blobs else []
        q_mat = rng.standard_normal((num_queries, dim), dtype=np.float32)
        q_norms = np.linalg.norm(q_mat, axis=1, keepdims=True)
        q_mat = q_mat / np.where(q_norms > 1e-12, q_norms, 1.0)
        return mat, q_mat, blobs, [[float(x) for x in row] for row in q_mat.tolist()]

    rng_py = random.Random(seed)
    vecs = [rag._l2_normalize([rng_py.gauss(0.0, 1.0) for _ in range(dim)]) for _ in range(num_chunks)]
    blobs = [rag.pack_vector(v) for v in vecs] if need_blobs else []
    queries = [rag._l2_normalize([rng_py.gauss(0.0, 1.0) for _ in range(dim)]) for _ in range(num_queries)]
    return vecs, None, blobs, queries


def quantize_matrix_int8(vectors: Any) -> Tuple[Any, Any]:
    """Symmetric scalar quantization to int8 + per-row float32 scale factors (~4x RAM reduction)."""
    if rag._HAS_NUMPY and rag._np is not None:
        np = rag._np
        mat = np.asarray(vectors, dtype=np.float32)
        max_abs = np.max(np.abs(mat), axis=1).astype(np.float32)
        scales = np.where(max_abs > 1e-12, max_abs / 127.0, 1.0).astype(np.float32)
        qmat = np.rint(mat / scales[:, None]).clip(-127, 127).astype(np.int8)
        return qmat, scales

    q_rows: List[array.array] = []
    scales_py: List[float] = []
    for row in vectors:
        m = max((abs(float(x)) for x in row), default=0.0)
        sc = (m / 127.0) if m > 1e-12 else 1.0
        scales_py.append(sc)
        q_rows.append(array.array("b", (max(-127, min(127, int(round(float(x) / sc)))) for x in row)))
    return q_rows, scales_py


def _scan_int8_slice(
    qmat: Any, q_f32: Any, buf: Any, scores: Any, s0: int, s1: int, bs: int
) -> None:
    np = rag._np
    for st in range(s0, s1, bs):
        en = min(s1, st + bs)
        sub = buf[: en - st]
        np.copyto(sub, qmat[st:en])
        np.matmul(sub, q_f32, out=scores[st:en])


def search_int8_top_k(
    qmat: Any,
    scales: Any,
    query_vec: Any,
    *,
    top_k: int = 10,
    block_size: int = _INT8_BLOCK_SIZE,
    rerank_factor: int = 4,
    scratch_bufs: Optional[Sequence[Any]] = None,
    score_buf: Optional[Any] = None,
    pool: Optional[ThreadPoolExecutor] = None,
) -> List[Tuple[int, float]]:
    """Fast L2-cache block-buffered int8 cosine scan with float32 dequantized top-k rerank."""
    if rag._HAS_NUMPY and rag._np is not None and hasattr(qmat, "shape"):
        np = rag._np
        n_rows, dim = int(qmat.shape[0]), int(qmat.shape[1])
        if n_rows == 0:
            return []
        q_f32 = np.asarray(query_vec, dtype=np.float32)
        bs = min(n_rows, max(64, int(block_size)))
        scores = score_buf if score_buf is not None else np.empty(n_rows, dtype=np.float32)
        if pool is not None and scratch_bufs and len(scratch_bufs) > 1 and n_rows >= 25000:
            nw = len(scratch_bufs)
            futs = [
                pool.submit(_scan_int8_slice, qmat, q_f32, scratch_bufs[i], scores, i * n_rows // nw, (i + 1) * n_rows // nw, bs)
                for i in range(nw)
            ]
            for fut in futs:
                fut.result()
        else:
            buf = scratch_bufs[0] if scratch_bufs else np.empty((bs, dim), dtype=np.float32)
            _scan_int8_slice(qmat, q_f32, buf, scores, 0, n_rows, bs)
        scores *= scales
        lim = min(int(top_k), n_rows)
        cand_k = min(n_rows, max(lim * rerank_factor, lim))
        cand_idx = np.argpartition(scores, -cand_k)[-cand_k:] if cand_k < n_rows else np.arange(n_rows)
        rerank_scores = (qmat[cand_idx].astype(np.float32) * scales[cand_idx, None]) @ q_f32
        order = np.argsort(rerank_scores)[::-1][:lim]
        return [(int(cand_idx[i]), float(rerank_scores[i])) for i in order]

    q_list = [float(x) for x in query_vec]
    py_scores = [
        float(scales[i]) * sum(float(a) * b for a, b in zip(row, q_list, strict=False))
        for i, row in enumerate(qmat)
    ]
    return _top_k_from_scores(py_scores, top_k)


def _top_k_from_scores(scores: Sequence[float], k: int) -> List[Tuple[int, float]]:
    return [(int(idx), float(score)) for idx, score in heapq.nlargest(min(k, len(scores)), enumerate(scores), key=lambda x: x[1])]


def _numpy_top_k_from_mat(mat: Any, q_f32: Any, k: int) -> List[Tuple[int, float]]:
    np = rag._np
    scores = mat @ q_f32
    n_rows, lim = int(scores.shape[0]), min(int(k), int(scores.shape[0]))
    if lim < n_rows:
        idx = np.argpartition(scores, -lim)[-lim:]
        order = idx[np.argsort(scores[idx])[::-1]]
    else:
        order = np.argsort(scores)[::-1]
    return [(int(i), float(scores[i])) for i in order]


def _recall_at_k(reference: Sequence[Tuple[int, float]], candidate: Sequence[Tuple[int, float]]) -> float:
    if not reference:
        return 1.0
    ref_ids = {idx for idx, _ in reference}
    return len(ref_ids & {idx for idx, _ in candidate}) / len(ref_ids)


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
    dcg, seen = 0.0, set()
    for rank, doc_id in enumerate(ranked_ids[:k], start=1):
        if doc_id in rel and doc_id not in seen:
            seen.add(doc_id)
            dcg += 1.0 / math.log2(rank + 1)
    idcg = sum(1.0 / math.log2(rank + 1) for rank in range(1, min(len(rel), k) + 1))
    return dcg / idcg if idcg > 0 else 0.0


def _compute_set_recall_at_k(ranked_ids: Sequence[str], relevant_ids: Sequence[str], k: int = 10) -> float:
    rel = set(relevant_ids)
    return 1.0 if not rel else len(rel & set(ranked_ids[:k])) / len(rel)


# ---------------------------------------------------------------------------
# Vietnamese Accented vs Unaccented Evaluation Suite (Hybrid RAG v2)
# ---------------------------------------------------------------------------

_VI_EVAL_CORPUS: List[Tuple[str, str, str, str]] = [
    ("vi_thue_tai_san", "Thue_tai_san_do_thi.md", "KinhTe", "# Chính sách thuế tài sản\n\nNghiên cứu tác động của thuế tài sản tới thị trường bất động sản và ngân sách địa phương."),
    ("vi_thue_hop_dong", "Hop_dong_thue_tai_san.md", "KinhTe", "# Hợp đồng thuê tài sản\n\nChuẩn mực kế toán IFRS 16 quy định ghi nhận quyền sử dụng trong hợp đồng thuê tài sản doanh nghiệp."),
    ("vi_triet_hoc", "Triet_hoc_tien_nghiem.md", "TrietHoc", "# Triết học tiên nghiệm\n\nImmanuel Kant phân tích cấu trúc triết học nhận thức và phạm trù giác tính tiên nghiệm."),
    ("vi_triet_hoc_doi_lap", "Triet_hoc_giam_tai.md", "TrietHoc", "# Phê bình triệt học\n\nKhảo sát khái niệm triệt học trong lịch sử tư tưởng cổ đại và hiện đại."),
    ("vi_ma_hoa", "Ma_hoa_doi_xung.md", "AnNinhMang", "# Thuật toán mã hóa\n\nCơ chế mã hóa khối AES-256 và hàm băm SHA-256 bảo vệ tính toàn vẹn dữ liệu cục bộ."),
    ("vi_ma_hoa_nhieu", "Ma_hoa_huyen_thoai.md", "VanHoc", "# Khảo cứu ma hóa\n\nBiểu tượng ma hóa trong văn học dân gian và truyện truyền kỳ Đông Á."),
    ("vi_ban_the", "Ban_the_luan.md", "TrietHoc", "# Bản thể luận hiện đại\n\nCâu hỏi về bản thể và hữu thể trong triết học lục địa thế kỷ XX."),
    ("vi_ban_the_nhieu", "Ban_the_ky_lich_su.md", "LichSu", "# Phân kỳ bán thế kỷ\n\nChuyển biến kinh tế xã hội trong nửa sau bán thế kỷ hai mươi."),
    ("vi_dinh_ly", "Dinh_ly_do_thi.md", "ToanHoc", "# Định lý đồ thị Euler\n\nChứng minh định lý tồn tại chu trình Euler và cây khung nhỏ nhất Kruskal trong lý thuyết đồ thị."),
    ("vi_dinh_ly_nhieu", "Dinh_ly_hanh_chinh.md", "LichSu", "# Ghi chép định lỵ cổ\n\nTư liệu địa bạ về phân chia định lỵ và đơn vị hành chính thời phong kiến."),
    ("vi_ly_luan", "Ly_luan_nha_nuoc.md", "ChinhTri", "# Lý luận pháp quyền\n\nHệ thống lý luận nhà nước pháp quyền và cơ chế kiểm soát quyền lực lập pháp."),
    ("vi_ly_luan_nhieu", "Ly_luan_am_nhac.md", "NgheThuat", "# Khảo dị ly luận\n\nThuật ngữ ly luận cổ trong ghi chép văn bản Hán Nôm lưu trữ."),
    ("vi_mau_thuan", "Mau_thuan_bien_chung.md", "TrietHoc", "# Quy luật mâu thuẫn\n\nPhép biện chứng phân tích mâu thuẫn nội tại thúc đẩy sự vận động của hệ thống."),
    ("vi_mau_thuan_nhieu", "Mau_thuan_sinh_hoc.md", "SinhHoc", "# Chọn lọc mẫu thuần\n\nQuy trình lai tạo và duy trì mẫu thuần chủng trong thí nghiệm di truyền thực vật."),
    ("vi_quang_hop", "Quang_hop_thuc_vat.md", "SinhHoc", "# Chu trình quang hợp\n\nQuá trình quang hợp chuyển hóa quang năng thành hóa năng qua chu trình Calvin trong lục lạp."),
    ("vi_luong_tu", "Co_hoc_luong_tu.md", "VatLy", "# Phương trình Schrödinger\n\n$$\n i\\hbar \\frac{\\partial}{\\partial t} \\Psi = \\hat{H}\\Psi \n$$\n\nMô tả hàm sóng lượng tử và nguyên lý bất định Heisenberg."),
]

_VI_ACCENTED_QUERIES: List[Tuple[str, List[str]]] = [
    ("chính sách thuế tài sản", ["vi_thue_tai_san"]), ("hợp đồng thuê tài sản", ["vi_thue_hop_dong"]),
    ("triết học tiên nghiệm", ["vi_triet_hoc"]), ("khái niệm triệt học", ["vi_triet_hoc_doi_lap"]),
    ("thuật toán mã hóa", ["vi_ma_hoa"]), ("biểu tượng ma hóa", ["vi_ma_hoa_nhieu"]),
    ("bản thể luận hiện đại", ["vi_ban_the"]), ("phân kỳ bán thế kỷ", ["vi_ban_the_nhieu"]),
    ("định lý đồ thị Euler", ["vi_dinh_ly"]), ("phân chia định lỵ", ["vi_dinh_ly_nhieu"]),
    ("lý luận pháp quyền", ["vi_ly_luan"]), ("mâu thuẫn biện chứng", ["vi_mau_thuan"]),
    ("duy trì mẫu thuần", ["vi_mau_thuan_nhieu"]), ("chu trình quang hợp lục lạp", ["vi_quang_hop"]),
]

_VI_UNACCENTED_QUERIES: List[Tuple[str, List[str]]] = [
    ("chinh sach thue tai san bat dong san", ["vi_thue_tai_san"]), ("hop dong thue tai san ifrs 16", ["vi_thue_hop_dong"]),
    ("triet hoc tien nghiem immanuel kant", ["vi_triet_hoc"]), ("thuat toan ma hoa aes sha256", ["vi_ma_hoa"]),
    ("ban the luan triet hoc luc dia", ["vi_ban_the"]), ("dinh ly do thi euler kruskal", ["vi_dinh_ly"]),
    ("ly luan nha nuoc phap quyen", ["vi_ly_luan"]), ("mau thuan bien chung van dong", ["vi_mau_thuan"]),
    ("mau thuan chung di truyen thuc vat", ["vi_mau_thuan_nhieu"]), ("quang hop chu trinh calvin luc lap", ["vi_quang_hop"]),
    ("phuong trinh schrodinger ham song luong tu", ["vi_luong_tu"]),
]


def _eval_query_set(db: StorageDB, queries: Sequence[Tuple[str, List[str]]], *, top_k: int = 10, rerank: bool = True) -> Dict[str, Any]:
    latencies, mrr_s, ndcg_s, rec_s = [], [], [], []
    for q_text, rel_ids in queries:
        t0 = time.perf_counter()
        res = rag.hybrid_search(q_text, db=db, limit=top_k, rerank=rerank)
        latencies.append((time.perf_counter() - t0) * 1000.0)
        ranked: List[str] = []
        seen: set[str] = set()
        for hit in res.get("results", []):
            iid = str(hit.get("item_id") or "")
            if iid and iid not in seen:
                seen.add(iid)
                ranked.append(iid)
        mrr_s.append(_compute_mrr_at_k(ranked, rel_ids, k=top_k))
        ndcg_s.append(_compute_ndcg_at_k(ranked, rel_ids, k=top_k))
        rec_s.append(_compute_set_recall_at_k(ranked, rel_ids, k=top_k))
    n = max(1, len(queries))
    return {
        "queries": len(queries),
        "MRR@10": round(sum(mrr_s) / n, 6),
        "nDCG@10": round(sum(ndcg_s) / n, 6),
        "Recall@10": round(sum(rec_s) / n, 6),
        **_latency_summary(latencies),
    }


def evaluate_vietnamese_retrieval(top_k: int = 10) -> Dict[str, Any]:
    """Evaluate Vietnamese accented vs unaccented Hybrid RAG v2 quality."""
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
            for iid, _name, _branch, body in _VI_EVAL_CORPUS:
                db.upsert_doc_chunks(iid, body, chunks=rag.split_structure_aware_chunks(body, source_ext="md"))
            rag.index_embeddings(db=db, provider="local_tfidf")
            return {
                "status": "ok",
                "corpus_docs": len(_VI_EVAL_CORPUS),
                "top_k": top_k,
                "accented": _eval_query_set(db, _VI_ACCENTED_QUERIES, top_k=top_k, rerank=True),
                "unaccented": _eval_query_set(db, _VI_UNACCENTED_QUERIES, top_k=top_k, rerank=True),
                "combined": _eval_query_set(db, [*_VI_ACCENTED_QUERIES, *_VI_UNACCENTED_QUERIES], top_k=top_k, rerank=True),
                "stage1_no_rerank": {
                    "accented": _eval_query_set(db, _VI_ACCENTED_QUERIES, top_k=top_k, rerank=False),
                    "unaccented": _eval_query_set(db, _VI_UNACCENTED_QUERIES, top_k=top_k, rerank=False),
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
    sqlite_vec_mod: Any, blobs: Sequence[bytes], queries: Sequence[List[float]],
    dim: int, top_k: int, ref_topk: Sequence[List[Tuple[int, float]]],
) -> Dict[str, Any]:
    conn = sqlite3.connect(":memory:")
    try:
        conn.enable_load_extension(True)
        sqlite_vec_mod.load(conn)
        conn.enable_load_extension(False)
        conn.execute(f"CREATE VIRTUAL TABLE bench_vec USING vec0(chunk_id INTEGER PRIMARY KEY, embedding float[{dim}] distance_metric=cosine)")
        t_ins = time.perf_counter()
        conn.executemany("INSERT INTO bench_vec(chunk_id, embedding) VALUES (?, ?)", enumerate(blobs))
        conn.commit()
        insert_ms = round((time.perf_counter() - t_ins) * 1000.0, 2)
        latencies, recalls = [], []
        for q_idx, q_vec in enumerate(queries):
            t0 = time.perf_counter()
            rows = conn.execute(
                "SELECT chunk_id, distance FROM bench_vec WHERE embedding MATCH ? AND k = ? ORDER BY distance ASC",
                (rag.pack_vector(q_vec), top_k),
            ).fetchall()
            latencies.append((time.perf_counter() - t0) * 1000.0)
            recalls.append(_recall_at_k(ref_topk[q_idx], [(int(r[0]), 1.0 - float(r[1])) for r in rows]))
        return {"status": "ok", "insert_ms": insert_ms, **_latency_summary(latencies), "recall_at_k": round(sum(recalls) / max(1, len(recalls)), 6)}
    except Exception as exc:
        return {"status": "unavailable", "reason": str(exc)}
    finally:
        conn.close()


def _benchmark_int8_quantized(
    mat_or_vecs: Any, q_mat_or_queries: Any, ref_topk: Sequence[List[Tuple[int, float]]],
    *, num_chunks: int, dim: int, top_k: int,
) -> Dict[str, Any]:
    """Benchmark symmetric int8 scalar quantization latency, recall vs float32, and memory footprint."""
    t_q = time.perf_counter()
    qmat, scales = quantize_matrix_int8(mat_or_vecs)
    quantize_ms = round((time.perf_counter() - t_q) * 1000.0, 2)

    use_np = bool(rag._HAS_NUMPY and rag._np is not None and hasattr(qmat, "shape"))
    latencies, recalls, top1_matches = [], [], 0
    if use_np:
        np = rag._np
        bs = min(num_chunks, _INT8_BLOCK_SIZE)
        n_workers = min(4, max(1, (os.cpu_count() or 2) // 2)) if num_chunks >= 25000 else 1
        scratch_bufs = [np.empty((bs, dim), dtype=np.float32) for _ in range(n_workers)]
        score_buf = np.empty(num_chunks, dtype=np.float32)
        with ThreadPoolExecutor(max_workers=n_workers) as pool:
            active_pool = pool if n_workers > 1 else None
            if len(q_mat_or_queries) > 0:
                search_int8_top_k(qmat, scales, q_mat_or_queries[0], top_k=top_k, scratch_bufs=scratch_bufs, score_buf=score_buf, pool=active_pool)
            for q_idx, q_vec in enumerate(q_mat_or_queries):
                t0 = time.perf_counter()
                topk = search_int8_top_k(qmat, scales, q_vec, top_k=top_k, scratch_bufs=scratch_bufs, score_buf=score_buf, pool=active_pool)
                latencies.append((time.perf_counter() - t0) * 1000.0)
                recalls.append(_recall_at_k(ref_topk[q_idx], topk))
                top1_matches += int(bool(ref_topk[q_idx] and topk and ref_topk[q_idx][0][0] == topk[0][0]))
    else:
        for q_idx, q_vec in enumerate(q_mat_or_queries):
            t0 = time.perf_counter()
            topk = search_int8_top_k(qmat, scales, q_vec, top_k=top_k)
            latencies.append((time.perf_counter() - t0) * 1000.0)
            recalls.append(_recall_at_k(ref_topk[q_idx], topk))
            top1_matches += int(bool(ref_topk[q_idx] and topk and ref_topk[q_idx][0][0] == topk[0][0]))

    f32_bytes, i8_bytes = num_chunks * dim * 4, num_chunks * dim + num_chunks * 4
    lat = _latency_summary(latencies)
    return {
        "status": "ok",
        "backend": "numpy_int8_blocked" if use_np else "pure_python_int8",
        "quantize_ms": quantize_ms,
        **lat,
        "p95_under_25ms": bool(lat["p95_ms"] < 25.0),
        "recall_at_k": round(sum(recalls) / max(1, len(recalls)), 6),
        "top1_match_rate": round(top1_matches / max(1, len(q_mat_or_queries)), 6),
        "float32_mb": round(f32_bytes / (1024.0 * 1024.0), 3),
        "int8_mb": round(i8_bytes / (1024.0 * 1024.0), 3),
        "ram_reduction_ratio": round(f32_bytes / max(1, i8_bytes), 3),
    }


def _benchmark_numpy_float32(
    mat: Any, q_mat: Any, blobs: Sequence[bytes], queries: Sequence[List[float]],
    ref_topk: Sequence[List[Tuple[int, float]]], ref_scores_all: Sequence[List[float]],
    py_p50_ms: float, *, top_k: int, large_scale: bool,
) -> Dict[str, Any]:
    if not (rag._HAS_NUMPY and rag._np is not None and mat is not None):
        return {"status": "unavailable", "reason": "numpy not installed"}
    np_latencies, recalls, top1_matches, max_abs_diff = [], [], 0, 0.0
    for q_idx, q_vec in enumerate(queries):
        t0 = time.perf_counter()
        if large_scale:
            topk, scores = _numpy_top_k_from_mat(mat, q_mat[q_idx], top_k), []
        else:
            scores = rag._numpy_batch_cosine(q_vec, blobs)
            topk = _top_k_from_scores(scores, top_k)
        np_latencies.append((time.perf_counter() - t0) * 1000.0)
        recalls.append(_recall_at_k(ref_topk[q_idx], topk))
        top1_matches += int(bool(ref_topk[q_idx] and topk and ref_topk[q_idx][0][0] == topk[0][0]))
        if scores and ref_scores_all:
            for ref_s, np_s in zip(ref_scores_all[q_idx], scores, strict=False):
                max_abs_diff = max(max_abs_diff, abs(ref_s - np_s))
    np_lat = _latency_summary(np_latencies)
    speedup = round(py_p50_ms / np_lat["p50_ms"], 2) if (py_p50_ms > 0 and np_lat["p50_ms"] > 0) else 0.0
    return {
        "status": "ok", **np_lat, "speedup_vs_python_p50": speedup,
        "recall_at_k": round(sum(recalls) / max(1, len(recalls)), 6),
        "top1_match_rate": round(top1_matches / max(1, len(queries)), 6),
        "max_score_diff": round(max_abs_diff, 8),
    }


def benchmark_scale(
    num_chunks: int, *, dim: int = rag.LOCAL_EMBED_DIM, num_queries: int = 10, top_k: int = 10,
    seed: int = 42, quant: str = "auto", include_int8: bool = False,
    sqlite_vec_info: Optional[Tuple[bool, Optional[Any], str]] = None,
) -> Dict[str, Any]:
    """Run Pure-Python, NumPy float32, optional int8 quantized, and sqlite-vec benchmarks for one chunk scale."""
    has_svec, svec_mod, svec_reason = sqlite_vec_info if sqlite_vec_info is not None else _probe_sqlite_vec()
    large_scale = bool(rag._HAS_NUMPY and num_chunks > _PURE_PY_MAX_CHUNKS)
    run_int8 = include_int8 or quant in {"int8", "both"} or (quant == "auto" and num_chunks >= 50000)
    mat_or_vecs, q_mat, blobs, queries = _generate_dataset_matrices(num_chunks, dim, num_queries, seed, need_blobs=(not large_scale) or has_svec)

    ref_topk: List[List[Tuple[int, float]]] = []
    ref_scores_all: List[List[float]] = []
    if not large_scale:
        py_latencies: List[float] = []
        for q_vec in queries:
            t0 = time.perf_counter()
            scores = rag._pure_python_batch_cosine(q_vec, blobs)
            topk = _top_k_from_scores(scores, top_k)
            py_latencies.append((time.perf_counter() - t0) * 1000.0)
            ref_topk.append(topk)
            ref_scores_all.append(scores)
        py_stats: Dict[str, Any] = {"status": "ok", **_latency_summary(py_latencies)}
    else:
        ref_topk.extend(_numpy_top_k_from_mat(mat_or_vecs, q_mat[q_idx], top_k) for q_idx in range(len(queries)))
        py_stats = {"status": "skipped", "reason": f"skipped pure-Python scan for scale > {_PURE_PY_MAX_CHUNKS}"}

    np_stats = _benchmark_numpy_float32(
        mat_or_vecs, q_mat, blobs, queries, ref_topk, ref_scores_all,
        float(py_stats.get("p50_ms", 0.0)), top_k=top_k, large_scale=large_scale,
    )
    svec_stats = _benchmark_sqlite_vec(svec_mod, blobs, queries, dim, top_k, ref_topk) if (has_svec and svec_mod is not None and blobs) else {"status": "unavailable", "reason": svec_reason or "sqlite-vec not installed"}

    entry: Dict[str, Any] = {
        "chunks": num_chunks, "dim": dim, "queries": num_queries, "top_k": top_k,
        "quant_mode": "int8" if run_int8 else "float32",
        "pure_python_sumprod": py_stats, "numpy_batch_cosine": np_stats, "sqlite_vec": svec_stats,
    }
    if run_int8:
        q_src = q_mat if (rag._HAS_NUMPY and q_mat is not None) else queries
        entry["numpy_int8_quantized"] = _benchmark_int8_quantized(mat_or_vecs, q_src, ref_topk, num_chunks=num_chunks, dim=dim, top_k=top_k)
    return entry


def run_benchmark(
    scales: Sequence[int], *, dim: int = rag.LOCAL_EMBED_DIM, num_queries: int = 10, top_k: int = 10,
    seed: int = 42, quant: str = "auto", include_int8: bool = False, include_vi_eval: bool = True,
) -> Dict[str, Any]:
    """Run RAG scale benchmark (float32 + optional int8 up to 100k) + Vietnamese evaluation."""
    svec_info = _probe_sqlite_vec()
    results = [
        benchmark_scale(n, dim=dim, num_queries=num_queries, top_k=top_k, seed=seed + i, quant=quant, include_int8=include_int8, sqlite_vec_info=svec_info)
        for i, n in enumerate(scales)
    ]
    report: Dict[str, Any] = {
        "ok": True, "benchmark": "kas_rag_scale_bench", "python": sys.version.split()[0],
        "has_math_sumprod": rag._SUMPROD is not None, "has_numpy": bool(rag._HAS_NUMPY),
        "has_sqlite_vec": bool(svec_info[0]), "quant": quant, "dim": dim,
        "queries": num_queries, "top_k": top_k, "scales": list(scales), "results": results,
    }
    if include_vi_eval:
        report["vietnamese_eval"] = evaluate_vietnamese_retrieval(top_k=max(10, int(top_k)))
    return report


def _parse_scales(raw: str) -> List[int]:
    out = [int(p.strip()) for p in (raw or "").split(",") if p.strip()]
    if not out or any(v <= 0 for v in out):
        raise argparse.ArgumentTypeError("Provide positive comma-separated scales")
    return out


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Benchmark KAS Hybrid RAG v2 cosine scan (float32 / int8 up to 100k) & Vietnamese retrieval.")
    ap.add_argument("--scales", type=_parse_scales, default=[1000, 10000], help="Comma-separated chunk counts (default: 1000,10000).")
    ap.add_argument("--quant", choices=("auto", "int8", "float32", "both"), default="auto", help="Quantization mode.")
    ap.add_argument("--include-int8", action="store_true", help="Include int8 scalar quantization benchmark at all scales.")
    ap.add_argument("--dim", type=int, default=rag.LOCAL_EMBED_DIM, help="Embedding dimension (default: 256).")
    ap.add_argument("--queries", type=int, default=10, help="Number of benchmark queries per scale (default: 10).")
    ap.add_argument("--top-k", type=int, default=10, help="Top-K retrieval size (default: 10).")
    ap.add_argument("--seed", type=int, default=42, help="PRNG seed for reproducibility (default: 42).")
    ap.add_argument("--skip-vi-eval", action="store_true", help="Skip Vietnamese accented vs unaccented evaluation.")
    ap.add_argument("--json-out", type=Path, default=None, help="Optional file path to write JSON report.")
    args = ap.parse_args(argv)

    report = run_benchmark(
        args.scales, dim=max(8, int(args.dim)), num_queries=max(1, int(args.queries)), top_k=max(1, int(args.top_k)),
        seed=int(args.seed), quant=str(args.quant), include_int8=bool(args.include_int8), include_vi_eval=not bool(args.skip_vi_eval),
    )
    payload = json.dumps(report, ensure_ascii=False, indent=2)
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(payload + "\n", encoding="utf-8")
    print(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
