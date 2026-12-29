"""Lược đồ SQLite (v1 → v10, WAL + FTS5/Fallback) và trình di trú không phá huỷ dữ liệu cho `storage.db`."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Optional, Tuple

from karius_academic_system.store.schema_v10 import SCHEMA_VERSION_V10, apply_schema_v10

SCHEMA_VERSION = SCHEMA_VERSION_V10

_SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS kv_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS folders (
    path TEXT PRIMARY KEY,
    id TEXT NOT NULL,
    depth INTEGER NOT NULL DEFAULT 0,
    parent_path TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL DEFAULT '',
    modified_time TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_folders_id ON folders(id);
CREATE INDEX IF NOT EXISTS idx_folders_parent ON folders(parent_path);
CREATE INDEX IF NOT EXISTS idx_folders_depth ON folders(depth);

CREATE TABLE IF NOT EXISTS items (
    id TEXT PRIMARY KEY,
    parent_path TEXT NOT NULL,
    name TEXT NOT NULL,
    name_ascii TEXT NOT NULL DEFAULT '',
    mime_type TEXT NOT NULL,
    size INTEGER NOT NULL DEFAULT 0,
    modified_time TEXT NOT NULL DEFAULT '',
    extra_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_items_parent ON items(parent_path);
CREATE INDEX IF NOT EXISTS idx_items_mime ON items(mime_type);
CREATE INDEX IF NOT EXISTS idx_items_size ON items(size);
CREATE INDEX IF NOT EXISTS idx_items_mod ON items(modified_time);
CREATE INDEX IF NOT EXISTS idx_items_name_ascii ON items(name_ascii);

CREATE TABLE IF NOT EXISTS folder_metadata (
    folder_id TEXT PRIMARY KEY,
    data_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS shortcuts (
    shortcut_id TEXT PRIMARY KEY,
    data_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS catalog_state (
    folder_path TEXT PRIMARY KEY,
    sheet_id TEXT NOT NULL DEFAULT '',
    sheet_name TEXT NOT NULL DEFAULT '',
    content_hash TEXT NOT NULL DEFAULT '',
    schema_version TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS undo_batches (
    batch_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    undone_at TEXT NOT NULL DEFAULT '',
    action_count INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS undo_actions (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id TEXT NOT NULL REFERENCES undo_batches(batch_id) ON DELETE CASCADE,
    op TEXT NOT NULL,
    item_id TEXT NOT NULL,
    old_name TEXT NOT NULL DEFAULT '',
    new_name TEXT NOT NULL DEFAULT '',
    old_parent_id TEXT NOT NULL DEFAULT '',
    new_parent_id TEXT NOT NULL DEFAULT '',
    path TEXT NOT NULL DEFAULT '',
    extra_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_undo_actions_batch ON undo_actions(batch_id);
"""

_FTS5_SCHEMA_SQL = """
CREATE VIRTUAL TABLE IF NOT EXISTS items_fts USING fts5(
    item_id UNINDEXED,
    name,
    name_ascii,
    parent_path,
    keywords,
    tokenize='unicode61'
);
"""

