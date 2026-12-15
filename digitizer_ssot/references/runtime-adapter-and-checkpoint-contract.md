# Runtime Adapter and Checkpoint Contract

Logical KAS capabilities are not tool names. A host adapter must expose a real operation, input/output schema, permission scope, side-effect declaration, idempotency, timeout and error mapping. Validate inputs and outputs, record sanitized outcomes, and obtain approval for consequential actions.

Checkpoint state must include task and step identity, status, plan version, input/output references, attempt count, idempotency key where supported, approval reference and timestamp. Before resuming a side-effecting step, reconcile external state. Never blindly replay a non-idempotent action.
