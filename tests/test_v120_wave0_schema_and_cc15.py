"""Tests for KAS v1.2.0 Wave 0: additive SQLite DDL (`translation_memory`, `citation_edges`) and `CC <= 15` lock."""

from __future__ import annotations

import sqlite3
import tomllib
from pathlib import Path

import pytest

from karius_academic_system.store.schema_v1 import (
    GENESIS_SCHEMA_SQL,
    SCHEMA_VERSION,
    auto_upgrade_legacy_db,
)

REPO_ROOT = Path(__file__).resolve().parents[1]

EXPECTED_TM_INDEXES = {"idx_tm_lookup", "idx_tm_langs"}
EXPECTED_CE_INDEXES = {
    "idx_citation_edges_src",
    "idx_citation_edges_dst",
    "idx_citation_edges_docs",
}


def _list_tables(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    return {str(r[0]) for r in rows}


def _list_indexes(conn: sqlite3.Connection, table_name: str) -> set[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name=?",
        (table_name,),
    ).fetchall()
    return {str(r[0]) for r in rows}


def _table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    rows = conn.execute(f"PRAGMA table_info({table_name})").fetchall()
    return {str(r[1]) for r in rows}


def test_fresh_db_includes_v120_tables_and_indexes(tmp_path: Path) -> None:
    db_file = tmp_path / "fresh_v120.db"
    conn = sqlite3.connect(str(db_file))
    try:
        auto_upgrade_legacy_db(conn, db_file=db_file)
        tables = _list_tables(conn)
        assert "translation_memory" in tables
        assert "citation_edges" in tables

        assert EXPECTED_TM_INDEXES.issubset(_list_indexes(conn, "translation_memory"))
        assert EXPECTED_CE_INDEXES.issubset(_list_indexes(conn, "citation_edges"))

        assert {
            "id",
            "source_sha256",
            "src_lang",
            "dst_lang",
            "glossary_hash",
            "source_text",
            "translated_text",
            "engine",
            "verified",
            "use_count",
            "created_at",
            "updated_at",
        }.issubset(_table_columns(conn, "translation_memory"))

        assert {
            "id",
            "src_doi",
            "dst_doi",
            "relation_type",
            "src_doc_id",
            "dst_doc_id",
            "openalex_id",
            "weight",
            "metadata_json",
            "created_at",
        }.issubset(_table_columns(conn, "citation_edges"))

        # Verify UNIQUE constraints behave as specified
        conn.execute(
            "INSERT INTO translation_memory(source_sha256, src_lang, dst_lang, glossary_hash, source_text, translated_text) "
            "VALUES ('abc123', 'en', 'vi', 'g1', 'Hello', 'Xin chao')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO translation_memory(source_sha256, src_lang, dst_lang, glossary_hash, source_text, translated_text) "
                "VALUES ('abc123', 'en', 'vi', 'g1', 'Hello', 'Duplicate')"
            )

        conn.execute(
            "INSERT INTO citation_edges(src_doi, dst_doi, relation_type, openalex_id, weight) "
            "VALUES ('10.1000/a', '10.1000/b', 'cites', 'W12345', 1.0)"
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO citation_edges(src_doi, dst_doi, relation_type, openalex_id, weight) "
                "VALUES ('10.1000/a', '10.1000/b', 'cites', 'W99999', 2.0)"
            )
    finally:
        conn.close()


def test_legacy_v11_db_upgrades_non_destructively_to_v120(tmp_path: Path) -> None:
    """Simulated v1.1 DB (without translation_memory / citation_edges) gains both tables while preserving existing data."""
    db_file = tmp_path / "legacy_v11.db"
    conn = sqlite3.connect(str(db_file))
    try:
        # Bootstrap a full schema and then strip the two v1.2.0 tables to simulate a v1.1 database
        conn.executescript(GENESIS_SCHEMA_SQL)
        conn.execute("DROP TABLE IF EXISTS translation_memory")
        conn.execute("DROP TABLE IF EXISTS citation_edges")
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        conn.execute(
            "INSERT INTO items(id, parent_path, name, name_ascii, mime_type, size, modified_time) "
            "VALUES ('loc:paper.pdf', 'Vault', 'paper.pdf', 'paper.pdf', 'application/pdf', 2048, '2026-12-29T00:00:00Z')"
        )
        conn.execute(
            "INSERT INTO documents(doc_uid, item_id, size, sha256, content_status) "
            "VALUES ('doc-1', 'loc:paper.pdf', 2048, 'deadbeef', 'ok')"
        )
        conn.commit()

        before_tables = _list_tables(conn)
        assert "translation_memory" not in before_tables
        assert "citation_edges" not in before_tables

        auto_upgrade_legacy_db(conn, db_file=db_file)

        after_tables = _list_tables(conn)
        assert "translation_memory" in after_tables
        assert "citation_edges" in after_tables
        assert EXPECTED_TM_INDEXES.issubset(_list_indexes(conn, "translation_memory"))
        assert EXPECTED_CE_INDEXES.issubset(_list_indexes(conn, "citation_edges"))

        # Existing rows preserved intact
        item_row = conn.execute("SELECT name, size FROM items WHERE id='loc:paper.pdf'").fetchone()
        assert item_row == ("paper.pdf", 2048)
        doc_row = conn.execute("SELECT doc_uid, sha256 FROM documents WHERE item_id='loc:paper.pdf'").fetchone()
        assert doc_row == ("doc-1", "deadbeef")

        # New tables are immediately writable
        conn.execute(
            "INSERT INTO translation_memory(source_sha256, src_lang, dst_lang, source_text, translated_text) "
            "VALUES ('sha1', 'en', 'vi', 'Quantum', 'Luong tu')"
        )
        conn.execute(
            "INSERT INTO citation_edges(src_doi, dst_doi, src_doc_id, dst_doc_id) "
            "VALUES ('10.1000/src', '10.1000/dst', 1, 2)"
        )
        conn.commit()
        assert conn.execute("SELECT COUNT(*) FROM translation_memory").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM citation_edges").fetchone()[0] == 1
    finally:
        conn.close()


def test_pyproject_locks_mccabe_max_complexity_15() -> None:
    pyproject_path = REPO_ROOT / "pyproject.toml"
    data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    max_cc = data["tool"]["ruff"]["lint"]["mccabe"]["max-complexity"]
    assert max_cc <= 15
    assert max_cc == 12
