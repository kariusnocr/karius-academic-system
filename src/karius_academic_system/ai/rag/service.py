"""Public Hybrid RAG v2 service entrypoints: `hybrid_search()` and multi-space `find_related_documents()` (`ai/rag/service.py`)."""

from __future__ import annotations

import time
from collections import Counter
from typing import Any, Dict, List, Optional, Sequence, Tuple

from karius_academic_system.ai.rag.chunker import infer_source_kind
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
    fuse_hipporag_multi_hop,
    fuse_stage1_candidates,
    resolve_filter_scope,
    retrieve_vector_channel,
)
from karius_academic_system.ai.rag.lexical import _bm25_chunk_ranking, _nfc_diacritic_ranks
from karius_academic_system.ai.rag.reranker import late_interaction_rerank, rerank_hits
from karius_academic_system.ops.graph_ppr import two_tier_hipporag_ppr
from karius_academic_system.ops.kg.triples import recognition_memory_filter
from karius_academic_system.store.kg_triples_repo import load_hipporag_graph_edges
from karius_academic_system.store.sqlite_store import StorageDB


def _has_kg_triples(handle: StorageDB) -> bool:
    """Return True if `kg_triples` exists and contains at least one row."""
    try:
        with handle._lock:
            row = handle._conn.execute("SELECT 1 FROM kg_triples LIMIT 1").fetchone()
        return row is not None
    except Exception:
        return False


def _normalize_ppr_doc_scores(raw: Any) -> Dict[str, float]:
    """Extract `{doc_uid: float}` mapping from a `two_tier_hipporag_ppr` result."""
    mapping = raw
    if isinstance(raw, dict):
        for key in ("doc_scores", "scores", "doc_boosts", "results"):
            if isinstance(raw.get(key), dict):
                mapping = raw[key]
                break
    if not isinstance(mapping, dict):
        return {}
    out: Dict[str, float] = {}
    for k, v in mapping.items():
        if not isinstance(v, (int, float)) or float(v) <= 0.0:
            continue
        sk = str(k)
        uid = sk[4:] if sk.startswith("doc:") else sk
        out[uid] = max(out.get(uid, 0.0), float(v))
    return out


def _build_hipporag_seeds(
    handle: StorageDB,
    query: str,
    pool: Sequence[Dict[str, Any]],
) -> Tuple[Dict[str, float], Dict[str, float]]:
    """Build passage and entity seed weights for HippoRAG 2 two-tier PPR."""
    seed_doc_weights: Dict[str, float] = {}
    for item in pool[:10]:
        uid = str(item.get("doc_uid") or "").strip()
        if uid:
            w = max(0.05, float(item.get("rrf_score") or 0.0), float(item.get("cosine") or 0.0))
            seed_doc_weights[uid] = max(seed_doc_weights.get(uid, 0.0), w)

    all_triples, _ = load_hipporag_graph_edges(handle, min_syn_sim=0.82)
    kept_triples = recognition_memory_filter(query, all_triples, top_k=12) if all_triples else []
    seed_entity_weights: Dict[str, float] = {}
    for kt in kept_triples:
        rec_sc = max(0.05, float(kt.get("recognition_score") or kt.get("confidence") or 0.5))
        head = str(kt.get("head_entity") or "").strip()
        tail = str(kt.get("tail_entity") or "").strip()
        if head:
            seed_entity_weights[head] = max(seed_entity_weights.get(head, 0.0), rec_sc)
        if tail:
            seed_entity_weights[tail] = max(seed_entity_weights.get(tail, 0.0), rec_sc * 0.85)
    return seed_doc_weights, seed_entity_weights


def _query_two_tier_hipporag(
    handle: StorageDB,
    query: str,
    pool: Sequence[Dict[str, Any]] = (),
) -> Optional[Dict[str, float]]:
    """Invoke `two_tier_hipporag_ppr` with passage + recognition-memory entity seed weights."""
    try:
        seed_docs, seed_entities = _build_hipporag_seeds(handle, query, pool)
        if not seed_docs and not seed_entities:
            return {}
        raw = two_tier_hipporag_ppr(
            handle,
            seed_doc_weights=seed_docs,
            seed_entity_weights=seed_entities,
        )
        return _normalize_ppr_doc_scores(raw)
    except Exception:
        return None


