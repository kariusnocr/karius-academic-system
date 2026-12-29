"""Dual-index SQLite FTS5 (16-script + `formula_tokens`) BM25 & NFC lexical channel (`ai/rag/lexical.py`)."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from karius_academic_system import core as sc
from karius_academic_system.ai.rag.chunker import (
    _TIMESTAMP_BRACKET_RE,
    _TIMESTAMP_RANGE_RE,
    format_timestamp_hms,
    parse_timestamp_to_sec,
)
from karius_academic_system.ai.rag.embedder import _tokenize_nfc
from karius_academic_system.store.fts import build_formula_fts_tokens, tokenize_fts_query
from karius_academic_system.store.sqlite_store import StorageDB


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


def _citation_label(name: str, page_no: int, locator: str, timestamp_label: Optional[str] = None) -> str:
    if timestamp_label:
        return f"{name} · {timestamp_label}"
    if page_no and int(page_no) > 0:
        return f"{name} · tr.{page_no}"
    if locator.startswith("time:"):
        return f"{name} · {format_timestamp_hms(parse_timestamp_to_sec(locator) or 0.0)}"
    if locator.startswith("epubcfi("):
        return f"{name} · EPUB"
    return name


def _extract_chunk_timestamps(
    locator: str,
    body: str,
    item_segments: Optional[Sequence[Dict[str, Any]]] = None,
) -> Tuple[Optional[float], Optional[float], Optional[str]]:
    """Extract `(timestamp_start, timestamp_end, timestamp_label)` from locator, text, or `media_segments`."""
    m_range = _TIMESTAMP_RANGE_RE.search(body or "")
    if m_range:
        s_sec = parse_timestamp_to_sec(m_range.group(1))
        e_sec = parse_timestamp_to_sec(m_range.group(2))
        if s_sec is not None:
            return s_sec, (e_sec if e_sec is not None and e_sec >= s_sec else s_sec), format_timestamp_hms(s_sec)

    start_sec = parse_timestamp_to_sec(locator) if (locator and locator.startswith("time:")) else None
    if start_sec is None:
        m_one = _TIMESTAMP_BRACKET_RE.search(body or "")
        if m_one:
            start_sec = parse_timestamp_to_sec(m_one.group(1))
    if start_sec is None:
        return None, None, None

    end_sec = start_sec
    for seg in item_segments or ():
        ss = float(seg.get("start_sec") or 0.0)
        es = float(seg.get("end_sec") or ss)
        if ss <= start_sec <= es or abs(ss - start_sec) <= 2.0:
            end_sec = es
            break
    return start_sec, end_sec, format_timestamp_hms(start_sec)


def _build_dual_fts_match(tokens: Sequence[str], query: str) -> Tuple[str, List[str]]:
    """Build FTS5 MATCH expression spanning 16-script `text_ascii` and `formula_tokens`."""
    combined: List[str] = []
    seen: set[str] = set()
    for t in (*tokens, *(tokenize_fts_query(query, max_tokens=10) if query else ())):
        clean = t.replace('"', "").strip()
        if clean and clean not in seen:
            seen.add(clean)
            combined.append(clean)
    formula_toks = [
        ft.replace('"', "").strip()
        for ft in (build_formula_fts_tokens(query).split() if query else [])
        if ft.replace('"', "").strip()
    ]
    terms = [f'"{t}"*' for t in combined[:10]]
    for ft in formula_toks[:6]:
        if ft not in seen:
            seen.add(ft)
            terms.append(f'"{ft}"*')
    return " OR ".join(terms), list(combined[:6] or formula_toks[:6])


def _bm25_chunk_ranking(
    handle: StorageDB,
    tokens: Sequence[str],
    *,
    query: str = "",
    branch: Optional[str],
    item_ids: Optional[Sequence[str]],
    limit: int,
) -> List[Dict[str, Any]]:
    """Rank chunks using SQLite FTS5 `bm25(chunks_fts)` across 16 scripts + `formula_tokens`."""
    expr, fallback_toks = _build_dual_fts_match(tokens, query)
    if not expr and not fallback_toks:
        return []

    where_extra = ""
    extra_params: List[Any] = []
    if branch:
        prefix = branch.rstrip("/") + "/"
        where_extra += " AND (i.parent_path = ? OR i.parent_path LIKE ?)"
        extra_params.extend([branch, prefix + "%"])
    if item_ids is not None:
        clean_ids = [str(x) for x in item_ids if str(x)]
        if not clean_ids:
            return []
        ph = ",".join("?" for _ in clean_ids)
        where_extra += f" AND (c.item_id IN ({ph}) OR c.doc_uid IN ({ph}))"
        extra_params.extend(clean_ids)
        extra_params.extend(clean_ids)

    rows: List[Any] = []
    with handle._lock:
        if handle.has_chunks_fts and expr:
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
        if not rows and fallback_toks:
            conds = " OR ".join("(c.text_ascii LIKE ? OR c.formula_tokens LIKE ?)" for _ in fallback_toks[:6])
            like_params: List[Any] = []
            for t in fallback_toks[:6]:
                like_params.extend([f"%{t}%", f"%{t}%"])
            sql = (
                "SELECT c.chunk_id, c.item_id, c.doc_uid, c.chunk_index, c.page_no, c.heading, c.locator, "
                "c.text_content, COALESCE(i.name, c.item_id) AS name, COALESCE(i.parent_path, '') AS parent_path, "
                "COALESCE(i.mime_type, '') AS mime_type, COALESCE(i.size, 0) AS size, 0.0 AS bm25_score "
                "FROM doc_chunks c LEFT JOIN items i ON i.id = c.item_id "
                "WHERE (" + conds + ")" + where_extra + " LIMIT ?"
            )
            rows = handle._conn.execute(sql, [*like_params, *extra_params, limit]).fetchall()
    return [dict(r) for r in rows]


def _nfc_diacritic_ranks(query: str, chunk_meta: Dict[int, Dict[str, Any]], pool_limit: int) -> Dict[int, int]:
    """Rank candidate chunks by Vietnamese NFC diacritic unigram/bigram overlap."""
    nfc_query_tokens = _tokenize_nfc(query)
    if not nfc_query_tokens or sc.nfc(query).lower() == sc.strip_accents(query).lower():
        return {}
    q_nfc_set = set(nfc_query_tokens)
    q_nfc_bigrams = {f"{nfc_query_tokens[i]}_{nfc_query_tokens[i + 1]}" for i in range(len(nfc_query_tokens) - 1)}
    scored: List[Tuple[float, int]] = []
    for cid, meta in chunk_meta.items():
        doc_toks = _tokenize_nfc(f"{meta.get('name', '')} {meta.get('heading', '')} {meta.get('text_content', '')}")
        if not doc_toks:
            continue
        uni_hits = len(q_nfc_set & set(doc_toks))
        if uni_hits == 0:
            continue
        bi_hits = 0
        if q_nfc_bigrams:
            doc_bigrams = {f"{doc_toks[i]}_{doc_toks[i + 1]}" for i in range(len(doc_toks) - 1)}
            bi_hits = len(q_nfc_bigrams & doc_bigrams)
        score = (uni_hits / len(q_nfc_set)) + (0.75 * bi_hits / max(1, len(q_nfc_bigrams)) if q_nfc_bigrams else 0.0)
        scored.append((score, cid))
    scored.sort(key=lambda x: x[0], reverse=True)
    return {cid: rank for rank, (_, cid) in enumerate(scored[:pool_limit], start=1)}
