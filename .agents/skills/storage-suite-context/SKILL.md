---
name: storage-suite-context
description: Reference context for Karius Academic System (KAS) v2.4.0+ (`kas`, `kas-studio`, `kas-desktop`), multi-vault backends (Local FS, Google Drive, WebDAV, S3/R2, rclone), SQLite WAL v5 + FTS5, Vault Explorer v2, Academic Workspace (Reader Studio, Citations, Bases, Smart Rules), KAS Digitizer Studio (`src/karius_academic_system/studio/`), Hybrid RAG & Study Studio, MCP 2026-07-28 (26 tools), Native Android APK v2 (`kas-android.apk`, `versionCode 20400`, permanent SHA-1), Plugin SDK (`kas.plugins`), Official Website (`website/`), and `kariusnocr/karius-academic-system`.
---

# Karius Academic System (KAS `v2.4.0`) Context

## 1. Software Identity & Invariants

- **Software Name**: **Karius Academic System (KAS)** (`v2.4.0`, short display label **`KAS`** on Windows Desktop `KAS.lnk`, Android Home Screen `strings.xml`, and PWA `manifest.webmanifest`)
- **Supported Platforms**: **Windows, Linux, and Android ONLY** (macOS / Darwin / Homebrew / `.app` / `.dmg` are intentionally NOT supported or built in CI/Releases).
- **GitHub Repository & Website**:
  - Public Repo: `kariusnocr/karius-academic-system`
  - Official Website (GitHub Pages): `https://kariusnocr.github.io/karius-academic-system/` (`website/`)
- **Python Package & Android App**:
  - Package: `karius-academic-system` (`src/karius_academic_system/`, `tests/`, `docs/`, `packaging/`, `website/`, `Dockerfile`)
  - CLI Entrypoints: `kas`, `kas-desktop`, `kas-digitizer`, `kas-studio`
  - Android App: `io.github.kariusnocr.kas` (`packaging/android/` → `kas-android.apk`, `versionCode 20400`)
- **Permanent Android Release Certificate Fingerprints** (stored in GitHub Actions Secrets `KAS_ANDROID_KEYSTORE_*`, NEVER in git):
  - **SHA-1**: `FF:D4:BA:CE:3C:48:C1:53:AF:BC:44:B3:AD:FE:6D:5C:31:8B:61:BC`
  - **SHA-256**: `EC:65:9D:B8:08:53:33:6C:CE:BA:66:46:F2:3F:19:21:D6:2F:12:D3:DB:8B:6C:08:BE:7F:1F:51:14:1E:A0:96`
- **Critical Guardrails**:
  - Single Source of Truth versioning: `python3 packaging/sync_version.py --check`
  - All `.ps1` and `.cmd` scripts in `packaging/windows/` MUST be **100% pure 7-bit ASCII + CRLF**
  - `src/karius_academic_system/data/kas_config.json` ships completely generic (`root_id = ""`, `known_ids = {}`)
  - `README.md` MUST stay `< 9000` characters, mention Windows/Linux/Android + permanent SHA-1, and never mention `macos`

## 2. Key Subsystems

- **Core & Multi-Vault (`core/`, `store/`)**: `vaults.toml`, `VaultContext`, 5 backends (Local FS, Google Drive, WebDAV, S3/R2, rclone), SQLite WAL v5 + FTS5 + `AcademicStore` + Unified `Undo Journal`, `JobQueue` + SSE, App Lock PBKDF2 200k rounds, LAN PIN/QR pairing, rotating crash logs (`core/logger.py`), and `kas.plugins` (5 isolated hooks).
- **Explorer v2 & Academic Workspace (`ops/`)**: Read-write Explorer with `.kas_quarantine/` Undo, `KASVirtual` virtual scrolling, Reader Studio (`[[Wikilinks]]`, Obsidian export), Citations (DOI/ISBN/arXiv → BibTeX/RIS/APA 7/IEEE), Bases/Kanban, Smart Rules, 3-way hash bisync (`ops/sync_engine.py`), Chuẩn V6 / Danh Mục V7, SHA-256 auto-updater (`kas update`) and safe uninstaller (`kas uninstall`).
- **Digitizer & Studio (`digitizer/`, `studio/`, `media/`)**: Rolling multi-format book digitization (`kas so-hoa`) and **KAS Digitizer Studio** (`kas studio` / `kas-studio`: Canonical IR v2, 2-column OCR, HTR handwriting, ASR transcription with speakers, image/video slide+audio analysis, Word `.docx` / PDF / PowerPoint `.pptx` / MD / HTML / SRT builders).
- **Hybrid RAG, Study Studio & MCP `2026-07-28` (`ai/`)**: Local BM25 + Vector RRF (`k=60`), Study Studio (cited summaries, comparison matrix, Mermaid, Anki), AI Chatbot v2 SSE, and MCP Server (stdio + Streamable HTTP `/mcp`, 26 tools + 3 `kas://` templates).
- **Web, Desktop, Android APK v2 & Website (`web/`, `packaging/`, `website/`)**: 100% FastAPI ↔ `stdlib-http` route parity (`routes_v2`, `routes_academic`, `routes_sync`, `routes_studio`), Desktop Workspace Shell, Android APK v2 (SAF, Share-to-KAS, QR/ISBN, JobScheduler, UDP `8766` LAN discovery), and static bilingual official website with Playwright E2E tests.

## 3. Key Commands

```bash
kas vault add "My Vault" "E:\SÁCH"             # Connect local folder or Drive/WebDAV/S3
kas quet --tang-cuong | kas duyet              # Incremental index & Explorer
kas studio pipeline doc.md --formats docx,pdf  # Digitizer Studio multi-format pipeline
kas ai ask "..."  | kas mcp serve              # Hybrid RAG AI & MCP 2026-07-28 server
kas sync status   | kas plugins list           # Two-way bisync & Plugin SDK
kas android info  | kas android serve          # Android APK v2 & Wi-Fi LAN pairing
kas logs          | kas doctor                 # Crash logs & system diagnostics
kas desktop --browser --stdlib                 # Windows 11 SAC-safe Desktop App
python3 packaging/sync_version.py --check      # SSOT version & SAC guardrails check
```
