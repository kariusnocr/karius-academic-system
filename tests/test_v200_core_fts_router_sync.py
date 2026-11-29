"""Kiểm thử KAS v2.0.0 — Giai đoạn 1: lược đồ SQLite v2, tìm kiếm toàn văn theo NỘI DUNG, `doc_uid` bền vững."""

from __future__ import annotations

import io
import json
import os
import socket
import sqlite3
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from karius_academic_system import core as sc  # noqa: F401  (khởi tạo gói trước, tránh import vòng)
from karius_academic_system.core.context import VaultContext, cross_vault_search
from karius_academic_system.core.drive_api import GoogleDriveAPIClient
from karius_academic_system.core.job_queue import EventBus, JobQueue, reset_job_queue
from karius_academic_system.core.local_fs import LocalFSBackend
from karius_academic_system.ops import fswatch, indexer
from karius_academic_system.store.sqlite_store import SCHEMA_VERSION, StorageDB, new_doc_uid, split_text_chunks
from karius_academic_system.web import routes_v2
from karius_academic_system.web.app import start_embedded_server
from karius_academic_system.web.streaming import UploadError, receive_multipart, safe_upload_name, sse_stream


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


class JobQueueTests(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.q = JobQueue(Path(self._td.name) / "jobs.db", max_workers=2)

    def tearDown(self) -> None:
        self.q.shutdown()
        self._td.cleanup()

    def test_progress_log_result_and_events(self) -> None:
        def work(ctx):
            ctx.log("bắt đầu")
            ctx.progress(50, "một nửa")
            return {"x": 1}

        job = self.q.submit("demo", work, title="Demo")
        done = self.q.wait(job["job_id"])
        self.assertEqual(done["status"], "done")
        self.assertEqual(done["progress"], 100.0)
        self.assertEqual(done["result"], {"x": 1})
        self.assertIn("bắt đầu", done["log"])
        events = self.q.bus.wait_for(0, timeout=0.1)
        self.assertTrue(events and all(e["event"] == "job" for e in events))
        self.assertEqual(events[-1]["data"]["status"], "done")
        # Đã kết thúc → có trong danh sách (không kèm log)
        self.assertEqual(self.q.list()[0]["job_id"], job["job_id"])
        self.assertNotIn("log", self.q.list()[0])

    def test_cancel_running_job(self) -> None:
        started = threading.Event()

        def work(ctx):
            started.set()
            for _ in range(500):
                ctx.check_cancel()
                time.sleep(0.01)
            return "không bao giờ tới đây"

        job = self.q.submit("slow", work)
        self.assertTrue(started.wait(2))
        self.q.cancel(job["job_id"])
        self.assertEqual(self.q.wait(job["job_id"])["status"], "cancelled")

    def test_error_is_captured(self) -> None:
        def boom(ctx):
            raise ValueError("hỏng")

        job = self.q.submit("boom", boom)
        done = self.q.wait(job["job_id"])
        self.assertEqual(done["status"], "error")
        self.assertIn("hỏng", done["message"])

    def test_unfinished_jobs_become_interrupted_after_restart(self) -> None:
        self.q._conn.execute(
            "INSERT INTO jobs(job_id, kind, title, status, created_at, updated_at) VALUES ('old','x','x','running',1,1)"
        )
        self.q._conn.commit()
        path = self.q.db_path
        self.q.shutdown()
        q2 = JobQueue(path)
        try:
            self.assertEqual(q2.get("old")["status"], "interrupted")
        finally:
            q2.shutdown()
        self.q = JobQueue(path)  # để tearDown đóng hợp lệ


class SSETests(unittest.TestCase):
    def test_bus_replay_and_heartbeat(self) -> None:
        bus = EventBus()
        bus.publish("job", {"n": 1})
        bus.publish("job", {"n": 2})
        gen = sse_stream(bus, last_event_id=1, heartbeat=0.05, max_idle_beats=1)
        out = b"".join(gen)
        self.assertIn(b"retry: 3000", out)
        self.assertIn(b'id: 2\nevent: job\ndata: {"n": 2}', out)
        self.assertNotIn(b'"n": 1', out)
        self.assertIn(b": ping", out)


def _multipart(parts: list[tuple[str, str | None, bytes]], boundary: str = "kasBOUNDARY123") -> tuple[bytes, str]:
    out = io.BytesIO()
    for name, filename, data in parts:
        out.write(f"--{boundary}\r\n".encode())
        disp = f'Content-Disposition: form-data; name="{name}"'
        if filename is not None:
            disp += f'; filename="{filename}"'
        out.write(disp.encode("utf-8") + b"\r\n")
        if filename is not None:
            out.write(b"Content-Type: application/octet-stream\r\n")
        out.write(b"\r\n" + data + b"\r\n")
    out.write(f"--{boundary}--\r\n".encode())
    return out.getvalue(), f"multipart/form-data; boundary={boundary}"


class MultipartTests(unittest.TestCase):
    def test_streams_files_and_fields_with_tiny_reads(self) -> None:
        payload = os.urandom(300_000) + b"\r\n--kasBOUNDARY12X" + os.urandom(50_000)  # chứa tiền tố giống boundary nhưng không trùng khớp hoàn toàn
        body, ctype = _multipart([("note", None, "ghi chú ✓".encode()), ("file", "Bài giảng.pdf", payload)])
        with tempfile.TemporaryDirectory() as td:
            stream = io.BytesIO(body)

            def slow_read(n: int) -> bytes:
                return stream.read(min(n, 777))

            res = receive_multipart(slow_read, ctype, len(body), Path(td))
            self.assertEqual(res["fields"], {"note": "ghi chú ✓"})
            f = res["files"][0]
            self.assertEqual(f["size"], len(payload))
            self.assertEqual(Path(f["path"]).read_bytes(), payload)
            self.assertEqual(f["filename"], "Bài giảng.pdf")
            # Tải lại cùng tên → không ghi đè
            stream.seek(0)
            res2 = receive_multipart(stream.read, ctype, len(body), Path(td))
            self.assertNotEqual(res2["files"][0]["saved_as"], f["saved_as"])

    def test_rejects_traversal_oversize_and_garbage(self) -> None:
        self.assertEqual(safe_upload_name("../../etc/passwd"), "passwd")
        self.assertEqual(safe_upload_name("a:b*c?.txt"), "a_b_c_.txt")
        self.assertTrue(safe_upload_name("CON.txt").startswith("_"))
        with tempfile.TemporaryDirectory() as td:
            body, ctype = _multipart([("file", "..\\..\\evil.sh", b"x")])
            res = receive_multipart(io.BytesIO(body).read, ctype, len(body), Path(td))
            self.assertEqual(res["files"][0]["saved_as"], "evil.sh")
            self.assertEqual(Path(res["files"][0]["path"]).parent, Path(td))
            with self.assertRaises(UploadError) as cm:
                receive_multipart(io.BytesIO(body).read, ctype, len(body), Path(td), max_bytes=10)
            self.assertEqual(cm.exception.status, 413)
            with self.assertRaises(UploadError) as cm2:
                receive_multipart(io.BytesIO(b"junk").read, "application/json", 4, Path(td))
            self.assertEqual(cm2.exception.status, 415)
            truncated = body[: len(body) // 2]
            with self.assertRaises(UploadError):
                receive_multipart(io.BytesIO(truncated).read, ctype, len(truncated), Path(td))
            self.assertEqual(sorted(p.name for p in Path(td).iterdir()), ["evil.sh"])  # không để lại tệp dở


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _call(url: str, method: str = "GET", body: bytes | None = None, headers: dict | None = None) -> tuple[int, dict]:
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8") or "{}")


class EngineParityTests(unittest.TestCase):
    """Cùng một bộ kiểm thử HTTP chạy trên CẢ HAI engine (stdlib-http & FastAPI+uvicorn)."""

    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        root = Path(self._td.name)
        self._env = mock.patch.dict(os.environ, {"KAS_CONFIG_DIR": str(root / "cfg"), "KAS_DATA_DIR": str(root / "data")})
        self._env.start()
        sc.reload_config()
        reset_job_queue()

    def tearDown(self) -> None:
        reset_job_queue()
        self._env.stop()
        sc.reload_config()
        self._td.cleanup()

    def _engines(self):
        for prefer_stdlib in (True, False):
            port = _free_port()
            _, stop, engine = start_embedded_server(host="127.0.0.1", port=port, prefer_stdlib=prefer_stdlib)
            yield engine, f"http://127.0.0.1:{port}", stop

    def test_v2_routes_identical_on_both_engines(self) -> None:
        seen = []
        for engine, base, stop in self._engines():
            try:
                st, data = _call(base + "/api/routes")
                self.assertEqual(st, 200, engine)
                table = [(r["method"], r["path"]) for r in data["routes"]]
                self.assertIn(("GET", "/api/events"), table)
                seen.append((engine, table))
                self.assertEqual(_call(base + "/api/jobs/khong-co")[0], 404, engine)
                st, data = _call(base + "/api/jobs/run", "POST", b'{"kind":"khong-co"}', {"Content-Type": "application/json"})
                self.assertEqual(st, 422, engine)
                st, data = _call(base + "/api/search?q=abc&scope=content")
                self.assertEqual((st, data["scope"], data["count"]), (200, "content", 0), engine)
            finally:
                stop()
        self.assertEqual(len(seen), 2)
        self.assertEqual(seen[0][1], seen[1][1])
        self.assertEqual({r.template for r in routes_v2.ROUTES}, {p for _, p in seen[0][1]})

    def test_job_lifecycle_over_http_on_both_engines(self) -> None:
        gate = threading.Event()

        def slow(ctx, params):
            ctx.progress(10, "bắt đầu")
            while not gate.is_set():
                ctx.check_cancel()
                time.sleep(0.01)
            return {"ok": True}

        routes_v2.register_job_kind("test-slow", "Tác vụ chậm", slow)
        try:
            for engine, base, stop in self._engines():
                try:
                    gate.clear()
                    hdr = {"Content-Type": "application/json"}
                    st, job = _call(base + "/api/jobs/run", "POST", b'{"kind":"test-slow"}', hdr)
                    self.assertEqual(st, 202, engine)
                    jid = job["job_id"]
                    st, cancelled = _call(base + f"/api/jobs/{jid}/cancel", "POST", b"{}", hdr)
                    self.assertEqual(st, 200, engine)
                    for _ in range(100):
                        st, cur = _call(base + f"/api/jobs/{jid}")
                        if cur["finished"]:
                            break
                        time.sleep(0.05)
                    self.assertEqual(cur["status"], "cancelled", engine)
                    st, lst = _call(base + "/api/jobs")
                    self.assertEqual(st, 200)
                    self.assertIn(jid, [j["job_id"] for j in lst["jobs"]])
                    # Chạy tới hoàn tất
                    gate.set()
                    st, job2 = _call(base + "/api/jobs/run", "POST", b'{"kind":"test-slow"}', hdr)
                    for _ in range(100):
                        st, cur = _call(base + f"/api/jobs/{job2['job_id']}")
                        if cur["finished"]:
                            break
                        time.sleep(0.05)
                    self.assertEqual((cur["status"], cur["result"]), ("done", {"ok": True}), engine)
                finally:
                    stop()
        finally:
            routes_v2.JOB_KINDS.pop("test-slow", None)

    def test_multipart_upload_on_both_engines(self) -> None:
        data = os.urandom(200_000)
        body, ctype = _multipart([("file", "Tài liệu.bin", data), ("tag", None, b"hoc-tap")])
        for engine, base, stop in self._engines():
            try:
                st, res = _call(base + "/api/upload", "POST", body, {"Content-Type": ctype})
                self.assertEqual(st, 201, (engine, res))
                f = res["files"][0]
                self.assertEqual(Path(f["path"]).read_bytes(), data, engine)
                self.assertEqual(res["fields"], {"tag": "hoc-tap"})
                self.assertTrue(f["path"].startswith(res["inbox"]))
                st, err = _call(base + "/api/upload", "POST", b'{"a":1}', {"Content-Type": "application/json"})
                self.assertEqual((st, err["code"]), (415, "not_multipart"), engine)
            finally:
                stop()

    def test_sse_stream_delivers_job_events_on_both_engines(self) -> None:
        for engine, base, stop in self._engines():
            try:
                req = urllib.request.Request(base + "/api/events")
                with urllib.request.urlopen(req, timeout=10) as resp:
                    self.assertTrue(resp.headers["Content-Type"].startswith("text/event-stream"), engine)
                    self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff", engine)

                    def fire() -> None:
                        time.sleep(0.3)
                        routes_v2.get_event_bus().publish("job", {"job_id": "evt-" + engine[:4], "status": "running"})

                    threading.Thread(target=fire, daemon=True).start()
                    text = ""
                    deadline = time.monotonic() + 8
                    while "evt-" not in text and time.monotonic() < deadline:
                        text += resp.readline().decode("utf-8")
                    self.assertIn("event: job", text, engine)
                    self.assertIn("evt-" + engine[:4], text, engine)
            finally:
                stop()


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


class LocalWatcherTests(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name).resolve() / "Kho"
        (self.root / "A").mkdir(parents=True)
        (self.root / "A" / "x.txt").write_text("x")

    def tearDown(self) -> None:
        self._td.cleanup()

    def test_snapshot_diff_detects_add_modify_remove(self) -> None:
        s1 = fswatch.snapshot_tree(self.root)
        (self.root / "A" / "y.txt").write_text("y")
        (self.root / "B").mkdir()
        s2 = fswatch.snapshot_tree(self.root)
        self.assertEqual(fswatch.diff_snapshots(s1, s2), {self.root / "A", self.root, self.root / "B"})
        (self.root / "A" / "y.txt").unlink()
        (self.root / "B").rmdir()
        s3 = fswatch.snapshot_tree(self.root)
        self.assertIn(self.root / "B", fswatch.diff_snapshots(s2, s3))

    def test_debounce_coalesces_burst_into_single_batch(self) -> None:
        got: list[set] = []
        done = threading.Event()

        def on_batch(dirs: set) -> None:
            got.append(dirs)
            done.set()

        w = fswatch.DebouncedWatcher(self.root, on_batch, debounce=0.3, poll_interval=0.1, prefer_native=False)
        w.start()
        try:
            self.assertEqual(w.mode, "polling")
            for i in range(20):
                (self.root / "A" / f"f{i}.txt").write_text(str(i))
                time.sleep(0.01)
            self.assertTrue(done.wait(5))
            time.sleep(0.8)
        finally:
            w.stop()
        self.assertEqual(len(got), 1, got)
        self.assertIn(self.root / "A", got[0])

    @unittest.skipUnless(fswatch.watchdog_available(), "watchdog chưa được cài (tuỳ chọn)")
    def test_native_watchdog_backend_detects_changes(self) -> None:
        got: list[set] = []
        done = threading.Event()
        w = fswatch.DebouncedWatcher(self.root, lambda d: (got.append(d), done.set()), debounce=0.3)
        w.start()
        try:
            self.assertEqual(w.mode, "watchdog")
            time.sleep(0.3)
            (self.root / "A" / "moi.txt").write_text("m")
            self.assertTrue(done.wait(5))
        finally:
            w.stop()
        self.assertIn(self.root / "A", got[0])

    def test_refresh_local_dirs_handles_add_rename_delete_and_new_subtree(self) -> None:
        backend = LocalFSBackend(self.root)
        with mock.patch.object(sc, "ROOT_NAME", "Kho"), mock.patch.object(sc, "ROOT_ID", backend.root_id):
            index, _ = indexer.crawl(backend, "Kho", backend.root_id, 0, workers=2)
            self.assertEqual([i["name"] for i in index["Kho/A"]["items"]], ["x.txt"])
            (self.root / "A" / "x.txt").rename(self.root / "A" / "doi-ten.txt")
            (self.root / "C" / "D").mkdir(parents=True)
            (self.root / "C" / "D" / "z.txt").write_text("z")
            new_index, scanned = fswatch.refresh_local_dirs(backend, index, {self.root / "A", self.root})
            self.assertEqual([i["name"] for i in new_index["Kho/A"]["items"]], ["doi-ten.txt"])
            self.assertIn("Kho/C/D", new_index)
            self.assertEqual([i["name"] for i in new_index["Kho/C/D"]["items"]], ["z.txt"])
            self.assertGreaterEqual(scanned, 4)
            # Xoá thư mục con → bị loại khỏi chỉ mục; thư mục đã xoá được xử lý qua cha còn tồn tại
            import shutil

            shutil.rmtree(self.root / "C")
            final, _ = fswatch.refresh_local_dirs(backend, new_index, {self.root / "C" / "D"})
            self.assertNotIn("Kho/C/D", final)
            self.assertNotIn("Kho/C", final)


class TestV200ExplorerVirtualAndPackaging(unittest.TestCase):
    def test_explorer_integrates_kas_virtual_and_event_delegation(self) -> None:
        root = Path(__file__).resolve().parent.parent
        app_js = (root / "src" / "karius_academic_system" / "web" / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn("window.KASVirtual.mountVirtualTable", app_js)
        self.assertIn("window.KASVirtual.chunkedSlice", app_js)
        self.assertIn("_bindExplorerDelegation", app_js)
        self.assertIn("scrollToIndex", app_js)

    def test_pyinstaller_bundles_full_web_static_directory(self) -> None:
        root = Path(__file__).resolve().parent.parent
        spec = (root / "packaging" / "pyinstaller.spec").read_text(encoding="utf-8")
        build_bin = (root / "packaging" / "build_binary.py").read_text(encoding="utf-8")
        self.assertIn('"web" / "static"), "karius_academic_system/web/static"', spec)
        self.assertNotIn("web/static/index.html", build_bin)
        self.assertIn("src/karius_academic_system/web/static", build_bin)

    def test_synchronized_v200_versions(self) -> None:
        from karius_academic_system import __version__

        root = Path(__file__).resolve().parent.parent
        maj, mn, pt = (int(x) for x in __version__.split(".")[:3])
        self.assertGreaterEqual((maj, mn, pt), (2, 0, 0))
        self.assertIn(f'version = "{__version__}"', (root / "pyproject.toml").read_text(encoding="utf-8"))
        index_html = (root / "src" / "karius_academic_system" / "web" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn(f"v{__version__}", index_html)
        self.assertIn(f"/static/js/main.js?v={__version__}", index_html)
        sw_js = (root / "src" / "karius_academic_system" / "web" / "static" / "sw.js").read_text(encoding="utf-8")
        self.assertIn(f"kas-pwa-v{__version__}", sw_js)
        gradle = (root / "packaging" / "android" / "app" / "build.gradle").read_text(encoding="utf-8")
        self.assertIn(f"versionCode {maj * 10000 + mn * 100 + pt}", gradle)
        self.assertIn(f'versionName "{__version__}"', gradle)
        main_java = (
            root / "packaging" / "android" / "app" / "src" / "main" / "java" / "io" / "github" / "kariusnocr" / "kas" / "MainActivity.java"
        ).read_text(encoding="utf-8")
        self.assertIn(f'KAS_VERSION = "{__version__}"', main_java)


if __name__ == "__main__":
    unittest.main()
