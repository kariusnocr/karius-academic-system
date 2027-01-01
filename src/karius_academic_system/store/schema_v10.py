"""Lược đồ SQLite v10 (KAS v2.0.0 / ADR-021): Media Segments, Tag-Only Filtering & Multi-Space Vectors.

Tuân thủ ADR-010 (Versioned Data Migration):
- Khi nâng cấp tệp DB hiện có từ Schema v9 → v10, tự động tạo bản sao lưu nguyên vẹn
  `<db_path>.v9.bak` (qua SQLite Backup API nếu chưa tồn tại) trước khi chạy DDL v10.
- Di trú bảng `document_tags` không phá huỷ dữ liệu để tương thích đồng thời 100% với
  `AcademicStore` (v4: `doc_uid`, `tag_id`) và `StorageDB` v10 (`file_id`, `tag`, `source`, `confidence`).
- Giữ nguyên cột/bảng vector legacy (`doc_chunks.vector_f32`, `doc_chunks.embed_model`) song song
  với `embedding_spaces` + `chunk_vectors_v2`.
- Kiểm chứng `PRAGMA integrity_check` sau di trú.
"""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path
from typing import Optional

SCHEMA_VERSION_V10 = 10

_SCHEMA_V10_CORE_SQL = """
CREATE TABLE IF NOT EXISTS media_segments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_id TEXT NOT NULL,
    segment_idx INTEGER NOT NULL,
    start_sec REAL NOT NULL,
    end_sec REAL NOT NULL,
    transcript TEXT NOT NULL DEFAULT '',
    visual_summary TEXT NOT NULL DEFAULT '',
    anatomy_json TEXT NOT NULL DEFAULT '{}',
    keyframe_relpath TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT ''
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_media_segments_file_idx
    ON media_segments(file_id, segment_idx);
CREATE INDEX IF NOT EXISTS idx_media_segments_file_start
    ON media_segments(file_id, start_sec);

CREATE TABLE IF NOT EXISTS embedding_spaces (
    space_id TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    dim INTEGER NOT NULL,
    active INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_embedding_spaces_active
    ON embedding_spaces(active);

CREATE TABLE IF NOT EXISTS chunk_vectors_v2 (
    chunk_id INTEGER NOT NULL,
    space_id TEXT NOT NULL,
    dim INTEGER NOT NULL,
    vector BLOB NOT NULL,
    chunk_sha256 TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (chunk_id, space_id)
);
CREATE INDEX IF NOT EXISTS idx_chunk_vectors_v2_space
    ON chunk_vectors_v2(space_id);
CREATE INDEX IF NOT EXISTS idx_chunk_vectors_v2_sha
    ON chunk_vectors_v2(space_id, chunk_sha256);
"""

_DOCUMENT_TAGS_V10_SQL = """
CREATE TABLE IF NOT EXISTS document_tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_uid TEXT NOT NULL DEFAULT '',
    tag_id INTEGER REFERENCES tags(tag_id) ON DELETE CASCADE,
    file_id TEXT NOT NULL DEFAULT '',
    tag TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'auto',
    confidence REAL NOT NULL DEFAULT 1.0,
    created_at TEXT NOT NULL DEFAULT ''
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_doc_tags_v4_unique
    ON document_tags(doc_uid, tag_id)
    WHERE doc_uid != '' AND tag_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS idx_doc_tags_v10_unique
    ON document_tags(file_id, tag, source)
    WHERE file_id != '' AND tag != '';
CREATE INDEX IF NOT EXISTS idx_doc_tags_tag
    ON document_tags(tag_id);
CREATE INDEX IF NOT EXISTS idx_document_tags_tag_file
    ON document_tags(tag, file_id);
CREATE INDEX IF NOT EXISTS idx_document_tags_file
    ON document_tags(file_id);
"""

