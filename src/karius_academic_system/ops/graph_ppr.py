"""Động cơ Lan truyền Đồ thị Personalized PageRank có Trọng số Quan hệ & Bộ đệm Kề Gia tăng (`ops/graph_ppr.py` — ADR-04).

Khắc phục hai giới hạn kiến trúc của GraphRAG trong KAS:
1. Dùng **Edge-Typed Personalized PageRank (PPR)** với bảng trọng số hợp nhất `KG_RELATION_WEIGHTS`
   (`ops/kg/weights.py`), ưu tiên luận điểm phản biện (`contradicts = 1.35`), bổ trợ (`supports = 1.20`),
   trích dẫn (`cites = 1.15`) và mở rộng (`extends = 1.10`).
2. Ánh xạ cạnh từ highlight (`source_kind='annotation'`) lên tài liệu cha `doc:<doc_uid>` để highlight
   trực tiếp gia trọng cho tài liệu nguồn trong PPR.
3. Duy trì bộ đệm danh sách kề theo chữ ký phiên bản SQLite trên `notes`, `knowledge_links`, `documents` và `annotations`.
"""

from __future__ import annotations

import json
import threading
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Sequence, Tuple

from karius_academic_system.ops.kg.weights import KG_RELATION_WEIGHTS, get_relation_weight
from karius_academic_system.store.sqlite_store import StorageDB

RELATION_PPR_WEIGHTS: Dict[str, float] = KG_RELATION_WEIGHTS


@dataclass
class CachedGraphSnapshot:
    signature: Tuple[int, str, int, int, str, int, int, str]
    node_map: Dict[str, Dict[str, Any]]
    adj: Dict[str, List[Tuple[str, Dict[str, Any]]]]


_CACHE_LOCK = threading.RLock()
_GRAPH_CACHE: Dict[str, CachedGraphSnapshot] = {}


def _db_signature(db: StorageDB) -> Tuple[int, str, int, int, str, int, int, str]:
    with db._lock:
        n_row = db._conn.execute("SELECT COUNT(*), COALESCE(MAX(updated_at), '') FROM notes").fetchone()
        l_row = db._conn.execute(
            "SELECT COUNT(*), COALESCE(MAX(link_id), 0), COALESCE(MAX(updated_at), '') FROM knowledge_links"
        ).fetchone()
        d_row = db._conn.execute("SELECT COUNT(*) FROM documents").fetchone()
        a_row = db._conn.execute("SELECT COUNT(*), COALESCE(MAX(updated_at), '') FROM annotations").fetchone()
    return (
        int(n_row[0] or 0),
        str(n_row[1] or ""),
        int(l_row[0] or 0),
        int(l_row[1] or 0),
        str(l_row[2] or ""),
        int(d_row[0] or 0),
        int(a_row[0] or 0),
        str(a_row[1] or ""),
    )


def clear_graph_ppr_cache() -> None:
    """Xóa bộ đệm đồ thị PPR trong tiến trình (dùng trong kiểm thử hoặc sau tái lập toàn bộ kho)."""
    with _CACHE_LOCK:
        _GRAPH_CACHE.clear()


def _build_node_map(notes: Sequence[Any], docs: Sequence[Any]) -> Dict[str, Dict[str, Any]]:
    node_map: Dict[str, Dict[str, Any]] = {}
    for n in notes:
        cid = f"note:{n['note_id']}"
        try:
            tags = json.loads(n["tags_json"] or "[]")
        except Exception:
            tags = []
        node_map[cid] = {
            "id": cid,
            "kind": "note",
            "raw_id": str(n["note_id"]),
            "label": str(n["title"] or n["note_id"]),
            "note_type": str(n["note_type"] or "permanent"),
            "tags": tags if isinstance(tags, list) else [],
            "folder_path": str(n["folder_path"] or ""),
        }
    for d in docs:
        cid = f"doc:{d['doc_uid']}"
        node_map[cid] = {
            "id": cid,
            "kind": "doc",
            "raw_id": str(d["doc_uid"]),
            "item_id": str(d["item_id"] or ""),
            "label": str(d["name"] or d["doc_uid"]),
            "parent_path": str(d["parent_path"] or ""),
        }
    return node_map


