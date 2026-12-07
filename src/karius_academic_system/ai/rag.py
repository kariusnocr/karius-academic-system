"""Động cơ Hybrid RAG cục bộ trong 1 tệp SQLite (`kas.db`) — KAS v2.1.0.

Kết hợp tìm kiếm từ vựng **FTS5 (BM25)** và tìm kiếm ngữ nghĩa **Vector KNN** (`sqlite-vec` tuỳ chọn
hoặc cosine float32 thuần Python/NumPy) qua **Reciprocal Rank Fusion (`k = 60`)**.
Hỗ trợ cắm-rút bộ tạo vector: `local_tfidf` (100% ngoại tuyến), `ollama` (`bge-m3`, `nomic-embed-text`),
`openai_compat`, `gemini`, và `model2vec` (tuỳ chọn).
"""

from __future__ import annotations

import array
import hashlib
import heapq
import json
import math
import re
import time
import urllib.error
import urllib.request
from collections import Counter
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from karius_academic_system import core as sc
from karius_academic_system.store.sqlite_store import CHUNK_TARGET_CHARS, MAX_CHUNKS_PER_DOC, StorageDB, split_text_chunks

LOCAL_EMBED_DIM = 256
LOCAL_EMBED_MODEL = f"local_vi_nfc:{LOCAL_EMBED_DIM}"
DEFAULT_RRF_K = 60

_SUMPROD: Optional[Callable[[Sequence[float], Sequence[float]], float]] = getattr(math, "sumprod", None)

EMBEDDING_PROVIDERS: Dict[str, Dict[str, Any]] = {
    "local_tfidf": {
        "name": "KAS Local Hybrid Vector (100% Ngoại Tuyến, Bảo Toàn Dấu Tiếng Việt)",
        "default_model": LOCAL_EMBED_MODEL,
        "default_base_url": "",
        "requires_api_key": False,
    },
    "ollama": {
        "name": "Ollama Cục Bộ (bge-m3 / nomic-embed-text)",
        "default_model": "bge-m3",
        "default_base_url": "http://localhost:11434",
        "requires_api_key": False,
    },
    "openai_compat": {
        "name": "OpenAI-Compatible Embeddings",
        "default_model": "text-embedding-3-small",
        "default_base_url": "https://api.openai.com/v1",
        "requires_api_key": True,
    },
    "gemini": {
        "name": "Google Gemini Embeddings (text-embedding-004)",
        "default_model": "text-embedding-004",
        "default_base_url": "https://generativelanguage.googleapis.com/v1beta",
        "requires_api_key": True,
    },
    "model2vec": {
        "name": "Model2Vec / ONNX Ngoại Tuyến (tuỳ chọn)",
        "default_model": "minishlab/potion-multilingual-128M",
        "default_base_url": "",
        "requires_api_key": False,
    },
}

_STOPWORDS = frozenset(
    {
        "va", "cua", "la", "trong", "cho", "voi", "cac", "nhung", "mot", "duoc", "khi", "tu", "den",
        "nay", "do", "nhu", "ve", "theo", "tai", "co", "khong", "da", "se", "dang", "hay", "hoac",
        "the", "and", "for", "with", "that", "this", "from", "are", "was", "were", "into", "about",
    }
)

_STOPWORDS_NFC = frozenset(
    {
        "và", "của", "là", "trong", "cho", "với", "các", "những", "một", "được", "khi", "từ", "đến",
        "này", "đó", "như", "về", "theo", "tại", "có", "không", "đã", "sẽ", "đang", "hay", "hoặc",
        "the", "and", "for", "with", "that", "this", "from", "are", "was", "were", "into", "about",
    }
)

_NFC_WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)


def _tokenize_ascii(text: str) -> List[str]:
    norm = sc.strip_accents(text or "").lower()
    return [t for t in re.findall(r"[a-z0-9]+", norm) if len(t) >= 2 and t not in _STOPWORDS]


