# Rule 01 — Architecture & Module Boundaries (`KAS v1.0.0` Genesis)

1. **Single Pure-Python AI-Platform Repository & Three Pillars (`ADR-001`..`ADR-006`):**
   - Enforce the strict 7-layer acyclic import DAG (`L0 foundation` -> `L1 core` -> `L2 store/media` -> `L3 studio` -> `L4 ops/ai.rag` -> `L5 cli/ai.mcp` -> `L6 python_mcp_hub/plugins/digitizer_ssot/scripts`), verified automatically by AST analysis in `scripts/verify_security_gate.py`.
   - `python_mcp_hub/` owns standalone stdlib MCP `2026-07-28` transports (`stdio` + loopback HTTP `/mcp` + `_meta.progressToken` + resumable `.kas_jobs/`) and 1-click platform connectors (`Antigravity`, `OpenAI Codex`, `Claude Code/Desktop`, `Cursor`, `Gemini CLI`, `Windsurf`).
   - `src/karius_academic_system/` owns lean headless Python business logic covering the 3 Core Pillars (Vault Setup & SQLite Explorer; Digitization/Lecture Audio/Formulas OMML/Multilingual Translation/Academic Visuals; Knowledge Network & Unified GraphRAG v2) plus the Accumulated Experience Vault (`ops/experience_store.py`), with 25 canonical CLI commands and immutable `VaultContext` DI (zero `sc.*` globals).
   - `plugins/` owns exactly 2 official plugin packages discovered via `kas.plugins` entry points (Plugin API v2.1: 8 hooks): `kas-plugin-cloud-backends` and `kas-plugin-publishers`.
   - `digitizer_ssot/` owns the Apache-2.0 portable SSOT `v1.0.0` (Canonical IR `1.0.0`, skills, platform adapters, 100% stdlib compiler).
   - `website/` owns the static GitHub Pages documentation & connector portal (catalog auto-synced via `scripts/export_website_catalog.py`).
2. **File Size, Complexity & Performance Ceilings:**
   - Keep every module `<= 850 LOC` (target `<= 650 LOC`, `0` files `>= 1,000 LOC`), cyclomatic complexity `CC <= 18`, Ruff `E,F,W,I,B,UP,SIM,PERF,PIE,C901` at 0 errors, and cold package import `< 30 ms` via PEP 562 lazy exports.
3. **Forbidden Regressions:** Never re-introduce Flutter/Dart (`apps/`, `packages/`), Rust FFI (`rust/`), legacy Web SPA (`src/karius_academic_system/web/`), legacy host terminal (`cli/terminal.py`), Android Chaquopy/Windows PyInstaller (`packaging/`), or out-of-scope plugins outside the 3 Core Pillars.
4. **Zero Web-Framework Core Dependency:** Keep `python_mcp_hub/server.py`, `connect.py`, and `digitizer_ssot/` 100% Python 3.11+ standard library.
