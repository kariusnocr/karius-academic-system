"""Pure-OOXML Microsoft Word `.docx` Builder with Native OMML Equations & APA 7th Tables (`docx_builder.py`)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from xml.sax.saxutils import escape

from karius_academic_system.studio.builders.docx_elements import (
    CALLOUT_COLORS,
    DOCX_THEMES,
    DXA_PER_CM,
    EMU_PER_CM,
    OMML_NS,
    W_NS,
    DocxTheme,
    _equation_block_xml,
    _extract_block_eq_meta,
    _hybrid_toc_xml,
    _inline_image_xml,
    _page_break_xml,
    _para_xml,
    _read_image_size,
    _rpr_xml,
    _runs_xml,
    _styles_xml,
    _table_xml,
    _text_para,
)
from karius_academic_system.studio.core.formulas import sanitize_bookmark_name
from karius_academic_system.studio.core.ir import (
    BlockType,
    CanonicalDocument,
    DocBlock,
    InlineRun,
    MediaAsset,
    format_timestamp,
)

__all__ = ["CALLOUT_COLORS", "DOCX_THEMES", "DXA_PER_CM", "DocxTheme", "EMU_PER_CM", "build_docx", "verify_docx"]


@dataclass
class _DocxBuildState:
    theme: DocxTheme
    doc_lang: str
    apa7: bool
    page_break_on_h1: bool
    footnote_num_map: Dict[str, int]
    first_indent_dxa: int
    media_entries: List[Tuple[str, str, Path]] = field(default_factory=list)
    first_h1: bool = False
    fig_counter: int = 0
    tbl_counter: int = 0
    eq_counter: int = 0
    bookmark_id_counter: int = 1000
    used_bookmark_names: set[str] = field(default_factory=set)

    def next_equation_ids(self, raw_label: str, raw_num: str) -> Tuple[str, Optional[int], Optional[str]]:
        eq_num = raw_num
        if raw_label or eq_num:
            self.eq_counter += 1
            if not eq_num:
                eq_num = f"({self.eq_counter})"
        if not eq_num and not raw_label:
            return "", None, None
        base_bm = sanitize_bookmark_name(raw_label or f"eq_{eq_num.strip('()')}")
        bm_name, suffix = base_bm, 2
        while bm_name.lower() in self.used_bookmark_names:
            tag = f"_{suffix}"
            bm_name, suffix = f"{base_bm[: 40 - len(tag)]}{tag}", suffix + 1
        self.used_bookmark_names.add(bm_name.lower())
        self.bookmark_id_counter += 1
        return eq_num, self.bookmark_id_counter, bm_name

    def register_media(self, asset: MediaAsset) -> Optional[Tuple[str, int, float, float]]:
        img_p = Path(asset.image_path)
        if not img_p.is_file():
            return None
        idx = len(self.media_entries) + 1
        rid = f"rIdMedia{idx}"
        ext = img_p.suffix.lower() if img_p.suffix.lower() in {".png", ".jpg", ".jpeg"} else ".png"
        arc = f"media/image{idx}{ext}"
        self.media_entries.append((rid, arc, img_p))
        pw, ph = _read_image_size(img_p)
        aspect = (ph / float(pw)) if pw > 0 else 0.75
        max_w = 10.0 if asset.kind == "cover" else (min(11.0, max(6.0, pw / 110.0)) if 0 < pw < 900 else 13.5)
        h_cm = min(19.0, max_w * aspect)
        w_cm = h_cm / aspect if aspect > 0 else max_w
        return rid, idx, w_cm, h_cm


def _build_cover_xml(doc: CanonicalDocument, theme: DocxTheme) -> List[str]:
    parts: List[str] = []
    if doc.metadata.organization:
        parts.append(_text_para(doc.metadata.organization.upper(), theme, size_pt=12.5, bold=True, color_hex=theme.secondary_hex, align="center", space_before_pt=18.0, space_after_pt=8.0))
    if doc.metadata.authors:
        parts.append(_text_para(", ".join(doc.metadata.authors).upper(), theme, size_pt=12.5, bold=True, align="center", space_before_pt=24.0, space_after_pt=10.0))
    parts.append(_text_para(doc.metadata.title, theme, size_pt=22.0, bold=True, color_hex=theme.primary_hex, align="center", space_before_pt=32.0, space_after_pt=10.0))
    if doc.metadata.subtitle:
        parts.append(_text_para(doc.metadata.subtitle, theme, size_pt=13.5, italic=True, color_hex=theme.secondary_hex, align="center", space_after_pt=14.0))
    if pub_line := " · ".join(x for x in (doc.metadata.publisher, doc.metadata.date) if x):
        parts.append(_text_para(pub_line, theme, size_pt=11.5, color_hex=theme.muted_hex, align="center", space_before_pt=24.0, space_after_pt=10.0))
    parts.append(_page_break_xml())
    return parts


def _render_heading_block(blk: DocBlock, state: _DocxBuildState) -> str:
    t = state.theme
    spec = {
        BlockType.HEADING_1: (16.0, True, False, t.primary_hex, "Heading1", "center" if t.name == "academic_vn" else "left", 18.0, 10.0),
        BlockType.HEADING_2: (14.0, True, False, t.secondary_hex, "Heading2", "left", 14.0, 6.0),
        BlockType.HEADING_3: (13.0, True, True, t.accent_hex, "Heading3", "left", 10.0, 4.0),
        BlockType.HEADING_4: (12.5, False, True, t.accent_hex, "Heading4", "left", 8.0, 4.0),
    }[blk.block_type]
    pbb = blk.block_type == BlockType.HEADING_1 and state.page_break_on_h1 and state.first_h1
    if blk.block_type == BlockType.HEADING_1:
        state.first_h1 = True
    return _text_para(
        blk.plain_text().strip(), t, size_pt=spec[0], bold=spec[1], italic=spec[2], color_hex=spec[3],
        style_id=spec[4], align=spec[5], space_before_pt=spec[6], space_after_pt=spec[7], keep_next=True, page_break_before=pbb,
    )


def _render_special_block(blk: DocBlock, state: _DocxBuildState) -> Optional[str]:
    bt, t = blk.block_type, state.theme
    if bt == BlockType.EQUATION:
        fd = blk.formula_data
        raw_latex = (fd.latex if fd and fd.latex else blk.text or (fd.raw if fd else "")).strip()
        _, eq_num_raw, eq_label = _extract_block_eq_meta(blk, raw_latex, default_num=False)
        eq_num, bm_id, bm_name = state.next_equation_ids(eq_label, eq_num_raw)
        return _equation_block_xml(
            blk, t, bookmark_id=bm_id, bookmark_name=bm_name, equation_number=eq_num or None
        )
    if bt == BlockType.CODE:
        return "".join(
            _para_xml(
                f'<w:r>{_rpr_xml(t.font_code, size_pt=9.5, color_hex="1E293B")}<w:t xml:space="preserve">{escape(ln_txt)}</w:t></w:r>',
                align="left", left_indent_dxa=int(0.4 * DXA_PER_CM), space_after_pt=1.0, line_mult=1.1, shading_hex="F1F5F9",
            )
            for ln_txt in ((blk.text or "").splitlines() or [""])
        )
    if bt == BlockType.CALLOUT:
        bdr_col, bg_col, lbl = CALLOUT_COLORS.get((blk.callout_kind or "note").lower(), CALLOUT_COLORS["note"])
        rxml = _runs_xml([InlineRun(text=f"{lbl}: ", bold=True, color=bdr_col), InlineRun(text=blk.text)], t, base_size_pt=max(11.0, t.body_size_pt - 1.0))
        return _para_xml(rxml, align="left", left_indent_dxa=int(0.4 * DXA_PER_CM), right_indent_dxa=int(0.4 * DXA_PER_CM), space_before_pt=6.0, space_after_pt=8.0, line_mult=1.25, left_border_hex=bdr_col, shading_hex=bg_col)
    if bt == BlockType.TRANSCRIPT_TURN:
        runs_t = [
            *([InlineRun(text=f"[{format_timestamp(blk.timestamp_start)}] ", bold=True, code=True, color=t.accent_hex)] if blk.timestamp_start is not None else []),
            *([InlineRun(text=f"{blk.speaker}: ", bold=True, color=t.primary_hex)] if blk.speaker else []),
            InlineRun(text=blk.text),
        ]
        return _para_xml(_runs_xml(runs_t, t, base_size_pt=t.body_size_pt), align="both", space_before_pt=3.0, space_after_pt=5.0, line_mult=1.25)
    if bt == BlockType.TABLE and blk.table_data:
        state.tbl_counter += 1
        return _table_xml(blk.table_data, t, state.tbl_counter, apa7=state.apa7, lang=state.doc_lang)
    if bt == BlockType.MEDIA and blk.media_asset:
        reg = state.register_media(blk.media_asset)
        if not reg:
            return ""
        state.fig_counter += 1
        rid, did, w_cm, h_cm = reg
        out_xml = _inline_image_xml(rid, did, w_cm, h_cm)
        if cap := (blk.media_asset.caption or "").strip():
            if not cap.lower().startswith("hình"):
                cap = f"Hình {state.fig_counter}. {cap}"
            out_xml += _text_para(cap, t, size_pt=10.5, italic=True, color_hex=t.muted_hex, align="center", space_after_pt=10.0)
        return out_xml
    return None


def _render_docx_block(blk: DocBlock, state: _DocxBuildState) -> str:
    bt, t = blk.block_type, state.theme
    if bt in BlockType.HEADING_TYPES:
        return _render_heading_block(blk, state)
    if (special := _render_special_block(blk, state)) is not None:
        return special
    if bt == BlockType.PARAGRAPH:
        if blk.runs:
            rxml = _runs_xml(blk.runs, t, base_size_pt=t.body_size_pt, base_bold=blk.bold, base_italic=blk.italic, footnote_num_map=state.footnote_num_map)
            return _para_xml(rxml, style_id="Normal", align="both", first_indent_dxa=state.first_indent_dxa, line_mult=t.line_mult)
        return _text_para(blk.text, t, bold=blk.bold, italic=blk.italic, style_id="Normal", align="both", first_indent_dxa=state.first_indent_dxa, line_mult=t.line_mult)
    if bt in {BlockType.LIST_ITEM, BlockType.NUMBERED_ITEM}:
        prefix = "• " if bt == BlockType.LIST_ITEM and not blk.plain_text().lstrip().startswith(("•", "-")) else ""
        runs_eff = ([InlineRun(text=prefix)] + list(blk.runs)) if blk.runs else [InlineRun(text=f"{prefix}{blk.text}")]
        return _para_xml(_runs_xml(runs_eff, t, base_size_pt=t.body_size_pt, footnote_num_map=state.footnote_num_map), style_id="Normal", align="both", left_indent_dxa=int(0.8 * DXA_PER_CM), line_mult=t.line_mult)
    if bt == BlockType.BLOCKQUOTE:
        return _text_para(blk.plain_text(), t, size_pt=max(11.0, t.body_size_pt - 0.5), italic=True, color_hex="334155", align="both", left_indent_dxa=int(1.0 * DXA_PER_CM), right_indent_dxa=int(0.6 * DXA_PER_CM), space_before_pt=6.0, space_after_pt=6.0, left_border_hex=t.secondary_hex, shading_hex="F8FAFC")
    if bt == BlockType.DIVIDER:
        return _text_para(blk.text or "* * *", t, bold=True, align="center", space_before_pt=8.0, space_after_pt=8.0)
    if bt == BlockType.PAGE_BREAK:
        return _page_break_xml()
    if bt == BlockType.CENTER_NOTE:
        return _text_para(blk.text, t, size_pt=11.5, italic=True, align="center", space_before_pt=3.0, space_after_pt=3.0)
    if bt == BlockType.FOOTNOTE:
        fid_lbl = f"[{blk.footnote_id}] " if blk.footnote_id else ""
        return _text_para(f"{fid_lbl}{blk.text}", t, size_pt=10.5, color_hex=t.muted_hex, align="both", left_indent_dxa=int(0.7 * DXA_PER_CM), space_before_pt=3.0, space_after_pt=3.0, line_mult=1.15)
    return ""


def _build_bibliography_xml(doc: CanonicalDocument, theme: DocxTheme, citations: Optional[Sequence[str]]) -> List[str]:
    eff_cits = list(citations or [])
    if not eff_cits and isinstance(doc.metadata.extra.get("citations"), list):
        eff_cits = [str(c).strip() for c in doc.metadata.extra["citations"] if str(c).strip()]
    if not eff_cits:
        return []
    parts = [
        _text_para("TÀI LIỆU THAM KHẢO", theme, size_pt=15.0, bold=True, color_hex=theme.primary_hex, style_id="Heading1", align="left", space_before_pt=18.0, space_after_pt=8.0, keep_next=True)
    ]
    for c_idx, cit in enumerate(eff_cits, 1):
        parts.append(_text_para(f"[{c_idx}] {cit}", theme, size_pt=max(10.5, theme.body_size_pt - 1.0), align="both", left_indent_dxa=int(0.8 * DXA_PER_CM), space_after_pt=4.0, line_mult=1.2))
    return parts


def _write_docx_zip(
    out: Path,
    document_xml: str,
    theme: DocxTheme,
    hdr_label: str,
    footer_text: str,
    footnotes_xml_items: List[str],
    media_entries: List[Tuple[str, str, Path]],
) -> None:
    header_xml = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:hdr xmlns:w="{W_NS}">{_text_para(hdr_label, theme, size_pt=9.5, italic=True, color_hex=theme.muted_hex, align="right", space_after_pt=4.0)}</w:hdr>'
    ftr_prefix = f"{escape(footer_text.strip())} — Trang " if footer_text.strip() else "Trang "
    ftr_sz = 9.5 if footer_text.strip() else 10.0
    footer_xml = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:ftr xmlns:w="{W_NS}">'
        '<w:p><w:pPr><w:jc w:val="center"/></w:pPr>'
        f'<w:r>{_rpr_xml(theme.font_body, size_pt=ftr_sz, color_hex=theme.muted_hex)}<w:t xml:space="preserve">{ftr_prefix}</w:t></w:r>'
        f'<w:fldSimple w:instr="PAGE"><w:r>{_rpr_xml(theme.font_body, size_pt=ftr_sz, color_hex=theme.muted_hex)}<w:t>1</w:t></w:r></w:fldSimple></w:p></w:ftr>'
    )
    settings_xml = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:settings xmlns:w="{W_NS}"><w:updateFields w:val="true"/></w:settings>'
    footnotes_xml = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:footnotes xmlns:w="{W_NS}">'
        '<w:footnote w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:footnote>'
        '<w:footnote w:type="continuationSeparator" w:id="0"><w:p><w:r><w:continuationSeparator/></w:r></w:p></w:footnote>'
        + "".join(footnotes_xml_items) + "</w:footnotes>"
    )
    media_rels = "".join(f'<Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="{arc}"/>' for rid, arc, _ in media_entries)
    fn_rel = '<Relationship Id="rIdFootnotes" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footnotes" Target="footnotes.xml"/>' if footnotes_xml_items else ""
    doc_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rIdStyles" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        '<Relationship Id="rIdSettings" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings" Target="settings.xml"/>'
        '<Relationship Id="rIdHeader1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" Target="header1.xml"/>'
        '<Relationship Id="rIdFooter1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer" Target="footer1.xml"/>'
        f"{fn_rel}{media_rels}</Relationships>"
    )
    root_rels_xml = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rIdDoc" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>'
    fn_ct = '<Override PartName="/word/footnotes.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml"/>' if footnotes_xml_items else ""
    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/><Default Extension="png" ContentType="image/png"/>'
        '<Default Extension="jpg" ContentType="image/jpeg"/><Default Extension="jpeg" ContentType="image/jpeg"/>'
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
    apa7: bool = False,
) -> Path:
    """Build a pure-OOXML Word `.docx` from `CanonicalDocument` with native OMML equations and optional APA 7th tables."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    theme = DOCX_THEMES.get(preset, DOCX_THEMES["academic_vn"])

    footnote_num_map: Dict[str, int] = {}
    footnotes_xml_items: List[str] = []
    for idx_fn, fn in enumerate(doc.footnotes, 1):
        footnote_num_map[fn.footnote_id] = idx_fn
        footnotes_xml_items.append(
            f'<w:footnote w:id="{idx_fn}">'
            + _text_para(f"[{fn.footnote_id}] {fn.text}", theme, size_pt=10.0, color_hex=theme.muted_hex, align="both", space_after_pt=2.0, line_mult=1.15)
            + "</w:footnote>"
        )

    state = _DocxBuildState(
        theme=theme,
        doc_lang=doc.metadata.language or "vi",
        apa7=apa7,
        page_break_on_h1=page_break_on_h1,
        footnote_num_map=footnote_num_map,
        first_indent_dxa=int(round(theme.first_indent_cm * DXA_PER_CM)),
    )

    body: List[str] = []
    if include_cover:
        body.extend(_build_cover_xml(doc, theme))
    if include_toc:
        body.append(_hybrid_toc_xml(doc, theme))
    body.extend(piece for blk in doc.blocks if (piece := _render_docx_block(blk, state)))
    body.extend(_build_bibliography_xml(doc, theme, citations))

    sect_pr = (
        '<w:sectPr><w:headerReference w:type="default" r:id="rIdHeader1"/>'
        '<w:footerReference w:type="default" r:id="rIdFooter1"/><w:pgSz w:w="11906" w:h="16838"/>'
        f'<w:pgMar w:top="{theme.margin_top_dxa}" w:right="{theme.margin_right_dxa}" w:bottom="{theme.margin_bottom_dxa}" w:left="{theme.margin_left_dxa}" w:header="708" w:footer="708" w:gutter="0"/>'
        "<w:titlePg/></w:sectPr>"
    )
    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{W_NS}" '
        f'xmlns:m="{OMML_NS}" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing">'
        f"<w:body>{''.join(body)}{sect_pr}</w:body></w:document>"
    )

    hdr_label = header_text.strip() or doc.metadata.title
    if watermark.strip():
        hdr_label = f"{hdr_label}   [{watermark.strip()}]"

    _write_docx_zip(out, document_xml, theme, hdr_label, footer_text, footnotes_xml_items, state.media_entries)
    return out


