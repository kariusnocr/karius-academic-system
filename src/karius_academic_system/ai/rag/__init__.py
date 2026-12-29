"""Unified Hybrid RAG v2 package (`karius_academic_system.ai.rag`).

Cohesive modular replacement for legacy monolithic `ai/rag.py`:
- `chunker.py`: Formula-preserving (`mask_formulas`) & structure-aware chunking.
- `embedder.py`: `local_vi_nfc:256`, Ollama/OpenAI/Gemini/Model2Vec, incremental `chunk_sha256` multi-space indexing.
- `lexical.py`: SQLite FTS5 16-script + `formula_tokens` dual-index BM25 & NFC channel.
- `fusion.py`: RRF `k=60` + SQLite PPR boost (`KG_RELATION_WEIGHTS`) + `tags`/`lang`/`collection_id`/`source_kinds` filters.
- `reranker.py`: Vietnamese NFC deterministic + Ollama + Plugin `register_rag_rerankers()` bridge.
- `service.py`: Slim `hybrid_search()` and multi-space `find_related_documents()`.
"""

from __future__ import annotations

from karius_academic_system.ai.rag.chunker import (
    _MD_HEADING_RE,
    _MD_TABLE_SEP_RE,
    _SCENE_LINE_RE,
    _TIMESTAMP_BRACKET_RE,
    _TIMESTAMP_RANGE_RE,
    _normalize_time_token,
    compute_chunk_sha256,
    format_timestamp_hms,
    infer_source_kind,
    parse_timestamp_to_sec,
    split_academic_chunks,
    split_structure_aware_chunks,
)
from karius_academic_system.ai.rag.embedder import (
    _HAS_NUMPY,
    _NFC_WORD_RE,
    _NON_SPACE_SCRIPT_RE,
    _STOPWORDS,
    _STOPWORDS_NFC,
    _SUMPROD,
    _VECTOR_MATRIX_CACHE,
    EMBEDDING_PROVIDERS,
    LOCAL_EMBED_DIM,
    LOCAL_EMBED_MODEL,
    _average_vectors,
    _cached_numpy_batch_cosine,
    _l2_normalize,
    _np,
    _numpy_batch_cosine,
    _post_json,
    _pure_python_batch_cosine,
    _resolve_space_id,
    _tokenize_ascii,
    _tokenize_nfc,
    cosine_similarity,
    embed_texts,
    index_embeddings,
    invalidate_vector_cache,
    local_tfidf_embed,
    pack_vector,
    unpack_vector,
)
from karius_academic_system.ai.rag.fusion import (
    DEFAULT_RRF_K,
    fuse_stage1_candidates,
    resolve_filter_scope,
    retrieve_vector_channel,
)
from karius_academic_system.ai.rag.lexical import (
    _bm25_chunk_ranking,
    _citation_label,
    _extract_chunk_timestamps,
    _make_snippet,
    _nfc_diacritic_ranks,
)
from karius_academic_system.ai.rag.reranker import (
    DEFAULT_OLLAMA_RERANKER_MODEL,
    _collect_plugin_rerankers,
    _load_kg_degree_map,
    _ollama_rerank_scores,
    rerank_hits,
)
from karius_academic_system.ai.rag.service import find_related_documents, hybrid_search
from karius_academic_system.ops.kg.weights import KG_RELATION_WEIGHTS

__all__ = [
    "DEFAULT_OLLAMA_RERANKER_MODEL",
    "DEFAULT_RRF_K",
    "EMBEDDING_PROVIDERS",
    "KG_RELATION_WEIGHTS",
    "LOCAL_EMBED_DIM",
    "LOCAL_EMBED_MODEL",
    "_HAS_NUMPY",
    "_MD_HEADING_RE",
    "_MD_TABLE_SEP_RE",
    "_NFC_WORD_RE",
    "_NON_SPACE_SCRIPT_RE",
    "_SCENE_LINE_RE",
    "_STOPWORDS",
    "_STOPWORDS_NFC",
    "_SUMPROD",
    "_TIMESTAMP_BRACKET_RE",
    "_TIMESTAMP_RANGE_RE",
    "_VECTOR_MATRIX_CACHE",
    "_average_vectors",
    "_bm25_chunk_ranking",
    "_cached_numpy_batch_cosine",
    "_citation_label",
    "_collect_plugin_rerankers",
    "_extract_chunk_timestamps",
    "_l2_normalize",
    "_load_kg_degree_map",
    "_make_snippet",
    "_nfc_diacritic_ranks",
    "_normalize_time_token",
    "_np",
    "_numpy_batch_cosine",
    "_ollama_rerank_scores",
    "_post_json",
    "_pure_python_batch_cosine",
    "_resolve_space_id",
    "_tokenize_ascii",
    "_tokenize_nfc",
    "compute_chunk_sha256",
    "cosine_similarity",
    "embed_texts",
    "find_related_documents",
    "format_timestamp_hms",
    "fuse_stage1_candidates",
    "hybrid_search",
    "index_embeddings",
    "infer_source_kind",
    "invalidate_vector_cache",
    "local_tfidf_embed",
    "pack_vector",
    "parse_timestamp_to_sec",
    "rerank_hits",
    "resolve_filter_scope",
    "retrieve_vector_channel",
    "split_academic_chunks",
    "split_structure_aware_chunks",
    "unpack_vector",
]
