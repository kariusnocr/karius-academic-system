r"""Real-corpus CC0 benchmark suite for KAS-VN-DocBench v1.2.0.

Verifies:
  1. OMML v2 `<m:eqArr>` (`align`), `<m:d>`+`<m:eqArr>` (`cases`), Dirac `\braket`,
     tensor `T^{\mu}_{\nu}`, `\label{eq:einstein}` + `\eqref{eq:einstein}` cross-refs,
     valid XML emission, `ooxml.py` round-trip, and `.docx` equation rendering.
  2. `check_si_dimensions()` zero false positives on clean Vietnamese STEM thesis prose
     and full catch of injected SI defects (nonstandard unit, ambiguous prefix, missing
     space, dimensional mismatch).
  3. Structured ingest of JATS XML, TEI P5 XML, and tabular CSV fixtures.
  4. Full 18-format canonical build + 18/18 (16+ core) QA verifiers PASS.
"""

from __future__ import annotations

import pathlib
import sys
import tempfile
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from typing import Any, Dict, List, Tuple

REAL_CORPUS_DIR = pathlib.Path(__file__).resolve().parent / "real_corpus"
REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]


def _ensure_publishers_plugin_available() -> None:
    """Allow real-corpus 18-format benchmark to run cleanly from a source checkout before plugin pip install."""
    pub_dir = REPO_ROOT / "plugins" / "kas-plugin-publishers"
    if pub_dir.is_dir():
        pub_str = str(pub_dir)
        if pub_str not in sys.path:
            sys.path.insert(0, pub_str)
    from karius_academic_system.core.plugins import get_plugin_registry

    get_plugin_registry().discover(force=True)

CANONICAL_VERIFY_FORMATS: Tuple[str, ...] = (
    "docx",
    "pdf",
    "pdf_a",
    "pptx",
    "odt",
    "md",
    "html",
    "latex",
    "epub",
    "srt",
    "vtt",
    "xlsx",
    "csv",
    "tsv",
    "bib",
    "ris",
    "csl_json",
    "svg",
)


def _check_omml_v2_and_ooxml_roundtrip() -> Dict[str, Any]:
    from karius_academic_system.media.readers.ooxml import omml_element_to_latex
    from karius_academic_system.studio.builders.docx_builder import build_docx, verify_docx
    from karius_academic_system.studio.core.formulas import (
        extract_equation_label,
        latex_to_omml_xml,
        resolve_equation_xrefs,
    )
    from karius_academic_system.studio.core.ir import CanonicalDocument

    align_src = (
        r"\begin{align}"
        r"E^{2} &= (pc)^{2} + (m_{0} c^{2})^{2} \\"
        r"E &= \gamma m_{0} c^{2}"
        r"\end{align}\label{eq:einstein}"
    )
    cases_src = r"f(x) = \begin{cases} x^{2} & x \ge 0 \\ -x & x < 0 \end{cases}"
    dirac_src = r"\braket{\psi | \phi}"
    tensor_src = r"T^{\mu}_{\nu}"

    cleaned_align, label = extract_equation_label(align_src)
    omml_align = latex_to_omml_xml(cleaned_align, display=True)
    omml_cases = latex_to_omml_xml(cases_src, display=True)
    omml_dirac = latex_to_omml_xml(dirac_src, display=False)
    omml_tensor = latex_to_omml_xml(tensor_src, display=False)

    # Parse every OMML snippet with ElementTree (valid XML check) and round-trip via L2 ooxml.py
    rt_align = omml_element_to_latex(ET.fromstring(omml_align))
    rt_cases = omml_element_to_latex(ET.fromstring(omml_cases))
    rt_dirac = omml_element_to_latex(ET.fromstring(omml_dirac))
    rt_tensor = omml_element_to_latex(ET.fromstring(omml_tensor))

    thesis_path = REAL_CORPUS_DIR / "vn_stem_thesis_excerpt.md"
    doc = CanonicalDocument.from_markdown(
        thesis_path.read_text(encoding="utf-8"),
        title="Luận văn mẫu OMML v2",
        source_path=str(thesis_path),
    )
    label_map = resolve_equation_xrefs(doc)
    resolved_text = doc.plain_text()

    with tempfile.TemporaryDirectory(prefix="kas_rc_omml_") as td:
        docx_path = pathlib.Path(td) / "omml_v2_check.docx"
        build_docx(doc, docx_path)
        docx_chk = verify_docx(docx_path)
        with zipfile.ZipFile(docx_path, "r") as zf:
            doc_xml = zf.read("word/document.xml").decode("utf-8")
        has_docx_eqarr = "<m:eqArr>" in doc_xml
        has_docx_bookmark = "eq_einstein" in doc_xml

    checks = {
        "label_extracted": label == "eq:einstein",
        "align_has_eqarr": "<m:eqArr>" in omml_align,
        "cases_has_eqarr_delim": "<m:eqArr>" in omml_cases and 'begChr m:val="{"' in omml_cases,
        "dirac_has_braket_delim": 'begChr m:val="⟨"' in omml_dirac and 'endChr m:val="⟩"' in omml_dirac,
        "tensor_has_subsup": "<m:sSubSup>" in omml_tensor,
        "roundtrip_align": r"\begin{aligned}" in rt_align and "&" in rt_align,
        "roundtrip_cases": r"\begin{cases}" in rt_cases,
        "roundtrip_dirac": r"\langle" in rt_dirac and r"\rangle" in rt_dirac and r"\psi" in rt_dirac,
        "roundtrip_tensor": r"\mu" in rt_tensor and r"\nu" in rt_tensor and "T" in rt_tensor,
        "xref_resolved": label_map.get("eq:einstein") == "(1)" and "(1)" in resolved_text and r"\eqref{eq:einstein}" not in resolved_text,
        "docx_valid_with_eqarr": bool(docx_chk.get("ok")) and has_docx_eqarr and has_docx_bookmark,
    }
    return {
        "ok": all(checks.values()),
        "checks": checks,
        "roundtrips": {
            "align": rt_align,
            "cases": rt_cases,
            "dirac": rt_dirac,
            "tensor": rt_tensor,
        },
    }


