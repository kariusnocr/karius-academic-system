"""Legacy SQLite DDL definitions v5..v9 split out from `store.schema_v1_v9` (verbatim SQL, L2)."""

from __future__ import annotations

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

__all__ = [
    "_SCHEMA_V5_SQL",
    "_SCHEMA_V6_SQL",
    "_SCHEMA_V7_SQL",
    "_SCHEMA_V8_SQL",
    "_SCHEMA_V9_SQL",
]
