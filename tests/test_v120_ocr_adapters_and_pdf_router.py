"""Wave 1B (`WP-2.2`) Tests: Lazy MIT/Apache OCR & Math Adapters + Page-Level PDF Hybrid Router."""

from __future__ import annotations

import ast
import importlib.util
import os
import subprocess
import sys
import unicodedata
from pathlib import Path
from typing import Any, Dict, List
from unittest import mock

import pytest

from karius_academic_system.media.readers.pdf import (
    classify_pdf_page,
    read_pdf,
    read_pdf_file,
    route_pdf_pages,
)
from karius_academic_system.studio.core.engines import (
    OPTIONAL_OCR_ENGINE_REGISTRY,
    check_engine_availability,
    detect_all_engines,
    detect_optional_ocr_engines,
)
from karius_academic_system.studio.vision.ocr_backends import (
    is_granite_docling_available,
    is_unimernet_available,
    run_granite_docling_ocr,
    run_unimernet_formula_ocr,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def _build_synthetic_multipage_pdf(path: Path, pages: List[Dict[str, Any]]) -> Path:
    """Build a minimal valid multi-page PDF with per-page text and optional XObject image draws."""
    objects: List[bytes] = []

    def _add_obj(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    catalog_id = _add_obj(b"")  # placeholder 1
    pages_id = _add_obj(b"")  # placeholder 2
    font_id = _add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    img_id = _add_obj(
        b"<< /Type /XObject /Subtype /Image /Width 1 /Height 1 /ColorSpace /DeviceGray /BitsPerComponent 8 /Length 1 >>\n"
        b"stream\n\x00\nendstream"
    )

    page_ids: List[int] = []
    for spec in pages:
        lines = spec.get("lines", [])
        img_draws = int(spec.get("image_draws", 0))
        cmds: List[str] = []
        if lines:
            cmds.append("BT /F1 12 Tf 72 720 Td")
            for idx, ln in enumerate(lines):
                safe = str(ln).replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
                if idx > 0:
                    cmds.append("0 -16 Td")
                cmds.append(f"({safe}) Tj")
            cmds.append("ET")
        if img_draws > 0:
            cmds.extend(["q 100 0 0 100 72 500 cm /Im1 Do Q"] * img_draws)
        stream_bytes = "\n".join(cmds).encode("utf-8")
        content_id = _add_obj(f"<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii") + stream_bytes + b"\nendstream")
        xobj_part = f" /XObject << /Im1 {img_id} 0 R >>" if img_draws > 0 else ""
        page_body = (
            f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 {font_id} 0 R >>{xobj_part} >> "
            f"/Contents {content_id} 0 R >>"
        ).encode("ascii")
        page_ids.append(_add_obj(page_body))

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[catalog_id - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode("ascii")
    objects[pages_id - 1] = f"<< /Type /Pages /Kids [ {kids} ] /Count {len(page_ids)} >>".encode("ascii")

    buf = bytearray(b"%PDF-1.4\n")
    offsets: List[int] = [0]
    for obj_num, body in enumerate(objects, start=1):
        offsets.append(len(buf))
        buf.extend(f"{obj_num} 0 obj\n".encode("ascii"))
        buf.extend(body)
        buf.extend(b"\nendobj\n")
    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    buf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.extend(f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii"))
    path.write_bytes(bytes(buf))
    return path


def test_cold_import_does_not_load_heavy_optional_packages() -> None:
    """Importing ocr_backends, engines, and pdf in a fresh interpreter must NOT import heavy ML runtimes."""
    probe = (
        "import sys; "
        "import karius_academic_system.studio.core.engines; "
        "import karius_academic_system.studio.vision.ocr_backends; "
        "import karius_academic_system.media.readers.pdf; "
        "loaded = [m for m in ('torch', 'transformers', 'docling', 'unimernet') if m in sys.modules]; "
        "print(','.join(loaded))"
    )
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT / "src")}
    proc = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, env=env, timeout=20, check=True)
    assert proc.stdout.strip() == "", f"Unexpected heavy imports during cold import: {proc.stdout!r}"


