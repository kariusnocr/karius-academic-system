"""APA 7th OOXML / Excel / DOCX Table Exporters & Numeric Helpers (`_tables_ooxml.py`, L3)."""

from __future__ import annotations

import re
import unicodedata
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from xml.sax.saxutils import escape as xml_escape

try:
    import openpyxl
    from openpyxl.styles import Alignment, Border, Font, Side
    from openpyxl.utils import get_column_letter
except ImportError:  # pragma: no cover - pure-Python stdlib fallback activated
    openpyxl = None  # type: ignore[assignment]
    Alignment = Border = Font = Side = None  # type: ignore[assignment,misc]
    get_column_letter = None  # type: ignore[assignment]

from karius_academic_system.studio.core.ir import TableData

_XML_HDR = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
_RELS_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_OFFICE_DOC_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"
_WORKSHEET_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"
_NUM_RE = re.compile(r"^[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][+-]?\d+)?$")
_NA_TOKENS = frozenset({"", "-", "--", "—", "–", "n/a", "na", "null", "none"})


def _try_parse_number(cell: str) -> Optional[float]:
    s = cell.strip()
    if s.lower() in _NA_TOKENS or not _NUM_RE.match(s):
        return None
    try:
        return float(s.replace(",", ""))
    except ValueError:
        return None


def _numeric_columns(table: TableData) -> Dict[int, List[float]]:
    data_rows = table.rows[1:] if (table.rows and table.has_header) else table.rows
    if not table.rows or not data_rows:
        return {}
    result: Dict[int, List[float]] = {}
    for col in range(len(table.rows[0])):
        nums: List[float] = []
        valid = True
        for row in data_rows:
            cell = row[col].strip() if col < len(row) else ""
            if cell.lower() in _NA_TOKENS:
                continue
            val = _try_parse_number(cell)
            if val is None:
                valid = False
                break
            nums.append(val)
        if valid and nums:
            result[col] = nums
    return result


def _table_heading_prefix(table_num: int, lang: str) -> str:
    return f"Bảng {table_num}" if lang.lower().startswith("vi") else f"Table {table_num}"


def _note_prefix(lang: str) -> str:
    return "Ghi chú." if lang.lower().startswith("vi") else "Note."


def _display_width(text: str) -> float:
    return sum(0.0 if unicodedata.combining(ch) else (2.0 if unicodedata.east_asian_width(ch) in {"W", "F"} else 1.0) for ch in text)


def _ooxml_cell(text: str, *, font_name: str, bold: bool, align: str, header_rule: bool, width_dxa: int) -> str:
    b_xml = "<w:b/><w:bCs/>" if bold else ""
    rule = '<w:tcBorders><w:bottom w:val="single" w:sz="6" w:space="0" w:color="000000"/></w:tcBorders>' if header_rule else ""
    fn = xml_escape(font_name)
    jc = "right" if align == "right" else "left"
    return (
        f'<w:tc><w:tcPr><w:tcW w:w="{width_dxa}" w:type="dxa"/>{rule}</w:tcPr>'
        f'<w:p><w:pPr><w:jc w:val="{jc}"/></w:pPr>'
        f'<w:r><w:rPr><w:rFonts w:ascii="{fn}" w:hAnsi="{fn}" w:eastAsia="{fn}" w:cs="{fn}"/>'
        f'{b_xml}<w:sz w:val="22"/><w:szCs w:val="22"/></w:rPr>'
        f'<w:t xml:space="preserve">{xml_escape(text)}</w:t></w:r></w:p></w:tc>'
    )


