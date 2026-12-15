"""Bộ xây dựng Word `.docx` Chuyên nghiệp Thuần OOXML (`docx_builder.py`).

Kiến trúc 100% thư viện chuẩn Python (`zipfile` + OOXML XML, 0 phụ thuộc C-extension):
- Chạy an toàn tuyệt đối trên Windows 11 Smart App Control và Android APK.
- 4 Preset chuẩn hóa:
  + `academic_vn`: Times New Roman 13pt, khổ A4 chuẩn Nghị định 30 / học thuật VN (lề Trái 3cm, Phải 2cm, Trên/Dưới 2.5cm).
  + `report`: Calibri/Arial hiện đại, bảng biểu shading + header repeat, hộp callout có thanh màu nổi bật.
  + `transcript`: Định dạng biên bản gỡ băng ghi âm rõ mốc thời gian & tên diễn giả.
  + `minimal`: Gọn nhẹ cho ghi chú học tập/nghiên cứu.
- Hỗ trợ đầy đủ: Trang bìa, Mục lục kép (bảng hiển thị ngay + trường động Word TOC), Heading 1–4 (`w:outlineLvl`),
  định dạng nội dòng (`InlineRun`: đậm, nghiêng, gạch chân, mã nguồn, chỉ số trên/dưới), chú thích chân trang thật
  (`word/footnotes.xml`), hộp Callout, khối Code, khối Equation, bảng biểu lặp tiêu đề (`w:tblHeader`) + đánh số tự động,
  nhúng ảnh PNG/JPEG tự co giãn + đánh số Hình tự động, và hàm kiểm định toàn vẹn `verify_docx()`.
"""

from __future__ import annotations

import struct
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from xml.sax.saxutils import escape

from karius_academic_system.studio.core.ir import (
    BlockType,
    CanonicalDocument,
    InlineRun,
    MediaAsset,
    TableData,
    format_timestamp,
)

EMU_PER_CM = 360000
DXA_PER_CM = 567


@dataclass(frozen=True)
class DocxTheme:
    name: str
    font_body: str
    font_code: str
    body_size_pt: float
    primary_hex: str
    secondary_hex: str
    accent_hex: str
    muted_hex: str
    table_header_bg: str
    table_header_fg: str
    table_zebra_bg: str
    first_indent_cm: float
    line_mult: float
    margin_left_dxa: int
    margin_right_dxa: int
    margin_top_dxa: int
    margin_bottom_dxa: int


DOCX_THEMES: Dict[str, DocxTheme] = {
    "academic_vn": DocxTheme(
        name="academic_vn",
        font_body="Times New Roman",
        font_code="Consolas",
        body_size_pt=13.0,
        primary_hex="0F243E",
        secondary_hex="17365D",
        accent_hex="1F497D",
        muted_hex="4A5568",
        table_header_bg="17365D",
        table_header_fg="FFFFFF",
        table_zebra_bg="F4F7FA",
        first_indent_cm=1.0,
        line_mult=1.35,
        margin_left_dxa=1701,   # 3.0 cm
        margin_right_dxa=1134,  # 2.0 cm
        margin_top_dxa=1417,    # 2.5 cm
        margin_bottom_dxa=1417, # 2.5 cm
    ),
    "kas_academic_12pt": DocxTheme(
        name="kas_academic_12pt",
        font_body="Times New Roman",
        font_code="Consolas",
        body_size_pt=12.0,
        primary_hex="000000",
        secondary_hex="000000",
        accent_hex="000000",
        muted_hex="333333",
        table_header_bg="E8ECEF",
        table_header_fg="000000",
        table_zebra_bg="F8F9FA",
        first_indent_cm=1.0,
        line_mult=1.30,
        margin_left_dxa=1701,   # 3.0 cm
        margin_right_dxa=1134,  # 2.0 cm
        margin_top_dxa=1417,    # 2.5 cm
        margin_bottom_dxa=1417, # 2.5 cm
    ),
    "report": DocxTheme(
        name="report",
        font_body="Calibri",
        font_code="Consolas",
        body_size_pt=11.5,
        primary_hex="0C4A6E",
        secondary_hex="0369A1",
        accent_hex="0284C7",
        muted_hex="475569",
        table_header_bg="0C4A6E",
        table_header_fg="FFFFFF",
        table_zebra_bg="F0F9FF",
        first_indent_cm=0.0,
        line_mult=1.25,
        margin_left_dxa=1417,
        margin_right_dxa=1417,
        margin_top_dxa=1275,
        margin_bottom_dxa=1275,
    ),
    "transcript": DocxTheme(
        name="transcript",
        font_body="Times New Roman",
        font_code="Consolas",
        body_size_pt=12.5,
        primary_hex="1E293B",
        secondary_hex="0F766E",
        accent_hex="0369A1",
        muted_hex="64748B",
        table_header_bg="1E293B",
        table_header_fg="FFFFFF",
        table_zebra_bg="F8FAFC",
        first_indent_cm=0.0,
        line_mult=1.3,
        margin_left_dxa=1417,
        margin_right_dxa=1134,
        margin_top_dxa=1275,
        margin_bottom_dxa=1275,
    ),
    "minimal": DocxTheme(
        name="minimal",
        font_body="Georgia",
        font_code="Courier New",
        body_size_pt=12.0,
        primary_hex="111827",
        secondary_hex="374151",
        accent_hex="4B5563",
        muted_hex="6B7280",
        table_header_bg="374151",
        table_header_fg="FFFFFF",
        table_zebra_bg="F9FAFB",
        first_indent_cm=0.0,
        line_mult=1.3,
        margin_left_dxa=1417,
        margin_right_dxa=1417,
        margin_top_dxa=1417,
        margin_bottom_dxa=1417,
    ),
}

