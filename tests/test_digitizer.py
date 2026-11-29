"""Bộ kiểm thử toàn diện cho phân hệ Số hóa & Chuyển đổi Tài liệu (`karius_academic_system.digitizer`)."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from contextlib import redirect_stdout
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw  # type: ignore

from karius_academic_system.cli.main import main as kas_main
from karius_academic_system.digitizer.docx_builder import assemble_master_docx, build_unit_docx
from karius_academic_system.digitizer.drive_sync import (
    _extract_drive_id,
    normalize_drive_folder_ref,
    package_source_code_zip,
)
from karius_academic_system.digitizer.image_preprocessor import (
    clean_scan_borders,
    detect_footnote_separator_y,
    estimate_and_deskew,
    resize_and_smooth_gray,
)
from karius_academic_system.digitizer.intake_router import (
    detect_magic_type,
    extract_blocks_from_non_pdf,
    profile_source,
    strip_known_watermarks,
)
from karius_academic_system.digitizer.media_extractor import extract_non_linguistic_media_for_page
from karius_academic_system.digitizer.models import (
    ContentUnit,
    DocumentBlock,
    MediaAsset,
    PipelineManifest,
    SourceProfile,
    TableData,
    TOCEntry,
    UnitQAReport,
)
from karius_academic_system.digitizer.qa_auditor import audit_and_refine_unit_blocks, verify_docx_integrity
from karius_academic_system.digitizer.text_normalizer import normalize_text_block
from karius_academic_system.digitizer.toc_planner import (
    build_plan_from_toc_or_pages,
    load_manifest,
    merge_units_in_manifest,
    save_manifest,
    split_unit_in_manifest,
)


class TestDigitizerIntakeRouter(unittest.TestCase):
    def test_watermark_stripping_preserves_multilingual_content(self) -> None:
        raw = "Khái niệm logos (λόγος) và Ding an sich — https://thuviensach.vn miễn phí"
        cleaned, found = strip_known_watermarks(raw)
        self.assertTrue(found)
        self.assertNotIn("thuviensach.vn", cleaned)
        self.assertIn("logos (λόγος)", cleaned)
        self.assertIn("Ding an sich", cleaned)

    def test_html_markdown_csv_and_epub_intake(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            img_path = root / "diagram.png"
            img = Image.new("RGB", (180, 120), color=(30, 90, 180))
            img.save(img_path, format="PNG")

            # 1. HTML with headings, blockquote, list, table, and image
            html_path = root / "sample.html"
            html_path.write_text(
                """<!DOCTYPE html>
                <html><body>
                  <h1>CHƯƠNG 1. NHẬP MÔN TRIẾT HỌC</h1>
                  <h2>1. Khái niệm Thế giới quan (Weltanschauung)</h2>
                  <p>Triết học nghiên cứu những quy luật chung nhất của tự nhiên, xã hội và tư duy.</p>
                  <blockquote>Cogito, ergo sum — René Descartes.</blockquote>
                  <ul><li>Bản thể luận (Ontology)</li><li>Nhận thức luận (Epistemology)</li></ul>
                  <table>
                    <tr><th>Trường phái</th><th>Đại biểu</th></tr>
                    <tr><td>Cổ đại Hy Lạp</td><td>Platôn, Aristốt</td></tr>
                  </table>
                  <img src="diagram.png" alt="Sơ đồ cấu trúc tri thức" />
                </body></html>""",
                encoding="utf-8",
            )
            prof_html = profile_source(html_path)
            self.assertEqual(prof_html.detected_format, "html")
            html_blocks = extract_blocks_from_non_pdf(html_path, root / "media_html")
            btypes = [b.block_type for b in html_blocks]
            self.assertIn("heading_1", btypes)
            self.assertIn("heading_2", btypes)
            self.assertIn("blockquote", btypes)
            self.assertIn("list_item", btypes)
            self.assertIn("table", btypes)
            self.assertIn("media", btypes)

            # 2. Markdown
            md_path = root / "notes.md"
            md_path.write_text(
                "# PHẦN MỞ ĐẦU\n\n## 1. Đối tượng nghiên cứu\n\n> Trích dẫn học thuật.\n\n- Luận điểm thứ nhất\n\nĐoạn văn đầy đủ.\n",
                encoding="utf-8",
            )
            md_blocks = extract_blocks_from_non_pdf(md_path, root / "media_md")
            self.assertEqual(md_blocks[0].block_type, "heading_1")
            self.assertEqual(md_blocks[1].block_type, "heading_2")
            self.assertTrue(any(b.block_type == "blockquote" for b in md_blocks))
            self.assertTrue(any(b.block_type == "list_item" for b in md_blocks))

            # 3. CSV
            csv_path = root / " matrix.csv"
            csv_path.write_text("Thời kỳ,Triết gia,Khái niệm\nCổ đại,Heraclitus,Logos\nCận đại,Kant,A priori\n", encoding="utf-8")
            csv_blocks = extract_blocks_from_non_pdf(csv_path, root / "media_csv")
            self.assertEqual(len(csv_blocks), 1)
            self.assertEqual(csv_blocks[0].block_type, "table")
            assert csv_blocks[0].table_data is not None
            self.assertEqual(len(csv_blocks[0].table_data.rows), 3)

            # 4. Synthetic EPUB
            epub_path = root / "book.epub"
            with zipfile.ZipFile(epub_path, "w") as zf:
                zf.writestr("mimetype", "application/epub+zip")
                zf.writestr(
                    "OEBPS/content.opf",
                    """<?xml version="1.0" encoding="UTF-8"?>
                    <package xmlns="http://www.idpf.org/2007/opf" version="2.0">
                      <manifest>
                        <item id="ch1" href="ch1.xhtml" media-type="application/xhtml+xml"/>
                        <item id="fig1" href="images/diagram.png" media-type="image/png"/>
                      </manifest>
                      <spine><itemref idref="ch1"/></spine>
                    </package>""",
                )
                zf.writestr(
                    "OEBPS/ch1.xhtml",
                    """<html xmlns="http://www.w3.org/1999/xhtml"><body>
                    <h1>CHƯƠNG 1. TRIẾT HỌC HY LẠP</h1>
                    <p>Khái niệm ἀρχή (arkhe) và λόγος trong trường phái Milê.</p>
                    <img src="images/diagram.png" alt="Bản đồ Ionia"/>
                    </body></html>""",
                )
                zf.write(img_path, "OEBPS/images/diagram.png")

            self.assertEqual(detect_magic_type(epub_path), "epub")
            epub_blocks = extract_blocks_from_non_pdf(epub_path, root / "media_epub")
            self.assertTrue(any(b.block_type == "heading_1" for b in epub_blocks))
            self.assertTrue(any("ἀρχή" in b.text for b in epub_blocks))
            self.assertTrue(any(b.block_type == "media" for b in epub_blocks))


class TestImagePreprocessorAndMedia(unittest.TestCase):
    def test_border_cleaning_footnote_rule_and_cover_extraction(self) -> None:
        h, w = 800, 600
        gray = np.full((h, w), 255, dtype=np.uint8)
        # Black scan border on left & top
        gray[:, :18] = 0
        gray[:12, :] = 0
        # Simulated body lines
        for y in range(120, 460, 32):
            gray[y : y + 8, 70:520] = 0
        # Short horizontal footnote separator rule at y=620 (width 180px = 30% of page width)
        gray[620:623, 70:250] = 0
        # Simulated footnote line below separator
        gray[650:656, 70:480] = 0

        cleaned = clean_scan_borders(gray, margin_px=30)
        self.assertEqual(int(cleaned[100, 5]), 255)
        self.assertEqual(int(cleaned[4, 300]), 255)

        sep_y = detect_footnote_separator_y(cleaned)
        self.assertIsNotNone(sep_y)
        assert sep_y is not None
        self.assertTrue(610 <= sep_y <= 630)

        deskewed, angle = estimate_and_deskew(cleaned)
        self.assertEqual(deskewed.shape, cleaned.shape)
        self.assertLessEqual(abs(angle), 3.5)

        scaled = resize_and_smooth_gray(cleaned, scale=1.25)
        self.assertEqual(scaled.shape, (1000, 750))

        # Color cover extraction
        from karius_academic_system.digitizer.image_preprocessor import PreprocessedPage

        with tempfile.TemporaryDirectory() as td:
            rgb = np.zeros((400, 300, 3), dtype=np.uint8)
            rgb[:, :, 0] = 200
            rgb[:, :, 2] = 40
            g_arr = np.full((400, 300), 120, dtype=np.uint8)
            prep = PreprocessedPage(
                page_number=1,
                raw_gray=g_arr,
                cleaned_gray=g_arr,
                enhanced_gray=g_arr,
                scale_factor=1.0,
                skew_angle_deg=0.0,
                footnote_rule_y_scaled=None,
                color_rgb=rgb,
                is_color_cover=True,
            )
            assets, tables, regions = extract_non_linguistic_media_for_page(prep=prep, media_dir=Path(td))
            self.assertEqual(len(assets), 1)
            self.assertEqual(assets[0].kind, "cover")
            self.assertTrue(Path(assets[0].image_path).exists())
            self.assertEqual(tables, [])
            self.assertEqual(len(regions), 1)


class TestNormalizerAndQAAuditor(unittest.TestCase):
    def test_normalizer_and_qa_heading_promotion_and_guardrail(self) -> None:
        sample = "Triết học Hy Lạp dùng thuật ngữ episteme (ἐπιστήμη), logos và Ding an sich của Cantơ."
        norm, _ = normalize_text_block(sample)
        self.assertIn("episteme (ἐπιστήμη)", norm)
        self.assertIn("Ding an sich", norm)

        unit = ContentUnit(
            unit_id="unit_02",
            order=2,
            title="Đơn vị 02 — Triết học Cổ đại",
            pdf_page_start=10,
            pdf_page_end=11,
            toc_entries=[
                TOCEntry(level=1, title="CHƯƠNG 2. TRIẾT HỌC CỔ ĐẠI", pdf_page=10),
                TOCEntry(level=2, title="1. Trường phái Milê và Hêraclít", pdf_page=10),
                TOCEntry(level=2, title="2. Xôcrát (469 - 399 tr.CN)", pdf_page=11),
            ],
        )
        blocks = [
            DocumentBlock(block_type="heading_1", text="CHƯƠNG 2. TRIẾT HỌC CỔ ĐẠI", source_page_start=10, source_page_end=10),
            DocumentBlock(block_type="heading_2", text="1. Trường phái Milê và Hêraclít", source_page_start=10, source_page_end=10),
            # Accidental duplicate heading_2 on same page -> demoted to paragraph
            DocumentBlock(block_type="heading_2", text="1. Trường phái Milê và Hêraclít", source_page_start=10, source_page_end=10),
            # Merged heading_2 inside paragraph -> split into heading_2 + paragraph
            DocumentBlock(
                block_type="paragraph",
                text="2. Xôcrát (469 - 399 tr.CN) Ông là nhà hiền triết thành Aten đặt con người làm trung tâm đạo đức học.",
                source_page_start=11,
                source_page_end=11,
            ),
        ]
        refined, summary = audit_and_refine_unit_blocks(unit, blocks)
        self.assertEqual(summary["recovered_headings"], ["2. Xôcrát (469 - 399 tr.CN)"])
        self.assertEqual(summary["final_heading_2_count"], 2)
        self.assertTrue(any(b.block_type == "paragraph" and b.text.startswith("Ông là nhà hiền triết") for b in refined))

        # Zero-truncation guardrail: 16-page unit with tiny char count MUST raise RuntimeError
        big_unit = ContentUnit(unit_id="unit_big", order=3, title="Big", pdf_page_start=1, pdf_page_end=16)
        with self.assertRaises(RuntimeError):
            audit_and_refine_unit_blocks(big_unit, [DocumentBlock(block_type="paragraph", text="Quá ngắn.")])


class TestTOCPlannerAndDriveSyncHelpers(unittest.TestCase):
    def test_plan_split_merge_and_manifest_roundtrip(self) -> None:
        prof = SourceProfile(
            source_path="/tmp/book.pdf",
            original_name="book.pdf",
            detected_format="pdf_scanned",
            total_pages=180,
        )
        toc = [
            TOCEntry(level=1, title="CHƯƠNG 1. MỞ ĐẦU", pdf_page=1),
            TOCEntry(level=1, title="CHƯƠNG 2. NỘI DUNG CHÍNH", pdf_page=51),
        ]
        manifest = build_plan_from_toc_or_pages(
            prof,
            max_pages_per_unit=60,
            toc_entries=toc,
            document_title="Giáo Trình Mẫu",
            document_authors="Nguyễn Văn A",
            publisher_info="NXB Khoa Học 2026",
        )
        self.assertGreaterEqual(len(manifest.units), 3)
        self.assertEqual(manifest.units[0].pdf_page_start, 1)
        self.assertEqual(manifest.units[-1].pdf_page_end, 180)

        split_unit_in_manifest(manifest, manifest.units[0].unit_id, 25)
        self.assertEqual(manifest.units[0].pdf_page_end, 24)
        self.assertEqual(manifest.units[1].pdf_page_start, 25)

        merge_units_in_manifest(manifest, manifest.units[0].unit_id, manifest.units[1].unit_id)
        self.assertEqual(manifest.units[0].pdf_page_start, 1)
        self.assertEqual(manifest.units[0].pdf_page_end, 50)

        with tempfile.TemporaryDirectory() as td:
            mpath = Path(td) / "manifest.json"
            save_manifest(manifest, mpath)
            loaded = load_manifest(mpath)
            self.assertEqual(loaded.document_title, "Giáo Trình Mẫu")
            self.assertEqual(len(loaded.units), len(manifest.units))

            zip_path = package_source_code_zip(
                Path(__file__).resolve().parent.parent / "src" / "karius_academic_system" / "digitizer",
                Path(td) / "src.zip",
            )
            self.assertTrue(zip_path.exists())
            with zipfile.ZipFile(zip_path, "r") as zf:
                names = zf.namelist()
                self.assertTrue(any(n.endswith("docx_builder.py") for n in names))
                self.assertFalse(any("__pycache__" in n for n in names))

    def test_drive_id_extraction_ignores_long_quoted_folder_names(self) -> None:
        sample_out = "Created folder '02_Ban_Tong_Hop_Hoan_Chinh' (ID: 1AbCdEfGhIjKlMnOpQrStUvWxYz012345)"
        self.assertEqual(_extract_drive_id(sample_out), "1AbCdEfGhIjKlMnOpQrStUvWxYz012345")
        self.assertEqual(
            normalize_drive_folder_ref("https://drive.google.com/drive/folders/1AbCdEfGhIjKlMnOpQrStUvWxYz012345?usp=sharing"),
            "1AbCdEfGhIjKlMnOpQrStUvWxYz012345",
        )


class TestDocxBuilderAndKasSoHoaCLI(unittest.TestCase):
    def test_docx_ooxml_builder_and_full_cli_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            img_file = root / "figure.png"
            im = Image.new("RGB", (240, 140), color=(240, 240, 250))
            draw = ImageDraw.Draw(im)
            draw.rectangle([10, 10, 230, 130], outline=(20, 40, 90), width=3)
            im.save(img_file, format="PNG")

            prof = SourceProfile(
                source_path=str(root / "input.md"),
                original_name="input.md",
                detected_format="markdown",
                total_pages=1,
            )
            unit = ContentUnit(
                unit_id="unit_01",
                order=1,
                title="Đơn vị 01 — Chương 1",
                pdf_page_start=1,
                pdf_page_end=1,
                printed_page_start=5,
                printed_page_end=12,
            )
            manifest = PipelineManifest(
                project_id="demo_proj",
                document_title="ĐẠI CƯƠNG TRIẾT HỌC",
                document_authors="Tập thể tác giả",
                publisher_info="NXB Đại Học 2026",
                source_profile=prof,
                units=[unit],
            )
            blocks = [
                DocumentBlock(block_type="heading_1", text="CHƯƠNG 1. KHÁI LUẬN TRIẾT HỌC", source_page_start=1, printed_page_start=5),
                DocumentBlock(block_type="heading_2", text="1. Nguồn gốc nhận thức và xã hội", source_page_start=1, printed_page_start=6),
                DocumentBlock(block_type="heading_3", text="1.1. Tư duy trừu tượng cổ đại", source_page_start=1, printed_page_start=7),
                DocumentBlock(
                    block_type="paragraph",
                    text="Triết học ra đời ở cả phương Đông và phương Tây khoảng thế kỷ VIII đến thế kỷ VI trước Công nguyên.",
                    source_page_start=1,
                ),
                DocumentBlock(
                    block_type="footnote",
                    text="(1) Xem thêm: Tuyển tập danh ngôn triết học Hy Lạp cổ đại, tr. 42.",
                    source_page_start=1,
                ),
                DocumentBlock(
                    block_type="table",
                    source_page_start=1,
                    table_data=TableData(
                        table_id="t1",
                        source_page=1,
                        rows=[["Thuật ngữ", "Ý nghĩa"], ["Logos", "Quy luật / Lý tính"], ["Episteme", "Tri thức chân thực"]],
                        caption="Bảng 1: Thuật ngữ Hy Lạp cổ",
                    ),
                ),
                DocumentBlock(
                    block_type="media",
                    source_page_start=1,
                    media_asset=MediaAsset(
                        asset_id="m1",
                        kind="diagram",
                        source_page=1,
                        image_path=str(img_file),
                        width_px=240,
                        height_px=140,
                        caption="Hình 1: Sơ đồ minh họa",
                    ),
                ),
            ]
            unit_docx = root / "unit_01.docx"
            build_unit_docx(manifest, unit, blocks, unit_docx)
            integrity = verify_docx_integrity(unit_docx)
            self.assertTrue(integrity["docx_exists"])
            self.assertTrue(integrity["times_new_roman_verified"])
            self.assertTrue(integrity["toc_field_verified"])
            self.assertGreaterEqual(len(integrity["embedded_media_files"]), 1)
            self.assertGreaterEqual(integrity["table_objects"], 1)

            # Verify DOCX can also be ingested back by intake_router!
            re_extracted = extract_blocks_from_non_pdf(unit_docx, root / "re_media")
            self.assertTrue(any("KHÁI LUẬN TRIẾT HỌC" in b.text for b in re_extracted))
            self.assertTrue(any(b.block_type == "table" for b in re_extracted))

            # End-to-end CLI test via `kas so-hoa`
            src_html = root / "source_doc.html"
            src_html.write_text(
                """<html><body>
                <h1>CHƯƠNG 1. BẢN THỂ LUẬN</h1>
                <h2>1. Khái niệm Bản thể</h2>
                <p>Nội dung chi tiết không rút gọn với đầy đủ thuật ngữ tiếng Pháp, Đức, Hy Lạp (être, Sein, οὐσία).</p>
                </body></html>""",
                encoding="utf-8",
            )
            work_dir = root / "cli_work"

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc_ins = kas_main(["so-hoa", "inspect", str(src_html)])
            self.assertEqual(rc_ins, 0)
            self.assertEqual(json.loads(buf.getvalue())["detected_format"], "html")

            with redirect_stdout(io.StringIO()):
                self.assertEqual(
                    kas_main(
                        [
                            "so-hoa",
                            "plan",
                            "--input",
                            str(src_html),
                            "--work-dir",
                            str(work_dir),
                            "--title",
                            "Chuyên Khảo Bản Thể Luận",
                            "--authors",
                            "Karius Academic",
                        ]
                    ),
                    0,
                )
                self.assertEqual(
                    kas_main(["so-hoa", "process-unit", "--work-dir", str(work_dir), "--unit-id", "unit_01", "--no-upload"]),
                    0,
                )
                self.assertEqual(
                    kas_main(["so-hoa", "reaudit-unit", "--work-dir", str(work_dir), "--unit-id", "unit_01", "--no-upload"]),
                    0,
                )
                self.assertEqual(
                    kas_main(["so-hoa", "confirm-unit", "--work-dir", str(work_dir), "--unit-id", "unit_01"]),
                    0,
                )
                # Without --confirmed should return non-zero
                self.assertNotEqual(
                    kas_main(["so-hoa", "assemble-master", "--work-dir", str(work_dir), "--no-upload"]),
                    0,
                )
                self.assertEqual(
                    kas_main(["so-hoa", "assemble-master", "--work-dir", str(work_dir), "--confirmed", "--no-upload"]),
                    0,
                )
                self.assertEqual(
                    kas_main(["digitize", "sync-code", "--work-dir", str(work_dir), "--no-upload"]),
                    0,
                )

            final_manifest = load_manifest(work_dir / "manifest.json")
            master_path = Path(final_manifest.master_docx_path)
            self.assertTrue(master_path.exists())
            master_integrity = verify_docx_integrity(master_path)
            self.assertTrue(master_integrity["docx_exists"])
            self.assertTrue(master_integrity["times_new_roman_verified"])

            # Verify styles.xml explicitly declares Times New Roman
            with zipfile.ZipFile(master_path, "r") as zf:
                styles_root = ET.fromstring(zf.read("word/styles.xml"))
                self.assertIn("Times New Roman", ET.tostring(styles_root, encoding="unicode"))

            # Direct assemble_master_docx verification on multi-unit manifest
            unit.output_json_blocks_path = str(root / "u1_blocks.json")
            Path(unit.output_json_blocks_path).write_text(
                json.dumps([b.to_dict() for b in blocks], ensure_ascii=False),
                encoding="utf-8",
            )
            unit.qa_report = UnitQAReport(
                unit_id="unit_01",
                pages_expected=1,
                pages_processed=1,
                raw_ocr_chars=120,
                normalized_chars=120,
                word_count=25,
                paragraph_count=2,
                heading_count=3,
                footnote_count=1,
                media_count=1,
                table_count=1,
                avg_ocr_confidence=98.5,
                low_confidence_repaired=0,
                orthographic_fixes_count=0,
                char_retention_ratio=1.0,
            )
            direct_master = root / "direct_master.docx"
            assemble_master_docx(manifest, direct_master)
            self.assertTrue(verify_docx_integrity(direct_master)["docx_exists"])


if __name__ == "__main__":
    unittest.main()
