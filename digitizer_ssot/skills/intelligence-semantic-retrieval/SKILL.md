---
name: intelligence-semantic-retrieval
description: Design traceable lexical and semantic retrieval over document collections.
---
# Semantic Retrieval
1. Preserve document hierarchy and source locators when chunking.
2. Use structure-aware chunks; avoid splitting tables, quotations, equations or paragraphs arbitrarily.
3. Store lexical terms and semantic embeddings as separate index layers when supported.
4. Record embedding model/version, dimensions, chunk strategy and index timestamp.
5. Use hybrid retrieval where possible: lexical precision plus semantic recall.
6. Rerank only with available tools; do not claim reranking if absent.
7. Return evidence passages with source title, version and locator, not just generated answers.
8. Detect stale index entries after source changes.
9. Apply access controls before retrieval; do not leak restricted source text through search.
10. Report retrieval coverage and known blind spots.
