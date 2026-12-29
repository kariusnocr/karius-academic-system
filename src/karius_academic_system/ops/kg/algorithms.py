"""Thuật toán Đồ thị Tri thức, Hệ thống hóa Kho Tri Thức & Xuất Sơ đồ SVG (`ops/kg/algorithms.py`)."""

from __future__ import annotations

import json
from collections import Counter, defaultdict, deque
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Sequence, Set, Tuple

from karius_academic_system.ai.rag import cosine_similarity, local_tfidf_embed
from karius_academic_system.core.utils import now_utc_iso
from karius_academic_system.ops.kg.parser import (
    _node_canonical_id,
    _seeded_xy,
    normalize_key,
    normalize_tag_name,
)
from karius_academic_system.ops.kg.weights import get_relation_weight
from karius_academic_system.store.academic_store import AcademicStore
from karius_academic_system.store.sqlite_store import StorageDB
from karius_academic_system.studio.visuals.diagrams import render_diagram


def systematization_report(db: StorageDB) -> Dict[str, Any]:
    """Đánh giá sức khỏe hệ thống hóa kho: tài liệu cô lập, thiếu thẻ, chưa phân loại, wikilink gãy, độ phủ trích dẫn & bộ sưu tập."""
    with db._lock:
        docs = db._conn.execute(
            "SELECT d.doc_uid, d.item_id, COALESCE(i.name, d.item_id) AS name, COALESCE(i.parent_path, '') AS parent_path "
            "FROM documents d LEFT JOIN items i ON i.id = d.item_id ORDER BY d.doc_uid ASC"
        ).fetchall()
        note_cnt = int(db._conn.execute("SELECT COUNT(*) FROM notes").fetchone()[0] or 0)
        links = db._conn.execute(
            "SELECT link_id, source_kind, source_id, target_kind, target_id, target_raw, relation FROM knowledge_links"
        ).fetchall()
        ann_doc = {str(r["ann_id"]): str(r["doc_uid"]) for r in db._conn.execute("SELECT ann_id, doc_uid FROM annotations WHERE doc_uid != ''").fetchall()}
        tagged_uids = {str(r["doc_uid"]) for r in db._conn.execute("SELECT DISTINCT doc_uid FROM document_tags WHERE doc_uid != ''").fetchall()}
        tagged_fids = {str(r["file_id"]) for r in db._conn.execute("SELECT DISTINCT file_id FROM document_tags WHERE file_id != ''").fetchall()}
        cited_uids = {str(r["doc_uid"]) for r in db._conn.execute("SELECT DISTINCT doc_uid FROM citations WHERE doc_uid != ''").fetchall()}
        col_uids = {str(r["doc_uid"]) for r in db._conn.execute("SELECT DISTINCT doc_uid FROM collection_items WHERE doc_uid != ''").fetchall()}

    linked_docs: Set[str] = set()
    broken_wikilinks: List[Dict[str, Any]] = []
    for lk in links:
        sk, sid, tk, tid = str(lk["source_kind"]), str(lk["source_id"]), str(lk["target_kind"]), str(lk["target_id"])
        if sk == "annotation" and sid in ann_doc:
            linked_docs.add(ann_doc[sid])
        if sk == "doc":
            linked_docs.add(sid)
        if tk == "doc":
            linked_docs.add(tid)
        if tk == "unresolved":
            broken_wikilinks.append({"link_id": int(lk["link_id"]), "source": f"{sk}:{sid}", "target_raw": str(lk["target_raw"] or tid), "relation": str(lk["relation"])})

    orphan_docs: List[Dict[str, str]] = []
    untagged_docs: List[Dict[str, str]] = []
    uncategorized_docs: List[Dict[str, str]] = []
    for d in docs:
        uid, iid, nm, pp = str(d["doc_uid"]), str(d["item_id"]), str(d["name"]), str(d["parent_path"]).strip("/")
        entry = {"doc_uid": uid, "item_id": iid, "name": nm, "parent_path": pp}
        if uid not in linked_docs:
            orphan_docs.append(entry)
        if uid not in tagged_uids and iid not in tagged_fids:
            untagged_docs.append(entry)
        if ("/" not in pp) and (uid not in col_uids):
            uncategorized_docs.append(entry)

    total_docs = len(docs)
    cite_cov = round(len(cited_uids & {str(d["doc_uid"]) for d in docs}) / total_docs, 4) if total_docs else 0.0
    col_cov = round(len(col_uids & {str(d["doc_uid"]) for d in docs}) / total_docs, 4) if total_docs else 0.0
    if total_docs == 0:
        health = 100 if not broken_wikilinks else max(0, 100 - len(broken_wikilinks) * 5)
    else:
        linked_ratio = (total_docs - len(orphan_docs)) / total_docs
        tagged_ratio = (total_docs - len(untagged_docs)) / total_docs
        cat_ratio = (total_docs - len(uncategorized_docs)) / total_docs
        broken_pen = min(20.0, len(broken_wikilinks) * 2.5)
        raw_score = linked_ratio * 35.0 + tagged_ratio * 25.0 + cat_ratio * 15.0 + cite_cov * 15.0 + col_cov * 10.0 - broken_pen
        health = int(round(max(0.0, min(100.0, raw_score))))

    return {
        "ok": True, "health_score": health, "total_docs": total_docs, "total_notes": note_cnt, "total_links": len(links),
        "orphan_doc_count": len(orphan_docs), "orphan_docs": orphan_docs[:50],
        "untagged_doc_count": len(untagged_docs), "untagged_docs": untagged_docs[:50],
        "uncategorized_doc_count": len(uncategorized_docs), "uncategorized_docs": uncategorized_docs[:50],
        "broken_wikilink_count": len(broken_wikilinks), "broken_wikilinks": broken_wikilinks[:50],
        "citation_coverage": cite_cov, "collection_coverage": col_cov,
    }


