# ADR-008: KAS v1.2.0 — Publication-Grade OMML v2, Lazy MIT/Apache OCR/Math Adapters, Translation Memory, Slide-Transcript Alignment, Citation Graph & Visuals+, 16 Output Formats, Tier W2 Browser & CC <= 15 Ratchet

- **Status:** Accepted
- **Date:** 2026-12-31
- **Version:** `1.2.0`
- **Related:** [`docs/architecture/KAS_ARCHITECTURE.md`](../architecture/KAS_ARCHITECTURE.md), `ADR-001`, `ADR-002`, `ADR-003`, `ADR-004`, `ADR-005`, `ADR-006`, `ADR-007`

---

## 1. Context

`KAS v1.1.0` (`ADR-007`) eliminated all mutable `sc.*` global reads, tightened the file size ceiling to `<= 700 LOC`, introduced the Zotero 7 EAV read-only bridge, expanded multimodal/audio/genre parity, and established the 8-Layer Token Optimizer, Tiered Web Research (`W0`/`W1`), and quantitative RQI release gating. Advancing Karius Academic System to `KAS v1.2.0` requires closing the final fidelity, breadth, and maintainability gaps for publication-grade academic workflows:

1. **Publication-Grade Mathematical Typesetting:** Display equations in `.docx` need native OMML equation arrays (`<m:eqArr>`), right-aligned 1x3 equation numbering tables with Word cross-reference bookmarks (`<w:bookmarkStart>`), Dirac bra-ket and tensor notation, and SI dimensional consistency checks.
2. **Modern Permissive OCR/Math & Hybrid PDF Routing:** Complex academic PDFs mix clean vector text, scanned pages, dense equations, and handwritten notes. Routing every page through one monolithic path wastes compute or degrades fidelity, while any OCR/Math adapter must strictly avoid AGPL/GPL dependencies (`ADR-005`) and preserve `< 30 ms` cold import (`ADR-001`).
3. **Consistent, Low-Latency Multilingual Translation:** Re-translating recurring academic terminology and isolated paragraphs introduces drift and redundant latency. A persistent SQLite translation memory keyed by source digest, language pair, and glossary hash plus a cross-paragraph context window ensures deterministic consistency.
4. **Lecture Media Precision:** Academic video/audio recordings often pair slides with spoken narration and require dual-language subtitles (`.srt`/`.vtt`) plus optional local multilingual ASR adapters such as `SenseVoice`/`FunASR`.
5. **Citation Network & Accessible Visuals:** Researchers need multi-DOI bibliographic citation graphs persisted locally in SQLite and expanded WCAG 2.2 AA colorblind-safe diagrams and charts.
6. **Complete Academic I/O & Archive Hardening:** Full 16-format export parity (spreadsheets, bibliographic formats, archival PDF/A, ODT), structured scholarly XML ingestion (`JATS`/`TEI`), safe recursive ZIP archive handling resistant to zip bombs, and automated `16/16` QA verifiers.
7. **JavaScript-Rendered Web Pages:** Some modern academic portals require client-side JS rendering beyond static `W0`/`W1` HTTP fetching, alongside verifiable offline MHTML/HTML archival snapshots.
8. **Sustained Structural Maintainability:** Tightening the Ruff McCabe cyclomatic complexity ceiling from `CC <= 18` to `CC <= 15` as a one-way ratchet keeps every function concise, auditable, and easy to maintain as capabilities grow.

---

## 2. Decision

`KAS v1.2.0` adopts eight coordinated architectural upgrades while preserving every `ADR-001`..`ADR-007` invariant:

1. **Publication-Grade OMML v2 (`<m:eqArr>`, 1x3 Numbered Equations, Dirac/Tensor & SI Dimensional Checks):**
   - Upgrade the Word OMML compiler (`studio/core/formulas.py` and DOCX builders) to emit native `<m:eqArr>` aligned equation arrays, publication-standard 1x3 borderless equation numbering tables with `<w:bookmarkStart>` / `<w:bookmarkEnd>` anchors for cross-references, full Dirac bra-ket (`\bra`, `\ket`, `\braket`) and tensor index notation, and SI dimensional consistency validation while keeping NFC-Safe masking (`ADR-004`).
2. **Lazy MIT/Apache OCR/Math Adapters & Page-Level PDF Hybrid Router:**
   - Add strictly lazy-imported, permissive-license adapters (`Granite-Docling-258M`, `UniMERNet`) and a Page-Level PDF Hybrid Router that classifies each page independently into `text`, `OCR`, `VLM`, or `HTR` execution lanes.
   - Maintain `0` AGPL/GPL/strong-copyleft dependencies (`ADR-005`) and `< 30 ms` cold import latency (`ADR-001`).
