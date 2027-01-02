r"""Bộ xây dựng LaTeX Học thuật (.tex) & BibTeX (.bib) Chuẩn Tiếng Việt (`latex_builder.py`).

Hoạt động 100% bằng thư viện chuẩn Python:
- Hỗ trợ 3 mẫu học thuật:
  + `article_vn`: Bài báo khoa học / Tiểu luận (XeLaTeX/LuaLaTeX + `fontspec` + `polyglossia` tiếng Việt).
  + `thesis_vn`: Luận văn / Giáo trình (`report` có `\chapter`, bìa trang trọng, mục lục, tài liệu tham khảo).
  + `beamer`: Bài trình chiếu thuyết trình LaTeX Beamer 16:9.
- Bảo toàn nguyên vẹn công thức toán học (`BlockType.EQUATION` → môi trường `equation*`/`align*`).
- Tự động sinh tệp `.bib` đồng hành khi có trích dẫn học thuật & hàm kiểm định cân bằng môi trường `verify_latex()`.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from karius_academic_system.studio.core.ir import (
    BlockType,
    CanonicalDocument,
    DocBlock,
    InlineRun,
    format_timestamp,
)

LATEX_TEMPLATES = ("article_vn", "thesis_vn", "beamer")

_LATEX_SPECIAL = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}


_LATEX_CODE_BREAKOUT_RE = re.compile(r"\\end\{(verbatim|lstlisting)\}")
_MATH_ENV_PREFIXES = (
    r"\begin{align",
    r"\begin{gather",
    r"\begin{multline",
    r"\begin{equation",
    r"\begin{eqnarray",
    r"\begin{flalign",
)


def _tex_escape(text: str) -> str:
    return "".join(_LATEX_SPECIAL.get(ch, ch) for ch in (text or ""))


def _sanitize_latex_code(code: str) -> str:
    """Neutralize verbatim/lstlisting closing directives inside raw code blocks."""
    return _LATEX_CODE_BREAKOUT_RE.sub(r"\\end\\{\1\\}", code or "")


def _render_latex_equation(blk: DocBlock, *, beamer: bool = False) -> str:
    expr = (blk.text or (blk.formula_data.latex if blk.formula_data else "")).strip()
    if expr.startswith(_MATH_ENV_PREFIXES):
        return expr
    if beamer:
        return f"\\[\n{expr}\n\\]"
    return "\\begin{equation*}\n" + expr + "\n\\end{equation*}"


def _runs_to_tex(runs: Sequence[InlineRun], fallback_text: str, footnote_map: Dict[str, str]) -> str:
    if not runs:
        return _tex_escape(fallback_text)
    out: List[str] = []
    for r in runs:
        if r.footnote_ref:
            fn_body = footnote_map.get(r.footnote_ref, "")
            if fn_body:
                out.append(f"\\footnote{{{_tex_escape(fn_body)}}}")
            else:
                out.append(f"\\textsuperscript{{[{_tex_escape(r.footnote_ref)}]}}")
            continue
        t = _tex_escape(r.text)
        if r.code:
            t = f"\\texttt{{{t}}}"
        if r.bold:
            t = f"\\textbf{{{t}}}"
        if r.italic:
            t = f"\\textit{{{t}}}"
        if r.underline:
            t = f"\\underline{{{t}}}"
        if r.superscript:
            t = f"\\textsuperscript{{{t}}}"
        if r.subscript:
            t = f"\\textsubscript{{{t}}}"
        if r.hyperlink:
            t = f"\\href{{{_tex_escape(r.hyperlink)}}}{{{t}}}"
        out.append(t)
    return "".join(out)


def _build_bibtex(citations: Sequence[str]) -> str:
    entries: List[str] = []
    for idx, cit in enumerate(citations, 1):
        clean = cit.strip()
        if not clean:
            continue
        if clean.startswith("@"):
            entries.append(clean)
            continue
        year_m = re.search(r"\b(1[89]\d{2}|20\d{2})\b", clean)
        yr = year_m.group(1) if year_m else "2026"
        entries.append(
            f"@misc{{kas_ref_{idx:02d},\n"
            f"  title = {{{{{_tex_escape(clean[:180])}}}}},\n"
            f"  year = {{{yr}}},\n"
            f"  note = {{KAS Digitizer Studio}}\n"
            "}"
        )
    return "\n\n".join(entries) + ("\n" if entries else "")


def _render_latex_tabular(table_data: Any) -> List[str]:
    rows = getattr(table_data, "rows", None) or []
    if not rows:
        return []
    ncols = max((len(r) for r in rows), default=0)
    if ncols <= 0:
        return []
    out = [f"\\begin{{tabular}}{{{'l' * ncols}}}", r"\toprule"]
    for ri, row in enumerate(rows):
        padded = list(row) + [""] * (ncols - len(row))
        out.append(" & ".join(_tex_escape(c) for c in padded) + r" \\")
        if ri == 0 and table_data.has_header:
            out.append(r"\midrule")
    out.extend([r"\bottomrule", r"\end{tabular}"])
    return out


def _build_latex_beamer(
    doc: CanonicalDocument,
    *,
    title: str,
    authors: str,
    date_s: str,
    include_cover: bool,
    fn_map: Dict[str, str],
) -> str:
    lines: List[str] = [
        "% Biên dịch bằng XeLaTeX hoặc LuaLaTeX",
        r"\documentclass[aspectratio=169,11pt]{beamer}",
        r"\usetheme{Madrid}",
        r"\usepackage{fontspec}",
        r"\usepackage{amsmath,amssymb}",
        r"\usepackage{booktabs}",
        r"\usepackage{graphicx}",
        f"\\title{{{title}}}",
        f"\\author{{{authors}}}",
        f"\\date{{{date_s}}}",
        r"\begin{document}",
    ]
    if include_cover:
        lines.append(r"\begin{frame}\titlepage\end{frame}")
    cur_frame_open = False
    for blk in doc.blocks:
        bt = blk.block_type
        if bt in {BlockType.HEADING_1, BlockType.HEADING_2}:
            if cur_frame_open:
                lines.append(r"\end{frame}")
            lines.append(f"\\begin{{frame}}{{{_tex_escape(blk.plain_text().strip())}}}")
            cur_frame_open = True
            continue
        if not cur_frame_open:
            lines.append(f"\\begin{{frame}}{{{title}}}")
            cur_frame_open = True
        if bt == BlockType.EQUATION:
            lines.append(_render_latex_equation(blk, beamer=True))
        elif bt == BlockType.CODE:
            lines.append("\\begin{verbatim}\n" + _sanitize_latex_code(blk.text) + "\n\\end{verbatim}")
        elif bt == BlockType.TABLE and blk.table_data and blk.table_data.rows:
            lines.extend(_render_latex_tabular(blk.table_data))
        else:
            lines.append(_runs_to_tex(blk.runs, blk.plain_text(), fn_map) + "\n")
    if cur_frame_open:
        lines.append(r"\end{frame}")
    lines.append(r"\end{document}")
    return "\n".join(lines) + "\n"


def _render_latex_structured_block(blk: DocBlock) -> List[str]:
    bt = blk.block_type
    if bt == BlockType.TRANSCRIPT_TURN:
        ts = f"[{format_timestamp(blk.timestamp_start)}] " if blk.timestamp_start is not None else ""
        spk = f"{blk.speaker}: " if blk.speaker else ""
        return [f"\\textbf{{{_tex_escape(ts + spk)}}}{_tex_escape(blk.text)}\n"]
    if bt == BlockType.TABLE and blk.table_data and blk.table_data.rows:
        tab_lines = _render_latex_tabular(blk.table_data)
        if not tab_lines:
            return []
        t_lines = [r"\begin{table}[htbp]", r"\centering"]
        if blk.table_data.caption:
            t_lines.append(f"\\caption{{{_tex_escape(blk.table_data.caption)}}}")
        t_lines.extend(tab_lines)
        t_lines.append(r"\end{table}")
        return t_lines
    if bt == BlockType.MEDIA and blk.media_asset and blk.media_asset.image_path:
        img_name = Path(blk.media_asset.image_path).as_posix()
        m_lines = [r"\begin{figure}[htbp]", r"\centering", f"\\includegraphics[width=0.8\\textwidth]{{{img_name}}}"]
        if blk.media_asset.caption:
            m_lines.append(f"\\caption{{{_tex_escape(blk.media_asset.caption)}}}")
        m_lines.append(r"\end{figure}")
        return m_lines
    if bt == BlockType.PAGE_BREAK:
        return [r"\newpage"]
    if bt == BlockType.DIVIDER:
        return [r"\hrulefill"]
    return []


def _render_latex_block(blk: DocBlock, tpl: str, fn_map: Dict[str, str]) -> List[str]:
    bt = blk.block_type
    heading_cmds = {
        BlockType.HEADING_1: r"\chapter" if tpl == "thesis_vn" else r"\section",
        BlockType.HEADING_2: r"\section" if tpl == "thesis_vn" else r"\subsection",
        BlockType.HEADING_3: r"\subsection" if tpl == "thesis_vn" else r"\subsubsection",
        BlockType.HEADING_4: r"\paragraph",
    }
    if bt in heading_cmds:
        return [f"\n{heading_cmds[bt]}{{{_tex_escape(blk.plain_text().strip())}}}"]
    if bt == BlockType.PARAGRAPH:
        return [_runs_to_tex(blk.runs, blk.text, fn_map) + "\n"]
    if bt == BlockType.BLOCKQUOTE:
        return ["\\begin{quote}\n" + _runs_to_tex(blk.runs, blk.text, fn_map) + "\n\\end{quote}"]
    if bt == BlockType.CALLOUT:
        lbl = _tex_escape((blk.callout_kind or "note").upper())
        return [f"\\begin{{quote}}\n\\textbf{{{lbl}:}} {_tex_escape(blk.text)}\n\\end{{quote}}"]
    if bt == BlockType.CODE:
        return ["\\begin{lstlisting}\n" + _sanitize_latex_code(blk.text) + "\n\\end{lstlisting}"]
    if bt == BlockType.EQUATION:
        return [_render_latex_equation(blk, beamer=False)]
    return _render_latex_structured_block(blk)


def build_latex(
    doc: CanonicalDocument,
    output_path: Path,
    *,
    template: str = "article_vn",
    include_cover: bool = True,
    include_toc: bool = True,
    citations: Optional[Sequence[str]] = None,
) -> Path:
    """Xây dựng tệp LaTeX `.tex` (kèm `.bib` nếu có trích dẫn) từ `CanonicalDocument`."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    tpl = template if template in LATEX_TEMPLATES else "article_vn"
    title = _tex_escape(doc.metadata.title or "Tài liệu KAS")
    authors = _tex_escape(", ".join(doc.metadata.authors) if doc.metadata.authors else "KAS Digitizer Studio")
    date_s = _tex_escape(doc.metadata.date or r"\today") if doc.metadata.date else r"\today"
    fn_map = {fn.footnote_id: fn.text for fn in doc.footnotes}

    eff_cits = list(citations or [])
    if not eff_cits and isinstance(extra_cits := doc.metadata.extra.get("citations"), list):
        eff_cits = [str(c).strip() for c in extra_cits if str(c).strip()]

    if tpl == "beamer":
        out.write_text(
            _build_latex_beamer(doc, title=title, authors=authors, date_s=date_s, include_cover=include_cover, fn_map=fn_map),
            encoding="utf-8",
        )
        return out

    doc_class = r"\documentclass[12pt,a4paper]{report}" if tpl == "thesis_vn" else r"\documentclass[12pt,a4paper]{article}"
    lines = [
        "% Biên dịch bằng XeLaTeX hoặc LuaLaTeX (hỗ trợ đầy đủ tiếng Việt Unicode)",
        doc_class,
        r"\usepackage{fontspec}",
        r"\usepackage[vietnamese=nohyphenation]{babel}",
        r"\usepackage[a4paper,left=3cm,right=2cm,top=2.5cm,bottom=2.5cm]{geometry}",
        r"\usepackage{amsmath,amssymb}",
        r"\usepackage{booktabs}",
        r"\usepackage{graphicx}",
        r"\usepackage{listings}",
        r"\usepackage{hyperref}",
        r"\hypersetup{colorlinks=true,linkcolor=blue,urlcolor=blue}",
        f"\\title{{{title}}}",
        f"\\author{{{authors}}}",
        f"\\date{{{date_s}}}",
        "",
        r"\begin{document}",
    ]
    if include_cover:
        lines.append(r"\maketitle")
    if include_toc:
        lines.extend([r"\tableofcontents", r"\newpage"])

    list_env = ""
    for blk in doc.blocks:
        if blk.block_type in {BlockType.LIST_ITEM, BlockType.NUMBERED_ITEM}:
            want_env = "itemize" if blk.block_type == BlockType.LIST_ITEM else "enumerate"
            if list_env != want_env:
                if list_env:
                    lines.append(f"\\end{{{list_env}}}")
                lines.append(f"\\begin{{{want_env}}}")
                list_env = want_env
            lines.append(f"  \\item {_runs_to_tex(blk.runs, blk.text, fn_map)}")
            continue
        if list_env:
            lines.append(f"\\end{{{list_env}}}")
            list_env = ""
        lines.extend(_render_latex_block(blk, tpl, fn_map))

    if list_env:
        lines.append(f"\\end{{{list_env}}}")

    if eff_cits:
        bib_path = out.with_suffix(".bib")
        bib_path.write_text(_build_bibtex(eff_cits), encoding="utf-8")
        lines.append("\n\\begin{thebibliography}{99}")
        lines.extend(f"\\bibitem{{kas_ref_{ci:02d}}} {_tex_escape(cit)}" for ci, cit in enumerate(eff_cits, 1))
        lines.append(r"\end{thebibliography}")

    lines.append("\n\\end{document}\n")
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


def verify_latex(tex_path: Path) -> Dict[str, Any]:
    """Kiểm định cú pháp cơ bản & cân bằng cặp môi trường `\\begin{...}` / `\\end{...}` của tệp `.tex`."""
    p = Path(tex_path)
    if not p.is_file():
        return {"ok": False, "error": f"Không tồn tại tệp: {p}"}
    txt = p.read_text(encoding="utf-8", errors="replace")
    has_docclass = r"\documentclass" in txt
    has_begin_doc = r"\begin{document}" in txt
    has_end_doc = r"\end{document}" in txt

    begins = re.findall(r"\\begin\{([^}]+)\}", txt)
    ends = re.findall(r"\\end\{([^}]+)\}", txt)
    balanced = len(begins) == len(ends)
    unbalanced_envs: List[str] = (
        [env for env in (set(begins) | set(ends)) if begins.count(env) != ends.count(env)]
        if not balanced
        else []
    )

    ok = has_docclass and has_begin_doc and has_end_doc and balanced
    return {
        "ok": ok,
        "size_bytes": p.stat().st_size,
        "environments": len(begins),
        "balanced": balanced,
        "unbalanced_envs": unbalanced_envs,
        "has_bib_file": p.with_suffix(".bib").is_file(),
    }
