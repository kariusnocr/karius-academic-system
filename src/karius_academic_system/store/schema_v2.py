"""Clean KAS v2.0.0 SQLite WAL Schema (`store/schema_v2.py`) & lossless `v1.x -> v2.0` migration.

Consolidates all active 3-pillar, HippoRAG 2 (`kg_triples`, `kg_entity_synonyms`),
`merkle_nodes`, `translation_memory`, `citation_edges`, `web_cache`, `media_segments`,
`chunk_vectors_v2`, FTS5 (`16` scripts + `formula_tokens`), and `mcp_audit_log` DDL
for fresh `v2.0.0` vaults while omitting the 9 retired legacy tables. Existing `v1.x`
databases upgrade losslessly with an atomic online backup and `PRAGMA integrity_check`.
"""

from __future__ import annotations

import re
import shutil
import sqlite3
from pathlib import Path
from typing import Any, Dict, FrozenSet, List, Optional, Set, Tuple

from karius_academic_system.store.schema_v1 import (
    GENESIS_BTREE_INDEXES_SQL,
    GENESIS_SCHEMA_SQL,
    _ensure_fts_tables,
    _table_columns,
    apply_genesis_additions,
)
from karius_academic_system.store.schema_v1_v9 import get_schema_version
from karius_academic_system.store.schema_v10 import (
    _upgrade_document_tags_table,
    verify_sqlite_integrity,
)

SCHEMA_V2_VERSION = 200
SCHEMA_V2_TAG = "v2.0.0"

RETIRED_V1_TABLES: FrozenSet[str] = frozenset(
    {
        "flashcards",
        "flashcard_reviews",
        "canvas_boards",
        "sync_conflicts",
        "sync_oplog",
        "sync_peer_watermarks",
        "sync_peers",
        "sync_runs",
        "sync_states",
    }
)

_FTS_BASE_TABLES: Tuple[str, ...] = ("items_fts", "chunks_fts", "notes_fts")
_FTS_SHADOW_SUFFIXES: Tuple[str, ...] = ("_data", "_idx", "_content", "_docsize", "_config")

_REQUIRED_ACTIVE_TABLES: FrozenSet[str] = frozenset(
    {
        "kv_meta",
        "folders",
        "items",
        "documents",
        "doc_chunks",
        "chunk_vectors_v2",
        "media_segments",
        "document_tags",
        "embedding_spaces",
        "web_cache",
        "translation_memory",
        "citation_edges",
        "kg_triples",
        "kg_entity_synonyms",
        "merkle_nodes",
        "mcp_audit_log",
        "items_fts",
        "chunks_fts",
        "notes_fts",
    }
)

_SCHEMA_V2_ADDITIVE_INDEX_SPECS: Tuple[Tuple[str, Tuple[str, ...], str], ...] = (
    (
        "kg_entity_synonyms",
        ("entity_b", "space_id"),
        "CREATE INDEX IF NOT EXISTS idx_kg_synonyms_b ON kg_entity_synonyms(entity_b, space_id)",
    ),
    (
        "kg_triples",
        ("head_entity",),
        "CREATE INDEX IF NOT EXISTS idx_kg_triples_head_low ON kg_triples(LOWER(head_entity))",
    ),
    (
        "kg_triples",
        ("tail_entity",),
        "CREATE INDEX IF NOT EXISTS idx_kg_triples_tail_low ON kg_triples(LOWER(tail_entity))",
    ),
    (
        "mcp_audit_log",
        ("ipi_flagged", "ts_utc"),
        "CREATE INDEX IF NOT EXISTS idx_mcp_audit_ipi ON mcp_audit_log(ipi_flagged, ts_utc DESC)",
    ),
)

_SCHEMA_V2_ADDITIVE_INDEXES_SQL = (
    ";\n".join(spec[2] for spec in _SCHEMA_V2_ADDITIVE_INDEX_SPECS) + ";\n"
)

_CREATE_TABLE_RE = re.compile(
    r'^\s*CREATE\s+(?:TEMP\s+|TEMPORARY\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?"?([A-Za-z_][A-Za-z0-9_]*)"?',
    re.IGNORECASE,
)
_CREATE_INDEX_RE = re.compile(
    r'^\s*CREATE\s+(?:UNIQUE\s+)?INDEX\s+(?:IF\s+NOT\s+EXISTS\s+)?"?[A-Za-z_][A-Za-z0-9_]*"?\s+ON\s+"?([A-Za-z_][A-Za-z0-9_]*)"?',
    re.IGNORECASE,
)

