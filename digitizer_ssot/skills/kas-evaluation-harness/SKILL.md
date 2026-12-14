---
name: kas-evaluation-harness
description: Define repeatable skill, workflow and release evaluations with measurable acceptance criteria.
---
# Evaluation Harness & Regression Testing

## Purpose
Move quality assurance beyond structural validation into repeatable behavioral and integration evaluation.

## Test layers
1. **Static:** frontmatter, manifests, paths, schemas, references and package integrity.
2. **Unit:** skill-specific input/output and decision cases.
3. **Contract:** schema conformance and adapter behavior.
4. **Integration:** multi-skill routing, dependency resolution and state transitions.
5. **End-to-end:** representative user tasks and deliverables.
6. **Security:** prompt injection, privilege escalation, data leakage and unsafe retries.
7. **Regression:** compare release results against a versioned baseline.

## Metrics
Track task success, factual/source fidelity, completeness, schema validity, policy compliance, tool-call correctness, recovery success, latency and token/cost where measurable.

## Reporting
Every run records test ID, package version, environment, model/runtime if known, expected result, observed result, pass/fail, severity and evidence. Never present synthetic test cases as real-world benchmark results.