def test_engines_metadata_and_availability_discovery() -> None:
    """Registry and discovery expose granite_docling and unimernet cleanly without breaking existing schema."""
    assert "granite_docling" in OPTIONAL_OCR_ENGINE_REGISTRY
    assert "unimernet" in OPTIONAL_OCR_ENGINE_REGISTRY

    gd_meta = OPTIONAL_OCR_ENGINE_REGISTRY["granite_docling"]
    assert gd_meta["license"] == "Apache-2.0"
    assert gd_meta["kind"] == "ocr_vlm"
    assert gd_meta["capabilities"] == ["layout", "table", "formula", "multilingual"]
    assert gd_meta["optional_packages"] == ["docling", "transformers"]

    um_meta = OPTIONAL_OCR_ENGINE_REGISTRY["unimernet"]
    assert um_meta["license"] == "Apache-2.0"
    assert um_meta["kind"] == "formula_ocr"
    assert um_meta["capabilities"] == ["latex", "inline_math", "display_math"]
    assert um_meta["optional_packages"] == ["unimernet", "torch"]

    with mock.patch("importlib.util.find_spec", return_value=None):
        avail_all = check_engine_availability()
        assert avail_all["granite_docling"]["available"] is False
        assert avail_all["unimernet"]["available"] is False
        assert check_engine_availability("granite_docling")["available"] is False
        assert check_engine_availability("unimernet")["available"] is False

        report = detect_all_engines()
        assert report["python_modules"]["granite_docling"] is False
        assert report["python_modules"]["unimernet"] is False
        assert "granite_docling" in report["optional_ocr_engines"]
        assert "unimernet" in report["optional_ocr_engines"]

    def _fake_find_spec(name: str) -> object | None:
        return object() if name in {"docling", "unimernet", "torch"} else None

    with mock.patch("importlib.util.find_spec", side_effect=_fake_find_spec):
        detected = detect_optional_ocr_engines()
        assert detected["granite_docling"]["available"] is True
        assert detected["granite_docling"]["packages_present"] == {"docling": True, "transformers": False}
        assert detected["unimernet"]["available"] is True
        assert detected["unimernet"]["missing_packages"] == []

        report_on = detect_all_engines()
        assert report_on["python_modules"]["granite_docling"] is True
        assert report_on["python_modules"]["unimernet"] is True
        assert report_on["recommended"]["formula_ocr"] == "unimernet"


def test_granite_docling_adapter_availability_fallback_and_mocked_run(tmp_path: Path) -> None:
    """Granite-Docling degrades gracefully when uninstalled and returns NFC-safe blocks/formulas when mocked."""
    img = tmp_path / "page_layout.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\n")

    with mock.patch.object(importlib.util, "find_spec", return_value=None):
        assert is_granite_docling_available() is False
        fb = run_granite_docling_ocr(img)
        assert fb["ok"] is False
        assert fb["engine"] == "granite_docling"
        assert fb["fallback_reason"] == "optional_runtime_not_installed"
        assert "pip install" in fb["install_hint"]
        assert fb["blocks"] == []
        assert fb["latex_formulas"] == []

    missing_res = run_granite_docling_ocr(tmp_path / "does_not_exist.png")
    assert missing_res["ok"] is False
    assert missing_res["fallback_reason"] == "missing_input_file"

    # NFD Vietnamese + display formula + markdown table
    nfd_heading = unicodedata.normalize("NFD", "# Chương 1: Động lực học")
    sample_md = (
        f"{nfd_heading}\n\n"
        "| Tham số | Giá trị |\n| --- | --- |\n| Khối lượng | 2 kg |\n\n"
        r"$$\frac{\partial \psi}{\partial t} = \hat{H}\psi$$"
    )

    def _mock_runner(src: Path, *, model_id: str, lang: str) -> Dict[str, Any]:
        assert src == img
        assert "granite-docling" in model_id
        return {"text": sample_md}

    ok_res = run_granite_docling_ocr(img, runner=_mock_runner)
    assert ok_res["ok"] is True
    assert ok_res["engine"] == "granite_docling"
    assert ok_res["fallback_reason"] is None
    assert ok_res["nfc_normalized"] is True
    assert unicodedata.is_normalized("NFC", ok_res["text"])
    assert any(b["type"] == "table" for b in ok_res["blocks"])
    assert any(b["type"] == "formula" for b in ok_res["blocks"])
    assert r"\frac{\partial \psi}{\partial t} = \hat{H}\psi" in ok_res["latex_formulas"]

    def _failing_runner(_src: Path) -> Dict[str, Any]:
        raise ValueError("synthetic OOM")

    err_res = run_granite_docling_ocr(img, runner=_failing_runner)
    assert err_res["ok"] is False
    assert "runtime_error" in str(err_res["fallback_reason"])


