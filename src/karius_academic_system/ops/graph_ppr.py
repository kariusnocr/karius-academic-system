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
import math
import sqlite3
import threading
import unicodedata
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from karius_academic_system.ops.kg.weights import KG_RELATION_WEIGHTS, get_relation_weight
from karius_academic_system.store.kg_triples_repo import (
    DbOrConn,
    _open_conn,
    load_hipporag_graph_edges,
    normalize_entity,
)
from karius_academic_system.store.sqlite_store import StorageDB

RELATION_PPR_WEIGHTS: Dict[str, float] = KG_RELATION_WEIGHTS


@dataclass
class CachedGraphSnapshot:
    signature: Tuple[int, str, int, int, str, int, str, int, str]
    node_map: Dict[str, Dict[str, Any]]
    adj: Dict[str, List[Tuple[str, Dict[str, Any]]]]


_CACHE_LOCK = threading.RLock()
_GRAPH_CACHE: Dict[str, CachedGraphSnapshot] = {}


def _db_signature(db: StorageDB) -> Tuple[int, str, int, int, str, int, str, int, str]:
    with db._lock:
        n_row = db._conn.execute("SELECT COUNT(*), COALESCE(MAX(updated_at), '') FROM notes").fetchone()
        l_row = db._conn.execute(
            "SELECT COUNT(*), COALESCE(MAX(link_id), 0), COALESCE(MAX(updated_at), '') FROM knowledge_links"
        ).fetchone()
        d_row = db._conn.execute("SELECT COUNT(*), COALESCE(MAX(updated_at), '') FROM documents").fetchone()
        a_row = db._conn.execute("SELECT COUNT(*), COALESCE(MAX(updated_at), '') FROM annotations").fetchone()
    return (
        int(n_row[0] or 0),
        str(n_row[1] or ""),
        int(l_row[0] or 0),
        int(l_row[1] or 0),
        str(l_row[2] or ""),
        int(d_row[0] or 0),
        str(d_row[1] or ""),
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
    cache_key = f":memory:{id(db._conn)}" if str(db.path) == ":memory:" else str(db.path.resolve())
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


def _fold_entity_key(text: str) -> str:
    nfc = unicodedata.normalize("NFC", str(text or "")).replace("đ", "d").replace("Đ", "D")
    nfd = unicodedata.normalize("NFD", nfc)
    stripped = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    return " ".join(stripped.lower().split())


def _add_weighted_pair(
    adj: Dict[str, Dict[str, float]],
    edge_rels: Dict[Tuple[str, str], str],
    u: str,
    v: str,
    weight: float,
    relation: str,
) -> None:
    if u == v or weight <= 0.0:
        return
    adj[u][v] = adj[u].get(v, 0.0) + weight
    adj[v][u] = adj[v].get(u, 0.0) + weight
    edge_rels.setdefault((u, v), relation)
    edge_rels.setdefault((v, u), relation)


def _load_doc_knowledge_links(db_or_conn: DbOrConn) -> List[Tuple[str, str, str, float]]:
    try:
        with _open_conn(db_or_conn) as conn:
            exists = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='knowledge_links'"
            ).fetchone()
            if not exists:
                return []
            rows = conn.execute(
                "SELECT source_id, target_id, relation, weight FROM knowledge_links "
                "WHERE source_kind = 'doc' AND target_kind = 'doc' AND source_id != '' AND target_id != ''"
            ).fetchall()
        return [
            (str(r[0]), str(r[1]), str(r[2] or "related"), float(r[3] if r[3] is not None else 1.0))
            for r in rows
        ]
    except sqlite3.Error:
        return []


