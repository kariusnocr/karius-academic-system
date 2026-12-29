"""Public Hybrid RAG v2 service entrypoints: `hybrid_search()` and multi-space `find_related_documents()` (`ai/rag/service.py`)."""

from __future__ import annotations

import time
from collections import Counter
from typing import Any, Dict, List, Optional, Sequence, Tuple

from karius_academic_system.ai.rag.embedder import (
    LOCAL_EMBED_MODEL,
    _average_vectors,
    _tokenize_ascii,
    cosine_similarity,
    local_tfidf_embed,
    unpack_vector,
)
from karius_academic_system.ai.rag.fusion import (
    DEFAULT_RRF_K,
    fuse_stage1_candidates,
    resolve_filter_scope,
    retrieve_vector_channel,
)
from karius_academic_system.ai.rag.lexical import _bm25_chunk_ranking, _nfc_diacritic_ranks
from karius_academic_system.ai.rag.reranker import rerank_hits
from karius_academic_system.store.sqlite_store import StorageDB


def _empty_search_response(
    q: str,
    handle: StorageDB,
    *,
    space_id: Optional[str],
    k_val: int,
    rerank: bool,
    t0: float,
) -> Dict[str, Any]:
    return {
        "ok": True,
        "query": q,
        "embed_model": LOCAL_EMBED_MODEL,
        "space_id": space_id or LOCAL_EMBED_MODEL,
        "rrf_k": k_val,
        "rerank": bool(rerank),
        "has_fts5": bool(handle.has_chunks_fts),
        "has_sqlite_vec": bool(handle.has_sqlite_vec),
        "count": 0,
        "elapsed_ms": round((time.monotonic() - t0) * 1000.0, 2),
        "results": [],
    }


def _load_media_segment_hits(
    handle: StorageDB,
    query: str,
    *,
    effective_item_ids: Optional[List[str]],
    branch: Optional[str],
    excluded_file_ids: set[str],
    limit: int,
) -> List[Dict[str, Any]]:
    seg_hits = handle.search_media_segments(query, file_ids=effective_item_ids, limit=max(limit * 2, 20))
    if branch:
        prefix = branch.rstrip("/") + "/"
        seg_hits = [
            s for s in seg_hits
            if str(s.get("parent_path") or "") == branch or str(s.get("parent_path") or "").startswith(prefix)
        ]
    if excluded_file_ids:
        seg_hits = [s for s in seg_hits if str(s.get("file_id") or "") not in excluded_file_ids]
    return seg_hits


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
    tags: Optional[Sequence[str]] = None,
    exclude_tags: Optional[Sequence[str]] = None,
    source_kinds: Optional[Sequence[str]] = None,
    lang: Optional[str] = None,
    collection_id: Optional[str] = None,
    space_id: Optional[str] = None,
    rerank: bool = True,
    reranker: Optional[str] = None,
) -> Dict[str, Any]:
    """Hybrid RAG v2 search: BM25 (16-script + formulas) + Multi-Space Vector KNN + PPR RRF + Stage 2 Reranker."""
    t0 = time.monotonic()
    q = (query or "").strip()
    lim = max(1, min(100, int(limit or 10)))
    k_val = max(1, int(rrf_k))
    if not q:
        return {"ok": True, "query": "", "count": 0, "rrf_k": k_val, "elapsed_ms": 0.0, "results": []}

    own = db is None
    handle = db or StorageDB()
    try:
        effective_ids, excluded_ids, is_empty = resolve_filter_scope(
            handle, item_ids=item_ids, tags=tags, exclude_tags=exclude_tags, lang=lang, collection_id=collection_id
        )
        if is_empty:
            return _empty_search_response(q, handle, space_id=space_id, k_val=k_val, rerank=rerank, t0=t0)

        norm_source_kinds = {str(s).strip().lower() for s in (source_kinds or []) if str(s).strip()}
        tokens = _tokenize_ascii(q)
        pool_limit = max(lim * 5, 50)

        bm25_rows = _bm25_chunk_ranking(handle, tokens, query=q, branch=branch, item_ids=effective_ids, limit=pool_limit)
        bm25_ranks: Dict[int, int] = {}
        chunk_meta: Dict[int, Dict[str, Any]] = {}
        for row in bm25_rows:
            if excluded_ids and (str(row.get("item_id") or "") in excluded_ids or str(row.get("doc_uid") or "") in excluded_ids):
                continue
            cid = int(row["chunk_id"])
            bm25_ranks[cid] = len(bm25_ranks) + 1
            chunk_meta[cid] = row

        used_model, target_space_id, query_vec, vec_ranks, vec_sims = retrieve_vector_channel(
            handle, q,
            provider=provider, model=model, base_url=base_url, api_key=api_key,
            space_id=space_id, branch=branch, effective_item_ids=effective_ids,
            excluded_file_ids=excluded_ids, pool_limit=pool_limit, chunk_meta=chunk_meta,
        )
        nfc_ranks = _nfc_diacritic_ranks(q, chunk_meta, pool_limit)
        seg_hits = _load_media_segment_hits(
            handle, q, effective_item_ids=effective_ids, branch=branch, excluded_file_ids=excluded_ids, limit=lim
        )

        fused = fuse_stage1_candidates(
            handle,
            tokens=tokens, query_vec=query_vec, chunk_meta=chunk_meta,
            bm25_ranks=bm25_ranks, vec_ranks=vec_ranks, vec_sims=vec_sims,
            nfc_ranks=nfc_ranks, seg_hits=seg_hits, norm_source_kinds=norm_source_kinds, k_val=k_val,
        )
        stage1_pool = fused[: max(lim * 3, 30)]
        final_ranked = (
            rerank_hits(q, stage1_pool, db=handle, reranker=reranker, ollama_base_url=base_url or "http://localhost:11434")
            if (rerank and stage1_pool)
            else stage1_pool
        )
        top = final_ranked[:lim]
        return {
            "ok": True,
            "query": q,
            "embed_model": used_model,
            "space_id": target_space_id or used_model,
            "rrf_k": k_val,
            "rerank": bool(rerank),
            "reranker": (top[0].get("reranker_used") if (rerank and top) else (reranker or "none")),
            "has_fts5": bool(handle.has_chunks_fts),
            "has_sqlite_vec": bool(handle.has_sqlite_vec),
            "count": len(top),
            "elapsed_ms": round((time.monotonic() - t0) * 1000.0, 2),
            "results": top,
        }
    finally:
        if own:
            handle.close()


