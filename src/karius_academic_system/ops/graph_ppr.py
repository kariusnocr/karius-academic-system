"""Động cơ Lan truyền Đồ thị Personalized PageRank có Trọng số Quan hệ & Bộ đệm Kề Gia tăng (`ops/graph_ppr.py` — ADR-04).

Khắc phục hai giới hạn kiến trúc của GraphRAG trong KAS v3.0.0:
1. Thay mở rộng BFS 2 bước không trọng số bằng **Edge-Typed Personalized PageRank (PPR)** (Jiménez Gutiérrez et al., 2024),
   ưu tiên luận điểm phản biện (`contradicts = 1,35`), bổ trợ (`supports = 1,20`) và mở rộng (`extends = 1,10`).
2. Duy trì bộ đệm danh sách kề theo chữ ký phiên bản SQLite (`COUNT(*)`, `MAX(updated_at)`) trên `notes` & `knowledge_links`
   nhằm tránh xây dựng lại toàn bộ đồ thị trực quan `kg.build_graph(max_nodes=600)` ở mỗi truy vấn GraphRAG.
"""

from __future__ import annotations

import json
import threading
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Sequence, Tuple

from karius_academic_system.store.sqlite_store import StorageDB

RELATION_PPR_WEIGHTS: Dict[str, float] = {
    "contradicts": 1.35,
    "supports": 1.20,
    "extends": 1.10,
    "part_of": 1.00,
    "references": 1.00,
    "wikilink": 0.80,
    "semantic": 0.65,
}


@dataclass
class CachedGraphSnapshot:
    signature: Tuple[int, str, int, int, str, int]
    node_map: Dict[str, Dict[str, Any]]
    adj: Dict[str, List[Tuple[str, Dict[str, Any]]]]


_CACHE_LOCK = threading.RLock()
_GRAPH_CACHE: Dict[str, CachedGraphSnapshot] = {}


def _db_signature(db: StorageDB) -> Tuple[int, str, int, int, str, int]:
    with db._lock:
        n_row = db._conn.execute("SELECT COUNT(*), COALESCE(MAX(updated_at), '') FROM notes").fetchone()
        l_row = db._conn.execute(
            "SELECT COUNT(*), COALESCE(MAX(link_id), 0), COALESCE(MAX(updated_at), '') FROM knowledge_links"
        ).fetchone()
        d_row = db._conn.execute("SELECT COUNT(*) FROM documents").fetchone()
    return (
        int(n_row[0] or 0),
        str(n_row[1] or ""),
        int(l_row[0] or 0),
        int(l_row[1] or 0),
        str(l_row[2] or ""),
        int(d_row[0] or 0),
    )


def clear_graph_ppr_cache() -> None:
    """Xóa bộ đệm đồ thị PPR trong tiến trình (dùng trong kiểm thử hoặc sau tái lập toàn bộ kho)."""
    with _CACHE_LOCK:
        _GRAPH_CACHE.clear()


def get_incremental_graph_cache(db: StorageDB) -> CachedGraphSnapshot:
    """Lấy ảnh chụp danh sách kề toàn kho (không cắt ngưỡng 600 nút) có kiểm chứng chữ ký cập nhật SQLite."""
    cache_key = str(db.path.resolve())
    sig = _db_signature(db)
    with _CACHE_LOCK:
        cached = _GRAPH_CACHE.get(cache_key)
        if cached is not None and cached.signature == sig:
            return cached

    node_map: Dict[str, Dict[str, Any]] = {}
    adj: Dict[str, List[Tuple[str, Dict[str, Any]]]] = defaultdict(list)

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

    for lk in links:
        sk, sid = str(lk["source_kind"] or ""), str(lk["source_id"] or "")
        tk, tid = str(lk["target_kind"] or ""), str(lk["target_id"] or "")
        traw = str(lk["target_raw"] or "")
        rel = str(lk["relation"] or "wikilink")
        src_cid = f"{sk}:{sid}"
        tgt_cid = f"{tk}:{tid}" if tid else f"ghost:{traw}"
        if not sid or src_cid == tgt_cid:
            continue
        node_map.setdefault(src_cid, {"id": src_cid, "kind": sk, "raw_id": sid, "label": sid})
        node_map.setdefault(tgt_cid, {"id": tgt_cid, "kind": tk or "ghost", "raw_id": tid or traw, "label": traw or tid})
        base_w = float(lk["weight"] if lk["weight"] is not None else 1.0)
        rel_w = RELATION_PPR_WEIGHTS.get(rel, 0.85) * max(0.1, base_w)
        edge_obj = {
            "id": f"kl:{lk['link_id']}",
            "source": src_cid,
            "target": tgt_cid,
            "relation": rel,
            "weight": round(rel_w, 4),
            "context_snippet": str(lk["context_snippet"] or "")[:200],
        }
        adj[src_cid].append((tgt_cid, edge_obj))
        adj[tgt_cid].append((src_cid, edge_obj))

    snap = CachedGraphSnapshot(signature=sig, node_map=node_map, adj=dict(adj))
    with _CACHE_LOCK:
        if len(_GRAPH_CACHE) >= 16:
            _GRAPH_CACHE.clear()
        _GRAPH_CACHE[cache_key] = snap
    return snap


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

    # Giới hạn không gian lan truyền trong vùng lân cận `max_hops + 1` để đảm bảo độ phức tạp phụ thuộc vùng cục bộ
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

    seed_set = set(valid_seeds)
    p0_val = 1.0 / len(valid_seeds)
    scores: Dict[str, float] = {u: (p0_val if u in seed_set else 0.0) for u in visited}

    # Chuẩn hóa trước tổng trọng số cạnh đi ra cho từng nút trong vùng con
    out_totals: Dict[str, float] = {}
    local_adj: Dict[str, List[Tuple[str, float]]] = {}
    for u in visited:
        nbs: List[Tuple[str, float]] = []
        tot = 0.0
        for v, edge in adj.get(u, ()):
            if v in visited:
                w = float(edge.get("weight") or RELATION_PPR_WEIGHTS.get(str(edge.get("relation") or ""), 0.85))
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
                # Nút treo trả xác suất về tập hạt giống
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
