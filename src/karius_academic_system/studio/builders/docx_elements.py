"""Pure-OOXML Word Elements, Themes, Native OMML Equations & APA 7th Tables (`docx_elements.py`) — L3."""

from __future__ import annotations

import re
import struct
import xml.etree.ElementTree as ET
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape

_ILLEGAL_XML_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffe\uffff]+")


def _xml_escape(text: Any) -> str:
    """Strip illegal XML 1.0 control characters and escape XML special characters."""
    return escape(_ILLEGAL_XML_RE.sub("", str(text or "")), {'"': "&quot;"})

from karius_academic_system.studio.core.formulas import (
    OMML_NS,
    extract_equation_label,
    latex_to_omml,
    sanitize_bookmark_name,
)
from karius_academic_system.studio.core.ir import (
    CanonicalDocument,
    DocBlock,
    InlineRun,
    TableData,
)

EMU_PER_CM = 360000
DXA_PER_CM = 567
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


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
        name="academic_vn", font_body="Times New Roman", font_code="Consolas", body_size_pt=13.0,
        primary_hex="0F243E", secondary_hex="17365D", accent_hex="1F497D", muted_hex="4A5568",
        table_header_bg="17365D", table_header_fg="FFFFFF", table_zebra_bg="F4F7FA",
        first_indent_cm=1.0, line_mult=1.35, margin_left_dxa=1701, margin_right_dxa=1134,
        margin_top_dxa=1417, margin_bottom_dxa=1417,
    ),
    "kas_academic_12pt": DocxTheme(
        name="kas_academic_12pt", font_body="Times New Roman", font_code="Consolas", body_size_pt=12.0,
        primary_hex="000000", secondary_hex="000000", accent_hex="000000", muted_hex="333333",
        table_header_bg="E8ECEF", table_header_fg="000000", table_zebra_bg="F8F9FA",
        first_indent_cm=1.0, line_mult=1.30, margin_left_dxa=1701, margin_right_dxa=1134,
        margin_top_dxa=1417, margin_bottom_dxa=1417,
    ),
    "report": DocxTheme(
        name="report", font_body="Calibri", font_code="Consolas", body_size_pt=11.5,
        primary_hex="0C4A6E", secondary_hex="0369A1", accent_hex="0284C7", muted_hex="475569",
        table_header_bg="0C4A6E", table_header_fg="FFFFFF", table_zebra_bg="F0F9FF",
        first_indent_cm=0.0, line_mult=1.25, margin_left_dxa=1417, margin_right_dxa=1417,
        margin_top_dxa=1275, margin_bottom_dxa=1275,
    ),
    "transcript": DocxTheme(
        name="transcript", font_body="Times New Roman", font_code="Consolas", body_size_pt=12.5,
        primary_hex="1E293B", secondary_hex="0F766E", accent_hex="0369A1", muted_hex="64748B",
        table_header_bg="1E293B", table_header_fg="FFFFFF", table_zebra_bg="F8FAFC",
        first_indent_cm=0.0, line_mult=1.3, margin_left_dxa=1417, margin_right_dxa=1134,
        margin_top_dxa=1275, margin_bottom_dxa=1275,
    ),
    "minimal": DocxTheme(
        name="minimal", font_body="Georgia", font_code="Courier New", body_size_pt=12.0,
        primary_hex="111827", secondary_hex="374151", accent_hex="4B5563", muted_hex="6B7280",
        table_header_bg="374151", table_header_fg="FFFFFF", table_zebra_bg="F9FAFB",
        first_indent_cm=0.0, line_mult=1.3, margin_left_dxa=1417, margin_right_dxa=1417,
        margin_top_dxa=1417, margin_bottom_dxa=1417,
    ),
}

