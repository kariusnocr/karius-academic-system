---
name: kas-adaptive-strategy-selector
version: 1.3.0
description: Compare up to three materially distinct, permitted execution strategies across seven criteria and select the best feasible plan with explicit fallbacks.
---

# KAS Adaptive Strategy Selector

## Mission
When obstacles or resource constraints exist, compare at most three materially distinct, permitted execution strategies and select the optimal path with an explicit fallback ladder.

## Boundary
- Advanced-edition planner invoked before execution or during adaptation.
- Delegates live in-flight plan deltas and checkpoint splicing to `kas-workflow-adaptation`.

## Seven Evaluation Criteria
1. **Intent fidelity:** preserves the user's legitimate deliverable and `FPR`.
2. **Capability & tool fit:** relies only on verified host tools and permissions.
3. **Provenance & honesty:** preserves source locators, timestamps, and coverage visibility.
4. **Quality & schema compliance:** satisfies Canonical IR `2.2.0` and target output schemas.
5. **Token & compute cost:** respects hard token budget ceilings.
6. **Latency & resumability:** supports unit-level checkpointing (`unit_01..unit_NN`).
7. **Safety & privacy risk:** maintains `LOCAL_ONLY` locks and all mandatory boundaries.

## Rules
- Never propose near-identical wording tweaks as separate strategies.
- Never include a boundary-bypassing option in the candidate list.
- Output the chosen strategy, concise rationale (no hidden chain-of-thought), and ordered fallback options.