_FTS_FALLBACK_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS items_fts (
    item_id TEXT PRIMARY KEY,
    name TEXT NOT NULL DEFAULT '',
    name_ascii TEXT NOT NULL DEFAULT '',
    parent_path TEXT NOT NULL DEFAULT '',
    keywords TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_items_fts_ascii ON items_fts(name_ascii);
"""

# Schema v2 (KAS 2.0.0): tài liệu có định danh bền vững `doc_uid` + phân đoạn văn bản toàn văn.
_SCHEMA_V2_SQL = """
CREATE TABLE IF NOT EXISTS documents (
    doc_uid TEXT PRIMARY KEY,
    item_id TEXT NOT NULL UNIQUE,
    size INTEGER NOT NULL DEFAULT 0,
    modified_time TEXT NOT NULL DEFAULT '',
    sha256 TEXT NOT NULL DEFAULT '',
    content_status TEXT NOT NULL DEFAULT 'ok',
    chunk_count INTEGER NOT NULL DEFAULT 0,
    is_starred INTEGER NOT NULL DEFAULT 0,
    thumb_path TEXT NOT NULL DEFAULT '',
    reading_status TEXT NOT NULL DEFAULT 'unread',
    reading_locator TEXT NOT NULL DEFAULT '',
    reading_progress REAL NOT NULL DEFAULT 0.0,
    created_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_documents_sha ON documents(sha256);

CREATE TABLE IF NOT EXISTS doc_chunks (
    chunk_id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id TEXT NOT NULL,
    doc_uid TEXT NOT NULL DEFAULT '',
    chunk_index INTEGER NOT NULL DEFAULT 0,
    page_no INTEGER NOT NULL DEFAULT 0,
    heading TEXT NOT NULL DEFAULT '',
    text_content TEXT NOT NULL DEFAULT '',
    text_ascii TEXT NOT NULL DEFAULT '',
    locator TEXT NOT NULL DEFAULT '',
    embed_model TEXT NOT NULL DEFAULT '',
    vector_f32 BLOB,
    updated_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_doc_chunks_item ON doc_chunks(item_id);
"""

# Schema v3 (KAS 2.1.0): vector embeddings trong doc_chunks + ghi chú/highlight + lịch sử hội thoại AI.
_SCHEMA_V3_SQL = """
CREATE TABLE IF NOT EXISTS annotations (
    ann_id TEXT PRIMARY KEY,
    doc_uid TEXT NOT NULL,
    item_id TEXT NOT NULL DEFAULT '',
    locator TEXT NOT NULL DEFAULT '',
    quote_text TEXT NOT NULL DEFAULT '',
    note_md TEXT NOT NULL DEFAULT '',
    color TEXT NOT NULL DEFAULT 'yellow',
    created_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_annotations_doc ON annotations(doc_uid);
CREATE INDEX IF NOT EXISTS idx_annotations_item ON annotations(item_id);

CREATE TABLE IF NOT EXISTS ai_conversations (
    conv_id TEXT PRIMARY KEY,
    title TEXT NOT NULL DEFAULT '',
    scope_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_ai_conv_updated ON ai_conversations(updated_at DESC);

CREATE TABLE IF NOT EXISTS ai_messages (
    msg_id INTEGER PRIMARY KEY AUTOINCREMENT,
    conv_id TEXT NOT NULL REFERENCES ai_conversations(conv_id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    citations_json TEXT NOT NULL DEFAULT '[]',
    tool_calls_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_ai_msg_conv ON ai_messages(conv_id, msg_id);
"""

# Schema v4 (KAS 2.2.0): Thẻ phân cấp, Bộ sưu tập ảo (Bases), Trích dẫn học thuật (DOI/ISBN/BibTeX) & Ghi chú Wikilinks.
_SCHEMA_V4_SQL = """
CREATE TABLE IF NOT EXISTS tags (
    tag_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    color TEXT NOT NULL DEFAULT '#6366f1',
    parent_tag TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_tags_parent ON tags(parent_tag);

CREATE TABLE IF NOT EXISTS document_tags (
    doc_uid TEXT NOT NULL,
    tag_id INTEGER NOT NULL REFERENCES tags(tag_id) ON DELETE CASCADE,
    created_at TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (doc_uid, tag_id)
);
CREATE INDEX IF NOT EXISTS idx_doc_tags_tag ON document_tags(tag_id);

CREATE TABLE IF NOT EXISTS collections (
    col_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    filter_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS collection_items (
    col_id TEXT NOT NULL REFERENCES collections(col_id) ON DELETE CASCADE,
    doc_uid TEXT NOT NULL,
    added_at TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (col_id, doc_uid)
);

CREATE TABLE IF NOT EXISTS citations (
    doc_uid TEXT PRIMARY KEY,
    cite_key TEXT NOT NULL DEFAULT '',
    doi TEXT NOT NULL DEFAULT '',
    isbn TEXT NOT NULL DEFAULT '',
    arxiv_id TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    authors_json TEXT NOT NULL DEFAULT '[]',
    year INTEGER NOT NULL DEFAULT 0,
    venue TEXT NOT NULL DEFAULT '',
    publisher TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    bibtex_raw TEXT NOT NULL DEFAULT '',
    source_api TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_citations_key ON citations(cite_key);
CREATE INDEX IF NOT EXISTS idx_citations_doi ON citations(doi);
CREATE INDEX IF NOT EXISTS idx_citations_isbn ON citations(isbn);

CREATE TABLE IF NOT EXISTS notes (
    note_id TEXT PRIMARY KEY,
    doc_uid TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL,
    body_md TEXT NOT NULL DEFAULT '',
    links_json TEXT NOT NULL DEFAULT '[]',
    obsidian_rel_path TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_notes_doc ON notes(doc_uid);
CREATE INDEX IF NOT EXISTS idx_notes_title ON notes(title);
"""

# Schema v5 (KAS 2.3.0): Đồng bộ 2 chiều (PC <-> Android LAN Delta Sync & Local <-> Cloud bisync), Offline Pinning & Giải quyết Xung đột.
_SCHEMA_V5_SQL = """
CREATE TABLE IF NOT EXISTS sync_peers (
    peer_id TEXT PRIMARY KEY,
    peer_name TEXT NOT NULL DEFAULT '',
    peer_kind TEXT NOT NULL DEFAULT 'gdrive',
    endpoint_url TEXT NOT NULL DEFAULT '',
    device_id TEXT NOT NULL DEFAULT '',
    changes_page_token TEXT NOT NULL DEFAULT '',
    last_sync_at TEXT NOT NULL DEFAULT '',
    meta_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS sync_states (
    peer_id TEXT NOT NULL,
    rel_path TEXT NOT NULL,
    doc_uid TEXT NOT NULL DEFAULT '',
    base_local_sha256 TEXT NOT NULL DEFAULT '',
    base_remote_id TEXT NOT NULL DEFAULT '',
    base_remote_hash TEXT NOT NULL DEFAULT '',
    base_remote_mtime TEXT NOT NULL DEFAULT '',
    pinned INTEGER NOT NULL DEFAULT 0,
    last_synced_at TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (peer_id, rel_path)
);
CREATE INDEX IF NOT EXISTS idx_sync_states_pinned ON sync_states(pinned);
CREATE INDEX IF NOT EXISTS idx_sync_states_doc ON sync_states(doc_uid);

CREATE TABLE IF NOT EXISTS sync_conflicts (
    conflict_id TEXT PRIMARY KEY,
    peer_id TEXT NOT NULL,
    rel_path TEXT NOT NULL,
    doc_uid TEXT NOT NULL DEFAULT '',
    local_sha256 TEXT NOT NULL DEFAULT '',
    remote_sha256 TEXT NOT NULL DEFAULT '',
    local_mtime TEXT NOT NULL DEFAULT '',
    remote_mtime TEXT NOT NULL DEFAULT '',
    remote_id TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL DEFAULT 'both_modified',
    status TEXT NOT NULL DEFAULT 'open',
    resolution TEXT NOT NULL DEFAULT '',
    backup_path TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT '',
    resolved_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_sync_conflicts_status ON sync_conflicts(status, peer_id);

CREATE TABLE IF NOT EXISTS sync_runs (
    run_id TEXT PRIMARY KEY,
    peer_id TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'bisync',
    execute INTEGER NOT NULL DEFAULT 0,
    pushed INTEGER NOT NULL DEFAULT 0,
    pulled INTEGER NOT NULL DEFAULT 0,
    conflicts INTEGER NOT NULL DEFAULT 0,
    pinned_synced INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'ok',
    started_at TEXT NOT NULL DEFAULT '',
    finished_at TEXT NOT NULL DEFAULT '',
    summary_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_sync_runs_peer ON sync_runs(peer_id, started_at DESC);
"""

# Schema v6 (KAS 2.6.0): Hệ thống Second Brain & Mạng lưới Liên kết Tri thức kiểu Obsidian (Knowledge Graph).
_SCHEMA_V6_SQL = """
CREATE TABLE IF NOT EXISTS knowledge_links (
    link_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_kind TEXT NOT NULL,
    source_id TEXT NOT NULL,
    target_kind TEXT NOT NULL,
    target_id TEXT NOT NULL,
    target_raw TEXT NOT NULL DEFAULT '',
    target_heading TEXT NOT NULL DEFAULT '',
    alias_text TEXT NOT NULL DEFAULT '',
    relation TEXT NOT NULL DEFAULT 'wikilink',
    context_snippet TEXT NOT NULL DEFAULT '',
    weight REAL NOT NULL DEFAULT 1.0,
    is_manual INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_klinks_source ON knowledge_links(source_kind, source_id);
CREATE INDEX IF NOT EXISTS idx_klinks_target ON knowledge_links(target_kind, target_id);
CREATE INDEX IF NOT EXISTS idx_klinks_relation ON knowledge_links(relation);
CREATE INDEX IF NOT EXISTS idx_klinks_raw ON knowledge_links(target_kind, target_raw);

CREATE TABLE IF NOT EXISTS note_templates (
    template_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    note_type TEXT NOT NULL DEFAULT 'permanent',
    description TEXT NOT NULL DEFAULT '',
    body_md TEXT NOT NULL DEFAULT '',
    is_builtin INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS graph_views (
    view_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    filter_json TEXT NOT NULL DEFAULT '{}',
    layout_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
);
"""

# Schema v7 (KAS 2.7.0): Knowledge Canvas không gian (JSON Canvas 1.0) & Ôn tập ngắt quãng FSRS v4.5.
_SCHEMA_V7_SQL = """
CREATE TABLE IF NOT EXISTS canvas_boards (
    canvas_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    nodes_json TEXT NOT NULL DEFAULT '[]',
    edges_json TEXT NOT NULL DEFAULT '[]',
    viewport_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_canvas_updated ON canvas_boards(updated_at DESC);

CREATE TABLE IF NOT EXISTS flashcards (
    card_id TEXT PRIMARY KEY,
    source_kind TEXT NOT NULL DEFAULT 'manual',
    source_id TEXT NOT NULL DEFAULT '',
    deck TEXT NOT NULL DEFAULT 'Mặc định',
    card_type TEXT NOT NULL DEFAULT 'qa',
    front_md TEXT NOT NULL DEFAULT '',
    back_md TEXT NOT NULL DEFAULT '',
    tags_json TEXT NOT NULL DEFAULT '[]',
    stability REAL NOT NULL DEFAULT 0.0,
    difficulty REAL NOT NULL DEFAULT 5.0,
    elapsed_days REAL NOT NULL DEFAULT 0.0,
    scheduled_days REAL NOT NULL DEFAULT 0.0,
    reps INTEGER NOT NULL DEFAULT 0,
    lapses INTEGER NOT NULL DEFAULT 0,
    state TEXT NOT NULL DEFAULT 'new',
    due_at TEXT NOT NULL DEFAULT '',
    last_review_at TEXT NOT NULL DEFAULT '',
    suspended INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_flashcards_due ON flashcards(suspended, due_at);
CREATE INDEX IF NOT EXISTS idx_flashcards_source ON flashcards(source_kind, source_id);
CREATE INDEX IF NOT EXISTS idx_flashcards_deck ON flashcards(deck);

CREATE TABLE IF NOT EXISTS flashcard_reviews (
    review_id INTEGER PRIMARY KEY AUTOINCREMENT,
    card_id TEXT NOT NULL REFERENCES flashcards(card_id) ON DELETE CASCADE,
    rating INTEGER NOT NULL,
    prev_state TEXT NOT NULL DEFAULT '',
    next_state TEXT NOT NULL DEFAULT '',
    scheduled_days REAL NOT NULL DEFAULT 0.0,
    reviewed_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_fcreviews_card ON flashcard_reviews(card_id, reviewed_at DESC);
CREATE INDEX IF NOT EXISTS idx_fcreviews_time ON flashcard_reviews(reviewed_at DESC);
"""

# Schema v8 (KAS 2.8.0): Lịch sử phiên bản chỉnh sửa tệp (File Studio Snapshots & Diff)
_SCHEMA_V8_SQL = """
CREATE TABLE IF NOT EXISTS file_revisions (
    rev_id TEXT PRIMARY KEY,
    item_id TEXT NOT NULL DEFAULT '',
    rel_path TEXT NOT NULL DEFAULT '',
    sha256 TEXT NOT NULL DEFAULT '',
    size_bytes INTEGER NOT NULL DEFAULT 0,
    mime_type TEXT NOT NULL DEFAULT '',
    encoding TEXT NOT NULL DEFAULT 'utf-8',
    snapshot_path TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    diff_preview TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_filerev_path ON file_revisions(rel_path, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_filerev_item ON file_revisions(item_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_filerev_time ON file_revisions(created_at DESC);
"""

# Schema v9 (KAS v3.5+ / ADR-03 & ADR-02): Nhật ký thao tác HLC/CRDT bất biến, mốc đồng bộ ngang hàng & nhật ký kiểm toán MCP
_SCHEMA_V9_SQL = """
CREATE TABLE IF NOT EXISTS sync_oplog (
    op_id TEXT PRIMARY KEY,
    hlc_wall_ms INTEGER NOT NULL,
    hlc_logical INTEGER NOT NULL,
    device_id TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    merge_strategy TEXT NOT NULL DEFAULT 'lww_register',
    is_deleted INTEGER NOT NULL DEFAULT 0,
    payload_json TEXT NOT NULL DEFAULT '{}',
    schema_rev INTEGER NOT NULL DEFAULT 9,
    created_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_sync_oplog_hlc
    ON sync_oplog(hlc_wall_ms, hlc_logical, device_id);
CREATE INDEX IF NOT EXISTS idx_sync_oplog_entity
    ON sync_oplog(entity_type, entity_id, hlc_wall_ms DESC, hlc_logical DESC, device_id DESC);

CREATE TABLE IF NOT EXISTS sync_peer_watermarks (
    peer_id TEXT PRIMARY KEY,
    last_hlc_wall_ms INTEGER NOT NULL DEFAULT 0,
    last_hlc_logical INTEGER NOT NULL DEFAULT 0,
    last_device_id TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS mcp_audit_log (
    audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_utc TEXT NOT NULL,
    method TEXT NOT NULL,
    target TEXT NOT NULL,
    args_sha256 TEXT NOT NULL DEFAULT '',
    policy TEXT NOT NULL DEFAULT '',
    decision TEXT NOT NULL DEFAULT 'allowed',
    ipi_flagged INTEGER NOT NULL DEFAULT 0,
    detail TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_mcp_audit_ts ON mcp_audit_log(ts_utc DESC);
"""

_CHUNKS_FTS5_SQL = """
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
    chunk_id UNINDEXED,
    item_id UNINDEXED,
    text_ascii,
    tokenize='unicode61'
);
"""

_NOTES_FTS5_SQL = """
CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING fts5(
    note_id UNINDEXED,
    title,
    title_ascii,
    aliases,
    tags,
    body_ascii,
    tokenize='unicode61'
);
"""

_NOTES_FTS_FALLBACK_SQL = """
CREATE TABLE IF NOT EXISTS notes_fts (
    note_id TEXT PRIMARY KEY,
    title TEXT NOT NULL DEFAULT '',
    title_ascii TEXT NOT NULL DEFAULT '',
    aliases TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '',
    body_ascii TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_notes_fts_title ON notes_fts(title_ascii);
"""


def get_schema_version(conn: sqlite3.Connection) -> int:
    """Đọc phiên bản lược đồ hiện hành từ `PRAGMA user_version`."""
    return int(conn.execute("PRAGMA user_version").fetchone()[0])


def init_base_schema(conn: sqlite3.Connection) -> bool:
    """Khởi tạo bảng nền v1 + bảng tìm kiếm `items_fts` (FTS5 hoặc fallback); trả về `has_fts5`."""
    conn.executescript(_SCHEMA_SQL)
    try:
        conn.executescript(_FTS5_SCHEMA_SQL)
        return True
    except sqlite3.OperationalError:
        conn.executescript(_FTS_FALLBACK_SCHEMA_SQL)
        return False


def _ensure_columns(conn: sqlite3.Connection, table: str, specs: tuple[tuple[str, str], ...]) -> None:
    cols = {str(r[1]) for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    for col_name, col_ddl in specs:
        if col_name not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_ddl}")


def migrate_schema(conn: sqlite3.Connection, db_file: Optional[Path] = None) -> Tuple[bool, bool]:
    """Di trú lược đồ không phá huỷ dữ liệu theo `PRAGMA user_version` (v0/v1 -> ... -> v9 -> v10).

    Trả về `(has_chunks_fts, has_notes_fts)`.
    """
    current = get_schema_version(conn)
    version_scripts = (
        (2, _SCHEMA_V2_SQL),
        (3, _SCHEMA_V3_SQL),
        (4, _SCHEMA_V4_SQL),
        (5, _SCHEMA_V5_SQL),
        (6, _SCHEMA_V6_SQL),
        (7, _SCHEMA_V7_SQL),
        (8, _SCHEMA_V8_SQL),
        (9, _SCHEMA_V9_SQL),
    )
    for target_ver, ddl in version_scripts:
        if current < target_ver:
            conn.executescript(ddl)
            if target_ver == 3:
                _ensure_columns(
                    conn,
                    "doc_chunks",
                    (
                        ("locator", "TEXT NOT NULL DEFAULT ''"),
                        ("embed_model", "TEXT NOT NULL DEFAULT ''"),
                        ("vector_f32", "BLOB"),
                    ),
                )
            elif target_ver == 4:
                _ensure_columns(
                    conn,
                    "documents",
                    (
                        ("thumb_path", "TEXT NOT NULL DEFAULT ''"),
                        ("reading_status", "TEXT NOT NULL DEFAULT 'unread'"),
                        ("reading_locator", "TEXT NOT NULL DEFAULT ''"),
                        ("reading_progress", "REAL NOT NULL DEFAULT 0.0"),
                    ),
                )
            elif target_ver == 6:
                _ensure_columns(
                    conn,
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
                )
                conn.execute("CREATE INDEX IF NOT EXISTS idx_notes_type ON notes(note_type)")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_notes_daily ON notes(daily_date)")

    try:
        conn.executescript(_CHUNKS_FTS5_SQL)
        has_chunks_fts = True
    except sqlite3.OperationalError:
        has_chunks_fts = False

    try:
        conn.executescript(_NOTES_FTS5_SQL)
        has_notes_fts = True
    except sqlite3.OperationalError:
        has_notes_fts = False
        conn.executescript(_NOTES_FTS_FALLBACK_SQL)

    if current < SCHEMA_VERSION:
        apply_schema_v10(conn, previous_version=current, db_file=db_file)

    return has_chunks_fts, has_notes_fts


__all__ = [
    "SCHEMA_VERSION",
    "_SCHEMA_SQL",
    "_FTS5_SCHEMA_SQL",
    "_FTS_FALLBACK_SCHEMA_SQL",
    "_SCHEMA_V2_SQL",
    "_SCHEMA_V3_SQL",
    "_SCHEMA_V4_SQL",
    "_SCHEMA_V5_SQL",
    "_SCHEMA_V6_SQL",
    "_SCHEMA_V7_SQL",
    "_SCHEMA_V8_SQL",
    "_SCHEMA_V9_SQL",
    "_CHUNKS_FTS5_SQL",
    "_NOTES_FTS5_SQL",
    "_NOTES_FTS_FALLBACK_SQL",
    "get_schema_version",
    "init_base_schema",
    "migrate_schema",
]
