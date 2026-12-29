# Platform Adapter: Antigravity, OpenAI Codex & Cursor (Workspace + Local MCP)

- **Priority:** P0 (Primary Pull-and-Run AI Agent Repository targets per ADR-016 & ADR-019)
- **Recommended Editions:** `Advanced` (`20 skills` with progressive loading) or `Compact` (`8 skills`)
- **MCP Integration:** `python3 python_mcp_hub/connect.py install --platform antigravity|codex|cursor` (`MCP 2026-07-28`, 50 tools, 100% pure Python stdlib transport)

## Capability Mapping
| Logical operation | Antigravity / Codex / Cursor Mechanism | Constraints & Fallback |
| :--- | :--- | :--- |
| auto-discovery | Root `AGENTS.md`, `.agents/skills/`, `.codex/config.toml.example`, `.cursor/mcp.json.example` | Respect `AGENTS.md` workflow and 3-layer security policies |
| progressive skill load | Workspace `digitizer_ssot/` skill tree (`Compact` 8 or `Advanced` 20 skills) | Select minimum sufficient skill subset per task (`>= 60%` token savings) |
| adaptive diagnostics | Python `adaptive_diagnostics.py` (9 evidence-based obstacle codes, `<= 3` distinct strategies) | Never attempt to bypass host boundaries; separate `TECHNICAL_FILE_LIMIT` from policy limits |
| multimodal digitization | Python MCP `kas_studio_*` tools & `scripts/kas_digitizer_worker.py` (JSON-RPC stdio) | Strictly enforces `VaultRootJail`, anti-IPI `<untrusted_vault_data>` fencing, and `read_only` default |
| automated QA & benchmark | `benchmarks/kas_vn_docbench/run_benchmark.py` + `kas_project_bootstrap.py` | Enforce non-regression on CER/WER/FPR/TEDS/IPI before proposing upgrades |
| living code preservation | Automatic `04_source_code_snapshot/` + `git diff` patches | Never force-push, scrub secrets with `SnapshotRedactor`, respect `excluded_from_self_evolution` |