def _check_si_dimensions_gate() -> Dict[str, Any]:
    from karius_academic_system.studio.core.formulas import check_si_dimensions, mask_formulas

    thesis_raw = (REAL_CORPUS_DIR / "vn_stem_thesis_excerpt.md").read_text(encoding="utf-8")
    masked_prose, _ = mask_formulas(thesis_raw)
    clean_findings = check_si_dimensions(masked_prose)

    injected_defects = (
        "Mẫu đo khối lượng 50 Kg trong thời gian 10 sec ở tần số 100 mHz; "
        "vận tốc 25kg và gia tốc 9.8m/s. Tổng không hợp lệ: 5 m + 3 s và 10 kg = 5 m."
    )
    defect_findings = check_si_dimensions(injected_defects)
    caught_codes = {str(item["code"]) for item in defect_findings}
    expected_codes = {
        "nonstandard_si_unit",
        "ambiguous_si_prefix",
        "missing_unit_space",
        "dimensional_mismatch",
    }
    ok = len(clean_findings) == 0 and expected_codes.issubset(caught_codes)
    return {
        "ok": ok,
        "clean_false_positives": len(clean_findings),
        "clean_findings": clean_findings,
        "defects_caught": len(defect_findings),
        "caught_codes": sorted(caught_codes),
    }


def _check_structured_jats_tei_csv() -> Dict[str, Any]:
    from karius_academic_system.studio.core.ir import BlockType
    from karius_academic_system.studio.ingestors.structured_parsers import parse_jats_xml, parse_tei_xml
    from karius_academic_system.studio.pipelines.studio import ingest_to_canonical

    jats_doc = parse_jats_xml(REAL_CORPUS_DIR / "jats_article_sample.xml")
    tei_doc = parse_tei_xml(REAL_CORPUS_DIR / "tei_manuscript_sample.xml")
    csv_doc, csv_kind = ingest_to_canonical(REAL_CORPUS_DIR / "experimental_metrics.csv")

    jats_ok = (
        "Mô phỏng động lực học lượng tử" in jats_doc.metadata.title
        and len(jats_doc.metadata.authors) == 2
        and jats_doc.metadata.extra.get("doi") == "10.5555/kas.2026.0120"
        and any(b.block_type == BlockType.EQUATION for b in jats_doc.blocks)
        and any(b.block_type == BlockType.TABLE for b in jats_doc.blocks)
        and bool(jats_doc.metadata.extra.get("citations_parsed"))
        and unicodedata.is_normalized("NFC", jats_doc.plain_text())
    )
    tei_ok = (
        "Bản thảo Khảo cứu Toán học" in tei_doc.metadata.title
        and len(tei_doc.metadata.authors) == 1
        and len(tei_doc.footnotes) >= 1
        and any(b.block_type == BlockType.TABLE for b in tei_doc.blocks)
        and any(any(r.math_kind == "inline_math" for r in b.runs) for b in tei_doc.blocks)
        and bool(tei_doc.metadata.extra.get("citations"))
        and unicodedata.is_normalized("NFC", tei_doc.plain_text())
    )
    csv_tables = [b for b in csv_doc.blocks if b.block_type == BlockType.TABLE and b.table_data is not None]
    csv_ok = (
        csv_kind == "csv"
        and len(csv_tables) == 1
        and len(csv_tables[0].table_data.rows) == 4  # header + 3 rows
        and unicodedata.is_normalized("NFC", csv_doc.plain_text())
    )
    return {
        "ok": jats_ok and tei_ok and csv_ok,
        "jats_ok": jats_ok,
        "tei_ok": tei_ok,
        "csv_ok": csv_ok,
    }


