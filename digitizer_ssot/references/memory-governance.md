# Memory Governance
## Memory taxonomy
Working, episodic, semantic, procedural and source-linked knowledge are separate stores with separate retention and access policies.

## Required metadata
`memory_id`, class, content, source, created_at, last_verified_at, confidence, sensitivity, consent_basis, access_scope, retention_until, supersedes and deletion_status.

## Retrieval
Retrieve only when materially relevant. Check freshness and provenance. Distinguish user statements, system observations, third-party claims and inference. Do not turn probabilistic inference into identity fact.

## Lifecycle
Propose → minimize → authorize → persist → verify → retrieve → refresh/supersede → expire/delete. Honor host memory controls and propagate deletion where supported. Report unsupported operations honestly.
