"""Pure-Python OpenDocument Text (.odt) Builder & Verifier (`odt_builder.py`).

Generates standards-compliant OpenDocument 1.3 `.odt` packages using 100% Python stdlib:
- Uncompressed `mimetype` (`ZIP_STORED`) as the first archive entry (`application/vnd.oasis.opendocument.text`).
- `META-INF/manifest.xml`, `meta.xml`, `styles.xml`, and `content.xml`.
- Strict Unicode NFC normalization (never global NFKC) preserving scientific symbols and Vietnamese diacritics.
"""

from __future__ import annotations

import html
import re
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from karius_academic_system.studio.core.formulas import latex_to_unicode_pretty
from karius_academic_system.studio.core.ir import (
    BlockType,
    CanonicalDocument,
    DocBlock,
    InlineRun,
    format_timestamp,
)

ODT_MIMETYPE = "application/vnd.oasis.opendocument.text"
_ILLEGAL_XML_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffe\uffff]+")

_MANIFEST_XML = """<?xml version="1.0" encoding="UTF-8"?>
<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.3">
  <manifest:file-entry manifest:full-path="/" manifest:version="1.3" manifest:media-type="application/vnd.oasis.opendocument.text"/>
  <manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>
  <manifest:file-entry manifest:full-path="styles.xml" manifest:media-type="text/xml"/>
  <manifest:file-entry manifest:full-path="meta.xml" manifest:media-type="text/xml"/>
</manifest:manifest>
"""

_STYLES_XML = """<?xml version="1.0" encoding="UTF-8"?>
<office:document-styles
  xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
  xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0"
  xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0"
  office:version="1.3">
  <office:styles>
    <style:style style:name="Standard" style:family="paragraph" style:class="text">
      <style:paragraph-properties fo:margin-bottom="0.21cm" fo:line-height="135%"/>
      <style:text-properties fo:font-family="Times New Roman" fo:font-size="12pt" fo:color="#1a1a1a"/>
    </style:style>
    <style:style style:name="Title" style:family="paragraph" style:parent-style-name="Standard">
      <style:paragraph-properties fo:text-align="center" fo:margin-top="0.4cm" fo:margin-bottom="0.3cm"/>
      <style:text-properties fo:font-size="18pt" fo:font-weight="bold" fo:color="#0f243e"/>
    </style:style>
    <style:style style:name="Heading_20_1" style:family="paragraph" style:parent-style-name="Standard">
      <style:paragraph-properties fo:margin-top="0.45cm" fo:margin-bottom="0.2cm" fo:keep-with-next="always"/>
      <style:text-properties fo:font-size="15pt" fo:font-weight="bold" fo:color="#0f243e"/>
    </style:style>
    <style:style style:name="Heading_20_2" style:family="paragraph" style:parent-style-name="Standard">
      <style:paragraph-properties fo:margin-top="0.35cm" fo:margin-bottom="0.18cm" fo:keep-with-next="always"/>
      <style:text-properties fo:font-size="13pt" fo:font-weight="bold" fo:color="#17365d"/>
    </style:style>
    <style:style style:name="Heading_20_3" style:family="paragraph" style:parent-style-name="Standard">
      <style:paragraph-properties fo:margin-top="0.28cm" fo:margin-bottom="0.14cm" fo:keep-with-next="always"/>
      <style:text-properties fo:font-size="12pt" fo:font-weight="bold" fo:color="#1f497d"/>
    </style:style>
    <style:style style:name="Heading_20_4" style:family="paragraph" style:parent-style-name="Standard">
      <style:paragraph-properties fo:margin-top="0.24cm" fo:margin-bottom="0.12cm" fo:keep-with-next="always"/>
      <style:text-properties fo:font-size="11.5pt" fo:font-weight="bold" fo:font-style="italic" fo:color="#334155"/>
    </style:style>
    <style:style style:name="Quote" style:family="paragraph" style:parent-style-name="Standard">
      <style:paragraph-properties fo:margin-left="1.0cm" fo:margin-right="0.5cm" fo:background-color="#f8fafc"/>
      <style:text-properties fo:font-style="italic" fo:color="#334155"/>
    </style:style>
    <style:style style:name="Code_20_Block" style:family="paragraph" style:parent-style-name="Standard">
      <style:paragraph-properties fo:margin-left="0.5cm" fo:background-color="#f1f5f9"/>
      <style:text-properties fo:font-family="Courier New" fo:font-size="10pt" fo:color="#1e293b"/>
    </style:style>
    <style:style style:name="Equation" style:family="paragraph" style:parent-style-name="Standard">
      <style:paragraph-properties fo:text-align="center" fo:margin-top="0.2cm" fo:margin-bottom="0.2cm"/>
      <style:text-properties fo:font-style="italic" fo:font-size="12pt" fo:color="#0f243e"/>
    </style:style>
    <style:style style:name="BoldSpan" style:family="text">
      <style:text-properties fo:font-weight="bold"/>
    </style:style>
    <style:style style:name="ItalicSpan" style:family="text">
      <style:text-properties fo:font-style="italic"/>
    </style:style>
    <style:style style:name="CodeSpan" style:family="text">
      <style:text-properties fo:font-family="Courier New" fo:font-size="10pt"/>
    </style:style>
  </office:styles>
</office:document-styles>
"""


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", str(text or ""))