_V130_ADDITIVE_TABLES_SQL = """
CREATE TABLE IF NOT EXISTS kg_triples (
    triple_id INTEGER PRIMARY KEY AUTOINCREMENT,
    head_entity TEXT NOT NULL,
    head_type TEXT NOT NULL DEFAULT 'concept',
    relation TEXT NOT NULL,
    tail_entity TEXT NOT NULL,
    tail_type TEXT NOT NULL DEFAULT 'concept',
    doc_uid TEXT NOT NULL,
    chunk_id INTEGER,
    confidence REAL NOT NULL DEFAULT 0.85,
    extractor TEXT NOT NULL DEFAULT 'host_ai',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_kg_triples_head ON kg_triples(head_entity, relation);
CREATE INDEX IF NOT EXISTS idx_kg_triples_tail ON kg_triples(tail_entity);
CREATE INDEX IF NOT EXISTS idx_kg_triples_doc ON kg_triples(doc_uid);

CREATE TABLE IF NOT EXISTS kg_entity_synonyms (
    entity_a TEXT NOT NULL,
    entity_b TEXT NOT NULL,
    cosine_sim REAL NOT NULL,
    space_id TEXT NOT NULL DEFAULT 'local_vi_nfc:256',
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (entity_a, entity_b, space_id)
);

CREATE TABLE IF NOT EXISTS merkle_nodes (
    scope TEXT NOT NULL,
    node_path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    hlc_pt_ms INTEGER NOT NULL DEFAULT 0,
    hlc_counter INTEGER NOT NULL DEFAULT 0,
    hlc_node_id TEXT NOT NULL DEFAULT '',
    is_poisoned_flag INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (scope, node_path)
);
CREATE INDEX IF NOT EXISTS idx_merkle_scope_poison ON merkle_nodes(scope, is_poisoned_flag);
"""


def backup_v9_database(conn: sqlite3.Connection, db_file: Optional[Path]) -> Optional[Path]:
    """Tạo bản sao lưu nguyên tử `<db_path>.v9.bak` trước khi di trú v9 → v10 (nếu chưa có)."""
    if db_file is None:
        return None
    src_path = Path(db_file)
    if str(src_path) == ":memory:" or not src_path.is_file():
        return None
    bak_path = src_path.with_name(f"{src_path.name}.v9.bak")
    if bak_path.exists():
        return bak_path

    tmp_bak = src_path.with_name(f".{src_path.name}.v9.bak.tmp")
    try:
        # Ưu tiên SQLite Online Backup API để an toàn trong chế độ WAL
        dst_conn = sqlite3.connect(str(tmp_bak))
        try:
            conn.backup(dst_conn)
            dst_conn.commit()
        finally:
            dst_conn.close()
        tmp_bak.replace(bak_path)
    except Exception:
        try:
            if tmp_bak.exists():
                tmp_bak.unlink()
        except Exception:
            pass
        # Fallback: sao chép tệp trực tiếp nếu Backup API gặp lỗi trên môi trường đặc biệt
        shutil.copy2(str(src_path), str(bak_path))
    return bak_path


