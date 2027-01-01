"""Second Brain Pro Engine — Live Transclusion, Inbox Triage, Unified GraphRAG v2 & Knowledge Steward (`ops/second_brain_pro.py`).

Dataview query engine (`run_dataview_query`, `toggle_note_task`, `DATAVIEW_PRESETS`) is modularized in
`ops/dataview_engine.py` and re-exported here for 100% backward compatibility.
"""

from __future__ import annotations

import json
import re
from collections import deque
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from karius_academic_system.ai.rag import cosine_similarity, hybrid_search, local_tfidf_embed
from karius_academic_system.core.utils import nfc
from karius_academic_system.ops.citations import format_apa7
from karius_academic_system.ops.dataview_engine import (
    _TASK_LINE_RE,
    _WHERE_EXPR_RE,
    DATAVIEW_PRESETS,
    _coerce_literal,
    _eval_where_clause,
    _get_row_field,
    _match_from_token,
    run_dataview_query,
    toggle_note_task,
)
from karius_academic_system.ops.graph_ppr import compute_personalized_pagerank, get_incremental_graph_cache
from karius_academic_system.ops.knowledge_graph import (
    VALID_NOTE_TYPES,
    KnowledgeGraphEngine,
    _mask_code_preserve_offsets,
    normalize_key,
    parse_yaml_frontmatter,
)
from karius_academic_system.store.academic_store import AcademicStore
from karius_academic_system.store.fts import tokenize_fts_query
from karius_academic_system.store.sqlite_store import StorageDB

_EMBED_RE = re.compile(r"!\[\[([^\]|#\r\n]+?)(?:#([^\]|\r\n]+))?(?:\|([^\]\r\n]+))?\]\]")


# ============================================================================
# 1. LIVE TRANSCLUSION (`![[Note]]`, `![[Note#Heading]]`, `![[Note#^block]]`)
# ============================================================================
def _extract_heading_section(body_md: str, heading_query: str) -> str:
    want = normalize_key(heading_query)
    lines = body_md.splitlines()
    start_idx, start_level = -1, 7
    for i, ln in enumerate(lines):
        m = re.match(r"^(#{1,6})\s+(.+?)\s*$", ln)
        if m:
            lvl = len(m.group(1))
            if start_idx == -1:
                if normalize_key(m.group(2)) == want or want in normalize_key(m.group(2)):
                    start_idx, start_level = i, lvl
            elif lvl <= start_level:
                return "\n".join(lines[start_idx:i]).strip()
    return "\n".join(lines[start_idx:]).strip() if start_idx != -1 else ""


def _extract_block_by_id(body_md: str, block_id: str) -> str:
    clean_id = block_id.lstrip("^").strip()
    if not clean_id:
        return ""
    for para in re.split(r"\n\s*\n", body_md):
        if re.search(rf"(?:^|\s)\^{re.escape(clean_id)}\s*$", para, re.MULTILINE):
            return re.sub(rf"\s*\^{re.escape(clean_id)}\s*$", "", para).strip()
    return ""


