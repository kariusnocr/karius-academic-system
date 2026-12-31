"""Unit tests for WP-1.2: Zotero 7 EAV Read-Only Bridge (KAS v1.1.0)."""

from __future__ import annotations

import json
import sqlite3
import tempfile
from pathlib import Path
from typing import Any

import pytest

from karius_academic_system import core as sc
from karius_academic_system.ai.tools import assemble_core_tools, execute_agent_tool, get_agent_tool_schemas
from karius_academic_system.cli.commands.vault_cmds import cmd_vault
from karius_academic_system.core.context import VaultContext
from karius_academic_system.ops.zotero_bridge import (
    ZoteroImportOptions,
    _open_zotero_readonly,
    _resolve_attachment_path,
    _sanitize_filename,
    import_zotero_library,
)
from karius_academic_system.store.academic_store import AcademicStore


def _create_zotero7_fixture(base_dir: Path, *, use_fields_combined: bool = True, wal_mode: bool = False) -> Path:
    """Create a realistic Zotero 7 EAV SQLite database plus storage/ PDFs."""
    zdir = base_dir / "zotero_profile"
    zdir.mkdir(parents=True, exist_ok=True)
    db_path = zdir / "zotero.sqlite"

    # Create real PDFs for storage: and absolute path resolution
    att1_dir = zdir / "storage" / "ATTKEY01"
    att1_dir.mkdir(parents=True, exist_ok=True)
    (att1_dir / "einstein_1905.pdf").write_bytes(b"%PDF-1.4\n% synthetic einstein pdf\n%%EOF\n")

    ext_pdf = base_dir / "external_linked.pdf"
    ext_pdf.write_bytes(b"%PDF-1.4\n% synthetic linked pdf\n%%EOF\n")

    # Also create an attachment with unsafe characters to test filename sanitization
    att_weird_dir = zdir / "storage" / "ATTKEY02"
    att_weird_dir.mkdir(parents=True, exist_ok=True)
    (att_weird_dir / "NUL.pdf").write_bytes(b"%PDF-1.4\n% reserved name pdf\n%%EOF\n")

    conn = sqlite3.connect(str(db_path))
    if wal_mode:
        conn.execute("PRAGMA journal_mode = WAL")
    fields_table = "fieldsCombined" if use_fields_combined else "fields"
    conn.executescript(
        f"""
        CREATE TABLE itemTypes (itemTypeID INTEGER PRIMARY KEY, typeName TEXT NOT NULL);
        CREATE TABLE items (itemID INTEGER PRIMARY KEY, itemTypeID INTEGER NOT NULL, key TEXT NOT NULL);
        CREATE TABLE deletedItems (itemID INTEGER PRIMARY KEY);
        CREATE TABLE {fields_table} (fieldID INTEGER PRIMARY KEY, fieldName TEXT NOT NULL);
        CREATE TABLE itemDataValues (valueID INTEGER PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE itemData (itemID INTEGER NOT NULL, fieldID INTEGER NOT NULL, valueID INTEGER NOT NULL);
        CREATE TABLE creators (creatorID INTEGER PRIMARY KEY, firstName TEXT, lastName TEXT, fieldMode INTEGER DEFAULT 0);
        CREATE TABLE itemCreators (itemID INTEGER NOT NULL, creatorID INTEGER NOT NULL, creatorTypeID INTEGER DEFAULT 1, orderIndex INTEGER NOT NULL);
        CREATE TABLE itemAttachments (itemID INTEGER PRIMARY KEY, parentItemID INTEGER, linkMode INTEGER DEFAULT 0, contentType TEXT, path TEXT);
        CREATE TABLE collections (collectionID INTEGER PRIMARY KEY, collectionName TEXT NOT NULL, parentCollectionID INTEGER);
        CREATE TABLE collectionItems (collectionID INTEGER NOT NULL, itemID INTEGER NOT NULL, orderIndex INTEGER DEFAULT 0);
        CREATE TABLE tags (tagID INTEGER PRIMARY KEY, name TEXT NOT NULL);
        CREATE TABLE itemTags (itemID INTEGER NOT NULL, tagID INTEGER NOT NULL, type INTEGER DEFAULT 0);
        """
    )

    conn.executemany(
        "INSERT INTO itemTypes(itemTypeID, typeName) VALUES (?, ?)",
        [(1, "journalArticle"), (2, "book"), (3, "attachment"), (4, "note"), (5, "annotation")],
    )
    conn.executemany(
        "INSERT INTO items(itemID, itemTypeID, key) VALUES (?, ?, ?)",
        [
            (1, 1, "ITEMKEY1"),  # Active journalArticle in Quantum Physics
            (2, 2, "ITEMKEY2"),  # Active book in Machine Learning
            (3, 1, "DELKEY01"),  # Deleted journalArticle (must be excluded)
            (4, 3, "ATTKEY01"),  # Child storage: PDF attachment of item 1
            (5, 4, "NOTEKY01"),  # Child note (must be excluded as top-level)
            (6, 5, "ANNOKY01"),  # Child PDF annotation (must be excluded as top-level)
            (7, 3, "ATTKEY02"),  # Child storage: attachment of item 2
            (8, 3, "ATTDEL01"),  # Deleted attachment of item 1 (must be excluded)
            (9, 3, "ATTABS01"),  # Absolute path attachment of item 1
            (10, 3, "ATTEVL01"),  # Traversal storage: attachment of item 1 (must be rejected)
        ],
    )
    conn.executemany("INSERT INTO deletedItems(itemID) VALUES (?)", [(3,), (8,)])
    conn.executemany(
        f"INSERT INTO {fields_table}(fieldID, fieldName) VALUES (?, ?)",
        [
            (1, "title"),
            (2, "DOI"),
            (3, "date"),
            (4, "publicationTitle"),
            (5, "publisher"),
            (6, "ISBN"),
            (7, "url"),
            (8, "extra"),
        ],
    )
    conn.executemany(
        "INSERT INTO itemDataValues(valueID, value) VALUES (?, ?)",
        [
            (1, "On the Electrodynamics of Moving Bodies"),
            (2, "10.1002/andp.19053221004"),
            (3, "1905-06-30"),
            (4, "Annalen der Physik"),
            (5, "Deep Learning Foundations"),
            (6, "9780262035613"),
            (7, "2016"),
            (8, "MIT Press"),
            (9, "Deleted Draft Paper"),
            (10, "arXiv: 2401.12345"),
        ],
    )
    conn.executemany(
        "INSERT INTO itemData(itemID, fieldID, valueID) VALUES (?, ?, ?)",
        [
            (1, 1, 1), (1, 2, 2), (1, 3, 3), (1, 4, 4), (1, 8, 10),
            (2, 1, 5), (2, 6, 6), (2, 3, 7), (2, 5, 8),
            (3, 1, 9),
        ],
    )
    conn.executemany(
        "INSERT INTO creators(creatorID, firstName, lastName) VALUES (?, ?, ?)",
        [(1, "Albert", "Einstein"), (2, "Ian", "Goodfellow"), (3, "Yoshua", "Bengio")],
    )
    conn.executemany(
        "INSERT INTO itemCreators(itemID, creatorID, orderIndex) VALUES (?, ?, ?)",
        [(1, 1, 0), (2, 2, 0), (2, 3, 1)],
    )
    conn.executemany(
        "INSERT INTO itemAttachments(itemID, parentItemID, contentType, path) VALUES (?, ?, ?, ?)",
        [
            (4, 1, "application/pdf", "storage:einstein_1905.pdf"),
            (7, 2, "application/pdf", "storage:NUL.pdf"),
            (8, 1, "application/pdf", "storage:einstein_1905.pdf"),
            (9, 1, "application/pdf", str(ext_pdf)),
            (10, 1, "application/pdf", "storage:../../secret.pdf"),
        ],
    )
    conn.executemany(
        "INSERT INTO collections(collectionID, collectionName) VALUES (?, ?)",
        [(1, "Quantum Physics"), (2, "Machine Learning")],
    )
    conn.executemany(
        "INSERT INTO collectionItems(collectionID, itemID) VALUES (?, ?)",
        [(1, 1), (2, 2), (1, 3)],
    )
    conn.executemany(
        "INSERT INTO tags(tagID, name) VALUES (?, ?)",
        [(1, "physics/relativity"), (2, "classic"), (3, "ml/deep-learning")],
    )
    conn.executemany(
        "INSERT INTO itemTags(itemID, tagID) VALUES (?, ?)",
        [(1, 1), (1, 2), (2, 3), (3, 2)],
    )
    conn.commit()
    conn.close()
    return db_path


