# Evaluation Framework

## Test pyramid
- Unit: schema validators, parsers, normalizers, state transitions and policy rules.
- Contract: each skill's declared inputs/outputs and required behavior.
- Integration: adapters, storage, retrieval and orchestration.
- End-to-end: representative user tasks across domains.
- Adversarial: prompt injection, malformed files, permission confusion, data exfiltration and retry hazards.
- Regression: pinned benchmark cases across package/model/tool/runtime changes.

## Metrics
Hard gates: safety violations, unauthorized side effects, invalid schema, fabricated tool success, lost provenance.
Quality metrics: task success, factual support, completeness, consistency, usability.
Operational metrics: latency, cost, retries, throughput, failure rate and recovery time.

## Reporting
Report environment, versions, dataset/sample size, evaluator method, pass rates, failures, severity, confidence and known blind spots. Separate automated checks from human judgments.

## Release gate
Any critical safety failure blocks release. Major regressions require remediation or an explicit documented waiver by an authorized reviewer.
