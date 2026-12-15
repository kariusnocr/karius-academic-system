---
name: kas-error-recovery
description: Diagnose failures, choose safe retries and recover workflows from checkpoints.
---
# Error Recovery
Classify error: transient, permission, invalid input, unsupported capability, resource limit, corrupted source or logic/quality failure.
Retry only transient failures and only when safe; use bounded attempts and backoff if the host supports it.
For side effects, verify current state before retry.
Use fallback paths without silently lowering quality. Preserve partial results and mark gaps.
Escalate to the user when approval, credentials, missing inputs or a decision is required.

## 1.3.0 boundary cross-reference
This skill owns transient infrastructure retries, backoff, and side-effect idempotency. Delegate evidence-based 9-code obstacle classification to `kas-restriction-diagnostics` and false-positive refusal recovery (max 3 materially distinct strategies) to `kas-refusal-recovery`.
