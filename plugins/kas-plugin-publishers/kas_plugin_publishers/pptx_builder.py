"""Bộ xây dựng PowerPoint `.pptx` Thuần PresentationML OOXML (`pptx_builder.py`).

Kiến trúc 100% thư viện chuẩn Python (`zipfile` + OOXML PresentationML, 0 phụ thuộc ngoài):
- Tương thích hoàn toàn Windows 11 Smart App Control và Android; mở mượt trên Microsoft PowerPoint,
  Google Slides và LibreOffice Impress.
- Khổ 16:9 Widescreen chuẩn (`12192000 × 6858000` EMU).
- 4 Theme học thuật & thuyết trình chuyên nghiệp: `academic_navy`, `minimal_slate`, `warm_editorial`, `dark_tech`.
- Tự động phân trang nội dung từ `CanonicalDocument` thành đa dạng bố cục slide:
  + Cover Title Slide (dải nhấn màu, tiêu đề, phụ đề, tác giả/ngày).
  + Agenda / Mục lục tự động (khi có >= 3 phần).
  + Section Divider Slide cho `Heading 1` lớn.
  + Content Bullets Slide (tự tách nhiều slide `(tiếp)` tránh tràn chữ).
  + Two-Column Slide (Nội dung bên trái + Ảnh sắc nét bên phải kèm chú thích).
  + Table Slide (dựng bảng PowerPoint gốc `<a:tbl>`).
  + Quote / Callout Slide (trích dẫn nổi bật).
  + **Speaker Notes (`ppt/notesSlides/notesSlideN.xml`)**: tự động gán lời giảng / ghi chú thuyết trình cho từng slide!
"""

from __future__ import annotations

import struct
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape

from karius_academic_system.studio.core.ir import BlockType, CanonicalDocument, DocBlock, MediaAsset, TableData

SLIDE_W_EMU = 12192000  # 13.333 in (16:9)
SLIDE_H_EMU = 6858000   # 7.5 in
EMU_PER_IN = 914400


@dataclass(frozen=True)
class PptxTheme:
    name: str
    font_title: str
    font_body: str
    bg_hex: str
    surface_hex: str
    primary_hex: str
    accent_hex: str
    text_hex: str
    muted_hex: str
    on_primary_hex: str


PPTX_THEMES: Dict[str, PptxTheme] = {
    "academic_navy": PptxTheme(
        name="academic_navy",
        font_title="Georgia",
        font_body="Calibri",
        bg_hex="FFFFFF",
        surface_hex="F1F5F9",
        primary_hex="0F243E",
        accent_hex="C99700",
        text_hex="1E293B",
        muted_hex="64748B",
        on_primary_hex="FFFFFF",
    ),
    "minimal_slate": PptxTheme(
        name="minimal_slate",
        font_title="Calibri",
        font_body="Calibri",
        bg_hex="F8FAFC",
        surface_hex="E2E8F0",
        primary_hex="0F172A",
        accent_hex="0284C7",
        text_hex="1E293B",
        muted_hex="64748B",
        on_primary_hex="FFFFFF",
    ),
    "warm_editorial": PptxTheme(
        name="warm_editorial",
        font_title="Georgia",
        font_body="Georgia",
        bg_hex="FDFBF7",
        surface_hex="F5EFE6",
        primary_hex="7C2D12",
        accent_hex="B45309",
        text_hex="292524",
        muted_hex="78716C",
        on_primary_hex="FFFBEB",
    ),
    "dark_tech": PptxTheme(
        name="dark_tech",
        font_title="Calibri",
        font_body="Calibri",
        bg_hex="0F172A",
        surface_hex="1E293B",
        primary_hex="1E3A5F",
        accent_hex="38BDF8",
        text_hex="F1F5F9",
        muted_hex="94A3B8",
        on_primary_hex="FFFFFF",
    ),
}


@dataclass
class _SlideSpec:
    kind: str  # cover | agenda | section | bullets | two_column | table | quote | closing
    title: str
    subtitle: str = ""
    bullets: List[str] = field(default_factory=list)
    media: Optional[MediaAsset] = None
    table: Optional[TableData] = None
    notes: str = ""