def _tokenize_nfc(text: str) -> List[str]:
    """Tách từ chuẩn Unicode NFC bảo toàn trọn vẹn 6 thanh điệu và dấu phụ tiếng Việt (ADR-02)."""
    norm = sc.nfc(text or "").lower()
    return [t for t in _NFC_WORD_RE.findall(norm) if len(t) >= 2 and t not in _STOPWORDS_NFC]


def pack_vector(vec: Sequence[float]) -> bytes:
    """Nén vector số thực thành BLOB float32 chuẩn IEEE-754 little-endian."""
    arr = array.array("f", (float(x) for x in vec))
    return arr.tobytes()


def unpack_vector(blob: Any) -> array.array:
    """Giải nén BLOB float32 thành mảng `array('f')`."""
    arr = array.array("f")
    if blob:
        arr.frombytes(bytes(blob))
    return arr


def _l2_normalize(vec: List[float]) -> List[float]:
    norm_sq = _SUMPROD(vec, vec) if _SUMPROD is not None else sum(v * v for v in vec)
    norm = math.sqrt(norm_sq)
    if norm <= 1e-12:
        return vec
    inv = 1.0 / norm
    return [v * inv for v in vec]


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    """Tính độ tương đồng cosine giữa 2 vector cùng chiều (tăng tốc qua `math.sumprod` trên Python 3.12+)."""
    n = min(len(a), len(b))
    if n == 0 or len(a) != len(b):
        return 0.0
    if _SUMPROD is not None:
        dot = _SUMPROD(a, b)
        na = _SUMPROD(a, a)
        nb = _SUMPROD(b, b)
    else:
        dot = 0.0
        na = 0.0
        nb = 0.0
        for x, y in zip(a, b):
            dot += x * y
            na += x * x
            nb += y * y
    denom = math.sqrt(na * nb)
    return float(dot / denom) if denom > 1e-12 else 0.0


def local_tfidf_embed(text: str, dim: int = LOCAL_EMBED_DIM) -> List[float]:
    """Tạo vector đặc 512 chiều ngoại tuyến bảo toàn thanh điệu tiếng Việt (kênh chính NFC + cầu nối hồi tưởng ASCII nhẹ)."""
    nfc_tokens = _tokenize_nfc(text)
    ascii_tokens = _tokenize_ascii(text)
    if not nfc_tokens and not ascii_tokens:
        return [0.0] * dim

    features: Dict[str, float] = {}

    def _add(key: str, w: float) -> None:
        features[key] = features.get(key, 0.0) + w

    # Kênh 1 (Chính): Unigram, Bigram & Char-3gram chuẩn NFC giữ nguyên thanh điệu tiếng Việt
    for tok in nfc_tokens:
        _add(f"wn:{tok}", 2.6)
        if len(tok) >= 3:
            for i in range(len(tok) - 2):
                _add(f"cn:{tok[i : i + 3]}", 1.1)
    for i in range(len(nfc_tokens) - 1):
        _add(f"bn:{nfc_tokens[i]}_{nfc_tokens[i + 1]}", 3.0)

    # Kênh 2 (Cầu nối hồi tưởng nhẹ): từ đơn ASCII trọng số thấp giúp truy vấn gõ không dấu vẫn khớp tài liệu có dấu
    for atok in ascii_tokens:
        _add(f"wa:{atok}", 0.25)

    vec = [0.0] * dim
    for feat, raw_w in features.items():
        h = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(h[:4], "little") % dim
        sign = 1.0 if (h[4] & 1) == 0 else -1.0
        weight = raw_w if raw_w < 1.0 else (1.0 + math.log(raw_w))
        vec[idx] += sign * weight
    return _l2_normalize(vec)


def _post_json(url: str, payload: Dict[str, Any], headers: Optional[Dict[str, str]] = None, timeout: int = 30) -> Dict[str, Any]:
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=raw, headers={"Content-Type": "application/json", **(headers or {})}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:400]
        raise RuntimeError(f"Embedding HTTP {exc.code}: {body}") from exc
    except urllib.error.URLError as exc:
        safe_url = url.split("?", 1)[0]
        raise RuntimeError(f"Không kết nối được tới dịch vụ Embedding ({safe_url}): {exc.reason}") from exc


