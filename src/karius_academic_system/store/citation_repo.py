"""SQLite Citation Edges Repository (`store/citation_repo.py`, Layer L2).

Pure-Python stdlib repository for directed academic citation graphs stored in the
`citation_edges` table (defined in `store/schema_v1.py`). Strictly Layer L2: zero
imports from L3 (`studio`) or L4 (`ops`).
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections import deque
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple, Union

_DOI_PREFIX_RE = re.compile(
    r"^(?:https?://(?:dx\.)?doi\.org/|doi\.org/|doi\s*:\s*)+",
    re.IGNORECASE,
)

_CITATION_EDGES_DDL = """
CREATE TABLE IF NOT EXISTS citation_edges (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    src_doi TEXT NOT NULL,
    dst_doi TEXT NOT NULL,
    relation_type TEXT NOT NULL DEFAULT 'cites',
    src_doc_id INTEGER,
    dst_doc_id INTEGER,
    openalex_id TEXT NOT NULL DEFAULT '',
    weight REAL NOT NULL DEFAULT 1.0,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(src_doi, dst_doi, relation_type)
);
CREATE INDEX IF NOT EXISTS idx_citation_edges_src ON citation_edges(src_doi);
CREATE INDEX IF NOT EXISTS idx_citation_edges_dst ON citation_edges(dst_doi);
CREATE INDEX IF NOT EXISTS idx_citation_edges_docs ON citation_edges(src_doc_id, dst_doc_id);
"""

_UPSERT_EDGE_SQL = """
INSERT INTO citation_edges (
    src_doi, dst_doi, relation_type, src_doc_id, dst_doc_id,
    openalex_id, weight, metadata_json
) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(src_doi, dst_doi, relation_type) DO UPDATE SET
    src_doc_id = COALESCE(excluded.src_doc_id, citation_edges.src_doc_id),
    dst_doc_id = COALESCE(excluded.dst_doc_id, citation_edges.dst_doc_id),
    openalex_id = CASE
        WHEN excluded.openalex_id != '' THEN excluded.openalex_id
        ELSE citation_edges.openalex_id
    END,
    weight = excluded.weight,
    metadata_json = CASE
        WHEN excluded.metadata_json != '{}' THEN excluded.metadata_json
        ELSE citation_edges.metadata_json
    END
