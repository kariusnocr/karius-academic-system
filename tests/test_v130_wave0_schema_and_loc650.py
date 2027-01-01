"""Wave 0 tests for KAS v1.3.0: ADR-009, additive SQLite DDL & LOC <= 650 one-way ratchet."""

from __future__ import annotations

import importlib.util
import sqlite3
from pathlib import Path
from typing import Any

from karius_academic_system.store.schema_v1 import (
    GENESIS_SCHEMA_SQL,
    apply_genesis_additions,
    auto_upgrade_legacy_db,
)
from karius_academic_system.store.schema_v10 import SCHEMA_VERSION_V10

REPO_ROOT = Path(__file__).resolve().parents[1]

EXPECTED_V130_TABLES = {"kg_triples", "kg_entity_synonyms", "merkle_nodes"}
EXPECTED_V130_INDEXES = {
    "idx_kg_triples_head",
    "idx_kg_triples_tail",
    "idx_kg_triples_doc",
    "idx_merkle_scope_poison",
}


def _load_script(rel_path: str, module_name: str) -> Any:
    path = REPO_ROOT / rel_path
    spec = importlib.util.spec_from_file_location(module_name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _sqlite_objects(conn: sqlite3.Connection, obj_type: str) -> set[str]:
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type = ?", (obj_type,)).fetchall()
    return {str(r[0]) for r in rows}


def _table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    return {str(r[1]) for r in conn.execute(f"PRAGMA table_info({table_name})").fetchall()}


def test_fresh_db_includes_v130_tables_and_indexes(tmp_path: Path) -> None:
    """Fresh DB creation via `auto_upgrade_legacy_db()` must create all v1.3.0 tables & indexes."""
    db_path = tmp_path / "fresh_v130.db"
    conn = sqlite3.connect(str(db_path))
    try:
        auto_upgrade_legacy_db(conn, db_file=db_path)

        tables = _sqlite_objects(conn, "table")
        indexes = _sqlite_objects(conn, "index")
        assert EXPECTED_V130_TABLES.issubset(tables)
        assert EXPECTED_V130_INDEXES.issubset(indexes)

        assert {
            "triple_id", "head_entity", "head_type", "relation",
            "tail_entity", "tail_type", "doc_uid", "chunk_id",
            "confidence", "extractor", "created_at",
        }.issubset(_table_columns(conn, "kg_triples"))
        assert {
            "entity_a", "entity_b", "cosine_sim", "space_id", "updated_at",
        }.issubset(_table_columns(conn, "kg_entity_synonyms"))
        assert {
            "scope", "node_path", "sha256", "hlc_pt_ms",
            "hlc_counter", "hlc_node_id", "is_poisoned_flag", "updated_at",
        }.issubset(_table_columns(conn, "merkle_nodes"))

        conn.execute(
            "INSERT INTO kg_triples(head_entity, relation, tail_entity, doc_uid) VALUES (?, ?, ?, ?)",
            ("HippoRAG 2", "uses", "Personalized PageRank", "doc-001"),
        )
        conn.execute(
            "INSERT INTO kg_entity_synonyms(entity_a, entity_b, cosine_sim) VALUES (?, ?, ?)",
            ("PPR", "Personalized PageRank", 0.96),
        )
        conn.execute(
            "INSERT INTO merkle_nodes(scope, node_path, sha256, hlc_pt_ms, hlc_counter, hlc_node_id, is_poisoned_flag) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("experience", "01_decisions/a.md", "abc123", 1735689600000, 1, "host-a", 0),
        )
        conn.commit()
        assert conn.execute("SELECT COUNT(*) FROM kg_triples").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM kg_entity_synonyms").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM merkle_nodes").fetchone()[0] == 1
    finally:
        conn.close()


