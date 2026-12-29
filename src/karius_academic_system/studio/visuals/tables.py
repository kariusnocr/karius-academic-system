"""APA 7th Academic Tables, Data Extraction & Multi-Format Exporters (`tables.py`).

Pure-Python stdlib + `openpyxl` (core dependency). Zero external binaries, zero AGPL/GPL.
"""

from __future__ import annotations

import csv
import html
import io
import re
import statistics
import unicodedata
import uuid
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
from xml.sax.saxutils import escape as xml_escape

import openpyxl
from openpyxl.styles import Alignment, Border, Font, Side
from openpyxl.utils import get_column_letter

from karius_academic_system.studio.core.ir import TableData

_MD_SEP_RE = re.compile(r"^\s*\|?[\s:\-]+\|[\s:\-|]*$")
_CONT_CAPTION_RE = re.compile(r"\b(cont\.?|continued|tiếp\s*theo|tiếp)\b", re.IGNORECASE)
_NUM_RE = re.compile(r"^[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][+-]?\d+)?$")
_NA_TOKENS = frozenset({"", "-", "--", "—", "–", "n/a", "na", "null", "none"})
_METRIC_LABELS: Dict[str, str] = {"sum": "Sum", "mean": "Mean", "median": "Median", "min": "Min", "max": "Max", "std": "SD"}
_LATEX_ESC = (
    ("\\", r"\textbackslash{}"), ("&", r"\&"), ("%", r"\%"), ("$", r"\$"), ("#", r"\#"),
    ("_", r"\_"), ("{", r"\{"), ("}", r"\}"), ("~", r"\textasciitilde{}"), ("^", r"\textasciicircum{}"),
)


