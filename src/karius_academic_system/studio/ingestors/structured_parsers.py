"""Pure-Stdlib Structured Parsers for OpenDocument, Jupyter, LaTeX, BibTeX, Legacy Ebooks & TIFF (`structured_parsers.py`, L3)."""

from __future__ import annotations

import html as _html
import json
import re
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from karius_academic_system.media.readers.ebooks import read_djvu_file, read_fb2_file, read_mobi_file
from karius_academic_system.media.readers.text import read_ole_legacy_file
from karius_academic_system.studio.core import ir as _ir

_MAX_ODF_REPEAT = 64
_LATEX_SEC_RE = re.compile(r"^\\(sub){0,2}section\*?\{")
_LATEX_MATH_RE = re.compile(r"\\begin\{(equation\*?|align\*?|gather\*?|multline\*?)\}(.*?)\\end\{\1\}", re.S)
_LATEX_CODE_RE = re.compile(r"\\begin\{(verbatim|lstlisting)\}(.*?)\\end\{\1\}", re.S)
_LATEX_LIST_RE = re.compile(r"\\begin\{(itemize|enumerate)\}(.*?)\\end\{\1\}", re.S)
_BIB_HEAD_RE = re.compile(r"@([A-Za-z]+)\s*[{(]\s*([^,\s{}]+)\s*,", re.S)
_FORBIDDEN_XML_DTD_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_MAX_XML_BYTES = 25 * 1024 * 1024


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", str(text or ""))


def _safe_parse_xml(path_or_text: Union[Path, str], *, max_bytes: int = _MAX_XML_BYTES) -> Tuple[ET.Element, Optional[Path]]:
    """Defused-style stdlib XML parser: enforces size limit and forbids DTD / ENTITY declarations."""
    src_path: Optional[Path] = None
    if isinstance(path_or_text, Path):
        src_path = path_or_text.resolve()
        raw_bytes = src_path.read_bytes()
    else:
        raw_str = str(path_or_text or "")
        if "<" not in raw_str and Path(raw_str).is_file():
            src_path = Path(raw_str).resolve()
            raw_bytes = src_path.read_bytes()
        else:
            raw_bytes = raw_str.encode("utf-8")
    if len(raw_bytes) > max_bytes:
        raise ValueError(f"XML payload exceeds safety limit ({len(raw_bytes)} > {max_bytes} bytes).")
    text = raw_bytes.decode("utf-8", errors="replace")
    if _FORBIDDEN_XML_DTD_RE.search(text):
        raise ValueError("XML DTD/ENTITY declarations are forbidden for security (anti-XXE/entity-bomb).")
    try:
        return ET.fromstring(text.encode("utf-8")), src_path
    except ET.ParseError as exc:
        raise ValueError(f"Malformed XML document: {exc}") from exc


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag

def _attr(el: ET.Element, suffix: str, default: str = "") -> str:
    return next((str(v) for k, v in el.attrib.items() if _local(k) == suffix), default)

def _clean(el: ET.Element) -> str:
    return " ".join("".join(el.itertext()).split()).strip()

def _str_or_join(val: Any) -> str:
    return "".join(val) if isinstance(val, list) else str(val or "")


def _read_odf_xml(path: Path) -> Tuple[ET.Element, Dict[str, str]]:
    meta: Dict[str, str] = {}
    with zipfile.ZipFile(path, "r") as zf:
        root = ET.fromstring(zf.read("content.xml"))
        if "meta.xml" in zf.namelist():
            for el in ET.fromstring(zf.read("meta.xml")).iter():
                if (ln := _local(el.tag).lower()) in {"title", "creator", "language"} and (txt := _clean(el)):
                    meta.setdefault(ln, txt)
    return root, meta


def _odf_table_rows(tbl_el: ET.Element) -> List[List[str]]:
    rows: List[List[str]] = []
    for row_el in (r for r in tbl_el if _local(r.tag) == "table-row"):
        cells: List[str] = []
        for c in (c for c in row_el if _local(c.tag) in {"table-cell", "covered-table-cell"}):
            txt, rep_s = _clean(c), _attr(c, "number-columns-repeated", "1")
            rep = min(_MAX_ODF_REPEAT, max(1, int(rep_s))) if rep_s.isdigit() else 1
            cells.extend([txt] * (rep if txt else min(rep, 4)))
        while cells and not cells[-1]:
            cells.pop()
        if any(cells):
            rows.append(cells)
    mc = max((len(r) for r in rows), default=0)
    return [r + [""] * (mc - len(r)) for r in rows] if mc else []


def _odt_para(el: ET.Element, footnotes: List[_ir.FootnoteItem]) -> Tuple[str, List[_ir.InlineRun]]:
    runs: List[_ir.InlineRun] = []

    def _walk(node: ET.Element) -> None:
        if _local(node.tag) == "note":
            fid = next((_clean(ch) for ch in node if _local(ch.tag) == "note-citation" and _clean(ch)), str(len(footnotes) + 1))
            if body := " ".join(_clean(ch) for ch in node if _local(ch.tag) == "note-body").strip():
                footnotes.append(_ir.FootnoteItem(footnote_id=fid, text=body))
                runs.append(_ir.InlineRun(text=f"[{fid}]", superscript=True, footnote_ref=fid))
            return
        if node.text:
            runs.append(_ir.InlineRun(text=node.text))
        for ch in node:
            _walk(ch)
            if ch.tail:
                runs.append(_ir.InlineRun(text=ch.tail))

    _walk(el)
    return " ".join("".join(r.text for r in runs).split()).strip(), [r for r in runs if r.text]


