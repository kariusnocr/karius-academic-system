"""Bộ kiểm thử toàn diện cho Giai đoạn 3 — KAS v2.2.0 (Không gian Học thuật):
- SQLite Schema v4 (tags phân cấp, document_tags, collections, citations, notes + [[Wikilinks]] + Backlinks, reading_state)
- Explorer v2 Đọc–Ghi (mkdir, rename, move, copy, quarantine an toàn + Undo Journal, upload kéo-thả vào thư mục)
- Thumbnail nền (ảnh JPEG + bìa EPUB) & Bộ đệm LRU Google Drive
- Faceted Search đa chiều (category, tag phân cấp, starred, reading_status, has_ocr, has_citation)
- Reader Studio & Xuất Highlight/Ghi chú chuẩn Obsidian Markdown + [[Wikilinks]] & Backlinks
- Trích dẫn Học thuật (DOI/ISBN-10/13/arXiv extraction, CrossRef/OpenAlex/OpenLibrary/arXiv lookup, BibTeX/RIS/CSL/APA7/IEEE/Chicago, biến đặt tên {author}/{year}/{title})
- Smart Views (Bases: Table / Gallery / Kanban trạng thái đọc) & Smart Automation Rules Engine
- Tương đương 100% tuyến Web API v2.2 giữa `stdlib-http` và `FastAPI`
"""

from __future__ import annotations

import io
import json
import os
import socket
import tempfile
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from unittest import mock

from karius_academic_system import __version__
from karius_academic_system import core as sc
from karius_academic_system.core.local_fs import LocalFSBackend
from karius_academic_system.ops import citations as cite_ops
from karius_academic_system.ops import explorer_ops as exp_ops
from karius_academic_system.ops import indexer, reader_notes, smart_rules
from karius_academic_system.store.academic_store import AcademicStore, parse_wikilinks
from karius_academic_system.store.sqlite_store import SCHEMA_VERSION, StorageDB
from karius_academic_system.web.app import create_app, start_embedded_server


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_req(
    url: str,
    *,
    method: str = "GET",
    body: object = None,
    raw_body: bytes | None = None,
    headers: dict | None = None,
) -> tuple[int, dict, bytes]:
    if raw_body is not None:
        data = raw_body
        hdrs = dict(headers or {})
    elif body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        hdrs = {"Content-Type": "application/json", **(headers or {})}
    else:
        data = None
        hdrs = dict(headers or {})
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, {k.lower(): v for k, v in exc.headers.items()}, exc.read()


class _AcademicVaultBase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.vault_dir = self.root / "KhoHocThuat"
        (self.vault_dir / "[01] HỌC THUẬT").mkdir(parents=True)
        (self.vault_dir / "[02] NGHIÊN CỨU").mkdir(parents=True)
        (self.vault_dir / "Inbox").mkdir(parents=True)

        # Tạo 1 ảnh JPEG thật (dùng Pillow) + 1 EPUB có ảnh bìa + 1 PDF mẫu
        from PIL import Image

        img_path = self.vault_dir / "[01] HỌC THUẬT" / "SoDoTrietHoc.png"
        im = Image.new("RGB", (600, 400), (30, 80, 140))
        im.save(img_path, format="PNG")

        cover_buf = io.BytesIO()
        Image.new("RGB", (300, 450), (120, 40, 60)).save(cover_buf, format="JPEG")
        epub_path = self.vault_dir / "[01] HỌC THUẬT" / "Hegel_HienTuongHoc.epub"
        with zipfile.ZipFile(epub_path, "w") as zf:
            zf.writestr("META-INF/container.xml", "<container/>")
            zf.writestr("OEBPS/cover.jpg", cover_buf.getvalue())

        (self.vault_dir / "Inbox" / "01_bai_giang_triet_hoc.PDF").write_bytes(b"%PDF-1.4\n%%EOF\n")

        self._env_patch = mock.patch.dict(
            os.environ,
            {
                "KAS_CONFIG_DIR": str(self.root / "cfg"),
                "KAS_DATA_DIR": str(self.root / "data"),
            },
        )
        self._env_patch.start()
        sc.reload_config()
        reg = sc.get_vault_registry()
        vc = reg.add_vault(str(self.vault_dir), slug="hoc-thuat-v22", name="Kho Học Thuật", activate=True)
        sc.activate_vault(vc.slug, persist=True)

        # Quét chỉ mục ban đầu vào SQLite
        backend = LocalFSBackend(self.vault_dir)
        idx, _ = indexer.crawl(backend, vc.name, backend.root_id, 0, workers=2)
        with StorageDB() as db:
            db.import_index_dict(idx)
            db.upsert_doc_chunks(
                "loc:Inbox/01_bai_giang_triet_hoc.PDF",
                "Bài giảng Triết học Kant. DOI: 10.1000/xyz123. ISBN: 978-0-306-40615-7.",
            )

    def tearDown(self) -> None:
        self._env_patch.stop()
        sc.reload_config()
        self._tmp.cleanup()


