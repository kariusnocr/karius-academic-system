"""Thuật toán Đồ thị Tri thức, Hệ thống hóa Kho Tri Thức & Xuất Sơ đồ SVG (`ops/kg/algorithms.py`)."""

from __future__ import annotations

import json
from collections import Counter, defaultdict, deque
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Sequence, Set, Tuple

from karius_academic_system.ops.kg.parser import (
    _node_canonical_id,
    _seeded_xy,
    normalize_key,
    normalize_tag_name,
)
from karius_academic_system.store.academic_store import AcademicStore
from karius_academic_system.store.sqlite_store import StorageDB

_LAZY_ALGO_HELPERS = frozenset({
    "_build_autolink_maps",
    "_load_autolink_signals",
    "auto_link_document_to_graph",
    "export_subgraph_diagram",
    "systematization_report",
})

if TYPE_CHECKING:
    from karius_academic_system.ops.kg._algo_helpers import (
        auto_link_document_to_graph,
        export_subgraph_diagram,
        systematization_report,
    )


def __getattr__(name: str) -> Any:
    if name in _LAZY_ALGO_HELPERS:
        from karius_academic_system.ops.kg import _algo_helpers

        return getattr(_algo_helpers, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


class KGAlgorithmsMixin:
    """Mixin cung cấp bộ dựng đồ thị, PageRank Hubs, Cộng đồng, BFS Shortest Path, gợi ý liên kết AI & Systematization."""

    db: StorageDB
    astore: AcademicStore

    if TYPE_CHECKING:
        def _build_resolution_maps(self) -> Dict[str, Any]: ...
        def resolve_target(self, raw_target: str, maps: Optional[Dict[str, Any]] = None) -> Tuple[str, str, str]: ...
        def _hydrate_note_row(self, row: Any) -> Dict[str, Any]: ...
        def find_unlinked_mentions(self, kind: str, node_id: str, limit: int = 25) -> List[Dict[str, Any]]: ...

    def systematization_report(self) -> Dict[str, Any]:
        from karius_academic_system.ops.kg._algo_helpers import systematization_report

        return systematization_report(self.db)

    def auto_link_document_to_graph(self, doc_uid: str, *, dry_run: bool = True, min_score: float = 0.15, limit: int = 10) -> Dict[str, Any]:
        from karius_academic_system.ops.kg._algo_helpers import auto_link_document_to_graph

        return auto_link_document_to_graph(self.db, doc_uid, dry_run=dry_run, min_score=min_score, limit=limit)

    def export_subgraph_diagram(self, *, center_node: str = "", limit: int = 30, fmt: str = "svg", theme: str = "paper") -> Dict[str, Any]:
        from karius_academic_system.ops.kg._algo_helpers import export_subgraph_diagram

        return export_subgraph_diagram(self.db, center_node=center_node, limit=limit, fmt=fmt, theme=theme)

    def _entity_text_and_tags(self, *, doc_limit: Optional[int] = None) -> Dict[str, Dict[str, Any]]:
        """Thu thập văn bản & thẻ của mọi Ghi chú và Tài liệu theo thứ tự tất định (không cắt cứng LIMIT 400)."""
        entities: Dict[str, Dict[str, Any]] = {}
        with self.db._lock:
            for r in self.db._conn.execute("SELECT note_id, title, body_md, tags_json, aliases_json, note_type FROM notes ORDER BY updated_at DESC, note_id ASC").fetchall():
                cid = _node_canonical_id("note", str(r["note_id"]))
                tags, aliases = json.loads(r["tags_json"] or "[]"), json.loads(r["aliases_json"] or "[]")
                entities[cid] = {"kind": "note", "id": str(r["note_id"]), "canonical_id": cid, "label": str(r["title"]), "note_type": str(r["note_type"] or "permanent"), "tags": {normalize_key(t) for t in tags}, "text": f"{r['title']} {' '.join(aliases)} {' '.join(tags)} {str(r['body_md'] or '')[:3500]}"}
            doc_sql = "SELECT d.doc_uid, d.item_id, COALESCE(i.name, d.item_id) AS name, COALESCE(i.parent_path, '') AS parent_path, COALESCE(c.title, '') AS cite_title FROM documents d LEFT JOIN items i ON i.id = d.item_id LEFT JOIN citations c ON c.doc_uid = d.doc_uid ORDER BY d.updated_at DESC, d.doc_uid ASC"
            drows = self.db._conn.execute(doc_sql + (" LIMIT ?" if doc_limit is not None else ""), (int(doc_limit),) if doc_limit is not None else ()).fetchall()
            chunk_map: Dict[str, List[str]] = defaultdict(list)
            for cr in self.db._conn.execute("SELECT doc_uid, text_content FROM doc_chunks WHERE chunk_index < 3 AND doc_uid != '' ORDER BY doc_uid ASC, chunk_index ASC").fetchall():
                chunk_map[str(cr["doc_uid"])].append(str(cr["text_content"] or "")[:800])
            dtag_map: Dict[str, Set[str]] = defaultdict(set)
            for tr in self.db._conn.execute("SELECT dt.doc_uid, t.name FROM document_tags dt JOIN tags t ON t.tag_id = dt.tag_id").fetchall():
                dtag_map[str(tr["doc_uid"])].add(normalize_key(str(tr["name"])))
            for r in drows:
                uid, nm = str(r["doc_uid"]), str(r["name"] or r["doc_uid"])
                cid = _node_canonical_id("doc", uid)
                entities[cid] = {"kind": "doc", "id": uid, "canonical_id": cid, "label": nm, "note_type": "document", "tags": dtag_map.get(uid, set()), "text": f"{Path(nm).stem} {r['parent_path']} {r['cite_title']} {' '.join(chunk_map.get(uid, []))}"}
        return entities

    def suggest_links(self, kind: str, node_id: str, *, limit: int = 8, min_score: float = 0.10) -> List[Dict[str, Any]]:
        from karius_academic_system.ai.rag.embedder import cosine_similarity, local_tfidf_embed

        src_cid = _node_canonical_id(kind, node_id)
        entities = self._entity_text_and_tags()
        src = entities.get(src_cid)
        if not src:
            return []
        adj: Dict[str, Set[str]] = defaultdict(set)
        with self.db._lock:
            for r in self.db._conn.execute("SELECT source_kind, source_id, target_kind, target_id FROM knowledge_links WHERE target_kind IN ('note', 'doc')").fetchall():
                a, b = _node_canonical_id(str(r["source_kind"]), str(r["source_id"])), _node_canonical_id(str(r["target_kind"]), str(r["target_id"]))
                adj[a].add(b)
                adj[b].add(a)
        already, src_neighbors, src_vec = adj.get(src_cid, set()) | {src_cid}, adj.get(src_cid, set()), local_tfidf_embed(src["text"])
        scored: List[Dict[str, Any]] = []
        for cid, cand in entities.items():
            if cid in already:
                continue
            sim = cosine_similarity(src_vec, local_tfidf_embed(cand["text"]))
            shared_tags = sorted(src["tags"] & cand["tags"])
            common_nbrs = len(src_neighbors & adj.get(cid, set()))
            score = sim + 0.14 * min(3, len(shared_tags)) + 0.08 * min(4, common_nbrs)
            if score < min_score:
                continue
            reasons = [x for x in (f"Tương đồng ngữ nghĩa {round(sim * 100)}%" if sim >= 0.08 else "", "Chung thẻ #" + ", #".join(shared_tags[:3]) if shared_tags else "", f"Chung {common_nbrs} nút lân cận" if common_nbrs else "") if x]
            scored.append({"kind": cand["kind"], "id": cand["id"], "canonical_id": cid, "label": cand["label"], "note_type": cand["note_type"], "score": round(min(0.99, score), 4), "semantic_similarity": round(sim, 4), "percent": min(99, round(score * 100)), "shared_tags": shared_tags, "common_neighbors": common_nbrs, "reasons": reasons, "insert_text": f"[[{Path(cand['label']).stem if cand['kind'] == 'doc' else cand['label']}]]"})
        scored.sort(key=lambda x: (-float(x["score"]), x["label"].lower()))
        return scored[: max(1, min(30, int(limit)))]

    def _hydrate_node_meta(self, k: str, raw_id: str, maps: Dict[str, Any]) -> Dict[str, Any]:
        lbl = str(maps["note_by_id"][raw_id]["title"]) if (k == "note" and raw_id in maps["note_by_id"]) else (str(maps["doc_by_uid"][raw_id]["name"]) if (k == "doc" and raw_id in maps["doc_by_uid"]) else raw_id)
        meta: Dict[str, Any] = {"kind": k, "id": raw_id, "canonical_id": _node_canonical_id(k, raw_id), "label": lbl}
        if k == "note" and raw_id in maps["note_by_id"]:
            with self.db._lock:
                nr = self.db._conn.execute("SELECT * FROM notes WHERE note_id = ?", (raw_id,)).fetchone()
            if nr:
                meta.update(self._hydrate_note_row(nr))
                meta["label"] = meta["title"]
        elif k == "doc" and (doc_rec := self.db.get_document(raw_id)):
            meta.update(doc_rec, label=str(doc_rec.get("name") or raw_id), tags=[t["name"] for t in self.astore.get_document_tags(raw_id)], citation=self.astore.get_citation(raw_id))
        elif k == "unresolved":
            with self.db._lock:
                ur = self.db._conn.execute("SELECT target_raw FROM knowledge_links WHERE target_kind = 'unresolved' AND target_id = ? LIMIT 1", (raw_id,)).fetchone()
            if ur and ur["target_raw"]:
                meta["label"] = str(ur["target_raw"])
        return meta

    def get_node_context(self, kind: str, node_id: str, *, include_suggestions: bool = True) -> Dict[str, Any]:
        k, raw_id = str(kind or "note").strip().lower(), str(node_id or "").strip()
        if k == "doc" and (doc_rec := self.db.get_document(raw_id)) and doc_rec.get("doc_uid"):
            raw_id = str(doc_rec["doc_uid"])
        maps = self._build_resolution_maps()

        def _label_for(ek: str, eid: str, fallback: str = "") -> str:
            if ek == "note" and eid in maps["note_by_id"]:
                return str(maps["note_by_id"][eid]["title"])
            if ek == "doc" and eid in maps["doc_by_uid"]:
                return str(maps["doc_by_uid"][eid]["name"])
            return fallback or eid

        with self.db._lock:
            out_rows = self.db._conn.execute("SELECT * FROM knowledge_links WHERE source_kind = ? AND source_id = ? ORDER BY is_manual DESC, link_id ASC", (k, raw_id)).fetchall()
            in_rows = self.db._conn.execute("SELECT * FROM knowledge_links WHERE target_kind = ? AND target_id = ? ORDER BY updated_at DESC, link_id DESC", (k, raw_id)).fetchall()
            ann_out = self.db._conn.execute("SELECT kl.* FROM knowledge_links kl JOIN annotations a ON a.ann_id = kl.source_id WHERE kl.source_kind = 'annotation' AND a.doc_uid = ?", (raw_id,)).fetchall() if k == "doc" else []
            ann_ids = [str(r["source_id"]) for r in in_rows if r["source_kind"] == "annotation"]
            ann_to_doc = {str(ar["ann_id"]): str(ar["doc_uid"]) for ar in self.db._conn.execute(f"SELECT ann_id, doc_uid FROM annotations WHERE ann_id IN ({','.join('?' for _ in ann_ids)})", ann_ids).fetchall()} if ann_ids else {}

        outgoing = [
            {"link_id": int(r["link_id"]), "target_kind": str(r["target_kind"]), "target_id": str(r["target_id"]), "target_canonical_id": _node_canonical_id(str(r["target_kind"]), str(r["target_id"])), "target_label": _label_for(str(r["target_kind"]), str(r["target_id"]), str(r["target_raw"] or r["target_id"])), "target_heading": str(r["target_heading"] or ""), "alias_text": str(r["alias_text"] or ""), "relation": str(r["relation"] or "wikilink"), "context_snippet": str(r["context_snippet"] or ""), "is_manual": bool(r["is_manual"])}
            for r in [*out_rows, *ann_out]
        ]
        backlinks = []
        for r in in_rows:
            sk, sid = str(r["source_kind"]), str(r["source_id"])
            eff_sk, eff_sid = ("doc", ann_to_doc[sid]) if (sk == "annotation" and sid in ann_to_doc) else (sk, sid)
            backlinks.append({"link_id": int(r["link_id"]), "source_kind": eff_sk, "source_id": eff_sid, "source_canonical_id": _node_canonical_id(eff_sk, eff_sid), "note_id": eff_sid if eff_sk == "note" else "", "title": _label_for(eff_sk, eff_sid), "relation": str(r["relation"] or "wikilink"), "context_snippet": str(r["context_snippet"] or ""), "is_manual": bool(r["is_manual"]), "updated_at": str(r["updated_at"] or "")})

        return {"ok": True, "node": self._hydrate_node_meta(k, raw_id, maps), "outgoing_links": outgoing, "backlinks": backlinks, "unlinked_mentions": self.find_unlinked_mentions(k, raw_id, limit=20) if k in {"note", "doc"} else [], "suggestions": self.suggest_links(k, raw_id, limit=8) if (include_suggestions and k in {"note", "doc"}) else []}

    @staticmethod
    def _compute_pagerank(node_ids: Sequence[str], edges: Sequence[Tuple[str, str]], iterations: int = 15, damping: float = 0.85) -> Dict[str, float]:
        n = len(node_ids)
        if n == 0:
            return {}
        out_adj: Dict[str, List[str]] = {u: [] for u in node_ids}
        in_adj: Dict[str, List[str]] = {u: [] for u in node_ids}
        nset = set(node_ids)
        for u, v in edges:
            if u in nset and v in nset and u != v:
                out_adj[u].append(v)
                in_adj[v].append(u)
        ranks = {u: 1.0 / n for u in node_ids}
        base = (1.0 - damping) / n
        for _ in range(iterations):
            dangling = sum(ranks[u] for u in node_ids if not out_adj[u])
            ranks = {u: base + damping * (sum(ranks[v] / len(out_adj[v]) for v in in_adj[u] if out_adj[v]) + dangling / n) for u in node_ids}
        max_r = max(ranks.values()) or 1.0
        return {u: round(r / max_r, 4) for u, r in ranks.items()}

    @staticmethod
    def _detect_communities(node_ids: Sequence[str], edges: Sequence[Tuple[str, str]], iterations: int = 10) -> Dict[str, int]:
        adj: Dict[str, List[str]] = {u: [] for u in node_ids}
        nset = set(node_ids)
        for u, v in edges:
            if u in nset and v in nset and u != v:
                adj[u].append(v)
                adj[v].append(u)
        sorted_nodes = sorted(node_ids)
        label: Dict[str, int] = {u: i for i, u in enumerate(sorted_nodes)}
        for _ in range(iterations):
            changed = False
            for u in sorted_nodes:
                if adj[u]:
                    best = min(Counter(label[v] for v in adj[u]).items(), key=lambda kv: (-kv[1], kv[0]))[0]
                    if best != label[u]:
                        label[u], changed = best, True
            if not changed:
                break
        remap = {old_c: idx for idx, (old_c, _) in enumerate(Counter(label.values()).most_common())}
        return {u: remap[label[u]] for u in sorted_nodes}

    @staticmethod
    def _bg_add_node(nodes: Dict[str, Dict[str, Any]], cid: str, data: Dict[str, Any]) -> None:
        if cid not in nodes:
            x, y = _seeded_xy(cid)
            nodes[cid] = {"id": cid, "degree": 0, "in_degree": 0, "out_degree": 0, "pagerank": 0.0, "community": 0, "x": x, "y": y, **data}

    @staticmethod
    def _bg_add_edge(nodes: Dict[str, Dict[str, Any]], edges_raw: List[Dict[str, Any]], seen_edges: Set[Tuple[str, str, str]], src: str, dst: str, relation: str, *, weight: float = 1.0, is_manual: bool = False, is_semantic: bool = False, snippet: str = "", link_id: int = 0) -> None:
        if src == dst or src not in nodes or dst not in nodes or (src, dst, relation) in seen_edges:
            return
        seen_edges.add((src, dst, relation))
        edges_raw.append({"id": f"e_{link_id}" if link_id else f"e_{len(edges_raw) + 1}", "link_id": link_id, "source": src, "target": dst, "relation": relation, "weight": round(float(weight), 3), "is_manual": is_manual, "is_semantic": is_semantic, "context_snippet": snippet[:200]})

    def _bg_collect_entities(self, maps: Dict[str, Any], *, include_docs: bool, include_notes: bool, max_nodes: int) -> Tuple[Dict[str, Dict[str, Any]], List[Any], Dict[str, str]]:
        nodes: Dict[str, Dict[str, Any]] = {}
        if include_notes:
            for nid, nd in maps["note_by_id"].items():
                self._bg_add_node(nodes, _node_canonical_id("note", nid), {"kind": "note", "raw_id": nid, "label": str(nd["title"]), "note_type": str(nd.get("note_type") or "permanent"), "tags": json.loads(nd.get("tags_json") or "[]"), "aliases": nd.get("aliases", []), "doc_uid": str(nd.get("doc_uid") or ""), "folder_path": str(nd.get("folder_path") or ""), "is_pinned": bool(nd.get("is_pinned", 0)), "word_count": int(nd.get("word_count") or 0), "updated_at": str(nd.get("updated_at") or "")})

        with self.db._lock:
            kl_rows = self.db._conn.execute("SELECT * FROM knowledge_links").fetchall()
            ann_doc_map = {str(r["ann_id"]): str(r["doc_uid"]) for r in self.db._conn.execute("SELECT ann_id, doc_uid FROM annotations WHERE doc_uid != ''").fetchall()}
            doc_tag_rows = self.db._conn.execute("SELECT dt.doc_uid, t.name FROM document_tags dt JOIN tags t ON t.tag_id = dt.tag_id").fetchall()

        doc_tags: Dict[str, List[str]] = defaultdict(list)
        for tr in doc_tag_rows:
            doc_tags[str(tr["doc_uid"])].append(str(tr["name"]))

        linked_docs: Set[str] = set()
        for r in kl_rows:
            sk, sid, tk, tid = str(r["source_kind"]), str(r["source_id"]), str(r["target_kind"]), str(r["target_id"])
            if sk == "annotation" and sid in ann_doc_map:
                sk, sid = "doc", ann_doc_map[sid]
            if sk == "doc":
                linked_docs.add(sid)
            if tk == "doc":
                linked_docs.add(tid)

        if include_docs:
            ordered = sorted(maps["doc_by_uid"].values(), key=lambda d: (0 if d["doc_uid"] in linked_docs else 1, 0 if d.get("is_starred") else 1, 0 if d["doc_uid"] in doc_tags else 1, d.get("name", "").lower()))
            for dd in ordered[: max(80, max_nodes // 2)]:
                uid = str(dd["doc_uid"])
                self._bg_add_node(nodes, _node_canonical_id("doc", uid), {"kind": "doc", "raw_id": uid, "item_id": str(dd.get("item_id") or ""), "label": str(dd.get("name") or uid), "note_type": "document", "tags": doc_tags.get(uid, []), "parent_path": str(dd.get("parent_path") or ""), "is_starred": bool(dd.get("is_starred", 0)), "reading_status": str(dd.get("reading_status") or "unread"), "cite_key": str(dd.get("cite_key") or "")})
        return nodes, kl_rows, ann_doc_map

    def _bg_attach_semantic_edges(self, nodes: Dict[str, Dict[str, Any]], edges_raw: List[Dict[str, Any]], seen_edges: Set[Tuple[str, str, str]]) -> None:
        from karius_academic_system.ai.rag.embedder import cosine_similarity, local_tfidf_embed

        content_nodes = [cid for cid, nd in nodes.items() if nd["kind"] in {"note", "doc"}][:120]
        if len(content_nodes) < 2:
            return
        ent_map = self._entity_text_and_tags()
        vecs = {cid: local_tfidf_embed(ent_map[cid]["text"]) for cid in content_nodes if cid in ent_map}
        vec_ids = list(vecs.keys())
        for i, u in enumerate(vec_ids):
            best = sorted(((cosine_similarity(vecs[u], vecs[v]), v) for v in vec_ids[i + 1 :] if (u, v, "wikilink") not in seen_edges and (v, u, "wikilink") not in seen_edges), reverse=True)
            for sim, v in [p for p in best if p[0] >= 0.30][:2]:
                self._bg_add_edge(nodes, edges_raw, seen_edges, u, v, "semantic", weight=round(sim, 3), is_semantic=True, snippet=f"Gợi ý AI: tương đồng {round(sim * 100)}%")

    def _bg_collect_edges(self, nodes: Dict[str, Dict[str, Any]], kl_rows: Sequence[Any], ann_doc_map: Dict[str, str], *, include_unresolved: bool, include_tags: bool, include_semantic: bool) -> List[Dict[str, Any]]:
        edges_raw: List[Dict[str, Any]] = []
        seen_edges: Set[Tuple[str, str, str]] = set()
        for r in kl_rows:
            sk, sid, tk, tid = str(r["source_kind"]), str(r["source_id"]), str(r["target_kind"]), str(r["target_id"])
            if sk == "annotation":
                if sid not in ann_doc_map:
                    continue
                sk, sid = "doc", ann_doc_map[sid]
            src_cid, dst_cid = _node_canonical_id(sk, sid), _node_canonical_id(tk, tid)
            if tk == "unresolved":
                if not include_unresolved:
                    continue
                self._bg_add_node(nodes, dst_cid, {"kind": "unresolved", "raw_id": tid, "label": str(r["target_raw"] or tid), "note_type": "unresolved", "tags": []})
            self._bg_add_edge(nodes, edges_raw, seen_edges, src_cid, dst_cid, str(r["relation"] or "wikilink"), weight=float(r["weight"] or 1.0), is_manual=bool(r["is_manual"]), snippet=str(r["context_snippet"] or ""), link_id=int(r["link_id"]))
        if include_tags:
            for cid, nd in list(nodes.items()):
                if nd["kind"] in {"note", "doc"}:
                    for tg in nd.get("tags", []):
                        tcid = _node_canonical_id("tag", tg)
                        self._bg_add_node(nodes, tcid, {"kind": "tag", "raw_id": tg, "label": f"#{tg}", "note_type": "tag", "tags": [tg]})
                        self._bg_add_edge(nodes, edges_raw, seen_edges, cid, tcid, "tagged", weight=0.6)
        if include_semantic:
            self._bg_attach_semantic_edges(nodes, edges_raw, seen_edges)
        return edges_raw

    def _bg_resolve_center_ego(self, nodes: Dict[str, Dict[str, Any]], edges_raw: Sequence[Dict[str, Any]], maps: Dict[str, Any], center: str, depth: int) -> Tuple[str, Optional[Set[str]]]:
        c_clean = center.strip()
        if not c_clean:
            return "", None
        center_cid = c_clean if c_clean in nodes else next((p + c_clean for p in ("note:", "doc:", "unresolved:", "tag:") if p + c_clean in nodes), "")
        if not center_cid:
            tk, tid, _ = self.resolve_target(c_clean, maps=maps)
            cand = _node_canonical_id(tk, tid)
            center_cid = cand if cand in nodes else ""
        if not center_cid:
            return "", None
        u_adj: Dict[str, Set[str]] = defaultdict(set)
        for e in edges_raw:
            u_adj[e["source"]].add(e["target"])
            u_adj[e["target"]].add(e["source"])
        visited: Dict[str, int] = {center_cid: 0}
        dq: deque[str] = deque([center_cid])
        max_d = max(1, min(4, int(depth)))
        while dq:
            cur = dq.popleft()
            if visited[cur] < max_d:
                for nb in u_adj.get(cur, set()):
                    if nb not in visited:
                        visited[nb] = visited[cur] + 1
                        dq.append(nb)
        return center_cid, set(visited.keys())

    def _bg_apply_filters_and_ego(self, nodes: Dict[str, Dict[str, Any]], edges_raw: List[Dict[str, Any]], maps: Dict[str, Any], *, center: str, depth: int, note_type: str, tag: str, q: str, max_nodes: int) -> Tuple[Set[str], List[Dict[str, Any]], str]:
        keep_ids: Set[str] = set(nodes.keys())
        if note_type.strip():
            nt = note_type.strip().lower()
            keep_ids = {cid for cid in keep_ids if nodes[cid].get("note_type") == nt or nodes[cid]["kind"] == "doc"}
        if tag.strip():
            tn = normalize_key(normalize_tag_name(tag))
            keep_ids = {cid for cid in keep_ids if (nodes[cid]["kind"] == "tag" and normalize_key(nodes[cid]["raw_id"]).startswith(tn)) or any(normalize_key(t) == tn or normalize_key(t).startswith(tn + "/") for t in nodes[cid].get("tags", []))}
        if q.strip():
            qn = normalize_key(q)
            matched = {cid for cid in keep_ids if qn in normalize_key(nodes[cid].get("label", "")) or any(qn in normalize_key(t) for t in nodes[cid].get("tags", [])) or any(qn in normalize_key(a) for a in nodes[cid].get("aliases", []))}
            nbr_boost = set(matched)
            for e in edges_raw:
                if e["source"] in matched:
                    nbr_boost.add(e["target"])
                if e["target"] in matched:
                    nbr_boost.add(e["source"])
            keep_ids &= nbr_boost
        center_cid, ego_ids = self._bg_resolve_center_ego(nodes, edges_raw, maps, center, depth)
        if ego_ids is not None:
            keep_ids &= ego_ids
        filtered_edges = [e for e in edges_raw if e["source"] in keep_ids and e["target"] in keep_ids]
        if len(keep_ids) > max_nodes:
            deg: Counter[str] = Counter()
            for e in filtered_edges:
                deg[e["source"]] += 1
                deg[e["target"]] += 1
            keep_ids = set(sorted(keep_ids, key=lambda cid: (0 if cid == center_cid else 1, -deg[cid], nodes[cid]["label"].lower()))[:max_nodes])
            filtered_edges = [e for e in filtered_edges if e["source"] in keep_ids and e["target"] in keep_ids]
        return keep_ids, filtered_edges, center_cid

    def _bg_finalize_metrics(self, nodes: Dict[str, Dict[str, Any]], keep_ids: Set[str], filtered_edges: List[Dict[str, Any]], *, center_cid: str, depth: int) -> Dict[str, Any]:
        final_ids = sorted(keep_ids)
        pairs = [(e["source"], e["target"]) for e in filtered_edges]
        pr_map, comm_map = self._compute_pagerank(final_ids, pairs), self._detect_communities(final_ids, pairs)
        in_d: Counter[str] = Counter(e["target"] for e in filtered_edges)
        out_d: Counter[str] = Counter(e["source"] for e in filtered_edges)
        final_nodes = [{**nodes[cid], "in_degree": in_d[cid], "out_degree": out_d[cid], "degree": in_d[cid] + out_d[cid], "pagerank": pr_map.get(cid, 0.0), "community": comm_map.get(cid, 0), "is_center": cid == center_cid} for cid in final_ids]
        comm_groups: Dict[int, List[str]] = defaultdict(list)
        for nd in final_nodes:
            comm_groups[int(nd["community"])].append(nd["label"])
        clusters = [{"community": cid, "size": len(lbls), "sample_labels": lbls[:4]} for cid, lbls in sorted(comm_groups.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:12]]
        return {"ok": True, "mode": "local" if center_cid else "global", "center": center_cid, "depth": int(depth) if center_cid else 0, "nodes": final_nodes, "edges": filtered_edges, "clusters": clusters, "stats": {"node_count": len(final_nodes), "edge_count": len(filtered_edges), "note_nodes": sum(1 for n in final_nodes if n["kind"] == "note"), "doc_nodes": sum(1 for n in final_nodes if n["kind"] == "doc"), "unresolved_nodes": sum(1 for n in final_nodes if n["kind"] == "unresolved"), "tag_nodes": sum(1 for n in final_nodes if n["kind"] == "tag"), "community_count": len(comm_groups)}}

    def build_graph(self, *, center: str = "", depth: int = 2, include_docs: bool = True, include_notes: bool = True, include_tags: bool = False, include_unresolved: bool = True, include_semantic: bool = False, note_type: str = "", tag: str = "", q: str = "", max_nodes: int = 350) -> Dict[str, Any]:
        maps = self._build_resolution_maps()
        nodes, kl_rows, ann_doc_map = self._bg_collect_entities(maps, include_docs=include_docs, include_notes=include_notes, max_nodes=max_nodes)
        edges_raw = self._bg_collect_edges(nodes, kl_rows, ann_doc_map, include_unresolved=include_unresolved, include_tags=include_tags, include_semantic=include_semantic)
        keep_ids, filtered_edges, center_cid = self._bg_apply_filters_and_ego(nodes, edges_raw, maps, center=center, depth=depth, note_type=note_type, tag=tag, q=q, max_nodes=max_nodes)
        return self._bg_finalize_metrics(nodes, keep_ids, filtered_edges, center_cid=center_cid, depth=depth)

    def analyze_graph(self) -> Dict[str, Any]:
        g = self.build_graph(include_docs=True, include_notes=True, include_tags=False, include_unresolved=True, max_nodes=1000)
        nodes, edges = g["nodes"], g["edges"]
        note_nodes = [n for n in nodes if n["kind"] == "note"]
        doc_nodes = [n for n in nodes if n["kind"] == "doc"]
        ghost_nodes = [n for n in nodes if n["kind"] == "unresolved"]
        orphans = [{"id": n["raw_id"], "canonical_id": n["id"], "label": n["label"], "note_type": n["note_type"]} for n in note_nodes if n["degree"] == 0]
        dead_ends = [{"id": n["raw_id"], "canonical_id": n["id"], "label": n["label"], "in_degree": n["in_degree"]} for n in note_nodes if n["in_degree"] > 0 and n["out_degree"] == 0]
        hubs = sorted([n for n in nodes if n["kind"] in {"note", "doc"} and n["degree"] > 0], key=lambda n: (-float(n["pagerank"]), -int(n["degree"]), n["label"].lower()))[:12]
        ghost_topics = sorted([{"id": n["raw_id"], "canonical_id": n["id"], "label": n["label"], "mentions": n["in_degree"]} for n in ghost_nodes], key=lambda x: (-int(x["mentions"]), x["label"].lower()))[:15]
        by_type, by_rel = Counter(n["note_type"] for n in note_nodes), Counter(e["relation"] for e in edges)
        total_notes, connected = len(note_nodes), len(note_nodes) - len(orphans)
        avg_deg = round(sum(n["degree"] for n in note_nodes) / total_notes, 2) if total_notes else 0.0
        density = round((2.0 * len(edges)) / (len(nodes) * (len(nodes) - 1)), 4) if len(nodes) > 1 else 0.0
        health = 0 if total_notes == 0 else int(round(min(100.0, (connected / total_notes) * 40.0 + min(35.0, avg_deg * 12.0) + (15.0 if by_type.get("moc", 0) > 0 else 0.0) + (10.0 if any(r in by_rel for r in ("supports", "contradicts", "extends", "part_of", "references")) else 0.0))))
        return {"ok": True, "health_score": health, "summary": {"total_notes": total_notes, "total_docs_in_graph": len(doc_nodes), "total_edges": len(edges), "unresolved_count": len(ghost_nodes), "orphan_count": len(orphans), "dead_end_count": len(dead_ends), "connected_notes": connected, "avg_note_degree": avg_deg, "density": density, "community_count": g["stats"]["community_count"]}, "top_hubs": [{"kind": h["kind"], "id": h["raw_id"], "canonical_id": h["id"], "label": h["label"], "note_type": h["note_type"], "degree": h["degree"], "in_degree": h["in_degree"], "out_degree": h["out_degree"], "pagerank": h["pagerank"]} for h in hubs], "orphans": orphans[:30], "dead_ends": dead_ends[:20], "ghost_topics": ghost_topics, "by_note_type": dict(by_type), "by_relation": dict(by_rel), "clusters": g["clusters"]}

    @staticmethod
    def _bfs_shortest_path(
        adj: Dict[str, List[Tuple[str, Dict[str, Any]]]], src: str, dst: str, max_hops: int,
    ) -> Optional[Tuple[List[str], List[Dict[str, Any]]]]:
        prev: Dict[str, Tuple[str, Dict[str, Any]]] = {}
        dist: Dict[str, int] = {src: 0}
        dq: deque[str] = deque([src])
        found = False
        while dq and not found:
            cur = dq.popleft()
            if dist[cur] >= max_hops:
                continue
            for nb, edge in adj.get(cur, []):
                if nb not in dist:
                    dist[nb], prev[nb] = dist[cur] + 1, (cur, edge)
                    if nb == dst:
                        found = True
                        break
                    dq.append(nb)
        if not found:
            return None
        path_nodes, path_edges, cur = [dst], [], dst
        while cur != src:
            p_node, p_edge = prev[cur]
            path_edges.append(p_edge)
            path_nodes.append(p_node)
            cur = p_node
        path_nodes.reverse()
        path_edges.reverse()
        return path_nodes, path_edges

    def find_shortest_path(self, source_kind: str, source_id: str, target_kind: str, target_id: str, *, max_hops: int = 8) -> Dict[str, Any]:
        g = self.build_graph(include_docs=True, include_notes=True, include_tags=False, include_unresolved=True, max_nodes=1200)
        node_map = {n["id"]: n for n in g["nodes"]}
        src = source_id if ":" in source_id else _node_canonical_id(source_kind, source_id)
        dst = target_id if ":" in target_id else _node_canonical_id(target_kind, target_id)
        if src not in node_map:
            tk, tid, _ = self.resolve_target(source_id)
            src = _node_canonical_id(tk, tid)
        if dst not in node_map:
            tk, tid, _ = self.resolve_target(target_id)
            dst = _node_canonical_id(tk, tid)
        if src not in node_map or dst not in node_map:
            return {"ok": False, "found": False, "error": "Không tìm thấy nút nguồn hoặc nút đích trong đồ thị."}
        if src == dst:
            return {"ok": True, "found": True, "hops": 0, "nodes": [node_map[src]], "edges": []}

        adj: Dict[str, List[Tuple[str, Dict[str, Any]]]] = defaultdict(list)
        for e in g["edges"]:
            adj[e["source"]].append((e["target"], e))
            adj[e["target"]].append((e["source"], e))

        res = self._bfs_shortest_path(adj, src, dst, max_hops)
        if res is None:
            return {"ok": True, "found": False, "hops": -1, "nodes": [], "edges": [], "message": "Hai nút chưa có đường liên kết trong đồ thị."}
        path_nodes, path_edges = res
        return {"ok": True, "found": True, "hops": len(path_edges), "nodes": [node_map[cid] for cid in path_nodes], "edges": path_edges}


__all__ = [
    "KGAlgorithmsMixin",
    "auto_link_document_to_graph",
    "export_subgraph_diagram",
    "systematization_report",
]
