# ADR-010: KAS v2.0.0 — Read-Only MCP Apps Sidecars, Plugin API v2.2, Opt-In OAuth 2.1 + PKCE Team Gateway, Clean `schema_v2` Consolidation, SSOT v2.0.0 / IR 2.0.0, and One-Way `LOC <= 600` & `CC <= 12` Ratchet

- **Status:** Accepted
- **Date:** 2027-01-01
- **Version:** `2.0.0`
- **Related:** [`docs/architecture/KAS_ARCHITECTURE.md`](../architecture/KAS_ARCHITECTURE.md), `ADR-001`, `ADR-002`, `ADR-003`, `ADR-004`, `ADR-005`, `ADR-006`, `ADR-007`, `ADR-008`, `ADR-009`

---

## 1. Context

`KAS v1.3.0` (`ADR-009`) completed the `v1.x` series with HippoRAG 2 single-file associative GraphRAG, Late-Interaction MaxSim formula/bilingual reranking, `HLC + Merkle-DAG` multi-device experience synchronization with OWASP ASI06 poisoning quarantine, prompt-cache-optimized `kas://experience/context`, Obsidian `.base`/`.canvas` bidirectional sync, FAIR `RO-Crate 1.1` archival exit, and the `<= 650 LOC` / `CC <= 15` structural ratchet. Advancing to **`KAS v2.0.0`** resolves five major architectural opportunities while keeping the platform 100% Pure-Python, AI-Platform-First, and free of heavyweight frontend or external database runtimes:

1. **Interactive Visual Inspection Inside AI Platforms Without Shipping a Standalone Web SPA (`WP-4.1`):**
   - Researchers using MCP-capable AI clients (Claude Desktop, VS Code, Cursor, Antigravity) need rich interactive views of their knowledge graph, formula/OMML inspection, citation lineage, and digitized document previews without violating `ADR-001` (no FastAPI/Flutter/React SPA bundled into `main`).
   - Standard MCP Apps (`ui://kas/*` read-only HTML/SVG sidecar resources with strict Content-Security-Policy and zero write surface) allow host AI clients to render interactive academic views directly in-pane using 100% stdlib Python generators.
2. **Extensible Sidecar Ecosystem (`WP-4.2`):**
   - Plugin API `v2.1` (`8` hooks) supports file parsers, smart rules, MCP tools, storage backends, ingestors, RAG rerankers, translators, and visual renderers, but has no formal hook for third-party plugins to contribute read-only MCP Apps sidecars.
3. **Opt-In Multi-User / Team Remote Access With Modern OAuth 2.1 Security (`WP-4.3`):**
   - By default, KAS Streamable HTTP `/mcp` strictly binds to `127.0.0.1` with static Bearer authentication (`ADR-003`). Academic labs and research teams who opt in to hosting a shared remote KAS gateway require standards-compliant **OAuth 2.1 + PKCE (`S256`)**, **RFC 9728** Protected Resource Metadata (`/.well-known/oauth-protected-resource`), **RFC 8707** Resource Indicators (`resource` audience binding), and scoped role/tenant enforcement while preserving loopback-only `read_only` defaults when disabled.
4. **Clean SQLite `schema_v2` Consolidation (`WP-4.4`):**
   - `schema_v1.py` and `schema_v1_v9.py` accumulated `9` retired legacy tables carried forward from pre-Genesis milestones (`v1`..`v10`). New `v2.0.0` vaults should initialize directly from a clean, self-contained `store/schema_v2.py` omitting those `9` retired legacy tables, while existing `v1.x` `kas.db` vaults must still upgrade automatically and losslessly (`v1.x -> v2.0`) with zero data loss.
5. **Digitizer SSOT `v2.0.0` (IR `2.0.0`) & Tighter One-Way Code Quality Ratchet:**
   - Aligning `digitizer_ssot/` (`Apache-2.0`, 100% stdlib) to `v2.0.0` / Canonical IR `2.0.0` unifies provenance, OMML v2, multilingual IR, and visual block contracts across all 4 compiler channels.
   - Tightening the one-way CI quality ceiling from `LOC <= 650` & `CC <= 15` to **`LOC <= 600` & `CC <= 12`** across 100% of `src/karius_academic_system/**/*.py` permanently keeps every module concise, auditable, and easy to maintain.

---

## 2. Decision

`KAS v2.0.0` adopts six coordinated architectural decisions while preserving all `ADR-001`..`ADR-009` security, pure-Python, licensing, and latency invariants:

