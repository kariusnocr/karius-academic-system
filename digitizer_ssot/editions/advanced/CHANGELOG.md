# Changelog — KAS Digitizer Studio Advanced (`digitizer_ssot`)

## 2.0.2 (Canonical IR 2.0.0)
- Hardened SSOT Round-2 patch release `v2.0.2` while keeping Canonical IR `2.0.0` (`digitizer-ir-v2.0.schema.json`) unchanged and 100% backward compatible.
- Verified `kas_project_bootstrap.py` v1.0.0 manifest/evolution-packet schema parity, dual IR `2.0.0`/`2.2.0` worker support, expanded Apache-2.0 stdlib isolation gate, and KAS `v2.0.2` Round-2 deep-audit security, data/RAG, builder, CLI, and website fixes.

## 2.0.1 (Canonical IR 2.0.0)
- Hardened SSOT patch release `v2.0.1` while keeping Canonical IR `2.0.0` (`digitizer-ir-v2.0.schema.json`) unchanged and 100% backward compatible.
- Synchronized deterministic 4-channel compiler (`kas_dist_compiler.py --build --verify`), Ruff-clean `validate_package.py`, and KAS `v2.0.1` deep-audit security, data-integrity, RAG, OMML, CLI, and packaging fixes.

## 2.0.0 (Canonical IR 2.0.0)
- Bumped SSOT to `v2.0.0` and Canonical IR to `2.0.0` (`digitizer-ir-v2.0.schema.json`, 100% additive & backward compatible with IR `1.2.0`, `1.1.0`, `1.0.0`, `2.3.0`, and `2.2.0`).
- Added additive IR `2.0.0` contracts for Read-Only MCP Apps Sidecars (`mcp_apps_sidecars` for `ui://kas/*` with strict CSP & WCAG 2.2 AA audit status), clean SQLite `schema_v2_meta` provenance, and `plugin_api_v22_hooks` (9 hooks including `register_mcp_apps`).
- Synchronized all 4 deterministic release compiler channels (`kas_dist_compiler.py --build --verify`) and retained all legacy IR schemas (`1.2.0`, `1.1.0`, `1.0.0`, `2.3.0`, `2.2.0`).

## 1.3.0 (Canonical IR 1.2.0)
- Bumped SSOT to `v1.3.0` and Canonical IR to `1.2.0` (`digitizer-ir-v1.2.schema.json`, 100% additive & backward compatible with IR `1.1.0`, `1.0.0`, `2.3.0`, and `2.2.0`).
- Added additive IR `1.2.0` fields for HippoRAG 2 `extracted_triples` (`head_entity`, `head_type`, `relation`, `tail_entity`, `tail_type`, `confidence`, `doc_uid`, `chunk_id`), FAIR Data `ro_crate_manifest`, and `merkle_hlc_meta` multi-device sync provenance.
- Synchronized all 4 deterministic release compiler channels (`kas_dist_compiler.py --build --verify`) and retained all legacy IR schemas (`1.1.0`, `1.0.0`, `2.3.0`, `2.2.0`).

## 1.2.0 (Canonical IR 1.1.0)
- Bumped SSOT to `v1.2.0` and Canonical IR to `1.1.0` (`digitizer-ir-v1.1.schema.json`, 100% additive & backward compatible with IR `1.0.0`, `2.3.0`, and `2.2.0`).
- Documented OMML v2 (`<m:eqArr>`, `\begin{cases}`, Dirac/tensor notation, 1x3 equation numbering & `\label`/`\eqref` cross-refs), SI dimensional consistency auditing, 16+ canonical output formats with 16/16+ QA verifiers, JATS/TEI structured XML ingest, Slide-to-Transcript alignment, Dual-Subtitles, Translation Memory, and Web W2 archival snapshots.
- Enforced bit-for-bit deterministic ZIP packaging across all 4 compiled distribution channels (`kas_dist_compiler.py --build --verify`).

## 1.0.0 (Genesis)
- Released KAS Digitizer Studio Genesis `v1.0.0` with Canonical IR `1.0.0` (`digitizer-ir-v1.0.schema.json`, 100% backward compatible with legacy `2.3.0` and `2.2.0` schemas).
- Upgraded `digitizer-tables-formulas` with bidirectional Word OMML (`<m:oMath>`), HTML5 MathML, chemistry `\ce{...}`, SI units, NFC-safe preservation (no global NFKC), and `FormulaQA`.
- Added 2 lean Apache-2.0 specialist skills: `digitizer-multilingual-translation` (structure-preserving IR translation, glossary locking, 3 bilingual output modes, `TranslationQA`) and `digitizer-academic-visuals` (APA 7th tables, Mermaid+SVG vector diagrams, pure-Python Unicode/SVG charts), bringing `Advanced` to **23 core specialist skills** while preserving `Compact`'s strict 8-skill budget.
- Synchronized all 4 release compiler channels (`kas_dist_compiler.py --verify`) and KAS-VN-DocBench scientific formula, NFC-safe, and Experience Store Zero-Leak gates.
