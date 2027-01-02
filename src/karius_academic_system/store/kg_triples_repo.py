"""SQLite HippoRAG 2 Knowledge Graph Triples & Entity Synonyms Repository (`store/kg_triples_repo.py`, Layer L2).

Pure-Python stdlib repository for `kg_triples` and `kg_entity_synonyms` (Wave 0 DDL in `store/schema_v10.py`).
Strictly Layer L2: zero imports from L3 (`studio`) or L4 (`ops` / `ai.rag`). All entities are Unicode NFC-normalized.
"""

from __future__ import annotations

import contextlib
import re
import sqlite3
import unicodedata
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from karius_academic_system.store.sqlite_core import SQLiteCore

DbOrConn = Union[sqlite3.Connection, SQLiteCore, Path, str]

_WS_COLLAPSE_RE = re.compile(r"\s+")

_KG_TRIPLES_STATEMENTS: Tuple[str, ...] = (
    """CREATE TABLE IF NOT EXISTS kg_triples (
    triple_id INTEGER PRIMARY KEY AUTOINCREMENT,
    head_entity TEXT NOT NULL, head_type TEXT NOT NULL DEFAULT 'concept',
    relation TEXT NOT NULL, tail_entity TEXT NOT NULL,
    tail_type TEXT NOT NULL DEFAULT 'concept', doc_uid TEXT NOT NULL,
    chunk_id INTEGER, confidence REAL NOT NULL DEFAULT 0.85,
    extractor TEXT NOT NULL DEFAULT 'host_ai',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
)""",
    "CREATE INDEX IF NOT EXISTS idx_kg_triples_head ON kg_triples(head_entity, relation)",
    "CREATE INDEX IF NOT EXISTS idx_kg_triples_tail ON kg_triples(tail_entity)",
    "CREATE INDEX IF NOT EXISTS idx_kg_triples_doc ON kg_triples(doc_uid)",
    "CREATE INDEX IF NOT EXISTS idx_kg_triples_head_low ON kg_triples(LOWER(head_entity))",
    "CREATE INDEX IF NOT EXISTS idx_kg_triples_tail_low ON kg_triples(LOWER(tail_entity))",
)

_KG_SYNONYMS_STATEMENTS: Tuple[str, ...] = (
    """CREATE TABLE IF NOT EXISTS kg_entity_synonyms (
    entity_a TEXT NOT NULL, entity_b TEXT NOT NULL, cosine_sim REAL NOT NULL,
    space_id TEXT NOT NULL DEFAULT 'local_vi_nfc:256',
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (entity_a, entity_b, space_id)
)""",
    "CREATE INDEX IF NOT EXISTS idx_kg_synonyms_b ON kg_entity_synonyms(entity_b, space_id)",
)

_SELECT_TRIPLE_COLS = (
    "SELECT triple_id, head_entity, head_type, relation, tail_entity, tail_type, "
    "doc_uid, chunk_id, confidence, extractor, created_at FROM kg_triples"
)


def normalize_entity(name: str) -> str:
    """Normalize an entity label using Unicode NFC, collapsing whitespace and stripping ends."""
    return _WS_COLLAPSE_RE.sub(" ", unicodedata.normalize("NFC", str(name or ""))).strip()


def _normalize_relation(relation: str) -> str:
    return _WS_COLLAPSE_RE.sub("_", normalize_entity(relation).lower())


def _normalize_type(entity_type: str) -> str:
    return normalize_entity(entity_type).lower() or "concept"


@contextlib.contextmanager
def _open_conn(db_or_conn: DbOrConn) -> Iterator[sqlite3.Connection]:
    if isinstance(db_or_conn, sqlite3.Connection):
        yield db_or_conn
        return
    if isinstance(db_or_conn, SQLiteCore):
        with db_or_conn._lock:
            yield db_or_conn._conn
        return
    core = SQLiteCore(Path(db_or_conn))
    try:
        with core._lock:
            yield core._conn
    finally:
        core.close()


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    return (
        conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table_name,)).fetchone()
        is not None
    )


def _ensure_table_without_commit(c: sqlite3.Connection, table_name: str, statements: Sequence[str]) -> None:
    if not _table_exists(c, table_name):
        for stmt in statements:
            c.execute(stmt)


def ensure_kg_triples_tables(conn: DbOrConn) -> None:
    """Ensure `kg_triples` and `kg_entity_synonyms` tables and indexes exist (idempotent)."""
    with _open_conn(conn) as c:
        for stmt in (*_KG_TRIPLES_STATEMENTS, *_KG_SYNONYMS_STATEMENTS):
            c.execute(stmt)
        c.commit()