def _make_vault_ctx(tmp_path: Path) -> VaultContext:
    vault_root = tmp_path / "kas_vault"
    vault_root.mkdir(parents=True, exist_ok=True)
    data_dir = tmp_path / "kas_data"
    return VaultContext.for_path(vault_root, slug="zotero-test", name="ZoteroTest", data_dir=data_dir)


def test_dry_run_parses_zotero7_eav_and_excludes_deleted_and_children(tmp_path: Path) -> None:
    zdb = _create_zotero7_fixture(tmp_path, use_fields_combined=True)
    ctx = _make_vault_ctx(tmp_path)

    res = import_zotero_library(ctx, ZoteroImportOptions(zotero_db_path=zdb, dry_run=True))

    assert res["ok"] is True
    assert res["dry_run"] is True
    assert res["total_items"] == 2
    assert res["imported_citations"] == 0
    assert res["imported_tags"] == 0
    assert res["attachments_copied"] == 0
    assert res["attachments_resolved"] == 3  # einstein_1905.pdf + external_linked.pdf + NUL.pdf (deleted & traversal excluded)
    assert res["collections"] == ["Machine Learning", "Quantum Physics"]
    assert not ctx.db_path.exists()

    first = res["items_preview"][0]
    assert first["zotero_key"] == "ITEMKEY1"
    assert first["title"] == "On the Electrodynamics of Moving Bodies"
    assert first["authors"] == ["Albert Einstein"]
    assert first["year"] == 1905
    assert first["doi"] == "10.1002/andp.19053221004"
    assert first["tags"] == ["classic", "physics/relativity"]
    assert any(p.endswith("einstein_1905.pdf") for p in first["attachments"])
    assert any(p.endswith("external_linked.pdf") for p in first["attachments"])
    assert not any("secret.pdf" in p for p in first["attachments"])


