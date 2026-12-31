"""Miền công cụ `digitizer_studio` (14 công cụ): OCR, HTR, ASR, Formula OMML, IR Translation, Academic Visuals, Web Research & Pipeline."""

from __future__ import annotations

import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from karius_academic_system.ai.tool_domains._shared import _ann, _resolve_tool_path
from karius_academic_system.ai.tool_domains._studio_web_handlers import (
    _tool_web_research,
    apply_token_budget_if_requested,
    maybe_handle_preflight,
)

DOMAIN_NAME = "digitizer_studio"


def _emit_progress(progress: float, total: Optional[float] = 100.0, message: str = "") -> None:
    from karius_academic_system.ai.mcp_server import emit_mcp_progress

    emit_mcp_progress(progress, total=total, message=message)


def _handle_async_job_control(args: Dict[str, Any], *, jobs_dir: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    from karius_academic_system.ai.mcp_server import get_job_runner

    cancel_id = str(args.get("cancel_job_id") or "").strip()
    if cancel_id:
        res = get_job_runner(jobs_dir=jobs_dir).request_cancel(cancel_id)
        return {"ok": bool(res.get("ok")), "action": "cancel", **res}
    poll_id = str(args.get("job_id") or "").strip()
    if poll_id and not bool(args.get("async_mode", False)):
        st = get_job_runner(jobs_dir=jobs_dir).get_status(poll_id)
        if st is None:
            return {"ok": False, "action": "status", "error": f"Không tìm thấy tác vụ `{poll_id}`."}
        return {"ok": True, "action": "status", "job": st}
    return None


def _tool_studio_engines(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.foundation.multilingual import SUPPORTED_SCRIPTS
    from karius_academic_system.studio.builders import SUPPORTED_EXPORT_FORMATS
    from karius_academic_system.studio.core.engines import detect_all_engines, detect_ffmpeg_encoders

    return {
        "ok": True,
        "brand": {"name": "Karius Academic System", "short": "KAS"},
        "engines": detect_all_engines(),
        "ffmpeg_encoders_count": len(detect_ffmpeg_encoders()),
        "export_formats": list(SUPPORTED_EXPORT_FORMATS),
        "multilingual": {"scripts_supported": len(SUPPORTED_SCRIPTS), "scripts": list(SUPPORTED_SCRIPTS)},
        "supported_sources": [
            "web_url", "html", "mhtml", "rss", "atom", "image", "svg", "audio", "subtitle",
            "pdf", "docx", "pptx", "xlsx", "epub", "rtf", "eml", "xml", "json", "yaml", "toml", "code", "zip_archive", "raw_text",
        ],
    }


def _tool_studio_ocr(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.studio.vision.ocr import ocr_image_to_document, ocr_pdf_to_document

    src = _resolve_tool_path(str(args["source_path"]))
    eng, lang = str(args.get("engine") or "auto"), str(args.get("lang") or "auto")
    doc, pages = ocr_pdf_to_document(src, engine=eng, lang=lang) if src.suffix.lower() == ".pdf" else ocr_image_to_document(src, engine=eng, lang=lang)
    return {"ok": True, "doc_id": doc.doc_id, "pages": len(pages), "words": doc.word_count(), "preview": doc.plain_text()[:1500]}


def _tool_studio_htr(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.studio.vision.htr import recognize_handwriting

    src = _resolve_tool_path(str(args["source_path"]))
    doc, pages = recognize_handwriting(src, engine=str(args.get("engine") or "auto"))
    return {"ok": True, "doc_id": doc.doc_id, "pages": [p.to_dict() for p in pages], "preview": doc.plain_text()[:1500]}


def _tool_studio_transcribe(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.studio.audio.profiles import resolve_audio_genre_profile
    from karius_academic_system.studio.audio.transcriber import transcribe_audio_file, transcribe_audio_with_profile

    src = _resolve_tool_path(str(args["source_path"]))
    pf_resp, pf_opts = maybe_handle_preflight(src, args)
    if pf_resp is not None:
        return apply_token_budget_if_requested(pf_resp, args, uri_prefix="kas://studio/transcribe")
    genre = str(args.get("genre") or pf_opts.get("audio_genre") or "").strip()
    verbatim_arg = args.get("verbatim")
    if genre or verbatim_arg is not None:
        prof = resolve_audio_genre_profile(
            genre or "lecture",
            language=str(args.get("language") or "auto"),
            verbatim=bool(verbatim_arg) if verbatim_arg is not None else None,
            anonymize_pii=bool(pf_opts.get("anonymize_pii", False)) or None,
            restore_archival_audio=bool(pf_opts.get("restore_archival", False)) or None,
        )
        doc, tr = transcribe_audio_with_profile(src, prof, engine=str(args.get("engine") or "auto"))
    else:
        doc, tr = transcribe_audio_file(
            src, engine=str(args.get("engine") or "auto"),
            language=str(args.get("language") or "vi") or None, diarize=bool(args.get("diarize", True)),
        )
    out = {"ok": True, "doc_id": doc.doc_id, "transcription": tr.to_dict(), "preview": doc.plain_text()[:1500]}
    return apply_token_budget_if_requested(out, args, uri_prefix=f"kas://studio/transcribe/{doc.doc_id}")


def _tool_studio_build_document(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.studio.builders import export_document
    from karius_academic_system.studio.ingestors.web_ingestor import is_web_url
    from karius_academic_system.studio.pipelines.qa import audit_canonical_document
    from karius_academic_system.studio.pipelines.studio import ingest_to_canonical

    raw_src = str(args["source_path"]).strip()
    src: Any = raw_src if is_web_url(raw_src) else _resolve_tool_path(raw_src)
    out = _resolve_tool_path(str(args["output_path"]))
    doc, _ = ingest_to_canonical(src, title=str(args.get("title") or ""), allow_private_hosts=bool(args.get("allow_private_hosts", False)))
    built = export_document(doc, out, fmt=str(args.get("format") or "auto"), preset=str(args.get("preset") or "academic_vn"), theme=str(args.get("theme") or "academic_navy"))
    qa = audit_canonical_document(doc, artifact_paths=[built])
    return {"ok": True, "output_path": str(built), "qa": qa.to_dict()}


def _tool_studio_pipeline(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.ai.mcp_server import JobContext, get_job_runner
    from karius_academic_system.studio.ingestors.web_ingestor import is_web_url
    from karius_academic_system.studio.pipelines.studio import run_studio_pipeline

    if (ctrl := _handle_async_job_control(args)) is not None:
        return ctrl
    raw_src = str(args["source_path"]).strip()
    force_mode = str(args.get("mode") or "auto")
    resolved_src: Any = raw_src if is_web_url(raw_src) else _resolve_tool_path(raw_src)
    pf_resp, pf_opts = maybe_handle_preflight(resolved_src, args)
    if pf_resp is not None:
        return apply_token_budget_if_requested(pf_resp, args, uri_prefix="kas://studio/pipeline")
    out_dir = _resolve_tool_path(str(args["output_dir"]))

    def _run_pipeline(job_ctx: Optional[JobContext] = None) -> Dict[str, Any]:
        def _tick(pct: float, msg: str, partial: Optional[Dict[str, Any]] = None) -> None:
            if job_ctx is not None:
                job_ctx.check_cancelled()
                job_ctx.update(pct, 100.0, msg, partial_result=partial)
            else:
                _emit_progress(pct, 100.0, msg)

        _tick(10.0, f"Starting Digitizer Studio pipeline ({force_mode})", {"stage": "init", "mode": force_mode})
        fmts = list(args.get("formats") or pf_opts.get("formats") or ["docx", "pdf", "md"])
        _tick(40.0, "Executing Digitizer Studio ingest, clean, QA & export", {"stage": "pipeline", "formats": fmts})
        res = run_studio_pipeline(
            resolved_src, out_dir, formats=fmts, title=str(args.get("title") or ""),
            force_mode=force_mode, watermark=str(args.get("watermark") or ""),
            latex_template=str(args.get("latex_template") or "article_vn"),
            allow_private_hosts=bool(args.get("allow_private_hosts", False)),
        )
        _tick(100.0, "Digitizer Studio pipeline completed", {"stage": "done"})
        return apply_token_budget_if_requested({"ok": True, "result": res.to_dict()}, args, uri_prefix="kas://studio/pipeline")

    if bool(args.get("async_mode", False)):
        job = get_job_runner().submit(
            "kas_studio_pipeline", _run_pipeline,
            job_id=str(args.get("job_id") or "").strip() or None,
            total=100.0, metadata={"source": raw_src[:240], "output_dir": str(out_dir), "mode": force_mode},
        )
        return {"ok": True, "async": True, "job_id": job["job_id"], "status": job["status"], "job": job}
    return _run_pipeline(None)


def _tool_studio_batch_project(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.studio.pipelines.project import StudioProjectManager

    mgr = StudioProjectManager()
    action = str(args.get("action") or "list").lower().strip()
    if action == "list":
        return {"ok": True, "projects": mgr.list_projects()}
    if action == "create_batch":
        srcs = [_resolve_tool_path(str(s)) for s in (args.get("sources") or []) if str(s).strip()]
        if not srcs and args.get("source_path"):
            srcs = [_resolve_tool_path(str(args["source_path"]))]
        out_raw = str(args.get("output_dir") or "").strip()
        proj = mgr.create_batch_project(
            name=str(args.get("name") or "Dự án Hàng loạt"), sources=srcs,
            output_dir=_resolve_tool_path(out_raw) if out_raw else None,
            formats=list(args.get("formats") or ["docx", "pdf", "md"]),
        )
        return {"ok": True, "project": proj.to_dict()}
    if action == "create_book":
        src_p = _resolve_tool_path(str(args.get("source_path") or ""))
        out_raw = str(args.get("output_dir") or "").strip()
        proj = mgr.create_rolling_book_project(
            name=str(args.get("name") or src_p.stem), source_path=src_p,
            max_pages_per_unit=max(1, int(args.get("max_pages_per_unit") or 50)),
            output_dir=_resolve_tool_path(out_raw) if out_raw else None,
            formats=list(args.get("formats") or ["docx", "pdf", "md"]),
        )
        return {"ok": True, "project": proj.to_dict()}
    if action == "run":
        return mgr.run_project(str(args.get("project_id") or "").strip(), resume=bool(args.get("resume", True)), merge_outputs=bool(args.get("merge_outputs", False)))
    if action == "merge":
        proj_opt = mgr.get_project(str(args.get("project_id") or "").strip())
        if proj_opt is None:
            return {"ok": False, "error": f"Không tìm thấy dự án: {args.get('project_id')}"}
        return mgr.merge_project_documents(proj_opt, formats=args.get("formats"))
    return {"ok": False, "error": f"Hành động không hợp lệ: {action}"}


def _tool_studio_review_apply(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.studio.builders import export_document
    from karius_academic_system.studio.core.ir import CanonicalDocument
    from karius_academic_system.studio.pipelines.studio import ingest_to_canonical
    from karius_academic_system.studio.vision.htr import apply_review_corrections, extract_review_queue

    p = _resolve_tool_path(str(args["ir_path"]))
    doc = CanonicalDocument.load(p) if p.suffix.lower() == ".json" else ingest_to_canonical(p)[0]
    corrs = args.get("corrections")
    if not corrs:
        q = extract_review_queue(doc)
        return {"ok": True, "count": len(q), "review_queue": q}
    res = apply_review_corrections(doc, corrs, learn_lexicon=bool(args.get("learn_lexicon", True)))
    if p.suffix.lower() == ".json":
        doc.save(p)
    reexported = {str(fmt).lower().lstrip("."): str(export_document(doc, p.with_suffix(f".{str(fmt).lower().lstrip('.')}"), fmt=str(fmt).lower().lstrip("."))) for fmt in (args.get("reexport_formats") or [])}
    return {"ok": True, "review": res, "reexported": reexported}


def _tool_studio_export_second_brain(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.studio.builders.second_brain_exporter import export_to_second_brain
    from karius_academic_system.studio.core.ir import CanonicalDocument
    from karius_academic_system.studio.pipelines.studio import ingest_to_canonical

    src = _resolve_tool_path(str(args["source_path"]))
    out_dir = _resolve_tool_path(str(args["output_dir"]))
    doc = CanonicalDocument.load(src) if src.suffix.lower() == ".json" else ingest_to_canonical(src, title=str(args.get("title") or ""))[0]
    return export_to_second_brain(
        doc, out_dir, create_canvas=bool(args.get("create_canvas", True)),
        create_flashcards=bool(args.get("create_flashcards", True)), register_in_db=bool(args.get("register_in_db", True)),
    )


def _tool_studio_lexicon(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.studio.core.normalizer import PersonalLexicon

    lex = PersonalLexicon()
    action = str(args.get("action") or "list").lower().strip()
    if action == "add":
        return {"ok": True, "changed": lex.add_rule(str(args.get("wrong") or ""), str(args.get("right") or ""), is_regex=bool(args.get("is_regex", False))), "lexicon": lex.to_dict()}
    if action == "remove":
        return {"ok": True, "changed": lex.remove_rule(str(args.get("wrong") or ""), is_regex=bool(args.get("is_regex", False))), "lexicon": lex.to_dict()}
    return {"ok": True, "lexicon": lex.to_dict()}


def _extract_omml_formulas_from_path(src: Path) -> List[Dict[str, str]]:
    from karius_academic_system.studio.core.formulas import OMML_NS, latex_to_unicode_pretty, omml_xml_to_latex

    if src.suffix.lower() == ".docx":
        with zipfile.ZipFile(src, "r") as zf:
            xml_bytes = zf.read("word/document.xml")
    else:
        xml_bytes = src.read_bytes()
    root = ET.fromstring(xml_bytes)
    formulas: List[Dict[str, str]] = []
    omath_tag = f"{{{OMML_NS}}}oMath"
    for el in root.iter(omath_tag):
        latex = omml_xml_to_latex(el)
        if latex:
            formulas.append({"latex": latex, "unicode_pretty": latex_to_unicode_pretty(latex)})
    return formulas


def _tool_studio_formula(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.studio.core.formulas import (
        build_formula_search_tokens,
        detect_formula_domain,
        extract_formulas_from_text,
        extract_si_units,
        latex_to_mathml,
        latex_to_omml,
        latex_to_unicode_pretty,
        normalize_scientific_text,
        omml_xml_to_latex,
        validate_formula,
    )

    action = str(args.get("action") or "validate").strip().lower()
    latex = str(args.get("latex") or "").strip()
    text = str(args.get("text") or "")

    if action == "extract_omml":
        if raw_xml := str(args.get("omml_xml") or "").strip():
            out_ltx = omml_xml_to_latex(raw_xml)
            return {"ok": True, "action": action, "latex": out_ltx, "unicode_pretty": latex_to_unicode_pretty(out_ltx)}
        if raw_src := str(args.get("source_path") or "").strip():
            items = _extract_omml_formulas_from_path(_resolve_tool_path(raw_src))
            return {"ok": True, "action": action, "count": len(items), "formulas": items}
        return {"ok": False, "error": "Thiếu `omml_xml` hoặc `source_path` (.docx/.xml)."}
    if action == "latex_to_omml":
        return {"ok": True, "action": action, "latex": latex, "omml": latex_to_omml(latex, display=bool(args.get("display", False)))}
    if action == "latex_to_mathml":
        return {"ok": True, "action": action, "latex": latex, "mathml": latex_to_mathml(latex)}
    if action == "pretty":
        return {"ok": True, "action": action, "latex": latex, "unicode_pretty": latex_to_unicode_pretty(latex), "domain": detect_formula_domain(latex)}
    if action == "normalize":
        norm = normalize_scientific_text(text or latex)
        return {"ok": True, "action": action, "normalized": norm, "si_units": extract_si_units(norm)}
    if action == "validate":
        qa = validate_formula(latex or text)
        return {"ok": True, "action": action, "latex": latex or text, "domain": detect_formula_domain(latex or text), **qa.to_dict()}
    if action == "search_tokens":
        src_txt = text or latex
        return {
            "ok": True,
            "action": action,
            "tokens": build_formula_search_tokens(src_txt),
            "si_units": extract_si_units(src_txt),
            "formulas": [f.to_dict() for f in extract_formulas_from_text(src_txt)],
        }
    return {"ok": False, "error": f"Hành động không hợp lệ: `{action}`. Hợp lệ: extract_omml, latex_to_omml, latex_to_mathml, pretty, normalize, validate, search_tokens."}


def _load_glossary_arg(raw: Any, source_lang: str, target_lang: str) -> Any:
    from karius_academic_system.studio.core.translator import AcademicGlossary

    if not raw:
        return None
    if isinstance(raw, str):
        return AcademicGlossary.load(_resolve_tool_path(raw))
    if isinstance(raw, dict):
        raw_terms = raw.get("terms")
        terms = raw_terms if isinstance(raw_terms, dict) else raw
        return AcademicGlossary(terms={str(k): str(v) for k, v in terms.items()}, source_lang=source_lang, target_lang=target_lang)
    return None


def _tool_studio_translate(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.studio.builders import export_document
    from karius_academic_system.studio.core.ir import CanonicalDocument
    from karius_academic_system.studio.core.translator import (
        apply_translated_packet,
        build_host_ai_packet,
        create_translation_backend,
        translate_document,
    )
    from karius_academic_system.studio.pipelines.studio import ingest_to_canonical

    src_lang = str(args.get("source_lang") or "en").strip()
    tgt_lang = str(args.get("target_lang") or "vi").strip()
    mode = str(args.get("mode") or "translated_only").strip()
    backend_name = str(args.get("backend") or "host_ai").strip().lower()
    glossary = _load_glossary_arg(args.get("glossary"), src_lang, tgt_lang)

    if raw_src := str(args.get("source_path") or "").strip():
        src_p = _resolve_tool_path(raw_src)
        pf_resp, pf_opts = maybe_handle_preflight(src_p, args)
        if pf_resp is not None:
            return apply_token_budget_if_requested(pf_resp, args, uri_prefix="kas://studio/translate")
        if pf_opts.get("translation_mode") and not args.get("mode"):
            mode = str(pf_opts["translation_mode"])
        doc = CanonicalDocument.load(src_p) if src_p.suffix.lower() == ".json" else ingest_to_canonical(src_p, title=str(args.get("title") or ""))[0]
    elif raw_txt := str(args.get("text") or "").strip():
        doc = CanonicalDocument.from_markdown(raw_txt, title=str(args.get("title") or "Translation"))
    else:
        return {"ok": False, "error": "Cần cung cấp `source_path` hoặc `text`."}

    packet_in = args.get("packet")
    if backend_name == "host_ai" and not isinstance(packet_in, dict):
        pkt = build_host_ai_packet(doc, source_lang=src_lang, target_lang=tgt_lang, glossary=glossary)
        return {"ok": True, "backend": "host_ai", "stage": "packet_ready", "item_count": len(pkt["items"]), "packet": pkt}

    if isinstance(packet_in, dict):
        out_doc, qa = apply_translated_packet(doc, packet_in, mode=mode, glossary=glossary)
    else:
        b_kwargs: Dict[str, Any] = {}
        if backend_name == "ollama":
            b_kwargs = {"model": str(args.get("model") or "qwen2.5:7b"), "host": str(args.get("host") or "http://127.0.0.1:11434")}
        elif backend_name == "openai_compat":
            b_kwargs = {
                "api_key": str(args.get("api_key") or ""),
                "base_url": str(args.get("base_url") or "https://api.openai.com/v1"),
                "model": str(args.get("model") or "gpt-4o-mini"),
                "allow_cloud_egress": bool(args.get("allow_cloud_egress", False)),
            }
        backend = create_translation_backend(backend_name, **b_kwargs)
        out_doc, qa = translate_document(doc, source_lang=src_lang, target_lang=tgt_lang, backend=backend, mode=mode, glossary=glossary)

    out_path_str = ""
    if raw_out := str(args.get("output_path") or "").strip():
        built = export_document(out_doc, _resolve_tool_path(raw_out), fmt=str(args.get("format") or "auto"))
        out_path_str = str(built)
    return apply_token_budget_if_requested(
        {
            "ok": True, "backend": backend_name, "mode": mode, "source_lang": src_lang, "target_lang": tgt_lang,
            "doc_id": out_doc.doc_id, "output_path": out_path_str, "translated_text": out_doc.plain_text(), "qa": qa.to_dict(),
        },
        args,
        uri_prefix=f"kas://studio/translate/{out_doc.doc_id}",
    )


def _tool_studio_visuals(args: Dict[str, Any]) -> Dict[str, Any]:
    from karius_academic_system.studio.visuals import create_visual

    visual_type = str(args.get("visual_type") or "").strip().lower()
    payload = args.get("spec") if args.get("spec") is not None else args.get("data")
    if payload is None:
        return {"ok": False, "error": "Thiếu tham số `spec` (hoặc `data`) cho `kas_studio_visuals`."}
    raw_out = str(args.get("output_path") or "").strip()
    out_p = _resolve_tool_path(raw_out) if raw_out else None
    fmt = str(args.get("format") or "").strip() or None
    extra: Dict[str, Any] = {}
    if visual_type == "table":
        extra = {
            "table_num": int(args.get("table_num") or 1),
            "note": str(args.get("note") or ""),
            "lang": str(args.get("lang") or "en"),
        }
    res = create_visual(visual_type, payload, output_path=out_p, fmt=fmt, **extra)
    return {"ok": True, **res}


TOOLS: List[Dict[str, Any]] = [
    {
        "name": "kas_studio_engines",
        "description": "Kiểm tra các động cơ OCR, HTR, ASR & xuất bản tài liệu của KAS Digitizer Studio.",
        "annotations": _ann("Kiểm tra động cơ Digitizer Studio", read_only=True),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "handler": _tool_studio_engines,
    },
    {
        "name": "kas_studio_ocr",
        "description": "Số hóa OCR đa động cơ (bố cục 2 cột, tiền xử lý, chuẩn hóa tiếng Việt) cho ảnh hoặc PDF.",
        "annotations": _ann("Số hóa OCR đa động cơ", read_only=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "source_path": {"type": "string"},
                "engine": {"type": "string", "default": "auto"},
                "lang": {"type": "string", "default": "auto"},
            },
            "required": ["source_path"],
        },
        "handler": _tool_studio_ocr,
    },
    {
        "name": "kas_studio_htr",
        "description": "Nhận dạng chữ viết tay (HTR) kèm tẩy dòng kẻ vở, tách dòng và hàng đợi rà soát.",
        "annotations": _ann("Nhận dạng chữ viết tay HTR", read_only=True),
        "inputSchema": {
            "type": "object",
            "properties": {"source_path": {"type": "string"}, "engine": {"type": "string", "default": "auto"}},
            "required": ["source_path"],
        },
        "handler": _tool_studio_htr,
    },
    {
        "name": "kas_studio_transcribe",
        "description": "Gỡ băng ghi âm hoặc chuẩn hóa phụ đề SRT/VTT kèm phân tách diễn giả.",
        "annotations": _ann("Gỡ băng ghi âm & phân tách người nói", read_only=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "source_path": {"type": "string"},
                "engine": {"type": "string", "default": "auto"},
                "language": {"type": "string", "default": "vi"},
                "diarize": {"type": "boolean", "default": True},
                "genre": {"type": "string", "default": ""},
                "verbatim": {"type": "boolean"},
                "preflight_only": {"type": "boolean", "default": False},
                "preflight_answers": {"description": "Dict hoặc chuỗi rút gọn (VD 'OK', '1A 2B')"},
                "verbosity": {"type": "string", "enum": ["compact", "standard", "full"]},
                "max_context_tokens": {"type": "integer"},
            },
            "required": ["source_path"],
        },
        "handler": _tool_studio_transcribe,
    },
    {
        "name": "kas_studio_build_document",
        "description": "Xây dựng tài liệu học thuật đa định dạng (DOCX, PDF, HTML, MD, SRT/VTT, JSON, Second Brain).",
        "annotations": _ann("Xây dựng tài liệu đa định dạng", read_only=False, destructive=False, idempotent=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "source_path": {"type": "string"},
                "output_path": {"type": "string"},
                "format": {"type": "string", "default": "auto"},
                "title": {"type": "string", "default": ""},
                "preset": {"type": "string", "default": "academic_vn"},
                "theme": {"type": "string", "default": "academic_navy"},
                "allow_private_hosts": {"type": "boolean", "default": False},
            },
            "required": ["source_path", "output_path"],
        },
        "handler": _tool_studio_build_document,
    },
    {
        "name": "kas_studio_pipeline",
        "description": "Chạy trọn quy trình KAS Digitizer Studio: Số hóa đa nguồn -> Chuẩn hóa -> QA -> Xuất đa định dạng (hỗ trợ async_mode).",
        "annotations": _ann("Chạy quy trình số hóa & xuất bản tổng thể", read_only=False, destructive=False, idempotent=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "source_path": {"type": "string"},
                "output_dir": {"type": "string"},
                "formats": {"type": "array", "items": {"type": "string"}, "default": ["docx", "pdf", "md"]},
                "title": {"type": "string", "default": ""},
                "mode": {"type": "string", "default": "auto", "enum": ["auto", "ocr", "htr", "asr", "web"]},
                "watermark": {"type": "string", "default": ""},
                "latex_template": {"type": "string", "default": "article_vn"},
                "allow_private_hosts": {"type": "boolean", "default": False},
                "async_mode": {"type": "boolean", "default": False},
                "job_id": {"type": "string", "default": ""},
                "cancel_job_id": {"type": "string", "default": ""},
                "genre": {"type": "string", "default": ""},
                "verbatim": {"type": "boolean"},
                "preflight_only": {"type": "boolean", "default": False},
                "preflight_answers": {"description": "Dict hoặc chuỗi rút gọn (VD 'OK', '1A 2D 3A,B')"},
                "verbosity": {"type": "string", "enum": ["compact", "standard", "full"]},
                "max_context_tokens": {"type": "integer"},
            },
        },
        "handler": _tool_studio_pipeline,
    },
    {
        "name": "kas_studio_batch_project",
        "description": "Tạo, liệt kê, chạy hoặc tiếp tục dự án số hóa hàng loạt nhiều tệp hoặc sách cuốn chiếu có checkpoint.",
        "annotations": _ann("Quản lý dự án số hóa hàng loạt & sách cuốn chiếu", read_only=False, destructive=False, idempotent=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["list", "create_batch", "create_book", "run", "merge"], "default": "list"},
                "project_id": {"type": "string", "default": ""},
                "name": {"type": "string", "default": ""},
                "sources": {"type": "array", "items": {"type": "string"}},
                "source_path": {"type": "string", "default": ""},
                "output_dir": {"type": "string", "default": ""},
                "formats": {"type": "array", "items": {"type": "string"}, "default": ["docx", "pdf", "md"]},
                "max_pages_per_unit": {"type": "integer", "default": 50},
                "resume": {"type": "boolean", "default": True},
                "merge_outputs": {"type": "boolean", "default": False},
            },
        },
        "handler": _tool_studio_batch_project,
    },
    {
        "name": "kas_studio_review_apply",
        "description": "Xem hàng đợi hậu kiểm HTR/OCR hoặc áp dụng chỉnh sửa vào `.kasdoc.json`, tự học Từ điển cá nhân & tái xuất.",
        "annotations": _ann("Hậu kiểm HTR/OCR & học Từ điển cá nhân", read_only=False, destructive=False, idempotent=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "ir_path": {"type": "string"},
                "corrections": {"type": "array", "items": {"type": "object"}},
                "learn_lexicon": {"type": "boolean", "default": True},
                "reexport_formats": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["ir_path"],
        },
        "handler": _tool_studio_review_apply,
    },
    {
        "name": "kas_studio_export_second_brain",
        "description": "Xuất tài liệu số hóa sang gói KAS Second Brain (MOC + chương [[Wikilinks]] + Flashcards + JSON Canvas).",
        "annotations": _ann("Xuất tài liệu sang KAS Second Brain", read_only=False, destructive=False, idempotent=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "source_path": {"type": "string"},
                "output_dir": {"type": "string"},
                "title": {"type": "string", "default": ""},
                "create_canvas": {"type": "boolean", "default": True},
                "create_flashcards": {"type": "boolean", "default": True},
                "register_in_db": {"type": "boolean", "default": True},
            },
            "required": ["source_path", "output_dir"],
        },
        "handler": _tool_studio_export_second_brain,
    },
    {
        "name": "kas_studio_lexicon",
        "description": "Xem, thêm hoặc xóa quy tắc trong Từ điển sửa lỗi OCR/HTR/ASR cá nhân (PersonalLexicon).",
        "annotations": _ann("Quản lý Từ điển sửa lỗi Studio cá nhân", read_only=False, destructive=False, idempotent=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["list", "add", "remove"], "default": "list"},
                "wrong": {"type": "string", "default": ""},
                "right": {"type": "string", "default": ""},
                "is_regex": {"type": "boolean", "default": False},
            },
        },
        "handler": _tool_studio_lexicon,
    },
    {
        "name": "kas_studio_formula",
        "description": "Xử lý công thức khoa học hai chiều OMML <-> LaTeX <-> MathML, chuẩn hóa NFC an toàn cho SI/hóa học, kiểm định cú pháp & tạo token tìm kiếm FTS5.",
        "annotations": _ann("Công thức khoa học OMML / LaTeX / MathML / NFC", read_only=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["extract_omml", "latex_to_omml", "latex_to_mathml", "pretty", "normalize", "validate", "search_tokens"]},
                "latex": {"type": "string", "default": ""},
                "text": {"type": "string", "default": ""},
                "omml_xml": {"type": "string", "default": ""},
                "source_path": {"type": "string", "default": ""},
                "display": {"type": "boolean", "default": False},
            },
            "required": ["action"],
        },
        "handler": _tool_studio_formula,
    },
    {
        "name": "kas_studio_translate",
        "description": "Dịch thuật học thuật bảo toàn cấu trúc Canonical IR, khóa công thức/trích dẫn, áp thuật ngữ AcademicGlossary & kiểm định TranslationQA (3 chế độ song ngữ).",
        "annotations": _ann("Dịch thuật học thuật IR bảo toàn cấu trúc", read_only=False, destructive=False, idempotent=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "source_path": {"type": "string", "default": ""},
                "text": {"type": "string", "default": ""},
                "title": {"type": "string", "default": ""},
                "source_lang": {"type": "string", "default": "en"},
                "target_lang": {"type": "string", "default": "vi"},
                "backend": {"type": "string", "enum": ["host_ai", "ollama", "argos", "openai_compat"], "default": "host_ai"},
                "mode": {"type": "string", "enum": ["translated_only", "bilingual_interlinear", "bilingual_side_by_side"], "default": "translated_only"},
                "glossary": {"description": "Dict thuật ngữ hoặc đường dẫn tệp glossary JSON"},
                "packet": {"type": "object", "description": "Gói Host-AI đã dịch để tái dựng tài liệu + chạy QA"},
                "output_path": {"type": "string", "default": ""},
                "format": {"type": "string", "default": "auto"},
                "model": {"type": "string", "default": ""},
                "host": {"type": "string", "default": "http://127.0.0.1:11434"},
                "api_key": {"type": "string", "default": ""},
                "base_url": {"type": "string", "default": "https://api.openai.com/v1"},
                "allow_cloud_egress": {"type": "boolean", "default": False},
                "genre": {"type": "string", "default": ""},
                "verbatim": {"type": "boolean"},
                "preflight_only": {"type": "boolean", "default": False},
                "preflight_answers": {"description": "Dict hoặc chuỗi rút gọn"},
                "verbosity": {"type": "string", "enum": ["compact", "standard", "full"]},
                "max_context_tokens": {"type": "integer"},
            },
        },
        "handler": _tool_studio_translate,
    },
    {
        "name": "kas_studio_visuals",
        "description": "Sinh trực quan học thuật thuần Python: bảng APA 7th (MD/HTML/LaTeX/DOCX/XLSX), sơ đồ Mermaid+SVG (flowchart/mindmap/timeline/knowledge_graph) & biểu đồ khoa học SVG/PNG.",
        "annotations": _ann("Trực quan học thuật: Bảng APA, Sơ đồ & Biểu đồ", read_only=False, destructive=False, idempotent=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "visual_type": {"type": "string", "enum": ["table", "diagram", "chart"]},
                "spec": {"description": "Đặc tả bảng/sơ đồ/biểu đồ (JSON object hoặc chuỗi Mermaid/CSV/Markdown)"},
                "format": {"type": "string", "default": "", "description": "md/html/latex/docx/xlsx | svg/mermaid/png | svg/png"},
                "output_path": {"type": "string", "default": ""},
                "table_num": {"type": "integer", "default": 1},
                "note": {"type": "string", "default": ""},
                "lang": {"type": "string", "default": "en"},
            },
            "required": ["visual_type", "spec"],
        },
        "handler": _tool_studio_visuals,
    },
    {
        "name": "kas_web_research",
        "description": "Duyệt web học thuật phân tầng W0/W1 (/llms.txt, outline -> read_section -> follow_link -> search_in_page -> save_to_vault) và tìm kiếm API OpenAlex/arXiv/Crossref/Europe PMC/Wikipedia kèm chống Redirect-SSRF, lọc Hidden-DOM IPI, cache SQLite & tối ưu token.",
        "annotations": _ann("Nghiên cứu Web & Học thuật phân tầng (W0/W1)", read_only=True, destructive=False, idempotent=True, open_world=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["outline", "read_section", "follow_link", "search_in_page", "save_to_vault", "search_academic"], "default": "outline"},
                "url": {"type": "string", "default": ""},
                "query": {"type": "string", "default": ""},
                "focus_query": {"type": "string", "default": ""},
                "section_id": {"type": "string", "default": ""},
                "link_id": {"type": "string", "default": ""},
                "output_path": {"type": "string", "default": ""},
                "providers": {"type": "array", "items": {"type": "string"}, "default": ["openalex", "arxiv"]},
                "limit": {"type": "integer", "default": 10},
                "allow_web_egress": {"type": "boolean", "default": False},
                "allow_private_hosts": {"type": "boolean", "default": False},
                "respect_robots": {"type": "boolean", "default": True},
                "prefer_llms_txt": {"type": "boolean", "default": True},
                "use_cache": {"type": "boolean", "default": True},
                "allowed_domains": {"type": "array", "items": {"type": "string"}},
                "denied_domains": {"type": "array", "items": {"type": "string"}},
                "max_tokens": {"type": "integer", "default": 2000},
                "verbosity": {"type": "string", "enum": ["compact", "standard", "full"], "default": "compact"},
                "max_context_tokens": {"type": "integer", "default": 4000},
                "offline_only": {"type": "boolean", "default": False},
            },
        },
        "handler": _tool_web_research,
    },
]

__all__ = ["DOMAIN_NAME", "TOOLS"]
