"""Unified Genesis v1.0.0 SQLite WAL Schema (`store/schema_v1.py`) & non-destructive legacy auto-upgrade.

Consolidates all canonical tables (v1..v10), 16-script FTS5 + `formula_tokens`,
5 Genesis B-tree indexes, and `auto_upgrade_legacy_db()` with pre-v10 backup and
`PRAGMA integrity_check` verification.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Optional, Tuple

from karius_academic_system.store.schema_v1_v9 import (
    get_schema_version,
    init_base_schema,
    migrate_schema,
)
from karius_academic_system.store.schema_v10 import (
    _V130_ADDITIVE_TABLES_SQL,
    SCHEMA_VERSION_V10,
    apply_schema_v10,
    backup_v9_database,
    verify_sqlite_integrity,
)

SCHEMA_VERSION = SCHEMA_VERSION_V10
GENESIS_SCHEMA_TAG = "v1.0.0"

GENESIS_BTREE_INDEXES_SQL = """
CREATE INDEX IF NOT EXISTS idx_doc_chunks_doc_uid ON doc_chunks(doc_uid);
CREATE INDEX IF NOT EXISTS idx_doc_chunks_embed_model ON doc_chunks(embed_model);
CREATE INDEX IF NOT EXISTS idx_items_parent_name ON items(parent_path, name);
CREATE INDEX IF NOT EXISTS idx_items_size_mtime ON items(size, modified_time);
CREATE INDEX IF NOT EXISTS idx_documents_facets ON documents(reading_status, is_starred, content_status);
CREATE INDEX IF NOT EXISTS idx_doc_chunks_sha ON doc_chunks(chunk_sha256);
"""

GENESIS_SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS kv_meta (
    key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS folders (
    path TEXT PRIMARY KEY, id TEXT NOT NULL, depth INTEGER NOT NULL DEFAULT 0,
    parent_path TEXT NOT NULL DEFAULT '', name TEXT NOT NULL DEFAULT '', modified_time TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_folders_id ON folders(id);
CREATE INDEX IF NOT EXISTS idx_folders_parent ON folders(parent_path);
CREATE INDEX IF NOT EXISTS idx_folders_depth ON folders(depth);

CREATE TABLE IF NOT EXISTS items (
    id TEXT PRIMARY KEY, parent_path TEXT NOT NULL, name TEXT NOT NULL,
    name_ascii TEXT NOT NULL DEFAULT '', mime_type TEXT NOT NULL,
    size INTEGER NOT NULL DEFAULT 0, modified_time TEXT NOT NULL DEFAULT '',
    extra_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_items_parent ON items(parent_path);
CREATE INDEX IF NOT EXISTS idx_items_mime ON items(mime_type);
CREATE INDEX IF NOT EXISTS idx_items_size ON items(size);
CREATE INDEX IF NOT EXISTS idx_items_mod ON items(modified_time);
CREATE INDEX IF NOT EXISTS idx_items_name_ascii ON items(name_ascii);

CREATE TABLE IF NOT EXISTS folder_metadata (
    folder_id TEXT PRIMARY KEY, data_json TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS shortcuts (
    shortcut_id TEXT PRIMARY KEY, data_json TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS catalog_state (
    folder_path TEXT PRIMARY KEY, sheet_id TEXT NOT NULL DEFAULT '', sheet_name TEXT NOT NULL DEFAULT '',
    content_hash TEXT NOT NULL DEFAULT '', schema_version TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS undo_batches (
    batch_id TEXT PRIMARY KEY, kind TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL, undone_at TEXT NOT NULL DEFAULT '', action_count INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS undo_actions (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id TEXT NOT NULL REFERENCES undo_batches(batch_id) ON DELETE CASCADE,
    op TEXT NOT NULL, item_id TEXT NOT NULL,
    old_name TEXT NOT NULL DEFAULT '', new_name TEXT NOT NULL DEFAULT '',
    old_parent_id TEXT NOT NULL DEFAULT '', new_parent_id TEXT NOT NULL DEFAULT '',
    path TEXT NOT NULL DEFAULT '', extra_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_undo_actions_batch ON undo_actions(batch_id);

CREATE TABLE IF NOT EXISTS documents (
    doc_uid TEXT PRIMARY KEY, item_id TEXT NOT NULL UNIQUE,
    size INTEGER NOT NULL DEFAULT 0, modified_time TEXT NOT NULL DEFAULT '',
    sha256 TEXT NOT NULL DEFAULT '', content_status TEXT NOT NULL DEFAULT 'ok',
    chunk_count INTEGER NOT NULL DEFAULT 0, is_starred INTEGER NOT NULL DEFAULT 0,
    thumb_path TEXT NOT NULL DEFAULT '', reading_status TEXT NOT NULL DEFAULT 'unread',
    reading_locator TEXT NOT NULL DEFAULT '', reading_progress REAL NOT NULL DEFAULT 0.0,
    language TEXT NOT NULL DEFAULT '', formula_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_documents_sha ON documents(sha256);

CREATE TABLE IF NOT EXISTS doc_chunks (
    chunk_id INTEGER PRIMARY KEY AUTOINCREMENT, item_id TEXT NOT NULL,
    doc_uid TEXT NOT NULL DEFAULT '', chunk_index INTEGER NOT NULL DEFAULT 0,
    page_no INTEGER NOT NULL DEFAULT 0, heading TEXT NOT NULL DEFAULT '',
    text_content TEXT NOT NULL DEFAULT '', text_ascii TEXT NOT NULL DEFAULT '',
    formula_tokens TEXT NOT NULL DEFAULT '', locator TEXT NOT NULL DEFAULT '',
    chunk_sha256 TEXT NOT NULL DEFAULT '', embed_model TEXT NOT NULL DEFAULT '',
    vector_f32 BLOB, updated_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_doc_chunks_item ON doc_chunks(item_id);

CREATE TABLE IF NOT EXISTS annotations (
    ann_id TEXT PRIMARY KEY, doc_uid TEXT NOT NULL, item_id TEXT NOT NULL DEFAULT '',
    locator TEXT NOT NULL DEFAULT '', quote_text TEXT NOT NULL DEFAULT '',
    note_md TEXT NOT NULL DEFAULT '', color TEXT NOT NULL DEFAULT 'yellow',
    created_at TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_annotations_doc ON annotations(doc_uid);
CREATE INDEX IF NOT EXISTS idx_annotations_item ON annotations(item_id);

CREATE TABLE IF NOT EXISTS ai_conversations (
    conv_id TEXT PRIMARY KEY, title TEXT NOT NULL DEFAULT '', scope_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_ai_conv_updated ON ai_conversations(updated_at DESC);

CREATE TABLE IF NOT EXISTS ai_messages (
    msg_id INTEGER PRIMARY KEY AUTOINCREMENT,
    conv_id TEXT NOT NULL REFERENCES ai_conversations(conv_id) ON DELETE CASCADE,
    role TEXT NOT NULL, content TEXT NOT NULL DEFAULT '',
    citations_json TEXT NOT NULL DEFAULT '[]', tool_calls_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_ai_msg_conv ON ai_messages(conv_id, msg_id);

CREATE TABLE IF NOT EXISTS tags (
    tag_id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE,
    color TEXT NOT NULL DEFAULT '#6366f1', parent_tag TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_tags_parent ON tags(parent_tag);

CREATE TABLE IF NOT EXISTS document_tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT, doc_uid TEXT NOT NULL DEFAULT '',
    tag_id INTEGER REFERENCES tags(tag_id) ON DELETE CASCADE,
    file_id TEXT NOT NULL DEFAULT '', tag TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'auto', confidence REAL NOT NULL DEFAULT 1.0,
    created_at TEXT NOT NULL DEFAULT ''
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_doc_tags_v4_unique
    ON document_tags(doc_uid, tag_id) WHERE doc_uid != '' AND tag_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS idx_doc_tags_v10_unique
    ON document_tags(file_id, tag, source) WHERE file_id != '' AND tag != '';
CREATE INDEX IF NOT EXISTS idx_doc_tags_tag ON document_tags(tag_id);
CREATE INDEX IF NOT EXISTS idx_document_tags_tag_file ON document_tags(tag, file_id);
CREATE INDEX IF NOT EXISTS idx_document_tags_file ON document_tags(file_id);

CREATE TABLE IF NOT EXISTS collections (
    col_id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
    filter_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS collection_items (
    col_id TEXT NOT NULL REFERENCES collections(col_id) ON DELETE CASCADE,
    doc_uid TEXT NOT NULL, added_at TEXT NOT NULL DEFAULT '', PRIMARY KEY (col_id, doc_uid)
);

CREATE TABLE IF NOT EXISTS citations (
    doc_uid TEXT PRIMARY KEY, cite_key TEXT NOT NULL DEFAULT '', doi TEXT NOT NULL DEFAULT '',
    isbn TEXT NOT NULL DEFAULT '', arxiv_id TEXT NOT NULL DEFAULT '', title TEXT NOT NULL DEFAULT '',
    authors_json TEXT NOT NULL DEFAULT '[]', year INTEGER NOT NULL DEFAULT 0,
    venue TEXT NOT NULL DEFAULT '', publisher TEXT NOT NULL DEFAULT '', url TEXT NOT NULL DEFAULT '',
    bibtex_raw TEXT NOT NULL DEFAULT '', source_api TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_citations_key ON citations(cite_key);
CREATE INDEX IF NOT EXISTS idx_citations_doi ON citations(doi);
CREATE INDEX IF NOT EXISTS idx_citations_isbn ON citations(isbn);

CREATE TABLE IF NOT EXISTS notes (
    note_id TEXT PRIMARY KEY, doc_uid TEXT NOT NULL DEFAULT '', title TEXT NOT NULL,
    body_md TEXT NOT NULL DEFAULT '', links_json TEXT NOT NULL DEFAULT '[]',
    obsidian_rel_path TEXT NOT NULL DEFAULT '', note_type TEXT NOT NULL DEFAULT 'permanent',
    aliases_json TEXT NOT NULL DEFAULT '[]', tags_json TEXT NOT NULL DEFAULT '[]',
    properties_json TEXT NOT NULL DEFAULT '{}', folder_path TEXT NOT NULL DEFAULT '',
    word_count INTEGER NOT NULL DEFAULT 0, is_pinned INTEGER NOT NULL DEFAULT 0,
    daily_date TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_notes_doc ON notes(doc_uid);
CREATE INDEX IF NOT EXISTS idx_notes_title ON notes(title);
CREATE INDEX IF NOT EXISTS idx_notes_type ON notes(note_type);
CREATE INDEX IF NOT EXISTS idx_notes_daily ON notes(daily_date);

CREATE TABLE IF NOT EXISTS sync_peers (
    peer_id TEXT PRIMARY KEY, peer_name TEXT NOT NULL DEFAULT '', peer_kind TEXT NOT NULL DEFAULT 'gdrive',
    endpoint_url TEXT NOT NULL DEFAULT '', device_id TEXT NOT NULL DEFAULT '',
    changes_page_token TEXT NOT NULL DEFAULT '', last_sync_at TEXT NOT NULL DEFAULT '',
    meta_json TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS sync_states (
    peer_id TEXT NOT NULL, rel_path TEXT NOT NULL, doc_uid TEXT NOT NULL DEFAULT '',
    base_local_sha256 TEXT NOT NULL DEFAULT '', base_remote_id TEXT NOT NULL DEFAULT '',
    base_remote_hash TEXT NOT NULL DEFAULT '', base_remote_mtime TEXT NOT NULL DEFAULT '',
    pinned INTEGER NOT NULL DEFAULT 0, last_synced_at TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (peer_id, rel_path)
);
CREATE INDEX IF NOT EXISTS idx_sync_states_pinned ON sync_states(pinned);
CREATE INDEX IF NOT EXISTS idx_sync_states_doc ON sync_states(doc_uid);

CREATE TABLE IF NOT EXISTS sync_conflicts (
    conflict_id TEXT PRIMARY KEY, peer_id TEXT NOT NULL, rel_path TEXT NOT NULL,
    doc_uid TEXT NOT NULL DEFAULT '', local_sha256 TEXT NOT NULL DEFAULT '',
    remote_sha256 TEXT NOT NULL DEFAULT '', local_mtime TEXT NOT NULL DEFAULT '',
    remote_mtime TEXT NOT NULL DEFAULT '', remote_id TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL DEFAULT 'both_modified', status TEXT NOT NULL DEFAULT 'open',
    resolution TEXT NOT NULL DEFAULT '', backup_path TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT '', resolved_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_sync_conflicts_status ON sync_conflicts(status, peer_id);

CREATE TABLE IF NOT EXISTS sync_runs (
    run_id TEXT PRIMARY KEY, peer_id TEXT NOT NULL, mode TEXT NOT NULL DEFAULT 'bisync',
    execute INTEGER NOT NULL DEFAULT 0, pushed INTEGER NOT NULL DEFAULT 0,
    pulled INTEGER NOT NULL DEFAULT 0, conflicts INTEGER NOT NULL DEFAULT 0,
    pinned_synced INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'ok',
    started_at TEXT NOT NULL DEFAULT '', finished_at TEXT NOT NULL DEFAULT '',
    summary_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_sync_runs_peer ON sync_runs(peer_id, started_at DESC);

CREATE TABLE IF NOT EXISTS knowledge_links (
    link_id INTEGER PRIMARY KEY AUTOINCREMENT, source_kind TEXT NOT NULL, source_id TEXT NOT NULL,
    target_kind TEXT NOT NULL, target_id TEXT NOT NULL, target_raw TEXT NOT NULL DEFAULT '',
    target_heading TEXT NOT NULL DEFAULT '', alias_text TEXT NOT NULL DEFAULT '',
    relation TEXT NOT NULL DEFAULT 'wikilink', context_snippet TEXT NOT NULL DEFAULT '',
    weight REAL NOT NULL DEFAULT 1.0, is_manual INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_klinks_source ON knowledge_links(source_kind, source_id);
CREATE INDEX IF NOT EXISTS idx_klinks_target ON knowledge_links(target_kind, target_id);
CREATE INDEX IF NOT EXISTS idx_klinks_relation ON knowledge_links(relation);
CREATE INDEX IF NOT EXISTS idx_klinks_raw ON knowledge_links(target_kind, target_raw);

CREATE TABLE IF NOT EXISTS note_templates (
    template_id TEXT PRIMARY KEY, name TEXT NOT NULL, note_type TEXT NOT NULL DEFAULT 'permanent',
    description TEXT NOT NULL DEFAULT '', body_md TEXT NOT NULL DEFAULT '',
    is_builtin INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS graph_views (
    view_id TEXT PRIMARY KEY, name TEXT NOT NULL, filter_json TEXT NOT NULL DEFAULT '{}',
    layout_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS canvas_boards (
    canvas_id TEXT PRIMARY KEY, title TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
    nodes_json TEXT NOT NULL DEFAULT '[]', edges_json TEXT NOT NULL DEFAULT '[]',
    viewport_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_canvas_updated ON canvas_boards(updated_at DESC);

CREATE TABLE IF NOT EXISTS flashcards (
    card_id TEXT PRIMARY KEY, source_kind TEXT NOT NULL DEFAULT 'manual', source_id TEXT NOT NULL DEFAULT '',
    deck TEXT NOT NULL DEFAULT 'Default', card_type TEXT NOT NULL DEFAULT 'qa',
    front_md TEXT NOT NULL DEFAULT '', back_md TEXT NOT NULL DEFAULT '', tags_json TEXT NOT NULL DEFAULT '[]',
    stability REAL NOT NULL DEFAULT 0.0, difficulty REAL NOT NULL DEFAULT 5.0,
    elapsed_days REAL NOT NULL DEFAULT 0.0, scheduled_days REAL NOT NULL DEFAULT 0.0,
    reps INTEGER NOT NULL DEFAULT 0, lapses INTEGER NOT NULL DEFAULT 0, state TEXT NOT NULL DEFAULT 'new',
    due_at TEXT NOT NULL DEFAULT '', last_review_at TEXT NOT NULL DEFAULT '',
    suspended INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_flashcards_due ON flashcards(suspended, due_at);
CREATE INDEX IF NOT EXISTS idx_flashcards_source ON flashcards(source_kind, source_id);
CREATE INDEX IF NOT EXISTS idx_flashcards_deck ON flashcards(deck);

CREATE TABLE IF NOT EXISTS flashcard_reviews (
    review_id INTEGER PRIMARY KEY AUTOINCREMENT,
    card_id TEXT NOT NULL REFERENCES flashcards(card_id) ON DELETE CASCADE,
    rating INTEGER NOT NULL, prev_state TEXT NOT NULL DEFAULT '', next_state TEXT NOT NULL DEFAULT '',
    scheduled_days REAL NOT NULL DEFAULT 0.0, reviewed_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_fcreviews_card ON flashcard_reviews(card_id, reviewed_at DESC);
CREATE INDEX IF NOT EXISTS idx_fcreviews_time ON flashcard_reviews(reviewed_at DESC);

CREATE TABLE IF NOT EXISTS file_revisions (
    rev_id TEXT PRIMARY KEY, item_id TEXT NOT NULL DEFAULT '', rel_path TEXT NOT NULL DEFAULT '',
    sha256 TEXT NOT NULL DEFAULT '', size_bytes INTEGER NOT NULL DEFAULT 0,
    mime_type TEXT NOT NULL DEFAULT '', encoding TEXT NOT NULL DEFAULT 'utf-8',
    snapshot_path TEXT NOT NULL DEFAULT '', summary TEXT NOT NULL DEFAULT '',
    diff_preview TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_filerev_path ON file_revisions(rel_path, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_filerev_item ON file_revisions(item_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_filerev_time ON file_revisions(created_at DESC);

CREATE TABLE IF NOT EXISTS sync_oplog (
    op_id TEXT PRIMARY KEY, hlc_wall_ms INTEGER NOT NULL, hlc_logical INTEGER NOT NULL,
    device_id TEXT NOT NULL, entity_type TEXT NOT NULL, entity_id TEXT NOT NULL,
    merge_strategy TEXT NOT NULL DEFAULT 'lww_register', is_deleted INTEGER NOT NULL DEFAULT 0,
    payload_json TEXT NOT NULL DEFAULT '{}', schema_rev INTEGER NOT NULL DEFAULT 9,
    created_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_sync_oplog_hlc ON sync_oplog(hlc_wall_ms, hlc_logical, device_id);
CREATE INDEX IF NOT EXISTS idx_sync_oplog_entity
    ON sync_oplog(entity_type, entity_id, hlc_wall_ms DESC, hlc_logical DESC, device_id DESC);

CREATE TABLE IF NOT EXISTS sync_peer_watermarks (
    peer_id TEXT PRIMARY KEY, last_hlc_wall_ms INTEGER NOT NULL DEFAULT 0,
    last_hlc_logical INTEGER NOT NULL DEFAULT 0, last_device_id TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS mcp_audit_log (
    audit_id INTEGER PRIMARY KEY AUTOINCREMENT, ts_utc TEXT NOT NULL, method TEXT NOT NULL,
    target TEXT NOT NULL, args_sha256 TEXT NOT NULL DEFAULT '', policy TEXT NOT NULL DEFAULT '',
    decision TEXT NOT NULL DEFAULT 'allowed', ipi_flagged INTEGER NOT NULL DEFAULT 0,
    detail TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_mcp_audit_ts ON mcp_audit_log(ts_utc DESC);

CREATE TABLE IF NOT EXISTS media_segments (
    id INTEGER PRIMARY KEY AUTOINCREMENT, file_id TEXT NOT NULL, segment_idx INTEGER NOT NULL,
    start_sec REAL NOT NULL, end_sec REAL NOT NULL, transcript TEXT NOT NULL DEFAULT '',
    visual_summary TEXT NOT NULL DEFAULT '', anatomy_json TEXT NOT NULL DEFAULT '{}',
    keyframe_relpath TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL DEFAULT '',
    detected_language TEXT NOT NULL DEFAULT '', genre_profile TEXT NOT NULL DEFAULT 'lecture',
    speaker_role TEXT NOT NULL DEFAULT '', confidence REAL NOT NULL DEFAULT 1.0,
    needs_review INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_media_segments_file_idx ON media_segments(file_id, segment_idx);
CREATE INDEX IF NOT EXISTS idx_media_segments_file_start ON media_segments(file_id, start_sec);
CREATE INDEX IF NOT EXISTS idx_media_segments_lang_genre ON media_segments(detected_language, genre_profile);
CREATE INDEX IF NOT EXISTS idx_media_segments_review ON media_segments(file_id, needs_review);

CREATE TABLE IF NOT EXISTS embedding_spaces (
    space_id TEXT PRIMARY KEY, provider TEXT NOT NULL, model TEXT NOT NULL,
    dim INTEGER NOT NULL, active INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_embedding_spaces_active ON embedding_spaces(active);

CREATE TABLE IF NOT EXISTS chunk_vectors_v2 (
    chunk_id INTEGER NOT NULL, space_id TEXT NOT NULL, dim INTEGER NOT NULL,
    vector BLOB NOT NULL, chunk_sha256 TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT '', PRIMARY KEY (chunk_id, space_id)
);
CREATE INDEX IF NOT EXISTS idx_chunk_vectors_v2_space ON chunk_vectors_v2(space_id);
CREATE INDEX IF NOT EXISTS idx_chunk_vectors_v2_sha ON chunk_vectors_v2(space_id, chunk_sha256);

CREATE TABLE IF NOT EXISTS web_cache (
    url_hash TEXT PRIMARY KEY, canonical_url TEXT NOT NULL, domain TEXT NOT NULL DEFAULT '',
    etag TEXT NOT NULL DEFAULT '', last_modified TEXT NOT NULL DEFAULT '',
    content_type TEXT NOT NULL DEFAULT '', fetched_via TEXT NOT NULL DEFAULT 'static_w0',
    title TEXT NOT NULL DEFAULT '', outline_json TEXT NOT NULL DEFAULT '{}',
    markdown_text TEXT NOT NULL DEFAULT '', token_count INTEGER NOT NULL DEFAULT 0,
    fetched_at TEXT NOT NULL DEFAULT '', expires_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_web_cache_expires ON web_cache(expires_at);
CREATE INDEX IF NOT EXISTS idx_web_cache_domain ON web_cache(domain, fetched_at DESC);
"""

