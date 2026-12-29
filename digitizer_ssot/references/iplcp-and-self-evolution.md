# In-Project Living Code Preservation (IPLCP) & Governed Self-Evolution

## 1. Four-Channel Synchronization (SSOT)
All four KAS Digitizer Studio delivery modes are compiled from `digitizer_ssot/` via `compiler/kas_dist_compiler.py`:
1. **KAS Software** (Flutter/Dart Windows x64 + Android API 35, Dart CLI `kas`, MCP `2026-07-28`, Capability Plugins)
2. **AI Platform Plugins & Skills** (Gemini Gems/AI Studio, ChatGPT Custom GPTs/Actions, Claude Skills/Projects/MCP, Antigravity, Cursor)
3. **Text Prompt Packs** (`KAS-Lite`, `KAS-Faithful-Standard`, `KAS-Multimodal-Media`, `KAS-Orchestrator-MultiAgent`)
4. **File Prompt Bundles** (`.md`, `.docx`, `.json`, and `KAS_Agent_Starter_Bundle.zip` with `kas_project_bootstrap.py`)

## 2. Four-Tier Self-Evolution Governance
1. **Tier 1 (Auto-Safe Local + Undo):** Confirmed `Personal Lexicon` entries from `review_events` and token-budget calibration coefficients.
2. **Tier 2 (Prompt/Skill Patch):** Requires `skill-change-proposal-v1`, `validate_package.py`, `security-cases.jsonl`, and non-regression A/B score on `KAS-VN-DocBench` + 1-click owner approval.
3. **Tier 3 (Subprogram Promotion):** Diff extracted from `04_source_code_snapshot/subprograms/`, unit tests generated, static checks (`dart analyze`/`ruff`/`mypy`) + benchmark passed + owner PR review.
4. **Tier 4 (Schema/Architecture/Permission):** New ADR + full Quality Gates `G1`–`G6` + owner sign-off.

## 3. Immutable Safeguards
- No self-approval by the proposing agent.
- Immutable security boundary (`EgressGuard`, `VaultRootJail`, `SnapshotRedactor`, IPI scanner).
- Known-Good Rollback Archive with SHA-256 verification retained before every multi-channel release.
