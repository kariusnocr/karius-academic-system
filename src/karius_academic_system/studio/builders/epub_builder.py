"""Bộ xây dựng Sách điện tử EPUB 3.3 Thuần Python (`epub_builder.py`).

Kiến trúc 100% thư viện chuẩn Python (`zipfile` + XHTML5 + OPF/NAV + NCX, 0 phụ thuộc C-extension):
- Tuân thủ chuẩn OCF EPUB 3.3: tệp `mimetype` nằm ĐẦU TIÊN và KHÔNG NÉN (`ZIP_STORED`).
- Tương thích ngược EPUB 2 (`toc.ncx`) + EPUB 3 (`nav.xhtml`) → mở chuẩn trên KAS File Studio,
  Apple Books, Kindle, KOReader, Calibre và mọi trình đọc Android/Windows.
- Tự động tách chương theo `Heading 1`, nhúng hình ảnh PNG/JPEG, bảng biểu, hộp Callout,
  công thức toán, chú thích `epub:type="footnote"`, phần Tài liệu tham khảo và hàm kiểm định `verify_epub()`.
"""

from __future__ import annotations

import html
import mimetypes
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from karius_academic_system.studio.core.ir import (
    BlockType,
    CanonicalDocument,
    DocBlock,
    InlineRun,
    format_timestamp,
)

_EPUB_CSS = """@charset "UTF-8";
body {
  font-family: Georgia, "Times New Roman", serif;
  line-height: 1.65;
  margin: 1.2em 1.4em;
  color: #1e293b;
}
h1, h2, h3, h4 {
  font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  color: #0f243e;
  line-height: 1.3;
  page-break-after: avoid;
}
h1 { font-size: 1.6em; border-bottom: 1px solid #cbd5e1; padding-bottom: 0.3em; margin-top: 1.2em; }
h2 { font-size: 1.3em; margin-top: 1.1em; color: #17365d; }
h3 { font-size: 1.1em; margin-top: 0.9em; color: #1f497d; }
p { text-align: justify; margin: 0.55em 0; }
blockquote {
  border-left: 3px solid #17365d;
  padding: 0.4em 0.9em;
  margin: 0.8em 0;
  background: #f8fafc;
  font-style: italic;
}
.callout {
  border-left: 4px solid #0284c7;
  background: #f0f9ff;
  padding: 0.65em 0.9em;
  margin: 0.85em 0;
  border-radius: 4px;
}
.callout-title { font-weight: bold; color: #0369a1; margin-right: 0.35em; }
pre {
  background: #f1f5f9;
  border: 1px solid #cbd5e1;
  padding: 0.75em;
  overflow-x: auto;
  font-family: Consolas, "Courier New", monospace;
  font-size: 0.88em;
  border-radius: 4px;
}
.equation {
  text-align: center;
  font-style: italic;
  background: #fafafa;
  border: 1px solid #cbd5e1;
  padding: 0.65em;
  margin: 0.85em 0;
}
table { border-collapse: collapse; width: 100%; margin: 0.9em 0; font-size: 0.92em; }
th, td { border: 1px solid #cbd5e1; padding: 0.45em 0.6em; text-align: left; }
th { background: #17365d; color: #ffffff; }
tr:nth-child(even) td { background: #f8fafc; }
figure { text-align: center; margin: 1em 0; }
figure img { max-width: 100%; height: auto; }
figcaption { font-size: 0.86em; color: #475569; font-style: italic; margin-top: 0.35em; }
.cover-page { text-align: center; margin-top: 15%; }
.cover-org { text-transform: uppercase; letter-spacing: 0.08em; color: #17365d; font-size: 0.9em; }
.cover-title { font-size: 2.1em; color: #0f243e; margin: 0.5em 0; border: none; }
.cover-sub { font-size: 1.15em; font-style: italic; color: #475569; }
.cover-authors { font-weight: bold; margin-top: 1.6em; }
.cover-meta { font-size: 0.85em; color: #64748b; margin-top: 2.5em; }
.transcript-turn { margin: 0.5em 0; }
.ts { font-family: monospace; color: #0284c7; font-weight: bold; }
.speaker { font-weight: bold; color: #0f243e; }
.footnotes { border-top: 1px solid #cbd5e1; margin-top: 1.6em; padding-top: 0.8em; font-size: 0.88em; color: #475569; }
.bib-item { padding-left: 1.6em; text-indent: -1.6em; margin: 0.45em 0; font-size: 0.92em; }
"""


