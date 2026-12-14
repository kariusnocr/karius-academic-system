# Knowledge Model and Evidence Graph

## Core entities
- Source: origin, version, access, hash and acquisition metadata.
- Unit: page, section, paragraph, slide, frame, timestamp, cell, symbol or record.
- Entity: person, organization, place, work, concept, event or dataset entity.
- Claim: atomic proposition with subject, predicate, object, polarity, modality, scope and time.
- Evidence: exact extract or pointer with source locator and context.
- Relation: typed edge with rationale and evidence.
- Transformation: operation and lineage from inputs to outputs.
- ReviewDecision: human decision and rationale.

## Graph integrity
Every claim-to-evidence edge must identify a source and locator. Generated summaries are derived artifacts, not primary evidence. Preserve provenance through graph export and subsequent transformations.

## Entity resolution
Use stable external IDs where available. Otherwise require multiple corroborating attributes. Keep uncertain matches as candidate links rather than merging.

## Versioning
Version graph schema independently from skill pack and canonical IR. Migrations require field mapping, examples, validation and a change log.