def test_legacy_v120_db_auto_upgrade_is_additive_and_non_destructive(tmp_path: Path) -> None:
    """Upgrading a simulated v1.2.0 DB via `auto_upgrade_legacy_db()` adds v1.3.0 tables without data loss."""
    db_path = tmp_path / "legacy_v120.db"
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(GENESIS_SCHEMA_SQL)
        for tbl in EXPECTED_V130_TABLES:
            conn.execute(f"DROP TABLE IF EXISTS {tbl}")
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION_V10}")
        conn.execute(
            "INSERT INTO items(id, parent_path, name, name_ascii, mime_type, size, modified_time) "
            "VALUES ('it-1', 'Vault', 'paper.pdf', 'paper.pdf', 'application/pdf', 1024, '2026-12-31T00:00:00Z')"
        )
        conn.execute(
            "INSERT INTO documents(doc_uid, item_id, sha256, content_status) "
            "VALUES ('doc-1', 'it-1', 'deadbeef', 'ok')"
        )
        conn.execute(
            "INSERT INTO translation_memory(source_sha256, src_lang, dst_lang, source_text, translated_text) "
            "VALUES ('sha-tm-1', 'en', 'vi', 'Entropy', 'Entropy')"
        )
        conn.commit()

        assert EXPECTED_V130_TABLES.isdisjoint(_sqlite_objects(conn, "table"))

        auto_upgrade_legacy_db(conn, db_file=db_path)
        assert EXPECTED_V130_TABLES.issubset(_sqlite_objects(conn, "table"))
        assert EXPECTED_V130_INDEXES.issubset(_sqlite_objects(conn, "index"))

        # Idempotent second invocation preserves all data
        apply_genesis_additions(conn)
        assert conn.execute("SELECT name FROM items WHERE id = 'it-1'").fetchone()[0] == "paper.pdf"
        assert conn.execute("SELECT sha256 FROM documents WHERE doc_uid = 'doc-1'").fetchone()[0] == "deadbeef"
        assert conn.execute("SELECT translated_text FROM translation_memory WHERE source_sha256 = 'sha-tm-1'").fetchone()[0] == "Entropy"
    finally:
        conn.close()


def test_loc650_ratchet_enforced_across_all_src_modules() -> None:
    """`DEFAULT_MAX_LOC` must be <= 650 (ratcheted to 600 in v2.0.0) and every `src/**/*.py` file must be <= 600 LOC."""
    gate = _load_script("scripts/verify_security_gate.py", "_kas_wave0_sec_gate")
    eval_mod = _load_script("scripts/evaluate_release.py", "_kas_wave0_eval_rel")

    assert gate.DEFAULT_MAX_LOC <= 650
    assert gate.DEFAULT_MAX_LOC == 600
    assert gate.check_file_loc_ceiling(REPO_ROOT) == []

    src_root = REPO_ROOT / "src"
    offenders = [
        f"{p.relative_to(REPO_ROOT).as_posix()} ({loc} LOC)"
        for p in sorted(src_root.rglob("*.py"))
        if (loc := len(p.read_text(encoding="utf-8", errors="ignore").splitlines())) > 600
    ]
    assert offenders == [], f"Files exceeding 600 LOC: {offenders}"

    # Verify evaluate_release delta check enforces <= 600 LOC (ratcheted from 650)
    delta_ok = eval_mod.evaluate_delta_regression(
        {
            "cold_import_ms": 1.5,
            "docbench_pass_rate": 1.0,
            "rag_vi_combined_mrr10": 1.0,
            "src_max_loc": 600,
            "mutable_sc_refs": 0,
            "max_cc_ceiling": 12,
        },
        None,
    )
    assert delta_ok["checks"]["src_max_loc"]["max_allowed"] <= 650
    assert delta_ok["checks"]["src_max_loc"]["max_allowed"] == 600
    assert delta_ok["checks"]["src_max_loc"]["passed"] is True

    delta_fail = eval_mod.evaluate_delta_regression(
        {
            "cold_import_ms": 1.5,
            "docbench_pass_rate": 1.0,
            "rag_vi_combined_mrr10": 1.0,
            "src_max_loc": 601,
            "mutable_sc_refs": 0,
            "max_cc_ceiling": 12,
        },
        None,
    )
    assert delta_fail["checks"]["src_max_loc"]["passed"] is False
    assert delta_fail["passed"] is False


def test_adr009_exists_registered_and_zero_emoji() -> None:
    """ADR-009 must exist, be registered in `docs/adr/README.md`, and contain zero emojis."""
    adr = REPO_ROOT / "docs" / "adr" / "ADR-009-v130-hipporag2-late-interaction-merkle-evo-memory-obsidian-rocrate-and-loc650.md"
    readme = REPO_ROOT / "docs" / "adr" / "README.md"
    assert adr.is_file()
    adr_txt = adr.read_text(encoding="utf-8")
    for marker in (
        "HippoRAG 2",
        "kg_triples",
        "kg_entity_synonyms",
        "merkle_nodes",
        "ai/rag/reranker.py",
        "ops/merkle_sync.py",
        "ASI06",
        "is_poisoned_flag",
        "kas://experience/context?topic={topic}&limit={limit}",
        "Evo-Memory Bench",
        "RO-Crate 1.1",
        "manifest-sha256.txt",
        "<= 650 LOC",
    ):
        assert marker in adr_txt, f"ADR-009 missing marker: {marker}"
    assert "ADR-009" in readme.read_text(encoding="utf-8")
    eval_mod = _load_script("scripts/evaluate_release.py", "_kas_wave0_eval_rel2")
    assert eval_mod.EMOJI_RE.search(adr_txt) is None
