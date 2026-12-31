# ADR-007: KAS v1.1.0 — Zero Mutable Globals, Zotero 7 Bridge, 99+ Multimodal Audio/Content Parity, Pre-Flight Engine, 8-Layer Token Optimizer & Tiered Web Research

- **Status:** Accepted
- **Date:** 2026-12-29
- **Version:** `1.1.0`
- **Related:** [`docs/architecture/KAS_ARCHITECTURE.md`](../architecture/KAS_ARCHITECTURE.md), `ADR-001`, `ADR-002`, `ADR-003`, `ADR-004`, `ADR-005`, `ADR-006`

---

## 1. Context

`KAS v1.0.0` Genesis established the 100% Pure-Python AI-Platform-First architecture, strict 7-Layer DAG, SQLite WAL single source of truth, MCP `2026-07-28` 3-layer zero-bypass defense, scientific OMML/LaTeX/NFC-Safe fidelity, Dual-Track licensing, and the Experience Vault. Baseline verification (`benchmarks/baselines/v1.0.0.json`) revealed key opportunities to elevate KAS from `v1.0.0` to `v1.1.0`:

1. **Residual Mutable Globals & File Size Ceiling:** 89 legacy module-level `sc.*` attribute reads (`ROOT_NAME`, `ROOT_ID`, `CONFIG`, `VAULT_SOURCE_KIND`, `VAULT_ROOT`, `VAULT_SLUG`) remained across 15 files, and `ai/mcp_server.py` stood at 714 LOC under an 850 LOC ceiling.
2. **Reference Manager Interoperability:** Researchers maintaining Zotero 7 libraries require zero-lock, read-only ingestion into KAS SQLite and Second Brain without modifying or corrupting `zotero.sqlite`.
3. **Multimodal & Academic Format Breadth:** Lecture/audio pipelines and document readers need native 99+ language coverage across 6 audio genres, additive `media_segments` metadata, 8 structured content genres, and full parity for Video, ODT, IPYNB, and TeX inputs.
4. **Interactive Ambiguity Resolution & Token Economics:** Complex multi-step academic workflows benefit from an Adaptive Pre-Flight Multiple-Choice Engine (integrated with MCP Sampling/Elicitation), an 8-Layer Token Optimizer, and an explicit Tiered Web Research cache (`W0`/`W1`) that preserves Zero-Telemetry defaults.
5. **Deterministic Release Governance:** Release verification requires a quantitative Release Quality Index (`evaluate_release.py` RQI) and reproducible 10-asset release packaging.

---

## 2. Decision

`KAS v1.1.0` adopts seven architectural upgrades while preserving all `ADR-001`..`ADR-006` invariants:

1. **Immutable `core/constants.py`, Zero Mutable `sc.*` Globals & Tightened `LOC <= 700` Ceiling:**
   - Extract immutable domain constants (`FOLDER_MIME`, `SHEET_MIME`, `SHORTCUT_MIME`, `GOOGLE_NATIVE_MIMES`, `TONG_QUAN_FOLDER`, `DANH_SACH_FOLDER`, `KIEM_TRA_FOLDER`, `QUARANTINE_FOLDER`, `QUARANTINE_MARKERS`, `SEVERITY_ORDER`) into L1 stdlib-only `src/karius_academic_system/core/constants.py`, re-exported cleanly via `core/config.py` and `core/__init__.py`.
   - Eliminate all 89 mutable `sc.{ROOT_NAME, ROOT_ID, CONFIG, VAULT_SOURCE_KIND, VAULT_ROOT, VAULT_SLUG}` attribute accesses across `src/karius_academic_system/` in favor of immutable `VaultContext.active()` / injected `ctx: Optional[VaultContext]` and `load_config()`.
   - Tighten `scripts/verify_security_gate.py` to `DEFAULT_MAX_LOC = 700` (refactoring `ai/mcp_server.py` by extracting `ai/mcp_audit.py`) and add AST gate `check_zero_mutable_sc_globals()` into `run_gate()`.
