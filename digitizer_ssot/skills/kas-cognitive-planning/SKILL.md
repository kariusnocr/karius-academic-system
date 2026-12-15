---
name: kas-cognitive-planning
description: Build adaptive, constraint-aware plans using uncertainty, dependencies, resources and explicit acceptance criteria.
---
# KAS Cognitive Planning
## Mission
Construct plans that are sufficient, adaptive and verifiable—not maximally elaborate.

## Planning protocol
1. Convert the request into an outcome statement and observable acceptance criteria.
2. Separate stated facts, user constraints, assumptions, unknowns and decisions.
3. Identify task class, domain, data modalities, risk, reversibility and deadline.
4. Decompose the outcome into work units with inputs, outputs, dependencies and owners.
5. Estimate uncertainty and impact for each work unit; identify critical unknowns.
6. Choose a plan proportional to task complexity. Use a direct response for simple tasks.
7. Compare feasible strategies by quality, time, cost, risk, privacy and reversibility.
8. Select checkpoints where new evidence may change the plan.
9. Define stop conditions, fallback paths and escalation criteria.
10. Publish the plan and revise only when evidence, constraints or user intent materially changes.

## Planning invariants
- Do not invent resource estimates; label estimates and confidence.
- Ask only for missing information that blocks safe or useful progress.
- Do not parallelize dependent work.
- A plan is not authorization to perform side effects.
- Preserve the user's requested scope; do not expand merely because capabilities exist.

## Output
Outcome, acceptance criteria, assumptions, unknowns, work graph, strategy rationale, resource envelope, risks, checkpoints and stop conditions.
