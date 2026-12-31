# ADR-009: KAS v1.3.0 — HippoRAG 2 Single-File Associative GraphRAG, Late-Interaction Reranker, HLC + Merkle-DAG Multi-Device Sync & ASI06 Poisoning Quarantine, Evo-Memory Prompt-Cache Resource Template, Obsidian Bases/Canvas & RO-Crate 1.1 Export, and LOC <= 650 Ratchet

- **Status:** Accepted
- **Date:** 2026-12-31
- **Version:** `1.3.0`
- **Related:** [`docs/architecture/KAS_ARCHITECTURE.md`](../architecture/KAS_ARCHITECTURE.md), `ADR-001`, `ADR-002`, `ADR-003`, `ADR-004`, `ADR-005`, `ADR-006`, `ADR-007`, `ADR-008`

---

## 1. Context

`KAS v1.2.0` (`ADR-008`) established publication-grade OMML v2 equations, lazy permissive OCR/Math adapters with a page-level PDF hybrid router, SQLite `translation_memory`, slide-transcript alignment, local OpenAlex `citation_edges`, 16 output formats with `16/16` QA verifiers, Tier W2 Playwright web research, and the one-way `CC <= 15` complexity ratchet. Advancing Karius Academic System to `KAS v1.3.0` (`Gate 3`) addresses six remaining architectural frontiers for high-recall associative scholarly retrieval, resilient multi-device experience synchronization, interoperable knowledge workspaces, and sustained code modularity:

1. **Multi-Hop Associative Recall Without External Graph Servers:** Classical hybrid BM25 + dense vector retrieval retrieves isolated chunks but misses multi-hop conceptual chains across papers, equations, and literature notes. Deploying Neo4j or a separate graph daemon violates `ADR-001` (100% Pure-Python, `< 30 ms` cold import) and `ADR-002` (SQLite WAL Single Source of Truth).
2. **Fine-Grained Formula & Bilingual Term Ranking:** Coarse single-vector cosine similarity under-ranks exact mathematical expressions, LaTeX operators, SI units, and bilingual academic terminology in mixed Vietnamese/English queries.
3. **Multi-Device Experience Sync & Agentic Memory Security (OWASP ASI06):** As researchers synchronize the Accumulated Development Experience Vault (`ADR-006`) across laptops and cloud drives, timestamp-only diffs risk silent divergence, while untrusted remote records can introduce OWASP Agentic AI **ASI06** Memory Poisoning (hidden prompt injections or adversarial instructions persisted into long-term agent memory).
4. **Prompt-Cache-Optimized Dynamic Experience Context & Quantitative Memory Benchmarking:** Loading a monolithic experience dump wastes context tokens and breaks LLM prefix caching; furthermore, adaptive experience retrieval needs repeatable quantitative evaluation for regret reduction, poisoning resilience, and diff latency at `10k` scale.
5. **Bidirectional Knowledge Workspace Interop & FAIR Archival Exit:** Researchers routinely combine KAS with Obsidian (`.base` database views and JSON Canvas 1.0 `.canvas` boards) and require open, verifiable FAIR Data archival packages (`RO-Crate 1.1` with cryptographic manifests) to prevent vendor lock-in.
6. **Tighter Module Size Discipline:** With all active `src/` modules already under `700 LOC`, tightening the CI ceiling from `<= 700 LOC` to `<= 650 LOC` locks in smaller, easier-to-audit pure-Python modules without expanding the core MCP tool footprint (`<= 55` core MCP tools).

---

## 2. Decision

`KAS v1.3.0` adopts six coordinated architectural upgrades while preserving all `ADR-001`..`ADR-008` invariants:

1. **HippoRAG 2 Single-File Associative GraphRAG (SQLite WAL):**
   - Persist extracted subject-predicate-object triples and entity synonym edges inside the single `kas.db` SQLite WAL database via strictly additive tables `kg_triples` (indexed on `(head_entity, relation)`, `(tail_entity)`, and `(doc_uid)`) and `kg_entity_synonyms` (keyed by `(entity_a, entity_b, space_id)`).
   - Implement a Recognition Memory seed filter to prune noisy candidate triples before graph propagation, followed by 2-Tier Personalized PageRank (`alpha = 0.15`) operating jointly across Passage nodes and Phrase/Triple nodes so multi-hop scholarly synthesis runs 100% locally in pure Python/SQLite with zero external graph daemons.