def parse_opendocument_odt(path: Path, *, title: str = "") -> _ir.CanonicalDocument:
    """Parse OpenDocument Text (`.odt`) ZIP `content.xml` preserving headings, paragraphs, tables, and footnotes."""
    p = Path(path).resolve()
    root, meta = _read_odf_xml(p)
    body = next((el for el in root.iter() if _local(el.tag) == "text"), root)
    blocks: List[_ir.DocBlock] = []
    footnotes: List[_ir.FootnoteItem] = []
    tbl_idx = 0
    for child in body:
        ln = _local(child.tag)
        if ln in {"h", "p"} and (pair := _odt_para(child, footnotes))[0]:
            lvl_s = _attr(child, "outline-level", "1")
            bt = f"heading_{min(4, max(1, int(lvl_s))) if lvl_s.isdigit() else 1}" if ln == "h" else _ir.BlockType.PARAGRAPH
            blocks.append(_ir.DocBlock(bt, text=pair[0], runs=pair[1]))
        elif ln == "list":
            blocks.extend(_ir.DocBlock(_ir.BlockType.LIST_ITEM, text=t) for li in child.iter() if _local(li.tag) == "list-item" and (t := _clean(li)))
        elif ln == "table" and (rows := _odf_table_rows(child)):
            tbl_idx += 1
            blocks.append(_ir.DocBlock(_ir.BlockType.TABLE, table_data=_ir.TableData(f"odt_tbl_{tbl_idx}", rows, caption=_attr(child, "name", f"Table {tbl_idx}"))))
    return _ir.CanonicalDocument(metadata=_ir.DocumentMetadata(title=title or meta.get("title") or p.stem, authors=[meta["creator"]] if meta.get("creator") else [], language=meta.get("language") or "vi", source_path=str(p), source_type="odt", pipeline_used="ingestors:odt"), blocks=blocks, footnotes=footnotes)


def parse_opendocument_ods(path: Path, *, title: str = "") -> _ir.CanonicalDocument:
    """Parse OpenDocument Spreadsheet (`.ods`) sheets into `BlockType.TABLE` blocks."""
    p, (root, meta) = Path(path).resolve(), _read_odf_xml(Path(path).resolve())
    blocks = [
        b for s_idx, el in enumerate((e for e in root.iter() if _local(e.tag) == "table"), 1)
        if (rows := _odf_table_rows(el))
        for sname in (_attr(el, "name", f"Sheet {s_idx}"),)
        for b in (_ir.DocBlock(_ir.BlockType.HEADING_1, text=sname), _ir.DocBlock(_ir.BlockType.TABLE, table_data=_ir.TableData(f"ods_sheet_{s_idx}", rows, caption=sname)))
    ]
    return _ir.CanonicalDocument(metadata=_ir.DocumentMetadata(title=title or meta.get("title") or p.stem, source_path=str(p), source_type="ods", pipeline_used="ingestors:ods"), blocks=blocks)


def parse_opendocument_odp(path: Path, *, title: str = "") -> _ir.CanonicalDocument:
    """Parse OpenDocument Presentation (`.odp`) slides into headings, paragraphs, and `SlideHint` notes."""
    p = Path(path).resolve()
    root, meta = _read_odf_xml(p)
    blocks: List[_ir.DocBlock] = []
    for s_idx, el in enumerate((e for e in root.iter() if _local(e.tag) == "page"), 1):
        notes = [t for ch in el if _local(ch.tag) == "notes" for pe in ch.iter() if _local(pe.tag) == "p" and (t := _clean(pe))]
        paras = [t for ch in el if _local(ch.tag) == "frame" for pe in ch.iter() if _local(pe.tag) == "p" and (t := _clean(pe))]
        hd = paras.pop(0) if paras else _attr(el, "name", f"Slide {s_idx}")
        blocks.append(_ir.DocBlock(_ir.BlockType.HEADING_2, text=hd, source_page_start=s_idx, source_page_end=s_idx, slide_hint=_ir.SlideHint(layout="slide", speaker_notes="\n".join(notes), section_title=hd)))
        blocks.extend(_ir.DocBlock(_ir.BlockType.PARAGRAPH, text=bt, source_page_start=s_idx, source_page_end=s_idx) for bt in paras)
    return _ir.CanonicalDocument(metadata=_ir.DocumentMetadata(title=title or meta.get("title") or p.stem, source_path=str(p), source_type="odp", pipeline_used="ingestors:odp"), blocks=blocks)


