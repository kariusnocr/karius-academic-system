"""Command handlers for `kas studio` / `kas-studio` CLI (OCR, HTR, ASR, Formula, Translate, Visuals, Pipeline)."""

from __future__ import annotations

import argparse
import json
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Dict, List

from karius_academic_system.studio import __version__
from karius_academic_system.studio.audio.transcriber import transcribe_audio_file
from karius_academic_system.studio.builders import (
    SUPPORTED_EXPORT_FORMATS,
    build_searchable_pdf,
    export_document,
    export_to_second_brain,
)
from karius_academic_system.studio.core.engines import detect_all_engines
from karius_academic_system.studio.core.ir import CanonicalDocument
from karius_academic_system.studio.core.normalizer import PersonalLexicon, normalize_document
from karius_academic_system.studio.ingestors.universal_ingestor import process_universal_content
from karius_academic_system.studio.ingestors.web_ingestor import ingest_web_to_canonical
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
    _print_json({"path": str(p), "exists": p.exists(), "detected_kind": detect_input_kind(p), "size_bytes": p.stat().st_size if p.is_file() else 0})
    return 0


def _cmd_estimate(args: argparse.Namespace) -> int:
    from karius_academic_system.foundation.token_utils import estimate_tokens
    from karius_academic_system.studio.core.preflight import build_preflight_questionnaire, probe_source_fast

    raw_in = str(args.input or "").strip()
    target: Any = raw_in if raw_in.lower().startswith(("http://", "https://")) else Path(raw_in).expanduser().resolve()
    probe = probe_source_fast(target)
    if isinstance(target, Path) and target.is_file() and target.suffix.lower() in {".md", ".txt", ".csv", ".tsv", ".json", ".py", ".tex", ".html", ".htm", ".srt", ".vtt"}:
        sample = target.read_text(encoding="utf-8", errors="replace")[:200_000]
        probe["estimated_tokens"] = estimate_tokens(sample)
    q = build_preflight_questionnaire(target, non_interactive=True)
    budget = max(100, int(getattr(args, "max_tokens", 4000) or 4000))
    est_tok = int(probe.get("estimated_tokens") or q.estimated_tokens)
    _print_json({
        "ok": True,
        "input": str(target),
        "detected_kind": q.detected_kind,
        "predicted_genre": q.predicted_genre,
        "confidence": q.confidence,
        "estimated_duration_sec": q.estimated_duration_sec,
        "estimated_tokens": est_tok,
        "max_tokens_budget": budget,
        "fits_budget": est_tok <= budget,
        "probe": probe,
    })
    return 0


def _resolve_cli_preflight(source: Path, args: argparse.Namespace) -> tuple[bool, Dict[str, Any]]:
    from karius_academic_system.studio.core.preflight import (
        build_preflight_questionnaire,
        load_preflight_profile,
        questionnaire_to_host_payload,
        run_cli_interactive_preflight,
        save_preflight_profile,
    )

    explicit = {"genre": getattr(args, "genre", ""), "formats": getattr(args, "formats", "")}
    prof_name = str(getattr(args, "profile", "") or "").strip()
    q = build_preflight_questionnaire(
        source, explicit_args=explicit, saved_profile=prof_name,
        non_interactive=not bool(getattr(args, "interactive", False)), yes=bool(getattr(args, "yes", False)),
    )
    if getattr(args, "preflight_json", False):
        _print_json({"ok": True, "stage": "preflight", "questionnaire": questionnaire_to_host_payload(q)})
        return True, {}
    opts: Dict[str, Any] = load_preflight_profile(prof_name) if prof_name else {}
    if getattr(args, "interactive", False) and not getattr(args, "yes", False):
        opts.update(run_cli_interactive_preflight(q))
    if save_name := str(getattr(args, "save_profile", "") or "").strip():
        save_preflight_profile(save_name, {**opts, "genre": getattr(args, "genre", "") or q.predicted_genre})
    return False, opts


