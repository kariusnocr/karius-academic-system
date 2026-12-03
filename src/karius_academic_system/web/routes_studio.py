"""Bảng tuyến API KAS Digitizer Studio v2 (OCR, HTR Review Loop, ASR, Media, Builders, Batch/Rolling Projects & Second Brain).

Dùng chung 100% giữa `stdlib-http` (Windows 11 SAC-safe / Android Chaquopy) và FastAPI.
"""

from __future__ import annotations

import base64
import io
import os
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from karius_academic_system.studio.audio.transcriber import transcribe_audio_file
from karius_academic_system.studio.builders import (
    DOCX_THEMES,
    LATEX_TEMPLATES,
    PPTX_THEMES,
    SUPPORTED_EXPORT_FORMATS,
    export_document,
    export_to_second_brain,
)
from karius_academic_system.studio.core.engines import detect_all_engines, has_python_module
from karius_academic_system.studio.core.ir import CanonicalDocument
from karius_academic_system.studio.core.normalizer import PersonalLexicon, normalize_v6_filename
from karius_academic_system.studio.media.image_analyzer import IMAGE_EXTENSIONS, analyze_image_file
from karius_academic_system.studio.media.video_analyzer import analyze_video_file
from karius_academic_system.studio.pipelines.project import StudioProjectManager
from karius_academic_system.studio.pipelines.qa import audit_canonical_document
from karius_academic_system.studio.pipelines.studio import (
    detect_input_kind,
    ingest_to_canonical,
    run_studio_pipeline,
)
from karius_academic_system.studio.vision.htr import (
    apply_review_corrections,
    extract_review_queue,
    recognize_handwriting,
)
from karius_academic_system.studio.vision.ocr import ocr_image_to_document, ocr_pdf_to_document