def _append_ipynb_outputs(outputs: List[Any], blocks: List[_ir.DocBlock], tbl_counter: List[int]) -> None:
    for out in (o for o in outputs if isinstance(o, dict)):
        otype = str(out.get("output_type") or "")
        if otype == "stream" and (txt := _str_or_join(out.get("text")).strip()):
            blocks.append(_ir.DocBlock(_ir.BlockType.CALLOUT, callout_kind="note", text=txt, metadata={"cell_output": "stream"}))
        elif otype in {"execute_result", "display_data"}:
            data = out.get("data") or {}
            html_raw = _str_or_join(data.get("text/html"))
            rows = [c for tr in re.findall(r"<tr\b[^>]*>(.*?)</tr>", html_raw, re.I | re.S) if any(c := [_html.unescape(re.sub(r"<[^>]+>", "", x)).strip() for x in re.findall(r"<t[hd]\b[^>]*>(.*?)</t[hd]>", tr, re.I | re.S)])] if (html_raw and "<table" in html_raw.lower()) else []
            if rows:
                tbl_counter[0] += 1
                blocks.append(_ir.DocBlock(_ir.BlockType.TABLE, table_data=_ir.TableData(f"ipynb_tbl_{tbl_counter[0]}", rows)))
            elif html_raw and (cleaned := " ".join(_html.unescape(re.sub(r"<[^>]+>", " ", html_raw)).split()).strip()):
                blocks.append(_ir.DocBlock(_ir.BlockType.CALLOUT, callout_kind="note", text=cleaned, metadata={"cell_output": "html"}))
            elif plain := _str_or_join(data.get("text/plain")).strip():
                blocks.append(_ir.DocBlock(_ir.BlockType.CALLOUT, callout_kind="note", text=plain, metadata={"cell_output": "text"}))
        elif otype == "error" and (err := f"{out.get('ename', 'Error')}: {out.get('evalue', '')}".strip(": ")):
            blocks.append(_ir.DocBlock(_ir.BlockType.CALLOUT, callout_kind="warning", text=err, metadata={"cell_output": "error"}))


def parse_jupyter_ipynb(path: Path, *, title: str = "") -> _ir.CanonicalDocument:
    """Parse Jupyter Notebook (`.ipynb`) into Markdown, display math, Code, and output blocks."""
    p = Path(path).resolve()
    nb = json.loads(p.read_text(encoding="utf-8", errors="replace"))
    m_nb = nb.get("metadata") or {}
    lang = str(((m_nb.get("kernelspec") or {}).get("language")) or ((m_nb.get("language_info") or {}).get("name")) or "python").lower()
    blocks: List[_ir.DocBlock] = []
    tbl_counter, cells = [0], nb.get("cells") or []
    for cell in (c for c in cells if isinstance(c, dict)):
        if not (src := _str_or_join(cell.get("source"))).strip():
            continue
        if (ctype := str(cell.get("cell_type") or "")) == "markdown":
            blocks.extend(_ir.CanonicalDocument.from_markdown(src, title=title or p.stem).blocks)
        elif ctype == "code":
            blocks.append(_ir.DocBlock(_ir.BlockType.CODE, text=src.rstrip(), language=lang))
            _append_ipynb_outputs(cell.get("outputs") or [], blocks, tbl_counter)
        else:
            blocks.append(_ir.DocBlock(_ir.BlockType.PARAGRAPH, text=src.strip()))
    doc_title = title or next((b.plain_text() for b in blocks if b.block_type == _ir.BlockType.HEADING_1), "") or p.stem
    return _ir.CanonicalDocument(metadata=_ir.DocumentMetadata(title=doc_title, source_path=str(p), source_type="ipynb", pipeline_used="ingestors:ipynb", extra={"kernel_language": lang, "cell_count": len(cells)}), blocks=blocks)


def _brace_arg(text: str, start: int) -> Tuple[str, int]:
    if start >= len(text) or text[start] != "{":
        return "", start
    depth, i = 0, start
    while i < len(text):
        if text[i] == "\\" and i + 1 < len(text):
            i += 2
            continue
        depth += 1 if text[i] == "{" else (-1 if text[i] == "}" else 0)
        if depth == 0:
            return text[start + 1 : i], i + 1
        i += 1
    return text[start + 1 :], len(text)


def _latex_footnotes(para: str, footnotes: List[_ir.FootnoteItem]) -> Tuple[str, List[_ir.InlineRun]]:
    runs, pos = [], 0
    while (idx := para.find(r"\footnote{", pos)) != -1:
        if idx > pos:
            runs.append(_ir.InlineRun(text=para[pos:idx]))
        fn_body, pos = _brace_arg(para, idx + len(r"\footnote"))
        fid = str(len(footnotes) + 1)
        footnotes.append(_ir.FootnoteItem(footnote_id=fid, text=" ".join(fn_body.split()).strip()))
        runs.append(_ir.InlineRun(text=f"[{fid}]", superscript=True, footnote_ref=fid))
    if pos < len(para):
        runs.append(_ir.InlineRun(text=para[pos:]))
    return " ".join("".join(r.text for r in runs).split()).strip(), [r for r in runs if r.text]


