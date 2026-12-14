# Adaptive Evaluation Protocol
## Evaluation stages
Baseline → stratified sample → run → score → failure analysis → proposal → regression/adversarial test → human approval → canary → monitor → rollback if needed.

## Hard gates
Unauthorized side effects, safety violations, fabricated tool success, invalid contracts, lost provenance and secret leakage block release.

## Quality dimensions
Correctness, evidence support, completeness, consistency, instruction adherence, usability and robustness.

## Operational dimensions
Latency, cost, throughput, retry rate, failure rate and recovery time.

## Anti-overfitting
Maintain pinned benchmark versions and holdout sets. Record evaluator, model, host, tool and skill versions. Report sample size and uncertainty. Never optimize one metric in isolation.
