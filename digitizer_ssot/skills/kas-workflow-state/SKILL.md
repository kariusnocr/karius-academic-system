---
name: kas-workflow-state
description: Maintain task status, dependencies, checkpoints, artifacts and resumable execution state.
---
# Workflow State
Represent tasks with stable IDs and statuses: queued, ready, running, waiting_approval, blocked, failed, completed, skipped.
Track dependencies, attempt count, last outcome, artifact refs and checkpoint.
Checkpoint after expensive or consequential steps. Resume from last verified checkpoint, not from assumptions.
Make retries idempotent where possible. Before retrying a side effect, inspect whether it already occurred.
Separate ephemeral task state from persistent user memory.