def _resolve_single_embed(
    eff_db: StorageDB,
    kg: KnowledgeGraphEngine,
    maps: Dict[str, Any],
    raw_expr: str,
    raw_target: str,
    subpath: str,
    max_depth: int,
    visited: Set[str],
) -> Dict[str, Any]:
    tkind, tid, label = kg.resolve_target(raw_target, maps=maps)
    visit_key = f"{tkind}:{tid}#{subpath}"
    if visit_key in visited:
        return {
            "raw": raw_expr, "target": raw_target, "subpath": subpath, "found": False,
            "kind": tkind, "id": tid, "title": label or raw_target,
            "excerpt": "(Phát hiện vòng lặp nhúng đệ quy — đã dừng an toàn.)",
        }

    if tkind == "note" and (note := kg.get_note(tid)):
        _, nbody = parse_yaml_frontmatter(str(note.get("body_md") or ""))
        if subpath.startswith("^"):
            excerpt = _extract_block_by_id(nbody, subpath) or nbody[:500]
        elif subpath:
            excerpt = _extract_heading_section(nbody, subpath) or nbody[:500]
        else:
            excerpt = nbody[:900]
        nested = (
            resolve_transclusions(excerpt, db=eff_db, max_depth=max_depth - 1, _visited=visited | {visit_key}).get("embeds", [])
            if (max_depth > 1 and _EMBED_RE.search(excerpt))
            else []
        )
        return {
            "raw": raw_expr, "target": raw_target, "subpath": subpath, "found": True,
            "kind": "note", "id": tid, "title": note["title"], "note_type": note.get("note_type", "permanent"),
            "excerpt": excerpt.strip(), "nested_count": len(nested),
        }

    if tkind == "doc":
        doc = eff_db.get_document(tid)
        chunks = eff_db.get_doc_chunks(tid, limit=2)
        excerpt = "\n\n".join(str(c.get("text_content") or "")[:450] for c in chunks).strip()
        if not excerpt and doc:
            excerpt = f"Tài liệu kho: `{doc.get('parent_path') or '/'}/{doc.get('name') or tid}` (trạng thái đọc: {doc.get('reading_status', 'unread')})."
        return {
            "raw": raw_expr, "target": raw_target, "subpath": subpath, "found": True,
            "kind": "doc", "id": tid, "title": (doc or {}).get("name") or label,
            "excerpt": excerpt, "nested_count": 0,
        }

    return {
        "raw": raw_expr, "target": raw_target, "subpath": subpath, "found": False,
        "kind": "unresolved", "id": tid, "title": raw_target,
        "excerpt": f"Chưa tồn tại ghi chú `[[{raw_target}]]`. Nhấn vào thẻ để tạo mới.",
    }


