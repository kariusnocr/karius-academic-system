"""Bộ xuất bản Word `.docx` chuẩn học thuật Times New Roman & Tổng hợp tài liệu (`docx_builder.py`).

Kiến trúc OOXML thuần thư viện chuẩn (`zipfile` + XML, không cần cài thư viện C-extension bên ngoài):
- Chạy an toàn 100% trên Windows 11 Smart App Control, Linux và Android APK.
- Đồng bộ phông **Times New Roman** trên toàn bộ văn bản (`w:ascii`, `w:hAnsi`, `w:eastAsia`, `w:cs`).
- Khổ giấy A4 chuẩn (Lề trên `2.5 cm`, dưới `2.5 cm`, trái `3.0 cm`, phải `2.0 cm`).
- Mục lục kép thông minh: Bảng mục lục phân cấp hiển thị trực tiếp (đọc ngay trên Google Docs / Drive Preview)
  kèm trường động `TOC \\o "1-3" \\h \\z \\u` chuẩn Microsoft Word.
- Phân cấp `Heading 1–3` gắn `w:outlineLvl`, thân văn bản căn đều `Justify`, nhúng ảnh sắc nét và bảng `w:tbl`.
"""

from __future__ import annotations

import json
import struct
import zipfile
from pathlib import Path
from typing import List, Optional, Tuple
from xml.sax.saxutils import escape

from karius_academic_system.digitizer.models import (
    ContentUnit,
    DocumentBlock,
    MediaAsset,
    PipelineManifest,
    TableData,
)

FONT_NAME = "Times New Roman"
EMU_PER_CM = 360000
DXA_PER_CM = 567


def _read_image_pixel_size(path: Path) -> Tuple[int, int]:
    """Đọc kích thước điểm ảnh `(width, height)` của PNG/JPEG (ưu tiên Pillow, dự phòng đọc header nhị phân)."""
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
    return 1200, 1600


def _rpr_xml(
    *,
    size_pt: float = 13.0,
    bold: bool = False,
    italic: bool = False,
    color_hex: str = "111111",
) -> str:
    half_pts = int(round(size_pt * 2))
    b_tag = "<w:b/><w:bCs/>" if bold else ""
    i_tag = "<w:i/><w:iCs/>" if italic else ""
    return (
        "<w:rPr>"
        f'<w:rFonts w:ascii="{FONT_NAME}" w:hAnsi="{FONT_NAME}" w:eastAsia="{FONT_NAME}" w:cs="{FONT_NAME}"/>'
        f"{b_tag}{i_tag}"
        f'<w:color w:val="{color_hex}"/>'
        f'<w:sz w:val="{half_pts}"/><w:szCs w:val="{half_pts}"/>'
        "</w:rPr>"
    )


def _para_xml(
    text: str,
    *,
    style_id: Optional[str] = None,
    align: str = "both",
    size_pt: float = 13.0,
    bold: bool = False,
    italic: bool = False,
    color_hex: str = "111111",
    first_indent_dxa: int = 0,
    left_indent_dxa: int = 0,
    right_indent_dxa: int = 0,
    space_before_pt: float = 0.0,
    space_after_pt: float = 4.0,
    line_mult: float = 1.35,
    keep_next: bool = False,
    page_break_before: bool = False,
    top_border_color: str = "",
) -> str:
    pstyle = f'<w:pStyle w:val="{style_id}"/>' if style_id else ""
    kn = "<w:keepNext/>" if keep_next else ""
    pbb = "<w:pageBreakBefore/>" if page_break_before else ""
    bdr = (
        f'<w:pBdr><w:top w:val="single" w:sz="4" w:space="4" w:color="{top_border_color}"/></w:pBdr>'
        if top_border_color
        else ""
    )
    ind_attrs = []
    if left_indent_dxa:
        ind_attrs.append(f'w:left="{left_indent_dxa}"')
    if right_indent_dxa:
        ind_attrs.append(f'w:right="{right_indent_dxa}"')
    ind_attrs.append(f'w:firstLine="{first_indent_dxa}"')
    ind_xml = f"<w:ind {' '.join(ind_attrs)}/>"
    sb = int(round(space_before_pt * 20))
    sa = int(round(space_after_pt * 20))
    ln_twips = int(round(240 * line_mult))
    spacing_xml = f'<w:spacing w:before="{sb}" w:after="{sa}" w:line="{ln_twips}" w:lineRule="auto"/>'
    jc_xml = f'<w:jc w:val="{align}"/>'
    rpr = _rpr_xml(size_pt=size_pt, bold=bold, italic=italic, color_hex=color_hex)
    safe_t = escape(text or "")
    return (
        "<w:p>"
        f"<w:pPr>{pstyle}{kn}{pbb}{bdr}{spacing_xml}{ind_xml}{jc_xml}</w:pPr>"
        f'<w:r>{rpr}<w:t xml:space="preserve">{safe_t}</w:t></w:r>'
        "</w:p>"
    )


