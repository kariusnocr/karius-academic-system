# ADR-005: Dual-Track Licensing & Digitizer SSOT `v1.0.0` (`KAS v1.0.0`)

- **Status:** Accepted
- **Date:** 2026-12-29
- **Version:** `1.0.0` (Genesis)
- **Related:** [`LICENSE`](../../LICENSE), [`digitizer_ssot/LICENSE`](../../digitizer_ssot/LICENSE), [`THIRD_PARTY_NOTICES.md`](../../THIRD_PARTY_NOTICES.md), `ADR-001`, `ADR-004`

---

## 1. Context

Karius Academic System combines a proprietary core platform (Python knowledge engine, MCP server, plugins, automation scripts, and official website) with an open, portable prompt/skill specification and Canonical Intermediate Representation (`digitizer_ssot/`) designed to be compiled and shared across AI platforms (Antigravity, Codex, Claude Projects, Cursor, Gemini Gems, ChatGPT, Windsurf). Mixing licenses carelessly or introducing strong copyleft packages (AGPL/GPL) creates legal ambiguity and distribution barriers.

## 2. Decision

1. **Strict Dual-Track Licensing:**
   - **Track 1 — Proprietary (All Rights Reserved, root [`LICENSE`](../../LICENSE)):** Applies to `src/`, `python_mcp_hub/`, `plugins/`, `scripts/`, and `website/`.
   - **Track 2 — Open Apache-2.0 ([`digitizer_ssot/LICENSE`](../../digitizer_ssot/LICENSE) and `digitizer_ssot/LICENSE-NOTICE.md`):** Applies to the entire `digitizer_ssot/` subtree, including all Compact and Advanced digitization skills, Canonical IR `1.0.0` schemas, platform adapters, and the 4-channel prompt compiler (`digitizer_ssot/compiler/kas_dist_compiler.py`).
2. **Standalone Stdlib Digitizer SSOT `v1.0.0` (Canonical IR `1.0.0`):**
   - `digitizer_ssot/` remains 100% Python standard library with zero runtime imports from Track 1 (`src/`), guaranteeing clean legal and technical portability.
   - Synchronized at `digitizer_ssot/VERSION = 1.0.0` and Canonical IR `1.0.0`, covering scientific formulas OMML/MathML/LaTeX, multilingual IR translation, and academic visuals (with legacy non-core media skills removed).
   - Verified automatically on every commit via `python3 digitizer_ssot/compiler/kas_dist_compiler.py --verify` and `PYTHONPATH=src python3 benchmarks/kas_vn_docbench/run_benchmark.py`.
3. **Zero-AGPL/GPL Dependency Policy & Automated SBOM:**
   - Mandatory and optional dependencies in `pyproject.toml` must use permissive licenses (MIT, Apache-2.0, BSD, PSF, MPL-2.0/LGPL where dynamically isolated).
   - Strong copyleft packages — explicitly including `pymupdf` (AGPL-3.0), `surya` (GPL-3.0), and `texify` (GPL-3.0) — are strictly forbidden. PDF rendering uses `pypdfium2` (Apache-2.0/BSD-3), formula conversion uses `latex2mathml` / `mathml2omml` (MIT) and `sympy` (BSD-3), and next-gen OCR uses `docling` / `markitdown` / `rapid-latex-ocr` (MIT).
   - `scripts/generate_sbom.py --verify-only` generates a CycloneDX 1.5 JSON SBOM and fails CI if any forbidden copyleft license or unrecorded third-party notice appears.

## 3. Consequences

- **Positive:** Clear legal separation allowing users and AI platforms to adopt and redistribute `digitizer_ssot/` freely under Apache-2.0 while protecting the core KAS platform under Track 1; transparent supply chain via CycloneDX 1.5 SBOM and `THIRD_PARTY_NOTICES.md`.
- **Constraints:** Contributors must never import Track 1 modules inside `digitizer_ssot/` or add copyleft dependencies to `pyproject.toml` or `plugins/*/pyproject.toml`.
