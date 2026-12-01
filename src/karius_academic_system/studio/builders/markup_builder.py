"""Bộ xuất bản Markdown chuẩn KAS/Obsidian, HTML5 độc lập (Print-Ready) và Phụ đề `.srt`/`.vtt` (`markup_builder.py`)."""

from __future__ import annotations

import base64
import html
import mimetypes
from pathlib import Path
from typing import List

from karius_academic_system.studio.core.ir import BlockType, CanonicalDocument, DocBlock, format_timestamp


def _render_runs_md(blk: DocBlock) -> str:
    if not blk.runs:
        return blk.text
    parts: List[str] = []
    for r in blk.runs:
        t = r.text
        if r.footnote_ref:
            parts.append(f"[^{r.footnote_ref}]")
            continue
        if r.code:
            t = f"`{t}`"
        if r.bold and r.italic:
            t = f"***{t}***"
        elif r.bold:
            t = f"**{t}**"
        elif r.italic:
            t = f"*{t}*"
        if r.hyperlink:
            t = f"[{t}]({r.hyperlink})"
        parts.append(t)
    return "".join(parts)


def build_markdown(doc: CanonicalDocument, output_path: Path, *, include_frontmatter: bool = True) -> Path:
    """Xuất `CanonicalDocument` sang Markdown sạch tương thích KAS, Obsidian và GitHub."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    lines: List[str] = []

    if include_frontmatter:
        lines.append("---")
        lines.append(f'title: "{doc.metadata.title.replace(chr(34), chr(39))}"')
        if doc.metadata.subtitle:
            lines.append(f'subtitle: "{doc.metadata.subtitle.replace(chr(34), chr(39))}"')
        if doc.metadata.authors:
            lines.append(f"authors: [{', '.join(doc.metadata.authors)}]")
        if doc.metadata.date:
            lines.append(f'date: "{doc.metadata.date}"')
        lines.append(f'language: "{doc.metadata.language}"')
        lines.append(f'source_type: "{doc.metadata.source_type}"')
        if doc.metadata.tags:
            lines.append(f"tags: [{', '.join(doc.metadata.tags)}]")
        lines.append("---")
        lines.append("")

    for b in doc.blocks:
        bt = b.block_type
        if bt == BlockType.HEADING_1:
            lines.append(f"# {b.plain_text().strip()}\n")
        elif bt == BlockType.HEADING_2:
            lines.append(f"## {b.plain_text().strip()}\n")
        elif bt == BlockType.HEADING_3:
            lines.append(f"### {b.plain_text().strip()}\n")
        elif bt == BlockType.HEADING_4:
            lines.append(f"#### {b.plain_text().strip()}\n")
        elif bt == BlockType.PARAGRAPH:
            lines.append(f"{_render_runs_md(b)}\n")
        elif bt == BlockType.LIST_ITEM:
            lines.append(f"- {_render_runs_md(b)}")
        elif bt == BlockType.NUMBERED_ITEM:
            lines.append(f"{_render_runs_md(b)}")
        elif bt == BlockType.BLOCKQUOTE:
            lines.append(f"> {_render_runs_md(b)}\n")
        elif bt == BlockType.CALLOUT:
            tag = (b.callout_kind or "note").upper()
            body = "\n> ".join((b.text or "").splitlines())
            lines.append(f"> [!{tag}]\n> {body}\n")
        elif bt == BlockType.CODE:
            lines.append(f"```{b.language or ''}\n{b.text}\n```\n")
        elif bt == BlockType.EQUATION:
            lines.append(f"$$\n{b.text}\n$$\n")
        elif bt == BlockType.DIVIDER:
            lines.append("---\n")
        elif bt == BlockType.CENTER_NOTE:
            lines.append(f"*{b.text}*\n")
        elif bt == BlockType.TRANSCRIPT_TURN:
            ts = f"[{format_timestamp(b.timestamp_start)}] " if b.timestamp_start is not None else ""
            spk = f"**{b.speaker}:** " if b.speaker else ""
            lines.append(f"{ts}{spk}{b.text}\n")
        elif bt == BlockType.TABLE and b.table_data and b.table_data.rows:
            rows = b.table_data.rows
            max_c = max(len(r) for r in rows)
            norm_rows = [r + [""] * (max_c - len(r)) for r in rows]
            lines.append("| " + " | ".join(c.replace("|", "\\|") for c in norm_rows[0]) + " |")
            lines.append("| " + " | ".join(["---"] * max_c) + " |")
            for r in norm_rows[1:]:
                lines.append("| " + " | ".join(c.replace("|", "\\|") for c in r) + " |")
            if b.table_data.caption:
                lines.append(f"\n*{b.table_data.caption}*")
            lines.append("")
        elif bt == BlockType.MEDIA and b.media_asset:
            cap = b.media_asset.caption or b.media_asset.alt_text or b.media_asset.asset_id
            lines.append(f"![{cap}]({b.media_asset.image_path})\n")
        elif bt == BlockType.FOOTNOTE:
            fid = b.footnote_id or "1"
            lines.append(f"[^{fid}]: {b.text}\n")

    if doc.footnotes:
        existing_ids = {b.footnote_id for b in doc.blocks if b.block_type == BlockType.FOOTNOTE and b.footnote_id}
        extra_fns = [f for f in doc.footnotes if f.footnote_id not in existing_ids]
        if extra_fns:
            lines.append("\n---\n")
            for fn in extra_fns:
                lines.append(f"[^{fn.footnote_id}]: {fn.text}")

    out.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
    return out


def _render_runs_html(blk: DocBlock) -> str:
    if not blk.runs:
        return html.escape(blk.text)
    parts: List[str] = []
    for r in blk.runs:
        t = html.escape(r.text)
        if r.footnote_ref:
            parts.append(f'<sup><a href="#fn-{html.escape(r.footnote_ref)}">[{html.escape(r.footnote_ref)}]</a></sup>')
            continue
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
            t = f'<a href="{html.escape(r.hyperlink)}">{t}</a>'
        parts.append(t)
    return "".join(parts)


def _img_src_for_html(image_path: str, embed_base64: bool) -> str:
    p = Path(image_path)
    if embed_base64 and p.is_file():
        mt, _ = mimetypes.guess_type(str(p))
        b64 = base64.b64encode(p.read_bytes()).decode("ascii")
        return f"data:{mt or 'image/png'};base64,{b64}"
    return html.escape(image_path)


def build_html(doc: CanonicalDocument, output_path: Path, *, embed_images: bool = True) -> Path:
    """Xuất `CanonicalDocument` sang tệp HTML5 độc lập chuẩn in ấn (`@media print` A4)."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    body: List[str] = []

    authors_str = ", ".join(doc.metadata.authors)
    body.append('<header class="doc-cover">')
    if doc.metadata.organization:
        body.append(f'<div class="org">{html.escape(doc.metadata.organization)}</div>')
    body.append(f"<h1>{html.escape(doc.metadata.title)}</h1>")
    if doc.metadata.subtitle:
        body.append(f'<p class="subtitle">{html.escape(doc.metadata.subtitle)}</p>')
    meta_bits = [x for x in (authors_str, doc.metadata.publisher, doc.metadata.date) if x]
    if meta_bits:
        body.append(f'<div class="meta">{" · ".join(html.escape(x) for x in meta_bits)}</div>')
    body.append("</header>")

    toc = doc.toc_entries()
    if len(toc) >= 2:
        body.append('<nav class="toc"><h2>Mục lục</h2><ul>')
        for i, item in enumerate(toc, 1):
            body.append(f'<li class="lvl-{item["level"]}"><a href="#sec-{i}">{html.escape(item["title"])}</a></li>')
        body.append("</ul></nav>")

    sec_idx = 0
    for b in doc.blocks:
        bt = b.block_type
        if bt in BlockType.HEADING_TYPES:
            sec_idx += 1
            lvl = int(bt.split("_")[1])
            body.append(f'<h{lvl} id="sec-{sec_idx}">{html.escape(b.plain_text().strip())}</h{lvl}>')
        elif bt == BlockType.PARAGRAPH:
            body.append(f"<p>{_render_runs_html(b)}</p>")
        elif bt in {BlockType.LIST_ITEM, BlockType.NUMBERED_ITEM}:
            body.append(f'<div class="list-item">• {_render_runs_html(b)}</div>')
        elif bt == BlockType.BLOCKQUOTE:
            body.append(f"<blockquote>{_render_runs_html(b)}</blockquote>")
        elif bt == BlockType.CALLOUT:
            kind = html.escape((b.callout_kind or "note").lower())
            body.append(f'<div class="callout callout-{kind}"><strong>{kind.upper()}:</strong> {html.escape(b.text).replace(chr(10), "<br/>")}</div>')
        elif bt == BlockType.CODE:
            body.append(f"<pre><code>{html.escape(b.text)}</code></pre>")
        elif bt == BlockType.EQUATION:
            body.append(f'<div class="equation">{html.escape(b.text)}</div>')
        elif bt == BlockType.DIVIDER:
            body.append("<hr/>")
        elif bt == BlockType.CENTER_NOTE:
            body.append(f'<p class="center-note">{html.escape(b.text)}</p>')
        elif bt == BlockType.TRANSCRIPT_TURN:
            ts = f'<span class="ts">[{format_timestamp(b.timestamp_start)}]</span> ' if b.timestamp_start is not None else ""
            spk = f'<span class="spk">{html.escape(b.speaker)}:</span> ' if b.speaker else ""
            body.append(f'<p class="turn">{ts}{spk}{html.escape(b.text)}</p>')
        elif bt == BlockType.TABLE and b.table_data and b.table_data.rows:
            body.append("<figure><table>")
            for r_i, row in enumerate(b.table_data.rows):
                tag = "th" if (r_i == 0 and b.table_data.has_header) else "td"
                body.append("<tr>" + "".join(f"<{tag}>{html.escape(c)}</{tag}>" for c in row) + "</tr>")
            body.append("</table>")
            if b.table_data.caption:
                body.append(f"<figcaption>{html.escape(b.table_data.caption)}</figcaption>")
            body.append("</figure>")
        elif bt == BlockType.MEDIA and b.media_asset:
            src_attr = _img_src_for_html(b.media_asset.image_path, embed_images)
            body.append(f'<figure class="media"><img src="{src_attr}" alt="{html.escape(b.media_asset.alt_text or b.media_asset.caption)}"/>')
            if b.media_asset.caption:
                body.append(f"<figcaption>{html.escape(b.media_asset.caption)}</figcaption>")
            body.append("</figure>")
        elif bt == BlockType.FOOTNOTE:
            fid = html.escape(b.footnote_id or "1")
            body.append(f'<p class="footnote" id="fn-{fid}"><sup>[{fid}]</sup> {html.escape(b.text)}</p>')

    doc_html = f"""<!DOCTYPE html>
<html lang="{html.escape(doc.metadata.language or 'vi')}">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>{html.escape(doc.metadata.title)}</title>
<style>
  body {{ font-family: "Times New Roman", "DejaVu Serif", Georgia, serif; max-width: 820px; margin: 2rem auto; padding: 0 1.5rem; color: #1a1a1a; line-height: 1.65; background: #fff; }}
  .doc-cover {{ text-align: center; border-bottom: 2px solid #0f243e; padding-bottom: 1.5rem; margin-bottom: 2rem; }}
  .doc-cover h1 {{ color: #0f243e; margin: 0.4rem 0; font-size: 2rem; }}
  .subtitle {{ color: #17365d; font-style: italic; }}
  .meta {{ color: #555; font-size: 0.95rem; }}
  .toc {{ background: #f8fafc; border: 1px solid #e2e8f0; padding: 1rem 1.4rem; border-radius: 8px; margin-bottom: 2rem; }}
  .toc ul {{ list-style: none; padding-left: 0; }}
  .toc li.lvl-2 {{ padding-left: 1.2rem; }}
  .toc li.lvl-3 {{ padding-left: 2.4rem; font-style: italic; }}
  h1, h2, h3, h4 {{ color: #0f243e; margin-top: 1.5rem; }}
  p {{ text-align: justify; }}
  blockquote {{ border-left: 4px solid #17365d; margin: 1rem 0; padding: 0.4rem 1rem; color: #334155; font-style: italic; background: #f8fafc; }}
  .callout {{ border-left: 4px solid #0284c7; background: #f0f9ff; padding: 0.75rem 1rem; margin: 1rem 0; border-radius: 0 6px 6px 0; }}
  .callout-warning, .callout-caution {{ border-left-color: #d97706; background: #fffbeb; }}
  .callout-tip {{ border-left-color: #059669; background: #ecfdf5; }}
  pre {{ background: #f4f6f8; border: 1px solid #e2e8f0; padding: 0.9rem; overflow-x: auto; border-radius: 6px; font-family: "DejaVu Sans Mono", Consolas, monospace; font-size: 0.9rem; }}
  .equation {{ text-align: center; font-style: italic; padding: 0.7rem; background: #fafafa; border: 1px dashed #cbd5e1; margin: 1rem 0; }}
  table {{ width: 100%; border-collapse: collapse; margin: 1rem 0; }}
  th, td {{ border: 1px solid #cbd5e1; padding: 0.45rem 0.65rem; text-align: left; }}
  th {{ background: #0f243e; color: #fff; }}
  tr:nth-child(even) td {{ background: #f8fafc; }}
  figure {{ text-align: center; margin: 1.2rem 0; }}
  figure img {{ max-width: 100%; height: auto; border: 1px solid #e2e8f0; }}
  figcaption {{ font-size: 0.9rem; font-style: italic; color: #475569; margin-top: 0.4rem; }}
  .turn .ts {{ color: #0369a1; font-family: monospace; font-weight: bold; }}
  .turn .spk {{ color: #0f243e; font-weight: bold; }}
  .footnote {{ font-size: 0.88rem; color: #475569; border-top: 1px solid #e2e8f0; padding-top: 0.4rem; }}
  @media print {{ body {{ margin: 0; max-width: 100%; }} .toc {{ page-break-after: always; }} }}
</style>
</head>
<body>
{"".join(body)}
</body>
</html>
"""
    out.write_text(doc_html, encoding="utf-8")
    return out