class TestV220ExplorerOpsThumbnailsAndLru(_AcademicVaultBase):
    def test_explorer_read_write_undo_journal_and_path_traversal_guard(self) -> None:
        # Chặn tuyệt đối path traversal
        with self.assertRaises(ValueError):
            exp_ops.create_folder("../outside", "evil")
        with self.assertRaises(ValueError):
            exp_ops.create_folder("", "bad/name")

        # 1. Tạo thư mục mới + ghi Undo Journal
        mk = exp_ops.create_folder("[01] HỌC THUẬT", "Chuyen De Kant")
        self.assertTrue(mk["ok"])
        self.assertTrue((self.vault_dir / "[01] HỌC THUẬT" / "Chuyen De Kant").is_dir())
        self.assertTrue(mk["undo_batch_id"])

        # 2. Sao chép + Đổi tên + Di chuyển + Cách ly an toàn (không xóa vĩnh viễn)
        cp = exp_ops.copy_entries(["loc:[01] HỌC THUẬT/SoDoTrietHoc.png"], "[01] HỌC THUẬT/Chuyen De Kant")
        self.assertTrue(cp["ok"])
        copied_rel = cp["copied"][0]["to"]
        self.assertTrue((self.vault_dir / copied_rel).is_file())

        rn = exp_ops.rename_entry(f"loc:{copied_rel}", "SoDo_Moi.png")
        self.assertTrue(rn["ok"])
        self.assertEqual(rn["new_name"], "SoDo_Moi.png")

        mv = exp_ops.move_entries([rn["id"]], "[02] NGHIÊN CỨU")
        self.assertTrue(mv["ok"])
        moved_id = mv["moved"][0]["id"]
        self.assertTrue((self.vault_dir / "[02] NGHIÊN CỨU" / "SoDo_Moi.png").is_file())

        qt = exp_ops.quarantine_entries([moved_id])
        self.assertTrue(qt["ok"])
        self.assertFalse((self.vault_dir / "[02] NGHIÊN CỨU" / "SoDo_Moi.png").exists())
        self.assertTrue((self.vault_dir / qt["quarantined"][0]["to"]).is_file())

        # Hoàn tác lô cách ly bằng StorageDB.undo_batch → khôi phục nguyên vẹn tệp!
        backend = LocalFSBackend(self.vault_dir)
        with StorageDB() as db:
            undone = db.undo_batch(backend, qt["undo_batch_id"], execute=True)
            self.assertTrue(undone["ok"])
        self.assertTrue((self.vault_dir / "[02] NGHIÊN CỨU" / "SoDo_Moi.png").is_file())

    def test_thumbnails_image_epub_and_drive_lru_cache_eviction(self) -> None:
        # 1. Thumbnail ảnh PNG & EPUB cover
        t1 = exp_ops.get_or_create_thumbnail("loc:[01] HỌC THUẬT/SoDoTrietHoc.png")
        self.assertTrue(t1["ok"])
        self.assertTrue(Path(t1["thumb_path"]).is_file())
        t1_cached = exp_ops.get_or_create_thumbnail("loc:[01] HỌC THUẬT/SoDoTrietHoc.png")
        self.assertTrue(t1_cached["cached"])

        t2 = exp_ops.get_or_create_thumbnail("loc:[01] HỌC THUẬT/Hegel_HienTuongHoc.epub")
        self.assertTrue(t2["ok"])
        self.assertTrue(Path(t2["thumb_path"]).is_file())

        # 2. Bộ đệm LRU Google Drive tự dọn tệp cũ nhất khi vượt ngưỡng max_cache_bytes
        class _FakeDrive:
            def download(self, item_id: str, out: Path) -> None:
                out.write_bytes(b"X" * 600)

        drv = _FakeDrive()
        r1 = exp_ops.fetch_drive_preview_cached("drive_a", filename_hint="a.pdf", drive=drv, max_cache_bytes=1000)
        self.assertTrue(r1["ok"] and not r1["cached"])
        os.utime(r1["path"], (1000, 1000))  # Giả lập tệp cũ hơn
        r2 = exp_ops.fetch_drive_preview_cached("drive_b", filename_hint="b.pdf", drive=drv, max_cache_bytes=1000)
        self.assertTrue(r2["ok"])
        self.assertEqual(r2["lru"]["evicted"], 1)
        self.assertFalse(Path(r1["path"]).exists())
        self.assertTrue(Path(r2["path"]).exists())