def _esc(val: str) -> str:
    return html.escape(val or "", quote=True)


def _runs_to_xhtml(runs: Sequence[InlineRun], fallback_text: str) -> str:
    if not runs:
        return _esc(fallback_text)
    parts: List[str] = []
    for r in runs:
        if r.footnote_ref:
            fid = _esc(r.footnote_ref)
            parts.append(f'<sup><a epub:type="noteref" href="notes.xhtml#fn-{fid}">[{fid}]</a></sup>')
            continue
        t = _esc(r.text)
        if r.code:
            t = f"<code>{t}</code>"
        if r.bold:
            t = f"<strong>{t}</strong>"
        if r.italic:
            t = f"<em>{t}</em>"
        if r.underline:
            t = f"<u>{t}</u>"
        if r.superscript:
            t = f"<sup>{t}</sup>"
        if r.subscript:
            t = f"<sub>{t}</sub>"
        if r.hyperlink:
            t = f'<a href="{_esc(r.hyperlink)}">{t}</a>'
        parts.append(t)
    return "".join(parts)


def _wrap_xhtml(title: str, body_html: str, *, lang: str = "vi") -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<!DOCTYPE html>\n"
        f'<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="{_esc(lang)}" lang="{_esc(lang)}">\n'
        "<head>\n"
        '  <meta charset="utf-8"/>\n'
        f"  <title>{_esc(title)}</title>\n"
        '  <link rel="stylesheet" type="text/css" href="styles.css"/>\n'
        "</head>\n"
        f"<body>\n{body_html}\n</body>\n"
        "</html>\n"
    )


