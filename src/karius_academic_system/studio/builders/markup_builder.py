"""Markdown, Standalone Print-Ready HTML5 (Native MathML & Inline SVG), and `.srt`/`.vtt` Builders (`markup_builder.py`)."""

from __future__ import annotations

import base64
import html
import mimetypes
import re
import unicodedata
from pathlib import Path
from typing import Any, List, Mapping, Optional, Sequence, Tuple

from karius_academic_system.studio.core.formulas import latex_to_mathml
from karius_academic_system.studio.core.ir import BlockType, CanonicalDocument, DocBlock, format_timestamp

_XML_DECL_RE = re.compile(r"^\s*<\?xml[^>]*\?>\s*", re.IGNORECASE)
_DOCTYPE_RE = re.compile(r"^\s*<!DOCTYPE[^>]*>\s*", re.IGNORECASE)


def _render_runs_md(blk: DocBlock) -> str:
    if not blk.runs:
        return blk.text
    parts: List[str] = []
    for r in blk.runs:
        if r.footnote_ref:
            parts.append(f"[^{r.footnote_ref}]")
            continue
        if r.latex:
            parts.append(f"${r.latex}$")
            continue
        t = r.text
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


def _frontmatter_lines(doc: CanonicalDocument, extra_frontmatter: Optional[Mapping[str, Any]]) -> List[str]:
    lines = ["---", f'title: "{doc.metadata.title.replace(chr(34), chr(39))}"']
    if doc.metadata.subtitle:
        lines.append(f'subtitle: "{doc.metadata.subtitle.replace(chr(34), chr(39))}"')
    if doc.metadata.authors:
        lines.append(f"authors: [{', '.join(doc.metadata.authors)}]")
    if doc.metadata.date:
        lines.append(f'date: "{doc.metadata.date}"')
    lines.extend([f'language: "{doc.metadata.language}"', f'source_type: "{doc.metadata.source_type}"'])
    if doc.metadata.tags:
        lines.append(f"tags: [{', '.join(doc.metadata.tags)}]")
    if extra_frontmatter:
        for fk, fv in extra_frontmatter.items():
            if str(fk).strip() and fv not in (None, ""):
                lines.append(f'{fk}: "{str(fv).replace(chr(34), chr(39))}"')
    lines.extend(["---", ""])
    return lines


def _render_table_md(b: DocBlock) -> List[str]:
    if not (b.table_data and b.table_data.rows):
        return []
    rows = b.table_data.rows
    max_c = max(len(r) for r in rows)
    norm_rows = [r + [""] * (max_c - len(r)) for r in rows]
    out = [
        "| " + " | ".join(c.replace("|", "\\|") for c in norm_rows[0]) + " |",
        "| " + " | ".join(["---"] * max_c) + " |",
        *("| " + " | ".join(c.replace("|", "\\|") for c in r) + " |" for r in norm_rows[1:]),
    ]
    if b.table_data.caption:
        out.append(f"\n*{b.table_data.caption}*")
    out.append("")
    return out


def _render_text_block_md(b: DocBlock) -> Optional[List[str]]:
    bt = b.block_type
    if bt in BlockType.HEADING_TYPES:
        lvl = int(bt.split("_")[1])
        return [f"{'#' * lvl} {b.plain_text().strip()}\n"]
    if bt == BlockType.PARAGRAPH:
        return [f"{_render_runs_md(b)}\n"]
    if bt == BlockType.LIST_ITEM:
        return [f"- {_render_runs_md(b)}"]
    if bt == BlockType.NUMBERED_ITEM:
        return [_render_runs_md(b)]
    if bt == BlockType.BLOCKQUOTE:
        return [f"> {_render_runs_md(b)}\n"]
    if bt == BlockType.CALLOUT:
        tag = (b.callout_kind or "note").upper()
        body = "\n> ".join((b.text or "").splitlines())
        return [f"> [!{tag}]\n> {body}\n"]
    return None


def _render_block_md(b: DocBlock) -> List[str]:
    if rendered := _render_text_block_md(b):
        return rendered
    bt = b.block_type
    if bt == BlockType.CODE:
        return [f"```{b.language or ''}\n{b.text}\n```\n"]
    if bt == BlockType.EQUATION:
        expr = (b.formula_data.latex if b.formula_data and b.formula_data.latex else b.text).strip()
        return [f"$$\n{expr}\n$$\n"]
    if bt == BlockType.DIVIDER:
        return ["---\n"]
    if bt == BlockType.CENTER_NOTE:
        return [f"*{b.text}*\n"]
    if bt == BlockType.TRANSCRIPT_TURN:
        ts = f"[{format_timestamp(b.timestamp_start)}] " if b.timestamp_start is not None else ""
        spk = f"**{b.speaker}:** " if b.speaker else ""
        return [f"{ts}{spk}{b.text}\n"]
    if bt == BlockType.TABLE:
        return _render_table_md(b)
    if bt == BlockType.MEDIA and b.media_asset:
        cap = b.media_asset.caption or b.media_asset.alt_text or b.media_asset.asset_id
        return [f"![{cap}]({b.media_asset.image_path})\n"]
    if bt == BlockType.FOOTNOTE:
        return [f"[^{b.footnote_id or '1'}]: {b.text}\n"]
    return []