CALLOUT_COLORS: Dict[str, Tuple[str, str, str]] = {
    # kind -> (border_hex, bg_hex, label)
    "note": ("0284C7", "F0F9FF", "GHI CHÚ"),
    "tip": ("059669", "ECFDF5", "MẸO / GỢI Ý"),
    "important": ("7C3AED", "F5F3FF", "QUAN TRỌNG"),
    "warning": ("D97706", "FFFBEB", "LƯU Ý"),
    "caution": ("DC2626", "FEF2F2", "CẢNH BÁO"),
}


def _read_image_size(path: Path) -> Tuple[int, int]:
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
    return 1200, 900


def _rpr_xml(
    font_name: str,
    *,
    size_pt: float = 13.0,
    bold: bool = False,
    italic: bool = False,
    underline: bool = False,
    color_hex: str = "111111",
    superscript: bool = False,
    subscript: bool = False,
    shading_hex: str = "",
) -> str:
    hp = int(round(size_pt * 2))
    b = "<w:b/><w:bCs/>" if bold else ""
    i = "<w:i/><w:iCs/>" if italic else ""
    u = '<w:u w:val="single"/>' if underline else ""
    va = '<w:vertAlign w:val="superscript"/>' if superscript else ('<w:vertAlign w:val="subscript"/>' if subscript else "")
    shd = f'<w:shd w:val="clear" w:color="auto" w:fill="{shading_hex}"/>' if shading_hex else ""
    return (
        "<w:rPr>"
        f'<w:rFonts w:ascii="{font_name}" w:hAnsi="{font_name}" w:eastAsia="{font_name}" w:cs="{font_name}"/>'
        f"{b}{i}{u}"
        f'<w:color w:val="{color_hex}"/>'
        f'<w:sz w:val="{hp}"/><w:szCs w:val="{hp}"/>'
        f"{va}{shd}</w:rPr>"
    )


def _runs_xml(
    runs: List[InlineRun],
    theme: DocxTheme,
    *,
    base_size_pt: float,
    base_bold: bool = False,
    base_italic: bool = False,
    base_color: str = "111111",
    footnote_num_map: Optional[Dict[str, int]] = None,
) -> str:
    out: List[str] = []
    for r in runs:
        if r.footnote_ref and footnote_num_map and r.footnote_ref in footnote_num_map:
            fn_num = footnote_num_map[r.footnote_ref]
            rpr = _rpr_xml(theme.font_body, size_pt=max(8.5, base_size_pt - 3.0), color_hex=theme.accent_hex, superscript=True)
            out.append(f'<w:r>{rpr}<w:footnoteReference w:id="{fn_num}"/></w:r>')
            continue
        font = theme.font_code if r.code else theme.font_body
        sz = max(9.5, base_size_pt - 1.5) if r.code else base_size_pt
        col = r.color.lstrip("#") if r.color else base_color
        rpr = _rpr_xml(
            font,
            size_pt=sz,
            bold=(base_bold or r.bold),
            italic=(base_italic or r.italic),
            underline=r.underline,
            color_hex=col,
            superscript=r.superscript,
            subscript=r.subscript,
            shading_hex="EEF2F6" if r.code else "",
        )
        out.append(f'<w:r>{rpr}<w:t xml:space="preserve">{escape(r.text)}</w:t></w:r>')
    return "".join(out)


