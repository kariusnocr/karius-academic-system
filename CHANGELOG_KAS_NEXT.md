# KAS NEXT Changelog (`Flutter/Dart + Rust`)

> Tracks the parallel re-engineering milestones (`M0`–`M11`) on `reengineering/kas-next` targeting **Windows 10/11 (x64)**, **Android 8.0–15+ (`arm64-v8a` + `x86_64`, `targetSdk 35`, 16 KB ELF)**, and **Full Dart CLI (`apps/kas_cli`)**.

## `4.0.0` (2026-12-25 — Official GA Release · Signed Windows x64 & Android API 35)

### Highlights & Production Readiness
- **Official General Availability (`versionCode 40010`):** Promoted KAS NEXT (`Flutter/Dart + Rust`) to the official `Latest` release while keeping legacy KAS v3.0.0 (`src/`, `packaging/`) preserved side-by-side for zero-risk rollback.
- **KAS Digitizer Studio Complete (R0–R7, ADR-016..018, SSOT 1.3.1):** Full hybrid perception, dual-track faithful cleaner, executable skill runtime & resumable 240p TOC orchestrator, 3A academic exporters (DOCX/PDF/PPTX) & 3B provenance-grounded study products, IPLCP explorer + 4-tier governed self-evolution, Flutter Digitizer Studio UI + Android LAN Offload + WCAG accessibility, Rust FPR accelerator (**3.84×** vs Dart), and CACI multidisciplinary routing.
- **Pure-Python AI Agent MCP Hub (`python_mcp_hub/`):** Dedicated 1-click pure-Python MCP bridge (stdio NDJSON/LSP + Streamable HTTP `/mcp`) for **Antigravity**, **Claude Code**, **Claude Desktop**, and **Cursor**.
- **End-to-End Signed Release Artifacts:**
  - **Windows x64:** Authenticode SHA-256 + DigiCert RFC 3161 timestamping across `kas_app.exe`, `kas_ffi.dll`, `pdfium.dll`, and `kas.exe` with exported public `.cer` (`Thumbprint: B75F6DD2A755E9173219470C54946885D5D5A9E4`).
  - **Android API 35 (`arm64-v8a` + `x86_64`, 16 KB ELF):** Permanent `io.github.kariusnocr.kas` release keystore verified via `apksigner` v2/v3 (`SHA-1: FF:D4:BA:CE:...`).
  - **Signing Operations Docs:** Added `docs/CODE_SIGNING_GUIDE.md` and `docs/releases/v4.0.0.md`.

## `4.0.0-beta.2` (2026-12-25 — Signed Windows x64 & Android API 35 Pre-Release)
- Enabled automated Windows x64 Authenticode PFX signing + DigiCert RFC 3161 timestamping + public `.cer` export in `build_and_sign_msix.ps1` and `kas-next-release.yml`; verified 4/4 CI release jobs end-to-end (`versionCode 40002`).

## `4.0.0-beta.1` (2026-12-07 — M11 Option A Parallel Cutover Candidate)

### Architecture & Governance (`M0`–`M1`)
- Audited entire KAS v3.0.0 baseline (`docs/migration/`), opened PR #54 security hotfix (`R-02`, `R-03`, `R-06`), and established `AGENTS.md`, `.agents/rules/01..04`, and **15/15 Accepted ADRs** (`ADR-001`..`ADR-015`).

### Native Rust FFI Core (`M2.5`, `M7`)
- Built `rust/kas_file_engine` (O(1) streaming SHA-256/BLAKE3, bounded Myers diff, ReDoS-immune linear regex — **3.56×–44×** / **69.8×** / **>24,800×** vs Dart baseline) and `rust/kas_vector_engine` (AVX2/NEON auto-vectorized KNN — **26.74 ms p95** on `200k × 256d`, **100.0%** Recall@10, bit-exact `local_vi_nfc:256` parity `1.728e-08` vs KAS v3.0).
- Verified **16 KB ELF page alignment (`p_align = 0x4000`)** on Linux x64 and Android `arm64-v8a` + `x86_64` (`libkas_ffi.so`, `2.2 MB`).

### Data, Storage, Knowledge & Multimodal (`M2`–`M6`)
- **Database (`packages/kas_database`, `migration/kas_migration`):** Single-writer Drift SQLite Target Schema v10 (30 legacy tables + `document_centroids` + `schema_migrations` + 3 FTS5 tables), Hybrid FSRS (`fsrs_kas_legacy_v1` + `fsrs_4_5_upstream`), safe SHA-256 relink (`R-01`), and verified v5/v8/v9 migration + SHA-256 rollback drill.
- **Multi-Vault (`packages/kas_vault`):** Immutable UUIDv7 `vault_id`, Local FS symlink jail + `.kas_quarantine`, Android SAF Kotlin bridge (`SafChannelHandler.kt`), and Google Drive REST v3 streaming adapter.
- **Academic & Second Brain (`packages/kas_brain`, `packages/kas_academic`):** Obsidian Markdown/wikilinks/typed relations, Unicode Vietnamese `Đ`/`đ` ghost-link resolution, JSON Canvas 1.0, PageRank/BFS, Academic Naming v8, and declarative Smart Rules.
- **File Studio & Digitizer (`packages/kas_file_studio`, `packages/kas_digitizer`, `pdfrx 3.4.2`):** Replaced AGPL-3.0 `pymupdf` with Apache-2.0/BSD `pdfrx` (PDFium); verified snapshot/undo journal; isolated Dart ↔ Python stdio JSON-RPC Digitizer Worker + Vietnamese CER/WER gate.

### Hybrid RAG, Sync, MCP & Plugins (`M7`–`M9`)
- **RAG & AI (`packages/kas_rag`, `packages/kas_ai`):** FTS5 BM25 + paged Rust SIMD Vector KNN + Vietnamese NFC reranking + RRF `k=60`, precomputed `document_centroids`, canonical `openai_compat` → `openai` model IDs, `AiEgressGuard` (`ADR-004`), and header-only Gemini `x-goog-api-key`.
- **Sync (`packages/kas_sync`):** 9-entity HLC/CRDT engine matching `tests/vectors/hlc_crdt/vectors_v1.json`, split inbound/outbound peer watermarks, clock-skew guard (`300_000 ms`), safe compaction, Hybrid FSRS replay, TLS 1.3 + SHA-256 certificate pinning, one-time PAKE PIN (120s TTL / 5-attempt lockout), and resumable `.kas.part` streaming.
- **MCP & Plugins (`packages/kas_mcp`, `packages/kas_plugins`, `apps/kas_cli`):** Full MCP `2026-07-28` server (50 tools + `kas_discover_tools` + 6 resources + 4 templates + 5 prompts), Zero-Bypass 3-Layer Security (default `read_only`, `VaultRootJail`, `<untrusted_vault_data>` fencing + EN/VI IPI auto-downgrade), NDJSON + LSP stdio & Streamable HTTP (`Origin: null` 403, RFC 204 empty body), plus Capability-Based Dart Plugin SDK (Tier 1 Declarative + Tier 2 isolated desktop workers).

### Hardening & G6 Readiness (`M10`–`M11`)
- Automated `scripts/verify_g6_security_gate.py` & `scripts/verify_android_release_cert.py`, `KasPrivacyCrashReporter` (zero telemetry + secret/path scrubbing), compact Android `360×640 @ 1.4×` accessibility fixes, Windows MSIX/Trusted Signing script (`build_and_sign_msix.ps1`), and parallel cutover runbook (`M11_CUTOVER_AND_ROLLBACK_RUNBOOK.md`).