def _cmd_ocr(args: argparse.Namespace) -> int:
    src = Path(args.input).expanduser().resolve()
    if src.suffix.lower() == ".pdf":
        doc, pages = ocr_pdf_to_document(src, title=args.title, engine=args.engine, lang=args.lang, auto_deskew=not args.no_deskew, hybrid_verify=args.hybrid_verify)
    else:
        doc, pages = ocr_image_to_document(src, title=args.title, engine=args.engine, lang=args.lang, preprocess_mode=args.preprocess, auto_deskew=not args.no_deskew, hybrid_verify=args.hybrid_verify)
    built = export_document(doc, Path(args.output).expanduser().resolve(), fmt=args.format)
    qa = audit_canonical_document(doc, artifact_paths=[built])
    _print_json({"ok": True, "output": str(built), "pages": len(pages), "qa": qa.to_dict()})
    return 0


def _cmd_htr(args: argparse.Namespace) -> int:
    src = Path(args.input).expanduser().resolve()
    doc, pages = recognize_handwriting(src, title=args.title, engine=args.engine, embed_page_images=args.embed_images)
    built = export_document(doc, Path(args.output).expanduser().resolve(), fmt=args.format)
    qa = audit_canonical_document(doc, artifact_paths=[built])
    _print_json({"ok": True, "output": str(built), "pages": [p.to_dict() for p in pages], "review_queue": extract_review_queue(doc), "qa": qa.to_dict()})
    return 0


def _cmd_transcribe(args: argparse.Namespace) -> int:
    from karius_academic_system.studio.audio.profiles import resolve_audio_genre_profile
    from karius_academic_system.studio.audio.transcriber import transcribe_audio_with_profile

    src = Path(args.input).expanduser().resolve()
    stopped, pf_opts = _resolve_cli_preflight(src, args)
    if stopped:
        return 0
    genre = str(getattr(args, "genre", "") or pf_opts.get("audio_genre") or "").strip()
    verbatim = bool(getattr(args, "verbatim", False))
    allow_cloud = not bool(getattr(args, "offline_only", False))
    if genre or verbatim:
        prof = resolve_audio_genre_profile(genre or "lecture", language=args.language, verbatim=True if verbatim else None)
        doc, tr = transcribe_audio_with_profile(src, prof, engine=args.engine, title=args.title, model_size=args.model, num_speakers=args.speakers, allow_cloud_egress=False if not allow_cloud else False)
    else:
        doc, tr = transcribe_audio_file(
            src, title=args.title, engine=args.engine, language=args.language, model_size=args.model,
            diarize=not args.no_diarize, num_speakers=args.speakers, denoise=args.denoise, remove_fillers=args.remove_fillers,
            allow_cloud_egress=False,
        )
    built = export_document(doc, Path(args.output).expanduser().resolve(), fmt=args.format, preset="transcript")
    qa = audit_canonical_document(doc, artifact_paths=[built])
    _print_json({"ok": True, "output": str(built), "transcription": tr.to_dict(), "qa": qa.to_dict()})
    return 0


def _cmd_web(args: argparse.Namespace) -> int:
    from karius_academic_system.studio.ingestors.web.scholar_search import (
        WebBrowseOptions,
        browse_web_page,
        search_academic_web,
    )

    if getattr(args, "search_academic", False):
        provs = [p.strip() for p in str(getattr(args, "providers", "openalex,arxiv") or "").split(",") if p.strip()]
        res = search_academic_web(args.input, providers=provs, allow_web_egress=bool(getattr(args, "allow_web_egress", False)))
        _print_json(res)
        return 0
    tiered = any(bool(getattr(args, k, False)) for k in ("outline_only", "focus", "save_vault", "section", "follow_link"))
    if tiered:
        allow_doms = tuple(d.strip() for d in str(getattr(args, "allow_domains", "") or "").split(",") if d.strip())
        opts = WebBrowseOptions(
            allow_web_egress=bool(getattr(args, "allow_web_egress", False)),
            allow_private_hosts=bool(args.allow_private),
            max_tokens=max(120, int(getattr(args, "max_tokens", 2000) or 2000)),
            allowed_domains=allow_doms,
            strip_chrome=not args.keep_chrome,
        )
        act = "save_to_vault" if getattr(args, "save_vault", "") else ("follow_link" if getattr(args, "follow_link", "") else ("read_section" if getattr(args, "section", "") else ("search_in_page" if getattr(args, "focus", "") else "outline")))
        save_p = Path(args.save_vault).expanduser().resolve() if getattr(args, "save_vault", "") else None
        out = browse_web_page(args.input, opts, action=act, section_id=str(getattr(args, "section", "") or ""), link_id=str(getattr(args, "follow_link", "") or ""), focus_query=str(getattr(args, "focus", "") or ""), save_path=save_p)
        _print_json(out)
        return 0 if out.get("ok") else 1
    doc, web_res = ingest_web_to_canonical(args.input, title=args.title, strip_chrome=not args.keep_chrome, allow_private_hosts=args.allow_private)
    out_obj: Dict[str, Any] = {"ok": True, "doc_id": doc.doc_id, "web": web_res.to_dict()}
    if args.output:
        out_obj["output"] = str(export_document(doc, Path(args.output).expanduser().resolve(), fmt=args.format))
    _print_json(out_obj)
    return 0


