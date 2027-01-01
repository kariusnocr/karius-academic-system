"""Tests for KAS v2.0.0 WP-4.4: clean `schema_v2.py` consolidation & lossless `v1.x -> v2.0` migration."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Set

import pytest

from karius_academic_system.store.schema_v1 import (
    GENESIS_BTREE_INDEXES_SQL,
    GENESIS_SCHEMA_SQL,
    SCHEMA_VERSION,
    auto_upgrade_legacy_db,
)
from karius_academic_system.store.schema_v1_v9 import (
    _CHUNKS_FTS5_SQL,
    _FTS5_SCHEMA_SQL,
    _NOTES_FTS5_SQL,
    _SCHEMA_SQL,
    _SCHEMA_V2_SQL,
    _SCHEMA_V3_SQL,
    _SCHEMA_V4_SQL,
    _SCHEMA_V5_SQL,
    _SCHEMA_V6_SQL,
    _SCHEMA_V7_SQL,
    _SCHEMA_V8_SQL,
    _SCHEMA_V9_SQL,
)
from karius_academic_system.store.schema_v2 import (
    RETIRED_V1_TABLES,
    SCHEMA_V2_SQL,
    SCHEMA_V2_VERSION,
    build_schema_v2_sql,
    init_schema_v2,
    inspect_schema_v2_health,
    upgrade_v1x_to_v2,
)
from karius_academic_system.store.sqlite_core import (
    SQLiteCore,
    schema_v2_status,
    upgrade_to_schema_v2,
)
from karius_academic_system.store.sqlite_store import StorageDB

REQUIRED_ACTIVE_TABLES: Set[str] = {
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
    "notes",
    "knowledge_links",
    "items_fts",
    "chunks_fts",
    "notes_fts",
}

V11_MEDIA_COLS: Set[str] = {
    "detected_language",
    "genre_profile",
    "speaker_role",
    "confidence",
    "needs_review",
}


def _all_tables(conn: sqlite3.Connection) -> Set[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    return {str(r[0]) for r in rows}


def _all_indexes(conn: sqlite3.Connection) -> Set[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='index' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    return {str(r[0]) for r in rows}


def _table_columns(conn: sqlite3.Connection, table_name: str) -> Set[str]:
    return {str(r[1]) for r in conn.execute(f"PRAGMA table_info({table_name})").fetchall()}


def _build_historical_v1x_snapshot(db_path: Path, release: str) -> None:
    """Create a realistic simulated historical `v1.0`, `v1.1`, `v1.2`, or `v1.3` SQLite snapshot."""
    conn = sqlite3.connect(str(db_path))
    try:
        auto_upgrade_legacy_db(conn, db_file=db_path)

        # Seed active rows common across v1.0..v1.3
        conn.execute(
            "INSERT INTO folders(path, id, depth, name) VALUES ('Vault', 'root_0', 0, 'Vault')"
        )
        conn.execute(
            "INSERT INTO items(id, parent_path, name, name_ascii, mime_type, size, modified_time) "
            "VALUES ('it_1', 'Vault', 'QuantumNotes.pdf', 'quantumnotes.pdf', 'application/pdf', 4096, '2026-06-01T00:00:00Z')"
        )
        conn.execute(
            "INSERT INTO documents(doc_uid, item_id, size, modified_time, sha256, content_status, chunk_count) "
            "VALUES ('doc_1', 'it_1', 4096, '2026-06-01T00:00:00Z', 'sha_doc_1', 'ok', 1)"
        )
        conn.execute(
            "INSERT INTO doc_chunks(item_id, doc_uid, chunk_index, page_no, heading, text_content, text_ascii, formula_tokens) "
            "VALUES ('it_1', 'doc_1', 0, 1, 'Ch 1', 'Wave equation', 'wave equation', 'psi')"
        )

        # Seed populated legacy rows in retired tables to verify zero data loss
        conn.execute(
            "INSERT INTO flashcards(card_id, deck, front_md, back_md, state) "
            "VALUES ('fc_1', 'Physics', 'What is hbar?', 'Reduced Planck constant', 'review')"
        )
        conn.execute(
            "INSERT INTO sync_peers(peer_id, peer_name, peer_kind, device_id) "
            "VALUES ('peer_1', 'Lab Desktop', 'gdrive', 'dev_lab_01')"
        )
        conn.execute(
            "INSERT INTO canvas_boards(canvas_id, title, nodes_json) "
            "VALUES ('cv_1', 'Legacy Thesis Map', '[]')"
        )

        if release == "v1.0":
            # Strip v1.3, v1.2, and v1.1 additions (recreate v1.0 media_segments without v1.1 columns)
            for tbl in (
                "kg_triples",
                "kg_entity_synonyms",
                "merkle_nodes",
                "translation_memory",
                "citation_edges",
                "web_cache",
                "media_segments",
            ):
                conn.execute(f"DROP TABLE IF EXISTS {tbl}")
            conn.executescript(
                """
                CREATE TABLE media_segments (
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
                CREATE UNIQUE INDEX idx_media_segments_file_idx ON media_segments(file_id, segment_idx);
                CREATE INDEX idx_media_segments_file_start ON media_segments(file_id, start_sec);
                """
            )
            conn.execute(
                "INSERT INTO media_segments(file_id, segment_idx, start_sec, end_sec, transcript) "
                "VALUES ('it_1', 0, 0.0, 30.0, 'Legacy v1.0 lecture segment')"
            )
        elif release == "v1.1":
            for tbl in (
                "kg_triples",
                "kg_entity_synonyms",
                "merkle_nodes",
                "translation_memory",
                "citation_edges",
            ):
                conn.execute(f"DROP TABLE IF EXISTS {tbl}")
            conn.execute(
                "INSERT INTO web_cache(url_hash, canonical_url, domain, title, markdown_text) "
                "VALUES ('u1', 'https://example.edu/paper', 'example.edu', 'Paper', '# Content')"
            )
        elif release == "v1.2":
            for tbl in ("kg_triples", "kg_entity_synonyms", "merkle_nodes"):
                conn.execute(f"DROP TABLE IF EXISTS {tbl}")
            conn.execute(
                "INSERT INTO translation_memory(source_sha256, src_lang, dst_lang, source_text, translated_text) "
                "VALUES ('tm_sha1', 'en', 'vi', 'Hamiltonian', 'Toan tu Hamilton')"
            )
            conn.execute(
                "INSERT INTO citation_edges(src_doi, dst_doi, relation_type) "
                "VALUES ('10.1000/src', '10.1000/dst', 'cites')"
            )
        elif release == "v1.3":
            conn.execute(
                "INSERT INTO kg_triples(head_entity, relation, tail_entity, doc_uid) "
                "VALUES ('HippoRAG 2', 'uses', 'PPR', 'doc_1')"
            )
            conn.execute(
                "INSERT INTO merkle_nodes(scope, node_path, sha256, hlc_pt_ms, hlc_counter, hlc_node_id) "
                "VALUES ('experience', '01/lesson.md', 'deadbeef', 1735689600000, 1, 'node_a')"
            )
        else:
            raise ValueError(f"Unknown release snapshot: {release}")

        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        conn.commit()
    finally:
        conn.close()


def test_fresh_v2_schema_omits_all_retired_tables_and_creates_all_active_tables(tmp_path: Path) -> None:
    assert SCHEMA_V2_VERSION == 200
    assert len(RETIRED_V1_TABLES) == 9
    assert build_schema_v2_sql() == SCHEMA_V2_SQL

    db_file = tmp_path / "fresh_v2.db"
    conn = sqlite3.connect(str(db_file))
    try:
        has_fts5, has_chunks_fts, has_notes_fts = init_schema_v2(conn)
        assert has_fts5 and has_chunks_fts and has_notes_fts

        tables = _all_tables(conn)
        assert RETIRED_V1_TABLES.isdisjoint(tables), f"Retired tables leaked: {RETIRED_V1_TABLES & tables}"
        assert REQUIRED_ACTIVE_TABLES.issubset(tables), f"Missing active tables: {REQUIRED_ACTIVE_TABLES - tables}"
        assert "formula_tokens" in _table_columns(conn, "chunks_fts")
        assert V11_MEDIA_COLS.issubset(_table_columns(conn, "media_segments"))

        indexes = _all_indexes(conn)
        assert {"idx_kg_synonyms_b", "idx_mcp_audit_ipi", "idx_doc_chunks_doc_uid"}.issubset(indexes)
        assert int(conn.execute("PRAGMA user_version").fetchone()[0]) == 200
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"

        health = inspect_schema_v2_health(conn)
        assert health["user_version"] == 200
        assert health["is_clean_v2"] is True
        assert health["retired_tables_present"] == []
        assert health["active_tables_count"] == 36
        assert health["integrity_ok"] is True
    finally:
        conn.close()


def test_sqlite_core_use_schema_v2_and_storage_db_reopen_stay_clean(tmp_path: Path) -> None:
    db_file = tmp_path / "core_v2.db"
    with SQLiteCore(db_file, use_schema_v2=True) as core:
        assert core.schema_version() == SCHEMA_V2_VERSION
        status = core.schema_v2_status()
        assert status["is_clean_v2"] is True
        assert status["retired_tables_present"] == []
        assert status["integrity_ok"] is True

    # Reopening a clean v2.0 vault via StorageDB preserves v2.0 and never recreates retired tables
    with StorageDB(db_file) as db:
        assert db.schema_version() == SCHEMA_V2_VERSION
        status2 = db.schema_v2_status()
        assert status2["is_clean_v2"] is True
        assert status2["retired_tables_present"] == []
        res = db.upsert_item_delta(
            {"id": "f_v2", "name": "CleanV2.md", "mimeType": "text/markdown", "size": 128},
            "Vault",
        )
        assert res["ok"] is True
        db.upsert_doc_chunks("f_v2", "Clean v2.0 schema document with E = mc^2.")
        assert len(db.search_fts("cleanv2")) == 1
        assert len(db.search_content_fts("clean")) == 1


@pytest.mark.parametrize("release", ["v1.0", "v1.1", "v1.2", "v1.3"])
def test_lossless_migration_from_historical_v1x_snapshots(tmp_path: Path, release: str) -> None:
    db_file = tmp_path / f"kas_{release.replace('.', '_')}.db"
    bak_file = db_file.with_name(f"{db_file.name}.v1_pre_v2.bak")
    _build_historical_v1x_snapshot(db_file, release)
    assert not bak_file.exists()

    conn = sqlite3.connect(str(db_file))
    try:
        report = upgrade_v1x_to_v2(conn, db_path=db_file, create_backup=True)
        assert report["ok"] is True
        assert report["from_version"] == SCHEMA_VERSION
        assert report["to_version"] == SCHEMA_V2_VERSION
        assert report["integrity_ok"] is True
        assert report["backup_path"] == str(bak_file)
        assert bak_file.is_file()
        assert "flashcards" in report["legacy_tables_preserved"]
        assert "sync_peers" in report["legacy_tables_preserved"]
        assert "canvas_boards" in report["legacy_tables_preserved"]
        assert report["tables_total"] == 45

        # Verify atomic backup holds original pre-v2 snapshot intact
        bak_conn = sqlite3.connect(str(bak_file))
        try:
            assert int(bak_conn.execute("PRAGMA user_version").fetchone()[0]) == SCHEMA_VERSION
            assert bak_conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert bak_conn.execute("SELECT deck FROM flashcards WHERE card_id='fc_1'").fetchone() == ("Physics",)
        finally:
            bak_conn.close()

        # Verify user_version == 200 and integrity_check == 'ok'
        assert int(conn.execute("PRAGMA user_version").fetchone()[0]) == 200
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"

        # Verify ALL additive v1.1..v2.0 tables, columns, and indexes exist
        tables = _all_tables(conn)
        assert REQUIRED_ACTIVE_TABLES.issubset(tables)
        assert V11_MEDIA_COLS.issubset(_table_columns(conn, "media_segments"))
        assert {"idx_kg_synonyms_b", "idx_mcp_audit_ipi"}.issubset(_all_indexes(conn))

        # Verify 100% of active AND legacy rows preserved intact (zero data loss)
        assert conn.execute("SELECT name, size FROM items WHERE id='it_1'").fetchone() == ("QuantumNotes.pdf", 4096)
        assert conn.execute("SELECT sha256 FROM documents WHERE doc_uid='doc_1'").fetchone() == ("sha_doc_1",)
        assert conn.execute("SELECT front_md, back_md FROM flashcards WHERE card_id='fc_1'").fetchone() == (
            "What is hbar?",
            "Reduced Planck constant",
        )
        assert conn.execute("SELECT peer_name, device_id FROM sync_peers WHERE peer_id='peer_1'").fetchone() == (
            "Lab Desktop",
            "dev_lab_01",
        )
        assert conn.execute("SELECT title FROM canvas_boards WHERE canvas_id='cv_1'").fetchone() == ("Legacy Thesis Map",)

        if release == "v1.0":
            assert conn.execute("SELECT transcript FROM media_segments WHERE file_id='it_1'").fetchone() == (
                "Legacy v1.0 lecture segment",
            )
        elif release == "v1.1":
            assert conn.execute("SELECT title FROM web_cache WHERE url_hash='u1'").fetchone() == ("Paper",)
        elif release == "v1.2":
            assert conn.execute("SELECT translated_text FROM translation_memory WHERE source_sha256='tm_sha1'").fetchone() == (
                "Toan tu Hamilton",
            )
            assert conn.execute("SELECT dst_doi FROM citation_edges WHERE src_doi='10.1000/src'").fetchone() == (
                "10.1000/dst",
            )
        elif release == "v1.3":
            assert conn.execute("SELECT tail_entity FROM kg_triples WHERE head_entity='HippoRAG 2'").fetchone() == ("PPR",)
            assert conn.execute("SELECT sha256 FROM merkle_nodes WHERE node_path='01/lesson.md'").fetchone() == ("deadbeef",)

        # New v1.2/v1.3/v2.0 tables are immediately writable
        conn.execute(
            "INSERT OR IGNORE INTO kg_entity_synonyms(entity_a, entity_b, cosine_sim) VALUES ('PPR', 'PageRank', 0.95)"
        )
        conn.commit()
        assert conn.execute("SELECT COUNT(*) FROM kg_entity_synonyms").fetchone()[0] >= 1

        # Health inspection accurately distinguishes upgraded v1.x (legacy preserved) from clean v2
        health = inspect_schema_v2_health(conn)
        assert health["user_version"] == 200
        assert health["integrity_ok"] is True
        assert health["active_tables_count"] == 36
        assert health["is_clean_v2"] is False
        assert len(health["retired_tables_present"]) == 9

        # Second invocation is strictly idempotent and does not overwrite backup
        bak_mtime_before = bak_file.stat().st_mtime_ns
        report2 = upgrade_v1x_to_v2(conn, db_path=db_file, create_backup=True)
        assert report2["ok"] is True
        assert report2["from_version"] == 200
        assert report2["to_version"] == 200
        assert report2["backup_path"] == ""
        assert report2["integrity_ok"] is True
        assert report2["legacy_tables_preserved"] == report["legacy_tables_preserved"]
        assert bak_file.stat().st_mtime_ns == bak_mtime_before
    finally:
        conn.close()


def test_pre_v10_legacy_v9_db_with_v4_document_tags_upgrades_losslessly(tmp_path: Path) -> None:
    db_file = tmp_path / "legacy_v9.db"
    conn = sqlite3.connect(str(db_file))
    try:
        for ddl in (
            _SCHEMA_SQL,
            _FTS5_SCHEMA_SQL,
            _SCHEMA_V2_SQL,
            _SCHEMA_V3_SQL,
            _SCHEMA_V4_SQL,
            _SCHEMA_V5_SQL,
            _SCHEMA_V6_SQL,
            _SCHEMA_V7_SQL,
            _SCHEMA_V8_SQL,
            _SCHEMA_V9_SQL,
            _CHUNKS_FTS5_SQL,
            _NOTES_FTS5_SQL,
        ):
            conn.executescript(ddl)
        conn.execute("INSERT INTO folders(path, id, depth, name) VALUES ('Vault', 'r0', 0, 'Vault')")
        conn.execute(
            "INSERT INTO items(id, parent_path, name, name_ascii, mime_type, size, modified_time) "
            "VALUES ('it_v9', 'Vault', 'Classic.pdf', 'classic.pdf', 'application/pdf', 1024, '2026-01-01T00:00:00Z')"
        )
        conn.execute(
            "INSERT INTO documents(doc_uid, item_id, size, sha256) VALUES ('uid_v9', 'it_v9', 1024, 'sha9')"
        )
        conn.execute("INSERT INTO tags(tag_id, name) VALUES (1, 'physics/classic')")
        conn.execute("INSERT INTO document_tags(doc_uid, tag_id, created_at) VALUES ('uid_v9', 1, '2026-01-01T00:00:00Z')")
        conn.execute("PRAGMA user_version = 9")
        conn.commit()

        report = upgrade_v1x_to_v2(conn, db_path=db_file, create_backup=False)
        assert report["ok"] is True
        assert report["from_version"] == 9
        assert report["to_version"] == 200
        assert report["backup_path"] == ""
        assert not db_file.with_name(f"{db_file.name}.v1_pre_v2.bak").exists()
        assert {"file_id", "tag", "source", "confidence"}.issubset(_table_columns(conn, "document_tags"))
        row = conn.execute("SELECT file_id, tag FROM document_tags WHERE doc_uid='uid_v9'").fetchone()
        assert row == ("it_v9", "physics/classic")
    finally:
        conn.close()


def test_sqlite_core_and_module_level_upgrade_and_status_helpers(tmp_path: Path) -> None:
    db_file = tmp_path / "helper_v13.db"
    _build_historical_v1x_snapshot(db_file, "v1.3")

    before = schema_v2_status(db_file)
    assert before["user_version"] == SCHEMA_VERSION
    assert before["is_clean_v2"] is False

    rep = upgrade_to_schema_v2(db_file, create_backup=True)
    assert rep["ok"] is True
    assert rep["to_version"] == 200
    assert Path(rep["backup_path"]).is_file()

    after = schema_v2_status(db_file)
    assert after["user_version"] == 200
    assert after["integrity_ok"] is True
    assert after["active_tables_count"] == 36

    # Verify instance convenience methods on StorageDB
    db_file2 = tmp_path / "instance_v12.db"
    _build_historical_v1x_snapshot(db_file2, "v1.2")
    with StorageDB(db_file2) as db:
        assert db.schema_version() == SCHEMA_VERSION
        rep2 = db.upgrade_to_schema_v2(create_backup=True)
        assert rep2["ok"] is True
        assert db.schema_version() == 200
        st2 = db.schema_v2_status()
        assert st2["user_version"] == 200
        assert st2["integrity_ok"] is True


def test_schema_v2_sql_omits_all_retired_tables_and_indexes() -> None:
    v1_sql = GENESIS_SCHEMA_SQL + "\n" + GENESIS_BTREE_INDEXES_SQL
    for retired in RETIRED_V1_TABLES:
        assert f"CREATE TABLE IF NOT EXISTS {retired}" in v1_sql
        assert f"CREATE TABLE IF NOT EXISTS {retired}" not in SCHEMA_V2_SQL
        assert f"ON {retired}(" not in SCHEMA_V2_SQL
