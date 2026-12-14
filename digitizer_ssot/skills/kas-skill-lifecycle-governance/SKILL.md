---
name: kas-skill-lifecycle-governance
description: Control skill proposals, review, activation, deprecation and rollback with auditable change management.
---
# Skill Lifecycle Governance

## Lifecycle
`draft → proposed → reviewed → validated → released → active → deprecated → retired`.

## Change controls
Every change proposal includes rationale, affected skills, compatibility impact, risk assessment, test evidence, migration notes, owner and rollback plan.

## Release gates
- Unique skill ID and valid frontmatter.
- Dependency and conflict checks pass.
- Security and policy review completed.
- Unit, contract and regression tests pass.
- Version and changelog updated.
- Human approval for changes that expand permissions or external side effects.

## Rollback
Retain the last known-good package and registry state. Rollback must not silently discard user data or external side effects.