def _load_autolink_signals(db: StorageDB, uid: str) -> Dict[str, Any]:
    with db._lock:
        docs = db._conn.execute(
            "SELECT d.doc_uid, d.item_id, COALESCE(i.name, d.item_id) AS name, COALESCE(i.parent_path, '') AS parent_path "
            "FROM documents d LEFT JOIN items i ON i.id = d.item_id ORDER BY d.doc_uid ASC"
        ).fetchall()
        notes = db._conn.execute("SELECT note_id, title, body_md, tags_json FROM notes ORDER BY note_id ASC").fetchall()
        cits = db._conn.execute("SELECT doc_uid, doi, arxiv_id, isbn, cite_key, authors_json FROM citations").fetchall()
        cols = db._conn.execute("SELECT col_id, doc_uid FROM collection_items").fetchall()
        dtags = db._conn.execute("SELECT dt.doc_uid, dt.file_id, COALESCE(t.name, dt.tag) AS tname FROM document_tags dt LEFT JOIN tags t ON t.tag_id = dt.tag_id").fetchall()
        chunks = db._conn.execute("SELECT doc_uid, text_content FROM doc_chunks WHERE chunk_index < 3 AND doc_uid != '' ORDER BY doc_uid ASC, chunk_index ASC").fetchall()
        existing_rows = db._conn.execute(
            "SELECT source_kind, source_id, target_kind, target_id FROM knowledge_links WHERE (source_kind = 'doc' AND source_id = ?) OR (target_kind = 'doc' AND target_id = ?)",
            (uid, uid),
        ).fetchall()

    existing: Set[Tuple[str, str]] = set()
    for r in existing_rows:
        if r["source_kind"] == "doc" and r["source_id"] == uid:
            existing.add((str(r["target_kind"]), str(r["target_id"])))
        else:
            existing.add((str(r["source_kind"]), str(r["source_id"])))
    return {"docs": docs, "notes": notes, "cits": cits, "cols": cols, "dtags": dtags, "chunks": chunks, "existing": existing}


def _build_autolink_maps(sig: Dict[str, Any]) -> Tuple[Dict[str, Set[str]], Dict[str, Set[str]], Dict[str, Set[str]], Dict[str, List[str]]]:
    uid_by_item = {str(d["item_id"]): str(d["doc_uid"]) for d in sig["docs"]}
    tags_by_doc: Dict[str, Set[str]] = defaultdict(set)
    for r in sig["dtags"]:
        du = str(r["doc_uid"] or "") or uid_by_item.get(str(r["file_id"] or ""), "")
        if du and r["tname"]:
            tags_by_doc[du].add(normalize_key(str(r["tname"])))

    cols_by_doc: Dict[str, Set[str]] = defaultdict(set)
    for r in sig["cols"]:
        cols_by_doc[str(r["doc_uid"])].add(str(r["col_id"]))

    cit_tokens: Dict[str, Set[str]] = defaultdict(set)
    for r in sig["cits"]:
        du = str(r["doc_uid"])
        for k in ("doi", "arxiv_id", "isbn", "cite_key"):
            if str(r[k] or "").strip():
                cit_tokens[du].add(str(r[k]).strip().lower())
        try:
            for a in json.loads(r["authors_json"] or "[]"):
                if str(a).strip():
                    cit_tokens[du].add("author:" + normalize_key(str(a)))
        except Exception:
            pass

    text_by_doc: Dict[str, List[str]] = defaultdict(list)
    for r in sig["chunks"]:
        text_by_doc[str(r["doc_uid"])].append(str(r["text_content"] or "")[:700])
    return tags_by_doc, cols_by_doc, cit_tokens, text_by_doc