def embed_texts(
    texts: Sequence[str],
    *,
    provider: str = "local_tfidf",
    model: str = "",
    base_url: str = "",
    api_key: str = "",
    allow_fallback: bool = True,
    timeout: int = 30,
) -> Tuple[str, List[List[float]]]:
    """Tạo vector cho danh sách văn bản theo bộ cung cấp đã chọn; trả về `(model_id, vectors)`."""
    prov = (provider or "local_tfidf").strip().lower()
    if prov not in EMBEDDING_PROVIDERS:
        prov = "local_tfidf"
    meta = EMBEDDING_PROVIDERS[prov]
    eff_model = (model or meta["default_model"]).strip()
    eff_url = (base_url or meta["default_base_url"]).rstrip("/")

    if prov == "local_tfidf":
        return LOCAL_EMBED_MODEL, [local_tfidf_embed(t) for t in texts]

    try:
        if prov == "ollama":
            try:
                resp = _post_json(f"{eff_url}/api/embed", {"model": eff_model, "input": list(texts)}, timeout=timeout)
                embs = resp.get("embeddings")
                if isinstance(embs, list) and len(embs) == len(texts):
                    return f"ollama:{eff_model}", [_l2_normalize([float(x) for x in v]) for v in embs]
            except RuntimeError:
                pass
            vecs = []
            for t in texts:
                r = _post_json(f"{eff_url}/api/embeddings", {"model": eff_model, "prompt": t}, timeout=timeout)
                vecs.append(_l2_normalize([float(x) for x in (r.get("embedding") or [])]))
            return f"ollama:{eff_model}", vecs

        if prov == "openai_compat":
            headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
            resp = _post_json(f"{eff_url}/embeddings", {"model": eff_model, "input": list(texts)}, headers=headers, timeout=timeout)
            data = sorted(resp.get("data") or [], key=lambda x: int(x.get("index", 0)))
            vecs = [_l2_normalize([float(x) for x in item.get("embedding", [])]) for item in data]
            if len(vecs) != len(texts):
                raise RuntimeError("Số lượng vector trả về không khớp đầu vào.")
            return f"openai:{eff_model}", vecs

        if prov == "gemini":
            if not api_key:
                raise RuntimeError("Thiếu API Key cho Google Gemini Embeddings.")
            vecs = []
            url = f"{eff_url}/models/{eff_model}:embedContent"
            headers = {"x-goog-api-key": api_key}
            for t in texts:
                resp = _post_json(url, {"content": {"parts": [{"text": t}]}}, headers=headers, timeout=timeout)
                vals = (resp.get("embedding") or {}).get("values") or []
                vecs.append(_l2_normalize([float(x) for x in vals]))
            return f"gemini:{eff_model}", vecs

        if prov == "model2vec":
            from model2vec import StaticModel  # type: ignore

            mdl = StaticModel.from_pretrained(eff_model)
            mat = mdl.encode(list(texts))
            return f"model2vec:{eff_model}", [_l2_normalize([float(x) for x in row]) for row in mat]
    except Exception:
        if not allow_fallback:
            raise
    return LOCAL_EMBED_MODEL, [local_tfidf_embed(t) for t in texts]


def split_academic_chunks(
    text: str,
    *,
    source_ext: str = "",
    target: int = CHUNK_TARGET_CHARS,
) -> List[Tuple[int, str, str, str]]:
    """Chia văn bản học thuật giữ ngữ cảnh tiêu đề, số trang PDF, EPUB CFI hoặc mốc thời gian `[MM:SS]`."""
    ext = (source_ext or "").lower().lstrip(".")
    base = split_text_chunks(text, target=target)
    out: List[Tuple[int, str, str, str]] = []
    for idx, (page_no, heading, body) in enumerate(base[:MAX_CHUNKS_PER_DOC]):
        m_time = re.search(r"\[(\d{2}:\d{2}(?::\d{2})?)\]", body)
        if ext == "epub":
            spine = max(1, page_no or (idx + 1))
            locator = f"epubcfi(/6/{spine * 2}!/4/{(idx + 1) * 2})"
        elif m_time:
            locator = f"time:{m_time.group(1)}"
        elif page_no > 0:
            locator = f"page:{page_no}"
        else:
            locator = f"chunk:{idx}"
        out.append((page_no, heading, body, locator))
    return out