def _cmd_universal(args: argparse.Namespace) -> int:
    doc, res = process_universal_content(
        args.input or None, raw_text=args.raw_text, title=args.title,
        enable_vision_llm=args.vision_llm, enable_ocr=args.ocr, allow_private_hosts=args.allow_private,
    )
    out_obj: Dict[str, Any] = {"ok": True, "result": res.to_dict()}
    if args.output:
        out_obj["output"] = str(export_document(doc, Path(args.output).expanduser().resolve(), fmt=args.format))
    _print_json(out_obj)
    return 0


def _cmd_normalize(args: argparse.Namespace) -> int:
    doc, _ = ingest_to_canonical(Path(args.input).expanduser().resolve())
    doc, rep = normalize_document(doc, mode=args.mode, remove_asr_fillers=args.remove_fillers)
    built = export_document(doc, Path(args.output).expanduser().resolve(), fmt=args.format)
    _print_json({"ok": True, "output": str(built), "normalization": rep.to_dict()})
    return 0


def _cmd_build(args: argparse.Namespace) -> int:
    doc, _ = ingest_to_canonical(Path(args.input).expanduser().resolve(), title=args.title)
    if args.authors:
        doc.metadata.authors = [a.strip() for a in args.authors.split(",") if a.strip()]
    if args.subtitle:
        doc.metadata.subtitle = args.subtitle
    built = export_document(
        doc, Path(args.output).expanduser().resolve(), fmt=args.format, preset=args.preset, theme=args.theme,
        latex_template=args.latex_template, include_cover=not args.no_cover, include_toc=not args.no_toc,
        header_text=args.header, footer_text=args.footer, watermark=args.watermark, engine=args.pdf_engine,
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
    qa = audit_canonical_document(doc, artifact_paths=[Path(a).expanduser().resolve() for a in (args.artifact or [])])
    _print_json(qa.to_dict())
    return 0 if qa.passed else 1


def _cmd_pipeline(args: argparse.Namespace) -> int:
    src = Path(args.input).expanduser().resolve()
    stopped, pf_opts = _resolve_cli_preflight(src, args)
    if stopped:
        return 0
    fmts = [f.strip().lower() for f in args.formats.split(",") if f.strip()] or list(pf_opts.get("formats") or ["docx", "pdf", "md"])
    res = run_studio_pipeline(
        src, Path(args.out_dir).expanduser().resolve(), formats=fmts,
        title=args.title, authors=[a.strip() for a in args.authors.split(",") if a.strip()] if args.authors else None,
        force_mode=args.mode, engine=args.engine, docx_preset=args.preset, pptx_theme=args.theme,
        latex_template=args.latex_template, header_text=args.header, footer_text=args.footer, watermark=args.watermark,
        auto_deskew=not args.no_deskew, hybrid_verify=args.hybrid_verify,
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
        name=args.name or "Dự án Hàng loạt", sources=[Path(s) for s in args.inputs],
        output_dir=Path(args.out_dir) if args.out_dir else None, formats=fmts,
        mode=args.mode, engine=args.engine, watermark=args.watermark,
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
        name=args.title or Path(args.input).stem, source_path=Path(args.input),
        max_pages_per_unit=args.max_pages, output_dir=Path(args.out_dir) if args.out_dir else None,
        formats=fmts, engine=args.engine, watermark=args.watermark,
    )
    if args.plan_only:
        _print_json({"ok": True, "project": proj.to_dict()})
        return 0
    res = mgr.run_project(proj.project_id, resume=True, merge_outputs=args.merge)
    _print_json(res)
    return 0 if res.get("ok") else 1


def _cmd_review(args: argparse.Namespace) -> int:
    src = Path(args.input).expanduser().resolve()
    doc = CanonicalDocument.load(src) if src.suffix.lower() == ".json" else ingest_to_canonical(src)[0]
    if args.apply_json:
        corrs = json.loads(Path(args.apply_json).expanduser().resolve().read_text(encoding="utf-8"))
        res = apply_review_corrections(doc, corrs, learn_lexicon=not args.no_learn)
        out_ir = Path(args.output).expanduser().resolve() if args.output else src
        doc.save(out_ir) if out_ir.suffix.lower() == ".json" else export_document(doc, out_ir)
        _print_json({"ok": True, "saved": str(out_ir), **res})
        return 0
    q = extract_review_queue(doc)
    _print_json({"ok": True, "count": len(q), "review_queue": q})
    return 0


def _cmd_lexicon(args: argparse.Namespace) -> int:
    lex = PersonalLexicon()
    if args.add:
        _print_json({"ok": True, "changed": lex.add_rule(args.add[0], args.add[1], is_regex=args.regex), "lexicon": lex.to_dict()})
        return 0
    if args.remove:
        _print_json({"ok": True, "changed": lex.remove_rule(args.remove, is_regex=args.regex), "lexicon": lex.to_dict()})
        return 0
    _print_json({"ok": True, "lexicon": lex.to_dict()})
    return 0


def _cmd_to_brain(args: argparse.Namespace) -> int:
    src = Path(args.input).expanduser().resolve()
    doc = CanonicalDocument.load(src) if src.suffix.lower() == ".json" else ingest_to_canonical(src, title=args.title)[0]
    res = export_to_second_brain(
        doc, Path(args.out_dir).expanduser().resolve(), create_canvas=not args.no_canvas,
        create_flashcards=not args.no_flashcards, split_chapters=not args.single_note, register_in_db=args.register_db,
    )
    _print_json(res)
    return 0


def _cmd_formula(args: argparse.Namespace) -> int:
    from karius_academic_system.studio.core.formulas import (
        OMML_NS,
        build_formula_search_tokens,
        detect_formula_domain,
        extract_si_units,
        latex_to_mathml,
        latex_to_omml,
        latex_to_unicode_pretty,
        normalize_scientific_text,
        omml_xml_to_latex,
        validate_formula,
    )

    act = str(args.action).strip().lower().replace("-", "_")
    raw_in = str(args.input or "").strip()
    latex = str(args.latex or (raw_in if not Path(raw_in).exists() else "")).strip()
    text = str(args.text or "").strip()
    if not text and raw_in and Path(raw_in).is_file() and Path(raw_in).suffix.lower() not in {".docx", ".xml"}:
        text = Path(raw_in).read_text(encoding="utf-8", errors="replace")

    res: Dict[str, Any]
    if act == "extract_omml":
        if raw_in and Path(raw_in).is_file():
            p = Path(raw_in).expanduser().resolve()
            xml_bytes = zipfile.ZipFile(p, "r").read("word/document.xml") if p.suffix.lower() == ".docx" else p.read_bytes()
            items: List[Dict[str, str]] = [
                {"latex": ltx, "unicode_pretty": latex_to_unicode_pretty(ltx)}
                for el in ET.fromstring(xml_bytes).iter(f"{{{OMML_NS}}}oMath")
                if (ltx := omml_xml_to_latex(el))
            ]
            res = {"ok": True, "action": act, "count": len(items), "formulas": items}
        else:
            ltx = omml_xml_to_latex(args.omml_xml or raw_in)
            res = {"ok": True, "action": act, "latex": ltx, "unicode_pretty": latex_to_unicode_pretty(ltx)}
    elif act == "latex_to_omml":
        res = {"ok": True, "action": act, "latex": latex, "omml": latex_to_omml(latex, display=args.display)}
    elif act == "latex_to_mathml":
        res = {"ok": True, "action": act, "latex": latex, "mathml": latex_to_mathml(latex)}
    elif act == "pretty":
        res = {"ok": True, "action": act, "latex": latex, "unicode_pretty": latex_to_unicode_pretty(latex), "domain": detect_formula_domain(latex)}
    elif act == "normalize":
        norm = normalize_scientific_text(text or latex)
        res = {"ok": True, "action": act, "normalized": norm, "si_units": extract_si_units(norm)}
    elif act == "search_tokens":
        src_t = text or latex
        res = {"ok": True, "action": act, "tokens": build_formula_search_tokens(src_t), "si_units": extract_si_units(src_t)}
    else:
        qa = validate_formula(latex or text)
        res = {"ok": True, "action": "validate", "latex": latex or text, "domain": detect_formula_domain(latex or text), **qa.to_dict()}

    if args.output:
        Path(args.output).expanduser().resolve().write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    _print_json(res)
    return 0 if res.get("ok") else 1


def _resolve_tm_db_path(args: argparse.Namespace) -> Path | None:
    if not getattr(args, "use_tm", True):
        return None
    explicit = str(getattr(args, "tm_db", "") or "").strip()
    if explicit:
        return Path(explicit).expanduser().resolve()
    try:
        from karius_academic_system.core.context import VaultContext

        ctx = VaultContext.active()
        return ctx.db_path if ctx and ctx.db_path else None
    except Exception:
        return None


def _persist_packet_to_tm(
    pkt: Dict[str, Any], tm_db_path: Path | None, *, glossary_hash: str, verify_tm: bool
) -> int:
    if tm_db_path is None:
        return 0
    from karius_academic_system.store.tm_repo import upsert_translation

    src_lang = str(pkt.get("source_lang") or "en")
    dst_lang = str(pkt.get("target_lang") or "vi")
    saved = 0
    for item in pkt.get("items") or []:
        locked = str(item.get("locked_text") or "").strip()
        tr_text = str(item.get("translated_text") or "").strip()
        if locked and tr_text:
            upsert_translation(
                tm_db_path, locked, tr_text, src_lang, dst_lang, glossary_hash, engine="host_ai", verified=verify_tm
            )
            saved += 1
    return saved


def _handle_host_ai_translate(
    doc: CanonicalDocument,
    args: argparse.Namespace,
    glossary: Any,
    tm_db_path: Path | None,
    glossary_hash: str,
) -> int:
    from karius_academic_system.store.tm_repo import batch_lookup_translations
    from karius_academic_system.studio.core.translator import build_host_ai_packet

    pkt = build_host_ai_packet(doc, source_lang=args.source_lang, target_lang=args.target_lang, glossary=glossary)
    use_tm = bool(getattr(args, "use_tm", True))
    tm_hits = 0
    if use_tm and tm_db_path is not None and pkt["items"]:
        cached = batch_lookup_translations(
            tm_db_path, [it["locked_text"] for it in pkt["items"]], args.source_lang, args.target_lang, glossary_hash
        )
        for it in pkt["items"]:
            if it["locked_text"] in cached:
                it["translated_text"] = cached[it["locked_text"]]
                it["tm_hit"] = True
                tm_hits += 1
    total_items = len(pkt["items"])
    tm_misses = max(0, total_items - tm_hits)
    hit_rate = round(tm_hits / total_items, 6) if total_items > 0 else 0.0
    if args.output:
        Path(args.output).expanduser().resolve().write_text(json.dumps(pkt, ensure_ascii=False, indent=2), encoding="utf-8")
    _print_json({
        "ok": True,
        "backend": "host_ai",
        "stage": "packet_ready",
        "item_count": total_items,
        "use_tm": use_tm,
        "tm_hits": tm_hits,
        "tm_misses": tm_misses,
        "tm_hit_rate": hit_rate,
        "packet": pkt,
    })
    return 0


def _cmd_translate(args: argparse.Namespace) -> int:
    from karius_academic_system.store.tm_repo import compute_glossary_hash
    from karius_academic_system.studio.core.translator import (
        AcademicGlossary,
        apply_translated_packet,
        create_translation_backend,
        translate_document,
    )

    glossary = AcademicGlossary.load(Path(args.glossary).expanduser().resolve()) if args.glossary else None
    if args.input:
        src_p = Path(args.input).expanduser().resolve()
        doc = CanonicalDocument.load(src_p) if src_p.suffix.lower() == ".json" else ingest_to_canonical(src_p, title=args.title)[0]
    elif args.text:
        doc = CanonicalDocument.from_markdown(args.text, title=args.title or "Translation")
    else:
        _print_json({"ok": False, "error": "Cần cung cấp tệp nguồn hoặc `--text`."})
        return 1

    use_tm = bool(getattr(args, "use_tm", True))
    verify_tm = bool(getattr(args, "verify_tm", False))
    tm_db_path = _resolve_tm_db_path(args)
    g_hash = compute_glossary_hash(glossary.terms if glossary else None)

    if args.apply_packet:
        pkt = json.loads(Path(args.apply_packet).expanduser().resolve().read_text(encoding="utf-8"))
        out_doc, qa = apply_translated_packet(doc, pkt, mode=args.mode, glossary=glossary)
        if use_tm and tm_db_path is not None:
            _persist_packet_to_tm(pkt, tm_db_path, glossary_hash=g_hash, verify_tm=verify_tm)
    elif args.backend == "host_ai":
        return _handle_host_ai_translate(doc, args, glossary, tm_db_path, g_hash)
    else:
        kw: Dict[str, Any] = {}
        if args.backend == "ollama":
            kw = {"model": args.model or "qwen2.5:7b", "host": args.host}
        elif args.backend == "openai_compat":
            kw = {"api_key": args.api_key, "base_url": args.base_url, "model": args.model or "gpt-4o-mini", "allow_cloud_egress": args.allow_cloud_egress}
        out_doc, qa = translate_document(
            doc,
            source_lang=args.source_lang,
            target_lang=args.target_lang,
            backend=create_translation_backend(args.backend, **kw),
            mode=args.mode,
            glossary=glossary,
            tm_db_path=tm_db_path,
            use_tm=use_tm,
            verify_tm=verify_tm,
        )

    out_path = str(export_document(out_doc, Path(args.output).expanduser().resolve(), fmt=args.format)) if args.output else ""
    _print_json({
        "ok": True,
        "backend": args.backend,
        "mode": args.mode,
        "use_tm": use_tm,
        "verify_tm": verify_tm,
        "output_path": out_path,
        "translated_text": out_doc.plain_text(),
        "qa": qa.to_dict(),
    })
    return 0


def _load_spec_or_text(input_arg: str, inline_arg: str) -> Any:
    raw = inline_arg.strip() if inline_arg else ""
    if not raw and input_arg:
        p = Path(input_arg).expanduser()
        raw = p.read_text(encoding="utf-8") if p.is_file() else input_arg
    if raw.startswith(("{", "[")):
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return raw
    return raw


def _cmd_diagram(args: argparse.Namespace) -> int:
    from karius_academic_system.studio.visuals import render_diagram

    spec = _load_spec_or_text(args.input, args.spec)
    if isinstance(spec, dict):
        if args.kind:
            spec.setdefault("kind", args.kind)
        if args.title:
            spec.setdefault("title", args.title)
        if args.theme:
            spec.setdefault("theme", args.theme)
    out_p = Path(args.output).expanduser().resolve() if args.output else None
    res = render_diagram(spec, fmt=args.format, output_path=out_p)
    _print_json({"ok": True, **res})
    return 0


def _cmd_table(args: argparse.Namespace) -> int:
    from karius_academic_system.studio.visuals import render_table

    raw_payload = _load_spec_or_text(args.input, args.raw)
    if isinstance(raw_payload, str) and args.caption:
        raw_payload = {"raw": raw_payload, "caption": args.caption}
    elif isinstance(raw_payload, dict) and args.caption:
        raw_payload.setdefault("caption", args.caption)
    out_p = Path(args.output).expanduser().resolve() if args.output else None
    res = render_table(raw_payload, fmt=args.format, table_num=args.table_num, note=args.note, lang=args.lang, output_path=out_p)
    _print_json({"ok": True, **res})
    return 0


def _cmd_chart(args: argparse.Namespace) -> int:
    from karius_academic_system.studio.visuals import render_chart

    spec = _load_spec_or_text(args.input, args.spec)
    if not isinstance(spec, dict):
        _print_json({"ok": False, "error": "Biểu đồ cần đặc tả JSON `ChartSpec` qua tệp JSON hoặc `--spec`."})
        return 1
    out_p = Path(args.output).expanduser().resolve() if args.output else None
    res = render_chart(spec, fmt=args.format, output_path=out_p)
    _print_json({"ok": True, **res})
    return 0
