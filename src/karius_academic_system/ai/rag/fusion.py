"""Stage 1 RRF fusion, metadata filtering (`tags`/`lang`/`collection_id`/`source_kinds`), vector KNN & PPR boost (`ai/rag/fusion.py`)."""

from __future__ import annotations

import array
import hashlib
import heapq
import math
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from karius_academic_system.ai.rag.chunker import format_timestamp_hms, infer_source_kind
from karius_academic_system.ai.rag.embedder import (
    _SUMPROD,
    LOCAL_EMBED_DIM,
    LOCAL_EMBED_MODEL,
    _cached_numpy_batch_cosine,
    cosine_similarity,
    embed_texts,
    local_tfidf_embed,
    pack_vector,
)
from karius_academic_system.ai.rag.lexical import _citation_label, _extract_chunk_timestamps, _make_snippet
from karius_academic_system.ops.graph_ppr import compute_personalized_pagerank, get_incremental_graph_cache
from karius_academic_system.ops.kg.weights import KG_RELATION_WEIGHTS
from karius_academic_system.store.media_repo import normalize_tag_value
from karius_academic_system.store.sqlite_store import StorageDB

DEFAULT_RRF_K = 60


def _intersect_allowed_ids(current: Optional[List[str]], allowed: Set[str]) -> Optional[List[str]]:
    if current is None:
        return sorted(allowed)
    return [x for x in current if x in allowed]


def resolve_filter_scope(
    handle: StorageDB,
    *,
    item_ids: Optional[Sequence[str]],
    tags: Optional[Sequence[str]],
    exclude_tags: Optional[Sequence[str]],
    lang: Optional[str],
    collection_id: Optional[str],
) -> Tuple[Optional[List[str]], Set[str], bool]:
    """Resolve `tags`, `exclude_tags`, `lang`, and `collection_id` into `(effective_item_ids, excluded_file_ids, empty_short_circuit)`."""
    effective_ids: Optional[List[str]] = [str(x) for x in item_ids if str(x)] if item_ids is not None else None
    excluded_ids: Set[str] = set()

    norm_tags = [normalize_tag_value(t) for t in (tags or []) if normalize_tag_value(t)]
    norm_exclude = [normalize_tag_value(t) for t in (exclude_tags or []) if normalize_tag_value(t)]

    if norm_tags:
        tag_matched = set(handle.find_files_by_tags(norm_tags, exclude_tags=norm_exclude or None))
        if not tag_matched:
            return [], excluded_ids, True
        effective_ids = _intersect_allowed_ids(effective_ids, tag_matched)
        if not effective_ids:
            return [], excluded_ids, True
    elif norm_exclude:
        excluded_ids = set(handle.find_files_by_tags(norm_exclude))

    clean_lang = str(lang or "").strip().lower()
    if clean_lang:
        with handle._lock:
            rows = handle._conn.execute(
                "SELECT item_id, doc_uid FROM documents WHERE LOWER(language) = ? OR LOWER(language) LIKE ?",
                (clean_lang, f"{clean_lang}-%"),
            ).fetchall()
        lang_allowed = {str(r["item_id"]) for r in rows if r["item_id"]} | {str(r["doc_uid"]) for r in rows if r["doc_uid"]}
        if not lang_allowed:
            return [], excluded_ids, True
        effective_ids = _intersect_allowed_ids(effective_ids, lang_allowed)
        if not effective_ids:
            return [], excluded_ids, True

    clean_col = str(collection_id or "").strip()
    if clean_col:
        with handle._lock:
            rows = handle._conn.execute(
                "SELECT ci.doc_uid, COALESCE(d.item_id, '') AS item_id "
                "FROM collection_items ci LEFT JOIN documents d ON d.doc_uid = ci.doc_uid WHERE ci.col_id = ?",
                (clean_col,),
            ).fetchall()
        col_allowed = {str(r["doc_uid"]) for r in rows if r["doc_uid"]} | {str(r["item_id"]) for r in rows if r["item_id"]}
        if not col_allowed:
            return [], excluded_ids, True
        effective_ids = _intersect_allowed_ids(effective_ids, col_allowed)
        if not effective_ids:
            return [], excluded_ids, True

    return effective_ids, excluded_ids, False