2. **Zotero 7 EAV Read-Only Bridge:**
   - Implement a pure-Python, read-only SQLite URI/immutable bridge over Zotero 7's Entity-Attribute-Value (`items`, `itemData`, `itemDataValues`, `fields`, `creators`, `collections`, `tags`, `itemAttachments`) schema without acquiring write locks or requiring Zotero plugins, importing bibliographic records, tags, collections, and PDF attachment links cleanly into KAS SQLite and citations.
3. **99+ Multilingual & 6-Genre Audio Transcription + Additive `media_segments`:**
   - Expand audio transcription and post-processing to support 99+ Whisper/ISO languages and 6 academic audio genres (`lecture`, `seminar`, `interview`, `conference`, `podcast`, `dictation`) with speaker/topic structure and additive, non-destructive `media_segments` columns (`language`, `genre`, `confidence`, `speaker_role`, etc.) via `auto_upgrade_legacy_db()`.
4. **8 Content Genres & Video / ODT / IPYNB / TeX Parity:**
   - Standardize content classification and ingestion across 8 academic content genres (`paper`, `book`, `lecture_notes`, `thesis`, `report`, `dataset_notebook`, `reference_code`, `media_transcript`) with full pure-Python extraction parity for Video containers/subtitles, OpenDocument Text (`.odt`), Jupyter Notebooks (`.ipynb`), and LaTeX (`.tex`) while maintaining NFC-Safe formula protection (`ADR-004`).
5. **Adaptive Pre-Flight Multiple-Choice Engine + MCP Sampling/Elicitation:**
   - Introduce an Adaptive Pre-Flight Multiple-Choice Engine that detects underspecified intents, presents structured bounded options (with recommended defaults and deterministic fallback in non-interactive runs), and bridges cleanly to MCP `2026-07-28` Elicitation/Sampling capabilities without breaking `read_only` security posture (`ADR-003`).
6. **8-Layer Token Optimizer + Tiered Web Research (`W0`/`W1`), `web_cache` & `kas_web_research`:**
   - Add an 8-Layer Token Optimizer (deduplication, progressive schema loading, structural pruning, chunk salience ranking, citation pointer compaction, budget caps, delta caching, and summary folding) to reduce LLM context footprint while preserving citation fidelity.
   - Add Tiered Web Research (`W0` local-only cache/offline mode by default; `W1` explicit opt-in public academic/web fetch) backed by SQLite `web_cache` (TTL + ETag + URL normalization + `<untrusted_vault_data>` IPI fencing) and exposed through `kas_web_research` (strictly disabled unless explicitly invoked/enabled; Zero-Telemetry invariant intact).
7. **Release Quality Index (`evaluate_release.py`) & 10-Asset Deterministic Packaging:**
   - Add `benchmarks/evaluate_release.py` to compute a deterministic Release Quality Index (RQI) comparing current metrics against `benchmarks/baselines/v1.0.0.json` (cold import latency, LOC/CC ceilings, mutable global count, pytest pass rate, DocBench pass rate, RAG latency/MRR@10/nDCG@10, MCP progressive payload size).
   - Standardize a 10-asset deterministic release bundle (wheel, sdist, MCP hub archive, Digitizer SSOT bundles, CycloneDX 1.5 SBOM, baseline/RQI report, SHA-256 manifest, and reproducible verification metadata).

---

## 3. Consequences

- **Positive:** Zero mutable `sc.*` globals enforced by AST CI; every source module strictly `<= 700 LOC`; seamless read-only Zotero 7 library ingestion; broad multimodal/format coverage (99+ languages, 6 audio genres, 8 content genres, Video/ODT/IPYNB/TeX); interactive pre-flight clarity; measurable token savings and opt-in cached web research; quantitative RQI release gating against `v1.0.0.json`.
- **Constraints:** `DEFAULT_MAX_LOC = 700` and `check_zero_mutable_sc_globals()` are hard CI gates; `media_segments` and `web_cache` schema additions must remain 100% additive and backward-compatible with `v1.0.0` `kas.db` files; all web responses must pass through `<untrusted_vault_data>` fencing and IPI scanning; zero AGPL/GPL dependencies (`ADR-005`) and zero emojis in code/docs remain strictly enforced.