def _page_break_para_xml() -> str:
    return '<w:p><w:r><w:br w:type="page"/></w:r></w:p>'


def _inline_image_para_xml(rel_id: str, docpr_id: int, width_cm: float, height_cm: float) -> str:
    cx = int(round(width_cm * EMU_PER_CM))
    cy = int(round(height_cm * EMU_PER_CM))
    return (
        '<w:p><w:pPr><w:keepNext/><w:spacing w:before="160" w:after="80"/><w:jc w:val="center"/></w:pPr>'
        "<w:r><w:drawing>"
        f'<wp:inline distT="0" distB="0" distL="0" distR="0">'
        f'<wp:extent cx="{cx}" cy="{cy}"/>'
        f'<wp:docPr id="{docpr_id}" name="Picture {docpr_id}"/>'
        "<wp:cNvGraphicFramePr><a:graphicFrameLocks xmlns:a=\"http://schemas.openxmlformats.org/drawingml/2006/main\" noChangeAspect=\"1\"/></wp:cNvGraphicFramePr>"
        '<a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        '<a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
        '<pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">'
        f'<pic:nvPicPr><pic:cNvPr id="{docpr_id}" name="img_{docpr_id}"/><pic:cNvPicPr/></pic:nvPicPr>'
        f'<pic:blipFill><a:blip r:embed="{rel_id}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
        f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
        "</pic:pic></a:graphicData></a:graphic></wp:inline>"
        "</w:drawing></w:r></w:p>"
    )


def _table_xml(tdata: TableData) -> str:
    if not tdata.rows:
        return ""
    max_cols = max(len(r) for r in tdata.rows)
    if max_cols == 0:
        return ""
    col_w = int(round((16.0 * DXA_PER_CM) / max_cols))
    grid_cols = "".join(f'<w:gridCol w:w="{col_w}"/>' for _ in range(max_cols))
    borders = (
        "<w:tblBorders>"
        '<w:top w:val="single" w:sz="4" w:space="0" w:color="999999"/>'
        '<w:left w:val="single" w:sz="4" w:space="0" w:color="999999"/>'
        '<w:bottom w:val="single" w:sz="4" w:space="0" w:color="999999"/>'
        '<w:right w:val="single" w:sz="4" w:space="0" w:color="999999"/>'
        '<w:insideH w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/>'
        '<w:insideV w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/>'
        "</w:tblBorders>"
    )
    rows_xml: List[str] = []
    for r_i, row_vals in enumerate(tdata.rows):
        is_hdr = r_i == 0 and tdata.has_header
        cells_xml: List[str] = []
        for c_i in range(max_cols):
            val = row_vals[c_i] if c_i < len(row_vals) else ""
            p_cell = _para_xml(
                val,
                align="center" if is_hdr else "left",
                size_pt=11.5,
                bold=is_hdr,
                space_before_pt=2.0,
                space_after_pt=2.0,
                line_mult=1.15,
            )
            cells_xml.append(f'<w:tc><w:tcPr><w:tcW w:w="{col_w}" w:type="dxa"/></w:tcPr>{p_cell}</w:tc>')
        rows_xml.append(f"<w:tr>{''.join(cells_xml)}</w:tr>")

    out = f'<w:tbl><w:tblPr><w:jc w:val="center"/>{borders}</w:tblPr><w:tblGrid>{grid_cols}</w:tblGrid>{"".join(rows_xml)}</w:tbl>'
    if tdata.caption:
        out += _para_xml(tdata.caption, align="center", size_pt=11.0, italic=True, color_hex="333333", space_before_pt=4.0, space_after_pt=8.0)
    return out


