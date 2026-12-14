# Platform Adapter: Antigravity & Cursor (Agent Skills + KAS MCP 2026-07-28)

- **Priority:** P0/P1 (Native Developer & Research Agent environment per ADR-016)
- **Recommended Editions:** `Advanced` (full 91 specialist skills + schemas + evaluation harness) or `Normal`
- **MCP Integration:** `python_mcp_hub/connect.py` or KAS NEXT Dart MCP (`stdio` / loopback `127.0.0.1/mcp`)

## Capability Mapping
| Logical operation | Antigravity / Cursor Mechanism | Constraints & Fallback |
| :--- | :--- | :--- |
| progressive skill load | Workspace `digitizer_ssot/` skill tree or registered custom skill | Always respect `AGENTS.md` Analyze → Plan → Approve → Implement → Test → Report |
| multimodal digitization | Local KAS CLI (`apps/kas_cli`), Python Compatibility Worker (`scripts/kas_digitizer_worker.py`), or MCP `kas_studio_*` | Never open direct SQLite write connections outside Drift (`ADR-005`) |
| automated QA & benchmark | `benchmarks/kas_vn_docbench/run_benchmark.py` + `kas_project_bootstrap.py` | Enforce non-regression on CER/WER/FPR/TEDS/IPI before proposing upgrades |
| living code preservation | Automatic `04_source_code_snapshot/` + `git diff` patches | Never force-push or overwrite uncommitted user work |