def test_unimernet_adapter_availability_fallback_and_mocked_run(tmp_path: Path) -> None:
    """UniMERNet degrades gracefully when uninstalled and emits NFC-safe validated LaTeX on mocked runs."""
    crop = tmp_path / "eq_crop.png"
    crop.write_bytes(b"\x89PNG\r\n\x1a\n")

    with mock.patch.object(importlib.util, "find_spec", return_value=None):
        assert is_unimernet_available() is False
        fb = run_unimernet_formula_ocr(crop)
        assert fb["ok"] is False
        assert fb["engine"] == "unimernet"
        assert fb["fallback_reason"] == "optional_runtime_not_installed"
        assert "pip install unimernet torch" in fb["install_hint"]
        assert fb["latex"] == ""
        assert fb["confidence"] == 0.0

    # Mocked dict runner with surrounding $$ delimiters and Unicode SI/NFC preservation
    res_disp = run_unimernet_formula_ocr(
        crop,
        display_mode=True,
        runner=lambda _p: {"latex": r"$$\int_{0}^{\infty} e^{-x^2}\,dx = \frac{\sqrt{\pi}}{2}$$", "confidence": 0.9634},
    )
    assert res_disp["ok"] is True
    assert res_disp["engine"] == "unimernet"
    assert res_disp["latex"] == r"\int_{0}^{\infty} e^{-x^2}\,dx = \frac{\sqrt{\pi}}{2}"
    assert res_disp["confidence"] == pytest.approx(0.9634, abs=1e-4)
    assert res_disp["math_kind"] == "display_math"
    assert res_disp["nfc_safe"] is True
    assert res_disp["metadata"]["normalization_form"] == "NFC"
    assert res_disp["qa_status"] in {"verified", "warning"}

    # Mocked tuple runner in inline_math mode preserving superscript (no NFKC corruption!)
    res_inline = run_unimernet_formula_ocr(
        crop,
        display_mode=False,
        runner=lambda _p: (r"\(E = m c^2\)", 0.985),
    )
    assert res_inline["ok"] is True
    assert res_inline["latex"] == "E = m c^2"
    assert res_inline["math_kind"] == "inline_math"
    assert res_inline["domain"] == "physics"

    # Empty formula handling
    res_empty = run_unimernet_formula_ocr(crop, runner=lambda _p: ("   ", 0.1))
    assert res_empty["ok"] is False
    assert res_empty["fallback_reason"] == "empty_formula"