def _para_xml(
    inner_runs_xml: str,
    *,
    style_id: Optional[str] = None,
    align: str = "both",
    first_indent_dxa: int = 0,
    left_indent_dxa: int = 0,
    right_indent_dxa: int = 0,
    space_before_pt: float = 0.0,
    space_after_pt: float = 4.0,
    line_mult: float = 1.35,
    keep_next: bool = False,
    page_break_before: bool = False,
    shading_hex: str = "",
    left_border_hex: str = "",
    left_border_sz: int = 24,
    box_border_hex: str = "",
) -> str:
    pstyle = f'<w:pStyle w:val="{style_id}"/>' if style_id else ""
    kn = "<w:keepNext/>" if keep_next else ""
    pbb = "<w:pageBreakBefore/>" if page_break_before else ""
    bdr = ""
    if box_border_hex:
        bdr = (
            "<w:pBdr>"
            f'<w:top w:val="single" w:sz="4" w:space="6" w:color="{box_border_hex}"/>'
            f'<w:left w:val="single" w:sz="4" w:space="8" w:color="{box_border_hex}"/>'
            f'<w:bottom w:val="single" w:sz="4" w:space="6" w:color="{box_border_hex}"/>'
            f'<w:right w:val="single" w:sz="4" w:space="8" w:color="{box_border_hex}"/>'
            "</w:pBdr>"
        )
    elif left_border_hex:
        bdr = f'<w:pBdr><w:left w:val="single" w:sz="{left_border_sz}" w:space="10" w:color="{left_border_hex}"/></w:pBdr>'
    shd = f'<w:shd w:val="clear" w:color="auto" w:fill="{shading_hex}"/>' if shading_hex else ""
    ind_parts: List[str] = []
    if left_indent_dxa:
        ind_parts.append(f'w:left="{left_indent_dxa}"')
    if right_indent_dxa:
        ind_parts.append(f'w:right="{right_indent_dxa}"')
    ind_parts.append(f'w:firstLine="{first_indent_dxa}"')
    sb = int(round(space_before_pt * 20))
    sa = int(round(space_after_pt * 20))
    ln = int(round(240 * line_mult))
    return (
        "<w:p>"
        f"<w:pPr>{pstyle}{kn}{pbb}{bdr}{shd}"
        f'<w:spacing w:before="{sb}" w:after="{sa}" w:line="{ln}" w:lineRule="auto"/>'
        f"<w:ind {' '.join(ind_parts)}/>"
        f'<w:jc w:val="{align}"/></w:pPr>'
        f"{inner_runs_xml}</w:p>"
    )


def _text_para(text: str, theme: DocxTheme, *, size_pt: Optional[float] = None, bold: bool = False, italic: bool = False, color_hex: str = "111111", **kwargs: Any) -> str:
    sz = size_pt if size_pt is not None else theme.body_size_pt
    run = f'<w:r>{_rpr_xml(theme.font_body, size_pt=sz, bold=bold, italic=italic, color_hex=color_hex)}<w:t xml:space="preserve">{escape(text or "")}</w:t></w:r>'
    return _para_xml(run, **kwargs)


def _page_break_xml() -> str:
    return '<w:p><w:r><w:br w:type="page"/></w:r></w:p>'


def _inline_image_xml(rel_id: str, docpr_id: int, width_cm: float, height_cm: float) -> str:
    cx = int(round(width_cm * EMU_PER_CM))
    cy = int(round(height_cm * EMU_PER_CM))
    return (
        '<w:p><w:pPr><w:keepNext/><w:spacing w:before="160" w:after="60"/><w:jc w:val="center"/></w:pPr>'
        "<w:r><w:drawing>"
        f'<wp:inline distT="0" distB="0" distL="0" distR="0">'
        f'<wp:extent cx="{cx}" cy="{cy}"/>'
        f'<wp:docPr id="{docpr_id}" name="Picture {docpr_id}"/>'
        '<wp:cNvGraphicFramePr><a:graphicFrameLocks xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" noChangeAspect="1"/></wp:cNvGraphicFramePr>'
        '<a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        '<a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
        '<pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">'
        f'<pic:nvPicPr><pic:cNvPr id="{docpr_id}" name="img_{docpr_id}"/><pic:cNvPicPr/></pic:nvPicPr>'
        f'<pic:blipFill><a:blip r:embed="{rel_id}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
        f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
        "</pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>"
    )


def _table_xml(tdata: TableData, theme: DocxTheme, table_num: int) -> str:
    if not tdata.rows:
        return ""
    max_cols = max(len(r) for r in tdata.rows)
    if max_cols == 0:
        return ""
    total_w = int(round(16.0 * DXA_PER_CM))
    if tdata.col_widths_ratio and len(tdata.col_widths_ratio) == max_cols and sum(tdata.col_widths_ratio) > 0:
        s_rat = sum(tdata.col_widths_ratio)
        col_widths = [max(400, int(round(total_w * (w / s_rat)))) for w in tdata.col_widths_ratio]
    else:
        col_widths = [int(round(total_w / max_cols))] * max_cols

    grid_cols = "".join(f'<w:gridCol w:w="{cw}"/>' for cw in col_widths)
    borders = (
        "<w:tblBorders>"
        '<w:top w:val="single" w:sz="6" w:space="0" w:color="94A3B8"/>'
        '<w:left w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
        '<w:bottom w:val="single" w:sz="6" w:space="0" w:color="94A3B8"/>'
        '<w:right w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
        '<w:insideH w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
        '<w:insideV w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
        "</w:tblBorders>"
    )
    cell_mar = '<w:tblCellMar><w:top w:w="70" w:type="dxa"/><w:left w:w="110" w:type="dxa"/><w:bottom w:w="70" w:type="dxa"/><w:right w:w="110" w:type="dxa"/></w:tblCellMar>'

    rows_xml: List[str] = []
    for r_i, row_vals in enumerate(tdata.rows):
        is_hdr = r_i == 0 and tdata.has_header
        tr_pr = "<w:trPr><w:tblHeader/><w:cantSplit/></w:trPr>" if is_hdr else "<w:trPr><w:cantSplit/></w:trPr>"
        bg_fill = theme.table_header_bg if is_hdr else (theme.table_zebra_bg if r_i % 2 == 0 else "")
        fg_col = theme.table_header_fg if is_hdr else "111111"
        cells: List[str] = []
        for c_i in range(max_cols):
            val = row_vals[c_i] if c_i < len(row_vals) else ""
            shd = f'<w:shd w:val="clear" w:color="auto" w:fill="{bg_fill}"/>' if bg_fill else ""
            p_cell = _text_para(
                val,
                theme,
                size_pt=max(10.0, theme.body_size_pt - 1.5),
                bold=is_hdr,
                color_hex=fg_col,
                align="center" if is_hdr else "left",
                space_before_pt=1.5,
                space_after_pt=1.5,
                line_mult=1.15,
            )
            cells.append(f'<w:tc><w:tcPr><w:tcW w:w="{col_widths[c_i]}" w:type="dxa"/>{shd}</w:tcPr>{p_cell}</w:tc>')
        rows_xml.append(f"<w:tr>{tr_pr}{''.join(cells)}</w:tr>")

    out = f'<w:tbl><w:tblPr><w:jc w:val="center"/>{borders}{cell_mar}</w:tblPr><w:tblGrid>{grid_cols}</w:tblGrid>{"".join(rows_xml)}</w:tbl>'
    cap = tdata.caption.strip()
    if cap:
        if not cap.lower().startswith("bảng"):
            cap = f"Bảng {table_num}. {cap}"
        out += _text_para(cap, theme, size_pt=10.5, italic=True, color_hex=theme.muted_hex, align="center", space_before_pt=4.0, space_after_pt=10.0)
    else:
        out += _text_para("", theme, size_pt=4.0, space_after_pt=4.0)
    return out


