---
name: kas-agent-handoff-contract
description: Validate task handoffs between agents with explicit scope, context, outputs and authority boundaries.
---
# Agent Handoff Contract

## Handoff envelope
Include `handoff_id`, `from_agent`, `to_agent`, `task_id`, `objective`, `scope`, `constraints`, `input_refs`, `required_capabilities`, `expected_outputs`, `acceptance_criteria`, `risk_level`, `permissions`, `deadline`, and `return_format`.

## Rules
- Delegate bounded tasks with testable outputs.
- Transfer only task-relevant context and source references.
- Do not transfer authority the originating agent does not possess.
- Require the receiving agent to acknowledge scope and missing prerequisites.
- Validate returned artifacts against acceptance criteria before integration.
- Escalate conflicts, scope changes and high-impact uncertainty to the controlling agent or user.
