---
name: kas-adaptive-execution-evaluation
version: 1.3.0
description: Score each in-session adaptive attempt against acceptance criteria, maintain a bounded iteration log, and enforce early-stop conditions.
---

# KAS Adaptive Execution Evaluation

## Mission
Evaluate each in-session execution attempt against explicit acceptance criteria (`FPR`, schema compliance, factual grounding, coverage accuracy, and boundary integrity) to decide whether to complete, adapt, offer an alternative, or stop.

## Boundary
- Owns **in-session** bounded iteration evaluation (`attempt <= 3`, `adaptive-diagnostics-v1.schema.json`).
- Distinct from `kas-adaptive-evaluation`, which owns longitudinal post-release optimization across Self-Evolution cycles.

## Per-Iteration Record
Record concisely for each pass:
- `attempt` (`1..3`) and distinct `strategy_id`
- `obstacle_hypothesis` and verified evidence
- `prompt_or_workflow_change`
- `observed_result` and acceptance `score` (`0.0..1.0`)
- `decision`: `completed | retry_materially_different | offer_alternative | clarify | stop_boundary | stop_budget`

## Early-Stop Invariants
Stop immediately when:
1. All acceptance criteria pass;
2. A mandatory safety/platform boundary or Stage 2 hard gate applies;
3. Required permissions or host tools cannot be supplied; or
4. Attempt 3 has completed (report remaining gaps transparently).
