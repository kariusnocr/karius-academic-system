"""Kho dữ liệu Học thuật trên SQLite Schema v4 (`tags`, `collections`, `citations`, `notes`, `reading_state`) — KAS v2.2.0.

Tách riêng khỏi `sqlite_store.py` để giữ mỗi mô-đun gọn nhẹ (<500 dòng) nhưng vẫn nằm trọn trong 1 tệp `kas.db`.
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Sequence

from karius_academic_system.core.utils import nfc, now_utc_iso, strip_accents
from karius_academic_system.store.sqlite_store import StorageDB, new_doc_uid

VALID_READING_STATUSES = ("unread", "reading", "done", "reference")
_WIKILINK_RE = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]+)?(?:\|[^\]]+)?\]\]")


def parse_wikilinks(body_md: str) -> List[str]:
    """Trích xuất danh sách tên liên kết `[[Target]]` / `[[Target|Alias]]` duy nhất từ văn bản Markdown."""
    seen: Dict[str, str] = {}
    for m in _WIKILINK_RE.finditer(body_md or ""):
        target = nfc(m.group(1)).strip()
        if target:
            key = strip_accents(target).lower()
            seen.setdefault(key, target)
    return list(seen.values())


class AcademicStore:
    """Lớp truy cập gọn nhẹ cho Thẻ phân cấp, Yêu thích, Bộ sưu tập ảo, Trạng thái đọc, Trích dẫn & Ghi chú Wikilinks."""

    def __init__(self, db: Optional[StorageDB] = None) -> None:
        self._own = db is None
        self.db = db or StorageDB()

    def close(self) -> None:
        if self._own:
            self.db.close()

    def __enter__(self) -> "AcademicStore":
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

    def resolve_doc_uid(self, doc_uid_or_item_id: str) -> str:
        doc = self.db.get_document(doc_uid_or_item_id)
        if doc and doc.get("doc_uid"):
            return str(doc["doc_uid"])
        return self.db.ensure_doc_uid(str(doc_uid_or_item_id).strip())

    # -- Trạng thái đọc & Yêu thích & Thumbnail -----------------------------
    def set_starred(self, doc_uid_or_item_id: str, starred: bool) -> Dict[str, Any]:
        uid = self.resolve_doc_uid(doc_uid_or_item_id)
        now = now_utc_iso()
        with self.db._lock:
            self.db._conn.execute(
                "UPDATE documents SET is_starred = ?, updated_at = ? WHERE doc_uid = ?",
                (1 if starred else 0, now, uid),
            )
            self.db._conn.commit()
        return {"ok": True, "doc_uid": uid, "is_starred": bool(starred)}

    def update_reading_state(
        self,
        doc_uid_or_item_id: str,
        *,
        status: Optional[str] = None,
        locator: Optional[str] = None,
        progress: Optional[float] = None,
    ) -> Dict[str, Any]:
        uid = self.resolve_doc_uid(doc_uid_or_item_id)
        now = now_utc_iso()
        sets = ["updated_at = ?"]
        params: List[Any] = [now]
        if status is not None:
            st = str(status).strip().lower()
            if st not in VALID_READING_STATUSES:
                raise ValueError(f"Trạng thái đọc không hợp lệ: `{status}`. Hợp lệ: {', '.join(VALID_READING_STATUSES)}")
            sets.append("reading_status = ?")
            params.append(st)
        if locator is not None:
            sets.append("reading_locator = ?")
            params.append(str(locator)[:240])
        if progress is not None:
            sets.append("reading_progress = ?")
            params.append(max(0.0, min(100.0, float(progress))))
        params.append(uid)
        with self.db._lock:
            self.db._conn.execute(f"UPDATE documents SET {', '.join(sets)} WHERE doc_uid = ?", params)
            self.db._conn.commit()
            row = self.db._conn.execute(
                "SELECT doc_uid, item_id, is_starred, reading_status, reading_locator, reading_progress, thumb_path, updated_at "
                "FROM documents WHERE doc_uid = ?",
                (uid,),
            ).fetchone()
        return {"ok": True, **(dict(row) if row else {"doc_uid": uid})}

    def set_thumb_path(self, doc_uid_or_item_id: str, thumb_path: str) -> str:
        uid = self.resolve_doc_uid(doc_uid_or_item_id)
        with self.db._lock:
            self.db._conn.execute(
                "UPDATE documents SET thumb_path = ?, updated_at = ? WHERE doc_uid = ?",
                (thumb_path, now_utc_iso(), uid),
            )
            self.db._conn.commit()
        return uid

    # -- Thẻ phân cấp (Hierarchical Tags) -----------------------------------
    @staticmethod
    def _normalize_tag(name: str) -> str:
        clean = "/".join(p.strip() for p in nfc(name or "").replace("\\", "/").split("/") if p.strip())
        return clean[:96]

    def upsert_tag(self, name: str, color: str = "#6366f1") -> Dict[str, Any]:
        norm = self._normalize_tag(name)
        if not norm:
            raise ValueError("Tên thẻ không được để trống.")
        parent = norm.rsplit("/", 1)[0] if "/" in norm else ""
        now = now_utc_iso()
        with self.db._lock:
            self.db._conn.execute(
                "INSERT INTO tags(name, color, parent_tag, created_at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(name) DO UPDATE SET color = excluded.color, parent_tag = excluded.parent_tag",
                (norm, color or "#6366f1", parent, now),
            )
            self.db._conn.commit()
            row = self.db._conn.execute("SELECT tag_id, name, color, parent_tag, created_at FROM tags WHERE name = ?", (norm,)).fetchone()
        return dict(row)

    def list_tags(self, *, include_v10: bool = True) -> List[Dict[str, Any]]:
        """List v4 hierarchical tags unified with v10 `document_tags` counts."""
        with self.db._lock:
            rows = self.db._conn.execute(
                "SELECT t.tag_id, t.name, t.color, t.parent_tag, COUNT(dt.doc_uid) AS doc_count "
                "FROM tags t LEFT JOIN document_tags dt ON dt.tag_id = t.tag_id "
                "GROUP BY t.tag_id ORDER BY t.name ASC"
            ).fetchall()
            out_map: Dict[str, Dict[str, Any]] = {}
            for r in rows:
                d = dict(r)
                out_map[d["name"].lower()] = d
            if include_v10:
                v10_rows = self.db._conn.execute(
                    "SELECT LOWER(tag) AS tag_name, COUNT(DISTINCT file_id) AS cnt "
                    "FROM document_tags WHERE file_id != '' AND tag != '' GROUP BY LOWER(tag)"
                ).fetchall()
                for vr in v10_rows:
                    tname = str(vr["tag_name"] or "").strip()
                    if not tname:
                        continue
                    if tname in out_map:
                        out_map[tname]["doc_count"] = max(int(out_map[tname]["doc_count"] or 0), int(vr["cnt"] or 0))
                    else:
                        parent = tname.rsplit("/", 1)[0] if "/" in tname else ""
                        out_map[tname] = {
                            "tag_id": None,
                            "name": tname,
                            "color": "#6366f1",
                            "parent_tag": parent,
                            "doc_count": int(vr["cnt"] or 0),
                        }
        return sorted(out_map.values(), key=lambda x: str(x["name"]))

    def set_document_tags(self, doc_uid_or_item_id: str, tag_names: Sequence[str], *, replace: bool = False) -> Dict[str, Any]:
        uid = self.resolve_doc_uid(doc_uid_or_item_id)
        now = now_utc_iso()
        clean_tags = [self._normalize_tag(t) for t in tag_names if self._normalize_tag(t)]
        with self.db._lock:
            if replace:
                self.db._conn.execute("DELETE FROM document_tags WHERE doc_uid = ?", (uid,))
            for tname in clean_tags:
                parent = tname.rsplit("/", 1)[0] if "/" in tname else ""
                self.db._conn.execute(
                    "INSERT OR IGNORE INTO tags(name, color, parent_tag, created_at) VALUES (?, '#6366f1', ?, ?)",
                    (tname, parent, now),
                )
                tid = self.db._conn.execute("SELECT tag_id FROM tags WHERE name = ?", (tname,)).fetchone()["tag_id"]
                self.db._conn.execute(
                    "INSERT OR IGNORE INTO document_tags(doc_uid, tag_id, created_at) VALUES (?, ?, ?)",
                    (uid, tid, now),
                )
            self.db._conn.commit()
        return {"ok": True, "doc_uid": uid, "tags": self.get_document_tags(uid)}

    def remove_document_tag(self, doc_uid_or_item_id: str, tag_name: str) -> Dict[str, Any]:
        uid = self.resolve_doc_uid(doc_uid_or_item_id)
        norm = self._normalize_tag(tag_name)
        with self.db._lock:
            self.db._conn.execute(
                "DELETE FROM document_tags WHERE doc_uid = ? AND tag_id IN (SELECT tag_id FROM tags WHERE name = ?)",
                (uid, norm),
            )
            self.db._conn.commit()
        return {"ok": True, "doc_uid": uid, "tags": self.get_document_tags(uid)}

    def get_document_tags(self, doc_uid_or_item_id: str, *, include_v10: bool = False) -> List[Dict[str, Any]]:
        doc = self.db.get_document(doc_uid_or_item_id)
        uid = str(doc["doc_uid"]) if doc and doc.get("doc_uid") else str(doc_uid_or_item_id)
        fid = str(doc["item_id"]) if doc and doc.get("item_id") else str(doc_uid_or_item_id)
        with self.db._lock:
            rows = self.db._conn.execute(
                "SELECT t.tag_id, t.name, t.color, t.parent_tag FROM tags t "
                "JOIN document_tags dt ON dt.tag_id = t.tag_id WHERE dt.doc_uid = ? ORDER BY t.name ASC",
                (uid,),
            ).fetchall()
            out = [dict(r) for r in rows]
            if include_v10 and fid:
                seen = {str(x["name"]).lower() for x in out}
                v10_rows = self.db._conn.execute(
                    "SELECT DISTINCT tag FROM document_tags WHERE file_id = ? AND tag != '' ORDER BY tag ASC",
                    (fid,),
                ).fetchall()
                for vr in v10_rows:
                    tname = str(vr["tag"]).strip()
                    if tname and tname.lower() not in seen:
                        seen.add(tname.lower())
                        parent = tname.rsplit("/", 1)[0] if "/" in tname else ""
                        out.append({"tag_id": None, "name": tname, "color": "#6366f1", "parent_tag": parent})
        return sorted(out, key=lambda x: str(x["name"]))

    # -- Bộ sưu tập ảo (Virtual Collections) --------------------------------
    def upsert_collection(
        self,
        name: str,
        *,
        description: str = "",
        filter_spec: Optional[Dict[str, Any]] = None,
        doc_uids: Optional[Sequence[str]] = None,
        col_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        cid = str(col_id or "").strip() or f"col_{new_doc_uid()}"
        now = now_utc_iso()
        fjson = json.dumps(filter_spec or {}, ensure_ascii=False)
        with self.db._lock:
            old = self.db._conn.execute("SELECT created_at FROM collections WHERE col_id = ?", (cid,)).fetchone()
            created = old["created_at"] if old else now
            self.db._conn.execute(
                "INSERT INTO collections(col_id, name, description, filter_json, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(col_id) DO UPDATE SET name=excluded.name, description=excluded.description, "
                "filter_json=excluded.filter_json, updated_at=excluded.updated_at",
                (cid, nfc(name).strip() or "Bộ sưu tập", description, fjson, created, now),
            )
            if doc_uids is not None:
                self.db._conn.execute("DELETE FROM collection_items WHERE col_id = ?", (cid,))
                for raw_id in doc_uids:
                    uid = self.resolve_doc_uid(raw_id)
                    self.db._conn.execute(
                        "INSERT OR IGNORE INTO collection_items(col_id, doc_uid, added_at) VALUES (?, ?, ?)",
                        (cid, uid, now),
                    )
            self.db._conn.commit()
        return {"ok": True, "col_id": cid, "name": nfc(name).strip(), "description": description, "filter": filter_spec or {}}

    def list_collections(self) -> List[Dict[str, Any]]:
        with self.db._lock:
            rows = self.db._conn.execute(
                "SELECT c.col_id, c.name, c.description, c.filter_json, c.created_at, c.updated_at, "
                "(SELECT COUNT(*) FROM collection_items ci WHERE ci.col_id = c.col_id) AS item_count "
                "FROM collections c ORDER BY c.updated_at DESC"
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            try:
                d["filter"] = json.loads(d.pop("filter_json", "{}") or "{}")
            except Exception:
                d["filter"] = {}
            out.append(d)
        return out

    # -- Trích dẫn học thuật (Citations: DOI / ISBN / arXiv / BibTeX) -------
    def upsert_citation(self, doc_uid_or_item_id: str, data: Dict[str, Any]) -> Dict[str, Any]:
        uid = self.resolve_doc_uid(doc_uid_or_item_id)
        now = now_utc_iso()
        authors = data.get("authors") or []
        if isinstance(authors, str):
            authors = [a.strip() for a in authors.split(";") if a.strip()]
        authors_json = json.dumps(list(authors), ensure_ascii=False)
        with self.db._lock:
            self.db._conn.execute(
                "INSERT INTO citations(doc_uid, cite_key, doi, isbn, arxiv_id, title, authors_json, year, venue, publisher, url, bibtex_raw, source_api, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(doc_uid) DO UPDATE SET cite_key=excluded.cite_key, doi=excluded.doi, isbn=excluded.isbn, "
                "arxiv_id=excluded.arxiv_id, title=excluded.title, authors_json=excluded.authors_json, year=excluded.year, "
                "venue=excluded.venue, publisher=excluded.publisher, url=excluded.url, bibtex_raw=excluded.bibtex_raw, "
                "source_api=excluded.source_api, updated_at=excluded.updated_at",
                (
                    uid,
                    str(data.get("cite_key") or ""),
                    str(data.get("doi") or ""),
                    str(data.get("isbn") or ""),
                    str(data.get("arxiv_id") or ""),
                    nfc(str(data.get("title") or "")),
                    authors_json,
                    int(data.get("year") or 0),
                    nfc(str(data.get("venue") or "")),
                    nfc(str(data.get("publisher") or "")),
                    str(data.get("url") or ""),
                    str(data.get("bibtex_raw") or ""),
                    str(data.get("source_api") or ""),
                    now,
                ),
            )
            self.db._conn.commit()
        return self.get_citation(uid) or {"doc_uid": uid}

    def get_citation(self, doc_uid_or_item_id: str) -> Optional[Dict[str, Any]]:
        doc = self.db.get_document(doc_uid_or_item_id)
        uid = str(doc["doc_uid"]) if doc and doc.get("doc_uid") else str(doc_uid_or_item_id)
        with self.db._lock:
            row = self.db._conn.execute("SELECT * FROM citations WHERE doc_uid = ?", (uid,)).fetchone()
        if not row:
            return None
        d = dict(row)
        try:
            d["authors"] = json.loads(d.pop("authors_json", "[]") or "[]")
        except Exception:
            d["authors"] = []
        return d

    def list_citations(self, limit: int = 200) -> List[Dict[str, Any]]:
        with self.db._lock:
            rows = self.db._conn.execute(
                "SELECT c.*, COALESCE(i.name, d.item_id, c.doc_uid) AS file_name, COALESCE(i.parent_path, '') AS parent_path "
                "FROM citations c LEFT JOIN documents d ON d.doc_uid = c.doc_uid LEFT JOIN items i ON i.id = d.item_id "
                "ORDER BY c.updated_at DESC LIMIT ?",
                (max(1, int(limit)),),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            try:
                d["authors"] = json.loads(d.pop("authors_json", "[]") or "[]")
            except Exception:
                d["authors"] = []
            out.append(d)
        return out

    # -- Ghi chú Markdown + [[Wikilinks]] + Backlinks (native L2 store, zero ops/ import) --
    def upsert_note(
        self,
        title: str,
        body_md: str,
        *,
        doc_uid_or_item_id: str = "",
        obsidian_rel_path: str = "",
        note_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        nid = str(note_id or "").strip() or f"note_{new_doc_uid()}"
        ct = nfc(title or "Ghi chú mới").strip()[:160]
        cb = nfc(body_md or "")
        links = parse_wikilinks(cb)
        uid = self.resolve_doc_uid(doc_uid_or_item_id) if str(doc_uid_or_item_id or "").strip() else ""
        word_count = len(cb.split())
        now = now_utc_iso()
        note_type = "literature" if uid else "permanent"
        with self.db._lock:
            old = self.db._conn.execute(
                "SELECT created_at, obsidian_rel_path FROM notes WHERE note_id = ?",
                (nid,),
            ).fetchone()
            created = str(old["created_at"]) if old else now
            rel_p = str(obsidian_rel_path or (old["obsidian_rel_path"] if old else "") or "").strip()
            self.db._conn.execute(
                "INSERT INTO notes(note_id, doc_uid, title, body_md, links_json, obsidian_rel_path, "
                "note_type, word_count, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(note_id) DO UPDATE SET doc_uid=excluded.doc_uid, title=excluded.title, "
                "body_md=excluded.body_md, links_json=excluded.links_json, obsidian_rel_path=excluded.obsidian_rel_path, "
                "word_count=excluded.word_count, updated_at=excluded.updated_at",
                (nid, uid, ct, cb, json.dumps(links, ensure_ascii=False), rel_p, note_type, word_count, created, now),
            )
            self.db._conn.execute("DELETE FROM notes_fts WHERE note_id = ?", (nid,))
            self.db._conn.execute(
                "INSERT INTO notes_fts(note_id, title, title_ascii, aliases, tags, body_ascii) VALUES (?, ?, ?, '', '', ?)",
                (nid, ct, strip_accents(ct).lower(), strip_accents(cb).lower()),
            )
            self.db._conn.commit()
        return self.get_note(nid) or {"note_id": nid, "title": ct, "links": links, "backlinks": []}

    def get_note(self, note_id_or_title: str) -> Optional[Dict[str, Any]]:
        key = nfc(str(note_id_or_title or "")).strip()
        if not key:
            return None
        with self.db._lock:
            row = self.db._conn.execute(
                "SELECT * FROM notes WHERE note_id = ? OR LOWER(title) = LOWER(?) LIMIT 1",
                (key, key),
            ).fetchone()
            if not row:
                return None
            all_notes = self.db._conn.execute("SELECT note_id, title, doc_uid, links_json, updated_at FROM notes").fetchall()
        d = dict(row)
        try:
            d["links"] = json.loads(d.pop("links_json", "[]") or "[]")
        except Exception:
            d["links"] = []
        # Tính Backlinks (mọi ghi chú khác trỏ [[Title]] tới ghi chú này)
        target_norm = strip_accents(d["title"]).lower()
        backlinks = []
        for other in all_notes:
            if other["note_id"] == d["note_id"]:
                continue
            try:
                olinks = json.loads(other["links_json"] or "[]")
            except Exception:
                olinks = []
            if any(strip_accents(lk).lower() == target_norm for lk in olinks):
                backlinks.append({"note_id": other["note_id"], "title": other["title"], "doc_uid": other["doc_uid"], "updated_at": other["updated_at"]})
        d["backlinks"] = backlinks
        return d

    def list_notes(self, *, doc_uid_or_item_id: str = "", limit: int = 100) -> List[Dict[str, Any]]:
        uid = ""
        if str(doc_uid_or_item_id or "").strip():
            doc = self.db.get_document(doc_uid_or_item_id)
            uid = str(doc["doc_uid"]) if doc and doc.get("doc_uid") else str(doc_uid_or_item_id).strip()
        with self.db._lock:
            if uid:
                rows = self.db._conn.execute(
                    "SELECT note_id, doc_uid, title, body_md, links_json, obsidian_rel_path, created_at, updated_at "
                    "FROM notes WHERE doc_uid = ? ORDER BY updated_at DESC LIMIT ?",
                    (uid, max(1, int(limit))),
                ).fetchall()
            else:
                rows = self.db._conn.execute(
                    "SELECT note_id, doc_uid, title, body_md, links_json, obsidian_rel_path, created_at, updated_at "
                    "FROM notes ORDER BY updated_at DESC LIMIT ?",
                    (max(1, int(limit)),),
                ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            try:
                d["links"] = json.loads(d.pop("links_json", "[]") or "[]")
            except Exception:
                d["links"] = []
            out.append(d)
        return out

    def delete_note(self, note_id: str) -> bool:
        with self.db._lock:
            row = self.db._conn.execute("SELECT title FROM notes WHERE note_id = ?", (note_id,)).fetchone()
            if not row:
                return False
            self.db._conn.execute("DELETE FROM notes WHERE note_id = ?", (note_id,))
            self.db._conn.execute("DELETE FROM notes_fts WHERE note_id = ?", (note_id,))
            self.db._conn.execute(
                "DELETE FROM knowledge_links WHERE source_kind = 'note' AND source_id = ?",
                (note_id,),
            )
            self.db._conn.execute(
                "DELETE FROM knowledge_links WHERE target_kind = 'note' AND target_id = ?",
                (note_id,),
            )
            self.db._conn.commit()
        return True

    # -- Smart Views (Bases: Table / Gallery / Kanban trạng thái đọc) -------
    def bases_view(
        self,
        *,
        mode: str = "table",
        branch: Optional[str] = None,
        tag: Optional[str] = None,
        starred_only: bool = False,
        reading_status: Optional[str] = None,
        limit: int = 200,
    ) -> Dict[str, Any]:
        """Return Bases view (`table` / `gallery` / `kanban`) with unified v4+v10 tags."""
        with self.db._lock:
            sql = (
                "SELECT i.id AS item_id, i.name, i.parent_path, i.mime_type, i.size, i.modified_time, "
                "COALESCE(d.doc_uid, '') AS doc_uid, COALESCE(d.is_starred, 0) AS is_starred, "
                "COALESCE(d.reading_status, 'unread') AS reading_status, "
                "COALESCE(d.reading_locator, '') AS reading_locator, "
                "COALESCE(d.reading_progress, 0.0) AS reading_progress, "
                "COALESCE(d.thumb_path, '') AS thumb_path, COALESCE(d.chunk_count, 0) AS chunk_count, "
                "COALESCE(c.cite_key, '') AS cite_key, COALESCE(c.year, 0) AS cite_year, COALESCE(c.doi, '') AS doi "
                "FROM items i "
                "LEFT JOIN documents d ON d.item_id = i.id "
                "LEFT JOIN citations c ON c.doc_uid = d.doc_uid "
                "WHERE i.mime_type != 'application/vnd.google-apps.folder'"
            )
            params: List[Any] = []
            if branch:
                prefix = branch.rstrip("/") + "/"
                sql += " AND (i.parent_path = ? OR i.parent_path LIKE ?)"
                params.extend([branch, prefix + "%"])
            if starred_only:
                sql += " AND COALESCE(d.is_starred, 0) = 1"
            if reading_status:
                sql += " AND COALESCE(d.reading_status, 'unread') = ?"
                params.append(reading_status.strip().lower())
            if tag:
                tnorm = self._normalize_tag(tag).lower()
                sql += (
                    " AND EXISTS ("
                    "SELECT 1 FROM document_tags dt "
                    "LEFT JOIN tags t ON t.tag_id = dt.tag_id "
                    "WHERE ("
                    "(d.doc_uid IS NOT NULL AND dt.doc_uid = d.doc_uid AND dt.tag_id IS NOT NULL) "
                    "OR (dt.file_id = i.id AND dt.tag != '')"
                    ") AND ("
                    "LOWER(CASE WHEN dt.tag != '' THEN dt.tag ELSE COALESCE(t.name, '') END) = ? "
                    "OR LOWER(CASE WHEN dt.tag != '' THEN dt.tag ELSE COALESCE(t.name, '') END) LIKE ?"
                    "))"
                )
                params.extend([tnorm, tnorm + "/%"])
            sql += " ORDER BY i.modified_time DESC, i.name ASC LIMIT ?"
            params.append(max(1, int(limit)))
            rows = [dict(r) for r in self.db._conn.execute(sql, params).fetchall()]

        # Batched unified v4+v10 tag hydration (zero N+1)
        tags_by_file = self.db.get_tags_for_files([r["item_id"] for r in rows])
        for r in rows:
            r["is_starred"] = bool(r["is_starred"])
            r["tags"] = tags_by_file.get(r["item_id"], [])

        view_mode = (mode or "table").strip().lower()
        result: Dict[str, Any] = {"ok": True, "mode": view_mode, "count": len(rows), "items": rows}
        if view_mode == "kanban":
            columns: Dict[str, List[Dict[str, Any]]] = {st: [] for st in VALID_READING_STATUSES}
            for r in rows:
                columns.setdefault(r["reading_status"], []).append(r)
            result["columns"] = columns
        return result
