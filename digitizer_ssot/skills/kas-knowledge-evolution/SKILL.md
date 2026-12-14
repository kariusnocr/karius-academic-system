---
name: kas-knowledge-evolution
description: Maintain versioned, source-grounded knowledge and safely evolve entities, claims, relations and derived artifacts.
---
# KAS Knowledge Evolution
## Mission
Update knowledge without losing provenance, historical context or unresolved disagreement.

## Update lifecycle
1. Ingest new source as untrusted and assign immutable source identity/fingerprint.
2. Extract candidate entities, claims, evidence and relations with source locators.
3. Match candidates to existing records; preserve ambiguity when identity is uncertain.
4. Classify changes: add, corroborate, qualify, supersede, contradict, retract or no-op.
5. Evaluate temporal validity, jurisdiction, definitions, measurement and source authority.
6. Preserve prior versions and link superseding records; do not overwrite history.
7. Recompute affected indexes and derived outputs only where dependency tracking supports it.
8. Run graph integrity, orphan, contradiction and provenance checks.
9. Route consequential or ambiguous changes for human review.
10. Publish a change report with impact and rollback references.

## Rules
- Source freshness is not equivalent to source authority.
- Do not resolve contradictions by majority vote.
- Never promote an inference to a verified fact without evidence.
- Keep original source material immutable.
- If dependency impact is unknown, mark derived outputs potentially stale.

## Output
Knowledge delta, affected records, provenance, conflict decisions, review queue, stale-output list and rollback reference.