def _xml_esc(text: str) -> str:
    cleaned = _ILLEGAL_XML_RE.sub("", _nfc(text))
    return html.escape(cleaned, quote=True)


def _render_runs_odt(runs: Sequence[InlineRun], fallback_text: str, fn_map: Dict[str, str]) -> str:
    if not runs:
        return _xml_esc(fallback_text)
    parts: List[str] = []
    for run in runs:
        if run.footnote_ref:
            fid = _xml_esc(run.footnote_ref)
            body = _xml_esc(fn_map.get(run.footnote_ref, ""))
            parts.append(
                f'<text:note text:id="ftn_{fid}" text:note-class="footnote">'
                f"<text:note-citation>{fid}</text:note-citation>"
                f'<text:note-body><text:p text:style-name="Standard">{body}</text:p></text:note-body>'
                "</text:note>"
            )
            continue
        if run.latex:
            pretty = latex_to_unicode_pretty(run.latex) or run.latex
            parts.append(f'<text:span text:style-name="ItalicSpan">{_xml_esc(pretty)}</text:span>')
            continue
        escaped = _xml_esc(run.text)
        if run.code:
            parts.append(f'<text:span text:style-name="CodeSpan">{escaped}</text:span>')
        elif run.bold:
            parts.append(f'<text:span text:style-name="BoldSpan">{escaped}</text:span>')
        elif run.italic:
            parts.append(f'<text:span text:style-name="ItalicSpan">{escaped}</text:span>')
        else:
            parts.append(escaped)
    return "".join(parts)


def _render_table_odt(blk: DocBlock, idx: int) -> str:
    if not (blk.table_data and blk.table_data.rows):
        return ""
    rows = blk.table_data.rows
    ncols = max((len(r) for r in rows), default=0)
    if ncols <= 0:
        return ""
    tname = _xml_esc(blk.table_data.caption or f"Table_{idx}")
    cols = f'<table:table-column table:number-columns-repeated="{ncols}"/>'
    xml_rows: List[str] = []
    for row in rows:
        padded = list(row) + [""] * (ncols - len(row))
        cells = "".join(
            f'<table:table-cell office:value-type="string"><text:p text:style-name="Standard">{_xml_esc(c)}</text:p></table:table-cell>'
            for c in padded
        )
        xml_rows.append(f"<table:table-row>{cells}</table:table-row>")
    cap_xml = (
        f'<text:p text:style-name="Quote">{_xml_esc(blk.table_data.caption)}</text:p>'
        if blk.table_data.caption
        else ""
    )
    return f'<table:table table:name="{tname}">{cols}{"".join(xml_rows)}</table:table>{cap_xml}'