def _hybrid_toc_xml(doc: CanonicalDocument, theme: DocxTheme) -> str:
    entries = doc.toc_entries()
    if not entries:
        return ""
    parts: List[str] = [
        _text_para("MỤC LỤC", theme, size_pt=16.0, bold=True, color_hex=theme.primary_hex, align="center", space_before_pt=6.0, space_after_pt=12.0)
    ]
    w0 = int(round(13.2 * DXA_PER_CM))
    w1 = int(round(2.8 * DXA_PER_CM))
    rows: List[str] = []
    for ent in entries:
        lvl = int(ent["level"])
        indent = int((lvl - 1) * 0.55 * DXA_PER_CM)
        p0 = _text_para(
            ent["title"],
            theme,
            size_pt=12.0 if lvl <= 2 else 11.0,
            bold=(lvl == 1),
            italic=(lvl >= 3),
            color_hex=theme.primary_hex if lvl == 1 else "1E293B",
            align="left",
            left_indent_dxa=indent,
            space_before_pt=2.0,
            space_after_pt=2.0,
            line_mult=1.2,
        )
        pg_lbl = f"tr. {ent['printed_page']}" if ent.get("printed_page") else f"Mục {ent['index'] + 1}"
        p1 = _text_para(pg_lbl, theme, size_pt=10.5, color_hex=theme.muted_hex, align="right", space_before_pt=2.0, space_after_pt=2.0, line_mult=1.2)
        rows.append(
            f'<w:tr><w:tc><w:tcPr><w:tcW w:w="{w0}" w:type="dxa"/></w:tcPr>{p0}</w:tc>'
            f'<w:tc><w:tcPr><w:tcW w:w="{w1}" w:type="dxa"/></w:tcPr>{p1}</w:tc></w:tr>'
        )
    parts.append(f'<w:tbl><w:tblPr><w:jc w:val="center"/></w:tblPr><w:tblGrid><w:gridCol w:w="{w0}"/><w:gridCol w:w="{w1}"/></w:tblGrid>{"".join(rows)}</w:tbl>')
    parts.append(
        _text_para(
            "Mục lục động Microsoft Word (nhấn chuột phải → Update Field để cập nhật số trang):",
            theme,
            size_pt=9.5,
            italic=True,
            color_hex=theme.muted_hex,
            align="left",
            space_before_pt=10.0,
            space_after_pt=2.0,
        )
    )
    parts.append(
        '<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        '<w:r><w:instrText xml:space="preserve"> TOC \\o "1-3" \\h \\z \\u </w:instrText></w:r>'
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
    )
    parts.append(_page_break_xml())
    return "".join(parts)


