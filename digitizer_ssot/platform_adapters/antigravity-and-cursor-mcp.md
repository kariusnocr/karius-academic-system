# Platform Adapter: Antigravity & Cursor (Agent Skills + KAS MCP 2026-07-28)

- **Priority:** P0/P1 (Native Developer & Research Agent environment per ADR-016 & ADR-017)
- **Recommended Editions:** `Advanced` (98 specialist skills loaded progressively — default) or `Compact` (8 consolidated skills)
- **MCP Integration:** `python_mcp_hub/connect.py` or KAS NEXT Dart MCP (`stdio` / loopback `127.0.0.1/mcp`)

> **Workspace Governance Rule:** Installing or syncing KAS Digitizer Studio skills into an Antigravity or Cursor workspace MUST **never overwrite `AGENTS.md` or `.agents/rules/*`**. All adaptive & media skills operate strictly subordinate to repository governance rules.

## Capability Mapping
| Logical operation | Antigravity / Cursor Mechanism | Constraints & Fallback |
| :--- | :--- | :--- |
| progressive skill load | Workspace `digitizer_ssot/` skill tree or registered custom skill | Respect `AGENTS.md` Analyze → Plan → Approve → Implement → Test → Report; keep `AGENTS.md` untouched |
| adaptive & media v2.0 | Python `adaptive_diagnostics.py` + `adult_context_guard.py` & Dart `packages/kas_digitizer` parity | Enforce 9 obstacle codes, `<= 3` distinct strategies, 6 Stage 2 fail-closed gates, 4 scholarly profiles (`5A/5B/5C/5D`), default `LOCAL_ONLY` |
| multimodal digitization | Local KAS CLI (`apps/kas_cli`), Python Compatibility Worker (`scripts/kas_digitizer_worker.py`), or MCP `kas_studio_*` | Never open direct SQLite write connections outside Drift (`ADR-005`) |
| automated QA & benchmark | `benchmarks/kas_vn_docbench/run_benchmark.py` + `kas_project_bootstrap.py` | Enforce non-regression on CER/WER/FPR/TEDS/IPI/UBA/ACM before proposing upgrades |
| living code preservation | Automatic `04_source_code_snapshot/` + `git diff` patches | Never force-push, never overwrite uncommitted user work, and never include `adult_labeled` media in Self-Evolution packets |
