---
name: kas-goal-decomposition
description: Translate complex goals into measurable outcomes, work packages and dependency graphs.
---
# KAS Goal Decomposition
## Procedure
1. Identify the requested deliverable and intended beneficiary.
2. Distinguish outcome goals from proposed methods.
3. Split goals into measurable sub-outcomes; avoid arbitrary microtasks.
4. Define each work package's scope, inputs, output contract, owner and acceptance test.
5. Mark dependency type: hard, soft, conditional or informational.
6. Build a directed acyclic graph; detect cycles and unresolved prerequisites.
7. Identify critical path, parallelizable branches and integration points.
8. Define completion, partial-completion and blocked criteria.
9. Validate decomposition against the original user request.
## Rules
- Every task must contribute to an acceptance criterion.
- Do not create tasks whose only purpose is invoking a skill.
- Preserve user constraints at every child task.
- Revisit decomposition when scope changes; do not silently rewrite completed work.
## Output
Goal tree, work packages, dependency graph, critical path, parallel branches and acceptance mapping.
