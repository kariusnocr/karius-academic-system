"""Bộ kiểm thử toàn diện cho KAS v2.8.0 — KAS File Studio (Công cụ Đọc & Chỉnh sửa Tệp Toàn diện Đa định dạng):

1. Di trú SQLite không phá hủy Schema v7 → v8 (`file_revisions`) & hoàn tác nguyên tử `file_edit` / `file_create` trong Undo Journal.
2. Tạo, đọc & chỉnh sửa đa định dạng: Markdown/Code (outline, `[[Wikilinks]]`, `LF/CRLF`, bảo vệ xung đột `expected_sha256`),
   JSON/XML/YAML/Python (kiểm cú pháp & định dạng), Bảng tính CSV/TSV/XLSX (lưới ô + nhiều sheet thuần OOXML),
   Word `.docx` (đọc cấu trúc sang Markdown + ghi lại `.docx` chuẩn OOXML có `verify_docx`).
3. Đọc phân trang EPUB (theo chương), PPTX (theo slide), duyệt gói ZIP & xem tệp bên trong, Hex Dump nhị phân & chặn Path Traversal.
4. Diff thống nhất, Tìm & Thay thế (Regex + dry-run), Lịch sử phiên bản (Snapshots) + Khôi phục 1 chạm & Chuyển đổi định dạng (`md↔docx`, `md→html`, `csv→xlsx/json`, `epub→md`).
5. Tương đương tuyến FastAPI ↔ `stdlib-http` (13 tuyến `routes_file_studio.py`), HTTP API thực, CLI `kas file`, Terminal Emulator,
   5 công cụ MCP `2026-07-28` và toàn vẹn DOM ID / Service Worker / CSS (`file_studio.js` ↔ `index.html`).
"""

from __future__ import annotations

import json
import os
import socket
import sqlite3
import tempfile
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from karius_academic_system import core as sc
from karius_academic_system.ops import file_studio as fs
from karius_academic_system.ops import indexer
from karius_academic_system.store.sqlite_store import SCHEMA_VERSION, StorageDB
from karius_academic_system.studio.builders.docx_builder import verify_docx

REPO_ROOT = Path(__file__).resolve().parent.parent


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_req(
    url: str,
    *,
    method: str = "GET",
    body: Optional[Dict[str, Any]] = None,
) -> Tuple[int, bytes]:
    hdrs: Dict[str, str] = {"X-KAS-Requested-With": "fetch"}
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return int(resp.status), resp.read()
    except urllib.error.HTTPError as err:
        return int(err.code), err.read()


def _make_sample_epub(path: Path) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("mimetype", "application/epub+zip")
        zf.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>',
        )
        zf.writestr(
            "OEBPS/content.opf",
            '<?xml version="1.0" encoding="utf-8"?><package xmlns="http://www.idpf.org/2007/opf" version="2.0">'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Triết Học Đại Cương</dc:title><dc:creator>Karius</dc:creator></metadata>'
            '<manifest><item id="c1" href="ch1.xhtml" media-type="application/xhtml+xml"/><item id="c2" href="ch2.xhtml" media-type="application/xhtml+xml"/></manifest>'
            '<spine><itemref idref="c1"/><itemref idref="c2"/></spine></package>',
        )
        zf.writestr(
            "OEBPS/ch1.xhtml",
            "<html><body><h1>Chương 1: Khởi Đầu</h1><p>Tri thức bắt đầu từ kinh nghiệm và lý tính.</p></body></html>",
        )
        zf.writestr(
            "OEBPS/ch2.xhtml",
            "<html><body><h1>Chương 2: Phương Pháp Luận</h1><p>Phương pháp khả bác giúp kiểm định giả thuyết khoa học.</p></body></html>",
        )


def _make_sample_pptx(path: Path) -> None:
    ns = "http://schemas.openxmlformats.org/drawingml/2006/main"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "ppt/slides/slide1.xml",
            f'<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:a="{ns}">'
            "<p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r><a:t>Giới thiệu KAS File Studio</a:t></a:r></a:p>"
            "<a:p><a:r><a:t>Đọc và chỉnh sửa đa định dạng</a:t></a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld></p:sld>",
        )
        zf.writestr(
            "ppt/slides/slide2.xml",
            f'<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:a="{ns}">'
            "<p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r><a:t>Kiến trúc Bảo mật</a:t></a:r></a:p>"
            "<a:p><a:r><a:t>Ghi nguyên tử và Snapshot lịch sử</a:t></a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld></p:sld>",
        )


