# Orchestration Patterns

## Sequential pipeline
Use when each step depends on the previous output: intake → parse → analyze → review → publish.

## Parallel fan-out / fan-in
Use for independent sources, independent research questions or independent quality reviews. Define output schemas and merge rules before launching.

## Supervisor-specialist
A coordinator assigns bounded work to specialists and integrates results. Use when tasks require distinct expertise.

## Human-in-the-loop
Pause at approval gates for irreversible, public, financial, privacy-sensitive or high-impact decisions.

## Event-driven / incremental
Resume when a source changes, a job completes or a dependency becomes available. Do not create persistent automation without user authorization.

## Recovery
Checkpoint before expensive steps and after verified outputs. Retry idempotently; inspect state before repeating side effects.
