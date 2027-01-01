# CLAUDE.md — Karius Academic System (`KAS v2.0.1`) Guide for Claude Code

This repository is the **100% Pure-Python AI-Platform-First Academic Knowledge Platform** (`KAS v2.0.1`): 3 Core Pillars, 4 Read-Only MCP Apps Sidecars (`ui://kas/*`, CSP & WCAG 2.2 AA), Plugin API `v2.2` (`9` hooks including `register_mcp_apps`), Opt-In OAuth 2.1 + PKCE (`S256`) + RFC 9728/8707 Team Gateway, Clean SQLite WAL (`schema_v2.py` with lossless `v1.x -> v2.0` auto-upgrade), Accumulated Experience Vault (`HLC + Merkle-DAG` + OWASP ASI06 Quarantine), MCP `2026-07-28` (`54` core tools, `11` resources, `kas://experience/context`), HippoRAG 2 + Late-Interaction MaxSim Reranker, Obsidian `.base`/`.canvas` 2-Way Sync, FAIR `RO-Crate 1.1` Export, Zotero 7 EAV Bridge, Scientific Formulas OMML v2, Multilingual IR Translation + SQLite Translation Memory, Digitizer SSOT `v2.0.1` (`IR 2.0.0`), and 2 Official Plugins.

## Quick Commands
- Connect MCP (user or project): `python3 python_mcp_hub/connect.py install --platform claude-code` (project `.mcp.json` is pre-configured at repository root; use `--platform all` for all 7 AI platforms).
- Print client config: `python3 python_mcp_hub/connect.py config --platform claude-code`.
- Verify live MCP handshake, 4 MCP Apps & Experience resources: `python3 python_mcp_hub/connect.py doctor` (or `--all-installed`).
- Run full test, lint & architecture governance suite:
  - `python3 scripts/verify_security_gate.py` (AST 7-Layer DAG + `<= 600 LOC` & `CC <= 12` ceilings + 0 mutable `sc.*` globals + Zero-Leak + Zero-AGPL/GPL + MCP 3-layer)
  - `python3 scripts/generate_sbom.py --verify-only`
  - `python3 scripts/export_website_catalog.py --check`
  - `ruff check src python_mcp_hub tests scripts plugins digitizer_ssot/subprograms_core digitizer_ssot/compiler digitizer_ssot/tests benchmarks/kas_vn_docbench benchmarks/evo_memory_bench.py benchmarks/rag_scale_bench.py examples` (`E,F,W,I,B,UP,SIM,PERF,PIE,C901`, `CC <= 12`)
  - `mypy src python_mcp_hub plugins`
  - `pytest -v -m "not e2e"`
  - `python3 digitizer_ssot/compiler/kas_dist_compiler.py --verify`
  - `PYTHONPATH=src python3 benchmarks/kas_vn_docbench/run_benchmark.py`
  - `PYTHONPATH=src python3 benchmarks/rag_scale_bench.py --scales 1000,10000`
  - `PYTHONPATH=src python3 benchmarks/evo_memory_bench.py`

## Repository Map (7-Layer Acyclic DAG: `L0`..`L6`)
- `src/karius_academic_system/`:
  - `L0` `foundation/`: 16-script multilingual engine (`multilingual.py`, `scripts_data.py`), Zero-Leak `redaction.py`, token utilities.
  - `L1` `core/`: Immutable `VaultContext` DI (zero mutable `sc.*` globals), `vaults.py`, `file_types.py`, `local_fs.py` (`VaultRootJail`), `drive/`, `naming/`, `plugins.py` (Plugin API `v2.2` — `9` hooks including `register_mcp_apps`).
  - `L2` `store/` & `media/readers/`: Clean SQLite WAL (`schema_v2.py` + lossless `v1.x -> v2.0` `auto_upgrade_legacy_db`, `sqlite_core`, `items_repo`, `search_repo`, `academic_store`, `media_repo`, `tm_repo`, `fts`) and unified readers (`pdf`, `ooxml` with OMML->LaTeX, `ebooks`, `text`, JATS/TEI).
  - `L3` `studio/`: Canonical IR `2.0.0`, `formulas.py` (OMML v2 `<m:eqArr>`/MathML/LaTeX/`\ce{}`/SI/NFC-Safe), `translator.py` (IR-preserving 3 bilingual modes + SQLite Translation Memory), `visuals/` (APA 7th tables, 7 Mermaid+SVG diagrams, 10 Okabe-Ito charts), `vision/`, `audio/transcriber.py` (99+ languages + slide alignment), `ingestors/web/` (`W0`/`W1`/`W2`), `builders/` (16+ formats including `odt`).
  - `L4` `ops/` & `ai/rag/`: Explorer v2 (`O(1)` delta + pure-SQL facets), Knowledge Graph (`kg/triples.py` HippoRAG 2, `kg/obsidian_sync.py`, `graph_ppr.py`, `dataview_engine.py`), `experience_store.py`, `merkle_sync.py` (`HLC + Merkle-DAG` + OWASP ASI06), `rocrate_export.py` (`RO-Crate 1.1`), `zotero_bridge.py`, Unified GraphRAG v2 + Late-Interaction MaxSim Reranker (`ai/rag/`).
  - `L5` `cli/` & `ai/`: Thin CLI dispatcher (`25` canonical commands), MCP `2026-07-28` server (`54` core tools, `11` resources including 4 read-only MCP Apps `ui://kas/*`, `mcp_apps/`, `mcp_security.py`, `mcp_oauth.py`, `mcp_jobs.py`).
- `L6` Delivery & Ecosystem:
  - `python_mcp_hub/`: Stdlib MCP `2026-07-28` server (`stdio` + loopback HTTP `/mcp` + opt-in OAuth 2.1 + PKCE) and 1-click `connect.py`.
  - `plugins/`: 2 official Plugin API `v2.2` plugins (`kas-plugin-cloud-backends`, `kas-plugin-publishers`).
  - `digitizer_ssot/`: Apache-2.0 SSOT `v2.0.1` (Canonical IR `2.0.0`, 23 Advanced / 8 Compact skills, 100% stdlib compiler).
  - `benchmarks/`, `scripts/`, `website/`, `docs/` (`architecture/KAS_ARCHITECTURE.md`, `adr/ADR-001..010`).

## Mandatory Invariants (`ADR-001`..`ADR-010`)
See [`AGENTS.md`](AGENTS.md) and [`.agents/rules/`](.agents/rules/):
1. Strict 7-layer DAG (`L0`..`L6`), `<= 600 LOC` file ceiling, `CC <= 12`, zero mutable `sc.*` globals (always use `VaultContext`).
2. Default MCP policy is `read_only` on loopback `127.0.0.1`; 4 MCP Apps (`ui://kas/*`) must stay strictly read-only (CSP & WCAG 2.2 AA); OAuth 2.1 + PKCE is strictly opt-in; never bypass `VaultRootJail`, `<untrusted_vault_data>` fencing, or 10-language/BiDi IPI auto-downgrade.
3. Never apply global `NFKC` to scientific text; enforce Experience Store Zero-Leak redaction gate, OWASP ASI06 poisoning quarantine, and device-local FTS cache separation.
4. Keep Dual-Track Licensing intact: root `LICENSE` (`Proprietary` for `src/`, `python_mcp_hub/`, `plugins/`, `scripts/`, `website/`) + `Apache-2.0` for `digitizer_ssot/`, with zero AGPL/GPL dependencies.
