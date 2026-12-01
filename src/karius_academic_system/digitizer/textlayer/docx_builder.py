#!/usr/bin/env python3
"""Publication-grade Word (.docx) builder from JSON IR (Times New Roman, Black, 12pt, Justified)."""

from __future__ import annotations

from . import paths as _paths

import argparse
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from docx import Document
from docx.enum.section import WD_ORIENT, WD_SECTION
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.opc.constants import CONTENT_TYPE as CT
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.opc.packuri import PackURI
from docx.opc.part import Part
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt, RGBColor
from PIL import Image

FONT_NAME = "Times New Roman"
BLACK = RGBColor(0x00, 0x00, 0x00)
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _set_run_font(
    run_el_or_run: Any,
    *,
    size_pt: float = 12.0,
    bold: bool = False,
    italic: bool = False,
    sup: bool = False,
    sub: bool = False,
) -> None:
    """Apply Times New Roman + pure black (#000000) to a python-docx Run."""
    run = run_el_or_run
    run.font.name = FONT_NAME
    run.font.size = Pt(size_pt)
    run.font.color.rgb = BLACK
    run.bold = bold
    run.italic = italic
    if sup:
        run.font.superscript = True
    elif sub:
        run.font.subscript = True
    rPr = run._r.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = OxmlElement("w:rFonts")
        rPr.insert(0, rFonts)
    rFonts.set(qn("w:ascii"), FONT_NAME)
    rFonts.set(qn("w:hAnsi"), FONT_NAME)
    rFonts.set(qn("w:cs"), FONT_NAME)
    rFonts.set(qn("w:eastAsia"), FONT_NAME)


def _set_style_font(style: Any, *, size_pt: float, bold: bool = False, italic: bool = False) -> None:
    style.font.name = FONT_NAME
    style.font.size = Pt(size_pt)
    style.font.color.rgb = BLACK
    style.font.bold = bold
    style.font.italic = italic
    rPr = style.element.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = OxmlElement("w:rFonts")
        rPr.insert(0, rFonts)
    rFonts.set(qn("w:ascii"), FONT_NAME)
    rFonts.set(qn("w:hAnsi"), FONT_NAME)
    rFonts.set(qn("w:cs"), FONT_NAME)
    rFonts.set(qn("w:eastAsia"), FONT_NAME)
    color = rPr.find(qn("w:color"))
    if color is None:
        color = OxmlElement("w:color")
        rPr.append(color)
    color.set(qn("w:val"), "000000")
    # Remove theme color overrides if any
    for attr in ("w:themeColor", "w:themeShade", "w:themeTint"):
        if color.get(qn(attr)) is not None:
            del color.attrib[qn(attr)]


def _set_outline_level(style: Any, level: int) -> None:
    pPr = style.element.get_or_add_pPr()
    for old in pPr.findall(qn("w:outlineLvl")):
        pPr.remove(old)
    el = OxmlElement("w:outlineLvl")
    el.set(qn("w:val"), str(level))
    pPr.append(el)


def _enable_update_fields_on_open(doc: Document) -> None:
    """Tell MS Word to automatically refresh TOC page numbers upon opening."""
    settings = doc.settings.element
    if settings.find(qn("w:updateFields")) is None:
        uf = OxmlElement("w:updateFields")
        uf.set(qn("w:val"), "true")
        settings.append(uf)


def _make_ooxml_run(
    text: str,
    *,
    size_half_pt: int = 20,  # 10pt = 20 half-points
    bold: bool = False,
    italic: bool = False,
    sup: bool = False,
    sub: bool = False,
) -> Any:
    r = OxmlElement("w:r")
    rPr = OxmlElement("w:rPr")
    rFonts = OxmlElement("w:rFonts")
    for k in ("ascii", "hAnsi", "cs", "eastAsia"):
        rFonts.set(qn(f"w:{k}"), FONT_NAME)
    rPr.append(rFonts)
    if bold:
        rPr.append(OxmlElement("w:b"))
    if italic:
        rPr.append(OxmlElement("w:i"))
    color = OxmlElement("w:color")
    color.set(qn("w:val"), "000000")
    rPr.append(color)
    sz = OxmlElement("w:sz")
    sz.set(qn("w:val"), str(size_half_pt))
    rPr.append(sz)
    szCs = OxmlElement("w:szCs")
    szCs.set(qn("w:val"), str(size_half_pt))
    rPr.append(szCs)
    if sup:
        va = OxmlElement("w:vertAlign")
        va.set(qn("w:val"), "superscript")
        rPr.append(va)
    elif sub:
        va = OxmlElement("w:vertAlign")
        va.set(qn("w:val"), "subscript")
        rPr.append(va)
    r.append(rPr)
    t = OxmlElement("w:t")
    t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    t.text = text
    r.append(t)
    return r