def verify_docx(docx_path: Path) -> Dict[str, Any]:
    """Verify `.docx` ZIP integrity and XML well-formedness including native OMML nodes."""
    p = Path(docx_path)
    if not p.is_file():
        return {"ok": False, "error": f"Không tồn tại tệp: {p}"}
    try:
        with zipfile.ZipFile(p, "r") as zf:
            names = set(zf.namelist())
            required = {"[Content_Types].xml", "_rels/.rels", "word/document.xml", "word/styles.xml"}
            if missing := sorted(required - names):
                return {"ok": False, "error": f"Thiếu phần bắt buộc: {missing}"}
            for xml_name in names:
                if xml_name.endswith((".xml", ".rels")):
                    ET.fromstring(zf.read(xml_name))
            doc_root = ET.fromstring(zf.read("word/document.xml"))
            para_cnt = sum(1 for el in doc_root.iter() if el.tag.endswith("}p"))
            tbl_cnt = sum(1 for el in doc_root.iter() if el.tag.endswith("}tbl"))
            omml_cnt = sum(1 for el in doc_root.iter() if el.tag == f"{{{OMML_NS}}}oMath")
            omml_para_cnt = sum(1 for el in doc_root.iter() if el.tag == f"{{{OMML_NS}}}oMathPara")
            media_cnt = sum(1 for n in names if n.startswith("word/media/"))
            return {
                "ok": True,
                "size_bytes": p.stat().st_size,
                "paragraphs": para_cnt,
                "tables": tbl_cnt,
                "omml_equations": omml_cnt,
                "omml_display_equations": omml_para_cnt,
                "media_files": media_cnt,
                "has_footnotes": "word/footnotes.xml" in names,
            }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