def test_fields_fallback_and_collection_filter(tmp_path: Path) -> None:
    zdb = _create_zotero7_fixture(tmp_path, use_fields_combined=False)
    ctx = _make_vault_ctx(tmp_path)

    res = import_zotero_library(
        ctx,
        ZoteroImportOptions(zotero_db_path=zdb, collection_filter=("quantum physics",), dry_run=True),
    )
    assert res["ok"] is True
    assert res["total_items"] == 1
    assert res["collections"] == ["Quantum Physics"]
    assert res["items_preview"][0]["zotero_key"] == "ITEMKEY1"


def test_execute_import_writes_citations_tags_and_is_idempotent(tmp_path: Path) -> None:
    zdb = _create_zotero7_fixture(tmp_path)
    ctx = _make_vault_ctx(tmp_path)

    res1 = import_zotero_library(ctx, ZoteroImportOptions(zotero_db_path=zdb, dry_run=False, attachment_mode="link_metadata"))
    assert res1["ok"] is True
    assert res1["dry_run"] is False
    assert res1["imported_citations"] == 2
    assert res1["imported_tags"] == 3
    assert res1["attachments_copied"] == 0

    with ctx.open_db() as db:
        astore = AcademicStore(db)
        cits = astore.list_citations()
        assert len(cits) == 2
        by_title = {c["title"]: c for c in cits}
        einstein = by_title["On the Electrodynamics of Moving Bodies"]
        assert einstein["doi"] == "10.1002/andp.19053221004"
        assert einstein["arxiv_id"] == "2401.12345"
        assert einstein["year"] == 1905
        assert einstein["source_api"] == "zotero7"
        assert einstein["authors"] == ["Albert Einstein"]
        assert "Annalen der Physik" in einstein["bibtex_raw"]

        tags_v4 = [t["name"] for t in astore.get_document_tags("zotero:ITEMKEY1")]
        assert tags_v4 == ["classic", "physics/relativity"]
        tags_v10 = [t["tag"] for t in db.get_document_tags("zotero:ITEMKEY1", source="zotero")]
        assert tags_v10 == ["classic", "physics/relativity"]

    # Re-running execute must remain idempotent (no duplicate citation rows)
    res2 = import_zotero_library(ctx, ZoteroImportOptions(zotero_db_path=zdb, dry_run=False))
    assert res2["imported_citations"] == 2
    with ctx.open_db() as db:
        assert len(AcademicStore(db).list_citations()) == 2


def test_copy_into_vault_sanitizes_filenames_and_jails_paths(tmp_path: Path) -> None:
    zdb = _create_zotero7_fixture(tmp_path)
    ctx = _make_vault_ctx(tmp_path)

    res = import_zotero_library(
        ctx,
        ZoteroImportOptions(zotero_db_path=zdb, attachment_mode="copy_into_vault", dry_run=False),
    )
    assert res["ok"] is True
    assert res["attachments_copied"] == 3

    zotero_vault_dir = Path(ctx.root) / "Zotero"
    copied_names = sorted(p.name for p in zotero_vault_dir.iterdir() if p.is_file())
    assert "einstein_1905.pdf" in copied_names
    assert "external_linked.pdf" in copied_names
    assert "NUL.pdf" not in copied_names
    assert any(nm.startswith("ITEMKEY2_ATTKEY02_NUL") and nm.endswith(".pdf") for nm in copied_names)

    # Verify filename sanitization and traversal blocking directly
    assert _sanitize_filename("../../bad:name*?.pdf", "fallback") == "bad_name_.pdf"
    assert _resolve_attachment_path("storage:../../escape.pdf", zdb.parent, "ATTKEY01") is None


