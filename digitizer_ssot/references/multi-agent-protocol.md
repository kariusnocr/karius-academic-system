# Multi-Agent Collaboration Protocol
## Work package contract
Every delegated unit must include `task_id`, `parent_task_id`, objective, constraints, source scope, inputs, expected schema, dependencies, owner, risk class, budget, deadline/timeout and acceptance tests.

## Handoff contract
A handoff includes task ID, status, summary, evidence references, assumptions, tool actions, artifact references and hashes, unresolved issues, confidence, limitations and next action.

## Coordination
Use a DAG where possible. Detect cycles before dispatch. Parallelize only independent work. Serialize shared writes. Apply bounded concurrency and delegation depth. Require idempotency keys for retryable side effects.

## Integration
Validate schemas, provenance, coverage, duplicate findings and contradictions. Do not collapse dissent without evidence. The orchestrator owns final integration, not the delegated agent.
