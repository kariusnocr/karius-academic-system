---
name: storage-suite-context
description: Reference context for Karius Academic System (KAS) v3.0.0 (`kas`, `kas-studio`, `kas-desktop`, `kas-digitizer`) and KAS NEXT re-engineering (Flutter/Dart + Rust on `reengineering/kas-next`), multi-vault backends, SQLite WAL v9 + FTS5, Second Brain, File Studio, Digitizer Studio, Hybrid RAG & MCP 2026-07-28 (50 tools), Android APK (`versionCode 30000`, permanent SHA-1), and `kariusnocr/karius-academic-system`.
---
# Karius Academic System (KAS `v3.0.0` & KAS NEXT) Context

## 1. Software Identity & Invariants

- **Software Name**: **Karius Academic System (KAS)** (`v3.0.0`, short display label **`KAS`** on Windows Desktop `KAS.lnk`, Android Home Screen `strings.xml`, and PWA `manifest.webmanifest`).
- **Supported Platforms**: **Windows 10/11 (x64) and Android 8.0+ (API 26–35) ONLY** (macOS, Linux desktop/binary, and Docker/GHCR are intentionally NOT supported or built in CI/Releases).
- **GitHub Repository & Website**:
  - Public Repo: `kariusnocr/karius-academic-system`
  - Official Website (GitHub Pages): `https://kariusnocr.github.io/karius-academic-system/` (`website/`)
- **Legacy Python Package & Android App (`main`)**:
  - Package: `karius-academic-system` v3.0.0 (`src/karius_academic_system/`, 168 files / ~99.3k LOC; `tests/`, 285 `test_*` funcs incl. 50 Playwright E2E)
  - CLI Entrypoints: `kas` (52 commands + 16 aliases), `kas-desktop`, `kas-digitizer`, `kas-studio`
  - Android App: `io.github.kariusnocr.kas` (`packaging/android/` -> `kas-android.apk`, `versionCode 30000`, Chaquopy Python 3.11, `arm64-v8a` + `x86_64`)
- **Permanent Android Release Certificate Fingerprints** (stored in GitHub Actions Secrets `KAS_ANDROID_KEYSTORE_*`, NEVER in git):
  - **SHA-1**: `FF:D4:BA:CE:3C:48:C1:53:AF:BC:44:B3:AD:FE:6D:5C:31:8B:61:BC`
  - **SHA-256**: `EC:65:9D:B8:08:53:33:6C:CE:BA:66:46:F2:3F:19:21:D6:2F:12:D3:DB:8B:6C:08:BE:7F:1F:51:14:1E:A0:96`
- **Critical Guardrails**:
  - Single Source of Truth versioning: `python3 packaging/sync_version.py --check`
  - All `.ps1` and `.cmd` scripts in `packaging/windows/` MUST be **100% pure 7-bit ASCII + CRLF**
  - `src/karius_academic_system/data/kas_config.json` ships completely generic (`root_id = ""`, `known_ids = {}`)
  - `README.md` MUST stay `< 9000` characters, mention Windows/Android + permanent SHA-1, and never mention `macos`, `linux`, or `docker`

## 2. Verified Current Architecture (`v3.0.0`)

- **Core & Multi-Vault (`core/`, `store/`)**: `vaults.toml`, `VaultContext`, 5 backends (Local FS, Google Drive API v3, WebDAV, S3/R2, rclone), 3 SQLite DBs (`kas.db` WAL **Schema v9** with 36 logical tables + 3 FTS5 + optional `chunks_vec0`, `sessions.db`, `jobs.db`), `AcademicStore`, Unified `Undo Journal`, `JobQueue` + SSE, App Lock PBKDF2-200k, LAN PIN/QR pairing, `core/logger.py`, and `kas.plugins` (legacy, only 2/5 hooks wired).
- **Explorer v2, File Studio & Second Brain (`ops/`)**: Explorer v2 with `.kas_quarantine/`, File Studio (`ops/file_studio.py` + `file_revisions`), Knowledge Graph (`[[Wikilinks]]`, PageRank, PPR `graph_ppr.py`, Obsidian 2-way sync), JSON Canvas 1.0, FSRS v4.5 (`spaced_repetition.py`), Dataview & GraphRAG (`second_brain_pro.py`), Citations (DOI/ISBN/arXiv), Smart Rules, 3-way hash bisync (`ops/sync_engine.py`) + HLC/CRDT oplog (`sync/hlc_crdt.py`).
- **Digitizer Studio (`studio/`, `digitizer/`, `media/`)**: Canonical IR v2 (`studio/core/ir.py`), Vision OCR/HTR/VLM, Audio WAV VAD/Whisper, Batch/Rolling Book checkpointing, 7 builders (DOCX, PDF, PPTX, EPUB 3.3, LaTeX, Markup, Second Brain).
- **Hybrid RAG, Study Studio & MCP `2026-07-28` (`ai/`)**: BM25 FTS5 + Vector (`sqlite-vec`/fallback `vector_f32`) + Vietnamese NFC reranker + RRF (`k=60`), offline deterministic Study Studio, AI Chatbot v2 + Free Claude Code (FCC), and MCP Server (`stdio` + Streamable HTTP `/mcp`, **50 tools**, **6 static resources**, **4 templates**, **5 prompts**, 3-layer defense, 1-click Antigravity/Cursor/Claude).
- **Web, Desktop & Android (`web/`, `packaging/`)**: **261 declarative HTTP API+MCP routes** (`81 V1_ROUTES + 180 ROUTES`) shared across FastAPI and `stdlib-http`, vanilla HTML/CSS/ES Modules SPA (`web/static/`), Desktop shell, Android APK v2 (Java `MainActivity` + Chaquopy + UDP `8766`).

## 3. KAS NEXT Re-engineering (`reengineering/kas-next`)

- **Governance & Specs**: See `AGENTS.md`, `.agents/rules/`, `docs/architecture/KAS_NEXT_MASTER_PLAN.md`, M0 audit reports in `docs/migration/`, and ADRs in `docs/adr/`.
- **Target Stack**: Flutter/Dart + selective Rust FFI core (Windows x64 MSVC with Microsoft Trusted Signing/MSIX + Android `arm64-v8a`/`x86_64`, `targetSdk 35`, 16 KB ELF alignment), full Dart CLI (`apps/kas_cli`), Drift single-writer SQLite, Google Drive API as first cloud backend, Hybrid FSRS (`fsrs_kas_legacy_v1` + `fsrs_4_5_upstream` versioned independently from `schema_rev`), Termux kept as legacy.
- **Rule**: Never delete legacy SPA/Python core before M11 cutover gates (`G0`–`G6`) pass and owner approves.