def test_classify_pdf_page_all_four_routes() -> None:
    """classify_pdf_page deterministically classifies clean text, scanned/garbled OCR, complex VLM, and HTR pages."""
    # 1. Clean native digital text -> "text"
    clean = classify_pdf_page(
        {
            "page_number": 1,
            "text": (
                "This academic chapter introduces reproducible methodology for quantitative historical analysis. "
                "All primary archives were indexed systematically using standard metadata conventions."
            ),
            "image_count": 0,
        }
    )
    assert clean["route"] == "text"
    assert clean["page_number"] == 1
    assert clean["recommended_backend"] == "native_text"
    assert clean["text_chars"] >= 80
    assert clean["garbled_ratio"] == 0.0

    # 2a. Scanned / image-only page -> "ocr"
    scanned = classify_pdf_page({"page_number": 2, "text": "", "image_count": 1})
    assert scanned["route"] == "ocr"
    assert scanned["reason"] == "scanned_or_low_text_page"

    # 2b. Severely garbled / CID text layer -> "ocr"
    garbled = classify_pdf_page(
        {
            "page_number": 3,
            "text": "(cid:12)(cid:44)(cid:88)\ufffd\ufffd\ufffd(cid:91)(cid:102)\ufffd\ufffd abcde " * 5,
            "image_count": 0,
        }
    )
    assert garbled["route"] == "ocr"
    assert garbled["garbled_ratio"] >= 0.20
    assert garbled["reason"] == "garbled_or_unprintable_text_layer"

    # 3a. Complex multi-column / dense tables / heavy math / mixed figures -> "vlm"
    vlm_col = classify_pdf_page({"page_number": 4, "text": "Academic prose " * 20, "column_count": 2})
    assert vlm_col["route"] == "vlm"
    assert vlm_col["reason"] == "multi_column_layout"

    vlm_table = classify_pdf_page(
        {
            "page_number": 5,
            "text": "| Metric | Base | KAS |\n| --- | --- | --- |\n| F1 | 0.81 | 0.94 |\n| Latency | 42ms | 11ms |",
        }
    )
    assert vlm_table["route"] == "vlm"
    assert vlm_table["reason"] == "dense_tables"

    vlm_math = classify_pdf_page(
        {
            "page_number": 6,
            "text": r"Given \int_0^\infty \frac{\partial \psi}{\partial t} = \sum \alpha_i \nabla^2 \psi + \sqrt{\lambda}",
        }
    )
    assert vlm_math["route"] == "vlm"
    assert vlm_math["has_math_hints"] is True
    assert vlm_math["reason"] == "heavy_mathematical_equations"

    vlm_mixed = classify_pdf_page({"page_number": 7, "text": "Figure 1. Optical spectrum", "image_count": 3})
    assert vlm_mixed["route"] == "vlm"
    assert vlm_mixed["reason"] == "mixed_figures_and_sparse_text"

    # 4a/b/c. Handwritten indicators -> "htr"
    htr_flag = classify_pdf_page({"page_number": 8, "text": "Short note", "user_htr_flag": True})
    assert htr_flag["route"] == "htr"
    assert htr_flag["reason"] == "explicit_htr_hint"

    htr_stroke = classify_pdf_page({"page_number": 9, "text": "", "stroke_regularity": 0.28})
    assert htr_stroke["route"] == "htr"
    assert htr_stroke["reason"] == "low_stroke_regularity"

    htr_freehand = classify_pdf_page({"page_number": 10, "text": "Draft", "freehand_drawings": 25})
    assert htr_freehand["route"] == "htr"
    assert htr_freehand["reason"] == "dense_freehand_drawings"