class FootnotesManager:
    """Manages genuine OOXML word/footnotes.xml part compatible with Word, LibreOffice, and Google Docs."""

    def __init__(self, doc: Document) -> None:
        self.doc = doc
        self.next_id = 1
        self.pending_tables: List[Dict[str, Any]] = []
        self.root = parse_xml(
            f'<w:footnotes {nsdecls("w")}>'
            '  <w:footnote w:type="separator" w:id="-1">'
            '    <w:p><w:pPr><w:spacing w:after="0" w:line="240" w:lineRule="auto"/></w:pPr>'
            '      <w:r><w:separator/></w:r></w:p>'
            '  </w:footnote>'
            '  <w:footnote w:type="continuationSeparator" w:id="0">'
            '    <w:p><w:pPr><w:spacing w:after="0" w:line="240" w:lineRule="auto"/></w:pPr>'
            '      <w:r><w:continuationSeparator/></w:r></w:p>'
            '  </w:footnote>'
            '</w:footnotes>'
        )

    def add_footnote(self, paragraph: Any, fn_obj: Dict[str, Any]) -> int:
        """Insert a native footnote reference into `paragraph` and append footnote body to footnotes.xml."""
        fn_id = self.next_id
        self.next_id += 1

        # 1. Insert footnoteReference run in body paragraph
        r_ref = OxmlElement("w:r")
        rPr = OxmlElement("w:rPr")
        rFonts = OxmlElement("w:rFonts")
        for k in ("ascii", "hAnsi", "cs", "eastAsia"):
            rFonts.set(qn(f"w:{k}"), FONT_NAME)
        rPr.append(rFonts)
        color = OxmlElement("w:color")
        color.set(qn("w:val"), "000000")
        rPr.append(color)
        sz = OxmlElement("w:sz")
        sz.set(qn("w:val"), "20")
        rPr.append(sz)
        va = OxmlElement("w:vertAlign")
        va.set(qn("w:val"), "superscript")
        rPr.append(va)
        r_ref.append(rPr)
        fn_ref_el = OxmlElement("w:footnoteReference")
        fn_ref_el.set(qn("w:id"), str(fn_id))
        r_ref.append(fn_ref_el)
        paragraph._p.append(r_ref)

        # 2. Build footnote element inside word/footnotes.xml (Times New Roman 10pt, black, justified)
        fn_el = OxmlElement("w:footnote")
        fn_el.set(qn("w:id"), str(fn_id))

        p = self._make_fn_paragraph()
        # Leading auto-ref number + original label tag
        r_num = OxmlElement("w:r")
        rPr_n = OxmlElement("w:rPr")
        rFonts_n = OxmlElement("w:rFonts")
        for k in ("ascii", "hAnsi", "cs", "eastAsia"):
            rFonts_n.set(qn(f"w:{k}"), FONT_NAME)
        rPr_n.append(rFonts_n)
        col_n = OxmlElement("w:color")
        col_n.set(qn("w:val"), "000000")
        rPr_n.append(col_n)
        sz_n = OxmlElement("w:sz")
        sz_n.set(qn("w:val"), "20")
        rPr_n.append(sz_n)
        va_n = OxmlElement("w:vertAlign")
        va_n.set(qn("w:val"), "superscript")
        rPr_n.append(va_n)
        r_num.append(rPr_n)
        r_num.append(OxmlElement("w:footnoteRef"))
        p.append(r_num)

        orig_lbl = fn_obj.get("label", "").strip()
        if orig_lbl:
            p.append(_make_ooxml_run(f" [{orig_lbl}] ", size_half_pt=20, bold=True))
        else:
            p.append(_make_ooxml_run(" ", size_half_pt=20))

        for run_spec in fn_obj.get("runs", []):
            p.append(
                _make_ooxml_run(
                    run_spec.get("text", ""),
                    size_half_pt=20,
                    bold=bool(run_spec.get("bold")),
                    italic=bool(run_spec.get("italic")),
                    sup=bool(run_spec.get("sup")),
                    sub=bool(run_spec.get("sub")),
                )
            )
        fn_el.append(p)

        # Queue any footnote-owned multi-column tables for crisp native Word table rendering right below the anchor paragraph
        # (Word, Google Docs & LibreOffice all render native body tables reliably, whereas LibreOffice/Google Docs collapse <w:tbl> inside <w:footnote>)
        fn_tables = fn_obj.get("tables", [])
        if fn_tables:
            p.append(
                _make_ooxml_run(
                    f" (Xem bảng số liệu kèm Chú thích {fn_id} [{orig_lbl}] trình bày ngay dưới đoạn văn bản tương ứng).",
                    size_half_pt=20,
                    italic=True,
                )
            )
            post_txt = "".join(r.get("text", "") for r in fn_obj.get("post_runs", [])).strip()
            for t_i, tb in enumerate(fn_tables):
                tb_blk = dict(tb)
                tb_blk["type"] = "table"
                base_title = tb.get("title", "").strip()
                tb_blk["subtitle"] = (
                    f"Bảng kèm Chú thích {fn_id} [{orig_lbl}]: {base_title}"
                    if base_title
                    else f"Bảng số liệu kèm Chú thích {fn_id} [{orig_lbl}]"
                )
                if t_i == len(fn_tables) - 1 and post_txt:
                    tb_blk["notes"] = list(tb.get("notes", [])) + [post_txt]
                self.pending_tables.append(tb_blk)
        elif fn_obj.get("post_runs"):
            pp = self._make_fn_paragraph()
            for run_spec in fn_obj["post_runs"]:
                pp.append(
                    _make_ooxml_run(
                        run_spec.get("text", ""),
                        size_half_pt=20,
                        bold=bool(run_spec.get("bold")),
                        italic=bool(run_spec.get("italic")),
                        sup=bool(run_spec.get("sup")),
                        sub=bool(run_spec.get("sub")),
                    )
                )
            fn_el.append(pp)

        # Append any nested translator sub-footnotes cleanly inside the same native Word footnote
        for sub in fn_obj.get("subnotes", []):
            sp = self._make_fn_paragraph(indent_left_twips=280)
            sub_lbl = sub.get("label", "*").strip()
            sp.append(_make_ooxml_run(f"{sub_lbl} ", size_half_pt=19, bold=True))
            for run_spec in sub.get("runs", []):
                sp.append(
                    _make_ooxml_run(
                        run_spec.get("text", ""),
                        size_half_pt=19,
                        bold=bool(run_spec.get("bold")),
                        italic=bool(run_spec.get("italic")),
                        sup=bool(run_spec.get("sup")),
                        sub=bool(run_spec.get("sub")),
                    )
                )
            fn_el.append(sp)

        self.root.append(fn_el)
        return fn_id

    @staticmethod
    def _make_fn_table(tb: Dict[str, Any]) -> Any:
        rows = tb.get("rows", [])
        header_rows = int(tb.get("header_rows", 1))
        size_half_pt = int(round(float(tb.get("font_size_pt", 9.5)) * 2))
        center_cols = set(tb.get("center_cols", []))
        italic_rows = set(tb.get("italic_rows", []))
        n_cols = max((len(r) for r in rows), default=1)
        tbl = OxmlElement("w:tbl")
        tblPr = parse_xml(
            f'<w:tblPr {nsdecls("w")}>'
            '  <w:tblW w:w="5000" w:type="pct"/>'
            '  <w:jc w:val="center"/>'
            '  <w:tblBorders>'
            '    <w:top w:val="single" w:sz="6" w:space="0" w:color="000000"/>'
            '    <w:bottom w:val="single" w:sz="6" w:space="0" w:color="000000"/>'
            '    <w:left w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
            '    <w:right w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
            '    <w:insideH w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
            '    <w:insideV w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
            '  </w:tblBorders>'
            '  <w:tblCellMar>'
            '    <w:top w:w="40" w:type="dxa"/>'
            '    <w:bottom w:w="40" w:type="dxa"/>'
            '    <w:left w:w="60" w:type="dxa"/>'
            '    <w:right w:w="60" w:type="dxa"/>'
            '  </w:tblCellMar>'
            '</w:tblPr>'
        )
        tbl.append(tblPr)
        for r_idx, row_data in enumerate(rows):
            tr = OxmlElement("w:tr")
            trPr = OxmlElement("w:trPr")
            trPr.append(OxmlElement("w:cantSplit"))
            if r_idx < header_rows:
                trPr.append(OxmlElement("w:tblHeader"))
            tr.append(trPr)
            is_hdr = r_idx < header_rows
            is_it_row = r_idx in italic_rows
            first_cell = str(row_data[0]).strip() if row_data else ""
            is_total = first_cell.startswith(("Tổng số", "Tổng cộng"))
            for c_idx in range(n_cols):
                val = str(row_data[c_idx]) if c_idx < len(row_data) else ""
                tc = OxmlElement("w:tc")
                p = OxmlElement("w:p")
                pPr = OxmlElement("w:pPr")
                jc = OxmlElement("w:jc")
                is_num = bool(re.match(r"^[\d\s\.,\-\+/%]+$", val.strip())) and bool(val.strip())
                if is_hdr or c_idx in center_cols:
                    jc.set(qn("w:val"), "center")
                elif is_num:
                    jc.set(qn("w:val"), "right")
                else:
                    jc.set(qn("w:val"), "left")
                pPr.append(jc)
                sp = OxmlElement("w:spacing")
                sp.set(qn("w:before"), "15")
                sp.set(qn("w:after"), "15")
                sp.set(qn("w:line"), "240")
                sp.set(qn("w:lineRule"), "auto")
                pPr.append(sp)
                ind = OxmlElement("w:ind")
                ind.set(qn("w:firstLine"), "0")
                ind.set(qn("w:left"), "0")
                pPr.append(ind)
                p.append(pPr)
                p.append(_make_ooxml_run(val, size_half_pt=size_half_pt, bold=(is_hdr or is_total), italic=is_it_row))
                tc.append(p)
                tr.append(tc)
            tbl.append(tr)
        return tbl

    @staticmethod
    def _make_fn_paragraph(indent_left_twips: int = 0) -> Any:
        p = OxmlElement("w:p")
        pPr = OxmlElement("w:pPr")
        jc = OxmlElement("w:jc")
        jc.set(qn("w:val"), "both")
        pPr.append(jc)
        sp = OxmlElement("w:spacing")
        sp.set(qn("w:before"), "20")
        sp.set(qn("w:after"), "40")
        sp.set(qn("w:line"), "260")
        sp.set(qn("w:lineRule"), "auto")
        pPr.append(sp)
        ind = OxmlElement("w:ind")
        ind.set(qn("w:firstLine"), "0")
        if indent_left_twips > 0:
            ind.set(qn("w:left"), str(indent_left_twips))
        else:
            ind.set(qn("w:left"), "0")
        pPr.append(ind)
        p.append(pPr)
        return p

    def finalize(self) -> None:
        """Attach word/footnotes.xml to the DOCX package if any footnotes were added."""
        if self.next_id <= 1:
            return
        from lxml import etree

        xml_bytes = etree.tostring(
            self.root,
            xml_declaration=True,
            encoding="UTF-8",
            standalone=True,
        )
        part = Part(
            PackURI("/word/footnotes.xml"),
            CT.WML_FOOTNOTES,
            xml_bytes,
            self.doc.part.package,
        )
        self.doc.part.relate_to(part, RT.FOOTNOTES)


def _configure_document_styles(doc: Document) -> None:
    """Configure A4 margins, footer page numbering, and strict Times New Roman Black 12pt styles."""
    section = doc.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(2.0)
    section.bottom_margin = Cm(2.0)
    section.left_margin = Cm(3.0)
    section.right_margin = Cm(2.0)
    section.different_first_page_header_footer = True

    # Footer: centered page number in Times New Roman 11pt Black
    footer = section.footer
    fp = footer.paragraphs[0]
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fp.paragraph_format.space_before = Pt(0)
    fp.paragraph_format.space_after = Pt(0)
    r_begin = fp.add_run()
    _set_run_font(r_begin, size_pt=11.0)
    fld1 = OxmlElement("w:fldChar")
    fld1.set(qn("w:fldCharType"), "begin")
    r_begin._r.append(fld1)

    r_instr = fp.add_run()
    _set_run_font(r_instr, size_pt=11.0)
    instr = OxmlElement("w:instrText")
    instr.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    instr.text = " PAGE "
    r_instr._r.append(instr)

    r_sep = fp.add_run()
    _set_run_font(r_sep, size_pt=11.0)
    fld2 = OxmlElement("w:fldChar")
    fld2.set(qn("w:fldCharType"), "separate")
    r_sep._r.append(fld2)

    r_end = fp.add_run()
    _set_run_font(r_end, size_pt=11.0)
    fld3 = OxmlElement("w:fldChar")
    fld3.set(qn("w:fldCharType"), "end")
    r_end._r.append(fld3)

    # Normal style: Times New Roman 12pt Black Justified
    normal = doc.styles["Normal"]
    _set_style_font(normal, size_pt=12.0, bold=False, italic=False)
    normal.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    normal.paragraph_format.first_line_indent = Cm(1.0)
    normal.paragraph_format.line_spacing = 1.2
    normal.paragraph_format.space_before = Pt(0)
    normal.paragraph_format.space_after = Pt(6)
    normal.paragraph_format.widow_control = True

    # Heading 1-4: all Times New Roman, pure Black (#000000), explicit outlineLvl
    h_specs = [
        ("Heading 1", 14.0, True, False, WD_ALIGN_PARAGRAPH.CENTER, 18, 10, 0),
        ("Heading 2", 13.0, True, False, WD_ALIGN_PARAGRAPH.CENTER, 16, 8, 1),
        ("Heading 3", 12.0, True, False, WD_ALIGN_PARAGRAPH.LEFT, 12, 6, 2),
        ("Heading 4", 12.0, True, True, WD_ALIGN_PARAGRAPH.LEFT, 10, 4, 3),
    ]
    for name, sz, bld, itl, align, sb, sa, olvl in h_specs:
        st = doc.styles[name]
        _set_style_font(st, size_pt=sz, bold=bld, italic=itl)
        st.paragraph_format.alignment = align
        st.paragraph_format.first_line_indent = Cm(0)
        st.paragraph_format.left_indent = Cm(0)
        st.paragraph_format.line_spacing = 1.2
        st.paragraph_format.space_before = Pt(sb)
        st.paragraph_format.space_after = Pt(sa)
        st.paragraph_format.keep_with_next = True
        st.paragraph_format.widow_control = True
        _set_outline_level(st, olvl)

    _enable_update_fields_on_open(doc)


