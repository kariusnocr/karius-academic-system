# Skill Factory Specification

## Input brief
Problem, intended users/agents, trigger examples, non-goals, target platforms, required tools, data sensitivity and expected artifacts.

## Generated package
- Skill instruction file with valid frontmatter.
- Metadata and capability declaration.
- References for long procedures.
- Input/output schemas where machine exchange is expected.
- Positive, negative, edge and adversarial tests.
- Changelog and compatibility notes.

## Static checks
Validate file naming, required sections, metadata completeness, links, JSON schemas, duplicate skill names, dependency resolution, cycles, forbidden secret patterns and unsupported tool assumptions.

## Review
Human review must examine necessity, overlap, scope, safety, evidence quality, portability and maintainability. Generated code or scripts must be reviewed and tested separately.

## Release
Assign semantic version, update registry and manifest, generate checksums, produce release notes and retain rollback instructions.
