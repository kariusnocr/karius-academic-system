# Migration Guide — KAS Digitizer Studio Advanced (`v2.0.0`)

- **`Advanced` (`23 skills`, default):** Modular academic & multimodal digitization skill ecosystem with Canonical IR `2.0.0` (100% additive & backward compatible with `1.2.0`/`1.1.0`/`1.0.0`/`2.3.0`/`2.2.0`), Read-Only MCP Apps Sidecars (`mcp_apps_sidecars`), clean SQLite `schema_v2_meta`, `plugin_api_v22_hooks`, HippoRAG 2 `extracted_triples`, FAIR Data `ro_crate_manifest`, `merkle_hlc_meta` sync provenance, OMML v2 `<m:eqArr>` + 1x3 equation numbering, 16+ canonical outputs & QA verifiers, JATS/TEI ingest, Slide-to-Transcript alignment, Dual-Subtitles, Translation Memory, Web W2 archival snapshots, progressive skill loading, adaptive obstacle diagnostics, IPLCP living code preservation, and 5 core security invariants.
- **`Compact` (`8 skills`):** Streamlined single-pack distribution for platforms with strict file-count limits (Gemini Gems, ChatGPT Custom GPTs).

## Verifying `2.0.0` (Canonical IR `2.0.0`)
1. Compile and verify all 4 distributions with `python3 digitizer_ssot/compiler/kas_dist_compiler.py --verify`.
2. Verify package structure with `python3 digitizer_ssot/tests/validate_package.py`.
3. Connect directly to AI platforms via `python3 python_mcp_hub/connect.py install --platform antigravity|codex|claude-code|cursor|gemini-cli|all`.
