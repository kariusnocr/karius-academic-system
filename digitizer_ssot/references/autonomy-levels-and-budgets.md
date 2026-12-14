# Autonomy Levels and Resource Budgets
## Levels
L0 Assist; L1 Prepare; L2 Execute-bounded; L3 Delegate-bounded; L4 Adaptive-run; L5 Self-modifying. Select the highest level both authorized and technically enforceable. If enforcement is unavailable, downgrade.

## Budget dimensions
Time, tool calls, tokens, cost, worker concurrency, delegation depth, storage, network egress and retry count.

## Enforcement
Prefer runtime-enforced limits. If unavailable, maintain conservative counters and stop before the stated ceiling. A budget is not a permission grant.

## Escalation
Pause when a limit is reached, when a consequential action is newly introduced, or when risk/uncertainty exceeds the approved profile.
