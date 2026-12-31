"""Unit & round-trip tests for WP-2.1: OMML v2 (eqArr/cases/bra-ket/tensors), 1x3 Equation Tables, XRefs & SI Checker."""

from __future__ import annotations

import ast
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from types import SimpleNamespace

from karius_academic_system.media.readers.ooxml import extract_docx_structured, omml_element_to_latex
from karius_academic_system.studio.builders.docx_builder import build_docx, verify_docx
from karius_academic_system.studio.builders.docx_elements import DOCX_THEMES, W_NS, _equation_block_xml
from karius_academic_system.studio.core.formula_omml import (
    OMML_NS,
    check_si_dimensions,
    extract_equation_label,
    latex_to_omml_xml,
    sanitize_bookmark_name,
)
from karius_academic_system.studio.core.formulas import (
    check_si_dimensions as check_si_dimensions_reexport,
)
from karius_academic_system.studio.core.formulas import (
    latex_to_mathml,
    latex_to_omml,
    latex_to_unicode_pretty,
    omml_xml_to_latex,
    resolve_equation_xrefs,
    resolve_equation_xrefs_in_blocks,
)
from karius_academic_system.studio.core.formulas import (
    latex_to_omml_xml as latex_to_omml_xml_reexport,
)
from karius_academic_system.studio.core.ir import (
    BlockType,
    CanonicalDocument,
    DocBlock,
    DocumentMetadata,
    FootnoteItem,
    FormulaData,
    InlineRun,
    TableData,
)


def _local(el: ET.Element) -> str:
    return el.tag.rsplit("}", 1)[-1] if "}" in el.tag else el.tag


def test_omml_v2_align_and_cases_eqarr_xml_and_roundtrip() -> None:
    assert latex_to_omml_xml is latex_to_omml_xml_reexport
    assert latex_to_omml is latex_to_omml_xml
    assert check_si_dimensions is check_si_dimensions_reexport

    for env in ("align", "align*", "aligned", "eqnarray"):
        latex = rf"\begin{{{env}}} E &= mc^2 \\ p &= \gamma m v \end{{{env}}}"
        omml = latex_to_omml_xml(latex, display=True)
        root = ET.fromstring(omml)
        assert root.tag == f"{{{OMML_NS}}}oMathPara"
        eq_arrs = [el for el in root.iter() if el.tag == f"{{{OMML_NS}}}eqArr"]
        assert len(eq_arrs) == 1
        row_elems = [c for c in eq_arrs[0] if _local(c) == "e"]
        assert len(row_elems) == 2
        aln_nodes = [el for el in eq_arrs[0].iter() if _local(el) == "aln"]
        assert len(aln_nodes) == 2

        rt_l2 = omml_element_to_latex(root)
        assert r"\begin{aligned}" in rt_l2
        assert r"\\" in rt_l2
        assert "&" in rt_l2
        assert r"\gamma" in rt_l2
        assert omml_xml_to_latex(omml) == rt_l2

    cases_latex = r"f(x) = \begin{cases} x^2, & x \ge 0 \\ -x, & x < 0 \end{cases}"
    cases_omml = latex_to_omml_xml(cases_latex, display=True)
    cases_root = ET.fromstring(cases_omml)
    delims = [el for el in cases_root.iter() if _local(el) == "d"]
    assert len(delims) == 1
    beg = delims[0].find(f".//{{{OMML_NS}}}begChr")
    end = delims[0].find(f".//{{{OMML_NS}}}endChr")
    assert beg is not None and beg.attrib.get(f"{{{OMML_NS}}}val") == "{"
    assert end is not None and end.attrib.get(f"{{{OMML_NS}}}val") == ""
    inner_arr = delims[0].find(f".//{{{OMML_NS}}}eqArr")
    assert inner_arr is not None
    assert len([c for c in inner_arr if _local(c) == "e"]) == 2

    cases_rt = omml_element_to_latex(cases_root)
    assert r"\begin{cases}" in cases_rt
    assert r"\ge" in cases_rt
    assert r"\\" in cases_rt