class TestV220CitationsReaderNotesAndSmartRules(_AcademicVaultBase):
    def test_citations_extraction_mocked_apis_formats_and_naming_binding(self) -> None:
        ids = cite_ops.extract_identifiers(
            "Xem bài doi: 10.1145/3292500.3330701, sách ISBN 978-0-306-40615-7 và bản thảo arXiv:2305.12345v2."
        )
        self.assertEqual(ids["doi"], ["10.1145/3292500.3330701"])
        self.assertEqual(ids["isbn"], ["9780306406157"])
        self.assertEqual(ids["arxiv_id"], ["2305.12345v2"])

        # CrossRef mock
        cr_json = json.dumps(
            {
                "message": {
                    "title": ["Attention Is All You Need"],
                    "author": [{"given": "Ashish", "family": "Vaswani"}, {"given": "Noam", "family": "Shazeer"}],
                    "published-print": {"date-parts": [[2017]]},
                    "container-title": ["NeurIPS"],
                }
            }
        ).encode("utf-8")
        with mock.patch("karius_academic_system.ops.citations._http_get_bytes", return_value=cr_json):
            cit = cite_ops.lookup_crossref("10.5555/3295222.3295349")
        self.assertEqual(cit["cite_key"], "vaswani2017attention")
        self.assertEqual(cit["year"], 2017)

        # OpenLibrary mock
        ol_json = json.dumps(
            {
                "ISBN:9780306406157": {
                    "title": "The Critique of Pure Reason",
                    "authors": [{"name": "Immanuel Kant"}],
                    "publish_date": "1998",
                    "publishers": [{"name": "Cambridge University Press"}],
                }
            }
        ).encode("utf-8")
        with mock.patch("karius_academic_system.ops.citations._http_get_bytes", return_value=ol_json):
            book = cite_ops.lookup_openlibrary("978-0-306-40615-7")
        self.assertEqual(book["isbn"], "9780306406157")
        self.assertEqual(book["year"], 1998)

        # arXiv Atom XML mock
        arxiv_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
        <feed xmlns="http://www.w3.org/2005/Atom">
          <entry>
            <title>Hybrid Retrieval Augmented Generation</title>
            <author><name>Jane Doe</name></author>
            <published>2025-02-10T00:00:00Z</published>
          </entry>
        </feed>"""
        with mock.patch("karius_academic_system.ops.citations._http_get_bytes", return_value=arxiv_xml):
            arx = cite_ops.lookup_arxiv("2502.01234")
        self.assertEqual(arx["year"], 2025)
        self.assertEqual(arx["source_api"], "arxiv")

        # Xuất cả 6 định dạng + liên kết biến đặt tên
        self.assertIn("@article{vaswani2017attention", cite_ops.export_citations([cit], "bibtex"))
        self.assertIn("TY  - JOUR", cite_ops.export_citations([cit], "ris"))
        self.assertEqual(json.loads(cite_ops.export_citations([cit], "csl"))[0]["DOI"], "10.5555/3295222.3295349")
        self.assertIn("(2017)", cite_ops.export_citations([cit], "apa"))
        self.assertIn("[1] Ashish Vaswani", cite_ops.export_citations([cit], "ieee"))
        self.assertIn('"Attention Is All You Need."', cite_ops.export_citations([cit], "chicago"))

        fn = cite_ops.render_citation_filename(cit, template="{title} - {author}, {year}", ext=".pdf")
        self.assertIn("2017", fn["suggested"])
        self.assertTrue(fn["suggested"].endswith(".pdf"))

    def test_tags_bases_kanban_reader_notes_wikilinks_backlinks_and_obsidian_export(self) -> None:
        item_id = "loc:Inbox/01_bai_giang_triet_hoc.PDF"
        with AcademicStore() as astore:
            self.assertEqual(astore.db.schema_version(), SCHEMA_VERSION)
            self.assertGreaterEqual(SCHEMA_VERSION, 4)
            astore.set_starred(item_id, True)
            astore.update_reading_state(item_id, status="reading", locator="page:7", progress=45.0)
            astore.set_document_tags(item_id, ["hoc-thuat/triet-hoc/kant", "on-thi"])
            astore.upsert_citation(
                item_id,
                cite_ops._normalize_citation(
                    {"doi": "10.1000/xyz123", "title": "Phê phán Lý tính Thuần túy", "authors": ["Immanuel Kant"], "year": 1781}
                ),
            )
            astore.db.upsert_annotation(
                astore.resolve_doc_uid(item_id),
                item_id=item_id,
                locator="page:7",
                quote_text="Tư duy không có trực quan thì trống rỗng.",
                note_md="Liên hệ với [[Phép Biện Chứng Hegel]].",
                color="green",
            )

            # Wikilinks + Backlinks
            self.assertEqual(parse_wikilinks("Đọc thêm [[Kant|Immanuel Kant]] và [[Hegel#ch1]]"), ["Kant", "Hegel"])
            n1 = astore.upsert_note("Tóm tắt Kant", "Xem đối chiếu với [[Phép Biện Chứng Hegel]].", doc_uid_or_item_id=item_id)
            n2 = astore.upsert_note("Phép Biện Chứng Hegel", "Phát triển từ [[Tóm tắt Kant]].")
            loaded_n2 = astore.get_note(n2["note_id"])
            self.assertEqual(len(loaded_n2["backlinks"]), 1)
            self.assertEqual(loaded_n2["backlinks"][0]["note_id"], n1["note_id"])

            # Bases Kanban & Faceted Search (khớp thẻ phân cấp cha `hoc-thuat/triet-hoc`)
            kb = astore.bases_view(mode="kanban")
            self.assertEqual(len(kb["columns"]["reading"]), 1)
            fc = exp_ops.faceted_search(tag="hoc-thuat/triet-hoc", starred=True, has_citation=True, reading_status="reading")
            self.assertEqual(fc["total"], 1)
            self.assertEqual(fc["items"][0]["item_id"], item_id)

        # Xuất Markdown chuẩn Obsidian + xuất vào thư mục Obsidian Vault
        exp = reader_notes.export_document_annotations_markdown(item_id)
        self.assertTrue(exp["ok"])
        self.assertIn("> [!tip] Trích đoạn (`page:7`)", exp["markdown"])
        self.assertIn("[[Tóm tắt Kant]]", exp["markdown"])

        obs_dir = self.root / "ObsidianVault"
        obs_res = reader_notes.export_notes_to_obsidian(obs_dir, doc_uid_or_item_id=item_id)
        self.assertTrue(obs_res["ok"])
        self.assertGreaterEqual(obs_res["written_count"], 2)

    def test_smart_rules_evaluate_and_execute_pipeline_with_undo(self) -> None:
        # 1. Dry-run đánh giá tệp PDF bài giảng triết học có DOI
        ev = smart_rules.evaluate_file(
            "01_bai_giang_triet_hoc.PDF",
            text="Bài giảng Triết học Kant. DOI: 10.1000/xyz123",
        )
        self.assertGreaterEqual(len(ev["matched_rules"]), 2)
        self.assertIn("hoc-thuat/bai-bao", ev["plan"]["tags"])
        self.assertIn("hoc-thuat/triet-hoc", ev["plan"]["tags"])
        self.assertEqual(ev["plan"]["route_folder"], "[02] NGHIÊN CỨU")

        # 2. Thực thi trên tệp thật trong Inbox → tự chuẩn hóa tên + chuyển vào [02] NGHIÊN CỨU + gắn thẻ!
        run_res = smart_rules.run_smart_rules_on_file(
            "loc:Inbox/01_bai_giang_triet_hoc.PDF",
            execute=True,
            lookup_online=False,
            run_ocr=False,
        )
        self.assertTrue(run_res["ok"])
        self.assertTrue(run_res["final_path"].startswith("[02] NGHIÊN CỨU/"))
        self.assertTrue((self.vault_dir / run_res["final_path"]).is_file())


class TestV220WebParityStdlibAndFastAPI(_AcademicVaultBase):
    def test_v22_academic_endpoints_parity_on_stdlib_and_fastapi(self) -> None:
        # 1. stdlib-http (Windows 11 SAC-safe)
        port = _free_port()
        _, stop_fn, engine = start_embedded_server("127.0.0.1", port, prefer_stdlib=True)
        self.assertEqual(engine, "stdlib-http")
        try:
            base = f"http://127.0.0.1:{port}"
            st, _, raw = _http_req(f"{base}/api/explorer/mkdir", method="POST", body={"parent_path": "", "name": "ThuMucMoi"})
            self.assertEqual(st, 200)
            self.assertTrue(json.loads(raw)["ok"])

            # Upload kéo-thả multipart vào ThuMucMoi
            boundary = "----KASBoundary22"
            mp_body = (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="file"; filename="drop_test.txt"\r\n'
                f"Content-Type: text/plain\r\n\r\n"
                f"Xin chao KAS v2.2.0\r\n"
                f"--{boundary}--\r\n"
            ).encode("utf-8")
            st_up, _, raw_up = _http_req(
                f"{base}/api/explorer/upload-to?path=ThuMucMoi",
                method="POST",
                raw_body=mp_body,
                headers={"Content-Type": f"multipart/form-data; boundary={boundary}", "Content-Length": str(len(mp_body))},
            )
            self.assertEqual(st_up, 201)
            self.assertTrue((self.vault_dir / "ThuMucMoi" / "drop_test.txt").is_file())

            # Thumbnail binary endpoint
            st_th, hdr_th, raw_th = _http_req(f"{base}/api/explorer/thumb?id=loc:[01]%20H%E1%BB%8CC%20THU%E1%BA%ACT/SoDoTrietHoc.png")
            self.assertEqual(st_th, 200)
            self.assertIn("image/jpeg", hdr_th.get("content-type", ""))
            self.assertTrue(raw_th.startswith(b"\xff\xd8"))

            # Tags, Star, Reader State, Notes, Citations, Facets, Bases & Smart Rules
            item = "loc:Inbox/01_bai_giang_triet_hoc.PDF"
            self.assertEqual(_http_req(f"{base}/api/documents/star", method="POST", body={"item_id": item, "starred": True})[0], 200)
            self.assertEqual(_http_req(f"{base}/api/documents/tags", method="POST", body={"item_id": item, "tags": ["triet/kant"]})[0], 200)
            self.assertEqual(_http_req(f"{base}/api/reader/state", method="POST", body={"item_id": item, "reading_status": "reading", "progress": 50})[0], 200)

            st_n, _, raw_n = _http_req(f"{base}/api/notes", method="POST", body={"item_id": item, "title": "Ghi Chu A", "body_md": "Xem [[Ghi Chu B]]"})
            self.assertEqual(st_n, 200)
            nid = json.loads(raw_n)["note"]["note_id"]
            self.assertEqual(_http_req(f"{base}/api/notes/{nid}")[0], 200)
            self.assertEqual(_http_req(f"{base}/api/notes/{nid}", method="DELETE")[0], 200)

            self.assertEqual(_http_req(f"{base}/api/explorer/facets?tag=triet&starred=true")[0], 200)
            self.assertEqual(_http_req(f"{base}/api/bases/view?mode=kanban")[0], 200)
            self.assertEqual(_http_req(f"{base}/api/smart-rules")[0], 200)
            self.assertEqual(
                _http_req(f"{base}/api/smart-rules/evaluate", method="POST", body={"filename": "bai_giang_ai.pdf"})[0],
                200,
            )
        finally:
            stop_fn()

        # 2. FastAPI parity check
        from fastapi.testclient import TestClient

        client = TestClient(create_app())
        self.assertEqual(client.get("/api/tags").status_code, 200)
        self.assertEqual(client.get("/api/bases/view?mode=kanban").json()["mode"], "kanban")
        self.assertEqual(client.get("/api/explorer/facets?starred=true").json()["total"], 1)
        self.assertEqual(client.get("/api/smart-rules").status_code, 200)
        self.assertEqual(client.post("/api/citations/save", json={"item_id": "loc:Inbox/01_bai_giang_triet_hoc.PDF", "title": "Kant", "year": 1781}).status_code, 200)
        self.assertIn("@article", client.get("/api/citations/export?format=bibtex").json()["output"])
        self.assertEqual(client.get("/api/reader/export-md?item_id=loc:Inbox/01_bai_giang_triet_hoc.PDF").status_code, 200)
        r_th = client.get("/api/explorer/thumb?id=loc:[01] HỌC THUẬT/SoDoTrietHoc.png")
        self.assertEqual(r_th.status_code, 200)
        self.assertTrue(r_th.content.startswith(b"\xff\xd8"))

    def test_v220_version_and_frontend_academic_assets(self) -> None:
        self.assertGreaterEqual(tuple(int(x) for x in __version__.split(".")[:3]), (2, 2, 0))
        root = Path(__file__).resolve().parent.parent
        acad_js = (root / "src" / "karius_academic_system" / "web" / "static" / "js" / "academic_workspace.js").read_text(encoding="utf-8")
        self.assertIn("/api/explorer/mkdir", acad_js)
        self.assertIn("/api/bases/view?mode=kanban", acad_js)
        self.assertIn("/api/reader/export-md", acad_js)
        sw = (root / "src" / "karius_academic_system" / "web" / "static" / "sw.js").read_text(encoding="utf-8")
        self.assertIn("/static/js/academic_workspace.js", sw)


if __name__ == "__main__":
    unittest.main()
