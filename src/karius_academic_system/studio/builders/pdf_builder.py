"""PDF Document & Searchable PDF Builder with Pretty Unicode Math (`pdf_builder.py`) — L3."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional, Sequence, Tuple

from karius_academic_system.studio.builders.pdf_writer import A4_HEIGHT_PT, A4_WIDTH_PT, _PurePDFWriter
from karius_academic_system.studio.core.engines import find_cli_tool, find_unicode_ttf_font, has_python_module
from karius_academic_system.studio.core.formulas import latex_to_unicode_pretty
from karius_academic_system.studio.core.ir import BlockType, CanonicalDocument, DocBlock, format_timestamp


@dataclass
class _PDFLayoutCursor:
    writer: _PurePDFWriter
    margin_l: float = 72.0
    margin_r: float = 56.7
    margin_t: float = 68.0
    margin_b: float = 64.0
    cur_page: int = 0
    y: float = A4_HEIGHT_PT - 68.0

    @property
    def content_w(self) -> float:
        return A4_WIDTH_PT - self.margin_l - self.margin_r

    def next_page(self) -> None:
        self.cur_page = self.writer.new_page()
        self.y = A4_HEIGHT_PT - self.margin_t

    def ensure_space(self, needed_pt: float) -> None:
        if self.y - needed_pt < self.margin_b:
            self.next_page()


def _try_external_pdf_backend(
    doc: CanonicalDocument,
    out: Path,
    *,
    engine: str,
    include_cover: bool,
    include_toc: bool,
    header_text: str,
    footer_text: str,
    watermark: str,
    citations: Optional[Sequence[str]],
) -> bool:
    if engine == "weasyprint" and has_python_module("weasyprint"):
        from weasyprint import HTML  # type: ignore

        from karius_academic_system.studio.builders.markup_builder import build_html

        tmp_dir = Path(tempfile.mkdtemp(prefix="kas_wp_"))
        try:
            html_p = build_html(doc, tmp_dir / "doc.html", embed_images=True)
            HTML(filename=str(html_p)).write_pdf(str(out))
            return True
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)
    if engine == "libreoffice" and find_cli_tool("libreoffice"):
        from karius_academic_system.studio.builders.docx_builder import build_docx

        tmp_dir = Path(tempfile.mkdtemp(prefix="kas_lo_"))
        try:
            dx = build_docx(
                doc, tmp_dir / "doc.docx", include_cover=include_cover, include_toc=include_toc,
                header_text=header_text, footer_text=footer_text, watermark=watermark, citations=citations,
            )
            lo = find_cli_tool("libreoffice") or "libreoffice"
            subprocess.run([lo, "--headless", "--convert-to", "pdf", "--outdir", str(tmp_dir), str(dx)], capture_output=True, timeout=120)
            cand = tmp_dir / "doc.pdf"
            if cand.is_file():
                out.write_bytes(cand.read_bytes())
                return True
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)
    return False


def _draw_cover_and_toc(cur: _PDFLayoutCursor, doc: CanonicalDocument, include_cover: bool, include_toc: bool) -> None:
    w = cur.writer
    if include_cover:
        w.draw_rect(cur.margin_l, A4_HEIGHT_PT - 48, cur.content_w, 6, fill_hex="0F243E")
        cy = A4_HEIGHT_PT - 180.0
        if doc.metadata.organization:
            ow = w.measure(doc.metadata.organization.upper(), 11.5, bold=True)
            w.draw_text(cur.margin_l + max(0.0, (cur.content_w - ow) / 2.0), cy, doc.metadata.organization.upper(), font_size=11.5, bold=True, color_hex="17365D")
            cy -= 36.0
        for tl in w.wrap_text(doc.metadata.title, cur.content_w - 20, 22.0, bold=True):
            w.draw_text(cur.margin_l + max(0.0, (cur.content_w - w.measure(tl, 22.0, bold=True)) / 2.0), cy, tl, font_size=22.0, bold=True, color_hex="0F243E")
            cy -= 30.0
        if doc.metadata.subtitle:
            cy -= 8.0
            for sl in w.wrap_text(doc.metadata.subtitle, cur.content_w - 40, 13.0):
                w.draw_text(cur.margin_l + max(0.0, (cur.content_w - w.measure(sl, 13.0)) / 2.0), cy, sl, font_size=13.0, color_hex="334155")
                cy -= 20.0
        if doc.metadata.authors:
            cy -= 24.0
            au = ", ".join(doc.metadata.authors)
            w.draw_text(cur.margin_l + max(0.0, (cur.content_w - w.measure(au, 12.0, bold=True)) / 2.0), cy, au, font_size=12.0, bold=True, color_hex="1E293B")
        footer_cov = " · ".join(x for x in (doc.metadata.publisher, doc.metadata.date, "KAS Digitizer Studio") if x)
        w.draw_text(cur.margin_l + max(0.0, (cur.content_w - w.measure(footer_cov, 10.0)) / 2.0), 90.0, footer_cov, font_size=10.0, color_hex="64748B")
        cur.next_page()

    toc = doc.toc_entries()
    if include_toc and len(toc) >= 2:
        w.draw_text(cur.margin_l, cur.y, "MỤC LỤC", font_size=16.0, bold=True, color_hex="0F243E")
        cur.y -= 26.0
        for ent in toc:
            cur.ensure_space(18.0)
            indent = (int(ent["level"]) - 1) * 16.0
            is_h1 = int(ent["level"]) == 1
            for ln in w.wrap_text(ent["title"], cur.content_w - indent - 20, 11.0, bold=is_h1):
                cur.ensure_space(16.0)
                w.draw_text(cur.margin_l + indent, cur.y, ln, font_size=11.0, bold=is_h1, color_hex="0F243E" if is_h1 else "334155")
                cur.y -= 16.0
        cur.next_page()


def _draw_table_block(cur: _PDFLayoutCursor, blk: DocBlock) -> None:
    if not (blk.table_data and blk.table_data.rows):
        return
    w = cur.writer
    rows = blk.table_data.rows
    max_c = max(len(r) for r in rows)
    if max_c <= 0:
        return
    cw = cur.content_w / float(max_c)
    for r_i, row in enumerate(rows):
        is_hdr = r_i == 0 and blk.table_data.has_header
        wrapped_cells = [w.wrap_text(row[c] if c < len(row) else "", cw - 10.0, 9.5, bold=is_hdr) for c in range(max_c)]
        row_h = max(1, max(len(wc) for wc in wrapped_cells)) * 13.0 + 8.0
        cur.ensure_space(row_h + 4.0)
        bg = "17365D" if is_hdr else ("F8FAFC" if r_i % 2 == 0 else "FFFFFF")
        fg = "FFFFFF" if is_hdr else "111111"
        for c_i in range(max_c):
            cx = cur.margin_l + c_i * cw
            w.draw_rect(cx, cur.y - row_h + 10.0, cw, row_h, fill_hex=bg, stroke_hex="CBD5E1")
            cy_cell = cur.y - 1.0
            for ln in wrapped_cells[c_i]:
                w.draw_text(cx + 5.0, cy_cell, ln, font_size=9.5, bold=is_hdr, color_hex=fg)
                cy_cell -= 13.0
        cur.y -= row_h
    cur.y -= 8.0
    if blk.table_data.caption:
        cur.ensure_space(16.0)
        w.draw_text(cur.margin_l, cur.y, blk.table_data.caption, font_size=9.5, color_hex="475569")
        cur.y -= 16.0


def _draw_equation_pdf(cur: _PDFLayoutCursor, blk: DocBlock) -> None:
    w = cur.writer
    fd = blk.formula_data
    raw_expr = (fd.latex if fd and fd.latex else blk.text or (fd.raw if fd else "")).strip()
    pretty = (fd.unicode_pretty if fd and fd.unicode_pretty else latex_to_unicode_pretty(raw_expr)) or raw_expr
    eq_num = (fd.equation_number if fd else "").strip()
    display_text = f"{pretty}   ({eq_num.strip('()')})" if eq_num else pretty
    lines = w.wrap_text(display_text, cur.content_w - 24.0, 11.5)
    box_h = len(lines) * 16.0 + 12.0
    cur.ensure_space(box_h + 8.0)
    w.draw_rect(cur.margin_l, cur.y - box_h + 8.0, cur.content_w, box_h, fill_hex="FAFAFA", stroke_hex="CBD5E1")
    ty = cur.y - 4.0
    for ln in lines:
        lw = w.measure(ln, 11.5)
        w.draw_text(cur.margin_l + max(8.0, (cur.content_w - lw) / 2.0), ty, ln, font_size=11.5, color_hex="0F243E")
        ty -= 16.0
    cur.y -= box_h + 8.0


def _draw_media_pdf(cur: _PDFLayoutCursor, blk: DocBlock) -> None:
    if not blk.media_asset:
        return
    w = cur.writer
    img_p = Path(blk.media_asset.image_path)
    reg = w.register_image(img_p)
    if not reg:
        return
    _, w_px, h_px = reg
    aspect = (h_px / float(w_px)) if w_px > 0 else 0.65
    draw_w = min(cur.content_w, 380.0)
    draw_h = min(280.0, draw_w * aspect)
    draw_w = draw_h / aspect if aspect > 0 else draw_w
    cur.ensure_space(draw_h + 28.0)
    w.draw_image(img_p, cur.margin_l + (cur.content_w - draw_w) / 2.0, cur.y - draw_h + 10.0, draw_w, draw_h)
    cur.y -= draw_h + 6.0
    if blk.media_asset.caption:
        cap_w = w.measure(blk.media_asset.caption, 9.5)
        w.draw_text(cur.margin_l + max(0.0, (cur.content_w - cap_w) / 2.0), cur.y, blk.media_asset.caption, font_size=9.5, color_hex="475569")
        cur.y -= 16.0


def _draw_heading_pdf(cur: _PDFLayoutCursor, bt: str, txt: str) -> None:
    w = cur.writer
    lvl = int(bt.split("_")[1])
    fs, col = {1: 16.0, 2: 13.5, 3: 12.0, 4: 11.5}[lvl], {1: "0F243E", 2: "17365D", 3: "1F497D", 4: "334155"}[lvl]
    lines = w.wrap_text(txt, cur.content_w, fs, bold=True)
    cur.ensure_space(len(lines) * (fs + 5.0) + 18.0)
    cur.y -= 8.0 if lvl > 1 else 12.0
    w.bookmarks.append((txt[:100], cur.cur_page, cur.y + fs))
    for ln in lines:
        w.draw_text(cur.margin_l, cur.y, ln, font_size=fs, bold=True, color_hex=col)
        cur.y -= fs + 5.0
    cur.y -= 4.0


def _draw_callout_pdf(cur: _PDFLayoutCursor, blk: DocBlock) -> None:
    w = cur.writer
    lines = w.wrap_text(f"{(blk.callout_kind or 'NOTE').upper()}: {blk.text}", cur.content_w - 22.0, 10.5)
    box_h = len(lines) * 15.0 + 14.0
    cur.ensure_space(box_h + 8.0)
    w.draw_rect(cur.margin_l, cur.y - box_h + 10.0, cur.content_w, box_h, fill_hex="F0F9FF")
    w.draw_rect(cur.margin_l, cur.y - box_h + 10.0, 4.0, box_h, fill_hex="0284C7")
    ty = cur.y - 2.0
    for ln in lines:
        w.draw_text(cur.margin_l + 12.0, ty, ln, font_size=10.5, color_hex="0C4A6E")
        ty -= 15.0
    cur.y -= box_h + 8.0


def _draw_code_pdf(cur: _PDFLayoutCursor, blk: DocBlock) -> None:
    w = cur.writer
    code_lines = w.wrap_code_lines(blk.text or "", max_chars=95, max_width=cur.content_w - 16.0, font_size=9.5)
    box_h = len(code_lines) * 13.0 + 12.0
    cur.ensure_space(min(box_h + 8.0, 220.0))
    vis_h = min(box_h, cur.y - cur.margin_b)
    w.draw_rect(cur.margin_l, cur.y - vis_h + 8.0, cur.content_w, vis_h, fill_hex="F1F5F9", stroke_hex="CBD5E1")
    for cl in code_lines:
        cur.ensure_space(14.0)
        w.draw_text(cur.margin_l + 8.0, cur.y - 2.0, cl, font_size=9.5, color_hex="1E293B")
        cur.y -= 13.0
    cur.y -= 10.0


def _draw_text_block_pdf(cur: _PDFLayoutCursor, blk: DocBlock, txt: str) -> None:
    bt, w = blk.block_type, cur.writer
    if bt == BlockType.TRANSCRIPT_TURN:
        ts = f"[{format_timestamp(blk.timestamp_start)}] " if blk.timestamp_start is not None else ""
        spk = f"{blk.speaker}: " if blk.speaker else ""
        for ln in w.wrap_text(f"{ts}{spk}{blk.text}", cur.content_w, 11.0):
            cur.ensure_space(16.0)
            w.draw_text(cur.margin_l, cur.y, ln, font_size=11.0, color_hex="1E293B")
            cur.y -= 16.0
        cur.y -= 4.0
        return
    indent_x = 18.0 if bt in {BlockType.LIST_ITEM, BlockType.NUMBERED_ITEM, BlockType.BLOCKQUOTE} else 0.0
    prefix = "• " if bt == BlockType.LIST_ITEM and not txt.startswith(("•", "-")) else ""
    fs = 9.5 if bt == BlockType.FOOTNOTE else 11.5
    col = "475569" if bt in {BlockType.FOOTNOTE, BlockType.BLOCKQUOTE} else "111111"
    for ln in w.wrap_text(f"{prefix}{txt}", cur.content_w - indent_x, fs, bold=blk.bold):
        cur.ensure_space(fs + 5.5)
        w.draw_text(cur.margin_l + indent_x, cur.y, ln, font_size=fs, bold=blk.bold, color_hex=col)
        cur.y -= fs + 5.5
    cur.y -= 4.0


def _draw_pdf_block(cur: _PDFLayoutCursor, blk: DocBlock) -> None:
    bt, w = blk.block_type, cur.writer
    txt = blk.plain_text().strip()
    if bt == BlockType.PAGE_BREAK:
        cur.next_page()
    elif bt in BlockType.HEADING_TYPES:
        _draw_heading_pdf(cur, bt, txt)
    elif bt == BlockType.CALLOUT:
        _draw_callout_pdf(cur, blk)
    elif bt == BlockType.CODE:
        _draw_code_pdf(cur, blk)
    elif bt == BlockType.EQUATION:
        _draw_equation_pdf(cur, blk)
    elif bt == BlockType.TABLE:
        _draw_table_block(cur, blk)
    elif bt == BlockType.MEDIA:
        _draw_media_pdf(cur, blk)
    elif bt == BlockType.DIVIDER:
        cur.ensure_space(16.0)
        w.draw_rect(cur.margin_l + cur.content_w * 0.25, cur.y, cur.content_w * 0.5, 0.8, fill_hex="94A3B8")
        cur.y -= 14.0
    else:
        _draw_text_block_pdf(cur, blk, txt)


def _draw_bibliography_and_chrome(
    cur: _PDFLayoutCursor,
    doc: CanonicalDocument,
    *,
    include_cover: bool,
    header_text: str,
    footer_text: str,
    watermark: str,
    citations: Optional[Sequence[str]],
) -> None:
    w = cur.writer
    eff_cits = list(citations or [])
    if not eff_cits and isinstance(doc.metadata.extra.get("citations"), list):
        eff_cits = [str(c).strip() for c in doc.metadata.extra["citations"] if str(c).strip()]
    if eff_cits:
        cur.ensure_space(48.0)
        cur.y -= 12.0
        w.bookmarks.append(("Tài liệu tham khảo", cur.cur_page, cur.y + 15.0))
        w.draw_text(cur.margin_l, cur.y, "TÀI LIỆU THAM KHẢO", font_size=15.0, bold=True, color_hex="0F243E")
        cur.y -= 24.0
        for c_idx, cit in enumerate(eff_cits, 1):
            for l_i, ln in enumerate(w.wrap_text(f"[{c_idx}] {cit}", cur.content_w - 14.0, 10.0)):
                cur.ensure_space(15.0)
                w.draw_text(cur.margin_l + (14.0 if l_i > 0 else 0.0), cur.y, ln, font_size=10.0, color_hex="1E293B")
                cur.y -= 14.5
            cur.y -= 3.5

    total_pages = len(w.pages_ops)
    start_hdr = 1 if include_cover and total_pages > 1 else 0
    eff_header = (header_text or doc.metadata.title)[:75]
    for idx in range(total_pages):
        ops = w.pages_ops[idx]
        saved_pages = w.pages_ops
        w.pages_ops = [ops]
        if watermark:
            before_n = len(ops)
            w.draw_watermark(watermark)
            wm_ops = ops[before_n:]
            del ops[before_n:]
            ops[:0] = wm_ops
        if idx >= start_hdr:
            w.draw_text(cur.margin_l, A4_HEIGHT_PT - 34.0, eff_header, font_size=8.5, color_hex="64748B")
            pg_lbl = footer_text.replace("{page}", str(idx + 1)).replace("{total}", str(total_pages)) if footer_text else f"Trang {idx + 1} / {total_pages}"
            w.draw_text((A4_WIDTH_PT - w.measure(pg_lbl, 9.0)) / 2.0, 28.0, pg_lbl, font_size=9.0, color_hex="64748B")
        w.pages_ops = saved_pages


def build_pdf(
    doc: CanonicalDocument,
    output_path: Path,
    *,
    engine: str = "auto",
    include_cover: bool = True,
    include_toc: bool = True,
    header_text: str = "",
    footer_text: str = "",
    watermark: str = "",
    citations: Optional[Sequence[str]] = None,
) -> Path:
    """Build a Unicode PDF from `CanonicalDocument` with pretty-printed Unicode equations."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    if _try_external_pdf_backend(
        doc, out, engine=engine, include_cover=include_cover, include_toc=include_toc,
        header_text=header_text, footer_text=footer_text, watermark=watermark, citations=citations,
    ):
        return out

    writer = _PurePDFWriter(page_w=A4_WIDTH_PT, page_h=A4_HEIGHT_PT, font_finder=find_unicode_ttf_font)
    cur = _PDFLayoutCursor(writer=writer, cur_page=writer.new_page())
    _draw_cover_and_toc(cur, doc, include_cover, include_toc)
    for blk in doc.blocks:
        _draw_pdf_block(cur, blk)
    _draw_bibliography_and_chrome(
        cur, doc, include_cover=include_cover, header_text=header_text,
        footer_text=footer_text, watermark=watermark, citations=citations,
    )
    out.write_bytes(writer.finalize_bytes(title=doc.metadata.title, author=", ".join(doc.metadata.authors) or "KAS"))
    return out