def _resolve_related_space_vectors(handle: StorageDB, space_id: Optional[str]) -> Tuple[str, Dict[int, Any]]:
    """Load precomputed multi-space vectors from `chunk_vectors_v2` for `space_id` or active space."""
    eff_space = str(space_id or "").strip()
    if not eff_space:
        active = handle.get_active_embedding_space()
        if active and active.get("space_id"):
            eff_space = str(active["space_id"])
    if not eff_space:
        return LOCAL_EMBED_MODEL, {}
    v2_rows = handle.get_chunk_vectors_for_space(eff_space)
    return eff_space, {int(r["chunk_id"]): r["vector"] for r in v2_rows if r.get("vector")}


def find_related_documents(
    doc_uid_or_item_id: str,
    *,
    db: Optional[StorageDB] = None,
    limit: int = 6,
    space_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Find related documents (See Also) querying multi-space `chunk_vectors_v2` with fallback to legacy/local vectors."""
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
        eff_space, v2_vec_map = _resolve_related_space_vectors(handle, space_id)
        all_chunks = handle.iter_chunks()

        by_doc: Dict[str, Dict[str, Any]] = {}
        for c in all_chunks:
            iid = str(c["item_id"])
            entry = by_doc.setdefault(
                iid,
                {
                    "item_id": iid, "doc_uid": str(c.get("doc_uid") or ""),
                    "name": str(c.get("name") or iid), "parent_path": str(c.get("parent_path") or ""),
                    "mime_type": str(c.get("mime_type") or ""), "size": int(c.get("size") or 0),
                    "vectors": [], "tokens": Counter(),
                },
            )
            cid = int(c["chunk_id"])
            v2_blob = v2_vec_map.get(cid)
            if v2_blob:
                entry["vectors"].append(unpack_vector(v2_blob))
            elif c.get("vector_f32") and c.get("embed_model") == LOCAL_EMBED_MODEL and not v2_vec_map:
                entry["vectors"].append(unpack_vector(c["vector_f32"]))
            elif not v2_vec_map:
                entry["vectors"].append(local_tfidf_embed(f"{c.get('name', '')}\n{c.get('heading', '')}\n{c.get('text_content', '')}"))
            entry["tokens"].update(_tokenize_ascii(f"{c.get('name', '')} {c.get('heading', '')} {c.get('text_content', '')[:800]}"))

        if target_item_id in by_doc and by_doc[target_item_id]["vectors"]:
            t_vec = _average_vectors(by_doc[target_item_id]["vectors"])
            t_tokens = {k for k, _ in by_doc[target_item_id]["tokens"].most_common(40)}
        else:
            t_txt = f"{target.get('name', '')} {target.get('parent_path', '')}"
            t_vec = local_tfidf_embed(t_txt)
            t_tokens = set(_tokenize_ascii(t_txt))

        scored: List[Dict[str, Any]] = []
        for iid, entry in by_doc.items():
            if iid == target_item_id:
                continue
            d_vec = _average_vectors(entry["vectors"])
            sim = cosine_similarity(t_vec, d_vec) if (t_vec and d_vec and len(t_vec) == len(d_vec)) else 0.0
            shared = sorted(t_tokens & {k for k, _ in entry["tokens"].most_common(40)})[:6]
            score = min(1.0, sim + min(0.15, 0.03 * len(shared)))
            if score <= 0.05:
                continue
            scored.append(
                {
                    "item_id": iid, "id": iid, "doc_uid": entry["doc_uid"],
                    "name": entry["name"], "parent_path": entry["parent_path"],
                    "mime_type": entry["mime_type"], "size": entry["size"],
                    "similarity": round(score, 4), "shared_terms": shared,
                    "reason": f"Chủ đề chung: {', '.join(shared[:4])}" if shared else "Ngữ nghĩa tương đồng cao",
                }
            )
        scored.sort(key=lambda r: r["similarity"], reverse=True)
        return {
            "ok": True,
            "space_id": eff_space,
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