_V120_ADDITIVE_TABLES_SQL = """
CREATE TABLE IF NOT EXISTS translation_memory (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_sha256 TEXT NOT NULL,
    src_lang TEXT NOT NULL,
    dst_lang TEXT NOT NULL,
    glossary_hash TEXT NOT NULL DEFAULT '',
    source_text TEXT NOT NULL,
    translated_text TEXT NOT NULL,
    engine TEXT NOT NULL DEFAULT 'local',
    verified INTEGER NOT NULL DEFAULT 0,
    use_count INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(source_sha256, src_lang, dst_lang, glossary_hash)
);
CREATE INDEX IF NOT EXISTS idx_tm_lookup
    ON translation_memory(source_sha256, src_lang, dst_lang, glossary_hash);
CREATE INDEX IF NOT EXISTS idx_tm_langs
    ON translation_memory(src_lang, dst_lang, verified);

CREATE TABLE IF NOT EXISTS citation_edges (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    src_doi TEXT NOT NULL,
    dst_doi TEXT NOT NULL,
    relation_type TEXT NOT NULL DEFAULT 'cites',
    src_doc_id INTEGER,
    dst_doc_id INTEGER,
    openalex_id TEXT NOT NULL DEFAULT '',
    weight REAL NOT NULL DEFAULT 1.0,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(src_doi, dst_doi, relation_type)
);
CREATE INDEX IF NOT EXISTS idx_citation_edges_src ON citation_edges(src_doi);
CREATE INDEX IF NOT EXISTS idx_citation_edges_dst ON citation_edges(dst_doi);
CREATE INDEX IF NOT EXISTS idx_citation_edges_docs ON citation_edges(src_doc_id, dst_doc_id);
"""

