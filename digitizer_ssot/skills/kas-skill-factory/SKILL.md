---
name: kas-skill-factory
description: Design, generate, validate, test and package candidate skills under governance.
---
# KAS Skill Factory
## Mission
Create maintainable, portable skill modules with explicit contracts and test evidence.
## Lifecycle
1. Intake: identify user goal, intended agent/platform, scope and non-goals.
2. Specification: define triggers, inputs, outputs, dependencies, risks, permissions and acceptance criteria.
3. Design: check registry for overlap; choose whether to add, extend, split or merge a skill.
4. Generation: create concise SKILL.md plus references, schemas, examples and tests as needed.
5. Static validation: frontmatter, required sections, links, paths, JSON/YAML validity, naming and duplicate IDs.
6. Dependency review: resolve dependency graph and detect cycles/conflicts.
7. Security review: prompt injection, privilege escalation, exfiltration, destructive actions and unsafe execution.
8. Testing: unit, integration, adversarial and regression cases.
9. Human approval: candidate remains untrusted until explicit approval.
10. Release: version, changelog, manifest, checksums and rollback plan.
## Rules
- Never silently overwrite a trusted skill.
- Never generate hidden instructions or claim compatibility without tests.
- Keep platform-specific adapters separate from portable logic.
- Preserve provenance of generated content and source references.
## Output
Return candidate package, validation report, test report, dependency changes, risk assessment and release notes.
