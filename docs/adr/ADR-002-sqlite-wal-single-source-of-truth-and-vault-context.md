# ADR-002: SQLite WAL Single Source of Truth & Immutable `VaultContext` DI (`KAS v1.0.0`)

- **Status:** Accepted
- **Date:** 2026-12-29
- **Version:** `1.0.0` (Genesis)
- **Related:** [`docs/architecture/KAS_ARCHITECTURE.md`](../architecture/KAS_ARCHITECTURE.md), `ADR-001`, `ADR-006`

---

## 1. Context

Mutable module-level state (`sc.*` globals across dozens of modules), fragmented multi-step legacy schemas, full-vault `os.walk()` refreshes after single-file writes, and in-memory index loading with 1,000-row truncation create race conditions in multi-vault MCP sessions, degrade latency on large academic vaults (10k–50k+ items), and complicate testing. At the same time, operators with pre-existing local `kas.db` databases must be able to open and upgrade them without losing a single byte.

## 2. Decision

1. **Unified Genesis Schema (`store/schema_v1.py`) + Non-Destructive Legacy Upgrade:**
   - All new vaults initialize directly from `store/schema_v1.py` in SQLite WAL mode (`PRAGMA journal_mode = WAL`, `PRAGMA foreign_keys = ON`, `PRAGMA busy_timeout = 5000`, `PRAGMA temp_store = MEMORY`, `PRAGMA cache_size = -16384`).
   - Core tables include `folders`, `items`, `shortcuts`, `documents` (`sha256`, `language`, `formula_count`, `reading_status`, `is_starred`, `content_status`), `doc_chunks` (`chunk_sha256`, `formula_tokens`, `embed_model`), `items_fts`, `chunks_fts` (16-script tokenizer + dual formula tokens), `media_segments` (`[HH:MM:SS]` lecture timestamps), unified `document_tags`, `embedding_spaces`, `chunk_vectors_v2`, `annotations`, `citations`, `collections`, `collection_items`, `notes`, `notes_fts`, `knowledge_links`, `file_revisions`, `undo_batches`, `undo_actions`, and `mcp_audit_log`.
   - Five mandatory B-tree indexes accelerate browsing and filtering: `idx_doc_chunks_doc_uid`, `idx_doc_chunks_embed_model`, `idx_items_parent_name`, `idx_items_size_mtime`, and `idx_documents_facets`.
   - `auto_upgrade_legacy_db()` detects pre-Genesis local `kas.db` files, captures an atomic backup via SQLite Backup API before DDL changes, applies missing tables/columns/indexes idempotently, and verifies `PRAGMA integrity_check`.
2. **Modular Repository Decomposition (`store/`):**
   - Persistence is split cleanly into `store/sqlite_core.py` (WAL lifecycle, migrations, `kas db maintain`), `store/items_repo.py` (CRUD + `O(1)` delta path upsert/delete + SQL stats), `store/search_repo.py` (pure-SQL `faceted_search()` without a 1,000-row cap + FTS5 + unified tags), `store/academic_store.py`, `store/media_repo.py`, and `store/fts.py` (never swallowing SQLite errors in `save_index()`).
3. **Immutable `VaultContext` Dependency-Injection Spine (`core/context.py`):**
   - All `sc.*` mutable globals are removed. Every repository, ops handler, RAG service, CLI command, and MCP tool receives an immutable `VaultContext(slug, source_kind, root, db_path, backend, policy)` and opens thread-safe connections via `ctx.open_db()`.
4. **Data Safety & Quarantine:**
   - Destructive file operations route through `.kas_quarantine` with SQLite `undo_batches`/`undo_actions` records, and `save_index()` surfaces storage failures explicitly instead of failing silently.

## 3. Consequences

- **Positive:** Thread-safe concurrent Multi-Vault execution; Explorer delta updates in `< 10 ms` (`O(1)`); pure-SQL faceted queries in `< 15 ms` on 50k items; 100% safe migration of pre-existing local `kas.db` files; deterministic unit testing with isolated temporary vaults.
- **Constraints:** Hot-path callers must never materialize full-vault dictionaries (`export_index_dict()`) into RAM or mutate module-level vault pointers.
