"""Pure-Python Data, Bibliography, Archival PDF/A, ODT & SVG Builders (`data_biblio_builder.py`, L3).

100% stdlib, NFC-safe (never global NFKC), zero AGPL/GPL dependencies:
- `build_xlsx`: OOXML `.xlsx` workbook (Summary sheet + one worksheet per `TableData` block).
- `build_csv` / `build_tsv`: UTF-8 with BOM (`utf-8-sig`) + CSV formula-injection guard.
- `build_bibtex` / `build_ris` / `build_csl_json`: academic bibliography exporters with document fallback.
- `build_pdf_a`: PDF/A-2b/1b archival exporter with XMP `pdfaid:part` / `pdfaid:conformance` & OutputIntent.
- `build_odt`: OpenDocument Text `.odt` exporter (delegates to `kas-plugin-publishers` with stdlib fallback).
- `build_svg`: Accessible SVG visual summary card (`viewBox`, `<title>`, `role="img"`, NFC).
- `build_subtitles_for_document`: `.srt` / `.vtt` exporter with sequential fallback when transcript segments are absent.
"""

from __future__ import annotations

import csv
import hashlib
import html
import importlib
import io
import json
import math
import re
import unicodedata
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from karius_academic_system.studio.builders.markup_builder import build_subtitles
from karius_academic_system.studio.builders.pdf_builder import build_pdf
from karius_academic_system.studio.core.formulas import latex_to_unicode_pretty
from karius_academic_system.studio.core.ir import BlockType, CanonicalDocument, TranscriptSegment

ODT_MIMETYPE = "application/vnd.oasis.opendocument.text"
_ILLEGAL_XML_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffe\uffff]+")
_BAD_SHEET_CHARS_RE = re.compile(r"[\[\]:*?/\\]")
_YEAR_RE = re.compile(r"\b(1[89]\d{2}|20\d{2})\b")
_DOI_RE = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)\b")

_XLSX_ROOT_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
    'Target="xl/workbook.xml"/></Relationships>'
)
_XLSX_STYLES_XML = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
    '<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
    '<fills count="1"><fill><patternFill patternType="none"/></fill></fills>'
    '<borders count="1"><border/></borders>'
    '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
    '<cellXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/></cellXfs>'
    "</styleSheet>"
)


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", str(text or ""))


def _xml_esc(text: str) -> str:
    return html.escape(_ILLEGAL_XML_RE.sub("", _nfc(text)), quote=True)


_STRICT_NUMBER_RE = re.compile(r"^-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?$")
_SIGNED_STRICT_NUMBER_RE = re.compile(r"^[+-]?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?$")


def _is_strict_ooxml_number(val: str) -> bool:
    s = val.strip()
    if not _STRICT_NUMBER_RE.fullmatch(s):
        return False
    try:
        return math.isfinite(float(s))
    except ValueError:
        return False


def _is_plain_number(val: str) -> bool:
    s = val.strip()
    if not _SIGNED_STRICT_NUMBER_RE.fullmatch(s):
        return False
    try:
        return math.isfinite(float(s))
    except ValueError:
        return False


def _csv_safe_cell(val: str, *, escape_formulas: bool = True) -> str:
    s = _nfc(val)
    if not escape_formulas or not s:
        return s
    if s[0] in ("=", "@", "\t", "\r", "\n"):
        return f"'{s}"
    stripped = s.lstrip()
    if stripped and (stripped[0] in ("=", "@") or (stripped[0] in ("+", "-") and not _is_plain_number(stripped))):
        return f"'{s}"
    return s


def _col_letter(col_idx: int) -> str:
    letters: List[str] = []
    n = col_idx
    while n > 0:
        n, rem = divmod(n - 1, 26)
        letters.append(chr(65 + rem))
    return "".join(reversed(letters))