def index_embeddings(
    *,
    db: Optional[StorageDB] = None,
    provider: str = "local_tfidf",
    model: str = "",
    base_url: str = "",
    api_key: str = "",
    force: bool = False,
    branch: Optional[str] = None,
    item_ids: Optional[Sequence[str]] = None,
    batch_size: int = 32,
    progress_cb: Optional[Callable[[float, str], None]] = None,
) -> Dict[str, Any]:
    """Tạo và lưu vector float32 cho các phân đoạn trong `doc_chunks` của SQLite hiện hành."""
    t0 = time.monotonic()
    own = db is None
    handle = db or StorageDB()
    try:
        meta = EMBEDDING_PROVIDERS.get((provider or "local_tfidf").lower(), EMBEDDING_PROVIDERS["local_tfidf"])
        expected_id = LOCAL_EMBED_MODEL if (provider or "local_tfidf").lower() == "local_tfidf" else f"{provider}:{model or meta['default_model']}"
        rows = handle.iter_chunks(
            branch=branch,
            item_ids=item_ids,
            only_missing_for=None if force else expected_id,
        )
        total = len(rows)
        updated = 0
        used_model = expected_id
        for start in range(0, total, max(1, int(batch_size))):
            batch = rows[start : start + batch_size]
            texts = [f"{r.get('name', '')}\n{r.get('heading', '')}\n{r.get('text_content', '')}" for r in batch]
            used_model, vecs = embed_texts(
                texts,
                provider=provider,
                model=model,
                base_url=base_url,
                api_key=api_key,
                allow_fallback=True,
            )
            updates = [(int(r["chunk_id"]), used_model, pack_vector(v)) for r, v in zip(batch, vecs) if v]
            updated += handle.update_chunk_vectors(updates)
            if progress_cb and total > 0:
                progress_cb(100.0 * min(total, start + len(batch)) / total, f"{min(total, start + len(batch))}/{total} phân đoạn")
        stats = handle.rag_stats()
        return {
            "ok": True,
            "embed_model": used_model,
            "indexed_chunks": updated,
            "total_candidates": total,
            "elapsed_ms": round((time.monotonic() - t0) * 1000.0, 2),
            "stats": stats,
        }
    finally:
        if own:
            handle.close()


def _make_snippet(body: str, tokens: Sequence[str], max_len: int = 240) -> str:
    ascii_body = sc.strip_accents(body).lower()
    pos = -1
    for tok in tokens:
        idx = ascii_body.find(tok)
        if idx >= 0:
            pos = idx
            break
    start = max(0, pos - 60) if pos >= 0 else 0
    snip = re.sub(r"\s+", " ", body[start : start + max_len]).strip()
    return ("…" if start > 0 else "") + snip


def _citation_label(name: str, page_no: int, locator: str) -> str:
    if page_no and int(page_no) > 0:
        return f"{name} · tr.{page_no}"
    if locator.startswith("time:"):
        return f"{name} · {locator[5:]}"
    if locator.startswith("epubcfi("):
        return f"{name} · EPUB"
    return name