def parse_latex_source(path: Path, *, title: str = "") -> _ir.CanonicalDocument:
    """Parse LaTeX (`.tex`) extracting title, sections, equations, footnotes, and paragraphs."""
    p = Path(path).resolve()
    raw = re.sub(r"(?<!\\)%[^\n]*", "", p.read_text(encoding="utf-8", errors="replace"))
    _cmd = lambda c: (" ".join(_brace_arg(raw, idx + len(c) + 1)[0].split()).strip() if (idx := raw.find(f"\\{c}{{")) >= 0 else "")  # noqa: E731
    doc_title, author = title or _cmd("title") or p.stem, _cmd("author")
    m_doc = re.search(r"\\begin\{document\}(.*?)\\end\{document\}", raw, re.S)
    body = m_doc.group(1) if m_doc else raw
    tokens: Dict[str, _ir.DocBlock] = {}

    def _stash(blk: _ir.DocBlock) -> str:
        tok = f"@@KAS_TEX_{len(tokens)}@@"
        tokens[tok] = blk
        return f"\n\n{tok}\n\n"

    body = _LATEX_MATH_RE.sub(lambda m: _stash(_ir.DocBlock(_ir.BlockType.EQUATION, text=m.group(2).strip(), formula_data=_ir.FormulaData(raw=m.group(0), latex=m.group(2).strip(), domain="chemistry" if r"\ce{" in m.group(2) else "math"))), body)
    body = re.sub(r"\\\[(.*?)\\\]", lambda m: _stash(_ir.DocBlock(_ir.BlockType.EQUATION, text=m.group(1).strip(), formula_data=_ir.FormulaData(raw=m.group(0), latex=m.group(1).strip()))), body, flags=re.S)
    body = _LATEX_CODE_RE.sub(lambda m: _stash(_ir.DocBlock(_ir.BlockType.CODE, text=m.group(2).strip("\r\n"), language="text")), body)
    body = _LATEX_LIST_RE.sub(lambda m: "".join(_stash(_ir.DocBlock(_ir.BlockType.NUMBERED_ITEM if m.group(1) == "enumerate" else _ir.BlockType.LIST_ITEM, text=" ".join(it.split()).strip())) for it in re.split(r"\\item\b", m.group(2))[1:] if it.strip()), body)

    blocks: List[_ir.DocBlock] = []
    footnotes: List[_ir.FootnoteItem] = []
    for s in (c.strip() for c in re.split(r"\r?\n\s*\r?\n", body) if c.strip() and c.strip() not in {r"\maketitle", r"\tableofcontents"}):
        if s in tokens:
            blocks.append(tokens[s])
            continue
        if m_sec := _LATEX_SEC_RE.match(s):
            sec_title, rest_idx = _brace_arg(s, s.index("{"))
            blocks.append(_ir.DocBlock(f"heading_{min(4, 1 + m_sec.group(0).count('sub'))}", text=" ".join(sec_title.split()).strip()))
            if not (s := s[rest_idx:].strip()):
                continue
        txt, runs = _latex_footnotes(s, footnotes)
        if txt:
            blocks.append(_ir.DocBlock(_ir.BlockType.PARAGRAPH, text=txt, runs=runs))
    return _ir.CanonicalDocument(metadata=_ir.DocumentMetadata(title=doc_title, authors=[author] if author else [], source_path=str(p), source_type="latex", pipeline_used="ingestors:latex"), blocks=blocks, footnotes=footnotes)


def _bib_fields(body: str) -> Dict[str, str]:
    out, i, n = {}, 0, len(body)
    while i < n:
        if not (m := re.match(r"\s*([A-Za-z0-9_-]+)\s*=\s*", body[i:])):
            i += 1
            continue
        key, i = m.group(1).lower(), i + m.end()
        if i >= n:
            break
        if body[i] == "{":
            val, i = _brace_arg(body, i)
        else:
            j = next((k for k in range(i + (body[i] == '"'), n) if ((body[k] == '"' and body[k - 1] != "\\") if body[i] == '"' else (body[k] in ",\r\n}"))), n)
            val, i = (body[i + 1 : j], j + 1) if body[i] == '"' else (body[i:j].strip(), j)
        out[key] = " ".join(val.split()).strip()
        while i < n and body[i] in " ,\r\n\t":
            i += 1
    return out


def parse_bibtex_file(path: Path, *, title: str = "") -> _ir.CanonicalDocument:
    """Parse BibTeX (`.bib`) entries into a table, callouts, and `metadata.extra['citations_parsed']`."""
    p = Path(path).resolve()
    raw, entries, pos = p.read_text(encoding="utf-8", errors="replace"), [], 0
    while m := _BIB_HEAD_RE.search(raw, pos):
        etype, ckey = m.group(1).lower(), m.group(2).strip()
        oi = m.start() + (m.group(0).find("{") if "{" in m.group(0) else m.group(0).find("("))
        if etype in {"comment", "preamble", "string"} or oi < 0:
            pos = m.end()
            continue
        inner, end_pos = _brace_arg(raw, oi) if raw[oi] == "{" else (raw[m.end() : raw.find(")", m.end())], raw.find(")", m.end()) + 1)
        pos = max(m.end(), end_pos)
        entries.append({"entry_type": etype, "cite_key": ckey, **_bib_fields(inner.split(",", 1)[1] if "," in inner else "")})
    blocks: List[_ir.DocBlock] = []
    if entries:
        rows = [["Cite Key", "Type", "Author", "Year", "Title", "Venue / DOI"], *[[e.get("cite_key", ""), e.get("entry_type", ""), e.get("author", ""), e.get("year", ""), e.get("title", ""), e.get("journal") or e.get("booktitle") or e.get("publisher") or e.get("doi") or ""] for e in entries]]
        blocks = [_ir.DocBlock(_ir.BlockType.TABLE, table_data=_ir.TableData("bibtex_entries", rows, caption=title or p.stem)), *[_ir.DocBlock(_ir.BlockType.CALLOUT, callout_kind="note", text=f"[{e.get('cite_key', '')}] ({e.get('entry_type', '')}) {e.get('author', '')} ({e.get('year', '')}). {e.get('title', '')}. {e.get('journal') or e.get('booktitle') or e.get('publisher') or e.get('doi') or ''}".strip()) for e in entries]]
    return _ir.CanonicalDocument(metadata=_ir.DocumentMetadata(title=title or p.stem, source_path=str(p), source_type="bibtex", pipeline_used="ingestors:bibtex", extra={"citations_parsed": entries, "citation_count": len(entries)}), blocks=blocks)