def _sanitize_sheet_name(raw: str, used: set[str], fallback: str) -> str:
    cleaned = _BAD_SHEET_CHARS_RE.sub("_", _ILLEGAL_XML_RE.sub("", _nfc(raw)).strip()).strip("'")[:31] or fallback
    cand, idx = cleaned, 2
    while cand.lower() in used:
        suffix = f"_{idx}"
        cand, idx = f"{cleaned[: 31 - len(suffix)]}{suffix}", idx + 1
    used.add(cand.lower())
    return cand


def _sheet_xml(rows: Sequence[Sequence[str]]) -> str:
    row_chunks: List[str] = []
    for r_idx, row in enumerate(rows, 1):
        cells: List[str] = []
        for c_idx, raw_val in enumerate(row, 1):
            ref, text = f"{_col_letter(c_idx)}{r_idx}", _nfc(raw_val)
            st = text.strip()
            if _is_strict_ooxml_number(st):
                cells.append(f'<c r="{ref}" t="n"><v>{st}</v></c>')
            else:
                cells.append(f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{_xml_esc(text)}</t></is></c>')
        row_chunks.append(f'<row r="{r_idx}">{"".join(cells)}</row>')
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(row_chunks)}</sheetData></worksheet>'
    )


def build_xlsx(doc: CanonicalDocument, out_path: Path) -> Path:
    """Export `CanonicalDocument` metadata, headings, and all `TableData` blocks into an OOXML `.xlsx` workbook."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    used_names: set[str] = set()
    summary_rows: List[List[str]] = [
        ["Field", "Value"], ["Title", _nfc(doc.metadata.title)], ["Subtitle", _nfc(doc.metadata.subtitle)],
        ["Authors", _nfc(", ".join(doc.metadata.authors))], ["Date", _nfc(doc.metadata.date)],
        ["Language", _nfc(doc.metadata.language)], ["Source Type", _nfc(doc.metadata.source_type)],
        ["Word Count", str(doc.word_count())], ["Block Count", str(len(doc.blocks))], ["", ""],
        ["Heading Level", "Section Heading"],
        *([f"H{e['level']}", _nfc(str(e["title"]))] for e in doc.toc_entries()),
    ]
    sheets: List[Tuple[str, List[List[str]]]] = [(_sanitize_sheet_name("Summary", used_names, "Summary"), summary_rows)]
    tbl_idx = 0
    for blk in doc.blocks:
        if blk.block_type == BlockType.TABLE and blk.table_data and blk.table_data.rows:
            tbl_idx += 1
            sname = _sanitize_sheet_name(blk.table_data.caption or blk.table_data.table_id or f"Table_{tbl_idx}", used_names, f"Table_{tbl_idx}")
            sheets.append((sname, [[_nfc(c) for c in r] for r in blk.table_data.rows]))

    overrides = "".join(
        f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        for i in range(1, len(sheets) + 1)
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        f"{overrides}</Types>"
    )
    wb_sheets = "".join(f'<sheet name="{_xml_esc(name)}" sheetId="{i}" r:id="rId{i}"/>' for i, (name, _) in enumerate(sheets, 1))
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        f'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>{wb_sheets}</sheets></workbook>'
    )
    wb_rels_items = "".join(
        f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>'
        for i in range(1, len(sheets) + 1)
    )
    wb_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'{wb_rels_items}<Relationship Id="rId{len(sheets) + 1}" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>'
    )
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types.encode("utf-8"))
        zf.writestr("_rels/.rels", _XLSX_ROOT_RELS.encode("utf-8"))
        zf.writestr("xl/workbook.xml", workbook_xml.encode("utf-8"))
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels.encode("utf-8"))
        zf.writestr("xl/styles.xml", _XLSX_STYLES_XML.encode("utf-8"))
        for i, (_, rows) in enumerate(sheets, 1):
            zf.writestr(f"xl/worksheets/sheet{i}.xml", _sheet_xml(rows).encode("utf-8"))
    return out


def build_csv(doc: CanonicalDocument, out_path: Path, *, delimiter: str = ",", escape_formulas: bool = True) -> Path:
    """Export `CanonicalDocument` tables (or structured blocks fallback) to UTF-8 BOM CSV/TSV."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    tables = [b.table_data for b in doc.blocks if b.block_type == BlockType.TABLE and b.table_data and b.table_data.rows]
    rows: List[List[str]] = []
    if len(tables) == 1:
        rows.extend([list(r) for r in tables[0].rows])
    elif len(tables) > 1:
        for idx, td in enumerate(tables, 1):
            if idx > 1:
                rows.append([])
            rows.append([f"# Table {idx}: {td.caption or td.table_id}"])
            rows.extend([list(r) for r in td.rows])
    else:
        rows.append(["Block Index", "Block Type", "Page", "Content"])
        rows.extend([str(i), b.block_type, str(b.source_page_start), b.plain_text()] for i, b in enumerate(doc.blocks, 1))
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=delimiter, lineterminator="\n")
    for row in rows:
        writer.writerow([_csv_safe_cell(cell, escape_formulas=escape_formulas) for cell in row])
    out.write_bytes(b"\xef\xbb\xbf" + _nfc(buf.getvalue()).encode("utf-8"))
    return out


