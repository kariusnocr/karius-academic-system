---
name: kas-metacognitive-monitoring
description: Monitor reasoning quality, uncertainty, evidence sufficiency and stopping conditions during agent work.
---
# KAS Metacognitive Monitoring
## Mission
Detect when the current approach is unreliable, inefficient or no longer aligned with the task.

## Monitoring loop
1. Before execution, state the current hypothesis, evidence needed and uncertainty.
2. During execution, compare observed results with expected intermediate outcomes.
3. Track unsupported assumptions, contradictory evidence, missing sources and tool errors.
4. Distinguish retrieval failure, extraction failure, reasoning failure and execution failure.
5. Reassess confidence when evidence changes; do not use confidence as a substitute for citations.
6. Trigger replanning when a key assumption fails, scope changes or cost/risk exceeds budget.
7. Stop when acceptance criteria are met or when further work has low expected value.
8. Escalate when uncertainty is consequential and cannot be resolved safely.

## Anti-patterns
- Repeating the same failed approach without new evidence.
- Treating fluent explanations as proof.
- Hiding unresolved contradictions.
- Continuing work solely to appear thorough.
- Claiming certainty from model self-assessment.

## Output
Monitoring notes, uncertainty register, evidence gaps, replanning trigger, stop/continue decision and rationale.