def test_omml_v2_dirac_braket_tensors_and_extended_macros() -> None:
    # Dirac bra-ket notation
    bra_xml = latex_to_omml_xml(r"\bra{\psi}")
    bra_root = ET.fromstring(bra_xml)
    assert bra_root.find(f".//{{{OMML_NS}}}begChr").attrib[f"{{{OMML_NS}}}val"] == "⟨"  # type: ignore[union-attr]
    assert bra_root.find(f".//{{{OMML_NS}}}endChr").attrib[f"{{{OMML_NS}}}val"] == "|"  # type: ignore[union-attr]

    ket_xml = latex_to_omml_xml(r"\ket{\phi}")
    ket_root = ET.fromstring(ket_xml)
    assert ket_root.find(f".//{{{OMML_NS}}}begChr").attrib[f"{{{OMML_NS}}}val"] == "|"  # type: ignore[union-attr]
    assert ket_root.find(f".//{{{OMML_NS}}}endChr").attrib[f"{{{OMML_NS}}}val"] == "⟩"  # type: ignore[union-attr]

    bk_xml = latex_to_omml_xml(r"\braket{\psi|\hat{H}|\phi}")
    bk_root = ET.fromstring(bk_xml)
    assert bk_root.find(f".//{{{OMML_NS}}}begChr").attrib[f"{{{OMML_NS}}}val"] == "⟨"  # type: ignore[union-attr]
    assert bk_root.find(f".//{{{OMML_NS}}}sepChr").attrib[f"{{{OMML_NS}}}val"] == "|"  # type: ignore[union-attr]
    assert bk_root.find(f".//{{{OMML_NS}}}endChr").attrib[f"{{{OMML_NS}}}val"] == "⟩"  # type: ignore[union-attr]
    bk_d = bk_root.find(f".//{{{OMML_NS}}}d")
    assert bk_d is not None
    assert len([c for c in bk_d if _local(c) == "e"]) == 3

    assert latex_to_unicode_pretty(r"\bra{\psi}") == "⟨ψ|"
    assert latex_to_unicode_pretty(r"\ket{\phi}") == "|ϕ⟩"
    assert latex_to_unicode_pretty(r"\ket{\varphi}") == "|φ⟩"
    assert latex_to_unicode_pretty(r"\braket{\psi|\phi}") == "⟨ψ|ϕ⟩"
    ET.fromstring(latex_to_mathml(r"\braket{\psi|\phi}"))

    # Explicit \langle / \rangle including \left\langle ... \right\rangle
    lr_xml = latex_to_omml_xml(r"\left\langle x, y \right\rangle")
    assert "⟨" in lr_xml and "⟩" in lr_xml
    ET.fromstring(lr_xml)

    # Tensor & multi-index pre-scripts
    tensor_xml = latex_to_omml_xml(r"T^{\mu}_{\nu}")
    t_root = ET.fromstring(tensor_xml)
    assert t_root.find(f".//{{{OMML_NS}}}sSubSup") is not None
    assert "μ" in tensor_xml and "ν" in tensor_xml

    pre_xml = latex_to_omml_xml(r"{}^{a}_{b}X^{c}_{d}")
    p_root = ET.fromstring(pre_xml)
    spre = p_root.find(f".//{{{OMML_NS}}}sPre")
    assert spre is not None
    assert spre.find(f".//{{{OMML_NS}}}sSubSup") is not None
    rt_pre = omml_element_to_latex(p_root)
    assert "{}_b^a" in rt_pre and "X_d^c" in rt_pre
    ET.fromstring(latex_to_mathml(r"{}^{a}_{b}X^{c}_{d}"))

    # Extended physics/calculus macros
    macros = (
        r"\hbar \nabla \partial \ell \dagger \oplus \otimes \equiv \approx \propto "
        r"\sim \neq \le \ge \to \mapsto \implies \iff \langle \rangle"
    )
    m_xml = latex_to_omml_xml(macros)
    ET.fromstring(m_xml)
    for sym in ("ℏ", "∇", "∂", "ℓ", "†", "⊕", "⊗", "≡", "≈", "∝", "∼", "≠", "≤", "≥", "→", "↦", "⇒", "⇔", "⟨", "⟩"):
        assert sym in m_xml