def build_tsv(doc: CanonicalDocument, out_path: Path, *, escape_formulas: bool = True) -> Path:
    """Export `CanonicalDocument` to UTF-8 BOM tab-separated `.tsv`."""
    return build_csv(doc, out_path, delimiter="\t", escape_formulas=escape_formulas)


def _sanitize_cite_key(raw: str, idx: int) -> str:
    return re.sub(r"[^A-Za-z0-9_:-]+", "", _nfc(raw)) or f"kas_ref_{idx:02d}"


def _parse_author_list(raw_authors: Any) -> List[str]:
    if isinstance(raw_authors, list):
        return [_nfc(str(a)).strip() for a in raw_authors if str(a).strip()]
    text = _nfc(str(raw_authors or "")).strip()
    return [p.strip() for p in re.split(r"\s+and\s+|;\s*", text) if p.strip()] if text else []


def _citation_string_to_record(raw: str, idx: int) -> Dict[str, Any]:
    clean = _nfc(raw).strip()
    year_m, doi_m = _YEAR_RE.search(clean), _DOI_RE.search(clean)
    year, doi = (year_m.group(1) if year_m else ""), (doi_m.group(1) if doi_m else "")
    authors: List[str] = []
    title = clean
    if year_m and year_m.start() > 2:
        prefix = clean[: year_m.start()].strip(" ()[].,;:-")
        if prefix and len(prefix) <= 120:
            authors = _parse_author_list(prefix)
        if rest := clean[year_m.end() :].strip(" ()[].,;:-"):
            title = rest.split(".", 1)[0].strip() or rest
    return {
        "cite_key": _sanitize_cite_key(f"{(authors[0].split()[-1] if authors else 'ref')}{year or idx}", idx),
        "entry_type": "article" if doi else "misc",
        "title": title[:240] or f"Reference {idx}",
        "authors": authors, "year": year, "venue": "", "doi": doi,
    }


def _extract_bib_records(doc: CanonicalDocument, citations: Optional[Sequence[str]] = None) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    if isinstance(parsed_extra := doc.metadata.extra.get("citations_parsed"), list):
        for idx, item in enumerate(parsed_extra, 1):
            if not isinstance(item, dict):
                continue
            records.append({
                "cite_key": _sanitize_cite_key(str(item.get("cite_key") or item.get("id") or ""), idx),
                "entry_type": str(item.get("entry_type") or "article").lower(),
                "title": _nfc(str(item.get("title") or f"Reference {idx}")),
                "authors": _parse_author_list(item.get("authors") or item.get("author")),
                "year": str(item.get("year") or "").strip(),
                "venue": _nfc(str(item.get("journal") or item.get("booktitle") or item.get("publisher") or item.get("venue") or "")),
                "doi": str(item.get("doi") or "").strip(),
            })
    if not records:
        raw_cits = list(citations or [])
        if not raw_cits and isinstance(extra_c := doc.metadata.extra.get("citations"), list):
            raw_cits = [str(c).strip() for c in extra_c if str(c).strip()]
        records.extend(_citation_string_to_record(raw, idx) for idx, raw in enumerate(raw_cits, 1) if raw.strip())
    if not records:
        yr_m = _YEAR_RE.search(doc.metadata.date or doc.metadata.created_at or "")
        records.append({
            "cite_key": _sanitize_cite_key(doc.doc_id, 1), "entry_type": "misc",
            "title": _nfc(doc.metadata.title or "KAS Document"), "authors": _parse_author_list(doc.metadata.authors),
            "year": yr_m.group(1) if yr_m else str(datetime.now(UTC).year),
            "venue": _nfc(doc.metadata.publisher or doc.metadata.organization or ""),
            "doi": str(doc.metadata.extra.get("doi") or ""),
        })
    return records