def _filter_triple_ppr_scores(
    handle: StorageDB,
    scores: Dict[str, float],
    *,
    effective_ids: Optional[Sequence[str]],
    excluded_ids: set[str],
    branch: Optional[str],
    norm_source_kinds: set[str],
) -> Dict[str, float]:
    """Enforce active search filters (`effective_ids`, `excluded_ids`, `branch`, `source_kinds`) on PPR candidates."""
    if not scores or (effective_ids is None and not excluded_ids and not branch and not norm_source_kinds):
        return dict(scores)
    eff_set = set(effective_ids) if effective_ids is not None else None
    prefix = (branch.rstrip("/") + "/") if branch else ""
    uids = list(scores.keys())
    meta_by_uid: Dict[str, Tuple[str, str, str, str]] = {}
    with handle._lock:
        for i in range(0, len(uids), 400):
            chunk = uids[i : i + 400]
            ph = ",".join("?" for _ in chunk)
            rows = handle._conn.execute(
                "SELECT d.doc_uid, d.item_id, COALESCE(i.name, d.doc_uid) AS name, "
                "COALESCE(i.parent_path, '') AS parent_path, COALESCE(i.mime_type, '') AS mime_type "
                f"FROM documents d LEFT JOIN items i ON i.id = d.item_id WHERE d.doc_uid IN ({ph})",
                chunk,
            ).fetchall()
            for r in rows:
                meta_by_uid[str(r["doc_uid"])] = (
                    str(r["item_id"] or ""),
                    str(r["name"] or ""),
                    str(r["parent_path"] or ""),
                    str(r["mime_type"] or ""),
                )

    kept: Dict[str, float] = {}
    for uid, sc in scores.items():
        meta = meta_by_uid.get(uid)
        if meta is None:
            continue
        iid, name, ppath, mime_t = meta
        if eff_set is not None and iid not in eff_set and uid not in eff_set:
            continue
        if excluded_ids and (iid in excluded_ids or uid in excluded_ids):
            continue
        if branch and ppath != branch and not ppath.startswith(prefix):
            continue
        if norm_source_kinds and infer_source_kind(name, mime_t, is_media_segment=False) not in norm_source_kinds:
            continue
        kept[uid] = sc
    return kept


def _fallback_kg_triple_doc_scores(handle: StorageDB, query: str) -> Dict[str, float]:
    """Direct 2-hop SQLite fallback over `kg_triples` when `two_tier_hipporag_ppr` is unavailable."""
    q_toks = set(_tokenize_ascii(query))
    if not q_toks:
        return {}
    try:
        with handle._lock:
            rows = handle._conn.execute(
                "SELECT head_entity, tail_entity, doc_uid, confidence FROM kg_triples LIMIT 5000"
            ).fetchall()
    except Exception:
        return {}
    if not rows:
        return {}

    seed_entities: set[str] = set()
    doc_scores: Dict[str, float] = {}
    parsed: List[Tuple[str, str, str, float]] = []
    for r in rows:
        h = str(r["head_entity"] or "").strip().lower()
        t = str(r["tail_entity"] or "").strip().lower()
        uid = str(r["doc_uid"] or "").strip()
        conf = max(0.1, min(1.0, float(r["confidence"] or 0.85)))
        if not h or not t:
            continue
        parsed.append((h, t, uid, conf))
        if (set(_tokenize_ascii(h)) & q_toks) or (set(_tokenize_ascii(t)) & q_toks):
            seed_entities.add(h)
            seed_entities.add(t)
            if uid:
                doc_scores[uid] = doc_scores.get(uid, 0.0) + conf

    if not seed_entities:
        return {}
    for h, t, uid, conf in parsed:
        if uid and (h in seed_entities or t in seed_entities):
            doc_scores[uid] = doc_scores.get(uid, 0.0) + (0.65 * conf)
    max_sc = max(doc_scores.values(), default=0.0)
    return {uid: round(sc / max_sc, 6) for uid, sc in doc_scores.items()} if max_sc > 0.0 else {}