class _HTMLTableParser(HTMLParser):
    """Minimal stdlib HTML `<table>` extractor."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.caption: str = ""
        self.rows: List[List[str]] = []
        self._in_table = self._done = self._in_caption = self._in_cell = False
        self._cur_row: List[str] = []
        self._buf: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if t == "table" and not self._done:
            self._in_table = True
        elif self._in_table and t == "caption":
            self._in_caption, self._buf = True, []
        elif self._in_table and t == "tr":
            self._cur_row = []
        elif self._in_table and t in {"td", "th"}:
            self._in_cell, self._buf = True, []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "table" and self._in_table:
            self._in_table, self._done = False, True
        elif t == "caption" and self._in_caption:
            self.caption, self._in_caption = " ".join("".join(self._buf).split()), False
        elif t in {"td", "th"} and self._in_cell:
            self._cur_row.append(" ".join("".join(self._buf).split()))
            self._in_cell = False
        elif t == "tr" and self._in_table and self._cur_row:
            self.rows.append(self._cur_row)
            self._cur_row = []

    def handle_data(self, data: str) -> None:
        if self._in_cell or self._in_caption:
            self._buf.append(data)


def _normalize_rows(rows: Sequence[Sequence[str]]) -> List[List[str]]:
    cleaned = [[str(c).strip() for c in r] for r in rows if any(str(c).strip() for c in r)]
    if not cleaned:
        return []
    width = max(len(r) for r in cleaned)
    return [r + [""] * (width - len(r)) for r in cleaned]


def _split_md_row(line: str) -> List[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith(r"\|"):
        s = s[:-1]
    return [p.replace(r"\|", "|").strip() for p in re.split(r"(?<!\\)\|", s)]


def _detect_format(raw: str) -> str:
    low = raw.lower()
    if "<table" in low and "<tr" in low:
        return "html"
    lines = [ln.strip() for ln in raw.replace("\r\n", "\n").split("\n") if ln.strip()]
    if len(lines) >= 2 and "|" in lines[0] and _MD_SEP_RE.match(lines[1]):
        return "markdown"
    if lines and all("\t" in ln for ln in lines[: min(3, len(lines))]):
        return "tsv"
    return "csv"


def parse_table_from_text(
    raw: str,
    fmt: str = "auto",
    *,
    table_id: str = "",
    caption: str = "",
    has_header: bool = True,
) -> TableData:
    """Parse Markdown pipe tables, CSV, TSV, or HTML `<table>` into `TableData`."""
    chosen = _detect_format(raw) if fmt == "auto" else fmt.lower().strip()
    extracted_caption = caption
    if chosen == "html":
        parser = _HTMLTableParser()
        parser.feed(raw)
        rows = _normalize_rows(parser.rows)
        extracted_caption = extracted_caption or parser.caption
    elif chosen in {"md", "markdown"}:
        lines = [ln.strip() for ln in raw.replace("\r\n", "\n").split("\n") if ln.strip()]
        rows = _normalize_rows(
            [_split_md_row(ln) for i, ln in enumerate(lines) if "|" in ln and not (_MD_SEP_RE.match(ln) and i > 0)]
        )
    elif chosen in {"csv", "tsv"}:
        rows = _normalize_rows(list(csv.reader(io.StringIO(raw.strip()), delimiter="\t" if chosen == "tsv" else ",")))
    else:
        raise ValueError(f"Unsupported table format: {fmt!r}")
    return TableData(table_id=table_id or f"tbl_{uuid.uuid4().hex[:8]}", rows=rows, caption=extracted_caption, has_header=has_header)


def _clone_table(tbl: TableData) -> TableData:
    return TableData(
        table_id=tbl.table_id,
        rows=[list(r) for r in tbl.rows],
        source_page=tbl.source_page,
        caption=tbl.caption,
        has_header=tbl.has_header,
        col_widths_ratio=list(tbl.col_widths_ratio),
    )


def merge_multipage_tables(tables: Sequence[TableData]) -> List[TableData]:
    """Merge consecutive continuation tables sharing column count and repeated headers."""
    merged: List[TableData] = []
    for tbl in tables:
        if not tbl.rows:
            continue
        if not merged:
            merged.append(_clone_table(tbl))
            continue
        prev = merged[-1]
        same_cols = len(prev.rows[0]) == len(tbl.rows[0]) > 0
        norm = lambda r: tuple(" ".join(c.lower().split()) for c in r)  # noqa: E731
        same_header = same_cols and norm(prev.rows[0]) == norm(tbl.rows[0])
        is_cont = bool(_CONT_CAPTION_RE.search(tbl.caption or ""))
        if same_cols and tbl.source_page >= prev.source_page and (same_header or not tbl.has_header or is_cont):
            prev.rows.extend([list(r) for r in tbl.rows[1 if same_header else 0 :]])
        else:
            merged.append(_clone_table(tbl))
    return merged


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


def _calc_metric(values: Sequence[float], metric: str) -> float:
    if metric == "sum":
        return float(sum(values))
    if metric == "mean":
        return float(statistics.mean(values))
    if metric == "median":
        return float(statistics.median(values))
    if metric == "min":
        return float(min(values))
    if metric == "max":
        return float(max(values))
    if metric == "std":
        return float(statistics.stdev(values)) if len(values) >= 2 else 0.0
    raise ValueError(f"Unsupported summary metric: {metric!r}")


def compute_summary_row(
    table: TableData,
    metrics: Sequence[str] = ("mean", "std"),
    *,
    precision: int = 2,
) -> TableData:
    """Append descriptive statistics rows for numeric columns without mutating text columns."""
    for m in metrics:
        if m.lower() not in _METRIC_LABELS:
            raise ValueError(f"Unsupported summary metric: {m!r}")
    out = _clone_table(table)
    if not out.rows:
        return out
    ncols = len(out.rows[0])
    num_cols = _numeric_columns(table)
    label_col = next((i for i in range(ncols) if i not in num_cols), -1)
    for m in metrics:
        key = m.lower()
        row = [""] * ncols
        if label_col >= 0:
            row[label_col] = _METRIC_LABELS[key]
        for col, vals in num_cols.items():
            row[col] = f"{_calc_metric(vals, key):.{precision}f}"
        out.rows.append(row)
    return out


def _extract_record_value(record: Mapping[str, Any], col: str) -> str:
    if col in record:
        val = record[col]
    else:
        low_map = {str(k).lower(): v for k, v in record.items()}
        slug = re.sub(r"[^a-z0-9]+", "_", col.lower()).strip("_")
        val = low_map.get(col.lower(), low_map.get(slug))
        if val is None and slug in {"author_year", "citation", "study"}:
            author = low_map.get("author") or low_map.get("authors") or ""
            year = low_map.get("year") or low_map.get("date") or ""
            if isinstance(author, (list, tuple)):
                author = ", ".join(str(a) for a in author)
            val = f"{author} ({year})" if author and year else (author or year)
        elif val is None and slug == "findings":
            val = low_map.get("key_findings") or low_map.get("results") or ""
        elif val is None and slug == "method":
            val = low_map.get("methodology") or low_map.get("approach") or ""
        elif val is None and slug == "dataset":
            val = low_map.get("data") or low_map.get("corpus") or ""
    if val is None:
        return ""
    return ", ".join(str(x) for x in val) if isinstance(val, (list, tuple)) else str(val).strip()


def build_literature_matrix(
    records: Sequence[Mapping[str, Any]],
    columns: Sequence[str] = ("Author/Year", "Title", "Method", "Dataset", "Findings"),
    *,
    table_id: str = "lit_matrix_1",
    caption: str = "Literature Comparison Matrix",
) -> TableData:
    """Build a structured academic literature comparison table from citation records."""
    header = [str(c) for c in columns]
    rows: List[List[str]] = [header, *([[_extract_record_value(rec, c) for c in header] for rec in records])]
    return TableData(table_id=table_id, rows=rows, caption=caption, has_header=True)


def _table_heading_prefix(table_num: int, lang: str) -> str:
    return f"Bảng {table_num}" if lang.lower().startswith("vi") else f"Table {table_num}"


def _note_prefix(lang: str) -> str:
    return "Ghi chú." if lang.lower().startswith("vi") else "Note."


def _display_width(text: str) -> float:
    return sum(0.0 if unicodedata.combining(ch) else (2.0 if unicodedata.east_asian_width(ch) in {"W", "F"} else 1.0) for ch in text)


def _escape_latex(text: str) -> str:
    out = text
    for old, new in _LATEX_ESC:
        out = out.replace(old, new)
    return out


def render_table_markdown(table: TableData, *, table_num: int = 1, note: str = "", lang: str = "en") -> str:
    """Render an APA 7th formatted Markdown table with caption and optional source note."""
    lines: List[str] = [f"**{_table_heading_prefix(table_num, lang)}**"]
    if table.caption:
        lines.append(f"*{table.caption}*")
    lines.append("")
    if table.rows:
        num_cols = set(_numeric_columns(table).keys())
        ncols = len(table.rows[0])
        header = table.rows[0] if table.has_header else [f"Col {i + 1}" for i in range(ncols)]
        body = table.rows[1:] if table.has_header else table.rows
        esc = lambda s: s.replace("|", r"\|")  # noqa: E731
        lines.append("| " + " | ".join(esc(c) for c in header) + " |")
        lines.append("| " + " | ".join("---:" if i in num_cols else ":---" for i in range(ncols)) + " |")
        for row in body:
            padded = list(row) + [""] * (ncols - len(row))
            lines.append("| " + " | ".join(esc(c) for c in padded[:ncols]) + " |")
    if note:
        lines.extend(["", f"*{_note_prefix(lang)}* {note}"])
    return "\n".join(lines)


def render_table_html(table: TableData, *, table_num: int = 1, note: str = "", lang: str = "en") -> str:
    """Render an APA 7th three-line HTML table (thick top/bottom, thin header, zero vertical rules)."""
    num_cols = set(_numeric_columns(table).keys())
    prefix = html.escape(_table_heading_prefix(table_num, lang))
    cap_html = f'<div style="font-style:italic;margin-bottom:6px;">{html.escape(table.caption)}</div>' if table.caption else ""
    parts: List[str] = [
        '<figure class="kas-apa-table" style="font-family:\'Times New Roman\',serif;margin:1em 0;">',
        f'<figcaption style="text-align:left;margin-bottom:4px;"><div><strong>{prefix}</strong></div>{cap_html}</figcaption>',
        '<table style="border-collapse:collapse;width:100%;border-top:2px solid #111111;border-bottom:2px solid #111111;border-left:none;border-right:none;">',
    ]
    if table.rows:
        ncols = len(table.rows[0])
        header = table.rows[0] if table.has_header else []
        body = table.rows[1:] if table.has_header else table.rows
        if header:
            ths = "".join(
                f'<th style="text-align:{"right" if i in num_cols else "left"};padding:6px 8px;'
                f'border-bottom:1px solid #111111;border-left:none;border-right:none;font-weight:bold;">{html.escape(c)}</th>'
                for i, c in enumerate(header)
            )
            parts.append(f"<thead><tr>{ths}</tr></thead>")
        rows_html = []
        for row in body:
            padded = list(row) + [""] * (ncols - len(row))
            tds = "".join(
                f'<td style="text-align:{"right" if i in num_cols else "left"};padding:5px 8px;border:none;">{html.escape(c)}</td>'
                for i, c in enumerate(padded[:ncols])
            )
            rows_html.append(f"<tr>{tds}</tr>")
        parts.append("<tbody>" + "".join(rows_html) + "</tbody>")
    parts.append("</table>")
    if note:
        parts.append(
            f'<p class="kas-table-note" style="font-size:0.9em;margin-top:6px;"><em>{html.escape(_note_prefix(lang))}</em> {html.escape(note)}</p>'
        )
    parts.append("</figure>")
    return "\n".join(parts)


def render_table_latex_booktabs(table: TableData, *, table_num: int = 1, note: str = "", lang: str = "en") -> str:
    """Render an APA 7th LaTeX booktabs table (`\\toprule`, `\\midrule`, `\\bottomrule`, zero `|`)."""
    num_cols = set(_numeric_columns(table).keys())
    ncols = len(table.rows[0]) if table.rows else 1
    col_spec = "".join("r" if i in num_cols else "l" for i in range(ncols))
    cap = _escape_latex(table.caption or _table_heading_prefix(table_num, lang))
    lines = [
        r"\begin{table}[htbp]", r"\centering", f"\\caption{{{cap}}}",
        f"\\label{{tab:table_{table_num}}}", f"\\begin{{tabular}}{{{col_spec}}}", r"\toprule",
    ]
    if table.rows:
        header = table.rows[0] if table.has_header else []
        body = table.rows[1:] if table.has_header else table.rows
        if header:
            lines.extend([" & ".join(_escape_latex(c) for c in header) + r" \\", r"\midrule"])
        for row in body:
            padded = list(row) + [""] * (ncols - len(row))
            lines.append(" & ".join(_escape_latex(c) for c in padded[:ncols]) + r" \\")
    lines.extend([r"\bottomrule", r"\end{tabular}"])
    if note:
        lines.append(f"\\par\\vspace{{0.4em}}\\footnotesize\\textit{{{_escape_latex(_note_prefix(lang))}}} {_escape_latex(note)}")
    lines.append(r"\end{table}")
    return "\n".join(lines)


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


def export_table_xlsx(
    table: TableData,
    output_path: Path,
    *,
    table_num: int = 1,
    note: str = "",
    lang: str = "en",
    sheet_name: str = "Table",
) -> Path:
    """Export an APA 7th formatted Excel `.xlsx` workbook via `openpyxl` with hidden gridlines."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = sheet_name[:31] or "Table"
    ws.views.sheetView[0].showGridLines = False

    f_bold = Font(name="Times New Roman", size=11, bold=True)
    f_ital = Font(name="Times New Roman", size=11, italic=True)
    f_body = Font(name="Times New Roman", size=11)
    f_note = Font(name="Times New Roman", size=10, italic=True)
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
        header = table.rows[0] if table.has_header else []
        body = table.rows[1:] if table.has_header else table.rows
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
