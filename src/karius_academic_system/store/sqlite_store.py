"""Tầng lưu trữ SQLite tập trung (`storage.db`, WAL + FTS5) và Unified Undo Journal."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from karius_academic_system.core.config import FOLDER_MIME, db_path
from karius_academic_system.core.models import UndoAction
from karius_academic_system.core.utils import nfc, now_stamp, now_utc_iso, strip_accents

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


SCHEMA_VERSION = 9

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

CHUNK_TARGET_CHARS = 1200
MAX_CHUNKS_PER_DOC = 500


def new_doc_uid() -> str:
    """Sinh `doc_uid` 32 ký tự hex sắp xếp theo thời gian (kiểu UUIDv7: 48-bit ms + ngẫu nhiên)."""
    ms = int(time.time() * 1000) & ((1 << 48) - 1)
    return f"{ms:012x}" + os.urandom(10).hex()


def split_text_chunks(text: str, target: int = CHUNK_TARGET_CHARS) -> List[Tuple[int, str, str]]:
    """Chia văn bản thành các phân đoạn `(page_no, heading, text)`; ngắt trang bằng ký tự form-feed `\\f`."""
    out: List[Tuple[int, str, str]] = []
    pages = (text or "").split("\f")
    for page_idx, page in enumerate(pages, start=1):
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", page) if p.strip()]
        buf: List[str] = []
        size = 0
        heading = ""

        def flush() -> None:
            nonlocal buf, size
            if buf:
                out.append((page_idx if len(pages) > 1 else 0, heading, "\n\n".join(buf)))
                buf, size = [], 0

        for para in paragraphs:
            first = para.splitlines()[0].strip()
            if len(first) <= 80 and (first.isupper() or first.startswith("#") or re.match(r"^(chương|phần|mục|chapter|section)\b", first, re.I)):
                flush()
                heading = first.lstrip("# ").strip()
            while len(para) > target * 2:
                cut = para.rfind(" ", 0, target)
                cut = cut if cut > target // 2 else target
                buf.append(para[:cut])
                size += cut
                flush()
                para = para[cut:].strip()
            buf.append(para)
            size += len(para)
            if size >= target:
                flush()
        flush()
        if len(out) >= MAX_CHUNKS_PER_DOC:
            break
    return out[:MAX_CHUNKS_PER_DOC]


class StorageDB:
    """Cơ sở dữ liệu SQLite (WAL + FTS5 / Android Fallback) lưu chỉ mục kho, trạng thái danh mục và sổ cái hoàn tác."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = Path(path) if path else db_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self.has_fts5 = True
        self.has_chunks_fts = False
        self.has_notes_fts = False
        self.has_sqlite_vec = self._try_load_sqlite_vec()
        self._init_schema()

    def _try_load_sqlite_vec(self) -> bool:
        """Tự động nạp tiện ích mở rộng `sqlite-vec` nếu được cài (tuỳ chọn, fallback thuần Python)."""
        try:
            import sqlite_vec  # type: ignore

            self._conn.enable_load_extension(True)
            sqlite_vec.load(self._conn)
            self._conn.enable_load_extension(False)
            return True
        except Exception:
            try:
                self._conn.enable_load_extension(False)
            except Exception:
                pass
            return False

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(_SCHEMA_SQL)
            try:
                self._conn.executescript(_FTS5_SCHEMA_SQL)
                self.has_fts5 = True
            except sqlite3.OperationalError:
                self.has_fts5 = False
                self._conn.executescript(_FTS_FALLBACK_SCHEMA_SQL)
            self._migrate()
            self._conn.commit()

    def schema_version(self) -> int:
        with self._lock:
            return int(self._conn.execute("PRAGMA user_version").fetchone()[0])

    def _migrate(self) -> None:
        """Di trú lược đồ không phá huỷ dữ liệu theo `PRAGMA user_version` (v0/v1 → ... → v8 → v9)."""
        current = int(self._conn.execute("PRAGMA user_version").fetchone()[0])
        if current < 2:
            self._conn.executescript(_SCHEMA_V2_SQL)
        if current < 3:
            self._conn.executescript(_SCHEMA_V3_SQL)
            cols = {r[1] for r in self._conn.execute("PRAGMA table_info(doc_chunks)").fetchall()}
            if "locator" not in cols:
                self._conn.execute("ALTER TABLE doc_chunks ADD COLUMN locator TEXT NOT NULL DEFAULT ''")
            if "embed_model" not in cols:
                self._conn.execute("ALTER TABLE doc_chunks ADD COLUMN embed_model TEXT NOT NULL DEFAULT ''")
            if "vector_f32" not in cols:
                self._conn.execute("ALTER TABLE doc_chunks ADD COLUMN vector_f32 BLOB")
        if current < 4:
            self._conn.executescript(_SCHEMA_V4_SQL)
            dcols = {r[1] for r in self._conn.execute("PRAGMA table_info(documents)").fetchall()}
            if "thumb_path" not in dcols:
                self._conn.execute("ALTER TABLE documents ADD COLUMN thumb_path TEXT NOT NULL DEFAULT ''")
            if "reading_status" not in dcols:
                self._conn.execute("ALTER TABLE documents ADD COLUMN reading_status TEXT NOT NULL DEFAULT 'unread'")
            if "reading_locator" not in dcols:
                self._conn.execute("ALTER TABLE documents ADD COLUMN reading_locator TEXT NOT NULL DEFAULT ''")
            if "reading_progress" not in dcols:
                self._conn.execute("ALTER TABLE documents ADD COLUMN reading_progress REAL NOT NULL DEFAULT 0.0")
        if current < 5:
            self._conn.executescript(_SCHEMA_V5_SQL)
        if current < 6:
            self._conn.executescript(_SCHEMA_V6_SQL)
            ncols = {r[1] for r in self._conn.execute("PRAGMA table_info(notes)").fetchall()}
            if "note_type" not in ncols:
                self._conn.execute("ALTER TABLE notes ADD COLUMN note_type TEXT NOT NULL DEFAULT 'permanent'")
            if "aliases_json" not in ncols:
                self._conn.execute("ALTER TABLE notes ADD COLUMN aliases_json TEXT NOT NULL DEFAULT '[]'")
            if "tags_json" not in ncols:
                self._conn.execute("ALTER TABLE notes ADD COLUMN tags_json TEXT NOT NULL DEFAULT '[]'")
            if "properties_json" not in ncols:
                self._conn.execute("ALTER TABLE notes ADD COLUMN properties_json TEXT NOT NULL DEFAULT '{}'")
            if "folder_path" not in ncols:
                self._conn.execute("ALTER TABLE notes ADD COLUMN folder_path TEXT NOT NULL DEFAULT ''")
            if "word_count" not in ncols:
                self._conn.execute("ALTER TABLE notes ADD COLUMN word_count INTEGER NOT NULL DEFAULT 0")
            if "is_pinned" not in ncols:
                self._conn.execute("ALTER TABLE notes ADD COLUMN is_pinned INTEGER NOT NULL DEFAULT 0")
            if "daily_date" not in ncols:
                self._conn.execute("ALTER TABLE notes ADD COLUMN daily_date TEXT NOT NULL DEFAULT ''")
            self._conn.execute("CREATE INDEX IF NOT EXISTS idx_notes_type ON notes(note_type)")
            self._conn.execute("CREATE INDEX IF NOT EXISTS idx_notes_daily ON notes(daily_date)")
        if current < 7:
            self._conn.executescript(_SCHEMA_V7_SQL)
        if current < 8:
            self._conn.executescript(_SCHEMA_V8_SQL)
        if current < 9:
            self._conn.executescript(_SCHEMA_V9_SQL)
        try:
            self._conn.executescript(_CHUNKS_FTS5_SQL)
            self.has_chunks_fts = True
        except sqlite3.OperationalError:
            self.has_chunks_fts = False
        try:
            self._conn.executescript(_NOTES_FTS5_SQL)
            self.has_notes_fts = True
        except sqlite3.OperationalError:
            self.has_notes_fts = False
            self._conn.executescript(_NOTES_FTS_FALLBACK_SQL)
        if current < SCHEMA_VERSION:
            self._conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def __enter__(self) -> "StorageDB":
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

    # -- KV metadata --------------------------------------------------------
    def set_meta(self, key: str, value: Any) -> None:
        payload = json.dumps(value, ensure_ascii=False)
        with self._lock:
            self._conn.execute(
                "INSERT INTO kv_meta(key, value, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                (key, payload, now_utc_iso()),
            )
            self._conn.commit()

    def get_meta(self, key: str, default: Any = None) -> Any:
        with self._lock:
            row = self._conn.execute("SELECT value FROM kv_meta WHERE key = ?", (key,)).fetchone()
        if not row:
            return default
        try:
            return json.loads(row["value"])
        except Exception:
            return default

    # -- Index import / export ----------------------------------------------
    def import_index_dict(self, index: Dict[str, Dict[str, Any]], rebuild_fts: bool = True) -> Dict[str, int]:
        """Nhập toàn bộ từ điển `storage_index` vào SQLite trong một giao dịch nguyên tử."""
        folder_rows: List[Tuple[str, str, int, str, str, str]] = []
        item_rows: List[Tuple[str, str, str, str, str, int, str, str]] = []
        fts_rows: List[Tuple[str, str, str, str, str]] = []
        seen_item_ids = set()

        for fpath, meta in index.items():
            clean_p = nfc(fpath)
            fid = str(meta.get("id", ""))
            depth = int(meta.get("depth", clean_p.count("/")))
            parent_p = clean_p.rsplit("/", 1)[0] if "/" in clean_p else ""
            name = clean_p.rsplit("/", 1)[-1]
            folder_rows.append((clean_p, fid, depth, parent_p, name, str(meta.get("modifiedTime", "") or "")))

            for it in meta.get("items", []):
                iid = str(it.get("id", ""))
                if not iid or iid in seen_item_ids:
                    continue
                seen_item_ids.add(iid)
                nm = nfc(str(it.get("name", "")))
                nm_ascii = strip_accents(nm).lower()
                mime = str(it.get("mimeType", ""))
                try:
                    sz = int(it.get("size") or 0)
                except (TypeError, ValueError):
                    sz = 0
                mod = str(it.get("modifiedTime", "") or "")
                extra = {k: v for k, v in it.items() if k not in {"id", "name", "mimeType", "size", "modifiedTime"}}
                item_rows.append((iid, clean_p, nm, nm_ascii, mime, sz, mod, json.dumps(extra, ensure_ascii=False)))
                if rebuild_fts:
                    fts_rows.append((iid, nm, nm_ascii, clean_p, ""))

        with self._lock:
            cur = self._conn.cursor()
            cur.execute("BEGIN")
            try:
                cur.execute("DELETE FROM folders")
                cur.execute("DELETE FROM items")
                cur.executemany(
                    "INSERT INTO folders(path, id, depth, parent_path, name, modified_time) VALUES (?, ?, ?, ?, ?, ?)",
                    folder_rows,
                )
                cur.executemany(
                    "INSERT OR REPLACE INTO items(id, parent_path, name, name_ascii, mime_type, size, modified_time, extra_json) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    item_rows,
                )
                if rebuild_fts:
                    # Giữ lại từ khóa TF-IDF/OCR đã có thay vì xoá sạch mỗi lần nhập chỉ mục.
                    kept = {
                        r[0]: r[1]
                        for r in cur.execute("SELECT item_id, keywords FROM items_fts WHERE keywords != ''").fetchall()
                    }
                    cur.execute("DELETE FROM items_fts")
                    cur.executemany(
                        "INSERT INTO items_fts(item_id, name, name_ascii, parent_path, keywords) VALUES (?, ?, ?, ?, ?)",
                        [(a, b, c, d, kept.get(a, e)) for (a, b, c, d, e) in fts_rows],
                    )
                self._relink_orphan_documents(cur)
                cur.execute(
                    "INSERT INTO kv_meta(key, value, updated_at) VALUES (?, ?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                    ("last_import_utc", json.dumps(now_utc_iso()), now_utc_iso()),
                )
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
        return {"folders": len(folder_rows), "items": len(item_rows)}

    def export_index_dict(self, branch: Optional[str] = None) -> Dict[str, Dict[str, Any]]:
        """Xuất từ điển `storage_index` tương thích 100% với các mô-đun vận hành."""
        with self._lock:
            if branch:
                prefix = branch.rstrip("/") + "/"
                f_rows = self._conn.execute(
                    "SELECT path, id, depth FROM folders WHERE path = ? OR path LIKE ?",
                    (branch, prefix + "%"),
                ).fetchall()
                i_rows = self._conn.execute(
                    "SELECT id, parent_path, name, mime_type, size, modified_time, extra_json "
                    "FROM items WHERE parent_path = ? OR parent_path LIKE ?",
                    (branch, prefix + "%"),
                ).fetchall()
            else:
                f_rows = self._conn.execute("SELECT path, id, depth FROM folders").fetchall()
                i_rows = self._conn.execute(
                    "SELECT id, parent_path, name, mime_type, size, modified_time, extra_json FROM items"
                ).fetchall()

        index: Dict[str, Dict[str, Any]] = {}
        for r in f_rows:
            index[r["path"]] = {"id": r["id"], "depth": r["depth"], "items": []}

        for r in i_rows:
            parent = r["parent_path"]
            if parent not in index:
                continue
            rec: Dict[str, Any] = {
                "id": r["id"],
                "name": r["name"],
                "mimeType": r["mime_type"],
            }
            if r["size"]:
                rec["size"] = r["size"]
            if r["modified_time"]:
                rec["modifiedTime"] = r["modified_time"]
            if r["extra_json"] and r["extra_json"] != "{}":
                try:
                    rec.update(json.loads(r["extra_json"]))
                except Exception:
                    pass
            index[parent]["items"].append(rec)
        return index

    # -- Tài liệu & phân đoạn toàn văn (schema v2) ---------------------------
    def _relink_orphan_documents(self, cur: sqlite3.Cursor) -> int:
        """Gắn lại `doc_uid`/phân đoạn cho tệp bị đổi tên/di chuyển (khớp 1-1 theo sha256 hoặc size+mtime); xoá phần mồ côi."""
        orphans = cur.execute(
            "SELECT doc_uid, item_id, size, modified_time, sha256 FROM documents "
            "WHERE item_id NOT IN (SELECT id FROM items)"
        ).fetchall()
        relinked = 0
        claimed: set = set()
        for o in orphans:
            if int(o["size"] or 0) <= 0:
                continue
            rows = cur.execute(
                "SELECT id FROM items WHERE size = ? AND modified_time = ? "
                "AND id NOT IN (SELECT item_id FROM documents)",
                (o["size"], o["modified_time"]),
            ).fetchall()
            cands = [r["id"] for r in rows if r["id"] not in claimed]
            same = [x for x in orphans if x["size"] == o["size"] and x["modified_time"] == o["modified_time"]]
            if len(cands) == 1 and len(same) == 1:
                new_id = cands[0]
                claimed.add(new_id)
                cur.execute("UPDATE documents SET item_id = ? WHERE doc_uid = ?", (new_id, o["doc_uid"]))
                cur.execute("UPDATE doc_chunks SET item_id = ? WHERE item_id = ?", (new_id, o["item_id"]))
                if self.has_chunks_fts:
                    cur.execute("UPDATE chunks_fts SET item_id = ? WHERE item_id = ?", (new_id, o["item_id"]))
                cur.execute("UPDATE annotations SET item_id = ? WHERE doc_uid = ?", (new_id, o["doc_uid"]))
                relinked += 1
        # Xoá dữ liệu mồ côi còn lại
        if self.has_chunks_fts:
            cur.execute("DELETE FROM chunks_fts WHERE item_id NOT IN (SELECT id FROM items)")
        cur.execute("DELETE FROM doc_chunks WHERE item_id NOT IN (SELECT id FROM items)")
        cur.execute("DELETE FROM documents WHERE item_id NOT IN (SELECT id FROM items)")
        return relinked

    def get_doc_uid(self, item_id: str) -> str:
        with self._lock:
            row = self._conn.execute("SELECT doc_uid FROM documents WHERE item_id = ?", (item_id,)).fetchone()
        return row["doc_uid"] if row else ""

    def ensure_doc_uid(self, item_id: str) -> str:
        """Trả về `doc_uid` hiện có của `item_id` hoặc tạo mới gắn vào bảng `documents`."""
        with self._lock:
            row = self._conn.execute("SELECT doc_uid FROM documents WHERE item_id = ?", (item_id,)).fetchone()
            if row:
                return str(row["doc_uid"])
            item = self._conn.execute("SELECT size, modified_time FROM items WHERE id = ?", (item_id,)).fetchone()
            uid = new_doc_uid()
            now = now_utc_iso()
            self._conn.execute(
                "INSERT INTO documents(doc_uid, item_id, size, modified_time, sha256, content_status, chunk_count, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, '', 'metadata_only', 0, ?, ?)",
                (uid, item_id, int(item["size"]) if item else 0, str(item["modified_time"]) if item else "", now, now),
            )
            self._conn.commit()
            return uid

    def get_document(self, doc_uid_or_item_id: str) -> Optional[Dict[str, Any]]:
        """Tra cứu thông tin tài liệu theo `doc_uid` hoặc `item_id` (gộp thêm trường từ bảng `items`)."""
        key = str(doc_uid_or_item_id or "").strip()
        if not key:
            return None
        with self._lock:
            row = self._conn.execute(
                "SELECT d.doc_uid, d.item_id, d.size, d.modified_time, d.sha256, d.content_status, "
                "d.chunk_count, d.is_starred, d.created_at, d.updated_at, "
                "i.name, i.parent_path, i.mime_type, i.extra_json "
                "FROM documents d LEFT JOIN items i ON i.id = d.item_id "
                "WHERE d.doc_uid = ? OR d.item_id = ? LIMIT 1",
                (key, key),
            ).fetchone()
            if row:
                return dict(row)
            item = self._conn.execute(
                "SELECT id AS item_id, name, parent_path, mime_type, size, modified_time, extra_json "
                "FROM items WHERE id = ? LIMIT 1",
                (key,),
            ).fetchone()
        if item:
            d = dict(item)
            d.setdefault("doc_uid", "")
            d.setdefault("chunk_count", 0)
            return d
        return None

    def get_doc_chunks(self, doc_uid_or_item_id: str, limit: int = 200) -> List[Dict[str, Any]]:
        """Đọc danh sách các phân đoạn văn bản (có `page_no`, `heading`, `locator`) của một tài liệu."""
        key = str(doc_uid_or_item_id or "").strip()
        if not key:
            return []
        with self._lock:
            rows = self._conn.execute(
                "SELECT chunk_id, item_id, doc_uid, chunk_index, page_no, heading, locator, "
                "text_content, embed_model, updated_at "
                "FROM doc_chunks WHERE doc_uid = ? OR item_id = ? "
                "ORDER BY chunk_index ASC LIMIT ?",
                (key, key, max(1, int(limit))),
            ).fetchall()
        return [dict(r) for r in rows]

    def upsert_doc_chunks(
        self,
        item_id: str,
        text: str,
        *,
        size: Optional[int] = None,
        modified_time: Optional[str] = None,
        sha256: str = "",
        chunks: Optional[Sequence[Tuple[Any, ...]]] = None,
    ) -> Dict[str, Any]:
        """Thay thế toàn bộ phân đoạn toàn văn của một tài liệu (giữ nguyên `doc_uid`) và cập nhật FTS5."""
        parts = list(chunks) if chunks is not None else split_text_chunks(text)
        now = now_utc_iso()
        with self._lock:
            cur = self._conn.cursor()
            row = cur.execute("SELECT size, modified_time FROM items WHERE id = ?", (item_id,)).fetchone()
            sz = int(size if size is not None else (row["size"] if row else 0) or 0)
            mt = str(modified_time if modified_time is not None else (row["modified_time"] if row else "") or "")
            old = cur.execute("SELECT doc_uid, created_at FROM documents WHERE item_id = ?", (item_id,)).fetchone()
            uid = old["doc_uid"] if old else new_doc_uid()
            cur.execute("BEGIN")
            try:
                if self.has_chunks_fts:
                    cur.execute("DELETE FROM chunks_fts WHERE item_id = ?", (item_id,))
                cur.execute("DELETE FROM doc_chunks WHERE item_id = ?", (item_id,))
                for idx, raw_part in enumerate(parts):
                    page_no = int(raw_part[0])
                    heading = str(raw_part[1] or "")
                    body = nfc(str(raw_part[2] or ""))
                    locator = str(raw_part[3]) if len(raw_part) >= 4 and raw_part[3] else (f"page:{page_no}" if page_no > 0 else "")
                    ascii_txt = strip_accents(body).lower()
                    c = cur.execute(
                        "INSERT INTO doc_chunks(item_id, doc_uid, chunk_index, page_no, heading, locator, text_content, text_ascii, updated_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (item_id, uid, idx, page_no, heading, locator, body, ascii_txt, now),
                    )
                    if self.has_chunks_fts:
                        cur.execute(
                            "INSERT INTO chunks_fts(chunk_id, item_id, text_ascii) VALUES (?, ?, ?)",
                            (c.lastrowid, item_id, ascii_txt),
                        )
                cur.execute(
                    "INSERT INTO documents(doc_uid, item_id, size, modified_time, sha256, content_status, chunk_count, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(item_id) DO UPDATE SET size=excluded.size, modified_time=excluded.modified_time, "
                    "sha256=CASE WHEN excluded.sha256 != '' THEN excluded.sha256 ELSE documents.sha256 END, "
                    "content_status=excluded.content_status, chunk_count=excluded.chunk_count, updated_at=excluded.updated_at",
                    (uid, item_id, sz, mt, sha256, "ok" if parts else "empty", len(parts), old["created_at"] if old else now, now),
                )
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
        return {"doc_uid": uid, "chunks": len(parts)}

    def ensure_vec0_index(self, dim: int, embed_model: str) -> bool:
        """Bảo đảm bảng ảo `sqlite-vec` (`chunks_vec0`) khớp số chiều `dim` và tên mô hình `embed_model`."""
        if not self.has_sqlite_vec or dim <= 0:
            return False
        meta = self.get_meta("vec0_index_meta")
        need_recreate = not (
            isinstance(meta, dict)
            and int(meta.get("dim") or 0) == int(dim)
            and str(meta.get("embed_model") or "") == str(embed_model)
        )
        try:
            with self._lock:
                if need_recreate:
                    self._conn.execute("DROP TABLE IF EXISTS chunks_vec0")
                self._conn.execute(
                    f"CREATE VIRTUAL TABLE IF NOT EXISTS chunks_vec0 USING vec0("
                    f"chunk_id INTEGER PRIMARY KEY, embedding float[{int(dim)}])"
                )
                self._conn.commit()
            if need_recreate:
                self.set_meta("vec0_index_meta", {"dim": int(dim), "embed_model": str(embed_model)})
            return True
        except Exception:
            return False

    def upsert_vec0_chunks(self, updates: Sequence[Tuple[int, str, bytes]]) -> int:
        """Đồng bộ hàng loạt vector float32 vào bảng ảo `chunks_vec0` khi `sqlite-vec` khả dụng (fallback an toàn)."""
        if not self.has_sqlite_vec or not updates:
            return 0
        first_model = str(updates[0][1] or "")
        first_blob = updates[0][2]
        dim = len(first_blob) // 4 if first_blob else 0
        if dim <= 0 or not self.ensure_vec0_index(dim, first_model):
            return 0
        expected_bytes = dim * 4
        valid = [(int(cid), sqlite3.Binary(blob)) for cid, m, blob in updates if m == first_model and len(blob) == expected_bytes]
        if not valid:
            return 0
        try:
            with self._lock:
                self._conn.executemany("DELETE FROM chunks_vec0 WHERE chunk_id = ?", [(cid,) for cid, _ in valid])
                self._conn.executemany("INSERT INTO chunks_vec0(chunk_id, embedding) VALUES (?, ?)", valid)
                self._conn.commit()
            return len(valid)
        except Exception:
            return 0

    def search_vec0_knn(
        self,
        query_blob: bytes,
        *,
        dim: int,
        embed_model: str,
        k: int = 50,
    ) -> Optional[List[Tuple[int, float]]]:
        """Truy vấn láng giềng gần nhất trực tiếp qua `sqlite-vec` `vec0`; trả về `None` nếu chưa khả dụng/chưa đồng bộ."""
        if not self.has_sqlite_vec or not query_blob or dim <= 0 or len(query_blob) != dim * 4:
            return None
        meta = self.get_meta("vec0_index_meta")
        if not (
            isinstance(meta, dict)
            and int(meta.get("dim") or 0) == int(dim)
            and str(meta.get("embed_model") or "") == str(embed_model)
        ):
            return None
        try:
            with self._lock:
                cur = self._conn.cursor()
                cur.row_factory = None
                vec_count = int(cur.execute("SELECT COUNT(*) FROM chunks_vec0").fetchone()[0] or 0)
                if vec_count <= 0:
                    return None
                rows = cur.execute(
                    "SELECT chunk_id, distance FROM chunks_vec0 WHERE embedding MATCH ? AND k = ? ORDER BY distance ASC",
                    (sqlite3.Binary(query_blob), max(1, int(k))),
                ).fetchall()
            out: List[Tuple[int, float]] = []
            for cid, dist in rows:
                # Vector đã chuẩn hóa L2: ||u - v||^2 = 2 - 2*cos(u, v) => cos = 1 - d^2 / 2
                d = float(dist)
                cos_sim = max(-1.0, min(1.0, 1.0 - (d * d) * 0.5))
                out.append((int(cid), cos_sim))
            return out
        except Exception:
            return None

    def update_chunk_vectors(self, updates: Sequence[Tuple[int, str, bytes]]) -> int:
        """Lưu hàng loạt vector float32 (`(chunk_id, embed_model, blob)`) vào `doc_chunks` (và `chunks_vec0` nếu có)."""
        if not updates:
            return 0
        now = now_utc_iso()
        with self._lock:
            self._conn.executemany(
                "UPDATE doc_chunks SET embed_model = ?, vector_f32 = ?, updated_at = ? WHERE chunk_id = ?",
                [(model, sqlite3.Binary(blob), now, int(cid)) for cid, model, blob in updates],
            )
            self._conn.commit()
        if self.has_sqlite_vec:
            self.upsert_vec0_chunks(updates)
        return len(updates)

    def iter_chunk_vectors(
        self,
        *,
        branch: Optional[str] = None,
        item_ids: Optional[Sequence[str]] = None,
    ) -> List[Tuple[int, str, Optional[bytes]]]:
        """Quét siêu nhẹ chỉ 3 cột `(chunk_id, embed_model, vector_f32)` bằng tuple thuần (không đọc text / không tạo dict)."""
        params: List[Any] = []
        if branch:
            prefix = branch.rstrip("/") + "/"
            sql = (
                "SELECT c.chunk_id, c.embed_model, c.vector_f32 "
                "FROM doc_chunks c JOIN items i ON i.id = c.item_id "
                "WHERE (i.parent_path = ? OR i.parent_path LIKE ?)"
            )
            params.extend([branch, prefix + "%"])
        else:
            sql = "SELECT c.chunk_id, c.embed_model, c.vector_f32 FROM doc_chunks c WHERE 1=1"
        if item_ids:
            clean_ids = [str(x) for x in item_ids if str(x)]
            if clean_ids:
                ph = ",".join("?" for _ in clean_ids)
                sql += f" AND (c.item_id IN ({ph}) OR c.doc_uid IN ({ph}))"
                params.extend(clean_ids)
                params.extend(clean_ids)
        with self._lock:
            cur = self._conn.cursor()
            cur.row_factory = None
            rows = cur.execute(sql, params).fetchall()
        return [(int(r[0]), str(r[1] or ""), r[2]) for r in rows]

    def get_chunks_by_ids(self, chunk_ids: Sequence[int]) -> Dict[int, Dict[str, Any]]:
        """Nạp đầy đủ siêu dữ liệu & nội dung theo lô chỉ cho tập `chunk_id` đã lọt vào top ứng viên."""
        unique_ids = [int(cid) for cid in dict.fromkeys(chunk_ids)]
        if not unique_ids:
            return {}
        out: Dict[int, Dict[str, Any]] = {}
        with self._lock:
            for start in range(0, len(unique_ids), 500):
                batch = unique_ids[start : start + 500]
                ph = ",".join("?" for _ in batch)
                sql = (
                    "SELECT c.chunk_id, c.item_id, c.doc_uid, c.chunk_index, c.page_no, c.heading, c.locator, "
                    "c.text_content, c.text_ascii, c.embed_model, c.vector_f32, "
                    "COALESCE(i.name, c.item_id) AS name, COALESCE(i.parent_path, '') AS parent_path, "
                    "COALESCE(i.mime_type, '') AS mime_type, COALESCE(i.size, 0) AS size, "
                    "COALESCE(i.modified_time, '') AS modified_time "
                    f"FROM doc_chunks c LEFT JOIN items i ON i.id = c.item_id WHERE c.chunk_id IN ({ph})"
                )
                for r in self._conn.execute(sql, batch).fetchall():
                    d = dict(r)
                    out[int(d["chunk_id"])] = d
        return out

    def iter_chunks(
        self,
        *,
        branch: Optional[str] = None,
        item_ids: Optional[Sequence[str]] = None,
        only_missing_for: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """Lấy danh sách phân đoạn kèm thông tin tệp và `vector_f32` phục vụ Hybrid RAG & tạo embedding."""
        sql = (
            "SELECT c.chunk_id, c.item_id, c.doc_uid, c.chunk_index, c.page_no, c.heading, c.locator, "
            "c.text_content, c.text_ascii, c.embed_model, c.vector_f32, "
            "COALESCE(i.name, c.item_id) AS name, COALESCE(i.parent_path, '') AS parent_path, "
            "COALESCE(i.mime_type, '') AS mime_type, COALESCE(i.size, 0) AS size, "
            "COALESCE(i.modified_time, '') AS modified_time "
            "FROM doc_chunks c LEFT JOIN items i ON i.id = c.item_id WHERE 1=1"
        )
        params: List[Any] = []
        if branch:
            prefix = branch.rstrip("/") + "/"
            sql += " AND (i.parent_path = ? OR i.parent_path LIKE ?)"
            params.extend([branch, prefix + "%"])
        if item_ids:
            clean_ids = [str(x) for x in item_ids if str(x)]
            if clean_ids:
                ph = ",".join("?" for _ in clean_ids)
                sql += f" AND (c.item_id IN ({ph}) OR c.doc_uid IN ({ph}))"
                params.extend(clean_ids)
                params.extend(clean_ids)
        if only_missing_for is not None:
            sql += " AND (c.vector_f32 IS NULL OR c.embed_model != ?)"
            params.append(only_missing_for)
        sql += " ORDER BY c.chunk_id ASC"
        if limit is not None:
            sql += " LIMIT ?"
            params.append(max(1, int(limit)))
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    def delete_doc_chunks(self, item_id: str) -> None:
        with self._lock:
            if self.has_sqlite_vec:
                try:
                    cids = [
                        (int(r[0]),)
                        for r in self._conn.execute(
                            "SELECT chunk_id FROM doc_chunks WHERE item_id = ?", (item_id,)
                        ).fetchall()
                    ]
                    if cids:
                        self._conn.executemany("DELETE FROM chunks_vec0 WHERE chunk_id = ?", cids)
                except Exception:
                    pass
            if self.has_chunks_fts:
                self._conn.execute("DELETE FROM chunks_fts WHERE item_id = ?", (item_id,))
            self._conn.execute("DELETE FROM doc_chunks WHERE item_id = ?", (item_id,))
            self._conn.execute("DELETE FROM documents WHERE item_id = ?", (item_id,))
            self._conn.commit()

    def content_stats(self) -> Dict[str, int]:
        with self._lock:
            d = self._conn.execute("SELECT COUNT(*) AS c FROM documents").fetchone()["c"]
            c = self._conn.execute("SELECT COUNT(*) AS c FROM doc_chunks").fetchone()["c"]
        return {"documents": int(d), "chunks": int(c)}

    def rag_stats(self) -> Dict[str, Any]:
        with self._lock:
            d = self._conn.execute("SELECT COUNT(*) AS c FROM documents").fetchone()["c"]
            c = self._conn.execute("SELECT COUNT(*) AS c FROM doc_chunks").fetchone()["c"]
            e = self._conn.execute("SELECT COUNT(*) AS c FROM doc_chunks WHERE vector_f32 IS NOT NULL").fetchone()["c"]
            models = [
                r["embed_model"]
                for r in self._conn.execute(
                    "SELECT DISTINCT embed_model FROM doc_chunks WHERE embed_model != ''"
                ).fetchall()
            ]
        return {
            "documents": int(d),
            "chunks": int(c),
            "embedded_chunks": int(e),
            "embed_models": models,
            "has_fts5": bool(self.has_chunks_fts),
            "has_sqlite_vec": bool(self.has_sqlite_vec),
        }

    # -- Ghi chú / Highlight (annotations, schema v3) -----------------------
    def list_annotations(self, doc_uid_or_item_id: str) -> List[Dict[str, Any]]:
        key = str(doc_uid_or_item_id or "").strip()
        if not key:
            return []
        with self._lock:
            rows = self._conn.execute(
                "SELECT ann_id, doc_uid, item_id, locator, quote_text, note_md, color, created_at, updated_at "
                "FROM annotations WHERE doc_uid = ? OR item_id = ? ORDER BY updated_at DESC",
                (key, key),
            ).fetchall()
        return [dict(r) for r in rows]

    def upsert_annotation(
        self,
        doc_uid: str,
        *,
        item_id: str = "",
        locator: str = "",
        quote_text: str = "",
        note_md: str = "",
        color: str = "yellow",
        ann_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        aid = str(ann_id or "").strip() or f"ann_{new_doc_uid()[:16]}"
        now = now_utc_iso()
        with self._lock:
            old = self._conn.execute("SELECT created_at FROM annotations WHERE ann_id = ?", (aid,)).fetchone()
            created = old["created_at"] if old else now
            self._conn.execute(
                "INSERT INTO annotations(ann_id, doc_uid, item_id, locator, quote_text, note_md, color, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(ann_id) DO UPDATE SET locator=excluded.locator, quote_text=excluded.quote_text, "
                "note_md=excluded.note_md, color=excluded.color, updated_at=excluded.updated_at",
                (aid, doc_uid, item_id, locator, quote_text, note_md, color or "yellow", created, now),
            )
            self._conn.commit()
        return {
            "ann_id": aid,
            "doc_uid": doc_uid,
            "item_id": item_id,
            "locator": locator,
            "quote_text": quote_text,
            "note_md": note_md,
            "color": color or "yellow",
            "created_at": created,
            "updated_at": now,
        }

    def delete_annotation(self, ann_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM annotations WHERE ann_id = ?", (ann_id,))
            self._conn.commit()
        return cur.rowcount > 0

    # -- Lịch sử hội thoại AI (ai_conversations / ai_messages, schema v3) ---
    def create_conversation(
        self,
        title: str = "",
        scope: Optional[Dict[str, Any]] = None,
        conv_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        cid = str(conv_id or "").strip() or f"conv_{new_doc_uid()[:16]}"
        now = now_utc_iso()
        sc_json = json.dumps(scope or {}, ensure_ascii=False)
        with self._lock:
            self._conn.execute(
                "INSERT OR IGNORE INTO ai_conversations(conv_id, title, scope_json, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (cid, (title or "Hội thoại mới")[:120], sc_json, now, now),
            )
            self._conn.commit()
            row = self._conn.execute(
                "SELECT conv_id, title, scope_json, created_at, updated_at FROM ai_conversations WHERE conv_id = ?",
                (cid,),
            ).fetchone()
        out = dict(row) if row else {"conv_id": cid, "title": title, "scope_json": sc_json, "created_at": now, "updated_at": now}
        try:
            out["scope"] = json.loads(out.pop("scope_json", "{}") or "{}")
        except Exception:
            out["scope"] = {}
        return out

    def append_conversation_message(
        self,
        conv_id: str,
        role: str,
        content: str,
        *,
        citations: Optional[List[Dict[str, Any]]] = None,
        tool_calls: Optional[List[Dict[str, Any]]] = None,
        title_if_empty: str = "",
    ) -> Dict[str, Any]:
        now = now_utc_iso()
        with self._lock:
            exists = self._conn.execute("SELECT title FROM ai_conversations WHERE conv_id = ?", (conv_id,)).fetchone()
            if not exists:
                self._conn.execute(
                    "INSERT INTO ai_conversations(conv_id, title, scope_json, created_at, updated_at) VALUES (?, ?, '{}', ?, ?)",
                    (conv_id, (title_if_empty or content[:64] or "Hội thoại mới")[:120], now, now),
                )
            elif title_if_empty and exists["title"] in {"", "Hội thoại mới"}:
                self._conn.execute(
                    "UPDATE ai_conversations SET title = ?, updated_at = ? WHERE conv_id = ?",
                    (title_if_empty[:120], now, conv_id),
                )
            else:
                self._conn.execute("UPDATE ai_conversations SET updated_at = ? WHERE conv_id = ?", (now, conv_id))
            cur = self._conn.execute(
                "INSERT INTO ai_messages(conv_id, role, content, citations_json, tool_calls_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    conv_id,
                    role,
                    content,
                    json.dumps(citations or [], ensure_ascii=False),
                    json.dumps(tool_calls or [], ensure_ascii=False),
                    now,
                ),
            )
            self._conn.commit()
            mid = cur.lastrowid
        return {
            "msg_id": mid,
            "conv_id": conv_id,
            "role": role,
            "content": content,
            "citations": citations or [],
            "tool_calls": tool_calls or [],
            "created_at": now,
        }

    def list_conversations(self, limit: int = 40) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT c.conv_id, c.title, c.scope_json, c.created_at, c.updated_at, "
                "(SELECT COUNT(*) FROM ai_messages m WHERE m.conv_id = c.conv_id) AS message_count "
                "FROM ai_conversations c ORDER BY c.updated_at DESC LIMIT ?",
                (max(1, int(limit)),),
            ).fetchall()
        out: List[Dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            try:
                d["scope"] = json.loads(d.pop("scope_json", "{}") or "{}")
            except Exception:
                d["scope"] = {}
            out.append(d)
        return out

    def get_conversation(self, conv_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT conv_id, title, scope_json, created_at, updated_at FROM ai_conversations WHERE conv_id = ?",
                (conv_id,),
            ).fetchone()
            if not row:
                return None
            msgs = self._conn.execute(
                "SELECT msg_id, role, content, citations_json, tool_calls_json, created_at "
                "FROM ai_messages WHERE conv_id = ? ORDER BY msg_id ASC",
                (conv_id,),
            ).fetchall()
        out = dict(row)
        try:
            out["scope"] = json.loads(out.pop("scope_json", "{}") or "{}")
        except Exception:
            out["scope"] = {}
        out["messages"] = []
        for m in msgs:
            md = dict(m)
            for jf, key in (("citations_json", "citations"), ("tool_calls_json", "tool_calls")):
                try:
                    md[key] = json.loads(md.pop(jf, "[]") or "[]")
                except Exception:
                    md[key] = []
            out["messages"].append(md)
        return out

    def delete_conversation(self, conv_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM ai_conversations WHERE conv_id = ?", (conv_id,))
            self._conn.commit()
        return cur.rowcount > 0

    def search_content_fts(
        self,
        query: str,
        branch: Optional[str] = None,
        mime_prefix: Optional[str] = None,
        limit: int = 30,
    ) -> List[Dict[str, Any]]:
        """Tìm theo NỘI DUNG tài liệu (FTS5 bm25, có dấu/không dấu); mỗi tài liệu trả về đoạn khớp tốt nhất kèm trích dẫn."""
        q_clean = strip_accents((query or "").strip()).lower()
        tokens = [t for t in "".join(ch if ch.isalnum() else " " for ch in q_clean).split() if t]
        if not tokens:
            return []
        lim = max(1, int(limit))
        where_extra = ""
        extra_params: List[Any] = []
        if branch:
            prefix = branch.rstrip("/") + "/"
            where_extra += " AND (i.parent_path = ? OR i.parent_path LIKE ?)"
            extra_params += [branch, prefix + "%"]
        if mime_prefix:
            where_extra += " AND i.mime_type LIKE ?"
            extra_params.append(mime_prefix + "%")
        rows: List[sqlite3.Row] = []
        with self._lock:
            if self.has_chunks_fts:
                expr = " AND ".join(f'"{t}"*' for t in tokens[:8])
                sql = (
                    "SELECT i.id, i.parent_path, i.name, i.mime_type, i.size, i.modified_time, "
                    "c.chunk_id, c.chunk_index, c.page_no, c.heading, c.text_content, bm25(chunks_fts) AS score "
                    "FROM chunks_fts f JOIN doc_chunks c ON c.chunk_id = f.chunk_id "
                    "JOIN items i ON i.id = c.item_id "
                    "WHERE chunks_fts MATCH ?" + where_extra + " ORDER BY score LIMIT ?"
                )
                try:
                    rows = self._conn.execute(sql, [expr, *extra_params, lim * 5]).fetchall()
                except sqlite3.OperationalError:
                    rows = []
            if not rows and not self.has_chunks_fts:
                conds = " AND ".join("c.text_ascii LIKE ?" for _ in tokens[:8])
                sql = (
                    "SELECT i.id, i.parent_path, i.name, i.mime_type, i.size, i.modified_time, "
                    "c.chunk_id, c.chunk_index, c.page_no, c.heading, c.text_content, 0.0 AS score "
                    "FROM doc_chunks c JOIN items i ON i.id = c.item_id "
                    "WHERE " + conds + where_extra + " LIMIT ?"
                )
                rows = self._conn.execute(sql, [*(f"%{t}%" for t in tokens[:8]), *extra_params, lim * 5]).fetchall()
        seen: Dict[str, Dict[str, Any]] = {}
        for r in rows:
            if r["id"] in seen:
                continue
            body = r["text_content"]
            pos = strip_accents(body).lower().find(tokens[0])
            start = max(0, pos - 60) if pos >= 0 else 0
            snippet = body[start : start + 220].replace("\n", " ").strip()
            seen[r["id"]] = {
                "id": r["id"],
                "parent_path": r["parent_path"],
                "name": r["name"],
                "mime_type": r["mime_type"],
                "size": r["size"],
                "modified_time": r["modified_time"],
                "chunk_index": r["chunk_index"],
                "page_no": r["page_no"],
                "heading": r["heading"],
                "snippet": ("…" if start else "") + snippet,
                "score": r["score"],
                "match": "content",
            }
            if len(seen) >= lim:
                break
        return list(seen.values())

    def has_index(self) -> bool:
        with self._lock:
            row = self._conn.execute("SELECT COUNT(*) AS c FROM folders").fetchone()
        return bool(row and row["c"] > 0)

    def update_fts_keywords(self, item_id: str, keywords: str) -> None:
        """Bổ sung từ khóa TF-IDF / văn bản OCR vào chỉ mục FTS5 cho một mục."""
        with self._lock:
            row = self._conn.execute(
                "SELECT name, name_ascii, parent_path FROM items WHERE id = ?", (item_id,)
            ).fetchone()
            if not row:
                return
            self._conn.execute("DELETE FROM items_fts WHERE item_id = ?", (item_id,))
            self._conn.execute(
                "INSERT INTO items_fts(item_id, name, name_ascii, parent_path, keywords) VALUES (?, ?, ?, ?, ?)",
                (item_id, row["name"], row["name_ascii"], row["parent_path"], strip_accents(keywords).lower()[:10_000]),
            )
            self._conn.commit()

    def search_fts(
        self,
        query: str,
        branch: Optional[str] = None,
        mime_prefix: Optional[str] = None,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """Tìm kiếm toàn văn siêu tốc (<20 ms) trên FTS5 (hỗ trợ cả có dấu và không dấu)."""
        q_clean = strip_accents((query or "").strip()).lower()
        tokens = [t for t in "".join(ch if ch.isalnum() else " " for ch in q_clean).split() if t]
        if not tokens:
            return []
        fts_expr = " AND ".join(f'"{t}"*' for t in tokens[:8])
        sql = (
            "SELECT i.id, i.parent_path, i.name, i.mime_type, i.size, i.modified_time "
            "FROM items_fts f JOIN items i ON i.id = f.item_id "
            "WHERE items_fts MATCH ? "
        )
        params: List[Any] = [fts_expr]
        if branch:
            prefix = branch.rstrip("/") + "/"
            sql += "AND (i.parent_path = ? OR i.parent_path LIKE ?) "
            params.extend([branch, prefix + "%"])
        if mime_prefix:
            sql += "AND i.mime_type LIKE ? "
            params.append(mime_prefix + "%")
        sql += "ORDER BY bm25(items_fts) LIMIT ?"
        params.append(max(1, int(limit)))

        with self._lock:
            try:
                rows = self._conn.execute(sql, params).fetchall()
            except sqlite3.OperationalError:
                like = f"%{q_clean}%"
                rows = self._conn.execute(
                    "SELECT id, parent_path, name, mime_type, size, modified_time "
                    "FROM items WHERE name_ascii LIKE ? OR parent_path LIKE ? LIMIT ?",
                    (like, like, max(1, int(limit))),
                ).fetchall()
        return [dict(r) for r in rows]

    def stats_summary(self) -> Dict[str, Any]:
        """Thống kê tổng quan trực tiếp từ SQLite (<5 ms)."""
        from karius_academic_system.core import config as _cfg

        with self._lock:
            total_folders = self._conn.execute("SELECT COUNT(*) FROM folders").fetchone()[0]
            total_files = self._conn.execute(
                "SELECT COUNT(*) FROM items WHERE mime_type != ?", (FOLDER_MIME,)
            ).fetchone()[0]
            total_bytes = self._conn.execute(
                "SELECT COALESCE(SUM(size), 0) FROM items WHERE mime_type != ?", (FOLDER_MIME,)
            ).fetchone()[0]
            root_row = self._conn.execute("SELECT path FROM folders WHERE depth = 0 LIMIT 1").fetchone()
            eff_root = root_row["path"] if root_row else _cfg.ROOT_NAME
            root_prefix = f"{eff_root}/" if eff_root else ""
            branch_rows = self._conn.execute(
                "SELECT parent_path, mime_type, size FROM items"
            ).fetchall()
            last_import = self.get_meta("last_import_utc", "")

        by_branch: Dict[str, Dict[str, int]] = {}
        for r in branch_rows:
            p = r["parent_path"]
            if root_prefix and p.startswith(root_prefix):
                b = p[len(root_prefix) :].split("/", 1)[0]
            elif "/" in p and not root_prefix:
                b = p.split("/", 2)[1]
            else:
                b = "(gốc)"
            st = by_branch.setdefault(b, {"folders": 0, "files": 0, "bytes": 0})
            if r["mime_type"] == FOLDER_MIME:
                st["folders"] += 1
            else:
                st["files"] += 1
                st["bytes"] += int(r["size"] or 0)

        return {
            "db_path": str(self.path),
            "db_size_bytes": self.path.stat().st_size if self.path.exists() else 0,
            "total_folders": max(0, total_folders - 1),
            "total_files": total_files,
            "total_bytes": int(total_bytes or 0),
            "last_import_utc": last_import,
            "branches": by_branch,
        }

    # -- Unified Undo Journal -----------------------------------------------
    def record_undo_batch(
        self,
        kind: str,
        actions: Sequence[UndoAction],
        description: str = "",
        batch_id: Optional[str] = None,
    ) -> str:
        bid = batch_id or f"{kind}_{now_stamp()}"
        now = now_utc_iso()
        with self._lock:
            cur = self._conn.cursor()
            cur.execute("BEGIN")
            try:
                cur.execute(
                    "INSERT OR REPLACE INTO undo_batches(batch_id, kind, description, created_at, undone_at, action_count) "
                    "VALUES (?, ?, ?, ?, '', ?)",
                    (bid, kind, description, now, len(actions)),
                )
                cur.execute("DELETE FROM undo_actions WHERE batch_id = ?", (bid,))
                cur.executemany(
                    "INSERT INTO undo_actions(batch_id, op, item_id, old_name, new_name, old_parent_id, new_parent_id, path, extra_json) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [
                        (
                            bid,
                            a.op,
                            a.item_id,
                            a.old_name,
                            a.new_name,
                            a.old_parent_id,
                            a.new_parent_id,
                            a.path,
                            json.dumps(a.extra, ensure_ascii=False),
                        )
                        for a in actions
                    ],
                )
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
        return bid

    def list_undo_batches(self, limit: int = 30) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT batch_id, kind, description, created_at, undone_at, action_count "
                "FROM undo_batches ORDER BY created_at DESC LIMIT ?",
                (max(1, int(limit)),),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_undo_batch(self, batch_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            b = self._conn.execute(
                "SELECT batch_id, kind, description, created_at, undone_at, action_count "
                "FROM undo_batches WHERE batch_id = ?",
                (batch_id,),
            ).fetchone()
            if not b:
                return None
            acts = self._conn.execute(
                "SELECT seq, op, item_id, old_name, new_name, old_parent_id, new_parent_id, path, extra_json "
                "FROM undo_actions WHERE batch_id = ? ORDER BY seq DESC",
                (batch_id,),
            ).fetchall()
        out = dict(b)
        out["actions"] = [dict(a) for a in acts]
        return out

    @staticmethod
    def _resolve_undo_item_id(act: Dict[str, Any]) -> str:
        iid = str(act.get("item_id") or "")
        if not iid.startswith("loc:"):
            return iid
        op = act.get("op", "")
        if op in {"rename", "catalog_rename"} and act.get("new_name"):
            parent = str(act.get("old_parent_id") or "")
            if parent.startswith("loc:"):
                rel_p = parent[4:].strip("/")
                return f"loc:{rel_p}/{act['new_name']}" if rel_p and rel_p != "." else f"loc:{act['new_name']}"
            rel_old = iid[4:].strip("/")
            parts = rel_old.rsplit("/", 1)
            return f"loc:{parts[0]}/{act['new_name']}" if len(parts) == 2 else f"loc:{act['new_name']}"
        if op in {"move", "catalog_prune", "quarantine_move", "archive_legacy_module"} and act.get("new_parent_id"):
            np = str(act["new_parent_id"])
            if np.startswith("loc:"):
                rel_p = np[4:].strip("/")
                nm = act.get("new_name") or act.get("old_name") or ""
                if nm:
                    return f"loc:{rel_p}/{nm}" if rel_p and rel_p != "." else f"loc:{nm}"
        return iid

    def undo_batch(self, drive: Any, batch_id: str, execute: bool = False) -> Dict[str, Any]:
        """Hoàn tác nguyên tử một lô thao tác theo thứ tự ngược (LIFO)."""
        batch = self.get_undo_batch(batch_id)
        if not batch:
            return {"ok": False, "error": f"Không tìm thấy lô `{batch_id}`", "reverted": 0, "total": 0}
        if batch["undone_at"]:
            return {"ok": False, "error": f"Lô `{batch_id}` đã được hoàn tác lúc {batch['undone_at']}", "reverted": 0, "total": batch["action_count"]}

        reverted = 0
        errors: List[str] = []
        actions = batch["actions"]
        for act in actions:
            op = act["op"]
            iid = self._resolve_undo_item_id(act)
            if not execute:
                reverted += 1
                continue
            try:
                if op in {"rename", "catalog_rename"} and act["old_name"]:
                    drive.rename(iid, act["old_name"])
                    reverted += 1
                elif op in {"move", "catalog_prune", "quarantine_move", "archive_legacy_module"} and act["old_parent_id"]:
                    drive.move(iid, act["old_parent_id"])
                    if act["old_name"] and act["new_name"] and act["old_name"] != act["new_name"]:
                        post_move_id = iid
                        if iid.startswith("loc:") and str(act["old_parent_id"]).startswith("loc:"):
                            rel_p = str(act["old_parent_id"])[4:].strip("/")
                            post_move_id = f"loc:{rel_p}/{act['new_name']}" if rel_p and rel_p != "." else f"loc:{act['new_name']}"
                        drive.rename(post_move_id, act["old_name"])
                    reverted += 1
                elif op == "file_edit":
                    raw_extra = act.get("extra")
                    extra: Dict[str, Any] = raw_extra if isinstance(raw_extra, dict) else json.loads(str(act.get("extra_json") or "{}"))
                    snap_str = str(extra.get("snapshot_path") or "").strip()
                    snap_path = Path(snap_str) if snap_str else None
                    if not snap_path or not snap_path.is_file():
                        raise FileNotFoundError(f"Thiếu bản sao lưu snapshot để hoàn tác: {snap_str}")
                    local_dest = str(extra.get("local_path") or "").strip()
                    if local_dest:
                        dest_p = Path(local_dest)
                        dest_p.parent.mkdir(parents=True, exist_ok=True)
                        tmp_p = dest_p.with_name(f".{dest_p.name}.kas_undo_tmp")
                        tmp_p.write_bytes(snap_path.read_bytes())
                        os.replace(tmp_p, dest_p)
                    elif iid and hasattr(drive, "update"):
                        drive.update(iid, snap_path, mime_type=str(extra.get("mime_type") or "") or None)
                    else:
                        raise RuntimeError("Không xác định được đích khôi phục tệp.")
                    reverted += 1
                elif op == "file_create":
                    raw_extra2 = act.get("extra")
                    extra2: Dict[str, Any] = raw_extra2 if isinstance(raw_extra2, dict) else json.loads(str(act.get("extra_json") or "{}"))
                    local_dest = str(extra2.get("local_path") or "").strip()
                    if local_dest:
                        dest_p = Path(local_dest)
                        if dest_p.exists():
                            qdir = dest_p.parent / ".kas_quarantine"
                            qdir.mkdir(parents=True, exist_ok=True)
                            os.replace(dest_p, qdir / f"undo_{now_stamp()}_{dest_p.name}")
                    elif iid and hasattr(drive, "trash"):
                        drive.trash(iid)
                    reverted += 1
            except Exception as exc:
                errors.append(f"{iid}: {exc}")

        if execute and not errors:
            with self._lock:
                self._conn.execute(
                    "UPDATE undo_batches SET undone_at = ? WHERE batch_id = ?",
                    (now_utc_iso(), batch_id),
                )
                self._conn.commit()
        return {
            "ok": not errors,
            "batch_id": batch_id,
            "execute": execute,
            "reverted": reverted,
            "total": len(actions),
            "errors": errors,
        }