def _render_rich_block_odt(blk: DocBlock, tbl_counter: List[int]) -> Optional[str]:
    bt = blk.block_type
    if bt == BlockType.CODE:
        return "".join(f'<text:p text:style-name="Code_20_Block">{_xml_esc(ln)}</text:p>' for ln in (blk.text or "").splitlines() or [""])
    if bt == BlockType.EQUATION:
        expr = (blk.formula_data.latex if blk.formula_data and blk.formula_data.latex else blk.text).strip()
        pretty = latex_to_unicode_pretty(expr) or expr
        return f'<text:p text:style-name="Equation">{_xml_esc(pretty)}</text:p>'
    if bt == BlockType.TABLE:
        tbl_counter[0] += 1
        return _render_table_odt(blk, tbl_counter[0])
    if bt == BlockType.TRANSCRIPT_TURN:
        ts = f"[{format_timestamp(blk.timestamp_start)}] " if blk.timestamp_start is not None else ""
        spk = f"{blk.speaker}: " if blk.speaker else ""
        return f'<text:p text:style-name="Standard"><text:span text:style-name="BoldSpan">{_xml_esc(ts + spk)}</text:span>{_xml_esc(blk.text)}</text:p>'
    if bt == BlockType.MEDIA and blk.media_asset:
        cap = blk.media_asset.caption or blk.media_asset.alt_text or blk.media_asset.asset_id
        return f'<text:p text:style-name="Quote">[Figure: {_xml_esc(cap)}]</text:p>'
    if bt == BlockType.DIVIDER:
        return '<text:p text:style-name="Standard">---</text:p>'
    if bt == BlockType.FOOTNOTE:
        return f'<text:p text:style-name="Quote">[{_xml_esc(blk.footnote_id or "1")}] {_xml_esc(blk.text)}</text:p>'
    return None


def _render_block_odt(blk: DocBlock, fn_map: Dict[str, str], tbl_counter: List[int]) -> str:
    bt = blk.block_type
    if bt in BlockType.HEADING_TYPES:
        lvl = min(4, max(1, int(bt.split("_")[1])))
        return f'<text:h text:style-name="Heading_20_{lvl}" text:outline-level="{lvl}">{_xml_esc(blk.plain_text().strip())}</text:h>'
    if bt == BlockType.PARAGRAPH:
        return f'<text:p text:style-name="Standard">{_render_runs_odt(blk.runs, blk.text, fn_map)}</text:p>'
    if bt in {BlockType.LIST_ITEM, BlockType.NUMBERED_ITEM}:
        return f'<text:list><text:list-item><text:p text:style-name="Standard">{_render_runs_odt(blk.runs, blk.text, fn_map)}</text:p></text:list-item></text:list>'
    if bt == BlockType.BLOCKQUOTE:
        return f'<text:p text:style-name="Quote">{_render_runs_odt(blk.runs, blk.text, fn_map)}</text:p>'
    if bt == BlockType.CALLOUT:
        lbl = _xml_esc((blk.callout_kind or "note").upper())
        return f'<text:p text:style-name="Quote"><text:span text:style-name="BoldSpan">{lbl}: </text:span>{_xml_esc(blk.text)}</text:p>'
    if (rich := _render_rich_block_odt(blk, tbl_counter)) is not None:
        return rich
    return f'<text:p text:style-name="Standard">{_xml_esc(blk.plain_text())}</text:p>' if blk.plain_text().strip() else ""


def _build_meta_xml(doc: CanonicalDocument) -> str:
    title = _xml_esc(doc.metadata.title or "KAS Document")
    creator = _xml_esc(", ".join(doc.metadata.authors) if doc.metadata.authors else "KAS Digitizer Studio")
    lang = _xml_esc(doc.metadata.language or "vi")
    created = _xml_esc(doc.metadata.created_at or datetime.now(UTC).isoformat())
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<office:document-meta'
        ' xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"'
        ' xmlns:dc="http://purl.org/dc/elements/1.1/"'
        ' xmlns:meta="urn:oasis:names:tc:opendocument:xmlns:meta:1.0"'
        ' office:version="1.3">\n'
        "  <office:meta>\n"
        f"    <dc:title>{title}</dc:title>\n"
        f"    <dc:creator>{creator}</dc:creator>\n"
        f"    <dc:language>{lang}</dc:language>\n"
        f"    <meta:creation-date>{created}</meta:creation-date>\n"
        "    <meta:generator>KAS Digitizer Studio ODT Builder</meta:generator>\n"
        "  </office:meta>\n"
        "</office:document-meta>\n"
    )


