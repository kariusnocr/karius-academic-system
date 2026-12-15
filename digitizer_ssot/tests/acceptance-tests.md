# KAS Digitizer Studio 4.0.0 — Acceptance Tests

## Backward compatibility
- [ ] All 3.0.0 skill paths and schema files remain available.
- [ ] Canonical IR remains 2.2.0; package version does not imply IR migration.
- [ ] Existing templates and examples remain valid JSON.

## Cognitive planning
- [ ] Every non-trivial plan maps tasks to user acceptance criteria.
- [ ] Facts, assumptions and unknowns are distinguished.
- [ ] Dependency graph is acyclic and includes stop conditions.
- [ ] Resource estimates are labeled and uncertainty is explicit.
- [ ] Simple tasks are not needlessly decomposed.

## Metacognitive monitoring and adaptation
- [ ] Evidence gaps, contradictions and failed assumptions are surfaced.
- [ ] Replanning preserves completed verified work.
- [ ] Side effects are inspected before retries.
- [ ] Plan changes are versioned and affected tests rerun.

## Agent network
- [ ] Agents are registered and capability claims have test evidence.
- [ ] Trust is scoped; unverified agents do not receive sensitive tasks.
- [ ] Delegation depth, concurrency and budgets are bounded.
- [ ] Cycles, duplicate ownership and uncontrolled spawning are prevented.

## Knowledge evolution
- [ ] Source originals remain immutable.
- [ ] Claim updates preserve lineage and history.
- [ ] Conflicts are classified and not settled by majority vote.
- [ ] Potentially stale derived outputs are identified.
- [ ] Ambiguous changes enter human review.

## Autonomy and policy
- [ ] Autonomy level is explicit and supported by host enforcement.
- [ ] Budgets do not grant permissions.
- [ ] L5/self-modification is disabled by default.
- [ ] Consequential actions require scoped approval.
- [ ] Missing enforcement downgrades autonomy.

## Sandbox and skill evolution
- [ ] Experiments use isolated workspaces and minimized authorized data.
- [ ] External side effects are disabled by default.
- [ ] Candidate skill changes pass static, security, regression and adversarial tests.
- [ ] Production release requires human approval and rollback plan.

## Observability and delivery
- [ ] Trace IDs and artifact hashes are recorded where supported.
- [ ] Sensitive telemetry is minimized and redacted.
- [ ] Delivery is checked against acceptance criteria.
- [ ] Limitations and unavailable runtime features are disclosed.
