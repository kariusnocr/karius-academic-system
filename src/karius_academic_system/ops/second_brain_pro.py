"""Second Brain Pro Engine — KAS Dataview, Live Transclusion, Inbox Triage, GraphRAG & Knowledge Steward (KAS v2.7.0).

Gồm 5 phân hệ lõi chạy 100% ngoại tuyến bằng Python stdlib trên SQLite Schema v7:
1. **KAS Dataview (`run_dataview_query`)**: Truy vấn động chuẩn Obsidian (`TABLE` / `LIST` / `TASK`, `FROM`, `WHERE`, `SORT`, `LIMIT`)
   trên cả Ghi chú Second Brain (YAML properties, backlinks, tags, word_count) và Tài liệu kho (`FROM DOCS`).
2. **Live Transclusion (`resolve_transclusions`)**: Phân giải thực `![[Note]]`, `![[Note#Heading]]`, `![[Note#^block]]`
   và `![[Document]]` kèm bảo vệ chống vòng lặp đệ quy.
3. **Inbox Triage (`get_inbox_queue` / `promote_fleeting_note`)**: Hàng đợi chuyển hóa Ghi chú nhanh (Fleeting) thành Ghi chú Vĩnh viễn
   và tự động nối vào MOC / mạng tri thức.
4. **GraphRAG (`graph_rag_retrieve`)**: Kết hợp Hybrid RAG (`doc_chunks`) + FTS5/TF-IDF Ghi chú + duyệt lân cận 2-hop trên `knowledge_links`
   để suy luận xuyên suốt cả tài liệu gốc lẫn chuỗi khái niệm liên kết.
5. **Knowledge Steward (`synthesize_literature_note` / `detect_knowledge_gaps`)**: Tự tổng hợp Literature Note từ Highlight + Trích dẫn
   và kiểm toán lỗ hổng tri thức (mâu thuẫn `contradicts`, cầu nối ngữ nghĩa chưa nối, chủ đề mờ, Inbox tồn đọng & thẻ FSRS quá hạn).
"""

from __future__ import annotations

import re
from collections import defaultdict, deque
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from karius_academic_system.ai.rag import cosine_similarity, hybrid_search, local_tfidf_embed
from karius_academic_system.core.utils import nfc
from karius_academic_system.ops.citations import format_apa7
from karius_academic_system.ops.knowledge_graph import (
    VALID_NOTE_TYPES,
    KnowledgeGraphEngine,
    _mask_code_preserve_offsets,
    normalize_key,
    normalize_tag_name,
    parse_yaml_frontmatter,
)
from karius_academic_system.ops.spaced_repetition import SpacedRepetitionEngine
from karius_academic_system.store.academic_store import AcademicStore
from karius_academic_system.store.sqlite_store import StorageDB

_EMBED_RE = re.compile(r"!\[\[([^\]|#\r\n]+?)(?:#([^\]|\r\n]+))?(?:\|([^\]\r\n]+))?\]\]")
_TASK_LINE_RE = re.compile(r"^(\s*[-*]\s+)\[([ xX])\]\s+(.+?)\s*$")
_WHERE_EXPR_RE = re.compile(
    r"^(?P<field>[A-Za-z0-9_.\-]+)\s*(?P<op>>=|<=|!=|=|>|<|contains|not_contains)\s*(?P<val>.+)$",
    re.IGNORECASE,
)

DATAVIEW_PRESETS: List[Dict[str, str]] = [
    {
        "id": "dv_top_connected",
        "name": "Ghi chú liên kết mạnh nhất",
        "query": "TABLE note_type, tags, backlinks, out_links, word_count\nWHERE backlinks >= 1\nSORT backlinks DESC\nLIMIT 25",
    },
    {
        "id": "dv_mocs",
        "name": "Tất cả Bản đồ Tri thức (MOC)",
        "query": "TABLE tags, out_links, backlinks, updated_at\nFROM TYPE:moc\nSORT out_links DESC\nLIMIT 30",
    },
    {
        "id": "dv_tasks",
        "name": "Mọi việc cần làm (TASK chưa xong)",
        "query": "TASK\nWHERE done = false\nLIMIT 60",
    },
    {
        "id": "dv_inbox",
        "name": "Ghi chú Nhanh chờ xử lý (Inbox)",
        "query": "TABLE tags, word_count, updated_at\nFROM TYPE:fleeting\nSORT updated_at DESC\nLIMIT 40",
    },
    {
        "id": "dv_docs_reading",
        "name": "Tài liệu kho (DOCS)",
        "query": "TABLE reading_status, tags, parent_path, cite_key\nFROM DOCS\nSORT reading_status ASC\nLIMIT 40",
    },
]


# ============================================================================
# 1. KAS DATAVIEW QUERY ENGINE (TABLE / LIST / TASK)
# ============================================================================
def _coerce_literal(raw: str) -> Any:
    s = raw.strip()
    if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
        return s[1:-1]
    low = s.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    try:
        if re.match(r"^-?\d+$", s):
            return int(s)
        if re.match(r"^-?\d+\.\d+$", s):
            return float(s)
    except ValueError:
        pass
    return s