def build_markdown(
    doc: CanonicalDocument,
    output_path: Path,
    *,
    include_frontmatter: bool = True,
    extra_frontmatter: Optional[Mapping[str, Any]] = None,
) -> Path:
    """Export `CanonicalDocument` to clean KAS/Obsidian/GitHub Markdown."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    lines: List[str] = _frontmatter_lines(doc, extra_frontmatter) if include_frontmatter else []
    for b in doc.blocks:
        lines.extend(_render_block_md(b))
    if doc.footnotes:
        existing_ids = {b.footnote_id for b in doc.blocks if b.block_type == BlockType.FOOTNOTE and b.footnote_id}
        if extra_fns := [f for f in doc.footnotes if f.footnote_id not in existing_ids]:
            lines.append("\n---\n")
            lines.extend(f"[^{fn.footnote_id}]: {fn.text}" for fn in extra_fns)
    out.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
    return out


def _render_runs_html(blk: DocBlock) -> str:
    if not blk.runs:
        return html.escape(blk.text)
    parts: List[str] = []
    for r in blk.runs:
        if r.footnote_ref:
            ref = html.escape(r.footnote_ref)
            parts.append(f'<sup><a href="#fn-{ref}">[{ref}]</a></sup>')
            continue
        if r.latex:
            parts.append(f'<span class="math-inline">{latex_to_mathml(r.latex)}</span>')
            continue
        t = html.escape(r.text)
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


def _render_equation_html(b: DocBlock) -> str:
    fd = b.formula_data
    expr = (fd.latex if fd and fd.latex else b.text or (fd.raw if fd else "")).strip()
    mathml = (fd.mathml if fd and fd.mathml and "<math" in fd.mathml else latex_to_mathml(expr))
    if 'display="block"' not in mathml:
        mathml = mathml.replace("<math ", '<math display="block" ', 1)
    eq_num = (fd.equation_number if fd else "").strip()
    num_html = f'<span class="eq-num">({html.escape(eq_num.strip("()"))})</span>' if eq_num else ""
    return f'<div class="equation">{mathml}{num_html}</div>'


def _render_media_html(image_path: str, alt: str, caption: str, embed_images: bool) -> str:
    p = Path(image_path)
    if p.suffix.lower() == ".svg" and p.is_file():
        svg_raw = p.read_text(encoding="utf-8", errors="replace")
        svg_clean = _DOCTYPE_RE.sub("", _XML_DECL_RE.sub("", svg_raw)).strip()
        if "<svg" in svg_clean.lower():
            cap_html = f"<figcaption>{html.escape(caption)}</figcaption>" if caption else ""
            return f'<figure class="media media-svg">{svg_clean}{cap_html}</figure>'
    if embed_images and p.is_file():
        mt, _ = mimetypes.guess_type(str(p))
        src_attr = f"data:{mt or 'image/png'};base64,{base64.b64encode(p.read_bytes()).decode('ascii')}"
    else:
        src_attr = html.escape(image_path)
    cap_html = f"<figcaption>{html.escape(caption)}</figcaption>" if caption else ""
    return f'<figure class="media"><img src="{src_attr}" alt="{html.escape(alt)}"/>{cap_html}</figure>'


def _render_table_html(b: DocBlock) -> str:
    if not (b.table_data and b.table_data.rows):
        return ""
    rows_h = "".join(
        "<tr>" + "".join(f"<{'th' if (r_i == 0 and b.table_data.has_header) else 'td'}>{html.escape(c)}</{'th' if (r_i == 0 and b.table_data.has_header) else 'td'}>" for c in row) + "</tr>"
        for r_i, row in enumerate(b.table_data.rows)
    )
    cap = f"<figcaption>{html.escape(b.table_data.caption)}</figcaption>" if b.table_data.caption else ""
    return f"<figure><table>{rows_h}</table>{cap}</figure>"


def _render_structured_block_html(b: DocBlock, embed_images: bool) -> str:
    bt = b.block_type
    if bt == BlockType.EQUATION:
        return _render_equation_html(b)
    if bt == BlockType.TRANSCRIPT_TURN:
        ts = f'<span class="ts">[{format_timestamp(b.timestamp_start)}]</span> ' if b.timestamp_start is not None else ""
        spk = f'<span class="spk">{html.escape(b.speaker)}:</span> ' if b.speaker else ""
        return f'<p class="turn">{ts}{spk}{html.escape(b.text)}</p>'
    if bt == BlockType.TABLE:
        return _render_table_html(b)
    if bt == BlockType.MEDIA and b.media_asset:
        return _render_media_html(b.media_asset.image_path, b.media_asset.alt_text or b.media_asset.caption, b.media_asset.caption, embed_images)
    if bt == BlockType.FOOTNOTE:
        fid = html.escape(b.footnote_id or "1")
        return f'<p class="footnote" id="fn-{fid}"><sup>[{fid}]</sup> {html.escape(b.text)}</p>'
    return ""


def _render_block_html(b: DocBlock, sec_counter: List[int], embed_images: bool) -> str:
    bt = b.block_type
    if bt in BlockType.HEADING_TYPES:
        sec_counter[0] += 1
        lvl = int(bt.split("_")[1])
        return f'<h{lvl} id="sec-{sec_counter[0]}">{html.escape(b.plain_text().strip())}</h{lvl}>'
    if bt == BlockType.PARAGRAPH:
        return f"<p>{_render_runs_html(b)}</p>"
    if bt in {BlockType.LIST_ITEM, BlockType.NUMBERED_ITEM}:
        return f'<div class="list-item">• {_render_runs_html(b)}</div>'
    if bt == BlockType.BLOCKQUOTE:
        return f"<blockquote>{_render_runs_html(b)}</blockquote>"
    if bt == BlockType.CALLOUT:
        kind = html.escape((b.callout_kind or "note").lower())
        return f'<div class="callout callout-{kind}"><strong>{kind.upper()}:</strong> {html.escape(b.text).replace(chr(10), "<br/>")}</div>'
    if bt == BlockType.CODE:
        return f"<pre><code>{html.escape(b.text)}</code></pre>"
    if bt == BlockType.DIVIDER:
        return "<hr/>"
    if bt == BlockType.CENTER_NOTE:
        return f'<p class="center-note">{html.escape(b.text)}</p>'
    return _render_structured_block_html(b, embed_images)


def build_html(
    doc: CanonicalDocument,
    output_path: Path,
    *,
    embed_images: bool = True,
    custom_css: str = "",
) -> Path:
    """Export `CanonicalDocument` to standalone print-ready HTML5 with native MathML (`<math>`) and inline SVG."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    body: List[str] = ['<header class="doc-cover">']
    if doc.metadata.organization:
        body.append(f'<div class="org">{html.escape(doc.metadata.organization)}</div>')
    body.append(f"<h1>{html.escape(doc.metadata.title)}</h1>")
    if doc.metadata.subtitle:
        body.append(f'<p class="subtitle">{html.escape(doc.metadata.subtitle)}</p>')
    if meta_bits := [x for x in (", ".join(doc.metadata.authors), doc.metadata.publisher, doc.metadata.date) if x]:
        body.append(f'<div class="meta">{" · ".join(html.escape(x) for x in meta_bits)}</div>')
    body.append("</header>")

    toc = doc.toc_entries()
    if len(toc) >= 2:
        body.append('<nav class="toc"><h2>Mục lục</h2><ul>')
        body.extend(f'<li class="lvl-{item["level"]}"><a href="#sec-{i}">{html.escape(item["title"])}</a></li>' for i, item in enumerate(toc, 1))
        body.append("</ul></nav>")

    sec_counter = [0]
    body.extend(chunk for b in doc.blocks if (chunk := _render_block_html(b, sec_counter, embed_images)))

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
  .equation {{ display: flex; align-items: center; justify-content: center; gap: 1rem; padding: 0.75rem; background: #fafafa; border: 1px dashed #cbd5e1; margin: 1rem 0; overflow-x: auto; }}
  .equation .eq-num {{ margin-left: auto; color: #475569; font-style: normal; }}
  table {{ width: 100%; border-collapse: collapse; margin: 1rem 0; }}
  th, td {{ border: 1px solid #cbd5e1; padding: 0.45rem 0.65rem; text-align: left; }}
  th {{ background: #0f243e; color: #fff; }}
  tr:nth-child(even) td {{ background: #f8fafc; }}
  figure {{ text-align: center; margin: 1.2rem 0; }}
  figure img, figure svg {{ max-width: 100%; height: auto; border: 1px solid #e2e8f0; }}
  figcaption {{ font-size: 0.9rem; font-style: italic; color: #475569; margin-top: 0.4rem; }}
  .turn .ts {{ color: #0369a1; font-family: monospace; font-weight: bold; }}
  .turn .spk {{ color: #0f243e; font-weight: bold; }}
  .footnote {{ font-size: 0.88rem; color: #475569; border-top: 1px solid #e2e8f0; padding-top: 0.4rem; }}
  @media print {{ body {{ margin: 0; max-width: 100%; }} .toc {{ page-break-after: always; }} }}
  {custom_css}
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
    """Export `.srt` or `.vtt` subtitles from `transcript_segments` or `transcript_turn` blocks."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    segs = list(doc.transcript_segments)
    if not segs:
        from karius_academic_system.studio.core.ir import TranscriptSegment

        segs = [
            TranscriptSegment(
                start_sec=b.timestamp_start or 0.0,
                end_sec=b.timestamp_end or ((b.timestamp_start or 0.0) + 4.0),
                speaker=b.speaker,
                text=b.text,
            )
            for b in doc.blocks
            if b.block_type == BlockType.TRANSCRIPT_TURN
        ]

    is_vtt = fmt.lower().strip(".") == "vtt"
    lines: List[str] = ["WEBVTT", ""] if is_vtt else []
    for idx, seg in enumerate(segs, 1):
        st = format_timestamp(seg.start_sec, srt=not is_vtt, vtt=is_vtt)
        en = format_timestamp(max(seg.end_sec, seg.start_sec + 0.5), srt=not is_vtt, vtt=is_vtt)
        prefix = f"{seg.speaker}: " if seg.speaker else ""
        if not is_vtt:
            lines.append(str(idx))
        lines.extend([f"{st} --> {en}", f"{prefix}{seg.text.strip()}", ""])

    out.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
    return out


def _clean_sub_text(raw: Any) -> str:
    nfc = unicodedata.normalize("NFC", str(raw or ""))
    return re.sub(r"\s*\r?\n\s*", " ", nfc).strip()


def _seg_attr(seg: Any, key: str, default: Any = "") -> Any:
    return seg.get(key, default) if isinstance(seg, Mapping) else getattr(seg, key, default)


def _extract_dual_cue(
    seg: Any, primary_key: str, secondary_key: str
) -> Optional[Tuple[float, float, str, str, str]]:
    primary = _clean_sub_text(_seg_attr(seg, primary_key, ""))
    secondary = _clean_sub_text(_seg_attr(seg, secondary_key, "")) if secondary_key else ""
    if not primary and not secondary:
        return None
    start_sec = max(0.0, float(_seg_attr(seg, "start_sec", 0.0) or 0.0))
    raw_end = float(_seg_attr(seg, "end_sec", 0.0) or 0.0)
    end_sec = raw_end if raw_end > start_sec else (start_sec + 0.5)
    if isinstance(seg, Mapping):
        raw_spk = seg.get("speaker_label") if "speaker_label" in seg else seg.get("speaker", "")
    else:
        raw_spk = getattr(seg, "speaker_label", "") or getattr(seg, "speaker", "")
    spk = _clean_sub_text(raw_spk).strip("[]").strip()
    return start_sec, end_sec, spk, primary, secondary


def _render_dual_subtitles(
    segments: Sequence[Any], *, is_vtt: bool, primary_key: str, secondary_key: str
) -> str:
    lines: List[str] = ["WEBVTT", ""] if is_vtt else []
    cue_idx = 0
    for seg in segments:
        parsed = _extract_dual_cue(seg, primary_key, secondary_key)
        if parsed is None:
            continue
        start_sec, end_sec, spk, primary, secondary = parsed
        cue_idx += 1
        st = format_timestamp(start_sec, srt=not is_vtt, vtt=is_vtt)
        en = format_timestamp(end_sec, srt=not is_vtt, vtt=is_vtt)
        first_line = primary or secondary
        if spk:
            first_line = f"[{spk}] {first_line}"
        cue_lines = [first_line]
        if primary and secondary:
            cue_lines.append(secondary)
        if not is_vtt:
            lines.append(str(cue_idx))
        lines.append(f"{st} --> {en}")
        lines.extend(cue_lines)
        lines.append("")
    if cue_idx == 0:
        return "WEBVTT\n" if is_vtt else ""
    return "\n".join(lines).strip() + "\n"


def build_dual_subtitles_srt(
    segments: Sequence[Any],
    *,
    primary_key: str = "text",
    secondary_key: str = "translated_text",
) -> str:
    """Build NFC-safe bilingual `.srt` subtitles (`HH:MM:SS,mmm`) with graceful single-language fallback."""
    return _render_dual_subtitles(segments, is_vtt=False, primary_key=primary_key, secondary_key=secondary_key)


def build_dual_subtitles_vtt(
    segments: Sequence[Any],
    *,
    primary_key: str = "text",
    secondary_key: str = "translated_text",
) -> str:
    """Build NFC-safe bilingual WebVTT `.vtt` subtitles (`HH:MM:SS.mmm`) with graceful single-language fallback."""
    return _render_dual_subtitles(segments, is_vtt=True, primary_key=primary_key, secondary_key=secondary_key)
