"""KAS Dataview Query Engine (`TABLE` / `LIST` / `TASK`, `FROM`, `WHERE`, `SORT`, `LIMIT`) (`ops/dataview_engine.py`)."""

from __future__ import annotations

import contextlib
import re
from typing import Any, Dict, List, Optional, Tuple

from karius_academic_system.core.utils import nfc
from karius_academic_system.ops.knowledge_graph import (
    KnowledgeGraphEngine,
    normalize_key,
    normalize_tag_name,
)
from karius_academic_system.store.academic_store import AcademicStore
from karius_academic_system.store.sqlite_store import StorageDB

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

_FIELD_ALIASES = {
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


def _coerce_literal(raw: str) -> Any:
    s = raw.strip()
    if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
        return s[1:-1]
    low = s.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if re.match(r"^-?\d+$", s):
        return int(s)
    if re.match(r"^-?\d+\.\d+$", s):
        return float(s)
    return s


def _get_row_field(row: Dict[str, Any], field: str) -> Any:
    f = field.strip().lower()
    key = _FIELD_ALIASES.get(f, f)
    if key in row:
        return row[key]
    props = row.get("properties")
    if isinstance(props, dict):
        if key in props:
            return props[key]
        if f in props:
            return props[f]
    return ""


def _compare_values(lhs: Any, rhs: Any, op: str) -> bool:
    if op == "=":
        return bool(lhs == rhs)
    if op == "!=":
        return bool(lhs != rhs)
    if op == ">":
        return bool(lhs > rhs)
    if op == ">=":
        return bool(lhs >= rhs)
    if op == "<":
        return bool(lhs < rhs)
    if op == "<=":
        return bool(lhs <= rhs)
    return False


def _eval_where_clause(row: Dict[str, Any], clause: str) -> bool:
    c = clause.strip()
    if not c:
        return True
    m = _WHERE_EXPR_RE.match(c)
    if not m:
        return bool(_get_row_field(row, c))
    op = m.group("op").lower()
    rhs = _coerce_literal(m.group("val"))
    lhs = _get_row_field(row, m.group("field"))

    if op in {"contains", "not_contains"}:
        r_norm = normalize_key(str(rhs))
        matched = any(r_norm in normalize_key(str(x)) for x in lhs) if isinstance(lhs, list) else (r_norm in normalize_key(str(lhs)))
        return matched if op == "contains" else (not matched)

    if isinstance(rhs, (int, float)) and not isinstance(rhs, bool):
        try:
            lnum = float(len(lhs) if isinstance(lhs, list) else (lhs or 0))
            return _compare_values(lnum, float(rhs), op)
        except (TypeError, ValueError):
            return False

    if isinstance(rhs, bool):
        lbool = lhs if isinstance(lhs, bool) else str(lhs).strip().lower() in {"1", "true", "yes"}
        return (lbool == rhs) if op == "=" else (lbool != rhs)

    return _compare_values(normalize_key(str(lhs)), normalize_key(str(rhs)), op)


def _match_from_token(row: Dict[str, Any], token: str) -> bool:
    t = token.strip()
    if not t:
        return True
    if t.startswith("#"):
        tn = normalize_key(normalize_tag_name(t))
        return any(
            normalize_key(str(x)) == tn or normalize_key(str(x)).startswith(tn + "/")
            for x in (row.get("tags") or [])
        )
    if t.upper().startswith("TYPE:"):
        return str(row.get("note_type") or "").lower() == t.split(":", 1)[1].strip().lower()
    if (t.startswith('"') and t.endswith('"')) or (t.startswith("'") and t.endswith("'")):
        folder = normalize_key(t[1:-1].strip("/"))
        fp = normalize_key(str(row.get("folder_path") or row.get("parent_path") or ""))
        return fp == folder or fp.startswith(folder + "/") or folder in fp
    return normalize_key(t) in normalize_key(str(row.get("title") or ""))


def _parse_dataview_query(query_str: str) -> Dict[str, Any]:
    raw = nfc(query_str or "").strip()
    if not raw:
        return {"ok": False, "error": "Truy vấn Dataview không được để trống."}
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip() and not ln.strip().startswith("//")]
    if not lines:
        return {"ok": False, "error": "Truy vấn Dataview không hợp lệ."}
    m_head = re.match(r"^(TABLE|LIST|TASK)\b(.*)$", lines[0], re.IGNORECASE)
    if not m_head:
        return {"ok": False, "error": "Dòng đầu phải bắt đầu bằng `TABLE`, `LIST` hoặc `TASK`."}

    mode = m_head.group(1).upper()
    cols_raw = m_head.group(2).strip()
    columns = (
        [c.strip() for c in cols_raw.split(",") if c.strip()]
        if (mode == "TABLE" and cols_raw)
        else ["note_type", "tags", "backlinks", "word_count"]
    )
    from_tokens: List[str] = []
    source_docs = False
    where_clauses: List[str] = []
    sort_field = "updated_at"
    sort_desc = True
    limit = 60

    for ln in lines[1:]:
        up = ln.upper()
        if up.startswith("FROM "):
            for tok in re.split(r"\s+OR\s+", ln[5:].strip(), flags=re.IGNORECASE):
                tk = tok.strip()
                if tk.upper() in {"DOCS", "DOCUMENTS", "FILES"}:
                    source_docs = True
                elif tk:
                    from_tokens.append(tk)
        elif up.startswith("WHERE "):
            where_clauses.extend(sub.strip() for sub in re.split(r"\s+AND\s+", ln[6:].strip(), flags=re.IGNORECASE) if sub.strip())
        elif up.startswith("SORT "):
            parts = ln[5:].strip().split()
            if parts:
                sort_field = parts[0]
                sort_desc = len(parts) < 2 or parts[1].upper() != "ASC"
        elif up.startswith("LIMIT "):
            with contextlib.suppress(ValueError):
                limit = max(1, min(500, int(ln[6:].strip())))

    return {
        "ok": True,
        "mode": mode,
        "columns": columns,
        "from_tokens": from_tokens,
        "source_docs": source_docs,
        "where_clauses": where_clauses,
        "sort_field": sort_field,
        "sort_desc": sort_desc,
        "limit": limit,
    }