def _get_row_field(row: Dict[str, Any], field: str) -> Any:
    f = field.strip().lower()
    alias_map = {
        "type": "note_type",
        "file.name": "title",
        "name": "title",
        "file.folder": "folder_path",
        "file.tags": "tags",
        "backlink": "backlinks",
        "outlinks": "out_links",
        "words": "word_count",
        "pinned": "is_pinned",
        "starred": "is_starred",
    }
    key = alias_map.get(f, f)
    if key in row:
        return row[key]
    props = row.get("properties")
    if isinstance(props, dict):
        if key in props:
            return props[key]
        if f in props:
            return props[f]
    return ""


def _eval_where_clause(row: Dict[str, Any], clause: str) -> bool:
    c = clause.strip()
    if not c:
        return True
    m = _WHERE_EXPR_RE.match(c)
    if not m:
        # Cho phép kiểm tra boolean trực tiếp (vd: `WHERE is_pinned`)
        return bool(_get_row_field(row, c))
    field = m.group("field")
    op = m.group("op").lower()
    rhs = _coerce_literal(m.group("val"))
    lhs = _get_row_field(row, field)

    if op == "contains":
        r_norm = normalize_key(str(rhs))
        if isinstance(lhs, list):
            return any(r_norm in normalize_key(str(x)) for x in lhs)
        return r_norm in normalize_key(str(lhs))
    if op == "not_contains":
        r_norm = normalize_key(str(rhs))
        if isinstance(lhs, list):
            return not any(r_norm in normalize_key(str(x)) for x in lhs)
        return r_norm not in normalize_key(str(lhs))

    # So sánh số học nếu có thể
    if isinstance(rhs, (int, float)) and not isinstance(rhs, bool):
        try:
            lnum = float(len(lhs) if isinstance(lhs, list) else (lhs or 0))
            rnum = float(rhs)
            if op == "=":
                return lnum == rnum
            if op == "!=":
                return lnum != rnum
            if op == ">":
                return lnum > rnum
            if op == ">=":
                return lnum >= rnum
            if op == "<":
                return lnum < rnum
            if op == "<=":
                return lnum <= rnum
        except (TypeError, ValueError):
            return False

    if isinstance(rhs, bool):
        lbool = bool(lhs) if isinstance(lhs, bool) else str(lhs).strip().lower() in {"1", "true", "yes"}
        return (lbool == rhs) if op == "=" else (lbool != rhs)

    l_str = normalize_key(str(lhs))
    r_str = normalize_key(str(rhs))
    if op == "=":
        return l_str == r_str
    if op == "!=":
        return l_str != r_str
    if op == ">":
        return l_str > r_str
    if op == ">=":
        return l_str >= r_str
    if op == "<":
        return l_str < r_str
    if op == "<=":
        return l_str <= r_str
    return False


def _match_from_token(row: Dict[str, Any], token: str) -> bool:
    t = token.strip()
    if not t:
        return True
    if t.startswith("#"):
        tn = normalize_key(normalize_tag_name(t))
        tags = row.get("tags") or []
        return any(normalize_key(str(x)) == tn or normalize_key(str(x)).startswith(tn + "/") for x in tags)
    if t.upper().startswith("TYPE:"):
        want = t.split(":", 1)[1].strip().lower()
        return str(row.get("note_type") or "").lower() == want
    if (t.startswith('"') and t.endswith('"')) or (t.startswith("'") and t.endswith("'")):
        folder = normalize_key(t[1:-1].strip("/"))
        fp = normalize_key(str(row.get("folder_path") or row.get("parent_path") or ""))
        return fp == folder or fp.startswith(folder + "/") or folder in fp
    return normalize_key(t) in normalize_key(str(row.get("title") or ""))