"""


def ensure_citation_edges_table(conn: sqlite3.Connection) -> None:
    """Ensure the `citation_edges` table and its indexes exist (idempotent)."""
    conn.executescript(_CITATION_EDGES_DDL)


def normalize_doi(raw: str) -> str:
    """Normalize a DOI string by stripping URL/scheme prefixes, whitespace, and lowercasing."""
    cleaned = str(raw or "").strip()
    if not cleaned:
        return ""
    prev = ""
    while cleaned != prev:
        prev = cleaned
        cleaned = _DOI_PREFIX_RE.sub("", cleaned).strip()
    cleaned = cleaned.rstrip(".,;")
    return cleaned.lower()


def _serialize_metadata(metadata: Optional[Union[Mapping[str, Any], str]]) -> str:
    if metadata is None:
        return "{}"
    if isinstance(metadata, str):
        raw = metadata.strip()
        if not raw:
            return "{}"
        try:
            parsed = json.loads(raw)
            return json.dumps(parsed, ensure_ascii=False, sort_keys=True)
        except json.JSONDecodeError:
            return json.dumps({"raw": raw}, ensure_ascii=False)
    return json.dumps(dict(metadata), ensure_ascii=False, sort_keys=True)


def _deserialize_metadata(raw: Any) -> Dict[str, Any]:
    if not raw:
        return {}
    try:
        val = json.loads(str(raw))
        return val if isinstance(val, dict) else {"value": val}
    except json.JSONDecodeError:
        return {}


def _row_to_edge_dict(row: Sequence[Any]) -> Dict[str, Any]:
    return {
        "id": int(row[0]),
        "src_doi": str(row[1]),
        "dst_doi": str(row[2]),
        "relation_type": str(row[3]),
        "src_doc_id": row[4],
        "dst_doc_id": row[5],
        "openalex_id": str(row[6] or ""),
        "weight": float(row[7]),
        "metadata": _deserialize_metadata(row[8]),
        "created_at": str(row[9] or ""),
    }


def upsert_citation_edge(
    conn: sqlite3.Connection,
    src_doi: str,
    dst_doi: str,
    *,
    relation_type: str = "cites",
    src_doc_id: Optional[int] = None,
    dst_doc_id: Optional[int] = None,
    openalex_id: str = "",
    weight: float = 1.0,
    metadata: Optional[Union[Mapping[str, Any], str]] = None,
    commit: bool = True,
) -> int:
    """Insert or update a directed citation edge and return its row id."""
    norm_src = normalize_doi(src_doi)
    norm_dst = normalize_doi(dst_doi)
    if not norm_src or not norm_dst:
        raise ValueError("Both src_doi and dst_doi must be non-empty after normalization.")
    rel = (relation_type or "cites").strip().lower() or "cites"
    meta_json = _serialize_metadata(metadata)
    cur = conn.execute(
        _UPSERT_EDGE_SQL,
        (
            norm_src,
            norm_dst,
            rel,
            src_doc_id,
            dst_doc_id,
            str(openalex_id or "").strip(),
            float(weight),
            meta_json,
        ),
    )
    row = conn.execute(
        "SELECT id FROM citation_edges WHERE src_doi = ? AND dst_doi = ? AND relation_type = ?",
        (norm_src, norm_dst, rel),
    ).fetchone()
    if commit:
        conn.commit()
    if row is not None:
        return int(row[0])
    return int(cur.lastrowid or 0)


def _coerce_edge_tuple(
    edge: Union[Mapping[str, Any], Sequence[Any]],
) -> Optional[Tuple[str, str, str, Optional[int], Optional[int], str, float, str]]:
    if isinstance(edge, Mapping):
        src = normalize_doi(str(edge.get("src_doi") or ""))
        dst = normalize_doi(str(edge.get("dst_doi") or ""))
        if not src or not dst:
            return None
        rel = str(edge.get("relation_type") or "cites").strip().lower() or "cites"
        src_doc = edge.get("src_doc_id")
        dst_doc = edge.get("dst_doc_id")
        oa_id = str(edge.get("openalex_id") or "").strip()
        weight = float(edge.get("weight", 1.0))
        meta = edge.get("metadata") if "metadata" in edge else edge.get("metadata_json")
        return (
            src,
            dst,
            rel,
            int(src_doc) if src_doc is not None else None,
            int(dst_doc) if dst_doc is not None else None,
            oa_id,
            weight,
            _serialize_metadata(meta),
        )
    if len(edge) < 2:
        return None
    src = normalize_doi(str(edge[0]))
    dst = normalize_doi(str(edge[1]))
    if not src or not dst:
        return None
    rel = (str(edge[2]).strip().lower() if len(edge) > 2 and edge[2] else "cites")
    src_doc = int(edge[3]) if len(edge) > 3 and edge[3] is not None else None
    dst_doc = int(edge[4]) if len(edge) > 4 and edge[4] is not None else None
    oa_id = str(edge[5] or "").strip() if len(edge) > 5 else ""
    weight = float(edge[6]) if len(edge) > 6 and edge[6] is not None else 1.0
    meta = _serialize_metadata(edge[7] if len(edge) > 7 else None)
    return (src, dst, rel, src_doc, dst_doc, oa_id, weight, meta)


def batch_upsert_citation_edges(
    conn: sqlite3.Connection,
    edges: Iterable[Union[Mapping[str, Any], Sequence[Any]]],
    *,
    commit: bool = True,
) -> int:
    """Batch-upsert citation edges inside a single transaction; returns number of edges written."""
    params: List[Tuple[str, str, str, Optional[int], Optional[int], str, float, str]] = []
    for item in edges:
        coerced = _coerce_edge_tuple(item)
        if coerced is not None:
            params.append(coerced)
    if not params:
        return 0
    conn.executemany(_UPSERT_EDGE_SQL, params)
    if commit:
        conn.commit()
    return len(params)


def get_citation_neighbors(
    conn: sqlite3.Connection,
    doi: str,
    *,
    direction: str = "both",
) -> Dict[str, List[Dict[str, Any]]]:
    """Return outgoing (`cites`) and/or incoming (`cited_by`) citation edges for a DOI."""
    norm = normalize_doi(doi)
    mode = (direction or "both").strip().lower()
    if mode not in {"both", "cites", "cited_by", "out", "in"}:
        raise ValueError(f"Invalid direction {direction!r}; expected 'both', 'cites', or 'cited_by'.")
    select_cols = (
        "SELECT id, src_doi, dst_doi, relation_type, src_doc_id, dst_doc_id, "
        "openalex_id, weight, metadata_json, created_at FROM citation_edges"
    )
    cites: List[Dict[str, Any]] = []
    cited_by: List[Dict[str, Any]] = []
    if not norm:
        return {"cites": cites, "cited_by": cited_by}
    if mode in {"both", "cites", "out"}:
        rows = conn.execute(
            f"{select_cols} WHERE src_doi = ? ORDER BY weight DESC, dst_doi ASC",
            (norm,),
        ).fetchall()
        cites = [_row_to_edge_dict(r) for r in rows]
    if mode in {"both", "cited_by", "in"}:
        rows = conn.execute(
            f"{select_cols} WHERE dst_doi = ? ORDER BY weight DESC, src_doi ASC",
            (norm,),
        ).fetchall()
        cited_by = [_row_to_edge_dict(r) for r in rows]
    return {"cites": cites, "cited_by": cited_by}


def _count_connected_components(pairs: Sequence[Tuple[str, str]]) -> Tuple[int, int]:
    adj: Dict[str, Set[str]] = {}
    for src, dst in pairs:
        adj.setdefault(src, set()).add(dst)
        adj.setdefault(dst, set()).add(src)
    visited: Set[str] = set()
    components = 0
    for node in adj:
        if node in visited:
            continue
        components += 1
        queue: deque[str] = deque([node])
        visited.add(node)
        while queue:
            cur = queue.popleft()
            for nxt in adj[cur]:
                if nxt not in visited:
                    visited.add(nxt)
                    queue.append(nxt)
    return len(adj), components


def citation_graph_stats(conn: sqlite3.Connection, *, top_k: int = 10) -> Dict[str, Any]:
    """Compute summary statistics over `citation_edges` (edge count, unique DOIs, top cited, components)."""
    edge_row = conn.execute("SELECT COUNT(*) FROM citation_edges").fetchone()
    edge_count = int(edge_row[0]) if edge_row else 0
    pairs = [
        (str(r[0]), str(r[1]))
        for r in conn.execute("SELECT src_doi, dst_doi FROM citation_edges").fetchall()
    ]
    unique_dois, connected_components = _count_connected_components(pairs)
    top_rows = conn.execute(
        "SELECT dst_doi, COUNT(*) AS cnt FROM citation_edges "
        "GROUP BY dst_doi ORDER BY cnt DESC, dst_doi ASC LIMIT ?",
        (max(1, int(top_k)),),
    ).fetchall()
    top_cited = [{"doi": str(r[0]), "citation_count": int(r[1])} for r in top_rows]
    rel_rows = conn.execute(
        "SELECT relation_type, COUNT(*) FROM citation_edges GROUP BY relation_type ORDER BY relation_type"
    ).fetchall()
    relation_counts = {str(r[0]): int(r[1]) for r in rel_rows}
    return {
        "edge_count": edge_count,
        "unique_dois": unique_dois,
        "top_cited_dois": top_cited,
        "connected_components": connected_components,
        "relation_counts": relation_counts,
    }


__all__ = [
    "batch_upsert_citation_edges",
    "citation_graph_stats",
    "ensure_citation_edges_table",
    "get_citation_neighbors",
    "normalize_doi",
    "upsert_citation_edge",
]