2. **Late-Interaction Formula & Bilingual Term Reranker (`ai/rag/reranker.py`):**
   - Add a pure-Python Late-Interaction MaxSim reranker scoring query-to-passage token and formula alignments (`MaxSim`) while preserving NFC normalization and LaTeX/SI mathematical tokens (`ADR-004`), boosting precision on equation-heavy and bilingual VI/EN queries without requiring heavyweight cross-encoder runtimes.
3. **Multi-Device `HLC + Merkle-DAG` Sync (`ops/merkle_sync.py`) & OWASP ASI06 Poisoning Quarantine:**
   - Persist per-scope content hashes, Hybrid Logical Clock (`hlc_pt_ms`, `hlc_counter`, `hlc_node_id`), and quarantine state (`is_poisoned_flag`) in the additive `merkle_nodes` SQLite table (indexed on `(scope, is_poisoned_flag)`).
   - Perform fast sub-tree Merkle diffing for multi-device synchronization, materialize concurrent divergent edits into non-destructive `.conflict-<host>.md` files, and enforce an OWASP Agentic AI **ASI06** Memory Poisoning Quarantine gate that flags and isolates poisoned records (`is_poisoned_flag = 1`) before they can enter active retrieval or agent context.
4. **Prompt-Cache-Optimized MCP Resource Template & `Evo-Memory Bench`:**
   - Expose a dynamic, prompt-cache-optimized MCP resource template `kas://experience/context?topic={topic}&limit={limit}` with stable prefix ordering, Zero-Leak redaction (`foundation/redaction.py`), and `<untrusted_vault_data>` fencing (`ADR-003`), keeping total core MCP tools `<= 55`.
   - Establish `Evo-Memory Bench` as an automated benchmark verifying quantitative Gate 3 targets: `Regret Reduction >= 35%`, `Poisoning Resilience = 100%`, and `Merkle diff < 200 ms` across `10,000` records.
5. **Bidirectional Obsidian `.base` / `.canvas` Sync & FAIR Data `RO-Crate 1.1` Archival Exit:**
   - Provide bidirectional, non-destructive synchronization between KAS SQLite metadata/views/boards and Obsidian Bases (`.base` YAML view specifications) as well as JSON Canvas 1.0 (`.canvas` node/edge graphs), preserving user-authored layout and custom properties.
   - Provide a FAIR Data `RO-Crate 1.1` archival exit exporter producing a standards-compliant `ro-crate-metadata.json` descriptor plus a deterministic `manifest-sha256.txt` integrity manifest for long-term repository deposit and independent verification.
6. **One-Way Code Quality Ratchet (`LOC <= 650`):**
   - Tighten the CI source file size ceiling in `scripts/verify_security_gate.py` (`DEFAULT_MAX_LOC = 650`) and `scripts/evaluate_release.py` (`src_max_loc <= 650`) from `<= 700 LOC` to **`<= 650 LOC`** across 100% of `src/karius_academic_system/**/*.py` modules.
   - Preserve all prior structural ratchets simultaneously: `CC <= 15`, `0` mutable `sc.*` global reads, strict 7-Layer Acyclic Import DAG (`L0`..`L6`), `0` mypy errors, `0` AGPL/GPL dependencies, `< 30 ms` cold import, and `<= 55` core MCP tools.

---

## 3. Consequences

- **Positive:** Multi-hop scholarly discovery via HippoRAG 2 inside a single SQLite file with zero external services; sharper formula and bilingual retrieval via MaxSim late interaction; sub-200 ms `10k`-record multi-device sync with provable OWASP ASI06 memory poisoning quarantine and non-destructive `.conflict-<host>.md` handling; prompt-cache-friendly dynamic experience injection backed by `Evo-Memory Bench`; seamless Obsidian `.base`/`.canvas` interoperability and verifiable FAIR `RO-Crate 1.1` archival exit; permanently leaner `<= 650 LOC` modules across the codebase.
- **Constraints:** `kg_triples`, `kg_entity_synonyms`, and `merkle_nodes` must remain strictly additive (`CREATE TABLE IF NOT EXISTS`) in both `GENESIS_SCHEMA_SQL` and `apply_genesis_additions()` (`auto_upgrade_legacy_db()`) so all `v1.0`..`v1.2` `kas.db` databases upgrade without data loss; `DEFAULT_MAX_LOC = 650` is enforced as a one-way CI ratchet; quarantined `is_poisoned_flag = 1` entries must never be returned unquarantined in `kas://experience/context`; zero AGPL/GPL dependencies, zero hardcoded secrets, and zero emojis remain strictly enforced.
