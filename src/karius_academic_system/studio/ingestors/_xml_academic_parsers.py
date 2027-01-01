"""Safe XML & Academic JATS / TEI P5 Parsers (`_xml_academic_parsers.py`, L3)."""

from __future__ import annotations

import re
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from karius_academic_system.studio.core import ir as _ir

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


def _jats_append_leaf(child: ET.Element, ln: str, blocks: List[_ir.DocBlock], tbl_counter: List[int]) -> None:
    if ln in {"disp-formula", "tex-math"}:
        tex_el = next((e for e in child.iter() if _local(e.tag) == "tex-math"), child)
        if expr := _nfc(_clean(tex_el)):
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
            if txt := _nfc(_clean(child)):
                blocks.append(_ir.DocBlock(_ir.BlockType.PARAGRAPH, text=txt))
            blocks.extend(_ir.DocBlock(_ir.BlockType.EQUATION, text=tx, formula_data=_ir.FormulaData(raw=tx, latex=tx)) for tx in tex_nodes)
        else:
            _jats_append_leaf(child, ln, blocks, tbl_counter)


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
            if expr := _nfc(_clean(node)):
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


def _tei_append_leaf(
    child: ET.Element,
    ln: str,
    blocks: List[_ir.DocBlock],
    footnotes: List[_ir.FootnoteItem],
    cits_parsed: List[Dict[str, Any]],
    cits_plain: List[str],
) -> None:
    if ln == "note" and (nt := _nfc(_clean(child))):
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
        else:
            _tei_append_leaf(child, ln, blocks, footnotes, cits_parsed, cits_plain)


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