def _styles_xml(theme: DocxTheme) -> str:
    f = theme.font_body
    hp = int(round(theme.body_size_pt * 2))
    first_dxa = int(round(theme.first_indent_cm * DXA_PER_CM))
    ln = int(round(240 * theme.line_mult))
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:docDefaults>
    <w:rPrDefault>
      <w:rPr>
        <w:rFonts w:ascii="{f}" w:hAnsi="{f}" w:eastAsia="{f}" w:cs="{f}"/>
        <w:sz w:val="{hp}"/><w:szCs w:val="{hp}"/>
      </w:rPr>
    </w:rPrDefault>
  </w:docDefaults>
  <w:style w:type="paragraph" w:default="1" w:styleId="Normal">
    <w:name w:val="Normal"/>
    <w:pPr><w:spacing w:after="80" w:line="{ln}" w:lineRule="auto"/><w:ind w:firstLine="{first_dxa}"/><w:jc w:val="both"/></w:pPr>
    {_rpr_xml(f, size_pt=theme.body_size_pt)}
  </w:style>
  <w:style w:type="paragraph" w:styleId="Heading1">
    <w:name w:val="heading 1"/>
    <w:basedOn w:val="Normal"/>
    <w:pPr><w:keepNext/><w:spacing w:before="360" w:after="200"/><w:ind w:firstLine="0"/><w:jc w:val="center"/><w:outlineLvl w:val="0"/></w:pPr>
    {_rpr_xml(f, size_pt=16.0, bold=True, color_hex=theme.primary_hex)}
  </w:style>
  <w:style w:type="paragraph" w:styleId="Heading2">
    <w:name w:val="heading 2"/>
    <w:basedOn w:val="Normal"/>
    <w:pPr><w:keepNext/><w:spacing w:before="280" w:after="120"/><w:ind w:firstLine="0"/><w:jc w:val="left"/><w:outlineLvl w:val="1"/></w:pPr>
    {_rpr_xml(f, size_pt=14.0, bold=True, color_hex=theme.secondary_hex)}
  </w:style>
  <w:style w:type="paragraph" w:styleId="Heading3">
    <w:name w:val="heading 3"/>
    <w:basedOn w:val="Normal"/>
    <w:pPr><w:keepNext/><w:spacing w:before="200" w:after="80"/><w:ind w:firstLine="0"/><w:jc w:val="left"/><w:outlineLvl w:val="2"/></w:pPr>
    {_rpr_xml(f, size_pt=13.0, bold=True, italic=True, color_hex=theme.accent_hex)}
  </w:style>
  <w:style w:type="paragraph" w:styleId="Heading4">
    <w:name w:val="heading 4"/>
    <w:basedOn w:val="Normal"/>
    <w:pPr><w:keepNext/><w:spacing w:before="160" w:after="60"/><w:ind w:firstLine="0"/><w:jc w:val="left"/><w:outlineLvl w:val="3"/></w:pPr>
    {_rpr_xml(f, size_pt=12.5, italic=True, color_hex=theme.accent_hex)}
  </w:style>