def _bm25_chunk_ranking(
    handle: StorageDB,
    tokens: Sequence[str],
    *,
    branch: Optional[str],
    item_ids: Optional[Sequence[str]],
    limit: int,
) -> List[Dict[str, Any]]:
    if not tokens:
        return []
    where_extra = ""
    extra_params: List[Any] = []
    if branch:
        prefix = branch.rstrip("/") + "/"
        where_extra += " AND (i.parent_path = ? OR i.parent_path LIKE ?)"
        extra_params.extend([branch, prefix + "%"])
    if item_ids:
        clean_ids = [str(x) for x in item_ids if str(x)]
        if clean_ids:
            ph = ",".join("?" for _ in clean_ids)
            where_extra += f" AND (c.item_id IN ({ph}) OR c.doc_uid IN ({ph}))"
            extra_params.extend(clean_ids)
            extra_params.extend(clean_ids)

    rows: List[Any] = []
    with handle._lock:
        if handle.has_chunks_fts:
            # Dùng OR cho truy vấn dài để cải thiện độ phủ RAG, ưu tiên khớp nhiều từ nhờ BM25.
            expr = " OR ".join(f'"{t}"*' for t in tokens[:10])
            sql = (
                "SELECT c.chunk_id, c.item_id, c.doc_uid, c.chunk_index, c.page_no, c.heading, c.locator, "
                "c.text_content, COALESCE(i.name, c.item_id) AS name, COALESCE(i.parent_path, '') AS parent_path, "
                "COALESCE(i.mime_type, '') AS mime_type, COALESCE(i.size, 0) AS size, "
                "bm25(chunks_fts) AS bm25_score "
                "FROM chunks_fts f JOIN doc_chunks c ON c.chunk_id = f.chunk_id "
                "LEFT JOIN items i ON i.id = c.item_id "
                "WHERE chunks_fts MATCH ?" + where_extra + " ORDER BY bm25_score ASC LIMIT ?"
            )
            try:
                rows = handle._conn.execute(sql, [expr, *extra_params, limit]).fetchall()
            except Exception:
                rows = []
        if not rows:
            conds = " OR ".join("c.text_ascii LIKE ?" for _ in tokens[:6])
            sql = (
                "SELECT c.chunk_id, c.item_id, c.doc_uid, c.chunk_index, c.page_no, c.heading, c.locator, "
                "c.text_content, COALESCE(i.name, c.item_id) AS name, COALESCE(i.parent_path, '') AS parent_path, "
                "COALESCE(i.mime_type, '') AS mime_type, COALESCE(i.size, 0) AS size, 0.0 AS bm25_score "
                "FROM doc_chunks c LEFT JOIN items i ON i.id = c.item_id "
                "WHERE (" + conds + ")" + where_extra + " LIMIT ?"
            )
            rows = handle._conn.execute(sql, [*(f"%{t}%" for t in tokens[:6]), *extra_params, limit]).fetchall()
    return [dict(r) for r in rows]