def build_searchable_pdf(
    pages: Sequence[Tuple[Path, Sequence[Any]]],
    output_path: Path,
    *,
    title: str = "KAS Searchable PDF",
) -> Path:
    """Build a pure-Python Searchable PDF combining original page images and invisible OCR text (`3 Tr`)."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    writer = _PurePDFWriter(page_w=A4_WIDTH_PT, page_h=A4_HEIGHT_PT, font_finder=find_unicode_ttf_font)
    for img_p, boxes in pages:
        p = Path(img_p)
        if not p.is_file():
            continue
        writer.new_page()
        reg = writer.register_image(p)
        if not reg:
            continue
        _, w_px, h_px = reg
        scale = min(A4_WIDTH_PT / float(max(1, w_px)), A4_HEIGHT_PT / float(max(1, h_px)))
        draw_w, draw_h = w_px * scale, h_px * scale
        off_x, off_y = (A4_WIDTH_PT - draw_w) / 2.0, (A4_HEIGHT_PT - draw_h) / 2.0
        writer.draw_image(p, off_x, off_y, draw_w, draw_h)
        for bx in boxes:
            txt = str(getattr(bx, "text", "") or "").strip()
            if not txt:
                continue
            bx_h = max(6.0, float(getattr(bx, "height", 14)))
            pdf_x = off_x + float(getattr(bx, "left", 0)) * scale
            pdf_y = off_y + draw_h - (float(getattr(bx, "top", 0)) + bx_h) * scale
            writer.draw_text(pdf_x, pdf_y, txt, font_size=max(5.0, min(42.0, bx_h * scale * 0.85)), invisible=True)
    out.write_bytes(writer.finalize_bytes(title=title))
    return out


def verify_pdf(pdf_path: Path) -> Dict[str, Any]:
    """Verify PDF structural integrity (header, xref, EOF, page count, Unicode font, bookmarks)."""
    p = Path(pdf_path)
    if not p.is_file():
        return {"ok": False, "error": f"Không tồn tại tệp: {p}"}
    raw = p.read_bytes()
    page_count = raw.count(b"/Type /Page ") + raw.count(b"/Type /Page\n")
    return {
        "ok": bool(raw.startswith(b"%PDF-") and b"%%EOF" in raw[-128:] and b"xref" in raw and page_count >= 1),
        "size_bytes": len(raw),
        "pages": page_count,
        "has_unicode_font": b"/Identity-H" in raw and b"/ToUnicode" in raw,
        "has_bookmarks": b"/Type /Outlines" in raw,
    }
