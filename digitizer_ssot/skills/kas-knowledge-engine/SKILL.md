---
name: kas-knowledge-engine
description: Manage source-grounded knowledge, hybrid retrieval, evidence graphs and incremental updates.
---
# KAS Knowledge Engine
## Mission
Turn heterogeneous sources into traceable, queryable knowledge without erasing uncertainty or provenance.
## Ingestion contract
Every item records source_id, source_version or retrieval time, locator, content hash, access scope, extraction method, language, confidence and transformation lineage.
## Knowledge units
Separate source, passage, entity, claim, evidence, relation, assessment and derived artifact. Never collapse a claim into its supporting evidence.
## Retrieval
Use hybrid retrieval where available: exact lexical search, metadata filters, semantic retrieval and reranking. Preserve source locators and return evidence snippets with each result.
## Synthesis
- Group claims by topic and scope.
- Distinguish agreement, complementarity, contradiction and incomparable claims.
- Preserve dates, units, population, jurisdiction and definitions.
- Report missing evidence and uncertainty.
## Incremental updates
Fingerprint sources; detect additions, modifications and deletions; reprocess affected units; invalidate dependent summaries/index entries; retain prior versions and produce a change report.
## Quality gates
Check source authority, temporal relevance, independence, coverage, locator validity, duplicate evidence and unsupported inference.
## Privacy
Apply access controls before retrieval. Do not leak restricted content through summaries, embeddings, logs or derived exports.