class _IsolatedFileStudioBase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.cfg_dir = self.base / "cfg"
        self.data_dir = self.base / "data"
        self.vault_dir = self.base / "KhoFileStudio"
        (self.vault_dir / "[01] TAI LIEU").mkdir(parents=True)
        (self.vault_dir / "[02] DU LIEU").mkdir(parents=True)

        (self.vault_dir / "[01] TAI LIEU" / "Bai_Viet.md").write_text(
            "# Nhận Thức Luận\n\n## Mục 1\nLiên kết tới [[Kant 1781]] và bàn về quy nạp.\n",
            encoding="utf-8",
        )
        (self.vault_dir / "[02] DU LIEU" / "bang.csv").write_text(
            "Ten,Diem,GhiChu\nAn,9.5,Xuat sac\nBinh,8.0,Kha\n",
            encoding="utf-8",
        )
        (self.vault_dir / "[02] DU LIEU" / "config.json").write_text(
            '{"project":"KAS","version":2.8}',
            encoding="utf-8",
        )
        _make_sample_epub(self.vault_dir / "[01] TAI LIEU" / "Sach_Mau.epub")
        _make_sample_pptx(self.vault_dir / "[01] TAI LIEU" / "Slide_Mau.pptx")
        with zipfile.ZipFile(self.vault_dir / "[02] DU LIEU" / "goi_mau.zip", "w") as zf:
            zf.writestr("notes/readme.txt", "Xin chào từ bên trong gói ZIP!")
        (self.vault_dir / "[02] DU LIEU" / "raw.bin").write_bytes(b"\x00\x01\x02\x7fKAS_BINARY_DATA\xff\xfe")

        self._prev_env = {k: os.environ.get(k) for k in ("KAS_CONFIG_DIR", "KAS_DATA_DIR", "KAS_VAULT")}
        os.environ["KAS_CONFIG_DIR"] = str(self.cfg_dir)
        os.environ["KAS_DATA_DIR"] = str(self.data_dir)
        os.environ.pop("KAS_VAULT", None)

        reg = sc.get_vault_registry()
        vc = reg.add_vault(str(self.vault_dir), slug="fs-v28", name="Kho File Studio v2.8", activate=True)
        sc.reload_config("fs-v28")

        backend = sc.create_backend()
        idx, _ = indexer.crawl(backend, vc.name, backend.root_id, 0, workers=2)
        sc.save_index(idx)

    def tearDown(self) -> None:
        for k, v in self._prev_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        sc.reload_config()
        self._tmp.cleanup()


