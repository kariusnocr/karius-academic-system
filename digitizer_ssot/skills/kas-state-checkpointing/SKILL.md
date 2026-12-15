---
name: kas-state-checkpointing
description: Maintain resumable task state, checkpoints and idempotent recovery across multi-step workflows.
---
# Workflow State & Checkpointing

## Purpose
Make long-running tasks resumable without repeating completed or externally consequential actions.

## State envelope
Track `task_id`, `goal`, `plan_version`, `status`, `step_id`, `step_status`, `inputs_ref`, `outputs_ref`, `checkpoint_id`, `attempt`, `idempotency_key`, `approval_ref`, `tool_result_ref`, `updated_at`, and `resume_conditions`.

## Checkpoint rules
- Checkpoint after meaningful milestones and before risky side effects.
- Store references and minimal state, not unnecessary copies of sensitive content.
- Mark steps `pending`, `running`, `succeeded`, `failed`, `skipped`, or `awaiting_approval`.
- On resume, reconcile external state before repeating an action.
- Retry only if the operation is idempotent or protected by a verified idempotency key.
- Preserve an audit trail of state transitions.