def _studio_workspace_dir(subdir: str = "outputs") -> Path:
    data_dir = os.environ.get("KAS_DATA_DIR", "").strip()
    base = Path(data_dir).expanduser() if data_dir else (Path.home() / ".local" / "share" / "kas")
    out = (base / "studio" / subdir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    return out


def _resolve_vault_or_local_path(raw: str) -> Optional[Path]:
    s = (raw or "").strip()
    if not s:
        return None
    p = Path(s).expanduser()
    if p.is_absolute() and p.exists():
        return p.resolve()
    # Thử giải đường dẫn tương đối trong kho KAS đang hoạt động (active local vault)
    try:
        from karius_academic_system import core as sc

        root_str = str(getattr(sc, "VAULT_ROOT", "") or "").strip()
        if not root_str:
            av = sc.get_vault_registry().get_active_vault()
            if av and av.root:
                root_str = str(av.root).strip()
        if root_str:
            root_p = Path(root_str).expanduser().resolve()
            cand = (root_p / s.lstrip("/\\")).resolve()
            if str(cand).startswith(str(root_p)) and cand.exists():
                return cand
    except Exception:
        pass
    if p.exists():
        return p.resolve()
    return None


def _require_path(body: Dict[str, Any], key: str = "source_path") -> Tuple[Optional[Path], str]:
    raw = str(body.get(key) or body.get("path") or "").strip()
    if not raw:
        return None, f"Thiếu tham số `{key}`."
    resolved = _resolve_vault_or_local_path(raw)
    if resolved is None:
        return None, f"Không tìm thấy đường dẫn: {raw}"
    return resolved, ""


def _h_studio_engines(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    return 200, {
        "ok": True,
        "formats": list(SUPPORTED_EXPORT_FORMATS),
        "docx_presets": sorted(DOCX_THEMES.keys()),
        "pptx_themes": sorted(PPTX_THEMES.keys()),
        "latex_templates": list(LATEX_TEMPLATES),
        "default_output_dir": str(_studio_workspace_dir("outputs")),
        "engines": detect_all_engines(),
    }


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


def _h_studio_upload(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    """Nhận tệp tải lên dạng Base64 JSON (tương thích 100% stdlib-http & FastAPI) lưu vào thư mục staging Studio."""
    raw_name = str(body.get("filename") or body.get("name") or "").strip()
    b64_data = str(body.get("content_base64") or body.get("data_base64") or "").strip()
    if not raw_name or not b64_data:
        return 400, {"ok": False, "error": "Thiếu `filename` hoặc `content_base64`."}
    if "," in b64_data and b64_data.startswith("data:"):
        b64_data = b64_data.split(",", 1)[1]
    try:
        blob = base64.b64decode(b64_data, validate=False)
    except Exception as exc:
        return 400, {"ok": False, "error": f"Dữ liệu Base64 không hợp lệ: {exc}"}
    if len(blob) > 64 * 1024 * 1024:
        return 413, {"ok": False, "error": "Tệp vượt quá giới hạn tải trực tiếp 64 MB."}

    safe_name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", Path(raw_name).name).strip(" .") or "upload.bin"
    up_dir = _studio_workspace_dir("uploads")
    dest = up_dir / safe_name
    if dest.exists():
        stem, suf = dest.stem, dest.suffix
        idx = 1
        while dest.exists():
            dest = up_dir / f"{stem}_{idx}{suf}"
            idx += 1
    dest.write_bytes(blob)
    return 200, {
        "ok": True,
        "path": str(dest),
        "filename": dest.name,
        "size_bytes": len(blob),
        "detected_kind": detect_input_kind(dest),
    }


def _h_studio_preview_image(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    """Trả về ảnh gốc dạng Data URI (có thu gọn an toàn) phục vụ đối chiếu Side-by-Side trên Workbench."""
    raw = str(query.get("path") or body.get("path") or "").strip()
    p = _resolve_vault_or_local_path(raw)
    if p is None or not p.is_file():
        return 404, {"ok": False, "error": f"Không tìm thấy tệp ảnh: {raw}"}
    if p.suffix.lower() not in IMAGE_EXTENSIONS:
        return 400, {"ok": False, "error": f"Tệp không phải định dạng ảnh hỗ trợ: {p.suffix}"}

    w, h = 0, 0
    if has_python_module("PIL"):
        from PIL import Image  # type: ignore

        with Image.open(p) as im:
            rgb = im.convert("RGB")
            rgb.thumbnail((1400, 1800))
            w, h = rgb.size
            buf = io.BytesIO()
            rgb.save(buf, format="PNG")
            b64 = base64.b64encode(buf.getvalue()).decode("ascii")
            mime = "image/png"
    else:
        b64 = base64.b64encode(p.read_bytes()).decode("ascii")
        mime = "image/jpeg" if p.suffix.lower() in {".jpg", ".jpeg"} else "image/png"

    return 200, {
        "ok": True,
        "path": str(p),
        "width": w,
        "height": h,
        "data_uri": f"data:{mime};base64,{b64}",
    }


def _h_studio_ocr(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    p, err = _require_path(body)
    if p is None:
        return 400, {"ok": False, "error": err}
    eng = str(body.get("engine") or "auto")
    lang = str(body.get("lang") or "auto")
    title = str(body.get("title") or "")
    auto_deskew = bool(body.get("auto_deskew", True))
    hybrid_verify = bool(body.get("hybrid_verify", False))
    if p.suffix.lower() == ".pdf":
        doc, pages = ocr_pdf_to_document(
            p,
            title=title,
            engine=eng,
            lang=lang,
            auto_deskew=auto_deskew,
            hybrid_verify=hybrid_verify,
        )
    else:
        doc, pages = ocr_image_to_document(
            p,
            title=title,
            engine=eng,
            lang=lang,
            preprocess_mode=str(body.get("preprocess") or "auto"),
            auto_deskew=auto_deskew,
            hybrid_verify=hybrid_verify,
        )
    ir_path = doc.save(_studio_workspace_dir("ir") / f"{normalize_v6_filename(doc.metadata.title, max_len=60)}_{doc.doc_id[:6]}.kasdoc.json")
    qa = audit_canonical_document(doc)
    return 200, {
        "ok": True,
        "doc_id": doc.doc_id,
        "ir_json_path": str(ir_path),
        "pages": len(pages),
        "words": doc.word_count(),
        "preview": doc.plain_text()[:2000],
        "review_queue": extract_review_queue(doc),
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
    ir_path = doc.save(_studio_workspace_dir("ir") / f"{normalize_v6_filename(doc.metadata.title, max_len=60)}_{doc.doc_id[:6]}.kasdoc.json")
    qa = audit_canonical_document(doc)
    return 200, {
        "ok": True,
        "doc_id": doc.doc_id,
        "ir_json_path": str(ir_path),
        "pages": [pg.to_dict() for pg in pages],
        "review_queue": extract_review_queue(doc),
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
    ir_path = doc.save(_studio_workspace_dir("ir") / f"{normalize_v6_filename(doc.metadata.title, max_len=60)}_{doc.doc_id[:6]}.kasdoc.json")
    qa = audit_canonical_document(doc)
    return 200, {
        "ok": True,
        "doc_id": doc.doc_id,
        "ir_json_path": str(ir_path),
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
        latex_template=str(body.get("latex_template") or "article_vn"),
        include_cover=bool(body.get("include_cover", True)),
        include_toc=bool(body.get("include_toc", True)),
        header_text=str(body.get("header_text") or ""),
        footer_text=str(body.get("footer_text") or ""),
        watermark=str(body.get("watermark") or ""),
        citations=body.get("citations"),
        engine=str(body.get("pdf_engine") or "auto"),
    )
    qa = audit_canonical_document(doc, artifact_paths=[built])
    return 200, {"ok": True, "detected_kind": kind, "output_path": str(built), "qa": qa.to_dict()}


def _h_studio_pipeline(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    p, err = _require_path(body)
    if p is None:
        return 400, {"ok": False, "error": err}
    out_raw = str(body.get("output_dir") or "").strip()
    out_dir = Path(out_raw).expanduser().resolve() if out_raw else (_studio_workspace_dir("outputs") / normalize_v6_filename(p.stem, max_len=48))
    raw_fmts = body.get("formats")
    if isinstance(raw_fmts, list) and raw_fmts:
        fmts = [str(f).strip().lower() for f in raw_fmts if str(f).strip()]
    elif isinstance(raw_fmts, str) and raw_fmts.strip():
        fmts = [f.strip().lower() for f in raw_fmts.split(",") if f.strip()]
    else:
        fmts = ["docx", "pdf", "pptx", "md"]
    sub_raw = str(body.get("subtitle_path") or "").strip()
    cits = body.get("citations") if isinstance(body.get("citations"), list) else None
    res = run_studio_pipeline(
        p,
        out_dir,
        formats=fmts,
        title=str(body.get("title") or ""),
        force_mode=str(body.get("mode") or "auto"),
        engine=str(body.get("engine") or "auto"),
        docx_preset=str(body.get("preset") or "academic_vn"),
        pptx_theme=str(body.get("theme") or "academic_navy"),
        latex_template=str(body.get("latex_template") or "article_vn"),
        header_text=str(body.get("header_text") or ""),
        footer_text=str(body.get("footer_text") or ""),
        watermark=str(body.get("watermark") or ""),
        citations=cits,
        auto_deskew=bool(body.get("auto_deskew", True)),
        hybrid_verify=bool(body.get("hybrid_verify", False)),
        extract_figures=bool(body.get("extract_figures", False)),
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


def _h_studio_document_get(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    """Đọc `CanonicalDocument` (`.kasdoc.json` hoặc bất kỳ tệp nguồn nào) kèm `review_queue` & `qa` cho Workbench."""
    raw = str(query.get("path") or body.get("path") or "").strip()
    p = _resolve_vault_or_local_path(raw)
    if p is None:
        return 400, {"ok": False, "error": f"Không tìm thấy tài liệu: {raw}"}
    doc = CanonicalDocument.load(p) if p.suffix.lower() == ".json" else ingest_to_canonical(p)[0]
    qa = audit_canonical_document(doc)
    review_q = extract_review_queue(doc)
    src_p = Path(doc.metadata.source_path) if doc.metadata.source_path else None
    source_is_img = bool(src_p and src_p.is_file() and src_p.suffix.lower() in IMAGE_EXTENSIONS)
    return 200, {
        "ok": True,
        "path": str(p),
        "doc": doc.to_dict(),
        "review_queue": review_q,
        "qa": qa.to_dict(),
        "source_is_image": source_is_img,
        "source_image_path": str(src_p) if source_is_img and src_p else "",
    }


def _h_studio_review_apply(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    """Áp dụng chỉnh sửa hậu kiểm HTR/OCR vào `.kasdoc.json`, tự học `PersonalLexicon` & tái xuất tài liệu."""
    p, err = _require_path(body, key="ir_path")
    if p is None:
        p, err = _require_path(body, key="source_path")
    if p is None:
        return 400, {"ok": False, "error": err}

    doc = CanonicalDocument.load(p) if p.suffix.lower() == ".json" else ingest_to_canonical(p)[0]
    corrections = body.get("corrections") or []
    res = apply_review_corrections(
        doc,
        corrections,
        learn_lexicon=bool(body.get("learn_lexicon", True)),
        re_normalize=bool(body.get("re_normalize", False)),
    )
    save_target = p if p.suffix.lower() == ".json" else (_studio_workspace_dir("ir") / f"{p.stem}_reviewed.kasdoc.json")
    doc.save(save_target)

    reexported: Dict[str, str] = {}
    artifacts: List[Path] = []
    raw_fmts = body.get("reexport_formats") or []
    if isinstance(raw_fmts, str):
        raw_fmts = [f.strip() for f in raw_fmts.split(",") if f.strip()]
    if raw_fmts:
        out_dir = Path(str(body.get("output_dir") or save_target.parent)).expanduser().resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        stem = normalize_v6_filename(doc.metadata.title or save_target.stem, max_len=72)
        for fmt in raw_fmts:
            fc = str(fmt).lower().lstrip(".")
            dest = (out_dir / f"{stem}_SecondBrain") if fc in {"second_brain", "brain"} else (out_dir / f"{stem}.{fc}")
            built = export_document(doc, dest, fmt=fc)
            reexported[fc] = str(built)
            artifacts.append(built)

    qa = audit_canonical_document(doc, artifact_paths=artifacts)
    return 200, {
        "ok": True,
        "ir_json_path": str(save_target),
        "review": res,
        "reexported": reexported,
        "qa": qa.to_dict(),
    }


def _h_studio_lexicon_get(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    lex = PersonalLexicon()
    return 200, {"ok": True, "lexicon": lex.to_dict()}


def _h_studio_lexicon_post(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    lex = PersonalLexicon()
    action = str(body.get("action") or "add").lower().strip()
    wrong = str(body.get("wrong") or body.get("pattern") or "").strip()
    right = str(body.get("right") or body.get("replacement") or "").strip()
    is_rx = bool(body.get("is_regex", False))
    if action == "add":
        if not wrong or not right:
            return 400, {"ok": False, "error": "Cần cung cấp `wrong` và `right`."}
        try:
            changed = lex.add_rule(wrong, right, is_regex=is_rx)
        except re.error as exc:
            return 400, {"ok": False, "error": f"Regex không hợp lệ: {exc}"}
        return 200, {"ok": True, "changed": changed, "lexicon": lex.to_dict()}
    if action == "remove":
        if not wrong:
            return 400, {"ok": False, "error": "Cần cung cấp khóa `wrong` cần xóa."}
        changed = lex.remove_rule(wrong, is_regex=is_rx)
        return 200, {"ok": True, "changed": changed, "lexicon": lex.to_dict()}
    return 400, {"ok": False, "error": f"Hành động lexicon không hợp lệ: {action}"}


def _h_studio_projects_get(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    mgr = StudioProjectManager()
    pid = str(query.get("project_id") or "").strip()
    if pid:
        proj = mgr.get_project(pid)
        if proj is None:
            return 404, {"ok": False, "error": f"Không tìm thấy dự án: {pid}"}
        return 200, {"ok": True, "project": proj.to_dict()}
    return 200, {"ok": True, "projects": mgr.list_projects()}


def _h_studio_projects_post(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    mgr = StudioProjectManager()
    action = str(body.get("action") or "create_batch").lower().strip()

    if action == "delete":
        pid = str(body.get("project_id") or "").strip()
        if not pid:
            return 400, {"ok": False, "error": "Thiếu `project_id`."}
        ok = mgr.delete_project(pid)
        return (200 if ok else 404), {"ok": ok, "project_id": pid}

    if action == "split_unit":
        pid = str(body.get("project_id") or "").strip()
        item_id = str(body.get("item_id") or "").strip()
        split_at = int(body.get("split_at_page") or 0)
        try:
            proj = mgr.split_unit(pid, item_id, split_at)
            return 200, {"ok": True, "project": proj.to_dict()}
        except Exception as exc:
            return 400, {"ok": False, "error": str(exc)}

    if action == "merge_units":
        pid = str(body.get("project_id") or "").strip()
        try:
            proj = mgr.merge_units(pid, str(body.get("item_id_a") or ""), str(body.get("item_id_b") or ""))
            return 200, {"ok": True, "project": proj.to_dict()}
        except Exception as exc:
            return 400, {"ok": False, "error": str(exc)}

    if action == "merge_outputs":
        pid = str(body.get("project_id") or "").strip()
        proj_opt = mgr.get_project(pid)
        if proj_opt is None:
            return 404, {"ok": False, "error": f"Không tìm thấy dự án: {pid}"}
        fmts = body.get("formats") if isinstance(body.get("formats"), list) else None
        merged = mgr.merge_project_documents(proj_opt, formats=fmts)
        return 200, {"ok": True, "merged": merged, "project": proj_opt.to_dict()}

    raw_fmts = body.get("formats")
    if isinstance(raw_fmts, list) and raw_fmts:
        fmts = [str(f).strip().lower() for f in raw_fmts if str(f).strip()]
    elif isinstance(raw_fmts, str) and raw_fmts.strip():
        fmts = [f.strip().lower() for f in raw_fmts.split(",") if f.strip()]
    else:
        fmts = ["docx", "pdf", "md"]
    out_raw = str(body.get("output_dir") or "").strip()
    out_dir = Path(out_raw).expanduser().resolve() if out_raw else None

    if action == "create_book":
        p, err = _require_path(body)
        if p is None:
            return 400, {"ok": False, "error": err}
        proj = mgr.create_rolling_book_project(
            name=str(body.get("name") or p.stem),
            source_path=p,
            max_pages_per_unit=max(1, int(body.get("max_pages_per_unit") or 50)),
            total_pages_override=int(body["total_pages"]) if body.get("total_pages") else None,
            toc_entries=body.get("toc_entries") if isinstance(body.get("toc_entries"), list) else None,
            output_dir=out_dir,
            formats=fmts,
            engine=str(body.get("engine") or "auto"),
            docx_preset=str(body.get("preset") or "academic_vn"),
            watermark=str(body.get("watermark") or ""),
            drive_folder_id=str(body.get("drive_folder_id") or ""),
        )
        return 200, {"ok": True, "project": proj.to_dict()}

    # Mặc định: create_batch
    raw_sources = body.get("sources") or body.get("source_paths") or []
    if isinstance(raw_sources, str):
        raw_sources = [s.strip() for s in raw_sources.splitlines() if s.strip()]
    if not raw_sources and body.get("source_path"):
        raw_sources = [str(body["source_path"])]
    resolved_srcs: List[Path] = []
    for rs in raw_sources:
        rp = _resolve_vault_or_local_path(str(rs))
        if rp is not None:
            resolved_srcs.append(rp)
    if not resolved_srcs:
        return 400, {"ok": False, "error": "Cần cung cấp ít nhất 1 đường dẫn nguồn hợp lệ (`sources`)."}
    proj = mgr.create_batch_project(
        name=str(body.get("name") or "Dự án Số hóa Hàng loạt"),
        sources=resolved_srcs,
        output_dir=out_dir,
        formats=fmts,
        mode=str(body.get("mode") or "auto"),
        engine=str(body.get("engine") or "auto"),
        docx_preset=str(body.get("preset") or "academic_vn"),
        pptx_theme=str(body.get("theme") or "academic_navy"),
        latex_template=str(body.get("latex_template") or "article_vn"),
        watermark=str(body.get("watermark") or ""),
        auto_deskew=bool(body.get("auto_deskew", True)),
        hybrid_verify=bool(body.get("hybrid_verify", False)),
        drive_folder_id=str(body.get("drive_folder_id") or ""),
    )
    return 200, {"ok": True, "project": proj.to_dict()}


def _h_studio_projects_run(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    pid = str(body.get("project_id") or "").strip()
    if not pid:
        return 400, {"ok": False, "error": "Thiếu `project_id`."}
    mgr = StudioProjectManager()
    proj = mgr.get_project(pid)
    if proj is None:
        return 404, {"ok": False, "error": f"Không tìm thấy dự án: {pid}"}

    if bool(body.get("background", False)):
        from karius_academic_system.core.job_queue import get_job_queue
        from karius_academic_system.web import routes_v2

        spec = routes_v2.JOB_KINDS.get("studio-batch")
        if spec is None:
            return 500, {"ok": False, "error": "Chưa đăng ký tác vụ nền `studio-batch`."}
        label, fn = spec
        job_params: Dict[str, Any] = dict(body)
        job = get_job_queue().submit(
            "studio-batch",
            lambda ctx: fn(ctx, job_params),
            title=f"{label}: {proj.name}",
            params=job_params,
        )
        return 202, {"ok": True, "queued": True, "job": job}

    res = mgr.run_project(
        pid,
        resume=bool(body.get("resume", True)),
        max_workers=max(1, int(body.get("max_workers") or 2)),
        merge_outputs=bool(body.get("merge_outputs", False)),
        upload_to_drive=bool(body.get("upload_to_drive", False)),
    )
    return 200, res


def _h_studio_export_brain(params: Dict[str, str], query: Dict[str, str], body: Dict[str, Any]) -> Tuple[int, Any]:
    p, err = _require_path(body)
    if p is None:
        return 400, {"ok": False, "error": err}
    doc = CanonicalDocument.load(p) if p.suffix.lower() == ".json" else ingest_to_canonical(p, title=str(body.get("title") or ""))[0]
    out_raw = str(body.get("output_dir") or "").strip()
    out_dir = (
        Path(out_raw).expanduser().resolve()
        if out_raw
        else (_studio_workspace_dir("second_brain") / normalize_v6_filename(doc.metadata.title or p.stem, max_len=52))
    )
    res = export_to_second_brain(
        doc,
        out_dir,
        create_canvas=bool(body.get("create_canvas", True)),
        create_flashcards=bool(body.get("create_flashcards", True)),
        split_chapters=bool(body.get("split_chapters", True)),
        register_in_db=bool(body.get("register_in_db", True)),
    )
    return 200, res


def build_studio_routes(route_cls: Callable[..., Any]) -> List[Any]:
    """Khai báo toàn bộ 18 tuyến `/api/studio/*` tương thích 100% FastAPI và stdlib-http."""
    return [
        route_cls("GET", "/api/studio/engines", _h_studio_engines, summary="Trạng thái động cơ OCR, HTR, ASR, Media & Xuất bản Studio"),
        route_cls("POST", "/api/studio/inspect", _h_studio_inspect, summary="Nhận diện định dạng và loại nguồn đầu vào Studio"),
        route_cls("POST", "/api/studio/upload", _h_studio_upload, summary="Tải tệp nguồn dạng Base64 lên không gian làm việc Digitizer Studio"),
        route_cls("GET", "/api/studio/preview-image", _h_studio_preview_image, summary="Lấy ảnh gốc dạng Data URI phục vụ đối chiếu Side-by-Side"),
        route_cls("POST", "/api/studio/ocr", _h_studio_ocr, summary="Số hóa OCR đa động cơ (2 cột, bảng, công thức, Hybrid LLM)"),
        route_cls("POST", "/api/studio/htr", _h_studio_htr, summary="Nhận dạng chữ viết tay HTR (tẩy dòng kẻ, tách dòng, review queue)"),
        route_cls("POST", "/api/studio/transcribe", _h_studio_transcribe, summary="Gỡ băng ghi âm/video + VAD chunking + phân tách diễn giả"),
        route_cls("POST", "/api/studio/analyze-media", _h_studio_analyze_media, summary="Phân tích ảnh (EXIF/pHash) hoặc video (slide thích ứng)"),
        route_cls("POST", "/api/studio/build", _h_studio_build, summary="Xây dựng tài liệu DOCX, PDF, PPTX, EPUB 3, LaTeX, MD/HTML/SRT"),
        route_cls("POST", "/api/studio/pipeline", _h_studio_pipeline, summary="Chạy trọn quy trình Số hóa → Chuẩn hóa → QA → Xuất đa định dạng"),
        route_cls("POST", "/api/studio/qa", _h_studio_qa, summary="Kiểm định chất lượng tài liệu Canonical IR & tệp xuất bản"),
        route_cls("GET", "/api/studio/document", _h_studio_document_get, summary="Đọc CanonicalDocument kèm hàng đợi hậu kiểm & báo cáo QA"),
        route_cls("POST", "/api/studio/review/apply", _h_studio_review_apply, summary="Áp dụng chỉnh sửa hậu kiểm HTR/OCR, học từ điển cá nhân & tái xuất"),
        route_cls("GET", "/api/studio/lexicon", _h_studio_lexicon_get, summary="Xem từ điển sửa lỗi OCR/HTR/ASR cá nhân"),
        route_cls("POST", "/api/studio/lexicon", _h_studio_lexicon_post, summary="Thêm hoặc xóa quy tắc từ điển sửa lỗi cá nhân"),
        route_cls("GET", "/api/studio/projects", _h_studio_projects_get, summary="Liệt kê hoặc xem chi tiết dự án số hóa hàng loạt & sách cuốn chiếu"),
        route_cls("POST", "/api/studio/projects", _h_studio_projects_post, summary="Tạo/chia/gộp/hợp nhất/xóa dự án số hóa hàng loạt & sách cuốn chiếu"),
        route_cls("POST", "/api/studio/projects/run", _h_studio_projects_run, summary="Thực thi hoặc tiếp tục (resume) dự án số hóa có checkpoint"),
        route_cls("POST", "/api/studio/export-brain", _h_studio_export_brain, summary="Xuất tài liệu số hóa trực tiếp sang KAS Second Brain, Canvas & FSRS"),
    ]