def build_subtitles(doc: CanonicalDocument, output_path: Path, *, fmt: str = "srt") -> Path:
    """Xuất phụ đề `.srt` hoặc `.vtt` từ `transcript_segments` (hoặc khối `transcript_turn`)."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    segs = list(doc.transcript_segments)
    if not segs:
        from karius_academic_system.studio.core.ir import TranscriptSegment

        for b in doc.blocks:
            if b.block_type == BlockType.TRANSCRIPT_TURN:
                segs.append(
                    TranscriptSegment(
                        start_sec=b.timestamp_start or 0.0,
                        end_sec=b.timestamp_end or ((b.timestamp_start or 0.0) + 4.0),
                        speaker=b.speaker,
                        text=b.text,
                    )
                )

    is_vtt = fmt.lower().strip(".") == "vtt"
    lines: List[str] = ["WEBVTT", ""] if is_vtt else []
    for idx, seg in enumerate(segs, 1):
        st = format_timestamp(seg.start_sec, srt=not is_vtt, vtt=is_vtt)
        en = format_timestamp(max(seg.end_sec, seg.start_sec + 0.5), srt=not is_vtt, vtt=is_vtt)
        prefix = f"{seg.speaker}: " if seg.speaker else ""
        if not is_vtt:
            lines.append(str(idx))
        lines.append(f"{st} --> {en}")
        lines.append(f"{prefix}{seg.text.strip()}")
        lines.append("")

    out.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
    return out