def test_ooxml_reader_layer_isolation_and_docx_eqarr_roundtrip(tmp_path: Path) -> None:
    ooxml_path = Path("src/karius_academic_system/media/readers/ooxml.py")
    tree = ast.parse(ooxml_path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            assert not node.module.startswith("karius_academic_system.studio")
        elif isinstance(node, ast.Import):
            for alias in node.names:
                assert not alias.name.startswith("karius_academic_system.studio")

    doc = CanonicalDocument(
        metadata=DocumentMetadata(title="OMML v2 Roundtrip", language="en"),
        blocks=[
            DocBlock(
                block_type=BlockType.EQUATION,
                text=r"\begin{align} E &= mc^2 \\ p &= \gamma m v \end{align} \label{eq:rel}",
                formula_data=FormulaData(
                    raw=r"$$\begin{align} E &= mc^2 \\ p &= \gamma m v \end{align} \label{eq:rel}$$",
                    latex=r"\begin{align} E &= mc^2 \\ p &= \gamma m v \end{align} \label{eq:rel}",
                ),
            ),
            DocBlock(
                block_type=BlockType.EQUATION,
                text=r"f(x) = \begin{cases} 1, & x \ge 0 \\ 0, & x < 0 \end{cases}",
                formula_data=FormulaData(
                    raw=r"$$f(x) = \begin{cases} 1, & x \ge 0 \\ 0, & x < 0 \end{cases}$$",
                    latex=r"f(x) = \begin{cases} 1, & x \ge 0 \\ 0, & x < 0 \end{cases}",
                ),
            ),
        ],
    )
    out_docx = build_docx(doc, tmp_path / "eqarr_rt.docx", include_cover=False, include_toc=False)
    assert verify_docx(out_docx)["ok"] is True

    parsed = extract_docx_structured(out_docx)
    assert len(parsed["equations"]) == 2
    assert r"\begin{aligned}" in parsed["equations"][0]
    assert r"\begin{cases}" in parsed["equations"][1]


def test_docx_1x3_borderless_equation_table_and_bookmarks() -> None:
    theme = DOCX_THEMES["academic_vn"]

    # 1. Explicit \label{eq:energy} + FormulaData equation_number
    blk_labeled = DocBlock(
        block_type=BlockType.EQUATION,
        text=r"E = mc^2 \label{eq:energy}",
        formula_data=FormulaData(raw=r"$$E = mc^2 \label{eq:energy}$$", latex=r"E = mc^2 \label{eq:energy}", equation_number="(1)"),
    )
    xml_1 = _equation_block_xml(blk_labeled, theme)
    root_1 = ET.fromstring(f'<root xmlns:w="{W_NS}" xmlns:m="{OMML_NS}">{xml_1}</root>')
    tbl = root_1.find(f"{{{W_NS}}}tbl")
    assert tbl is not None

    # All 6 border definitions must be val="none"
    borders = tbl.find(f".//{{{W_NS}}}tblBorders")
    assert borders is not None
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        b_el = borders.find(f"{{{W_NS}}}{side}")
        assert b_el is not None and b_el.attrib.get(f"{{{W_NS}}}val") == "none"

    # Exactly 1 row and 3 cells with 10% / 80% / 10% widths (500 / 4000 / 500 pct)
    rows = tbl.findall(f"{{{W_NS}}}tr")
    assert len(rows) == 1
    cells = rows[0].findall(f"{{{W_NS}}}tc")
    assert len(cells) == 3
    widths = [c.find(f".//{{{W_NS}}}tcW").attrib.get(f"{{{W_NS}}}w") for c in cells]  # type: ignore[union-attr]
    assert widths == ["500", "4000", "500"]

    # Cell 1 spacer empty, Cell 2 centered oMathPara without literal "label", Cell 3 right-aligned bookmark + (1)
    assert cells[0].find(f".//{{{OMML_NS}}}oMathPara") is None
    assert cells[1].find(f".//{{{OMML_NS}}}oMathPara") is not None
    assert "eq:energy" not in "".join(cells[1].itertext())
    bm_start = cells[2].find(f".//{{{W_NS}}}bookmarkStart")
    bm_end = cells[2].find(f".//{{{W_NS}}}bookmarkEnd")
    assert bm_start is not None and bm_end is not None
    assert bm_start.attrib.get(f"{{{W_NS}}}name") == "eq_energy"
    assert bm_start.attrib.get(f"{{{W_NS}}}id") == bm_end.attrib.get(f"{{{W_NS}}}id")
    assert "(1)" in "".join(cells[2].itertext())
    jc_right = cells[2].find(f".//{{{W_NS}}}jc")
    assert jc_right is not None and jc_right.attrib.get(f"{{{W_NS}}}val") == "right"

    # 2. Duck-typed block.meta.get("equation_number") support
    meta_blk = SimpleNamespace(
        formula_data=None,
        text=r"F = ma",
        metadata={},
        meta={"equation_number": "(2)", "equation_label": "eq:newton"},
    )
    xml_2 = _equation_block_xml(meta_blk, theme)  # type: ignore[arg-type]
    root_2 = ET.fromstring(f'<root xmlns:w="{W_NS}" xmlns:m="{OMML_NS}">{xml_2}</root>')
    bm2 = root_2.find(f".//{{{W_NS}}}bookmarkStart")
    assert bm2 is not None and bm2.attrib.get(f"{{{W_NS}}}name") == "eq_newton"
    assert "(2)" in "".join(root_2.itertext())

    # 3. Helper functions
    cleaned, lbl = extract_equation_label(r"E = mc^2 \label{eq:energy}")
    assert cleaned == "E = mc^2" and lbl == "eq:energy"
    assert sanitize_bookmark_name("eq:energy-1") == "eq_energy_1"
    assert sanitize_bookmark_name("123") == "eq_123"


def test_resolve_equation_xrefs_and_nfc_safety(tmp_path: Path) -> None:
    doc = CanonicalDocument(
        metadata=DocumentMetadata(title="Relativity & Water H₂O", language="vi"),
        blocks=[
            DocBlock(
                block_type=BlockType.EQUATION,
                text=r"E = mc^2 \label{eq:energy}",
                formula_data=FormulaData(raw=r"$$E = mc^2 \label{eq:energy}$$", latex=r"E = mc^2 \label{eq:energy}"),
            ),
            DocBlock(
                block_type=BlockType.EQUATION,
                text=r"\nabla \cdot \vec{E} = \frac{\rho}{\varepsilon_0} \label{eq:gauss}",
                formula_data=FormulaData(
                    raw=r"$$\nabla \cdot \vec{E} = \frac{\rho}{\varepsilon_0} \label{eq:gauss}$$",
                    latex=r"\nabla \cdot \vec{E} = \frac{\rho}{\varepsilon_0} \label{eq:gauss}",
                ),
            ),
            DocBlock(
                block_type=BlockType.PARAGRAPH,
                text=r"Từ \eqref{eq:energy} và Phương trình \ref{eq:gauss}, nước H₂O ở 25 °C có x² và 9.8 m·s⁻²; giữ nguyên \eqref{eq:unknown}.",
                runs=[
                    InlineRun(text=r"Từ \eqref{eq:energy} và Phương trình \ref{eq:gauss}, nước H₂O ở 25 °C có x² và 9.8 m·s⁻²; "),
                    InlineRun(text=r"\eqref{eq:energy}", code=True),
                    InlineRun(text=r" và \eqref{eq:unknown}."),
                ],
            ),
            DocBlock(
                block_type=BlockType.TABLE,
                table_data=TableData(
                    table_id="t1",
                    caption=r"Tóm tắt từ \eqref{eq:energy}",
                    rows=[["Eq", "Ref"], ["Energy", r"\eqref{eq:energy}"]],
                ),
            ),
        ],
        footnotes=[FootnoteItem(footnote_id="1", text=r"Xem thêm \eqref{eq:gauss} tại 25 °C.")],
    )

    label_map = resolve_equation_xrefs(doc)
    assert label_map == {"eq:energy": "(1)", "eq:gauss": "(2)"}
    assert doc.blocks[0].formula_data is not None and doc.blocks[0].formula_data.equation_number == "(1)"
    assert doc.blocks[1].formula_data is not None and doc.blocks[1].formula_data.equation_number == "(2)"
    assert doc.blocks[0].metadata["equation_label"] == "eq:energy"
    assert doc.blocks[1].metadata["equation_label"] == "eq:gauss"

    para = doc.blocks[2]
    assert "(1)" in para.text and "Phương trình 2" in para.text
    assert r"\eqref{eq:unknown}" in para.text
    assert para.runs[0].text.startswith("Từ (1) và Phương trình 2")
    assert para.runs[1].text == r"\eqref{eq:energy}"  # code run preserved verbatim
    assert r"\eqref{eq:unknown}" in para.runs[2].text
    for sym in ("H₂O", "25 °C", "x²", "9.8 m·s⁻²"):
        assert sym in para.text
    assert para.text == unicodedata.normalize("NFC", para.text)

    assert doc.blocks[3].table_data is not None
    assert "(1)" in doc.blocks[3].table_data.caption
    assert doc.blocks[3].table_data.rows[1][1] == "(1)"
    assert "(2)" in doc.footnotes[0].text and "25 °C" in doc.footnotes[0].text

    # Also test resolve_equation_xrefs_in_blocks directly
    standalone = [
        DocBlock(block_type=BlockType.EQUATION, text=r"a^2 + b^2 = c^2 \label{eq:pyth}"),
        DocBlock(block_type=BlockType.PARAGRAPH, text=r"See \eqref{eq:pyth}."),
    ]
    bmap = resolve_equation_xrefs_in_blocks(standalone)
    assert bmap == {"eq:pyth": "(1)"}
    assert standalone[1].text == "See (1)."

    # End-to-end build_docx preserves both 1x3 bookmark tables
    out_docx = build_docx(doc, tmp_path / "xrefs.docx", include_cover=False, include_toc=False)
    assert verify_docx(out_docx)["ok"] is True
    with zipfile.ZipFile(out_docx, "r") as zf:
        doc_xml = zf.read("word/document.xml").decode("utf-8")
    assert 'w:name="eq_energy"' in doc_xml
    assert 'w:name="eq_gauss"' in doc_xml
    assert "Từ (1) và Phương trình 2" in doc_xml


def test_check_si_dimensions_hygiene_mismatches_and_zero_false_positives() -> None:
    # 1. Valid scientific text MUST produce 0 findings (NFC-safe, zero false positives)
    valid_text = (
        "Mẫu H2O và CO2 trong mô hình 3D và 2D (biến x2) đo ở 25 °C, góc 45° 30' 15\", "
        "hiệu suất 98%, chi phí $50, từ thập niên 1990s. "
        "Các đại lượng chuẩn: 10 kg, 5 km, 9.8 m·s⁻², 1.5 μm, 50 Ω, 2 Å, 120 kJ/mol, 300 K, "
        "50 Hz, 100 MHz, 2.4 GHz. Phương trình đúng thứ nguyên: "
        "5 kg * 2 m/s^2 = 10 N; 100 m / 10 s = 10 m/s; 1000 m = 1 km; 10 m/s + 5 km/h."
    )
    assert check_si_dimensions(valid_text) == []
    assert valid_text == unicodedata.normalize("NFC", valid_text)

    # 2. Non-standard SI prefixes/casing & deprecated abbreviations
    bad_units = "Khối lượng 10 Kg, khoảng cách 5 Km, thời gian 30 sec, mẫu 100 gms, thể tích 5 cc, tần số 50 KHz."
    findings_u = check_si_dimensions(bad_units)
    codes_u = [f["code"] for f in findings_u]
    assert codes_u.count("nonstandard_si_unit") == 6
    suggestions = {f["match"]: f["suggestion"] for f in findings_u}
    assert suggestions["10 Kg"] == "10 kg"
    assert suggestions["5 Km"] == "5 km"
    assert suggestions["30 sec"] == "30 s"
    assert suggestions["100 gms"] == "100 g"
    assert suggestions["5 cc"] == "5 cm³"
    assert suggestions["50 KHz"] == "50 kHz"
    for f in findings_u:
        assert {"code", "severity", "match", "span", "suggestion", "message"} <= set(f)

    # 3. Ambiguous mHz prefix warning
    mhz_findings = check_si_dimensions("Tín hiệu dao động ở 100 mHz.")
    assert any(f["code"] == "ambiguous_si_prefix" and f["severity"] == "warning" for f in mhz_findings)

    # 4. Missing space between numeric value and unit
    space_findings = check_si_dimensions("Vật 10kg di chuyển 25m/s ở 50Hz; bỏ qua 45°, 30', 15\", 50%, $10, H2O, CO2, 3D, 2D, x2.")
    space_map = {f["match"]: f["suggestion"] for f in space_findings if f["code"] == "missing_unit_space"}
    assert space_map == {"10kg": "10 kg", "25m/s": "25 m/s", "50Hz": "50 Hz"}

    # 5. Dimensional mismatches (addition & lhs = rhs equations)
    dim_findings = check_si_dimensions("Sai 1: 5 kg + 3 m. Sai 2: 10 m = 5 s. Sai 3: 5 kg * 2 m/s^2 = 10 J.")
    dim_errors = [f for f in dim_findings if f["code"] == "dimensional_mismatch"]
    assert len(dim_errors) == 3
    assert all(f["severity"] == "error" for f in dim_errors)
    matched_exprs = {f["match"] for f in dim_errors}
    assert "5 kg + 3 m" in matched_exprs
    assert "10 m = 5 s" in matched_exprs
    assert "5 kg * 2 m/s^2 = 10 J" in matched_exprs
