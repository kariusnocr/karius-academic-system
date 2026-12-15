# KAS Self-Evolution Store (`evolution_store/`)

> **Governance:** [ADR-016](../docs/adr/ADR-016-digitizer-ssot-multichannel-and-self-evolution.md) · **Skill Spec:** [kas-skill-evolution](../digitizer_ssot/skills/kas-skill-evolution/SKILL.md)

This directory tracks auditable metadata for KAS Digitizer Studio's 4-tier governed self-evolution loop:
- `proposals/` — Versioned `skill-change-proposal-v1` drafts awaiting or passing Sandbox A/B evaluation.
- `rejected_proposals.jsonl` — Append-only anti-regression log recording why candidate changes were rejected (prevents repeated bad evolution paths).
- `known_good_releases.jsonl` — SHA-256 ledger of approved multi-channel releases from `digitizer_ssot/compiler/kas_dist_compiler.py` for instant rollback.

## Immutable Rules
1. Never store raw private user documents, API keys, tokens, or personal home paths in this directory (`SnapshotRedactor` mandatory).
2. Tier 2–4 changes MUST pass `validate_package.py`, `security-cases.jsonl`, and non-regression `KAS-VN-DocBench` checks plus human owner approval before release.
