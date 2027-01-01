"""Direct Exporter from KAS Digitizer Studio -> KAS Second Brain & Obsidian (`second_brain_exporter.py`, L3).

Uses L2 `AcademicStore` & `StorageDB` (zero L4 `ops/` import) and preserves `doc_uid_or_item_id`
source-document links when registering exported notes into SQLite.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from karius_academic_system.core.utils import now_utc_iso
from karius_academic_system.studio.core.ir import BlockType, CanonicalDocument, DocBlock
from karius_academic_system.studio.core.normalizer import normalize_v6_filename


def _table_study_cards(blk: DocBlock, cur_heading: str) -> List[Tuple[str, str]]:
    if not (blk.table_data and len(blk.table_data.rows) >= 2):
        return []
    out: List[Tuple[str, str]] = []
    hdr = blk.table_data.rows[0]
    for row in blk.table_data.rows[1:8]:
        if len(row) >= 2 and row[0].strip() and row[1].strip():
            q = f"{hdr[0].strip() if hdr else 'Mục'}: {row[0].strip()} ({cur_heading})?"
            a = " · ".join(f"{hdr[i] if i < len(hdr) else f'Cột {i + 1}'}: {val}" for i, val in enumerate(row[1:], 1) if val.strip())
            if a:
                out.append((q, a))
    return out


def _block_study_cards(blk: DocBlock, cur_heading: str) -> List[Tuple[str, str]]:
    if blk.block_type == BlockType.CALLOUT and blk.text.strip():
        return [(f"[{blk.callout_kind.upper()}] Ý chính của mục '{cur_heading}' là gì?", blk.text.strip())]
    if blk.block_type == BlockType.EQUATION and blk.text.strip():
        return [(f"Công thức toán học trong mục '{cur_heading}' là gì?", f"`{blk.text.strip()}`")]
    if blk.block_type == BlockType.TABLE:
        return _table_study_cards(blk, cur_heading)
    if blk.block_type == BlockType.PARAGRAPH:
        txt = blk.plain_text().strip()
        if " là " in txt and 25 <= len(txt) <= 260:
            subj = txt.split(" là ", 1)[0].strip()
            if 2 <= len(subj.split()) <= 10:
                return [(f"Khái niệm '{subj}' được định nghĩa thế nào?", txt)]
    return []


def _extract_study_cards(doc: CanonicalDocument) -> List[Tuple[str, str]]:
    """Extract FSRS Q/A study cards from headings, callouts, equations, tables, and definitions."""
    cards: List[Tuple[str, str]] = []
    cur_heading = doc.metadata.title or "Nội dung"
    for blk in doc.blocks:
        if blk.block_type in BlockType.HEADING_TYPES:
            cur_heading = blk.plain_text().strip() or cur_heading
        else:
            cards.extend(_block_study_cards(blk, cur_heading))
    seen: set[str] = set()
    unique: List[Tuple[str, str]] = []
    for q, a in cards:
        if q not in seen:
            seen.add(q)
            unique.append((q, a))
    return unique[:40]


def _block_to_md(b: DocBlock) -> List[str]:
    bt = b.block_type
    if bt in BlockType.HEADING_TYPES:
        return [f"{'#' * int(bt.split('_')[1])} {b.plain_text().strip()}"]
    simple_prefix = {
        BlockType.PARAGRAPH: "",
        BlockType.LIST_ITEM: "- ",
        BlockType.NUMBERED_ITEM: "1. ",
        BlockType.BLOCKQUOTE: "> ",
    }
    if bt in simple_prefix:
        return [f"{simple_prefix[bt]}{b.plain_text().strip()}"]
    if bt == BlockType.CALLOUT:
        return [f"> [!{(b.callout_kind or 'note').upper()}]\n> {b.text.strip()}"]
    if bt == BlockType.CODE:
        return [f"```{b.language}\n{b.text}\n```"]
    if bt == BlockType.EQUATION:
        return [f"$$\n{b.text.strip()}\n$$"]
    if bt == BlockType.TABLE and b.table_data and b.table_data.rows:
        rows = b.table_data.rows
        ncols = max(len(r) for r in rows)
        padded = [list(r) + [""] * (ncols - len(r)) for r in rows]
        return ["| " + " | ".join(padded[0]) + " |", "| " + " | ".join("---" for _ in range(ncols)) + " |", *("| " + " | ".join(r) + " |" for r in padded[1:])]
    if bt == BlockType.TRANSCRIPT_TURN:
        return [f"- **{b.speaker or 'Diễn giả'}**: {b.text.strip()}"]
    if bt == BlockType.MEDIA and b.media_asset:
        return [f"![{b.media_asset.caption or b.media_asset.asset_id}]({b.media_asset.image_path})"]
    return []


def _blocks_to_md(blks: List[DocBlock]) -> str:
    out: List[str] = []
    for b in blks:
        out.extend(_block_to_md(b))
    return "\n\n".join(x for x in out if x.strip())


def _split_doc_chapters(doc: CanonicalDocument, title: str, split_chapters: bool) -> List[Tuple[str, List[DocBlock]]]:
    if not split_chapters:
        return [(title, list(doc.blocks))]
    chapters: List[Tuple[str, List[DocBlock]]] = []
    cur_t = title
    cur_b: List[DocBlock] = []
    for blk in doc.blocks:
        if blk.block_type == BlockType.HEADING_1 and cur_b:
            chapters.append((cur_t, cur_b))
            cur_t = blk.plain_text().strip() or f"Chương {len(chapters) + 1}"
            cur_b = [blk]
        else:
            if blk.block_type == BlockType.HEADING_1 and not cur_b:
                cur_t = blk.plain_text().strip() or cur_t
            cur_b.append(blk)
    if cur_b or not chapters:
        chapters.append((cur_t, cur_b))
    return chapters


def _write_canvas(out_dir: Path, base_slug: str, title: str, doc: CanonicalDocument, chapter_files: List[Dict[str, str]], cards_path_str: str, cards_count: int) -> str:
    nodes: List[Dict[str, Any]] = [
        {"id": "root_moc", "type": "text", "x": 0, "y": 0, "width": 320, "height": 130, "color": "3", "text": f"# {title}\n{doc.word_count():,} từ · {len(chapter_files)} chương"}
    ]
    edges: List[Dict[str, Any]] = []
    for idx, ci in enumerate(chapter_files, 1):
        nid = f"ch_{idx}"
        nodes.append({"id": nid, "type": "file", "file": Path(ci["path"]).name, "x": 420, "y": (idx - 1) * 160 - int((len(chapter_files) - 1) * 80), "width": 280, "height": 110, "color": "5", "title": ci["title"]})
        edges.append({"id": f"e_root_{idx}", "fromNode": "root_moc", "toNode": nid, "fromSide": "right", "toSide": "left", "label": f"Phần {idx}"})
    if cards_path_str:
        nodes.append({"id": "fsrs_deck", "type": "file", "file": Path(cards_path_str).name, "x": 0, "y": 210, "width": 300, "height": 100, "color": "4", "title": f"FSRS Flashcards ({cards_count})"})
        edges.append({"id": "e_root_fsrs", "fromNode": "root_moc", "toNode": "fsrs_deck", "fromSide": "bottom", "toSide": "top", "label": "Ôn tập FSRS"})
    canvas_file = out_dir / f"{base_slug} - Map.canvas"
    canvas_file.write_text(json.dumps({"nodes": nodes, "edges": edges}, ensure_ascii=False, indent=2), encoding="utf-8")
    return str(canvas_file)


def _insert_knowledge_link(db: Any, src_kind: str, src_id: str, dst_kind: str, dst_id: str, relation: str, target_raw: str = "") -> None:
    now = now_utc_iso()
    with db._lock:
        db._conn.execute(
            "DELETE FROM knowledge_links WHERE source_kind = ? AND source_id = ? AND target_kind = ? AND target_id = ? AND relation = ?",
            (src_kind, src_id, dst_kind, dst_id, relation),
        )
        db._conn.execute(
            "INSERT INTO knowledge_links(source_kind, source_id, target_kind, target_id, target_raw, relation, weight, is_manual, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, 1.0, 0, ?, ?)",
            (src_kind, src_id, dst_kind, dst_id, target_raw, relation, now, now),
        )
        db._conn.commit()


def _register_second_brain_in_sqlite(
    moc_title: str,
    moc_file: Path,
    chapter_files: List[Dict[str, str]],
    tags_list: List[str],
    doc_uid_or_item_id: str,
    db: Optional[Any] = None,
) -> Dict[str, Any]:
    """Register MOC and chapter notes into SQLite `AcademicStore` + `knowledge_links` (pure L2 store)."""
    try:
        from karius_academic_system.store.academic_store import AcademicStore

        created_notes = 0
        links_created = 0
        source_uid = ""
        with AcademicStore(db=db) as store:
            moc_rec = store.upsert_note(
                moc_title,
                moc_file.read_text(encoding="utf-8"),
                doc_uid_or_item_id=doc_uid_or_item_id,
                obsidian_rel_path=moc_file.name,
            )
            source_uid = str(moc_rec.get("doc_uid") or "")
            with store.db._lock:
                store.db._conn.execute(
                    "UPDATE notes SET note_type = 'moc', tags_json = ? WHERE note_id = ?",
                    (json.dumps(tags_list, ensure_ascii=False), moc_rec["note_id"]),
                )
                store.db._conn.commit()
            created_notes += 1
            if source_uid:
                _insert_knowledge_link(store.db, "note", moc_rec["note_id"], "document", source_uid, "derived_from", doc_uid_or_item_id)
                links_created += 1

            for ci in chapter_files:
                ch_path = Path(ci["path"])
                note_rec = store.upsert_note(
                    ci["title"],
                    ch_path.read_text(encoding="utf-8"),
                    doc_uid_or_item_id=doc_uid_or_item_id,
                    obsidian_rel_path=ch_path.name,
                )
                with store.db._lock:
                    store.db._conn.execute(
                        "UPDATE notes SET note_type = 'literature', tags_json = ? WHERE note_id = ?",
                        (json.dumps(tags_list, ensure_ascii=False), note_rec["note_id"]),
                    )
                    store.db._conn.commit()
                created_notes += 1
                _insert_knowledge_link(store.db, "note", note_rec["note_id"], "note", moc_rec["note_id"], "part_of", moc_title)
                links_created += 1
                if source_uid:
                    _insert_knowledge_link(store.db, "note", note_rec["note_id"], "document", source_uid, "derived_from", doc_uid_or_item_id)
                    links_created += 1

        return {
            "registered": True,
            "notes_upserted": created_notes,
            "links_created": links_created,
            "source_doc_uid": source_uid,
        }
    except Exception as exc:
        return {"registered": False, "error": str(exc)}


def export_to_second_brain(
    doc: CanonicalDocument,
    output_dir: Path,
    *,
    create_canvas: bool = True,
    create_flashcards: bool = True,
    split_chapters: bool = True,
    register_in_db: bool = False,
    doc_uid_or_item_id: str = "",
    db: Optional[Any] = None,
) -> Dict[str, Any]:
    """Export `CanonicalDocument` into a Second Brain package (MOC + Chapter Wikilinks + Flashcards + Canvas + SQLite link)."""
    out_dir = Path(output_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    title = doc.metadata.title or "Tài liệu KAS"
    base_slug = normalize_v6_filename(title, max_len=64)
    moc_title = f"MOC - {title}"
    moc_file = out_dir / f"{base_slug} - MOC.md"

    chapters = _split_doc_chapters(doc, title, split_chapters)
    chapter_files: List[Dict[str, str]] = []
    tags_list = sorted({"kas-studio", "second-brain", *(doc.metadata.tags or [])})
    tags_yaml = ", ".join(tags_list)

    for idx, (ch_t, ch_blks) in enumerate(chapters, 1):
        ch_slug = normalize_v6_filename(f"{idx:02d} {ch_t}", max_len=72)
        ch_path = out_dir / f"{ch_slug}.md"
        nav_links = [f"part_of:: [[{moc_title}]]"]
        if idx > 1:
            nav_links.append(f"previous:: [[{normalize_v6_filename(f'{idx - 1:02d} {chapters[idx - 2][0]}', max_len=72)}]]")
        if idx < len(chapters):
            nav_links.append(f"next:: [[{normalize_v6_filename(f'{idx + 1:02d} {chapters[idx][0]}', max_len=72)}]]")
        ch_md = (
            f'---\ntitle: "{ch_t.replace(chr(34), chr(39))}"\nsource_doc_id: "{doc.doc_id}"\n'
            f'note_type: literature\ntags: [{tags_yaml}]\n---\n\n'
            + " · ".join(nav_links) + "\n\n" + _blocks_to_md(ch_blks) + "\n"
        )
        ch_path.write_text(ch_md, encoding="utf-8")
        chapter_files.append({"title": ch_t, "slug": ch_slug, "path": str(ch_path)})

    cards = _extract_study_cards(doc) if create_flashcards else []
    cards_path_str = ""
    if create_flashcards:
        fc_path = out_dir / f"{base_slug} - Flashcards.md"
        fc_lines = [
            "---", f'title: "Flashcards - {title.replace(chr(34), chr(39))}"', "note_type: flashcards",
            f"tags: [{tags_yaml}, fsrs]", "---", "", f"# Thẻ Ôn Tập FSRS — {title}", f"part_of:: [[{moc_title}]]", "",
            *([f"{q} :: {a}" for q, a in cards] if cards else [f"Tài liệu '{title}' đề cập nội dung chính gì? :: {doc.plain_text()[:180].strip()}"]),
        ]
        fc_path.write_text("\n".join(fc_lines) + "\n", encoding="utf-8")
        cards_path_str = str(fc_path)

    moc_lines = [
        "---", f'title: "{moc_title.replace(chr(34), chr(39))}"', f'source_doc_id: "{doc.doc_id}"',
        "note_type: moc", f"authors: {json.dumps(doc.metadata.authors, ensure_ascii=False)}",
        f"tags: [{tags_yaml}, moc]", "---", "", f"# {moc_title}", "",
        f"> Tài liệu số hóa bởi **KAS Digitizer Studio** · {doc.word_count():,} từ · {len(chapters)} chương.",
        "", "## Bản đồ Chương mục", *(f"- [[{ci['slug']}|{ci['title']}]]" for ci in chapter_files),
    ]
    if cards_path_str:
        moc_lines.append(f"\n## Ôn tập FSRS\n- [[{base_slug} - Flashcards|Thẻ ôn tập FSRS ({len(cards)} thẻ)]]")
    moc_file.write_text("\n".join(moc_lines) + "\n", encoding="utf-8")

    canvas_path_str = _write_canvas(out_dir, base_slug, title, doc, chapter_files, cards_path_str, len(cards)) if create_canvas else ""
    eff_source_ref = str(
        doc_uid_or_item_id
        or doc.metadata.extra.get("doc_uid")
        or doc.metadata.extra.get("item_id")
        or ""
    ).strip()
    db_sync = (
        _register_second_brain_in_sqlite(moc_title, moc_file, chapter_files, tags_list, eff_source_ref, db=db)
        if register_in_db
        else {"registered": False}
    )

    return {
        "ok": True,
        "output_dir": str(out_dir),
        "moc_path": str(moc_file),
        "chapters": chapter_files,
        "flashcards_path": cards_path_str,
        "flashcards_count": len(cards),
        "canvas_path": canvas_path_str,
        "db_sync": db_sync,
    }
