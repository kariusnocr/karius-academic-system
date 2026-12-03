"""Bộ Xuất Bản Trực Tiếp từ KAS Digitizer Studio → KAS Second Brain & Obsidian (`second_brain_exporter.py`).

Chuyển đổi một `CanonicalDocument` đã số hóa thành gói tri thức sống động chuẩn Second Brain:
1. **Trang Mục Lục Tri Thức (`_MOC.md`)** giàu YAML Frontmatter + danh sách `[[Wikilinks]]` tới từng chương.
2. **Các Ghi chú Chương (`.md`)** có liên kết ngược `part_of:: [[MOC]]` & chuỗi điều hướng `Trước ↔ Tiếp`.
3. **Thẻ Ôn Tập FSRS v4.5 (`_Flashcards.md`)** dạng `Q :: A` tự động sinh từ Callout, Bảng thuật ngữ & Định nghĩa.
4. **Sơ đồ Không gian Obsidian JSON Canvas 1.0 (`_Map.canvas`)** trực quan hóa cây chương mục + bảng/công thức.
5. **Tùy chọn Nạp trực tiếp vào SQLite Second Brain (`register_in_db=True`)**: ghi thẳng Notes + Links vào
   `KnowledgeGraphEngine`, Board vào `KnowledgeCanvasEngine` và Flashcards vào `SpacedRepetitionEngine`!
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Tuple

from karius_academic_system.studio.core.ir import BlockType, CanonicalDocument, DocBlock
from karius_academic_system.studio.core.normalizer import normalize_v6_filename


def _extract_study_cards(doc: CanonicalDocument) -> List[Tuple[str, str]]:
    """Tự động trích xuất cặp thẻ ôn tập `(mặt trước, mặt sau)` từ tiêu đề, callout, bảng và công thức."""
    cards: List[Tuple[str, str]] = []
    cur_heading = doc.metadata.title or "Nội dung"
    for blk in doc.blocks:
        if blk.block_type in BlockType.HEADING_TYPES:
            cur_heading = blk.plain_text().strip() or cur_heading
        elif blk.block_type == BlockType.CALLOUT and blk.text.strip():
            q = f"[{blk.callout_kind.upper()}] Ý chính của mục '{cur_heading}' là gì?"
            cards.append((q, blk.text.strip()))
        elif blk.block_type == BlockType.EQUATION and blk.text.strip():
            q = f"Công thức toán học trong mục '{cur_heading}' là gì?"
            cards.append((q, f"`{blk.text.strip()}`"))
        elif blk.block_type == BlockType.TABLE and blk.table_data and len(blk.table_data.rows) >= 2:
            hdr = blk.table_data.rows[0]
            for row in blk.table_data.rows[1:8]:
                if len(row) >= 2 and row[0].strip() and row[1].strip():
                    q = f"{hdr[0].strip() if hdr else 'Mục'}: {row[0].strip()} ({cur_heading})?"
                    a = " · ".join(f"{hdr[i] if i < len(hdr) else f'Cột {i + 1}'}: {val}" for i, val in enumerate(row[1:], 1) if val.strip())
                    if a:
                        cards.append((q, a))
        elif blk.block_type == BlockType.PARAGRAPH:
            txt = blk.plain_text().strip()
            if " là " in txt and 25 <= len(txt) <= 260:
                subj = txt.split(" là ", 1)[0].strip()
                if 2 <= len(subj.split()) <= 10:
                    cards.append((f"Khái niệm '{subj}' được định nghĩa thế nào?", txt))
    # Khử trùng lặp theo mặt trước
    seen: set[str] = set()
    unique: List[Tuple[str, str]] = []
    for q, a in cards:
        if q not in seen:
            seen.add(q)
            unique.append((q, a))
    return unique[:40]


def _blocks_to_md(blks: List[DocBlock]) -> str:
    out: List[str] = []
    for b in blks:
        bt = b.block_type
        if bt in BlockType.HEADING_TYPES:
            lvl = int(bt.split("_")[1])
            out.append(f"{'#' * lvl} {b.plain_text().strip()}")
        elif bt == BlockType.PARAGRAPH:
            out.append(b.plain_text().strip())
        elif bt == BlockType.LIST_ITEM:
            out.append(f"- {b.plain_text().strip()}")
        elif bt == BlockType.NUMBERED_ITEM:
            out.append(f"1. {b.plain_text().strip()}")
        elif bt == BlockType.BLOCKQUOTE:
            out.append(f"> {b.plain_text().strip()}")
        elif bt == BlockType.CALLOUT:
            kind = (b.callout_kind or "note").upper()
            out.append(f"> [!{kind}]\n> {b.text.strip()}")
        elif bt == BlockType.CODE:
            out.append(f"```{b.language}\n{b.text}\n```")
        elif bt == BlockType.EQUATION:
            out.append(f"$$\n{b.text.strip()}\n$$")
        elif bt == BlockType.TABLE and b.table_data and b.table_data.rows:
            rows = b.table_data.rows
            ncols = max(len(r) for r in rows)
            padded = [list(r) + [""] * (ncols - len(r)) for r in rows]
            out.append("| " + " | ".join(padded[0]) + " |")
            out.append("| " + " | ".join("---" for _ in range(ncols)) + " |")
            for r in padded[1:]:
                out.append("| " + " | ".join(r) + " |")
        elif bt == BlockType.TRANSCRIPT_TURN:
            out.append(f"- **{b.speaker or 'Diễn giả'}**: {b.text.strip()}")
        elif bt == BlockType.MEDIA and b.media_asset:
            out.append(f"![{b.media_asset.caption or b.media_asset.asset_id}]({b.media_asset.image_path})")
    return "\n\n".join(x for x in out if x.strip())


def export_to_second_brain(
    doc: CanonicalDocument,
    output_dir: Path,
    *,
    create_canvas: bool = True,
    create_flashcards: bool = True,
    split_chapters: bool = True,
    register_in_db: bool = False,
) -> Dict[str, Any]:
    """Xuất `CanonicalDocument` thành gói Second Brain (MOC + Chương `[[Wikilinks]]` + Flashcards + JSON Canvas 1.0)."""
    out_dir = Path(output_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    title = doc.metadata.title or "Tài liệu KAS"
    base_slug = normalize_v6_filename(title, max_len=64)
    moc_title = f"MOC - {title}"
    moc_file = out_dir / f"{base_slug} - MOC.md"

    # Phân tách chương theo Heading 1
    chapters: List[Tuple[str, List[DocBlock]]] = []
    if split_chapters:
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
    else:
        chapters = [(title, list(doc.blocks))]

    chapter_files: List[Dict[str, str]] = []
    tags_list = sorted(set(["kas-studio", "second-brain", *(doc.metadata.tags or [])]))
    tags_yaml = ", ".join(tags_list)

    for idx, (ch_t, ch_blks) in enumerate(chapters, 1):
        ch_slug = normalize_v6_filename(f"{idx:02d} {ch_t}", max_len=72)
        ch_path = out_dir / f"{ch_slug}.md"
        nav_links: List[str] = [f"part_of:: [[{moc_title}]]"]
        if idx > 1:
            prev_slug = normalize_v6_filename(f"{idx - 1:02d} {chapters[idx - 2][0]}", max_len=72)
            nav_links.append(f"previous:: [[{prev_slug}]]")
        if idx < len(chapters):
            next_slug = normalize_v6_filename(f"{idx + 1:02d} {chapters[idx][0]}", max_len=72)
            nav_links.append(f"next:: [[{next_slug}]]")

        ch_md = (
            "---\n"
            f'title: "{ch_t.replace(chr(34), chr(39))}"\n'
            f'source_doc_id: "{doc.doc_id}"\n'
            "note_type: literature\n"
            f"tags: [{tags_yaml}]\n"
            "---\n\n"
            + " · ".join(nav_links)
            + "\n\n"
            + _blocks_to_md(ch_blks)
            + "\n"
        )
        ch_path.write_text(ch_md, encoding="utf-8")
        chapter_files.append({"title": ch_t, "slug": ch_slug, "path": str(ch_path)})

    # Sinh tệp FSRS Flashcards
    cards = _extract_study_cards(doc) if create_flashcards else []
    cards_path_str = ""
    if create_flashcards:
        fc_path = out_dir / f"{base_slug} - Flashcards.md"
        fc_lines = [
            "---",
            f'title: "Flashcards - {title.replace(chr(34), chr(39))}"',
            "note_type: flashcards",
            f"tags: [{tags_yaml}, fsrs]",
            "---",
            "",
            f"# Thẻ Ôn Tập FSRS — {title}",
            f"part_of:: [[{moc_title}]]",
            "",
        ]
        if cards:
            for q, a in cards:
                fc_lines.append(f"{q} :: {a}")
        else:
            fc_lines.append(f"Tài liệu '{title}' đề cập nội dung chính gì? :: {doc.plain_text()[:180].strip()}")
        fc_path.write_text("\n".join(fc_lines) + "\n", encoding="utf-8")
        cards_path_str = str(fc_path)

    # Sinh tệp MOC chính
    moc_lines = [
        "---",
        f'title: "{moc_title.replace(chr(34), chr(39))}"',
        f'source_doc_id: "{doc.doc_id}"',
        "note_type: moc",
        f"authors: {json.dumps(doc.metadata.authors, ensure_ascii=False)}",
        f"tags: [{tags_yaml}, moc]",
        "---",
        "",
        f"# {moc_title}",
        "",
        f"> Tài liệu số hóa bởi **KAS Digitizer Studio** · {doc.word_count():,} từ · {len(chapters)} chương.",
        "",
        "## Bản đồ Chương mục",
    ]
    for ci in chapter_files:
        moc_lines.append(f"- [[{ci['slug']}|{ci['title']}]]")
    if cards_path_str:
        moc_lines.append(f"\n## Ôn tập FSRS\n- [[{base_slug} - Flashcards|Thẻ ôn tập FSRS ({len(cards)} thẻ)]]")
    moc_file.write_text("\n".join(moc_lines) + "\n", encoding="utf-8")

    # Sinh sơ đồ Obsidian JSON Canvas 1.0
    canvas_path_str = ""
    canvas_nodes: List[Dict[str, Any]] = []
    canvas_edges: List[Dict[str, Any]] = []
    if create_canvas:
        canvas_nodes.append(
            {
                "id": "root_moc",
                "type": "text",
                "x": 0,
                "y": 0,
                "width": 320,
                "height": 130,
                "color": "3",
                "text": f"# {title}\n{doc.word_count():,} từ · {len(chapters)} chương",
            }
        )
        for idx, ci in enumerate(chapter_files, 1):
            nid = f"ch_{idx}"
            canvas_nodes.append(
                {
                    "id": nid,
                    "type": "file",
                    "file": Path(ci["path"]).name,
                    "x": 420,
                    "y": (idx - 1) * 160 - int((len(chapter_files) - 1) * 80),
                    "width": 280,
                    "height": 110,
                    "color": "5",
                    "title": ci["title"],
                }
            )
            canvas_edges.append(
                {
                    "id": f"e_root_{idx}",
                    "fromNode": "root_moc",
                    "toNode": nid,
                    "fromSide": "right",
                    "toSide": "left",
                    "label": f"Phần {idx}",
                }
            )
        if cards_path_str:
            canvas_nodes.append(
                {
                    "id": "fsrs_deck",
                    "type": "file",
                    "file": Path(cards_path_str).name,
                    "x": 0,
                    "y": 210,
                    "width": 300,
                    "height": 100,
                    "color": "4",
                    "title": f"FSRS Flashcards ({len(cards)})",
                }
            )
            canvas_edges.append(
                {
                    "id": "e_root_fsrs",
                    "fromNode": "root_moc",
                    "toNode": "fsrs_deck",
                    "fromSide": "bottom",
                    "toSide": "top",
                    "label": "Ôn tập FSRS",
                }
            )
        canvas_file = out_dir / f"{base_slug} - Map.canvas"
        canvas_file.write_text(
            json.dumps({"nodes": canvas_nodes, "edges": canvas_edges}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        canvas_path_str = str(canvas_file)

    # Tùy chọn đăng ký trực tiếp vào SQLite Second Brain của KAS
    db_sync: Dict[str, Any] = {"registered": False}
    if register_in_db:
        try:
            from karius_academic_system.ops.knowledge_canvas import KnowledgeCanvasEngine
            from karius_academic_system.ops.knowledge_graph import KnowledgeGraphEngine
            from karius_academic_system.ops.spaced_repetition import SpacedRepetitionEngine

            created_notes = 0
            created_cards = 0
            canvas_id = ""
            with KnowledgeGraphEngine() as kg:
                moc_rec = kg.upsert_note(
                    moc_title,
                    moc_file.read_text(encoding="utf-8"),
                    note_type="moc",
                    tags=tags_list,
                )
                created_notes += 1
                for ci in chapter_files:
                    note_rec = kg.upsert_note(
                        ci["title"],
                        Path(ci["path"]).read_text(encoding="utf-8"),
                        note_type="literature",
                        tags=tags_list,
                    )
                    created_notes += 1
                    kg.create_link("note", note_rec["note_id"], "note", moc_rec["note_id"], relation="part_of")
            if create_canvas and canvas_nodes:
                with KnowledgeCanvasEngine() as kc:
                    board = kc.upsert_board(
                        f"Sơ đồ: {title}",
                        description="Tạo tự động bởi KAS Digitizer Studio",
                        nodes=canvas_nodes,
                        edges=canvas_edges,
                    )
                    canvas_id = str(board.get("canvas_id") or "")
            if create_flashcards and cards:
                with SpacedRepetitionEngine() as srs:
                    for q, a in cards:
                        srs.upsert_card(q, a, deck=title[:60], card_type="qa", source_kind="studio", source_id=doc.doc_id, tags=tags_list)
                        created_cards += 1
            db_sync = {
                "registered": True,
                "notes_upserted": created_notes,
                "cards_upserted": created_cards,
                "canvas_id": canvas_id,
            }
        except Exception as exc:
            db_sync = {"registered": False, "error": str(exc)}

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
