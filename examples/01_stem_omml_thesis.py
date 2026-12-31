#!/usr/bin/env python3
"""Cookbook 01: STEM Paper/Thesis Genre, NFC-Safe Formula Locking, OMML/MathML & DOCX Export."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from karius_academic_system.studio.builders.docx_builder import build_docx, verify_docx
from karius_academic_system.studio.core.formulas import (
    latex_to_mathml,
    latex_to_omml,
    mask_formulas,
    normalize_scientific_text,
    restore_formulas,
    validate_formula,
)
from karius_academic_system.studio.core.genres import resolve_content_genre_profile
from karius_academic_system.studio.core.ir import (
    BlockType,
    CanonicalDocument,
    DocBlock,
    DocumentMetadata,
    FormulaData,
)


def main() -> int:
    raw_paragraph = "Theo định lý năng lượng: $E = mc^2$ với mật độ dòng $J = \\frac{\\partial \\rho}{\\partial t}$ ở 25 °C (10 μm)."
    masked, lock_map = mask_formulas(raw_paragraph)
    nfc_safe_text = restore_formulas(normalize_scientific_text(masked), lock_map)

    display_latex = r"\int_{0}^{\infty} e^{-\alpha x^2} \, dx = \frac{1}{2}\sqrt{\frac{\pi}{\alpha}}"
    qa = validate_formula(display_latex)
    omml_xml = latex_to_omml(display_latex, display=True)
    mathml_xml = latex_to_mathml(display_latex)

    doc = CanonicalDocument(
        metadata=DocumentMetadata(
            title="Phân Tích Trường Nhiệt Trong Vật Liệu Nano",
            authors=["Nguyễn Văn A"],
            language="vi",
            source_type="markdown",
        ),
        blocks=[
            DocBlock(block_type=BlockType.HEADING_1, text="1. Cơ sở lý thuyết"),
            DocBlock(block_type=BlockType.PARAGRAPH, text=nfc_safe_text),
            DocBlock(
                block_type=BlockType.EQUATION,
                text=display_latex,
                formula_data=FormulaData(
                    raw=f"$${display_latex}$$",
                    latex=display_latex,
                    mathml=mathml_xml,
                    qa_status=qa.status,
                ),
            ),
        ],
    )
    profile = resolve_content_genre_profile("auto", doc=doc)

    with tempfile.TemporaryDirectory(prefix="kas_ex01_") as tmp:
        out_docx = Path(tmp) / "stem_thesis.docx"
        build_docx(doc, out_docx, include_cover=False, include_toc=False)
        report = verify_docx(out_docx)

    summary = {
        "example": "01_stem_omml_thesis",
        "genre": profile.genre,
        "protect_formulas_strict": profile.protect_formulas_strict,
        "formula_qa_valid": qa.valid,
        "has_omml": "<m:oMath" in omml_xml,
        "has_mathml": "<math" in mathml_xml,
        "docx_verified": report.get("ok", False),
        "omml_equations": report.get("omml_equations", 0),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if (qa.valid and report.get("ok")) else 1


if __name__ == "__main__":
    raise SystemExit(main())