def hybrid_search(
    query: str,
    *,
    db: Optional[StorageDB] = None,
    limit: int = 10,
    branch: Optional[str] = None,
    item_ids: Optional[Sequence[str]] = None,
    provider: str = "local_tfidf",
    model: str = "",
    base_url: str = "",
    api_key: str = "",
    rrf_k: int = DEFAULT_RRF_K,
) -> Dict[str, Any]:
    """Tìm kiếm lai BM25 (FTS5) + Vector KNN hợp nhất bằng Reciprocal Rank Fusion (`k = 60`)."""
    t0 = time.monotonic()
    q = (query or "").strip()
    lim = max(1, min(100, int(limit or 10)))
    if not q:
        return {"ok": True, "query": "", "count": 0, "rrf_k": rrf_k, "elapsed_ms": 0.0, "results": []}

    own = db is None
    handle = db or StorageDB()
    try:
        tokens = _tokenize_ascii(q)
        pool_limit = max(lim * 5, 50)

        # 1. Kênh từ vựng BM25 (FTS5)
        bm25_rows = _bm25_chunk_ranking(handle, tokens, branch=branch, item_ids=item_ids, limit=pool_limit)
        bm25_ranks: Dict[int, int] = {}
        chunk_meta: Dict[int, Dict[str, Any]] = {}
        for rank, row in enumerate(bm25_rows, start=1):
            cid = int(row["chunk_id"])
            bm25_ranks[cid] = rank
            chunk_meta[cid] = row

        # 2. Kênh Vector KNN (ưu tiên native `sqlite-vec` `vec0`; fallback quét nhẹ `iter_chunk_vectors` + nạp lười top ứng viên)
        used_model = LOCAL_EMBED_MODEL
        query_vec: List[float] = []
        if provider != "local_tfidf":
            used_model, vecs = embed_texts([q], provider=provider, model=model, base_url=base_url, api_key=api_key, allow_fallback=True)
            query_vec = vecs[0] if vecs else local_tfidf_embed(q)
        else:
            query_vec = local_tfidf_embed(q)
            used_model = LOCAL_EMBED_MODEL

        vec_scored_ids: List[Tuple[float, int]] = []
        q_len = len(query_vec)
        q_norm = math.sqrt(_SUMPROD(query_vec, query_vec) if _SUMPROD is not None else sum(v * v for v in query_vec)) if q_len else 0.0
        sumprod = _SUMPROD
        if q_len and q_norm > 1e-12:
            vec0_hits: Optional[List[Tuple[int, float]]] = None
            if handle.has_sqlite_vec and not branch and not item_ids:
                vec0_hits = handle.search_vec0_knn(pack_vector(query_vec), dim=q_len, embed_model=used_model, k=pool_limit)
            if vec0_hits is not None:
                for cid, sim in vec0_hits:
                    if sim > 0.01:
                        vec_scored_ids.append((sim, cid))
            else:
                raw_vecs = handle.iter_chunk_vectors(branch=branch, item_ids=item_ids)
                unindexed_ids: List[int] = []
                inv_q_norm = 1.0 / q_norm
                for cid, emodel, blob in raw_vecs:
                    if blob and emodel == used_model:
                        cvec_view: Sequence[float]
                        try:
                            cvec_view = memoryview(blob).cast("f")
                        except (TypeError, ValueError):
                            cvec_view = unpack_vector(blob)
                        if len(cvec_view) != q_len:
                            continue
                        # Mọi vector lưu bởi `embed_texts` / `local_tfidf_embed` đều đã chuẩn hóa L2 (||v|| = 1)
                        if sumprod is not None:
                            sim = float(sumprod(query_vec, cvec_view)) * inv_q_norm
                        else:
                            sim = cosine_similarity(query_vec, cvec_view)
                        if sim > 0.01:
                            vec_scored_ids.append((sim, cid))
                    else:
                        unindexed_ids.append(cid)
                if unindexed_ids:
                    unindexed_meta = handle.get_chunks_by_ids(unindexed_ids)
                    for cid, c in unindexed_meta.items():
                        cvec = local_tfidf_embed(f"{c.get('name', '')}\n{c.get('heading', '')}\n{c.get('text_content', '')}")
                        sim = (
                            float(sumprod(query_vec, cvec)) * inv_q_norm
                            if (sumprod is not None and len(cvec) == q_len)
                            else cosine_similarity(query_vec, cvec)
                        )
                        if sim > 0.01:
                            vec_scored_ids.append((sim, cid))
                            chunk_meta.setdefault(cid, c)

        top_vec = heapq.nlargest(pool_limit, vec_scored_ids, key=lambda x: x[0])
        missing_meta_ids = [cid for _, cid in top_vec if cid not in chunk_meta]
        if missing_meta_ids:
            chunk_meta.update(handle.get_chunks_by_ids(missing_meta_ids))

        vec_ranks: Dict[int, int] = {}
        vec_sims: Dict[int, float] = {}
        for rank, (sim, cid) in enumerate(top_vec, start=1):
            if cid in chunk_meta:
                vec_ranks[cid] = rank
                vec_sims[cid] = sim

        # 2b. Kênh đối khớp từ vựng bảo toàn thanh điệu NFC (ADR-02: phá thế đồng hạng ASCII khi truy vấn có dấu tiếng Việt)
        nfc_query_tokens = _tokenize_nfc(q)
        has_diacritics = sc.nfc(q).lower() != sc.strip_accents(q).lower()
        nfc_ranks: Dict[int, int] = {}
        if has_diacritics and nfc_query_tokens:
            q_nfc_set = set(nfc_query_tokens)
            q_nfc_bigrams = {f"{nfc_query_tokens[i]}_{nfc_query_tokens[i + 1]}" for i in range(len(nfc_query_tokens) - 1)}
            nfc_scored: List[Tuple[float, int]] = []
            for cid, meta in chunk_meta.items():
                doc_nfc_toks = _tokenize_nfc(f"{meta.get('name', '')} {meta.get('heading', '')} {meta.get('text_content', '')}")
                if not doc_nfc_toks:
                    continue
                doc_nfc_set = set(doc_nfc_toks)
                uni_hits = len(q_nfc_set & doc_nfc_set)
                if uni_hits == 0:
                    continue
                bi_hits = 0
                if q_nfc_bigrams:
                    doc_bigrams = {f"{doc_nfc_toks[i]}_{doc_nfc_toks[i + 1]}" for i in range(len(doc_nfc_toks) - 1)}
                    bi_hits = len(q_nfc_bigrams & doc_bigrams)
                # Ưu tiên khớp đúng từ có dấu (đặc biệt cụm từ/thuật ngữ chuyên ngành)
                score_nfc = (uni_hits / len(q_nfc_set)) + (0.75 * bi_hits / max(1, len(q_nfc_bigrams)) if q_nfc_bigrams else 0.0)
                nfc_scored.append((score_nfc, cid))
            nfc_scored.sort(key=lambda x: x[0], reverse=True)
            for rank, (_, cid) in enumerate(nfc_scored[:pool_limit], start=1):
                nfc_ranks[cid] = rank

        # 3. Hợp nhất xếp hạng bằng Reciprocal Rank Fusion (RRF, k = 60)
        fused: List[Dict[str, Any]] = []
        k_val = max(1, int(rrf_k))
        for cid, meta in chunk_meta.items():
            rb = bm25_ranks.get(cid)
            rv = vec_ranks.get(cid)
            rn = nfc_ranks.get(cid)
            rrf_score = (
                (1.0 / (k_val + rb) if rb else 0.0)
                + (1.0 / (k_val + rv) if rv else 0.0)
                + (0.75 / (k_val + rn) if rn else 0.0)
            )
            body = str(meta.get("text_content") or "")
            page_no = int(meta.get("page_no") or 0)
            locator = str(meta.get("locator") or (f"page:{page_no}" if page_no > 0 else ""))
            name = str(meta.get("name") or meta.get("item_id") or "")
            fused.append(
                {
                    "chunk_id": cid,
                    "doc_uid": str(meta.get("doc_uid") or ""),
                    "item_id": str(meta.get("item_id") or ""),
                    "id": str(meta.get("item_id") or ""),
                    "name": name,
                    "parent_path": str(meta.get("parent_path") or ""),
                    "mime_type": str(meta.get("mime_type") or ""),
                    "page_no": page_no,
                    "locator": locator,
                    "heading": str(meta.get("heading") or ""),
                    "snippet": _make_snippet(body, tokens),
                    "text_content": body,
                    "citation_label": _citation_label(name, page_no, locator),
                    "rrf_score": round(rrf_score, 6),
                    "cosine": round(vec_sims.get(cid, 0.0), 4),
                    "bm25_rank": rb,
                    "vec_rank": rv,
                    "nfc_rank": rn,
                    "match": "hybrid" if (rb and rv) else ("bm25" if rb else "vector"),
                }
            )
        fused.sort(key=lambda r: (r["rrf_score"], r["cosine"]), reverse=True)
        top = fused[:lim]
        return {
            "ok": True,
            "query": q,
            "embed_model": used_model,
            "rrf_k": k_val,
            "has_fts5": bool(handle.has_chunks_fts),
            "has_sqlite_vec": bool(handle.has_sqlite_vec),
            "count": len(top),
            "elapsed_ms": round((time.monotonic() - t0) * 1000.0, 2),
            "results": top,
        }
    finally:
        if own:
            handle.close()