def run_dataview_query(query_str: str, *, db: Optional[StorageDB] = None) -> Dict[str, Any]:
    """Thực thi truy vấn kiểu Obsidian Dataview (`TABLE` / `LIST` / `TASK`, `FROM`, `WHERE`, `SORT`, `LIMIT`)."""
    raw = nfc(query_str or "").strip()
    if not raw:
        return {"ok": False, "error": "Truy vấn Dataview không được để trống."}

    lines = [ln.strip() for ln in raw.splitlines() if ln.strip() and not ln.strip().startswith("//")]
    if not lines:
        return {"ok": False, "error": "Truy vấn Dataview không hợp lệ."}

    first = lines[0]
    m_head = re.match(r"^(TABLE|LIST|TASK)\b(.*)$", first, re.IGNORECASE)
    if not m_head:
        return {"ok": False, "error": "Dòng đầu phải bắt đầu bằng `TABLE`, `LIST` hoặc `TASK`."}

    mode = m_head.group(1).upper()
    cols_raw = m_head.group(2).strip()
    columns = [c.strip() for c in cols_raw.split(",") if c.strip()] if (mode == "TABLE" and cols_raw) else ["note_type", "tags", "backlinks", "word_count"]

    from_tokens: List[str] = []
    source_docs = False
    where_clauses: List[str] = []
    sort_field = "updated_at"
    sort_desc = True
    limit = 60

    for ln in lines[1:]:
        up = ln.upper()
        if up.startswith("FROM "):
            expr = ln[5:].strip()
            for tok in re.split(r"\s+OR\s+", expr, flags=re.IGNORECASE):
                tk = tok.strip()
                if tk.upper() in {"DOCS", "DOCUMENTS", "FILES"}:
                    source_docs = True
                elif tk:
                    from_tokens.append(tk)
        elif up.startswith("WHERE "):
            expr = ln[6:].strip()
            for sub in re.split(r"\s+AND\s+", expr, flags=re.IGNORECASE):
                if sub.strip():
                    where_clauses.append(sub.strip())
        elif up.startswith("SORT "):
            parts = ln[5:].strip().split()
            if parts:
                sort_field = parts[0]
                sort_desc = len(parts) < 2 or parts[1].upper() != "ASC"
        elif up.startswith("LIMIT "):
            try:
                limit = max(1, min(500, int(ln[6:].strip())))
            except ValueError:
                pass

    own_db = db is None
    eff_db = db or StorageDB()
    try:
        kg = KnowledgeGraphEngine(eff_db)
        astore = AcademicStore(eff_db)

        # Chế độ TASK: trích toàn bộ checkbox `- [ ]` / `- [x]` xuyên mọi ghi chú
        if mode == "TASK":
            all_notes = kg.list_notes(limit=500)
            tasks: List[Dict[str, Any]] = []
            for n in all_notes:
                if from_tokens and not any(_match_from_token(n, tok) for tok in from_tokens):
                    continue
                body = str(n.get("body_md") or "")
                for line_idx, raw_ln in enumerate(body.splitlines(), start=1):
                    tm = _TASK_LINE_RE.match(raw_ln)
                    if not tm:
                        continue
                    done = tm.group(2).lower() == "x"
                    trow = {
                        "note_id": n["note_id"],
                        "title": n["title"],
                        "note_type": n["note_type"],
                        "tags": n.get("tags", []),
                        "folder_path": n.get("folder_path", ""),
                        "line_no": line_idx,
                        "done": done,
                        "text": tm.group(3).strip(),
                        "updated_at": n.get("updated_at", ""),
                        "properties": n.get("properties", {}),
                    }
                    if all(_eval_where_clause(trow, wc) for wc in where_clauses):
                        tasks.append(trow)
            tasks.sort(key=lambda r: (bool(r["done"]), str(r.get("updated_at") or "")), reverse=False)
            return {
                "ok": True,
                "mode": "TASK",
                "columns": ["done", "text", "title", "line_no"],
                "total": len(tasks),
                "rows": tasks[:limit],
            }

        # Nạp tập ứng viên (Tài liệu kho hoặc Ghi chú Second Brain)
        candidates: List[Dict[str, Any]] = []
        if source_docs:
            bases = astore.bases_view(mode="table", limit=500)
            for it in bases.get("items") or []:
                candidates.append(
                    {
                        "kind": "doc",
                        "id": it.get("doc_uid") or it.get("item_id"),
                        "item_id": it.get("item_id"),
                        "title": it.get("name") or "",
                        "note_type": "document",
                        "parent_path": it.get("parent_path") or "",
                        "folder_path": it.get("parent_path") or "",
                        "tags": it.get("tags") or [],
                        "reading_status": it.get("reading_status") or "unread",
                        "reading_progress": float(it.get("reading_progress") or 0.0),
                        "is_starred": bool(it.get("is_starred")),
                        "cite_key": it.get("cite_key") or "",
                        "cite_year": int(it.get("cite_year") or 0),
                        "backlinks": 0,
                        "out_links": 0,
                        "word_count": 0,
                        "updated_at": it.get("modified_time") or "",
                        "properties": {},
                    }
                )
        else:
            for n in kg.list_notes(limit=500):
                candidates.append(
                    {
                        "kind": "note",
                        "id": n["note_id"],
                        "note_id": n["note_id"],
                        "title": n["title"],
                        "note_type": n.get("note_type") or "permanent",
                        "tags": n.get("tags") or [],
                        "aliases": n.get("aliases") or [],
                        "folder_path": n.get("folder_path") or "",
                        "backlinks": int(n.get("backlink_count") or 0),
                        "out_links": int(n.get("out_count") or 0),
                        "word_count": int(n.get("word_count") or 0),
                        "is_pinned": bool(n.get("is_pinned")),
                        "daily_date": n.get("daily_date") or "",
                        "updated_at": n.get("updated_at") or "",
                        "properties": n.get("properties") or {},
                    }
                )

        filtered = [
            r
            for r in candidates
            if (not from_tokens or any(_match_from_token(r, tok) for tok in from_tokens))
            and all(_eval_where_clause(r, wc) for wc in where_clauses)
        ]

        def _sort_key(r: Dict[str, Any]) -> Tuple[int, Any]:
            val = _get_row_field(r, sort_field)
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                return (0, float(val))
            if isinstance(val, list):
                return (0, len(val))
            return (1, normalize_key(str(val)))

        filtered.sort(key=_sort_key, reverse=sort_desc)
        sliced = filtered[:limit]
        projected = []
        for r in sliced:
            item = {"kind": r["kind"], "id": r["id"], "title": r["title"], "fields": {c: _get_row_field(r, c) for c in columns}}
            projected.append(item)
        return {
            "ok": True,
            "mode": mode,
            "columns": columns if mode == "TABLE" else ["title"],
            "total": len(filtered),
            "rows": projected,
        }
    finally:
        if own_db:
            eff_db.close()