def _run_task_query(
    kg: KnowledgeGraphEngine,
    from_tokens: List[str],
    where_clauses: List[str],
    limit: int,
) -> Dict[str, Any]:
    tasks: List[Dict[str, Any]] = []
    for n in kg.list_notes(limit=500):
        if from_tokens and not any(_match_from_token(n, tok) for tok in from_tokens):
            continue
        for line_idx, raw_ln in enumerate(str(n.get("body_md") or "").splitlines(), start=1):
            tm = _TASK_LINE_RE.match(raw_ln)
            if not tm:
                continue
            trow = {
                "note_id": n["note_id"],
                "title": n["title"],
                "note_type": n["note_type"],
                "tags": n.get("tags", []),
                "folder_path": n.get("folder_path", ""),
                "line_no": line_idx,
                "done": tm.group(2).lower() == "x",
                "text": tm.group(3).strip(),
                "updated_at": n.get("updated_at", ""),
                "properties": n.get("properties", {}),
            }
            if all(_eval_where_clause(trow, wc) for wc in where_clauses):
                tasks.append(trow)
    tasks.sort(key=lambda r: (bool(r["done"]), str(r.get("updated_at") or "")))
    return {"ok": True, "mode": "TASK", "columns": ["done", "text", "title", "line_no"], "total": len(tasks), "rows": tasks[:limit]}


