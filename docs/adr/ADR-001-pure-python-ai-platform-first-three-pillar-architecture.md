# ADR-001: Pure-Python AI-Platform-First & Three-Pillar Architecture (`KAS v1.0.0`)

- **Status:** Accepted
- **Date:** 2026-12-29
- **Version:** `1.0.0` (Genesis)
- **Related:** [`docs/architecture/KAS_ARCHITECTURE.md`](../architecture/KAS_ARCHITECTURE.md), `ADR-002`, `ADR-003`, `ADR-005`

---

## 1. Context

Academic knowledge workflows increasingly execute inside AI-native development and research platforms (Antigravity, OpenAI Codex, Claude Code/Desktop, Cursor, Gemini CLI / Gems, ChatGPT, Windsurf) rather than standalone desktop or mobile binaries. Maintaining native GUI shells (Flutter/Dart, Rust FFI, Android APK, Windows MSIX/PyInstaller, Web SPA/FastAPI) and out-of-scope domain extensions fragments engineering effort, slows cold startup, introduces circular imports, and inflates the core codebase with God-files.

## 2. Decision

**Karius Academic System (`KAS v1.0.0`)** adopts a **100% Pure-Python 3.11+ AI-Platform-First** architecture structured around **Three Core Pillars**, **Two Cross-Cutting Layers**, a **Strict 7-Layer Acyclic Import DAG**, and **Two Official Optional Plugins**:

1. **Three Core Pillars:**
   - **Pillar 1 — Vault Setup & SQLite Explorer:** Standardized `[00]..[07]` vault initialization (`kas vault init` including `[03] QUẢN LÝ` and 4 quarantine directories), unified SQLite WAL storage, `O(1)` delta synchronization, pure-SQL faceted browsing, Multi-Vault (Local FS + Google Drive API v3), and `VaultRootJail` File Studio.
   - **Pillar 2 — Digitization, Normalization, Lecture Audio, Formulas, Translation & Visuals:** Unified document readers (`media/readers/`), single naming engine (`core/naming/`) + `ops/smart_rules.py`, cached SHA-256 dedup, Faster-Whisper Silero VAD lecture transcription, bidirectional OMML/MathML/LaTeX scientific formulas, IR-preserving multilingual translation, and APA 7th tables / SVG+Mermaid diagrams / Unicode charts (`ADR-004`).
   - **Pillar 3 — Knowledge Network & Systematization:** End-to-end Auto-Linking across documents, annotations, File Studio Markdown notes, citations (`cites`), and collections (`part_of`), unified `KG_RELATION_WEIGHTS`, Unified GraphRAG v2 (BM25 + `chunk_vectors_v2` + SQLite PPR), 2-tier systematization audit, and KG SVG/Mermaid export.
2. **Two Cross-Cutting Layers:**
   - **Clean Modular Codebase:** Strict 7-layer downward-only import DAG (`L0 foundation` -> `L1 core` -> `L2 store/media` -> `L3 studio` -> `L4 ops/ai.rag` -> `L5 cli/ai.mcp` -> `L6 python_mcp_hub/plugins/digitizer_ssot/scripts`), `0` files `>= 1,000 LOC` (CI hard ceiling `<= 850 LOC`, target `<= 650 LOC`), cyclomatic complexity `CC <= 18`, Ruff `E,F,W,I,B,UP,SIM,PERF,PIE,C901`, `mypy` 0 errors, and `< 30 ms` cold import via PEP 562 lazy exports.
   - **Accumulated Development Experience Vault (`ADR-006`):** Cross-session technical memory stored in `KAS_EXPERIENCE_DIR` and exposed via MCP Resource `kas://experience/lessons`.
3. **Lean Surface & Two Official Plugins (Plugin API v2.1 — 8 Hooks):**
   - Thin CLI dispatcher (`< 220 LOC`) exposing **25 canonical commands** (`kas`, `kas-studio`, `kas-mcp`, `kas-connect`, `kas-digitizer`) and `~50` lean MCP `2026-07-28` tools.
   - Exactly **2 official plugins** discovered via `kas.plugins` entry points: `kas-plugin-cloud-backends` (WebDAV/S3/R2/MinIO/rclone) and `kas-plugin-publishers` (EPUB 3.3/PPTX/LaTeX-BibTeX).
   - Plugin API v2.1 provides 8 isolated hooks: `register_file_parsers`, `register_smart_rules`, `register_mcp_tools`, `register_backends`, `register_ingestors`, `register_rag_rerankers`, `register_translators`, `register_visual_renderers`.

## 3. Consequences

- **Positive:** Immediate `pip install -e .` onboarding across Windows/macOS/Linux; `< 30 ms` cold startup; zero circular dependencies enforced via AST CI gates; zero standalone app maintenance overhead; clean extension boundaries without modifying core modules.
- **Constraints:** Standalone GUI shells (Flutter/Rust/Web SPA/PyInstaller/Chaquopy) and non-core plugins (`media-studio`, `study`, `sync`, `watcher`) are permanently excluded from `main`. Every PR must pass AST 7-Layer DAG, `<= 850 LOC` ceiling, `CC <= 18`, `ruff`, `mypy`, and `pytest` checks.
