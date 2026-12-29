"""Reader Studio & Ghi chú Học thuật tương thích Obsidian (`[[Wikilinks]]` + Backlinks + Auto-Link Highlight) — KAS."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from karius_academic_system import core as sc
from karius_academic_system.core.utils import now_utc_iso
from karius_academic_system.ops.citations import format_apa7
from karius_academic_system.ops.kg.weights import get_relation_weight
from karius_academic_system.store.academic_store import AcademicStore
from karius_academic_system.store.sqlite_store import StorageDB

_CALLOUT_BY_COLOR = {
    "yellow": "quote",
    "green": "tip",
    "blue": "info",
    "red": "important",
    "purple": "abstract",
}


def _safe_md_filename(title: str) -> str:
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", sc.nfc(title or "Ghi Chu")).strip()
    clean = re.sub(r"\s+", " ", clean)[:120]
    return (clean or "Ghi Chu") + ".md"


def _ensure_annotation_doc_edge(db: StorageDB, ann: Dict[str, Any]) -> None:
    """Bảo đảm mỗi highlight tạo cạnh `annotates` từ `annotation:<ann_id>` tới `doc:<doc_uid>` trong `knowledge_links`."""
    aid = str(ann.get("ann_id") or "").strip()
    uid = str(ann.get("doc_uid") or "").strip()
    if not aid or not uid:
        return
    loc = str(ann.get("locator") or "highlight")
    quote = str(ann.get("quote_text") or ann.get("note_md") or "").strip()[:240]
    snippet = f"[{loc}] {quote}".strip()[:320]
    now = now_utc_iso()
    weight = get_relation_weight("annotates")
    with db._lock:
        db._conn.execute(
            "DELETE FROM knowledge_links "
            "WHERE source_kind = 'annotation' AND source_id = ? AND target_kind = 'doc' "
            "AND target_id = ? AND relation = 'annotates' AND is_manual = 0",
            (aid, uid),
        )
        db._conn.execute(
            "INSERT INTO knowledge_links("
            "source_kind, source_id, target_kind, target_id, target_raw, target_heading, "
            "alias_text, relation, context_snippet, weight, is_manual, created_at, updated_at"
            ") VALUES ('annotation', ?, 'doc', ?, ?, ?, '', 'annotates', ?, ?, 0, ?, ?)",
            (aid, uid, uid, loc[:120], snippet, weight, now, now),
        )
        db._conn.commit()


def sync_annotation_links(ann_id: Optional[str] = None, *, db: Optional[StorageDB] = None) -> int:
    """Đồng bộ toàn bộ liên kết từ highlight (`annotates` + `[[wikilinks]]` trong ghi chú lề) vào `knowledge_links`."""
    from karius_academic_system.ops.knowledge_graph import KnowledgeGraphEngine

    own_db = db is None
    eff_db = db or StorageDB()
    try:
        kg = KnowledgeGraphEngine(eff_db)
        wikilink_count = kg.sync_annotation_links(ann_id=ann_id)
        with eff_db._lock:
            rows = eff_db._conn.execute(
                "SELECT ann_id, doc_uid, item_id, locator, quote_text, note_md "
                "FROM annotations" + (" WHERE ann_id = ?" if ann_id else ""),
                (ann_id,) if ann_id else (),
            ).fetchall()
        for r in rows:
            _ensure_annotation_doc_edge(eff_db, dict(r))
        return wikilink_count + len(rows)
    finally:
        if own_db:
            eff_db.close()


def upsert_annotation(
    doc_uid_or_item_id: str,
    *,
    locator: str = "",
    quote_text: str = "",
    note_md: str = "",
    color: str = "yellow",
    ann_id: Optional[str] = None,
    db: Optional[StorageDB] = None,
) -> Dict[str, Any]:
    """Lưu hoặc cập nhật highlight/annotation và tự động đồng bộ cạnh `annotates` + `[[wikilinks]]` vào Knowledge Graph."""
    own_db = db is None
    eff_db = db or StorageDB()
    try:
        astore = AcademicStore(eff_db)
        doc = eff_db.get_document(doc_uid_or_item_id)
        uid = str(doc["doc_uid"]) if (doc and doc.get("doc_uid")) else astore.resolve_doc_uid(doc_uid_or_item_id)
        item_id = str(doc.get("item_id") or "") if doc else str(doc_uid_or_item_id)
        ann = eff_db.upsert_annotation(
            uid,
            item_id=item_id,
            locator=locator,
            quote_text=quote_text,
            note_md=note_md,
            color=color,
            ann_id=ann_id,
        )
        synced = sync_annotation_links(ann["ann_id"], db=eff_db)
        return {"ok": True, "annotation": ann, "synced_links": synced}
    finally:
        if own_db:
            eff_db.close()


def delete_annotation(ann_id: str, *, db: Optional[StorageDB] = None) -> Dict[str, Any]:
    """Xóa highlight/annotation và tự động dọn sạch các cạnh `knowledge_links` liên quan."""
    own_db = db is None
    eff_db = db or StorageDB()
    try:
        aid = str(ann_id or "").strip()
        deleted = eff_db.delete_annotation(aid)
        with eff_db._lock:
            eff_db._conn.execute(
                "DELETE FROM knowledge_links WHERE source_kind = 'annotation' AND source_id = ?",
                (aid,),
            )
            eff_db._conn.commit()
        sync_annotation_links(aid, db=eff_db)
        return {"ok": True, "deleted": deleted, "ann_id": aid}
    finally:
        if own_db:
            eff_db.close()


def _build_export_frontmatter(
    name: str,
    uid: str,
    slug: str,
    parent: str,
    status: str,
    progress: float,
    cit: Optional[Dict[str, Any]],
    tags: List[str],
) -> str:
    fm = [
        "---",
        f'title: "{name.replace(chr(34), chr(39))}"',
        f'doc_uid: "{uid}"',
        f'vault: "{slug}"',
        f'source_path: "{parent}"',
        f'reading_status: "{status}"',
        f"reading_progress: {round(progress, 1)}",
    ]
    if cit and cit.get("cite_key"):
        fm.append(f'cite_key: "{cit["cite_key"]}"')
    if cit and cit.get("doi"):
        fm.append(f'doi: "{cit["doi"]}"')
    if tags:
        fm.append("tags:")
        fm.extend(f"  - {tg}" for tg in tags)
    fm.append("---\n")
    return "\n".join(fm)


def export_document_annotations_markdown(doc_uid_or_item_id: str) -> Dict[str, Any]:
    """Xuất toàn bộ highlight, ghi chú lề, trích dẫn và liên kết ngược của 1 tài liệu sang Markdown chuẩn Obsidian."""
    act = sc.active_vault()
    slug = act.slug if act else "active"
    with AcademicStore() as astore:
        doc = astore.db.get_document(doc_uid_or_item_id)
        if not doc:
            return {"ok": False, "error": f"Không tìm thấy tài liệu `{doc_uid_or_item_id}`."}
        uid = str(doc.get("doc_uid") or "") or astore.resolve_doc_uid(doc_uid_or_item_id)
        anns = astore.db.list_annotations(uid)
        tags = [t["name"] for t in astore.get_document_tags(uid)]
        cit = astore.get_citation(uid)
        notes = astore.list_notes(doc_uid_or_item_id=uid)

    name = str(doc.get("name") or doc.get("item_id") or uid)
    parent = str(doc.get("parent_path") or "")
    status = str(doc.get("reading_status") or "unread")
    progress = float(doc.get("reading_progress") or 0.0)

    lines = [
        _build_export_frontmatter(name, uid, slug, parent, status, progress, cit, tags),
        f"# {name}\n",
        f"- **Nguồn KAS:** `kas://vault/{slug}/content/{uid}`",
    ]
    if parent:
        lines.append(f"- **Thư mục:** `{parent}`")
    if cit:
        lines.append(f"- **Trích dẫn (APA 7):** {format_apa7(cit)}")
    lines.append("")

    if anns:
        lines.append(f"## Highlight & Ghi chú lề ({len(anns)})\n")
        for idx, ann in enumerate(anns, start=1):
            loc = ann.get("locator") or "chunk:0"
            callout = _CALLOUT_BY_COLOR.get(str(ann.get("color") or "yellow").lower(), "quote")
            deep_link = f"kas://vault/{slug}/content/{uid}#{loc}"
            lines.append(f"### {idx}. Vị trí `{loc}` · [Mở trang nguồn]({deep_link})")
            if ann.get("quote_text"):
                lines.append(f"> [!{callout}] Trích đoạn (`{loc}`)")
                lines.extend(f"> {qln}" for qln in str(ann["quote_text"]).splitlines())
                lines.append("")
            if ann.get("note_md"):
                lines.append(str(ann["note_md"]).strip())
                lines.append("")
    else:
        lines.append("_Chưa có highlight nào cho tài liệu này._\n")

    if notes:
        lines.append("## Ghi chú Markdown liên kết (`[[Wikilinks]]`)\n")
        lines.extend(f"- [[{n['title']}]] (`{n['note_id']}`)" for n in notes)
        lines.append("")

    return {
        "ok": True,
        "doc_uid": uid,
        "filename": _safe_md_filename(f"Ghi Chu - {Path(name).stem}"),
        "annotation_count": len(anns),
        "note_count": len(notes),
        "markdown": "\n".join(lines).strip() + "\n",
    }


def export_notes_to_obsidian(obsidian_dir: Path, *, doc_uid_or_item_id: Optional[str] = None) -> Dict[str, Any]:
    """Xuất ghi chú `[[Wikilinks]]` và tổng hợp highlight trực tiếp vào thư mục Obsidian Vault."""
    out_dir = Path(obsidian_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    written: List[str] = []

    with AcademicStore() as astore:
        notes = astore.list_notes(doc_uid_or_item_id=doc_uid_or_item_id or "")
        for n in notes:
            full = astore.get_note(n["note_id"]) or n
            p = out_dir / _safe_md_filename(full["title"])
            fm = [
                "---",
                f'note_id: "{full["note_id"]}"',
                f'doc_uid: "{full.get("doc_uid", "")}"',
                f'updated_at: "{full.get("updated_at", "")}"',
                "---\n",
            ]
            body = "\n".join(fm) + f"# {full['title']}\n\n{full.get('body_md', '').strip()}\n"
            if full.get("backlinks"):
                body += "\n## Liên kết ngược (Backlinks)\n" + "\n".join(f"- [[{b['title']}]]" for b in full["backlinks"]) + "\n"
            p.write_text(body, encoding="utf-8")
            written.append(str(p))

    if doc_uid_or_item_id:
        digest = export_document_annotations_markdown(doc_uid_or_item_id)
        if digest.get("ok"):
            p = out_dir / digest["filename"]
            p.write_text(digest["markdown"], encoding="utf-8")
            written.append(str(p))

    return {"ok": True, "obsidian_dir": str(out_dir), "written_count": len(written), "files": written}
