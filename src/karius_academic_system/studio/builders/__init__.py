"""Bộ Xây dựng Tài liệu Đa định dạng từ `CanonicalDocument` (Lõi: Word, PDF, Markdown, HTML, SRT/VTT, JSON, Second Brain; Mở rộng qua `kas-plugin-publishers`: PowerPoint, EPUB 3, LaTeX, ODT)."""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from karius_academic_system.studio.builders.data_biblio_builder import (
    build_bibtex,
    build_csl_json,
    build_csv,
    build_pdf_a,
    build_ris,
    build_svg,
    build_tsv,
    build_xlsx,
)
from karius_academic_system.studio.builders.docx_builder import DOCX_THEMES, build_docx, verify_docx
from karius_academic_system.studio.builders.markup_builder import build_html, build_markdown, build_subtitles
from karius_academic_system.studio.builders.pdf_builder import build_pdf, build_searchable_pdf, verify_pdf
from karius_academic_system.studio.builders.second_brain_exporter import export_to_second_brain
from karius_academic_system.studio.core.ir import CanonicalDocument

_PUBLISHERS_INSTALL_HINT = "pip install -e plugins/kas-plugin-publishers"

CORE_EXPORT_FORMATS = (
    "docx",
    "pdf",
    "pdf_a",
    "md",
    "html",
    "srt",
    "vtt",
    "xlsx",
    "csv",
    "tsv",
    "bib",
    "ris",
    "csl_json",
    "svg",
    "json",
    "second_brain",
)
EXTENDED_EXPORT_FORMATS = ("pptx", "epub", "tex", "odt")
SUPPORTED_EXPORT_FORMATS = (
    "docx",
    "pdf",
    "pdf_a",
    "pptx",
    "epub",
    "tex",
    "latex",
    "odt",
    "md",
    "html",
    "srt",
    "vtt",
    "xlsx",
    "csv",
    "tsv",
    "bib",
    "ris",
    "csl_json",
    "svg",
    "json",
    "second_brain",
)

LATEX_TEMPLATES: tuple[str, ...] = ("article_vn", "thesis_vn", "ieee_vn", "report_vn")
PPTX_THEMES: Dict[str, Any] = {
    "academic_navy": {},
    "minimal_ivory": {},
    "dark_slate": {},
    "emerald_science": {},
}


def _load_publishers_module(submod: str = "") -> Optional[Any]:
    target = f"kas_plugin_publishers.{submod}" if submod else "kas_plugin_publishers"
    try:
        return importlib.import_module(target)
    except ImportError:
        return None


def _require_publisher_fn(submod: str, fn_name: str, fmt_label: str) -> Callable[..., Any]:
    mod = _load_publishers_module(submod)
    fn = getattr(mod, fn_name, None) if mod is not None else None
    if callable(fn):
        return fn
    raise RuntimeError(
        f"Định dạng xuất bản `{fmt_label}` thuộc plugin mở rộng `kas-plugin-publishers` (chưa được cài đặt). "
        f"Hãy cài đặt bằng: `{_PUBLISHERS_INSTALL_HINT}`"
    )


def get_optional_publisher_verifier(fmt: str) -> Optional[Callable[[Path], Dict[str, Any]]]:
    """Trả về hàm kiểm định cấu trúc cho `.pptx`/`.epub`/`.tex`/`.odt` nếu `kas-plugin-publishers` đã được cài đặt."""
    norm = fmt.lower().lstrip(".")
    mapping = {
        "pptx": ("pptx_builder", "verify_pptx"),
        "epub": ("epub_builder", "verify_epub"),
        "tex": ("latex_builder", "verify_latex"),
        "latex": ("latex_builder", "verify_latex"),
        "odt": ("odt_builder", "verify_odt"),
    }
    entry = mapping.get(norm)
    if entry is None:
        return None
    mod = _load_publishers_module(entry[0])
    fn = getattr(mod, entry[1], None) if mod is not None else None
    return fn if callable(fn) else None


def build_pptx(doc: CanonicalDocument, output_path: Path, **kwargs: Any) -> Path:
    fn = _require_publisher_fn("pptx_builder", "build_pptx", "pptx")
    return Path(fn(doc, output_path, **kwargs))


def verify_pptx(path: Path) -> Dict[str, Any]:
    fn = _require_publisher_fn("pptx_builder", "verify_pptx", "pptx")
    return dict(fn(path))


def build_epub(doc: CanonicalDocument, output_path: Path, **kwargs: Any) -> Path:
    fn = _require_publisher_fn("epub_builder", "build_epub", "epub")
    return Path(fn(doc, output_path, **kwargs))


def verify_epub(path: Path) -> Dict[str, Any]:
    fn = _require_publisher_fn("epub_builder", "verify_epub", "epub")
    return dict(fn(path))