def _build_two_tier_graph(
    db_or_conn: DbOrConn,
    *,
    min_syn_sim: float,
) -> Tuple[Dict[str, Dict[str, float]], Dict[Tuple[str, str], str], Dict[str, str], Dict[str, str]]:
    triples, synonyms = load_hipporag_graph_edges(db_or_conn, min_syn_sim=min_syn_sim)
    doc_links = _load_doc_knowledge_links(db_or_conn)

    adj: Dict[str, Dict[str, float]] = defaultdict(dict)
    edge_rels: Dict[Tuple[str, str], str] = {}
    ent_labels: Dict[str, str] = {}
    folded_lookup: Dict[str, str] = {}

    ent_doc_sets: Dict[str, Set[str]] = defaultdict(set)
    for t in triples:
        uid = str(t["doc_uid"])
        hk = normalize_entity(str(t["head_entity"])).lower()
        tk = normalize_entity(str(t["tail_entity"])).lower()
        if hk:
            ent_doc_sets[hk].add(uid)
        if tk:
            ent_doc_sets[tk].add(uid)

    for t in triples:
        h_raw = normalize_entity(str(t["head_entity"]))
        t_raw = normalize_entity(str(t["tail_entity"]))
        uid = str(t["doc_uid"])
        rel = str(t["relation"] or "related")
        conf = max(0.1, float(t.get("confidence", 0.85) or 0.85))
        hk, tk = h_raw.lower(), t_raw.lower()
        if not hk or not tk or not uid:
            continue
        ent_labels.setdefault(hk, h_raw)
        ent_labels.setdefault(tk, t_raw)
        folded_lookup.setdefault(_fold_entity_key(h_raw), hk)
        folded_lookup.setdefault(_fold_entity_key(t_raw), tk)

        h_node, t_node, d_node = f"ent:{hk}", f"ent:{tk}", f"doc:{uid}"
        rel_w = get_relation_weight(rel, default=0.95) * conf
        _add_weighted_pair(adj, edge_rels, h_node, t_node, rel_w, rel)
        _add_weighted_pair(
            adj, edge_rels, d_node, h_node, conf / math.sqrt(max(1, len(ent_doc_sets[hk]))), "contains"
        )
        _add_weighted_pair(
            adj, edge_rels, d_node, t_node, conf / math.sqrt(max(1, len(ent_doc_sets[tk]))), "contains"
        )

    for ea, eb, sim in synonyms:
        a_norm, b_norm = normalize_entity(ea), normalize_entity(eb)
        ak, bk = a_norm.lower(), b_norm.lower()
        if not ak or not bk or ak == bk:
            continue
        ent_labels.setdefault(ak, a_norm)
        ent_labels.setdefault(bk, b_norm)
        folded_lookup.setdefault(_fold_entity_key(a_norm), ak)
        folded_lookup.setdefault(_fold_entity_key(b_norm), bk)
        _add_weighted_pair(adj, edge_rels, f"ent:{ak}", f"ent:{bk}", max(0.1, float(sim)) * 1.15, "synonym")

    for src, tgt, rel, w in doc_links:
        _add_weighted_pair(
            adj, edge_rels, f"doc:{src}", f"doc:{tgt}", get_relation_weight(rel) * max(0.1, w) * 0.5, rel
        )

    return dict(adj), edge_rels, ent_labels, folded_lookup


def _build_teleport_vector(
    adj: Mapping[str, Mapping[str, float]],
    folded_lookup: Mapping[str, str],
    *,
    seed_doc_weights: Mapping[str, float],
    seed_entity_weights: Mapping[str, float],
    passage_weight: float,
) -> Dict[str, float]:
    doc_raw: Dict[str, float] = {}
    for uid, w in seed_doc_weights.items():
        fw = float(w)
        nid = f"doc:{str(uid).strip()}"
        if fw > 0.0 and nid in adj:
            doc_raw[nid] = doc_raw.get(nid, 0.0) + fw

    ent_raw: Dict[str, float] = {}
    for ent, w in seed_entity_weights.items():
        fw = float(w)
        if fw <= 0.0:
            continue
        ek = normalize_entity(str(ent)).lower()
        nid = f"ent:{ek}"
        if nid not in adj:
            alt = folded_lookup.get(_fold_entity_key(str(ent)))
            nid = f"ent:{alt}" if alt else ""
        if nid and nid in adj:
            ent_raw[nid] = ent_raw.get(nid, 0.0) + fw

    if not doc_raw and not ent_raw:
        return {}
    pw = max(0.05, min(0.95, float(passage_weight)))
    doc_mass = pw if (doc_raw and ent_raw) else (1.0 if doc_raw else 0.0)
    ent_mass = (1.0 - pw) if (doc_raw and ent_raw) else (1.0 if ent_raw else 0.0)

    p0: Dict[str, float] = {}
    if doc_raw:
        dtot = sum(doc_raw.values())
        for nid, val in doc_raw.items():
            p0[nid] = doc_mass * (val / dtot)
    if ent_raw:
        etot = sum(ent_raw.values())
        for nid, val in ent_raw.items():
            p0[nid] = p0.get(nid, 0.0) + ent_mass * (val / etot)
    return p0


def _run_weighted_ppr(
    adj: Mapping[str, Mapping[str, float]],
    p0: Mapping[str, float],
    *,
    damping: float,
    max_iter: int,
) -> Dict[str, float]:
    d = max(0.05, min(0.95, float(damping)))
    alpha = 1.0 - d
    out_totals = {u: sum(nbs.values()) for u, nbs in adj.items()}
    scores: Dict[str, float] = dict(p0)

    for _ in range(max(1, int(max_iter))):
        nxt: Dict[str, float] = {u: alpha * pv for u, pv in p0.items()}
        dangling = 0.0
        for u, su in scores.items():
            if su <= 1e-12:
                continue
            tot = out_totals.get(u, 0.0)
            if tot <= 1e-12:
                dangling += su
                continue
            coeff = d * su / tot
            for v, w in adj[u].items():
                nxt[v] = nxt.get(v, 0.0) + coeff * w
        if dangling > 1e-12:
            df = d * dangling
            for u, pv in p0.items():
                nxt[u] = nxt.get(u, 0.0) + df * pv
        diff = sum(abs(nxt.get(u, 0.0) - scores.get(u, 0.0)) for u in set(scores) | set(nxt))
        scores = nxt
        if diff < 1e-7:
            break
    return scores


