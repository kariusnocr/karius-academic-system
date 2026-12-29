"""Mẫu ghi chú học thuật (Templates), CRUD Zettelkasten, Daily Notes, Quick Capture & Saved Graph Views (KAS)."""

from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Sequence, Set, Tuple

from karius_academic_system.core.utils import nfc, now_utc_iso, strip_accents
from karius_academic_system.ops.kg.parser import (
    _TYPED_REL_ALIASES,
    VALID_NOTE_TYPES,
    VALID_RELATIONS,
    _node_canonical_id,
    normalize_key,
    normalize_tag_name,
    parse_markdown_knowledge,
)
from karius_academic_system.store.academic_store import AcademicStore
from karius_academic_system.store.sqlite_store import StorageDB, new_doc_uid

BUILTIN_TEMPLATES: List[Dict[str, str]] = [
    {"template_id": tid, "name": nm, "note_type": nt, "description": desc, "body_md": body}
    for tid, nm, nt, desc, body in (
        ("tpl_permanent", "Ghi chú Vĩnh viễn (Zettelkasten)", "permanent", "Ý tưởng nguyên tử nối vào mạng tri thức bằng [[Wikilinks]].", "---\ntype: permanent\naliases: []\ntags: [second-brain/zettelkasten]\n---\n\n## Luận điểm cốt lõi\n...\n\n- supports:: [[Khái Niệm Liên Quan]]\n- part_of:: [[MOC Chủ Đề]]\n- references:: [[Tài Liệu Nguồn]]\n"),
        ("tpl_literature", "Ghi chú Tài liệu (Literature Note)", "literature", "Tóm tắt sách/bài báo gắn với tài liệu trong kho KAS.", "---\ntype: literature\ntags: [hoc-thuat/literature]\nstatus: reading\n---\n\n## Tóm lược\n...\n\n> [!quote] Trích dẫn\n> ...\n\n- extends:: [[Ý Tưởng Mới 1]]\n- contradicts:: [[Quan Điểm Đối Lập]]\n"),
        ("tpl_moc", "Bản đồ Tri thức (Map of Content — MOC)", "moc", "Nút trung tâm (Hub) tổ chức chủ đề con và tài liệu nền tảng.", "---\ntype: moc\ntags: [second-brain/moc]\n---\n\n## Khái niệm nền tảng\n- [[Khái Niệm 1]]\n\n## Tài liệu chủ chốt\n- references:: [[Giáo Trình Chính]]\n"),
        ("tpl_daily", "Nhật ký Nghiên cứu (Daily Note)", "daily", "Nhật ký học thuật theo ngày, tự nối hôm qua/ngày mai.", "---\ntype: daily\ntags: [second-brain/daily]\n---\n\n## Trọng tâm hôm nay\n- [ ] Đọc tài liệu chính\n- [ ] Kết nối ghi chú cô lập\n"),
        ("tpl_fleeting", "Ghi chú Nhanh (Fleeting / Inbox)", "fleeting", "Chụp nhanh ý tưởng để xử lý thành ghi chú vĩnh viễn.", "---\ntype: fleeting\ntags: [second-brain/inbox]\n---\n\nÝ tưởng nhanh nối tới [[MOC]].\n"),
        ("tpl_concept", "Thẻ Khái niệm (Concept Card)", "concept", "Định nghĩa khái niệm, ví dụ và phân biệt với khái niệm gần.", "---\ntype: concept\naliases: []\ntags: [hoc-thuat/concept]\n---\n\n## Định nghĩa\n...\n\n- related:: [[Khái Niệm Gần]]\n- contradicts:: [[Khái Niệm Đối Lập]]\n"),
        ("tpl_cornell", "Ghi chú Học tập Cornell", "literature", "Cấu trúc Cornell gồm Cues, Notes và Summary.", "---\ntype: literature\ntags: [hoc-thuat/cornell]\n---\n\n## Cues\n- [[Chủ Đề Trước]]?\n\n## Notes\n...\n\n## Summary\n...\n"),
    )
]


def _jloads(raw: Any, default: Any) -> Any:
    try:
        return json.loads(raw) if raw else default
    except Exception:
        return default


def _jdumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False)