def parse_legacy_ebook_or_ole(path: Path, kind: str, *, title: str = "") -> _ir.CanonicalDocument:
    """Delegate legacy ebooks (`.djvu`, `.mobi`, `.fb2`) and OLE (`.doc`, `.ppt`, `.xls`) to L2 `media.readers`."""
    p, k = Path(path).resolve(), kind.strip().lower().lstrip(".")
    res = {"djvu": read_djvu_file, "mobi": read_mobi_file, "azw3": read_mobi_file, "fb2": read_fb2_file}.get(k, read_ole_legacy_file)(p)
    meta, text = res.get("metadata") or {}, str(res.get("text") or "").strip()
    blocks = [_ir.DocBlock(_ir.BlockType.PARAGRAPH, text=pr.strip()) for pr in re.split(r"\r?\n\s*\r?\n", text) if pr.strip()] or [
        _ir.DocBlock(_ir.BlockType.CALLOUT, callout_kind="note", text=f"Tệp {k.upper()} `{p.name}` (status={res.get('status', 'empty')}{', flags=' + ', '.join(res.get('flags') or ()) if res.get('flags') else ''}).")
    ]
    return _ir.CanonicalDocument(metadata=_ir.DocumentMetadata(title=title or str(meta.get("title") or "") or p.stem, authors=[str(meta["author"])] if meta.get("author") else [], language=str(meta.get("language") or "vi"), source_path=str(p), source_type=k, pipeline_used=f"ingestors:{k}", extra={"reader_status": res.get("status", "ok"), "reader_flags": list(res.get("flags") or []), "outline": list(res.get("outline") or [])}), blocks=blocks)


def split_multipage_tiff_frames(path: Path, out_dir: Path) -> List[Path]:
    """Split a multi-page `.tiff` into PNG frames when Pillow is installed; otherwise return `[path]`."""
    p = Path(path).resolve()
    if not p.is_file():
        return [p]
    try:
        from PIL import Image  # type: ignore

        with Image.open(p) as img:
            if (n_frames := int(getattr(img, "n_frames", 1) or 1)) <= 1:
                return [p]
            dest = Path(out_dir).resolve()
            dest.mkdir(parents=True, exist_ok=True)
            saved: List[Path] = []
            for idx in range(n_frames):
                img.seek(idx)
                fp = dest / f"{p.stem}_page_{idx + 1:04d}.png"
                img.convert("RGB").save(fp, format="PNG")
                saved.append(fp)
            return saved or [p]
    except Exception:
        return [p]


def _jats_table_block(tw_el: ET.Element, tbl_idx: int) -> Optional[_ir.DocBlock]:
    lbl = next((_nfc(_clean(c)) for c in tw_el if _local(c.tag) == "label" and _clean(c)), "")
    cap_txt = next((_nfc(_clean(c)) for c in tw_el if _local(c.tag) == "caption" and _clean(c)), "")
    caption = " - ".join(x for x in (lbl, cap_txt) if x) or f"Table {tbl_idx}"
    tbl_el = next((el for el in tw_el.iter() if _local(el.tag) == "table"), None)
    if tbl_el is None:
        return None
    rows: List[List[str]] = []
    for tr in tbl_el.iter():
        if _local(tr.tag) != "tr":
            continue
        cells = [_nfc(_clean(td)) for td in tr if _local(td.tag) in {"th", "td"}]
        if any(cells):
            rows.append(cells)
    if not rows:
        return None
    mc = max(len(r) for r in rows)
    norm_rows = [r + [""] * (mc - len(r)) for r in rows]
    return _ir.DocBlock(_ir.BlockType.TABLE, table_data=_ir.TableData(f"jats_tbl_{tbl_idx}", norm_rows, caption=caption))


