"""Đồng bộ 2 chiều Obsidian Vault, `.base` (Obsidian Bases), `.canvas` (JSON Canvas 1.0), Đổi tên cập nhật Wikilinks, Unlinked Mentions, Auto-MOC & Rebuild Graph (KAS)."""

from __future__ import annotations

import contextlib
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Sequence, Tuple

from karius_academic_system import core as sc
from karius_academic_system.core.utils import nfc, now_utc_iso
from karius_academic_system.ops.kg import parser as _kgp
from karius_academic_system.ops.kg._obsidian_formats import (
    parse_obsidian_base,
    parse_obsidian_canvas,
    sync_obsidian_base,
    sync_obsidian_canvas,
)
from karius_academic_system.store.academic_store import AcademicStore
from karius_academic_system.store.sqlite_store import StorageDB


class KGObsidianSyncMixin:
    """Mixin đồng bộ Obsidian Vault 2 chiều, đổi tên an toàn, phát hiện/chuyển đổi đề cập chưa liên kết & tự sinh MOC."""

    db: StorageDB
    astore: AcademicStore

    if TYPE_CHECKING:
        def get_note(self, note_id_or_title: str) -> Optional[Dict[str, Any]]: ...
        def upsert_note(self, title: str, body_md: str, *, doc_uid_or_item_id: str = "", note_type: str = "", aliases: Optional[Sequence[str]] = None, tags: Optional[Sequence[str]] = None, properties: Optional[Dict[str, Any]] = None, folder_path: str = "", is_pinned: Optional[bool] = None, daily_date: str = "", obsidian_rel_path: str = "", note_id: Optional[str] = None) -> Dict[str, Any]: ...
        def list_notes(self, *, note_type: str = "", tag: str = "", q: str = "", pinned_only: bool = False, doc_uid_or_item_id: str = "", folder_path: str = "", limit: int = 200) -> List[Dict[str, Any]]: ...
        def _build_resolution_maps(self) -> Dict[str, Any]: ...
        def _sync_note_fts(self, note_id: str, title: str, aliases: Sequence[str], tags: Sequence[str], body_md: str) -> None: ...
        def sync_note_links(self, note_id: str, *, maps: Optional[Dict[str, Any]] = None) -> int: ...
        def sync_annotation_links(self, ann_id: Optional[str] = None, *, maps: Optional[Dict[str, Any]] = None) -> int: ...
        def build_graph(self, *, center: str = "", depth: int = 2, include_docs: bool = True, include_notes: bool = True, include_tags: bool = False, include_unresolved: bool = True, include_semantic: bool = False, note_type: str = "", tag: str = "", q: str = "", max_nodes: int = 350) -> Dict[str, Any]: ...

    def rename_note(self, note_id_or_title: str, new_title: str) -> Dict[str, Any]:
        """Đổi tên ghi chú an toàn kiểu Obsidian: tự động cập nhật mọi `[[Tên Cũ]]` -> `[[Tên Mới]]` trên toàn bộ ghi chú."""
        clean_new = nfc(new_title or "").strip()[:160]
        if not clean_new:
            raise ValueError("Tiêu đề mới không được để trống.")
        if not (cur := self.get_note(note_id_or_title)):
            raise KeyError(f"Không tìm thấy ghi chú `{note_id_or_title}`.")
        nid, old_title = str(cur["note_id"]), str(cur["title"])
        if old_title == clean_new:
            return {"ok": True, "note": cur, "old_title": old_title, "new_title": clean_new, "updated_notes_count": 0, "updated_note_ids": []}
        now, updated_ids, total_replacements = now_utc_iso(), [], 0
        with self.db._lock:
            self.db._conn.execute("UPDATE notes SET title = ?, updated_at = ? WHERE note_id = ?", (clean_new, now, nid))
            for r in self.db._conn.execute("SELECT note_id, title, body_md, aliases_json, tags_json FROM notes").fetchall():
                new_body, cnt = _kgp._rewrite_wikilinks_on_rename(str(r["body_md"] or ""), old_title, clean_new)
                if cnt > 0:
                    parsed = _kgp.parse_markdown_knowledge(new_body)
                    self.db._conn.execute("UPDATE notes SET body_md = ?, links_json = ?, word_count = ?, updated_at = ? WHERE note_id = ?", (new_body, json.dumps(parsed["links"], ensure_ascii=False), parsed["word_count"], now, r["note_id"]))
                    updated_ids.append(str(r["note_id"]))
                    total_replacements += cnt
            self.db._conn.commit()
        maps = self._build_resolution_maps()
        for affected in [nid, *updated_ids]:
            with self.db._lock:
                ar = self.db._conn.execute("SELECT note_id, title, body_md, aliases_json, tags_json FROM notes WHERE note_id = ?", (affected,)).fetchone()
            if ar:
                self._sync_note_fts(str(ar["note_id"]), str(ar["title"]), json.loads(ar["aliases_json"] or "[]"), json.loads(ar["tags_json"] or "[]"), str(ar["body_md"] or ""))
                self.sync_note_links(str(ar["note_id"]), maps=maps)
        return {"ok": True, "note": self.get_note(nid), "old_title": old_title, "new_title": clean_new, "updated_notes_count": len(updated_ids), "total_replacements": total_replacements, "updated_note_ids": updated_ids}

    @staticmethod
    def _mask_wikilinks_view(body_text: str) -> str:
        masked = _kgp._mask_code_preserve_offsets(body_text)
        chars = list(masked)
        for wm in _kgp._WIKILINK_FULL_RE.finditer(masked):
            for idx in range(wm.start(), wm.end()):
                if chars[idx] != "\n":
                    chars[idx] = " "
        return "".join(chars)

    def _collect_mention_terms(self, kind: str, node_id: str) -> Tuple[List[str], str]:
        terms: List[str] = []
        if kind == "note":
            with self.db._lock:
                r = self.db._conn.execute("SELECT title, aliases_json FROM notes WHERE note_id = ?", (node_id,)).fetchone()
            if not r:
                return [], node_id
            terms.append(str(r["title"]))
            with contextlib.suppress(Exception):
                terms.extend(str(a) for a in json.loads(r["aliases_json"] or "[]"))
            return [t.strip() for t in terms if len(t.strip()) >= 3], node_id
        if kind == "doc" and (doc := self.db.get_document(node_id)):
            if stem := Path(str(doc.get("name") or "")).stem:
                terms.append(stem)
            if (cit := self.astore.get_citation(str(doc.get("doc_uid") or node_id))) and cit.get("cite_key"):
                terms.append(str(cit["cite_key"]))
            return [t.strip() for t in terms if len(t.strip()) >= 3], ""
        return [], ""

    def find_unlinked_mentions(self, kind: str, node_id: str, limit: int = 25) -> List[Dict[str, Any]]:
        """Tìm các ghi chú có nhắc tới tiêu đề/bí danh của nút hiện tại nhưng chưa đặt trong `[[...]]`."""
        clean_terms, exclude_note_id = self._collect_mention_terms(kind, node_id)
        if not clean_terms:
            return []
        term_pats = [(term, re.compile(r"(?<!\w)" + re.escape(term) + r"(?!\w)", re.IGNORECASE)) for term in clean_terms]
        with self.db._lock:
            notes = self.db._conn.execute("SELECT note_id, title, body_md, updated_at FROM notes").fetchall()
        mentions: List[Dict[str, Any]] = []
        for nr in notes:
            if str(nr["note_id"]) == exclude_note_id or not (body := nfc(str(nr["body_md"] or ""))):
                continue
            _, body_no_fm = _kgp.parse_yaml_frontmatter(body)
            unlinked_view = self._mask_wikilinks_view(body_no_fm)
            for term, pat in term_pats:
                if found := pat.search(unlinked_view):
                    mentions.append({"source_note_id": str(nr["note_id"]), "source_title": str(nr["title"]), "matched_term": term, "context_snippet": _kgp._extract_snippet(body_no_fm, found.start(), found.end())[:280], "updated_at": str(nr["updated_at"])})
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
        term, target_clean = nfc(matched_term or target_title).strip(), nfc(target_title).strip()
        if not term or not target_clean:
            raise ValueError("Thiếu từ khóa cần chuyển thành liên kết.")
        fm, body_part = _kgp.parse_yaml_frontmatter(body)
        offset = (len(body) - len(body_part)) if fm else 0
        body_part = body[offset:]
        m = re.compile(r"(?<!\w)" + re.escape(term) + r"(?!\w)", re.IGNORECASE).search(self._mask_wikilinks_view(body_part))
        if not m:
            return {"ok": False, "error": f"Không tìm thấy đề cập chưa liên kết `{term}` trong ghi chú `{row['title']}`."}
        orig_slice = body_part[m.start() : m.end()]
        replacement = f"[[{target_clean}]]" if _kgp.normalize_key(orig_slice) == _kgp.normalize_key(target_clean) else f"[[{target_clean}|{orig_slice}]]"
        updated = self.upsert_note(str(row["title"]), body[:offset] + body_part[: m.start()] + replacement + body_part[m.end() :], doc_uid_or_item_id=str(row["doc_uid"] or ""), note_type=str(row["note_type"] or ""), note_id=source_note_id)
        return {"ok": True, "replacement": replacement, "note": updated}

    def generate_moc_note(self, title: str, *, tag: str = "", branch: str = "", topic: str = "", save: bool = True) -> Dict[str, Any]:
        """Tự động tổng hợp Bản đồ Tri thức (Map of Content -- MOC) gom mọi ghi chú & tài liệu cùng chủ đề/thẻ/nhánh."""
        clean_title = nfc(title or "").strip() or f"MOC — {tag or branch or topic or 'Tổng Hợp'}"
        if not clean_title.upper().startswith("MOC"):
            clean_title = f"MOC — {clean_title}"
        notes = self.list_notes(tag=tag, q=topic, limit=120)
        docs = self.astore.bases_view(branch=branch or None, tag=tag or None, limit=120).get("items", [])
        if topic.strip():
            tn = _kgp.normalize_key(topic)
            docs = [d for d in docs if tn in _kgp.normalize_key(d.get("name", "")) or tn in _kgp.normalize_key(d.get("parent_path", ""))]
        moc_tags = ["second-brain/moc"] + ([_kgp.normalize_tag_name(tag)] if tag.strip() else [])
        lines = ["---", "type: moc", f"tags: [{', '.join(moc_tags)}]", "---", "", f"Bản đồ tri thức tổng hợp tự động cho **{clean_title}** (`{len(notes)}` ghi chú · `{len(docs)}` tài liệu).", ""]
        if notes:
            lines.append(f"## Ghi chú liên quan ({len(notes)})")
            by_nt: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
            for n in notes:
                if _kgp.normalize_key(n["title"]) != _kgp.normalize_key(clean_title):
                    by_nt[n.get("note_type") or "permanent"].append(n)
            for nt, group in sorted(by_nt.items()):
                lines.extend([f"### Nhóm `{nt}`", *(f"- part_of:: [[{n['title']}]]" for n in group[:40]), ""])
        if docs:
            lines.append(f"## Tài liệu kho ({len(docs)})")
            for d in docs[:50]:
                stem, ck = Path(str(d.get("name") or "")).stem or str(d.get("name") or ""), d.get("cite_key")
                lines.append(f"- references:: [[{stem}]]{f' (`{ck}`)' if ck else ''} — `{d.get('parent_path') or '/'}`")
            lines.append("")
        body_md = "\n".join(lines).strip() + "\n"
        if not save:
            return {"ok": True, "saved": False, "title": clean_title, "body_md": body_md, "note_count": len(notes), "doc_count": len(docs)}
        return {"ok": True, "saved": True, "note": self.upsert_note(clean_title, body_md, note_type="moc", tags=moc_tags, folder_path="MOC"), "note_count": len(notes), "doc_count": len(docs)}

    @staticmethod
    def _is_safe_vault_md(root: Path, candidate: Path) -> bool:
        try:
            resolved = candidate.resolve(strict=True)
            return resolved.is_file() and resolved.is_relative_to(root)
        except OSError:
            return False

    def _find_existing_obsidian_note_id(self, rel: str, folder_clean: str, title: str) -> Optional[str]:
        with self.db._lock:
            existing = self.db._conn.execute(
                "SELECT note_id FROM notes WHERE obsidian_rel_path = ? LIMIT 1",
                (rel,),
            ).fetchone()
            if existing is None:
                existing = self.db._conn.execute(
                    "SELECT note_id FROM notes WHERE (obsidian_rel_path IS NULL OR obsidian_rel_path = '') "
                    "AND COALESCE(folder_path, '') = ? AND LOWER(title) = LOWER(?) LIMIT 1",
                    (folder_clean, title),
                ).fetchone()
        return str(existing["note_id"]) if existing else None

    def rebuild_graph(self, *, scan_vault_md: bool = False) -> Dict[str, Any]:
        """Quét lại toàn bộ Ghi chú, Highlight (và tùy chọn tệp `.md` trong kho cục bộ) để tái lập `knowledge_links` & `notes_fts`."""
        imported_md = 0
        if scan_vault_md and (act := sc.active_vault()) and act.source_kind == "local" and (root := Path(act.root).expanduser().resolve()).is_dir():
            skip_dirs = {".git", ".obsidian", ".kas_quarantine", "__pycache__", "node_modules"}
            for md_file in root.rglob("*.md"):
                if any(part in skip_dirs for part in md_file.relative_to(root).parts) or not self._is_safe_vault_md(root, md_file):
                    continue
                with contextlib.suppress(OSError):
                    rel = nfc(md_file.relative_to(root).as_posix())
                    folder = nfc(md_file.parent.relative_to(root).as_posix())
                    folder_clean = "" if folder == "." else folder
                    existing_id = self._find_existing_obsidian_note_id(rel, folder_clean, md_file.stem)
                    self.upsert_note(md_file.stem, md_file.read_text(encoding="utf-8", errors="replace"), folder_path=folder_clean, obsidian_rel_path=rel, note_id=existing_id)
                    imported_md += 1
        maps, note_edges = self._build_resolution_maps(), 0
        with self.db._lock:
            all_notes = self.db._conn.execute("SELECT note_id, title, body_md, aliases_json, tags_json FROM notes").fetchall()
        for nr in all_notes:
            self._sync_note_fts(str(nr["note_id"]), str(nr["title"]), json.loads(nr["aliases_json"] or "[]"), json.loads(nr["tags_json"] or "[]"), str(nr["body_md"] or ""))
            note_edges += self.sync_note_links(str(nr["note_id"]), maps=maps)
        return {"ok": True, "notes_indexed": len(all_notes), "imported_vault_md": imported_md, "note_edges": note_edges, "annotation_edges": self.sync_annotation_links(maps=maps)}

    @staticmethod
    def _safe_export_subdir(root: Path, folder_path: str) -> Path:
        raw = str(folder_path or "").replace("\\", "/").strip().strip("/")
        if not raw:
            return root
        if "\x00" in raw:
            raise ValueError(f"Unsafe folder_path rejected during Obsidian export: {folder_path!r}")
        parts = [seg.strip() for seg in raw.split("/") if seg.strip() and seg.strip() != "."]
        if any(seg == ".." or ":" in seg for seg in parts):
            raise ValueError(f"Path traversal in folder_path rejected during Obsidian export: {folder_path!r}")
        target_dir = (root.joinpath(*parts) if parts else root).resolve()
        if not target_dir.is_relative_to(root):
            raise ValueError(f"Resolved export directory escapes Obsidian root: {folder_path!r}")
        return target_dir

    def export_obsidian_vault(self, out_dir: Path, *, include_doc_digests: bool = True) -> Dict[str, Any]:
        """Xuất toàn bộ Second Brain KAS (ghi chú + frontmatter + backlinks + đồ thị JSON) sang thư mục Obsidian Vault."""
        from karius_academic_system.ops.reader_notes import _safe_md_filename, export_document_annotations_markdown

        root = Path(out_dir).expanduser().resolve()
        root.mkdir(parents=True, exist_ok=True)
        written: List[str] = []
        for n in self.list_notes(limit=1000):
            full = self.get_note(n["note_id"]) or n
            target_dir = self._safe_export_subdir(root, str(full.get("folder_path") or ""))
            p = (target_dir / _safe_md_filename(full["title"])).resolve()
            if not p.is_relative_to(root):
                raise ValueError(f"Resolved note export path escapes Obsidian root: {p}")
            target_dir.mkdir(parents=True, exist_ok=True)
            raw_body = str(full.get("body_md") or "").strip()
            existing_fm, _ = _kgp.parse_yaml_frontmatter(raw_body)
            if not existing_fm:
                fm_lines = ["---", f'note_id: "{full["note_id"]}"', f'type: "{full.get("note_type", "permanent")}"']
                fm_lines.extend(line for cond, line in ((full.get("doc_uid"), f'doc_uid: "{full.get("doc_uid")}"'), (full.get("aliases"), "aliases: [" + ", ".join(f'"{a}"' for a in (full.get("aliases") or [])) + "]"), (full.get("tags"), "tags: [" + ", ".join(full.get("tags") or []) + "]")) if cond)
                content = "\n".join([*fm_lines, f'updated_at: "{full.get("updated_at", "")}"', "---\n"]) + f"# {full['title']}\n\n{raw_body}\n"
            else:
                content = raw_body + "\n"
            if (backlinks := full.get("backlinks") or []) and "## Liên kết ngược (Backlinks)" not in content:
                content += "\n## Liên kết ngược (Backlinks)\n" + "\n".join(f"- [[{b['title']}]] (`{b.get('relation', 'wikilink')}`)" for b in backlinks) + "\n"
            p.write_text(content, encoding="utf-8")
            written.append(str(p))
        if include_doc_digests:
            with self.db._lock:
                ann_docs = [r["doc_uid"] for r in self.db._conn.execute("SELECT DISTINCT doc_uid FROM annotations WHERE doc_uid != ''").fetchall()]
            if ann_docs:
                dig_dir = root / "Highlights"
                dig_dir.mkdir(parents=True, exist_ok=True)
                for uid in ann_docs:
                    if (digest := export_document_annotations_markdown(uid)).get("ok"):
                        dp = dig_dir / digest["filename"]
                        dp.write_text(digest["markdown"], encoding="utf-8")
                        written.append(str(dp))
        meta_file = root / ".kas_knowledge_graph.json"
        meta_file.write_text(json.dumps(self.build_graph(include_docs=True, include_notes=True, include_unresolved=True), ensure_ascii=False, indent=2), encoding="utf-8")
        written.append(str(meta_file))
        return {"ok": True, "obsidian_dir": str(root), "written_count": len(written), "files": written}

    def import_obsidian_vault(self, src_dir: Path) -> Dict[str, Any]:
        """Nhập một thư mục Obsidian Vault (`.md` + frontmatter + `[[Wikilinks]]` + `#tags`) vào Second Brain KAS."""
        root = Path(src_dir).expanduser().resolve()
        if not root.is_dir():
            return {"ok": False, "error": f"Không tìm thấy thư mục Obsidian: `{root}`."}
        skip_dirs = {".obsidian", ".git", ".trash", ".kas_quarantine"}
        imported_ids: List[str] = []
        for p in sorted(root.rglob("*.md")):
            if any(part in skip_dirs for part in p.relative_to(root).parts) or not self._is_safe_vault_md(root, p):
                continue
            rel = nfc(p.relative_to(root).as_posix())
            folder = nfc(p.parent.relative_to(root).as_posix())
            folder_clean = "" if folder == "." else folder
            body = p.read_text(encoding="utf-8", errors="replace")
            fm, _ = _kgp.parse_yaml_frontmatter(body)
            title = str(fm.get("title") or p.stem).strip()
            existing_id = self._find_existing_obsidian_note_id(rel, folder_clean, title)
            nid = existing_id if existing_id else (str(fm.get("note_id") or "").strip() or None)
            imported_ids.append(str(self.upsert_note(title, body, folder_path=folder_clean, obsidian_rel_path=rel, note_id=nid)["note_id"]))
        return {"ok": True, "source_dir": str(root), "imported_count": len(imported_ids), "note_ids": imported_ids, "graph": self.rebuild_graph(scan_vault_md=False)}


__all__ = ["KGObsidianSyncMixin", "parse_obsidian_base", "parse_obsidian_canvas", "sync_obsidian_base", "sync_obsidian_canvas"]