def _add_undirected_edge(
    adj: Dict[str, List[Tuple[str, Dict[str, Any]]]],
    node_map: Dict[str, Dict[str, Any]],
    src_cid: str,
    tgt_cid: str,
    edge_obj: Dict[str, Any],
    *,
    sk: str,
    sid: str,
    tk: str,
    tid: str,
    traw: str,
) -> None:
    if src_cid == tgt_cid:
        return
    node_map.setdefault(src_cid, {"id": src_cid, "kind": sk, "raw_id": sid, "label": sid})
    node_map.setdefault(tgt_cid, {"id": tgt_cid, "kind": tk or "ghost", "raw_id": tid or traw, "label": traw or tid})
    adj[src_cid].append((tgt_cid, edge_obj))
    adj[tgt_cid].append((src_cid, edge_obj))


def _populate_adjacency(
    links: Sequence[Any],
    ann_doc_map: Mapping[str, str],
    node_map: Dict[str, Dict[str, Any]],
) -> Dict[str, List[Tuple[str, Dict[str, Any]]]]:
    adj: Dict[str, List[Tuple[str, Dict[str, Any]]]] = defaultdict(list)
    for lk in links:
        sk, sid = str(lk["source_kind"] or ""), str(lk["source_id"] or "")
        tk, tid = str(lk["target_kind"] or ""), str(lk["target_id"] or "")
        traw = str(lk["target_raw"] or "")
        rel = str(lk["relation"] or "wikilink")
        if not sid:
            continue
        tgt_cid = f"{tk}:{tid}" if tid else f"ghost:{traw}"
        base_w = float(lk["weight"] if lk["weight"] is not None else 1.0)
        rel_w = get_relation_weight(rel) * max(0.1, base_w)

        # Chiếu cạnh từ annotation lên tài liệu cha `doc:<doc_uid>` để highlight gia trọng cho tài liệu trong PPR
        eff_sk, eff_sid = sk, sid
        if sk == "annotation" and sid in ann_doc_map:
            parent_doc = ann_doc_map[sid]
            parent_cid = f"doc:{parent_doc}"
            if tgt_cid != parent_cid:
                eff_sk, eff_sid = "doc", parent_doc

        src_cid = f"{eff_sk}:{eff_sid}"
        edge_obj = {
            "id": f"kl:{lk['link_id']}",
            "source": src_cid,
            "target": tgt_cid,
            "relation": rel,
            "weight": round(rel_w, 4),
            "context_snippet": str(lk["context_snippet"] or "")[:200],
        }
        _add_undirected_edge(adj, node_map, src_cid, tgt_cid, edge_obj, sk=eff_sk, sid=eff_sid, tk=tk, tid=tid, traw=traw)
    return dict(adj)