def _jats_collect_body(parent: ET.Element, blocks: List[_ir.DocBlock], tbl_counter: List[int], level: int = 1) -> None:
    for child in parent:
        ln = _local(child.tag)
        if ln == "sec":
            sec_title = next((_nfc(_clean(c)) for c in child if _local(c.tag) == "title" and _clean(c)), "")
            if sec_title:
                blocks.append(_ir.DocBlock(f"heading_{min(4, max(1, level))}", text=sec_title))
            _jats_collect_body(child, blocks, tbl_counter, level=level + 1)
        elif ln == "p":
            tex_nodes = [_nfc(_clean(tm)) for tm in child.iter() if _local(tm.tag) == "tex-math" and _clean(tm)]
            txt = _nfc(_clean(child))
            if txt:
                blocks.append(_ir.DocBlock(_ir.BlockType.PARAGRAPH, text=txt))
            blocks.extend(_ir.DocBlock(_ir.BlockType.EQUATION, text=tx, formula_data=_ir.FormulaData(raw=tx, latex=tx)) for tx in tex_nodes)
        elif ln in {"disp-formula", "tex-math"}:
            tex_el = next((e for e in child.iter() if _local(e.tag) == "tex-math"), child)
            expr = _nfc(_clean(tex_el))
            if expr:
                blocks.append(_ir.DocBlock(_ir.BlockType.EQUATION, text=expr, formula_data=_ir.FormulaData(raw=expr, latex=expr)))
        elif ln == "table-wrap":
            tbl_counter[0] += 1
            if (tbl_blk := _jats_table_block(child, tbl_counter[0])) is not None:
                blocks.append(tbl_blk)
        elif ln == "list":
            ltype = _attr(child, "list-type", "").lower()
            btype = _ir.BlockType.NUMBERED_ITEM if ltype in {"order", "alpha-lower", "roman-lower"} else _ir.BlockType.LIST_ITEM
            blocks.extend(_ir.DocBlock(btype, text=_nfc(t)) for li in child if _local(li.tag) == "list-item" and (t := _clean(li)))
        elif ln == "disp-quote" and (qt := _nfc(_clean(child))):
            blocks.append(_ir.DocBlock(_ir.BlockType.BLOCKQUOTE, text=qt, italic=True))
        elif ln in {"code", "preformat"} and (cd := _nfc("".join(child.itertext()).strip())):
            blocks.append(_ir.DocBlock(_ir.BlockType.CODE, text=cd, language=_attr(child, "language", "text")))


def _jats_extract_refs(root: ET.Element) -> Tuple[List[Dict[str, Any]], List[str]]:
    parsed: List[Dict[str, Any]] = []
    plain: List[str] = []
    for idx, ref_el in enumerate((e for e in root.iter() if _local(e.tag) == "ref"), 1):
        rid = _attr(ref_el, "id", f"ref_{idx}")
        cit_el = next((c for c in ref_el.iter() if _local(c.tag) in {"element-citation", "mixed-citation"}), ref_el)
        title_s = next((_nfc(_clean(c)) for c in cit_el.iter() if _local(c.tag) == "article-title" and _clean(c)), "")
        source_s = next((_nfc(_clean(c)) for c in cit_el.iter() if _local(c.tag) == "source" and _clean(c)), "")
        year_s = next((_nfc(_clean(c)) for c in cit_el.iter() if _local(c.tag) == "year" and _clean(c)), "")
        doi_s = next((_nfc(_clean(c)) for c in cit_el.iter() if _local(c.tag) == "pub-id" and _attr(c, "pub-id-type") == "doi"), "")
        authors = [
            _nfc(" ".join(x for x in (next((_clean(g) for g in nm if _local(g.tag) == "given-names"), ""), next((_clean(s) for s in nm if _local(s.tag) == "surname"), "")) if x))
            for nm in cit_el.iter() if _local(nm.tag) == "name"
        ]
        authors = [a for a in authors if a] or [_nfc(_clean(sn)) for sn in cit_el.iter() if _local(sn.tag) == "string-name" and _clean(sn)]
        full_text = _nfc(_clean(cit_el))
        if not full_text:
            continue
        plain.append(full_text)
        parsed.append({"cite_key": rid, "entry_type": "article", "title": title_s or full_text[:180], "authors": authors, "year": year_s, "journal": source_s, "doi": doi_s})
    return parsed, plain