def auto_link_document_to_graph(db: StorageDB, doc_uid: str, *, dry_run: bool = True, min_score: float = 0.15, limit: int = 10) -> Dict[str, Any]:
    """Tìm ứng viên liên kết cho tài liệu (trích dẫn chung, bộ sưu tập, thẻ, tương đồng ngữ nghĩa) và áp dụng khi `dry_run=False`."""
    doc_rec = db.get_document(doc_uid)
    if not doc_rec:
        return {"ok": False, "error": f"Không tìm thấy tài liệu `{doc_uid}`.", "dry_run": dry_run, "candidates": [], "applied_count": 0}
    uid = str(doc_rec["doc_uid"])
    sig = _load_autolink_signals(db, uid)
    tags_by_doc, cols_by_doc, cit_tokens, text_by_doc = _build_autolink_maps(sig)

    src_vec = local_tfidf_embed(f"{doc_rec.get('name', '')} {doc_rec.get('parent_path', '')} {' '.join(text_by_doc.get(uid, []))}")
    src_tags, src_cols, src_cits = tags_by_doc.get(uid, set()), cols_by_doc.get(uid, set()), cit_tokens.get(uid, set())

    candidates: List[Dict[str, Any]] = []
    for d in sig["docs"]:
        du = str(d["doc_uid"])
        if du == uid or ("doc", du) in sig["existing"]:
            continue
        sh_cits, sh_cols, sh_tags = sorted(src_cits & cit_tokens.get(du, set())), sorted(src_cols & cols_by_doc.get(du, set())), sorted(src_tags & tags_by_doc.get(du, set()))
        sim = cosine_similarity(src_vec, local_tfidf_embed(f"{d['name']} {d['parent_path']} {' '.join(text_by_doc.get(du, []))}"))
        score = sim + 0.35 * min(2, len(sh_cits)) + 0.25 * min(2, len(sh_cols)) + 0.18 * min(3, len(sh_tags))
        if score >= min_score:
            rel = "cites" if sh_cits else ("part_of" if sh_cols else "related")
            reasons = [x for x in (f"Chung trích dẫn ({len(sh_cits)})" if sh_cits else "", f"Chung bộ sưu tập ({len(sh_cols)})" if sh_cols else "", f"Chung thẻ #{', #'.join(sh_tags[:3])}" if sh_tags else "", f"Tương đồng ngữ nghĩa {round(sim * 100)}%" if sim >= 0.10 else "") if x]
            candidates.append({"target_kind": "doc", "target_id": du, "label": str(d["name"]), "relation": rel, "score": round(min(0.99, score), 4), "reasons": reasons})

    for n in sig["notes"]:
        nid = str(n["note_id"])
        if ("note", nid) in sig["existing"]:
            continue
        sh_tags = sorted(src_tags & {normalize_key(str(t)) for t in json.loads(n["tags_json"] or "[]")})
        sim = cosine_similarity(src_vec, local_tfidf_embed(f"{n['title']} {str(n['body_md'] or '')[:1400]}"))
        score = sim + 0.18 * min(3, len(sh_tags))
        if score >= min_score:
            reasons = [x for x in (f"Chung thẻ #{', #'.join(sh_tags[:3])}" if sh_tags else "", f"Tương đồng ngữ nghĩa {round(sim * 100)}%" if sim >= 0.10 else "") if x]
            candidates.append({"target_kind": "note", "target_id": nid, "label": str(n["title"]), "relation": "related", "score": round(min(0.99, score), 4), "reasons": reasons})

    candidates.sort(key=lambda c: (-float(c["score"]), c["target_kind"], c["target_id"]))
    top_cands = candidates[: max(1, min(30, int(limit)))]

    applied_links: List[Dict[str, Any]] = []
    if not dry_run and top_cands:
        now = now_utc_iso()
        with db._lock:
            for c in top_cands:
                w = round(get_relation_weight(c["relation"]) * max(0.3, float(c["score"])), 4)
                cur = db._conn.execute(
                    "INSERT INTO knowledge_links(source_kind, source_id, target_kind, target_id, target_raw, target_heading, alias_text, relation, context_snippet, weight, is_manual, created_at, updated_at) "
                    "VALUES ('doc', ?, ?, ?, ?, '', '', ?, ?, ?, 0, ?, ?)",
                    (uid, c["target_kind"], c["target_id"], c["label"], c["relation"], "; ".join(c["reasons"])[:320], w, now, now),
                )
                applied_links.append({**c, "link_id": int(cur.lastrowid or 0), "weight": w})
            db._conn.commit()
    return {"ok": True, "doc_uid": uid, "dry_run": dry_run, "candidates": top_cands, "applied_count": len(applied_links), "applied_links": applied_links}