def _row_to_triple_dict(row: Sequence[Any]) -> Dict[str, Any]:
    return {
        "triple_id": int(row[0]),
        "head_entity": str(row[1]),
        "head_type": str(row[2] or "concept"),
        "relation": str(row[3]),
        "tail_entity": str(row[4]),
        "tail_type": str(row[5] or "concept"),
        "doc_uid": str(row[6]),
        "chunk_id": int(row[7]) if row[7] is not None else None,
        "confidence": float(row[8]),
        "extractor": str(row[9] or "host_ai"),
        "created_at": str(row[10] or ""),
    }


def _extract_field(item: Any, key: str, default: Any = "") -> Any:
    return item.get(key, default) if isinstance(item, Mapping) else getattr(item, key, default)


def _coerce_triple_record(item: Any) -> Optional[Dict[str, Any]]:
    head = normalize_entity(str(_extract_field(item, "head_entity", "")))
    tail = normalize_entity(str(_extract_field(item, "tail_entity", "")))
    rel = _normalize_relation(str(_extract_field(item, "relation", "")))
    doc_uid = str(_extract_field(item, "doc_uid", "") or "").strip()
    if not head or not tail or not rel or not doc_uid or head.lower() == tail.lower():
        return None
    raw_cid = _extract_field(item, "chunk_id", None)
    chunk_id = int(raw_cid) if raw_cid is not None else None
    raw_conf = _extract_field(item, "confidence", 0.85)
    try:
        conf = max(0.0, min(1.0, float(raw_conf if raw_conf is not None else 0.85)))
    except (TypeError, ValueError):
        conf = 0.85
    extractor = str(_extract_field(item, "extractor", "host_ai") or "host_ai").strip() or "host_ai"
    return {
        "head_entity": head,
        "head_type": _normalize_type(str(_extract_field(item, "head_type", "concept"))),
        "relation": rel,
        "tail_entity": tail,
        "tail_type": _normalize_type(str(_extract_field(item, "tail_type", "concept"))),
        "doc_uid": doc_uid,
        "chunk_id": chunk_id,
        "confidence": conf,
        "extractor": extractor,
    }


def _dedup_incoming_triples(triples: Sequence[Any]) -> List[Dict[str, Any]]:
    deduped: Dict[Tuple[str, str, str, str], Dict[str, Any]] = {}
    for item in triples:
        rec = _coerce_triple_record(item)
        if rec is None:
            continue
        key = (rec["head_entity"], rec["relation"], rec["tail_entity"], rec["doc_uid"])
        prev = deduped.get(key)
        if prev is None or rec["confidence"] > prev["confidence"]:
            if prev is not None and rec["chunk_id"] is None:
                rec["chunk_id"] = prev["chunk_id"]
            deduped[key] = rec
        elif prev["chunk_id"] is None and rec["chunk_id"] is not None:
            prev["chunk_id"] = rec["chunk_id"]
    return list(deduped.values())


def upsert_triples(
    conn: DbOrConn,
    triples: Sequence[Mapping[str, Any]],
    *,
    commit: bool = True,
) -> int:
    """Upsert normalized triples into `kg_triples`, deduplicating `(head_entity, relation, tail_entity, doc_uid)`."""
    records = _dedup_incoming_triples(triples)
    if not records:
        return 0
    written = 0
    with _open_conn(conn) as c:
        _ensure_table_without_commit(c, "kg_triples", _KG_TRIPLES_STATEMENTS)
        for rec in records:
            rows = c.execute(
                "SELECT triple_id, confidence, chunk_id FROM kg_triples "
                "WHERE head_entity = ? AND relation = ? AND tail_entity = ? AND doc_uid = ? ORDER BY triple_id ASC",
                (rec["head_entity"], rec["relation"], rec["tail_entity"], rec["doc_uid"]),
            ).fetchall()
            if rows:
                keep_id = int(rows[0][0])
                best_conf = max(float(rows[0][1]), rec["confidence"])
                eff_chunk = rec["chunk_id"] if rec["chunk_id"] is not None else rows[0][2]
                c.execute(
                    "UPDATE kg_triples SET head_type = ?, tail_type = ?, chunk_id = ?, confidence = ?, extractor = ? "
                    "WHERE triple_id = ?",
                    (rec["head_type"], rec["tail_type"], eff_chunk, best_conf, rec["extractor"], keep_id),
                )
                if len(rows) > 1:
                    extra_ids = [int(r[0]) for r in rows[1:]]
                    c.execute(f"DELETE FROM kg_triples WHERE triple_id IN ({','.join('?' for _ in extra_ids)})", extra_ids)
            else:
                c.execute(
                    "INSERT INTO kg_triples (head_entity, head_type, relation, tail_entity, tail_type, "
                    "doc_uid, chunk_id, confidence, extractor) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        rec["head_entity"], rec["head_type"], rec["relation"], rec["tail_entity"],
                        rec["tail_type"], rec["doc_uid"], rec["chunk_id"], rec["confidence"], rec["extractor"],
                    ),
                )
            written += 1
        if commit:
            c.commit()
    return written