def test_route_pdf_pages_mixed_fixture_and_synthetic_pdf(tmp_path: Path) -> None:
    """route_pdf_pages aggregates counts, ocr_skipped_ratio, token savings, and integrates with read_pdf_file."""
    fixture_pages = [
        {"page_number": 1, "text": "Clean native digital academic prose describing experimental design and statistical validation. " * 2},
        {"page_number": 2, "text": "Second clean native text page covering bibliography, archival methodology, and evaluation protocol. " * 2},
        {"page_number": 3, "text": "", "image_count": 1},
        {"page_number": 4, "text": "| Col A | Col B |\n| --- | --- |\n| 1.2 | 3.4 |\n| 5.6 | 7.8 |", "table_count": 1},
        {"page_number": 5, "text": "", "image_count": 1, "is_handwritten": True},
    ]
    res = route_pdf_pages(pages_info=fixture_pages)
    assert res["total_pages"] == 5
    assert [p["route"] for p in res["pages"]] == ["text", "text", "ocr", "vlm", "htr"]
    assert res["page_counts_by_route"] == {"text": 2, "ocr": 1, "vlm": 1, "htr": 1}
    assert res["ocr_skipped_ratio"] == pytest.approx(0.4, abs=1e-4)
    assert res["estimated_token_savings_pct"] == pytest.approx(40.0, abs=1e-2)
    for entry in res["pages"]:
        for key in ("page_number", "route", "reason", "text_chars", "image_count", "garbled_ratio", "has_math_hints"):
            assert key in entry

    # Real synthetic 4-page PDF on disk (2 clean text, 1 scanned image-only, 1 math-heavy; page 3 overridden to HTR)
    pdf_path = _build_synthetic_multipage_pdf(
        tmp_path / "mixed_academic.pdf",
        [
            {"lines": ["Chapter 1 Introduction to Computational Archival Studies and Digital Preservation Methods.", "This native text layer requires zero OCR or VLM vision tokens for full extraction."]},
            {"lines": ["Chapter 2 Quantitative Findings and Cross-Corpus Reproducibility Across Multilingual Benchmarks.", "Every table and paragraph here is encoded cleanly as standard searchable PDF text."]},
            {"lines": [], "image_draws": 1},
            {"lines": [r"\frac{\partial u}{\partial t} = \alpha \nabla^2 u + \sum \int \sqrt{\lambda}", r"\beta \gamma \theta \sigma \partial \nabla"]},
        ],
    )
    pdf_routed = route_pdf_pages(pdf_path, htr_pages=[3])
    assert pdf_routed["total_pages"] == 4
    assert [p["route"] for p in pdf_routed["pages"]] == ["text", "text", "htr", "vlm"]
    assert pdf_routed["page_counts_by_route"] == {"text": 2, "ocr": 0, "vlm": 1, "htr": 1}
    assert pdf_routed["ocr_skipped_ratio"] == pytest.approx(0.5, abs=1e-4)
    assert pdf_routed["estimated_token_savings_pct"] == pytest.approx(50.0, abs=1e-2)

    # Backward compatibility of read_pdf_file / read_pdf + recorded per-page routing metadata
    read_res = read_pdf_file(pdf_path, enable_ocr=False)
    assert read_pdf is read_pdf_file
    assert read_res["status"] == "ok"
    assert "page_routing" in read_res["metadata"]
    assert read_res["metadata"]["page_routing"]["total_pages"] >= 1
    assert "page_counts_by_route" in read_res["metadata"]["page_routing"]
    assert "ocr_skipped_ratio" in read_res["metadata"]["page_routing"]


def test_wp22_loc_ceiling_and_l2_dag_compliance() -> None:
    """Verify edited/created WP-2.2 files stay <= 650 LOC and L2 pdf.py never imports L3 studio."""
    checked = [
        REPO_ROOT / "src" / "karius_academic_system" / "studio" / "vision" / "ocr_backends.py",
        REPO_ROOT / "src" / "karius_academic_system" / "studio" / "core" / "engines.py",
        REPO_ROOT / "src" / "karius_academic_system" / "media" / "readers" / "pdf.py",
        Path(__file__).resolve(),
    ]
    for fp in checked:
        loc = len(fp.read_text(encoding="utf-8").splitlines())
        assert loc <= 650, f"{fp.name} has {loc} LOC (must be <= 650)"

    pdf_tree = ast.parse((REPO_ROOT / "src" / "karius_academic_system" / "media" / "readers" / "pdf.py").read_text(encoding="utf-8"))
    imported: List[str] = []
    for node in ast.walk(pdf_tree):
        if isinstance(node, ast.Import):
            imported.extend(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.append(node.module)
    for forbidden in ("karius_academic_system.studio", "karius_academic_system.ops", "karius_academic_system.ai", "karius_academic_system.cli"):
        assert not any(m == forbidden or m.startswith(forbidden + ".") for m in imported), f"L2 DAG violation in pdf.py: {forbidden}"