def toggle_note_task(note_id: str, line_no: int, *, db: Optional[StorageDB] = None) -> Dict[str, Any]:
    """Đánh dấu hoàn thành/chưa hoàn thành 1 dòng `- [ ]` ↔ `- [x]` ngay trong Markdown của ghi chú."""
    own_db = db is None
    eff_db = db or StorageDB()
    try:
        kg = KnowledgeGraphEngine(eff_db)
        note = kg.get_note(note_id)
        if not note:
            return {"ok": False, "error": f"Không tìm thấy ghi chú `{note_id}`."}
        lines = str(note.get("body_md") or "").splitlines()
        idx = int(line_no) - 1
        if idx < 0 or idx >= len(lines):
            return {"ok": False, "error": f"Dòng `{line_no}` nằm ngoài phạm vi ghi chú."}
        tm = _TASK_LINE_RE.match(lines[idx])
        if not tm:
            return {"ok": False, "error": f"Dòng `{line_no}` không phải là checkbox `- [ ]` / `- [x]`."}
        new_done = tm.group(2).lower() != "x"
        lines[idx] = f"{tm.group(1)}[{'x' if new_done else ' '}] {tm.group(3)}"
        updated = kg.upsert_note(
            str(note["title"]),
            "\n".join(lines),
            doc_uid_or_item_id=str(note.get("doc_uid") or ""),
            note_type=str(note.get("note_type") or ""),
            note_id=str(note["note_id"]),
        )
        return {"ok": True, "note_id": note["note_id"], "line_no": line_no, "done": new_done, "note": updated}
    finally:
        if own_db:
            eff_db.close()


# ============================================================================
# 2. LIVE TRANSCLUSION (`![[Note]]`, `![[Note#Heading]]`, `![[Note#^block]]`)
# ============================================================================
def _extract_heading_section(body_md: str, heading_query: str) -> str:
    want = normalize_key(heading_query)
    lines = body_md.splitlines()
    start_idx = -1
    start_level = 7
    for i, ln in enumerate(lines):
        m = re.match(r"^(#{1,6})\s+(.+?)\s*$", ln)
        if m:
            lvl = len(m.group(1))
            if start_idx == -1:
                if normalize_key(m.group(2)) == want or want in normalize_key(m.group(2)):
                    start_idx = i
                    start_level = lvl
            elif lvl <= start_level:
                return "\n".join(lines[start_idx:i]).strip()
    if start_idx != -1:
        return "\n".join(lines[start_idx:]).strip()
    return ""


