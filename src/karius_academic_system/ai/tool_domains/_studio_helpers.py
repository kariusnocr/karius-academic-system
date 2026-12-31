"""Formula OMML & IR Translation MCP tool handlers for `digitizer_studio` (`_studio_helpers.py`, L5)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Dict, List

from karius_academic_system.ai.tool_domains._shared import _resolve_tool_path
from karius_academic_system.ai.tool_domains._studio_web_handlers import (
    apply_token_budget_if_requested,
    maybe_handle_preflight,
)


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


__all__ = [
    "_extract_omml_formulas_from_path",
    "_load_glossary_arg",
    "_tool_studio_formula",
    "_tool_studio_translate",
]