def export_subgraph_diagram(db: StorageDB, *, center_node: str = "", limit: int = 30, fmt: str = "svg", theme: str = "paper") -> Dict[str, Any]:
    """Xuất đồ thị con tri thức sang SVG/Mermaid bằng `studio.visuals.diagrams.render_diagram(kind='knowledge_graph')`."""
    cap = max(2, min(80, int(limit)))
    with db._lock:
        notes = db._conn.execute("SELECT note_id, title, note_type FROM notes ORDER BY updated_at DESC, note_id ASC").fetchall()
        docs = db._conn.execute("SELECT d.doc_uid, COALESCE(i.name, d.item_id) AS name FROM documents d LEFT JOIN items i ON i.id = d.item_id ORDER BY d.updated_at DESC, d.doc_uid ASC").fetchall()
        links = db._conn.execute("SELECT source_kind, source_id, target_kind, target_id, target_raw, relation, weight FROM knowledge_links ORDER BY link_id ASC").fetchall()

    labels: Dict[str, Tuple[str, str]] = {f"note:{n['note_id']}": (str(n["title"] or n["note_id"]), "note") for n in notes}
    for d in docs:
        labels[f"doc:{d['doc_uid']}"] = (str(d["name"] or d["doc_uid"]), "doc")

    adj: Dict[str, Set[str]] = defaultdict(set)
    raw_edges: List[Dict[str, Any]] = []
    for lk in links:
        src, tgt = f"{lk['source_kind']}:{lk['source_id']}", f"{lk['target_kind']}:{lk['target_id']}"
        if src == tgt:
            continue
        labels.setdefault(src, (str(lk["source_id"]), str(lk["source_kind"])))
        labels.setdefault(tgt, (str(lk["target_raw"] or lk["target_id"]), str(lk["target_kind"])))
        adj[src].add(tgt)
        adj[tgt].add(src)
        raw_edges.append({"source": src, "target": tgt, "label": str(lk["relation"] or "related"), "kind": str(lk["relation"] or "related"), "weight": float(lk["weight"] or 1.0)})

    center = str(center_node or "").strip()
    if center and center not in labels:
        center = next((pref + center for pref in ("note:", "doc:", "collection:") if pref + center in labels), center)

    selected: List[str] = []
    if center and center in labels:
        dq, seen_sel = deque([center]), {center}
        while dq and len(selected) < cap:
            cur = dq.popleft()
            selected.append(cur)
            for nb in sorted(adj.get(cur, set())):
                if nb not in seen_sel and len(seen_sel) < cap:
                    seen_sel.add(nb)
                    dq.append(nb)
    else:
        selected = sorted(labels.keys(), key=lambda nid: (-len(adj.get(nid, set())), nid))[:cap]

    sel_set = set(selected)
    spec_nodes = [{"id": nid, "label": labels[nid][0][:48], "group": labels[nid][1]} for nid in selected]
    spec_edges = [e for e in raw_edges if e["source"] in sel_set and e["target"] in sel_set]
    rendered = render_diagram({"kind": "knowledge_graph", "title": f"Knowledge Graph ({center})" if center else "Knowledge Graph", "theme": theme, "nodes": spec_nodes, "edges": spec_edges})
    eff_fmt = (fmt or "svg").strip().lower()
    return {
        "ok": True, "format": eff_fmt, "center_node": center, "node_count": len(spec_nodes),
        "edge_count": len(spec_edges), "svg": rendered["svg"], "mermaid": rendered["mermaid"],
        "content": rendered["mermaid"] if eff_fmt in {"mmd", "mermaid"} else rendered["svg"],
    }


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
        return systematization_report(self.db)

    def auto_link_document_to_graph(self, doc_uid: str, *, dry_run: bool = True, min_score: float = 0.15, limit: int = 10) -> Dict[str, Any]:
        return auto_link_document_to_graph(self.db, doc_uid, dry_run=dry_run, min_score=min_score, limit=limit)

    def export_subgraph_diagram(self, *, center_node: str = "", limit: int = 30, fmt: str = "svg", theme: str = "paper") -> Dict[str, Any]:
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
            return {"ok": True, "found": False, "hops": -1, "nodes": [], "edges": [], "message": "Hai nút chưa có đường liên kết trong đồ thị."}
        path_nodes, path_edges, cur = [dst], [], dst
        while cur != src:
            p_node, p_edge = prev[cur]
            path_edges.append(p_edge)
            path_nodes.append(p_node)
            cur = p_node
        path_nodes.reverse()
        path_edges.reverse()
        return {"ok": True, "found": True, "hops": len(path_edges), "nodes": [node_map[cid] for cid in path_nodes], "edges": path_edges}