def _upgrade_document_tags_table(conn: sqlite3.Connection) -> None:
    """Nâng cấp bảng `document_tags` sang lược đồ hợp nhất v4+v10 mà không mất dữ liệu cũ."""
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='document_tags'"
    ).fetchone()
    if not exists:
        conn.executescript(_DOCUMENT_TAGS_V10_SQL)
        return

    cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(document_tags)").fetchall()}
    required_v10 = {"file_id", "tag", "source", "confidence"}
    if required_v10.issubset(cols):
        # Đảm bảo đủ chỉ mục v10 & v4 (idempotent)
        conn.executescript(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_doc_tags_v4_unique
                ON document_tags(doc_uid, tag_id)
                WHERE doc_uid != '' AND tag_id IS NOT NULL;
            CREATE UNIQUE INDEX IF NOT EXISTS idx_doc_tags_v10_unique
                ON document_tags(file_id, tag, source)
                WHERE file_id != '' AND tag != '';
            CREATE INDEX IF NOT EXISTS idx_doc_tags_tag
                ON document_tags(tag_id);
            CREATE INDEX IF NOT EXISTS idx_document_tags_tag_file
                ON document_tags(tag, file_id);
            CREATE INDEX IF NOT EXISTS idx_document_tags_file
                ON document_tags(file_id);
            """
        )
        return

    # Bảng hiện có ở dạng v4: `(doc_uid, tag_id, created_at)` — thực hiện tái tạo nguyên tử
    has_docs = bool(
        conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='documents'").fetchone()
    )
    has_tags = bool(
        conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='tags'").fetchone()
    )

    conn.execute("DROP TABLE IF EXISTS document_tags_v10_tmp")
    conn.execute(
        """
        CREATE TABLE document_tags_v10_tmp (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            doc_uid TEXT NOT NULL DEFAULT '',
            tag_id INTEGER REFERENCES tags(tag_id) ON DELETE CASCADE,
            file_id TEXT NOT NULL DEFAULT '',
            tag TEXT NOT NULL DEFAULT '',
            source TEXT NOT NULL DEFAULT 'auto',
            confidence REAL NOT NULL DEFAULT 1.0,
            created_at TEXT NOT NULL DEFAULT ''
        )
        """
    )

    if has_docs and has_tags:
        conn.execute(
            """
            INSERT INTO document_tags_v10_tmp(doc_uid, tag_id, file_id, tag, source, confidence, created_at)
            SELECT
                MIN(dt.doc_uid),
                MIN(dt.tag_id),
                COALESCE(d.item_id, dt.doc_uid, ''),
                LOWER(COALESCE(t.name, '')),
                'legacy',
                1.0,
                MIN(COALESCE(dt.created_at, ''))
            FROM document_tags dt
            LEFT JOIN documents d ON d.doc_uid = dt.doc_uid
            LEFT JOIN tags t ON t.tag_id = dt.tag_id
            GROUP BY
                COALESCE(d.item_id, dt.doc_uid, ''),
                CASE WHEN COALESCE(t.name, '') != '' THEN LOWER(t.name) ELSE CAST(dt.tag_id AS TEXT) END
            """
        )
    else:
        conn.execute(
            """
            INSERT INTO document_tags_v10_tmp(doc_uid, tag_id, file_id, tag, source, confidence, created_at)
            SELECT
                COALESCE(doc_uid, ''),
                tag_id,
                COALESCE(doc_uid, ''),
                '',
                'legacy',
                1.0,
                COALESCE(created_at, '')
            FROM document_tags
            """
        )

    conn.execute("DROP TABLE document_tags")
    conn.execute("ALTER TABLE document_tags_v10_tmp RENAME TO document_tags")
    conn.executescript(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_doc_tags_v4_unique
            ON document_tags(doc_uid, tag_id)
            WHERE doc_uid != '' AND tag_id IS NOT NULL;
        CREATE UNIQUE INDEX IF NOT EXISTS idx_doc_tags_v10_unique
            ON document_tags(file_id, tag, source)
            WHERE file_id != '' AND tag != '';
        CREATE INDEX IF NOT EXISTS idx_doc_tags_tag
            ON document_tags(tag_id);
        CREATE INDEX IF NOT EXISTS idx_document_tags_tag_file
            ON document_tags(tag, file_id);
        CREATE INDEX IF NOT EXISTS idx_document_tags_file
            ON document_tags(file_id);
        """
    )


def verify_sqlite_integrity(conn: sqlite3.Connection) -> bool:
    """Chạy `PRAGMA integrity_check` và ném lỗi nếu phát hiện hỏng cấu trúc SQLite."""
    rows = conn.execute("PRAGMA integrity_check").fetchall()
    messages = [str(r[0]) for r in rows if r]
    if messages == ["ok"]:
        return True
    raise RuntimeError(f"SQLite integrity_check thất bại sau di trú v10: {'; '.join(messages[:5])}")


def apply_schema_v10(
    conn: sqlite3.Connection,
    *,
    previous_version: int,
    db_file: Optional[Path] = None,
) -> Optional[Path]:
    """Áp dụng di trú nguyên tử lên Schema v10 (`media_segments`, `document_tags`, `embedding_spaces`, `chunk_vectors_v2`).

    Trả về đường dẫn tệp `.v9.bak` nếu bản sao lưu trước nâng cấp đã được tạo hoặc đã tồn tại.
    """
    backup_path: Optional[Path] = None
    if previous_version == 9 and db_file is not None:
        backup_path = backup_v9_database(conn, db_file)

    conn.executescript(_SCHEMA_V10_CORE_SQL)
    _upgrade_document_tags_table(conn)

    # Bổ sung cột `chunk_sha256` vào `doc_chunks` phục vụ lập chỉ mục gia tăng theo hàm băm nội dung
    chunk_cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(doc_chunks)").fetchall()}
    if chunk_cols:
        if "chunk_sha256" not in chunk_cols:
            conn.execute("ALTER TABLE doc_chunks ADD COLUMN chunk_sha256 TEXT NOT NULL DEFAULT ''")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_doc_chunks_sha ON doc_chunks(chunk_sha256)")

    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION_V10}")
    conn.commit()
    verify_sqlite_integrity(conn)
    return backup_path


__all__ = [
    "SCHEMA_VERSION_V10",
    "_DOCUMENT_TAGS_V10_SQL",
    "_SCHEMA_V10_CORE_SQL",
    "_V130_ADDITIVE_TABLES_SQL",
    "apply_schema_v10",
    "backup_v9_database",
    "verify_sqlite_integrity",
]