def _extract_block_by_id(body_md: str, block_id: str) -> str:
    clean_id = block_id.lstrip("^").strip()
    if not clean_id:
        return ""
    for para in re.split(r"\n\s*\n", body_md):
        if re.search(rf"(?:^|\s)\^{re.escape(clean_id)}\s*$", para, re.MULTILINE):
            return re.sub(rf"\s*\^{re.escape(clean_id)}\s*$", "", para).strip()
    return ""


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
            raw_target = nfc(clean_body[m.start(1) : m.end(1)]).strip()
            subpath = nfc(clean_body[m.start(2) : m.end(2)]).strip() if m.group(2) else ""
            raw_expr = clean_body[m.start() : m.end()]
            if raw_expr in seen_raw:
                continue
            seen_raw.add(raw_expr)

            tkind, tid, label = kg.resolve_target(raw_target, maps=maps)
            visit_key = f"{tkind}:{tid}#{subpath}"
            if visit_key in visited:
                embeds.append(
                    {
                        "raw": raw_expr,
                        "target": raw_target,
                        "subpath": subpath,
                        "found": False,
                        "kind": tkind,
                        "id": tid,
                        "title": label or raw_target,
                        "excerpt": "(Phát hiện vòng lặp nhúng đệ quy — đã dừng an toàn.)",
                    }
                )
                continue

            if tkind == "note":
                note = kg.get_note(tid)
                if note:
                    _, nbody = parse_yaml_frontmatter(str(note.get("body_md") or ""))
                    if subpath.startswith("^"):
                        excerpt = _extract_block_by_id(nbody, subpath) or nbody[:500]
                    elif subpath:
                        excerpt = _extract_heading_section(nbody, subpath) or nbody[:500]
                    else:
                        excerpt = nbody[:900]
                    nested: List[Dict[str, Any]] = []
                    if max_depth > 1 and _EMBED_RE.search(excerpt):
                        nested = resolve_transclusions(
                            excerpt, db=eff_db, max_depth=max_depth - 1, _visited=visited | {visit_key}
                        ).get("embeds", [])
                    embeds.append(
                        {
                            "raw": raw_expr,
                            "target": raw_target,
                            "subpath": subpath,
                            "found": True,
                            "kind": "note",
                            "id": tid,
                            "title": note["title"],
                            "note_type": note.get("note_type", "permanent"),
                            "excerpt": excerpt.strip(),
                            "nested_count": len(nested),
                        }
                    )
                    continue
            elif tkind == "doc":
                doc = eff_db.get_document(tid)
                chunks = eff_db.get_doc_chunks(tid, limit=2)
                excerpt = "\n\n".join(str(c.get("text_content") or "")[:450] for c in chunks).strip()
                if not excerpt and doc:
                    excerpt = f"Tài liệu kho: `{doc.get('parent_path') or '/'}/{doc.get('name') or tid}` (trạng thái đọc: {doc.get('reading_status', 'unread')})."
                embeds.append(
                    {
                        "raw": raw_expr,
                        "target": raw_target,
                        "subpath": subpath,
                        "found": True,
                        "kind": "doc",
                        "id": tid,
                        "title": (doc or {}).get("name") or label,
                        "excerpt": excerpt,
                        "nested_count": 0,
                    }
                )
                continue

            embeds.append(
                {
                    "raw": raw_expr,
                    "target": raw_target,
                    "subpath": subpath,
                    "found": False,
                    "kind": "unresolved",
                    "id": tid,
                    "title": raw_target,
                    "excerpt": f"Chưa tồn tại ghi chú `[[{raw_target}]]`. Nhấn vào thẻ để tạo mới.",
                }
            )
        return {"ok": True, "count": len(embeds), "embeds": embeds}
    finally:
        if own_db:
            eff_db.close()


# ============================================================================
# 3. INBOX TRIAGE (FLEETING → PERMANENT ZETTELKASTEN)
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

        queue: List[Dict[str, Any]] = []
        for n in [*fleeting, *orphans[: max(5, limit - len(fleeting))]]:
            suggs = kg.suggest_links("note", n["note_id"], limit=3)
            queue.append(
                {
                    "note_id": n["note_id"],
                    "title": n["title"],
                    "note_type": n["note_type"],
                    "reason": "Ghi chú nhanh (Inbox)" if n["note_type"] == "fleeting" else "Ghi chú cô lập (Orphan)",
                    "tags": n.get("tags", []),
                    "word_count": n.get("word_count", 0),
                    "excerpt": str(n.get("body_md") or "")[:240],
                    "suggestions": suggs,
                }
            )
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

        # Gỡ thẻ inbox cũ, giữ các thẻ tri thức khác
        cur_tags = [t for t in (cur.get("tags") or []) if t != "second-brain/inbox"]
        merged_tags = list(dict.fromkeys([*cur_tags, *(tags or [])]))
        title_final = nfc(new_title).strip() or str(cur["title"])
        if title_final != cur["title"]:
            kg.rename_note(str(cur["note_id"]), title_final)
        updated = kg.upsert_note(
            title_final,
            body,
            doc_uid_or_item_id=str(cur.get("doc_uid") or ""),
            note_type=nt,
            tags=merged_tags,
            folder_path=folder_path,
            note_id=str(cur["note_id"]),
        )
        return {"ok": True, "promoted_to": nt, "note": updated}
    finally:
        if own_db:
            eff_db.close()