def get_triples_for_doc(conn: DbOrConn, doc_uid: str) -> List[Dict[str, Any]]:
    """Return all normalized triples extracted for a specific `doc_uid`."""
    uid = str(doc_uid or "").strip()
    if not uid:
        return []
    with _open_conn(conn) as c:
        if not _table_exists(c, "kg_triples"):
            return []
        rows = c.execute(
            f"{_SELECT_TRIPLE_COLS} WHERE doc_uid = ? ORDER BY confidence DESC, triple_id ASC", (uid,)
        ).fetchall()
    return [_row_to_triple_dict(r) for r in rows]


def find_triples_by_entities(
    conn: DbOrConn,
    entities: Sequence[str],
    *,
    limit: int = 200,
) -> List[Dict[str, Any]]:
    """Find triples whose head or tail entity matches any normalized entity (case-insensitive)."""
    norm_lower = list(dict.fromkeys(normalize_entity(e).lower() for e in entities if normalize_entity(e)))
    if not norm_lower:
        return []
    cap = max(1, int(limit))
    collected: Dict[int, Dict[str, Any]] = {}
    with _open_conn(conn) as c:
        if not _table_exists(c, "kg_triples"):
            return []
        for idx in range(0, len(norm_lower), 300):
            chunk = norm_lower[idx : idx + 300]
            ph = ",".join("?" for _ in chunk)
            rows = c.execute(
                f"{_SELECT_TRIPLE_COLS} WHERE LOWER(head_entity) IN ({ph}) OR LOWER(tail_entity) IN ({ph}) "
                "ORDER BY confidence DESC, triple_id ASC LIMIT ?",
                [*chunk, *chunk, cap],
            ).fetchall()
            for r in rows:
                td = _row_to_triple_dict(r)
                collected[td["triple_id"]] = td
    ranked = sorted(collected.values(), key=lambda x: (-float(x["confidence"]), int(x["triple_id"])))
    return ranked[:cap]


def upsert_entity_synonyms(
    conn: DbOrConn,
    pairs: Sequence[Tuple[str, str, float]],
    *,
    space_id: str = "local_vi_nfc:256",
    commit: bool = True,
) -> int:
    """Upsert undirected entity synonym similarity pairs in canonical order `(a < b)`."""
    sp = str(space_id or "local_vi_nfc:256").strip() or "local_vi_nfc:256"
    canonical: Dict[Tuple[str, str], float] = {}
    for raw_a, raw_b, raw_sim in pairs:
        a, b = normalize_entity(raw_a), normalize_entity(raw_b)
        if not a or not b or a.lower() == b.lower():
            continue
        pair = (a, b) if a < b else (b, a)
        sim = max(0.0, min(1.0, float(raw_sim)))
        if sim > canonical.get(pair, -1.0):
            canonical[pair] = sim
    if not canonical:
        return 0
    params = [(a, b, sim, sp) for (a, b), sim in canonical.items()]
    with _open_conn(conn) as c:
        _ensure_table_without_commit(c, "kg_entity_synonyms", _KG_SYNONYMS_STATEMENTS)
        c.executemany(
            "INSERT INTO kg_entity_synonyms (entity_a, entity_b, cosine_sim, space_id) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(entity_a, entity_b, space_id) DO UPDATE SET "
            "cosine_sim = MAX(kg_entity_synonyms.cosine_sim, excluded.cosine_sim), updated_at = datetime('now')",
            params,
        )
        if commit:
            c.commit()
    return len(params)


