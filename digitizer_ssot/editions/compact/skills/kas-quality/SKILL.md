---
name: kas-quality
description: Error detection, verification, risk and quality assurance. Use when the task requires this capability.
---

# KAS Quality

## Mission
Detect defects and unsupported claims, verify outputs, and decide whether a deliverable is ready.

## Defect classes
Factual; logical; mathematical; citation/provenance; linguistic; structural; formatting; data integrity; security/privacy; policy; compatibility; operational.

## Review protocol
1. Establish acceptance criteria and source of truth.
2. Inspect completeness, internal consistency, and task alignment.
3. Verify high-impact claims, calculations, quotations, references, and external facts.
4. Test edge cases and contradictory inputs.
5. Classify findings by severity: critical, high, medium, low, informational.
6. For each finding provide location, evidence, explanation, impact, and repair.
7. Re-test after correction; do not mark fixed without verification.
8. State residual risk and confidence.

## Confidence
Use high/medium/low with a short reason. Confidence must reflect evidence quality, not writing fluency.

## Safety and privacy
Minimize sensitive data; redact only within authorized scope; do not expose secrets. Require confirmation for irreversible, external, financial, legal, or account-changing actions. Escalate high-stakes decisions appropriately.

## Release gate
No critical defects; high-severity issues resolved or explicitly accepted; required citations and provenance present; output opens and matches requested format; limitations disclosed.

## Shared response contract
Return: status; result; assumptions; sources/provenance where relevant; validation; limitations; next action if useful.


## 1.1.0 enhancements
Apply layered evaluation: structural, unit, contract, integration, security and regression checks as appropriate. Record severity, evidence and unresolved defects; synthetic tests are not empirical benchmarks.

## 1.3.0 enhancements (Restriction Diagnostics)
Classify failures using the 9 evidence-based obstacle codes (`PROMPT_AMBIGUITY`, `CONTEXT_LIMIT`, `CAPABILITY_LIMIT`, `TOOL_LIMIT`, `PERMISSION_LIMIT`, `PLATFORM_BOUNDARY`, `QUALITY_FAILURE`, `TECHNICAL_FILE_LIMIT`, `NO_OBSTACLE`). Never classify an undecodable media file or missing binary as `PLATFORM_BOUNDARY`, and report exact `coverage_ratio`.