# ============================================================================
# 4. GRAPHRAG ENGINE (HYBRID RAG + NOTES + 2-HOP KNOWLEDGE GRAPH EXPANSION)
# ============================================================================
def graph_rag_retrieve(
    query: str,
    *,
    limit: int = 6,
    hops: int = 2,
    branch: Optional[str] = None,
    db: Optional[StorageDB] = None,
) -> Dict[str, Any]:
    """Truy xuất GraphRAG kết hợp Hybrid RAG tài liệu kho + Ghi chú Second Brain + mở rộng lân cận 2-hop trên đồ thị."""
    q = nfc(query or "").strip()
    if not q:
        return {"ok": False, "error": "Thiếu câu hỏi truy vấn `query`."}

    own_db = db is None
    eff_db = db or StorageDB()
    try:
        kg = KnowledgeGraphEngine(eff_db)
        lim = max(1, min(20, int(limit)))
        max_hops = max(1, min(3, int(hops)))

        # 1. Hybrid RAG trên nội dung tài liệu kho (BM25 + Vector RRF)
        doc_hits: List[Dict[str, Any]] = []
        try:
            hr = hybrid_search(q, limit=lim, branch=branch, db=eff_db)
            doc_hits = hr.get("results") or []
        except Exception:
            doc_hits = []

        # 2. Tìm ghi chú Second Brain bằng FTS5 + chấm điểm TF-IDF Cosine ngoại tuyến
        #    (ADR-01: luôn nạp đủ mọi ghi chú khớp FTS5 kể cả khi nằm ngoài 250 ghi chú mới nhất)
        q_vec = local_tfidf_embed(q)
        fts_hits = kg.search_entities(q, limit=max(lim * 4, 24), include_docs=False, include_notes=True)
        fts_ids = {str(h["id"]) for h in fts_hits if h.get("id")}
        candidate_notes: Dict[str, Dict[str, Any]] = {}
        for n in kg.list_notes(limit=250):
            candidate_notes[str(n["note_id"])] = n
        for fid in fts_ids:
            if fid not in candidate_notes:
                hydrated = kg.get_note(fid)
                if hydrated is not None:
                    candidate_notes[fid] = hydrated

        note_scores: List[Tuple[float, Dict[str, Any]]] = []
        for n in candidate_notes.values():
            txt = f"{n['title']} {' '.join(n.get('aliases', []))} {' '.join(n.get('tags', []))} {str(n.get('body_md') or '')[:2500]}"
            sim = cosine_similarity(q_vec, local_tfidf_embed(txt))
            boost = 0.35 if str(n["note_id"]) in fts_ids else 0.0
            total_s = sim + boost
            if total_s >= 0.10:
                note_scores.append((total_s, n))
        note_scores.sort(key=lambda x: -x[0])
        top_notes = [
            {
                "note_id": n["note_id"],
                "canonical_id": f"note:{n['note_id']}",
                "title": n["title"],
                "note_type": n.get("note_type", "permanent"),
                "tags": n.get("tags", []),
                "score": round(s, 4),
                "snippet": str(n.get("body_md") or "").strip()[:340],
            }
            for s, n in note_scores[:lim]
        ]

        # 3. Mở rộng Đồ thị Tri thức (2-hop BFS từ hạt giống ghi chú & tài liệu khớp)
        g = kg.build_graph(include_docs=True, include_notes=True, include_unresolved=True, max_nodes=600)
        node_map = {nd["id"]: nd for nd in g["nodes"]}
        adj: Dict[str, List[Tuple[str, Dict[str, Any]]]] = defaultdict(list)
        for e in g["edges"]:
            adj[e["source"]].append((e["target"], e))
            adj[e["target"]].append((e["source"], e))

        seeds: List[str] = []
        for tn in top_notes:
            cid = str(tn["canonical_id"])
            if cid not in node_map:
                node_map[cid] = {
                    "id": cid,
                    "kind": "note",
                    "raw_id": str(tn["note_id"]),
                    "label": str(tn["title"]),
                    "note_type": str(tn.get("note_type", "permanent")),
                    "tags": list(tn.get("tags") or []),
                }
            if cid not in seeds:
                seeds.append(cid)
        for dh in doc_hits:
            duid = str(dh.get("doc_uid") or "")
            if duid and f"doc:{duid}" in node_map and f"doc:{duid}" not in seeds:
                seeds.append(f"doc:{duid}")

        # Nạp bổ sung cạnh trực tiếp từ bảng `knowledge_links` cho các hạt giống ghi chú ngoài cụm 600 nút
        missing_note_ids = [
            str(tn["note_id"]) for tn in top_notes if not adj.get(str(tn["canonical_id"]))
        ]
        if missing_note_ids:
            ph = ",".join("?" for _ in missing_note_ids)
            with eff_db._lock:
                extra_links = eff_db._conn.execute(
                    f"SELECT link_id, source_kind, source_id, target_kind, target_id, target_raw, relation, context_snippet "
                    f"FROM knowledge_links "
                    f"WHERE (source_kind = 'note' AND source_id IN ({ph})) "
                    f"   OR (target_kind = 'note' AND target_id IN ({ph})) LIMIT 200",
                    (*missing_note_ids, *missing_note_ids),
                ).fetchall()
            for r in extra_links:
                sk, sid = str(r["source_kind"]), str(r["source_id"])
                tk, tid = str(r["target_kind"]), str(r["target_id"])
                src_cid = f"{sk}:{sid}"
                tgt_cid = f"{tk}:{tid}" if tid else f"ghost:{r['target_raw']}"
                node_map.setdefault(src_cid, {"id": src_cid, "kind": sk, "raw_id": sid, "label": sid})
                node_map.setdefault(tgt_cid, {"id": tgt_cid, "kind": tk, "raw_id": tid or str(r["target_raw"]), "label": str(r["target_raw"] or tid)})
                edge_obj = {
                    "id": f"kl:{r['link_id']}",
                    "source": src_cid,
                    "target": tgt_cid,
                    "relation": str(r["relation"] or "wikilink"),
                    "context_snippet": str(r["context_snippet"] or ""),
                }
                adj[src_cid].append((tgt_cid, edge_obj))
                adj[tgt_cid].append((src_cid, edge_obj))

        visited: Dict[str, int] = {s: 0 for s in seeds}
        dq: deque[str] = deque(seeds)
        expanded_nodes: List[Dict[str, Any]] = []
        reasoning_edges: List[Dict[str, Any]] = []
        contradictions: List[Dict[str, Any]] = []
        seen_edge_ids: Set[str] = set()

        while dq and len(expanded_nodes) < 24:
            cur = dq.popleft()
            d_cur = visited[cur]
            if d_cur >= max_hops:
                continue
            for nb, edge in adj.get(cur, []):
                if edge["id"] not in seen_edge_ids:
                    seen_edge_ids.add(edge["id"])
                    e_info = {
                        "source_label": node_map.get(edge["source"], {}).get("label", edge["source"]),
                        "target_label": node_map.get(edge["target"], {}).get("label", edge["target"]),
                        "relation": edge["relation"],
                        "context_snippet": edge.get("context_snippet", ""),
                    }
                    reasoning_edges.append(e_info)
                    if edge["relation"] == "contradicts":
                        contradictions.append(e_info)
                if nb not in visited:
                    visited[nb] = d_cur + 1
                    if nb in node_map:
                        expanded_nodes.append({**node_map[nb], "hop": d_cur + 1})
                    dq.append(nb)

        # 4. Tổng hợp ngữ cảnh có trích dẫn `[1]`, `[2]` + chuỗi lập luận đồ thị
        citations: List[Dict[str, Any]] = []
        for n in top_notes:
            citations.append(
                {
                    "index": len(citations) + 1,
                    "kind": "note",
                    "id": n["note_id"],
                    "label": f"[[{n['title']}]] ({n['note_type']})",
                    "snippet": n["snippet"],
                }
            )
        for dh in doc_hits:
            citations.append(
                {
                    "index": len(citations) + 1,
                    "kind": "doc",
                    "id": dh.get("doc_uid") or dh.get("item_id", ""),
                    "item_id": dh.get("item_id", ""),
                    "label": dh.get("citation_label") or dh.get("name", ""),
                    "parent_path": dh.get("parent_path", ""),
                    "snippet": dh.get("snippet", ""),
                }
            )

        md_lines = [f"### Tổng hợp GraphRAG cho: *{q}*\n"]
        if citations:
            md_lines.append(f"**Nguồn tri thức trực tiếp ({len(citations)}):**")
            for c in citations[:8]:
                md_lines.append(f"- **[{c['index']}] {c['label']}**: {c['snippet'][:220]}")
            md_lines.append("")
        if reasoning_edges:
            md_lines.append(f"**Chuỗi suy luận trên Mạng Tri Thức ({len(reasoning_edges)} liên kết mở rộng {max_hops}-hop):**")
            for re_item in reasoning_edges[:10]:
                md_lines.append(f"- **{re_item['source_label']}** —`{re_item['relation']}`→ **{re_item['target_label']}**")
            md_lines.append("")
        if contradictions:
            md_lines.append(f"**Cảnh báo Quan điểm đối lập (`contradicts` · {len(contradictions)}):**")
            for ct in contradictions[:5]:
                md_lines.append(f"- ⚠ **{ct['source_label']}** phản biện **{ct['target_label']}**")
            md_lines.append("")
        if not citations and not reasoning_edges:
            md_lines.append("_Chưa tìm thấy ghi chú hoặc tài liệu khớp trong kho. Hãy tạo thêm ghi chú hoặc chạy `kas quet`._")

        return {
            "ok": True,
            "query": q,
            "hops": max_hops,
            "note_hits": top_notes,
            "doc_hits": doc_hits,
            "expanded_nodes": expanded_nodes[:20],
            "reasoning_edges": reasoning_edges[:20],
            "contradictions": contradictions,
            "citations": citations,
            "synthesis_markdown": "\n".join(md_lines).strip(),
        }
    finally:
        if own_db:
            eff_db.close()


