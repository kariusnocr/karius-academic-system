---
name: intelligence-incremental-ingestion
description: Detect source changes and safely update derived indexes, graphs and outputs without reprocessing unchanged content.
---
# Incremental Ingestion
1. Fingerprint source bytes with cryptographic hashes when permitted; otherwise use stable metadata and label it heuristic.
2. Track source version, modified time, ETag/commit ID/connector version where available.
3. Classify units as added, modified, removed, unchanged or unknown.
4. Reprocess modified units and dependent objects: chunks, embeddings, claims, citations, graph edges and exports.
5. Tombstone removed units while retaining historical lineage; do not erase history automatically.
6. Detect renames/moves separately from content changes where stable IDs permit.
7. Invalidate stale retrieval indexes and cached summaries.
8. Generate a change report with affected source units and downstream artifacts.
9. If comparison cannot be trusted, perform full re-ingestion or explicitly mark partial confidence.
10. Never overwrite prior source versions or outputs without authorization.
