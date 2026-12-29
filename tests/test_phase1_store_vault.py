"""Comprehensive Phase 1 unit tests for KAS v1.0.0 Genesis Storage, SQLite v1, Drive Split & VaultContext."""

from __future__ import annotations

import ast
import dataclasses
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from karius_academic_system.core import drive_api
from karius_academic_system.core.config import FOLDER_MIME
from karius_academic_system.core.context import VaultContext
from karius_academic_system.core.drive import DriveMutationsMixin, DriveSyncDeltaMixin, GoogleDriveAPIClient
from karius_academic_system.core.drive_base import DriveProtocol
from karius_academic_system.core.vaults import (
    CANONICAL_VAULT_FOLDERS,
    VaultRegistry,
    bootstrap_vault_structure,
)
from karius_academic_system.store import (
    SCHEMA_VERSION,
    StorageDB,
    auto_upgrade_legacy_db,
    build_formula_fts_tokens,
    save_index,
)
from karius_academic_system.store.academic_store import AcademicStore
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

REPO_ROOT = Path(__file__).resolve().parents[1]


class TestPhase1SchemaV1AndAutoUpgrade(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="kas_p1_schema_")
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_fresh_genesis_db_has_5_btree_indexes_and_new_columns(self) -> None:
        db_file = self.root / "genesis.db"
        with StorageDB(db_file) as db:
            self.assertEqual(db.schema_version(), SCHEMA_VERSION)
            indexes = {
                r[0]
                for r in db._conn.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()
            }
            expected_5 = {
                "idx_doc_chunks_doc_uid",
                "idx_doc_chunks_embed_model",
                "idx_items_parent_name",
                "idx_items_size_mtime",
                "idx_documents_facets",
            }
            self.assertTrue(expected_5.issubset(indexes), f"Missing B-tree indexes: {expected_5 - indexes}")

            doc_cols = {r[1] for r in db._conn.execute("PRAGMA table_info(documents)").fetchall()}
            chunk_cols = {r[1] for r in db._conn.execute("PRAGMA table_info(doc_chunks)").fetchall()}
            self.assertTrue({"language", "formula_count"}.issubset(doc_cols))
            self.assertIn("formula_tokens", chunk_cols)
            self.assertEqual(db._conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_auto_upgrade_legacy_v9_db_creates_backup_and_adds_genesis_columns_and_indexes(self) -> None:
        db_file = self.root / "legacy_v9.db"
        bak_file = self.root / "legacy_v9.db.v9.bak"
        conn = sqlite3.connect(str(db_file))
        try:
            for ddl in (
                _SCHEMA_SQL, _FTS5_SCHEMA_SQL, _SCHEMA_V2_SQL, _SCHEMA_V3_SQL,
                _SCHEMA_V4_SQL, _SCHEMA_V5_SQL, _SCHEMA_V6_SQL, _SCHEMA_V7_SQL,
                _SCHEMA_V8_SQL, _SCHEMA_V9_SQL, _CHUNKS_FTS5_SQL, _NOTES_FTS5_SQL,
            ):
                conn.executescript(ddl)
            conn.execute("INSERT INTO folders(path, id, depth, name) VALUES ('Vault', 'r0', 0, 'Vault')")
            conn.execute(
                "INSERT INTO items(id, parent_path, name, name_ascii, mime_type, size, modified_time) "
                "VALUES ('f_old', 'Vault', 'OldPhysics.pdf', 'oldphysics.pdf', 'application/pdf', 2048, '2026-01-01T00:00:00Z')"
            )
            conn.execute(
                "INSERT INTO documents(doc_uid, item_id, size, modified_time, sha256, content_status, chunk_count) "
                "VALUES ('uid_old', 'f_old', 2048, '2026-01-01T00:00:00Z', 'sha', 'ok', 1)"
            )
            conn.execute(
                "INSERT INTO doc_chunks(item_id, doc_uid, chunk_index, text_content, text_ascii) "
                "VALUES ('f_old', 'uid_old', 0, 'Legacy body', 'legacy body')"
            )
            conn.execute("PRAGMA user_version = 9")
            conn.commit()
        finally:
            conn.close()

        conn2 = sqlite3.connect(str(db_file))
        try:
            has_fts5, has_chunks_fts, has_notes_fts = auto_upgrade_legacy_db(conn2, db_file=db_file)
            self.assertTrue(has_fts5 and has_chunks_fts and has_notes_fts)
            self.assertTrue(bak_file.is_file())
            self.assertEqual(int(conn2.execute("PRAGMA user_version").fetchone()[0]), 10)
            self.assertEqual(conn2.execute("PRAGMA integrity_check").fetchone()[0], "ok")

            doc_cols = {r[1] for r in conn2.execute("PRAGMA table_info(documents)").fetchall()}
            chunk_cols = {r[1] for r in conn2.execute("PRAGMA table_info(doc_chunks)").fetchall()}
            self.assertTrue({"language", "formula_count"}.issubset(doc_cols))
            self.assertIn("formula_tokens", chunk_cols)

            indexes = {r[0] for r in conn2.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()}
            self.assertTrue(
                {
                    "idx_doc_chunks_doc_uid",
                    "idx_doc_chunks_embed_model",
                    "idx_items_parent_name",
                    "idx_items_size_mtime",
                    "idx_documents_facets",
                }.issubset(indexes)
            )
            preserved = conn2.execute("SELECT text_content FROM doc_chunks WHERE item_id = 'f_old'").fetchone()
            self.assertEqual(preserved[0], "Legacy body")
        finally:
            conn2.close()


class TestPhase1DeltaSyncFacetedSearchAndMaintain(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="kas_p1_ops_")
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_o1_upsert_and_delete_item_delta_and_sql_stats_summary(self) -> None:
        with StorageDB(self.root / "delta.db") as db:
            db.import_index_dict(
                {
                    "Root": {"id": "r0", "depth": 0, "items": [{"id": "d1", "name": "Math", "mimeType": FOLDER_MIME}]},
                    "Root/Math": {"id": "d1", "depth": 1, "items": []},
                }
            )
            up = db.upsert_item_delta(
                {
                    "id": "f_delta_1",
                    "name": "Calculus_Notes.pdf",
                    "mimeType": "application/pdf",
                    "size": 4096,
                    "modifiedTime": "2026-12-20T00:00:00Z",
                },
                "Root/Math",
            )
            self.assertTrue(up["ok"])
            self.assertEqual(len(db.search_fts("calculus")), 1)

            st = db.stats_summary()
            self.assertEqual(st["total_files"], 1)
            self.assertEqual(st["total_bytes"], 4096)
            self.assertEqual(st["branches"]["Math"]["files"], 1)

            # Upsert subfolder + nested item, then delete folder delta
            db.upsert_item_delta({"id": "d_sub", "name": "Sub", "mimeType": FOLDER_MIME}, "Root/Math")
            db.upsert_item_delta(
                {"id": "f_sub_1", "name": "SubNote.md", "mimeType": "text/markdown", "size": 100},
                "Root/Math/Sub",
            )
            db.upsert_doc_chunks("f_sub_1", "Nested formula $\\frac{a}{b} = c$")

            del_res = db.delete_item_delta("Root/Math/Sub")
            self.assertTrue(del_res["ok"])
            self.assertGreaterEqual(del_res["deleted_items"], 1)
            self.assertGreaterEqual(del_res["deleted_folders"], 1)
            self.assertEqual(db.search_fts("subnote"), [])
            self.assertEqual(db.content_stats()["documents"], 0)

            # Delete single item by id
            del_f = db.delete_item_delta("f_delta_1")
            self.assertEqual(del_f["deleted_items"], 1)
            self.assertEqual(db.stats_summary()["total_files"], 0)

    def test_pure_sql_faceted_search_exceeds_1000_row_cap_and_filters_all_facets(self) -> None:
        with StorageDB(self.root / "facets.db") as db:
            # Insert 1,150 items (> 1,000 truncation threshold)
            items = [
                {
                    "id": f"item_{i:04d}",
                    "name": f"Doc_{i:04d}.pdf" if i % 2 == 0 else f"Note_{i:04d}.md",
                    "mimeType": "application/pdf" if i % 2 == 0 else "text/markdown",
                    "size": 1000 + i * 10,
                    "modifiedTime": f"2026-12-{(i % 28) + 1:02d}T10:00:00Z",
                }
                for i in range(1150)
            ]
            db.import_index_dict(
                {
                    "Vault": {"id": "r0", "depth": 0, "items": []},
                    "Vault/Physics": {"id": "d1", "depth": 1, "items": items},
                }
            )

            # Verify ZERO 1,000-row cap!
            res_all = db.faceted_search(limit=50, offset=1100, sort_by="name", sort_dir="asc")
            self.assertTrue(res_all["ok"])
            self.assertEqual(res_all["total"], 1150)
            self.assertEqual(res_all["shown"], 50)

            # Enrich target item_0042 across all facets
            astore = AcademicStore(db)
            target_id = "item_0042"
            uid = astore.resolve_doc_uid(target_id)
            db.upsert_doc_chunks(
                target_id,
                "Quantum mechanics wave equation $$\\int_0^\\infty \\psi(x) dx = 1$$ and H2O.",
                language="vi",
            )
            astore.set_starred(target_id, True)
            astore.update_reading_state(target_id, status="reading", progress=60.0)
            astore.set_document_tags(target_id, ["physics/quantum"])
            db.set_document_tags(target_id, ["verified_v10"], source="auto")
            col = astore.upsert_collection("Exam Prep", doc_uids=[target_id])
            astore.upsert_citation(target_id, {"title": "QM", "authors": ["Richard Feynman"], "year": 1965, "cite_key": "feyn65"})
            db.upsert_annotation(uid, item_id=target_id, locator="page:1", note_md="Key derivation")

            # Add an excluded tag to another item to confirm exclude_tags
            db.set_document_tags("item_0044", ["physics/quantum", "draft_exclude"])

            filtered = db.faceted_search(
                query="quantum",
                folder_prefix="Vault/Physics",
                ext=".pdf",
                ext_category="document",
                mime_type="application/pdf",
                tags=["physics", "verified_v10"],
                exclude_tags=["draft_exclude"],
                lang="vi",
                collection_id=col["col_id"],
                author="Feynman",
                year=1965,
                reading_status="reading",
                is_starred=True,
                has_notes=True,
                has_formulas=True,
                indexed_status="indexed",
                min_size=1000,
                max_size=5000,
            )
            self.assertEqual(filtered["total"], 1)
            self.assertEqual(filtered["items"][0]["item_id"], target_id)
            self.assertIn("verified_v10", filtered["items"][0]["tags"])
            self.assertIn("physics/quantum", filtered["items"][0]["tags"])

            # Formula FTS search directly via `formula_tokens`
            toks = build_formula_fts_tokens(r"$\frac{\partial \psi}{\partial t} = \hat{H}\psi$ and CO2")
            self.assertIn("partial", toks)
            self.assertIn("co2", toks)
            formula_hits = db.search_content_fts("h2o")
            self.assertEqual([h["id"] for h in formula_hits], [target_id])

    def test_unified_v4_and_v10_tags_in_bases_view_and_batched_tags(self) -> None:
        with StorageDB(self.root / "tags.db") as db:
            db.import_index_dict(
                {
                    "Vault": {
                        "id": "r0",
                        "depth": 0,
                        "items": [
                            {"id": "f1", "name": "Paper1.pdf", "mimeType": "application/pdf", "size": 500},
                            {"id": "f2", "name": "Paper2.pdf", "mimeType": "application/pdf", "size": 600},
                        ],
                    }
                }
            )
            astore = AcademicStore(db)
            astore.set_document_tags("f1", ["academic/v4-tag"])
            db.set_document_tags("f1", ["classifier/v10-tag"], source="auto")
            db.set_document_tags("f2", ["classifier/v10-only"], source="auto")

            bv_v10 = astore.bases_view(tag="classifier/v10-only")
            self.assertEqual(bv_v10["count"], 1)
            self.assertEqual(bv_v10["items"][0]["item_id"], "f2")
            self.assertIn("classifier/v10-only", bv_v10["items"][0]["tags"])

            bv_all = astore.bases_view(tag="academic")
            self.assertEqual(bv_all["count"], 1)
            self.assertEqual(set(bv_all["items"][0]["tags"]), {"academic/v4-tag", "classifier/v10-tag"})

            batched = db.get_tags_for_files(["f1", "f2"])
            self.assertEqual(set(batched["f1"]), {"academic/v4-tag", "classifier/v10-tag"})
            self.assertEqual(batched["f2"], ["classifier/v10-only"])

    def test_maintain_db_cleans_orphans_across_all_auxiliary_tables(self) -> None:
        with StorageDB(self.root / "maint.db") as db:
            with db._lock:
                # Insert intentional orphans
                db._conn.execute("INSERT INTO chunk_vectors_v2(chunk_id, space_id, dim, vector) VALUES (9999, 'sp1', 2, X'0000000000000000')")
                db._conn.execute("INSERT INTO citations(doc_uid, cite_key, title) VALUES ('ghost_uid', 'g26', 'Ghost')")
                db._conn.execute("INSERT INTO annotations(ann_id, doc_uid, item_id, note_md) VALUES ('a_ghost', 'ghost_uid', 'ghost_item', 'orphan')")
                db._conn.execute("INSERT INTO collections(col_id, name) VALUES ('c1', 'Col')")
                db._conn.execute("INSERT INTO collection_items(col_id, doc_uid) VALUES ('c1', 'ghost_uid')")
                db._conn.execute("INSERT INTO media_segments(file_id, segment_idx, start_sec, end_sec) VALUES ('ghost_vid', 0, 0.0, 10.0)")
                db._conn.execute("INSERT INTO knowledge_links(source_kind, source_id, target_kind, target_id) VALUES ('note', 'ghost_note', 'doc', 'ghost_uid')")
                db._conn.execute("INSERT INTO document_tags(doc_uid, tag_id, file_id, tag, source) VALUES ('', NULL, 'ghost_item', 'orphan_tag', 'auto')")
                db._conn.commit()

            report = db.maintain_db(vacuum=True)
            self.assertTrue(report["ok"])
            self.assertTrue(report["vacuumed"])
            self.assertGreaterEqual(report["total_removed"], 7)
            for tbl in ("chunk_vectors_v2", "citations", "annotations", "collection_items", "media_segments", "knowledge_links", "document_tags"):
                self.assertEqual(report["removed"][tbl], 1, f"Expected 1 orphan cleaned from {tbl}")

    def test_save_index_logs_and_raises_sqlite_error(self) -> None:
        idx_file = self.root / "storage_index.json"
        with (
            mock.patch("karius_academic_system.store.fts.index_path", return_value=idx_file),
            mock.patch("karius_academic_system.store.fts.db_path", return_value=self.root / "bad.db"),
            mock.patch("karius_academic_system.store.sqlite_store.StorageDB.import_index_dict", side_effect=sqlite3.OperationalError("disk full")),
            self.assertRaises(sqlite3.OperationalError),
        ):
            save_index({"Root": {"id": "r0", "depth": 0, "items": []}}, sync_sqlite=True)


class TestPhase1VaultBootstrapContextAndDriveSplit(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="kas_p1_vault_")
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_bootstrap_vault_structure_and_strict_registry_validation(self) -> None:
        vault_dir = self.root / "AcademicVault"
        res = bootstrap_vault_structure(vault_dir)
        self.assertTrue(res["ok"])
        self.assertEqual(res["total_folders"], len(CANONICAL_VAULT_FOLDERS))
        for rel in (
            "[00] TỔNG QUAN/[01] DANH SÁCH",
            "[00] TỔNG QUAN/[02] NHẬT KÍ",
            "[00] TỔNG QUAN/[03] QUẢN LÝ",
            "[01] HỌC THUẬT",
            "[02] NGHIÊN CỨU",
            "[03] CÔNG VIỆC",
            "[04] DỰ ÁN",
            "[05] SƯU TẦM",
            "[06] LƯU TRỮ",
            "[07] KIỂM TRA/[01] TRÙNG LẶP",
            "[07] KIỂM TRA/[02] TỆP HỎNG",
            "[07] KIỂM TRA/[03] NGOÀI PHẠM VI",
            "[07] KIỂM TRA/[04] CHỜ PHÂN LOẠI",
        ):
            self.assertTrue((vault_dir / rel).is_dir(), f"Missing canonical folder: {rel}")

        reg = VaultRegistry(self.root / "vaults.toml")
        missing = self.root / "DoesNotExist"
        with self.assertRaises(ValueError):
            reg.add_vault(str(missing), slug="missing-v", validate_exists=True, create_if_missing=False)

        vc, binfo = reg.bootstrap_vault(self.root / "BootVault", slug="boot-vault", name="Boot Vault")
        self.assertEqual(vc.slug, "boot-vault")
        self.assertEqual(vc.effective_mode(), "academic_v7")
        self.assertTrue(binfo["ok"])

        # Duplicate slug rejected when allow_overwrite=False
        with self.assertRaises(ValueError):
            reg.add_vault(str(vault_dir), slug="boot-vault", allow_overwrite=False)

    def test_vault_context_immutability_for_path_ensure_db_and_dag_compliance(self) -> None:
        vdir = self.root / "CtxVault"
        bootstrap_vault_structure(vdir)
        ctx = VaultContext.for_path(vdir, data_dir=self.root / "ctx_data", policy_mode="read_only")
        self.assertEqual(ctx.policy_mode, "read_only")
        self.assertEqual(ctx.layout, "academic_v7")
        self.assertFalse(ctx.has_db())

        with self.assertRaises(dataclasses.FrozenInstanceError):
            ctx.policy_mode = "full_write"  # type: ignore[misc]

        with ctx.ensure_db() as db:
            self.assertEqual(db.schema_version(), SCHEMA_VERSION)
        self.assertTrue(ctx.has_db())
        self.assertEqual(ctx.to_dict()["layout"], "academic_v7")

        # Strict 7-Layer DAG check: core/context.py must NOT import store/ at module top-level
        tree = ast.parse((REPO_ROOT / "src" / "karius_academic_system" / "core" / "context.py").read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.ImportFrom) and node.module:
                self.assertFalse(node.module.startswith("karius_academic_system.store"), f"Top-level DAG violation: {node.module}")

    def test_drive_api_backward_compatibility_and_split_package(self) -> None:
        self.assertIs(drive_api.GoogleDriveAPIClient, GoogleDriveAPIClient)
        self.assertTrue(issubclass(GoogleDriveAPIClient, DriveMutationsMixin))
        self.assertTrue(issubclass(GoogleDriveAPIClient, DriveSyncDeltaMixin))

        ver, chal = drive_api.build_pkce_pair()
        self.assertGreaterEqual(len(ver), 40)
        self.assertTrue(chal)

        cred_file = self.root / "creds.json"
        cred_file.write_text(json.dumps({"installed": {"client_id": "cid", "client_secret": "sec"}}), encoding="utf-8")
        cinfo = drive_api.inspect_oauth_credentials(cred_file)
        self.assertEqual(cinfo["client_kind"], "desktop")

        # Verify protocol, trash/delete, and sync_delta
        calls: list[tuple[str, dict]] = []

        class _FakeChanges:
            def getStartPageToken(self, **kw):  # noqa: N802
                return mock.Mock(execute=lambda: {"startPageToken": "50"})

            def list(self, **kw):
                return mock.Mock(
                    execute=lambda: {
                        "newStartPageToken": "55",
                        "changes": [
                            {"fileId": "f1", "removed": False, "file": {"id": "f1", "name": "New.pdf"}},
                            {"fileId": "f2", "removed": True},
                        ],
                    }
                )

        class _FakeFiles:
            def update(self, **kw):
                calls.append(("update", kw))
                return mock.Mock(execute=lambda: {"id": kw["fileId"], "trashed": True})

            def delete(self, **kw):
                calls.append(("delete", kw))
                return mock.Mock(execute=dict)

        svc = mock.Mock()
        svc.changes.return_value = _FakeChanges()
        svc.files.return_value = _FakeFiles()
        client = drive_api.GoogleDriveAPIClient(service_factory=lambda: svc)
        self.assertIsInstance(client, DriveProtocol)

        init_sync = client.sync_delta()
        self.assertTrue(init_sync["initialized"])
        self.assertEqual(init_sync["page_token"], "50")

        delta = client.sync_delta("50")
        self.assertEqual(delta["page_token"], "55")
        self.assertEqual([x["id"] for x in delta["upserted"]], ["f1"])
        self.assertEqual([x["id"] for x in delta["removed"]], ["f2"])

        client.delete("f1")  # default safe trash
        self.assertEqual(calls[-1][0], "update")
        self.assertTrue(calls[-1][1]["body"]["trashed"])

        client.delete("f1", permanent=True)
        self.assertEqual(calls[-1][0], "delete")


if __name__ == "__main__":
    unittest.main()