GENESIS_SCHEMA_SQL = GENESIS_SCHEMA_SQL + _V120_ADDITIVE_TABLES_SQL + _V130_ADDITIVE_TABLES_SQL

_ITEMS_FTS5_SQL = """
CREATE VIRTUAL TABLE IF NOT EXISTS items_fts USING fts5(
    item_id UNINDEXED, name, name_ascii, parent_path, keywords, tokenize='unicode61'
);
"""
_ITEMS_FTS_FALLBACK_SQL = """
CREATE TABLE IF NOT EXISTS items_fts (
    item_id TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', name_ascii TEXT NOT NULL DEFAULT '',
    parent_path TEXT NOT NULL DEFAULT '', keywords TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_items_fts_ascii ON items_fts(name_ascii);
"""
_CHUNKS_FTS5_GENESIS_SQL = """
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
    chunk_id UNINDEXED, item_id UNINDEXED, text_ascii, formula_tokens, tokenize='unicode61'
);
"""
_NOTES_FTS5_SQL = """
CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING fts5(
    note_id UNINDEXED, title, title_ascii, aliases, tags, body_ascii, tokenize='unicode61'
);
"""
_NOTES_FTS_FALLBACK_SQL = """
CREATE TABLE IF NOT EXISTS notes_fts (
    note_id TEXT PRIMARY KEY, title TEXT NOT NULL DEFAULT '', title_ascii TEXT NOT NULL DEFAULT '',
    aliases TEXT NOT NULL DEFAULT '', tags TEXT NOT NULL DEFAULT '', body_ascii TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_notes_fts_title ON notes_fts(title_ascii);
"""


