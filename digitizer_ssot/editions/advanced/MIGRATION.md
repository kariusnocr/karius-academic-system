# Migration Guide — KAS Digitizer Studio Advanced (`v1.0.0` Genesis)

- **`Advanced` (`23 skills`, default):** Modular academic & multimodal digitization skill ecosystem with Canonical IR `1.0.0` (100% backward compatible with legacy `2.3.0`/`2.2.0`), bidirectional OMML/LaTeX/MathML scientific formulas, structure-preserving multilingual IR translation, APA 7th/Mermaid/SVG academic visuals, SSRF-safe web archive ingest, progressive skill loading, adaptive obstacle diagnostics, IPLCP living code preservation, and 5 core security invariants.
- **`Compact` (`8 skills`):** Streamlined single-pack distribution for platforms with strict file-count limits (Gemini Gems, ChatGPT Custom GPTs).

## Verifying `1.0.0` Genesis
1. Compile and verify all 4 distributions with `python3 digitizer_ssot/compiler/kas_dist_compiler.py --verify`.
2. Verify package structure with `python3 digitizer_ssot/tests/validate_package.py`.
3. Connect directly to AI platforms via `python3 python_mcp_hub/connect.py install --platform antigravity|codex|claude-code|cursor|gemini-cli|all`.
