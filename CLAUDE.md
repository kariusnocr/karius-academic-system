# CLAUDE.md — Karius Academic System (`KAS v1.0.0`) Guide for Claude Code

This repository is the **100% Pure-Python AI-Platform-First Academic Knowledge Platform** (`KAS v1.0.0` Genesis): 3 Core Pillars, Accumulated Experience Vault, MCP `2026-07-28`, Unified SQLite WAL (`schema_v1.py`), Scientific Formulas OMML, Multilingual IR Translation, Academic Visuals, Unified GraphRAG v2, Digitizer SSOT `v1.0.0`, and 2 Official Plugins.

## Quick Commands
- Connect MCP (user or project): `python3 python_mcp_hub/connect.py install --client claude-code` (project `.mcp.json` is pre-configured at repository root).
- Verify live MCP handshake & Experience resource: `python3 python_mcp_hub/connect.py doctor` (or `--all-installed`).
- Run full test, lint & architecture governance suite:
  - `python3 scripts/verify_security_gate.py` (AST 7-Layer DAG + `<= 850 LOC` ceiling + Zero-Leak + Zero-AGPL/GPL + MCP 3-layer)
  - `python3 scripts/generate_sbom.py --verify-only`
  - `python3 scripts/export_website_catalog.py --check`
  - `ruff check src python_mcp_hub tests scripts plugins digitizer_ssot/subprograms_core digitizer_ssot/compiler benchmarks/kas_vn_docbench` (`E,F,W,I,B,UP,SIM,PERF,PIE,C901`, `CC <= 18`)
  - `mypy src python_mcp_hub plugins`
  - `pytest -v -m "not e2e"`
  - `python3 digitizer_ssot/compiler/kas_dist_compiler.py --verify`
  - `PYTHONPATH=src python3 benchmarks/kas_vn_docbench/run_benchmark.py`
  - `PYTHONPATH=src python3 benchmarks/rag_scale_bench.py --scales 1000,10000`

## Repository Map (7-Layer Acyclic DAG: `L0`..`L6`)
- `src/karius_academic_system/`:
  - `L0` `foundation/`: 16-script multilingual engine (`multilingual.py`, `scripts_data.py`), Zero-Leak `redaction.py`.
  - `L1` `core/`: Immutable `VaultContext` DI (zero `sc.*` globals), `vaults.py`, `file_types.py`, `local_fs.py` (`VaultRootJail`), `drive/`, `naming/`, `plugins.py` (Plugin API v2.1 — 8 hooks).
  - `L2` `store/` & `media/readers/`: Unified SQLite WAL (`schema_v1.py`, `auto_upgrade_legacy_db`, `sqlite_core`, `items_repo`, `search_repo`, `academic_store`, `media_repo`, `fts`) and unified readers (`pdf`, `ooxml` with OMML->LaTeX, `ebooks`, `text`).
  - `L3` `studio/`: Canonical IR `1.0.0`, `formulas.py` (OMML/MathML/LaTeX/`\ce{}`/SI/NFC-Safe), `translator.py` (IR-preserving 3 bilingual modes), `visuals/` (APA 7th tables, Mermaid+SVG diagrams, 5 charts), `vision/`, `audio/transcriber.py` (Lecture VAD), `ingestors/web/`, `builders/`.
  - `L4` `ops/` & `ai/rag/`: Explorer v2 (`O(1)` delta + pure-SQL facets), Knowledge Graph (`kg/weights.py`, `graph_ppr.py`, `dataview_engine.py`), `experience_store.py`, Unified GraphRAG v2 (`ai/rag/`).
  - `L5` `cli/` & `ai/mcp_server.py`: Thin CLI dispatcher (25 canonical commands) and MCP `2026-07-28` server (`~50` tools, `mcp_security.py`, `mcp_jobs.py`).
- `L6` Delivery & Ecosystem:
  - `python_mcp_hub/`: Stdlib MCP `2026-07-28` server (`stdio` + loopback HTTP `/mcp`) and 1-click `connect.py`.
  - `plugins/`: 2 official plugins (`kas-plugin-cloud-backends`, `kas-plugin-publishers`).
  - `digitizer_ssot/`: Apache-2.0 SSOT `v1.0.0` (Canonical IR `1.0.0`, 100% stdlib compiler).
  - `benchmarks/`, `scripts/`, `website/`, `docs/` (`architecture/KAS_ARCHITECTURE.md`, `adr/ADR-001..006`).

## Mandatory Invariants (`ADR-001`..`ADR-006`)
See [`AGENTS.md`](AGENTS.md) and [`.agents/rules/`](.agents/rules/):
1. Strict 7-layer DAG (`L0`..`L6`), `<= 850 LOC` file ceiling, `CC <= 18`, zero `sc.*` globals (always use `VaultContext`).
2. Default MCP policy is `read_only`; never bypass `VaultRootJail`, `<untrusted_vault_data>` fencing, or 10-language/BiDi IPI auto-downgrade.
3. Never apply global `NFKC` to scientific text; enforce Experience Store Zero-Leak redaction gate and device-local FTS cache separation.
4. Keep Dual-Track Licensing intact: root `LICENSE` (`Proprietary` for `src/`, `python_mcp_hub/`, `plugins/`, `scripts/`, `website/`) + `Apache-2.0` for `digitizer_ssot/`, with zero AGPL/GPL dependencies.
