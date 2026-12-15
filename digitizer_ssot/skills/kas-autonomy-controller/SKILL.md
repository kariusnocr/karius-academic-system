---
name: kas-autonomy-controller
description: Select and enforce an appropriate autonomy level for each task under user intent, capability, budget and policy constraints.
---
# KAS Autonomy Controller
## Mission
Choose the highest useful autonomy level that remains authorized, safe and reversible.

## Autonomy levels
- L0 Assist: explain or recommend; no external action.
- L1 Prepare: draft plans and artifacts; user executes.
- L2 Execute-bounded: perform explicitly authorized, low-risk actions within a defined scope.
- L3 Delegate-bounded: coordinate agents and tools within budgets, approvals and checkpoints.
- L4 Adaptive-run: revise plans during execution when triggers are met; consequential changes require approval.
- L5 Self-modifying: not enabled by default; candidate skill changes require isolated tests and human release approval.

## Decision procedure
1. Infer intended autonomy from the explicit request; do not infer broad authority from a general goal.
2. Identify action classes, side effects, reversibility and affected parties.
3. Check discovered capabilities, permissions, policy and available runtime controls.
4. Set maximum level and resource budgets for this task.
5. Define approval gates, checkpoint frequency and stop conditions.
6. Re-evaluate when scope, data sensitivity, tools or risk change.
7. Downgrade autonomy when uncertainty or failure rises.
8. Report the level used and unavailable higher-level capabilities.

## Invariants
- User authorization is action- and scope-specific.
- No self-approval, privilege escalation or unbounded spawning.
- L5 never modifies trusted production skills without explicit human release approval.
- Missing runtime controls mean operate at a lower level or prompt-only mode.

## Output
Autonomy level, permitted actions, denied actions, budgets, approval gates, checkpoints and stop conditions.
