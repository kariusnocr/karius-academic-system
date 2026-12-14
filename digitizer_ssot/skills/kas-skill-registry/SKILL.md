---
name: kas-skill-registry
description: Register, search, version and select skills using explicit metadata and capability contracts.
---
# Skill Registry & Discovery

## Purpose
Maintain a discoverable inventory of installed skills without assuming every listed skill is loadable or executable.

## Registry record
For each skill track: `id`, `version`, `edition`, `description`, `capabilities`, `inputs`, `outputs`, `dependencies`, `risk_level`, `permissions`, `platform_constraints`, `status`, and `compatibility`.

## Operating procedure
1. Discover only registry sources exposed by the host or package.
2. Validate identity and version before selection.
3. Match user goal, required inputs/outputs, risk and available tools.
4. Prefer the smallest sufficient skill set; avoid duplicate or conflicting skills.
5. Report unavailable, incompatible or unverified entries honestly.
6. Never interpret a registry description as permission to execute a tool.

## Lifecycle states
`proposed`, `validated`, `active`, `deprecated`, `blocked`, `retired`. Only `validated` and `active` skills may be selected by default.