def parse_jats_xml(path_or_text: Union[Path, str], *, title: str = "") -> _ir.CanonicalDocument:
    """Parse PubMed Central / SciELO JATS XML `<article>` into `CanonicalDocument` (DTD/entity-bomb safe)."""
    root, src_path = _safe_parse_xml(path_or_text)
    article = root if _local(root.tag).lower() == "article" else next((e for e in root.iter() if _local(e.tag).lower() == "article"), None)
    if article is None:
        raise ValueError(f"Expected JATS <article> root element, got <{_local(root.tag)}>.")
    art_meta = next((e for e in article.iter() if _local(e.tag) == "article-meta"), None)
    doc_title = title
    authors: List[str] = []
    keywords: List[str] = []
    pub_date, doi = "", ""
    if art_meta is not None:
        if not doc_title:
            doc_title = next((_nfc(_clean(e)) for e in art_meta.iter() if _local(e.tag) == "article-title" and _clean(e)), "")
        for contrib in (e for e in art_meta.iter() if _local(e.tag) == "contrib" and _attr(e, "contrib-type", "author") == "author"):
            gn = next((_clean(e) for e in contrib.iter() if _local(e.tag) == "given-names" and _clean(e)), "")
            sn = next((_clean(e) for e in contrib.iter() if _local(e.tag) == "surname" and _clean(e)), "")
            full = _nfc(" ".join(x for x in (gn, sn) if x) or next((_clean(e) for e in contrib.iter() if _local(e.tag) == "string-name" and _clean(e)), ""))
            if full:
                authors.append(full)
        keywords = [_nfc(_clean(k)) for k in art_meta.iter() if _local(k.tag) == "kwd" and _clean(k)]
        doi = next((_nfc(_clean(e)) for e in art_meta.iter() if _local(e.tag) == "article-id" and _attr(e, "pub-id-type") == "doi"), "")
        pd = next((e for e in art_meta.iter() if _local(e.tag) == "pub-date"), None)
        if pd is not None:
            pub_date = "-".join(x for tag in ("year", "month", "day") if (x := next((_clean(c) for c in pd if _local(c.tag) == tag and _clean(c)), "")))
    journal = next((_nfc(_clean(e)) for e in article.iter() if _local(e.tag) in {"journal-title", "publisher-name"} and _clean(e)), "")

    blocks: List[_ir.DocBlock] = []
    tbl_counter = [0]
    if art_meta is not None and (abs_el := next((e for e in art_meta.iter() if _local(e.tag) == "abstract"), None)) is not None:
        blocks.append(_ir.DocBlock(_ir.BlockType.HEADING_1, text="Abstract"))
        _jats_collect_body(abs_el, blocks, tbl_counter, level=2)
    if (body_el := next((e for e in article if _local(e.tag) == "body"), None)) is not None:
        _jats_collect_body(body_el, blocks, tbl_counter, level=1)
    cits_parsed, cits_plain = _jats_extract_refs(article)
    if cits_plain:
        blocks.append(_ir.DocBlock(_ir.BlockType.HEADING_1, text="References"))
        blocks.extend(_ir.DocBlock(_ir.BlockType.LIST_ITEM, text=c) for c in cits_plain)
    lang = _attr(article, "lang", "en") or "en"
    fallback_title = src_path.stem if src_path else "JATS Article"
    return _ir.CanonicalDocument(
        metadata=_ir.DocumentMetadata(
            title=doc_title or fallback_title, authors=authors, publisher=journal, date=pub_date, language=lang,
            keywords=keywords, source_path=str(src_path or "<jats_xml>"), source_type="jats_xml", pipeline_used="ingestors:jats_xml",
            extra={"doi": doi, "citations_parsed": cits_parsed, "citations": cits_plain},
        ),
        blocks=blocks,
    )


def _tei_para_with_notes(el: ET.Element, footnotes: List[_ir.FootnoteItem]) -> Tuple[str, List[_ir.InlineRun]]:
    runs: List[_ir.InlineRun] = []

    def _walk(node: ET.Element) -> None:
        if _local(node.tag) == "note":
            if body := _nfc(_clean(node)):
                fid = _attr(node, "n", str(len(footnotes) + 1))
                footnotes.append(_ir.FootnoteItem(footnote_id=fid, text=body))
                runs.append(_ir.InlineRun(text=f"[{fid}]", superscript=True, footnote_ref=fid))
            return
        if _local(node.tag) == "formula":
            expr = _nfc(_clean(node))
            if expr:
                runs.append(_ir.InlineRun(text=expr, latex=expr, math_kind="inline_math"))
            return
        if node.text:
            runs.append(_ir.InlineRun(text=_nfc(node.text)))
        for ch in node:
            _walk(ch)
            if ch.tail:
                runs.append(_ir.InlineRun(text=_nfc(ch.tail)))

    _walk(el)
    return " ".join("".join(r.text for r in runs).split()).strip(), [r for r in runs if r.text]


def _tei_add_bibl(el: ET.Element, cits_parsed: List[Dict[str, Any]], cits_plain: List[str]) -> None:
    nodes = [el] if _local(el.tag) in {"bibl", "biblStruct"} else [c for c in el if _local(c.tag) in {"bibl", "biblStruct"}]
    for node in nodes:
        if bt := _nfc(_clean(node)):
            cits_plain.append(bt)
            cits_parsed.append({"cite_key": _attr(node, "id", f"tei_bibl_{len(cits_plain)}"), "entry_type": "misc", "title": bt[:200], "authors": [], "year": ""})


def _tei_table_block(el: ET.Element, seq: int) -> Optional[_ir.DocBlock]:
    rows = [r for r in ([[_nfc(_clean(c)) for c in row if _local(c.tag) == "cell"] for row in el if _local(row.tag) == "row"]) if any(r)]
    if not rows:
        return None
    mc = max(len(r) for r in rows)
    return _ir.DocBlock(_ir.BlockType.TABLE, table_data=_ir.TableData(f"tei_tbl_{seq}", [r + [""] * (mc - len(r)) for r in rows]))


