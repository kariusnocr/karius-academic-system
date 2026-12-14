# Platform-Neutral Tool Interface Contract

## Purpose
Define behaviors the agent needs without prescribing tool names, APIs, protocols or vendors.

## Logical operations

| Operation | Input concept | Output concept | Side effect |
|---|---|---|---|
| inspect asset | asset reference | metadata, type, size, access | none |
| read asset | asset reference, bounded range | bytes/text/rendered content | none |
| render media | asset, page/time/region | image/audio/video view | temporary output |
| extract text | asset/region, language hints | text blocks, order, locators, engine metadata | job artifacts |
| transcribe audio | audio range, language/variety | segments, timestamps, speaker hypotheses | job artifacts |
| write artifact | path/name, bytes/content | confirmed output reference | file creation |
| validate IR | IR object/file, schema | errors/warnings/report | none |
| checkpoint job | job state | durable checkpoint reference | persistent write |
| review item | source + candidate | approved/rejected/edit/defer decision | review event |
| build document | validated IR, format/options | artifact reference and validation | file creation |

## Adapter rules
- Discover host tools and their schemas before calling them.
- Map exact host tool names to these logical operations in an adapter note.
- Pass only arguments accepted by the host tool schema.
- Preserve tool-returned paths and identifiers exactly.
- Never fabricate a successful result.
- If no tool exists for an operation, mark it unavailable and use a safe fallback or stop.

## Suggested adapter metadata
An adapter may document:
- host/platform name and version;
- actual tool identifiers and schemas;
- supported file types and size limits;
- local vs remote processing;
- language/model coverage;
- output location and permission model;
- known limitations and tested version/date.

Adapters are optional. The core skill pack must remain usable without them.


## Additional optional capabilities in 2.3
- `language.identify`: identify language/script at document, region or block level.
- `table.extract`: return cells, coordinates, spans, headers and units.
- `formula.extract`: return math markup with source evidence.
- `privacy.inspect`: identify candidate sensitive regions.
- `privacy.redact`: create and verify a redacted derivative.
- `evaluation.score`: compare extraction to approved ground truth using documented normalization.

These are logical capability labels only. Map them to actual host tools; never call them by name unless the host exposes a matching tool.