def _apply_multi_hop_triples(
    handle: StorageDB,
    query: str,
    pool: List[Dict[str, Any]],
    *,
    tokens: Sequence[str] = (),
    k_val: int = DEFAULT_RRF_K,
    top_k: int = 30,
    effective_ids: Optional[Sequence[str]] = None,
    excluded_ids: Optional[set[str]] = None,
    branch: Optional[str] = None,
    norm_source_kinds: Optional[set[str]] = None,
) -> Tuple[List[Dict[str, Any]], bool]:
    """Run HippoRAG 2 two-tier PPR and fuse multi-hop bridge documents into stage-1 candidates."""
    if not _has_kg_triples(handle):
        return pool, False
    scores = _query_two_tier_hipporag(handle, query, pool)
    if scores is None:
        scores = _fallback_kg_triple_doc_scores(handle, query)
    filtered = _filter_triple_ppr_scores(
        handle,
        scores,
        effective_ids=effective_ids,
        excluded_ids=excluded_ids or set(),
        branch=branch,
        norm_source_kinds=norm_source_kinds or set(),
    )
    if not filtered:
        return pool, False
    fused = fuse_hipporag_multi_hop(
        pool,
        filtered,
        handle=handle,
        tokens=tokens,
        k_val=k_val,
        top_k=max(len(pool) + len(filtered), int(top_k)),
    )
    any_hit = False
    for entry in fused:
        if entry.get("triple_ppr_score") is not None:
            entry.setdefault("multi_hop_score", entry["triple_ppr_score"])
            any_hit = True
    return fused, any_hit


def _empty_search_response(
    q: str,
    handle: StorageDB,
    *,
    space_id: Optional[str],
    k_val: int,
    rerank: bool,
    late_interaction: bool = False,
    multi_hop_triples: bool = False,
    t0: float,
) -> Dict[str, Any]:
    return {
        "ok": True,
        "query": q,
        "embed_model": LOCAL_EMBED_MODEL,
        "space_id": space_id or LOCAL_EMBED_MODEL,
        "rrf_k": k_val,
        "rerank": bool(rerank),
        "late_interaction": bool(late_interaction),
        "multi_hop_triples": bool(multi_hop_triples),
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
    late_interaction: bool = False,
    multi_hop_triples: bool = False,
) -> Dict[str, Any]:
    """Hybrid RAG v2 search: BM25 (16-script + formulas) + Multi-Space Vector KNN + PPR RRF + Stage 2 & Late-Interaction Reranker."""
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
            return _empty_search_response(
                q,
                handle,
                space_id=space_id,
                k_val=k_val,
                rerank=rerank,
                late_interaction=late_interaction,
                multi_hop_triples=multi_hop_triples,
                t0=t0,
            )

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
        multi_hop_applied = False
        if multi_hop_triples:
            stage1_pool, multi_hop_applied = _apply_multi_hop_triples(
                handle,
                q,
                stage1_pool,
                tokens=tokens,
                k_val=k_val,
                top_k=max(lim * 3, 30),
                effective_ids=effective_ids,
                excluded_ids=excluded_ids,
                branch=branch,
                norm_source_kinds=norm_source_kinds,
            )
        final_ranked = (
            rerank_hits(q, stage1_pool, db=handle, reranker=reranker, ollama_base_url=base_url or "http://localhost:11434")
            if (rerank and stage1_pool)
            else stage1_pool
        )
        if late_interaction and final_ranked:
            score_k = "rerank_score" if rerank else "rrf_score"
            final_ranked = late_interaction_rerank(
                q, final_ranked, top_k=lim, text_key="text_content", score_key=score_k
            )
        top = final_ranked[:lim]
        return {
            "ok": True,
            "query": q,
            "embed_model": used_model,
            "space_id": target_space_id or used_model,
            "rrf_k": k_val,
            "rerank": bool(rerank),
            "late_interaction": bool(late_interaction),
            "multi_hop_triples": bool(multi_hop_triples),
            "multi_hop_triples_applied": bool(multi_hop_applied),
            "reranker": (top[0].get("reranker_used") if ((rerank or late_interaction) and top) else (reranker or "none")),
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