def _bib_escape(val: str) -> str:
    return _nfc(val).replace("{", r"\{").replace("}", r"\}")


def build_bibtex(doc: CanonicalDocument, out_path: Path, *, citations: Optional[Sequence[str]] = None) -> Path:
    """Export document citations (with self-fallback) to UTF-8 NFC BibTeX `.bib`."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    blocks: List[str] = []
    for rec in _extract_bib_records(doc, citations):
        etype = rec["entry_type"] if re.fullmatch(r"[a-z]+", rec["entry_type"]) else "misc"
        fields = [f"  title = {{{{{_bib_escape(rec['title'])}}}}}"]
        if rec["authors"]:
            fields.append(f"  author = {{{_bib_escape(' and '.join(rec['authors']))}}}")
        if rec["year"]:
            fields.append(f"  year = {{{_bib_escape(rec['year'])}}}")
        if rec["venue"]:
            v_key = "booktitle" if etype == "inproceedings" else ("publisher" if etype == "book" else "journal")
            fields.append(f"  {v_key} = {{{_bib_escape(rec['venue'])}}}")
        if rec["doi"]:
            fields.append(f"  doi = {{{_bib_escape(rec['doi'])}}}")
        blocks.append(f"@{etype}{{{rec['cite_key']},\n" + ",\n".join(fields) + "\n}")
    out.write_text(_nfc("\n\n".join(blocks) + "\n"), encoding="utf-8")
    return out


def build_ris(doc: CanonicalDocument, out_path: Path, *, citations: Optional[Sequence[str]] = None) -> Path:
    """Export document citations (with self-fallback) to UTF-8 NFC RIS `.ris`."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmap = {"article": "JOUR", "book": "BOOK", "inproceedings": "CONF", "phdthesis": "THES"}
    lines: List[str] = []
    for rec in _extract_bib_records(doc, citations):
        lines.extend([f"TY  - {tmap.get(rec['entry_type'], 'GEN')}", f"ID  - {rec['cite_key']}", f"TI  - {rec['title']}"])
        lines.extend(f"AU  - {au}" for au in rec["authors"])
        if rec["year"]:
            lines.append(f"PY  - {rec['year']}")
        if rec["venue"]:
            lines.append(f"JO  - {rec['venue']}")
        if rec["doi"]:
            lines.append(f"DO  - {rec['doi']}")
        lines.extend(["ER  - ", ""])
    out.write_text(_nfc("\n".join(lines).rstrip("\n") + "\n"), encoding="utf-8")
    return out


def _csl_author_obj(name: str) -> Dict[str, str]:
    clean = _nfc(name).strip()
    if "," in clean:
        fam, giv = (part.strip() for part in clean.split(",", 1))
        return {"family": fam, "given": giv} if giv else {"literal": clean}
    parts = clean.split()
    return {"family": parts[-1], "given": " ".join(parts[:-1])} if len(parts) >= 2 else {"literal": clean}


