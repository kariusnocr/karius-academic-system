# ADR-004: Scientific Formulas (OMML/MathML/LaTeX), Multilingual IR Translation & Academic Visuals (`KAS v1.0.0`)

- **Status:** Accepted
- **Date:** 2026-12-29
- **Version:** `1.0.0` (Genesis)
- **Related:** [`docs/architecture/KAS_ARCHITECTURE.md`](../architecture/KAS_ARCHITECTURE.md), `ADR-001`, `ADR-005`

---

## 1. Context

Standard text extraction and document cleaners routinely corrupt academic manuscripts: Word `.docx` readers silently drop `<m:oMath>` equations, global `NFKC` Unicode normalization destroys superscripts/subscripts (`m·s⁻²`, `H₂O`) and mathematical symbols (`ℏ`, `ℝ`, `Ω`), machine translation mangles LaTeX commands and `[[wikilinks]]`, and researchers lack pure-Python tooling to generate publication-grade APA 7th tables, vector diagrams, and Unicode scientific charts without proprietary XSLT stylesheets or copyleft libraries.

## 2. Decision

Pillar 2 elevates scientific fidelity, multilingual translation, and academic visual rendering into first-class pure-Python engines operating directly on **Canonical Document IR `1.0.0`**:

1. **Scientific Formulas & Special Characters (`studio/core/formulas.py` + `kas_studio_formula`):**
   - Canonical IR `1.0.0` (`studio/core/ir.py`) adds `InlineRun.latex` and `FormulaData` to represent inline and display equations losslessly.
   - **Ingestion:** `media/readers/ooxml.py` extracts Word OOXML OMML (`<m:oMath>`, `<m:oMathPara>`) to LaTeX; `studio/ingestors/web/parser.py` extracts HTML MathML, KaTeX, and MathJax; `studio/vision/ocr_backends.py` optionally integrates permissive `RapidLaTeXOCR` (MIT ONNX) and `Docling` (MIT) formula enrichment.
   - **NFC-Safe & Locking:** Global `NFKC` normalization is strictly forbidden on scientific prose. `normalize_unicode_nfc()` preserves Greek letters, mathematical/logic/set operators, SI physical units (`m·s⁻²`, `ℏ`, `Ω`, `μm`, `Å`, `°C`), chemistry (`\ce{...}`), and IPA/archaic scripts. `mask_formulas()` locks equations with deterministic placeholders before text cleaning (`faithful_cleaner.py`), translation (`translator.py`), and chunking (`ai/rag/chunker.py`).
   - **Export, QA & Dual FTS5:** `docx_builder.py` (with `docx_elements.py`) writes native editable Word OMML via permissive `latex2mathml` (MIT) + `mathml2omml` (MIT) with zero proprietary `MML2OMML.XSL`; `markup_builder.py` emits native HTML5 `<math>` MathML; `FormulaQA` optionally validates syntax/equivalence via `sympy` (BSD-3); `store/fts.py` populates `doc_chunks.formula_tokens` with both normalized LaTeX and NFC Unicode tokens.
2. **Multilingual IR-Preserving Translation (`studio/core/translator.py` + `kas_studio_translate`):**
   - Builds on the 16-script engine (`foundation/multilingual.py`) with automatic `lang:*` tagging.
   - Translates prose segments inside Canonical IR `1.0.0` while locking 100% of formulas, fenced code blocks, structured tables, citations, and `[[wikilinks]]`.
   - Enforces domain terminology via `AcademicGlossary`, supports 4 pluggable backends (`host_ai`, `ollama`, `argos` MIT, and opt-in cloud API) plus Plugin API v2.1 `register_translators()`, outputs 3 publication layouts (`translated_only`, `bilingual_interlinear`, `bilingual_side_by_side` across DOCX/PDF/HTML/MD), and runs automated `TranslationQA`.
3. **Pure-Python Academic Visuals (`studio/visuals/{tables,diagrams,charts}.py` + `kas_studio_visuals`):**
   - **Tables (`tables.py`):** 3-rule **APA 7th** academic tables (DOCX/XLSX/PDF/HTML/MD), multi-page table stitching, and cross-document literature comparison matrices.
   - **Diagrams (`diagrams.py`):** Dual **Mermaid + vector SVG** output for `flowchart`, `mindmap`, `timeline`, and `knowledge_graph` subgraphs (consumed by Pillar 3 systematization).
   - **Charts (`charts.py`):** 16-script Unicode **SVG + PNG** rendering for `bar`, `grouped_bar`, `line`, `scatter`, and `heatmap`, extensible via Plugin API v2.1 `register_visual_renderers()`.

## 3. Consequences

- **Positive:** Zero equation loss on DOCX/Web round-trips; editable native OMML equations in Microsoft Word without external proprietary files; accurate formula search by either LaTeX or Unicode; safe bilingual publication; zero AGPL/GPL dependencies.
- **Constraints:** All formula/OCR/translation extras remain optional in `pyproject.toml` (`[formula]`, `[translate]`, `[ocr-next]`) and must use permissive licenses (MIT/Apache-2.0/BSD). `KAS-VN-DocBench` includes mandatory OMML, SI, chemistry, and NFC-Safe regression gates.
