"""Unit tests for Phase 2: Scientific Formulas (OMML/LaTeX/MathML/Chemistry/NFC), Cleaner & Multilingual IR Translator."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from karius_academic_system.studio.core.engines import detect_all_engines
from karius_academic_system.studio.core.faithful_cleaner import AdaptiveDomainLexicon, clean_text_dual_track
from karius_academic_system.studio.core.formulas import (
    MATHML_NS,
    OMML_NS,
    build_formula_search_tokens,
    detect_formula_domain,
    extract_formulas_from_text,
    extract_si_units,
    latex_to_mathml,
    latex_to_omml,
    latex_to_unicode_pretty,
    mask_formulas,
    normalize_scientific_text,
    omml_xml_to_latex,
    restore_formulas,
    validate_formula,
)
from karius_academic_system.studio.core.ir import (
    BlockType,
    CanonicalDocument,
    DocBlock,
    DocumentMetadata,
    FootnoteItem,
    FormulaData,
    TableData,
    canonical_document_to_ir_v22,
    ir_v22_to_canonical_document,
    parse_inline_markdown,
)
from karius_academic_system.studio.core.translator import (
    AcademicGlossary,
    ArgosBackend,
    HostAIBackend,
    OllamaBackend,
    OpenAICompatBackend,
    apply_translated_packet,
    build_host_ai_packet,
    create_translation_backend,
    lock_translatable_text,
    translate_document,
    unlock_translatable_text,
)


def test_ir_formula_data_inline_markdown_and_backward_compat() -> None:
    text = (
        r"Định luật **Einstein** $E = mc^2$, hóa học \ce{SO4^{2-}}, "
        r"inline \(\alpha + \beta\), giá $5 và $10, `code $x$`, *nghiêng*, "
        r"chú thích[^1] và [KAS](https://example.org)."
    )
    runs = parse_inline_markdown(text)
    math_runs = [r for r in runs if r.math_kind]
    assert len(math_runs) == 3
    assert math_runs[0].latex == "E = mc^2" and math_runs[0].math_kind == "inline_math"
    assert math_runs[1].latex == r"\ce{SO4^{2-}}" and math_runs[1].math_kind == "chemistry"
    assert math_runs[2].latex == r"\alpha + \beta" and math_runs[2].math_kind == "inline_math"
    assert any(r.code and r.text == "code $x$" for r in runs)
    assert any(r.bold and r.text == "Einstein" for r in runs)
    assert any(r.italic and r.text == "nghiêng" for r in runs)
    assert any(r.footnote_ref == "1" for r in runs)
    assert any(r.hyperlink == "https://example.org" for r in runs)
    # Currency "$5 và $10" must not be misclassified as inline math.
    assert "$5 và $10" in "".join(r.text for r in runs)

    # Backward compatibility: legacy dict without formula_data / latex / math_kind still deserializes.
    legacy_blk = DocBlock.from_dict({"block_type": "paragraph", "text": "Hello", "runs": [{"text": "Hello", "bold": True}]})
    assert legacy_blk.formula_data is None
    assert legacy_blk.runs[0].latex == "" and legacy_blk.runs[0].math_kind == ""

    # FormulaData round-trip via CanonicalDocument dict + IR v2.2 adapter.
    md = "# Physics\n\n$$\n\\frac{1}{2} m v^2\n$$\n\n\\[\n\\ce{2H2 + O2 -> 2H2O}\n\\]\n"
    doc = CanonicalDocument.from_markdown(md)
    eq_blocks = [b for b in doc.blocks if b.block_type == BlockType.EQUATION]
    assert len(eq_blocks) == 2
    assert eq_blocks[0].formula_data is not None and r"\frac{1}{2}" in eq_blocks[0].formula_data.latex
    assert eq_blocks[1].formula_data is not None and eq_blocks[1].formula_data.domain == "chemistry"

    restored = CanonicalDocument.from_dict(doc.to_dict())
    assert restored.blocks[1].formula_data is not None
    assert restored.blocks[1].formula_data.latex == eq_blocks[0].formula_data.latex

    ir22 = canonical_document_to_ir_v22(doc)
    roundtrip_v22 = ir_v22_to_canonical_document(ir22)
    assert roundtrip_v22.blocks[1].formula_data is not None
    assert roundtrip_v22.blocks[1].formula_data.latex == eq_blocks[0].formula_data.latex


def test_omml_xml_to_latex_comprehensive() -> None:
    omml_fraction_and_rad = (
        f'<m:oMath xmlns:m="{OMML_NS}">'
        "<m:f>"
        "<m:num><m:r><m:t>-b±</m:t></m:r><m:rad><m:deg/><m:e>"
        "<m:sSup><m:e><m:r><m:t>b</m:t></m:r></m:e><m:sup><m:r><m:t>2</m:t></m:r></m:sup></m:sSup>"
        "<m:r><m:t>-4ac</m:t></m:r></m:e></m:rad></m:num>"
        "<m:den><m:r><m:t>2a</m:t></m:r></m:den>"
        "</m:f></m:oMath>"
    )
    ltx = omml_xml_to_latex(omml_fraction_and_rad)
    assert r"\frac{" in ltx and r"\pm" in ltx and r"\sqrt{b^2-4ac}" in ltx and "{2a}" in ltx

    # Bare fragment without xmlns declaration (n-ary integral + accent + matrix + delimiters + func).
    bare_nary = (
        "<m:oMath>"
        '<m:nary><m:naryPr><m:chr m:val="∫"/></m:naryPr>'
        "<m:sub><m:r><m:t>0</m:t></m:r></m:sub>"
        "<m:sup><m:r><m:t>∞</m:t></m:r></m:sup>"
        "<m:e><m:func><m:fName><m:r><m:t>sin</m:t></m:r></m:fName><m:e><m:r><m:t>α</m:t></m:r></m:e></m:func></m:e>"
        "</m:nary></m:oMath>"
    )
    ltx_nary = omml_xml_to_latex(bare_nary)
    assert r"\int_0^{\infty}" in ltx_nary and r"\sin" in ltx_nary and r"\alpha" in ltx_nary

    bare_mat_acc = (
        "<m:oMath>"
        '<m:acc><m:accPr><m:chr m:val="\u20d7"/></m:accPr><m:e><m:r><m:t>F</m:t></m:r></m:e></m:acc>'
        "<m:r><m:t>=</m:t></m:r>"
        '<m:d><m:dPr><m:begChr m:val="["/><m:endChr m:val="]"/></m:dPr>'
        "<m:e><m:m>"
        "<m:mr><m:e><m:r><m:t>a</m:t></m:r></m:e><m:e><m:r><m:t>b</m:t></m:r></m:e></m:mr>"
        "<m:mr><m:e><m:r><m:t>c</m:t></m:r></m:e><m:e><m:r><m:t>d</m:t></m:r></m:e></m:mr>"
        "</m:m></m:e></m:d></m:oMath>"
    )
    ltx_ma = omml_xml_to_latex(bare_mat_acc)
    assert r"\vec{F}" in ltx_ma and r"\begin{matrix}" in ltx_ma and r"a & b \\ c & d" in ltx_ma


def test_latex_to_omml_and_mathml_xml_validity_and_roundtrip() -> None:
    exprs = [
        r"\frac{\sqrt{a^2 + b^2}}{2c}",
        r"\int_0^{\infty} e^{-x^2} dx",
        r"\sum_{i=1}^{n} x_i^2",
        r"\vec{F} = m\vec{a}",
        r"\ce{SO4^{2-}}",
    ]
    for expr in exprs:
        omml_inline = latex_to_omml(expr, display=False)
        root_i = ET.fromstring(omml_inline)
        assert root_i.tag == f"{{{OMML_NS}}}oMath"

        omml_disp = latex_to_omml(expr, display=True)
        root_d = ET.fromstring(omml_disp)
        assert root_d.tag == f"{{{OMML_NS}}}oMathPara"

        mathml = latex_to_mathml(expr)
        root_m = ET.fromstring(mathml)
        assert root_m.tag == f"{{{MATHML_NS}}}math"

    # Round-trip LaTeX -> OMML -> LaTeX preserves key structure.
    rt = omml_xml_to_latex(latex_to_omml(r"\frac{\alpha + \beta}{\sqrt{x^2 + 1}}"))
    assert r"\frac{" in rt and r"\alpha" in rt and r"\beta" in rt and r"\sqrt{" in rt


def test_chemistry_unicode_pretty_si_units_and_nfc_safety() -> None:
    assert latex_to_unicode_pretty(r"\ce{H2O}") == "H₂O"
    assert latex_to_unicode_pretty(r"\ce{SO4^2-}") == "SO₄²⁻"
    assert latex_to_unicode_pretty(r"\ce{SO4^{2-}}") == "SO₄²⁻"
    assert latex_to_unicode_pretty(r"\ce{2H2 + O2 -> 2H2O}") == "2H₂ + O₂ → 2H₂O"
    assert latex_to_unicode_pretty(r"\ce{A <=> B}") == "A ⇌ B"
    assert "α" in latex_to_unicode_pretty(r"\alpha \le \beta \pm \hbar \nabla")
    assert "ℏ" in latex_to_unicode_pretty(r"\hbar")
    assert "∇" in latex_to_unicode_pretty(r"\nabla")

    # Strict NFC preservation: NEVER degrade H₂O, x², ℝ, ℏ, Ω, μm, Å, °C, m·s⁻² via NFKC!
    sci_sample = "Nước H₂O có x² ∈ ℝ, hằng số ℏ, trở kháng 50 Ω, bước sóng 1.5 μm, 2 Å, nhiệt độ 25 °C, gia tốc 9.8 m·s⁻²\u200b và 10 +/- 0.5."
    norm = normalize_scientific_text(sci_sample)
    for must_keep in ("H₂O", "x²", "ℝ", "ℏ", "Ω", "μm", "Å", "°C", "m·s⁻²"):
        assert must_keep in norm
    assert "\u200b" not in norm
    assert "10 ± 0.5" in norm

    units = extract_si_units("Mẫu đo 9.8 m·s⁻² ở 25 °C, 1.5 μm, 50 Ω, 2 Å và 120 kJ/mol, tốc độ 300 m/s.")
    for expected_u in ("m·s⁻²", "°C", "μm", "Ω", "Å", "kJ/mol", "m/s"):
        assert expected_u in units

    assert detect_formula_domain(r"\ce{H2O}") == "chemistry"
    assert detect_formula_domain(r"E = mc^2") == "physics"
    assert detect_formula_domain(r"\int_0^1 x^2 dx") == "math"

    extracted = extract_formulas_from_text(r"Năng lượng $E = mc^2$ và nước \ce{H2O} với $$\frac{\alpha}{\beta}$$.")
    assert len(extracted) == 3
    tokens = build_formula_search_tokens(r"Công thức $\hbar \omega = \Delta E$ và \ce{H2O} tại 25 °C.")
    assert "hbar" in tokens and "ℏ" in tokens and "H₂O" in tokens and "°C" in tokens


def test_formula_qa_validation() -> None:
    ok = validate_formula(r"\frac{a + b}{\sqrt{c^2 + d^2}} + \left(x_1\right)")
    assert ok.valid is True and ok.status == "verified" and ok.issues == []

    bad_brace = validate_formula(r"\frac{a + b}{c")
    assert bad_brace.valid is False and "unclosed_brace" in bad_brace.issues

    bad_den = validate_formula(r"\frac{x + 1}{   }")
    assert bad_den.valid is False and "empty_denominator" in bad_den.issues

    bad_env = validate_formula(r"\begin{pmatrix} a & b \end{bmatrix}")
    assert bad_env.valid is False and any("mismatched_end_env" in i for i in bad_env.issues)

    bad_lr = validate_formula(r"\left( x + 1 )")
    assert bad_lr.valid is False and any("unbalanced_left_right" in i for i in bad_lr.issues)


def test_faithful_cleaner_preserves_inline_and_display_formulas() -> None:
    lex = AdaptiveDomainLexicon(domains=("general_academic_vi", "stem_math_vi"))
    raw = (
        "Phương trinh số hoá ...... của tích phan : "
        r"$f(x) = \frac{1}{2} x^2 , \text{hoá}$ và \ce{SO4^{2-}} cùng "
        r"$$\int_0^\infty e^{-x} dx = 1 , ......$$ kết thúc ."
    )
    cleaned, _ = clean_text_dual_track(raw, lexicon=lex)
    # Surrounding prose cleaned:
    assert "số hóa..." in cleaned
    assert "tích phân:" in cleaned
    assert cleaned.endswith("kết thúc.")
    # Inline & display formulas untouched:
    assert r"$f(x) = \frac{1}{2} x^2 , \text{hoá}$" in cleaned
    assert r"\ce{SO4^{2-}}" in cleaned
    assert r"$$\int_0^\infty e^{-x} dx = 1 , ......$$" in cleaned

    # Collision-free mask/restore check when text already contains a placeholder pattern.
    tricky = "Ref <<KAS_FORMULA_0001>> and $x^2 + 1$."
    masked, fmap = mask_formulas(tricky)
    assert "<<KAS_FORMULA_0002>>" in masked
    assert restore_formulas(masked, fmap) == tricky


def test_translator_host_ai_glossary_modes_qa_and_egress_guard(tmp_path: Path) -> None:
    # 1. AcademicGlossary save/load + longest-match enforcement.
    gloss = AcademicGlossary(
        terms={
            "machine learning": "học máy",
            "learning": "học tập",
            "quantum mechanics": "cơ học lượng tử",
        },
        source_lang="en",
        target_lang="vi",
        domain="stem",
    )
    g_path = gloss.save(tmp_path / "glossary.json")
    loaded = AcademicGlossary.load(g_path)
    matched = loaded.matched_terms("We apply machine learning to quantum mechanics.")
    assert "machine learning" in matched and "learning" not in matched
    assert matched["quantum mechanics"] == "cơ học lượng tử"

    enforced, applied = loaded.enforce(
        "We apply machine learning to quantum mechanics.",
        "Chúng tôi áp dụng machine learning cho cơ học lượng tử.",
    )
    assert "học máy" in enforced and len(applied) == 1
    assert loaded.compliance_rate("We apply machine learning to quantum mechanics.", enforced) == 1.0

    # 2. Structure locking preserves formulas, wikilinks, citations, URLs, timestamps, and inline code.
    sample = "See [[Quantum Notes]] [@einstein1905] [1] at [00:12:34] `code()` $E=mc^2$ https://example.org"
    locked, fmap, lmap = lock_translatable_text(sample)
    assert "$E=mc^2$" not in locked and "[[Quantum Notes]]" not in locked and "https://example.org" not in locked
    restored, mf, ml = unlock_translatable_text(locked, fmap, lmap)
    assert restored == sample and not mf and not ml

    # 3. Full Host-AI packet round-trip + 3 output modes + TranslationQA.
    doc = CanonicalDocument(
        doc_id="doc_phys",
        metadata=DocumentMetadata(title="Quantum Mechanics Intro", language="en"),
        blocks=[
            DocBlock(block_type=BlockType.HEADING_1, text="Quantum Mechanics"),
            DocBlock(
                block_type=BlockType.PARAGRAPH,
                text="In quantum mechanics, energy $E = \\hbar \\omega$ links [[Planck]] [@planck1900] at [00:05:10].",
                runs=parse_inline_markdown("In quantum mechanics, energy $E = \\hbar \\omega$ links [[Planck]] [@planck1900] at [00:05:10]."),
            ),
            DocBlock(block_type=BlockType.EQUATION, text=r"i\hbar \frac{\partial \psi}{\partial t} = \hat{H}\psi", formula_data=FormulaData(raw=r"$$i\hbar \frac{\partial \psi}{\partial t} = \hat{H}\psi$$", latex=r"i\hbar \frac{\partial \psi}{\partial t} = \hat{H}\psi", domain="physics")),
            DocBlock(block_type=BlockType.CODE, language="python", text="def energy(f): return h * f"),
            DocBlock(block_type=BlockType.TABLE, table_data=TableData(table_id="t1", caption="Constants", rows=[["Symbol", "Value"], ["h", "6.626e-34"]])),
        ],
        footnotes=[FootnoteItem(footnote_id="1", text="Original quantum mechanics reference.")],
    )
    packet = build_host_ai_packet(doc, source_lang="en", target_lang="vi", glossary=loaded)
    # CODE and EQUATION blocks must never appear in translatable packet items.
    item_ids = {it["block_id"] for it in packet["items"]}
    assert "blk-2" not in item_ids and "blk-3" not in item_ids
    assert "blk-4:r0c0" in item_ids and "fn:1" in item_ids

    # Simulate Host-AI filling translations while keeping placeholder tokens intact.
    for it in packet["items"]:
        lt = it["locked_text"]
        it["translated_text"] = (
            lt.replace("Quantum Mechanics Intro", "Nhập môn cơ học lượng tử")
            .replace("Quantum Mechanics", "Cơ học lượng tử")
            .replace("In quantum mechanics, energy", "Trong cơ học lượng tử, năng lượng")
            .replace("links", "liên kết")
            .replace("at", "tại")
            .replace("Constants", "Hằng số")
            .replace("Symbol", "Ký hiệu")
            .replace("Value", "Giá trị")
            .replace("Original quantum mechanics reference.", "Tài liệu tham khảo cơ học lượng tử gốc.")
        )

    out_only, qa_only = apply_translated_packet(doc, packet, mode="translated_only", glossary=loaded)
    assert qa_only.passed is True
    assert qa_only.formula_lock_intact is True
    assert qa_only.block_preservation_ratio == 1.0
    assert qa_only.glossary_compliance_rate == 1.0
    assert "$E = \\hbar \\omega$" in out_only.blocks[1].plain_text()
    assert "[[Planck]]" in out_only.blocks[1].plain_text()
    assert "[@planck1900]" in out_only.blocks[1].plain_text()
    assert "[00:05:10]" in out_only.blocks[1].plain_text()
    assert out_only.blocks[2].block_type == BlockType.EQUATION
    assert out_only.blocks[3].text == "def energy(f): return h * f"
    assert out_only.blocks[4].table_data is not None and out_only.blocks[4].table_data.rows[0] == ["Ký hiệu", "Giá trị"]
    assert out_only.footnotes[0].footnote_id == "1" and "cơ học lượng tử" in out_only.footnotes[0].text

    out_inter, qa_inter = apply_translated_packet(doc, packet, mode="bilingual_interlinear", glossary=loaded)
    assert qa_inter.passed is True
    roles = [b.metadata.get("bilingual_role") for b in out_inter.blocks if "bilingual_role" in b.metadata]
    assert roles.count("source") == 3 and roles.count("translation") == 3
    # Equation and code appear once verbatim in interlinear mode.
    assert sum(1 for b in out_inter.blocks if b.block_type == BlockType.EQUATION) == 1
    assert sum(1 for b in out_inter.blocks if b.block_type == BlockType.CODE) == 1

    out_sbs, qa_sbs = apply_translated_packet(doc, packet, mode="bilingual_side_by_side", glossary=loaded)
    assert qa_sbs.passed is True
    assert out_sbs.blocks[0].block_type == BlockType.HEADING_1 and "|" in out_sbs.blocks[0].text
    sbs_tables = [b for b in out_sbs.blocks if b.metadata.get("bilingual_layout") == "side_by_side"]
    assert len(sbs_tables) == 1 and sbs_tables[0].table_data is not None
    assert sbs_tables[0].table_data.rows[0] == ["Original (en)", "Translation (vi)"]

    # QA detects broken formula lock token & untranslated block.
    broken_packet = build_host_ai_packet(doc, source_lang="en", target_lang="vi", glossary=loaded)
    for it in broken_packet["items"]:
        it["translated_text"] = "Bản dịch bị mất công thức" if it["block_id"] == "blk-1" else ""
    _, qa_bad = apply_translated_packet(doc, broken_packet, mode="translated_only", glossary=loaded)
    assert qa_bad.passed is False
    assert qa_bad.formula_lock_intact is False
    assert len(qa_bad.untranslated_blocks) >= 1

    # Synchronous translate_document via HostAIBackend callback.
    cb_backend = HostAIBackend(callback=lambda txt, _s, _t, _g: f"[VI] {txt}")
    out_cb, qa_cb = translate_document(doc, source_lang="en", target_lang="vi", backend=cb_backend, glossary=loaded)
    assert qa_cb.passed is True and out_cb.blocks[0].text.startswith("[VI] ")

    # 4. Security & graceful offline guards on pluggable backends.
    cloud = OpenAICompatBackend(api_key="sk-test-1234567890-fake", allow_cloud_egress=False)
    with pytest.raises(PermissionError):
        cloud.translate_text("Hello", source_lang="en", target_lang="vi")

    with pytest.raises(PermissionError):
        OllamaBackend(host="https://evil.example.com:11434")

    offline_ollama = OllamaBackend(host="http://127.0.0.1:1", timeout_sec=0.2)
    with pytest.raises(ConnectionError):
        offline_ollama.translate_text("Hello", source_lang="en", target_lang="vi")

    assert create_translation_backend("argos").name == "argos"
    if not detect_all_engines()["python_modules"]["argostranslate"]:
        with pytest.raises(RuntimeError):
            ArgosBackend().translate_text("Hello", source_lang="en", target_lang="vi")


def test_engines_probe_includes_phase2_scientific_capabilities() -> None:
    report = detect_all_engines()
    mods = report["python_modules"]
    for key in ("latex2mathml", "mathml2omml", "sympy", "rapid_latex_ocr", "docling", "argostranslate"):
        assert key in mods and isinstance(mods[key], bool)
    assert report["recommended"]["formula_omml"] in {"mathml2omml", "pure_ooxml_omml"}
    assert report["recommended"]["translator"] in {"argos", "ollama", "host_ai"}