def _trace_reasoning_paths(
    adj: Mapping[str, Mapping[str, float]],
    edge_rels: Mapping[Tuple[str, str], str],
    ent_labels: Mapping[str, str],
    seeds: Sequence[str],
    top_docs: Sequence[Tuple[str, float]],
    *,
    max_hops: int = 4,
) -> List[Dict[str, Any]]:
    parent: Dict[str, Optional[str]] = {s: None for s in seeds if s in adj}
    depth: Dict[str, int] = {s: 0 for s in parent}
    queue: deque[str] = deque(parent.keys())
    while queue:
        cur = queue.popleft()
        cur_d = depth[cur]
        if cur_d >= max_hops:
            continue
        for nb, _ in sorted(adj.get(cur, {}).items(), key=lambda kv: (-kv[1], kv[0])):
            if nb not in parent:
                parent[nb] = cur
                depth[nb] = cur_d + 1
                queue.append(nb)

    def _fmt(nid: str) -> str:
        if nid.startswith("ent:"):
            return f"ent:{ent_labels.get(nid[4:], nid[4:])}"
        return nid

    paths: List[Dict[str, Any]] = []
    for uid, sc in top_docs[:15]:
        target = f"doc:{uid}"
        if target not in parent:
            continue
        chain: List[str] = []
        node: Optional[str] = target
        while node is not None:
            chain.append(node)
            node = parent.get(node)
        chain.reverse()
        rels = [edge_rels.get((chain[i], chain[i + 1]), "related") for i in range(len(chain) - 1)]
        paths.append(
            {
                "doc_uid": uid,
                "score": round(sc, 6),
                "hops": max(0, len(chain) - 1),
                "path": [_fmt(n) for n in chain],
                "relations": rels,
            }
        )
    return paths


def two_tier_hipporag_ppr_detailed(
    db_or_conn: DbOrConn,
    *,
    seed_doc_weights: Mapping[str, float],
    seed_entity_weights: Mapping[str, float],
    damping: float = 0.85,
    max_iter: int = 25,
    min_syn_sim: float = 0.82,
    passage_weight: float = 0.55,
) -> Dict[str, Any]:
    """Run HippoRAG 2 two-tier Passage + Entity Personalized PageRank with explainable provenance paths."""
    adj, edge_rels, ent_labels, folded_lookup = _build_two_tier_graph(db_or_conn, min_syn_sim=min_syn_sim)
    if not adj:
        return {"doc_scores": {}, "entity_scores": {}, "reasoning_paths": []}

    p0 = _build_teleport_vector(
        adj,
        folded_lookup,
        seed_doc_weights=seed_doc_weights,
        seed_entity_weights=seed_entity_weights,
        passage_weight=passage_weight,
    )
    if not p0:
        return {"doc_scores": {}, "entity_scores": {}, "reasoning_paths": []}

    scores = _run_weighted_ppr(adj, p0, damping=damping, max_iter=max_iter)
    ranked_docs = sorted(
        ((nid[4:], sc) for nid, sc in scores.items() if nid.startswith("doc:") and sc > 1e-6),
        key=lambda x: (-x[1], x[0]),
    )
    ranked_ents = sorted(
        ((ent_labels.get(nid[4:], nid[4:]), sc) for nid, sc in scores.items() if nid.startswith("ent:") and sc > 1e-6),
        key=lambda x: (-x[1], x[0]),
    )
    paths = _trace_reasoning_paths(adj, edge_rels, ent_labels, list(p0.keys()), ranked_docs)
    return {
        "doc_scores": {uid: round(sc, 6) for uid, sc in ranked_docs},
        "entity_scores": {ent: round(sc, 6) for ent, sc in ranked_ents},
        "reasoning_paths": paths,
    }


def two_tier_hipporag_ppr(
    db_or_conn: DbOrConn,
    *,
    seed_doc_weights: Mapping[str, float],
    seed_entity_weights: Mapping[str, float],
    damping: float = 0.85,
    max_iter: int = 25,
    min_syn_sim: float = 0.82,
    passage_weight: float = 0.55,
) -> Dict[str, float]:
    """Run HippoRAG 2 two-tier Passage + Entity Personalized PageRank and return ranked `{doc_uid: score}`."""
    detailed = two_tier_hipporag_ppr_detailed(
        db_or_conn,
        seed_doc_weights=seed_doc_weights,
        seed_entity_weights=seed_entity_weights,
        damping=damping,
        max_iter=max_iter,
        min_syn_sim=min_syn_sim,
        passage_weight=passage_weight,
    )
    return dict(detailed["doc_scores"])