</w:styles>"""


def build_docx(
    doc: CanonicalDocument,
    output_path: Path,
    *,
    preset: str = "academic_vn",
    include_cover: bool = True,
    include_toc: bool = True,
    page_break_on_h1: bool = False,
    header_text: str = "",
    footer_text: str = "",
    watermark: str = "",
    citations: Optional[Sequence[str]] = None,
) -> Path:
    """Xây dựng tệp Microsoft Word `.docx` chuẩn OOXML từ `CanonicalDocument`."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    theme = DOCX_THEMES.get(preset, DOCX_THEMES["academic_vn"])

    media_entries: List[Tuple[str, str, Path]] = []

    def register_media(asset: MediaAsset) -> Optional[Tuple[str, int, float, float]]:
        img_p = Path(asset.image_path)
        if not img_p.is_file():
            return None
        idx = len(media_entries) + 1
        rid = f"rIdMedia{idx}"
        ext = img_p.suffix.lower() if img_p.suffix.lower() in {".png", ".jpg", ".jpeg"} else ".png"
        arc = f"media/image{idx}{ext}"
        media_entries.append((rid, arc, img_p))
        pw, ph = _read_image_size(img_p)
        aspect = (ph / float(pw)) if pw > 0 else 0.75
        max_w = 10.0 if asset.kind == "cover" else 13.5
        if 0 < pw < 900 and asset.kind != "cover":
            max_w = min(11.0, max(6.0, pw / 110.0))
        h_cm = min(19.0, max_w * aspect)
        w_cm = h_cm / aspect if aspect > 0 else max_w
        return rid, idx, w_cm, h_cm

    # Ánh xạ chú thích chân trang thật (word/footnotes.xml)
    footnote_num_map: Dict[str, int] = {}
    footnotes_xml_items: List[str] = []
    for idx_fn, fn in enumerate(doc.footnotes, 1):
        footnote_num_map[fn.footnote_id] = idx_fn
        footnotes_xml_items.append(
            f'<w:footnote w:id="{idx_fn}">'
            + _text_para(f"[{fn.footnote_id}] {fn.text}", theme, size_pt=10.0, color_hex=theme.muted_hex, align="both", space_after_pt=2.0, line_mult=1.15)
            + "</w:footnote>"
        )

    body: List[str] = []

    # 1. Trang bìa học thuật / báo cáo
    if include_cover:
        if doc.metadata.organization:
            body.append(_text_para(doc.metadata.organization.upper(), theme, size_pt=12.5, bold=True, color_hex=theme.secondary_hex, align="center", space_before_pt=18.0, space_after_pt=8.0))
        if doc.metadata.authors:
            body.append(_text_para(", ".join(doc.metadata.authors).upper(), theme, size_pt=12.5, bold=True, align="center", space_before_pt=24.0, space_after_pt=10.0))
        body.append(_text_para(doc.metadata.title, theme, size_pt=22.0, bold=True, color_hex=theme.primary_hex, align="center", space_before_pt=32.0, space_after_pt=10.0))
        if doc.metadata.subtitle:
            body.append(_text_para(doc.metadata.subtitle, theme, size_pt=13.5, italic=True, color_hex=theme.secondary_hex, align="center", space_after_pt=14.0))
        pub_line = " · ".join(x for x in (doc.metadata.publisher, doc.metadata.date) if x)
        if pub_line:
            body.append(_text_para(pub_line, theme, size_pt=11.5, color_hex=theme.muted_hex, align="center", space_before_pt=24.0, space_after_pt=10.0))
        body.append(_page_break_xml())

    # 2. Mục lục kép
    if include_toc:
        body.append(_hybrid_toc_xml(doc, theme))

    # 3. Toàn bộ thân nội dung
    first_h1 = False
    fig_counter = 0
    tbl_counter = 0
    first_indent_dxa = int(round(theme.first_indent_cm * DXA_PER_CM))

    for blk in doc.blocks:
        bt = blk.block_type
        if bt == BlockType.HEADING_1:
            body.append(
                _text_para(
                    blk.plain_text().strip(),
                    theme,
                    size_pt=16.0,
                    bold=True,
                    color_hex=theme.primary_hex,
                    style_id="Heading1",
                    align="center" if theme.name == "academic_vn" else "left",
                    space_before_pt=18.0,
                    space_after_pt=10.0,
                    keep_next=True,
                    page_break_before=(page_break_on_h1 and first_h1),
                )
            )
            first_h1 = True
        elif bt == BlockType.HEADING_2:
            body.append(
                _text_para(
                    blk.plain_text().strip(),
                    theme,
                    size_pt=14.0,
                    bold=True,
                    color_hex=theme.secondary_hex,
                    style_id="Heading2",
                    align="left",
                    space_before_pt=14.0,
                    space_after_pt=6.0,
                    keep_next=True,
                )
            )
        elif bt == BlockType.HEADING_3:
            body.append(
                _text_para(
                    blk.plain_text().strip(),
                    theme,
                    size_pt=13.0,
                    bold=True,
                    italic=True,
                    color_hex=theme.accent_hex,
                    style_id="Heading3",
                    align="left",
                    space_before_pt=10.0,
                    space_after_pt=4.0,
                    keep_next=True,
                )
            )
        elif bt == BlockType.HEADING_4:
            body.append(
                _text_para(
                    blk.plain_text().strip(),
                    theme,
                    size_pt=12.5,
                    italic=True,
                    color_hex=theme.accent_hex,
                    style_id="Heading4",
                    align="left",
                    space_before_pt=8.0,
                    space_after_pt=4.0,
                    keep_next=True,
                )
            )
        elif bt == BlockType.PARAGRAPH:
            if blk.runs:
                rxml = _runs_xml(
                    blk.runs,
                    theme,
                    base_size_pt=theme.body_size_pt,
                    base_bold=blk.bold,
                    base_italic=blk.italic,
                    footnote_num_map=footnote_num_map,
                )
                body.append(_para_xml(rxml, style_id="Normal", align="both", first_indent_dxa=first_indent_dxa, line_mult=theme.line_mult))
            else:
                body.append(
                    _text_para(
                        blk.text,
                        theme,
                        bold=blk.bold,
                        italic=blk.italic,
                        style_id="Normal",
                        align="both",
                        first_indent_dxa=first_indent_dxa,
                        line_mult=theme.line_mult,
                    )
                )
        elif bt in {BlockType.LIST_ITEM, BlockType.NUMBERED_ITEM}:
            prefix = "• " if bt == BlockType.LIST_ITEM and not blk.plain_text().lstrip().startswith(("•", "-")) else ""
            runs_eff = ([InlineRun(text=prefix)] + list(blk.runs)) if blk.runs else [InlineRun(text=f"{prefix}{blk.text}")]
            rxml = _runs_xml(runs_eff, theme, base_size_pt=theme.body_size_pt, footnote_num_map=footnote_num_map)
            body.append(_para_xml(rxml, style_id="Normal", align="both", left_indent_dxa=int(0.8 * DXA_PER_CM), line_mult=theme.line_mult))
        elif bt == BlockType.BLOCKQUOTE:
            body.append(
                _text_para(
                    blk.plain_text(),
                    theme,
                    size_pt=max(11.0, theme.body_size_pt - 0.5),
                    italic=True,
                    color_hex="334155",
                    align="both",
                    left_indent_dxa=int(1.0 * DXA_PER_CM),
                    right_indent_dxa=int(0.6 * DXA_PER_CM),
                    space_before_pt=6.0,
                    space_after_pt=6.0,
                    left_border_hex=theme.secondary_hex,
                    shading_hex="F8FAFC",
                )
            )
        elif bt == BlockType.CALLOUT:
            bdr_col, bg_col, lbl = CALLOUT_COLORS.get((blk.callout_kind or "note").lower(), CALLOUT_COLORS["note"])
            runs_c = [
                InlineRun(text=f"{lbl}: ", bold=True, color=bdr_col),
                InlineRun(text=blk.text),
            ]
            rxml = _runs_xml(runs_c, theme, base_size_pt=max(11.0, theme.body_size_pt - 1.0))
            body.append(
                _para_xml(
                    rxml,
                    align="left",
                    left_indent_dxa=int(0.4 * DXA_PER_CM),
                    right_indent_dxa=int(0.4 * DXA_PER_CM),
                    space_before_pt=6.0,
                    space_after_pt=8.0,
                    line_mult=1.25,
                    left_border_hex=bdr_col,
                    shading_hex=bg_col,
                )
            )
        elif bt == BlockType.CODE:
            for ln_txt in (blk.text or "").splitlines() or [""]:
                run_c = f'<w:r>{_rpr_xml(theme.font_code, size_pt=9.5, color_hex="1E293B")}<w:t xml:space="preserve">{escape(ln_txt)}</w:t></w:r>'
                body.append(_para_xml(run_c, align="left", left_indent_dxa=int(0.4 * DXA_PER_CM), space_after_pt=1.0, line_mult=1.1, shading_hex="F1F5F9"))
        elif bt == BlockType.EQUATION:
            body.append(
                _text_para(
                    blk.text,
                    theme,
                    size_pt=theme.body_size_pt,
                    italic=True,
                    color_hex=theme.primary_hex,
                    align="center",
                    space_before_pt=8.0,
                    space_after_pt=8.0,
                    box_border_hex="CBD5E1",
                    shading_hex="FAFAFA",
                )
            )
        elif bt == BlockType.TRANSCRIPT_TURN:
            ts_str = f"[{format_timestamp(blk.timestamp_start)}] " if blk.timestamp_start is not None else ""
            spk_str = f"{blk.speaker}: " if blk.speaker else ""
            runs_t = []
            if ts_str:
                runs_t.append(InlineRun(text=ts_str, bold=True, code=True, color=theme.accent_hex))
            if spk_str:
                runs_t.append(InlineRun(text=spk_str, bold=True, color=theme.primary_hex))
            runs_t.append(InlineRun(text=blk.text))
            rxml = _runs_xml(runs_t, theme, base_size_pt=theme.body_size_pt)
            body.append(_para_xml(rxml, align="both", space_before_pt=3.0, space_after_pt=5.0, line_mult=1.25))
        elif bt == BlockType.DIVIDER:
            body.append(_text_para(blk.text or "* * *", theme, bold=True, align="center", space_before_pt=8.0, space_after_pt=8.0))
        elif bt == BlockType.PAGE_BREAK:
            body.append(_page_break_xml())
        elif bt == BlockType.CENTER_NOTE:
            body.append(_text_para(blk.text, theme, size_pt=11.5, italic=True, align="center", space_before_pt=3.0, space_after_pt=3.0))
        elif bt == BlockType.FOOTNOTE:
            fid_lbl = f"[{blk.footnote_id}] " if blk.footnote_id else ""
            body.append(
                _text_para(
                    f"{fid_lbl}{blk.text}",
                    theme,
                    size_pt=10.5,
                    color_hex=theme.muted_hex,
                    align="both",
                    left_indent_dxa=int(0.7 * DXA_PER_CM),
                    space_before_pt=3.0,
                    space_after_pt=3.0,
                    line_mult=1.15,
                )
            )
        elif bt == BlockType.TABLE and blk.table_data:
            tbl_counter += 1
            body.append(_table_xml(blk.table_data, theme, tbl_counter))
        elif bt == BlockType.MEDIA and blk.media_asset:
            reg = register_media(blk.media_asset)
            if reg:
                fig_counter += 1
                rid, did, w_cm, h_cm = reg
                body.append(_inline_image_xml(rid, did, w_cm, h_cm))
                cap = (blk.media_asset.caption or "").strip()
                if cap:
                    if not cap.lower().startswith("hình"):
                        cap = f"Hình {fig_counter}. {cap}"
                    body.append(_text_para(cap, theme, size_pt=10.5, italic=True, color_hex=theme.muted_hex, align="center", space_after_pt=10.0))

    # 4. Tài liệu tham khảo (Bibliography chuẩn treo lề APA/IEEE/TCVN)
    eff_cits = list(citations or [])
    if not eff_cits:
        extra_cits = doc.metadata.extra.get("citations")
        if isinstance(extra_cits, list):
            eff_cits = [str(c).strip() for c in extra_cits if str(c).strip()]
    if eff_cits:
        body.append(
            _text_para(
                "TÀI LIỆU THAM KHẢO",
                theme,
                size_pt=15.0,
                bold=True,
                color_hex=theme.primary_hex,
                style_id="Heading1",
                align="left",
                space_before_pt=18.0,
                space_after_pt=8.0,
                keep_next=True,
            )
        )
        for c_idx, cit in enumerate(eff_cits, 1):
            body.append(
                _text_para(
                    f"[{c_idx}] {cit}",
                    theme,
                    size_pt=max(10.5, theme.body_size_pt - 1.0),
                    align="both",
                    left_indent_dxa=int(0.8 * DXA_PER_CM),
                    space_after_pt=4.0,
                    line_mult=1.2,
                )
            )

    sect_pr = (
        "<w:sectPr>"
        '<w:headerReference w:type="default" r:id="rIdHeader1"/>'
        '<w:footerReference w:type="default" r:id="rIdFooter1"/>'
        '<w:pgSz w:w="11906" w:h="16838"/>'
        f'<w:pgMar w:top="{theme.margin_top_dxa}" w:right="{theme.margin_right_dxa}" w:bottom="{theme.margin_bottom_dxa}" w:left="{theme.margin_left_dxa}" w:header="708" w:footer="708" w:gutter="0"/>'
        "<w:titlePg/>"
        "</w:sectPr>"
    )

    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing">'
        f"<w:body>{''.join(body)}{sect_pr}</w:body></w:document>"
    )

    hdr_label = header_text.strip() or doc.metadata.title
    if watermark.strip():
        hdr_label = f"{hdr_label}   [{watermark.strip()}]"
    header_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        + _text_para(hdr_label, theme, size_pt=9.5, italic=True, color_hex=theme.muted_hex, align="right", space_after_pt=4.0)
        + "</w:hdr>"
    )

    if footer_text.strip():
        footer_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:ftr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            '<w:p><w:pPr><w:jc w:val="center"/></w:pPr>'
            f'<w:r>{_rpr_xml(theme.font_body, size_pt=9.5, color_hex=theme.muted_hex)}<w:t xml:space="preserve">{escape(footer_text.strip())} — Trang </w:t></w:r>'
            f'<w:fldSimple w:instr="PAGE"><w:r>{_rpr_xml(theme.font_body, size_pt=9.5, color_hex=theme.muted_hex)}<w:t>1</w:t></w:r></w:fldSimple>'
            "</w:p></w:ftr>"
        )
    else:
        footer_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:ftr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            '<w:p><w:pPr><w:jc w:val="center"/></w:pPr>'
            f'<w:r>{_rpr_xml(theme.font_body, size_pt=10.0, color_hex=theme.muted_hex)}<w:t xml:space="preserve">Trang </w:t></w:r>'
            f'<w:fldSimple w:instr="PAGE"><w:r>{_rpr_xml(theme.font_body, size_pt=10.0, color_hex=theme.muted_hex)}<w:t>1</w:t></w:r></w:fldSimple>'
            "</w:p></w:ftr>"
        )

    settings_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:settings xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:updateFields w:val="true"/>'
        "</w:settings>"
    )

    footnotes_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:footnotes xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:footnote w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:footnote>'
        '<w:footnote w:type="continuationSeparator" w:id="0"><w:p><w:r><w:continuationSeparator/></w:r></w:p></w:footnote>'
        + "".join(footnotes_xml_items)
        + "</w:footnotes>"
    )

    media_rels = "".join(
        f'<Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="{arc}"/>'
        for rid, arc, _ in media_entries
    )
    fn_rel = (
        '<Relationship Id="rIdFootnotes" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footnotes" Target="footnotes.xml"/>'
        if footnotes_xml_items
        else ""
    )
    doc_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rIdStyles" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        '<Relationship Id="rIdSettings" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings" Target="settings.xml"/>'
        '<Relationship Id="rIdHeader1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" Target="header1.xml"/>'
        '<Relationship Id="rIdFooter1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer" Target="footer1.xml"/>'
        f"{fn_rel}{media_rels}</Relationships>"
    )

    root_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rIdDoc" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        "</Relationships>"
    )

    fn_ct = (
        '<Override PartName="/word/footnotes.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml"/>'
        if footnotes_xml_items
        else ""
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
        f"{fn_ct}</Types>"
    )

    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml)
        zf.writestr("_rels/.rels", root_rels_xml)
        zf.writestr("word/document.xml", document_xml)
        zf.writestr("word/styles.xml", _styles_xml(theme))
        zf.writestr("word/settings.xml", settings_xml)
        zf.writestr("word/header1.xml", header_xml)
        zf.writestr("word/footer1.xml", footer_xml)
        if footnotes_xml_items:
            zf.writestr("word/footnotes.xml", footnotes_xml)
        zf.writestr("word/_rels/document.xml.rels", doc_rels_xml)
        for _, arc, src_img in media_entries:
            zf.write(src_img, arcname=f"word/{arc}")

    return out


