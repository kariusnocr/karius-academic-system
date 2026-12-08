"""Giao diện dòng lệnh thống nhất `kas studio` / `kas-studio` (hỗ trợ cả tiếng Anh & bí danh tiếng Việt)."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import List, Optional

from karius_academic_system.studio import __version__
from karius_academic_system.studio.audio.transcriber import transcribe_audio_file
from karius_academic_system.studio.builders import (
    DOCX_THEMES,
    LATEX_TEMPLATES,
    PPTX_THEMES,
    SUPPORTED_EXPORT_FORMATS,
    build_searchable_pdf,
    export_document,
    export_to_second_brain,
)
from karius_academic_system.studio.core.engines import detect_all_engines
from karius_academic_system.studio.core.ir import CanonicalDocument
from karius_academic_system.studio.core.normalizer import PersonalLexicon, normalize_document
from karius_academic_system.studio.media.image_analyzer import (
    IMAGE_EXTENSIONS,
    analyze_image_file,
    find_visual_duplicates,
    images_report_to_document,
)
from karius_academic_system.studio.media.video_analyzer import analyze_video_file, video_to_lecture_document
from karius_academic_system.studio.pipelines.project import StudioProjectManager
from karius_academic_system.studio.pipelines.qa import audit_canonical_document
from karius_academic_system.studio.pipelines.studio import detect_input_kind, ingest_to_canonical, run_studio_pipeline
from karius_academic_system.studio.vision.htr import (
    apply_review_corrections,
    extract_review_queue,
    recognize_handwriting,
)
from karius_academic_system.studio.vision.ocr import ocr_image_to_document, ocr_pdf_to_document


def _print_json(data: object) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def _cmd_engines(_: argparse.Namespace) -> int:
    _print_json({"version": __version__, "formats": list(SUPPORTED_EXPORT_FORMATS), **detect_all_engines()})
    return 0


def _cmd_inspect(args: argparse.Namespace) -> int:
    p = Path(args.input).expanduser().resolve()
    kind = detect_input_kind(p)
    info = {
        "path": str(p),
        "exists": p.exists(),
        "detected_kind": kind,
        "size_bytes": p.stat().st_size if p.is_file() else 0,
    }
    _print_json(info)
    return 0


def _cmd_ocr(args: argparse.Namespace) -> int:
    src = Path(args.input).expanduser().resolve()
    if src.suffix.lower() == ".pdf":
        doc, pages = ocr_pdf_to_document(
            src,
            title=args.title,
            engine=args.engine,
            lang=args.lang,
            auto_deskew=not args.no_deskew,
            hybrid_verify=args.hybrid_verify,
        )
    else:
        doc, pages = ocr_image_to_document(
            src,
            title=args.title,
            engine=args.engine,
            lang=args.lang,
            preprocess_mode=args.preprocess,
            auto_deskew=not args.no_deskew,
            hybrid_verify=args.hybrid_verify,
        )
    out = Path(args.output).expanduser().resolve()
    built = export_document(doc, out, fmt=args.format)
    qa = audit_canonical_document(doc, artifact_paths=[built])
    _print_json({"ok": True, "output": str(built), "pages": len(pages), "qa": qa.to_dict()})
    return 0


def _cmd_htr(args: argparse.Namespace) -> int:
    src = Path(args.input).expanduser().resolve()
    doc, pages = recognize_handwriting(src, title=args.title, engine=args.engine, embed_page_images=args.embed_images)
    out = Path(args.output).expanduser().resolve()
    built = export_document(doc, out, fmt=args.format)
    qa = audit_canonical_document(doc, artifact_paths=[built])
    _print_json(
        {
            "ok": True,
            "output": str(built),
            "pages": [p.to_dict() for p in pages],
            "review_queue": extract_review_queue(doc),
            "qa": qa.to_dict(),
        }
    )
    return 0


def _cmd_transcribe(args: argparse.Namespace) -> int:
    src = Path(args.input).expanduser().resolve()
    doc, tr = transcribe_audio_file(
        src,
        title=args.title,
        engine=args.engine,
        language=args.language,
        model_size=args.model,
        diarize=not args.no_diarize,
        num_speakers=args.speakers,
        denoise=args.denoise,
        remove_fillers=args.remove_fillers,
    )
    out = Path(args.output).expanduser().resolve()
    built = export_document(doc, out, fmt=args.format, preset="transcript")
    qa = audit_canonical_document(doc, artifact_paths=[built])
    _print_json({"ok": True, "output": str(built), "transcription": tr.to_dict(), "qa": qa.to_dict()})
    return 0


def _cmd_analyze_image(args: argparse.Namespace) -> int:
    src = Path(args.input).expanduser().resolve()
    files = sorted(f for f in src.iterdir() if f.is_file() and f.suffix.lower() in IMAGE_EXTENSIONS) if src.is_dir() else [src]
    records = [analyze_image_file(f, enable_vision_llm=args.vision_llm) for f in files]
    payload: dict[str, object] = {
        "count": len(records),
        "duplicates": find_visual_duplicates(records) if len(records) > 1 else None,
        "records": [r.to_dict() for r in records],
    }
    if args.report:
        doc = images_report_to_document(records, title=args.title or f"Báo cáo Ảnh — {src.name}")
        built = export_document(doc, Path(args.report).expanduser().resolve())
        payload["report_path"] = str(built)
    _print_json(payload)
    return 0


def _cmd_analyze_video(args: argparse.Namespace) -> int:
    src = Path(args.input).expanduser().resolve()
    work = Path(args.work_dir).expanduser().resolve() if args.work_dir else None
    res = analyze_video_file(
        src,
        work_dir=work,
        enable_ocr=args.ocr,
        make_contact_sheet=args.contact_sheet,
        sample_interval_sec=args.interval,
    )
    _print_json(res.to_dict())
    return 0


def _cmd_lecture_notes(args: argparse.Namespace) -> int:
    src = Path(args.input).expanduser().resolve()
    sub = Path(args.subtitle).expanduser().resolve() if args.subtitle else None
    out = Path(args.output).expanduser().resolve()
    doc, vid = video_to_lecture_document(
        src,
        title=args.title,
        subtitle_path=sub,
        asr_engine=args.engine,
        enable_slide_ocr=args.ocr,
        sample_interval_sec=args.interval,
    )
    built = export_document(doc, out, fmt=args.format)
    qa = audit_canonical_document(doc, artifact_paths=[built])
    _print_json({"ok": True, "output": str(built), "slides": len(vid.slides), "qa": qa.to_dict()})
    return 0


def _cmd_normalize(args: argparse.Namespace) -> int:
    src = Path(args.input).expanduser().resolve()
    doc, _ = ingest_to_canonical(src)
    doc, rep = normalize_document(doc, mode=args.mode, remove_asr_fillers=args.remove_fillers)
    out = Path(args.output).expanduser().resolve()
    built = export_document(doc, out, fmt=args.format)
    _print_json({"ok": True, "output": str(built), "normalization": rep.to_dict()})
    return 0


def _cmd_build(args: argparse.Namespace) -> int:
    src = Path(args.input).expanduser().resolve()
    out = Path(args.output).expanduser().resolve()
    doc, _ = ingest_to_canonical(src, title=args.title)
    if args.authors:
        doc.metadata.authors = [a.strip() for a in args.authors.split(",") if a.strip()]
    if args.subtitle:
        doc.metadata.subtitle = args.subtitle
    built = export_document(
        doc,
        out,
        fmt=args.format,
        preset=args.preset,
        theme=args.theme,
        latex_template=args.latex_template,
        include_cover=not args.no_cover,
        include_toc=not args.no_toc,
        header_text=args.header,
        footer_text=args.footer,
        watermark=args.watermark,
        engine=args.pdf_engine,
    )
    qa = audit_canonical_document(doc, artifact_paths=[built])
    _print_json({"ok": True, "output": str(built), "qa": qa.to_dict()})
    return 0 if qa.passed else 1


def _cmd_searchable_pdf(args: argparse.Namespace) -> int:
    src = Path(args.input).expanduser().resolve()
    _, pages = ocr_image_to_document(src, engine=args.engine, lang=args.lang)
    pairs = [(Path(p.image_path), p.boxes or p.lines) for p in pages]
    out = build_searchable_pdf(pairs, Path(args.output).expanduser().resolve(), title=args.title or src.stem)
    _print_json({"ok": True, "output": str(out), "pages": len(pairs)})
    return 0


def _cmd_qa(args: argparse.Namespace) -> int:
    src = Path(args.input).expanduser().resolve()
    doc = CanonicalDocument.load(src) if src.suffix.lower() == ".json" else ingest_to_canonical(src)[0]
    arts = [Path(a).expanduser().resolve() for a in (args.artifact or [])]
    qa = audit_canonical_document(doc, artifact_paths=arts)
    _print_json(qa.to_dict())
    return 0 if qa.passed else 1


def _cmd_pipeline(args: argparse.Namespace) -> int:
    fmts = [f.strip().lower() for f in args.formats.split(",") if f.strip()]
    res = run_studio_pipeline(
        Path(args.input).expanduser().resolve(),
        Path(args.out_dir).expanduser().resolve(),
        formats=fmts,
        title=args.title,
        authors=[a.strip() for a in args.authors.split(",") if a.strip()] if args.authors else None,
        force_mode=args.mode,
        engine=args.engine,
        docx_preset=args.preset,
        pptx_theme=args.theme,
        latex_template=args.latex_template,
        header_text=args.header,
        footer_text=args.footer,
        watermark=args.watermark,
        auto_deskew=not args.no_deskew,
        hybrid_verify=args.hybrid_verify,
        subtitle_path=Path(args.subtitle).expanduser().resolve() if args.subtitle else None,
    )
    _print_json(res.to_dict())
    return 0 if (res.qa_report and res.qa_report.passed) else 1


def _cmd_batch(args: argparse.Namespace) -> int:
    mgr = StudioProjectManager()
    if args.list:
        _print_json({"ok": True, "projects": mgr.list_projects()})
        return 0
    if args.resume_id:
        res = mgr.run_project(args.resume_id, resume=True, max_workers=args.workers, merge_outputs=args.merge)
        _print_json(res)
        return 0 if res.get("ok") else 1
    if not args.inputs:
        _print_json({"ok": False, "error": "Cần cung cấp đường dẫn nguồn hoặc `--resume <project_id>` hoặc `--list`."})
        return 1
    fmts = [f.strip().lower() for f in args.formats.split(",") if f.strip()]
    proj = mgr.create_batch_project(
        name=args.name or "Dự án Hàng loạt",
        sources=[Path(s) for s in args.inputs],
        output_dir=Path(args.out_dir) if args.out_dir else None,
        formats=fmts,
        mode=args.mode,
        engine=args.engine,
        watermark=args.watermark,
    )
    if args.plan_only:
        _print_json({"ok": True, "project": proj.to_dict()})
        return 0
    res = mgr.run_project(proj.project_id, resume=True, max_workers=args.workers, merge_outputs=args.merge)
    _print_json(res)
    return 0 if res.get("ok") else 1


def _cmd_book(args: argparse.Namespace) -> int:
    mgr = StudioProjectManager()
    fmts = [f.strip().lower() for f in args.formats.split(",") if f.strip()]
    proj = mgr.create_rolling_book_project(
        name=args.title or Path(args.input).stem,
        source_path=Path(args.input),
        max_pages_per_unit=args.max_pages,
        output_dir=Path(args.out_dir) if args.out_dir else None,
        formats=fmts,
        engine=args.engine,
        watermark=args.watermark,
    )
    if args.plan_only:
        _print_json({"ok": True, "project": proj.to_dict()})
        return 0
    res = mgr.run_project(proj.project_id, resume=True, merge_outputs=args.merge)
    _print_json(res)
    return 0 if res.get("ok") else 1


def _cmd_rolling_audio(args: argparse.Namespace) -> int:
    mgr = StudioProjectManager()
    fmts = [f.strip().lower() for f in args.formats.split(",") if f.strip()] or ["docx", "json"]
    try:
        proj = mgr.create_rolling_audio_project(
            name=args.title or Path(args.input).stem,
            source_path=Path(args.input),
            max_unit_sec=args.max_unit_sec,
            output_dir=Path(args.out_dir).expanduser().resolve() if args.out_dir else None,
            formats=fmts,
            engine=args.engine,
            docx_preset=args.preset,
            drive_folder_id=args.drive_folder_id,
        )
        if args.plan_only:
            _print_json({"ok": True, "project_id": proj.project_id, "project": proj.to_dict()})
            return 0
        res = mgr.run_project(proj.project_id, resume=True, step_by_step=not args.auto_continue)
    except (ValueError, FileNotFoundError) as exc:
        _print_json({"ok": False, "error": str(exc)})
        return 1
    _print_json({"project_id": proj.project_id, **res})
    return 0 if res.get("ok") else 1


def _cmd_slice_unit(args: argparse.Namespace) -> int:
    mgr = StudioProjectManager()
    try:
        chunks = mgr.slice_unit_audio(
            args.project_id,
            args.item_id,
            max_subchunk_sec=args.max_subchunk_sec,
            output_format=args.output_format,
            out_dir=Path(args.out_dir).expanduser().resolve() if args.out_dir else None,
        )
    except (ValueError, FileNotFoundError) as exc:
        _print_json({"ok": False, "error": str(exc)})
        return 1
    _print_json(
        {
            "ok": True,
            "project_id": args.project_id,
            "item_id": args.item_id,
            "count": len(chunks),
            "chunks": chunks,
        }
    )
    return 0


def _cmd_record_unit(args: argparse.Namespace) -> int:
    mgr = StudioProjectManager()
    try:
        src = Path(args.doc_input).expanduser().resolve()
        if not src.is_file():
            raise FileNotFoundError(f"Không tìm thấy tệp tài liệu: {src}")
        preserve_verbatim = not args.no_verbatim
        doc = (
            CanonicalDocument.load(src)
            if src.suffix.lower() == ".json"
            else ingest_to_canonical(src, preserve_verbatim=preserve_verbatim)[0]
        )
        res = mgr.record_unit_document(
            args.project_id,
            args.item_id,
            doc,
            preserve_verbatim=preserve_verbatim,
            upload_to_drive=args.upload_drive,
            drive_units_folder_id=args.drive_units_folder_id,
        )
    except (ValueError, FileNotFoundError, RuntimeError, subprocess.SubprocessError) as exc:
        _print_json({"ok": False, "error": str(exc)})
        return 1
    _print_json(res)
    return 0 if res.get("ok") else 1


def _cmd_confirm_unit(args: argparse.Namespace) -> int:
    mgr = StudioProjectManager()
    try:
        proj = mgr.confirm_unit(args.project_id, args.item_id)
    except (ValueError, FileNotFoundError) as exc:
        _print_json({"ok": False, "error": str(exc)})
        return 1
    unit = next((it for it in proj.items if it.item_id == args.item_id), None)
    _print_json(
        {
            "ok": True,
            "project_id": proj.project_id,
            "item_id": args.item_id,
            "status": unit.status if unit else "completed",
            "confirmed": unit.confirmed if unit else True,
            "project": proj.to_dict(),
        }
    )
    return 0


def _cmd_split_unit(args: argparse.Namespace) -> int:
    has_page = args.at_page is not None
    has_sec = args.at_sec is not None
    if has_page == has_sec:
        _print_json(
            {
                "ok": False,
                "error": "Cần cung cấp đúng một trong hai tham số `--at-page` hoặc `--at-sec`.",
            }
        )
        return 1
    mgr = StudioProjectManager()
    try:
        if has_page:
            proj = mgr.split_unit(args.project_id, args.item_id, int(args.at_page))
        else:
            proj = mgr.split_audio_unit(args.project_id, args.item_id, float(args.at_sec))
    except (ValueError, FileNotFoundError) as exc:
        _print_json({"ok": False, "error": str(exc)})
        return 1
    _print_json({"ok": True, "project_id": proj.project_id, "project": proj.to_dict()})
    return 0


def _cmd_merge_units(args: argparse.Namespace) -> int:
    mgr = StudioProjectManager()
    try:
        proj = mgr.merge_units(args.project_id, args.item_id_a, args.item_id_b)
    except (ValueError, FileNotFoundError) as exc:
        _print_json({"ok": False, "error": str(exc)})
        return 1
    _print_json({"ok": True, "project_id": proj.project_id, "project": proj.to_dict()})
    return 0


def _cmd_merge_project(args: argparse.Namespace) -> int:
    mgr = StudioProjectManager()
    try:
        proj = mgr.get_project(args.project_id)
        if proj is None:
            raise ValueError(f"Không tìm thấy dự án: {args.project_id}")
        fmts = [f.strip().lower() for f in args.formats.split(",") if f.strip()] if args.formats else None
        res = mgr.merge_project_documents(
            proj,
            formats=fmts,
            require_all_confirmed=args.require_confirmed,
            add_unit_headings=not args.no_unit_headings,
        )
    except (ValueError, FileNotFoundError) as exc:
        _print_json({"ok": False, "error": str(exc)})
        return 1
    _print_json({"project_id": proj.project_id, **res})
    return 0 if res.get("ok") else 1


def _cmd_review(args: argparse.Namespace) -> int:
    src = Path(args.input).expanduser().resolve()
    doc = CanonicalDocument.load(src) if src.suffix.lower() == ".json" else ingest_to_canonical(src)[0]
    if args.apply_json:
        corrs = json.loads(Path(args.apply_json).expanduser().resolve().read_text(encoding="utf-8"))
        res = apply_review_corrections(doc, corrs, learn_lexicon=not args.no_learn)
        out_ir = Path(args.output).expanduser().resolve() if args.output else src
        if out_ir.suffix.lower() == ".json":
            doc.save(out_ir)
        else:
            export_document(doc, out_ir)
        _print_json({"ok": True, "saved": str(out_ir), **res})
        return 0
    q = extract_review_queue(doc)
    _print_json({"ok": True, "count": len(q), "review_queue": q})
    return 0


def _cmd_lexicon(args: argparse.Namespace) -> int:
    lex = PersonalLexicon()
    if args.add:
        wrong, right = args.add[0], args.add[1]
        changed = lex.add_rule(wrong, right, is_regex=args.regex)
        _print_json({"ok": True, "changed": changed, "lexicon": lex.to_dict()})
        return 0
    if args.remove:
        changed = lex.remove_rule(args.remove, is_regex=args.regex)
        _print_json({"ok": True, "changed": changed, "lexicon": lex.to_dict()})
        return 0
    _print_json({"ok": True, "lexicon": lex.to_dict()})
    return 0


def _cmd_to_brain(args: argparse.Namespace) -> int:
    src = Path(args.input).expanduser().resolve()
    doc = CanonicalDocument.load(src) if src.suffix.lower() == ".json" else ingest_to_canonical(src, title=args.title)[0]
    res = export_to_second_brain(
        doc,
        Path(args.out_dir).expanduser().resolve(),
        create_canvas=not args.no_canvas,
        create_flashcards=not args.no_flashcards,
        split_chapters=not args.single_note,
        register_in_db=args.register_db,
    )
    _print_json(res)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="kas studio",
        description="KAS Digitizer Studio v2 — Số hóa đa phương thức (OCR, HTR, Gỡ băng, Ảnh/Video, Batch/Cuốn chiếu) & Xuất bản (Word, PDF, PPTX, EPUB 3, LaTeX, Second Brain).",
    )
    p.add_argument("--version", action="version", version=f"kas-digitizer-studio {__version__}")
    sub = p.add_subparsers(dest="cmd")

    sp = sub.add_parser("engines", aliases=["dong-co"], help="Kiểm tra các động cơ OCR/HTR/ASR/Media/PDF khả dụng")
    sp.set_defaults(func=_cmd_engines)

    sp = sub.add_parser("inspect", aliases=["phan-tich"], help="Nhận diện định dạng và loại nguồn đầu vào")
    sp.add_argument("input")
    sp.set_defaults(func=_cmd_inspect)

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

    sp = sub.add_parser("transcribe", aliases=["go-bang"], help="Gỡ băng ghi âm/video hoặc chuẩn hóa phụ đề SRT/VTT")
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
    sp.set_defaults(func=_cmd_transcribe)

    sp = sub.add_parser("analyze-image", aliases=["phan-tich-anh"], help="Phân tích ảnh hoặc thư mục ảnh (EXIF, độ nét, dHash/pHash, trùng lặp)")
    sp.add_argument("input")
    sp.add_argument("--vision-llm", action="store_true")
    sp.add_argument("--report", default="", help="Đường dẫn xuất báo cáo (.docx/.pdf/.pptx/.epub/.tex/.md/.html)")
    sp.add_argument("--title", default="")
    sp.set_defaults(func=_cmd_analyze_image)

    sp = sub.add_parser("analyze-video", aliases=["phan-tich-video"], help="Phân tích video, phát hiện chuyển slide thích ứng & Contact Sheet")
    sp.add_argument("input")
    sp.add_argument("--work-dir", default="")
    sp.add_argument("--interval", type=float, default=15.0)
    sp.add_argument("--ocr", action="store_true")
    sp.add_argument("--contact-sheet", action="store_true")
    sp.set_defaults(func=_cmd_analyze_video)

    sp = sub.add_parser("lecture-notes", aliases=["bai-giang"], help="Chuyển video bài giảng thành Tài liệu đồng bộ Slide + Lời giảng")
    sp.add_argument("input")
    sp.add_argument("-o", "--output", required=True)
    sp.add_argument("--subtitle", default="", help="Tệp phụ đề .srt/.vtt có sẵn (tùy chọn)")
    sp.add_argument("--format", default="auto", choices=["auto", *SUPPORTED_EXPORT_FORMATS])
    sp.add_argument("--engine", default="auto")
    sp.add_argument("--interval", type=float, default=15.0)
    sp.add_argument("--ocr", action="store_true")
    sp.add_argument("--title", default="")
    sp.set_defaults(func=_cmd_lecture_notes)

    sp = sub.add_parser("normalize", aliases=["chuan-hoa"], help="Chuẩn hóa Unicode, SymbolMT PUA & chính tả tiếng Việt học thuật")
    sp.add_argument("input")
    sp.add_argument("-o", "--output", required=True)
    sp.add_argument("--mode", default="auto", choices=["auto", "ocr", "htr", "asr", "generic"])
    sp.add_argument("--format", default="auto", choices=["auto", *SUPPORTED_EXPORT_FORMATS])
    sp.add_argument("--remove-fillers", action="store_true")
    sp.set_defaults(func=_cmd_normalize)

    sp = sub.add_parser("build", aliases=["xay-dung"], help="Xây dựng tài liệu Word, PDF, PPTX, EPUB 3, LaTeX, MD/HTML/SRT/Second Brain")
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

    sp = sub.add_parser("searchable-pdf", aliases=["pdf-tim-kiem"], help="Tạo Searchable PDF (ảnh gốc + lớp chữ OCR ẩn có thể tìm kiếm)")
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

    sp = sub.add_parser("pipeline", aliases=["quy-trinh"], help="Quy trình khép kín: Số hóa → Chuẩn hóa → QA → Xuất đồng thời nhiều định dạng")
    sp.add_argument("input")
    sp.add_argument("--out-dir", required=True)
    sp.add_argument("--formats", default="docx,pdf,pptx,md")
    sp.add_argument("--mode", default="auto", choices=["auto", "ocr", "htr", "asr", "lecture"])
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
    sp.set_defaults(func=_cmd_pipeline)

    sp = sub.add_parser("batch", aliases=["hang-loat"], help="Quản lý & chạy dự án số hóa hàng loạt nhiều tệp có checkpoint/resume")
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

    sp = sub.add_parser("book", aliases=["cuon-chieu"], help="Lập kế hoạch & số hóa sách lớn cuốn chiếu theo đơn vị trang (checkpoint)")
    sp.add_argument("input")
    sp.add_argument("--title", default="")
    sp.add_argument("--out-dir", default="")
    sp.add_argument("--formats", default="docx,pdf,epub,md")
    sp.add_argument("--max-pages", type=int, default=50)
    sp.add_argument("--engine", default="auto")
    sp.add_argument("--watermark", default="")
    sp.add_argument("--merge", action="store_true")
    sp.add_argument("--plan-only", action="store_true")
    sp.set_defaults(func=_cmd_book)

    sp = sub.add_parser(
        "rolling-audio",
        aliases=["cuon-chieu-am-thanh"],
        help="Lập kế hoạch & số hóa âm thanh cuốn chiếu theo khoảng lặng và đơn vị thời lượng",
    )
    sp.add_argument("input")
    sp.add_argument("--title", default="")
    sp.add_argument("--out-dir", default="")
    sp.add_argument("--max-unit-sec", type=float, default=900.0)
    sp.add_argument("--formats", default="docx,json")
    sp.add_argument("--preset", default="standard_vn_12", choices=sorted(DOCX_THEMES.keys()))
    sp.add_argument("--engine", default="auto")
    sp.add_argument("--drive-folder-id", default="")
    sp.add_argument("--plan-only", action="store_true")
    sp.add_argument("--auto-continue", action="store_true")
    sp.set_defaults(func=_cmd_rolling_audio)

    sp = sub.add_parser(
        "slice-unit",
        aliases=["cat-don-vi"],
        help="Cắt một đơn vị âm thanh thành các phân đoạn con theo khoảng lặng",
    )
    sp.add_argument("project_id")
    sp.add_argument("item_id")
    sp.add_argument("--max-subchunk-sec", type=float, default=240.0)
    sp.add_argument("--output-format", default="aac", choices=["aac", "wav"])
    sp.add_argument("--out-dir", default="")
    sp.set_defaults(func=_cmd_slice_unit)

    sp = sub.add_parser(
        "record-unit",
        aliases=["ghi-nhan-don-vi"],
        help="Ghi nhận tài liệu số hóa (.kasdoc.json/.md/.docx/.txt/...) cho một đơn vị và xuất bản chờ xác nhận",
    )
    sp.add_argument("project_id")
    sp.add_argument("item_id")
    sp.add_argument("doc_input")
    sp.add_argument("--no-verbatim", action="store_true")
    sp.add_argument("--upload-drive", action="store_true")
    sp.add_argument("--drive-units-folder-id", default="")
    sp.set_defaults(func=_cmd_record_unit)

    sp = sub.add_parser(
        "confirm-unit",
        aliases=["xac-nhan-don-vi"],
        help="Xác nhận chất lượng đơn vị đã số hóa để mở khóa bước hợp nhất toàn tập",
    )
    sp.add_argument("project_id")
    sp.add_argument("item_id")
    sp.set_defaults(func=_cmd_confirm_unit)

    sp = sub.add_parser(
        "split-unit",
        aliases=["chia-don-vi"],
        help="Chia một đơn vị thành 2 đơn vị tại mốc trang (--at-page) hoặc mốc giây (--at-sec)",
    )
    sp.add_argument("project_id")
    sp.add_argument("item_id")
    sp.add_argument("--at-page", type=int, default=None)
    sp.add_argument("--at-sec", type=float, default=None)
    sp.set_defaults(func=_cmd_split_unit)

    sp = sub.add_parser(
        "merge-units",
        aliases=["gop-don-vi"],
        help="Gộp 2 đơn vị liên tiếp cùng trạng thái thành 1 đơn vị duy nhất",
    )
    sp.add_argument("project_id")
    sp.add_argument("item_id_a")
    sp.add_argument("item_id_b")
    sp.set_defaults(func=_cmd_merge_units)

    sp = sub.add_parser(
        "merge-project",
        aliases=["tong-hop-du-an"],
        help="Hợp nhất các đơn vị trong dự án thành tài liệu hoàn chỉnh kèm kiểm toán tỷ lệ bảo toàn ký tự",
    )
    sp.add_argument("project_id")
    sp.add_argument("--formats", default="")
    sp.add_argument("--require-confirmed", action="store_true")
    sp.add_argument("--no-unit-headings", action="store_true")
    sp.set_defaults(func=_cmd_merge_project)

    sp = sub.add_parser("review", aliases=["hau-kiem"], help="Xem hàng đợi hậu kiểm HTR/OCR hoặc áp dụng bản sửa JSON + học từ điển")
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

    sp = sub.add_parser("to-brain", aliases=["sang-second-brain"], help="Xuất tài liệu sang gói KAS Second Brain (MOC + Wikilinks + FSRS + JSON Canvas)")
    sp.add_argument("input")
    sp.add_argument("--out-dir", required=True)
    sp.add_argument("--title", default="")
    sp.add_argument("--no-canvas", action="store_true")
    sp.add_argument("--no-flashcards", action="store_true")
    sp.add_argument("--single-note", action="store_true")
    sp.add_argument("--register-db", action="store_true")
    sp.set_defaults(func=_cmd_to_brain)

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
