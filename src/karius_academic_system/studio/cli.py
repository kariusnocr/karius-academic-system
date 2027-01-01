"""Giao diện dòng lệnh thống nhất `kas studio` / `kas-studio` (hỗ trợ OCR, HTR, ASR, Formula, Translate & Visuals)."""

from __future__ import annotations

import argparse
import sys
from typing import Any, List, Optional

from karius_academic_system.studio import __version__
from karius_academic_system.studio._cli_handlers import (
    _cmd_batch,
    _cmd_book,
    _cmd_build,
    _cmd_chart,
    _cmd_diagram,
    _cmd_engines,
    _cmd_estimate,
    _cmd_formula,
    _cmd_htr,
    _cmd_inspect,
    _cmd_lexicon,
    _cmd_normalize,
    _cmd_ocr,
    _cmd_pipeline,
    _cmd_qa,
    _cmd_review,
    _cmd_searchable_pdf,
    _cmd_table,
    _cmd_to_brain,
    _cmd_transcribe,
    _cmd_translate,
    _cmd_universal,
    _cmd_web,
)
from karius_academic_system.studio.builders import (
    DOCX_THEMES,
    LATEX_TEMPLATES,
    PPTX_THEMES,
    SUPPORTED_EXPORT_FORMATS,
)


def _add_ingest_subparsers(sub: Any) -> None:
    sub.add_parser("engines", aliases=["dong-co"], help="Kiểm tra các động cơ OCR/HTR/ASR/PDF khả dụng").set_defaults(func=_cmd_engines)

    sp = sub.add_parser("inspect", aliases=["phan-tich"], help="Nhận diện định dạng và loại nguồn đầu vào")
    sp.add_argument("input")
    sp.set_defaults(func=_cmd_inspect)

    sp = sub.add_parser("estimate", aliases=["uoc-tinh"], help="Ước tính nhanh thể loại, thời lượng và ngân sách token (0 AI call)")
    sp.add_argument("input")
    sp.add_argument("--max-tokens", dest="max_tokens", type=int, default=4000)
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(func=_cmd_estimate)

    sp = sub.add_parser("ocr", help="Số hóa OCR ảnh / thư mục ảnh / PDF sang Word, PDF, PPTX, EPUB, LaTeX, Markdown")
    sp.add_argument("input")
    sp.add_argument("-o", "--output", required=True)
    sp.add_argument("--format", default="auto", choices=["auto", *SUPPORTED_EXPORT_FORMATS])
    sp.add_argument("--engine", default="auto")
    sp.add_argument("--lang", default="auto")
    sp.add_argument("--preprocess", default="auto", choices=["auto", "scan", "photo", "handwriting"])
    sp.add_argument("--no-deskew", action="store_true")
    sp.add_argument("--hybrid-verify", action="store_true")
    sp.add_argument("--title", default="")
    sp.set_defaults(func=_cmd_ocr)

    sp = sub.add_parser("htr", aliases=["viet-tay"], help="Nhận dạng chữ viết tay (HTR) kèm tẩy dòng kẻ vở & tách dòng")
    sp.add_argument("input")
    sp.add_argument("-o", "--output", required=True)
    sp.add_argument("--format", default="auto", choices=["auto", *SUPPORTED_EXPORT_FORMATS])
    sp.add_argument("--engine", default="auto")
    sp.add_argument("--title", default="")
    sp.add_argument("--embed-images", action="store_true")
    sp.set_defaults(func=_cmd_htr)

    sp = sub.add_parser("transcribe", aliases=["go-bang"], help="Gỡ băng ghi âm hoặc chuẩn hóa phụ đề SRT/VTT")
    sp.add_argument("input")
    sp.add_argument("-o", "--output", required=True)
    sp.add_argument("--format", default="auto", choices=["auto", *SUPPORTED_EXPORT_FORMATS])
    sp.add_argument("--engine", default="auto")
    sp.add_argument("--language", default="vi")
    sp.add_argument("--model", default="small")
    sp.add_argument("--speakers", type=int, default=None)
    sp.add_argument("--no-diarize", action="store_true")
    sp.add_argument("--denoise", action="store_true")
    sp.add_argument("--remove-fillers", action="store_true")
    sp.add_argument("--title", default="")
    sp.add_argument("--genre", default="")
    sp.add_argument("--verbatim", action="store_true")
    sp.add_argument("--interactive", action="store_true")
    sp.add_argument("--preflight-json", dest="preflight_json", action="store_true")
    sp.add_argument("--profile", default="")
    sp.add_argument("--save-profile", dest="save_profile", default="")
    sp.add_argument("--yes", action="store_true")
    sp.add_argument("--max-tokens", dest="max_tokens", type=int, default=0)
    sp.add_argument("--offline-only", dest="offline_only", action="store_true")
    sp.set_defaults(func=_cmd_transcribe)

    sp = sub.add_parser("web", aliases=["trang-web"], help="Nạp & trích xuất trang web (URL/HTML/MHTML/RSS/Atom/W0/W1)")
    sp.add_argument("input")
    sp.add_argument("-o", "--output", default="")
    sp.add_argument("--format", default="auto", choices=["auto", *SUPPORTED_EXPORT_FORMATS])
    sp.add_argument("--title", default="")
    sp.add_argument("--keep-chrome", action="store_true")
    sp.add_argument("--allow-private", action="store_true")
    sp.add_argument("--outline-only", dest="outline_only", action="store_true")
    sp.add_argument("--focus", default="")
    sp.add_argument("--search-academic", dest="search_academic", action="store_true")
    sp.add_argument("--providers", default="openalex,arxiv")
    sp.add_argument("--max-tokens", dest="max_tokens", type=int, default=2000)
    sp.add_argument("--save-vault", dest="save_vault", default="")
    sp.add_argument("--allow-domains", dest="allow_domains", default="")
    sp.add_argument("--allow-web-egress", dest="allow_web_egress", action="store_true")
    sp.add_argument("--section", default="")
    sp.add_argument("--follow-link", dest="follow_link", default="")
    sp.set_defaults(func=_cmd_web)

    sp = sub.add_parser("universal", aliases=["da-phuong-thuc"], help="Bộ xử lý đa nguồn tài liệu (Web/Ảnh/Âm thanh/RTF/EML/Code/ZIP)")
    sp.add_argument("input", nargs="?", default="")
    sp.add_argument("--raw-text", default="")
    sp.add_argument("-o", "--output", default="")
    sp.add_argument("--format", default="auto", choices=["auto", *SUPPORTED_EXPORT_FORMATS])
    sp.add_argument("--title", default="")
    sp.add_argument("--vision-llm", action="store_true")
    sp.add_argument("--ocr", action="store_true")
    sp.add_argument("--allow-private", action="store_true")
    sp.set_defaults(func=_cmd_universal)


