"""Pure SQL dynamic faceted search (zero 1,000-row cap), 16-script + formula FTS5, and vector search."""

from __future__ import annotations

import sqlite3
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from karius_academic_system.core.config import FOLDER_MIME
from karius_academic_system.core.file_types import EXT_CATEGORY_MAP, classify_extension
from karius_academic_system.core.utils import now_utc_iso, strip_accents
from karius_academic_system.store import media_repo
from karius_academic_system.store.fts import (
    build_formula_fts_tokens,
    build_fts5_match_expr,
    extract_content_snippet,
    normalize_fts_text,
    tokenize_fts_query,
)
from karius_academic_system.store.sqlite_core import SQLiteCore

_CATEGORY_TO_EXTS: Dict[str, List[str]] = {}
for _ext, _cat in EXT_CATEGORY_MAP.items():
    _CATEGORY_TO_EXTS.setdefault(_cat, []).append(_ext)

_SORT_MAP: Dict[str, str] = {
    "modified": "i.modified_time",
    "modified_time": "i.modified_time",
    "name": "i.name_ascii",
    "size": "i.size",
    "year": "COALESCE(c.year, 0)",
    "reading_progress": "COALESCE(d.reading_progress, 0.0)",
    "formula_count": "COALESCE(d.formula_count, 0)",
}


def _normalize_str_list(value: Optional[Union[str, Sequence[str]]]) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [v.strip() for v in value.split(",") if v.strip()]
    return [str(v).strip() for v in value if str(v).strip()]


def _normalize_ext_list(value: Optional[Union[str, Sequence[str]]]) -> List[str]:
    out = [raw.lower() if raw.lower().startswith(".") else f".{raw.lower()}" for raw in _normalize_str_list(value)]
    return list(dict.fromkeys(out))


def _escape_like(val: str) -> str:
    return str(val or "").replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _tag_exists_sql(negate: bool) -> str:
    prefix = "NOT EXISTS" if negate else "EXISTS"
    return (
        f"{prefix} (SELECT 1 FROM document_tags dt LEFT JOIN tags tg ON tg.tag_id = dt.tag_id "
        "WHERE ((dt.file_id = i.id AND dt.tag != '') "
        "OR (d.doc_uid IS NOT NULL AND dt.doc_uid = d.doc_uid AND dt.tag_id IS NOT NULL)) "
        "AND (LOWER(CASE WHEN dt.tag != '' THEN dt.tag ELSE COALESCE(tg.name, '') END) = ? "
        "OR LOWER(CASE WHEN dt.tag != '' THEN dt.tag ELSE COALESCE(tg.name, '') END) LIKE ? ESCAPE '\\'))"
    )