def build_latex(doc: CanonicalDocument, output_path: Path, **kwargs: Any) -> Path:
    fn = _require_publisher_fn("latex_builder", "build_latex", "latex")
    return Path(fn(doc, output_path, **kwargs))


def verify_latex(path: Path) -> Dict[str, Any]:
    fn = _require_publisher_fn("latex_builder", "verify_latex", "latex")
    return dict(fn(path))


def build_odt(doc: CanonicalDocument, output_path: Path, **kwargs: Any) -> Path:
    fn = _require_publisher_fn("odt_builder", "build_odt", "odt")
    return Path(fn(doc, output_path, **kwargs))


def verify_odt(path: Path) -> Dict[str, Any]:
    fn = _require_publisher_fn("odt_builder", "verify_odt", "odt")
    return dict(fn(path))


def _export_plugin_document(
    doc: CanonicalDocument, out: Path, target_fmt: str, options: Dict[str, Any]
) -> Optional[Path]:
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
    if target_fmt == "odt":
        return build_odt(doc, out, citations=options.get("citations"))
    return None


def _resolve_auto_format(out: Path) -> str:
    low_name = out.name.lower()
    if low_name.endswith(".csl.json"):
        return "csl_json"
    if low_name.endswith(".pdfa.pdf"):
        return "pdf_a"
    ext = out.suffix.lower().lstrip(".")
    alias_map = {"markdown": "md", "latex": "tex", "bibtex": "bib", "csljson": "csl_json", "pdfa": "pdf_a"}
    return alias_map.get(ext, ext or "docx")


def _export_data_biblio_document(
    doc: CanonicalDocument, out: Path, target_fmt: str, options: Dict[str, Any]
) -> Optional[Path]:
    if target_fmt == "xlsx":
        return build_xlsx(doc, out)
    if target_fmt == "csv":
        return build_csv(doc, out, escape_formulas=bool(options.get("escape_formulas", True)))
    if target_fmt == "tsv":
        return build_tsv(doc, out, escape_formulas=bool(options.get("escape_formulas", True)))
    if target_fmt in {"bib", "bibtex"}:
        return build_bibtex(doc, out, citations=options.get("citations"))
    if target_fmt == "ris":
        return build_ris(doc, out, citations=options.get("citations"))
    if target_fmt in {"csl_json", "csljson"}:
        return build_csl_json(doc, out, citations=options.get("citations"))
    if target_fmt in {"pdf_a", "pdfa"}:
        return build_pdf_a(
            doc,
            out,
            conformance=str(options.get("conformance", "2b")),
            include_cover=bool(options.get("include_cover", True)),
            include_toc=bool(options.get("include_toc", True)),
            header_text=str(options.get("header_text", "")),
            footer_text=str(options.get("footer_text", "")),
            watermark=str(options.get("watermark", "")),
            citations=options.get("citations"),
        )
    if target_fmt == "svg":
        return build_svg(doc, out)
    return None


def export_document(
    doc: CanonicalDocument,
    output_path: Path,
    *,
    fmt: str = "auto",
    **options: Any,
) -> Path:
    """Xuất `CanonicalDocument` sang định dạng đích (lõi + dữ liệu/trích dẫn + plugin)."""
    out = Path(output_path)
    target_fmt = fmt.lower().lstrip(".")
    if target_fmt == "auto":
        target_fmt = _resolve_auto_format(out)

    if (plugin_out := _export_plugin_document(doc, out, target_fmt, options)) is not None:
        return plugin_out
    if (data_out := _export_data_biblio_document(doc, out, target_fmt, options)) is not None:
        return data_out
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
    if target_fmt in {"md", "markdown"}:
        return build_markdown(doc, out, include_frontmatter=bool(options.get("include_frontmatter", True)))
    if target_fmt in {"html", "htm"}:
        return build_html(
            doc,
            out,
            embed_images=bool(options.get("embed_images", True)),
            custom_css=str(options.get("custom_css", "")),
        )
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
    "CORE_EXPORT_FORMATS",
    "DOCX_THEMES",
    "EXTENDED_EXPORT_FORMATS",
    "LATEX_TEMPLATES",
    "PPTX_THEMES",
    "SUPPORTED_EXPORT_FORMATS",
    "build_bibtex",
    "build_csl_json",
    "build_csv",
    "build_docx",
    "build_epub",
    "build_html",
    "build_latex",
    "build_markdown",
    "build_odt",
    "build_pdf",
    "build_pdf_a",
    "build_pptx",
    "build_ris",
    "build_searchable_pdf",
    "build_subtitles",
    "build_svg",
    "build_tsv",
    "build_xlsx",
    "export_document",
    "export_to_second_brain",
    "get_optional_publisher_verifier",
    "verify_docx",
    "verify_epub",
    "verify_latex",
    "verify_odt",
    "verify_pdf",
    "verify_pptx",
]