def get_incremental_graph_cache(db: StorageDB) -> CachedGraphSnapshot:
    """Lấy ảnh chụp danh sách kề toàn kho (không cắt ngưỡng 600 nút) có kiểm chứng chữ ký cập nhật SQLite."""
    cache_key = str(db.path.resolve())
    sig = _db_signature(db)
    with _CACHE_LOCK:
        cached = _GRAPH_CACHE.get(cache_key)
        if cached is not None and cached.signature == sig:
            return cached

    with db._lock:
        notes = db._conn.execute(
            "SELECT note_id, title, note_type, tags_json, folder_path, updated_at FROM notes"
        ).fetchall()
        docs = db._conn.execute(
            "SELECT d.doc_uid, d.item_id, COALESCE(i.name, d.doc_uid) AS name, COALESCE(i.parent_path, '') AS parent_path "
            "FROM documents d LEFT JOIN items i ON i.id = d.item_id"
        ).fetchall()
        links = db._conn.execute(
            "SELECT link_id, source_kind, source_id, target_kind, target_id, target_raw, relation, context_snippet, weight "
            "FROM knowledge_links"
        ).fetchall()
        ann_rows = db._conn.execute("SELECT ann_id, doc_uid FROM annotations WHERE doc_uid != ''").fetchall()

    ann_doc_map = {str(r["ann_id"]): str(r["doc_uid"]) for r in ann_rows}
    node_map = _build_node_map(notes, docs)
    adj = _populate_adjacency(links, ann_doc_map, node_map)

    snap = CachedGraphSnapshot(signature=sig, node_map=node_map, adj=adj)
    with _CACHE_LOCK:
        if len(_GRAPH_CACHE) >= 16:
            _GRAPH_CACHE.clear()
        _GRAPH_CACHE[cache_key] = snap
    return snap


def _collect_local_neighborhood(
    adj: Mapping[str, Sequence[Tuple[str, Dict[str, Any]]]],
    valid_seeds: Sequence[str],
    max_hops: int,
) -> set[str]:
    frontier: set[str] = set(valid_seeds)
    visited: set[str] = set(valid_seeds)
    hop_limit = max(1, min(4, int(max_hops)))
    for _ in range(hop_limit):
        nxt: set[str] = set()
        for u in frontier:
            for nb, _ in adj.get(u, ()):
                if nb not in visited:
                    visited.add(nb)
                    nxt.add(nb)
        if not nxt:
            break
        frontier = nxt
    return visited


def compute_personalized_pagerank(
    adj: Mapping[str, Sequence[Tuple[str, Dict[str, Any]]]],
    seeds: Sequence[str],
    *,
    damping: float = 0.85,
    iterations: int = 15,
    max_hops: int = 2,
    top_k: int = 24,
) -> Dict[str, float]:
    """Tính điểm Personalized PageRank có trọng số quan hệ cục bộ quanh tập hạt giống trong bán kính `max_hops`."""
    valid_seeds = [s for s in dict.fromkeys(seeds) if s in adj]
    if not valid_seeds:
        return {}

    visited = _collect_local_neighborhood(adj, valid_seeds, max_hops)
    seed_set = set(valid_seeds)
    p0_val = 1.0 / len(valid_seeds)
    scores: Dict[str, float] = {u: (p0_val if u in seed_set else 0.0) for u in visited}

    out_totals: Dict[str, float] = {}
    local_adj: Dict[str, List[Tuple[str, float]]] = {}
    for u in visited:
        nbs: List[Tuple[str, float]] = []
        tot = 0.0
        for v, edge in adj.get(u, ()):
            if v in visited:
                w = float(edge.get("weight") or get_relation_weight(str(edge.get("relation") or "")))
                nbs.append((v, w))
                tot += w
        local_adj[u] = nbs
        out_totals[u] = tot

    alpha = max(0.1, min(0.95, float(damping)))
    teleport = 1.0 - alpha
    for _ in range(max(1, int(iterations))):
        nxt_scores: Dict[str, float] = {u: (teleport * p0_val if u in seed_set else 0.0) for u in visited}
        for u, su in scores.items():
            if su <= 1e-12:
                continue
            tot = out_totals.get(u, 0.0)
            if tot <= 1e-12:
                for s in valid_seeds:
                    nxt_scores[s] += alpha * su * p0_val
                continue
            coeff = alpha * su / tot
            for v, w in local_adj[u]:
                nxt_scores[v] += coeff * w
        scores = nxt_scores

    ranked = sorted(
        ((u, sc) for u, sc in scores.items() if u not in seed_set and sc > 1e-6),
        key=lambda x: (-x[1], x[0]),
    )
    return {u: round(sc, 6) for u, sc in ranked[: max(1, int(top_k))]}