def _hybrid_toc_xml(blocks: List[DocumentBlock], toc_heading_title: str) -> str:
    heading_blocks = [b for b in blocks if b.block_type in ("heading_1", "heading_2", "heading_3")]
    if not heading_blocks:
        return ""

    parts: List[str] = [
        _para_xml(toc_heading_title, align="center", size_pt=16.0, bold=True, color_hex="0F243E", space_before_pt=6.0, space_after_pt=12.0)
    ]

    w0 = int(round(13.2 * DXA_PER_CM))
    w1 = int(round(2.8 * DXA_PER_CM))
    rows_xml: List[str] = []
    hdr_c0 = _para_xml("Đề mục nội dung", align="left", size_pt=11.5, bold=True, color_hex="17365D", space_before_pt=3.0, space_after_pt=3.0)
    hdr_c1 = _para_xml("Trang gốc", align="right", size_pt=11.5, bold=True, color_hex="17365D", space_before_pt=3.0, space_after_pt=3.0)
    rows_xml.append(
        f"<w:tr><w:tc><w:tcPr><w:tcW w:w=\"{w0}\" w:type=\"dxa\"/></w:tcPr>{hdr_c0}</w:tc>"
        f"<w:tc><w:tcPr><w:tcW w:w=\"{w1}\" w:type=\"dxa\"/></w:tcPr>{hdr_c1}</w:tc></w:tr>"
    )

    for hb in heading_blocks:
        if hb.block_type == "heading_1":
            p0 = _para_xml(hb.text, align="left", size_pt=12.0, bold=True, space_before_pt=2.0, space_after_pt=2.0, line_mult=1.2)
        elif hb.block_type == "heading_2":
            p0 = _para_xml(
                hb.text,
                align="left",
                size_pt=12.0,
                left_indent_dxa=int(0.6 * DXA_PER_CM),
                space_before_pt=2.0,
                space_after_pt=2.0,
                line_mult=1.2,
            )
        else:
            p0 = _para_xml(
                hb.text,
                align="left",
                size_pt=11.5,
                italic=True,
                left_indent_dxa=int(1.2 * DXA_PER_CM),
                space_before_pt=2.0,
                space_after_pt=2.0,
                line_mult=1.2,
            )
        page_ref = f"tr. {hb.printed_page_start}" if hb.printed_page_start is not None else f"PDF {hb.source_page_start}"
        p1 = _para_xml(page_ref, align="right", size_pt=11.5, color_hex="444444", space_before_pt=2.0, space_after_pt=2.0, line_mult=1.2)
        rows_xml.append(
            f"<w:tr><w:tc><w:tcPr><w:tcW w:w=\"{w0}\" w:type=\"dxa\"/></w:tcPr>{p0}</w:tc>"
            f"<w:tc><w:tcPr><w:tcW w:w=\"{w1}\" w:type=\"dxa\"/></w:tcPr>{p1}</w:tc></w:tr>"
        )

    parts.append(
        f'<w:tbl><w:tblPr><w:jc w:val="center"/></w:tblPr>'
        f'<w:tblGrid><w:gridCol w:w="{w0}"/><w:gridCol w:w="{w1}"/></w:tblGrid>{"".join(rows_xml)}</w:tbl>'
    )
    parts.append(
        _para_xml(
            "Mục lục động Microsoft Word (nhấn chuột phải → Update Field để cập nhật số trang Word):",
            align="left",
            size_pt=10.5,
            italic=True,
            color_hex="555555",
            space_before_pt=10.0,
            space_after_pt=2.0,
        )
    )
    parts.append(
        "<w:p>"
        '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        '<w:r><w:instrText xml:space="preserve"> TOC \\o "1-3" \\h \\z \\u </w:instrText></w:r>'
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
        "</w:p>"
    )
    parts.append(_page_break_para_xml())
    return "".join(parts)