def _load_candidates(kg: KnowledgeGraphEngine, astore: AcademicStore, source_docs: bool) -> List[Dict[str, Any]]:
    if source_docs:
        return [
            {
                "kind": "doc", "id": it.get("doc_uid") or it.get("item_id"), "item_id": it.get("item_id"),
                "title": it.get("name") or "", "note_type": "document",
                "parent_path": it.get("parent_path") or "", "folder_path": it.get("parent_path") or "",
                "tags": it.get("tags") or [], "reading_status": it.get("reading_status") or "unread",
                "reading_progress": float(it.get("reading_progress") or 0.0), "is_starred": bool(it.get("is_starred")),
                "cite_key": it.get("cite_key") or "", "cite_year": int(it.get("cite_year") or 0),
                "backlinks": 0, "out_links": 0, "word_count": 0,
                "updated_at": it.get("modified_time") or "", "properties": {},
            }
            for it in (astore.bases_view(mode="table", limit=500).get("items") or [])
        ]
    return [
        {
            "kind": "note", "id": n["note_id"], "note_id": n["note_id"], "title": n["title"],
            "note_type": n.get("note_type") or "permanent", "tags": n.get("tags") or [],
            "aliases": n.get("aliases") or [], "folder_path": n.get("folder_path") or "",
            "backlinks": int(n.get("backlink_count") or 0), "out_links": int(n.get("out_count") or 0),
            "word_count": int(n.get("word_count") or 0), "is_pinned": bool(n.get("is_pinned")),
            "daily_date": n.get("daily_date") or "", "updated_at": n.get("updated_at") or "",
            "properties": n.get("properties") or {},
        }
        for n in kg.list_notes(limit=500)
    ]


def run_dataview_query(query_str: str, *, db: Optional[StorageDB] = None) -> Dict[str, Any]:
    """Thực thi truy vấn kiểu Obsidian Dataview (`TABLE` / `LIST` / `TASK`, `FROM`, `WHERE`, `SORT`, `LIMIT`)."""
    parsed = _parse_dataview_query(query_str)
    if not parsed.get("ok"):
        return parsed

    own_db = db is None
    eff_db = db or StorageDB()
    try:
        kg = KnowledgeGraphEngine(eff_db)
        astore = AcademicStore(eff_db)
        if parsed["mode"] == "TASK":
            return _run_task_query(kg, parsed["from_tokens"], parsed["where_clauses"], parsed["limit"])

        candidates = _load_candidates(kg, astore, parsed["source_docs"])
        from_tokens: List[str] = parsed["from_tokens"]
        where_clauses: List[str] = parsed["where_clauses"]
        filtered = [
            r for r in candidates
            if (not from_tokens or any(_match_from_token(r, tok) for tok in from_tokens))
            and all(_eval_where_clause(r, wc) for wc in where_clauses)
        ]

        sort_field: str = parsed["sort_field"]

        def _sort_key(r: Dict[str, Any]) -> Tuple[int, Any]:
            val = _get_row_field(r, sort_field)
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                return (0, float(val))
            if isinstance(val, list):
                return (0, len(val))
            return (1, normalize_key(str(val)))

        filtered.sort(key=_sort_key, reverse=parsed["sort_desc"])
        columns: List[str] = parsed["columns"]
        projected = [
            {"kind": r["kind"], "id": r["id"], "title": r["title"], "fields": {c: _get_row_field(r, c) for c in columns}}
            for r in filtered[: parsed["limit"]]
        ]
        return {
            "ok": True,
            "mode": parsed["mode"],
            "columns": columns if parsed["mode"] == "TABLE" else ["title"],
            "total": len(filtered),
            "rows": projected,
        }
    finally:
        if own_db:
            eff_db.close()


def toggle_note_task(note_id: str, line_no: int, *, db: Optional[StorageDB] = None) -> Dict[str, Any]:
    """Đánh dấu hoàn thành/chưa hoàn thành 1 dòng `- [ ]` <-> `- [x]` ngay trong Markdown của ghi chú."""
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
            str(note["title"]), "\n".join(lines),
            doc_uid_or_item_id=str(note.get("doc_uid") or ""),
            note_type=str(note.get("note_type") or ""),
            note_id=str(note["note_id"]),
        )
        return {"ok": True, "note_id": note["note_id"], "line_no": line_no, "done": new_done, "note": updated}
    finally:
        if own_db:
            eff_db.close()


__all__ = [
    "DATAVIEW_PRESETS",
    "_TASK_LINE_RE",
    "_WHERE_EXPR_RE",
    "_coerce_literal",
    "_eval_where_clause",
    "_get_row_field",
    "_match_from_token",
    "run_dataview_query",
    "toggle_note_task",
]