CALLOUT_COLORS: Dict[str, Tuple[str, str, str]] = {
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
    shd = f'<w:shd w:val="clear" w:color="auto" w:fill="{_xml_escape(shading_hex)}"/>' if shading_hex else ""
    ef = _xml_escape(font_name)
    ec = _xml_escape(color_hex)
    return (
        "<w:rPr>"
        f'<w:rFonts w:ascii="{ef}" w:hAnsi="{ef}" w:eastAsia="{ef}" w:cs="{ef}"/>'
        f"{b}{i}{u}"
        f'<w:color w:val="{ec}"/>'
        f'<w:sz w:val="{hp}"/><w:szCs w:val="{hp}"/>'
        f"{va}{shd}</w:rPr>"
    )


def _safe_omml_xml(latex_expr: str, *, display: bool) -> Optional[str]:
    """Generate and validate Word OOXML OMML (`<m:oMath>` or `<m:oMathPara>`); return `None` on invalid XML."""
    expr = _ILLEGAL_XML_RE.sub("", latex_expr or "").strip()
    if not expr:
        return None
    try:
        raw = latex_to_omml(expr, display=display)
        ET.fromstring(f'<root xmlns:w="{W_NS}" xmlns:m="{OMML_NS}">{raw}</root>')
        return raw.replace(f' xmlns:m="{OMML_NS}"', "")
    except Exception:
        return None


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
        if r.latex:
            omml = _safe_omml_xml(r.latex, display=False)
            if omml is not None:
                out.append(omml)
                continue
            rpr_m = _rpr_xml("Cambria Math", size_pt=base_size_pt, italic=True, color_hex=base_color)
            out.append(f'<w:r>{rpr_m}<w:t xml:space="preserve">{_xml_escape(r.text or r.latex)}</w:t></w:r>')
            continue
        font = theme.font_code if r.code else theme.font_body
        sz = max(9.5, base_size_pt - 1.5) if r.code else base_size_pt
        col = r.color.lstrip("#") if r.color else base_color
        rpr = _rpr_xml(
            font, size_pt=sz, bold=(base_bold or r.bold), italic=(base_italic or r.italic),
            underline=r.underline, color_hex=col, superscript=r.superscript, subscript=r.subscript,
            shading_hex="EEF2F6" if r.code else "",
        )
        out.append(f'<w:r>{rpr}<w:t xml:space="preserve">{_xml_escape(r.text)}</w:t></w:r>')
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
    ind_parts = ([f'w:left="{left_indent_dxa}"'] if left_indent_dxa else []) + ([f'w:right="{right_indent_dxa}"'] if right_indent_dxa else []) + [f'w:firstLine="{first_indent_dxa}"']
    sb, sa, ln = int(round(space_before_pt * 20)), int(round(space_after_pt * 20)), int(round(240 * line_mult))
    return (
        "<w:p>"
        f"<w:pPr>{pstyle}{kn}{pbb}{bdr}{shd}"
        f'<w:spacing w:before="{sb}" w:after="{sa}" w:line="{ln}" w:lineRule="auto"/>'
        f"<w:ind {' '.join(ind_parts)}/>"
        f'<w:jc w:val="{align}"/></w:pPr>'
        f"{inner_runs_xml}</w:p>"
    )


def _text_para(
    text: str,
    theme: DocxTheme,
    *,
    size_pt: Optional[float] = None,
    bold: bool = False,
    italic: bool = False,
    color_hex: str = "111111",
    font_override: str = "",
    **kwargs: Any,
) -> str:
    sz = size_pt if size_pt is not None else theme.body_size_pt
    fn = font_override or theme.font_body
    run = f'<w:r>{_rpr_xml(fn, size_pt=sz, bold=bold, italic=italic, color_hex=color_hex)}<w:t xml:space="preserve">{_xml_escape(text or "")}</w:t></w:r>'
    return _para_xml(run, **kwargs)


def _extract_block_eq_meta(blk: DocBlock, latex_expr: str, *, default_num: bool = True) -> Tuple[str, str, str]:
    """Return `(clean_latex, eq_num, eq_label)` from `FormulaData`, `metadata`/`meta`, and `\\label{...}`."""
    fd = blk.formula_data
    clean_latex, inline_label = extract_equation_label(latex_expr)
    meta_dict: Dict[str, Any] = {}
    if isinstance(getattr(blk, "metadata", None), dict):
        meta_dict.update(blk.metadata)
    alt_meta = getattr(blk, "meta", None)
    if isinstance(alt_meta, dict):
        meta_dict.update(alt_meta)
    eq_num = ((fd.equation_number if fd else "") or str(meta_dict.get("equation_number") or "")).strip()
    eq_label = (inline_label or str(meta_dict.get("equation_label") or "")).strip()
    if default_num and eq_label and not eq_num:
        eq_num = "(1)"
    return clean_latex, eq_num, eq_label


def _equation_block_xml(
    blk: DocBlock,
    theme: DocxTheme,
    *,
    bookmark_id: Optional[int] = None,
    bookmark_name: Optional[str] = None,
    equation_number: Optional[str] = None,
) -> str:
    """Render `BlockType.EQUATION` as native editable Word OMML `<m:oMathPara>` (1x3 borderless table when numbered/labeled)."""
    fd = blk.formula_data
    raw_latex = (fd.latex if fd and fd.latex else blk.text or (fd.raw if fd else "")).strip()
    latex_expr, eq_num, eq_label = _extract_block_eq_meta(blk, raw_latex, default_num=(equation_number is None))
    if equation_number is not None:
        eq_num = equation_number.strip()
    omml_para = _safe_omml_xml(latex_expr, display=True)
    if omml_para is None:
        fallback = (fd.unicode_pretty if fd and fd.unicode_pretty else latex_expr) or blk.text
        num_suffix = f"   {eq_num if eq_num.startswith('(') else f'({eq_num})'}" if eq_num else ""
        return _text_para(
            f"{fallback}{num_suffix}",
            theme,
            size_pt=theme.body_size_pt,
            italic=True,
            color_hex=theme.primary_hex,
            font_override="Cambria Math",
            align="center",
            space_before_pt=8.0,
            space_after_pt=8.0,
        )

    math_p = _para_xml(omml_para, align="center", space_before_pt=6.0, space_after_pt=6.0, line_mult=1.2)
    if not eq_num and not eq_label:
        return math_p

    num_label = eq_num if eq_num.startswith("(") else f"({eq_num})"
    bm_name = bookmark_name or sanitize_bookmark_name(eq_label or f"eq_{num_label.strip('()')}")
    bm_id = bookmark_id if bookmark_id is not None else (1000 + (zlib.crc32(f"{bm_name}:{num_label}".encode()) % 900000))
    w_side = int(round(1.6 * DXA_PER_CM))
    w_mid = int(round(12.8 * DXA_PER_CM))
    no_bdr = (
        "<w:tblBorders>"
        '<w:top w:val="none"/><w:left w:val="none"/><w:bottom w:val="none"/>'
        '<w:right w:val="none"/><w:insideH w:val="none"/><w:insideV w:val="none"/>'
        "</w:tblBorders>"
    )
    num_run = (
        f'<w:bookmarkStart w:id="{bm_id}" w:name="{_xml_escape(bm_name)}"/>'
        f'<w:r>{_rpr_xml(theme.font_body, size_pt=theme.body_size_pt, color_hex=theme.muted_hex)}'
        f'<w:t xml:space="preserve">{_xml_escape(num_label)}</w:t></w:r>'
        f'<w:bookmarkEnd w:id="{bm_id}"/>'
    )
    num_p = _para_xml(num_run, align="right", space_before_pt=6.0, space_after_pt=6.0)
    return (
        f'<w:tbl><w:tblPr><w:tblW w:w="5000" w:type="pct"/><w:jc w:val="center"/>{no_bdr}</w:tblPr>'
        f'<w:tblGrid><w:gridCol w:w="{w_side}"/><w:gridCol w:w="{w_mid}"/><w:gridCol w:w="{w_side}"/></w:tblGrid>'
        "<w:tr>"
        '<w:tc><w:tcPr><w:tcW w:w="500" w:type="pct"/><w:vAlign w:val="center"/></w:tcPr><w:p/></w:tc>'
        f'<w:tc><w:tcPr><w:tcW w:w="4000" w:type="pct"/><w:vAlign w:val="center"/></w:tcPr>{math_p}</w:tc>'
        f'<w:tc><w:tcPr><w:tcW w:w="500" w:type="pct"/><w:vAlign w:val="center"/></w:tcPr>{num_p}</w:tc>'
        "</w:tr></w:tbl>"
    )


def _page_break_xml() -> str:
    return '<w:p><w:r><w:br w:type="page"/></w:r></w:p>'


def _inline_image_xml(rel_id: str, docpr_id: int, width_cm: float, height_cm: float) -> str:
    cx, cy = int(round(width_cm * EMU_PER_CM)), int(round(height_cm * EMU_PER_CM))
    return (
        '<w:p><w:pPr><w:keepNext/><w:spacing w:before="160" w:after="60"/><w:jc w:val="center"/></w:pPr>'
        "<w:r><w:drawing>"
        f'<wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="{cx}" cy="{cy}"/>'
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


def _table_xml(tdata: TableData, theme: DocxTheme, table_num: int, *, apa7: bool = False, lang: str = "vi") -> str:
    if not tdata.rows:
        return ""
    if apa7:
        from karius_academic_system.studio.visuals.tables import render_table_docx_xml

        raw_tbl = render_table_docx_xml(tdata, table_num=table_num, font_name=theme.font_body, lang=lang)
        clean_tbl = _ILLEGAL_XML_RE.sub("", raw_tbl.replace(f' xmlns:w="{W_NS}"', ""))
        cap_xml = ""
        if tdata.caption.strip():
            lbl = f"Bảng {table_num}" if lang.lower().startswith("vi") else f"Table {table_num}"
            cap_xml = _text_para(lbl, theme, size_pt=11.0, bold=True, align="left", space_before_pt=8.0, space_after_pt=2.0, keep_next=True) + _text_para(
                tdata.caption.strip(), theme, size_pt=11.0, italic=True, align="left", space_after_pt=4.0, keep_next=True
            )
        return cap_xml + clean_tbl + _text_para("", theme, size_pt=4.0, space_after_pt=4.0)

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
                val, theme, size_pt=max(10.0, theme.body_size_pt - 1.5), bold=is_hdr, color_hex=fg_col,
                align="center" if is_hdr else "left", space_before_pt=1.5, space_after_pt=1.5, line_mult=1.15,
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
    w0, w1 = int(round(13.2 * DXA_PER_CM)), int(round(2.8 * DXA_PER_CM))
    rows: List[str] = []
    for ent in entries:
        lvl = int(ent["level"])
        indent = int((lvl - 1) * 0.55 * DXA_PER_CM)
        p0 = _text_para(
            ent["title"], theme, size_pt=12.0 if lvl <= 2 else 11.0, bold=(lvl == 1), italic=(lvl >= 3),
            color_hex=theme.primary_hex if lvl == 1 else "1E293B", align="left", left_indent_dxa=indent,
            space_before_pt=2.0, space_after_pt=2.0, line_mult=1.2,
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
            "Mục lục động Microsoft Word (nhấn chuột phải -> Update Field để cập nhật số trang):",
            theme, size_pt=9.5, italic=True, color_hex=theme.muted_hex, align="left", space_before_pt=10.0, space_after_pt=2.0,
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
    f, hp = theme.font_body, int(round(theme.body_size_pt * 2))
    first_dxa, ln = int(round(theme.first_indent_cm * DXA_PER_CM)), int(round(240 * theme.line_mult))
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="{W_NS}">
  <w:docDefaults><w:rPrDefault><w:rPr>
    <w:rFonts w:ascii="{f}" w:hAnsi="{f}" w:eastAsia="{f}" w:cs="{f}"/>
    <w:sz w:val="{hp}"/><w:szCs w:val="{hp}"/>
  </w:rPr></w:rPrDefault></w:docDefaults>
  <w:style w:type="paragraph" w:default="1" w:styleId="Normal">
    <w:name w:val="Normal"/>
    <w:pPr><w:spacing w:after="80" w:line="{ln}" w:lineRule="auto"/><w:ind w:firstLine="{first_dxa}"/><w:jc w:val="both"/></w:pPr>
    {_rpr_xml(f, size_pt=theme.body_size_pt)}
  </w:style>
  <w:style w:type="paragraph" w:styleId="Heading1">
    <w:name w:val="heading 1"/><w:basedOn w:val="Normal"/>
    <w:pPr><w:keepNext/><w:spacing w:before="360" w:after="200"/><w:ind w:firstLine="0"/><w:jc w:val="center"/><w:outlineLvl w:val="0"/></w:pPr>
    {_rpr_xml(f, size_pt=16.0, bold=True, color_hex=theme.primary_hex)}
  </w:style>
  <w:style w:type="paragraph" w:styleId="Heading2">
    <w:name w:val="heading 2"/><w:basedOn w:val="Normal"/>
    <w:pPr><w:keepNext/><w:spacing w:before="280" w:after="120"/><w:ind w:firstLine="0"/><w:jc w:val="left"/><w:outlineLvl w:val="1"/></w:pPr>
    {_rpr_xml(f, size_pt=14.0, bold=True, color_hex=theme.secondary_hex)}
  </w:style>
  <w:style w:type="paragraph" w:styleId="Heading3">
    <w:name w:val="heading 3"/><w:basedOn w:val="Normal"/>
    <w:pPr><w:keepNext/><w:spacing w:before="200" w:after="80"/><w:ind w:firstLine="0"/><w:jc w:val="left"/><w:outlineLvl w:val="2"/></w:pPr>
    {_rpr_xml(f, size_pt=13.0, bold=True, italic=True, color_hex=theme.accent_hex)}
  </w:style>
  <w:style w:type="paragraph" w:styleId="Heading4">
    <w:name w:val="heading 4"/><w:basedOn w:val="Normal"/>
    <w:pPr><w:keepNext/><w:spacing w:before="160" w:after="60"/><w:ind w:firstLine="0"/><w:jc w:val="left"/><w:outlineLvl w:val="3"/></w:pPr>
    {_rpr_xml(f, size_pt=12.5, italic=True, color_hex=theme.accent_hex)}
  </w:style>
</w:styles>"""