def _read_img_dims(path: Path) -> Tuple[int, int]:
    try:
        from PIL import Image  # type: ignore

        with Image.open(path) as im:
            return int(im.width), int(im.height)
    except Exception:
        pass
    raw = path.read_bytes()[:64]
    if raw.startswith(b"\x89PNG\r\n\x1a\n") and len(raw) >= 24:
        w, h = struct.unpack(">II", raw[16:24])
        return int(w), int(h)
    return 1280, 720


def _rect_shape_xml(sp_id: int, name: str, x: int, y: int, cx: int, cy: int, fill_hex: str) -> str:
    return (
        "<p:sp>"
        f'<p:nvSpPr><p:cNvPr id="{sp_id}" name="{escape(name)}"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>'
        "<p:spPr>"
        f'<a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>'
        f'<a:solidFill><a:srgbClr val="{fill_hex}"/></a:solidFill>'
        "<a:ln><a:noFill/></a:ln>"
        "</p:spPr>"
        "</p:sp>"
    )


def _textbox_xml(
    sp_id: int,
    name: str,
    x: int,
    y: int,
    cx: int,
    cy: int,
    paragraphs: List[Tuple[str, float, bool, bool, str, str]],  # (text, size_pt, bold, italic, color_hex, align)
    *,
    font_name: str = "Calibri",
    bullet: bool = False,
    fill_hex: str = "",
) -> str:
    fill_xml = f'<a:solidFill><a:srgbClr val="{fill_hex}"/></a:solidFill>' if fill_hex else "<a:noFill/>"
    p_xmls: List[str] = []
    for txt, sz_pt, bold, italic, col_hex, align in paragraphs:
        sz_100 = int(round(sz_pt * 100))
        b_attr = ' b="1"' if bold else ""
        i_attr = ' i="1"' if italic else ""
        bu_xml = '<a:buChar char="•"/>' if bullet else "<a:buNone/>"
        mar_l = ' marL="285750" indent="-228600"' if bullet else ""
        p_xmls.append(
            "<a:p>"
            f'<a:pPr algn="{align}"{mar_l}><a:spcAft><a:spcPts val="800"/></a:spcAft>{bu_xml}</a:pPr>'
            "<a:r>"
            f'<a:rPr lang="vi-VN" sz="{sz_100}"{b_attr}{i_attr} dirty="0">'
            f'<a:solidFill><a:srgbClr val="{col_hex}"/></a:solidFill>'
            f'<a:latin typeface="{font_name}"/><a:cs typeface="{font_name}"/>'
            "</a:rPr>"
            f"<a:t>{escape(txt)}</a:t>"
            "</a:r>"
            "</a:p>"
        )
    if not p_xmls:
        p_xmls.append("<a:p><a:endParaRPr lang=\"vi-VN\"/></a:p>")
    return (
        "<p:sp>"
        f'<p:nvSpPr><p:cNvPr id="{sp_id}" name="{escape(name)}"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>'
        "<p:spPr>"
        f'<a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>'
        f"{fill_xml}<a:ln><a:noFill/></a:ln>"
        "</p:spPr>"
        '<p:txBody><a:bodyPr wrap="square" lIns="91440" tIns="45720" rIns="91440" bIns="45720"/><a:lstStyle/>'
        f"{''.join(p_xmls)}</p:txBody>"
        "</p:sp>"
    )


def _picture_xml(sp_id: int, rel_id: str, x: int, y: int, cx: int, cy: int) -> str:
    return (
        "<p:pic>"
        f'<p:nvPicPr><p:cNvPr id="{sp_id}" name="Picture {sp_id}"/><p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr><p:nvPr/></p:nvPicPr>'
        f'<p:blipFill><a:blip r:embed="{rel_id}"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>'
        f'<p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
        "</p:pic>"
    )