# ============================================================================
# 5. AUTO-SYNTHESIZE LITERATURE NOTE & KNOWLEDGE GAP AUDITOR
# ============================================================================
def synthesize_literature_note(doc_uid_or_item_id: str, *, save: bool = True, db: Optional[StorageDB] = None) -> Dict[str, Any]:
    """Tự động tổng hợp Literature Note chuẩn Obsidian từ Trích dẫn, Highlight, đoạn văn bản & gợi ý `[[Wikilinks]]` của 1 tài liệu."""
    own_db = db is None
    eff_db = db or StorageDB()
    try:
        astore = AcademicStore(eff_db)
        kg = KnowledgeGraphEngine(eff_db)
        doc = eff_db.get_document(doc_uid_or_item_id)
        if not doc:
            return {"ok": False, "error": f"Không tìm thấy tài liệu `{doc_uid_or_item_id}`."}
        uid = str(doc.get("doc_uid") or "") or astore.resolve_doc_uid(doc_uid_or_item_id)
        name = str(doc.get("name") or uid)
        stem = Path(name).stem or name
        anns = eff_db.list_annotations(uid)
        chunks = eff_db.get_doc_chunks(uid, limit=6)
        cit = astore.get_citation(uid)
        doc_tags = [t["name"] for t in astore.get_document_tags(uid)]
        suggs = kg.suggest_links("doc", uid, limit=5)

        title = f"Literature — {cit['title'][:90]}" if (cit and cit.get("title")) else f"Literature — {stem}"
        all_tags = list(dict.fromkeys(["hoc-thuat/literature", *doc_tags]))

        fm_lines = [
            "---",
            "type: literature",
            f'doc_uid: "{uid}"',
            f"tags: [{', '.join(all_tags)}]",
        ]
        if cit and cit.get("cite_key"):
            fm_lines.append(f'cite_key: "{cit["cite_key"]}"')
        if cit and cit.get("year"):
            fm_lines.append(f"year: {cit['year']}")
        fm_lines.append("---\n")

        lines = ["\n".join(fm_lines), f"## Tổng hợp Tài liệu: {name}"]
        lines.append(f"- **Tài liệu gốc:** references:: [[{stem}]] (`{doc.get('parent_path') or '/'}`)")
        if cit:
            lines.append(f"- **Trích dẫn APA 7:** {format_apa7(cit)}")
        lines.append("")

        if anns:
            lines.append(f"## Highlight & Ghi chú lề ({len(anns)})")
            for a in anns:
                loc = a.get("locator") or "chunk:0"
                if a.get("quote_text"):
                    lines.append(f"> [!quote] `{loc}`")
                    lines.append(f"> {str(a['quote_text']).strip()}")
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
            for s in suggs:
                lines.append(f"- related:: {s['insert_text']} *(tương đồng {s['percent']}%)*")
            lines.append("")

        body_md = "\n".join(lines).strip() + "\n"
        if not save:
            return {"ok": True, "saved": False, "title": title, "body_md": body_md, "doc_uid": uid}
        note = kg.upsert_note(title, body_md, doc_uid_or_item_id=uid, note_type="literature", tags=all_tags, folder_path="Literature")
        return {"ok": True, "saved": True, "doc_uid": uid, "note": note, "annotation_count": len(anns), "suggested_links": len(suggs)}
    finally:
        if own_db:
            eff_db.close()