class SearchRepo:
    """Repository for pure-SQL `faceted_search()`, 16-script + formula FTS5, and vector KNN."""

    def __init__(self, core: SQLiteCore) -> None:
        self._core = core

    @property
    def _conn(self) -> sqlite3.Connection:
        return self._core._conn

    @property
    def _lock(self) -> Any:
        return self._core._lock

    # -- FTS5 Keyword & Content Search --------------------------------------
    def update_fts_keywords(self, item_id: str, keywords: str) -> None:
        with self._lock:
            row = self._conn.execute("SELECT name, name_ascii, parent_path FROM items WHERE id = ?", (item_id,)).fetchone()
            if not row:
                return
            self._conn.execute("DELETE FROM items_fts WHERE item_id = ?", (item_id,))
            self._conn.execute(
                "INSERT INTO items_fts(item_id, name, name_ascii, parent_path, keywords) VALUES (?, ?, ?, ?, ?)",
                (item_id, row["name"], row["name_ascii"], row["parent_path"], normalize_fts_text(keywords)[:10_000]),
            )
            self._conn.commit()

    def search_fts(
        self, query: str, branch: Optional[str] = None, mime_prefix: Optional[str] = None, limit: int = 50
    ) -> List[Dict[str, Any]]:
        q_clean = strip_accents((query or "").strip()).lower()
        tokens = tokenize_fts_query(query, max_tokens=8)
        if not tokens:
            return []
        fts_expr = build_fts5_match_expr(tokens, max_tokens=8)
        sql = (
            "SELECT i.id, i.parent_path, i.name, i.mime_type, i.size, i.modified_time "
            "FROM items_fts f JOIN items i ON i.id = f.item_id WHERE items_fts MATCH ? "
        )
        params: List[Any] = [fts_expr]
        if branch:
            sql += "AND (i.parent_path = ? OR i.parent_path LIKE ? ESCAPE '\\') "
            params.extend([branch, _escape_like(branch.rstrip("/")) + "/%"])
        if mime_prefix:
            sql += "AND i.mime_type LIKE ? ESCAPE '\\' "
            params.append(_escape_like(mime_prefix) + "%")
        sql += "ORDER BY bm25(items_fts) LIMIT ?"
        params.append(max(1, int(limit)))

        with self._lock:
            try:
                rows = self._conn.execute(sql, params).fetchall()
            except sqlite3.OperationalError:
                like = f"%{_escape_like(q_clean)}%"
                rows = self._conn.execute(
                    "SELECT id, parent_path, name, mime_type, size, modified_time "
                    "FROM items WHERE name_ascii LIKE ? ESCAPE '\\' OR parent_path LIKE ? ESCAPE '\\' LIMIT ?",
                    (like, like, max(1, int(limit))),
                ).fetchall()
        return [dict(r) for r in rows]

    def search_content_fts(
        self, query: str, branch: Optional[str] = None, mime_prefix: Optional[str] = None, limit: int = 30
    ) -> List[Dict[str, Any]]:
        tokens = tokenize_fts_query(query, max_tokens=8)
        if not tokens:
            return []
        lim = max(1, int(limit))
        where_extra, extra_params = "", []
        if branch:
            where_extra += " AND (i.parent_path = ? OR i.parent_path LIKE ? ESCAPE '\\')"
            extra_params += [branch, _escape_like(branch.rstrip("/")) + "/%"]
        if mime_prefix:
            where_extra += " AND i.mime_type LIKE ? ESCAPE '\\'"
            extra_params.append(_escape_like(mime_prefix) + "%")

        rows: List[sqlite3.Row] = []
        with self._lock:
            if self._core.has_chunks_fts:
                expr = build_fts5_match_expr(tokens, max_tokens=8)
                sql = (
                    "SELECT i.id, i.parent_path, i.name, i.mime_type, i.size, i.modified_time, "
                    "c.chunk_id, c.chunk_index, c.page_no, c.heading, c.text_content, bm25(chunks_fts) AS score "
                    "FROM chunks_fts f JOIN doc_chunks c ON c.chunk_id = f.chunk_id "
                    "JOIN items i ON i.id = c.item_id WHERE chunks_fts MATCH ?" + where_extra + " ORDER BY score LIMIT ?"
                )
                try:
                    rows = self._conn.execute(sql, [expr, *extra_params, lim * 5]).fetchall()
                except sqlite3.OperationalError:
                    rows = []
            if not rows and not self._core.has_chunks_fts:
                conds = " AND ".join("(c.text_ascii LIKE ? ESCAPE '\\' OR c.formula_tokens LIKE ? ESCAPE '\\')" for _ in tokens[:8])
                like_params: List[Any] = [val for t in tokens[:8] for val in (f"%{_escape_like(t)}%", f"%{_escape_like(t)}%")]
                sql = (
                    "SELECT i.id, i.parent_path, i.name, i.mime_type, i.size, i.modified_time, "
                    "c.chunk_id, c.chunk_index, c.page_no, c.heading, c.text_content, 0.0 AS score "
                    "FROM doc_chunks c JOIN items i ON i.id = c.item_id WHERE " + conds + where_extra + " LIMIT ?"
                )
                rows = self._conn.execute(sql, [*like_params, *extra_params, lim * 5]).fetchall()

        seen: Dict[str, Dict[str, Any]] = {}
        for r in rows:
            if r["id"] in seen:
                continue
            seen[r["id"]] = {
                "id": r["id"], "parent_path": r["parent_path"], "name": r["name"], "mime_type": r["mime_type"],
                "size": r["size"], "modified_time": r["modified_time"], "chunk_index": r["chunk_index"],
                "page_no": r["page_no"], "heading": r["heading"],
                "snippet": extract_content_snippet(r["text_content"], tokens[0]),
                "score": r["score"], "match": "content",
            }
            if len(seen) >= lim:
                break
        return list(seen.values())

    # -- Pure SQL Dynamic Faceted Search (Zero 1,000-row cap) ---------------
    def _append_query_clause(self, clauses: List[str], params: List[Any], query: str) -> None:
        q_raw = (query or "").strip()
        if not q_raw:
            return
        tokens = tokenize_fts_query(q_raw, max_tokens=8)
        formula_toks = build_formula_fts_tokens(q_raw).split()
        if self._core.has_fts5 and tokens:
            expr = build_fts5_match_expr(tokens, max_tokens=8)
            sub_parts = ["i.id IN (SELECT item_id FROM items_fts WHERE items_fts MATCH ?)"]
            params.append(expr)
            if self._core.has_chunks_fts:
                sub_parts.append("i.id IN (SELECT item_id FROM chunks_fts WHERE chunks_fts MATCH ?)")
                params.append(expr)
                if formula_toks:
                    f_expr = build_fts5_match_expr(formula_toks, max_tokens=6)
                    if f_expr and f_expr != expr:
                        sub_parts.append("i.id IN (SELECT item_id FROM chunks_fts WHERE chunks_fts MATCH ?)")
                        params.append(f_expr)
            clauses.append("(" + " OR ".join(sub_parts) + ")")
            return
        like = f"%{_escape_like(strip_accents(q_raw).lower())}%"
        clauses.append("(i.name_ascii LIKE ? ESCAPE '\\' OR i.parent_path LIKE ? ESCAPE '\\')")
        params.extend([like, like])

    def _append_file_type_clauses(
        self, clauses: List[str], params: List[Any], *, ext: Optional[Union[str, Sequence[str]]], ext_category: str, mime_type: str
    ) -> None:
        exts = _normalize_ext_list(ext)
        if exts:
            clauses.append("(" + " OR ".join("LOWER(i.name) LIKE ? ESCAPE '\\'" for _ in exts) + ")")
            params.extend(f"%{_escape_like(e)}" for e in exts)
        cat = (ext_category or "").strip().lower()
        if cat:
            cat_exts = _CATEGORY_TO_EXTS.get(cat)
            if cat_exts:
                clauses.append("(" + " OR ".join("LOWER(i.name) LIKE ? ESCAPE '\\'" for _ in cat_exts) + ")")
                params.extend(f"%{_escape_like(e)}" for e in cat_exts)
            elif cat == "other":
                known = sorted(EXT_CATEGORY_MAP.keys())
                clauses.append("(" + " AND ".join("LOWER(i.name) NOT LIKE ? ESCAPE '\\'" for _ in known) + ")")
                params.extend(f"%{_escape_like(e)}" for e in known)
            else:
                clauses.append("1 = 0")
        mt = (mime_type or "").strip().lower()
        if mt:
            if mt.endswith("/*"):
                clauses.append("LOWER(i.mime_type) LIKE ? ESCAPE '\\'")
                params.append(_escape_like(mt[:-1]) + "%")
            elif mt.endswith("/"):
                clauses.append("LOWER(i.mime_type) LIKE ? ESCAPE '\\'")
                params.append(_escape_like(mt) + "%")
            else:
                clauses.append("LOWER(i.mime_type) = ?")
                params.append(mt)

    def _append_tag_clauses(
        self, clauses: List[str], params: List[Any], *, tags: Optional[Union[str, Sequence[str]]], exclude_tags: Optional[Union[str, Sequence[str]]]
    ) -> None:
        for raw_tag in _normalize_str_list(tags):
            if norm := media_repo.normalize_tag_value(raw_tag):
                clauses.append(_tag_exists_sql(negate=False))
                params.extend([norm, _escape_like(norm) + "/%"])
        for raw_tag in _normalize_str_list(exclude_tags):
            if norm := media_repo.normalize_tag_value(raw_tag):
                clauses.append(_tag_exists_sql(negate=True))
                params.extend([norm, _escape_like(norm) + "/%"])

    @staticmethod
    def _append_index_and_size_clauses(
        clauses: List[str],
        params: List[Any],
        *,
        has_notes: Optional[bool],
        has_formulas: Optional[bool],
        indexed_status: str,
        min_size: Optional[int],
        max_size: Optional[int],
    ) -> None:
        if has_notes is not None:
            note_expr = (
                "(EXISTS (SELECT 1 FROM annotations a WHERE a.item_id = i.id OR (d.doc_uid IS NOT NULL AND a.doc_uid = d.doc_uid)) "
                "OR (d.doc_uid IS NOT NULL AND EXISTS (SELECT 1 FROM notes n WHERE n.doc_uid = d.doc_uid)))"
            )
            clauses.append(note_expr if has_notes else f"NOT {note_expr}")
        if has_formulas is not None:
            f_expr = "(COALESCE(d.formula_count, 0) > 0 OR EXISTS (SELECT 1 FROM doc_chunks dc WHERE dc.item_id = i.id AND dc.formula_tokens != ''))"
            clauses.append(f_expr if has_formulas else f"NOT {f_expr}")
        if idx_st := indexed_status.strip().lower():
            if idx_st in {"indexed", "ok"}:
                clauses.append("COALESCE(d.chunk_count, 0) > 0")
            elif idx_st in {"unindexed", "pending"}:
                clauses.append("COALESCE(d.chunk_count, 0) = 0")
            else:
                clauses.append("COALESCE(d.content_status, '') = ?")
                params.append(idx_st)
        if min_size is not None:
            clauses.append("i.size >= ?")
            params.append(int(min_size))
        if max_size is not None:
            clauses.append("i.size <= ?")
            params.append(int(max_size))

    def _append_academic_clauses(
        self,
        clauses: List[str],
        params: List[Any],
        *,
        lang: str,
        collection_id: str,
        author: str,
        year: Optional[int],
        reading_status: str,
        is_starred: Optional[bool],
        has_notes: Optional[bool],
        has_formulas: Optional[bool],
        indexed_status: str,
        min_size: Optional[int],
        max_size: Optional[int],
    ) -> None:
        if lang.strip():
            lg = lang.strip().lower()
            clauses.append("(LOWER(COALESCE(d.language, '')) = ? OR LOWER(COALESCE(d.language, '')) LIKE ? ESCAPE '\\')")
            params.extend([lg, _escape_like(lg) + "-%"])
        if collection_id.strip():
            clauses.append("EXISTS (SELECT 1 FROM collection_items ci WHERE ci.col_id = ? AND ci.doc_uid = d.doc_uid)")
            params.append(collection_id.strip())
        if author.strip():
            clauses.append("LOWER(COALESCE(c.authors_json, '')) LIKE ? ESCAPE '\\'")
            params.append(f"%{_escape_like(author.strip().lower())}%")
        if year is not None:
            clauses.append("COALESCE(c.year, 0) = ?")
            params.append(int(year))
        if reading_status.strip():
            clauses.append("COALESCE(d.reading_status, 'unread') = ?")
            params.append(reading_status.strip().lower())
        if is_starred is not None:
            clauses.append("COALESCE(d.is_starred, 0) = ?")
            params.append(1 if is_starred else 0)
        self._append_index_and_size_clauses(
            clauses, params, has_notes=has_notes, has_formulas=has_formulas,
            indexed_status=indexed_status, min_size=min_size, max_size=max_size,
        )

    def faceted_search(
        self,
        *,
        query: str = "",
        folder_prefix: str = "",
        ext: Optional[Union[str, Sequence[str]]] = None,
        ext_category: str = "",
        mime_type: str = "",
        tags: Optional[Union[str, Sequence[str]]] = None,
        exclude_tags: Optional[Union[str, Sequence[str]]] = None,
        lang: str = "",
        collection_id: str = "",
        author: str = "",
        year: Optional[int] = None,
        reading_status: str = "",
        is_starred: Optional[bool] = None,
        has_notes: Optional[bool] = None,
        has_formulas: Optional[bool] = None,
        indexed_status: str = "",
        min_size: Optional[int] = None,
        max_size: Optional[int] = None,
        sort_by: str = "modified_time",
        sort_dir: str = "desc",
        limit: int = 100,
        offset: int = 0,
    ) -> Dict[str, Any]:
        """Pure-SQL dynamic faceted search with zero 1,000-row truncation cap."""
        base_from = "FROM items i LEFT JOIN documents d ON d.item_id = i.id LEFT JOIN citations c ON c.doc_uid = d.doc_uid"
        clauses: List[str] = ["i.mime_type != ?"]
        params: List[Any] = [FOLDER_MIME]
        if folder_prefix.strip():
            fp = folder_prefix.strip().rstrip("/")
            clauses.append("(i.parent_path = ? OR i.parent_path LIKE ? ESCAPE '\\')")
            params.extend([fp, _escape_like(fp) + "/%"])
        self._append_query_clause(clauses, params, query)
        self._append_file_type_clauses(clauses, params, ext=ext, ext_category=ext_category, mime_type=mime_type)
        self._append_tag_clauses(clauses, params, tags=tags, exclude_tags=exclude_tags)
        self._append_academic_clauses(
            clauses, params, lang=lang, collection_id=collection_id, author=author, year=year,
            reading_status=reading_status, is_starred=is_starred, has_notes=has_notes,
            has_formulas=has_formulas, indexed_status=indexed_status, min_size=min_size, max_size=max_size,
        )

        where_sql = " WHERE " + " AND ".join(clauses)
        order_col = _SORT_MAP.get((sort_by or "modified_time").strip().lower(), "i.modified_time")
        order_dir = "ASC" if (sort_dir or "desc").strip().lower() == "asc" else "DESC"
        lim, off = max(1, int(limit)), max(0, int(offset))

        select_sql = (
            "SELECT i.id AS item_id, i.name, i.parent_path, i.mime_type, i.size, i.modified_time, "
            "COALESCE(d.doc_uid, '') AS doc_uid, COALESCE(d.is_starred, 0) AS is_starred, "
            "COALESCE(d.reading_status, 'unread') AS reading_status, COALESCE(d.reading_progress, 0.0) AS reading_progress, "
            "COALESCE(d.content_status, '') AS content_status, COALESCE(d.chunk_count, 0) AS chunk_count, "
            "COALESCE(d.language, '') AS language, COALESCE(d.formula_count, 0) AS formula_count, "
            "COALESCE(c.cite_key, '') AS cite_key, COALESCE(c.year, 0) AS year, "
            "COALESCE(c.doi, '') AS doi, COALESCE(c.authors_json, '[]') AS authors_json "
            f"{base_from}{where_sql} ORDER BY {order_col} {order_dir}, i.id ASC LIMIT ? OFFSET ?"
        )
        with self._lock:
            total = int(self._conn.execute(f"SELECT COUNT(*) {base_from}{where_sql}", params).fetchone()[0] or 0)
            rows = [dict(r) for r in self._conn.execute(select_sql, [*params, lim, off]).fetchall()]
            rs_rows = self._conn.execute(f"SELECT COALESCE(d.reading_status, 'unread') AS k, COUNT(*) AS cnt {base_from}{where_sql} GROUP BY k", params).fetchall()
            lang_rows = self._conn.execute(f"SELECT COALESCE(d.language, '') AS k, COUNT(*) AS cnt {base_from}{where_sql} GROUP BY k", params).fetchall()

        tags_map = media_repo.get_tags_for_files(self._conn, self._lock, [r["item_id"] for r in rows])
        for r in rows:
            r["is_starred"] = bool(r["is_starred"])
            r["ext_category"] = classify_extension(r["name"])
            r["tags"] = tags_map.get(r["item_id"], [])

        return {
            "ok": True, "total": total, "limit": lim, "offset": off, "shown": len(rows), "items": rows,
            "facets": {
                "reading_status": {str(r["k"]): int(r["cnt"]) for r in rs_rows},
                "language": {str(r["k"]): int(r["cnt"]) for r in lang_rows if str(r["k"])},
            },
        }

    # -- Vector & Chunk Retrieval -------------------------------------------
    def ensure_vec0_index(self, dim: int, embed_model: str) -> bool:
        if not self._core.has_sqlite_vec or dim <= 0:
            return False
        meta = self._core.get_meta("vec0_index_meta")
        need_recreate = not (isinstance(meta, dict) and int(meta.get("dim") or 0) == int(dim) and str(meta.get("embed_model") or "") == str(embed_model))
        try:
            with self._lock:
                if need_recreate:
                    self._conn.execute("DROP TABLE IF EXISTS chunks_vec0")
                self._conn.execute(f"CREATE VIRTUAL TABLE IF NOT EXISTS chunks_vec0 USING vec0(chunk_id INTEGER PRIMARY KEY, embedding float[{int(dim)}])")
                self._conn.commit()
            if need_recreate:
                self._core.set_meta("vec0_index_meta", {"dim": int(dim), "embed_model": str(embed_model)})
            return True
        except Exception:
            return False

    def upsert_vec0_chunks(self, updates: Sequence[Tuple[int, str, bytes]]) -> int:
        if not self._core.has_sqlite_vec or not updates:
            return 0
        first_model, first_blob = str(updates[0][1] or ""), updates[0][2]
        dim = len(first_blob) // 4 if first_blob else 0
        if dim <= 0 or not self.ensure_vec0_index(dim, first_model):
            return 0
        valid = [(int(cid), sqlite3.Binary(blob)) for cid, m, blob in updates if m == first_model and len(blob) == dim * 4]
        if not valid:
            return 0
        try:
            with self._lock:
                self._conn.executemany("DELETE FROM chunks_vec0 WHERE chunk_id = ?", [(cid,) for cid, _ in valid])
                self._conn.executemany("INSERT INTO chunks_vec0(chunk_id, embedding) VALUES (?, ?)", valid)
                self._conn.commit()
            return len(valid)
        except Exception:
            return 0

    def search_vec0_knn(self, query_blob: bytes, *, dim: int, embed_model: str, k: int = 50) -> Optional[List[Tuple[int, float]]]:
        if not self._core.has_sqlite_vec or not query_blob or dim <= 0 or len(query_blob) != dim * 4:
            return None
        meta = self._core.get_meta("vec0_index_meta")
        if not (isinstance(meta, dict) and int(meta.get("dim") or 0) == int(dim) and str(meta.get("embed_model") or "") == str(embed_model)):
            return None
        try:
            with self._lock:
                cur = self._conn.cursor()
                cur.row_factory = None
                if int(cur.execute("SELECT COUNT(*) FROM chunks_vec0").fetchone()[0] or 0) <= 0:
                    return None
                rows = cur.execute(
                    "SELECT chunk_id, distance FROM chunks_vec0 WHERE embedding MATCH ? AND k = ? ORDER BY distance ASC",
                    (sqlite3.Binary(query_blob), max(1, int(k))),
                ).fetchall()
            return [(int(cid), max(-1.0, min(1.0, 1.0 - (float(dist) * float(dist)) * 0.5))) for cid, dist in rows]
        except Exception:
            return None

    def update_chunk_vectors(self, updates: Sequence[Tuple[int, str, bytes]]) -> int:
        if not updates:
            return 0
        now = now_utc_iso()
        with self._lock:
            self._conn.executemany(
                "UPDATE doc_chunks SET embed_model = ?, vector_f32 = ?, updated_at = ? WHERE chunk_id = ?",
                [(model, sqlite3.Binary(blob), now, int(cid)) for cid, model, blob in updates],
            )
            self._conn.commit()
        if self._core.has_sqlite_vec:
            self.upsert_vec0_chunks(updates)
        return len(updates)

    def iter_chunk_vectors(
        self, *, branch: Optional[str] = None, item_ids: Optional[Sequence[str]] = None
    ) -> List[Tuple[int, str, Optional[bytes]]]:
        params: List[Any] = []
        if branch:
            sql = "SELECT c.chunk_id, c.embed_model, c.vector_f32 FROM doc_chunks c JOIN items i ON i.id = c.item_id WHERE (i.parent_path = ? OR i.parent_path LIKE ? ESCAPE '\\')"
            params.extend([branch, _escape_like(branch.rstrip("/")) + "/%"])
        else:
            sql = "SELECT c.chunk_id, c.embed_model, c.vector_f32 FROM doc_chunks c WHERE 1=1"
        if item_ids:
            clean_ids = [str(x) for x in item_ids if str(x)]
            if clean_ids:
                ph = ",".join("?" for _ in clean_ids)
                sql += f" AND (c.item_id IN ({ph}) OR c.doc_uid IN ({ph}))"
                params.extend(clean_ids)
                params.extend(clean_ids)
        with self._lock:
            cur = self._conn.cursor()
            cur.row_factory = None
            rows = cur.execute(sql, params).fetchall()
        return [(int(r[0]), str(r[1] or ""), r[2]) for r in rows]

    def get_chunks_by_ids(self, chunk_ids: Sequence[int]) -> Dict[int, Dict[str, Any]]:
        unique_ids = [int(cid) for cid in dict.fromkeys(chunk_ids)]
        if not unique_ids:
            return {}
        out: Dict[int, Dict[str, Any]] = {}
        with self._lock:
            for start in range(0, len(unique_ids), 500):
                batch = unique_ids[start : start + 500]
                ph = ",".join("?" for _ in batch)
                sql = (
                    "SELECT c.chunk_id, c.item_id, c.doc_uid, c.chunk_index, c.page_no, c.heading, c.locator, "
                    "c.text_content, c.text_ascii, c.formula_tokens, c.chunk_sha256, c.embed_model, c.vector_f32, "
                    "COALESCE(i.name, c.item_id) AS name, COALESCE(i.parent_path, '') AS parent_path, "
                    "COALESCE(i.mime_type, '') AS mime_type, COALESCE(i.size, 0) AS size, COALESCE(i.modified_time, '') AS modified_time "
                    f"FROM doc_chunks c LEFT JOIN items i ON i.id = c.item_id WHERE c.chunk_id IN ({ph})"
                )
                for r in self._conn.execute(sql, batch).fetchall():
                    d = dict(r)
                    out[int(d["chunk_id"])] = d
        return out

    def iter_chunks(
        self,
        *,
        branch: Optional[str] = None,
        item_ids: Optional[Sequence[str]] = None,
        only_missing_for: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        sql = (
            "SELECT c.chunk_id, c.item_id, c.doc_uid, c.chunk_index, c.page_no, c.heading, c.locator, "
            "c.text_content, c.text_ascii, c.formula_tokens, c.chunk_sha256, c.embed_model, c.vector_f32, "
            "COALESCE(i.name, c.item_id) AS name, COALESCE(i.parent_path, '') AS parent_path, "
            "COALESCE(i.mime_type, '') AS mime_type, COALESCE(i.size, 0) AS size, COALESCE(i.modified_time, '') AS modified_time "
            "FROM doc_chunks c LEFT JOIN items i ON i.id = c.item_id WHERE 1=1"
        )
        params: List[Any] = []
        if branch:
            sql += " AND (i.parent_path = ? OR i.parent_path LIKE ? ESCAPE '\\')"
            params.extend([branch, _escape_like(branch.rstrip("/")) + "/%"])
        if item_ids:
            clean_ids = [str(x) for x in item_ids if str(x)]
            if clean_ids:
                ph = ",".join("?" for _ in clean_ids)
                sql += f" AND (c.item_id IN ({ph}) OR c.doc_uid IN ({ph}))"
                params.extend(clean_ids)
                params.extend(clean_ids)
        if only_missing_for is not None:
            sql += " AND (c.vector_f32 IS NULL OR c.embed_model != ?)"
            params.append(only_missing_for)
        sql += " ORDER BY c.chunk_id ASC"
        if limit is not None:
            sql += " LIMIT ?"
            params.append(max(1, int(limit)))
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]


__all__ = ["SearchRepo"]
