"""Thin `StorageDB` facade (`<= 260 LOC`) delegating to `SQLiteCore`, `ItemsRepo`, `SearchRepo`, and `media_repo`."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from karius_academic_system.store import media_repo
from karius_academic_system.store.fts import (
    CHUNK_TARGET_CHARS,
    MAX_CHUNKS_PER_DOC,
    Index,
    build_formula_fts_tokens,
    build_fts5_match_expr,
    build_id_map,
    extract_content_snippet,
    iter_items,
    load_index,
    new_doc_uid,
    normalize_fts_text,
    save_index,
    split_text_chunks,
    tokenize_fts_query,
)
from karius_academic_system.store.items_repo import ItemsRepo
from karius_academic_system.store.schema_v1 import SCHEMA_VERSION, auto_upgrade_legacy_db
from karius_academic_system.store.schema_v1_v9 import (
    _CHUNKS_FTS5_SQL,
    _FTS5_SCHEMA_SQL,
    _FTS_FALLBACK_SCHEMA_SQL,
    _NOTES_FTS5_SQL,
    _NOTES_FTS_FALLBACK_SQL,
    _SCHEMA_SQL,
    _SCHEMA_V2_SQL,
    _SCHEMA_V3_SQL,
    _SCHEMA_V4_SQL,
    _SCHEMA_V5_SQL,
    _SCHEMA_V6_SQL,
    _SCHEMA_V7_SQL,
    _SCHEMA_V8_SQL,
    _SCHEMA_V9_SQL,
    get_schema_version,
    init_base_schema,
    migrate_schema,
)
from karius_academic_system.store.search_repo import SearchRepo
from karius_academic_system.store.sqlite_core import SQLiteCore
from karius_academic_system.store.web_cache_repo import WebCacheRepoMixin


class StorageDB(WebCacheRepoMixin, SQLiteCore):
    """Unified SQLite WAL + FTS5 storage facade preserving 100% of public method signatures."""

    def __init__(self, path: Optional[Path] = None, *, use_schema_v2: bool = False) -> None:
        super().__init__(path=path, use_schema_v2=use_schema_v2)
        self._items = ItemsRepo(self)
        self._search = SearchRepo(self)

    def __enter__(self) -> "StorageDB":
        return self

    # -- Index, Delta Sync, Documents & Chunks (ItemsRepo) ------------------
    def import_index_dict(self, index: Dict[str, Dict[str, Any]], rebuild_fts: bool = True) -> Dict[str, int]:
        return self._items.import_index_dict(index, rebuild_fts=rebuild_fts)

    def export_index_dict(self, branch: Optional[str] = None) -> Dict[str, Dict[str, Any]]:
        return self._items.export_index_dict(branch=branch)

    def has_index(self) -> bool:
        return self._items.has_index()

    def upsert_item_delta(self, item_dict: Dict[str, Any], parent_path: str) -> Dict[str, Any]:
        return self._items.upsert_item_delta(item_dict, parent_path)

    def delete_item_delta(self, item_id_or_path: str) -> Dict[str, Any]:
        return self._items.delete_item_delta(item_id_or_path)

    def stats_summary(self) -> Dict[str, Any]:
        return self._items.stats_summary()

    def get_doc_uid(self, item_id: str) -> str:
        return self._items.get_doc_uid(item_id)

    def ensure_doc_uid(self, item_id: str) -> str:
        return self._items.ensure_doc_uid(item_id)

    def get_document(self, doc_uid_or_item_id: str) -> Optional[Dict[str, Any]]:
        return self._items.get_document(doc_uid_or_item_id)

    def get_doc_chunks(self, doc_uid_or_item_id: str, limit: int = 200) -> List[Dict[str, Any]]:
        return self._items.get_doc_chunks(doc_uid_or_item_id, limit=limit)

    def upsert_doc_chunks(self, item_id: str, text: str, **kwargs: Any) -> Dict[str, Any]:
        return self._items.upsert_doc_chunks(item_id, text, **kwargs)

    def delete_doc_chunks(self, item_id: str) -> None:
        self._items.delete_doc_chunks(item_id)

    def content_stats(self) -> Dict[str, int]:
        return self._items.content_stats()

    def rag_stats(self) -> Dict[str, Any]:
        return self._items.rag_stats()

    def get_tags_for_files(self, file_ids: Sequence[str]) -> Dict[str, List[str]]:
        return self._items.get_tags_for_files(file_ids)

    # -- Search, Faceted Search & Vectors (SearchRepo) ----------------------
    def update_fts_keywords(self, item_id: str, keywords: str) -> None:
        self._search.update_fts_keywords(item_id, keywords)

    def search_fts(
        self, query: str, branch: Optional[str] = None, mime_prefix: Optional[str] = None, limit: int = 50
    ) -> List[Dict[str, Any]]:
        return self._search.search_fts(query, branch=branch, mime_prefix=mime_prefix, limit=limit)

    def search_content_fts(
        self, query: str, branch: Optional[str] = None, mime_prefix: Optional[str] = None, limit: int = 30
    ) -> List[Dict[str, Any]]:
        return self._search.search_content_fts(query, branch=branch, mime_prefix=mime_prefix, limit=limit)

    def faceted_search(self, **kwargs: Any) -> Dict[str, Any]:
        return self._search.faceted_search(**kwargs)

    def ensure_vec0_index(self, dim: int, embed_model: str) -> bool:
        return self._search.ensure_vec0_index(dim, embed_model)

    def upsert_vec0_chunks(self, updates: Sequence[Tuple[int, str, bytes]]) -> int:
        return self._search.upsert_vec0_chunks(updates)

    def search_vec0_knn(
        self, query_blob: bytes, *, dim: int, embed_model: str, k: int = 50
    ) -> Optional[List[Tuple[int, float]]]:
        return self._search.search_vec0_knn(query_blob, dim=dim, embed_model=embed_model, k=k)

    def update_chunk_vectors(self, updates: Sequence[Tuple[int, str, bytes]]) -> int:
        return self._search.update_chunk_vectors(updates)

    def iter_chunk_vectors(
        self, *, branch: Optional[str] = None, item_ids: Optional[Sequence[str]] = None
    ) -> List[Tuple[int, str, Optional[bytes]]]:
        return self._search.iter_chunk_vectors(branch=branch, item_ids=item_ids)

    def get_chunks_by_ids(self, chunk_ids: Sequence[int]) -> Dict[int, Dict[str, Any]]:
        return self._search.get_chunks_by_ids(chunk_ids)

    def iter_chunks(self, **kwargs: Any) -> List[Dict[str, Any]]:
        return self._search.iter_chunks(**kwargs)

    # -- Media, Tags & Multi-Space Vectors (media_repo) ---------------------
    def upsert_media_segments(
        self, file_id: str, segments: Sequence[Dict[str, Any]], *, replace: bool = True
    ) -> Dict[str, Any]:
        return media_repo.upsert_media_segments(self._conn, self._lock, file_id, segments, replace=replace)

    def get_media_segments(
        self, file_id: str, *, start_sec: Optional[float] = None, end_sec: Optional[float] = None, limit: int = 500
    ) -> List[Dict[str, Any]]:
        return media_repo.get_media_segments(
            self._conn, self._lock, file_id, start_sec=start_sec, end_sec=end_sec, limit=limit
        )

    def search_media_segments(
        self, query: str, *, file_id: Optional[str] = None, file_ids: Optional[Sequence[str]] = None, limit: int = 30
    ) -> List[Dict[str, Any]]:
        return media_repo.search_media_segments(
            self._conn, self._lock, query, file_id=file_id, file_ids=file_ids, limit=limit
        )

    def set_document_tags(
        self,
        file_id: str,
        tags: Sequence[Union[str, Dict[str, Any]]],
        *,
        source: str = "auto",
        confidence: float = 1.0,
        replace: bool = False,
    ) -> List[Dict[str, Any]]:
        return media_repo.set_document_tags(
            self._conn, self._lock, file_id, tags, source=source, confidence=confidence, replace=replace
        )

    def get_document_tags(
        self, file_id: str, *, source: Optional[str] = None, include_legacy: bool = True
    ) -> List[Dict[str, Any]]:
        return media_repo.get_document_tags(self._conn, self._lock, file_id, source=source, include_legacy=include_legacy)

    def find_files_by_tags(self, tags: Optional[Sequence[str]] = None, **kwargs: Any) -> List[str]:
        return media_repo.find_files_by_tags(self._conn, self._lock, tags, **kwargs)

    def register_embedding_space(
        self, space_id: str, *, provider: str, model: str, dim: int, active: bool = False
    ) -> Dict[str, Any]:
        return media_repo.register_embedding_space(
            self._conn, self._lock, space_id, provider=provider, model=model, dim=dim, active=active
        )

    def list_embedding_spaces(self) -> List[Dict[str, Any]]:
        return media_repo.list_embedding_spaces(self._conn, self._lock)

    def get_active_embedding_space(self) -> Optional[Dict[str, Any]]:
        return media_repo.get_active_embedding_space(self._conn, self._lock)

    def upsert_chunk_vector_for_space(
        self, chunk_id: int, space_id: str, vector: bytes, *, dim: Optional[int] = None, chunk_sha256: str = ""
    ) -> bool:
        return media_repo.upsert_chunk_vector_for_space(
            self._conn, self._lock, chunk_id, space_id, vector, dim=dim, chunk_sha256=chunk_sha256
        )

    def upsert_chunk_vectors_for_space(
        self, space_id: str, updates: Sequence[Tuple[int, bytes, str]], *, dim: Optional[int] = None
    ) -> int:
        return media_repo.upsert_chunk_vectors_for_space(self._conn, self._lock, space_id, updates, dim=dim)

    def get_chunk_vectors_for_space(
        self, space_id: str, *, branch: Optional[str] = None, item_ids: Optional[Sequence[str]] = None
    ) -> List[Dict[str, Any]]:
        return media_repo.get_chunk_vectors_for_space(self._conn, self._lock, space_id, branch=branch, item_ids=item_ids)


__all__ = [
    "CHUNK_TARGET_CHARS", "Index", "MAX_CHUNKS_PER_DOC", "SCHEMA_VERSION", "StorageDB", "WebCacheRepoMixin",
    "_CHUNKS_FTS5_SQL", "_FTS5_SCHEMA_SQL", "_FTS_FALLBACK_SCHEMA_SQL",
    "_NOTES_FTS5_SQL", "_NOTES_FTS_FALLBACK_SQL", "_SCHEMA_SQL", "_SCHEMA_V2_SQL",
    "_SCHEMA_V3_SQL", "_SCHEMA_V4_SQL", "_SCHEMA_V5_SQL", "_SCHEMA_V6_SQL",
    "_SCHEMA_V7_SQL", "_SCHEMA_V8_SQL", "_SCHEMA_V9_SQL", "auto_upgrade_legacy_db",
    "build_formula_fts_tokens", "build_fts5_match_expr", "build_id_map",
    "extract_content_snippet", "get_schema_version", "init_base_schema", "iter_items",
    "load_index", "migrate_schema", "new_doc_uid", "normalize_fts_text", "save_index",
    "split_text_chunks", "tokenize_fts_query",
]