def test_locked_db_falls_back_to_temp_snapshot_and_cleans_up(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    zdb = _create_zotero7_fixture(tmp_path, wal_mode=True)
    # Create synthetic -wal and -shm sidecars to confirm snapshot copies them too
    wal_file = zdb.parent / f"{zdb.name}-wal"
    shm_file = zdb.parent / f"{zdb.name}-shm"
    if not wal_file.exists():
        wal_file.write_bytes(b"")
    if not shm_file.exists():
        shm_file.write_bytes(b"")

    real_connect = sqlite3.connect
    real_mkdtemp = tempfile.mkdtemp
    created_dirs: list[Path] = []
    calls: list[str] = []

    def tracking_mkdtemp(*args: Any, **kwargs: Any) -> str:
        d = real_mkdtemp(*args, **kwargs)
        created_dirs.append(Path(d))
        return d

    def flaky_connect(database: Any, *args: Any, **kwargs: Any) -> sqlite3.Connection:
        db_str = str(database)
        calls.append(db_str)
        if zdb.as_posix() in db_str and "immutable=1" in db_str:
            raise sqlite3.OperationalError("database is locked")
        return real_connect(database, *args, **kwargs)

    monkeypatch.setattr(tempfile, "mkdtemp", tracking_mkdtemp)
    monkeypatch.setattr(sqlite3, "connect", flaky_connect)

    with _open_zotero_readonly(zdb) as conn:
        cnt = conn.execute("SELECT COUNT(*) FROM items").fetchone()[0]
        assert cnt == 10
        assert len(created_dirs) == 1
        assert (created_dirs[0] / zdb.name).is_file()

    assert len(calls) >= 2
    assert not created_dirs[0].exists()


def test_cli_vault_import_zotero_and_mcp_vault_browse_action(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    zdb = _create_zotero7_fixture(tmp_path)
    vault_root = tmp_path / "cli_vault"
    vault_root.mkdir(parents=True, exist_ok=True)
    ctx = VaultContext.for_path(vault_root, slug="cli-zot", name="CliZot", data_dir=tmp_path / "cli_data")
    monkeypatch.setattr(VaultContext, "active", classmethod(lambda cls, policy_mode="read_only": ctx))
    monkeypatch.setattr(sc, "log", lambda msg: None)

    # CLI dry-run by default
    rc1 = cmd_vault(["import-zotero", str(zdb), "--json"])
    assert rc1 == 0
    out1 = json.loads(capsys.readouterr().out)
    assert out1["dry_run"] is True
    assert out1["total_items"] == 2
    assert out1["imported_citations"] == 0

    # CLI execute with collection filter and --copy-pdfs
    rc2 = cmd_vault(["import-zotero", str(zdb), "--collection", "Quantum Physics", "--copy-pdfs", "--execute", "--json"])
    assert rc2 == 0
    out2 = json.loads(capsys.readouterr().out)
    assert out2["dry_run"] is False
    assert out2["total_items"] == 1
    assert out2["imported_citations"] == 1
    assert out2["attachments_copied"] == 2

    # MCP tool count matches 54 core tools (Zotero bridge added as action on kas_vault_browse)
    schemas = get_agent_tool_schemas()
    assert len(assemble_core_tools()) == 54
    assert len(schemas) >= 54
    browse_schema = next(s for s in schemas if s["name"] == "kas_vault_browse")
    assert "zotero_db_path" in browse_schema["inputSchema"]["properties"]

    # MCP kas_vault_browse action=import_zotero defaults to dry_run=True
    mcp_dry = execute_agent_tool("kas_vault_browse", {"action": "import_zotero", "zotero_db_path": str(zdb)})
    assert mcp_dry["ok"] is True
    assert mcp_dry["dry_run"] is True
    assert mcp_dry["total_items"] == 2

    mcp_exec = execute_agent_tool(
        "kas_vault_browse",
        {"action": "import_zotero", "zotero_db_path": str(zdb), "collection_filter": ["Machine Learning"], "dry_run": False},
    )
    assert mcp_exec["ok"] is True
    assert mcp_exec["dry_run"] is False
    assert mcp_exec["imported_citations"] == 1
