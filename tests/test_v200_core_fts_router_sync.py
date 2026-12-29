"""Kiểm thử KAS v2.0.0 — Giai đoạn 1: lược đồ SQLite v2, tìm kiếm toàn văn theo NỘI DUNG, `doc_uid` bền vững."""

from __future__ import annotations

import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from karius_academic_system import core as sc  # noqa: F401  (khởi tạo gói trước, tránh import vòng)
from karius_academic_system.core.context import VaultContext, cross_vault_search
from karius_academic_system.core.drive_api import GoogleDriveAPIClient
from karius_academic_system.ops import indexer
from karius_academic_system.store.sqlite_store import SCHEMA_VERSION, StorageDB, new_doc_uid, split_text_chunks


def _index(*files: tuple[str, str, str, int, str]) -> dict:
    """files: (item_id, name, mime, size, modifiedTime) — tất cả nằm trong thư mục `Kho/Tai lieu`."""
    return {
        "Kho": {"id": "root", "depth": 0, "items": []},
        "Kho/Tai lieu": {
            "id": "fold1",
            "depth": 1,
            "items": [{"id": i, "name": n, "mimeType": m, "size": s, "modifiedTime": t} for i, n, m, s, t in files],
        },
    }


class SchemaMigrationTests(unittest.TestCase):
    def test_v1_database_migrates_without_data_loss(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "kas.db"
            conn = sqlite3.connect(path)
            conn.executescript(
                """
                CREATE TABLE kv_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL);
                CREATE TABLE folders (path TEXT PRIMARY KEY, id TEXT NOT NULL, depth INTEGER NOT NULL DEFAULT 0,
                    parent_path TEXT NOT NULL DEFAULT '', name TEXT NOT NULL DEFAULT '', modified_time TEXT NOT NULL DEFAULT '');
                CREATE TABLE items (id TEXT PRIMARY KEY, parent_path TEXT NOT NULL, name TEXT NOT NULL,
                    name_ascii TEXT NOT NULL DEFAULT '', mime_type TEXT NOT NULL, size INTEGER NOT NULL DEFAULT 0,
                    modified_time TEXT NOT NULL DEFAULT '', extra_json TEXT NOT NULL DEFAULT '{}');
                INSERT INTO items(id, parent_path, name, name_ascii, mime_type, size) VALUES ('a','Kho','Cũ.pdf','cu.pdf','application/pdf',9);
                INSERT INTO folders(path, id) VALUES ('Kho','root');
                """
            )
            conn.commit()
            conn.close()
            with StorageDB(path) as db:
                self.assertEqual(db.schema_version(), SCHEMA_VERSION)
                self.assertTrue(db.has_index())
                row = db._conn.execute("SELECT name FROM items WHERE id = 'a'").fetchone()
                self.assertEqual(row["name"], "Cũ.pdf")
                names = {r[0] for r in db._conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view')")}
                self.assertTrue({"documents", "doc_chunks"} <= names)
            # Mở lại lần nữa vẫn idempotent
            with StorageDB(path) as db:
                self.assertEqual(db.schema_version(), SCHEMA_VERSION)

    def test_doc_uid_is_time_ordered_hex(self) -> None:
        a, b = new_doc_uid(), new_doc_uid()
        self.assertEqual(len(a), 32)
        int(a, 16)
        self.assertNotEqual(a, b)


class ChunkingTests(unittest.TestCase):
    def test_split_keeps_pages_and_headings(self) -> None:
        text = "CHƯƠNG 1\n\nXin chào thế giới.\f" + ("Đoạn dài. " * 400)
        chunks = split_text_chunks(text)
        self.assertGreaterEqual(len(chunks), 3)
        self.assertEqual(chunks[0][0], 1)
        self.assertEqual(chunks[0][1], "CHƯƠNG 1")
        self.assertTrue(all(c[0] in (1, 2) for c in chunks))
        self.assertTrue(all(len(c[2]) <= 2600 for c in chunks))

    def test_empty_text_has_no_chunks(self) -> None:
        self.assertEqual(split_text_chunks("   \n\n  "), [])


class ContentSearchTests(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.db = StorageDB(Path(self._td.name) / "kas.db")
        self.db.import_index_dict(
            _index(
                ("f1", "bai giang.pdf", "application/pdf", 100, "2026-01-01T00:00:00Z"),
                ("f2", "ghi chu.txt", "text/plain", 50, "2026-01-02T00:00:00Z"),
            )
        )

    def tearDown(self) -> None:
        self.db.close()
        self._td.cleanup()

    def test_search_content_accented_and_unaccented(self) -> None:
        self.db.upsert_doc_chunks("f1", "Giải thích về Quang hợp ở thực vật.\n\nChu trình Calvin diễn ra trong lục lạp.")
        self.db.upsert_doc_chunks("f2", "Danh sách mua sắm hôm nay.")
        for q in ("quang hợp", "quang hop", "LỤC LẠP", "calvin"):
            hits = self.db.search_content_fts(q)
            self.assertEqual([h["id"] for h in hits], ["f1"], q)
            self.assertEqual(hits[0]["match"], "content")
            self.assertTrue(hits[0]["snippet"])
        self.assertEqual(self.db.search_content_fts("khong co tu nay"), [])
        self.assertEqual(self.db.search_content_fts("mua sam", branch="Kho/Tai lieu")[0]["id"], "f2")
        self.assertEqual(self.db.search_content_fts("mua sam", branch="Kho/Khac"), [])

    def test_reupsert_replaces_chunks_keeps_doc_uid(self) -> None:
        r1 = self.db.upsert_doc_chunks("f1", "phiên bản một về nấm men")
        r2 = self.db.upsert_doc_chunks("f1", "phiên bản hai về vi khuẩn")
        self.assertEqual(r1["doc_uid"], r2["doc_uid"])
        self.assertEqual(self.db.search_content_fts("nam men"), [])
        self.assertEqual(self.db.search_content_fts("vi khuan")[0]["id"], "f1")
        self.assertEqual(self.db.content_stats(), {"documents": 1, "chunks": 1})

    def test_import_index_preserves_content_and_keywords(self) -> None:
        self.db.upsert_doc_chunks("f1", "nội dung bền vững qua nhiều lần quét")
        self.db.update_fts_keywords("f1", "tu khoa ocr")
        self.db.import_index_dict(
            _index(
                ("f1", "bai giang.pdf", "application/pdf", 100, "2026-01-01T00:00:00Z"),
                ("f2", "ghi chu.txt", "text/plain", 50, "2026-01-02T00:00:00Z"),
            )
        )
        self.assertEqual(self.db.search_content_fts("ben vung")[0]["id"], "f1")
        row = self.db._conn.execute("SELECT keywords FROM items_fts WHERE item_id = 'f1'").fetchone()
        self.assertEqual(row["keywords"], "tu khoa ocr")

    def test_rename_relinks_doc_uid_by_size_and_mtime(self) -> None:
        uid = self.db.upsert_doc_chunks("f1", "tài liệu sẽ đổi tên rồi vẫn tìm thấy")["doc_uid"]
        # Tệp được đổi tên → `id` đổi (kiểu LocalFS `loc:<đường dẫn>`) nhưng size + mtime giữ nguyên
        self.db.import_index_dict(
            _index(
                ("f1-renamed", "ten moi.pdf", "application/pdf", 100, "2026-01-01T00:00:00Z"),
                ("f2", "ghi chu.txt", "text/plain", 50, "2026-01-02T00:00:00Z"),
            )
        )
        hits = self.db.search_content_fts("doi ten")
        self.assertEqual([h["id"] for h in hits], ["f1-renamed"])
        self.assertEqual(self.db.get_doc_uid("f1-renamed"), uid)

    def test_deleted_file_drops_content(self) -> None:
        self.db.upsert_doc_chunks("f1", "nội dung sẽ biến mất")
        self.db.import_index_dict(_index(("f2", "ghi chu.txt", "text/plain", 50, "2026-01-02T00:00:00Z")))
        self.assertEqual(self.db.search_content_fts("bien mat"), [])
        self.assertEqual(self.db.content_stats(), {"documents": 0, "chunks": 0})

    def test_plain_table_fallback_without_fts5(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = StorageDB(Path(td) / "fb.db")
            try:
                db._conn.execute("DROP TABLE IF EXISTS chunks_fts")
                db.has_chunks_fts = False
                db.import_index_dict(_index(("f1", "a.txt", "text/plain", 10, "t")))
                db.upsert_doc_chunks("f1", "Văn bản thử nghiệm dự phòng")
                self.assertEqual(db.search_content_fts("du phong")[0]["id"], "f1")
            finally:
                db.close()


class VaultContextTests(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.tmp = Path(self._td.name)
        self._env = mock.patch.dict(
            os.environ,
            {"HOME": str(self.tmp / "home"), "KAS_CONFIG_DIR": str(self.tmp / "cfg")},
        )
        self._env.start()
        os.environ.pop("KAS_DATA_DIR", None)
        sc.reload_config()

    def tearDown(self) -> None:
        self._env.stop()
        sc.reload_config()
        self._td.cleanup()

    def _make_vault(self, name: str, text: str, fname: str) -> VaultContext:
        src = self.tmp / name
        src.mkdir()
        reg = sc.get_vault_registry()
        vc = reg.add_vault(str(src), name=name, activate=False)
        ctx = VaultContext.from_vault(vc)
        with ctx.open_db() as db:
            db.import_index_dict(
                {
                    name: {"id": "r", "depth": 0, "items": []},
                    f"{name}/Tai lieu": {
                        "id": "d",
                        "depth": 1,
                        "items": [{"id": f"{name}-1", "name": fname, "mimeType": "text/plain", "size": 5, "modifiedTime": "t"}],
                    },
                }
            )
            db.upsert_doc_chunks(f"{name}-1", text)
        return ctx

    def test_contexts_are_isolated_and_do_not_touch_globals(self) -> None:
        before = sc.VAULT_SLUG
        a = self._make_vault("KhoA", "Sinh học tế bào và ty thể", "sinh hoc.txt")
        b = self._make_vault("KhoB", "Lịch sử Việt Nam thế kỷ XX", "lich su.txt")
        self.assertEqual(sc.VAULT_SLUG, before)
        self.assertNotEqual(a.db_path, b.db_path)
        self.assertEqual({c.slug for c in VaultContext.all()}, {a.slug, b.slug})
        self.assertEqual(VaultContext.get(a.slug).db_path, a.db_path)
        self.assertIsNone(VaultContext.get("khong-ton-tai"))

    def test_cross_vault_search_merges_name_and_content(self) -> None:
        a = self._make_vault("KhoA", "Sinh học tế bào và ty thể", "sinh hoc.txt")
        b = self._make_vault("KhoB", "Lịch sử Việt Nam thế kỷ XX — sinh học dân số", "lich su.txt")
        res = cross_vault_search("sinh hoc")
        vaults = {h["vault"] for h in res["results"]}
        self.assertEqual(vaults, {a.slug, b.slug})
        self.assertEqual(res["results"][0]["match"], "name")  # khớp tên đứng trước
        only_b = cross_vault_search("sinh hoc", scope="content", slugs=[b.slug])
        self.assertEqual([h["vault"] for h in only_b["results"]], [b.slug])
        self.assertEqual(cross_vault_search("xyz khong co")["count"], 0)

    def test_cross_vault_skips_vaults_without_database(self) -> None:
        src = self.tmp / "ChuaQuet"
        src.mkdir()
        sc.get_vault_registry().add_vault(str(src), name="ChuaQuet", activate=False)
        res = cross_vault_search("bat ky")
        self.assertEqual(res["vaults_searched"], [])
        self.assertFalse(VaultContext.all()[0].has_db())


class ExplorerCountsTests(unittest.TestCase):
    def test_child_counts_batched_group_by(self) -> None:
        from karius_academic_system.ops.explorer import _child_counts

        with tempfile.TemporaryDirectory() as td:
            db = StorageDB(Path(td) / "kas.db")
            try:
                index = {"Kho": {"id": "r", "depth": 0, "items": []}}
                for i in range(30):
                    index[f"Kho/F{i}"] = {
                        "id": f"f{i}",
                        "depth": 1,
                        "items": [
                            {"id": f"f{i}-{j}", "name": f"t{j}.txt", "mimeType": "text/plain", "size": 1, "modifiedTime": "t"}
                            for j in range(i % 4)
                        ],
                    }
                    index[f"Kho/F{i}/Sub"] = {"id": f"s{i}", "depth": 2, "items": []}
                db.import_index_dict(index)
                paths = [f"Kho/F{i}" for i in range(30)] + ["Kho/khong-co"]
                before = []
                db._conn.set_trace_callback(before.append)
                counts = _child_counts(db, paths)
                db._conn.set_trace_callback(None)
                self.assertLessEqual(len([q for q in before if q.startswith("SELECT")]), 2)
                self.assertEqual(counts["Kho/F7"], (1, 3))
                self.assertEqual(counts["Kho/F8"], (1, 0))
                self.assertEqual(counts["Kho/khong-co"], (0, 0))
            finally:
                db.close()


class _FakeChanges:
    """Giả lập `service.changes()` của Google Drive API v3 (phân trang + newStartPageToken)."""

    def __init__(self) -> None:
        self.calls: list[dict] = []

    def getStartPageToken(self, **kw):  # noqa: N802
        return mock.Mock(execute=lambda: {"startPageToken": "100"})

    def list(self, **kw):
        self.calls.append(kw)
        if kw["pageToken"] == "100":
            return mock.Mock(
                execute=lambda: {
                    "nextPageToken": "101",
                    "changes": [{"fileId": "f1", "removed": False, "file": {"id": "f1", "name": "a.pdf", "modifiedTime": "2026-02-01T00:00:00Z"}}],
                }
            )
        return mock.Mock(
            execute=lambda: {
                "newStartPageToken": "150",
                "changes": [
                    {"fileId": "f2", "removed": True},
                    {"fileId": "f3", "removed": False, "file": {"id": "f3", "name": "tr.pdf", "trashed": True}},
                ],
            }
        )


class DriveChangesTests(unittest.TestCase):
    def test_client_paginates_changes_and_returns_new_token(self) -> None:
        fake = _FakeChanges()
        svc = mock.Mock()
        svc.changes.return_value = fake
        client = GoogleDriveAPIClient(service_factory=lambda: svc)
        self.assertEqual(client.get_start_page_token(), "100")
        changes, nxt = client.list_changes("100")
        self.assertEqual(nxt, "150")
        self.assertEqual([c["id"] for c in changes], ["f1", "f2", "f3"])
        self.assertEqual([c["removed"] for c in changes], [False, True, True])
        self.assertEqual([c["pageToken"] for c in fake.calls], ["100", "101"])

    def test_incremental_crawl_uses_changes_api_and_falls_back(self) -> None:
        class Drive:
            backend_name = "fake"

            def __init__(self, fail: bool = False) -> None:
                self.fail = fail
                self.searched = False
                self.listed: list[str] = []

            def get_start_page_token(self) -> str:
                return "tok-new"

            def list_changes(self, token: str):
                self.listed.append(token)
                if self.fail:
                    raise sc.DriveError("token hết hạn")
                return [], "tok-2"

            def search(self, **kw):
                self.searched = True
                return []

        old_index = {"Kho": {"id": "root", "depth": 0, "items": [{"id": "x", "name": "x.txt", "mimeType": "text/plain", "modifiedTime": "2026-01-01T00:00:00Z"}]}}
        meta = {"drive_change_token": "tok-1", "scanned_iso": "2026-01-02T00:00:00Z"}
        with mock.patch.object(sc, "ROOT_NAME", "Kho"), mock.patch.object(sc, "ROOT_ID", "root"):
            d = Drive()
            st: dict = {}
            idx, errs, n, full = indexer.incremental_crawl(d, old_index, meta, state=st)
            self.assertEqual((d.listed, d.searched, st["change_token"], full, n), (["tok-1"], False, "tok-2", False, 0))
            d2 = Drive(fail=True)
            st2: dict = {}
            indexer.incremental_crawl(d2, old_index, meta, state=st2)
            self.assertTrue(d2.searched)  # dự phòng theo thời gian
            self.assertEqual(st2["change_token"], "tok-new")


if __name__ == "__main__":
    unittest.main()