1. **`WP-4.1` — 4 Read-Only MCP Apps Sidecars (`ui://kas/*`):**
   - Serve `4` self-contained, read-only MCP Apps UI resources (`ui://kas/knowledge-graph`, `ui://kas/citation-explorer`, `ui://kas/formula-inspector`, `ui://kas/vault-overview`) generated in pure Python with strict sandbox CSP (`default-src 'none'`, no external network fetches, no arbitrary code execution) and read-only data bindings.
   - Keep MCP Apps strictly read-only (`readOnlyHint = true`, `destructiveHint = false`) and wrapped behind `ADR-003` three-layer zero-bypass defense (`VaultRootJail`, `<untrusted_vault_data>` fencing, IPI auto-downgrade).
2. **`WP-4.2` — Plugin API `v2.2` (`9` Hooks with `register_mcp_apps`):**
   - Upgrade `core/plugins.py` from Plugin API `v2.1` (`8` hooks) to **Plugin API `v2.2` (`9` hooks)** by adding `KasPlugin.register_mcp_apps()` and `PluginRegistry.collect_mcp_apps()`.
   - Enforce read-only `ui://kas/plugin/<slug>/<app_id>` URI namespacing, HTML/CSP sanitization, and isolated error handling so existing `v2.1` plugins remain 100% backward compatible.
3. **`WP-4.3` — Opt-In OAuth 2.1 + PKCE (`S256`) + RFC 9728 / RFC 8707 Team Gateway:**
   - Keep loopback-only (`127.0.0.1`) `read_only` single-user mode as the immutable out-of-the-box default (`ADR-003`).
   - Provide an explicitly opt-in Team Gateway profile implementing OAuth 2.1 Authorization Code + PKCE (`S256`, no implicit/password grants), **RFC 9728** `/.well-known/oauth-protected-resource` discovery metadata, **RFC 8707** Resource Indicator audience verification, constant-time token/signature validation (`hmac.compare_digest`), `Origin` validation (blocking `Origin: null` with `403`), and structured audit logging into `mcp_audit_log`.
4. **`WP-4.4` — Clean `store/schema_v2.py` Consolidation & Lossless `v1.x -> v2.0` Auto-Upgrade:**
   - Introduce `store/schema_v2.py` as the authoritative clean schema for new `KAS v2.0.0` vaults, dropping the `9` retired legacy tables on fresh databases while keeping all active 3-Pillar, HippoRAG 2 (`kg_triples`, `kg_entity_synonyms`), `merkle_nodes`, `translation_memory`, `citation_edges`, `web_cache`, `media_segments`, `chunk_vectors_v2`, FTS5 (`16` scripts + `formula_tokens`), and `mcp_audit_log` tables intact.
   - Maintain a lossless, idempotent `v1.x -> v2.0` auto-upgrade migration path so existing `kas.db` databases upgrade transparently without breaking or dropping user data.
5. **Digitizer SSOT `v2.0.0` & Canonical IR `2.0.0` (`Apache-2.0`):**
   - Advance `digitizer_ssot/` (`Track 2`, `Apache-2.0`, 100% stdlib) to `v2.0.0` and Canonical IR `2.0.0`, preserving deterministic compilation and verification via `digitizer_ssot/compiler/kas_dist_compiler.py --verify` with backward-compatible IR readers.
6. **One-Way Code Quality Ratchet (`LOC <= 600` & `CC <= 12`):**
   - Tighten CI quality gates across 100% of `src/karius_academic_system/**/*.py` from `LOC <= 650` & `CC <= 15` to **`LOC <= 600`** and **`CC <= 12`** (`ruff` McCabe `max-complexity = 12`, `scripts/verify_security_gate.py`, and `scripts/evaluate_release.py`).
   - Preserve all prior structural invariants: strict 7-Layer Acyclic Import DAG (`L0`..`L6`), `0` mutable `sc.*` globals, `0` mypy errors, `0` AGPL/GPL dependencies, `< 30 ms` cold import, zero hardcoded secrets, zero emojis, and `<= 55` core MCP tools.

---

## 3. Consequences

- **Positive:** Researchers gain 4 native read-only MCP Apps sidecars inside AI platforms without adding any non-Python UI stack; third-party plugins can ship custom read-only sidecars via Plugin API `v2.2`; academic labs gain a standards-compliant opt-in OAuth 2.1 + PKCE (`S256`) + RFC 9728/8707 Team Gateway without weakening single-user local security; new `v2.0.0` SQLite vaults start from a lean `schema_v2.py` free of 9 retired legacy tables while existing `v1.x` vaults auto-upgrade losslessly; every `src/` module is permanently bounded by `<= 600 LOC` and `CC <= 12`.
- **Constraints:** MCP Apps (`ui://kas/*` and plugin sidecars) must remain strictly read-only with CSP isolation and zero unguarded state mutations; OAuth 2.1 Team Gateway features must stay opt-in (off by default) and enforce PKCE `S256` plus RFC 8707 audience checks whenever enabled; `v1.x -> v2.0` SQLite auto-upgrade must remain non-destructive and verified on legacy fixture databases; `LOC <= 600` and `CC <= 12` are enforced as permanent one-way CI ratchets across `src/`.