_LEGACY_COLUMN_SPECS: Tuple[Tuple[str, Tuple[Tuple[str, str], ...]], ...] = (
    (
        "doc_chunks",
        (
            ("locator", "TEXT NOT NULL DEFAULT ''"),
            ("embed_model", "TEXT NOT NULL DEFAULT ''"),
            ("vector_f32", "BLOB"),
            ("formula_tokens", "TEXT NOT NULL DEFAULT ''"),
            ("chunk_sha256", "TEXT NOT NULL DEFAULT ''"),
        ),
    ),
    (
        "documents",
        (
            ("thumb_path", "TEXT NOT NULL DEFAULT ''"),
            ("reading_status", "TEXT NOT NULL DEFAULT 'unread'"),
            ("reading_locator", "TEXT NOT NULL DEFAULT ''"),
            ("reading_progress", "REAL NOT NULL DEFAULT 0.0"),
            ("language", "TEXT NOT NULL DEFAULT ''"),
            ("formula_count", "INTEGER NOT NULL DEFAULT 0"),
        ),
    ),
    (
        "notes",
        (
            ("note_type", "TEXT NOT NULL DEFAULT 'permanent'"),
            ("aliases_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("tags_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("properties_json", "TEXT NOT NULL DEFAULT '{}'"),
            ("folder_path", "TEXT NOT NULL DEFAULT ''"),
            ("word_count", "INTEGER NOT NULL DEFAULT 0"),
            ("is_pinned", "INTEGER NOT NULL DEFAULT 0"),
            ("daily_date", "TEXT NOT NULL DEFAULT ''"),
        ),
    ),
    (
        "media_segments",
        (
            ("detected_language", "TEXT NOT NULL DEFAULT ''"),
            ("genre_profile", "TEXT NOT NULL DEFAULT 'lecture'"),
            ("speaker_role", "TEXT NOT NULL DEFAULT ''"),
            ("confidence", "REAL NOT NULL DEFAULT 1.0"),
            ("needs_review", "INTEGER NOT NULL DEFAULT 0"),
        ),
    ),
)


def _statement_targets_retired_table(stmt: str) -> bool:
    """Return True if a DDL statement creates a table or index belonging to `RETIRED_V1_TABLES`."""
    table_match = _CREATE_TABLE_RE.match(stmt)
    if table_match is not None:
        return table_match.group(1).lower() in RETIRED_V1_TABLES
    index_match = _CREATE_INDEX_RE.match(stmt)
    if index_match is not None:
        return index_match.group(1).lower() in RETIRED_V1_TABLES
    return False


def build_schema_v2_sql() -> str:
    """Compose clean KAS v2.0.0 DDL omitting all 9 retired legacy tables and their indexes."""
    combined = "\n".join(
        (GENESIS_SCHEMA_SQL, GENESIS_BTREE_INDEXES_SQL, _SCHEMA_V2_ADDITIVE_INDEXES_SQL)
    )
    kept: List[str] = []
    seen: Set[str] = set()
    for raw_stmt in combined.split(";"):
        stmt = raw_stmt.strip()
        if not stmt or _statement_targets_retired_table(stmt):
            continue
        norm_key = " ".join(stmt.split()).lower()
        if norm_key in seen:
            continue
        seen.add(norm_key)
        kept.append(stmt)
    return ";\n\n".join(kept) + ";\n"


SCHEMA_V2_SQL: str = build_schema_v2_sql()


def _is_fts_shadow_table(name: str) -> bool:
    return any(
        name.startswith(base) and name[len(base) :] in _FTS_SHADOW_SUFFIXES
        for base in _FTS_BASE_TABLES
    )


def _list_user_tables(conn: sqlite3.Connection) -> Set[str]:
    """Return logical user tables (excluding `sqlite_%` internals and FTS5 shadow tables)."""
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    return {str(r[0]) for r in rows if not _is_fts_shadow_table(str(r[0]))}


def _check_integrity_ok(conn: sqlite3.Connection) -> bool:
    rows = conn.execute("PRAGMA integrity_check").fetchall()
    messages = [str(r[0]) for r in rows if r]
    return messages == ["ok"]


def _apply_v2_additive_indexes(conn: sqlite3.Connection) -> None:
    for table_name, required_cols, index_sql in _SCHEMA_V2_ADDITIVE_INDEX_SPECS:
        cols = _table_columns(conn, table_name)
        if cols and all(col in cols for col in required_cols):
            conn.execute(index_sql)


def _ensure_v1x_legacy_columns(conn: sqlite3.Connection) -> None:
    """Safely add missing v1.0..v1.3 columns on pre-existing tables before creating v2 indexes."""
    for table_name, col_specs in _LEGACY_COLUMN_SPECS:
        cols = _table_columns(conn, table_name)
        if not cols:
            continue
        for col_name, col_ddl in col_specs:
            if col_name not in cols:
                conn.execute(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_ddl}")
    if _table_columns(conn, "document_tags"):
        _upgrade_document_tags_table(conn)


def backup_v1_database(conn: sqlite3.Connection, db_path: Optional[Path]) -> Optional[Path]:
    """Create an atomic online SQLite backup `<db_path>.v1_pre_v2.bak` before v1.x -> v2.0 upgrade."""
    if db_path is None:
        return None
    src_path = Path(db_path)
    if str(src_path) == ":memory:" or not src_path.is_file():
        return None
    bak_path = src_path.with_name(f"{src_path.name}.v1_pre_v2.bak")
    if bak_path.exists():
        return bak_path

    tmp_bak = src_path.with_name(f".{src_path.name}.v1_pre_v2.bak.tmp")
    try:
        dst_conn = sqlite3.connect(str(tmp_bak))
        try:
            conn.backup(dst_conn)
            dst_conn.commit()
        finally:
            dst_conn.close()
        tmp_bak.replace(bak_path)
    except Exception:
        if tmp_bak.exists():
            tmp_bak.unlink(missing_ok=True)
        shutil.copy2(str(src_path), str(bak_path))
    return bak_path


def init_schema_v2(conn: sqlite3.Connection) -> Tuple[bool, bool, bool]:
    """Initialize a brand-new clean KAS v2.0.0 SQLite vault with zero retired legacy tables."""
    conn.executescript(SCHEMA_V2_SQL)
    has_fts5, has_chunks_fts, has_notes_fts = _ensure_fts_tables(conn)
    conn.commit()
    verify_sqlite_integrity(conn)
    conn.execute(f"PRAGMA user_version = {SCHEMA_V2_VERSION}")
    conn.commit()
    return has_fts5, has_chunks_fts, has_notes_fts


def upgrade_v1x_to_v2(
    conn: sqlite3.Connection,
    *,
    db_path: Optional[Path] = None,
    create_backup: bool = True,
) -> Dict[str, Any]:
    """Losslessly upgrade any `v1.0`/`v1.1`/`v1.2`/`v1.3` (or older) `kas.db` to `schema_v2`.

    - Brand-new empty databases are initialized via `init_schema_v2()` (zero retired tables).
    - Pre-existing `v1.x` databases receive an atomic online backup `<db_path>.v1_pre_v2.bak`
      when `db_path` is provided and `create_backup=True`, gain all additive v1.1..v2.0
      tables/columns/indexes without dropping or modifying any pre-existing legacy tables or
      rows, pass `PRAGMA integrity_check == 'ok'`, and bump `PRAGMA user_version = 200`.
    - Re-running on an already upgraded `v2.0` database is strictly idempotent.
    """
    from_version = get_schema_version(conn)
    existing_tables = _list_user_tables(conn)

    if from_version == 0 and not existing_tables:
        init_schema_v2(conn)
        tables_after = _list_user_tables(conn)
        return {
            "ok": True,
            "from_version": 0,
            "to_version": SCHEMA_V2_VERSION,
            "backup_path": "",
            "legacy_tables_preserved": [],
            "integrity_ok": True,
            "tables_total": len(tables_after),
        }

    if from_version >= SCHEMA_V2_VERSION:
        _apply_v2_additive_indexes(conn)
        _ensure_fts_tables(conn)
        conn.commit()
        integrity_ok = _check_integrity_ok(conn)
        tables_after = _list_user_tables(conn)
        return {
            "ok": integrity_ok,
            "from_version": from_version,
            "to_version": from_version,
            "backup_path": "",
            "legacy_tables_preserved": sorted(RETIRED_V1_TABLES & tables_after),
            "integrity_ok": integrity_ok,
            "tables_total": len(tables_after),
        }

    bak_path = backup_v1_database(conn, db_path) if (db_path is not None and create_backup) else None
    _ensure_v1x_legacy_columns(conn)
    conn.executescript(SCHEMA_V2_SQL)
    apply_genesis_additions(conn)
    _apply_v2_additive_indexes(conn)
    _ensure_fts_tables(conn)
    conn.commit()

    verify_sqlite_integrity(conn)
    conn.execute(f"PRAGMA user_version = {SCHEMA_V2_VERSION}")
    conn.commit()

    tables_after = _list_user_tables(conn)
    return {
        "ok": True,
        "from_version": from_version,
        "to_version": SCHEMA_V2_VERSION,
        "backup_path": str(bak_path) if bak_path is not None else "",
        "legacy_tables_preserved": sorted(RETIRED_V1_TABLES & tables_after),
        "integrity_ok": True,
        "tables_total": len(tables_after),
    }


def inspect_schema_v2_health(conn: sqlite3.Connection) -> Dict[str, Any]:
    """Inspect a vault database and report clean `schema_v2` health and integrity status."""
    user_version = get_schema_version(conn)
    tables = _list_user_tables(conn)
    retired_present = sorted(RETIRED_V1_TABLES & tables)
    active_tables = tables - RETIRED_V1_TABLES
    integrity_ok = _check_integrity_ok(conn)
    has_required = _REQUIRED_ACTIVE_TABLES.issubset(active_tables)
    is_clean_v2 = (
        user_version >= SCHEMA_V2_VERSION
        and not retired_present
        and integrity_ok
        and has_required
    )
    return {
        "user_version": user_version,
        "is_clean_v2": is_clean_v2,
        "retired_tables_present": retired_present,
        "active_tables_count": len(active_tables),
        "tables_total": len(tables),
        "integrity_ok": integrity_ok,
    }


__all__ = [
    "RETIRED_V1_TABLES",
    "SCHEMA_V2_SQL",
    "SCHEMA_V2_TAG",
    "SCHEMA_V2_VERSION",
    "backup_v1_database",
    "build_schema_v2_sql",
    "init_schema_v2",
    "inspect_schema_v2_health",
    "upgrade_v1x_to_v2",
]