def _add_runs_to_paragraph(
    p: Any,
    runs: List[Dict[str, Any]],
    fn_mgr: FootnotesManager,
    *,
    size_pt: float = 12.0,
    force_bold: bool = False,
    force_italic: bool = False,
) -> None:
    for r_spec in runs:
        txt = r_spec.get("text", "")
        has_fn = "footnote" in r_spec
        if has_fn:
            # Replace the original footnote label superscript with a native clickable Word footnote reference
            fn_mgr.add_footnote(p, r_spec["footnote"])
            continue
        if not txt:
            continue
        run = p.add_run(txt)
        _set_run_font(
            run,
            size_pt=size_pt,
            bold=force_bold or bool(r_spec.get("bold")),
            italic=force_italic or bool(r_spec.get("italic")),
            sup=bool(r_spec.get("sup")),
            sub=bool(r_spec.get("sub")),
        )


def _add_toc_section(doc: Document, headings: List[Tuple[int, str]]) -> None:
    """Insert a dedicated MỤC LỤC page with genuine OOXML TOC field + pre-populated visible entries."""
    doc.add_page_break()
    p_title = doc.add_paragraph()
    p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_title.paragraph_format.first_line_indent = Cm(0)
    p_title.paragraph_format.space_before = Pt(6)
    p_title.paragraph_format.space_after = Pt(12)
    p_title.paragraph_format.keep_with_next = True
    r_t = p_title.add_run("MỤC LỤC")
    _set_run_font(r_t, size_pt=14.0, bold=True)

    # Open Word TOC field in first TOC paragraph
    p_start = doc.add_paragraph()
    p_start.alignment = WD_ALIGN_PARAGRAPH.LEFT
    p_start.paragraph_format.first_line_indent = Cm(0)
    p_start.paragraph_format.space_before = Pt(0)
    p_start.paragraph_format.space_after = Pt(4)

    r1 = p_start.add_run()
    _set_run_font(r1, size_pt=12.0)
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    fld_begin.set(qn("w:dirty"), "true")
    r1._r.append(fld_begin)

    r2 = p_start.add_run()
    _set_run_font(r2, size_pt=12.0)
    instr = OxmlElement("w:instrText")
    instr.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    instr.text = ' TOC \\o "1-4" \\h \\z \\u '
    r2._r.append(instr)

    r3 = p_start.add_run()
    _set_run_font(r3, size_pt=12.0)
    fld_sep = OxmlElement("w:fldChar")
    fld_sep.set(qn("w:fldCharType"), "separate")
    r3._r.append(fld_sep)

    # Pre-populated visible entries inside field result so LibreOffice/Google Docs display TOC immediately
    if headings:
        for idx, (lvl, htxt) in enumerate(headings):
            tp = p_start if idx == 0 else doc.add_paragraph()
            tp.alignment = WD_ALIGN_PARAGRAPH.LEFT
            tp.paragraph_format.first_line_indent = Cm(0)
            tp.paragraph_format.left_indent = Cm(max(0.0, (lvl - 1) * 0.7))
            tp.paragraph_format.space_before = Pt(4 if lvl == 1 else 2)
            tp.paragraph_format.space_after = Pt(2)
            tp.paragraph_format.line_spacing = 1.15
            r_ent = tp.add_run(htxt)
            _set_run_font(r_ent, size_pt=12.0, bold=(lvl <= 1), italic=(lvl >= 4))
            last_p = tp
    else:
        r_ph = p_start.add_run("(Mục lục tự động — nhấn chuột phải và chọn Update Field trong Microsoft Word)")
        _set_run_font(r_ph, size_pt=11.0, italic=True)
        last_p = p_start

    r_end = last_p.add_run()
    _set_run_font(r_end, size_pt=12.0)
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    r_end._r.append(fld_end)

    p_note = doc.add_paragraph()
    p_note.alignment = WD_ALIGN_PARAGRAPH.LEFT
    p_note.paragraph_format.first_line_indent = Cm(0)
    p_note.paragraph_format.space_before = Pt(8)
    p_note.paragraph_format.space_after = Pt(0)
    rn = p_note.add_run("(Ghi chú: Khi mở bằng Microsoft Word, nhấn F9 hoặc chuột phải vào Mục lục → Update Field để cập nhật số trang tự động.)")
    _set_run_font(rn, size_pt=10.0, italic=True)

    doc.add_page_break()