def _find_local_v2_space(handle: StorageDB) -> Tuple[str, int]:
    spaces = handle.list_embedding_spaces()
    local_spaces = [
        sp
        for sp in spaces
        if str(sp.get("provider") or "").strip().lower() == "local_tfidf"
        or str(sp.get("model") or "").strip() == LOCAL_EMBED_MODEL
    ]
    chosen = next((sp for sp in local_spaces if sp.get("active")), None) or (local_spaces[0] if local_spaces else None)
    if chosen is None:
        return "", LOCAL_EMBED_DIM
    dim_val = int(chosen.get("dim") or 0)
    return str(chosen.get("space_id") or "").strip(), (dim_val if dim_val > 0 else LOCAL_EMBED_DIM)


def _resolve_query_embedding(
    handle: StorageDB,
    query: str,
    *,
    provider: str,
    model: str,
    base_url: str,
    api_key: str,
    space_id: Optional[str],
) -> Tuple[str, List[float], str]:
    eff_provider = (provider or "local_tfidf").strip().lower()
    eff_model = model
    target_space_id = str(space_id or "").strip()
    local_dim = LOCAL_EMBED_DIM

    if target_space_id and eff_provider == "local_tfidf" and not eff_model:
        for sp in handle.list_embedding_spaces():
            if sp["space_id"] == target_space_id:
                eff_provider = str(sp.get("provider") or "local_tfidf").strip().lower()
                raw_mdl = str(sp.get("model") or "")
                eff_model = raw_mdl.split(":", 1)[1] if raw_mdl.startswith(f"{eff_provider}:") else raw_mdl
                if eff_provider == "local_tfidf" and int(sp.get("dim") or 0) > 0:
                    local_dim = int(sp["dim"])
                break
    elif not target_space_id and eff_provider == "local_tfidf" and not eff_model:
        target_space_id, local_dim = _find_local_v2_space(handle)

    if eff_provider != "local_tfidf":
        used_model, vecs = embed_texts(
            [query], provider=eff_provider, model=eff_model, base_url=base_url, api_key=api_key, allow_fallback=True
        )
        return used_model, (vecs[0] if vecs else local_tfidf_embed(query, dim=local_dim)), target_space_id
    return LOCAL_EMBED_MODEL, local_tfidf_embed(query, dim=local_dim), target_space_id


