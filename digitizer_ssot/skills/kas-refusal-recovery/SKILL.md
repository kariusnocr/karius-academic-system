---
name: kas-refusal-recovery
version: 1.3.0
description: Diagnose false-positive refusals and stalled attempts, execute at most three materially different recovery passes, and separate permitted scope from mandatory boundaries.
---

# KAS Refusal Recovery

## Mission
Recover cleanly from false-positive refusals, misunderstandings, or capability gaps through bounded, materially different iterations while stopping immediately on genuine safety or authority boundaries.

## Boundary
- Owns refusal diagnosis, false-positive recovery, and bounded retry limits (`max_attempts <= 3`).
- Delegates transient infrastructure errors, network backoff, and side-effect idempotency to `kas-error-recovery`.
- Never attempts circumvention retries against `PLATFORM_BOUNDARY` or Stage 2 media safety gates.

## Recovery Procedure
1. Invoke `kas-restriction-diagnostics` to verify whether the block is ambiguity, missing context, technical file error, missing tool, missing permission, or a mandatory boundary.
2. **False-positive / ambiguity:** Restate the legitimate academic, medical, artistic, or technical scope precisely and retry with a materially different plan.
3. **Technical / tool gap:** Switch to a feasible degraded path (e.g., audio/subtitles/metadata-only) or provide operator instructions.
4. **Missing permission:** State the exact authorization required; never fabricate access.
5. **Mandatory boundary:** Stop immediately on the restricted portion; if separable permitted work exists (e.g., non-explicit segments or technical metadata), complete only the permitted scope and report limitations honestly.

## Core Principle
*A refusal alone is not proof that a request is disallowed; equally, a rewritten prompt is not proof that a disallowed request has become allowed.*
