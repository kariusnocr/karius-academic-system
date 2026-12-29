# Architecture Decision Records (ADRs) — Karius Academic System (`KAS v1.0.0` Genesis)

> **Authoritative Genesis Set (`v1.0.0`):** Starting with `KAS v1.0.0` Genesis, the repository maintains six clean, foundational Architecture Decision Records (`ADR-001`..`ADR-006`) aligned with [`docs/architecture/KAS_ARCHITECTURE.md`](../architecture/KAS_ARCHITECTURE.md). All six ADRs are active and enforced by automated CI fitness functions.

| ID | Title | Status | Scope |
| :--- | :--- | :---: | :--- |
| [ADR-001](ADR-001-pure-python-ai-platform-first-three-pillar-architecture.md) | Pure-Python AI-Platform-First & Three-Pillar Architecture | `Accepted` | Pure Python 3.11+, 3 Core Pillars, 7-Layer DAG (`L0`..`L6`), `<= 850 LOC`, `CC <= 18`, 25 CLI cmds, 2 official plugins (Plugin API v2.1) |
| [ADR-002](ADR-002-sqlite-wal-single-source-of-truth-and-vault-context.md) | SQLite WAL Single Source of Truth & Immutable `VaultContext` DI | `Accepted` | `store/schema_v1.py`, `auto_upgrade_legacy_db()`, 5 B-tree indexes, `O(1)` delta, pure-SQL `faceted_search()`, frozen `VaultContext` (0 `sc.*` globals) |
| [ADR-003](ADR-003-mcp-2026-07-28-three-layer-zero-bypass-security.md) | MCP `2026-07-28` Three-Layer Zero-Bypass Security Defense | `Accepted` | `read_only` default, `VaultRootJail`, `<untrusted_vault_data>` fencing, 10-language + BiDi IPI auto-downgrade, loopback HTTP `/mcp`, `mcp_audit_log` |
| [ADR-004](ADR-004-scientific-formulas-multilingual-translation-and-visuals.md) | Scientific Formulas (OMML/MathML/LaTeX), Multilingual IR Translation & Academic Visuals | `Accepted` | Bidirectional Word OMML/HTML5 MathML/LaTeX, `\ce{}`, SI, NFC-Safe, dual FTS5, IR-locked 3-mode bilingual translator, APA 7th tables, Mermaid+SVG diagrams, 5 charts |
| [ADR-005](ADR-005-dual-track-licensing-and-digitizer-ssot.md) | Dual-Track Licensing & Digitizer SSOT `v1.0.0` | `Accepted` | Track 1 Proprietary + Track 2 Apache-2.0 (`digitizer_ssot/` `v1.0.0` / IR `1.0.0`), Zero-AGPL/GPL, CycloneDX 1.5 SBOM |
| [ADR-006](ADR-006-accumulated-development-experience-vault.md) | Accumulated Development Experience Vault (`KAS Experience Store`) | `Accepted` | 5 Markdown+YAML categories in `KAS_EXPERIENCE_DIR`, device-local SQLite FTS cache, `kas experience sync`, Zero-Leak Redaction Gate, MCP `kas://experience/lessons` |
