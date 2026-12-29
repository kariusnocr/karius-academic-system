"""Đồng bộ 2 chiều Obsidian Vault, Đổi tên cập nhật Wikilinks, Unlinked Mentions, Auto-MOC & Rebuild Graph (KAS)."""

from __future__ import annotations

import contextlib
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Sequence

from karius_academic_system import core as sc
from karius_academic_system.core.utils import nfc, now_utc_iso
from karius_academic_system.ops.kg.parser import (
    _FRONTMATTER_RE,
    _WIKILINK_FULL_RE,
    _extract_snippet,
    _mask_code_preserve_offsets,
    _rewrite_wikilinks_on_rename,
    normalize_key,
    normalize_tag_name,
    parse_markdown_knowledge,
    parse_yaml_frontmatter,
)
from karius_academic_system.store.academic_store import AcademicStore
from karius_academic_system.store.sqlite_store import StorageDB


class KGObsidianSyncMixin:
    """Mixin đồng bộ Obsidian Vault 2 chiều, đổi tên an toàn, phát hiện/chuyển đổi đề cập chưa liên kết & tự sinh MOC."""

    db: StorageDB
    astore: AcademicStore

    if TYPE_CHECKING:
        def get_note(self, note_id_or_title: str) -> Optional[Dict[str, Any]]: ...
        def upsert_note(
            self,
            title: str,
            body_md: str,
            *,
            doc_uid_or_item_id: str = "",
            note_type: str = "",
            aliases: Optional[Sequence[str]] = None,
            tags: Optional[Sequence[str]] = None,
            properties: Optional[Dict[str, Any]] = None,
            folder_path: str = "",
            is_pinned: Optional[bool] = None,
            daily_date: str = "",
            obsidian_rel_path: str = "",
            note_id: Optional[str] = None,
        ) -> Dict[str, Any]: ...
        def list_notes(
            self,
            *,
            note_type: str = "",
            tag: str = "",
            q: str = "",
            pinned_only: bool = False,
            doc_uid_or_item_id: str = "",
            folder_path: str = "",
            limit: int = 200,
        ) -> List[Dict[str, Any]]: ...
        def _build_resolution_maps(self) -> Dict[str, Any]: ...
        def _sync_note_fts(
            self,
            note_id: str,
            title: str,
            aliases: Sequence[str],
            tags: Sequence[str],
            body_md: str,
        ) -> None: ...
        def sync_note_links(self, note_id: str, *, maps: Optional[Dict[str, Any]] = None) -> int: ...
        def sync_annotation_links(self, ann_id: Optional[str] = None, *, maps: Optional[Dict[str, Any]] = None) -> int: ...
        def build_graph(
            self,
            *,
            center: str = "",
            depth: int = 2,
            include_docs: bool = True,
            include_notes: bool = True,
            include_tags: bool = False,
            include_unresolved: bool = True,
            include_semantic: bool = False,
            note_type: str = "",
            tag: str = "",
            q: str = "",
            max_nodes: int = 350,
        ) -> Dict[str, Any]: ...

    # -- Đổi tên an toàn cập nhật mọi [[Wikilinks]] -------------------------
    def rename_note(self, note_id_or_title: str, new_title: str) -> Dict[str, Any]:
        """Đổi tên ghi chú an toàn kiểu Obsidian: tự động cập nhật mọi `[[Tên Cũ]]` → `[[Tên Mới]]` trên toàn bộ ghi chú."""
        clean_new = nfc(new_title or "").strip()[:160]
        if not clean_new:
            raise ValueError("Tiêu đề mới không được để trống.")
        cur = self.get_note(note_id_or_title)
        if not cur:
            raise KeyError(f"Không tìm thấy ghi chú `{note_id_or_title}`.")
        nid = str(cur["note_id"])
        old_title = str(cur["title"])
        if old_title == clean_new:
            return {"ok": True, "note": cur, "old_title": old_title, "new_title": clean_new, "updated_notes_count": 0, "updated_note_ids": []}

        now = now_utc_iso()
        updated_ids: List[str] = []
        total_replacements = 0
        with self.db._lock:
            self.db._conn.execute("UPDATE notes SET title = ?, updated_at = ? WHERE note_id = ?", (clean_new, now, nid))
            all_notes = self.db._conn.execute("SELECT note_id, title, body_md, aliases_json, tags_json FROM notes").fetchall()
            for r in all_notes:
                body = str(r["body_md"] or "")
                new_body, cnt = _rewrite_wikilinks_on_rename(body, old_title, clean_new)
                if cnt > 0:
                    parsed = parse_markdown_knowledge(new_body)
                    self.db._conn.execute(
                        "UPDATE notes SET body_md = ?, links_json = ?, word_count = ?, updated_at = ? WHERE note_id = ?",
                        (new_body, json.dumps(parsed["links"], ensure_ascii=False), parsed["word_count"], now, r["note_id"]),
                    )
                    updated_ids.append(str(r["note_id"]))
                    total_replacements += cnt
            self.db._conn.commit()

        # Re-index FTS & links cho ghi chú đổi tên và mọi ghi chú bị sửa link
        maps = self._build_resolution_maps()
        for affected in [nid, *updated_ids]:
            with self.db._lock:
                ar = self.db._conn.execute("SELECT note_id, title, body_md, aliases_json, tags_json FROM notes WHERE note_id = ?", (affected,)).fetchone()
            if ar:
                self._sync_note_fts(
                    str(ar["note_id"]),
                    str(ar["title"]),
                    json.loads(ar["aliases_json"] or "[]"),
                    json.loads(ar["tags_json"] or "[]"),
                    str(ar["body_md"] or ""),
                )
                self.sync_note_links(str(ar["note_id"]), maps=maps)

        return {
            "ok": True,
            "note": self.get_note(nid),
            "old_title": old_title,
            "new_title": clean_new,
            "updated_notes_count": len(updated_ids),
            "total_replacements": total_replacements,
            "updated_note_ids": updated_ids,
        }

    # -- Đề cập chưa liên kết (Unlinked Mentions) + Chuyển đổi 1 chạm -------
    def find_unlinked_mentions(self, kind: str, node_id: str, limit: int = 25) -> List[Dict[str, Any]]:
        """Tìm các ghi chú có nhắc tới tiêu đề/bí danh của nút hiện tại nhưng chưa đặt trong `[[...]]`."""
        terms: List[str] = []
        exclude_note_id = ""
        if kind == "note":
            exclude_note_id = node_id
            with self.db._lock:
                r = self.db._conn.execute("SELECT title, aliases_json FROM notes WHERE note_id = ?", (node_id,)).fetchone()
            if not r:
                return []
            terms.append(str(r["title"]))
            with contextlib.suppress(Exception):
                terms.extend(str(a) for a in json.loads(r["aliases_json"] or "[]"))
        elif kind == "doc":
            doc = self.db.get_document(node_id)
            if not doc:
                return []
            nm = str(doc.get("name") or "")
            stem = Path(nm).stem
            if stem:
                terms.append(stem)
            cit = self.astore.get_citation(str(doc.get("doc_uid") or node_id))
            if cit and cit.get("cite_key"):
                terms.append(str(cit["cite_key"]))
        else:
            return []

        clean_terms = [t.strip() for t in terms if len(t.strip()) >= 3]
        if not clean_terms:
            return []

        with self.db._lock:
            notes = self.db._conn.execute("SELECT note_id, title, body_md, updated_at FROM notes").fetchall()

        mentions: List[Dict[str, Any]] = []
        for nr in notes:
            if str(nr["note_id"]) == exclude_note_id:
                continue
            body = nfc(str(nr["body_md"] or ""))
            if not body:
                continue
            _, body_no_fm = parse_yaml_frontmatter(body)
            masked = _mask_code_preserve_offsets(body_no_fm)
            # Che luôn các [[...]] hiện có để chỉ bắt phần CHƯA liên kết
            chars = list(masked)
            for wm in _WIKILINK_FULL_RE.finditer(masked):
                for idx in range(wm.start(), wm.end()):
                    if chars[idx] != "\n":
                        chars[idx] = " "
            unlinked_view = "".join(chars)

            for term in clean_terms:
                pat = re.compile(r"(?<!\w)" + re.escape(term) + r"(?!\w)", re.IGNORECASE)
                found = pat.search(unlinked_view)
                if found:
                    snippet = _extract_snippet(body_no_fm, found.start(), found.end())
                    mentions.append(
                        {
                            "source_note_id": str(nr["note_id"]),
                            "source_title": str(nr["title"]),
                            "matched_term": term,
                            "context_snippet": snippet[:280],
                            "updated_at": str(nr["updated_at"]),
                        }
                    )
                    break
            if len(mentions) >= limit:
                break
        return mentions

    def convert_unlinked_mention(self, source_note_id: str, target_title: str, *, matched_term: str = "") -> Dict[str, Any]:
        """Chuyển đổi 1 đề cập chưa liên kết trong `source_note_id` thành `[[Target]]` (hoặc `[[Target|Term]]`)."""
        with self.db._lock:
            row = self.db._conn.execute("SELECT * FROM notes WHERE note_id = ?", (source_note_id,)).fetchone()
        if not row:
            raise KeyError(f"Không tìm thấy ghi chú nguồn `{source_note_id}`.")
        body = nfc(str(row["body_md"] or ""))
        term = nfc(matched_term or target_title).strip()
        target_clean = nfc(target_title).strip()
        if not term or not target_clean:
            raise ValueError("Thiếu từ khóa cần chuyển thành liên kết.")

        fm_match = _FRONTMATTER_RE.match(body)
        offset = fm_match.end() if fm_match else 0
        body_part = body[offset:]
        masked = _mask_code_preserve_offsets(body_part)
        chars = list(masked)
        for wm in _WIKILINK_FULL_RE.finditer(masked):
            for idx in range(wm.start(), wm.end()):
                if chars[idx] != "\n":
                    chars[idx] = " "
        unlinked_view = "".join(chars)
        pat = re.compile(r"(?<!\w)" + re.escape(term) + r"(?!\w)", re.IGNORECASE)
        m = pat.search(unlinked_view)
        if not m:
            return {"ok": False, "error": f"Không tìm thấy đề cập chưa liên kết `{term}` trong ghi chú `{row['title']}`."}

        orig_slice = body_part[m.start() : m.end()]
        replacement = f"[[{target_clean}]]" if normalize_key(orig_slice) == normalize_key(target_clean) else f"[[{target_clean}|{orig_slice}]]"
        new_body = body[:offset] + body_part[: m.start()] + replacement + body_part[m.end() :]
        updated = self.upsert_note(
            str(row["title"]),
            new_body,
            doc_uid_or_item_id=str(row["doc_uid"] or ""),
            note_type=str(row["note_type"] or ""),
            note_id=source_note_id,
        )
        return {"ok": True, "replacement": replacement, "note": updated}

    # -- Auto-MOC -----------------------------------------------------------
    def generate_moc_note(
        self,
        title: str,
        *,
        tag: str = "",
        branch: str = "",
        topic: str = "",
        save: bool = True,
    ) -> Dict[str, Any]:
        """Tự động tổng hợp Bản đồ Tri thức (Map of Content — MOC) gom mọi ghi chú & tài liệu cùng chủ đề/thẻ/nhánh."""
        clean_title = nfc(title or "").strip() or f"MOC — {tag or branch or topic or 'Tổng Hợp'}"
        if not clean_title.upper().startswith("MOC"):
            clean_title = f"MOC — {clean_title}"

        notes = self.list_notes(tag=tag, q=topic, limit=120)
        bases = self.astore.bases_view(branch=branch or None, tag=tag or None, limit=120)
        docs = bases.get("items", [])
        if topic.strip():
            tn = normalize_key(topic)
            docs = [d for d in docs if tn in normalize_key(d.get("name", "")) or tn in normalize_key(d.get("parent_path", ""))]

        moc_tags = ["second-brain/moc"]
        if tag.strip():
            moc_tags.append(normalize_tag_name(tag))

        lines = [
            "---",
            "type: moc",
            f"tags: [{', '.join(moc_tags)}]",
            "---",
            "",
            f"Bản đồ tri thức tổng hợp tự động cho **{clean_title}** (`{len(notes)}` ghi chú · `{len(docs)}` tài liệu).",
            "",
        ]
        if notes:
            lines.append(f"## Ghi chú liên quan ({len(notes)})")
            by_nt: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
            for n in notes:
                if normalize_key(n["title"]) == normalize_key(clean_title):
                    continue
                by_nt[n.get("note_type") or "permanent"].append(n)
            for nt, group in sorted(by_nt.items()):
                lines.append(f"### Nhóm `{nt}`")
                lines.extend(f"- part_of:: [[{n['title']}]]" for n in group[:40])
                lines.append("")
        if docs:
            lines.append(f"## Tài liệu kho ({len(docs)})")
            for d in docs[:50]:
                stem = Path(str(d.get("name") or "")).stem or str(d.get("name") or "")
                cit_hint = f" (`{d['cite_key']}`)" if d.get("cite_key") else ""
                lines.append(f"- references:: [[{stem}]]{cit_hint} — `{d.get('parent_path') or '/'}`")
            lines.append("")

        body_md = "\n".join(lines).strip() + "\n"
        if not save:
            return {"ok": True, "saved": False, "title": clean_title, "body_md": body_md, "note_count": len(notes), "doc_count": len(docs)}
        note = self.upsert_note(clean_title, body_md, note_type="moc", tags=moc_tags, folder_path="MOC")
        return {"ok": True, "saved": True, "note": note, "note_count": len(notes), "doc_count": len(docs)}

    # -- Xây dựng lại toàn bộ đồ thị & đồng bộ tệp .md trong kho cục bộ -----
    def rebuild_graph(self, *, scan_vault_md: bool = False) -> Dict[str, Any]:
        """Quét lại toàn bộ Ghi chú, Highlight (và tùy chọn tệp `.md` trong kho cục bộ) để tái lập `knowledge_links` & `notes_fts`."""
        imported_md = 0
        if scan_vault_md:
            act = sc.active_vault()
            if act and act.source_kind == "local":
                root = Path(act.root)
                if root.is_dir():
                    skip_dirs = {".git", ".obsidian", ".kas_quarantine", "__pycache__", "node_modules"}
                    for md_file in root.rglob("*.md"):
                        if any(part in skip_dirs for part in md_file.parts):
                            continue
                        try:
                            rel = md_file.relative_to(root).as_posix()
                            text = md_file.read_text(encoding="utf-8", errors="replace")
                            title = md_file.stem
                            folder = md_file.parent.relative_to(root).as_posix()
                            folder = "" if folder == "." else folder
                            with self.db._lock:
                                existing = self.db._conn.execute(
                                    "SELECT note_id FROM notes WHERE obsidian_rel_path = ? OR LOWER(title) = LOWER(?) LIMIT 1",
                                    (rel, title),
                                ).fetchone()
                            nid = str(existing["note_id"]) if existing else None
                            self.upsert_note(title, text, folder_path=folder, obsidian_rel_path=rel, note_id=nid)
                            imported_md += 1
                        except OSError:
                            continue

        maps = self._build_resolution_maps()
        note_edges = 0
        with self.db._lock:
            all_notes = self.db._conn.execute("SELECT note_id, title, body_md, aliases_json, tags_json FROM notes").fetchall()
        for nr in all_notes:
            self._sync_note_fts(
                str(nr["note_id"]),
                str(nr["title"]),
                json.loads(nr["aliases_json"] or "[]"),
                json.loads(nr["tags_json"] or "[]"),
                str(nr["body_md"] or ""),
            )
            note_edges += self.sync_note_links(str(nr["note_id"]), maps=maps)
        ann_edges = self.sync_annotation_links(maps=maps)
        return {
            "ok": True,
            "notes_indexed": len(all_notes),
            "imported_vault_md": imported_md,
            "note_edges": note_edges,
            "annotation_edges": ann_edges,
        }

    # -- Nhập / Xuất 2 chiều Obsidian Vault ---------------------------------
    def export_obsidian_vault(self, out_dir: Path, *, include_doc_digests: bool = True) -> Dict[str, Any]:
        """Xuất toàn bộ Second Brain KAS (ghi chú + frontmatter + backlinks + đồ thị JSON) sang thư mục Obsidian Vault."""
        from karius_academic_system.ops.reader_notes import _safe_md_filename, export_document_annotations_markdown

        root = Path(out_dir).expanduser().resolve()
        root.mkdir(parents=True, exist_ok=True)
        written: List[str] = []

        notes = self.list_notes(limit=1000)
        for n in notes:
            full = self.get_note(n["note_id"]) or n
            sub = str(full.get("folder_path") or "").strip("/")
            target_dir = (root / sub) if sub else root
            target_dir.mkdir(parents=True, exist_ok=True)
            fname = _safe_md_filename(full["title"])
            p = target_dir / fname

            raw_body = str(full.get("body_md") or "").strip()
            has_fm = bool(_FRONTMATTER_RE.match(raw_body))
            if not has_fm:
                fm_lines = [
                    "---",
                    f'note_id: "{full["note_id"]}"',
                    f'type: "{full.get("note_type", "permanent")}"',
                ]
                if full.get("doc_uid"):
                    fm_lines.append(f'doc_uid: "{full["doc_uid"]}"')
                if full.get("aliases"):
                    fm_lines.append("aliases: [" + ", ".join(f'"{a}"' for a in full["aliases"]) + "]")
                if full.get("tags"):
                    fm_lines.append("tags: [" + ", ".join(full["tags"]) + "]")
                fm_lines.append(f'updated_at: "{full.get("updated_at", "")}"')
                fm_lines.append("---\n")
                content = "\n".join(fm_lines) + f"# {full['title']}\n\n{raw_body}\n"
            else:
                content = raw_body + "\n"

            backlinks = full.get("backlinks") or []
            if backlinks and "## Liên kết ngược (Backlinks)" not in content:
                content += "\n## Liên kết ngược (Backlinks)\n" + "\n".join(
                    f"- [[{b['title']}]] (`{b.get('relation', 'wikilink')}`)" for b in backlinks
                ) + "\n"
            p.write_text(content, encoding="utf-8")
            written.append(str(p))

        if include_doc_digests:
            with self.db._lock:
                ann_docs = [r["doc_uid"] for r in self.db._conn.execute("SELECT DISTINCT doc_uid FROM annotations WHERE doc_uid != ''").fetchall()]
            if ann_docs:
                dig_dir = root / "Highlights"
                dig_dir.mkdir(parents=True, exist_ok=True)
                for uid in ann_docs:
                    digest = export_document_annotations_markdown(uid)
                    if digest.get("ok"):
                        dp = dig_dir / digest["filename"]
                        dp.write_text(digest["markdown"], encoding="utf-8")
                        written.append(str(dp))

        # Xuất kèm ảnh chụp đồ thị JSON (`.kas_knowledge_graph.json`)
        graph_snap = self.build_graph(include_docs=True, include_notes=True, include_unresolved=True)
        meta_file = root / ".kas_knowledge_graph.json"
        meta_file.write_text(json.dumps(graph_snap, ensure_ascii=False, indent=2), encoding="utf-8")
        written.append(str(meta_file))

        return {"ok": True, "obsidian_dir": str(root), "written_count": len(written), "files": written}

    def import_obsidian_vault(self, src_dir: Path) -> Dict[str, Any]:
        """Nhập một thư mục Obsidian Vault (`.md` + frontmatter + `[[Wikilinks]]` + `#tags`) vào Second Brain KAS."""
        root = Path(src_dir).expanduser().resolve()
        if not root.is_dir():
            return {"ok": False, "error": f"Không tìm thấy thư mục Obsidian: `{root}`."}

        skip_dirs = {".obsidian", ".git", ".trash", ".kas_quarantine"}
        md_files = [p for p in sorted(root.rglob("*.md")) if not any(part in skip_dirs for part in p.parts)]
        imported_ids: List[str] = []
        for p in md_files:
            rel = p.relative_to(root).as_posix()
            folder = p.parent.relative_to(root).as_posix()
            folder = "" if folder == "." else folder
            body = p.read_text(encoding="utf-8", errors="replace")
            fm, _ = parse_yaml_frontmatter(body)
            title = str(fm.get("title") or p.stem).strip()
            with self.db._lock:
                existing = self.db._conn.execute(
                    "SELECT note_id FROM notes WHERE obsidian_rel_path = ? OR LOWER(title) = LOWER(?) LIMIT 1",
                    (rel, title),
                ).fetchone()
            nid = str(existing["note_id"]) if existing else (str(fm.get("note_id") or "").strip() or None)
            note = self.upsert_note(title, body, folder_path=folder, obsidian_rel_path=rel, note_id=nid)
            imported_ids.append(str(note["note_id"]))

        # Đồng bộ lượt 2 để phân giải chính xác mọi [[Wikilinks]] chéo giữa các ghi chú vừa nhập
        rebuild = self.rebuild_graph(scan_vault_md=False)
        return {
            "ok": True,
            "source_dir": str(root),
            "imported_count": len(imported_ids),
            "note_ids": imported_ids,
            "graph": rebuild,
        }
