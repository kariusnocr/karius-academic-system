# KAS Digitizer Studio — Single Source of Truth (`digitizer_ssot/`)

> **SSOT Version:** `1.2.0` · **Canonical IR:** `2.2.0` · **License (SSOT Portable Assets):** `Apache-2.0` (per [ADR-016](../docs/adr/ADR-016-digitizer-ssot-multichannel-and-self-evolution.md))

This directory is the **single source of truth** for all four synchronized KAS Digitizer Studio delivery channels:
1. **KAS Software** (Flutter/Dart Windows + Android, Dart CLI, MCP `2026-07-28`, Capability Plugins)
2. **AI Platform Plugins & Skills** (`Compact`, `Normal`, `Advanced` packs + concrete adapters for Gemini, ChatGPT, Claude, Antigravity, Cursor + OpenAPI Action spec)
3. **Text Prompt Packs** (`KAS-Lite.txt`, `KAS-Faithful-Standard.txt`, `KAS-Multimodal-Media.txt`, `KAS-Orchestrator-MultiAgent.txt`)
4. **File Prompt Bundles** (`KAS_Master_Prompt_v1.2.0.{md,docx,json}` + `KAS_Agent_Starter_Bundle_v1.2.0.zip`)

## Build & Verify All 4 Channels
```bash
python3 digitizer_ssot/compiler/kas_dist_compiler.py --verify
```
Compiled outputs are written to `dist/digitizer_releases/` (gitignored build artifacts) with SHA-256 verification in `release_checksums.json`.

## In-Project Living Code Preservation (IPLCP)
Every digitization project uses `subprograms_core/kas_project_bootstrap.py` to preserve active prompts/skills, upgraded subprograms, unified diffs, checkpoints, and redacted evolution packets inside `04_source_code_snapshot/` and `05_evolution_packet/`.
