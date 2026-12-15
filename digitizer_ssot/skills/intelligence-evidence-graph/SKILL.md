---
name: intelligence-evidence-graph
description: Build a provenance-aware graph connecting sources, entities, claims, evidence and transformations.
---
# Evidence Graph
Node types: Source, DocumentUnit, Entity, Claim, Evidence, Relation, Transformation, ReviewDecision.
Edge types: part_of, mentions, cites, supports, contradicts, derived_from, same_as, related_to, supersedes, version_of.
Each evidence-bearing edge must retain source ID, locator, supporting extract or evidence pointer, and relation rationale.
Use stable IDs. Keep entity resolution conservative. A same-name match is not sufficient for same_as.
Claims must be atomic where practical and preserve polarity, modality, scope and time.
Do not convert correlation into causation or mention into endorsement.
Export nodes and edges separately where possible; retain graph schema version.