class KGTemplatesMixin:
    """Mixin quản lý Templates, Zettelkasten CRUD, FTS5/Links indexing, Daily Notes, Quick Capture & Saved Views."""

    db: StorageDB
    astore: AcademicStore

    if TYPE_CHECKING:
        def get_node_context(self, kind: str, node_id: str, *, include_suggestions: bool = True) -> Dict[str, Any]: ...

    def _ensure_builtin_templates(self) -> None:
        now = now_utc_iso()
        with self.db._lock:
            existing = {r["template_id"] for r in self.db._conn.execute("SELECT template_id FROM note_templates").fetchall()}
            rows = [(t["template_id"], t["name"], t["note_type"], t["description"], t["body_md"], now) for t in BUILTIN_TEMPLATES if t["template_id"] not in existing]
            if rows:
                self.db._conn.executemany("INSERT INTO note_templates(template_id, name, note_type, description, body_md, is_builtin, updated_at) VALUES (?, ?, ?, ?, ?, 1, ?)", rows)
                self.db._conn.commit()

    def list_templates(self) -> List[Dict[str, Any]]:
        with self.db._lock:
            rows = self.db._conn.execute("SELECT template_id, name, note_type, description, body_md, is_builtin, updated_at FROM note_templates ORDER BY is_builtin DESC, name ASC").fetchall()
        return [{**dict(r), "is_builtin": bool(r["is_builtin"])} for r in rows]

    def upsert_template(self, name: str, body_md: str, *, note_type: str = "permanent", description: str = "", template_id: Optional[str] = None) -> Dict[str, Any]:
        tid, nt = str(template_id or "").strip() or f"tpl_{new_doc_uid()}", note_type if note_type in VALID_NOTE_TYPES else "permanent"
        with self.db._lock:
            self.db._conn.execute(
                "INSERT INTO note_templates(template_id, name, note_type, description, body_md, is_builtin, updated_at) VALUES (?, ?, ?, ?, ?, 0, ?) "
                "ON CONFLICT(template_id) DO UPDATE SET name=excluded.name, note_type=excluded.note_type, description=excluded.description, body_md=excluded.body_md, updated_at=excluded.updated_at",
                (tid, nfc(name).strip() or "Mẫu ghi chú", nt, nfc(description), nfc(body_md), now_utc_iso()),
            )
            self.db._conn.commit()
            row = self.db._conn.execute("SELECT * FROM note_templates WHERE template_id = ?", (tid,)).fetchone()
        return {**(dict(row) if row else {"template_id": tid}), "is_builtin": bool(row["is_builtin"] if row else 0)}

    def _sync_note_fts(self, note_id: str, title: str, aliases: Sequence[str], tags: Sequence[str], body_md: str) -> None:
        tc = nfc(title or "")
        at = (" ".join(nfc(a) for a in aliases) + " " + strip_accents(" ".join(aliases)).lower()).strip()
        tt = (" ".join(nfc(t) for t in tags) + " " + strip_accents(" ".join(tags)).lower()).strip()
        with self.db._lock:
            self.db._conn.execute("DELETE FROM notes_fts WHERE note_id = ?", (note_id,))
            self.db._conn.execute("INSERT INTO notes_fts(note_id, title, title_ascii, aliases, tags, body_ascii) VALUES (?, ?, ?, ?, ?, ?)", (note_id, tc, strip_accents(tc).lower(), at, tt, strip_accents(nfc(body_md or "")).lower()))

    def _build_resolution_maps(self) -> Dict[str, Any]:
        note_by_id: Dict[str, Dict[str, Any]] = {}
        note_by_key: Dict[str, str] = {}
        doc_by_uid: Dict[str, Dict[str, Any]] = {}
        doc_by_key: Dict[str, str] = {}
        item_by_key: Dict[str, Dict[str, Any]] = {}
        with self.db._lock:
            for r in self.db._conn.execute("SELECT note_id, doc_uid, title, note_type, aliases_json, tags_json, folder_path, is_pinned, word_count, daily_date, updated_at FROM notes").fetchall():
                d = {**dict(r), "aliases": _jloads(r["aliases_json"], [])}
                nid = d["note_id"]
                note_by_id[nid] = d
                note_by_key[normalize_key(nid)] = nid
                for val in (d["title"], *d["aliases"]):
                    if k := normalize_key(str(val)):
                        note_by_key.setdefault(k, nid)
            for r in self.db._conn.execute(
                "SELECT d.doc_uid, d.item_id, COALESCE(i.name, d.item_id) AS name, COALESCE(i.parent_path, '') AS parent_path, COALESCE(i.mime_type, '') AS mime_type, "
                "COALESCE(d.is_starred, 0) AS is_starred, COALESCE(d.reading_status, 'unread') AS reading_status, COALESCE(c.cite_key, '') AS cite_key, COALESCE(c.title, '') AS cite_title "
                "FROM documents d LEFT JOIN items i ON i.id = d.item_id LEFT JOIN citations c ON c.doc_uid = d.doc_uid"
            ).fetchall():
                d = dict(r)
                uid = str(d["doc_uid"])
                doc_by_uid[uid] = d
                for val in (uid, d["item_id"], d["name"], Path(d["name"]).stem if d["name"] else "", d["cite_key"], d["cite_title"]):
                    if k := normalize_key(str(val or "")):
                        doc_by_key.setdefault(k, uid)
            for ir in self.db._conn.execute("SELECT id, name, parent_path, mime_type FROM items WHERE mime_type != 'application/vnd.google-apps.folder'").fetchall():
                idict, nm = dict(ir), str(ir["name"] or "")
                for k in (normalize_key(idict["id"]), normalize_key(nm), normalize_key(Path(nm).stem)):
                    if k and k not in doc_by_key:
                        item_by_key.setdefault(k, idict)
        return {"note_by_id": note_by_id, "note_by_key": note_by_key, "doc_by_uid": doc_by_uid, "doc_by_key": doc_by_key, "item_by_key": item_by_key}

    def resolve_target(self, raw_target: str, maps: Optional[Dict[str, Any]] = None) -> Tuple[str, str, str]:
        m, clean = maps or self._build_resolution_maps(), nfc(str(raw_target or "")).strip()
        if not clean:
            return "unresolved", "", ""

        def _promote(k: str) -> Optional[Tuple[str, str, str]]:
            it = m["item_by_key"].get(k)
            if not it:
                return None
            uid = self.astore.resolve_doc_uid(it["id"])
            m["doc_by_key"][k] = uid
            m["doc_by_uid"][uid] = {"doc_uid": uid, "item_id": it["id"], "name": it["name"], "parent_path": it["parent_path"], "mime_type": it["mime_type"], "is_starred": 0, "reading_status": "unread", "cite_key": "", "cite_title": ""}
            return "doc", uid, str(it["name"])

        low = clean.lower()
        if low.startswith("note:"):
            sub = clean[5:].strip()
            return ("note", nid, str(m["note_by_id"][nid]["title"])) if (nid := m["note_by_key"].get(normalize_key(sub))) else ("unresolved", normalize_key(sub), sub)
        if low.startswith("doc:"):
            sub = clean[4:].strip()
            sk = normalize_key(sub)
            return ("doc", uid, str(m["doc_by_uid"][uid]["name"])) if (uid := m["doc_by_key"].get(sk)) else (_promote(sk) or ("unresolved", sk, sub))
        key = normalize_key(clean)
        if key in m["note_by_key"]:
            nid = m["note_by_key"][key]
            return "note", nid, str(m["note_by_id"][nid]["title"])
        if key in m["doc_by_key"]:
            uid = m["doc_by_key"][key]
            return "doc", uid, str(m["doc_by_uid"][uid]["name"])
        return _promote(key) or ("unresolved", key, clean)

    def sync_note_links(self, note_id: str, *, maps: Optional[Dict[str, Any]] = None) -> int:
        with self.db._lock:
            row = self.db._conn.execute("SELECT * FROM notes WHERE note_id = ?", (note_id,)).fetchone()
        if not row:
            return 0
        d, m, now = dict(row), maps or self._build_resolution_maps(), now_utc_iso()
        edges: List[Tuple[Any, ...]] = []
        seen: Set[Tuple[str, str, str, str]] = set()
        for pl in parse_markdown_knowledge(d.get("body_md") or "")["parsed_links"]:
            tkind, tid, _ = self.resolve_target(pl["target"], maps=m)
            if (tkind == "note" and tid == note_id) or (dk := (tkind, tid, pl["relation"], pl["heading"] or pl["block_id"])) in seen:
                continue
            seen.add(dk)
            edges.append(("note", note_id, tkind, tid, pl["target"], pl["heading"] or (f"^{pl['block_id']}" if pl["block_id"] else ""), pl["alias"], pl["relation"], pl["context_snippet"], 1.2 if pl["relation"] in {"supports", "contradicts", "extends", "part_of"} else 1.0, 0, now, now))
        if (doc_uid := str(d.get("doc_uid") or "").strip()) and ("doc", doc_uid, "annotates", "") not in seen:
            edges.append(("note", note_id, "doc", doc_uid, doc_uid, "", "", "annotates", f"Ghi chú gắn với tài liệu {doc_uid}", 1.1, 0, now, now))
        self_keys = {normalize_key(x) for x in (d["title"], note_id, *(str(a) for a in _jloads(d.get("aliases_json"), [])))} - {""}
        with self.db._lock:
            self.db._conn.execute("DELETE FROM knowledge_links WHERE source_kind = 'note' AND source_id = ? AND is_manual = 0", (note_id,))
            if edges:
                self.db._conn.executemany("INSERT INTO knowledge_links(source_kind, source_id, target_kind, target_id, target_raw, target_heading, alias_text, relation, context_snippet, weight, is_manual, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", edges)
            if self_keys:
                self.db._conn.execute(f"UPDATE knowledge_links SET target_kind = 'note', target_id = ?, updated_at = ? WHERE target_kind = 'unresolved' AND target_id IN ({','.join('?' for _ in self_keys)}) AND NOT (source_kind = 'note' AND source_id = ?)", [note_id, now, *sorted(self_keys), note_id])
            self.db._conn.commit()
        return len(edges)

    def sync_annotation_links(self, ann_id: Optional[str] = None, *, maps: Optional[Dict[str, Any]] = None) -> int:
        m, now = maps or self._build_resolution_maps(), now_utc_iso()
        with self.db._lock:
            rows = self.db._conn.execute("SELECT ann_id, doc_uid, note_md, quote_text, locator FROM annotations" + (" WHERE ann_id = ?" if ann_id else ""), (ann_id,) if ann_id else ()).fetchall()
            total = 0
            for r in rows:
                aid, uid = str(r["ann_id"]), str(r["doc_uid"] or "").strip()
                self.db._conn.execute("DELETE FROM knowledge_links WHERE source_kind = 'annotation' AND source_id = ? AND is_manual = 0", (aid,))
                if not uid:
                    continue
                for pl in parse_markdown_knowledge(str(r["note_md"] or ""))["parsed_links"]:
                    tkind, tid, _ = self.resolve_target(pl["target"], maps=m)
                    if tkind == "doc" and tid == uid:
                        continue
                    snip = f"[{r['locator'] or 'highlight'}] {pl['context_snippet'] or str(r['quote_text'] or '')[:200]}"[:320]
                    self.db._conn.execute("INSERT INTO knowledge_links(source_kind, source_id, target_kind, target_id, target_raw, target_heading, alias_text, relation, context_snippet, weight, is_manual, created_at, updated_at) VALUES ('annotation', ?, ?, ?, ?, ?, ?, ?, ?, 0.9, 0, ?, ?)", (aid, tkind, tid, pl["target"], pl["heading"], pl["alias"], pl["relation"], snip, now, now))
                    total += 1
            self.db._conn.commit()
        return total

    def upsert_note(
        self, title: str, body_md: str, *, doc_uid_or_item_id: str = "", note_type: str = "",
        aliases: Optional[Sequence[str]] = None, tags: Optional[Sequence[str]] = None,
        properties: Optional[Dict[str, Any]] = None, folder_path: str = "", is_pinned: Optional[bool] = None,
        daily_date: str = "", obsidian_rel_path: str = "", note_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        nid = str(note_id or "").strip() or f"note_{new_doc_uid()}"
        ct, cb = nfc(title or "Ghi chú mới").strip()[:160], nfc(body_md or "")
        parsed = parse_markdown_knowledge(cb)
        props = {**parsed["frontmatter"], **(properties or {})}
        et = str(note_type or "").strip().lower()
        if et not in VALID_NOTE_TYPES:
            et = parsed["note_type"] if parsed["note_type"] in VALID_NOTE_TYPES else ("daily" if daily_date else ("literature" if doc_uid_or_item_id else "permanent"))
        tk = normalize_key(ct)
        m_aliases = list({normalize_key(s): s for a in (*parsed["aliases"], *(aliases or [])) if (s := nfc(str(a)).strip()) and normalize_key(s) != tk}.values())
        m_tags = list({normalize_key(nt): nt for t in (*parsed["tags"], *(tags or [])) if (nt := normalize_tag_name(str(t)))}.values())
        raw_doc = str(doc_uid_or_item_id or props.get("doc_uid") or "").strip()
        uid, now = (self.astore.resolve_doc_uid(raw_doc) if raw_doc else ""), now_utc_iso()

        with self.db._lock:
            old = self.db._conn.execute("SELECT created_at, is_pinned, folder_path, daily_date, obsidian_rel_path FROM notes WHERE note_id = ?", (nid,)).fetchone()
            self.db._conn.execute(
                "INSERT INTO notes(note_id, doc_uid, title, body_md, links_json, obsidian_rel_path, note_type, aliases_json, tags_json, properties_json, folder_path, word_count, is_pinned, daily_date, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(note_id) DO UPDATE SET doc_uid=excluded.doc_uid, title=excluded.title, body_md=excluded.body_md, links_json=excluded.links_json, obsidian_rel_path=excluded.obsidian_rel_path, note_type=excluded.note_type, aliases_json=excluded.aliases_json, tags_json=excluded.tags_json, properties_json=excluded.properties_json, folder_path=excluded.folder_path, word_count=excluded.word_count, is_pinned=excluded.is_pinned, daily_date=excluded.daily_date, updated_at=excluded.updated_at",
                (nid, uid, ct, cb, _jdumps(parsed["links"]), str(obsidian_rel_path or (old["obsidian_rel_path"] if old else "") or "").strip(), et, _jdumps(m_aliases), _jdumps(m_tags), _jdumps(props), nfc(folder_path).strip("/") if folder_path else (str(old["folder_path"]) if old else ""), int(parsed["word_count"]), (1 if is_pinned else 0) if is_pinned is not None else (int(old["is_pinned"]) if old else 0), str(daily_date or props.get("date") or (old["daily_date"] if old else "") or "").strip()[:16], old["created_at"] if old else now, now),
            )
            for tg in m_tags:
                self.db._conn.execute("INSERT OR IGNORE INTO tags(name, color, parent_tag, created_at) VALUES (?, '#0ea5e9', ?, ?)", (tg, tg.rsplit("/", 1)[0] if "/" in tg else "", now))
            self.db._conn.commit()
        self._sync_note_fts(nid, ct, m_aliases, m_tags, cb)
        self.sync_note_links(nid)
        return self.get_note(nid) or {"note_id": nid, "title": ct}

    def _hydrate_note_row(self, row: Any) -> Dict[str, Any]:
        d = dict(row)
        for jc, k, df in (("links_json", "links", []), ("aliases_json", "aliases", []), ("tags_json", "tags", []), ("properties_json", "properties", {})):
            d[k] = _jloads(d.pop(jc, None), df)
        d.update(is_pinned=bool(d.get("is_pinned", 0)), note_type=d.get("note_type") or "permanent", word_count=int(d.get("word_count") or 0))
        return d

    def get_note(self, note_id_or_title: str) -> Optional[Dict[str, Any]]:
        key = nfc(str(note_id_or_title or "")).strip()
        if not key:
            return None
        with self.db._lock:
            row = self.db._conn.execute("SELECT * FROM notes WHERE note_id = ? OR LOWER(title) = LOWER(?) LIMIT 1", (key, key)).fetchone()
            if not row:
                nk = normalize_key(key)
                row = next((c for c in self.db._conn.execute("SELECT * FROM notes").fetchall() if normalize_key(c["title"]) == nk or any(normalize_key(str(a)) == nk for a in _jloads(c["aliases_json"], []))), None)
        if not row:
            return None
        note = self._hydrate_note_row(row)
        ctx, parsed = self.get_node_context("note", str(note["note_id"]), include_suggestions=False), parse_markdown_knowledge(note.get("body_md") or "")
        note.update(outgoing_links=ctx["outgoing_links"], backlinks=ctx["backlinks"], unlinked_mentions=ctx["unlinked_mentions"], headings=parsed["headings"], blocks=parsed["blocks"])
        if note.get("doc_uid"):
            note["document"] = self.db.get_document(note["doc_uid"])
        return note

    def list_notes(self, *, note_type: str = "", tag: str = "", q: str = "", pinned_only: bool = False, doc_uid_or_item_id: str = "", folder_path: str = "", limit: int = 200) -> List[Dict[str, Any]]:
        uid = ""
        if str(doc_uid_or_item_id or "").strip():
            doc = self.db.get_document(doc_uid_or_item_id)
            uid = str(doc["doc_uid"]) if doc and doc.get("doc_uid") else str(doc_uid_or_item_id).strip()
        matched_ids: Optional[Set[str]] = None
        if q.strip():
            matched_ids = {r["id"] for r in self.search_entities(q, limit=max(50, limit), include_docs=False, include_notes=True)}
            if not matched_ids:
                return []
        sql = "SELECT * FROM notes WHERE 1=1"
        params: List[Any] = []
        if uid:
            sql, params = sql + " AND doc_uid = ?", [*params, uid]
        if note_type.strip():
            sql, params = sql + " AND note_type = ?", [*params, note_type.strip().lower()]
        if pinned_only:
            sql += " AND is_pinned = 1"
        if folder_path.strip():
            fp = nfc(folder_path).strip("/")
            sql, params = sql + " AND (folder_path = ? OR folder_path LIKE ?)", [*params, fp, fp + "/%"]
        sql, params = sql + " ORDER BY is_pinned DESC, updated_at DESC LIMIT ?", [*params, max(1, min(1000, int(limit)))]

        with self.db._lock:
            rows = self.db._conn.execute(sql, params).fetchall()
            out_c = {str(r["source_id"]): int(r["cnt"]) for r in self.db._conn.execute("SELECT source_id, COUNT(*) AS cnt FROM knowledge_links WHERE source_kind = 'note' GROUP BY source_id").fetchall()}
            in_c = {str(r["target_id"]): int(r["cnt"]) for r in self.db._conn.execute("SELECT target_id, COUNT(*) AS cnt FROM knowledge_links WHERE target_kind = 'note' GROUP BY target_id").fetchall()}

        tn = normalize_key(normalize_tag_name(tag)) if tag.strip() else ""
        out: List[Dict[str, Any]] = []
        for r in rows:
            d = self._hydrate_note_row(r)
            if (matched_ids is not None and d["note_id"] not in matched_ids) or (tn and not any((nt := normalize_key(t)) == tn or nt.startswith(tn + "/") for t in d.get("tags", []))):
                continue
            d["out_count"], d["backlink_count"] = out_c.get(d["note_id"], 0), in_c.get(d["note_id"], 0)
            out.append(d)
        return out

    def delete_note(self, note_id: str) -> bool:
        with self.db._lock:
            row = self.db._conn.execute("SELECT title FROM notes WHERE note_id = ?", (note_id,)).fetchone()
            if not row:
                return False
            self.db._conn.execute("DELETE FROM notes WHERE note_id = ?", (note_id,))
            self.db._conn.execute("DELETE FROM notes_fts WHERE note_id = ?", (note_id,))
            self.db._conn.execute("DELETE FROM knowledge_links WHERE source_kind = 'note' AND source_id = ?", (note_id,))
            self.db._conn.execute("UPDATE knowledge_links SET target_kind = 'unresolved', target_id = ?, updated_at = ? WHERE target_kind = 'note' AND target_id = ? AND is_manual = 0", (normalize_key(str(row["title"])), now_utc_iso(), note_id))
            self.db._conn.execute("DELETE FROM knowledge_links WHERE target_kind = 'note' AND target_id = ? AND is_manual = 1", (note_id,))
            self.db._conn.commit()
        return True

    def create_link(self, source_kind: str, source_id: str, target_kind: str, target_id: str, *, relation: str = "references", context_snippet: str = "", weight: float = 1.2) -> Dict[str, Any]:
        sk, tk = str(source_kind or "note").strip().lower(), str(target_kind or "note").strip().lower()
        if sk not in {"note", "doc"} or tk not in {"note", "doc", "unresolved"}:
            raise ValueError(f"Kind không hợp lệ: `{sk}` -> `{tk}`.")
        rel = _TYPED_REL_ALIASES.get(strip_accents(relation or "references").lower(), str(relation or "references").strip().lower())
        if rel not in VALID_RELATIONS:
            raise ValueError(f"Quan hệ liên kết không hợp lệ: `{relation}`.")
        sid, tid = (self.astore.resolve_doc_uid(source_id) if sk == "doc" else str(source_id).strip()), (self.astore.resolve_doc_uid(target_id) if tk == "doc" else str(target_id).strip())
        if not sid or not tid or (sk == tk and sid == tid):
            raise ValueError("`source_id` hoặc `target_id` không hợp lệ.")
        now, snip = now_utc_iso(), nfc(context_snippet)[:320]
        with self.db._lock:
            ex = self.db._conn.execute("SELECT link_id FROM knowledge_links WHERE source_kind = ? AND source_id = ? AND target_kind = ? AND target_id = ? AND relation = ? AND is_manual = 1", (sk, sid, tk, tid, rel)).fetchone()
            if ex:
                lid = int(ex["link_id"])
                self.db._conn.execute("UPDATE knowledge_links SET context_snippet = ?, weight = ?, updated_at = ? WHERE link_id = ?", (snip, float(weight), now, lid))
            else:
                cur = self.db._conn.execute("INSERT INTO knowledge_links(source_kind, source_id, target_kind, target_id, target_raw, target_heading, alias_text, relation, context_snippet, weight, is_manual, created_at, updated_at) VALUES (?, ?, ?, ?, ?, '', '', ?, ?, ?, 1, ?, ?)", (sk, sid, tk, tid, tid, rel, snip, float(weight), now, now))
                lid = int(cur.lastrowid or 0)
            self.db._conn.commit()
            row = self.db._conn.execute("SELECT * FROM knowledge_links WHERE link_id = ?", (lid,)).fetchone()
        return {"ok": True, "link": dict(row) if row else {"link_id": lid}}

    def delete_link(self, link_id: int) -> bool:
        with self.db._lock:
            cur = self.db._conn.execute("DELETE FROM knowledge_links WHERE link_id = ?", (int(link_id),))
            self.db._conn.commit()
        return cur.rowcount > 0

    def list_links(self, *, source_id: str = "", target_id: str = "", relation: str = "", manual_only: bool = False, limit: int = 300) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM knowledge_links WHERE 1=1"
        params: List[Any] = []
        for col, val in (("source_id", source_id.strip()), ("target_id", target_id.strip()), ("relation", relation.strip().lower())):
            if val:
                sql, params = f"{sql} AND {col} = ?", [*params, val]
        if manual_only:
            sql += " AND is_manual = 1"
        sql, params = sql + " ORDER BY updated_at DESC, link_id DESC LIMIT ?", [*params, max(1, min(1000, int(limit)))]
        with self.db._lock:
            rows = self.db._conn.execute(sql, params).fetchall()
        return [{**dict(r), "is_manual": bool(r["is_manual"])} for r in rows]

    def search_entities(self, query: str, *, limit: int = 25, include_docs: bool = True, include_notes: bool = True) -> List[Dict[str, Any]]:
        qn, lim = normalize_key(nfc(query or "").strip()), max(1, min(200, int(limit)))
        like, results = f"%{qn}%", []
        if include_notes:
            with self.db._lock:
                nrows: List[Any] = []
                if not qn:
                    nrows = self.db._conn.execute("SELECT note_id, title, note_type, tags_json, aliases_json, updated_at FROM notes ORDER BY is_pinned DESC, updated_at DESC LIMIT ?", (lim,)).fetchall()
                elif self.db.has_notes_fts:
                    if fts_q := " ".join(f"{t}*" for t in re.findall(r"[a-z0-9]+", qn)):
                        try:
                            nrows = self.db._conn.execute("SELECT n.note_id, n.title, n.note_type, n.tags_json, n.aliases_json, n.updated_at FROM notes_fts f JOIN notes n ON n.note_id = f.note_id WHERE notes_fts MATCH ? LIMIT ?", (fts_q, lim)).fetchall()
                        except Exception:
                            nrows = []
                    if not nrows:
                        nrows = self.db._conn.execute("SELECT note_id, title, note_type, tags_json, aliases_json, updated_at FROM notes WHERE LOWER(title) LIKE ? OR LOWER(body_md) LIKE ? OR LOWER(tags_json) LIKE ? ORDER BY updated_at DESC LIMIT ?", (like, like, like, lim)).fetchall()
                else:
                    nrows = self.db._conn.execute("SELECT n.note_id, n.title, n.note_type, n.tags_json, n.aliases_json, n.updated_at FROM notes_fts f JOIN notes n ON n.note_id = f.note_id WHERE f.title_ascii LIKE ? OR f.aliases LIKE ? OR f.tags LIKE ? OR f.body_ascii LIKE ? LIMIT ?", (like, like, like, like, lim)).fetchall()
            for r in nrows:
                title, nk = str(r["title"]), normalize_key(str(r["title"]))
                results.append({"kind": "note", "id": str(r["note_id"]), "canonical_id": _node_canonical_id("note", str(r["note_id"])), "title": title, "subtitle": str(r["note_type"] or "permanent"), "tags": _jloads(r["tags_json"], []), "aliases": _jloads(r["aliases_json"], []), "insert_text": f"[[{title}]]", "score": 100 if nk == qn else (80 if qn and qn in nk else 50)})
        if include_docs:
            with self.db._lock:
                drows = self.db._conn.execute(
                    "SELECT i.id AS item_id, i.name, i.parent_path, COALESCE(d.doc_uid, '') AS doc_uid FROM items i LEFT JOIN documents d ON d.item_id = i.id WHERE i.mime_type != 'application/vnd.google-apps.folder'"
                    + (" AND (i.name_ascii LIKE ? OR LOWER(i.name) LIKE ? OR LOWER(i.parent_path) LIKE ?)" if qn else "")
                    + " ORDER BY i.modified_time DESC LIMIT ?",
                    (like, like, like, lim) if qn else (lim,),
                ).fetchall()
            for r in drows:
                nm, uid = str(r["name"]), str(r["doc_uid"] or r["item_id"])
                stem = Path(nm).stem or nm
                results.append({"kind": "doc", "id": uid, "item_id": str(r["item_id"]), "canonical_id": _node_canonical_id("doc", uid), "title": nm, "subtitle": str(r["parent_path"] or "/"), "tags": [], "aliases": [], "insert_text": f"[[{stem}]]", "score": 90 if normalize_key(stem) == qn else (70 if qn and qn in normalize_key(nm) else 40)})
        results.sort(key=lambda x: (-int(x["score"]), x["title"].lower()))
        return results[:lim]

    def get_or_create_daily_note(self, date_str: Optional[str] = None) -> Dict[str, Any]:
        td = dt.date.fromisoformat(date_str.strip()) if date_str and re.match(r"^\d{4}-\d{2}-\d{2}$", date_str.strip()) else dt.date.today()
        d_iso, title = td.isoformat(), f"Nhật Ký {td.isoformat()}"
        with self.db._lock:
            row = self.db._conn.execute("SELECT note_id FROM notes WHERE daily_date = ? OR LOWER(title) = LOWER(?) LIMIT 1", (d_iso, title)).fetchone()
        if row:
            return {"ok": True, "created": False, "date": d_iso, "note": self.get_note(str(row["note_id"]))}
        body = f"---\ntype: daily\ndate: {d_iso}\naliases: [{d_iso}]\ntags: [second-brain/daily]\n---\n\n← [[Nhật Ký {(td - dt.timedelta(days=1)).isoformat()}]] · [[Nhật Ký {(td + dt.timedelta(days=1)).isoformat()}]] →\n\n## Trọng tâm ({d_iso})\n- [ ] Đọc tài liệu & trích xuất ý tưởng chính\n"
        return {"ok": True, "created": True, "date": d_iso, "note": self.upsert_note(title, body, note_type="daily", aliases=[d_iso], tags=["second-brain/daily"], folder_path="Daily Notes", daily_date=d_iso)}

    def quick_capture(self, text: str, *, title: str = "", tags: Optional[Sequence[str]] = None, doc_uid_or_item_id: str = "") -> Dict[str, Any]:
        ct = nfc(text or "").strip()
        if not ct:
            raise ValueError("Nội dung ghi chú nhanh không được để trống.")
        et = nfc(title).strip() or f"Ý Tưởng Nhanh {dt.datetime.now().strftime('%Y-%m-%d %H:%M')}"
        return {"ok": True, "note": self.upsert_note(et, ct, doc_uid_or_item_id=doc_uid_or_item_id, note_type="fleeting", tags=["second-brain/inbox", *(tags or [])], folder_path="Inbox")}

    def list_views(self) -> List[Dict[str, Any]]:
        with self.db._lock:
            rows = self.db._conn.execute("SELECT * FROM graph_views ORDER BY updated_at DESC").fetchall()
        return [{**{k: v for k, v in dict(r).items() if k not in ("filter_json", "layout_json")}, "filter": _jloads(r["filter_json"], {}), "layout": _jloads(r["layout_json"], {})} for r in rows]

    def save_view(self, name: str, *, filter_spec: Optional[Dict[str, Any]] = None, layout: Optional[Dict[str, Any]] = None, view_id: Optional[str] = None) -> Dict[str, Any]:
        vid, now = str(view_id or "").strip() or f"gview_{new_doc_uid()}", now_utc_iso()
        with self.db._lock:
            old = self.db._conn.execute("SELECT created_at FROM graph_views WHERE view_id = ?", (vid,)).fetchone()
            self.db._conn.execute("INSERT INTO graph_views(view_id, name, filter_json, layout_json, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(view_id) DO UPDATE SET name=excluded.name, filter_json=excluded.filter_json, layout_json=excluded.layout_json, updated_at=excluded.updated_at", (vid, nfc(name).strip() or "Góc nhìn đồ thị", _jdumps(filter_spec or {}), _jdumps(layout or {}), old["created_at"] if old else now, now))
            self.db._conn.commit()
        return {"ok": True, "view_id": vid, "name": nfc(name).strip(), "filter": filter_spec or {}, "layout": layout or {}}

    def delete_view(self, view_id: str) -> bool:
        with self.db._lock:
            cur = self.db._conn.execute("DELETE FROM graph_views WHERE view_id = ?", (view_id,))
            self.db._conn.commit()
        return cur.rowcount > 0
