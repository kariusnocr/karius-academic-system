"""Reader Studio & Ghi chú Học thuật tương thích Obsidian (`[[Wikilinks]]` + Backlinks + Xuất Highlight) — KAS v2.2.0."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from karius_academic_system import core as sc
from karius_academic_system.ops.citations import format_apa7
from karius_academic_system.store.academic_store import AcademicStore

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
        for tg in tags:
            fm.append(f"  - {tg}")
    fm.append("---\n")

    lines = ["\n".join(fm), f"# {name}\n"]
    lines.append(f"- **Nguồn KAS:** `kas://vault/{slug}/content/{uid}`")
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
                for qln in str(ann["quote_text"]).splitlines():
                    lines.append(f"> {qln}")
                lines.append("")
            if ann.get("note_md"):
                lines.append(str(ann["note_md"]).strip())
                lines.append("")
    else:
        lines.append("_Chưa có highlight nào cho tài liệu này._\n")

    if notes:
        lines.append("## Ghi chú Markdown liên kết (`[[Wikilinks]]`)\n")
        for n in notes:
            lines.append(f"- [[{n['title']}]] (`{n['note_id']}`)")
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
            fname = _safe_md_filename(full["title"])
            p = out_dir / fname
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
