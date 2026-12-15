---
name: kas-adaptive-evaluation
description: Evaluate agent and skill performance over time and recommend controlled, evidence-based improvements.
---
# KAS Adaptive Evaluation
## Mission
Turn evaluation evidence into safe improvement proposals without allowing metric optimization to weaken policy or factual quality.

## Evaluation loop
1. Define the task class, user outcome, hard safety gates and measurable quality criteria.
2. Select a versioned benchmark slice representative of the target workload.
3. Capture model, host, tools, prompts, skills, configuration and dataset versions.
4. Evaluate skill, workflow and system levels separately.
5. Compare against a pinned baseline; report sample size, confidence and known blind spots.
6. Cluster failures by root cause: instruction, routing, tool, source, reasoning, memory, output or governance.
7. Propose the smallest reversible change likely to address the root cause.
8. Run regression, adversarial and cross-domain tests before accepting the change.
9. Require human approval for changes to trust, permissions, safety policy or release status.
10. Monitor post-release outcomes and roll back on critical regression.

## Optimization safeguards
- Safety, authorization, provenance and schema validity are hard gates, not tradeable scores.
- Do not optimize solely for speed, brevity, benchmark score or user satisfaction.
- Prevent benchmark leakage and overfitting; maintain holdout cases.
- Separate automated metrics from human judgments.
- Do not modify production skills automatically.

## Output
Return baseline comparison, failure taxonomy, evidence, proposed change, regression results, approval status and rollback trigger.

## 1.3.0 boundary cross-reference
This skill owns longitudinal post-release quality evaluation across Self-Evolution cycles. Delegate in-session bounded retry scoring (`attempt 1..3`) to `kas-adaptive-execution-evaluation`.