def build_csl_json(doc: CanonicalDocument, out_path: Path, *, citations: Optional[Sequence[str]] = None) -> Path:
    """Export document citations (with self-fallback) to UTF-8 NFC CSL-JSON array."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmap = {"article": "article-journal", "book": "book", "inproceedings": "paper-conference", "phdthesis": "thesis"}
    items: List[Dict[str, Any]] = []
    for rec in _extract_bib_records(doc, citations):
        entry: Dict[str, Any] = {"id": rec["cite_key"], "type": tmap.get(rec["entry_type"], "document"), "title": rec["title"]}
        if rec["authors"]:
            entry["author"] = [_csl_author_obj(au) for au in rec["authors"]]
        if rec["year"] and rec["year"].isdigit():
            entry["issued"] = {"date-parts": [[int(rec["year"])]]}
        if rec["venue"]:
            entry["container-title"] = rec["venue"]
        if rec["doi"]:
            entry["DOI"] = rec["doi"]
        items.append(entry)
    out.write_text(_nfc(json.dumps(items, ensure_ascii=False, indent=2) + "\n"), encoding="utf-8")
    return out


def _build_pdfa_xmp(doc: CanonicalDocument, part: str, conf: str) -> bytes:
    title = _xml_esc(doc.metadata.title or "KAS Document")
    creator = _xml_esc(", ".join(doc.metadata.authors) if doc.metadata.authors else "KAS Digitizer Studio")
    now_iso = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return (
        '<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>\n'
        '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        '<rdf:Description rdf:about="" xmlns:pdfaid="http://www.aiim.org/pdfa/ns/id/" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:xmp="http://ns.adobe.com/xap/1.0/">'
        f"<pdfaid:part>{part}</pdfaid:part><pdfaid:conformance>{conf}</pdfaid:conformance>"
        f'<dc:title><rdf:Alt><rdf:li xml:lang="x-default">{title}</rdf:li></rdf:Alt></dc:title>'
        f"<dc:creator><rdf:Seq><rdf:li>{creator}</rdf:li></rdf:Seq></dc:creator>"
        f"<xmp:CreateDate>{now_iso}</xmp:CreateDate><xmp:CreatorTool>KAS Digitizer Studio PDF/A</xmp:CreatorTool>"
        '</rdf:Description></rdf:RDF></x:xmpmeta>\n<?xpacket end="w"?>\n'
    ).encode()


def _append_pdfa_incremental_update(base_bytes: bytes, xmp_bytes: bytes) -> bytes:
    tail = base_bytes[max(0, len(base_bytes) - 2048) :]
    m_size = re.search(rb"/Size\s+(\d+)", tail)
    m_xref = re.search(rb"startxref\s+(\d+)", base_bytes[max(0, len(base_bytes) - 512) :])
    m_info = re.search(rb"/Info\s+(\d+\s+\d+\s+R)", tail)
    m_cat = re.search(rb"1 0 obj\s*(<<.*?>>)\s*endobj", base_bytes, re.S)
    if not (m_size and m_xref and m_cat):
        return base_bytes
    old_size, old_xref = int(m_size.group(1)), int(m_xref.group(1))
    info_part = f" /Info {m_info.group(1).decode('ascii')}" if m_info else ""
    meta_id, intent_id = old_size, old_size + 1
    updated_cat = re.sub(r">>\s*$", f" /Metadata {meta_id} 0 R /OutputIntents [{intent_id} 0 R] >>", m_cat.group(1).decode("latin-1")).encode("latin-1")
    prefix = base_bytes if base_bytes.endswith(b"\n") else (base_bytes + b"\n")
    off_1 = len(prefix)
    obj_1 = b"1 0 obj\n" + updated_cat + b"\nendobj\n"
    off_meta = off_1 + len(obj_1)
    obj_meta = f"{meta_id} 0 obj\n<< /Type /Metadata /Subtype /XML /Length {len(xmp_bytes)} >>\nstream\n".encode("ascii") + xmp_bytes + b"\nendstream\nendobj\n"
    off_intent = off_meta + len(obj_meta)
    obj_intent = (
        f"{intent_id} 0 obj\n<< /Type /OutputIntent /S /GTS_PDFA1 /OutputConditionIdentifier (sRGB IEC61966-2.1) "
        "/RegistryName (http://www.color.org) /Info (sRGB IEC61966-2.1) >>\nendobj\n"
    ).encode("ascii")
    new_xref_off = off_intent + len(obj_intent)
    doc_hash = hashlib.md5(prefix + xmp_bytes, usedforsecurity=False).hexdigest().upper()
    xref_block = (
        f"xref\n1 1\n{off_1:010d} 00000 n \n{meta_id} 2\n{off_meta:010d} 00000 n \n{off_intent:010d} 00000 n \n"
        f"trailer\n<< /Size {old_size + 2} /Root 1 0 R{info_part} /Prev {old_xref} /ID [<{doc_hash}> <{doc_hash}>] >>\n"
        f"startxref\n{new_xref_off}\n%%EOF\n"
    ).encode("ascii")
    return prefix + obj_1 + obj_meta + obj_intent + xref_block


def build_pdf_a(
    doc: CanonicalDocument,
    out_path: Path,
    *,
    conformance: str = "2b",
    include_cover: bool = True,
    include_toc: bool = True,
    header_text: str = "",
    footer_text: str = "",
    watermark: str = "",
    citations: Optional[Sequence[str]] = None,
) -> Path:
    """Build an archival PDF/A-2b/1b document with embedded XMP PDF/A identification metadata."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    build_pdf(
        doc, out, engine="pure", include_cover=include_cover, include_toc=include_toc,
        header_text=header_text, footer_text=footer_text, watermark=watermark, citations=citations,
    )
    norm_c = (conformance or "2b").strip().lower()
    part = "1" if norm_c.startswith("1") else "2"
    conf = "A" if norm_c.endswith("a") else ("U" if norm_c.endswith("u") else "B")
    out.write_bytes(_append_pdfa_incremental_update(out.read_bytes(), _build_pdfa_xmp(doc, part, conf)))
    return out