def resolve_transclusions(
    body_md: str,
    *,
    db: Optional[StorageDB] = None,
    max_depth: int = 2,
    _visited: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    """Phân giải tất cả khối nhúng `![[Note]]` / `![[Note#Heading]]` / `![[Note#^block]]` / `![[Doc]]` chống đệ quy vô hạn."""
    own_db = db is None
    eff_db = db or StorageDB()
    visited = set(_visited or set())
    try:
        kg = KnowledgeGraphEngine(eff_db)
        maps = kg._build_resolution_maps()
        _, clean_body = parse_yaml_frontmatter(body_md or "")
        masked = _mask_code_preserve_offsets(clean_body)

        embeds: List[Dict[str, Any]] = []
        seen_raw: Set[str] = set()
        for m in _EMBED_RE.finditer(masked):
            raw_expr = clean_body[m.start() : m.end()]
            if raw_expr in seen_raw:
                continue
            seen_raw.add(raw_expr)
            raw_target = nfc(clean_body[m.start(1) : m.end(1)]).strip()
            subpath = nfc(clean_body[m.start(2) : m.end(2)]).strip() if m.group(2) else ""
            embeds.append(_resolve_single_embed(eff_db, kg, maps, raw_expr, raw_target, subpath, max_depth, visited))
        return {"ok": True, "count": len(embeds), "embeds": embeds}
    finally:
        if own_db:
            eff_db.close()


# ============================================================================
# 2. INBOX TRIAGE (FLEETING -> PERMANENT ZETTELKASTEN)
# ============================================================================
def get_inbox_queue(*, db: Optional[StorageDB] = None, limit: int = 40) -> Dict[str, Any]:
    """Lấy hàng đợi các ghi chú nhanh (`fleeting`) & ghi chú cô lập cần xử lý kèm gợi ý MOC và liên kết."""
    own_db = db is None
    eff_db = db or StorageDB()
    try:
        kg = KnowledgeGraphEngine(eff_db)
        mocs = kg.list_notes(note_type="moc", limit=30)
        fleeting = kg.list_notes(note_type="fleeting", limit=limit)
        all_notes = kg.list_notes(limit=250)
        orphans = [n for n in all_notes if n.get("out_count", 0) == 0 and n.get("backlink_count", 0) == 0 and n.get("note_type") != "fleeting"]

        queue: List[Dict[str, Any]] = [
            {
                "note_id": n["note_id"], "title": n["title"], "note_type": n["note_type"],
                "reason": "Ghi chú nhanh (Inbox)" if n["note_type"] == "fleeting" else "Ghi chú cô lập (Orphan)",
                "tags": n.get("tags", []), "word_count": n.get("word_count", 0),
                "excerpt": str(n.get("body_md") or "")[:240],
                "suggestions": kg.suggest_links("note", n["note_id"], limit=3),
            }
            for n in [*fleeting, *orphans[: max(5, limit - len(fleeting))]]
        ]
        return {
            "ok": True,
            "fleeting_count": len(fleeting),
            "orphan_count": len(orphans),
            "available_mocs": [{"note_id": m["note_id"], "title": m["title"]} for m in mocs],
            "items": queue[:limit],
        }
    finally:
        if own_db:
            eff_db.close()


def promote_fleeting_note(
    note_id: str,
    *,
    target_type: str = "permanent",
    new_title: str = "",
    moc_title: str = "",
    extra_links: Optional[Sequence[str]] = None,
    tags: Optional[Sequence[str]] = None,
    folder_path: str = "Zettelkasten",
    db: Optional[StorageDB] = None,
) -> Dict[str, Any]:
    """Chuyển hóa 1 ghi chú nhanh (Fleeting/Orphan) thành Ghi chú Vĩnh viễn/Khái niệm và nối ngay vào MOC."""
    own_db = db is None
    eff_db = db or StorageDB()
    try:
        kg = KnowledgeGraphEngine(eff_db)
        cur = kg.get_note(note_id)
        if not cur:
            return {"ok": False, "error": f"Không tìm thấy ghi chú `{note_id}`."}
        nt = target_type.strip().lower() if target_type.strip().lower() in VALID_NOTE_TYPES else "permanent"
        body = str(cur.get("body_md") or "").strip()
        add_lines: List[str] = []
        if moc_title.strip() and f"[[{moc_title.strip()}]]" not in body:
            add_lines.append(f"- part_of:: [[{moc_title.strip()}]]")
        for lk in extra_links or []:
            clean_lk = nfc(str(lk)).strip()
            if clean_lk and f"[[{clean_lk}]]" not in body:
                add_lines.append(f"- related:: [[{clean_lk}]]")
        if add_lines:
            body = body + "\n\n## Liên kết Mạng Tri Thức\n" + "\n".join(add_lines) + "\n"

        cur_tags = [t for t in (cur.get("tags") or []) if t != "second-brain/inbox"]
        merged_tags = list(dict.fromkeys([*cur_tags, *(tags or [])]))
        title_final = nfc(new_title).strip() or str(cur["title"])
        if title_final != cur["title"]:
            kg.rename_note(str(cur["note_id"]), title_final)
        updated = kg.upsert_note(
            title_final, body,
            doc_uid_or_item_id=str(cur.get("doc_uid") or ""),
            note_type=nt, tags=merged_tags, folder_path=folder_path, note_id=str(cur["note_id"]),
        )
        return {"ok": True, "promoted_to": nt, "note": updated}
    finally:
        if own_db:
            eff_db.close()


# ============================================================================
# 3. UNIFIED GRAPHRAG v2 (SQLite FTS5 bm25 + chunk_vectors_v2 + Edge-Typed PPR)
# ============================================================================
def _retrieve_top_notes_bm25(eff_db: StorageDB, query: str, limit: int) -> Tuple[List[Dict[str, Any]], bool]:
    """Retrieve and rank Second Brain notes via SQLite FTS5 `bm25(notes_fts)` without full-table TF-IDF recomputation."""
    toks = tokenize_fts_query(query, max_tokens=10)
    pool_cap = max(limit * 4, 24)
    used_bm25 = False
    rows: List[Any] = []

    with eff_db._lock:
        if eff_db.has_notes_fts and toks:
            expr = " OR ".join(f'"{t}"*' for t in toks[:10])
            try:
                rows = eff_db._conn.execute(
                    "SELECT n.note_id, n.title, n.note_type, n.tags_json, n.aliases_json, n.body_md, n.doc_uid, "
                    "bm25(notes_fts) AS bm25_score "
                    "FROM notes_fts f JOIN notes n ON n.note_id = f.note_id "
                    "WHERE notes_fts MATCH ? ORDER BY bm25_score ASC LIMIT ?",
                    (expr, pool_cap),
                ).fetchall()
                used_bm25 = bool(rows)
            except Exception:
                rows = []
        if not rows and toks:
            conds = " OR ".join("(LOWER(n.title) LIKE ? OR LOWER(n.body_md) LIKE ?)" for _ in toks[:5])
            params: List[Any] = []
            for t in toks[:5]:
                params.extend([f"%{t}%", f"%{t}%"])
            rows = eff_db._conn.execute(
                f"SELECT n.note_id, n.title, n.note_type, n.tags_json, n.aliases_json, n.body_md, n.doc_uid, 0.0 AS bm25_score "
                f"FROM notes n WHERE ({conds}) ORDER BY n.updated_at DESC LIMIT ?",
                [*params, pool_cap],
            ).fetchall()

    if not rows:
        return [], used_bm25

    q_vec = local_tfidf_embed(query)
    scored: List[Tuple[float, Dict[str, Any]]] = []
    for rank, r in enumerate(rows, start=1):
        try:
            tags = json.loads(r["tags_json"] or "[]")
            aliases = json.loads(r["aliases_json"] or "[]")
        except Exception:
            tags, aliases = [], []
        bm25_raw = float(r["bm25_score"] or 0.0)
        bm25_norm = (1.0 / (1.0 + max(0.0, 1.0 + bm25_raw))) if used_bm25 else (0.25 / rank)
        txt = f"{r['title']} {' '.join(aliases)} {' '.join(tags)} {str(r['body_md'] or '')[:1600]}"
        sim = cosine_similarity(q_vec, local_tfidf_embed(txt))
        score = round(0.55 * bm25_norm + 0.45 * sim + (0.20 if used_bm25 else 0.0), 4)
        scored.append((score, {"note_id": str(r["note_id"]), "canonical_id": f"note:{r['note_id']}", "title": str(r["title"]), "note_type": str(r["note_type"] or "permanent"), "tags": tags if isinstance(tags, list) else [], "score": score, "bm25_score": round(bm25_raw, 4), "snippet": str(r["body_md"] or "").strip()[:340]}))
    scored.sort(key=lambda x: -x[0])
    return [item for _, item in scored[:limit]], used_bm25


def _score_ppr_edges(
    adj: Dict[str, Any], node_map: Dict[str, Dict[str, Any]],
    selected_nodes: Set[str], ppr_scores: Dict[str, float], walk_nodes: Sequence[str],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    scored_edges: List[Tuple[float, Dict[str, Any]]] = []
    contradictions: List[Dict[str, Any]] = []
    seen_edge_ids: Set[str] = set()
    for u in walk_nodes:
        for nb, edge in adj.get(u, ()):
            if nb not in selected_nodes or str(edge["id"]) in seen_edge_ids:
                continue
            seen_edge_ids.add(str(edge["id"]))
            e_info = {
                "source_label": node_map.get(edge["source"], {}).get("label", edge["source"]),
                "target_label": node_map.get(edge["target"], {}).get("label", edge["target"]),
                "relation": edge["relation"], "context_snippet": edge.get("context_snippet", ""),
                "weight": float(edge.get("weight") or 1.0),
            }
            scored_edges.append((e_info["weight"] + ppr_scores.get(u, 0.25) + ppr_scores.get(nb, 0.25), e_info))
            if edge["relation"] == "contradicts":
                contradictions.append(e_info)
    scored_edges.sort(key=lambda item: item[0], reverse=True)
    return [item[1] for item in scored_edges], contradictions


def _expand_graph_ppr(
    eff_db: StorageDB, top_notes: Sequence[Dict[str, Any]], doc_hits: Sequence[Dict[str, Any]], max_hops: int,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    snap = get_incremental_graph_cache(eff_db)
    node_map, adj = dict(snap.node_map), snap.adj
    seeds: List[str] = []
    for tn in top_notes:
        cid = str(tn["canonical_id"])
        node_map.setdefault(cid, {"id": cid, "kind": "note", "raw_id": str(tn["note_id"]), "label": str(tn["title"]), "note_type": str(tn.get("note_type", "permanent")), "tags": list(tn.get("tags") or [])})
        if cid not in seeds:
            seeds.append(cid)
    seeds.extend(f"doc:{duid}" for dh in doc_hits if (duid := str(dh.get("doc_uid") or "")) and f"doc:{duid}" in node_map and f"doc:{duid}" not in seeds)

    hop_dist: Dict[str, int] = {s: 0 for s in seeds}
    dq: deque[str] = deque(seeds)
    while dq:
        cur = dq.popleft()
        if hop_dist[cur] < max_hops:
            for nb, _ in adj.get(cur, ()):
                if nb not in hop_dist:
                    hop_dist[nb] = hop_dist[cur] + 1
                    dq.append(nb)

    ppr_scores = compute_personalized_pagerank(adj, seeds, max_hops=max_hops, top_k=24)
    selected_nodes: Set[str] = set(seeds) | set(ppr_scores)
    expanded_nodes = [{**node_map[nid], "hop": hop_dist.get(nid, 1), "ppr_score": sc_v} for nid, sc_v in ppr_scores.items() if nid in node_map]
    edges, contradictions = _score_ppr_edges(adj, node_map, selected_nodes, ppr_scores, [*seeds, *(nd["id"] for nd in expanded_nodes)])
    return expanded_nodes, edges, contradictions


def _format_graphrag_markdown(
    q: str,
    max_hops: int,
    citations: Sequence[Dict[str, Any]],
    reasoning_edges: Sequence[Dict[str, Any]],
    contradictions: Sequence[Dict[str, Any]],
) -> str:
    md_lines = [f"### Tổng hợp GraphRAG cho: *{q}*\n"]
    if citations:
        md_lines.append(f"**Nguồn tri thức trực tiếp ({len(citations)}):**")
        md_lines.extend(f"- **[{c['index']}] {c['label']}**: {c['snippet'][:220]}" for c in citations[:8])
        md_lines.append("")
    if reasoning_edges:
        md_lines.append(f"**Chuỗi suy luận trên Mạng Tri Thức ({len(reasoning_edges)} liên kết mở rộng {max_hops}-hop PPR):**")
        md_lines.extend(f"- **{re_item['source_label']}** —`{re_item['relation']}`-> **{re_item['target_label']}**" for re_item in reasoning_edges[:10])
        md_lines.append("")
    if contradictions:
        md_lines.append(f"**Cảnh báo Quan điểm đối lập (`contradicts` · {len(contradictions)}):**")
        md_lines.extend(f"- [!] **{ct['source_label']}** phản biện **{ct['target_label']}**" for ct in contradictions[:5])
        md_lines.append("")
    if not citations and not reasoning_edges:
        md_lines.append("_Chưa tìm thấy ghi chú hoặc tài liệu khớp trong kho. Hãy tạo thêm ghi chú hoặc chạy `kas quet`._")
    return "\n".join(md_lines).strip()


def graph_rag_retrieve(
    query: str,
    *,
    limit: int = 6,
    hops: int = 2,
    branch: Optional[str] = None,
    db: Optional[StorageDB] = None,
) -> Dict[str, Any]:
    """Truy xuất GraphRAG v2: Hybrid RAG (`chunk_vectors_v2` + FTS5) + SQLite `bm25(notes_fts)` + Edge-Typed PPR."""
    q = nfc(query or "").strip()
    if not q:
        return {"ok": False, "error": "Thiếu câu hỏi truy vấn `query`."}

    own_db = db is None
    eff_db = db or StorageDB()
    try:
        lim = max(1, min(20, int(limit)))
        max_hops = max(1, min(3, int(hops)))

        active_space = eff_db.get_active_embedding_space()
        active_space_id = str(active_space["space_id"]) if (active_space and active_space.get("space_id")) else None
        doc_hits: List[Dict[str, Any]] = []
        try:
            hr = hybrid_search(q, limit=lim, branch=branch, space_id=active_space_id, db=eff_db)
            doc_hits = hr.get("results") or []
        except Exception:
            doc_hits = []

        top_notes, used_notes_bm25 = _retrieve_top_notes_bm25(eff_db, q, lim)
        expanded_nodes, reasoning_edges, contradictions = _expand_graph_ppr(eff_db, top_notes, doc_hits, max_hops)

        citations: List[Dict[str, Any]] = [
            {"index": idx, "kind": "note", "id": n["note_id"], "label": f"[[{n['title']}]] ({n['note_type']})", "snippet": n["snippet"]}
            for idx, n in enumerate(top_notes, start=1)
        ]
        for dh in doc_hits:
            citations.append(
                {
                    "index": len(citations) + 1, "kind": "doc",
                    "id": dh.get("doc_uid") or dh.get("item_id", ""), "item_id": dh.get("item_id", ""),
                    "label": dh.get("citation_label") or dh.get("name", ""),
                    "parent_path": dh.get("parent_path", ""), "snippet": dh.get("snippet", ""),
                }
            )

        return {
            "ok": True, "query": q, "hops": max_hops, "ranking_algorithm": "edge_typed_ppr",
            "notes_retrieval": "sqlite_fts5_bm25" if used_notes_bm25 else "sqlite_like_fallback",
            "note_hits": top_notes, "doc_hits": doc_hits, "expanded_nodes": expanded_nodes[:20],
            "reasoning_edges": reasoning_edges[:20], "contradictions": contradictions,
            "citations": citations, "synthesis_markdown": _format_graphrag_markdown(q, max_hops, citations, reasoning_edges, contradictions),
        }
    finally:
        if own_db:
            eff_db.close()


# ============================================================================
# 4. AUTO-SYNTHESIZE LITERATURE NOTE & KNOWLEDGE GAP AUDITOR
# ============================================================================
def _format_literature_sections(anns: Sequence[Dict[str, Any]], chunks: Sequence[Dict[str, Any]], suggs: Sequence[Dict[str, Any]]) -> List[str]:
    lines: List[str] = []
    if anns:
        lines.append(f"## Highlight & Ghi chú lề ({len(anns)})")
        for a in anns:
            loc = a.get("locator") or "chunk:0"
            if a.get("quote_text"):
                lines.extend([f"> [!quote] `{loc}`", f"> {str(a['quote_text']).strip()}"])
            if a.get("note_md"):
                lines.append(f"- **Nhận xét:** {str(a['note_md']).strip()}")
            lines.append("")
    elif chunks:
        lines.append("## Ý chính trích xuất tự động")
        for ch in chunks[:4]:
            hd = f"**{ch['heading']}:** " if ch.get("heading") else ""
            lines.append(f"- {hd}{str(ch.get('text_content') or '').strip()[:240]}")
        lines.append("")
    if suggs:
        lines.append("## Liên kết đề xuất trong Mạng Tri Thức")
        lines.extend(f"- related:: {s['insert_text']} *(tương đồng {s['percent']}%)*" for s in suggs)
        lines.append("")
    return lines


def synthesize_literature_note(doc_uid_or_item_id: str, *, save: bool = True, db: Optional[StorageDB] = None) -> Dict[str, Any]:
    """Tự động tổng hợp Literature Note chuẩn Obsidian từ Trích dẫn, Highlight, đoạn văn bản & gợi ý `[[Wikilinks]]`."""
    own_db, eff_db = db is None, db or StorageDB()
    try:
        astore, kg = AcademicStore(eff_db), KnowledgeGraphEngine(eff_db)
        doc = eff_db.get_document(doc_uid_or_item_id)
        if not doc:
            return {"ok": False, "error": f"Không tìm thấy tài liệu `{doc_uid_or_item_id}`."}
        uid = str(doc.get("doc_uid") or "") or astore.resolve_doc_uid(doc_uid_or_item_id)
        name = str(doc.get("name") or uid)
        stem, anns, chunks = Path(name).stem or name, eff_db.list_annotations(uid), eff_db.get_doc_chunks(uid, limit=6)
        cit, doc_tags, suggs = astore.get_citation(uid), [t["name"] for t in astore.get_document_tags(uid)], kg.suggest_links("doc", uid, limit=5)

        title = f"Literature — {cit['title'][:90]}" if (cit and cit.get("title")) else f"Literature — {stem}"
        all_tags = list(dict.fromkeys(["hoc-thuat/literature", *doc_tags]))
        fm = ["---", "type: literature", f'doc_uid: "{uid}"', f"tags: [{', '.join(all_tags)}]"]
        if cit and cit.get("cite_key"):
            fm.append(f'cite_key: "{cit["cite_key"]}"')
        if cit and cit.get("year"):
            fm.append(f"year: {cit['year']}")
        fm.append("---\n")

        lines = ["\n".join(fm), f"## Tổng hợp Tài liệu: {name}", f"- **Tài liệu gốc:** references:: [[{stem}]] (`{doc.get('parent_path') or '/'}`)"]
        if cit:
            lines.append(f"- **Trích dẫn APA 7:** {format_apa7(cit)}")
        lines.extend(["", *_format_literature_sections(anns, chunks, suggs)])

        body_md = "\n".join(lines).strip() + "\n"
        if not save:
            return {"ok": True, "saved": False, "title": title, "body_md": body_md, "doc_uid": uid}
        note = kg.upsert_note(title, body_md, doc_uid_or_item_id=uid, note_type="literature", tags=all_tags, folder_path="Literature")
        return {"ok": True, "saved": True, "doc_uid": uid, "note": note, "annotation_count": len(anns), "suggested_links": len(suggs)}
    finally:
        if own_db:
            eff_db.close()


def detect_knowledge_gaps(*, db: Optional[StorageDB] = None) -> Dict[str, Any]:
    """Kiểm toán toàn diện lỗ hổng tri thức Second Brain: Mâu thuẫn, Cầu nối thiếu, Chủ đề mờ & Inbox tồn đọng."""
    own_db = db is None
    eff_db = db or StorageDB()
    try:
        kg = KnowledgeGraphEngine(eff_db)
        ana = kg.analyze_graph()
        g = kg.build_graph(include_docs=True, include_notes=True, include_unresolved=True, include_semantic=True, max_nodes=300)
        node_map = {n["id"]: n for n in g["nodes"]}
        contradictions = [
            {
                "source_id": e["source"], "source_label": node_map.get(e["source"], {}).get("label", e["source"]),
                "target_id": e["target"], "target_label": node_map.get(e["target"], {}).get("label", e["target"]),
                "context_snippet": e.get("context_snippet", ""),
            }
            for e in g["edges"]
            if e.get("relation") == "contradicts"
        ]
        missing_bridges = sorted(
            [
                {
                    "source_id": e["source"], "source_label": node_map.get(e["source"], {}).get("label", e["source"]),
                    "target_id": e["target"], "target_label": node_map.get(e["target"], {}).get("label", e["target"]),
                    "similarity_percent": round(float(e.get("weight") or 0.0) * 100),
                }
                for e in g["edges"]
                if e.get("is_semantic")
            ],
            key=lambda x: -int(x["similarity_percent"]),
        )[:12]

        high_demand_ghosts = [gt for gt in (ana.get("ghost_topics") or []) if int(gt.get("mentions") or 0) >= 1][:10]
        inbox = get_inbox_queue(db=eff_db, limit=15)
        return {
            "ok": True,
            "health_score": ana.get("health_score", 0),
            "contradictions": contradictions,
            "missing_bridges": missing_bridges,
            "high_demand_ghosts": high_demand_ghosts,
            "inbox_backlog": inbox["fleeting_count"],
            "orphan_count": ana["summary"]["orphan_count"],
            "due_flashcards": 0,
            "summary": {
                "contradictions": len(contradictions),
                "missing_bridges": len(missing_bridges),
                "ghost_topics": len(high_demand_ghosts),
                "inbox_backlog": inbox["fleeting_count"],
                "due_flashcards": 0,
            },
        }
    finally:
        if own_db:
            eff_db.close()


__all__ = [
    "DATAVIEW_PRESETS", "_EMBED_RE", "_TASK_LINE_RE", "_WHERE_EXPR_RE",
    "_coerce_literal", "_eval_where_clause", "_get_row_field", "_match_from_token",
    "detect_knowledge_gaps", "get_inbox_queue", "graph_rag_retrieve",
    "promote_fleeting_note", "resolve_transclusions", "run_dataview_query",
    "synthesize_literature_note", "toggle_note_task",
]
