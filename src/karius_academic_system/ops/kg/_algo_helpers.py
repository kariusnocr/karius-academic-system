"""Standalone Knowledge Graph systematization, auto-link & SVG/Mermaid subgraph helpers (`ops/kg/_algo_helpers.py`)."""

from __future__ import annotations

import json
from collections import defaultdict, deque
from typing import Any, Dict, List, Set, Tuple

from karius_academic_system.ai.rag import cosine_similarity, local_tfidf_embed
from karius_academic_system.core.utils import now_utc_iso
from karius_academic_system.ops.kg.parser import normalize_key
from karius_academic_system.ops.kg.weights import get_relation_weight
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


__all__ = [
    "_build_autolink_maps",
    "_load_autolink_signals",
    "auto_link_document_to_graph",
    "export_subgraph_diagram",
    "systematization_report",
]
