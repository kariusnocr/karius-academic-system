---
name: storage-suite-context
description: Reference context for Karius Academic System (KAS v1.0.0 Genesis) — 100% Pure-Python AI-Platform-First Knowledge Platform with 3 Core Pillars (SQLite-First Vault Explorer, Digitization/Lecture Audio/OMML Formulas/Multilingual IR Translation/Academic Visuals, Knowledge Network & Unified GraphRAG v2), Accumulated Experience Vault, Strict 7-Layer DAG, MCP 2026-07-28, Digitizer SSOT v1.0.0 (IR 1.0.0, Apache-2.0), 2 Official Plugins (cloud-backends, publishers), 25 CLI commands, 1-Click Connectors, and Official Website (`website/`).
---

# Karius Academic System (`KAS v1.0.0` Genesis) — AI-Platform-First Context

- **Repository:** `kariusnocr/karius-academic-system` (clean-slate `v1.0.0` Genesis architecture, `ADR-001`..`ADR-006`).
- **Architecture (`docs/architecture/KAS_ARCHITECTURE.md`):** 100% Pure-Python 3.11+ AI-Agent platform on a strict 7-layer acyclic import DAG (`L0`..`L6`), `<= 850 LOC`/file ceiling, `CC <= 18`, `< 30 ms` cold import, frozen `VaultContext` DI (zero `sc.*` globals), pulled directly into Antigravity, OpenAI Codex, Claude Code/Desktop, Cursor, Gemini CLI / Gems, ChatGPT, and Windsurf.
- **Three Core Pillars + Experience Layer:**
  1. **Vault Setup & SQLite Explorer:** `kas vault init` (`[00]..[07]` + 4 quarantine dirs), unified `store/schema_v1.py` (+ `auto_upgrade_legacy_db`), `O(1)` SQLite delta, pure-SQL `faceted_search()`, Multi-Vault (Local FS + Google Drive API v3), `VaultRootJail` File Studio.
  2. **Digitization, Lecture Audio, Formulas OMML, Translation & Visuals:** Unified `media/readers/`, single `core/naming/` + `ops/smart_rules.py`, cached SHA-256 dedup, Faster-Whisper Silero VAD Lecture Audio (`media_segments`), bidirectional Word OOXML OMML / HTML5 MathML / LaTeX + `\ce{}` + SI + NFC-Safe + `FormulaQA` + dual FTS5, 16-script IR-preserving translator (4 backends, 3 bilingual modes, `AcademicGlossary`), and Academic Visuals (APA 7th tables, Mermaid+SVG diagrams, 5 Unicode SVG/PNG charts).
  3. **Knowledge Network & Systematization:** Closed 5-gap Auto-Linking (`annotations`, File Studio `.md`, `second_brain_exporter`, `graph_ppr`, `citations`/`collections` -> `cites`/`part_of`), unified `KG_RELATION_WEIGHTS`, Unified GraphRAG v2 (BM25 + `chunk_vectors_v2` + SQLite PPR), 2-tier systematization audit, and KG SVG/Mermaid export.
  4. **Accumulated Experience Vault (`ops/experience_store.py`):** 5 Markdown+YAML categories (`01_decisions`..`05_benchmarks`) in `KAS_EXPERIENCE_DIR`, device-local SQLite FTS cache, `kas experience sync` (with `.conflict-<host>.md`), Zero-Leak redaction gate (`foundation/redaction.py`), MCP `kas_experience_manage` & Resource `kas://experience/lessons`.
- **Entry Points & Surface:**
  - `python_mcp_hub/server.py` (`kas-mcp`): Stdlib MCP `2026-07-28` server (`--stdio` & `--http` loopback `/mcp`), `~50` lean tools, `kas://experience/lessons`, `_meta.progressToken`, resumable `.kas_jobs/`, 3-layer zero-bypass security (`read_only` default, `VaultRootJail`, `<untrusted_vault_data>`, 10-language + BiDi IPI auto-downgrade).
  - `python_mcp_hub/connect.py` (`kas-connect`): 1-click atomic JSON/TOML installer and `doctor --all-installed` for `antigravity`, `codex`, `codex-project`, `claude-code`, `claude-code-project`, `claude-desktop`, `cursor`, `gemini-cli`, `windsurf`, `all`.
  - `cli/` (`kas`, `kas-studio`, `kas-digitizer`): Thin dispatcher (`< 220 LOC`) exposing 25 canonical commands.
  - `plugins/`: Exactly 2 official Plugin API v2.1 (8 hooks) packages: `kas-plugin-cloud-backends` and `kas-plugin-publishers`.
  - `digitizer_ssot/`: Apache-2.0 SSOT `v1.0.0` (Canonical IR `1.0.0`, 100% stdlib compiler).
  - `website/`: Static GitHub Pages bilingual VI/EN portal (auto-synced via `scripts/export_website_catalog.py`).
- **Dual-Track License:** Root `LICENSE` (`Proprietary` for `src/`, `python_mcp_hub/`, `plugins/`, `scripts/`, `website/`) + `Apache-2.0` for `digitizer_ssot/` (`THIRD_PARTY_NOTICES.md` & CycloneDX 1.5 SBOM, zero AGPL/GPL).
