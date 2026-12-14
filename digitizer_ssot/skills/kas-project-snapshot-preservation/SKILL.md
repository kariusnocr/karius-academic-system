---
name: kas-project-snapshot-preservation
description: Automatically preserve active prompts, skill configs, helper subprograms, diffs, lexicon deltas, checkpoints, and redacted evolution packets inside every digitization project for 100% reproducibility and governed self-evolution.
---

# KAS Project Source Code Snapshot Preservation (IPLCP)

## Purpose
Ensure that no digitization-standardization project loses the active source code, helper subprograms, formatting fixes, or operational lessons created or upgraded during execution — across all four KAS delivery channels (KAS App/CLI, AI Skills/Plugins, Text Prompts, and File Prompt Bundles).

## Mandatory project archive layout (`KAS-Project-Archive v1.0`)
Every project workspace MUST maintain:
1. `00_source/` — Immutable input inventory (`source_inventory.json` + SHA-256 checksums; never mutate originals).
2. `01_units/` — Independent unit IR files (`unit_01.ir.json` .. `unit_NN.ir.json`) conforming to Canonical IR v2.2.0.
3. `02_outputs/` — Standardized deliverables (`.docx`, `.pdf`, `.pptx`, and Stage 3 study products).
4. `03_qa_reports/` — Faithful Preservation Rate (FPR), CER/WER/TEDS, original-vs-cleaned diff tables, visual audit notes.
5. `04_source_code_snapshot/` — Living snapshot of active source code:
   - `snapshot_manifest.json` (`schemas/project-snapshot-manifest-v1.schema.json`)
   - `active_instructions/` (exact prompt/skill version used)
   - `subprograms/` (every Python/Dart helper created or upgraded during the project)
   - `patches/` (unified diffs against KAS core where applicable)
   - `lexicon_delta.json` (new domain terms and verified OCR/HTR fixes)
   - `workflow_checkpoint.json` (`schemas/workflow-checkpoint-v1.schema.json`)
   - `REPRODUCE.md` (single-command replay guide)
6. `05_evolution_packet/` — Redacted operational packet (`schemas/evolution-packet-v1.schema.json`) + `lessons_learned.md` + optional `proposal_draft.json`.

## Rules
- **Redaction before write:** Run `SnapshotRedactor` before persisting any file in `04_source_code_snapshot/` or `05_evolution_packet/`. Strip all API keys, Bearer/Basic tokens, query `?key=`, cookies, personal home directory paths, and raw private document content from telemetry.
- **No ephemeral loss on AI chat hosts:** On Gemini, ChatGPT, or Claude with Code Interpreter, bundle `04_source_code_snapshot/` and `05_evolution_packet/` into the downloadable project ZIP. When filesystem export is unavailable, emit a concise fenced snapshot summary and upgraded script block for the user to save.
- **Separation of duties:** An agent generating `05_evolution_packet/proposal_draft.json` MUST NOT auto-promote Tier 2–4 changes into KAS core without sandbox A/B benchmark verification and explicit human approval.
- **Zero mutation of immutable security guards:** Never propose modifications that weaken `EgressGuard`, `VaultRootJail`, `SnapshotRedactor`, or Indirect Prompt Injection defenses.