3. **SQLite `translation_memory` & Cross-Paragraph Context Window:**
   - Add an additive SQLite table `translation_memory` with `O(1)` indexed lookup by `(source_sha256, src_lang, dst_lang, glossary_hash)` and secondary index `(src_lang, dst_lang, verified)`, storing verified/reusable segment translations with usage counters.
   - Combine `translation_memory` lookups with a sliding Cross-Paragraph Context Window so technical terminology and pronoun resolution stay coherent across document sections while keeping formulas IR-locked.
4. **Slide-to-Transcript Alignment, Dual-Subtitles & Optional `SenseVoice`/`FunASR` Adapter:**
   - Align extracted lecture slide transitions with timestamped transcript segments, export synchronized single- and dual-language subtitle tracks (`.srt` and `.vtt`), and provide a lazy optional adapter for `SenseVoice`/`FunASR` alongside existing ASR backends.
5. **OpenAlex 50-DOI Batch Citation Graph (`citation_edges`) & Visuals+:**
   - Add an additive SQLite table `citation_edges` indexed on `(src_doi)`, `(dst_doi)`, and `(src_doc_id, dst_doc_id)` with `UNIQUE(src_doi, dst_doi, relation_type)` to persist local citation graphs populated via opt-in OpenAlex 50-DOI batch Polite Pool queries (never invoked implicitly; Zero-Telemetry invariant preserved).
   - Expand Academic Visuals (`Visuals+`) to `7` diagram types and `10` chart types styled with the Okabe-Ito WCAG 2.2 AA colorblind-safe palette.
6. **Full `16` Output Formats, `JATS`/`TEI` Ingestors, Sandboxed Recursive ZIP & `16/16` QA Verifiers:**
   - Complete the full `16` output format matrix by adding `xlsx`, `csv`, `tsv`, `bib`, `ris`, `csl_json`, `pdf_a`, and `odt` builders alongside existing outputs.
   - Add pure-Python scholarly XML ingestors for `JATS` (PubMed Central / journal XML) and `TEI` (Text Encoding Initiative).
   - Enforce a recursive sandboxed ZIP extractor with anti-zip-bomb guards (depth cap, entry count cap, total uncompressed byte ceiling, compression-ratio limit, and `VaultRootJail` path-traversal rejection).
   - Provide automated `16/16` format QA verifiers validating structural and semantic integrity for every supported output format.
7. **Tier W2 Optional Playwright JS Browser (`[web-js]`) & Archival Snapshots:**
   - Add Tier `W2` rendered web ingestion powered by optional `playwright>=1.45.0` under the `[web-js]` extra (Apache-2.0) with deterministic graceful fallback to Tier `W1` when Playwright or browser binaries are unavailable.
   - Support MHTML/HTML archival snapshots stored locally and fenced through `<untrusted_vault_data>` + IPI scanning (`ADR-003`).
8. **One-Way Code Quality Ratchet (`CC <= 15`):**
   - Tighten Ruff McCabe cyclomatic complexity across the entire repository (`src`, `python_mcp_hub`, `tests`, `scripts`, `plugins`, `digitizer_ssot`, `benchmarks/kas_vn_docbench`) from `max-complexity = 18` to `max-complexity = 15` in `pyproject.toml`.
   - Preserve all existing structural fitness invariants: `<= 700 LOC` per source file (target `<= 650 LOC`), `0` mutable `sc.*` global reads, `0` mypy errors across 100% of modules, and strict 7-Layer Acyclic Import DAG (`L0`..`L6`).

---

## 3. Consequences

- **Positive:** Publication-ready Word equations with native `<m:eqArr>` and cross-referenceable 1x3 numbering; optimal per-page PDF routing without copyleft or cold-start regressions; deterministic `O(1)` translation reuse and cross-paragraph coherence; lecture slide-transcript synchronization with dual `.srt`/`.vtt`; local citation graph analytics and WCAG 2.2 AA `Visuals+`; complete 16-format academic I/O with anti-zip-bomb protection and `16/16` QA verifiers; resilient W2 JS rendering with W1 fallback; measurably simpler, lower-complexity Python modules locked permanently at `CC <= 15`.
- **Constraints:** `translation_memory` and `citation_edges` must remain strictly additive (`CREATE TABLE IF NOT EXISTS`) in both `GENESIS_SCHEMA_SQL` and `auto_upgrade_legacy_db()` so every `v1.0`/`v1.1` `kas.db` upgrades without data loss; `[tool.ruff.lint.mccabe] max-complexity = 15` is enforced as a one-way CI ratchet; OpenAlex batch queries and Tier W2 Playwright fetches remain strictly opt-in and respect Zero-Telemetry and `<untrusted_vault_data>` fencing; zero AGPL/GPL packages and zero emojis in code/docs remain strictly enforced.