def _add_table_block(doc: Document, blk: Dict[str, Any], fn_mgr: FootnotesManager) -> None:
    """Render a native Word table with thin black borders, repeating header rows, and Times New Roman."""
    is_landscape = bool(blk.get("landscape", False))
    if is_landscape:
        sec_l = doc.add_section(WD_SECTION.NEW_PAGE)
        sec_l.orientation = WD_ORIENT.LANDSCAPE
        sec_l.page_width = Cm(29.7)
        sec_l.page_height = Cm(21.0)
        sec_l.top_margin = Cm(2.0)
        sec_l.bottom_margin = Cm(2.0)
        sec_l.left_margin = Cm(2.0)
        sec_l.right_margin = Cm(2.0)
        sec_l.different_first_page_header_footer = False
        sec_l.footer.is_linked_to_previous = True

    caption = blk.get("caption")
    if caption:
        pc = doc.add_paragraph()
        pc.alignment = WD_ALIGN_PARAGRAPH.CENTER
        pc.paragraph_format.first_line_indent = Cm(0)
        pc.paragraph_format.space_before = Pt(4 if is_landscape else 10)
        pc.paragraph_format.space_after = Pt(4)
        pc.paragraph_format.keep_with_next = True
        rc = pc.add_run(caption)
        _set_run_font(rc, size_pt=12.0, bold=True)

    subtitle_runs = blk.get("subtitle_runs")
    subtitle = blk.get("subtitle")
    if subtitle_runs or subtitle:
        ps = doc.add_paragraph()
        ps.alignment = WD_ALIGN_PARAGRAPH.CENTER
        ps.paragraph_format.first_line_indent = Cm(0)
        ps.paragraph_format.space_before = Pt(0 if caption else (4 if is_landscape else 10))
        ps.paragraph_format.space_after = Pt(6)
        ps.paragraph_format.keep_with_next = True
        if subtitle_runs:
            _add_runs_to_paragraph(ps, subtitle_runs, fn_mgr, size_pt=12.0, force_italic=True)
        else:
            rs = ps.add_run(subtitle)
            _set_run_font(rs, size_pt=12.0, italic=True)

    rows = blk.get("rows", [])
    if not rows:
        return
    n_rows = len(rows)
    n_cols = max(len(r) for r in rows)
    header_rows = int(blk.get("header_rows", 1))
    cell_font_pt = float(blk.get("font_size_pt", 10.5 if n_cols >= 7 else 11.5))

    tbl = doc.add_table(rows=n_rows, cols=n_cols)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = True

    # Set clean black thin borders + cell padding on table
    tblPr = tbl._tbl.tblPr
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        '  <w:top w:val="single" w:sz="6" w:space="0" w:color="000000"/>'
        '  <w:bottom w:val="single" w:sz="6" w:space="0" w:color="000000"/>'
        '  <w:left w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
        '  <w:right w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
        '  <w:insideH w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
        '  <w:insideV w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
        '</w:tblBorders>'
    )
    tblPr.append(borders)
    pad_lr = "35" if (cell_font_pt <= 8.5 or n_cols >= 10) else "80"
    cell_mar = parse_xml(
        f'<w:tblCellMar {nsdecls("w")}>'
        '  <w:top w:w="40" w:type="dxa"/>'
        '  <w:bottom w:w="40" w:type="dxa"/>'
        f'  <w:left w:w="{pad_lr}" w:type="dxa"/>'
        f'  <w:right w:w="{pad_lr}" w:type="dxa"/>'
        '</w:tblCellMar>'
    )
    tblPr.append(cell_mar)

    center_cols = set(blk.get("center_cols", []))
    italic_rows = set(blk.get("italic_rows", []))
    bold_rows = set(blk.get("bold_rows", []))
    if blk.get("col_widths_cm"):
        _set_fixed_table_widths(tbl, [float(w) for w in blk["col_widths_cm"]])

    for r_idx, row_data in enumerate(rows):
        tr = tbl.rows[r_idx]._tr
        trPr = tr.get_or_add_trPr()
        trPr.append(OxmlElement("w:cantSplit"))
        if r_idx < header_rows:
            trPr.append(OxmlElement("w:tblHeader"))

        is_hdr = r_idx < header_rows
        is_it_row = r_idx in italic_rows
        first_cell = str(row_data[0]).strip() if row_data else ""
        is_total_row = (r_idx in bold_rows) or first_cell.startswith(("Tổng cộng", "Tổng số", "Cộng tất cả", "Vương quốc liên hiệp Anh"))

        for c_idx in range(n_cols):
            val = str(row_data[c_idx]) if c_idx < len(row_data) else ""
            cell = tbl.cell(r_idx, c_idx)
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            cp = cell.paragraphs[0]
            cp.paragraph_format.first_line_indent = Cm(0)
            cp.paragraph_format.space_before = Pt(1)
            cp.paragraph_format.space_after = Pt(1)
            cp.paragraph_format.line_spacing = 1.1
            if n_rows <= 6 and r_idx < n_rows - 1:
                cp.paragraph_format.keep_with_next = True

            is_num = bool(re.match(r"^[\d\s\.,\-\+/\(\)%]+$", val.strip())) and bool(val.strip())
            if is_hdr or c_idx in center_cols:
                cp.alignment = WD_ALIGN_PARAGRAPH.CENTER
            elif is_num and c_idx > 0:
                cp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            else:
                cp.alignment = WD_ALIGN_PARAGRAPH.LEFT

            ckey = f"{r_idx},{c_idx}"
            if ckey in blk.get("rich_cells", {}):
                _add_runs_to_paragraph(
                    cp,
                    blk["rich_cells"][ckey],
                    fn_mgr,
                    size_pt=cell_font_pt,
                    force_bold=(is_hdr or is_total_row),
                    force_italic=is_it_row,
                )
            else:
                run = cp.add_run(val)
                _set_run_font(run, size_pt=cell_font_pt, bold=(is_hdr or is_total_row), italic=is_it_row)

    # Apply explicit merged cell specs if provided: [[r1, c1, r2, c2], ...] and strip empty paragraphs created by merge()
    for m_spec in blk.get("merges", []):
        r1, c1, r2, c2 = m_spec
        merged = tbl.cell(r1, c1).merge(tbl.cell(r2, c2))
        tc_el = merged._tc
        p_els = tc_el.findall(qn("w:p"))
        for extra_p in p_els[1:]:
            if not "".join(extra_p.itertext()).strip():
                tc_el.remove(extra_p)

    # Trailing spacing paragraph + optional table notes
    for note in blk.get("notes", []):
        pn = doc.add_paragraph()
        pn.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        pn.paragraph_format.first_line_indent = Cm(0.5)
        pn.paragraph_format.space_before = Pt(4)
        pn.paragraph_format.space_after = Pt(4)
        rn = pn.add_run(note)
        _set_run_font(rn, size_pt=11.0, italic=False)

    if is_landscape:
        sec_p = doc.add_section(WD_SECTION.NEW_PAGE)
        sec_p.orientation = WD_ORIENT.PORTRAIT
        sec_p.page_width = Cm(21.0)
        sec_p.page_height = Cm(29.7)
        sec_p.top_margin = Cm(2.0)
        sec_p.bottom_margin = Cm(2.0)
        sec_p.left_margin = Cm(3.0)
        sec_p.right_margin = Cm(2.0)
        sec_p.different_first_page_header_footer = False
        sec_p.footer.is_linked_to_previous = True


def _set_fixed_table_widths(tbl: Any, col_widths_cm: List[float]) -> None:
    """Enforce exact column widths across Word, LibreOffice, and Google Docs via tblLayout=fixed + tblGrid + tcW."""
    twips = [int(round(w * 567.0)) for w in col_widths_cm]
    total_twips = sum(twips)
    tbl.autofit = False
    tblPr = tbl._tbl.tblPr
    for old_tag in ("w:tblW", "w:tblLayout"):
        ex = tblPr.find(qn(old_tag))
        if ex is not None:
            tblPr.remove(ex)
    tblW = OxmlElement("w:tblW")
    tblW.set(qn("w:w"), str(total_twips))
    tblW.set(qn("w:type"), "dxa")
    tblPr.append(tblW)
    tblLayout = OxmlElement("w:tblLayout")
    tblLayout.set(qn("w:type"), "fixed")
    tblPr.append(tblLayout)

    old_grid = tbl._tbl.find(qn("w:tblGrid"))
    if old_grid is not None:
        tbl._tbl.remove(old_grid)
    new_grid = OxmlElement("w:tblGrid")
    for tw in twips:
        gc = OxmlElement("w:gridCol")
        gc.set(qn("w:w"), str(tw))
        new_grid.append(gc)
    tblPr.addnext(new_grid)

    for tr in tbl._tbl.findall(qn("w:tr")):
        for c_i, tc in enumerate(tr.findall(qn("w:tc"))):
            if c_i < len(twips):
                tcPr = tc.get_or_add_tcPr()
                old_w = tcPr.find(qn("w:tcW"))
                if old_w is not None:
                    tcPr.remove(old_w)
                tcW = OxmlElement("w:tcW")
                tcW.set(qn("w:w"), str(twips[c_i]))
                tcW.set(qn("w:type"), "dxa")
                tcPr.append(tcW)


def _set_table_borderless(tbl: Any) -> None:
    tblPr = tbl._tbl.tblPr
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        '  <w:top w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
        '  <w:bottom w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
        '  <w:left w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
        '  <w:right w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
        '  <w:insideH w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
        '  <w:insideV w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
        '</w:tblBorders>'
    )
    tblPr.append(borders)
    cell_mar = parse_xml(
        f'<w:tblCellMar {nsdecls("w")}>'
        '  <w:top w:w="30" w:type="dxa"/>'
        '  <w:bottom w:w="30" w:type="dxa"/>'
        '  <w:left w:w="70" w:type="dxa"/>'
        '  <w:right w:w="70" w:type="dxa"/>'
        '</w:tblCellMar>'
    )
    tblPr.append(cell_mar)