def _styles_xml() -> str:
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:docDefaults>
    <w:rPrDefault>
      <w:rPr>
        <w:rFonts w:ascii="{FONT_NAME}" w:hAnsi="{FONT_NAME}" w:eastAsia="{FONT_NAME}" w:cs="{FONT_NAME}"/>
        <w:sz w:val="26"/><w:szCs w:val="26"/>
      </w:rPr>
    </w:rPrDefault>
  </w:docDefaults>
  <w:style w:type="paragraph" w:default="1" w:styleId="Normal">
    <w:name w:val="Normal"/>
    <w:pPr><w:spacing w:after="80" w:line="324" w:lineRule="auto"/><w:ind w:firstLine="567"/><w:jc w:val="both"/></w:pPr>
    {_rpr_xml(size_pt=13.0)}
  </w:style>
  <w:style w:type="paragraph" w:styleId="Heading1">
    <w:name w:val="heading 1"/>
    <w:basedOn w:val="Normal"/>
    <w:pPr><w:keepNext/><w:spacing w:before="360" w:after="200"/><w:ind w:firstLine="0"/><w:jc w:val="center"/><w:outlineLvl w:val="0"/></w:pPr>
    {_rpr_xml(size_pt=16.0, bold=True, color_hex="0F243E")}
  </w:style>
  <w:style w:type="paragraph" w:styleId="Heading2">
    <w:name w:val="heading 2"/>
    <w:basedOn w:val="Normal"/>
    <w:pPr><w:keepNext/><w:spacing w:before="280" w:after="120"/><w:ind w:firstLine="0"/><w:jc w:val="left"/><w:outlineLvl w:val="1"/></w:pPr>
    {_rpr_xml(size_pt=14.0, bold=True, color_hex="17365D")}
  </w:style>
  <w:style w:type="paragraph" w:styleId="Heading3">
    <w:name w:val="heading 3"/>
    <w:basedOn w:val="Normal"/>
    <w:pPr><w:keepNext/><w:spacing w:before="200" w:after="80"/><w:ind w:firstLine="0"/><w:jc w:val="left"/><w:outlineLvl w:val="2"/></w:pPr>
    {_rpr_xml(size_pt=13.0, bold=True, italic=True, color_hex="1F497D")}
  </w:style>