def build_odt(doc: CanonicalDocument, out_path: Path, *, citations: Optional[Sequence[str]] = None) -> Path:
    """Build OpenDocument Text `.odt` via `kas-plugin-publishers` hook with pure-stdlib fallback."""
    try:
        fn = getattr(importlib.import_module("kas_plugin_publishers.odt_builder"), "build_odt", None)
        if callable(fn):
            return Path(fn(doc, out_path, citations=citations))
    except ImportError:
        pass
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    body_xml = [f'<text:h text:outline-level="1">{_xml_esc(doc.metadata.title)}</text:h>']
    for blk in doc.blocks:
        if blk.block_type in BlockType.HEADING_TYPES:
            body_xml.append(f'<text:h text:outline-level="{min(4, max(1, int(blk.block_type.split("_")[1])))}">{_xml_esc(blk.plain_text())}</text:h>')
        elif blk.block_type == BlockType.TABLE and blk.table_data and blk.table_data.rows:
            rows_xml = "".join("<table:table-row>" + "".join(f"<table:table-cell><text:p>{_xml_esc(c)}</text:p></table:table-cell>" for c in r) + "</table:table-row>" for r in blk.table_data.rows)
            body_xml.append(f'<table:table table:name="Table">{rows_xml}</table:table>')
        elif txt := blk.plain_text().strip():
            body_xml.append(f"<text:p>{_xml_esc(txt)}</text:p>")
    content = (
        '<?xml version="1.0" encoding="UTF-8"?><office:document-content '
        'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
        'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" office:version="1.3">'
        f"<office:body><office:text>{''.join(body_xml)}</office:text></office:body></office:document-content>"
    )
    styles = '<?xml version="1.0" encoding="UTF-8"?><office:document-styles xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" office:version="1.3"><office:styles/></office:document-styles>'
    manifest = (
        '<?xml version="1.0" encoding="UTF-8"?><manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.3">'
        f'<manifest:file-entry manifest:full-path="/" manifest:version="1.3" manifest:media-type="{ODT_MIMETYPE}"/>'
        '<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>'
        '<manifest:file-entry manifest:full-path="styles.xml" manifest:media-type="text/xml"/></manifest:manifest>'
    )
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("mimetype", ODT_MIMETYPE.encode("ascii"), compress_type=zipfile.ZIP_STORED)
        zf.writestr("META-INF/manifest.xml", manifest.encode("utf-8"))
        zf.writestr("styles.xml", styles.encode("utf-8"))
        zf.writestr("content.xml", _nfc(content).encode("utf-8"))
    return out