def get_entity_synonyms(
    conn: DbOrConn,
    entity: str,
    *,
    min_sim: float = 0.82,
    space_id: str = "local_vi_nfc:256",
) -> List[Tuple[str, float]]:
    """Return synonym entities and cosine similarities for `entity` above `min_sim`."""
    target = normalize_entity(entity)
    if not target:
        return []
    sp = str(space_id or "local_vi_nfc:256").strip() or "local_vi_nfc:256"
    target_low = target.lower()
    with _open_conn(conn) as c:
        if not _table_exists(c, "kg_entity_synonyms"):
            return []
        rows = c.execute(
            "SELECT entity_a, entity_b, cosine_sim FROM kg_entity_synonyms "
            "WHERE space_id = ? AND cosine_sim >= ? AND (LOWER(entity_a) = ? OR LOWER(entity_b) = ?)",
            (sp, float(min_sim), target_low, target_low),
        ).fetchall()
    best: Dict[str, float] = {}
    for ea, eb, raw_sim in rows:
        other = str(eb) if str(ea).lower() == target_low else str(ea)
        sim = float(raw_sim)
        if other.lower() != target_low and sim > best.get(other, -1.0):
            best[other] = sim
    return sorted(best.items(), key=lambda kv: (-kv[1], kv[0]))


def load_hipporag_graph_edges(
    conn: DbOrConn,
    *,
    min_syn_sim: float = 0.82,
    space_id: Optional[str] = None,
) -> Tuple[List[Dict[str, Any]], List[Tuple[str, str, float]]]:
    """Load all `kg_triples` and qualifying `kg_entity_synonyms` edges for 2-Tier PPR."""
    triples: List[Dict[str, Any]] = []
    syn_map: Dict[Tuple[str, str], float] = {}
    with _open_conn(conn) as c:
        if _table_exists(c, "kg_triples"):
            t_rows = c.execute(f"{_SELECT_TRIPLE_COLS} ORDER BY confidence DESC, triple_id ASC").fetchall()
            triples = [_row_to_triple_dict(r) for r in t_rows]
        if _table_exists(c, "kg_entity_synonyms"):
            if space_id:
                s_rows = c.execute(
                    "SELECT entity_a, entity_b, cosine_sim FROM kg_entity_synonyms WHERE space_id = ? AND cosine_sim >= ?",
                    (str(space_id), float(min_syn_sim)),
                ).fetchall()
            else:
                s_rows = c.execute(
                    "SELECT entity_a, entity_b, cosine_sim FROM kg_entity_synonyms WHERE cosine_sim >= ?",
                    (float(min_syn_sim),),
                ).fetchall()
            for ea, eb, raw_sim in s_rows:
                a, b, sim = str(ea), str(eb), float(raw_sim)
                if a.lower() == b.lower():
                    continue
                key = (a, b) if a < b else (b, a)
                if sim > syn_map.get(key, -1.0):
                    syn_map[key] = sim
    synonyms = sorted([(a, b, sim) for (a, b), sim in syn_map.items()], key=lambda x: (-x[2], x[0], x[1]))
    return triples, synonyms


def kg_triples_stats(conn: DbOrConn) -> Dict[str, Any]:
    """Return summary metrics for `kg_triples` and `kg_entity_synonyms`."""
    stats: Dict[str, Any] = {
        "triple_count": 0, "unique_entities": 0, "unique_docs": 0,
        "synonym_pair_count": 0, "relation_counts": {}, "extractor_counts": {},
    }
    with _open_conn(conn) as c:
        if _table_exists(c, "kg_triples"):
            row = c.execute("SELECT COUNT(*), COUNT(DISTINCT doc_uid) FROM kg_triples").fetchone()
            stats["triple_count"], stats["unique_docs"] = int(row[0] or 0), int(row[1] or 0)
            ent_row = c.execute(
                "SELECT COUNT(*) FROM (SELECT LOWER(head_entity) AS e FROM kg_triples "
                "UNION SELECT LOWER(tail_entity) AS e FROM kg_triples)"
            ).fetchone()
            stats["unique_entities"] = int(ent_row[0] or 0)
            stats["relation_counts"] = {
                str(r[0]): int(r[1])
                for r in c.execute("SELECT relation, COUNT(*) FROM kg_triples GROUP BY relation ORDER BY relation").fetchall()
            }
            stats["extractor_counts"] = {
                str(r[0]): int(r[1])
                for r in c.execute("SELECT extractor, COUNT(*) FROM kg_triples GROUP BY extractor ORDER BY extractor").fetchall()
            }
        if _table_exists(c, "kg_entity_synonyms"):
            stats["synonym_pair_count"] = int(c.execute("SELECT COUNT(*) FROM kg_entity_synonyms").fetchone()[0] or 0)
    return stats


__all__ = [
    "DbOrConn", "ensure_kg_triples_tables", "find_triples_by_entities", "get_entity_synonyms",
    "get_triples_for_doc", "kg_triples_stats", "load_hipporag_graph_edges", "normalize_entity",
    "upsert_entity_synonyms", "upsert_triples",
]
