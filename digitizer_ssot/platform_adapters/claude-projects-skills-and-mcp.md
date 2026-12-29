# Platform Adapter: Anthropic Claude (Skills, Projects, Claude Desktop & Claude Code + MCP)

- **Priority:** P0 (Primary Pull-and-Run AI Agent Repository target per ADR-016 & ADR-019)
- **Recommended Editions:** `Compact` (`8 skills` — Claude Projects) or `Advanced` (`20 skills` with progressive loading — Claude Skills / Claude Code + Local KAS MCP)
- **MCP Integration:** Root `.mcp.json` + `CLAUDE.md` auto-discovery, or `python3 python_mcp_hub/connect.py install --platform claude-code|claude-desktop` (`MCP 2026-07-28`, 50 tools, 100% pure Python)

## Capability Mapping
| Logical operation | Claude Host Mechanism | Constraints & Fallback |
| :--- | :--- | :--- |
| progressive skill load | Native Skill directory (`SKILL.md` + `skills/<id>/SKILL.md`) | Select minimum sufficient skill subset per task (saving `>= 60%` tokens in `Advanced`) |
| adaptive diagnostics | `integrations/adaptive-intelligence/INTEGRATION.md`, `digitizer-quality-assurance`, `digitizer-evaluation` | 9 evidence-based obstacle codes, max 3 distinct strategies, honest coverage reporting |
| vault-jailed digitization | MCP tools (`kas_studio_engines`, `kas_studio_ocr`, `kas_studio_htr`, `kas_studio_transcribe`, `kas_studio_pipeline`) | Strictly enforces 3-layer MCP defense: Progressive discovery, Capability policy, IPI fencing + `VaultRootJail` |
| code snapshot & replay | Local filesystem via Claude Code or `kas_project_bootstrap.py` | Persist `04_source_code_snapshot/` & `05_evolution_packet/` with `SnapshotRedactor`; honor `excluded_from_self_evolution` |
| self-evolution proposal | Generate `skill-change-proposal-v1` + run `validate_package.py` | Separation of duties: Claude proposes & tests; project owner approves Tier 2–4 merges |
