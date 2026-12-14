---
name: kas-evaluation-engine
description: Evaluate skill, workflow and system performance using reproducible tests and evidence.
---
# KAS Evaluation Engine
## Mission
Measure whether skills and workflows reliably satisfy explicit acceptance criteria.
## Evaluation levels
1. Skill: instruction compliance, contract correctness, edge cases and refusal/fallback behavior.
2. Workflow: task completion, dependency handling, tool selection, provenance, recovery and approval behavior.
3. System: reliability, latency, cost, throughput, safety events and user acceptance.
## Benchmark design
Each case includes case_id, task, fixtures, expected properties, prohibited behaviors, scoring rubric, severity and version metadata. Prefer property-based assertions for outputs that can vary legitimately.
## Scoring
Report pass/fail per hard gate and separate weighted quality scores. Never let a high average hide a critical safety failure. Include confidence, sample size and evaluator identity/method.
## Regression
Run the same pinned cases before and after a skill/model/tool/runtime change. Compare deltas and investigate regressions before release.
## Anti-gaming
Use hidden holdout cases, adversarial inputs and independent review. Do not tune solely against public examples.
## Output
Evaluation report: versions, environment, coverage, hard-gate results, scores, failures, severity, reproducibility instructions and release recommendation.
