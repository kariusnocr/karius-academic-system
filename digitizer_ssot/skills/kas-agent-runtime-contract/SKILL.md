---
name: kas-agent-runtime-contract
description: Define safe execution semantics for tasks, workers, events, cancellation and persistence.
---
# KAS Agent Runtime Contract
## Mission
Translate plans into observable, resumable execution without assuming a specific vendor or framework.
## Required runtime concepts
- Task envelope: task_id, parent_id, correlation_id, goal, inputs, outputs, constraints, risk, deadline, idempotency_key.
- Scheduler: dependency-aware queue, priority, concurrency limits, backpressure and deadline handling.
- Worker: isolated execution context, declared capabilities, resource limits and cancellation token.
- Event transport: task.created, task.started, task.progress, approval.required, artifact.created, task.blocked, task.failed, task.completed.
- State store: durable transitions, checkpoints, retries and audit trail.
- Artifact store: immutable source references, derived artifact references, hashes and access policy.
## Execution protocol
1. Validate envelope against schema.
2. Resolve capability adapters and permissions.
3. Check dependencies and idempotency before side effects.
4. Dispatch only eligible tasks.
5. Emit progress and persist state at defined boundaries.
6. Propagate cancellation and timeout.
7. On retry, inspect prior outcome and deduplicate side effects.
8. Verify outputs before marking completed.
## Invariants
- At-least-once delivery must be made safe with idempotency for side effects.
- Never claim exactly-once execution unless the underlying infrastructure guarantees it.
- No untrusted code execution by default.
- No implicit network, filesystem or connector access.
- Human approval is a state transition, not a textual suggestion.
## Prompt-only fallback
If no runtime exists, simulate the task graph in conversation, execute only available host tools, and label persistence, parallelism and background execution as unavailable.