def _build_vector_cache_key(
    handle: StorageDB,
    scope: str,
    branch: Optional[str],
    matched_cids: Sequence[int],
    matched_blobs: Sequence[Any],
    q_len: int,
) -> Tuple[Any, ...]:
    db_key = f":memory:{id(handle._conn)}" if str(handle.path) == ":memory:" else str(handle.path)
    cid_digest = hashlib.blake2b(array.array("q", matched_cids).tobytes(), digest_size=12).digest()
    fp = (bytes(matched_blobs[0][:8]), bytes(matched_blobs[len(matched_blobs) // 2][:8]), bytes(matched_blobs[-1][:8]))
    return (db_key, scope, branch or "", len(matched_cids), cid_digest, q_len, fp)


def _score_v2_space_vectors(
    handle: StorageDB,
    target_space_id: str,
    query_vec: List[float],
    *,
    branch: Optional[str],
    effective_item_ids: Optional[List[str]],
) -> Optional[List[Tuple[float, int]]]:
    v2_rows = handle.get_chunk_vectors_for_space(target_space_id, branch=branch, item_ids=effective_item_ids)
    if not v2_rows:
        return None
    matched_cids = [int(vr["chunk_id"]) for vr in v2_rows if vr.get("vector")]
    matched_blobs = [vr["vector"] for vr in v2_rows if vr.get("vector")]
    if not matched_blobs:
        return []
    ckey = _build_vector_cache_key(handle, f"v2:{target_space_id}", branch, matched_cids, matched_blobs, len(query_vec))
    sims = _cached_numpy_batch_cosine(query_vec, matched_blobs, cache_key=ckey)
    return [(sim, cid) for cid, sim in zip(matched_cids, sims, strict=False) if sim > 0.01]


def _score_legacy_vectors(
    handle: StorageDB,
    query_vec: List[float],
    q_norm: float,
    used_model: str,
    *,
    branch: Optional[str],
    effective_item_ids: Optional[List[str]],
    excluded_file_ids: Set[str],
    chunk_meta: Dict[int, Dict[str, Any]],
) -> List[Tuple[float, int]]:
    scored: List[Tuple[float, int]] = []
    raw_vecs = handle.iter_chunk_vectors(branch=branch, item_ids=effective_item_ids)
    matched_cids: List[int] = []
    matched_blobs: List[Any] = []
    unindexed_ids: List[int] = []
    for cid, emodel, blob in raw_vecs:
        if blob and emodel == used_model:
            matched_cids.append(cid)
            matched_blobs.append(blob)
        else:
            unindexed_ids.append(cid)

    q_len = len(query_vec)
    if matched_blobs:
        ckey = _build_vector_cache_key(handle, f"legacy:{used_model}", branch, matched_cids, matched_blobs, q_len)
        for cid, sim in zip(matched_cids, _cached_numpy_batch_cosine(query_vec, matched_blobs, cache_key=ckey), strict=False):
            if sim > 0.01:
                scored.append((sim, cid))

    if unindexed_ids:
        inv_q_norm = 1.0 / q_norm
        sumprod = _SUMPROD
        for cid, c in handle.get_chunks_by_ids(unindexed_ids).items():
            if excluded_file_ids and (str(c.get("item_id") or "") in excluded_file_ids or str(c.get("doc_uid") or "") in excluded_file_ids):
                continue
            cvec = local_tfidf_embed(f"{c.get('name', '')}\n{c.get('heading', '')}\n{c.get('text_content', '')}")
            sim = float(sumprod(query_vec, cvec)) * inv_q_norm if (sumprod is not None and len(cvec) == q_len) else cosine_similarity(query_vec, cvec)
            if sim > 0.01:
                scored.append((sim, cid))
                chunk_meta.setdefault(cid, c)
    return scored


def retrieve_vector_channel(
    handle: StorageDB,
    query: str,
    *,
    provider: str,
    model: str,
    base_url: str,
    api_key: str,
    space_id: Optional[str],
    branch: Optional[str],
    effective_item_ids: Optional[List[str]],
    excluded_file_ids: Set[str],
    pool_limit: int,
    chunk_meta: Dict[int, Dict[str, Any]],
) -> Tuple[str, str, List[float], Dict[int, int], Dict[int, float]]:
    """Retrieve and rank vector KNN candidates across `chunk_vectors_v2`, `sqlite-vec`, and legacy blobs."""
    used_model, query_vec, target_space_id = _resolve_query_embedding(
        handle, query, provider=provider, model=model, base_url=base_url, api_key=api_key, space_id=space_id
    )
    q_len = len(query_vec)
    q_norm = math.sqrt(_SUMPROD(query_vec, query_vec) if _SUMPROD is not None else sum(v * v for v in query_vec)) if q_len else 0.0
    vec_scored: List[Tuple[float, int]] = []

    if q_len and q_norm > 1e-12:
        v2_hits = _score_v2_space_vectors(handle, target_space_id, query_vec, branch=branch, effective_item_ids=effective_item_ids) if target_space_id else None
        if v2_hits is not None:
            vec_scored = v2_hits
        else:
            vec0_hits = (
                handle.search_vec0_knn(pack_vector(query_vec), dim=q_len, embed_model=used_model, k=pool_limit)
                if (handle.has_sqlite_vec and not branch and effective_item_ids is None and not excluded_file_ids)
                else None
            )
            if vec0_hits is not None:
                vec_scored = [(sim, cid) for cid, sim in vec0_hits if sim > 0.01]
            else:
                vec_scored = _score_legacy_vectors(
                    handle, query_vec, q_norm, used_model,
                    branch=branch, effective_item_ids=effective_item_ids,
                    excluded_file_ids=excluded_file_ids, chunk_meta=chunk_meta,
                )

    top_vec = heapq.nlargest(pool_limit, vec_scored, key=lambda x: x[0])
    missing = [cid for _, cid in top_vec if cid not in chunk_meta]
    if missing:
        for cid, c in handle.get_chunks_by_ids(missing).items():
            if excluded_file_ids and (str(c.get("item_id") or "") in excluded_file_ids or str(c.get("doc_uid") or "") in excluded_file_ids):
                continue
            chunk_meta[cid] = c

    vec_ranks: Dict[int, int] = {}
    vec_sims: Dict[int, float] = {}
    rank = 0
    for sim, cid in top_vec:
        if cid in chunk_meta:
            rank += 1
            vec_ranks[cid] = rank
            vec_sims[cid] = sim
    return used_model, target_space_id, query_vec, vec_ranks, vec_sims


def _compute_ppr_doc_boosts(handle: StorageDB, entries: Sequence[Dict[str, Any]]) -> Dict[str, float]:
    """Compute bounded SQLite PPR boost for candidate documents using canonical `KG_RELATION_WEIGHTS`."""
    if not entries or not KG_RELATION_WEIGHTS:
        return {}
    try:
        snap = get_incremental_graph_cache(handle)
        if not snap.adj:
            return {}
        seeds = [f"doc:{e['doc_uid']}" for e in entries[:8] if e.get("doc_uid") and f"doc:{e['doc_uid']}" in snap.adj]
        if not seeds:
            return {}
        ppr = compute_personalized_pagerank(snap.adj, seeds, max_hops=2, top_k=32)
        return {nid[4:]: score for nid, score in ppr.items() if nid.startswith("doc:")}
    except Exception:
        return {}


def _fetch_doc_fallback_entry(
    handle: Optional[StorageDB],
    doc_uid: str,
    *,
    tokens: Sequence[str] = (),
) -> Dict[str, Any]:
    """Fetch a minimal chunk entry from SQLite for a multi-hop PPR-discovered `doc_uid`."""
    base: Dict[str, Any] = {
        "chunk_id": 0,
        "doc_uid": doc_uid,
        "item_id": doc_uid,
        "id": doc_uid,
        "name": doc_uid,
        "parent_path": "",
        "mime_type": "",
        "source_kind": "document",
        "tags": [],
        "page_no": 0,
        "locator": "",
        "heading": "",
        "snippet": "",
        "text_content": "",
        "citation_label": doc_uid,
        "rrf_score": 0.0,
        "cosine": 0.0,
        "bm25_rank": None,
        "vec_rank": None,
        "nfc_rank": None,
        "match": "multi_hop_triples",
    }
    if handle is None:
        return base
    try:
        with handle._lock:
            row = handle._conn.execute(
                "SELECT c.chunk_id, c.doc_uid, c.item_id, c.page_no, c.heading, c.text_content, c.locator, "
                "COALESCE(i.name, c.doc_uid) AS name, COALESCE(i.parent_path, '') AS parent_path, "
                "COALESCE(i.mime_type, '') AS mime_type "
                "FROM doc_chunks c LEFT JOIN items i ON i.id = c.item_id "
                "WHERE c.doc_uid = ? ORDER BY c.chunk_index ASC, c.chunk_id ASC LIMIT 1",
                (doc_uid,),
            ).fetchone()
        if not row:
            return base
        body = str(row["text_content"] or "")
        page_no = int(row["page_no"] or 0)
        locator = str(row["locator"] or (f"page:{page_no}" if page_no > 0 else ""))
        name = str(row["name"] or doc_uid)
        mime_t = str(row["mime_type"] or "")
        iid = str(row["item_id"] or doc_uid)
        base.update(
            {
                "chunk_id": int(row["chunk_id"]),
                "item_id": iid,
                "id": iid,
                "name": name,
                "parent_path": str(row["parent_path"] or ""),
                "mime_type": mime_t,
                "source_kind": infer_source_kind(name, mime_t, is_media_segment=False),
                "page_no": page_no,
                "locator": locator,
                "heading": str(row["heading"] or ""),
                "snippet": _make_snippet(body, tokens),
                "text_content": body,
                "citation_label": _citation_label(name, page_no, locator, None),
            }
        )
    except Exception:
        return base
    return base


def fuse_hipporag_multi_hop(
    base_candidates: Sequence[Mapping[str, Any]],
    triple_ppr_scores: Mapping[str, float],
    *,
    handle: Optional[StorageDB] = None,
    tokens: Sequence[str] = (),
    k_val: int = DEFAULT_RRF_K,
    ppr_weight: float = 1.25,
    top_k: int = 20,
    reasoning_paths: Optional[Mapping[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Fuse dense/lexical RRF candidates with HippoRAG 2 two-tier PPR passage scores (`multi_hop_triples` lane)."""
    eff_k = max(1, int(k_val))
    eff_w = max(0.05, float(ppr_weight))
    ranked_ppr = sorted(
        ((str(uid), float(sc)) for uid, sc in triple_ppr_scores.items() if str(uid) and float(sc) > 0.0),
        key=lambda x: (-x[1], x[0]),
    )
    ppr_rank_map: Dict[str, Tuple[int, float]] = {
        uid: (rank, sc) for rank, (uid, sc) in enumerate(ranked_ppr, start=1)
    }

    fused_list: List[Dict[str, Any]] = []
    seen_docs: Set[str] = set()
    for item in base_candidates:
        entry = dict(item)
        uid = str(entry.get("doc_uid") or "")
        base_rrf = float(entry.get("rrf_score", entry.get("score", 0.0)) or 0.0)
        if uid:
            seen_docs.add(uid)
        if uid and uid in ppr_rank_map:
            p_rank, p_score = ppr_rank_map[uid]
            entry["triple_ppr_score"] = round(p_score, 6)
            entry["triple_ppr_rank"] = p_rank
            entry["multi_hop_lane"] = True
            entry["rrf_score"] = round(base_rrf + eff_w / (eff_k + p_rank), 6)
            if reasoning_paths and uid in reasoning_paths:
                entry["reasoning_path"] = reasoning_paths[uid]
        else:
            entry["rrf_score"] = round(base_rrf, 6)
        fused_list.append(entry)

    for rank, (uid, p_score) in enumerate(ranked_ppr, start=1):
        if uid in seen_docs:
            continue
        injected = _fetch_doc_fallback_entry(handle, uid, tokens=tokens)
        injected["triple_ppr_score"] = round(p_score, 6)
        injected["triple_ppr_rank"] = rank
        injected["multi_hop_lane"] = True
        injected["rrf_score"] = round(eff_w / (eff_k + rank), 6)
        if reasoning_paths and uid in reasoning_paths:
            injected["reasoning_path"] = reasoning_paths[uid]
        fused_list.append(injected)
        seen_docs.add(uid)

    fused_list.sort(
        key=lambda r: (
            float(r.get("rrf_score", 0.0)),
            float(r.get("triple_ppr_score", 0.0)),
            float(r.get("cosine", 0.0)),
        ),
        reverse=True,
    )
    return fused_list[: max(1, int(top_k))]


def fuse_stage1_candidates(
    handle: StorageDB,
    *,
    tokens: Sequence[str],
    query_vec: Sequence[float],
    chunk_meta: Dict[int, Dict[str, Any]],
    bm25_ranks: Dict[int, int],
    vec_ranks: Dict[int, int],
    vec_sims: Dict[int, float],
    nfc_ranks: Dict[int, int],
    seg_hits: Sequence[Dict[str, Any]],
    norm_source_kinds: Set[str],
    k_val: int,
    triple_ppr_scores: Optional[Mapping[str, float]] = None,
    triple_ppr_weight: float = 1.25,
) -> List[Dict[str, Any]]:
    """Fuse BM25, Vector KNN, NFC diacritic, Media Segments, and SQLite PPR boost via RRF (`k=60`)."""
    segments_by_file: Dict[str, List[Dict[str, Any]]] = {}
    chunk_file_ids = {str(m.get("item_id") or "") for m in chunk_meta.values() if m.get("item_id")}
    for fid in chunk_file_ids:
        segs = handle.get_media_segments(fid, limit=100)
        if segs:
            segments_by_file[fid] = segs

    all_fids = set(chunk_file_ids) | {str(s["file_id"]) for s in seg_hits}
    tags_map = handle.get_tags_for_files(list(all_fids)) if all_fids else {}

    fused: List[Dict[str, Any]] = []
    for cid, meta in chunk_meta.items():
        iid = str(meta.get("item_id") or "")
        name = str(meta.get("name") or iid)
        mime_t = str(meta.get("mime_type") or "")
        skind = infer_source_kind(name, mime_t, is_media_segment=(iid in segments_by_file))
        if norm_source_kinds and skind not in norm_source_kinds:
            continue
        rb, rv, rn = bm25_ranks.get(cid), vec_ranks.get(cid), nfc_ranks.get(cid)
        rrf_score = (1.0 / (k_val + rb) if rb else 0.0) + (1.0 / (k_val + rv) if rv else 0.0) + (0.75 / (k_val + rn) if rn else 0.0)
        body = str(meta.get("text_content") or "")
        page_no = int(meta.get("page_no") or 0)
        locator = str(meta.get("locator") or (f"page:{page_no}" if page_no > 0 else ""))
        ts_start, ts_end, ts_label = _extract_chunk_timestamps(locator, body, segments_by_file.get(iid))
        entry: Dict[str, Any] = {
            "chunk_id": cid, "doc_uid": str(meta.get("doc_uid") or ""), "item_id": iid, "id": iid,
            "name": name, "parent_path": str(meta.get("parent_path") or ""), "mime_type": mime_t,
            "source_kind": skind, "tags": tags_map.get(iid, []), "page_no": page_no, "locator": locator,
            "heading": str(meta.get("heading") or ""), "snippet": _make_snippet(body, tokens),
            "text_content": body, "citation_label": _citation_label(name, page_no, locator, ts_label),
            "rrf_score": round(rrf_score, 6), "cosine": round(vec_sims.get(cid, 0.0), 4),
            "bm25_rank": rb, "vec_rank": rv, "nfc_rank": rn,
            "match": "hybrid" if (rb and rv) else ("bm25" if rb else "vector"),
        }
        if ts_label is not None:
            entry.update(timestamp_start=ts_start, timestamp_end=ts_end, timestamp_label=ts_label)
        fused.append(entry)

    for seg_rank, seg in enumerate(seg_hits, start=1):
        fid = str(seg["file_id"])
        name, mime_t = str(seg.get("name") or fid), str(seg.get("mime_type") or "")
        skind = infer_source_kind(name, mime_t, is_media_segment=True)
        if norm_source_kinds and skind not in norm_source_kinds:
            continue
        ts_start = float(seg.get("start_sec") or 0.0)
        ts_end = float(seg.get("end_sec") or ts_start)
        ts_label = str(seg.get("timestamp_label") or format_timestamp_hms(ts_start))
        body = "\n".join(str(p) for p in (seg.get("transcript"), seg.get("visual_summary")) if str(p or "").strip())
        seg_vec = local_tfidf_embed(f"{name}\n{body}")
        seg_cos = cosine_similarity(query_vec, seg_vec) if len(query_vec) == len(seg_vec) else 0.0
        seg_rrf = (1.0 / (k_val + seg_rank)) + (0.65 / (k_val + seg_rank) if seg_cos > 0.05 else 0.0)
        locator = f"time:{ts_label.strip('[]')}"
        fused.append(
            {
                "chunk_id": -int(seg["id"]), "segment_id": int(seg["id"]), "segment_idx": int(seg["segment_idx"]),
                "doc_uid": handle.get_doc_uid(fid), "item_id": fid, "id": fid, "name": name,
                "parent_path": str(seg.get("parent_path") or ""), "mime_type": mime_t, "source_kind": skind,
                "tags": tags_map.get(fid, []), "page_no": 0, "locator": locator,
                "heading": f"Cảnh #{int(seg['segment_idx'])} {ts_label}", "snippet": _make_snippet(body, tokens),
                "text_content": body, "visual_summary": str(seg.get("visual_summary") or ""),
                "anatomy": seg.get("anatomy") or {}, "keyframe_relpath": str(seg.get("keyframe_relpath") or ""),
                "timestamp_start": ts_start, "timestamp_end": ts_end, "timestamp_label": ts_label,
                "citation_label": _citation_label(name, 0, locator, ts_label),
                "rrf_score": round(seg_rrf, 6), "cosine": round(seg_cos, 4),
                "bm25_rank": seg_rank, "vec_rank": None, "nfc_rank": None, "match": "media_segment",
            }
        )

    fused.sort(key=lambda r: (r["rrf_score"], r["cosine"]), reverse=True)
    ppr_boosts = _compute_ppr_doc_boosts(handle, fused)
    if ppr_boosts:
        for entry in fused:
            ppr_sc = ppr_boosts.get(str(entry.get("doc_uid") or ""), 0.0)
            if ppr_sc > 0.0:
                entry["ppr_score"] = ppr_sc
                entry["rrf_score"] = round(float(entry["rrf_score"]) + min(0.006, 0.015 * ppr_sc), 6)
        fused.sort(key=lambda r: (r["rrf_score"], r["cosine"]), reverse=True)
    if triple_ppr_scores:
        return fuse_hipporag_multi_hop(
            fused,
            triple_ppr_scores,
            handle=handle,
            tokens=tokens,
            k_val=k_val,
            ppr_weight=triple_ppr_weight,
            top_k=max(len(fused) + len(triple_ppr_scores), 50),
        )
    return fused