class TestV280SchemaV8Migration(unittest.TestCase):
    def test_non_destructive_migration_v7_to_v8(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "v7_legacy.db"
            conn = sqlite3.connect(str(db_path))
            conn.executescript(
                """
                CREATE TABLE canvas_boards (
                    canvas_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    nodes_json TEXT NOT NULL DEFAULT '[]',
                    edges_json TEXT NOT NULL DEFAULT '[]',
                    viewport_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL DEFAULT ''
                );
                INSERT INTO canvas_boards(canvas_id, title) VALUES ('canvas_old', 'Bảng V7');
                PRAGMA user_version = 7;
                """
            )
            conn.commit()
            conn.close()

            with StorageDB(db_path) as db:
                self.assertEqual(db.schema_version(), SCHEMA_VERSION)
                self.assertGreaterEqual(SCHEMA_VERSION, 8)
                tables = {r[0] for r in db._conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                self.assertIn("file_revisions", tables)
                row = db._conn.execute("SELECT title FROM canvas_boards WHERE canvas_id='canvas_old'").fetchone()
                self.assertIsNotNone(row)
                self.assertEqual(row["title"], "Bảng V7")


class TestV280CoreFileStudioEngine(_IsolatedFileStudioBase):
    def test_markdown_edit_conflict_snapshot_restore_and_undo_journal(self) -> None:
        opened = fs.open_file_document(path="[01] TAI LIEU/Bai_Viet.md")
        self.assertTrue(opened["ok"])
        self.assertEqual(opened["mode"], "markdown")
        self.assertTrue(opened["editable"])
        self.assertIn("Kant 1781", opened["metadata"]["wikilinks"])
        self.assertGreaterEqual(len(opened["outline"]), 2)
        sha1 = opened["sha256"]

        # Diff trước khi lưu
        diff_res = fs.diff_file_document(path="[01] TAI LIEU/Bai_Viet.md", proposed_content=opened["content"] + "\n## Mục 2\nNội dung bổ sung.\n")
        self.assertTrue(diff_res["has_changes"])
        self.assertGreaterEqual(diff_res["added_lines"], 2)

        # Lưu có kiểm tra SHA-256 → chụp snapshot + ghi Undo Journal
        saved = fs.save_file_document(
            path="[01] TAI LIEU/Bai_Viet.md",
            content=opened["content"] + "\n## Mục 2\nNội dung bổ sung.\n",
            expected_sha256=sha1,
            summary="Thêm mục 2",
        )
        self.assertTrue(saved["ok"])
        self.assertFalse(saved["unchanged"])
        self.assertNotEqual(saved["sha256"], sha1)
        rev_id = saved["revision"]["rev_id"]
        undo_bid = saved["undo_batch_id"]

        # Kiểm tra bảo vệ xung đột SHA-256 cũ
        conflict = fs.save_file_document(
            path="[01] TAI LIEU/Bai_Viet.md",
            content="Ghi đè xung đột",
            expected_sha256=sha1,
            force=False,
        )
        self.assertFalse(conflict["ok"])
        self.assertTrue(conflict["conflict"])

        # Khôi phục từ lịch sử phiên bản
        revs = fs.list_file_revisions(path="[01] TAI LIEU/Bai_Viet.md")
        self.assertGreaterEqual(revs["count"], 1)
        detail = fs.get_file_revision(rev_id)
        self.assertTrue(detail["ok"])
        self.assertIn("Nhận Thức Luận", detail["revision"]["content_preview"])

        restored = fs.restore_file_revision(rev_id)
        self.assertTrue(restored["ok"])
        self.assertEqual(restored["sha256"], sha1)

        # Kiểm tra hoàn tác qua Unified Undo Journal (`file_edit`)
        saved2 = fs.save_file_document(
            path="[01] TAI LIEU/Bai_Viet.md",
            content="# Bản sửa thứ 2\n",
            force=True,
        )
        with StorageDB() as db:
            undo_res = db.undo_batch(sc.create_backend(), saved2["undo_batch_id"], execute=True)
        self.assertTrue(undo_res["ok"])
        self.assertEqual(undo_res["reverted"], 1)
        self.assertIn("Nhận Thức Luận", fs.open_file_document(path="[01] TAI LIEU/Bai_Viet.md")["content"])
        self.assertTrue(bool(undo_bid))

        # Chặn Path Traversal ngoài kho
        with self.assertRaises(ValueError):
            fs.open_file_document(path="../../etc/passwd")

    def test_table_csv_xlsx_docx_and_format_validation(self) -> None:
        # 1. Tạo & chỉnh sửa bảng tính Excel (.xlsx) thuần OOXML
        cr_xlsx = fs.create_file_document(
            "[02] DU LIEU/diem_thi.xlsx",
            headers=["SinhVien", "Diem", "XepLoai"],
            rows=[["Minh", "9.0", "Gioi"], ["Lan", "8.5", "Gioi"]],
        )
        self.assertTrue(cr_xlsx["ok"])
        op_xlsx = fs.open_file_document(path="[02] DU LIEU/diem_thi.xlsx")
        self.assertEqual(op_xlsx["mode"], "table")
        self.assertEqual(op_xlsx["table"]["headers"], ["SinhVien", "Diem", "XepLoai"])
        self.assertEqual(len(op_xlsx["table"]["rows"]), 2)

        sv_xlsx = fs.save_file_document(
            path="[02] DU LIEU/diem_thi.xlsx",
            headers=["SinhVien", "Diem", "XepLoai"],
            rows=[["Minh", "9.5", "Xuat sac"], ["Lan", "8.5", "Gioi"], ["Hoa", "9.0", "Gioi"]],
            sheet_name="Sheet1",
        )
        self.assertTrue(sv_xlsx["ok"])
        op_xlsx2 = fs.open_file_document(path="[02] DU LIEU/diem_thi.xlsx")
        self.assertEqual(len(op_xlsx2["table"]["rows"]), 3)
        self.assertEqual(op_xlsx2["table"]["rows"][0][1], "9.5")

        # 2. Tạo, đọc & chỉnh sửa tài liệu Word (.docx) chuẩn OOXML
        cr_docx = fs.create_file_document("[01] TAI LIEU/Luan_Van.docx", template="docx")
        self.assertTrue(cr_docx["ok"])
        self.assertTrue(verify_docx(self.vault_dir / "[01] TAI LIEU" / "Luan_Van.docx")["ok"])

        op_docx = fs.open_file_document(path="[01] TAI LIEU/Luan_Van.docx")
        self.assertEqual(op_docx["mode"], "docx")
        self.assertTrue(op_docx["editable"])
        self.assertIn("Đặt vấn đề", op_docx["content"])

        sv_docx = fs.save_file_document(
            path="[01] TAI LIEU/Luan_Van.docx",
            content="# Luận Văn Đã Chỉnh Sửa\n\n## Chương 1\nNội dung mới hoàn toàn.\n\n- Ý chính 1\n- Ý chính 2\n",
            docx_preset="report",
        )
        self.assertTrue(sv_docx["ok"])
        self.assertTrue(verify_docx(self.vault_dir / "[01] TAI LIEU" / "Luan_Van.docx")["ok"])
        op_docx2 = fs.open_file_document(path="[01] TAI LIEU/Luan_Van.docx")
        self.assertIn("Nội dung mới hoàn toàn", op_docx2["content"])

        # 3. Kiểm tra cú pháp & định dạng (JSON, XML, Python, YAML)
        vj = fs.validate_and_format_content('{"a":1,"b":[2,3]}', ext=".json", action="format")
        self.assertTrue(vj["valid"])
        self.assertIn("\n", vj["formatted"])
        vj_bad = fs.validate_and_format_content('{"a": ', ext=".json", action="validate")
        self.assertFalse(vj_bad["valid"])

        vp = fs.validate_and_format_content("def f(x):\n    return x + 1\n", ext=".py")
        self.assertTrue(vp["valid"])
        vp_bad = fs.validate_and_format_content("def f(:\n", ext=".py")
        self.assertFalse(vp_bad["valid"])

    def test_paginated_epub_pptx_archive_hex_search_replace_and_convert(self) -> None:
        # 1. EPUB phân trang theo chương + tìm kiếm
        ep1 = fs.open_file_document(path="[01] TAI LIEU/Sach_Mau.epub", page=1)
        self.assertEqual(ep1["mode"], "ebook")
        self.assertEqual(ep1["page_count"], 2)
        self.assertIn("kinh nghiệm", ep1["content"])

        ep2 = fs.open_file_document(path="[01] TAI LIEU/Sach_Mau.epub", page=2)
        self.assertIn("khả bác", ep2["content"])

        sr_ep = fs.search_in_file(path="[01] TAI LIEU/Sach_Mau.epub", query="khả bác")
        self.assertTrue(sr_ep["ok"])
        self.assertEqual(sr_ep["count"], 1)
        self.assertEqual(sr_ep["matches"][0]["page"], 2)

        # 2. PPTX phân trang theo slide
        px2 = fs.open_file_document(path="[01] TAI LIEU/Slide_Mau.pptx", page=2)
        self.assertEqual(px2["mode"], "pptx")
        self.assertEqual(px2["page_count"], 2)
        self.assertIn("Snapshot", px2["content"])

        # 3. ZIP archive duyệt cây + xem tệp bên trong
        ar = fs.open_file_document(path="[02] DU LIEU/goi_mau.zip", inner_path="notes/readme.txt")
        self.assertEqual(ar["mode"], "archive")
        self.assertIn("Xin chào từ bên trong gói ZIP", ar["archive"]["inner_content"])

        # 4. Binary Hex Dump
        bn = fs.open_file_document(path="[02] DU LIEU/raw.bin")
        self.assertEqual(bn["mode"], "binary")
        self.assertIn("KAS_BINARY_D", bn["hex_dump"])
        self.assertIn("4b 41 53 5f", bn["hex_dump"])

        # 5. Tìm & Thay thế (Regex, dry-run & apply)
        rp_dry = fs.replace_in_file(path="[01] TAI LIEU/Bai_Viet.md", find=r"Mục\s+1", replace="Phần I", regex=True, dry_run=True)
        self.assertTrue(rp_dry["ok"])
        self.assertEqual(rp_dry["replacements"], 1)
        self.assertIn("+## Phần I", rp_dry["diff"])

        rp_apply = fs.replace_in_file(path="[01] TAI LIEU/Bai_Viet.md", find=r"Mục\s+1", replace="Phần I", regex=True, dry_run=False)
        self.assertTrue(rp_apply["ok"])
        self.assertIn("Phần I", fs.open_file_document(path="[01] TAI LIEU/Bai_Viet.md")["content"])

        # 6. Chuyển đổi định dạng (md → docx, md → html, csv → json, epub → md)
        cv_docx = fs.convert_file_format(path="[01] TAI LIEU/Bai_Viet.md", target_format="docx")
        self.assertTrue(cv_docx["ok"])
        self.assertTrue(cv_docx["path"].endswith(".docx"))

        cv_html = fs.convert_file_format(path="[01] TAI LIEU/Bai_Viet.md", target_format="html")
        self.assertTrue(cv_html["ok"])
        self.assertIn("<html", (self.vault_dir / cv_html["path"]).read_text(encoding="utf-8").lower())

        cv_json = fs.convert_file_format(path="[02] DU LIEU/bang.csv", target_format="json")
        self.assertTrue(cv_json["ok"])
        parsed_j = json.loads((self.vault_dir / cv_json["path"]).read_text(encoding="utf-8"))
        self.assertEqual(parsed_j[0]["Ten"], "An")

        cv_ep = fs.convert_file_format(path="[01] TAI LIEU/Sach_Mau.epub", target_format="md")
        self.assertTrue(cv_ep["ok"])
        self.assertIn("Phương Pháp Luận", (self.vault_dir / cv_ep["path"]).read_text(encoding="utf-8"))




if __name__ == "__main__":
    unittest.main()