def _table_frame_xml(sp_id: int, tdata: TableData, theme: PptxTheme, x: int, y: int, cx: int, cy: int) -> str:
    rows = tdata.rows[:9]  # giới hạn số hàng để slide gọn đẹp
    if not rows:
        return ""
    max_c = max(len(r) for r in rows)
    col_w = cx // max(1, max_c)
    row_h = min(560000, cy // max(1, len(rows)))

    grid_cols = "".join(f'<a:gridCol w="{col_w}"/>' for _ in range(max_c))
    tr_xmls: List[str] = []
    for r_i, row in enumerate(rows):
        is_hdr = r_i == 0 and tdata.has_header
        bg = theme.primary_hex if is_hdr else (theme.surface_hex if r_i % 2 == 0 else theme.bg_hex)
        fg = theme.on_primary_hex if is_hdr else theme.text_hex
        tcs: List[str] = []
        for c_i in range(max_c):
            val = row[c_i] if c_i < len(row) else ""
            b_attr = ' b="1"' if is_hdr else ""
            tcs.append(
                "<a:tc>"
                "<a:txBody><a:bodyPr/><a:lstStyle/>"
                f'<a:p><a:pPr algn="{"ctr" if is_hdr else "l"}"/><a:r>'
                f'<a:rPr lang="vi-VN" sz="1300"{b_attr}><a:solidFill><a:srgbClr val="{fg}"/></a:solidFill>'
                f'<a:latin typeface="{theme.font_body}"/></a:rPr>'
                f"<a:t>{escape(val[:90])}</a:t></a:r></a:p></a:txBody>"
                f'<a:tcPr><a:solidFill><a:srgbClr val="{bg}"/></a:solidFill></a:tcPr>'
                "</a:tc>"
            )
        tr_xmls.append(f'<a:tr h="{row_h}">{"".join(tcs)}</a:tr>')

    return (
        "<p:graphicFrame>"
        f'<p:nvGraphicFramePr><p:cNvPr id="{sp_id}" name="Table {sp_id}"/><p:cNvGraphicFramePr><a:graphicFrameLocks noGrp="1"/></p:cNvGraphicFramePr><p:nvPr/></p:nvGraphicFramePr>'
        f'<p:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></p:xfrm>'
        '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/table">'
        f'<a:tbl><a:tblPr firstRow="1" bandRow="1"/><a:tblGrid>{grid_cols}</a:tblGrid>{"".join(tr_xmls)}</a:tbl>'
        "</a:graphicData></a:graphic>"
        "</p:graphicFrame>"
    )


def _flush_slide_section(
    slides: List[_SlideSpec],
    cur_title: str,
    cur_bullets: List[str],
    cur_media: Optional[MediaAsset],
    cur_notes: List[str],
    max_bullets_per_slide: int,
) -> Tuple[List[str], Optional[MediaAsset], List[str]]:
    if not cur_bullets and cur_media is None:
        return [], None, []
    notes_joined = "\n".join(n for n in cur_notes if n).strip()
    if cur_media is not None:
        slides.append(
            _SlideSpec(
                kind="two_column",
                title=cur_title,
                bullets=cur_bullets[:max_bullets_per_slide],
                media=cur_media,
                notes=notes_joined,
            )
        )
        rem = cur_bullets[max_bullets_per_slide:]
    else:
        rem = cur_bullets

    idx_part = 0
    while rem:
        chunk = rem[:max_bullets_per_slide]
        rem = rem[max_bullets_per_slide:]
        t_lbl = cur_title if (idx_part == 0 and cur_media is None) else f"{cur_title} (tiếp)"
        slides.append(
            _SlideSpec(
                kind="bullets",
                title=t_lbl,
                bullets=chunk,
                notes=notes_joined if idx_part == 0 and cur_media is None else "",
            )
        )
        idx_part += 1
    return [], None, []


def _append_content_block_to_slide(
    blk: DocBlock,
    cur_title: str,
    cur_bullets: List[str],
    cur_media: Optional[MediaAsset],
    cur_notes: List[str],
    slides: List[_SlideSpec],
    max_bullets_per_slide: int,
) -> None:
    bt = blk.block_type
    if bt in {BlockType.BLOCKQUOTE, BlockType.CALLOUT}:
        txt = blk.plain_text().strip()
        if len(txt) >= 35 and not cur_bullets and cur_media is None:
            slides.append(_SlideSpec(kind="quote", title=cur_title, subtitle=txt[:360]))
        elif txt:
            cur_bullets.append(txt[:220])
    elif bt == BlockType.TRANSCRIPT_TURN:
        if txt := blk.text.strip():
            cur_notes.append(f"{blk.speaker}: {txt}" if blk.speaker else txt)
            if len(cur_bullets) < max_bullets_per_slide:
                cur_bullets.append(txt if len(txt) <= 165 else txt[:162].rstrip() + "...")
    elif bt in {BlockType.PARAGRAPH, BlockType.LIST_ITEM, BlockType.NUMBERED_ITEM, BlockType.EQUATION, BlockType.CODE} and (
        txt := blk.plain_text().strip()
    ):
        if len(txt) <= 210:
            cur_bullets.append(txt)
        else:
            cur_bullets.append(txt[:205].rstrip() + "...")
            cur_notes.append(txt)


def _plan_slides_from_document(doc: CanonicalDocument, *, max_bullets_per_slide: int = 5) -> List[_SlideSpec]:
    """Chuyển `CanonicalDocument` thành kế hoạch danh sách slide cân đối, tự động tách trang nếu quá dài."""
    slides: List[_SlideSpec] = []
    meta_sub = doc.metadata.subtitle or " · ".join(x for x in (", ".join(doc.metadata.authors), doc.metadata.organization, doc.metadata.date) if x)
    slides.append(_SlideSpec(kind="cover", title=doc.metadata.title, subtitle=meta_sub))

    toc = [e["title"] for e in doc.toc_entries() if e["level"] <= 2]
    if len(toc) >= 3:
        slides.append(_SlideSpec(kind="agenda", title="Nội dung chính", bullets=toc[:8]))

    cur_title = doc.metadata.title
    cur_bullets: List[str] = []
    cur_media: Optional[MediaAsset] = None
    cur_notes: List[str] = []

    for blk in doc.blocks:
        bt = blk.block_type
        if blk.slide_hint and blk.slide_hint.speaker_notes:
            cur_notes.append(blk.slide_hint.speaker_notes)

        if bt == BlockType.HEADING_1:
            cur_bullets, cur_media, cur_notes = _flush_slide_section(slides, cur_title, cur_bullets, cur_media, cur_notes, max_bullets_per_slide)
            cur_title = blk.plain_text().strip()
            slides.append(_SlideSpec(kind="section", title=cur_title))
        elif bt in {BlockType.HEADING_2, BlockType.HEADING_3}:
            cur_bullets, cur_media, cur_notes = _flush_slide_section(slides, cur_title, cur_bullets, cur_media, cur_notes, max_bullets_per_slide)
            cur_title = blk.plain_text().strip()
        elif bt == BlockType.SLIDE_BREAK:
            cur_bullets, cur_media, cur_notes = _flush_slide_section(slides, cur_title, cur_bullets, cur_media, cur_notes, max_bullets_per_slide)
        elif bt == BlockType.TABLE and blk.table_data and blk.table_data.rows:
            cur_bullets, cur_media, cur_notes = _flush_slide_section(slides, cur_title, cur_bullets, cur_media, cur_notes, max_bullets_per_slide)
            slides.append(_SlideSpec(kind="table", title=blk.table_data.caption or cur_title, table=blk.table_data))
        elif bt == BlockType.MEDIA and blk.media_asset and Path(blk.media_asset.image_path).is_file():
            if cur_media is not None:
                cur_bullets, cur_media, cur_notes = _flush_slide_section(slides, cur_title, cur_bullets, cur_media, cur_notes, max_bullets_per_slide)
            cur_media = blk.media_asset
        else:
            _append_content_block_to_slide(blk, cur_title, cur_bullets, cur_media, cur_notes, slides, max_bullets_per_slide)

    _flush_slide_section(slides, cur_title, cur_bullets, cur_media, cur_notes, max_bullets_per_slide)
    slides.append(_SlideSpec(kind="closing", title="Cảm ơn đã theo dõi", subtitle=doc.metadata.title))
    return slides


def _render_slide_xml(
    spec: _SlideSpec,
    slide_num: int,
    total_slides: int,
    theme: PptxTheme,
    doc_title: str,
    img_rel_id: Optional[str] = None,
) -> str:
    shapes: List[str] = []
    sp_id = 2

    def next_id() -> int:
        nonlocal sp_id
        sp_id += 1
        return sp_id

    if spec.kind in {"cover", "section", "closing"}:
        bg_hex = theme.primary_hex
        shapes.append(_rect_shape_xml(next_id(), "AccentBar", 0, SLIDE_H_EMU - 240000, SLIDE_W_EMU, 240000, theme.accent_hex))
        shapes.append(_rect_shape_xml(next_id(), "TopDecor", 700000, 1750000, 1500000, 75000, theme.accent_hex))
        shapes.append(
            _textbox_xml(
                next_id(),
                "Title",
                700000,
                2000000,
                SLIDE_W_EMU - 1400000,
                2100000,
                [(spec.title, 40.0 if spec.kind == "cover" else 36.0, True, False, theme.on_primary_hex, "l")],
                font_name=theme.font_title,
            )
        )
        if spec.subtitle:
            shapes.append(
                _textbox_xml(
                    next_id(),
                    "Subtitle",
                    700000,
                    4200000,
                    SLIDE_W_EMU - 1400000,
                    1200000,
                    [(spec.subtitle, 19.0, False, True, theme.surface_hex, "l")],
                    font_name=theme.font_body,
                )
            )
    else:
        bg_hex = theme.bg_hex
        # Thanh tiêu đề trên cùng
        shapes.append(_rect_shape_xml(next_id(), "HeaderBar", 0, 0, SLIDE_W_EMU, 1020000, theme.primary_hex))
        shapes.append(_rect_shape_xml(next_id(), "HeaderAccent", 0, 1020000, SLIDE_W_EMU, 55000, theme.accent_hex))
        shapes.append(
            _textbox_xml(
                next_id(),
                "SlideTitle",
                550000,
                200000,
                SLIDE_W_EMU - 1100000,
                680000,
                [(spec.title[:100], 24.0, True, False, theme.on_primary_hex, "l")],
                font_name=theme.font_title,
            )
        )

        if spec.kind == "quote":
            shapes.append(_rect_shape_xml(next_id(), "QuoteCard", 900000, 1700000, SLIDE_W_EMU - 1800000, 3800000, theme.surface_hex))
            shapes.append(_rect_shape_xml(next_id(), "QuoteBar", 900000, 1700000, 140000, 3800000, theme.accent_hex))
            shapes.append(
                _textbox_xml(
                    next_id(),
                    "QuoteText",
                    1250000,
                    2050000,
                    SLIDE_W_EMU - 2450000,
                    3100000,
                    [(f"“{spec.subtitle}”", 22.0, False, True, theme.text_hex, "l")],
                    font_name=theme.font_title,
                )
            )
        elif spec.kind == "table" and spec.table is not None:
            shapes.append(_table_frame_xml(next_id(), spec.table, theme, 550000, 1380000, SLIDE_W_EMU - 1100000, 4650000))
        elif spec.kind == "two_column" and img_rel_id and spec.media:
            # Cột trái: nội dung gạch đầu dòng (hoặc caption nếu không có bullets)
            left_items = spec.bullets or [spec.media.caption or "Hình ảnh minh họa"]
            paras = [(b, 16.5, False, False, theme.text_hex, "l") for b in left_items]
            shapes.append(_textbox_xml(next_id(), "LeftContent", 550000, 1400000, 5400000, 4600000, paras, font_name=theme.font_body, bullet=True))
            # Cột phải: ảnh co giãn giữ tỷ lệ
            pw, ph = _read_img_dims(Path(spec.media.image_path))
            aspect = ph / float(max(1, pw))
            max_w, max_h = 5400000, 4300000
            img_w = max_w
            img_h = int(img_w * aspect)
            if img_h > max_h:
                img_h = max_h
                img_w = int(img_h / max(0.01, aspect))
            ix = 6250000 + (max_w - img_w) // 2
            iy = 1400000 + (max_h - img_h) // 2
            shapes.append(_picture_xml(next_id(), img_rel_id, ix, iy, img_w, img_h))
            if spec.media.caption:
                shapes.append(
                    _textbox_xml(
                        next_id(),
                        "ImgCaption",
                        6250000,
                        5750000,
                        max_w,
                        420000,
                        [(spec.media.caption[:95], 12.0, False, True, theme.muted_hex, "ctr")],
                        font_name=theme.font_body,
                    )
                )
        else:
            # Bullets / Agenda
            paras = [(b, 18.0 if len(spec.bullets) <= 5 else 15.5, False, False, theme.text_hex, "l") for b in spec.bullets]
            shapes.append(
                _textbox_xml(
                    next_id(),
                    "BodyBullets",
                    650000,
                    1420000,
                    SLIDE_W_EMU - 1300000,
                    4700000,
                    paras,
                    font_name=theme.font_body,
                    bullet=True,
                )
            )

        # Footer & số trang
        shapes.append(
            _textbox_xml(
                next_id(),
                "FooterLeft",
                550000,
                6380000,
                8000000,
                340000,
                [(doc_title[:80], 10.5, False, True, theme.muted_hex, "l")],
                font_name=theme.font_body,
            )
        )
        shapes.append(
            _textbox_xml(
                next_id(),
                "SlideNumber",
                SLIDE_W_EMU - 1800000,
                6380000,
                1250000,
                340000,
                [(f"{slide_num} / {total_slides}", 10.5, True, False, theme.muted_hex, "r")],
                font_name=theme.font_body,
            )
        )

    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
        "<p:cSld>"
        f'<p:bg><p:bgPr><a:solidFill><a:srgbClr val="{bg_hex}"/></a:solidFill><a:effectLst/></p:bgPr></p:bg>'
        "<p:spTree>"
        '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
        '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
        f"{''.join(shapes)}"
        "</p:spTree></p:cSld>"
        '<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>'
        "</p:sld>"
    )


