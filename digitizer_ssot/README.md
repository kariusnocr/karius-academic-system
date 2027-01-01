# KAS Digitizer Studio — Single Source of Truth (`digitizer_ssot/`)

> **SSOT Version:** `2.0.1` · **Canonical IR:** `2.0.0` (`1.2.0`/`1.1.0`/`1.0.0`/`2.3.0`/`2.2.0`-compatible) · **Editions:** `Compact` (`8 skills`) & `Advanced` (`23 skills`) · **License (SSOT Portable Assets):** `Apache-2.0` (per `ADR-005` Dual-Track Licensing)

This directory is the **single source of truth** for all synchronized KAS Digitizer Studio AI-platform delivery channels:
1. **Python MCP `2026-07-28` Hub & Digitizer Runtime** (`python_mcp_hub/server.py`, `src/karius_academic_system/studio/`)
2. **AI Platform Plugins & Skills** (`Compact` 8-skill & `Advanced` 23-skill packs + adapters for Antigravity, OpenAI Codex, Claude Code/Desktop, Cursor, Gemini, ChatGPT + OpenAPI Action spec)
3. **Text Prompt Packs** (`KAS-Lite.txt`, `KAS-Faithful-Standard.txt`, `KAS-Multimodal-Media.txt`, `KAS-Orchestrator-MultiAgent.txt`)
4. **File Prompt Bundles** (`KAS_Master_Prompt_v2.0.1.{md,docx,json}` + `KAS_Agent_Starter_Bundle_v2.0.1.zip`)

## Build & Verify All Channels
```bash
python3 digitizer_ssot/compiler/kas_dist_compiler.py --verify
python3 digitizer_ssot/tests/validate_package.py
```
Compiled outputs are written to `dist/digitizer_releases/` (gitignored build artifacts) with SHA-256 verification in `release_checksums.json`.

## In-Project Living Code Preservation (IPLCP)
Every digitization project uses `subprograms_core/kas_project_bootstrap.py` to preserve active prompts/skills, upgraded subprograms, unified diffs, checkpoints, and redacted evolution packets inside `04_source_code_snapshot/` and `05_evolution_packet/` (respecting opt-out `excluded_from_self_evolution = true`).
