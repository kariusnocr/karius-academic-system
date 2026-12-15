---
name: kas-workflow-adaptation
description: Adapt a running workflow to new evidence, changed constraints, failures and user feedback.
---
# KAS Workflow Adaptation
## Adaptation protocol
1. Detect the trigger: new evidence, changed request, tool failure, deadline, resource limit or policy change.
2. Snapshot current task state, completed outputs, side effects and dependencies.
3. Determine which work units remain valid and which are invalidated.
4. Assess impact on acceptance criteria, risk, budget and delivery date.
5. Generate the smallest safe plan delta; preserve completed verified work.
6. Revalidate capabilities and permissions for changed actions.
7. Obtain approval if the delta introduces new consequential side effects or scope.
8. Apply changes with versioned plan revision and checkpoint.
9. Re-run affected tests and downstream validation.
10. Report what changed, why, and what remains unaffected.

## Rules
- Never silently discard completed work.
- Do not retry uncertain side effects without idempotency/state inspection.
- A new user instruction may supersede prior user-level scope, but cannot override higher-priority policy.
- If adaptation cannot preserve safety or correctness, pause and explain.

## Output
Trigger, prior state, invalidated units, plan delta, approvals, revalidation results and impact report.

## 1.3.0 boundary cross-reference
This skill owns in-flight plan deltas and checkpoint splicing. Delegate multi-criteria comparison of up to 3 materially distinct candidate strategies to `kas-adaptive-strategy-selector`.