def _table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    return {str(r[1]) for r in conn.execute(f"PRAGMA table_info({table_name})").fetchall()}


def _ensure_fts_tables(conn: sqlite3.Connection) -> Tuple[bool, bool, bool]:
    try:
        conn.executescript(_ITEMS_FTS5_SQL)
        has_fts5 = True
    except sqlite3.OperationalError:
        conn.executescript(_ITEMS_FTS_FALLBACK_SQL)
        has_fts5 = False
    try:
        conn.executescript(_CHUNKS_FTS5_GENESIS_SQL)
        has_chunks_fts = True
    except sqlite3.OperationalError:
        has_chunks_fts = False
    try:
        conn.executescript(_NOTES_FTS5_SQL)
        has_notes_fts = True
    except sqlite3.OperationalError:
        conn.executescript(_NOTES_FTS_FALLBACK_SQL)
        has_notes_fts = False
    return has_fts5, has_chunks_fts, has_notes_fts


_GENESIS_BTREE_INDEX_SPECS: Tuple[Tuple[str, Tuple[str, ...], str], ...] = (
    ("doc_chunks", ("doc_uid",), "CREATE INDEX IF NOT EXISTS idx_doc_chunks_doc_uid ON doc_chunks(doc_uid)"),
    ("doc_chunks", ("embed_model",), "CREATE INDEX IF NOT EXISTS idx_doc_chunks_embed_model ON doc_chunks(embed_model)"),
    ("items", ("parent_path", "name"), "CREATE INDEX IF NOT EXISTS idx_items_parent_name ON items(parent_path, name)"),
    ("items", ("size", "modified_time"), "CREATE INDEX IF NOT EXISTS idx_items_size_mtime ON items(size, modified_time)"),
    ("documents", ("reading_status", "is_starred", "content_status"), "CREATE INDEX IF NOT EXISTS idx_documents_facets ON documents(reading_status, is_starred, content_status)"),
    ("doc_chunks", ("chunk_sha256",), "CREATE INDEX IF NOT EXISTS idx_doc_chunks_sha ON doc_chunks(chunk_sha256)"),
    ("media_segments", ("detected_language", "genre_profile"), "CREATE INDEX IF NOT EXISTS idx_media_segments_lang_genre ON media_segments(detected_language, genre_profile)"),
    ("media_segments", ("file_id", "needs_review"), "CREATE INDEX IF NOT EXISTS idx_media_segments_review ON media_segments(file_id, needs_review)"),
)


