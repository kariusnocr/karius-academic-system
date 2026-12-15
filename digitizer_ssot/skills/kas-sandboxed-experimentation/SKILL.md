---
name: kas-sandboxed-experimentation
description: Test candidate skills, plans and workflow changes in isolated, reversible environments before adoption.
---
# KAS Sandboxed Experimentation
## Mission
Reduce deployment risk by testing changes without exposing production data or permissions.

## Experiment protocol
1. State hypothesis, change set, expected benefit and failure modes.
2. Select a representative, minimized and authorized test dataset.
3. Define isolation boundary: filesystem, network, credentials, tools, storage and runtime.
4. Disable external side effects by default; use mocks or dry-run adapters.
5. Pin model, host, tool, skill, schema and dataset versions.
6. Execute baseline and candidate under equivalent conditions.
7. Compare quality, safety, latency, cost and failure behavior.
8. Test rollback, cancellation, retries and malformed/adversarial inputs.
9. Record deviations and limits of the sandbox.
10. Submit evidence for human release decision.

## Rules
- A sandbox is not secure merely because it is named sandbox.
- Never copy production secrets into experiments.
- Network access and external writes remain disabled unless explicitly authorized.
- Passing sandbox tests does not prove production readiness.
## Output
Experiment spec, isolation controls, baseline/candidate results, risk findings, reproducibility bundle and recommendation.