def _average_vectors(vecs: Sequence[Sequence[float]]) -> List[float]:
    if not vecs:
        return []
    dim = len(vecs[0])
    acc = [0.0] * dim
    used = 0
    for v in vecs:
        if len(v) != dim:
            continue
        for i, val in enumerate(v):
            acc[i] += float(val)
        used += 1
    if not used:
        return []
    return _l2_normalize([x / used for x in acc])


def find_related_documents(
    doc_uid_or_item_id: str,
    *,
    db: Optional[StorageDB] = None,
    limit: int = 6,
) -> Dict[str, Any]:
    """Tìm 'Tài liệu liên quan' (See Also kiểu DEVONthink) dựa trên vector trung bình và từ khóa chung."""
    t0 = time.monotonic()
    key = str(doc_uid_or_item_id or "").strip()
    lim = max(1, min(25, int(limit or 6)))
    if not key:
        return {"ok": False, "error": "Thiếu mã tài liệu (`item_id` hoặc `doc_uid`).", "related": []}

    own = db is None
    handle = db or StorageDB()
    try:
        target = handle.get_document(key)
        if not target:
            return {"ok": False, "error": f"Không tìm thấy tài liệu `{key}`.", "related": []}
        target_item_id = str(target.get("item_id") or "")
        all_chunks = handle.iter_chunks()

        by_doc: Dict[str, Dict[str, Any]] = {}
        for c in all_chunks:
            iid = str(c["item_id"])
            entry = by_doc.setdefault(
                iid,
                {
                    "item_id": iid,
                    "doc_uid": str(c.get("doc_uid") or ""),
                    "name": str(c.get("name") or iid),
                    "parent_path": str(c.get("parent_path") or ""),
                    "mime_type": str(c.get("mime_type") or ""),
                    "size": int(c.get("size") or 0),
                    "vectors": [],
                    "tokens": Counter(),
                },
            )
            blob = c.get("vector_f32")
            if blob and c.get("embed_model") == LOCAL_EMBED_MODEL:
                entry["vectors"].append(unpack_vector(blob))
            else:
                entry["vectors"].append(local_tfidf_embed(f"{c.get('name', '')}\n{c.get('heading', '')}\n{c.get('text_content', '')}"))
            entry["tokens"].update(_tokenize_ascii(f"{c.get('name', '')} {c.get('heading', '')} {c.get('text_content', '')[:800]}"))

        # Xây vector đại diện cho tài liệu mục tiêu (kể cả khi chỉ mới có tên tệp)
        if target_item_id in by_doc:
            t_vec = _average_vectors(by_doc[target_item_id]["vectors"])
            t_tokens = set(k for k, _ in by_doc[target_item_id]["tokens"].most_common(40))
        else:
            t_txt = f"{target.get('name', '')} {target.get('parent_path', '')}"
            t_vec = local_tfidf_embed(t_txt)
            t_tokens = set(_tokenize_ascii(t_txt))

        scored: List[Dict[str, Any]] = []
        for iid, entry in by_doc.items():
            if iid == target_item_id:
                continue
            d_vec = _average_vectors(entry["vectors"])
            sim = cosine_similarity(t_vec, d_vec)
            d_tokens = set(k for k, _ in entry["tokens"].most_common(40))
            shared = sorted(t_tokens & d_tokens)[:6]
            bonus = min(0.15, 0.03 * len(shared))
            score = min(1.0, sim + bonus)
            if score <= 0.05:
                continue
            scored.append(
                {
                    "item_id": iid,
                    "id": iid,
                    "doc_uid": entry["doc_uid"],
                    "name": entry["name"],
                    "parent_path": entry["parent_path"],
                    "mime_type": entry["mime_type"],
                    "size": entry["size"],
                    "similarity": round(score, 4),
                    "shared_terms": shared,
                    "reason": f"Chủ đề chung: {', '.join(shared[:4])}" if shared else "Ngữ nghĩa tương đồng cao",
                }
            )
        scored.sort(key=lambda r: r["similarity"], reverse=True)
        return {
            "ok": True,
            "source": {
                "item_id": target_item_id,
                "doc_uid": str(target.get("doc_uid") or ""),
                "name": str(target.get("name") or target_item_id),
                "parent_path": str(target.get("parent_path") or ""),
            },
            "count": len(scored[:lim]),
            "elapsed_ms": round((time.monotonic() - t0) * 1000.0, 2),
            "related": scored[:lim],
        }
    finally:
        if own:
            handle.close()