def _upgrade_chunks_fts_formula_column(conn: sqlite3.Connection) -> bool:
    row = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='chunks_fts'").fetchone()
    if row is None:
        try:
            conn.executescript(_CHUNKS_FTS5_GENESIS_SQL)
            return True
        except sqlite3.OperationalError:
            return False
    if "fts5" not in str(row[0] or "").lower():
        return False
    if "formula_tokens" in _table_columns(conn, "chunks_fts"):
        return True
    try:
        conn.execute("DROP TABLE IF EXISTS chunks_fts")
        conn.executescript(_CHUNKS_FTS5_GENESIS_SQL)
        if _table_columns(conn, "doc_chunks"):
            conn.execute(
                "INSERT INTO chunks_fts(chunk_id, item_id, text_ascii, formula_tokens) "
                "SELECT chunk_id, item_id, text_ascii, COALESCE(formula_tokens, '') FROM doc_chunks"
            )
        return True
    except sqlite3.OperationalError:
        return False


def apply_genesis_additions(conn: sqlite3.Connection) -> bool:
    """Apply non-destructive Genesis v1.0.0 columns, 5 B-tree indexes, and formula FTS column."""
    doc_cols = _table_columns(conn, "documents")
    if doc_cols:
        if "language" not in doc_cols:
            conn.execute("ALTER TABLE documents ADD COLUMN language TEXT NOT NULL DEFAULT ''")
        if "formula_count" not in doc_cols:
            conn.execute("ALTER TABLE documents ADD COLUMN formula_count INTEGER NOT NULL DEFAULT 0")
    chunk_cols = _table_columns(conn, "doc_chunks")
    if chunk_cols:
        if "formula_tokens" not in chunk_cols:
            conn.execute("ALTER TABLE doc_chunks ADD COLUMN formula_tokens TEXT NOT NULL DEFAULT ''")
        if "chunk_sha256" not in chunk_cols:
            conn.execute("ALTER TABLE doc_chunks ADD COLUMN chunk_sha256 TEXT NOT NULL DEFAULT ''")
    media_cols = _table_columns(conn, "media_segments")
    if media_cols:
        for col_name, col_ddl in (
            ("detected_language", "TEXT NOT NULL DEFAULT ''"),
            ("genre_profile", "TEXT NOT NULL DEFAULT 'lecture'"),
            ("speaker_role", "TEXT NOT NULL DEFAULT ''"),
            ("confidence", "REAL NOT NULL DEFAULT 1.0"),
            ("needs_review", "INTEGER NOT NULL DEFAULT 0"),
        ):
            if col_name not in media_cols:
                conn.execute(f"ALTER TABLE media_segments ADD COLUMN {col_name} {col_ddl}")
    for table_name, required_cols, index_sql in _GENESIS_BTREE_INDEX_SPECS:
        cols = _table_columns(conn, table_name)
        if cols and all(col in cols for col in required_cols):
            conn.execute(index_sql)
    conn.executescript(
        "CREATE TABLE IF NOT EXISTS web_cache ("
        "url_hash TEXT PRIMARY KEY, canonical_url TEXT NOT NULL, domain TEXT NOT NULL DEFAULT '', "
        "etag TEXT NOT NULL DEFAULT '', last_modified TEXT NOT NULL DEFAULT '', content_type TEXT NOT NULL DEFAULT '', "
        "fetched_via TEXT NOT NULL DEFAULT 'static_w0', title TEXT NOT NULL DEFAULT '', outline_json TEXT NOT NULL DEFAULT '{}', "
        "markdown_text TEXT NOT NULL DEFAULT '', token_count INTEGER NOT NULL DEFAULT 0, "
        "fetched_at TEXT NOT NULL DEFAULT '', expires_at TEXT NOT NULL DEFAULT '');"
        "CREATE INDEX IF NOT EXISTS idx_web_cache_expires ON web_cache(expires_at);"
        "CREATE INDEX IF NOT EXISTS idx_web_cache_domain ON web_cache(domain, fetched_at DESC);"
    )
    conn.executescript(_V120_ADDITIVE_TABLES_SQL)
    conn.executescript(_V130_ADDITIVE_TABLES_SQL)
    return _upgrade_chunks_fts_formula_column(conn)