def _check_all_output_formats_and_verifiers() -> Dict[str, Any]:
    _ensure_publishers_plugin_available()
    from karius_academic_system.studio.core.formulas import resolve_equation_xrefs
    from karius_academic_system.studio.core.ir import CanonicalDocument, TranscriptSegment
    from karius_academic_system.studio.pipelines.qa import verify_output_artifact
    from karius_academic_system.studio.pipelines.studio import _resolve_output_dest, export_canonical_format

    thesis_path = REAL_CORPUS_DIR / "vn_stem_thesis_excerpt.md"
    doc = CanonicalDocument.from_markdown(
        thesis_path.read_text(encoding="utf-8"),
        title="Luận văn STEM Tiếng Việt KAS v1.2.0",
        source_path=str(thesis_path),
    )
    doc.metadata.authors = ["Nguyễn Minh Khoa", "Trần Thu Hà"]
    doc.metadata.language = "vi"
    doc.metadata.date = "2026-12-15"
    doc.metadata.extra["citations"] = [
        "Einstein, A. (1905). Ist die Trägheit eines Körpers von seinem Energieinhalt abhängig? Annalen der Physik, 323(13), 639-641.",
        "Nguyễn, M. K., & Trần, T. H. (2026). Mô phỏng động lực học lượng tử và kiểm định đơn vị SI. Tạp chí Khoa học tính toán Việt Nam.",
    ]
    doc.transcript_segments = [
        TranscriptSegment(0.0, 4.5, "Chào mừng đến với bài giảng hệ lượng tử tương đối tính.", speaker="Giảng viên", language="vi"),
        TranscriptSegment(4.5, 9.2, "Phương trình năng lượng động lượng chuẩn được ký hiệu bằng OMML v2.", speaker="Giảng viên", language="vi"),
    ]
    resolve_equation_xrefs(doc)

    verifications: Dict[str, Dict[str, Any]] = {}
    passed_formats: List[str] = []
    failed_formats: List[str] = []
    with tempfile.TemporaryDirectory(prefix="kas_rc_outputs_") as td:
        out_dir = pathlib.Path(td)
        for fmt in CANONICAL_VERIFY_FORMATS:
            f_clean, dest = _resolve_output_dest(out_dir, "kas_v120_stem", fmt)
            try:
                built = export_canonical_format(doc, dest, fmt=f_clean)
                chk = verify_output_artifact(built, fmt=f_clean)
            except Exception as exc:
                chk = {"ok": False, "error": str(exc)}
            verifications[f_clean] = {"ok": bool(chk.get("ok")), "error": chk.get("error", "")}
            if chk.get("ok"):
                passed_formats.append(f_clean)
            else:
                failed_formats.append(f_clean)

    total = len(CANONICAL_VERIFY_FORMATS)
    return {
        "ok": len(passed_formats) == total,
        "formats_total": total,
        "formats_passed": len(passed_formats),
        "failed_formats": failed_formats,
        "verifications": verifications,
    }


def run_real_corpus_suite() -> Dict[str, Any]:
    """Run all CC0 real-corpus v1.2.0 verification gates (OMML v2, SI dimensions, JATS/TEI/CSV, 18/18 outputs)."""
    cases: List[Tuple[str, str, Dict[str, Any]]] = [
        ("RC-01-omml-v2-eqarr-cases-dirac-tensor", "RC_omml_v2", _check_omml_v2_and_ooxml_roundtrip()),
        ("RC-02-si-dimensions-zero-fp-and-defects", "RC_si_dimensions", _check_si_dimensions_gate()),
        ("RC-03-jats-tei-csv-structured-ingest", "RC_structured_ingest", _check_structured_jats_tei_csv()),
        ("RC-04-canonical-outputs-18-of-18-qa", "RC_output_verifiers", _check_all_output_formats_and_verifiers()),
    ]
    results = [{"id": cid, "group": grp, **outcome} for cid, grp, outcome in cases]
    passed = sum(1 for r in results if r["ok"])
    return {
        "suite": "KAS-VN-DocBench-RealCorpus-v1.2.0",
        "license": "CC0-1.0",
        "total": len(results),
        "passed": passed,
        "pass_rate": round(passed / max(1, len(results)), 4),
        "cases": results,
    }