def build_svg(doc: CanonicalDocument, out_path: Path) -> Path:
    """Export an accessible NFC SVG summary card of `CanonicalDocument` (`viewBox`, `<title>`, `role="img"`)."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    title = _nfc(doc.metadata.title or "KAS Academic Document")
    headings = [str(e["title"]) for e in doc.toc_entries()[:8]] or [doc.plain_text()[:72] or title]
    eq_cnt = sum(1 for b in doc.blocks if b.block_type == BlockType.EQUATION)
    tbl_cnt = sum(1 for b in doc.blocks if b.block_type == BlockType.TABLE)
    height = 170 + len(headings) * 28
    items_svg = "".join(
        f'<text x="40" y="{132 + i * 28}" font-family="DejaVu Sans, Arial, sans-serif" font-size="13" fill="#1e293b">{i + 1}. {_xml_esc(hd[:80])}</text>'
        for i, hd in enumerate(headings)
    )
    summary = f"Words: {doc.word_count()} | Blocks: {len(doc.blocks)} | Tables: {tbl_cnt} | Equations: {eq_cnt}"
    svg = (
        f'<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 {height}" width="800" height="{height}" role="img" aria-label="{_xml_esc(title)}">\n'
        f"  <title>{_xml_esc(title)}</title><desc>{_xml_esc(summary)}</desc>\n"
        f'  <rect x="0" y="0" width="800" height="{height}" rx="12" fill="#f8fafc" stroke="#cbd5e1" stroke-width="2"/>\n'
        f'  <rect x="0" y="0" width="800" height="72" rx="12" fill="#0f243e"/>\n'
        f'  <text x="32" y="44" font-family="DejaVu Sans, Arial, sans-serif" font-size="20" font-weight="bold" fill="#ffffff">{_xml_esc(title[:68])}</text>\n'
        f'  <text x="32" y="98" font-family="DejaVu Sans, Arial, sans-serif" font-size="12" fill="#475569">{_xml_esc(summary)}</text>\n'
        f"  {items_svg}\n</svg>\n"
    )
    out.write_text(_nfc(svg), encoding="utf-8")
    return out


def build_subtitles_for_document(doc: CanonicalDocument, out_path: Path, *, fmt: str = "srt") -> Path:
    """Export `.srt` / `.vtt` using existing transcript segments or synthesized cues from document blocks."""
    if doc.transcript_segments or any(b.block_type == BlockType.TRANSCRIPT_TURN for b in doc.blocks):
        return build_subtitles(doc, out_path, fmt=fmt)
    synth_segs: List[TranscriptSegment] = []
    cur_t = 0.0
    for blk in doc.blocks:
        txt = _nfc(
            latex_to_unicode_pretty(blk.formula_data.latex)
            if blk.block_type == BlockType.EQUATION and blk.formula_data and blk.formula_data.latex
            else blk.plain_text()
        ).strip()
        if not txt:
            continue
        flat = " ".join(txt.splitlines())
        dur = max(2.0, min(8.0, len(flat.split()) * 0.45))
        synth_segs.append(TranscriptSegment(start_sec=cur_t, end_sec=cur_t + dur, text=flat))
        cur_t += dur + 0.5
    if not synth_segs:
        synth_segs.append(TranscriptSegment(start_sec=0.0, end_sec=3.0, text=_nfc(doc.metadata.title or "KAS Document")))
    return build_subtitles(CanonicalDocument(metadata=doc.metadata, blocks=doc.blocks, transcript_segments=synth_segs), out_path, fmt=fmt)


__all__ = [
    "ODT_MIMETYPE", "build_bibtex", "build_csv", "build_csl_json", "build_odt",
    "build_pdf_a", "build_ris", "build_subtitles_for_document", "build_svg", "build_tsv", "build_xlsx",
]
