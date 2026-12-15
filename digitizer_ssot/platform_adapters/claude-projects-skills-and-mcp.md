# Platform Adapter: Anthropic Claude (Skills, Projects, Claude Desktop & Claude Code + MCP)

- **Priority:** P0 (Primary MCP & Skill target per ADR-016)
- **Recommended Editions:** `Compact` (Claude Projects), `Normal` (Claude Skills), `Advanced` (Claude Code + Local KAS MCP)
- **MCP Integration:** Connect directly to KAS Dart MCP Server (`packages/kas_mcp`) or `python_mcp_hub` (protocol `2026-07-28`, 50 tools including `kas_studio_*`)

## Capability Mapping
| Logical operation | Claude Host Mechanism | Constraints & Fallback |
| :--- | :--- | :--- |
| progressive skill load | Native Skill directory (`SKILL.md` + `skills/<id>/SKILL.md`) | Select minimum sufficient skill subset per task |
| vault-jailed digitization | MCP tools (`kas_studio_engines`, `kas_studio_ocr`, `kas_studio_htr`, `kas_studio_transcribe`, `kas_studio_pipeline`) | Strictly enforces 3-layer MCP defense (`ADR-014`): Progressive discovery, Capability policy, IPI fencing + `VaultRootJail` |
| code snapshot & replay | Local filesystem via Claude Code or `kas_project_bootstrap.py` | Persist `04_source_code_snapshot/` & `05_evolution_packet/` with `SnapshotRedactor` enabled |
| self-evolution proposal | Generate `skill-change-proposal-v1` + run `validate_package.py` | Separation of duties: Claude proposes & tests; project owner approves Tier 2–4 merges |