</w:styles>"""


def _write_ooxml_package(
    output_docx: Path,
    header_text: str,
    front_xml_parts: List[str],
    toc_title: str,
    blocks: List[DocumentBlock],
) -> Path:
    output_docx.parent.mkdir(parents=True, exist_ok=True)
    media_entries: List[Tuple[str, str, Path]] = []  # (rel_id, arc_name, src_path)

    def register_media(asset: MediaAsset) -> Optional[Tuple[str, int, float, float]]:
        img_p = Path(asset.image_path)
        if not img_p.exists():
            return None
        idx = len(media_entries) + 1
        rel_id = f"rIdMedia{idx}"
        ext = img_p.suffix.lower() or ".png"
        arc_name = f"media/image{idx}{ext}"
        media_entries.append((rel_id, arc_name, img_p))
        pw, ph = _read_image_pixel_size(img_p)
        aspect = (ph / float(pw)) if pw > 0 else 1.4
        max_w_cm = 9.2 if asset.kind == "cover" else 10.5
        if 0 < pw < 900 and asset.kind != "cover":
            max_w_cm = min(9.5, max(5.5, pw / 118.0))
        return rel_id, idx, max_w_cm, max_w_cm * aspect

    body_parts: List[str] = list(front_xml_parts)
    remaining = list(blocks)
    if remaining and remaining[0].block_type == "media" and remaining[0].media_asset and remaining[0].media_asset.kind == "cover":
        reg = register_media(remaining[0].media_asset)
        if reg:
            rid, did, w_cm, h_cm = reg
            body_parts.append(_inline_image_para_xml(rid, did, w_cm, h_cm))
            if remaining[0].media_asset.caption:
                body_parts.append(
                    _para_xml(remaining[0].media_asset.caption, align="center", size_pt=11.0, italic=True, color_hex="444444", space_after_pt=8.0)
                )
        body_parts.append(_page_break_para_xml())
        remaining = remaining[1:]
    else:
        body_parts.append(_page_break_para_xml())

    body_parts.append(_hybrid_toc_xml(remaining, toc_title))

    prev_was_footnote = False
    first_h1_rendered = False

    for b in remaining:
        if b.block_type != "footnote":
            prev_was_footnote = False

        if b.block_type == "heading_1":
            body_parts.append(
                _para_xml(
                    b.text,
                    style_id="Heading1",
                    align="center",
                    size_pt=16.0,
                    bold=True,
                    color_hex="0F243E",
                    space_before_pt=18.0,
                    space_after_pt=10.0,
                    keep_next=True,
                    page_break_before=first_h1_rendered,
                )
            )
            first_h1_rendered = True
        elif b.block_type == "heading_2":
            body_parts.append(
                _para_xml(
                    b.text,
                    style_id="Heading2",
                    align="left",
                    size_pt=14.0,
                    bold=True,
                    color_hex="17365D",
                    space_before_pt=14.0,
                    space_after_pt=6.0,
                    keep_next=True,
                )
            )
        elif b.block_type == "heading_3":
            body_parts.append(
                _para_xml(
                    b.text,
                    style_id="Heading3",
                    align="left",
                    size_pt=13.0,
                    bold=True,
                    italic=True,
                    color_hex="1F497D",
                    space_before_pt=10.0,
                    space_after_pt=4.0,
                    keep_next=True,
                )
            )
        elif b.block_type == "paragraph":
            body_parts.append(
                _para_xml(
                    b.text,
                    style_id="Normal",
                    align="both",
                    size_pt=13.0,
                    bold=b.bold,
                    italic=b.italic,
                    first_indent_dxa=DXA_PER_CM,
                )
            )
        elif b.block_type == "list_item":
            body_parts.append(
                _para_xml(b.text, style_id="Normal", align="both", size_pt=13.0, left_indent_dxa=DXA_PER_CM)
            )
        elif b.block_type == "blockquote":
            body_parts.append(
                _para_xml(
                    b.text,
                    style_id="Normal",
                    align="both",
                    size_pt=12.5,
                    italic=True,
                    left_indent_dxa=int(1.2 * DXA_PER_CM),
                    right_indent_dxa=int(0.8 * DXA_PER_CM),
                )
            )
        elif b.block_type == "center_note":
            body_parts.append(
                _para_xml(b.text, style_id="Normal", align="center", size_pt=12.0, bold=b.bold, italic=b.italic, space_before_pt=2.0, space_after_pt=2.0)
            )
        elif b.block_type == "divider":
            body_parts.append(
                _para_xml(b.text or "* * *", style_id="Normal", align="center", size_pt=13.0, bold=True, space_before_pt=8.0, space_after_pt=8.0)
            )
        elif b.block_type == "footnote":
            page_tag = f" [Chú thích tr. {b.printed_page_start}]" if b.printed_page_start else ""
            body_parts.append(
                _para_xml(
                    f"{b.text}{page_tag}",
                    style_id="Normal",
                    align="both",
                    size_pt=10.5,
                    color_hex="2B2B2B",
                    left_indent_dxa=int(0.8 * DXA_PER_CM),
                    space_before_pt=6.0 if not prev_was_footnote else 1.0,
                    space_after_pt=3.0,
                    line_mult=1.15,
                    top_border_color="BFBFBF" if not prev_was_footnote else "",
                )
            )
            prev_was_footnote = True
        elif b.block_type == "media" and b.media_asset:
            reg = register_media(b.media_asset)
            if reg:
                rid, did, w_cm, h_cm = reg
                body_parts.append(_inline_image_para_xml(rid, did, w_cm, h_cm))
                if b.media_asset.caption:
                    body_parts.append(
                        _para_xml(b.media_asset.caption, align="center", size_pt=11.0, italic=True, color_hex="444444", space_after_pt=10.0)
                    )
        elif b.block_type == "table" and b.table_data:
            body_parts.append(_table_xml(b.table_data))

    sect_pr = (
        "<w:sectPr>"
        '<w:headerReference w:type="default" r:id="rIdHeader1"/>'
        '<w:footerReference w:type="default" r:id="rIdFooter1"/>'
        '<w:pgSz w:w="11906" w:h="16838"/>'
        '<w:pgMar w:top="1417" w:right="1134" w:bottom="1417" w:left="1701" w:header="708" w:footer="708" w:gutter="0"/>'
        "<w:titlePg/>"
        "</w:sectPr>"
    )

    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing">'
        f"<w:body>{''.join(body_parts)}{sect_pr}</w:body></w:document>"
    )

    header_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        + _para_xml(header_text, align="right", size_pt=10.0, italic=True, color_hex="555555", space_after_pt=4.0)
        + "</w:hdr>"
    )

    footer_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:ftr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:p><w:pPr><w:jc w:val="center"/></w:pPr>'
        f'<w:r>{_rpr_xml(size_pt=10.5, color_hex="444444")}<w:t xml:space="preserve">Trang </w:t></w:r>'
        f'<w:fldSimple w:instr="PAGE"><w:r>{_rpr_xml(size_pt=10.5, color_hex="444444")}<w:t>1</w:t></w:r></w:fldSimple>'
        "</w:p></w:ftr>"
    )

    settings_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:settings xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:updateFields w:val="true"/>'
        "</w:settings>"
    )

    media_rels = "".join(
        f'<Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="{arc}"/>'
        for rid, arc, _ in media_entries
    )
    doc_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rIdStyles" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        '<Relationship Id="rIdSettings" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings" Target="settings.xml"/>'
        '<Relationship Id="rIdHeader1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" Target="header1.xml"/>'
        '<Relationship Id="rIdFooter1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer" Target="footer1.xml"/>'
        f"{media_rels}</Relationships>"
    )

    root_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rIdDoc" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        "</Relationships>"
    )

    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Default Extension="png" ContentType="image/png"/>'
        '<Default Extension="jpg" ContentType="image/jpeg"/>'
        '<Default Extension="jpeg" ContentType="image/jpeg"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
        '<Override PartName="/word/settings.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml"/>'
        '<Override PartName="/word/header1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/>'
        '<Override PartName="/word/footer1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/>'
        "</Types>"
    )

    with zipfile.ZipFile(output_docx, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml)
        zf.writestr("_rels/.rels", root_rels_xml)
        zf.writestr("word/document.xml", document_xml)
        zf.writestr("word/styles.xml", _styles_xml())
        zf.writestr("word/settings.xml", settings_xml)
        zf.writestr("word/header1.xml", header_xml)
        zf.writestr("word/footer1.xml", footer_xml)
        zf.writestr("word/_rels/document.xml.rels", doc_rels_xml)
        for _, arc, src_img in media_entries:
            zf.write(src_img, arcname=f"word/{arc}")

    return output_docx


def build_unit_docx(
    manifest: PipelineManifest,
    unit: ContentUnit,
    blocks: List[DocumentBlock],
    output_docx: Path,
) -> Path:
    """Tạo tệp Word `.docx` hoàn chỉnh cho một đơn vị nội dung độc lập."""
    front: List[str] = []
    if manifest.document_authors:
        front.append(_para_xml(manifest.document_authors.upper(), align="center", size_pt=12.5, bold=True, space_before_pt=12.0, space_after_pt=8.0))
    front.append(
        _para_xml(manifest.document_title, align="center", size_pt=20.0, bold=True, color_hex="0F243E", space_before_pt=12.0, space_after_pt=6.0)
    )
    front.append(_para_xml(unit.title, align="center", size_pt=14.0, bold=True, color_hex="17365D", space_before_pt=6.0, space_after_pt=4.0))
    if unit.subtitle:
        front.append(_para_xml(unit.subtitle, align="center", size_pt=12.0, italic=True, space_after_pt=8.0))

    span = f"Phạm vi tệp nguồn: Trang PDF {unit.pdf_page_start}–{unit.pdf_page_end}"
    if unit.printed_page_start and unit.printed_page_end:
        span += f" (Trang sách in: {unit.printed_page_start}–{unit.printed_page_end})"
    front.append(_para_xml(span, align="center", size_pt=11.5, color_hex="444444", space_after_pt=12.0))
    if manifest.publisher_info:
        front.append(_para_xml(manifest.publisher_info, align="center", size_pt=12.0, bold=True, space_before_pt=6.0, space_after_pt=14.0))

    return _write_ooxml_package(
        output_docx=output_docx,
        header_text=f"{manifest.document_title} — {unit.title}",
        front_xml_parts=front,
        toc_title=f"MỤC LỤC — {unit.unit_id.upper()}",
        blocks=blocks,
    )


def assemble_master_docx(
    manifest: PipelineManifest,
    output_master_docx: Path,
) -> Path:
    """Tổng hợp tất cả các đơn vị nội dung đã hoàn thành thành một bản tài liệu Word hoàn chỉnh duy nhất."""
    all_blocks: List[DocumentBlock] = []
    for unit in sorted(manifest.units, key=lambda u: u.order):
        if not unit.output_json_blocks_path or not Path(unit.output_json_blocks_path).exists():
            raise FileNotFoundError(f"Chưa có dữ liệu khối đã xử lý cho {unit.unit_id}")
        raw_list = json.loads(Path(unit.output_json_blocks_path).read_text(encoding="utf-8"))
        for item in raw_list:
            item = dict(item)
            ma = item.pop("media_asset", None)
            td = item.pop("table_data", None)
            all_blocks.append(
                DocumentBlock(
                    **item,
                    media_asset=MediaAsset(**ma) if ma else None,
                    table_data=TableData(**td) if td else None,
                )
            )

    front: List[str] = []
    if manifest.document_authors:
        front.append(_para_xml(manifest.document_authors.upper(), align="center", size_pt=13.0, bold=True, space_before_pt=14.0, space_after_pt=10.0))
    front.append(
        _para_xml(manifest.document_title, align="center", size_pt=22.0, bold=True, color_hex="0F243E", space_before_pt=12.0, space_after_pt=8.0)
    )
    if manifest.publisher_info:
        front.append(_para_xml(manifest.publisher_info, align="center", size_pt=12.5, bold=True, space_after_pt=14.0))

    return _write_ooxml_package(
        output_docx=output_master_docx,
        header_text=manifest.document_title,
        front_xml_parts=front,
        toc_title="MỤC LỤC TỔNG HỢP TOÀN TÁC PHẨM",
        blocks=all_blocks,
    )
