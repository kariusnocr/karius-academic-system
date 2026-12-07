# KAS NEXT Changelog (`Flutter/Dart + Rust`)

> Tracks the parallel re-engineering milestones (`M0`–`M11`) on `reengineering/kas-next` targeting **Windows 10/11 (x64)**, **Android 8.0–15+ (`arm64-v8a` + `x86_64`, `targetSdk 35`, 16 KB ELF)**, and **Full Dart CLI (`apps/kas_cli`)**.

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
