"""Bộ Xây dựng Tài liệu Đa định dạng từ `CanonicalDocument` (Word, PDF, PowerPoint, Markdown, HTML, SRT/VTT, JSON)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from karius_academic_system.studio.builders.docx_builder import DOCX_THEMES, build_docx, verify_docx
from karius_academic_system.studio.builders.markup_builder import build_html, build_markdown, build_subtitles
from karius_academic_system.studio.builders.pdf_builder import build_pdf, build_searchable_pdf, verify_pdf
from karius_academic_system.studio.builders.pptx_builder import PPTX_THEMES, build_pptx, verify_pptx
from karius_academic_system.studio.core.ir import CanonicalDocument

SUPPORTED_EXPORT_FORMATS = ("docx", "pdf", "pptx", "md", "html", "srt", "vtt", "json")


def export_document(
    doc: CanonicalDocument,
    output_path: Path,
    *,
    fmt: str = "auto",
    **options: Any,
) -> Path:
    """Xuất `CanonicalDocument` sang bất kỳ định dạng đích nào (`docx`, `pdf`, `pptx`, `md`, `html`, `srt`, `vtt`, `json`)."""
    out = Path(output_path)
    target_fmt = fmt.lower().lstrip(".")
    if target_fmt == "auto":
        ext = out.suffix.lower().lstrip(".")
        target_fmt = "md" if ext == "markdown" else (ext or "docx")

    if target_fmt == "docx":
        return build_docx(
            doc,
            out,
            preset=str(options.get("preset", "academic_vn")),
            include_cover=bool(options.get("include_cover", True)),
            include_toc=bool(options.get("include_toc", True)),
            page_break_on_h1=bool(options.get("page_break_on_h1", False)),
        )
    if target_fmt == "pdf":
        return build_pdf(
            doc,
            out,
            engine=str(options.get("engine", "auto")),
            include_cover=bool(options.get("include_cover", True)),
            include_toc=bool(options.get("include_toc", True)),
        )
    if target_fmt == "pptx":
        return build_pptx(
            doc,
            out,
            theme=str(options.get("theme", "academic_navy")),
            max_bullets_per_slide=int(options.get("max_bullets_per_slide", 5)),
        )
    if target_fmt in {"md", "markdown"}:
        return build_markdown(doc, out, include_frontmatter=bool(options.get("include_frontmatter", True)))
    if target_fmt in {"html", "htm"}:
        return build_html(doc, out, embed_images=bool(options.get("embed_images", True)))
    if target_fmt in {"srt", "vtt"}:
        return build_subtitles(doc, out, fmt=target_fmt)
    if target_fmt == "json":
        return doc.save(out)

    raise ValueError(f"Định dạng xuất chưa được hỗ trợ: {target_fmt!r}. Hỗ trợ: {SUPPORTED_EXPORT_FORMATS}")


__all__ = [
    "DOCX_THEMES",
    "PPTX_THEMES",
    "SUPPORTED_EXPORT_FORMATS",
    "build_docx",
    "build_html",
    "build_markdown",
    "build_pdf",
    "build_pptx",
    "build_searchable_pdf",
    "build_subtitles",
    "export_document",
    "verify_docx",
    "verify_pdf",
    "verify_pptx",
]