def detect_knowledge_gaps(*, db: Optional[StorageDB] = None) -> Dict[str, Any]:
    """Kiểm toán toàn diện lỗ hổng tri thức Second Brain: Mâu thuẫn, Cầu nối thiếu, Chủ đề mờ, Inbox tồn đọng & Thẻ quá hạn."""
    own_db = db is None
    eff_db = db or StorageDB()
    try:
        kg = KnowledgeGraphEngine(eff_db)
        srs = SpacedRepetitionEngine(eff_db)
        ana = kg.analyze_graph()
        g = kg.build_graph(include_docs=True, include_notes=True, include_unresolved=True, include_semantic=True, max_nodes=300)

        node_map = {n["id"]: n for n in g["nodes"]}
        contradictions = [
            {
                "source_id": e["source"],
                "source_label": node_map.get(e["source"], {}).get("label", e["source"]),
                "target_id": e["target"],
                "target_label": node_map.get(e["target"], {}).get("label", e["target"]),
                "context_snippet": e.get("context_snippet", ""),
            }
            for e in g["edges"]
            if e.get("relation") == "contradicts"
        ]
        missing_bridges = sorted(
            [
                {
                    "source_id": e["source"],
                    "source_label": node_map.get(e["source"], {}).get("label", e["source"]),
                    "target_id": e["target"],
                    "target_label": node_map.get(e["target"], {}).get("label", e["target"]),
                    "similarity_percent": round(float(e.get("weight") or 0.0) * 100),
                }
                for e in g["edges"]
                if e.get("is_semantic")
            ],
            key=lambda x: -int(x["similarity_percent"]),
        )[:12]

        high_demand_ghosts = [gt for gt in (ana.get("ghost_topics") or []) if int(gt.get("mentions") or 0) >= 1][:10]
        inbox = get_inbox_queue(db=eff_db, limit=15)
        card_stats = srs.study_stats()

        return {
            "ok": True,
            "health_score": ana.get("health_score", 0),
            "contradictions": contradictions,
            "missing_bridges": missing_bridges,
            "high_demand_ghosts": high_demand_ghosts,
            "inbox_backlog": inbox["fleeting_count"],
            "orphan_count": ana["summary"]["orphan_count"],
            "due_flashcards": card_stats["due_now"],
            "summary": {
                "contradictions": len(contradictions),
                "missing_bridges": len(missing_bridges),
                "ghost_topics": len(high_demand_ghosts),
                "inbox_backlog": inbox["fleeting_count"],
                "due_flashcards": card_stats["due_now"],
            },
        }
    finally:
        if own_db:
            eff_db.close()
