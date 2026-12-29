# Cross-Source Linking and Document Intelligence

## Stable identities
Assign stable IDs to assets and extracted objects. Prefer native identifiers (DOI, ISBN, message ID, commit hash, dataset key) when reliable; otherwise create job-local IDs.

## Relations
- `part_of`: paragraph/page/chapter/slide/file hierarchy.
- `cites`: scholarly reference relationship.
- `mentions`: entity appears in a source.
- `supports` / `contradicts`: claim-evidence relation, with locator and rationale.
- `derived_from`: transformation lineage.
- `same_as`: identity match requiring strong evidence.
- `related_to`: weak association; never imply identity.

## Evidence rules
Every relation should include evidence, confidence/strength and provenance. Avoid entity merging based only on similar names. Preserve disagreements between sources rather than silently reconciling them.

## Trace-back
For every summary claim, provide a path to source asset and locator. If a locator is unavailable, state that limitation.