_V10_REQUIRED_TABLES = frozenset({
    "items", "documents", "doc_chunks", "media_segments", "web_cache", "translation_memory",
    "citation_edges", "kg_triples", "kg_entity_synonyms", "merkle_nodes", "items_fts", "notes_fts",
})


def _detect_existing_v10_fts(conn: sqlite3.Connection) -> Optional[Tuple[bool, bool, bool]]:
    """Fast-path check for already-current v10 Genesis DBs to skip DDL and `PRAGMA integrity_check`."""
    rows = conn.execute("SELECT name, sql FROM sqlite_master WHERE type='table'").fetchall()
    sql_map = {str(r[0]): str(r[1] or "").lower() for r in rows}
    if not _V10_REQUIRED_TABLES.issubset(sql_map):
        return None
    has_chunks_fts = "fts5" in sql_map.get("chunks_fts", "")
    if has_chunks_fts and "formula_tokens" not in _table_columns(conn, "chunks_fts"):
        return None
    if (
        "formula_count" not in _table_columns(conn, "documents")
        or "chunk_sha256" not in _table_columns(conn, "doc_chunks")
        or "needs_review" not in _table_columns(conn, "media_segments")
    ):
        return None
    return "fts5" in sql_map.get("items_fts", ""), has_chunks_fts, "fts5" in sql_map.get("notes_fts", "")