def verify_docx(docx_path: Path) -> Dict[str, Any]:
    """Kiểm định tính toàn vẹn cấu trúc ZIP & XML của tệp `.docx`."""
    p = Path(docx_path)
    if not p.is_file():
        return {"ok": False, "error": f"Không tồn tại tệp: {p}"}
    try:
        with zipfile.ZipFile(p, "r") as zf:
            names = set(zf.namelist())
            required = {"[Content_Types].xml", "_rels/.rels", "word/document.xml", "word/styles.xml"}
            missing = sorted(required - names)
            if missing:
                return {"ok": False, "error": f"Thiếu phần bắt buộc: {missing}"}
            for xml_name in names:
                if xml_name.endswith((".xml", ".rels")):
                    ET.fromstring(zf.read(xml_name))
            doc_root = ET.fromstring(zf.read("word/document.xml"))
            para_cnt = sum(1 for el in doc_root.iter() if el.tag.endswith("}p"))
            tbl_cnt = sum(1 for el in doc_root.iter() if el.tag.endswith("}tbl"))
            media_cnt = sum(1 for n in names if n.startswith("word/media/"))
            return {
                "ok": True,
                "size_bytes": p.stat().st_size,
                "paragraphs": para_cnt,
                "tables": tbl_cnt,
                "media_files": media_cnt,
                "has_footnotes": "word/footnotes.xml" in names,
            }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
