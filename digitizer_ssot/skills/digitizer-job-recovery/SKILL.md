---
name: digitizer-job-recovery
version: 2.2.0
description: Batch orchestration and recovery for KAS Digitizer Studio. Invoke as a focused specialist during multimodal academic digitization.
---


# Digitizer Recovery

## Purpose
Run large jobs safely with durable checkpoints, bounded retries and failure isolation.

## Job lifecycle
Use states: `queued`, `preflight`, `running`, `checkpointed`, `review_required`, `building`, `completed`, `completed_with_warnings`, `failed`, `cancelled`.
Every transition must be recorded with timestamp, job ID and reason.

## Unit of work
Choose a restartable unit (page, page range, audio chunk, video segment or file). Give each unit a stable ID and input hash where possible.

## Checkpoint requirements
Persist:
- Job and unit IDs.
- Source hash/version.
- Completed units and outputs.
- Engine/version/configuration.
- IR fragment references.
- Retry count and last error.
- Checkpoint schema version and timestamp.

## Retry policy
- Retry only transient failures (timeouts, temporary service errors, resource contention).
- Do not retry invalid input, unsupported format, permission denial or deterministic parser errors without a change.
- Use bounded exponential backoff with jitter where supported.
- Set a maximum attempt count and surface exhausted units.
- Make writes idempotent: a repeated unit must not duplicate blocks or corrupt merges.

## Recovery
1. Verify checkpoint integrity and source hashes.
2. Reuse completed units only if source hash and engine/config compatibility allow it.
3. Re-run only failed or invalidated units.
4. Merge in deterministic source order.
5. Validate merged IR and record skipped/failed coverage.
6. Never label a partial job as complete.

## Cancellation
Stop scheduling new units, allow safe in-flight units to finish or cancel cleanly, persist checkpoint, and report remaining work.