def _add_build_and_project_subparsers(sub: Any) -> None:
    sp = sub.add_parser("normalize", aliases=["chuan-hoa"], help="Chuẩn hóa Unicode NFC, SymbolMT PUA & chính tả tiếng Việt học thuật")
    sp.add_argument("input")
    sp.add_argument("-o", "--output", required=True)
    sp.add_argument("--mode", default="auto", choices=["auto", "ocr", "htr", "asr", "generic"])
    sp.add_argument("--format", default="auto", choices=["auto", *SUPPORTED_EXPORT_FORMATS])
    sp.add_argument("--remove-fillers", action="store_true")
    sp.set_defaults(func=_cmd_normalize)

    sp = sub.add_parser("build", aliases=["xay-dung"], help="Xây dựng tài liệu đa định dạng (DOCX, PDF, HTML, MD, PPTX, EPUB, LaTeX, Second Brain)")
    sp.add_argument("input")
    sp.add_argument("-o", "--output", required=True)
    sp.add_argument("--format", default="auto", choices=["auto", *SUPPORTED_EXPORT_FORMATS])
    sp.add_argument("--preset", default="academic_vn", choices=sorted(DOCX_THEMES.keys()))
    sp.add_argument("--theme", default="academic_navy", choices=sorted(PPTX_THEMES.keys()))
    sp.add_argument("--latex-template", default="article_vn", choices=list(LATEX_TEMPLATES))
    sp.add_argument("--pdf-engine", default="auto", choices=["auto", "pure", "weasyprint", "libreoffice"])
    sp.add_argument("--title", default="")
    sp.add_argument("--subtitle", default="")
    sp.add_argument("--authors", default="")
    sp.add_argument("--header", default="")
    sp.add_argument("--footer", default="")
    sp.add_argument("--watermark", default="")
    sp.add_argument("--no-cover", action="store_true")
    sp.add_argument("--no-toc", action="store_true")
    sp.set_defaults(func=_cmd_build)

    sp = sub.add_parser("searchable-pdf", aliases=["pdf-tim-kiem"], help="Tạo Searchable PDF (ảnh gốc + lớp chữ OCR ẩn)")
    sp.add_argument("input")
    sp.add_argument("-o", "--output", required=True)
    sp.add_argument("--engine", default="auto")
    sp.add_argument("--lang", default="auto")
    sp.add_argument("--title", default="")
    sp.set_defaults(func=_cmd_searchable_pdf)

    sp = sub.add_parser("qa", aliases=["kiem-dinh"], help="Kiểm định chất lượng & toàn vẹn tài liệu")
    sp.add_argument("input")
    sp.add_argument("--artifact", action="append", default=[])
    sp.set_defaults(func=_cmd_qa)

    sp = sub.add_parser("pipeline", aliases=["quy-trinh"], help="Quy trình khép kín: Số hóa -> Chuẩn hóa -> QA -> Xuất đa định dạng")
    sp.add_argument("input")
    sp.add_argument("--out-dir", required=True)
    sp.add_argument("--formats", default="docx,pdf,md")
    sp.add_argument("--mode", default="auto", choices=["auto", "ocr", "htr", "asr", "web"])
    sp.add_argument("--engine", default="auto")
    sp.add_argument("--preset", default="academic_vn", choices=sorted(DOCX_THEMES.keys()))
    sp.add_argument("--theme", default="academic_navy", choices=sorted(PPTX_THEMES.keys()))
    sp.add_argument("--latex-template", default="article_vn", choices=list(LATEX_TEMPLATES))
    sp.add_argument("--header", default="")
    sp.add_argument("--footer", default="")
    sp.add_argument("--watermark", default="")
    sp.add_argument("--no-deskew", action="store_true")
    sp.add_argument("--hybrid-verify", action="store_true")
    sp.add_argument("--title", default="")
    sp.add_argument("--authors", default="")
    sp.add_argument("--subtitle", default="")
    sp.add_argument("--genre", default="")
    sp.add_argument("--verbatim", action="store_true")
    sp.add_argument("--interactive", action="store_true")
    sp.add_argument("--preflight-json", dest="preflight_json", action="store_true")
    sp.add_argument("--profile", default="")
    sp.add_argument("--save-profile", dest="save_profile", default="")
    sp.add_argument("--yes", action="store_true")
    sp.add_argument("--max-tokens", dest="max_tokens", type=int, default=0)
    sp.add_argument("--offline-only", dest="offline_only", action="store_true")
    sp.set_defaults(func=_cmd_pipeline)

    sp = sub.add_parser("batch", aliases=["hang-loat", "project"], help="Quản lý & chạy dự án số hóa hàng loạt có checkpoint/resume")
    sp.add_argument("inputs", nargs="*")
    sp.add_argument("--name", default="")
    sp.add_argument("--out-dir", default="")
    sp.add_argument("--formats", default="docx,pdf,md")
    sp.add_argument("--mode", default="auto")
    sp.add_argument("--engine", default="auto")
    sp.add_argument("--watermark", default="")
    sp.add_argument("--workers", type=int, default=2)
    sp.add_argument("--merge", action="store_true")
    sp.add_argument("--plan-only", action="store_true")
    sp.add_argument("--resume", dest="resume_id", default="")
    sp.add_argument("--list", action="store_true")
    sp.set_defaults(func=_cmd_batch)

    sp = sub.add_parser("book", aliases=["cuon-chieu"], help="Lập kế hoạch & số hóa sách lớn cuốn chiếu theo đơn vị trang")
    sp.add_argument("input")
    sp.add_argument("--title", default="")
    sp.add_argument("--out-dir", default="")
    sp.add_argument("--formats", default="docx,pdf,md")
    sp.add_argument("--max-pages", type=int, default=50)
    sp.add_argument("--engine", default="auto")
    sp.add_argument("--watermark", default="")
    sp.add_argument("--merge", action="store_true")
    sp.add_argument("--plan-only", action="store_true")
    sp.set_defaults(func=_cmd_book)

    sp = sub.add_parser("review", aliases=["hau-kiem"], help="Xem hàng đợi hậu kiểm HTR/OCR hoặc áp dụng bản sửa JSON")
    sp.add_argument("input")
    sp.add_argument("--apply-json", default="")
    sp.add_argument("-o", "--output", default="")
    sp.add_argument("--no-learn", action="store_true")
    sp.set_defaults(func=_cmd_review)

    sp = sub.add_parser("lexicon", aliases=["tu-dien"], help="Quản lý Từ điển sửa lỗi OCR/HTR/ASR cá nhân")
    sp.add_argument("--add", nargs=2, metavar=("WRONG", "RIGHT"))
    sp.add_argument("--remove", default="")
    sp.add_argument("--regex", action="store_true")
    sp.set_defaults(func=_cmd_lexicon)

    sp = sub.add_parser("to-brain", aliases=["sang-second-brain"], help="Xuất tài liệu sang gói KAS Second Brain (MOC + Wikilinks + Canvas)")
    sp.add_argument("input")
    sp.add_argument("--out-dir", required=True)
    sp.add_argument("--title", default="")
    sp.add_argument("--no-canvas", action="store_true")
    sp.add_argument("--no-flashcards", action="store_true")
    sp.add_argument("--single-note", action="store_true")
    sp.add_argument("--register-db", action="store_true")
    sp.set_defaults(func=_cmd_to_brain)


