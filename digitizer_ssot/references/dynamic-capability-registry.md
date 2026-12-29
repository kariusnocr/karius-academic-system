# Dynamic Capability Registry
## Registry record
Each capability record should contain: logical capability, exact host identifier, host/provider, version, input schema, output schema, permission scope, side-effect class, limits, availability, discovery timestamp, compatibility and fallback.

## Lifecycle
Discover → validate schema → authorize → rank → bind → execute → verify → record. Refresh on session changes, permission changes, tool errors or explicit user request.

## Fail-closed behavior
Unknown schema, ambiguous permission or unavailable capability means do not invoke. Use an approved fallback or report a blocker. Never infer callable identifiers from logical labels.