def _build_content_xml(doc: CanonicalDocument, citations: Optional[Sequence[str]]) -> str:
    fn_map = {fn.footnote_id: fn.text for fn in doc.footnotes if fn.footnote_id}
    parts: List[str] = []
    if doc.metadata.title:
        parts.append(f'<text:p text:style-name="Title">{_xml_esc(doc.metadata.title)}</text:p>')
    if doc.metadata.authors:
        parts.append(f'<text:p text:style-name="Quote">{_xml_esc(", ".join(doc.metadata.authors))}</text:p>')
    tbl_counter = [0]
    parts.extend(chunk for blk in doc.blocks if (chunk := _render_block_odt(blk, fn_map, tbl_counter)))
    eff_cits = list(citations or [])
    if not eff_cits and isinstance(extra_c := doc.metadata.extra.get("citations"), list):
        eff_cits = [str(c).strip() for c in extra_c if str(c).strip()]
    if eff_cits:
        parts.append('<text:h text:style-name="Heading_20_1" text:outline-level="1">References</text:h>')
        parts.extend(
            f'<text:p text:style-name="Standard">[{idx}] {_xml_esc(cit)}</text:p>'
            for idx, cit in enumerate(eff_cits, 1)
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<office:document-content'
        ' xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"'
        ' xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"'
        ' xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0"'
        ' xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0"'
        ' office:version="1.3">\n'
        "  <office:body>\n"
        "    <office:text>\n"
        f"      {''.join(parts)}\n"
        "    </office:text>\n"
        "  </office:body>\n"
        "</office:document-content>\n"
    )


def build_odt(
    doc: CanonicalDocument,
    output_path: Path,
    *,
    citations: Optional[Sequence[str]] = None,
) -> Path:
    """Build a valid OpenDocument Text (`.odt`) package from `CanonicalDocument`."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    content_xml = _nfc(_build_content_xml(doc, citations))
    meta_xml = _nfc(_build_meta_xml(doc))
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("mimetype", ODT_MIMETYPE.encode("ascii"), compress_type=zipfile.ZIP_STORED)
        zf.writestr("META-INF/manifest.xml", _MANIFEST_XML.encode("utf-8"))
        zf.writestr("styles.xml", _STYLES_XML.encode("utf-8"))
        zf.writestr("meta.xml", meta_xml.encode("utf-8"))
        zf.writestr("content.xml", content_xml.encode("utf-8"))
    return out


def verify_odt(odt_path: Path) -> Dict[str, Any]:
    """Verify `.odt` ZIP structure, uncompressed first-entry mimetype, XML well-formedness, and NFC safety."""
    p = Path(odt_path)
    if not p.is_file():
        return {"ok": False, "error": f"File does not exist: {p}"}
    size = p.stat().st_size
    if size == 0:
        return {"ok": False, "size_bytes": 0, "error": "Empty ODT archive."}
    errors: List[str] = []
    try:
        with zipfile.ZipFile(p, "r") as zf:
            infos = zf.infolist()
            names = [i.filename for i in infos]
            if not infos or infos[0].filename != "mimetype":
                errors.append("First ZIP entry must be 'mimetype'.")
            else:
                if infos[0].compress_type != zipfile.ZIP_STORED:
                    errors.append("'mimetype' entry must be stored uncompressed (ZIP_STORED).")
                mt = zf.read("mimetype").decode("ascii", errors="replace").strip()
                if mt != ODT_MIMETYPE:
                    errors.append(f"Unexpected ODT mimetype: {mt!r}")
            for req in ("META-INF/manifest.xml", "content.xml", "styles.xml"):
                if req not in names:
                    errors.append(f"Missing required ODT entry: {req}")
                    continue
                raw_txt = zf.read(req).decode("utf-8")
                ET.fromstring(raw_txt.encode("utf-8"))
                if req == "content.xml" and not unicodedata.is_normalized("NFC", raw_txt):
                    errors.append("content.xml is not Unicode NFC normalized.")
    except (zipfile.BadZipFile, ET.ParseError, UnicodeDecodeError) as exc:
        return {"ok": False, "size_bytes": size, "error": f"Invalid ODT archive: {exc}"}
    res: Dict[str, Any] = {"ok": not errors, "size_bytes": size, "mimetype": ODT_MIMETYPE, "errors": errors}
    return res if not errors else {**res, "error": "; ".join(errors)}


__all__ = ["ODT_MIMETYPE", "build_odt", "verify_odt"]