def render_table_docx_xml(
    table: TableData,
    *,
    table_num: int = 1,
    note: str = "",
    font_name: str = "Times New Roman",
    lang: str = "en",
) -> str:
    """Render a valid OOXML `<w:tbl>` following APA 7th rules (thick top/bottom, thin header, zero vertical rules)."""
    num_cols = set(_numeric_columns(table).keys())
    ncols = len(table.rows[0]) if table.rows else 1
    total_dxa, col_w = 9360, max(800, 9360 // max(1, ncols))
    prefix = _table_heading_prefix(table_num, lang)
    caption_val = f"{prefix}. {table.caption}" if table.caption else prefix
    desc_text = f"{_note_prefix(lang)} {note}" if note else ""
    desc_xml = f'<w:tblDescription w:val="{xml_escape(desc_text)}"/>' if desc_text else ""
    borders = (
        "<w:tblBorders>"
        '<w:top w:val="single" w:sz="12" w:space="0" w:color="000000"/>'
        '<w:bottom w:val="single" w:sz="12" w:space="0" w:color="000000"/>'
        '<w:left w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
        '<w:right w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
        '<w:insideH w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
        '<w:insideV w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
        "</w:tblBorders>"
    )
    parts: List[str] = [
        '<w:tbl xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">',
        f'<w:tblPr><w:tblW w:w="{total_dxa}" w:type="dxa"/><w:tblCaption w:val="{xml_escape(caption_val)}"/>{desc_xml}{borders}</w:tblPr>',
        "<w:tblGrid>" + "".join(f'<w:gridCol w:w="{col_w}"/>' for _ in range(ncols)) + "</w:tblGrid>",
    ]
    if table.rows:
        header = table.rows[0] if table.has_header else []
        body = table.rows[1:] if table.has_header else table.rows
        if header:
            hcells = "".join(
                _ooxml_cell(c, font_name=font_name, bold=True, align="right" if i in num_cols else "left", header_rule=True, width_dxa=col_w)
                for i, c in enumerate(header)
            )
            parts.append(f"<w:tr><w:trPr><w:tblHeader/><w:cantSplit/></w:trPr>{hcells}</w:tr>")
        for row in body:
            padded = list(row) + [""] * (ncols - len(row))
            bcells = "".join(
                _ooxml_cell(c, font_name=font_name, bold=False, align="right" if i in num_cols else "left", header_rule=False, width_dxa=col_w)
                for i, c in enumerate(padded[:ncols])
            )
            parts.append(f"<w:tr><w:trPr><w:cantSplit/></w:trPr>{bcells}</w:tr>")
    parts.append("</w:tbl>")
    return "".join(parts)


def _col_letters(col_idx: int) -> str:
    letters: List[str] = []
    n = col_idx
    while n > 0:
        n, rem = divmod(n - 1, 26)
        letters.append(chr(65 + rem))
    return "".join(reversed(letters))


def _ooxml_rels(target: str, rel_type: str) -> str:
    return f'{_XML_HDR}<Relationships xmlns="{_RELS_NS}"><Relationship Id="rId1" Type="{rel_type}" Target="{target}"/></Relationships>'


def _ooxml_ctypes(overrides: Sequence[Tuple[str, str]]) -> str:
    ov = "".join(f'<Override PartName="{p}" ContentType="{ct}"/>' for p, ct in overrides)
    return (
        f'{_XML_HDR}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        f'<Default Extension="xml" ContentType="application/xml"/>{ov}</Types>'
    )


def _export_table_xlsx_stdlib(
    table: TableData, out: Path, *, table_num: int = 1, note: str = "", lang: str = "en", sheet_name: str = "Table",
) -> Path:
    """Pure-Python stdlib ZIP OOXML `.xlsx` writer (fallback when `openpyxl` is absent)."""
    num_cols = set(_numeric_columns(table).keys())
    sheet_rows: List[List[Any]] = [[_table_heading_prefix(table_num, lang)]]
    if table.caption:
        sheet_rows.append([table.caption])
    sheet_rows.extend([list(r) for r in table.rows])
    if note:
        sheet_rows.append([f"{_note_prefix(lang)} {note}"])

    header_end = (2 if table.caption else 1) + (1 if table.has_header else 0)
    xml_rows: List[str] = []
    for r_idx, row in enumerate(sheet_rows, start=1):
        cells: List[str] = []
        for c_idx, raw_val in enumerate(row, start=1):
            ref, val_s = f"{_col_letters(c_idx)}{r_idx}", str(raw_val)
            parsed = _try_parse_number(val_s) if (r_idx > header_end and (c_idx - 1) in num_cols) else None
            cells.append(f'<c r="{ref}"><v>{parsed}</v></c>' if parsed is not None else f'<c r="{ref}" t="inlineStr"><is><t>{xml_escape(val_s)}</t></is></c>')
        xml_rows.append(f'<row r="{r_idx}">{"".join(cells)}</row>')

    safe_sheet = xml_escape((sheet_name or "Table")[:31])
    sheet_xml = (
        f'{_XML_HDR}<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetViews><sheetView workbookViewId="0" showGridLines="0"/></sheetViews><sheetData>{"".join(xml_rows)}</sheetData></worksheet>'
    )
    wb_xml = (
        f'{_XML_HDR}<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        f'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets><sheet name="{safe_sheet}" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    ctypes = _ooxml_ctypes([
        ("/xl/workbook.xml", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"),
        ("/xl/worksheets/sheet1.xml", "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"),
    ])
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", ctypes)
        zf.writestr("_rels/.rels", _ooxml_rels("xl/workbook.xml", _OFFICE_DOC_REL))
        zf.writestr("xl/workbook.xml", wb_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", _ooxml_rels("worksheets/sheet1.xml", _WORKSHEET_REL))
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return out


def export_table_xlsx(
    table: TableData, output_path: Path, *, table_num: int = 1, note: str = "", lang: str = "en", sheet_name: str = "Table",
) -> Path:
    """Export an APA 7th formatted Excel `.xlsx` workbook (`openpyxl` or pure-Python stdlib ZIP OOXML fallback)."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    if openpyxl is None:
        return _export_table_xlsx_stdlib(table, out, table_num=table_num, note=note, lang=lang, sheet_name=sheet_name)
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = sheet_name[:31] or "Table"
    ws.views.sheetView[0].showGridLines = False

    f_bold, f_ital = Font(name="Times New Roman", size=11, bold=True), Font(name="Times New Roman", size=11, italic=True)
    f_body, f_note = Font(name="Times New Roman", size=11), Font(name="Times New Roman", size=10, italic=True)
    thick, thin, empty = Side(style="medium", color="000000"), Side(style="thin", color="000000"), Side(style=None)

    cur_row = 1
    ws.cell(row=cur_row, column=1, value=_table_heading_prefix(table_num, lang)).font = f_bold
    cur_row += 1
    if table.caption:
        ws.cell(row=cur_row, column=1, value=table.caption).font = f_ital
        cur_row += 1

    num_cols = set(_numeric_columns(table).keys())
    col_widths: Dict[int, float] = {}
    if table.rows:
        ncols = len(table.rows[0])
        header, body = (table.rows[0], table.rows[1:]) if table.has_header else ([], table.rows)
        if header:
            for ci, val in enumerate(header, start=1):
                c = ws.cell(row=cur_row, column=ci, value=val)
                c.font, c.alignment = f_bold, Alignment(horizontal="right" if (ci - 1) in num_cols else "left", vertical="center")
                c.border = Border(top=thick, bottom=thin, left=empty, right=empty)
                col_widths[ci] = max(col_widths.get(ci, 8.0), _display_width(val) + 4.0)
            cur_row += 1
        for ri, row in enumerate(body):
            padded = list(row) + [""] * (ncols - len(row))
            for ci, val in enumerate(padded[:ncols], start=1):
                parsed = _try_parse_number(val) if (ci - 1) in num_cols else None
                c = ws.cell(row=cur_row, column=ci, value=parsed if parsed is not None else val)
                c.font, c.alignment = f_body, Alignment(horizontal="right" if (ci - 1) in num_cols else "left", vertical="center")
                c.border = Border(top=thick if (not header and ri == 0) else empty, bottom=thick if ri == len(body) - 1 else empty, left=empty, right=empty)
                col_widths[ci] = max(col_widths.get(ci, 8.0), _display_width(val) + 4.0)
            cur_row += 1
    if note:
        ws.cell(row=cur_row, column=1, value=f"{_note_prefix(lang)} {note}").font = f_note
    for ci, width in col_widths.items():
        ws.column_dimensions[get_column_letter(ci)].width = min(52.0, max(10.0, width))
    wb.save(out)
    return out


def export_table_docx(
    table: TableData, output_path: Path, *, table_num: int = 1, note: str = "", font_name: str = "Times New Roman", lang: str = "en",
) -> Path:
    """Export an APA 7th table into a valid standalone `.docx` OOXML ZIP package."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    tbl_xml = render_table_docx_xml(table, table_num=table_num, note=note, font_name=font_name, lang=lang)
    heading = xml_escape(_table_heading_prefix(table_num, lang))
    cap_p = f"<w:p><w:r><w:rPr><w:i/></w:rPr><w:t>{xml_escape(table.caption)}</w:t></w:r></w:p>" if table.caption else ""
    note_p = f"<w:p><w:r><w:rPr><w:i/></w:rPr><w:t>{xml_escape(_note_prefix(lang))} </w:t></w:r><w:r><w:t>{xml_escape(note)}</w:t></w:r></w:p>" if note else ""
    doc_xml = (
        f'{_XML_HDR}<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
        f"<w:p><w:r><w:rPr><w:b/></w:rPr><w:t>{heading}</w:t></w:r></w:p>{cap_p}{tbl_xml}{note_p}<w:sectPr/></w:body></w:document>"
    )
    ctypes = _ooxml_ctypes([("/word/document.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml")])
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", ctypes)
        zf.writestr("_rels/.rels", _ooxml_rels("word/document.xml", _OFFICE_DOC_REL))
        zf.writestr("word/document.xml", doc_xml)
    return out
