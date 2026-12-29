# Architecture and Data Contract

## Layering
1. UI: Flutter/Dart review, job monitor and document viewer.
2. Orchestration: job planning, scheduling and state transitions.
3. Core: Rust is a suitable home for deterministic IR validation, serialization, hashing and format-independent transforms.
4. Workers: Python is suitable for OCR/HTR/ASR/VLM ecosystems and model integration.
5. Storage: source assets, immutable extraction artifacts, canonical IR, checkpoints and exports.

This is a recommended target architecture, not a claim that the current codebase already implements it.

## Boundary contract
- Workers should exchange versioned JSON messages or another explicitly versioned IPC contract.
- Do not pass unbounded binary media through JSON; use managed file/object references and hashes.
- Validate every message at process boundaries.
- Include correlation ID, job ID, unit ID, schema version and cancellation semantics.
- Keep UI responsive: CPU/GPU-heavy tasks must not run on the Flutter UI isolate.

## Portable IR principles
- Stable IDs and deterministic ordering.
- Explicit document, asset, page/segment and block hierarchy.
- Raw text distinct from normalized/corrected text.
- Source provenance and transformation history.
- Confidence metadata namespaced by engine.
- Typed structures for paragraphs, headings, tables, figures, equations, footnotes, citations and transcript segments.
- Unknown structures preserved with warnings, not discarded.

## Versioning
- Skill pack version and IR schema version are independent.
- Patch: clarifications/non-breaking metadata.
- Minor: additive optional fields.
- Major: incompatible structural changes.
- Migration must be deterministic, reversible where feasible, and produce a report.