def build_epub(
    doc: CanonicalDocument,
    output_path: Path,
    *,
    include_cover: bool = True,
    citations: Optional[Sequence[str]] = None,
) -> Path:
    """Xây dựng tệp sách điện tử chuẩn EPUB 3.3 từ `CanonicalDocument` bằng 100% thư viện chuẩn Python."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    lang = (doc.metadata.language or "vi").strip() or "vi"
    title = doc.metadata.title or "Tài liệu KAS"
    authors = list(doc.metadata.authors or ["KAS Digitizer Studio"])
    book_id = f"urn:uuid:kas-{doc.doc_id}"
    modified_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # Chuẩn bị danh sách media nhúng trong OEBPS/images/
    media_items: List[Tuple[str, str, str, Path]] = []  # (id, href, media_type, src_path)
    media_map: Dict[str, str] = {}

    def _register_img(path_str: str) -> Optional[str]:
        p = Path(path_str)
        if not p.is_file():
            return None
        key = str(p.resolve())
        if key in media_map:
            return media_map[key]
        idx = len(media_items) + 1
        ext = p.suffix.lower() if p.suffix.lower() in {".png", ".jpg", ".jpeg", ".gif", ".webp"} else ".png"
        mtype = mimetypes.guess_type(f"a{ext}")[0] or "image/png"
        href = f"images/img_{idx:03d}{ext}"
        media_items.append((f"img{idx}", href, mtype, p))
        media_map[key] = href
        return href

    # Tách tài liệu thành các chương theo Heading 1
    chapters: List[Tuple[str, List[DocBlock]]] = []
    cur_title = title
    cur_blocks: List[DocBlock] = []
    for blk in doc.blocks:
        if blk.block_type == BlockType.HEADING_1 and cur_blocks:
            chapters.append((cur_title, cur_blocks))
            cur_title = blk.plain_text().strip() or f"Chương {len(chapters) + 1}"
            cur_blocks = [blk]
        else:
            if blk.block_type == BlockType.HEADING_1 and not cur_blocks:
                cur_title = blk.plain_text().strip() or cur_title
            cur_blocks.append(blk)
    if cur_blocks or not chapters:
        chapters.append((cur_title, cur_blocks))

    spine_items: List[Tuple[str, str, str]] = []  # (id, href, nav_title)
    xhtml_files: Dict[str, str] = {}

    if include_cover:
        cover_parts = ['<section epub:type="cover" class="cover-page">']
        if doc.metadata.organization:
            cover_parts.append(f'<p class="cover-org">{_esc(doc.metadata.organization)}</p>')
        cover_parts.append(f'<h1 class="cover-title">{_esc(title)}</h1>')
        if doc.metadata.subtitle:
            cover_parts.append(f'<p class="cover-sub">{_esc(doc.metadata.subtitle)}</p>')
        if doc.metadata.authors:
            cover_parts.append(f'<p class="cover-authors">{_esc(", ".join(doc.metadata.authors))}</p>')
        meta_line = " · ".join(x for x in (doc.metadata.publisher, doc.metadata.date, "KAS Digitizer Studio") if x)
        cover_parts.append(f'<p class="cover-meta">{_esc(meta_line)}</p>')
        cover_parts.append("</section>")
        xhtml_files["cover.xhtml"] = _wrap_xhtml(title, "\n".join(cover_parts), lang=lang)
        spine_items.append(("cover", "cover.xhtml", "Trang bìa"))

    def _render_blocks(blks: Sequence[DocBlock]) -> str:
        out_h: List[str] = []
        in_ul = False
        in_ol = False

        def close_lists() -> None:
            nonlocal in_ul, in_ol
            if in_ul:
                out_h.append("</ul>")
                in_ul = False
            if in_ol:
                out_h.append("</ol>")
                in_ol = False

        for b in blks:
            bt = b.block_type
            if bt == BlockType.LIST_ITEM:
                if in_ol:
                    out_h.append("</ol>")
                    in_ol = False
                if not in_ul:
                    out_h.append("<ul>")
                    in_ul = True
                out_h.append(f"<li>{_runs_to_xhtml(b.runs, b.text)}</li>")
                continue
            if bt == BlockType.NUMBERED_ITEM:
                if in_ul:
                    out_h.append("</ul>")
                    in_ul = False
                if not in_ol:
                    out_h.append("<ol>")
                    in_ol = True
                out_h.append(f"<li>{_runs_to_xhtml(b.runs, b.text)}</li>")
                continue

            close_lists()
            if bt in BlockType.HEADING_TYPES:
                lvl = int(bt.split("_")[1])
                out_h.append(f"<h{lvl}>{_esc(b.plain_text().strip())}</h{lvl}>")
            elif bt == BlockType.PARAGRAPH:
                out_h.append(f"<p>{_runs_to_xhtml(b.runs, b.text)}</p>")
            elif bt == BlockType.BLOCKQUOTE:
                out_h.append(f"<blockquote><p>{_runs_to_xhtml(b.runs, b.text)}</p></blockquote>")
            elif bt == BlockType.CALLOUT:
                lbl = (b.callout_kind or "note").upper()
                out_h.append(f'<aside class="callout"><span class="callout-title">{_esc(lbl)}:</span>{_esc(b.text)}</aside>')
            elif bt == BlockType.CODE:
                out_h.append(f"<pre><code>{_esc(b.text)}</code></pre>")
            elif bt == BlockType.EQUATION:
                out_h.append(f'<div class="equation">{_esc(b.text)}</div>')
            elif bt == BlockType.TRANSCRIPT_TURN:
                ts = f"[{format_timestamp(b.timestamp_start)}] " if b.timestamp_start is not None else ""
                spk = f"{b.speaker}: " if b.speaker else ""
                out_h.append(
                    f'<p class="transcript-turn"><span class="ts">{_esc(ts)}</span>'
                    f'<span class="speaker">{_esc(spk)}</span>{_esc(b.text)}</p>'
                )
            elif bt == BlockType.TABLE and b.table_data and b.table_data.rows:
                rows = b.table_data.rows
                t_parts = ["<table>"]
                if b.table_data.caption:
                    t_parts.append(f"<caption>{_esc(b.table_data.caption)}</caption>")
                if b.table_data.has_header and rows:
                    t_parts.append("<thead><tr>" + "".join(f"<th>{_esc(c)}</th>" for c in rows[0]) + "</tr></thead>")
                    body_rows = rows[1:]
                else:
                    body_rows = rows
                if body_rows:
                    t_parts.append("<tbody>")
                    for r in body_rows:
                        t_parts.append("<tr>" + "".join(f"<td>{_esc(c)}</td>" for c in r) + "</tr>")
                    t_parts.append("</tbody>")
                t_parts.append("</table>")
                out_h.append("\n".join(t_parts))
            elif bt == BlockType.MEDIA and b.media_asset and b.media_asset.image_path:
                href = _register_img(b.media_asset.image_path)
                if href:
                    alt = _esc(b.media_asset.alt_text or b.media_asset.caption or "Hình ảnh")
                    cap_html = f"<figcaption>{_esc(b.media_asset.caption)}</figcaption>" if b.media_asset.caption else ""
                    out_h.append(f'<figure><img src="{_esc(href)}" alt="{alt}"/>{cap_html}</figure>')
            elif bt == BlockType.DIVIDER:
                out_h.append("<hr/>")
            elif bt == BlockType.CENTER_NOTE:
                out_h.append(f'<p style="text-align:center;font-style:italic;">{_esc(b.text)}</p>')
            elif bt == BlockType.FOOTNOTE:
                fid = _esc(b.footnote_id or "")
                out_h.append(f'<aside epub:type="footnote" class="footnotes"><strong>[{fid}]</strong> {_esc(b.text)}</aside>')
        close_lists()
        return "\n".join(out_h)

    for idx, (ch_title, ch_blocks) in enumerate(chapters, 1):
        fname = f"chapter_{idx:02d}.xhtml"
        xhtml_files[fname] = _wrap_xhtml(ch_title, f'<section epub:type="chapter">\n{_render_blocks(ch_blocks)}\n</section>', lang=lang)
        spine_items.append((f"ch{idx}", fname, ch_title))

    # Chú thích chân trang & Tài liệu tham khảo
    eff_cits = list(citations or [])
    if not eff_cits:
        extra_cits = doc.metadata.extra.get("citations")
        if isinstance(extra_cits, list):
            eff_cits = [str(c).strip() for c in extra_cits if str(c).strip()]

    if doc.footnotes or eff_cits:
        notes_parts: List[str] = []
        if doc.footnotes:
            notes_parts.append("<h1>Chú thích</h1>")
            for fn in doc.footnotes:
                fid = _esc(fn.footnote_id)
                notes_parts.append(f'<aside id="fn-{fid}" epub:type="footnote" class="footnotes"><strong>[{fid}]</strong> {_esc(fn.text)}</aside>')
        if eff_cits:
            notes_parts.append("<h1>Tài liệu tham khảo</h1>")
            for ci, cit in enumerate(eff_cits, 1):
                notes_parts.append(f'<p class="bib-item">[{ci}] {_esc(cit)}</p>')
        xhtml_files["notes.xhtml"] = _wrap_xhtml("Chú thích & Tài liệu tham khảo", "\n".join(notes_parts), lang=lang)
        spine_items.append(("notes", "notes.xhtml", "Chú thích & Tài liệu tham khảo"))

    # EPUB 3 Navigation Document (`nav.xhtml`)
    nav_lis = "\n".join(f'      <li><a href="{_esc(href)}">{_esc(lbl)}</a></li>' for _, href, lbl in spine_items)
    nav_xhtml = _wrap_xhtml(
        "Mục lục",
        f'<nav epub:type="toc" id="toc">\n  <h1>Mục lục</h1>\n  <ol>\n{nav_lis}\n  </ol>\n</nav>',
        lang=lang,
    )

    # EPUB 2 Compatibility NCX (`toc.ncx`)
    ncx_points = "\n".join(
        f'    <navPoint id="np-{i}" playOrder="{i}"><navLabel><text>{_esc(lbl)}</text></navLabel><content src="{_esc(href)}"/></navPoint>'
        for i, (_, href, lbl) in enumerate(spine_items, 1)
    )
    toc_ncx = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">\n'
        f'  <head><meta name="dtb:uid" content="{_esc(book_id)}"/></head>\n'
        f"  <docTitle><text>{_esc(title)}</text></docTitle>\n"
        f"  <navMap>\n{ncx_points}\n  </navMap>\n"
        "</ncx>\n"
    )

    # Package Document (`content.opf`)
    creators_xml = "\n    ".join(f"<dc:creator>{_esc(a)}</dc:creator>" for a in authors)
    manifest_lines = [
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
        '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
        '<item id="css" href="styles.css" media-type="text/css"/>',
    ]
    for sid, href, _ in spine_items:
        manifest_lines.append(f'<item id="{sid}" href="{_esc(href)}" media-type="application/xhtml+xml"/>')
    for mid, href, mtype, _ in media_items:
        manifest_lines.append(f'<item id="{mid}" href="{_esc(href)}" media-type="{_esc(mtype)}"/>')

    spine_refs = "\n    ".join(f'<itemref idref="{sid}"/>' for sid, _, _ in spine_items)
    content_opf = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="pub-id">\n'
        '  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        f'    <dc:identifier id="pub-id">{_esc(book_id)}</dc:identifier>\n'
        f"    <dc:title>{_esc(title)}</dc:title>\n"
        f"    <dc:language>{_esc(lang)}</dc:language>\n"
        f"    {creators_xml}\n"
        f'    <meta property="dcterms:modified">{modified_iso}</meta>\n'
        "  </metadata>\n"
        "  <manifest>\n    " + "\n    ".join(manifest_lines) + "\n  </manifest>\n"
        '  <spine toc="ncx">\n    ' + spine_refs + "\n  </spine>\n"
        "</package>\n"
    )

    container_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">\n'
        "  <rootfiles>\n"
        '    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>\n'
        "  </rootfiles>\n"
        "</container>\n"
    )

    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        # Chuẩn OCF EPUB 3: `mimetype` bắt buộc là mục đầu tiên & không nén!
        mi = zipfile.ZipInfo("mimetype")
        mi.compress_type = zipfile.ZIP_STORED
        zf.writestr(mi, b"application/epub+zip")
        zf.writestr("META-INF/container.xml", container_xml.encode("utf-8"))
        zf.writestr("OEBPS/content.opf", content_opf.encode("utf-8"))
        zf.writestr("OEBPS/nav.xhtml", nav_xhtml.encode("utf-8"))
        zf.writestr("OEBPS/toc.ncx", toc_ncx.encode("utf-8"))
        zf.writestr("OEBPS/styles.css", _EPUB_CSS.encode("utf-8"))
        for fname, content in xhtml_files.items():
            zf.writestr(f"OEBPS/{fname}", content.encode("utf-8"))
        for _, href, _, src_p in media_items:
            zf.write(src_p, arcname=f"OEBPS/{href}")

    return out


def verify_epub(epub_path: Path) -> Dict[str, Any]:
    """Kiểm định tính toàn vẹn chuẩn OCF EPUB 3 (`mimetype`, container, OPF, XHTML well-formedness)."""
    p = Path(epub_path)
    if not p.is_file():
        return {"ok": False, "error": f"Không tồn tại tệp: {p}"}
    try:
        with zipfile.ZipFile(p, "r") as zf:
            infos = zf.infolist()
            if not infos or infos[0].filename != "mimetype":
                return {"ok": False, "error": "Mục đầu tiên của EPUB không phải `mimetype`."}
            if infos[0].compress_type != zipfile.ZIP_STORED:
                return {"ok": False, "error": "Tệp `mimetype` phải lưu không nén (ZIP_STORED)."}
            if zf.read("mimetype").strip() != b"application/epub+zip":
                return {"ok": False, "error": "Nội dung `mimetype` sai chuẩn."}
            names = set(zf.namelist())
            required = {"META-INF/container.xml", "OEBPS/content.opf", "OEBPS/nav.xhtml"}
            missing = sorted(required - names)
            if missing:
                return {"ok": False, "error": f"Thiếu thành phần EPUB bắt buộc: {missing}"}
            for nm in names:
                if nm.endswith((".xml", ".opf", ".xhtml", ".ncx")):
                    ET.fromstring(zf.read(nm))
            chapters = [n for n in names if n.startswith("OEBPS/chapter_") and n.endswith(".xhtml")]
            imgs = [n for n in names if n.startswith("OEBPS/images/")]
            return {
                "ok": True,
                "size_bytes": p.stat().st_size,
                "chapters": len(chapters),
                "media_files": len(imgs),
                "has_nav": "OEBPS/nav.xhtml" in names,
            }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