def _add_formula_translate_visual_subparsers(sub: Any) -> None:
    sp = sub.add_parser("formula", aliases=["cong-thuc"], help="Công thức khoa học OMML <-> LaTeX <-> MathML, NFC-safe & kiểm định")
    sp.add_argument("action", choices=["extract-omml", "extract_omml", "latex-to-omml", "latex_to_omml", "latex-to-mathml", "latex_to_mathml", "pretty", "normalize", "validate", "search-tokens", "search_tokens"])
    sp.add_argument("input", nargs="?", default="")
    sp.add_argument("--latex", default="")
    sp.add_argument("--text", default="")
    sp.add_argument("--omml-xml", dest="omml_xml", default="")
    sp.add_argument("--display", action="store_true")
    sp.add_argument("-o", "--output", default="")
    sp.set_defaults(func=_cmd_formula)

    sp = sub.add_parser("translate", aliases=["dich"], help="Dịch thuật học thuật bảo toàn cấu trúc Canonical IR & thuật ngữ")
    sp.add_argument("input", nargs="?", default="")
    sp.add_argument("--text", default="")
    sp.add_argument("--title", default="")
    sp.add_argument("--source-lang", dest="source_lang", default="en")
    sp.add_argument("--target-lang", dest="target_lang", default="vi")
    sp.add_argument("--backend", choices=["host_ai", "ollama", "argos", "openai_compat"], default="host_ai")
    sp.add_argument("--mode", choices=["translated_only", "bilingual_interlinear", "bilingual_side_by_side"], default="translated_only")
    sp.add_argument("--glossary", default="")
    sp.add_argument("--apply-packet", dest="apply_packet", default="")
    sp.add_argument("--model", default="")
    sp.add_argument("--host", default="http://127.0.0.1:11434")
    sp.add_argument("--api-key", dest="api_key", default="")
    sp.add_argument("--base-url", dest="base_url", default="https://api.openai.com/v1")
    sp.add_argument("--allow-cloud-egress", dest="allow_cloud_egress", action="store_true")
    sp.add_argument("--use-tm", dest="use_tm", action="store_true", default=True)
    sp.add_argument("--no-tm", dest="use_tm", action="store_false")
    sp.add_argument("--verify-tm", dest="verify_tm", action="store_true", default=False)
    sp.add_argument("--tm-db", dest="tm_db", default="")
    sp.add_argument("-o", "--output", default="")
    sp.add_argument("--format", default="auto", choices=["auto", *SUPPORTED_EXPORT_FORMATS])
    sp.set_defaults(func=_cmd_translate)

    sp = sub.add_parser("diagram", aliases=["so-do"], help="Sinh sơ đồ Mermaid + SVG (flowchart, mindmap, timeline, knowledge_graph)")
    sp.add_argument("input", nargs="?", default="")
    sp.add_argument("--spec", default="")
    sp.add_argument("--kind", default="")
    sp.add_argument("--title", default="")
    sp.add_argument("--theme", default="paper", choices=["paper", "ink"])
    sp.add_argument("--format", default="svg", choices=["svg", "mermaid", "mmd", "png"])
    sp.add_argument("-o", "--output", default="")
    sp.set_defaults(func=_cmd_diagram)

    sp = sub.add_parser("table", aliases=["bang"], help="Sinh bảng học thuật chuẩn APA 7th (Markdown, HTML, LaTeX, DOCX XML, XLSX)")
    sp.add_argument("input", nargs="?", default="")
    sp.add_argument("--raw", default="")
    sp.add_argument("--caption", default="")
    sp.add_argument("--note", default="")
    sp.add_argument("--table-num", dest="table_num", type=int, default=1)
    sp.add_argument("--lang", default="en")
    sp.add_argument("--format", default="markdown", choices=["markdown", "md", "html", "latex", "tex", "docx", "docx_xml", "xlsx"])
    sp.add_argument("-o", "--output", default="")
    sp.set_defaults(func=_cmd_table)

    sp = sub.add_parser("chart", aliases=["bieu-do"], help="Sinh biểu đồ khoa học Unicode SVG/PNG (bar, grouped_bar, horizontal_bar, line, scatter, heatmap)")
    sp.add_argument("input", nargs="?", default="")
    sp.add_argument("--spec", default="")
    sp.add_argument("--format", default="svg", choices=["svg", "png"])
    sp.add_argument("-o", "--output", default="")
    sp.set_defaults(func=_cmd_chart)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="kas studio",
        description="KAS Digitizer Studio — Số hóa tài liệu học thuật (OCR, HTR, ASR, Formula OMML, IR Translation, Academic Visuals, Web/Universal, Batch/Book).",
    )
    p.add_argument("--version", action="version", version=f"kas-digitizer-studio {__version__}")
    sub = p.add_subparsers(dest="cmd")
    _add_ingest_subparsers(sub)
    _add_build_and_project_subparsers(sub)
    _add_formula_translate_visual_subparsers(sub)
    return p


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    eff_argv = list(sys.argv[1:] if argv is None else argv)
    if not eff_argv or eff_argv[0] in {"-h", "--help"}:
        parser.print_help()
        return 0
    args = parser.parse_args(eff_argv)
    if not hasattr(args, "func"):
        parser.print_help()
        return 1
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
