"""Bảng tuyến API KAS Digitizer Studio (OCR, HTR, Gỡ băng ghi âm, Phân tích Ảnh/Video & Xây dựng Word/PDF/PPTX).

Dùng chung 100% giữa `stdlib-http` (Windows 11 SAC-safe / Android Chaquopy) và FastAPI.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, List, Tuple

from karius_academic_system.studio.audio.transcriber import transcribe_audio_file
from karius_academic_system.studio.builders import SUPPORTED_EXPORT_FORMATS, export_document
from karius_academic_system.studio.core.engines import detect_all_engines
from karius_academic_system.studio.core.ir import CanonicalDocument
from karius_academic_system.studio.media.image_analyzer import analyze_image_file
from karius_academic_system.studio.media.video_analyzer import analyze_video_file
from karius_academic_system.studio.pipelines.qa import audit_canonical_document
from karius_academic_system.studio.pipelines.studio import (
    detect_input_kind,
    ingest_to_canonical,
    run_studio_pipeline,
)
from karius_academic_system.studio.vision.htr import recognize_handwriting
from karius_academic_system.studio.vision.ocr import ocr_image_to_document, ocr_pdf_to_document


def _require_path(body: Dict[str, Any], key: str = "source_path") -> Tuple[Path | None, str]:
    raw = str(body.get(key) or body.get("path") or "").strip()
    if not raw:
        return None, f"Thiếu tham số `{key}`."
    p = Path(raw).expanduser().resolve()
    if not p.exists():
        return None, f"Không tìm thấy đường dẫn: {p}"
    return p, ""


def _h_studio_engines(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    return 200, {"ok": True, "formats": list(SUPPORTED_EXPORT_FORMATS), "engines": detect_all_engines()}


def _h_studio_inspect(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    p, err = _require_path(body)
    if p is None:
        return 400, {"ok": False, "error": err}
    return 200, {
        "ok": True,
        "path": str(p),
        "detected_kind": detect_input_kind(p),
        "size_bytes": p.stat().st_size if p.is_file() else 0,
    }


def _h_studio_ocr(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    p, err = _require_path(body)
    if p is None:
        return 400, {"ok": False, "error": err}
    eng = str(body.get("engine") or "auto")
    lang = str(body.get("lang") or "auto")
    title = str(body.get("title") or "")
    if p.suffix.lower() == ".pdf":
        doc, pages = ocr_pdf_to_document(p, title=title, engine=eng, lang=lang)
    else:
        doc, pages = ocr_image_to_document(
            p,
            title=title,
            engine=eng,
            lang=lang,
            preprocess_mode=str(body.get("preprocess") or "auto"),
        )
    qa = audit_canonical_document(doc)
    return 200, {
        "ok": True,
        "doc_id": doc.doc_id,
        "pages": len(pages),
        "words": doc.word_count(),
        "preview": doc.plain_text()[:2000],
        "qa": qa.to_dict(),
    }


def _h_studio_htr(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    p, err = _require_path(body)
    if p is None:
        return 400, {"ok": False, "error": err}
    doc, pages = recognize_handwriting(
        p,
        title=str(body.get("title") or ""),
        engine=str(body.get("engine") or "auto"),
        embed_page_images=bool(body.get("embed_images", False)),
    )
    qa = audit_canonical_document(doc)
    return 200, {
        "ok": True,
        "doc_id": doc.doc_id,
        "pages": [pg.to_dict() for pg in pages],
        "preview": doc.plain_text()[:2000],
        "qa": qa.to_dict(),
    }


def _h_studio_transcribe(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    p, err = _require_path(body)
    if p is None:
        return 400, {"ok": False, "error": err}
    num_spk_raw = body.get("speakers")
    num_spk = int(num_spk_raw) if num_spk_raw is not None and str(num_spk_raw).isdigit() else None
    doc, tr = transcribe_audio_file(
        p,
        title=str(body.get("title") or ""),
        engine=str(body.get("engine") or "auto"),
        language=str(body.get("language") or "vi") or None,
        model_size=str(body.get("model") or "small"),
        diarize=bool(body.get("diarize", True)),
        num_speakers=num_spk,
        denoise=bool(body.get("denoise", False)),
        remove_fillers=bool(body.get("remove_fillers", False)),
    )
    qa = audit_canonical_document(doc)
    return 200, {
        "ok": True,
        "doc_id": doc.doc_id,
        "transcription": tr.to_dict(),
        "preview": doc.plain_text()[:2000],
        "qa": qa.to_dict(),
    }


def _h_studio_analyze_media(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    p, err = _require_path(body)
    if p is None:
        return 400, {"ok": False, "error": err}
    kind = str(body.get("kind") or "auto").lower()
    if kind == "video" or p.suffix.lower() in {".mp4", ".mkv", ".mov", ".avi", ".webm", ".ts"}:
        res_v = analyze_video_file(
            p,
            enable_ocr=bool(body.get("ocr", False)),
            make_contact_sheet=bool(body.get("contact_sheet", False)),
            sample_interval_sec=float(body.get("interval") or 15.0),
        )
        return 200, {"ok": True, "kind": "video", "analysis": res_v.to_dict()}
    res_i = analyze_image_file(p, enable_vision_llm=bool(body.get("vision_llm", False)))
    return 200, {"ok": True, "kind": "image", "analysis": res_i.to_dict()}


def _h_studio_build(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    p, err = _require_path(body)
    if p is None:
        return 400, {"ok": False, "error": err}
    out_raw = str(body.get("output_path") or "").strip()
    if not out_raw:
        return 400, {"ok": False, "error": "Thiếu tham số `output_path`."}
    out_p = Path(out_raw).expanduser().resolve()
    doc, kind = ingest_to_canonical(p, title=str(body.get("title") or ""))
    authors = body.get("authors")
    if isinstance(authors, list):
        doc.metadata.authors = [str(a).strip() for a in authors if str(a).strip()]
    built = export_document(
        doc,
        out_p,
        fmt=str(body.get("format") or "auto"),
        preset=str(body.get("preset") or "academic_vn"),
        theme=str(body.get("theme") or "academic_navy"),
        include_cover=bool(body.get("include_cover", True)),
        include_toc=bool(body.get("include_toc", True)),
        engine=str(body.get("pdf_engine") or "auto"),
    )
    qa = audit_canonical_document(doc, artifact_paths=[built])
    return 200, {"ok": True, "detected_kind": kind, "output_path": str(built), "qa": qa.to_dict()}


def _h_studio_pipeline(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    p, err = _require_path(body)
    if p is None:
        return 400, {"ok": False, "error": err}
    out_raw = str(body.get("output_dir") or "").strip()
    if not out_raw:
        return 400, {"ok": False, "error": "Thiếu tham số `output_dir`."}
    raw_fmts = body.get("formats")
    if isinstance(raw_fmts, list) and raw_fmts:
        fmts = [str(f).strip().lower() for f in raw_fmts if str(f).strip()]
    elif isinstance(raw_fmts, str) and raw_fmts.strip():
        fmts = [f.strip().lower() for f in raw_fmts.split(",") if f.strip()]
    else:
        fmts = ["docx", "pdf", "pptx", "md"]
    sub_raw = str(body.get("subtitle_path") or "").strip()
    res = run_studio_pipeline(
        p,
        Path(out_raw).expanduser().resolve(),
        formats=fmts,
        title=str(body.get("title") or ""),
        force_mode=str(body.get("mode") or "auto"),
        engine=str(body.get("engine") or "auto"),
        docx_preset=str(body.get("preset") or "academic_vn"),
        pptx_theme=str(body.get("theme") or "academic_navy"),
        subtitle_path=Path(sub_raw).expanduser().resolve() if sub_raw else None,
    )
    return 200, {"ok": True, "result": res.to_dict()}


def _h_studio_qa(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    p, err = _require_path(body)
    if p is None:
        return 400, {"ok": False, "error": err}
    doc = CanonicalDocument.load(p) if p.suffix.lower() == ".json" else ingest_to_canonical(p)[0]
    raw_arts = body.get("artifact_paths") or []
    arts = [Path(str(a)).expanduser().resolve() for a in raw_arts if str(a).strip()]
    qa = audit_canonical_document(doc, artifact_paths=arts)
    return 200, {"ok": True, "qa": qa.to_dict()}


def build_studio_routes(route_cls: Callable[..., Any]) -> List[Any]:
    """Khai báo toàn bộ tuyến `/api/studio/*` tương thích 100% FastAPI và stdlib-http."""
    return [
        route_cls("GET", "/api/studio/engines", _h_studio_engines, summary="Trạng thái động cơ OCR, HTR, ASR, Media & Xuất bản Studio"),
        route_cls("POST", "/api/studio/inspect", _h_studio_inspect, summary="Nhận diện định dạng và loại nguồn đầu vào Studio"),
        route_cls("POST", "/api/studio/ocr", _h_studio_ocr, summary="Số hóa OCR đa động cơ (bố cục 2 cột, PDF/ảnh)"),
        route_cls("POST", "/api/studio/htr", _h_studio_htr, summary="Nhận dạng chữ viết tay HTR (tẩy dòng kẻ, tách dòng, review queue)"),
        route_cls("POST", "/api/studio/transcribe", _h_studio_transcribe, summary="Gỡ băng ghi âm/video + phân tách người nói + nhập SRT/VTT"),
        route_cls("POST", "/api/studio/analyze-media", _h_studio_analyze_media, summary="Phân tích ảnh (EXIF/pHash) hoặc video (slide thích ứng)"),
        route_cls("POST", "/api/studio/build", _h_studio_build, summary="Xây dựng tài liệu Word (.docx), PDF (.pdf), PowerPoint (.pptx), MD/HTML/SRT"),
        route_cls("POST", "/api/studio/pipeline", _h_studio_pipeline, summary="Chạy trọn quy trình Số hóa → Chuẩn hóa → QA → Xuất đa định dạng"),
        route_cls("POST", "/api/studio/qa", _h_studio_qa, summary="Kiểm định chất lượng tài liệu Canonical IR & tệp xuất bản"),
    ]