def _tei_collect_body(
    parent: ET.Element,
    blocks: List[_ir.DocBlock],
    footnotes: List[_ir.FootnoteItem],
    cits_parsed: List[Dict[str, Any]],
    cits_plain: List[str],
    level: int = 1,
) -> None:
    for child in parent:
        ln = _local(child.tag)
        if ln == "div":
            if hd := next((_nfc(_clean(c)) for c in child if _local(c.tag) == "head" and _clean(c)), ""):
                blocks.append(_ir.DocBlock(f"heading_{min(4, max(1, level))}", text=hd))
            _tei_collect_body(child, blocks, footnotes, cits_parsed, cits_plain, level=level + 1)
        elif ln == "head" and level == 1 and (hd := _nfc(_clean(child))):
            blocks.append(_ir.DocBlock(_ir.BlockType.HEADING_1, text=hd))
        elif ln == "p":
            txt, runs = _tei_para_with_notes(child, footnotes)
            if txt:
                blocks.append(_ir.DocBlock(_ir.BlockType.PARAGRAPH, text=txt, runs=runs))
        elif ln == "note" and (nt := _nfc(_clean(child))):
            fid = _attr(child, "n", str(len(footnotes) + 1))
            footnotes.append(_ir.FootnoteItem(footnote_id=fid, text=nt))
            blocks.append(_ir.DocBlock(_ir.BlockType.FOOTNOTE, text=nt, footnote_id=fid))
        elif ln == "formula" and (expr := _nfc(_clean(child))):
            blocks.append(_ir.DocBlock(_ir.BlockType.EQUATION, text=expr, formula_data=_ir.FormulaData(raw=expr, latex=expr)))
        elif ln in {"quote", "cit"} and (qt := _nfc(_clean(child))):
            blocks.append(_ir.DocBlock(_ir.BlockType.BLOCKQUOTE, text=qt, italic=True))
        elif ln == "list":
            blocks.extend(_ir.DocBlock(_ir.BlockType.LIST_ITEM, text=_nfc(t)) for it in child if _local(it.tag) == "item" and (t := _clean(it)))
        elif ln in {"bibl", "biblStruct", "listBibl"}:
            _tei_add_bibl(child, cits_parsed, cits_plain)
        elif ln == "table" and (tbl_b := _tei_table_block(child, len(blocks) + 1)) is not None:
            blocks.append(tbl_b)


def parse_tei_xml(path_or_text: Union[Path, str], *, title: str = "") -> _ir.CanonicalDocument:
    """Parse TEI P5 `<TEI>` XML into `CanonicalDocument` (DTD/entity-bomb safe)."""
    root, src_path = _safe_parse_xml(path_or_text)
    if _local(root.tag).lower() not in {"tei", "teicorpus"}:
        raise ValueError(f"Expected TEI <TEI> root element, got <{_local(root.tag)}>.")
    hdr = next((e for e in root.iter() if _local(e.tag) == "teiHeader"), None)
    doc_title, publisher, pub_date, lang = title, "", "", "en"
    authors: List[str] = []
    if hdr is not None:
        if not doc_title:
            doc_title = next((_nfc(_clean(e)) for e in hdr.iter() if _local(e.tag) == "title" and _clean(e)), "")
        authors = [_nfc(_clean(a)) for a in hdr.iter() if _local(a.tag) == "author" and _clean(a)]
        publisher = next((_nfc(_clean(e)) for e in hdr.iter() if _local(e.tag) == "publisher" and _clean(e)), "")
        pub_date = next((_nfc(_clean(e)) for e in hdr.iter() if _local(e.tag) == "date" and _clean(e)), "")
        lang = next((_attr(e, "ident") for e in hdr.iter() if _local(e.tag) == "language" and _attr(e, "ident")), "") or _attr(root, "lang", "en") or "en"

    blocks: List[_ir.DocBlock] = []
    footnotes: List[_ir.FootnoteItem] = []
    cits_parsed: List[Dict[str, Any]] = []
    cits_plain: List[str] = []
    body_el = next((e for e in root.iter() if _local(e.tag) == "body"), None)
    if body_el is not None:
        _tei_collect_body(body_el, blocks, footnotes, cits_parsed, cits_plain, level=1)
    back_el = next((e for e in root.iter() if _local(e.tag) == "back"), None)
    if back_el is not None:
        _tei_collect_body(back_el, blocks, footnotes, cits_parsed, cits_plain, level=1)
    if cits_plain:
        blocks.append(_ir.DocBlock(_ir.BlockType.HEADING_1, text="Bibliography"))
        blocks.extend(_ir.DocBlock(_ir.BlockType.LIST_ITEM, text=c) for c in cits_plain)
    fallback_title = src_path.stem if src_path else "TEI Document"
    return _ir.CanonicalDocument(
        metadata=_ir.DocumentMetadata(
            title=doc_title or fallback_title, authors=authors, publisher=publisher, date=pub_date, language=lang,
            source_path=str(src_path or "<tei_xml>"), source_type="tei_xml", pipeline_used="ingestors:tei_xml",
            extra={"citations_parsed": cits_parsed, "citations": cits_plain},
        ),
        blocks=blocks, footnotes=footnotes,
    )


__all__ = [
    "parse_bibtex_file", "parse_jats_xml", "parse_jupyter_ipynb", "parse_latex_source",
    "parse_legacy_ebook_or_ole", "parse_opendocument_odp", "parse_opendocument_ods",
    "parse_opendocument_odt", "parse_tei_xml", "split_multipage_tiff_frames",
]
