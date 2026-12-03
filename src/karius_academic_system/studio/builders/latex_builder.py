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


def _tex_escape(text: str) -> str:
    return "".join(_LATEX_SPECIAL.get(ch, ch) for ch in (text or ""))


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
    if not eff_cits:
        extra_cits = doc.metadata.extra.get("citations")
        if isinstance(extra_cits, list):
            eff_cits = [str(c).strip() for c in extra_cits if str(c).strip()]

    if tpl == "beamer":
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

        def close_frame() -> None:
            nonlocal cur_frame_open
            if cur_frame_open:
                lines.append(r"\end{frame}")
                cur_frame_open = False

        for blk in doc.blocks:
            bt = blk.block_type
            if bt in {BlockType.HEADING_1, BlockType.HEADING_2}:
                close_frame()
                lines.append(f"\\begin{{frame}}{{{_tex_escape(blk.plain_text().strip())}}}")
                cur_frame_open = True
                continue
            if not cur_frame_open:
                lines.append(f"\\begin{{frame}}{{{title}}}")
                cur_frame_open = True
            if bt == BlockType.EQUATION:
                lines.append(f"\\[\n{blk.text.strip()}\n\\]")
            elif bt == BlockType.CODE:
                lines.append("\\begin{verbatim}\n" + blk.text + "\n\\end{verbatim}")
            elif bt == BlockType.TABLE and blk.table_data and blk.table_data.rows:
                ncols = max(len(r) for r in blk.table_data.rows)
                lines.append(f"\\begin{{tabular}}{{{'l' * ncols}}}")
                lines.append(r"\toprule")
                for ri, row in enumerate(blk.table_data.rows):
                    padded = list(row) + [""] * (ncols - len(row))
                    lines.append(" & ".join(_tex_escape(c) for c in padded) + r" \\")
                    if ri == 0 and blk.table_data.has_header:
                        lines.append(r"\midrule")
                lines.append(r"\bottomrule")
                lines.append(r"\end{tabular}")
            else:
                lines.append(_runs_to_tex(blk.runs, blk.plain_text(), fn_map) + "\n")
        close_frame()
        lines.append(r"\end{document}")
        out.write_text("\n".join(lines) + "\n", encoding="utf-8")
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
        lines.append(r"\tableofcontents")
        lines.append(r"\newpage")

    in_itemize = False
    in_enum = False

    def close_lists() -> None:
        nonlocal in_itemize, in_enum
        if in_itemize:
            lines.append(r"\end{itemize}")
            in_itemize = False
        if in_enum:
            lines.append(r"\end{enumerate}")
            in_enum = False

    for blk in doc.blocks:
        bt = blk.block_type
        if bt == BlockType.LIST_ITEM:
            if in_enum:
                lines.append(r"\end{enumerate}")
                in_enum = False
            if not in_itemize:
                lines.append(r"\begin{itemize}")
                in_itemize = True
            lines.append(f"  \\item {_runs_to_tex(blk.runs, blk.text, fn_map)}")
            continue
        if bt == BlockType.NUMBERED_ITEM:
            if in_itemize:
                lines.append(r"\end{itemize}")
                in_itemize = False
            if not in_enum:
                lines.append(r"\begin{enumerate}")
                in_enum = True
            lines.append(f"  \\item {_runs_to_tex(blk.runs, blk.text, fn_map)}")
            continue

        close_lists()
        if bt == BlockType.HEADING_1:
            cmd = r"\chapter" if tpl == "thesis_vn" else r"\section"
            lines.append(f"\n{cmd}{{{_tex_escape(blk.plain_text().strip())}}}")
        elif bt == BlockType.HEADING_2:
            cmd = r"\section" if tpl == "thesis_vn" else r"\subsection"
            lines.append(f"\n{cmd}{{{_tex_escape(blk.plain_text().strip())}}}")
        elif bt == BlockType.HEADING_3:
            cmd = r"\subsection" if tpl == "thesis_vn" else r"\subsubsection"
            lines.append(f"\n{cmd}{{{_tex_escape(blk.plain_text().strip())}}}")
        elif bt == BlockType.HEADING_4:
            lines.append(f"\n\\paragraph{{{_tex_escape(blk.plain_text().strip())}}}")
        elif bt == BlockType.PARAGRAPH:
            lines.append(_runs_to_tex(blk.runs, blk.text, fn_map) + "\n")
        elif bt == BlockType.BLOCKQUOTE:
            lines.append("\\begin{quote}\n" + _runs_to_tex(blk.runs, blk.text, fn_map) + "\n\\end{quote}")
        elif bt == BlockType.CALLOUT:
            lbl = _tex_escape((blk.callout_kind or "note").upper())
            lines.append(f"\\begin{{quote}}\n\\textbf{{{lbl}:}} {_tex_escape(blk.text)}\n\\end{{quote}}")
        elif bt == BlockType.CODE:
            lines.append("\\begin{lstlisting}\n" + blk.text + "\n\\end{lstlisting}")
        elif bt == BlockType.EQUATION:
            lines.append("\\begin{equation*}\n" + blk.text.strip() + "\n\\end{equation*}")
        elif bt == BlockType.TRANSCRIPT_TURN:
            ts = f"[{format_timestamp(blk.timestamp_start)}] " if blk.timestamp_start is not None else ""
            spk = f"{blk.speaker}: " if blk.speaker else ""
            lines.append(f"\\textbf{{{_tex_escape(ts + spk)}}}{_tex_escape(blk.text)}\n")
        elif bt == BlockType.TABLE and blk.table_data and blk.table_data.rows:
            rows = blk.table_data.rows
            ncols = max(len(r) for r in rows)
            lines.append(r"\begin{table}[htbp]")
            lines.append(r"\centering")
            if blk.table_data.caption:
                lines.append(f"\\caption{{{_tex_escape(blk.table_data.caption)}}}")
            lines.append(f"\\begin{{tabular}}{{{'l' * ncols}}}")
            lines.append(r"\toprule")
            for ri, row in enumerate(rows):
                padded = list(row) + [""] * (ncols - len(row))
                lines.append(" & ".join(_tex_escape(c) for c in padded) + r" \\")
                if ri == 0 and blk.table_data.has_header:
                    lines.append(r"\midrule")
            lines.append(r"\bottomrule")
            lines.append(r"\end{tabular}")
            lines.append(r"\end{table}")
        elif bt == BlockType.MEDIA and blk.media_asset and blk.media_asset.image_path:
            img_name = Path(blk.media_asset.image_path).as_posix()
            lines.append(r"\begin{figure}[htbp]")
            lines.append(r"\centering")
            lines.append(f"\\includegraphics[width=0.8\\textwidth]{{{img_name}}}")
            if blk.media_asset.caption:
                lines.append(f"\\caption{{{_tex_escape(blk.media_asset.caption)}}}")
            lines.append(r"\end{figure}")
        elif bt == BlockType.PAGE_BREAK:
            lines.append(r"\newpage")
        elif bt == BlockType.DIVIDER:
            lines.append(r"\hrulefill")

    close_lists()

    if eff_cits:
        bib_path = out.with_suffix(".bib")
        bib_path.write_text(_build_bibtex(eff_cits), encoding="utf-8")
        lines.append("\n\\begin{thebibliography}{99}")
        for ci, cit in enumerate(eff_cits, 1):
            lines.append(f"\\bibitem{{kas_ref_{ci:02d}}} {_tex_escape(cit)}")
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
    unbalanced_envs: List[str] = []
    if not balanced:
        for env in set(begins) | set(ends):
            if begins.count(env) != ends.count(env):
                unbalanced_envs.append(env)

    ok = has_docclass and has_begin_doc and has_end_doc and balanced
    return {
        "ok": ok,
        "size_bytes": p.stat().st_size,
        "environments": len(begins),
        "balanced": balanced,
        "unbalanced_envs": unbalanced_envs,
        "has_bib_file": p.with_suffix(".bib").is_file(),
    }