def _add_formula_brace(doc: Document, blk: Dict[str, Any], fn_mgr: FootnotesManager) -> None:
    """Render a curly-brace multi-row value equation or schedule (both left-brace and right-brace layouts)."""
    layout = blk.get("layout", "items_brace_rhs")
    brace_path = Path(blk.get("brace_image", ""))
    if not brace_path.is_absolute() or not brace_path.exists():
        # Ảnh dấu ngoặc nhọn đóng gói kèm profile (đường dẫn tương đối: assets/braces/*.png)
        brace_path = _paths.profile_dir() / brace_path if not brace_path.is_absolute() else brace_path

    if layout == "lhs_brace_rhs":
        right_items = blk.get("right_items", [])
        if not right_items:
            return
        n_rows = len(right_items)
        tbl = doc.add_table(rows=n_rows, cols=3)
        tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
        _set_table_borderless(tbl)
        col_widths_cm = [2.0, 1.0, 4.8]
        _set_fixed_table_widths(tbl, col_widths_cm)
        for r_idx, item_runs in enumerate(right_items):
            trPr = tbl.rows[r_idx]._tr.get_or_add_trPr()
            trPr.append(OxmlElement("w:cantSplit"))
            c2 = tbl.cell(r_idx, 2)
            c2.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            p2 = c2.paragraphs[0]
            p2.alignment = WD_ALIGN_PARAGRAPH.LEFT
            p2.paragraph_format.first_line_indent = Cm(0)
            p2.paragraph_format.space_before = Pt(2)
            p2.paragraph_format.space_after = Pt(2)
            p2.paragraph_format.line_spacing = 1.2
            _add_runs_to_paragraph(p2, item_runs, fn_mgr, size_pt=12.0)

        c_lhs = tbl.cell(0, 0).merge(tbl.cell(n_rows - 1, 0)) if n_rows > 1 else tbl.cell(0, 0)
        c_brace = tbl.cell(0, 1).merge(tbl.cell(n_rows - 1, 1)) if n_rows > 1 else tbl.cell(0, 1)

        c_lhs.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        pl = c_lhs.paragraphs[0]
        pl.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        pl.paragraph_format.first_line_indent = Cm(0)
        pl.paragraph_format.space_before = Pt(0)
        pl.paragraph_format.space_after = Pt(0)
        _add_runs_to_paragraph(pl, blk.get("lhs_runs", []), fn_mgr, size_pt=12.0)

        c_brace.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        pb = c_brace.paragraphs[0]
        pb.alignment = WD_ALIGN_PARAGRAPH.CENTER
        pb.paragraph_format.first_line_indent = Cm(0)
        pb.paragraph_format.space_before = Pt(0)
        pb.paragraph_format.space_after = Pt(0)
        if brace_path.exists():
            rb = pb.add_run()
            rb.add_picture(str(brace_path), height=Cm(round(max(1.5, n_rows * 0.85), 2)))
        else:
            rb = pb.add_run("{")
            _set_run_font(rb, size_pt=24.0)

        ps = doc.add_paragraph()
        ps.paragraph_format.space_before = Pt(0)
        ps.paragraph_format.space_after = Pt(4)
        return

    left_items = blk.get("left_items", [])
    if not left_items:
        return
    n_rows = len(left_items)
    op = blk.get("operator", "=")
    has_op = bool(op)
    n_cols = 4 if has_op else 3
    tbl = doc.add_table(rows=n_rows, cols=n_cols)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    _set_table_borderless(tbl)

    col_widths_cm = [5.0, 1.0, 1.1, 4.2] if has_op else [8.2, 1.2, 5.2]
    _set_fixed_table_widths(tbl, col_widths_cm)
    brace_col = 2 if has_op else 1
    rhs_col = 3 if has_op else 2
    font_sz = float(blk.get("font_size_pt", 12.0))

    for r_idx, item_runs in enumerate(left_items):
        trPr = tbl.rows[r_idx]._tr.get_or_add_trPr()
        trPr.append(OxmlElement("w:cantSplit"))

        c0 = tbl.cell(r_idx, 0)
        c0.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        p0 = c0.paragraphs[0]
        p0.alignment = WD_ALIGN_PARAGRAPH.LEFT
        p0.paragraph_format.first_line_indent = Cm(0)
        p0.paragraph_format.space_before = Pt(1)
        p0.paragraph_format.space_after = Pt(1)
        p0.paragraph_format.line_spacing = 1.15
        _add_runs_to_paragraph(p0, item_runs, fn_mgr, size_pt=font_sz)

        if has_op:
            c1 = tbl.cell(r_idx, 1)
            c1.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            p1 = c1.paragraphs[0]
            p1.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p1.paragraph_format.first_line_indent = Cm(0)
            p1.paragraph_format.space_before = Pt(1)
            p1.paragraph_format.space_after = Pt(1)
            r_op = p1.add_run(op)
            _set_run_font(r_op, size_pt=font_sz)

    if n_rows > 1:
        c_brace = tbl.cell(0, brace_col).merge(tbl.cell(n_rows - 1, brace_col))
        c_rhs = tbl.cell(0, rhs_col).merge(tbl.cell(n_rows - 1, rhs_col))
    else:
        c_brace = tbl.cell(0, brace_col)
        c_rhs = tbl.cell(0, rhs_col)

    c_brace.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
    pb = c_brace.paragraphs[0]
    pb.alignment = WD_ALIGN_PARAGRAPH.CENTER
    pb.paragraph_format.first_line_indent = Cm(0)
    pb.paragraph_format.space_before = Pt(0)
    pb.paragraph_format.space_after = Pt(0)
    if brace_path.exists():
        rb = pb.add_run()
        rb.add_picture(str(brace_path), height=Cm(round(n_rows * 0.62, 2)))
    else:
        rb = pb.add_run("}")
        _set_run_font(rb, size_pt=24.0)

    c_rhs.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
    pr = c_rhs.paragraphs[0]
    pr.alignment = WD_ALIGN_PARAGRAPH.LEFT
    pr.paragraph_format.first_line_indent = Cm(0)
    pr.paragraph_format.space_before = Pt(0)
    pr.paragraph_format.space_after = Pt(0)
    _add_runs_to_paragraph(pr, blk.get("right_runs", []), fn_mgr, size_pt=font_sz)

    ps = doc.add_paragraph()
    ps.paragraph_format.space_before = Pt(0)
    ps.paragraph_format.space_after = Pt(4)


def _add_formula_grid(doc: Document, blk: Dict[str, Any], fn_mgr: FootnotesManager) -> None:
    """Render a borderless centered equation grid (e.g. Hàng hóa – Tiền – Hàng hóa / H – T – H)."""
    rows = blk.get("rows", [])
    if not rows:
        return
    n_cols = max(len(r) for r in rows)
    tbl = doc.add_table(rows=len(rows), cols=n_cols)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = True
    _set_table_borderless(tbl)
    for r_idx, row_cells in enumerate(rows):
        trPr = tbl.rows[r_idx]._tr.get_or_add_trPr()
        trPr.append(OxmlElement("w:cantSplit"))
        for c_idx in range(n_cols):
            cell = tbl.cell(r_idx, c_idx)
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            p = cell.paragraphs[0]
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.first_line_indent = Cm(0)
            p.paragraph_format.space_before = Pt(2)
            p.paragraph_format.space_after = Pt(2)
            if c_idx < len(row_cells):
                _add_runs_to_paragraph(p, row_cells[c_idx], fn_mgr, size_pt=12.0)
    ps = doc.add_paragraph()
    ps.paragraph_format.space_before = Pt(0)
    ps.paragraph_format.space_after = Pt(4)


def _add_formula_fraction(doc: Document, blk: Dict[str, Any], fn_mgr: FootnotesManager) -> None:
    """Render a stacked economic fraction equation (numerator / denominator = rhs)."""
    tbl = doc.add_table(rows=2, cols=2)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = True
    _set_table_borderless(tbl)

    # Numerator cell with clean single black bottom border (fraction bar)
    c_num = tbl.cell(0, 0)
    c_num.vertical_alignment = WD_ALIGN_VERTICAL.BOTTOM
    tcPr = c_num._tc.get_or_add_tcPr()
    tcPr.append(
        parse_xml(
            f'<w:tcBorders {nsdecls("w")}>'
            '  <w:bottom w:val="single" w:sz="6" w:space="0" w:color="000000"/>'
            '</w:tcBorders>'
        )
    )
    pn = c_num.paragraphs[0]
    pn.alignment = WD_ALIGN_PARAGRAPH.CENTER
    pn.paragraph_format.first_line_indent = Cm(0)
    pn.paragraph_format.space_before = Pt(2)
    pn.paragraph_format.space_after = Pt(2)
    pn.paragraph_format.keep_with_next = True
    _add_runs_to_paragraph(pn, blk.get("numerator", []), fn_mgr, size_pt=12.0)

    # Denominator cell
    c_den = tbl.cell(1, 0)
    c_den.vertical_alignment = WD_ALIGN_VERTICAL.TOP
    pd = c_den.paragraphs[0]
    pd.alignment = WD_ALIGN_PARAGRAPH.CENTER
    pd.paragraph_format.first_line_indent = Cm(0)
    pd.paragraph_format.space_before = Pt(2)
    pd.paragraph_format.space_after = Pt(2)
    _add_runs_to_paragraph(pd, blk.get("denominator", []), fn_mgr, size_pt=12.0)

    # Right-hand side vertically merged
    c_rhs = tbl.cell(0, 1).merge(tbl.cell(1, 1))
    c_rhs.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
    pr = c_rhs.paragraphs[0]
    pr.alignment = WD_ALIGN_PARAGRAPH.LEFT
    pr.paragraph_format.first_line_indent = Cm(0)
    pr.paragraph_format.space_before = Pt(2)
    pr.paragraph_format.space_after = Pt(2)
    _add_runs_to_paragraph(pr, blk.get("rhs", []), fn_mgr, size_pt=12.0)

    ps = doc.add_paragraph()
    ps.paragraph_format.space_before = Pt(0)
    ps.paragraph_format.space_after = Pt(4)


