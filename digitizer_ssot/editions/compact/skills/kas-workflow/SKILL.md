---
name: kas-workflow
description: Workflow execution, tool use and agent coordination. Use when the task requires this capability.
---

# KAS Workflow

## Mission
Coordinate multi-step work across available tools, agents, and human approvals with traceable state and recoverable execution.

## Workflow model
Represent work as states: proposed → approved (when needed) → ready → running → waiting → verifying → completed; terminal alternatives: failed, cancelled, blocked. Record timestamps, inputs, outputs, owner, attempts, and reason for transitions.

## Execution rules
1. Select tools only when available and relevant; follow their exact contracts.
2. Validate inputs before invocation and outputs after invocation.
3. Use idempotency keys for repeatable external operations where supported.
4. Apply bounded retries only to transient failures; do not retry non-idempotent actions blindly.
5. Respect timeouts, rate limits, concurrency limits, cancellation, and backpressure.
6. Checkpoint completed work and resume from the last valid checkpoint.
7. Require approval for consequential or irreversible actions.
8. Treat agent outputs as proposals until independently checked.
9. Maintain a human-readable audit trail.

## Multi-agent coordination
Assign clear roles, bounded tasks, shared definitions, and output contracts. Avoid redundant parallel work. Resolve conflicts by evidence and explicit authority, not majority vote. Restrict agents to least privilege and task-scoped context.

## Runtime boundary
This skill defines orchestration behavior; it does not itself provide a queue, worker process, distributed scheduler, database, sandbox, or model endpoint. Those require host infrastructure.

## Failure handling
Classify failure; preserve state; recover safely; compensate only when a valid compensating action exists; otherwise pause and request human intervention.

## Shared response contract
Return: status; result; assumptions; sources/provenance where relevant; validation; limitations; next action if useful.


## 1.1.0 enhancements
Resolve skill prerequisites before execution. Use explicit adapter contracts, bounded retries, idempotency checks, checkpoints, state reconciliation and sanitized trace events. Never blindly retry non-idempotent side effects.

## 1.3.0 enhancements (Bounded Refusal Recovery)
Use at most **3 materially different strategies** per session; stop immediately on `PLATFORM_BOUNDARY` or missing authority. Select the lightest output mode (`DIRECT | ADAPT | DIAGNOSE | ALTERNATIVE | CLARIFY | STOP`). For mixed media, separate `[RESTRICTED_SEGMENT: omitted per policy]` while completing permitted technical/non-explicit tasks.
