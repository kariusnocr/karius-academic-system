"""Pure-Python OOXML Readers (DOCX with native OMML `<m:oMath>`/`<m:oMathPara>`, PPTX, XLSX) — L2."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from karius_academic_system.media.readers.text import (
    _clean_whitespace,
    _err,
    _normalize_extracted_text,
    _res,
    _xml_local_name,
    compute_text_stats,
)

OMML_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
MAX_READER_ZIP_ENTRY_BYTES = 32 * 1024 * 1024
_ENDS_LATEX_WORD_RE = re.compile(r"\\[A-Za-z]+$")
_STARTS_ALNUM_RE = re.compile(r"^[A-Za-z0-9]")

_UNICODE_MATH_TO_LATEX: Dict[str, str] = {
    "α": r"\alpha", "β": r"\beta", "γ": r"\gamma", "δ": r"\delta", "ε": r"\varepsilon", "ϵ": r"\epsilon",
    "ζ": r"\zeta", "η": r"\eta", "θ": r"\theta", "ι": r"\iota", "κ": r"\kappa", "λ": r"\lambda",
    "μ": r"\mu", "ν": r"\nu", "ξ": r"\xi", "π": r"\pi", "ρ": r"\rho", "σ": r"\sigma", "τ": r"\tau",
    "υ": r"\upsilon", "φ": r"\varphi", "ϕ": r"\phi", "χ": r"\chi", "ψ": r"\psi", "ω": r"\omega",
    "Γ": r"\Gamma", "Δ": r"\Delta", "Θ": r"\Theta", "Λ": r"\Lambda", "Ξ": r"\Xi", "Π": r"\Pi",
    "Σ": r"\Sigma", "Φ": r"\Phi", "Ψ": r"\Psi", "Ω": r"\Omega",
    "±": r"\pm", "∓": r"\mp", "×": r"\times", "÷": r"\div", "·": r"\cdot", "≤": r"\le", "≥": r"\ge",
    "≠": r"\ne", "≈": r"\approx", "≡": r"\equiv", "∞": r"\infty", "∂": r"\partial", "∇": r"\nabla",
    "∈": r"\in", "∉": r"\notin", "⊂": r"\subset", "⊆": r"\subseteq", "∪": r"\cup", "∩": r"\cap",
    "∀": r"\forall", "∃": r"\exists", "→": r"\to", "←": r"\leftarrow", "↔": r"\leftrightarrow",
    "⇒": r"\Rightarrow", "⇔": r"\Leftrightarrow", "⇌": r"\rightleftharpoons", "∅": r"\emptyset",
    "ℝ": r"\mathbb{R}", "ℕ": r"\mathbb{N}", "ℤ": r"\mathbb{Z}", "ℚ": r"\mathbb{Q}", "ℂ": r"\mathbb{C}",
    "ℍ": r"\mathbb{H}", "ℙ": r"\mathbb{P}", "𝔼": r"\mathbb{E}", "¬": r"\lnot", "∧": r"\land", "∨": r"\lor", "°": r"^\circ",
    "ℏ": r"\hbar", "ℓ": r"\ell", "†": r"\dagger", "⊕": r"\oplus", "⊗": r"\otimes",
    "∝": r"\propto", "∼": r"\sim", "↦": r"\mapsto", "⟨": r"\langle", "⟩": r"\rangle", "−": "-",
}
_NARY_MAP: Dict[str, str] = {
    "∑": r"\sum", "∏": r"\prod", "∫": r"\int", "∬": r"\iint", "∭": r"\iiint", "∮": r"\oint", "⋃": r"\bigcup", "⋂": r"\bigcap",
}
_ACCENT_MAP: Dict[str, str] = {
    "\u20d7": r"\vec", "\u0302": r"\hat", "^": r"\hat", "\u0304": r"\bar", "\u0305": r"\overline",
    "¯": r"\bar", "\u0303": r"\tilde", "~": r"\tilde", "\u0307": r"\dot", "\u0308": r"\ddot",
}
_MATH_FUNCS = frozenset({
    "sin", "cos", "tan", "cot", "sec", "csc", "arcsin", "arccos", "arctan",
    "sinh", "cosh", "tanh", "log", "ln", "exp", "lim", "sup", "inf", "max", "min", "det",
    "dim", "ker", "arg", "gcd", "deg",
})


def _omml_child(el: ET.Element, name: str) -> Optional[ET.Element]:
    return next((c for c in el if _xml_local_name(c.tag) == name), None)


def _omml_val(el: Optional[ET.Element], default: str = "") -> str:
    if el is None:
        return default
    val = el.attrib.get(f"{{{OMML_NS}}}val")
    if val is None:
        val = el.attrib.get("val")
    return default if val is None else val


def _read_zip_entry_bounded(zf: zipfile.ZipFile, name: str, max_bytes: int = MAX_READER_ZIP_ENTRY_BYTES) -> bytes:
    info = zf.getinfo(name)
    if info.file_size > max_bytes:
        raise ValueError(f"ZIP entry `{name}` exceeds max allowed size ({max_bytes} bytes).")
    with zf.open(info, "r") as fh:
        data = fh.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError(f"ZIP entry `{name}` payload exceeds max allowed size ({max_bytes} bytes).")
    return data


def _join_latex_tokens(parts: Sequence[str]) -> str:
    acc = ""
    for part in parts:
        if not part:
            continue
        acc = f"{acc} {part}" if (acc and _ENDS_LATEX_WORD_RE.search(acc) and _STARTS_ALNUM_RE.match(part)) else (acc + part)
    return acc


def _unicode_math_to_latex(raw: str) -> str:
    return _join_latex_tokens([_UNICODE_MATH_TO_LATEX.get(ch, ch) for ch in raw])


def _wrap_script(s: str) -> str:
    st = s.strip()
    return st if len(st) == 1 and st.isalnum() else f"{{{st}}}"


def _omml_children(el: Optional[ET.Element]) -> str:
    return "" if el is None else _join_latex_tokens([omml_element_to_latex(c) for c in el])


def _omml_nary_to_latex(el: ET.Element) -> str:
    pr = _omml_child(el, "naryPr")
    chr_val = _omml_val(_omml_child(pr, "chr") if pr is not None else None, "∫")
    op = _NARY_MAP.get(chr_val, _unicode_math_to_latex(chr_val) or r"\int")
    sub = _omml_children(_omml_child(el, "sub")).strip()
    sup = _omml_children(_omml_child(el, "sup")).strip()
    body = _omml_children(_omml_child(el, "e")).strip()
    s_sub = f"_{_wrap_script(sub)}" if sub else ""
    s_sup = f"^{_wrap_script(sup)}" if sup else ""
    s_body = f" {body}" if body else ""
    return f"{op}{s_sub}{s_sup}{s_body}"


def _omml_has_aln(el: ET.Element, prop_tag: str) -> bool:
    pr = _omml_child(el, prop_tag)
    return pr is not None and _omml_child(pr, "aln") is not None


def _omml_eqarr_rows(el: ET.Element) -> List[str]:
    rows: List[str] = []
    for row_e in el:
        if _xml_local_name(row_e.tag) != "e":
            continue
        parts: List[str] = []
        for child in row_e:
            ctag = _xml_local_name(child.tag)
            if ctag == "r" and _omml_has_aln(child, "rPr"):
                txt = _join_latex_tokens([_unicode_math_to_latex(c.text or "") for c in child if _xml_local_name(c.tag) == "t"])
                parts.append(f" & {txt}" if txt else " & ")
            elif ctag == "box" and _omml_has_aln(child, "boxPr"):
                parts.append(f" & {_omml_children(_omml_child(child, 'e'))}")
            else:
                parts.append(omml_element_to_latex(child))
        row_s = re.sub(r"[ \t]{2,}", " ", _join_latex_tokens(parts)).strip()
        if row_s:
            rows.append(row_s)
    return rows


def _omml_script_to_latex(tag: str, el: ET.Element) -> str:
    base = _omml_children(_omml_child(el, "e")).strip()
    sub = _omml_children(_omml_child(el, "sub")).strip()
    sup = _omml_children(_omml_child(el, "sup")).strip()
    if tag == "sSup":
        return f"{base}^{_wrap_script(sup)}"
    if tag == "sSub":
        return f"{base}_{_wrap_script(sub)}"
    if tag == "sSubSup":
        return f"{base}_{_wrap_script(sub)}^{_wrap_script(sup)}"
    return f"{{}}{f'_{_wrap_script(sub)}' if sub else ''}{f'^{_wrap_script(sup)}' if sup else ''}{base}"


def _omml_delim_or_matrix(tag: str, el: ET.Element) -> str:
    if tag == "m":
        rows = [" & ".join(_omml_children(e).strip() for e in mr if _xml_local_name(e.tag) == "e") for mr in el if _xml_local_name(mr.tag) == "mr"]
        return r"\begin{matrix} " + r" \\ ".join(rows) + r" \end{matrix}"
    if tag == "eqArr":
        return r"\begin{aligned} " + r" \\ ".join(_omml_eqarr_rows(el)) + r" \end{aligned}"
    pr = _omml_child(el, "dPr")
    beg = _omml_val(_omml_child(pr, "begChr") if pr is not None else None, "(")
    end = _omml_val(_omml_child(pr, "endChr") if pr is not None else None, ")")
    sep = _omml_val(_omml_child(pr, "sepChr") if pr is not None else None, ",")
    e_elems = [e for e in el if _xml_local_name(e.tag) == "e"]
    if beg == "{" and end == "" and len(e_elems) == 1:
        eq_arr = _omml_child(e_elems[0], "eqArr")
        if eq_arr is not None:
            return r"\begin{cases} " + r" \\ ".join(_omml_eqarr_rows(eq_arr)) + r" \end{cases}"
    lb = rf"\{beg}" if beg in {"{", "}"} else (_unicode_math_to_latex(beg) if beg else ".")
    rb = rf"\{end}" if end in {"{", "}"} else (_unicode_math_to_latex(end) if end else ".")
    joiner = f" {sep} " if sep == "|" else f"{sep} "
    inner = joiner.join(_omml_children(e).strip() for e in e_elems)
    left_d, right_d = rf"\left{lb}", rf"\right{rb}"
    body = _join_latex_tokens((left_d, inner))
    if inner and (_ENDS_LATEX_WORD_RE.search(lb) or _ENDS_LATEX_WORD_RE.search(rb)):
        return f"{body} {right_d}"
    return _join_latex_tokens((body, right_d))


def _omml_styled_or_func(tag: str, el: ET.Element) -> Optional[str]:
    if tag == "rad":
        deg, body = _omml_children(_omml_child(el, "deg")).strip(), _omml_children(_omml_child(el, "e")).strip()
        return rf"\sqrt[{deg}]{{{body}}}" if deg else rf"\sqrt{{{body}}}"
    if tag == "acc":
        pr = _omml_child(el, "accPr")
        cmd = _ACCENT_MAP.get(_omml_val(_omml_child(pr, "chr") if pr is not None else None, "\u0302"), r"\hat")
        return rf"{cmd}{{{_omml_children(_omml_child(el, 'e')).strip()}}}"
    if tag == "bar":
        return rf"\overline{{{_omml_children(_omml_child(el, 'e')).strip()}}}"
    if tag == "func":
        fn, arg = _omml_children(_omml_child(el, "fName")).strip(), _omml_children(_omml_child(el, "e")).strip()
        prefix = f"\\{fn}" if fn in _MATH_FUNCS else fn
        return f"{prefix} {arg}".strip()
    return None


def omml_element_to_latex(el: ET.Element) -> str:
    """Pure-Python L2 converter for Word OOXML OMML nodes (`<m:oMath>`, `<m:oMathPara>`, `<m:eqArr>`, etc.) to LaTeX."""
    tag = _xml_local_name(el.tag)
    if tag == "oMathPara":
        return " ".join(p for c in el if (p := omml_element_to_latex(c).strip()))
    if tag in {"oMath", "e", "num", "den", "sub", "sup", "deg", "fName", "lim", "box"}:
        return _omml_children(_omml_child(el, "e") if tag == "box" else el)
    if tag == "r":
        return _join_latex_tokens([_unicode_math_to_latex(c.text or "") for c in el if _xml_local_name(c.tag) == "t"])
    if tag == "t":
        return _unicode_math_to_latex(el.text or "")
    if tag == "f":
        return rf"\frac{{{_omml_children(_omml_child(el, 'num')).strip()}}}{{{_omml_children(_omml_child(el, 'den')).strip()}}}"
    if tag in {"sSup", "sSub", "sSubSup", "sPre"}:
        return _omml_script_to_latex(tag, el)
    if tag == "nary":
        return _omml_nary_to_latex(el)
    if tag in {"m", "d", "eqArr"}:
        return _omml_delim_or_matrix(tag, el)
    if (styled := _omml_styled_or_func(tag, el)) is not None:
        return styled
    return _omml_children(el)


def _parse_ooxml_core_and_app(zf: zipfile.ZipFile) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    meta: Dict[str, Any] = {}
    app_stats: Dict[str, Any] = {}
    core_map = {
        "title": "title", "creator": "author", "author": "author", "subject": "subject",
        "description": "description", "keywords": "keywords", "created": "created", "modified": "modified",
    }
    if "docProps/core.xml" in zf.namelist():
        try:
            for el in ET.fromstring(_read_zip_entry_bounded(zf, "docProps/core.xml")).iter():
                ln, val = _xml_local_name(el.tag).lower(), _clean_whitespace(el.text or "")
                if val and ln in core_map:
                    meta[core_map[ln]] = val
        except Exception:
            pass
    if "docProps/app.xml" in zf.namelist():
        try:
            for el in ET.fromstring(_read_zip_entry_bounded(zf, "docProps/app.xml")).iter():
                ln, val = _xml_local_name(el.tag).lower(), (el.text or "").strip()
                if ln in {"pages", "slides"} and val.isdigit():
                    app_stats[ln] = int(val)
        except Exception:
            pass
    return meta, app_stats


def _col_index_to_letters(idx: int) -> str:
    out: List[str] = []
    n = idx
    while n > 0:
        n, rem = divmod(n - 1, 26)
        out.append(chr(65 + rem))
    return "".join(reversed(out))


def _cell_ref_to_col(ref: str) -> int:
    col = 0
    for ch in ref:
        if ch.isalpha():
            col = col * 26 + (ord(ch.upper()) - 64)
    return max(0, col - 1)


def _parse_docx_p_props(p_el: ET.Element) -> Tuple[str, bool]:
    pstyle, is_list = "", False
    for ppr in p_el:
        if _xml_local_name(ppr.tag) == "pPr":
            for sub in ppr:
                sl = _xml_local_name(sub.tag)
                if sl == "pStyle":
                    pstyle = next((v for k, v in sub.attrib.items() if _xml_local_name(k) == "val"), next(iter(sub.attrib.values()), ""))
                elif sl == "numPr":
                    is_list = True
    return pstyle, is_list


def _extract_docx_paragraph_parts(p_el: ET.Element, equations: List[str]) -> Tuple[List[str], List[str]]:
    plain_parts: List[str] = []
    run_parts: List[str] = []
    for sub in p_el:
        sub_l = _xml_local_name(sub.tag)
        if sub_l == "r":
            r_txt = "".join(t.text or "" for t in sub.iter() if _xml_local_name(t.tag) == "t")
            if not r_txt:
                continue
            plain_parts.append(r_txt)
            props = {_xml_local_name(p.tag) for rpr in sub if _xml_local_name(rpr.tag) == "rPr" for p in rpr}
            b, it = "b" in props, "i" in props
            run_parts.append(f"***{r_txt}***" if (b and it) else (f"**{r_txt}**" if b else (f"*{r_txt}*" if it else r_txt)))
        elif sub_l == "hyperlink":
            if h_txt := "".join(t.text or "" for t in sub.iter() if _xml_local_name(t.tag) == "t"):
                plain_parts.append(h_txt)
                run_parts.append(h_txt)
        elif sub_l == "oMathPara":
            if tex := re.sub(r"[ \t]{2,}", " ", omml_element_to_latex(sub)).strip():
                equations.append(tex)
                disp = f"$${tex}$$"
                plain_parts.append(disp)
                run_parts.append(disp)
        elif sub_l == "oMath" and (tex := re.sub(r"[ \t]{2,}", " ", omml_element_to_latex(sub)).strip()):
            equations.append(tex)
            inl = f"${tex}$"
            plain_parts.append(inl)
            run_parts.append(inl)
    if not plain_parts:
        plain_parts = [t.text for t in p_el.iter() if _xml_local_name(t.tag) == "t" and t.text]
        run_parts = list(plain_parts)
    return plain_parts, run_parts


def _format_docx_paragraph_md(pstyle: str, is_list: bool, md_text: str, md_lines: List[str], md_outline: List[Dict[str, Any]]) -> None:
    low_s = pstyle.lower()
    hm = re.search(r"(?:heading|tieu\s*de|title)\s*([1-4])?", low_s)
    if "title" in low_s and not re.search(r"\d", low_s):
        ch = md_text.strip("* ")
        md_lines.append(f"# {ch}")
        md_outline.append({"level": 1, "title": ch, "line": len(md_lines)})
    elif hm and ("heading" in low_s or "tieu" in low_s):
        lvl, ch = int(hm.group(1) or "1"), md_text.strip("* ")
        md_lines.append(f"{'#' * lvl} {ch}")
        md_outline.append({"level": lvl, "title": ch, "line": len(md_lines)})
    else:
        md_lines.append(f"- {md_text}" if (is_list or "list" in low_s) else md_text)
    md_lines.append("")


def _extract_docx_table_rows(tbl_el: ET.Element, equations: List[str]) -> List[List[str]]:
    rows: List[List[str]] = []
    for tr in tbl_el:
        if _xml_local_name(tr.tag) != "tr":
            continue
        r_cells: List[str] = []
        for tc in tr:
            if _xml_local_name(tc.tag) != "tc":
                continue
            cell_p: List[str] = []
            for p in tc:
                if _xml_local_name(p.tag) == "p":
                    pp, _ = _extract_docx_paragraph_parts(p, equations)
                    txt = _clean_whitespace("".join(pp))
                    if txt:
                        cell_p.append(txt)
            r_cells.append(" ".join(cell_p).strip().replace("|", "\\|"))
        if r_cells:
            rows.append(r_cells)
    return rows


def _append_docx_table_md(t_rows: List[List[str]], md_lines: List[str], paragraphs: List[str]) -> None:
    if not t_rows:
        return
    w = max(len(r) for r in t_rows)
    md_lines.append("| " + " | ".join(t_rows[0] + [""] * (w - len(t_rows[0]))) + " |")
    md_lines.append("| " + " | ".join(["---"] * w) + " |")
    md_lines.extend("| " + " | ".join(r + [""] * (w - len(r))) + " |" for r in t_rows[1:])
    md_lines.append("")
    paragraphs.extend(rp for r in t_rows if (rp := _clean_whitespace(" | ".join(c for c in r if c))))


def _infer_docx_fallback_outline(paragraphs: List[str], plain_outline: List[str]) -> None:
    if plain_outline:
        return
    for ln in paragraphs[:40]:
        if 3 <= len(ln) <= 90 and (ln.isupper() or re.match(r"^(Chương|Phần|Mục|Bài|I+\.|[0-9]+\.)\b", ln, re.I)) and ln not in plain_outline and len(plain_outline) < 20:
            plain_outline.append(ln)


def extract_docx_structured(path: Path) -> Dict[str, Any]:
    """Pure-Python DOCX extractor preserving paragraphs, Markdown, tables, outline, metadata, and native OMML formulas."""
    with zipfile.ZipFile(path, "r") as zf:
        meta, app_stats = _parse_ooxml_core_and_app(zf)
        if "word/document.xml" not in zf.namelist():
            raise ValueError("Tệp `.docx` không chứa `word/document.xml` hợp lệ.")
        root = ET.fromstring(_read_zip_entry_bounded(zf, "word/document.xml"))

    body = next((el for el in root if _xml_local_name(el.tag) == "body"), root)
    paragraphs: List[str] = []
    plain_outline: List[str] = []
    md_lines: List[str] = []
    equations: List[str] = []
    md_outline: List[Dict[str, Any]] = []
    table_count = 0

    for child in body:
        lname = _xml_local_name(child.tag)
        if lname == "p":
            pstyle, is_list = _parse_docx_p_props(child)
            plain_parts, run_parts = _extract_docx_paragraph_parts(child, equations)
            plain_line, md_text = _clean_whitespace("".join(plain_parts)), "".join(run_parts).strip()
            if not plain_line:
                continue
            paragraphs.append(plain_line)
            if any(h in pstyle.lower() for h in ("heading", "title", "tieude", "chuong")) and plain_line not in plain_outline and len(plain_outline) < 40:
                plain_outline.append(plain_line)
            _format_docx_paragraph_md(pstyle, is_list, md_text, md_lines, md_outline)
        elif lname == "oMathPara":
            if tex := re.sub(r"[ \t]{2,}", " ", omml_element_to_latex(child)).strip():
                equations.append(tex)
                paragraphs.append(f"$${tex}$$")
                md_lines.extend([f"$${tex}$$", ""])
        elif lname == "tbl":
            table_count += 1
            _append_docx_table_md(_extract_docx_table_rows(child, equations), md_lines, paragraphs)

    _infer_docx_fallback_outline(paragraphs, plain_outline)
    if not meta.get("title") and plain_outline:
        meta["title"] = plain_outline[0]

    return {
        "metadata": meta, "app_stats": app_stats,
        "merged_metadata": {**meta, **app_stats, "paragraphs": len(paragraphs), "tables": table_count, "equations": len(equations)},
        "paragraphs": paragraphs, "outline": plain_outline, "md_outline": md_outline, "equations": equations,
        "markdown": "\n".join(md_lines).strip() + ("\n" if md_lines else ""), "tables": table_count,
    }


def read_docx_file(path: Path) -> Dict[str, Any]:
    try:
        parsed = extract_docx_structured(path)
    except Exception as e:
        return _err(e)
    norm_text = _normalize_extracted_text("\n".join(parsed["paragraphs"]))
    return _res(
        "ok" if norm_text else "tep_rong",
        metadata=parsed["metadata"],
        stats=compute_text_stats(norm_text, {"paragraphs": len(parsed["paragraphs"]), "equations": len(parsed["equations"]), **parsed["app_stats"]}),
        outline=parsed["outline"],
        text=norm_text,
        flags=[] if norm_text else ["tep_rong"],
    )


def extract_pptx_slides(path: Path) -> Dict[str, Any]:
    with zipfile.ZipFile(path, "r") as zf:
        meta, app_stats = _parse_ooxml_core_and_app(zf)
        slide_names = sorted(
            [n for n in zf.namelist() if re.match(r"^ppt/slides/slide\d+\.xml$", n)],
            key=lambda s: int(re.search(r"(\d+)\.xml$", s).group(1)),  # type: ignore[union-attr]
        )
        slides: List[Dict[str, Any]] = []
        for idx, sname in enumerate(slide_names, 1):
            lines = [
                ln for p in ET.fromstring(_read_zip_entry_bounded(zf, sname)).iter() if _xml_local_name(p.tag) == "p"
                and (ln := _clean_whitespace("".join(c.text for c in p.iter() if _xml_local_name(c.tag) == "t" and c.text)))
            ]
            slides.append({"index": idx, "title": lines[0][:100] if lines else f"Slide {idx}", "lines": lines, "text": "\n\n".join(lines)})
    return {"metadata": meta, "app_stats": app_stats, "slides": slides}


def read_pptx_file(path: Path) -> Dict[str, Any]:
    try:
        parsed = extract_pptx_slides(path)
    except Exception as e:
        return _err(e)
    slides = parsed["slides"]
    outline = [f"Slide {sl['index']}: {sl['lines'][0][:90]}" for sl in slides if sl["lines"]][:40]
    norm_text = _normalize_extracted_text("\n\n".join("\n".join(sl["lines"]) for sl in slides if sl["lines"]))
    cnt = len(slides) or int(parsed["app_stats"].get("slides", 0))
    return _res("ok" if norm_text else "tep_rong", metadata=parsed["metadata"], stats=compute_text_stats(norm_text, {"slides": cnt, "pages": cnt}), outline=outline, text=norm_text, flags=[] if norm_text else ["tep_rong"])


def _shape_sheet(meta: Dict[str, Any], sheet_names: List[str], active: str, raw_rows: List[List[str]], total_rows: int, row_cap: int, sheets_raw: Dict[str, List[List[str]]]) -> Dict[str, Any]:
    clipped = raw_rows[: row_cap + 1]
    headers = clipped[0] if clipped else []
    data_rows = clipped[1:] if len(clipped) > 1 else []
    width = max([len(headers), *(len(r) for r in data_rows)], default=0)
    return {
        "format": "xlsx", "metadata": meta, "sheets": sheet_names, "active_sheet": active,
        "headers": headers + [f"Cột {i + 1}" for i in range(len(headers), width)],
        "rows": [r + [""] * (width - len(r)) for r in data_rows],
        "total_rows": max(0, total_rows - 1), "truncated": total_rows > row_cap + 1, "sheets_raw": sheets_raw,
    }


def _extract_xlsx_via_openpyxl(path: Path, sheet_name: str, row_cap: int, col_cap: int) -> Optional[Dict[str, Any]]:
    try:
        import openpyxl  # type: ignore

        wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
        try:
            if not wb.sheetnames:
                return None
            active = sheet_name if sheet_name in wb.sheetnames else wb.sheetnames[0]
            raw_rows: List[List[str]] = []
            total_rows = 0
            for r_idx, rvals in enumerate(wb[active].iter_rows(values_only=True)):
                total_rows = r_idx + 1
                if r_idx < row_cap + 1:
                    raw_rows.append(["" if v is None else str(v) for v in list(rvals)[:col_cap]])
            return _shape_sheet({}, list(wb.sheetnames), active, raw_rows, total_rows, row_cap, {active: raw_rows})
        finally:
            wb.close()
    except Exception:
        return None


def _parse_xlsx_worksheet(xml_bytes: bytes, shared: List[str], col_cap: int) -> List[List[str]]:
    rows_out: List[List[str]] = []
    for r_el in ET.fromstring(xml_bytes).iter():
        if _xml_local_name(r_el.tag) != "row":
            continue
        rcells: Dict[int, str] = {}
        max_c = -1
        for c_el in r_el:
            if _xml_local_name(c_el.tag) != "c":
                continue
            c_idx = _cell_ref_to_col(c_el.attrib.get("r", "")) if c_el.attrib.get("r") else (max_c + 1)
            if c_idx >= col_cap:
                continue
            max_c = max(max_c, c_idx)
            ctype = c_el.attrib.get("t", "")
            if ctype == "inlineStr":
                val = "".join(t.text or "" for t in c_el.iter() if _xml_local_name(t.tag) == "t")
            else:
                v_el = next((ch for ch in c_el if _xml_local_name(ch.tag) == "v"), None)
                raw_v = (v_el.text or "") if v_el is not None else ""
                val = shared[int(raw_v)] if (ctype == "s" and raw_v.isdigit() and 0 <= int(raw_v) < len(shared)) else raw_v
            rcells[c_idx] = val
        if max_c >= 0:
            rows_out.append([rcells.get(i, "") for i in range(max_c + 1)])
    return rows_out


def extract_xlsx_workbook(path: Path, *, sheet_name: str = "", max_rows: int = 500, max_cols: int = 100, prefer_openpyxl: bool = True) -> Dict[str, Any]:
    row_cap, col_cap = max(1, int(max_rows)), max(1, int(max_cols))
    if prefer_openpyxl and (fast := _extract_xlsx_via_openpyxl(path, sheet_name, row_cap, col_cap)) is not None:
        return fast

    with zipfile.ZipFile(path, "r") as zf:
        meta, _ = _parse_ooxml_core_and_app(zf)
        names = set(zf.namelist())
        shared = [
            "".join(t.text or "" for t in si.iter() if _xml_local_name(t.tag) == "t")
            for si in (ET.fromstring(_read_zip_entry_bounded(zf, "xl/sharedStrings.xml")).iter() if "xl/sharedStrings.xml" in names else [])
            if _xml_local_name(si.tag) == "si"
        ]
        rel_map: Dict[str, str] = {}
        if "xl/_rels/workbook.xml.rels" in names:
            for rel in ET.fromstring(_read_zip_entry_bounded(zf, "xl/_rels/workbook.xml.rels")):
                rid, tgt = rel.attrib.get("Id", ""), rel.attrib.get("Target", "").lstrip("/")
                if rid and tgt:
                    rel_map[rid] = tgt if tgt.startswith("xl/") else f"xl/{tgt}"
        sheet_entries: List[Tuple[str, str]] = []
        if "xl/workbook.xml" in names:
            for idx_s, sh in enumerate(ET.fromstring(_read_zip_entry_bounded(zf, "xl/workbook.xml")).iter()):
                if _xml_local_name(sh.tag) == "sheet":
                    nm = sh.attrib.get("name", f"Sheet{idx_s + 1}").strip() or f"Sheet{idx_s + 1}"
                    rid = next((av for ak, av in sh.attrib.items() if ak.endswith("}id") or ak == "r:id"), "")
                    sheet_entries.append((nm, rel_map.get(rid, f"xl/worksheets/sheet{len(sheet_entries) + 1}.xml")))
        if not sheet_entries:
            sheet_entries = [(f"Sheet {i + 1}", wsf) for i, wsf in enumerate(sorted(n for n in names if re.match(r"^xl/worksheets/sheet\d+\.xml$", n)))]

        sheets_raw = {nm: (_parse_xlsx_worksheet(_read_zip_entry_bounded(zf, xp), shared, col_cap) if xp in names else []) for nm, xp in sheet_entries}
        sheet_names = [s[0] for s in sheet_entries] or ["Sheet1"]
        active = sheet_name if sheet_name in sheet_names else sheet_names[0]
        active_rows = sheets_raw.get(active, [])
        return _shape_sheet(meta, sheet_names, active, active_rows, len(active_rows), row_cap, sheets_raw)


def read_xlsx_file(path: Path) -> Dict[str, Any]:
    try:
        parsed = extract_xlsx_workbook(path, max_rows=250, prefer_openpyxl=False)
    except Exception as e:
        return _err(e)
    lines: List[str] = []
    total_rows = 0
    for sh in parsed["sheets"]:
        lines.append(f"=== {sh} ===")
        s_rows = parsed["sheets_raw"].get(sh, [])
        total_rows += len(s_rows)
        lines.extend(" | ".join(vals) for r in s_rows[:250] if (vals := [_clean_whitespace(c) for c in r if _clean_whitespace(c)]))
    norm_text = _normalize_extracted_text("\n".join(lines))
    return _res(
        "ok" if norm_text else "tep_rong",
        metadata=parsed["metadata"],
        stats=compute_text_stats(norm_text, {"sheets": len(parsed["sheets"]), "rows": total_rows}),
        outline=parsed["sheets"],
        text=norm_text,
        flags=[] if norm_text else ["tep_rong"],
    )