def _add_formula_equation(doc: Document, blk: Dict[str, Any], fn_mgr: FootnotesManager) -> None:
    """Render a multi-part stacked display equation (e.g. Ch. XVI surplus-value rate formulas)."""
    eq_rows = blk.get("rows", [])
    if not eq_rows:
        return
    base_pt = float(blk.get("font_size_pt", 11.5))

    for row_idx, items in enumerate(eq_rows):
        if not items:
            continue
        n_cols = len(items)
        tbl = doc.add_table(rows=2, cols=n_cols)
        tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
        _set_table_borderless(tbl)

        # Compact cell margins for crisp math spacing
        tblPr = tbl._tbl.tblPr
        tblPr.append(
            parse_xml(
                f'<w:tblCellMar {nsdecls("w")}>'
                '  <w:top w:w="15" w:type="dxa"/>'
                '  <w:bottom w:w="15" w:type="dxa"/>'
                '  <w:left w:w="30" w:type="dxa"/>'
                '  <w:right w:w="30" w:type="dxa"/>'
                '</w:tblCellMar>'
            )
        )

        col_widths_cm: List[float] = []
        for it in items:
            if "width_cm" in it:
                col_widths_cm.append(float(it["width_cm"]))
            elif it.get("kind") == "frac":
                col_widths_cm.append(4.0)
            else:
                col_widths_cm.append(0.8)
        _set_fixed_table_widths(tbl, col_widths_cm)

        for r_i in range(2):
            trPr = tbl.rows[r_i]._tr.get_or_add_trPr()
            trPr.append(OxmlElement("w:cantSplit"))

        for c_idx, it in enumerate(items):
            kind = it.get("kind", "text")
            if kind == "frac":
                # Numerator with crisp black fraction bar
                c_num = tbl.cell(0, c_idx)
                c_num.vertical_alignment = WD_ALIGN_VERTICAL.BOTTOM
                tcPr = c_num._tc.get_or_add_tcPr()
                tcPr.append(
                    parse_xml(
                        f'<w:tcBorders {nsdecls("w")}>'
                        '  <w:bottom w:val="single" w:sz="6" w:space="0" w:color="000000"/>'
                        '</w:tcBorders>'
                    )
                )
                pn = c_num.paragraphs[0]
                pn.alignment = WD_ALIGN_PARAGRAPH.CENTER
                pn.paragraph_format.first_line_indent = Cm(0)
                pn.paragraph_format.space_before = Pt(0)
                pn.paragraph_format.space_after = Pt(1.5)
                pn.paragraph_format.line_spacing = 1.05
                pn.paragraph_format.keep_with_next = True
                _add_runs_to_paragraph(pn, it.get("numerator", []), fn_mgr, size_pt=float(it.get("size_pt", base_pt)))

                # Denominator
                c_den = tbl.cell(1, c_idx)
                c_den.vertical_alignment = WD_ALIGN_VERTICAL.TOP
                pd = c_den.paragraphs[0]
                pd.alignment = WD_ALIGN_PARAGRAPH.CENTER
                pd.paragraph_format.first_line_indent = Cm(0)
                pd.paragraph_format.space_before = Pt(1.5)
                pd.paragraph_format.space_after = Pt(0)
                pd.paragraph_format.line_spacing = 1.05
                _add_runs_to_paragraph(pd, it.get("denominator", []), fn_mgr, size_pt=float(it.get("size_pt", base_pt)))
            else:
                # Text / operator / tall parenthesis vertically centered across both rows
                merged = tbl.cell(0, c_idx).merge(tbl.cell(1, c_idx))
                tc_el = merged._tc
                p_els = tc_el.findall(qn("w:p"))
                for extra_p in p_els[1:]:
                    if not "".join(extra_p.itertext()).strip():
                        tc_el.remove(extra_p)
                merged.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
                pt_p = merged.paragraphs[0]
                al = it.get("align", "center")
                if al == "left":
                    pt_p.alignment = WD_ALIGN_PARAGRAPH.LEFT
                elif al == "right":
                    pt_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
                else:
                    pt_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                pt_p.paragraph_format.first_line_indent = Cm(0)
                pt_p.paragraph_format.space_before = Pt(0)
                pt_p.paragraph_format.space_after = Pt(0)
                pt_p.paragraph_format.line_spacing = 1.0
                _add_runs_to_paragraph(pt_p, it.get("runs", []), fn_mgr, size_pt=float(it.get("size_pt", base_pt)))

        ps = doc.add_paragraph()
        ps.paragraph_format.space_before = Pt(0)
        ps.paragraph_format.space_after = Pt(4 if row_idx < len(eq_rows) - 1 else 6)
        ps.paragraph_format.line_spacing = 1.0


def _add_image_plate(doc: Document, blk: Dict[str, Any]) -> None:
    """Insert a centered high-res facsimile/portrait plate with italicized caption kept together."""
    img_path = Path(blk["path"])
    if not img_path.exists():
        return
    with Image.open(img_path) as im:
        w_px, h_px = im.size
    aspect = h_px / max(1, w_px)
    max_w_cm = 12.5
    max_h_cm = 18.0
    target_w = max_w_cm
    target_h = target_w * aspect
    if target_h > max_h_cm:
        target_h = max_h_cm
        target_w = target_h / max(0.01, aspect)

    p_img = doc.add_paragraph()
    p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_img.paragraph_format.first_line_indent = Cm(0)
    p_img.paragraph_format.space_before = Pt(10)
    p_img.paragraph_format.space_after = Pt(4)
    p_img.paragraph_format.keep_with_next = True
    run_img = p_img.add_run()
    run_img.add_picture(str(img_path), width=Cm(round(target_w, 2)))

    cap = blk.get("caption", "")
    if cap:
        p_cap = doc.add_paragraph()
        p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_cap.paragraph_format.first_line_indent = Cm(0)
        p_cap.paragraph_format.space_before = Pt(0)
        p_cap.paragraph_format.space_after = Pt(12)
        rc = p_cap.add_run(cap)
        _set_run_font(rc, size_pt=11.5, italic=True)


