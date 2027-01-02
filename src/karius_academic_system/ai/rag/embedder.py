"""Embeddings, vector packing/cosine, NumPy matrix cache, and incremental multi-space indexing (`ai/rag/embedder.py`)."""

from __future__ import annotations

import array
import hashlib
import json
import math
import re
import threading
import time
import urllib.error
import urllib.request
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union

from karius_academic_system import core as sc
from karius_academic_system.ai.rag.chunker import compute_chunk_sha256
from karius_academic_system.store.sqlite_store import StorageDB

LOCAL_EMBED_DIM = 256
LOCAL_EMBED_MODEL = f"local_vi_nfc:{LOCAL_EMBED_DIM}"

_SUMPROD: Optional[Callable[[Sequence[float], Sequence[float]], float]] = getattr(math, "sumprod", None)

_np: Any = None
_HAS_NUMPY: bool = False
try:
    import numpy as _np_mod

    _np = _np_mod
    _HAS_NUMPY = True
except Exception:  # pragma: no cover
    _np = None
    _HAS_NUMPY = False

EMBEDDING_PROVIDERS: Dict[str, Dict[str, Any]] = {
    "local_tfidf": {"name": "KAS Local Hybrid Vector (100% Ngoại Tuyến, Bảo Toàn Dấu Tiếng Việt)", "default_model": LOCAL_EMBED_MODEL, "default_base_url": "", "requires_api_key": False},
    "ollama": {"name": "Ollama Cục Bộ (bge-m3 / nomic-embed-text)", "default_model": "bge-m3", "default_base_url": "http://localhost:11434", "requires_api_key": False},
    "openai_compat": {"name": "OpenAI-Compatible Embeddings", "default_model": "text-embedding-3-small", "default_base_url": "https://api.openai.com/v1", "requires_api_key": True},
    "gemini": {"name": "Google Gemini Embeddings (text-embedding-004)", "default_model": "text-embedding-004", "default_base_url": "https://generativelanguage.googleapis.com/v1beta", "requires_api_key": True},
    "model2vec": {"name": "Model2Vec / ONNX Ngoại Tuyến (tuỳ chọn)", "default_model": "minishlab/potion-multilingual-128M", "default_base_url": "", "requires_api_key": False},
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
_NON_SPACE_SCRIPT_RE = re.compile(
    r"[\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff\u0e00-\u0e7f\u0e80-\u0eff\u1780-\u17ff\u1000-\u109f]"
)


def _tokenize_ascii(text: str) -> List[str]:
    norm = sc.strip_accents(text or "").lower()
    return [t for t in re.findall(r"[a-z0-9]+", norm) if len(t) >= 2 and t not in _STOPWORDS]


def _tokenize_nfc(text: str) -> List[str]:
    """Tokenize preserving Vietnamese NFC diacritics + CJK/SEA non-space scripts."""
    norm = sc.nfc(text or "").lower()
    base = [t for t in _NFC_WORD_RE.findall(norm) if len(t) >= 2 and t not in _STOPWORDS_NFC]
    if not _NON_SPACE_SCRIPT_RE.search(norm):
        return base
    from karius_academic_system.foundation.multilingual import tokenize_multilingual

    multi = [t.lower() for t in tokenize_multilingual(norm) if t and t.lower() not in _STOPWORDS_NFC]
    return base + multi if multi else base


def pack_vector(vec: Sequence[float]) -> bytes:
    return array.array("f", (float(x) for x in vec)).tobytes()


def unpack_vector(blob: Any) -> array.array:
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
    n = min(len(a), len(b))
    if n == 0 or len(a) != len(b):
        return 0.0
    if _SUMPROD is not None:
        dot, na, nb = _SUMPROD(a, b), _SUMPROD(a, a), _SUMPROD(b, b)
    else:
        dot = sum(x * y for x, y in zip(a, b, strict=False))
        na = sum(x * x for x in a)
        nb = sum(y * y for y in b)
    denom = math.sqrt(na * nb)
    return float(dot / denom) if denom > 1e-12 else 0.0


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
    return _l2_normalize([x / used for x in acc]) if used else []


def _pure_python_batch_cosine(query_vec: Sequence[float], candidate_blobs: Sequence[Any]) -> List[float]:
    total = len(candidate_blobs)
    q_len = len(query_vec)
    if total == 0 or q_len == 0:
        return [0.0] * total
    sumprod = _SUMPROD
    q_norm_sq = sumprod(query_vec, query_vec) if sumprod is not None else sum(v * v for v in query_vec)
    if q_norm_sq <= 1e-24:
        return [0.0] * total
    q_norm = math.sqrt(q_norm_sq)
    expected_bytes = q_len * 4

    out: List[float] = [0.0] * total
    for idx, blob in enumerate(candidate_blobs):
        if not blob:
            continue
        try:
            mv = memoryview(blob)
            if mv.nbytes != expected_bytes:
                continue
            cvec_view: Sequence[float] = mv.cast("f")
        except (TypeError, ValueError):
            arr = unpack_vector(blob)
            if len(arr) != q_len:
                continue
            cvec_view = arr
        if sumprod is not None:
            c_norm_sq = sumprod(cvec_view, cvec_view)
            if c_norm_sq > 1e-24:
                out[idx] = float(sumprod(query_vec, cvec_view) / (q_norm * math.sqrt(c_norm_sq)))
        else:
            out[idx] = cosine_similarity(query_vec, cvec_view)
    return out


_VECTOR_CACHE_MAX_ENTRIES = 16
_VECTOR_CACHE_LOCK = threading.Lock()
_VECTOR_MATRIX_CACHE: "OrderedDict[Tuple[Any, ...], Tuple[Optional[List[int]], Any, int]]" = OrderedDict()


def invalidate_vector_cache(db_path: Optional[Union[str, Path]] = None) -> None:
    """Clear in-process L2-normalized NumPy vector matrix cache."""
    with _VECTOR_CACHE_LOCK:
        if db_path is None:
            _VECTOR_MATRIX_CACHE.clear()
            return
        prefix = str(db_path)
        for k in [
            k
            for k in _VECTOR_MATRIX_CACHE
            if k and (k[0] == prefix or (prefix == ":memory:" and str(k[0]).startswith(":memory:")))
        ]:
            _VECTOR_MATRIX_CACHE.pop(k, None)


def _extract_valid_blobs(candidate_blobs: Sequence[Any], expected_bytes: int) -> Tuple[List[int], List[bytes], bool]:
    valid_indices: List[int] = []
    valid_blobs: List[bytes] = []
    all_valid = True
    for idx, blob in enumerate(candidate_blobs):
        if isinstance(blob, bytes) and len(blob) == expected_bytes:
            valid_indices.append(idx)
            valid_blobs.append(blob)
        elif blob and isinstance(blob, (bytearray, memoryview)):
            raw = bytes(blob)
            if len(raw) == expected_bytes:
                valid_indices.append(idx)
                valid_blobs.append(raw)
            else:
                all_valid = False
        else:
            all_valid = False
    return valid_indices, valid_blobs, all_valid


def _cached_numpy_batch_cosine(
    query_vec: Sequence[float],
    candidate_blobs: Sequence[Any],
    *,
    cache_key: Optional[Tuple[Any, ...]] = None,
) -> List[float]:
    total, q_len = len(candidate_blobs), len(query_vec)
    if total == 0 or q_len == 0:
        return [0.0] * total
    if cache_key is None or not _HAS_NUMPY or _np is None:
        return _numpy_batch_cosine(query_vec, candidate_blobs)
    try:
        q_arr = _np.asarray(query_vec, dtype=_np.float32)
        q_norm = float(_np.linalg.norm(q_arr))
        if q_norm <= 1e-12:
            return [0.0] * total
        q_unit = q_arr / q_norm

        with _VECTOR_CACHE_LOCK:
            cached = _VECTOR_MATRIX_CACHE.get(cache_key)
            if cached is not None:
                _VECTOR_MATRIX_CACHE.move_to_end(cache_key)

        if cached is None:
            valid_indices, valid_blobs, all_valid = _extract_valid_blobs(candidate_blobs, q_len * 4)
            if not valid_blobs:
                return [0.0] * total
            mat = _np.frombuffer(b"".join(valid_blobs), dtype=_np.float32).reshape(len(valid_blobs), q_len)
            row_norms = _np.sqrt(_np.einsum("ij,ij->i", mat, mat))
            safe_norms = _np.where(row_norms > 1e-12, row_norms, 1.0)
            norm_mat = _np.where(row_norms[:, None] > 1e-12, mat / safe_norms[:, None], 0.0).astype(_np.float32)
            cached = (None if all_valid else valid_indices, norm_mat, total)
            with _VECTOR_CACHE_LOCK:
                _VECTOR_MATRIX_CACHE[cache_key] = cached
                _VECTOR_MATRIX_CACHE.move_to_end(cache_key)
                while len(_VECTOR_MATRIX_CACHE) > _VECTOR_CACHE_MAX_ENTRIES:
                    _VECTOR_MATRIX_CACHE.popitem(last=False)

        v_indices, norm_mat, _ = cached
        sim_list: List[float] = [float(x) for x in (norm_mat @ q_unit).tolist()]
        if v_indices is None:
            return sim_list
        out = [0.0] * total
        for orig_idx, val in zip(v_indices, sim_list, strict=False):
            out[orig_idx] = val
        return out
    except Exception:
        return _numpy_batch_cosine(query_vec, candidate_blobs)


def _numpy_batch_cosine(query_vec: Sequence[float], candidate_blobs: Sequence[Any]) -> List[float]:
    total, q_len = len(candidate_blobs), len(query_vec)
    if total == 0 or q_len == 0:
        return [0.0] * total
    if not _HAS_NUMPY or _np is None:
        return _pure_python_batch_cosine(query_vec, candidate_blobs)

    valid_indices, valid_blobs, all_valid = _extract_valid_blobs(candidate_blobs, q_len * 4)
    if not valid_blobs:
        return [0.0] * total
    try:
        q_arr = _np.asarray(query_vec, dtype=_np.float32)
        q_norm = float(_np.linalg.norm(q_arr))
        if q_norm <= 1e-12:
            return [0.0] * total
        mat = _np.frombuffer(b"".join(valid_blobs), dtype=_np.float32).reshape(len(valid_blobs), q_len)
        dots = mat @ q_arr
        row_norms = _np.sqrt(_np.einsum("ij,ij->i", mat, mat))
        denoms = row_norms * q_norm
        safe_denoms = _np.where(denoms > 1e-12, denoms, 1.0)
        sim_list: List[float] = [float(x) for x in _np.where(denoms > 1e-12, dots / safe_denoms, 0.0).tolist()]
        if all_valid:
            return sim_list
        out = [0.0] * total
        for orig_idx, val in zip(valid_indices, sim_list, strict=False):
            out[orig_idx] = val
        return out
    except Exception:
        return _pure_python_batch_cosine(query_vec, candidate_blobs)


def local_tfidf_embed(text: str, dim: int = LOCAL_EMBED_DIM) -> List[float]:
    """Build 256-dim offline dense vector preserving Vietnamese NFC diacritics + light ASCII recall bridge."""
    nfc_tokens = _tokenize_nfc(text)
    ascii_tokens = _tokenize_ascii(text)
    if not nfc_tokens and not ascii_tokens:
        return [0.0] * dim

    features: Dict[str, float] = {}
    for tok in nfc_tokens:
        features[f"wn:{tok}"] = features.get(f"wn:{tok}", 0.0) + 2.6
        if len(tok) >= 3:
            for i in range(len(tok) - 2):
                ck = f"cn:{tok[i : i + 3]}"
                features[ck] = features.get(ck, 0.0) + 1.1
    for i in range(len(nfc_tokens) - 1):
        bk = f"bn:{nfc_tokens[i]}_{nfc_tokens[i + 1]}"
        features[bk] = features.get(bk, 0.0) + 3.0
    for atok in ascii_tokens:
        ak = f"wa:{atok}"
        features[ak] = features.get(ak, 0.0) + 0.25

    vec = [0.0] * dim
    for feat, raw_w in features.items():
        h = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(h[:4], "little") % dim
        sign = 1.0 if (h[4] & 1) == 0 else -1.0
        vec[idx] += sign * (raw_w if raw_w < 1.0 else (1.0 + math.log(raw_w)))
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
        raise RuntimeError(f"Không kết nối được tới dịch vụ Embedding ({url.split('?', 1)[0]}): {exc.reason}") from exc


def _dispatch_post_json(url: str, payload: Dict[str, Any], headers: Optional[Dict[str, str]] = None, timeout: int = 30) -> Dict[str, Any]:
    import karius_academic_system.ai.rag as rag_pkg

    return rag_pkg._post_json(url, payload, headers=headers, timeout=timeout)


def _embed_remote_provider(prov: str, eff_model: str, eff_url: str, api_key: str, texts: Sequence[str], timeout: int) -> Tuple[str, List[List[float]]]:
    if prov == "ollama":
        try:
            resp = _dispatch_post_json(f"{eff_url}/api/embed", {"model": eff_model, "input": list(texts)}, timeout=timeout)
            embs = resp.get("embeddings")
            if isinstance(embs, list) and len(embs) == len(texts):
                return f"ollama:{eff_model}", [_l2_normalize([float(x) for x in v]) for v in embs]
        except RuntimeError:
            pass
        vecs = [
            _l2_normalize([float(x) for x in (_dispatch_post_json(f"{eff_url}/api/embeddings", {"model": eff_model, "prompt": t}, timeout=timeout).get("embedding") or [])])
            for t in texts
        ]
        return f"ollama:{eff_model}", vecs
    if prov == "openai_compat":
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        resp = _dispatch_post_json(f"{eff_url}/embeddings", {"model": eff_model, "input": list(texts)}, headers=headers, timeout=timeout)
        data = sorted(resp.get("data") or [], key=lambda x: int(x.get("index", 0)))
        vecs = [_l2_normalize([float(x) for x in item.get("embedding", [])]) for item in data]
        if len(vecs) != len(texts):
            raise RuntimeError("Số lượng vector trả về không khớp đầu vào.")
        return f"openai:{eff_model}", vecs
    if prov == "gemini":
        if not api_key:
            raise RuntimeError("Thiếu API Key cho Google Gemini Embeddings.")
        url = f"{eff_url}/models/{eff_model}:embedContent"
        headers = {"x-goog-api-key": api_key}
        vecs = [
            _l2_normalize([float(x) for x in ((_dispatch_post_json(url, {"content": {"parts": [{"text": t}]}}, headers=headers, timeout=timeout).get("embedding") or {}).get("values") or [])])
            for t in texts
        ]
        return f"gemini:{eff_model}", vecs
    if prov == "model2vec":
        from model2vec import StaticModel  # type: ignore

        mat = StaticModel.from_pretrained(eff_model).encode(list(texts))
        return f"model2vec:{eff_model}", [_l2_normalize([float(x) for x in row]) for row in mat]
    return LOCAL_EMBED_MODEL, [local_tfidf_embed(t) for t in texts]


def embed_texts(texts: Sequence[str], *, provider: str = "local_tfidf", model: str = "", base_url: str = "", api_key: str = "", allow_fallback: bool = True, timeout: int = 30) -> Tuple[str, List[List[float]]]:
    """Generate embeddings for texts with graceful fallback to offline `local_vi_nfc:256`."""
    prov = (provider or "local_tfidf").strip().lower()
    if prov not in EMBEDDING_PROVIDERS:
        prov = "local_tfidf"
    if prov == "local_tfidf":
        return LOCAL_EMBED_MODEL, [local_tfidf_embed(t) for t in texts]
    meta = EMBEDDING_PROVIDERS[prov]
    eff_model = (model or meta["default_model"]).strip()
    eff_url = (base_url or meta["default_base_url"]).rstrip("/")
    try:
        return _embed_remote_provider(prov, eff_model, eff_url, api_key, texts, timeout)
    except Exception:
        if not allow_fallback:
            raise
    return LOCAL_EMBED_MODEL, [local_tfidf_embed(t) for t in texts]


def _resolve_space_id(provider: str, model: str, dim: int, explicit_space_id: Optional[str]) -> str:
    if explicit_space_id and str(explicit_space_id).strip():
        return str(explicit_space_id).strip()
    prov = (provider or "local_tfidf").strip().lower()
    if prov == "local_tfidf":
        return LOCAL_EMBED_MODEL
    meta = EMBEDDING_PROVIDERS.get(prov, EMBEDDING_PROVIDERS["local_tfidf"])
    eff_model = (model or meta["default_model"]).strip()
    return f"{prov}:{eff_model}:{dim}" if dim > 0 else f"{prov}:{eff_model}"


def _plan_incremental_chunks(rows: Sequence[Dict[str, Any]], existing_rows: Sequence[Dict[str, Any]], initial_space_id: str, *, force: bool, activate_space: bool) -> Tuple[List[Tuple[Dict[str, Any], str]], List[Tuple[int, bytes, str]], List[Tuple[int, str, bytes]], int, int]:
    existing_by_cid = {int(r["chunk_id"]): r for r in existing_rows}
    existing_by_sha: Dict[str, bytes] = {}
    for r in existing_rows:
        rsha = str(r.get("chunk_sha256") or "")
        if rsha and r.get("vector"):
            existing_by_sha.setdefault(rsha, bytes(r["vector"]))

    to_embed: List[Tuple[Dict[str, Any], str]] = []
    reused_updates: List[Tuple[int, bytes, str]] = []
    legacy_sync: List[Tuple[int, str, bytes]] = []
    skipped = 0
    reused = 0
    sync_legacy_space = initial_space_id == LOCAL_EMBED_MODEL or activate_space

    for r in rows:
        cid = int(r["chunk_id"])
        csha = str(r.get("chunk_sha256") or "") or compute_chunk_sha256(
            str(r.get("name") or ""), str(r.get("heading") or ""), str(r.get("text_content") or "")
        )
        if not force:
            ex = existing_by_cid.get(cid)
            if ex is not None and str(ex.get("chunk_sha256") or "") == csha and ex.get("vector"):
                skipped += 1
                if r.get("vector_f32") is None and sync_legacy_space:
                    legacy_sync.append((cid, initial_space_id, bytes(ex["vector"])))
                continue
            cached_blob = existing_by_sha.get(csha)
            if cached_blob is not None:
                reused_updates.append((cid, cached_blob, csha))
                reused += 1
                if sync_legacy_space or r.get("vector_f32") is None:
                    legacy_sync.append((cid, initial_space_id, cached_blob))
                continue
        to_embed.append((r, csha))
    return to_embed, reused_updates, legacy_sync, skipped, reused


def _embed_and_store_batches(handle: StorageDB, to_embed: Sequence[Tuple[Dict[str, Any], str]], *, prov: str, model: str, base_url: str, api_key: str, space_id: Optional[str], eff_space_id: str, used_model: str, detected_dim: int, activate_space: bool, batch_size: int, processed_start: int, total: int, progress_cb: Optional[Callable[[float, str], None]], legacy_sync_updates: List[Tuple[int, str, bytes]]) -> Tuple[int, str, str, int]:
    indexed_new = 0
    processed = processed_start
    bsize = max(1, int(batch_size))

    for start in range(0, len(to_embed), bsize):
        batch_pairs = to_embed[start : start + bsize]
        texts = [f"{r.get('name', '')}\n{r.get('heading', '')}\n{r.get('text_content', '')}" for r, _ in batch_pairs]
        used_model, vecs = embed_texts(texts, provider=prov, model=model, base_url=base_url, api_key=api_key, allow_fallback=True)
        if vecs and vecs[0]:
            detected_dim = len(vecs[0])
            if not space_id:
                eff_space_id = LOCAL_EMBED_MODEL if used_model == LOCAL_EMBED_MODEL else f"{used_model}:{detected_dim}"

        v2_batch: List[Tuple[int, bytes, str]] = []
        for (r, csha), vec in zip(batch_pairs, vecs, strict=False):
            if not vec:
                continue
            cid = int(r["chunk_id"])
            blob = pack_vector(vec)
            v2_batch.append((cid, blob, csha))
            if eff_space_id == LOCAL_EMBED_MODEL or activate_space or r.get("vector_f32") is None:
                legacy_sync_updates.append((cid, used_model, blob))

        if v2_batch:
            indexed_new += handle.upsert_chunk_vectors_for_space(eff_space_id, v2_batch, dim=detected_dim or None)
            with handle._lock:
                handle._conn.executemany(
                    "UPDATE doc_chunks SET chunk_sha256 = ? WHERE chunk_id = ? AND chunk_sha256 = ''",
                    [(csha, cid) for cid, _, csha in v2_batch],
                )
                handle._conn.commit()
        processed += len(batch_pairs)
        if progress_cb and total > 0:
            progress_cb(100.0 * min(total, processed) / total, f"{min(total, processed)}/{total} phân đoạn")
    return indexed_new, eff_space_id, used_model, detected_dim


def index_embeddings(*, db: Optional[StorageDB] = None, provider: str = "local_tfidf", model: str = "", base_url: str = "", api_key: str = "", force: bool = False, branch: Optional[str] = None, item_ids: Optional[Sequence[str]] = None, batch_size: int = 32, progress_cb: Optional[Callable[[float, str], None]] = None, space_id: Optional[str] = None, activate_space: bool = False) -> Dict[str, Any]:
    """Incremental content-hash (`chunk_sha256`) multi-space vector indexing into `chunk_vectors_v2` & `doc_chunks`."""
    t0 = time.monotonic()
    own = db is None
    handle = db or StorageDB()
    try:
        prov = (provider or "local_tfidf").strip().lower()
        meta = EMBEDDING_PROVIDERS.get(prov, EMBEDDING_PROVIDERS["local_tfidf"])
        eff_model = (model or meta["default_model"]).strip()
        initial_space_id = str(space_id).strip() if (space_id and str(space_id).strip()) else (LOCAL_EMBED_MODEL if prov == "local_tfidf" else f"{prov}:{eff_model}")

        rows = handle.iter_chunks(branch=branch, item_ids=item_ids)
        existing_rows = handle.get_chunk_vectors_for_space(initial_space_id)
        to_embed, reused_updates, legacy_sync, skipped_chunks, reused_chunks = _plan_incremental_chunks(rows, existing_rows, initial_space_id, force=force, activate_space=activate_space)

        eff_space_id = initial_space_id
        used_model = LOCAL_EMBED_MODEL if prov == "local_tfidf" else f"{prov}:{eff_model}"
        detected_dim = LOCAL_EMBED_DIM if prov == "local_tfidf" else (int(existing_rows[0].get("dim") or 0) if existing_rows else 0)
        if reused_updates:
            handle.upsert_chunk_vectors_for_space(eff_space_id, reused_updates)

        indexed_new, eff_space_id, used_model, detected_dim = _embed_and_store_batches(
            handle, to_embed, prov=prov, model=model, base_url=base_url, api_key=api_key,
            space_id=space_id, eff_space_id=eff_space_id, used_model=used_model, detected_dim=detected_dim,
            activate_space=activate_space, batch_size=batch_size, processed_start=skipped_chunks + reused_chunks,
            total=len(rows), progress_cb=progress_cb, legacy_sync_updates=legacy_sync,
        )
        if legacy_sync:
            handle.update_chunk_vectors(legacy_sync)
        if detected_dim > 0:
            active_flag = bool(activate_space or handle.get_active_embedding_space() is None)
            handle.register_embedding_space(eff_space_id, provider="local_tfidf" if used_model == LOCAL_EMBED_MODEL else prov, model=used_model, dim=detected_dim, active=active_flag)
        invalidate_vector_cache(handle.path)
        return {
            "ok": True, "embed_model": used_model, "space_id": eff_space_id, "dim": detected_dim,
            "indexed_chunks": indexed_new + reused_chunks, "embedded_new_chunks": indexed_new,
            "reused_chunks": reused_chunks, "skipped_chunks": skipped_chunks, "total_candidates": len(rows),
            "elapsed_ms": round((time.monotonic() - t0) * 1000.0, 2), "stats": handle.rag_stats(),
        }
    finally:
        if own:
            handle.close()