def _notes_slide_xml(notes_text: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<p:notes xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
        "<p:cSld><p:spTree>"
        '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
        '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
        "<p:sp>"
        '<p:nvSpPr><p:cNvPr id="2" name="Notes Placeholder"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr><p:nvPr><p:ph type="body" idx="1"/></p:nvPr></p:nvSpPr>'
        "<p:spPr/>"
        "<p:txBody><a:bodyPr/><a:lstStyle/>"
        f'<a:p><a:r><a:rPr lang="vi-VN" sz="1200"/><a:t>{escape(notes_text)}</a:t></a:r></a:p>'
        "</p:txBody></p:sp>"
        "</p:spTree></p:cSld></p:notes>"
    )


def build_pptx(
    doc: CanonicalDocument,
    output_path: Path,
    *,
    theme: str = "academic_navy",
    max_bullets_per_slide: int = 5,
) -> Path:
    """Xây dựng bài thuyết trình PowerPoint `.pptx` chuẩn 16:9 thuần OOXML từ `CanonicalDocument`."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    th = PPTX_THEMES.get(theme, PPTX_THEMES["academic_navy"])
    specs = _plan_slides_from_document(doc, max_bullets_per_slide=max_bullets_per_slide)
    total = len(specs)

    media_files: List[Tuple[str, Path]] = []  # (arc_in_ppt_media, src_path)
    ct_overrides: List[str] = [
        '<Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>',
        '<Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>',
        '<Override PartName="/ppt/slideLayouts/slideLayout1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>',
        '<Override PartName="/ppt/theme/theme1.xml" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>',
    ]
    pres_rels: List[str] = [
        '<Relationship Id="rIdMaster1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="slideMasters/slideMaster1.xml"/>'
    ]
    sld_id_lst: List[str] = []

    slide_xml_map: Dict[str, str] = {}
    slide_rels_map: Dict[str, str] = {}
    notes_xml_map: Dict[str, str] = {}
    notes_rels_map: Dict[str, str] = {}

    for idx, sp in enumerate(specs, 1):
        rid_slide = f"rIdSlide{idx}"
        pres_rels.append(
            f'<Relationship Id="{rid_slide}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide{idx}.xml"/>'
        )
        sld_id_lst.append(f'<p:sldId id="{255 + idx}" r:id="{rid_slide}"/>')
        ct_overrides.append(
            f'<Override PartName="/ppt/slides/slide{idx}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
        )

        s_rels = [
            '<Relationship Id="rIdLayout1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>'
        ]
        img_rid: Optional[str] = None
        if sp.media and Path(sp.media.image_path).is_file():
            img_p = Path(sp.media.image_path)
            ext = img_p.suffix.lower() if img_p.suffix.lower() in {".png", ".jpg", ".jpeg"} else ".png"
            m_name = f"image{len(media_files) + 1}{ext}"
            media_files.append((m_name, img_p))
            img_rid = "rIdImg1"
            s_rels.append(
                f'<Relationship Id="{img_rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="../media/{m_name}"/>'
            )

        if sp.notes.strip():
            s_rels.append(
                f'<Relationship Id="rIdNotes1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide" Target="../notesSlides/notesSlide{idx}.xml"/>'
            )
            notes_xml_map[f"ppt/notesSlides/notesSlide{idx}.xml"] = _notes_slide_xml(sp.notes)
            notes_rels_map[f"ppt/notesSlides/_rels/notesSlide{idx}.xml.rels"] = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                f'<Relationship Id="rIdSlide" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="../slides/slide{idx}.xml"/>'
                "</Relationships>"
            )
            ct_overrides.append(
                f'<Override PartName="/ppt/notesSlides/notesSlide{idx}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"/>'
            )

        slide_xml_map[f"ppt/slides/slide{idx}.xml"] = _render_slide_xml(sp, idx, total, th, doc.metadata.title, img_rel_id=img_rid)
        slide_rels_map[f"ppt/slides/_rels/slide{idx}.xml.rels"] = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{"".join(s_rels)}</Relationships>'
        )

    presentation_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<p:presentation xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
        '<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rIdMaster1"/></p:sldMasterIdLst>'
        f"<p:sldIdLst>{''.join(sld_id_lst)}</p:sldIdLst>"
        f'<p:sldSz cx="{SLIDE_W_EMU}" cy="{SLIDE_H_EMU}"/>'
        '<p:notesSz cx="6858000" cy="9144000"/>'
        "</p:presentation>"
    )

    slide_master_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<p:sldMaster xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
        '<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/></p:spTree></p:cSld>'
        '<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/>'
        '<p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rIdLayout1"/></p:sldLayoutIdLst>'
        "</p:sldMaster>"
    )

    slide_layout_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<p:sldLayout xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" type="blank">'
        '<p:cSld name="Blank"><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/></p:spTree></p:cSld>'
        "</p:sldLayout>"
    )

    theme_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="KAS Theme">'
        "<a:themeElements>"
        '<a:clrScheme name="KAS">'
        '<a:dk1><a:srgbClr val="0F172A"/></a:dk1><a:lt1><a:srgbClr val="FFFFFF"/></a:lt1>'
        '<a:dk2><a:srgbClr val="1E293B"/></a:dk2><a:lt2><a:srgbClr val="F1F5F9"/></a:lt2>'
        f'<a:accent1><a:srgbClr val="{th.primary_hex}"/></a:accent1>'
        f'<a:accent2><a:srgbClr val="{th.accent_hex}"/></a:accent2>'
        '<a:accent3><a:srgbClr val="0284C7"/></a:accent3><a:accent4><a:srgbClr val="059669"/></a:accent4>'
        '<a:accent5><a:srgbClr val="7C3AED"/></a:accent5><a:accent6><a:srgbClr val="D97706"/></a:accent6>'
        '<a:hlink><a:srgbClr val="0284C7"/></a:hlink><a:folHlink><a:srgbClr val="64748B"/></a:folHlink>'
        "</a:clrScheme>"
        f'<a:fontScheme name="KAS"><a:majorFont><a:latin typeface="{th.font_title}"/><a:ea typeface=""/><a:cs typeface=""/></a:majorFont>'
        f'<a:minorFont><a:latin typeface="{th.font_body}"/><a:ea typeface=""/><a:cs typeface=""/></a:minorFont></a:fontScheme>'
        '<a:fmtScheme name="KAS"><a:fillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:fillStyleLst>'
        '<a:lnStyleLst><a:ln w="9525"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln></a:lnStyleLst>'
        '<a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle></a:effectStyleLst>'
        '<a:bgFillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:bgFillStyleLst></a:fmtScheme>'
        "</a:themeElements></a:theme>"
    )

    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Default Extension="png" ContentType="image/png"/>'
        '<Default Extension="jpg" ContentType="image/jpeg"/>'
        '<Default Extension="jpeg" ContentType="image/jpeg"/>'
        f"{''.join(ct_overrides)}</Types>"
    )

    root_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rIdPres" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="ppt/presentation.xml"/>'
        "</Relationships>"
    )

    pres_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{"".join(pres_rels)}</Relationships>'
    )

    master_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rIdLayout1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>'
        '<Relationship Id="rIdTheme1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" Target="../theme/theme1.xml"/>'
        "</Relationships>"
    )

    layout_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rIdMaster1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="../slideMasters/slideMaster1.xml"/>'
        "</Relationships>"
    )

    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml)
        zf.writestr("_rels/.rels", root_rels_xml)
        zf.writestr("ppt/presentation.xml", presentation_xml)
        zf.writestr("ppt/_rels/presentation.xml.rels", pres_rels_xml)
        zf.writestr("ppt/slideMasters/slideMaster1.xml", slide_master_xml)
        zf.writestr("ppt/slideMasters/_rels/slideMaster1.xml.rels", master_rels_xml)
        zf.writestr("ppt/slideLayouts/slideLayout1.xml", slide_layout_xml)
        zf.writestr("ppt/slideLayouts/_rels/slideLayout1.xml.rels", layout_rels_xml)
        zf.writestr("ppt/theme/theme1.xml", theme_xml)
        for path_arc, xml_str in slide_xml_map.items():
            zf.writestr(path_arc, xml_str)
        for path_arc, xml_str in slide_rels_map.items():
            zf.writestr(path_arc, xml_str)
        for path_arc, xml_str in notes_xml_map.items():
            zf.writestr(path_arc, xml_str)
        for path_arc, xml_str in notes_rels_map.items():
            zf.writestr(path_arc, xml_str)
        for m_name, src_img in media_files:
            zf.write(src_img, arcname=f"ppt/media/{m_name}")

    return out


def verify_pptx(pptx_path: Path) -> Dict[str, Any]:
    """Kiểm định tính toàn vẹn cấu trúc ZIP & XML của tệp `.pptx`."""
    p = Path(pptx_path)
    if not p.is_file():
        return {"ok": False, "error": f"Không tồn tại tệp: {p}"}
    try:
        with zipfile.ZipFile(p, "r") as zf:
            names = set(zf.namelist())
            required = {"[Content_Types].xml", "_rels/.rels", "ppt/presentation.xml"}
            missing = sorted(required - names)
            if missing:
                return {"ok": False, "error": f"Thiếu phần bắt buộc: {missing}"}
            for nm in names:
                if nm.endswith((".xml", ".rels")):
                    ET.fromstring(zf.read(nm))
            slide_cnt = sum(1 for n in names if n.startswith("ppt/slides/slide") and n.endswith(".xml"))
            notes_cnt = sum(1 for n in names if n.startswith("ppt/notesSlides/notesSlide") and n.endswith(".xml"))
            media_cnt = sum(1 for n in names if n.startswith("ppt/media/"))
            return {
                "ok": slide_cnt >= 1,
                "size_bytes": p.stat().st_size,
                "slides": slide_cnt,
                "notes_slides": notes_cnt,
                "media_files": media_cnt,
            }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