def build_docx_from_units(
    unit_jsons: List[Path],
    out_docx: Path,
    *,
    doc_title: Optional[str] = None,
    doc_subtitle: Optional[str] = None,
    include_toc: bool = True,
) -> Dict[str, Any]:
    """Build a single publication-grade .docx from one or more unit_XX.json IR files."""
    units_data = [json.loads(p.read_text(encoding="utf-8")) for p in unit_jsons]
    all_blocks: List[Dict[str, Any]] = []
    for ud in units_data:
        all_blocks.extend(ud.get("blocks", []))

    doc = Document()
    _configure_document_styles(doc)
    fn_mgr = FootnotesManager(doc)

    # Collect headings for pre-populated TOC
    headings: List[Tuple[int, str]] = []
    for blk in all_blocks:
        if blk["type"] == "heading":
            txt = "".join(r.get("text", "") for r in blk.get("runs", []) if not r.get("sup")).strip()
            if not txt:
                txt = "".join(r.get("text", "") for r in blk.get("runs", [])).strip()
            headings.append((int(blk["level"]), txt))

    # Check if the first block is already the book's cover page (Unit 01 or full merged doc)
    has_book_cover = bool(all_blocks and all_blocks[0]["type"] == "cover_page")

    if not has_book_cover and doc_title:
        # Clean cover header for standalone unit files (Units 02..12)
        p_s = doc.add_paragraph()
        p_s.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_s.paragraph_format.first_line_indent = Cm(0)
        p_s.paragraph_format.space_before = Pt(36)
        p_s.paragraph_format.space_after = Pt(8)
        rs = p_s.add_run("C. MÁC VÀ PH. ĂNG-GHEN TOÀN TẬP — TẬP 23")
        _set_run_font(rs, size_pt=14.0, bold=True)

        p_t = doc.add_paragraph()
        p_t.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_t.paragraph_format.first_line_indent = Cm(0)
        p_t.paragraph_format.space_before = Pt(6)
        p_t.paragraph_format.space_after = Pt(8)
        rt = p_t.add_run(doc_title)
        _set_run_font(rt, size_pt=16.0, bold=True)

        if doc_subtitle:
            p_sub = doc.add_paragraph()
            p_sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p_sub.paragraph_format.first_line_indent = Cm(0)
            p_sub.paragraph_format.space_before = Pt(4)
            p_sub.paragraph_format.space_after = Pt(18)
            rsub = p_sub.add_run(doc_subtitle)
            _set_run_font(rsub, size_pt=12.0, italic=True)

        if include_toc:
            _add_toc_section(doc, headings)

    toc_inserted = (not has_book_cover)

    for idx, blk in enumerate(all_blocks):
        btype = blk["type"]

        if btype == "cover_page":
            # Formal academic black-and-white cover page in Times New Roman
            lines = blk.get("lines", [])
            for i_ln, ln_txt in enumerate(lines):
                p = doc.add_paragraph()
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p.paragraph_format.first_line_indent = Cm(0)
                if i_ln == 0:
                    p.paragraph_format.space_before = Pt(72)
                    p.paragraph_format.space_after = Pt(6)
                    sz, bld = 22.0, True
                elif ln_txt.strip() == "VÀ":
                    p.paragraph_format.space_before = Pt(4)
                    p.paragraph_format.space_after = Pt(4)
                    sz, bld = 16.0, True
                elif "ĂNG-GHEN" in ln_txt:
                    p.paragraph_format.space_before = Pt(4)
                    p.paragraph_format.space_after = Pt(24)
                    sz, bld = 22.0, True
                elif "TOÀN TẬP" in ln_txt:
                    p.paragraph_format.space_before = Pt(12)
                    p.paragraph_format.space_after = Pt(12)
                    sz, bld = 18.0, True
                elif ln_txt.strip() == "23":
                    p.paragraph_format.space_before = Pt(6)
                    p.paragraph_format.space_after = Pt(120)
                    sz, bld = 26.0, True
                else:
                    p.paragraph_format.space_before = Pt(4)
                    p.paragraph_format.space_after = Pt(4)
                    sz, bld = 13.0, True
                r = p.add_run(ln_txt)
                _set_run_font(r, size_pt=sz, bold=bld)

            if doc_subtitle:
                p_u = doc.add_paragraph()
                p_u.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p_u.paragraph_format.first_line_indent = Cm(0)
                p_u.paragraph_format.space_before = Pt(24)
                p_u.paragraph_format.space_after = Pt(0)
                ru = p_u.add_run(doc_subtitle)
                _set_run_font(ru, size_pt=12.0, italic=True)

            if include_toc and not toc_inserted:
                _add_toc_section(doc, headings)
                toc_inserted = True
            else:
                doc.add_page_break()
            continue

        if btype == "front_page_centered":
            pno = blk.get("page", 0)
            if idx > 0 and all_blocks[idx - 1]["type"] != "cover_page":
                doc.add_page_break()
            items = blk.get("items", [])
            for i_it, it in enumerate(items):
                p = doc.add_paragraph()
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p.paragraph_format.first_line_indent = Cm(0)
                p.paragraph_format.space_before = Pt(48 if i_it == 0 else 6)
                p.paragraph_format.space_after = Pt(6)
                sz = 12.0
                if it.get("size", 11.0) >= 20.0:
                    sz = 18.0
                elif it.get("size", 11.0) >= 14.0:
                    sz = 14.0
                _add_runs_to_paragraph(p, it.get("runs", []), fn_mgr, size_pt=sz)
            continue

        if btype == "editorial_board":
            doc.add_page_break()
            p_h = doc.add_paragraph()
            p_h.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p_h.paragraph_format.first_line_indent = Cm(0)
            p_h.paragraph_format.space_before = Pt(18)
            p_h.paragraph_format.space_after = Pt(14)
            rh = p_h.add_run(blk.get("title", ""))
            _set_run_font(rh, size_pt=13.0, bold=True)
            for ent in blk.get("entries", []):
                pn = doc.add_paragraph()
                pn.alignment = WD_ALIGN_PARAGRAPH.LEFT
                pn.paragraph_format.first_line_indent = Cm(0)
                pn.paragraph_format.space_before = Pt(6)
                pn.paragraph_format.space_after = Pt(2)
                rn = pn.add_run(ent["name"])
                _set_run_font(rn, size_pt=12.0, bold=True)

                pr = doc.add_paragraph()
                pr.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
                pr.paragraph_format.first_line_indent = Cm(0)
                pr.paragraph_format.left_indent = Cm(0.8)
                pr.paragraph_format.space_before = Pt(0)
                pr.paragraph_format.space_after = Pt(4)
                rr = pr.add_run(ent["role"])
                _set_run_font(rr, size_pt=12.0)
            continue

        if btype == "image_plate":
            _add_image_plate(doc, blk)
            continue

        if btype == "table":
            _add_table_block(doc, blk, fn_mgr)
            while fn_mgr.pending_tables:
                _add_table_block(doc, fn_mgr.pending_tables.pop(0), fn_mgr)
            continue

        if btype == "formula_brace":
            _add_formula_brace(doc, blk, fn_mgr)
            continue

        if btype == "formula_grid":
            _add_formula_grid(doc, blk, fn_mgr)
            continue

        if btype == "formula_fraction":
            _add_formula_fraction(doc, blk, fn_mgr)
            continue

        if btype == "formula_equation":
            _add_formula_equation(doc, blk, fn_mgr)
            continue

        if btype == "formula_centered":
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.first_line_indent = Cm(0)
            p.paragraph_format.space_before = Pt(6)
            p.paragraph_format.space_after = Pt(6)
            _add_runs_to_paragraph(p, blk.get("runs", []), fn_mgr, size_pt=12.0)
            continue

        if btype == "heading":
            lvl = max(1, min(4, int(blk.get("level", 1))))
            # Start major H1 or top-level Lời tựa / Chương H2 cleanly on a new page (except right after H1 or back-matter H2)
            prev_type = all_blocks[idx - 1]["type"] if idx > 0 else None
            prev_lvl = all_blocks[idx - 1].get("level", 0) if prev_type == "heading" else 0
            if lvl == 1 and idx > 0:
                doc.add_page_break()
            elif lvl == 2 and idx > 0 and blk.get("page", 0) < 1149 and not (prev_type == "heading" and prev_lvl == 1):
                doc.add_page_break()

            p = doc.add_paragraph(style=f"Heading {lvl}")
            sz_map = {1: 14.0, 2: 13.0, 3: 12.0, 4: 12.0}
            _add_runs_to_paragraph(
                p,
                blk.get("runs", []),
                fn_mgr,
                size_pt=sz_map[lvl],
                force_bold=True,
                force_italic=(lvl == 4),
            )
            while fn_mgr.pending_tables:
                _add_table_block(doc, fn_mgr.pending_tables.pop(0), fn_mgr)
            continue

        if btype == "endnote_entry":
            p = doc.add_paragraph(style="Normal")
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            p.paragraph_format.left_indent = Cm(0.95)
            p.paragraph_format.first_line_indent = Cm(-0.95)
            p.paragraph_format.space_before = Pt(3)
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.line_spacing = 1.15
            # Style leading endnote number in bold without altering any characters
            en_runs = [dict(r) for r in blk.get("runs", [])]
            if en_runs:
                m_num = re.match(r"^(\d+)(\s+.*)$", en_runs[0].get("text", ""), re.DOTALL)
                if m_num:
                    r0 = en_runs[0]
                    en_runs = [
                        {**r0, "text": m_num.group(1), "bold": True},
                        {**r0, "text": m_num.group(2)},
                    ] + en_runs[1:]
            _add_runs_to_paragraph(p, en_runs, fn_mgr, size_pt=12.0)
            continue

        if btype == "endnote_para":
            p = doc.add_paragraph(style="Normal")
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            p.paragraph_format.left_indent = Cm(0.95)
            p.paragraph_format.first_line_indent = Cm(0.65)
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.line_spacing = 1.15
            _add_runs_to_paragraph(p, blk.get("runs", []), fn_mgr, size_pt=12.0)
            continue

        if btype == "bib_entry":
            p = doc.add_paragraph(style="Normal")
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            p.paragraph_format.left_indent = Cm(0.75)
            p.paragraph_format.first_line_indent = Cm(-0.75)
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(4)
            p.paragraph_format.line_spacing = 1.15
            _add_runs_to_paragraph(p, blk.get("runs", []), fn_mgr, size_pt=12.0)
            continue

        if btype == "index_letter":
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.first_line_indent = Cm(0)
            p.paragraph_format.left_indent = Cm(0)
            p.paragraph_format.space_before = Pt(12)
            p.paragraph_format.space_after = Pt(4)
            p.paragraph_format.keep_with_next = True
            _add_runs_to_paragraph(p, blk.get("runs", []), fn_mgr, size_pt=12.0, force_bold=True)
            continue

        if btype == "index_entry":
            p = doc.add_paragraph(style="Normal")
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT
            p.paragraph_format.left_indent = Cm(0.6)
            p.paragraph_format.first_line_indent = Cm(-0.6)
            p.paragraph_format.space_before = Pt(2)
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.line_spacing = 1.15
            _add_runs_to_paragraph(p, blk.get("runs", []), fn_mgr, size_pt=12.0)
            continue

        if btype == "index_subentry":
            p = doc.add_paragraph(style="Normal")
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT
            p.paragraph_format.left_indent = Cm(1.3)
            p.paragraph_format.first_line_indent = Cm(-0.5)
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.line_spacing = 1.15
            _add_runs_to_paragraph(p, blk.get("runs", []), fn_mgr, size_pt=12.0)
            continue

        if btype == "toc_header":
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            p.paragraph_format.first_line_indent = Cm(0)
            p.paragraph_format.space_before = Pt(2)
            p.paragraph_format.space_after = Pt(4)
            p.paragraph_format.keep_with_next = True
            _add_runs_to_paragraph(p, blk.get("runs", []), fn_mgr, size_pt=12.0, force_italic=True)
            continue

        if btype == "toc_centered":
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.first_line_indent = Cm(0)
            prev_is_ctr = (idx > 0 and all_blocks[idx - 1]["type"] == "toc_centered")
            p.paragraph_format.space_before = Pt(2 if prev_is_ctr else 10)
            p.paragraph_format.space_after = Pt(8 if prev_is_ctr else 2)
            p.paragraph_format.keep_with_next = True
            _add_runs_to_paragraph(p, blk.get("runs", []), fn_mgr, size_pt=12.0, force_bold=True)
            continue

        if btype == "toc_entry":
            ind_lvl = max(0, min(5, int(blk.get("indent_level", 0))))
            is_sum = bool(blk.get("summary", False))
            pnum = str(blk.get("page_num", "")).strip()
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT
            p.paragraph_format.left_indent = Cm(round(ind_lvl * 0.6, 2))
            p.paragraph_format.first_line_indent = Cm(0)
            p.paragraph_format.space_before = Pt(4 if ind_lvl == 0 else 1)
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.line_spacing = 1.15
            if pnum:
                p.paragraph_format.tab_stops.add_tab_stop(Cm(16.0), WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)
            _add_runs_to_paragraph(p, blk.get("runs", []), fn_mgr, size_pt=11.5 if is_sum else 12.0)
            if pnum:
                rtab = p.add_run(f"\t{pnum}")
                _set_run_font(rtab, size_pt=11.5 if is_sum else 12.0)
            continue

        if btype == "toc_summary":
            ind_lvl = max(0, min(5, int(blk.get("indent_level", 1))))
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            p.paragraph_format.left_indent = Cm(round(max(0.8, ind_lvl * 0.6), 2))
            p.paragraph_format.right_indent = Cm(1.2)
            p.paragraph_format.first_line_indent = Cm(0)
            p.paragraph_format.space_before = Pt(1)
            p.paragraph_format.space_after = Pt(3)
            p.paragraph_format.line_spacing = 1.15
            _add_runs_to_paragraph(p, blk.get("runs", []), fn_mgr, size_pt=11.5)
            continue

        if btype == "colophon":
            doc.add_page_break()
            headers = blk.get("header_lines", [])
            for hi, htxt in enumerate(headers):
                ph = doc.add_paragraph()
                ph.alignment = WD_ALIGN_PARAGRAPH.CENTER
                ph.paragraph_format.first_line_indent = Cm(0)
                ph.paragraph_format.space_before = Pt(72 if hi == 0 else 4)
                ph.paragraph_format.space_after = Pt(4 if hi < len(headers) - 1 else 10)
                rh = ph.add_run(htxt)
                _set_run_font(rh, size_pt=12.0, bold=(hi > 0))
            rows = blk.get("rows", [])
            if rows:
                tbl = doc.add_table(rows=len(rows), cols=2)
                tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
                _set_table_borderless(tbl)
                _set_fixed_table_widths(tbl, [4.5, 7.5])
                for r_i, rw in enumerate(rows):
                    trPr = tbl.rows[r_i]._tr.get_or_add_trPr()
                    trPr.append(OxmlElement("w:cantSplit"))
                    c0, c1 = tbl.cell(r_i, 0), tbl.cell(r_i, 1)
                    p0 = c0.paragraphs[0]
                    p0.alignment = WD_ALIGN_PARAGRAPH.LEFT
                    p0.paragraph_format.first_line_indent = Cm(0)
                    p0.paragraph_format.space_before = Pt(2)
                    p0.paragraph_format.space_after = Pt(2)
                    if rw[0]:
                        r0 = p0.add_run(rw[0])
                        _set_run_font(r0, size_pt=12.0)
                    p1 = c1.paragraphs[0]
                    p1.alignment = WD_ALIGN_PARAGRAPH.RIGHT
                    p1.paragraph_format.first_line_indent = Cm(0)
                    p1.paragraph_format.space_before = Pt(2)
                    p1.paragraph_format.space_after = Pt(2)
                    if len(rw) > 1 and rw[1]:
                        r1 = p1.add_run(rw[1])
                        _set_run_font(r1, size_pt=12.0)
            continue

        if btype == "paragraph":
            p = doc.add_paragraph(style="Normal")
            _add_runs_to_paragraph(p, blk.get("runs", []), fn_mgr, size_pt=12.0)
            nxt_type = all_blocks[idx + 1]["type"] if (idx + 1) < len(all_blocks) else None
            if nxt_type in ("formula_equation", "formula_fraction"):
                ptxt = "".join(r.get("text", "") for r in blk.get("runs", [])).strip()
                if ptxt.endswith(":") and len(ptxt) < 160:
                    p.paragraph_format.keep_with_next = True
            while fn_mgr.pending_tables:
                _add_table_block(doc, fn_mgr.pending_tables.pop(0), fn_mgr)
            continue

        if btype == "blockquote":
            p = doc.add_paragraph(style="Normal")
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            p.paragraph_format.left_indent = Cm(1.2)
            p.paragraph_format.right_indent = Cm(0.5)
            p.paragraph_format.first_line_indent = Cm(0.7)
            p.paragraph_format.space_before = Pt(4)
            p.paragraph_format.space_after = Pt(6)
            p.paragraph_format.line_spacing = 1.15
            _add_runs_to_paragraph(p, blk.get("runs", []), fn_mgr, size_pt=12.0)
            while fn_mgr.pending_tables:
                _add_table_block(doc, fn_mgr.pending_tables.pop(0), fn_mgr)
            continue

        if btype == "epigraph":
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.first_line_indent = Cm(0)
            p.paragraph_format.space_before = Pt(6)
            p.paragraph_format.space_after = Pt(8)
            _add_runs_to_paragraph(p, blk.get("runs", []), fn_mgr, size_pt=12.0, force_italic=True)
            continue

        if btype == "signature":
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            p.paragraph_format.first_line_indent = Cm(0)
            p.paragraph_format.space_before = Pt(8)
            p.paragraph_format.space_after = Pt(2)
            txt = "".join(r.get("text", "") for r in blk.get("runs", []))
            is_org = "NHÀ XUẤT BẢN" in txt
            _add_runs_to_paragraph(
                p,
                blk.get("runs", []),
                fn_mgr,
                size_pt=12.0,
                force_bold=True,
                force_italic=(not is_org),
            )
            continue

        if btype == "dateline":
            p = doc.add_paragraph()
            txt = "".join(r.get("text", "") for r in blk.get("runs", []))
            is_right_date = txt.startswith("THÁNG ") or txt.startswith("2 giờ đêm")
            p.alignment = WD_ALIGN_PARAGRAPH.RIGHT if is_right_date else WD_ALIGN_PARAGRAPH.LEFT
            p.paragraph_format.first_line_indent = Cm(0 if is_right_date else 1.0)
            p.paragraph_format.space_before = Pt(2)
            p.paragraph_format.space_after = Pt(8)
            _add_runs_to_paragraph(p, blk.get("runs", []), fn_mgr, size_pt=12.0, force_italic=True)
            continue

        if btype == "standalone_footnote":
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            p.paragraph_format.first_line_indent = Cm(0)
            p.paragraph_format.left_indent = Cm(0.8)
            p.paragraph_format.space_before = Pt(4)
            p.paragraph_format.space_after = Pt(4)
            lbl = blk.get("label", "*")
            r_l = p.add_run(f"[{lbl}] ")
            _set_run_font(r_l, size_pt=11.0, bold=True)
            _add_runs_to_paragraph(p, blk.get("runs", []), fn_mgr, size_pt=11.0)
            continue

    fn_mgr.finalize()
    out_docx.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out_docx))

    summary = {
        "output_docx": str(out_docx),
        "units_included": [u["unit"]["id"] for u in units_data],
        "headings_count": len(headings),
        "native_footnotes_count": fn_mgr.next_id - 1,
        "blocks_rendered": len(all_blocks),
    }
    print(
        f"[DOCX] Built {out_docx.name} | Units={summary['units_included']} | "
        f"Headings={len(headings)} | NativeFootnotes={summary['native_footnotes_count']} | "
        f"Size={out_docx.stat().st_size / 1024:.1f} KB"
    )
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Build formatted Word (.docx) from unit JSON IR files.")
    parser.add_argument("--manifest", type=Path, default=_paths.manifest_path())
    parser.add_argument("--unit", type=str, required=True, help="Unit ID e.g. 01")
    parser.add_argument("--units-dir", type=Path, default=_paths.units_dir())
    parser.add_argument("--out-dir", type=Path, default=_paths.output_dir())
    args = parser.parse_args()

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    unit_meta = next((u for u in manifest["units"] if u["id"] == args.unit), None)
    if not unit_meta:
        raise SystemExit(f"Unit {args.unit!r} not found in manifest.")

    json_path = args.units_dir / f"unit_{args.unit}.json"
    out_docx = args.out_dir / unit_meta["docx_name"]
    build_docx_from_units(
        [json_path],
        out_docx,
        doc_title=unit_meta["title"],
        doc_subtitle=f"Bản số hóa – chuẩn hóa từ bản in NXB Chính trị Quốc gia – Sự thật (Trang gốc: {unit_meta['book_pages']})",
        include_toc=True,
    )


if __name__ == "__main__":
    main()