def auto_upgrade_legacy_db(conn: sqlite3.Connection, db_file: Optional[Path] = None) -> Tuple[bool, bool, bool]:
    """Bootstrap a fresh Genesis v1.0.0 DB or non-destructively upgrade any legacy v1..v10 DB."""
    current = get_schema_version(conn)
    if current >= SCHEMA_VERSION and (fast_fts := _detect_existing_v10_fts(conn)) is not None:
        return fast_fts
    has_items = bool(conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='items'").fetchone())
    if current == 0 and not has_items:
        conn.executescript(GENESIS_SCHEMA_SQL)
        conn.executescript(GENESIS_BTREE_INDEXES_SQL)
        has_fts5, has_chunks_fts, has_notes_fts = _ensure_fts_tables(conn)
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        conn.commit()
        verify_sqlite_integrity(conn)
        return has_fts5, has_chunks_fts, has_notes_fts
    has_fts5 = init_base_schema(conn)
    has_chunks_fts, has_notes_fts = migrate_schema(conn, db_file=db_file)
    upgraded_chunks_fts = apply_genesis_additions(conn)
    has_chunks_fts = bool(has_chunks_fts or upgraded_chunks_fts)
    if get_schema_version(conn) < SCHEMA_VERSION:
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    conn.commit()
    verify_sqlite_integrity(conn)
    return has_fts5, has_chunks_fts, has_notes_fts


__all__ = [
    "GENESIS_BTREE_INDEXES_SQL", "GENESIS_SCHEMA_SQL", "GENESIS_SCHEMA_TAG", "SCHEMA_VERSION",
    "SCHEMA_VERSION_V10", "apply_genesis_additions", "apply_schema_v10", "auto_upgrade_legacy_db",
    "backup_v9_database", "get_schema_version", "init_base_schema", "migrate_schema", "verify_sqlite_integrity",
]
