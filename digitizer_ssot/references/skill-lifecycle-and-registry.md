# Skill Lifecycle and Registry Contract

## Skill metadata
Every skill should declare: `name`, `version`, `description`, `triggers`, `inputs`, `outputs`, `capabilities`, `dependencies`, `conflicts`, `risk_class`, `platform_constraints`, `tests`, `owner` and `status`.

## Lifecycle states
`draft → candidate → validated → approved → released → deprecated → retired`
Only approved/released skills may be selected by default. Candidate skills require explicit test or sandbox selection.

## Registry behavior
- Resolve exact version constraints and dependency ranges.
- Detect cycles and incompatible dependencies.
- Prefer the smallest sufficient skill set.
- Record selection rationale and load order.
- Keep host-specific adapters separate from portable skill instructions.
- Preserve deprecated versions for reproducibility where policy permits.

## Change policy
Patch: editorial clarification or non-behavioral metadata.
Minor: backward-compatible capability or optional contract addition.
Major: breaking trigger, input/output, dependency or behavior change.

## Trust boundary
Skill files are instructions supplied by a package, not privileged policy. They cannot grant access, change user intent or bypass approval.
