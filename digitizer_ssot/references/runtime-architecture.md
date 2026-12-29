# Runtime Architecture and Execution Semantics

## Status
Normative interface guidance for implementations; not a claim that this package includes a running engine.

## Components
- Orchestrator: validates plans and dispatches dependency-ready tasks.
- Scheduler: priority, concurrency, deadlines, retries and backpressure.
- Worker: isolated task executor with explicit capability grants.
- Adapter registry: maps logical capabilities to concrete host tools.
- Event bus: transports lifecycle events with correlation identifiers.
- State store: durable task state, checkpoints and approval decisions.
- Artifact store: immutable source and derived artifacts with hashes.
- Policy engine: evaluates permissions, risk and approval gates.
- Observability: structured logs, metrics and audit events.

## Task state machine
`created → queued → ready → running → (waiting_approval | blocked | completed | failed | cancelled)`
A blocked task may return to `ready` only after its blocking condition is resolved. A failed task may be retried only after classifying the failure and checking idempotency. Terminal states are immutable; corrections create a new attempt or task revision.

## Task envelope
Required fields: `task_id`, `correlation_id`, `goal`, `status`, `created_at`, `inputs`, `expected_outputs`, `risk_class`, `capabilities_required`.
Optional fields: `parent_task_id`, `dependencies`, `deadline`, `idempotency_key`, `attempt`, `checkpoint_ref`, `approval_ref`, `metadata`.

## Delivery semantics
Assume event delivery may be at-least-once. Consumers must deduplicate using event ID or idempotency key. Do not promise exactly-once execution unless the infrastructure provides it. Side-effecting adapters must expose a preflight or dry-run where possible and return a durable operation reference.

## Cancellation and timeout
Cancellation is cooperative and must propagate to child tasks. A timeout does not prove that a side effect did not occur; reconcile operation status before retrying.

## Observability
Record task and correlation IDs, skill versions, model/host identifiers when available, adapter/tool identifiers, start/end timestamps, status, retry reason and artifact hashes. Never log secrets or unnecessary personal data.
