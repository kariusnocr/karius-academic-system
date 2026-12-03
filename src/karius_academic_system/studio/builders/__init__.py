"""Bộ Xây dựng Tài liệu Đa định dạng từ `CanonicalDocument` (Word, PDF, PowerPoint, EPUB 3, LaTeX, Markdown, HTML, SRT/VTT, JSON, Second Brain)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from karius_academic_system.studio.builders.docx_builder import DOCX_THEMES, build_docx, verify_docx
from karius_academic_system.studio.builders.epub_builder import build_epub, verify_epub
from karius_academic_system.studio.builders.latex_builder import LATEX_TEMPLATES, build_latex, verify_latex
from karius_academic_system.studio.builders.markup_builder import build_html, build_markdown, build_subtitles
from karius_academic_system.studio.builders.pdf_builder import build_pdf, build_searchable_pdf, verify_pdf
from karius_academic_system.studio.builders.pptx_builder import PPTX_THEMES, build_pptx, verify_pptx
from karius_academic_system.studio.builders.second_brain_exporter import export_to_second_brain
from karius_academic_system.studio.core.ir import CanonicalDocument

SUPPORTED_EXPORT_FORMATS = ("docx", "pdf", "pptx", "epub", "tex", "md", "html", "srt", "vtt", "json", "second_brain")


def export_document(
    doc: CanonicalDocument,
    output_path: Path,
    *,
    fmt: str = "auto",
    **options: Any,
) -> Path:
    """Xuất `CanonicalDocument` sang bất kỳ định dạng đích nào (`docx`, `pdf`, `pptx`, `epub`, `tex`, `md`, `html`, `srt`, `vtt`, `json`, `second_brain`)."""
    out = Path(output_path)
    target_fmt = fmt.lower().lstrip(".")
    if target_fmt == "auto":
        ext = out.suffix.lower().lstrip(".")
        target_fmt = "md" if ext == "markdown" else ("tex" if ext == "latex" else (ext or "docx"))

    if target_fmt == "docx":
        return build_docx(
            doc,
            out,
            preset=str(options.get("preset", "academic_vn")),
            include_cover=bool(options.get("include_cover", True)),
            include_toc=bool(options.get("include_toc", True)),
            page_break_on_h1=bool(options.get("page_break_on_h1", False)),
            header_text=str(options.get("header_text", "")),
            footer_text=str(options.get("footer_text", "")),
            watermark=str(options.get("watermark", "")),
            citations=options.get("citations"),
        )
    if target_fmt == "pdf":
        return build_pdf(
            doc,
            out,
            engine=str(options.get("engine", "auto")),
            include_cover=bool(options.get("include_cover", True)),
            include_toc=bool(options.get("include_toc", True)),
            header_text=str(options.get("header_text", "")),
            footer_text=str(options.get("footer_text", "")),
            watermark=str(options.get("watermark", "")),
            citations=options.get("citations"),
        )
    if target_fmt == "pptx":
        return build_pptx(
            doc,
            out,
            theme=str(options.get("theme", "academic_navy")),
            max_bullets_per_slide=int(options.get("max_bullets_per_slide", 5)),
        )
    if target_fmt == "epub":
        return build_epub(
            doc,
            out,
            include_cover=bool(options.get("include_cover", True)),
            citations=options.get("citations"),
        )
    if target_fmt in {"tex", "latex"}:
        return build_latex(
            doc,
            out,
            template=str(options.get("latex_template", options.get("template", "article_vn"))),
            include_cover=bool(options.get("include_cover", True)),
            include_toc=bool(options.get("include_toc", True)),
            citations=options.get("citations"),
        )
    if target_fmt in {"md", "markdown"}:
        return build_markdown(doc, out, include_frontmatter=bool(options.get("include_frontmatter", True)))
    if target_fmt in {"html", "htm"}:
        return build_html(doc, out, embed_images=bool(options.get("embed_images", True)))
    if target_fmt in {"srt", "vtt"}:
        return build_subtitles(doc, out, fmt=target_fmt)
    if target_fmt == "json":
        return doc.save(out)
    if target_fmt in {"second_brain", "brain", "obsidian"}:
        brain_dir = out if (out.is_dir() or not out.suffix) else out.with_suffix("")
        res = export_to_second_brain(
            doc,
            brain_dir,
            create_canvas=bool(options.get("create_canvas", True)),
            create_flashcards=bool(options.get("create_flashcards", True)),
            split_chapters=bool(options.get("split_chapters", True)),
            register_in_db=bool(options.get("register_in_db", False)),
        )
        return Path(str(res["moc_path"]))

    raise ValueError(f"Định dạng xuất chưa được hỗ trợ: {target_fmt!r}. Hỗ trợ: {SUPPORTED_EXPORT_FORMATS}")


__all__ = [
    "DOCX_THEMES",
    "LATEX_TEMPLATES",
    "PPTX_THEMES",
    "SUPPORTED_EXPORT_FORMATS",
    "build_docx",
    "build_epub",
    "build_html",
    "build_latex",
    "build_markdown",
    "build_pdf",
    "build_pptx",
    "build_searchable_pdf",
    "build_subtitles",
    "export_document",
    "export_to_second_brain",
    "verify_docx",
    "verify_epub",
    "verify_latex",
    "verify_pdf",
    "verify_pptx",
]
