---
name: digitizer-canonical-ir
version: 2.2.0
description: Portable IR management for KAS Digitizer Studio. Invoke as a focused specialist during multimodal academic digitization.
---


# Canonical Document IR

## Purpose
Create, validate, serialize and migrate the `.digitizer.json` interchange format.

## Rules
1. Use `schemas/digitizer-ir-v2.2.schema.json` as the starter contract in this package.
2. Preserve raw source text and normalized text separately when normalization or correction changes characters.
3. Give stable IDs to document, assets, pages/segments and blocks.
4. Every block must carry provenance: asset, page/frame/time locator where available, extraction engine and transformation history.
5. Preserve reading order explicitly; do not rely on JSON array order alone.
6. Preserve source page numbering separately from PDF physical page index.
7. Store confidence as raw engine score plus engine identity; do not compare raw scores across engines as if calibrated.
8. Record human decisions with actor role, timestamp, previous value, approved value and rationale where available.
9. Never silently drop unsupported structures. Preserve them as typed `unknown`/`other` blocks with source references and warnings.
10. Validate before and after migration or serialization.

## Migration
- Never overwrite the only copy of an older IR.
- Record source schema version, target version, migration tool/version and migration warnings.
- A migration must be deterministic and testable.
- Reject lossy migration unless the user explicitly accepts it.

## Output
A valid `.digitizer.json`, validation report and migration/audit record.
