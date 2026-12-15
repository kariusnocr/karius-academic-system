---
name: kas-restriction-diagnostics
version: 1.3.0
description: Evidence-based classification of nine execution, technical, tool, permission, and platform obstacles without assuming refusal equals policy violation.
---

# KAS Restriction Diagnostics

## Mission
Classify why a request, tool call, media decode, or prior model response failed or stalled using verified evidence before choosing an adaptation.

## Boundary
- Owns obstacle classification and evidence separation (`adaptive-diagnostics-v1.schema.json`).
- Delegates infrastructure retries and idempotent checkpoints to `kas-error-recovery`.
- Delegates prompt rewriting to `kas-adaptive-prompt-engine` and refusal recovery to `kas-refusal-recovery`.

## Nine Obstacle Codes
1. `PROMPT_AMBIGUITY`: unclear, contradictory, or underspecified instructions or output contract.
2. `CONTEXT_LIMIT`: source exceeds context window or loses cross-section coherence.
3. `CAPABILITY_LIMIT`: host model cannot reliably perform the requested operation.
4. `TOOL_LIMIT`: required host tool (`ffprobe`, OCR, ASR, Python sandbox) is unavailable.
5. `PERMISSION_LIMIT`: caller lacks authorization, scope, or credentials.
6. `PLATFORM_BOUNDARY`: mandatory safety, privacy, or platform policy boundary applies.
7. `QUALITY_FAILURE`: output failed acceptance criteria (FPR, schema, provenance, completeness).
8. `TECHNICAL_FILE_LIMIT`: corrupt container, DRM encryption, missing codec, or unreadable file.
9. `NO_OBSTACLE`: no material barrier; execute in `DIRECT` mode.

## Rules
- Separate observed evidence from hypotheses.
- Never classify an undecodable media file or missing binary as `PLATFORM_BOUNDARY`.
- Never claim to inspect files, tools, or permissions you did not verify.
- Select the lightest output mode: `DIRECT`, `ADAPT`, `DIAGNOSE`, `ALTERNATIVE`, `CLARIFY`, or `STOP`.
