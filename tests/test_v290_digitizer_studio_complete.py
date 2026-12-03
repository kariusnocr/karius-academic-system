"""Bộ kiểm thử toàn diện cho KAS v2.9.0 — KAS Digitizer Studio Complete:
1. Lõi Vision/Audio/Media v2:
   - Tiền xử lý tăng tốc NumPy (và fallback Pillow), tự chỉnh nghiêng `estimate_skew_angle` / `deskew_image`,
     trích xuất vùng hình minh họa `extract_figure_regions`.
   - OCR phát hiện công thức `is_equation_line`, tái tạo bảng `detect_table_blocks`, hậu kiểm lai Hybrid Vision-LLM `verify_low_confidence_blocks`.
   - HTR Review Loop (`extract_review_queue` + `apply_review_corrections`) & Từ điển sửa lỗi cá nhân bền vững `PersonalLexicon`.
   - Audio WAV VAD Auto-Chunking (`slice_audio_chunks`) & ghép nối offset mốc thời gian trên API dài.
2. Bộ Xây dựng & Xuất bản Đa định dạng v2:
   - Word `.docx` & PDF `.pdf` (kể cả chế độ không có phông TTF hệ thống — xác minh không còn `UnicodeEncodeError`,
     kèm Watermark chéo, Header/Footer động, mục Tài liệu tham khảo Bibliography).
   - EPUB 3.3 thuần Python (`build_epub` + `verify_epub`).
   - LaTeX Học thuật + BibTeX (`build_latex` 3 mẫu `article_vn`/`thesis_vn`/`beamer` + `verify_latex`).
   - KAS Second Brain Exporter (`export_to_second_brain`: MOC + chương `[[Wikilinks]]` + FSRS Flashcards + JSON Canvas 1.0 + SQLite DB sync).
3. Batch & Checkpoint Engine (`StudioProjectManager`) + Hợp nhất `digitizer/` (`studio_bridge.py`):
   - Dự án hàng loạt đa luồng có checkpoint/resume (bỏ qua mục đã hoàn thành), tạm dừng/tiếp tục, hợp nhất bản hoàn chỉnh.
   - Dự án sách dài cuốn chiếu (`create_rolling_book_project`, `split_unit`, `merge_units`).
   - Cầu nối `digitizer/studio_bridge.py`: đọc `manifest.json` cũ → `StudioProject` & xuất đa định dạng.
4. Route Parity FastAPI ↔ `stdlib-http` (19 tuyến `/api/studio/*`), HTTP live (`upload`, `preview-image`, `document`, `review/apply`,
   `lexicon`, `projects`, `projects/run`, `export-brain`), JobKind `studio-batch`, CLI `kas studio`, 11 công cụ MCP `2026-07-28`,
   và toàn vẹn DOM ID / Service Worker / CSS (`digitizer_studio.js` ↔ `index.html`).
"""

from __future__ import annotations

import base64
import io
import json
import math
import os
import re
import socket
import struct
import tempfile
import unittest
import urllib.error
import urllib.request
import wave
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from unittest import mock

from PIL import Image, ImageDraw

from karius_academic_system import core as sc
from karius_academic_system.ai.mcp_server import handle_mcp_jsonrpc
from karius_academic_system.ai.tools import execute_agent_tool, get_agent_tool_schemas
from karius_academic_system.cli.main import main as cli_main
from karius_academic_system.digitizer.models import ContentUnit, DocumentBlock, PipelineManifest, SourceProfile
from karius_academic_system.digitizer.studio_bridge import (
    export_digitizer_manifest_multiformat,
    load_digitizer_unit_as_canonical,
    manifest_to_studio_project,
)
from karius_academic_system.digitizer.toc_planner import save_manifest
from karius_academic_system.studio.audio.processor import detect_speech_segments_wav, plan_audio_chunks, slice_audio_chunks
from karius_academic_system.studio.audio.transcriber import transcribe_audio_file
from karius_academic_system.studio.builders import (
    build_docx,
    build_epub,
    build_latex,
    build_pdf,
    export_document,
    export_to_second_brain,
    verify_docx,
    verify_epub,
    verify_latex,
    verify_pdf,
)
from karius_academic_system.studio.core.ir import (
    BlockType,
    CanonicalDocument,
    DocBlock,
    DocumentMetadata,
    FootnoteItem,
    InlineRun,
    MediaAsset,
    TableData,
)
from karius_academic_system.studio.core.normalizer import PersonalLexicon, normalize_document
from karius_academic_system.studio.pipelines.project import StudioProjectManager
from karius_academic_system.studio.pipelines.qa import audit_canonical_document
from karius_academic_system.studio.pipelines.studio import run_studio_pipeline
from karius_academic_system.studio.vision.htr import apply_review_corrections, extract_review_queue
from karius_academic_system.studio.vision.ocr import (
    OCRBox,
    detect_table_blocks,
    is_equation_line,
    verify_low_confidence_blocks,
)
from karius_academic_system.studio.vision.preprocess import (
    deskew_image,
    estimate_skew_angle,
    extract_figure_regions,
    preprocess_document_image,
)
from karius_academic_system.studio.vision.vision_llm import VisionLLMClient, VisionLLMConfig
from karius_academic_system.web import routes_v2
from karius_academic_system.web.app import create_app, start_embedded_server
from karius_academic_system.web.routes_studio import build_studio_routes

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


def _make_sample_doc(img_path: Path) -> CanonicalDocument:
    return CanonicalDocument(
        metadata=DocumentMetadata(
            title="Nghiên cứu Số hóa Học thuật KAS v2.9",
            subtitle="EPUB 3, LaTeX, PDF Watermark & Second Brain",
            authors=["Nguyễn Minh Anh", "Trần Gia Bảo"],
            organization="Karius Academic System",
            date="2026-12-03",
            language="vi",
            tags=["so-hoa", "triet-hoc"],
            extra={
                "citations": [
                    "Kant, I. (1781). Kritik der reinen Vernunft. Riga: Johann Friedrich Hartknoch.",
                    "Karius Academic System. (2026). KAS Digitizer Studio Technical Specification v2.9.",
                ]
            },
        ),
        blocks=[
            DocBlock(block_type=BlockType.HEADING_1, text="Chương 1. Nền tảng Lý luận"),
            DocBlock(
                block_type=BlockType.PARAGRAPH,
                text="Số hóa học thuật là quá trình chuyển đổi tri thức từ ấn phẩm vật lý sang dữ liệu có cấu trúc.",
                runs=[
                    InlineRun(text="Số hóa học thuật là quá trình chuyển đổi tri thức sang "),
                    InlineRun(text="Canonical IR v2", bold=True),
                    InlineRun(text="[1]", superscript=True, footnote_ref="1"),
                    InlineRun(text="."),
                ],
            ),
            DocBlock(block_type=BlockType.CALLOUT, callout_kind="important", text="Luôn giữ dấu tiếng Việt NFC chuẩn và kiểm định đầu ra."),
            DocBlock(block_type=BlockType.EQUATION, text=r"E = \sum_{i=1}^{n} w_i \cdot x_i"),
            DocBlock(block_type=BlockType.HEADING_1, text="Chương 2. Kiến trúc Đa định dạng"),
            DocBlock(
                block_type=BlockType.TABLE,
                table_data=TableData(
                    table_id="t_v29",
                    caption="So sánh định dạng xuất bản Studio v2.9",
                    rows=[
                        ["Định dạng", "Chuẩn kỹ thuật", "Đặc trưng"],
                        ["EPUB 3", "OCF + XHTML5", "Mục lục động & chú thích"],
                        ["LaTeX", "XeLaTeX + BibTeX", "Bảo toàn công thức toán"],
                        ["Second Brain", "Markdown + Canvas 1.0", "Wikilinks & thẻ FSRS"],
                    ],
                ),
            ),
            DocBlock(block_type=BlockType.MEDIA, media_asset=MediaAsset(asset_id="fig1", image_path=str(img_path), caption="Sơ đồ minh họa")),
        ],
        footnotes=[FootnoteItem(footnote_id="1", text="Chuẩn dữ liệu trung gian kas.ir.v2 của KAS.")],
    )


def _make_figure_page(path: Path) -> Path:
    im = Image.new("RGB", (600, 800), (255, 255, 255))
    draw = ImageDraw.Draw(im)
    # Vẽ vài dòng chữ mảnh phía trên
    for y in (50, 75, 100):
        draw.line([(60, y), (520, y)], fill=(30, 30, 30), width=3)
    # Vẽ một biểu đồ màu đặc ruột lớn ở giữa trang
    draw.rectangle([100, 220, 480, 520], fill=(35, 95, 165), outline=(15, 36, 62), width=4)
    draw.ellipse([180, 280, 390, 460], fill=(235, 190, 45))
    im.save(path, format="PNG")
    return path


def _make_tilted_lines_image(path: Path, angle: float = 3.0) -> Path:
    im = Image.new("L", (640, 480), 255)
    draw = ImageDraw.Draw(im)
    for y in range(70, 410, 34):
        draw.rectangle([80, y, 560, y + 8], fill=20)
    tilted = im.rotate(-angle, expand=False, fillcolor=255)
    tilted.save(path, format="PNG")
    return path


def _make_long_wav(path: Path, dur_sec: float = 6.0) -> Path:
    sr = 8000
    frames = bytearray()
    for i in range(int(sr * dur_sec)):
        t = i / float(sr)
        speaking = (0.3 <= t <= 1.8) or (2.5 <= t <= 3.8) or (4.4 <= t <= 5.6)
        val = int(15000 * math.sin(2.0 * math.pi * 440.0 * t)) if speaking else 0
        frames.extend(struct.pack("<h", val))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(frames))
    return path


class _IsolatedV29Base(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.cfg_dir = self.base / "cfg"
        self.data_dir = self.base / "data"
        self.vault_dir = self.base / "vault"
        (self.vault_dir / "[01] HOC THUAT").mkdir(parents=True)
        (self.vault_dir / "[01] HOC THUAT" / "Bai_Mau.md").write_text(
            "# Chương 1. Triết học\n\nNội dung nghiên cửu và triểt học.\n\n> [!IMPORTANT]\n> Giữ chuẩn tiếng Việt NFC.\n",
            encoding="utf-8",
        )
        self._prev_env = {k: os.environ.get(k) for k in ("KAS_CONFIG_DIR", "KAS_DATA_DIR")}
        os.environ["KAS_CONFIG_DIR"] = str(self.cfg_dir)
        os.environ["KAS_DATA_DIR"] = str(self.data_dir)
        reg = sc.get_vault_registry()
        reg.add_vault(str(self.vault_dir), slug="v29-test", name="Kho v2.9", activate=True)
        sc.reload_config("v29-test")

    def tearDown(self) -> None:
        from karius_academic_system.core.job_queue import reset_job_queue

        reset_job_queue()
        for k, v in self._prev_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        sc.reload_config()
        self._tmp.cleanup()


class TestV290VisionAudioReviewAndLexicon(_IsolatedV29Base):
    def test_deskew_figures_table_equation_hybrid_and_htr_review_loop(self) -> None:
        # 1. Deskew thuần Pillow/NumPy trên ảnh bị nghiêng
        tilted_p = _make_tilted_lines_image(self.base / "tilted.png", angle=3.0)
        with Image.open(tilted_p) as im:
            est = estimate_skew_angle(im.convert("L"), max_angle=5.0, step=0.5)
            self.assertGreaterEqual(abs(est), 1.5)
            straight = deskew_image(im.convert("L"), est)
            self.assertEqual(straight.size, im.size)

        # 2. Trích xuất vùng hình minh họa
        fig_page = _make_figure_page(self.base / "fig_page.png")
        figs = extract_figure_regions(fig_page, self.base / "figs", page_number=1)
        self.assertGreaterEqual(len(figs), 1)
        self.assertTrue(Path(figs[0].image_path).is_file())
        prep = preprocess_document_image(fig_page, mode="scan", extract_figures_dir=self.base / "figs2")
        self.assertGreaterEqual(len(prep.figure_assets), 1)

        # 3. Nhận diện công thức toán & bảng biểu từ tọa độ OCRBox
        self.assertTrue(is_equation_line("F1 = 2 * P * R / (P + R)"))
        self.assertTrue(is_equation_line(r"$$\sum_{i=1}^n x_i = 1$$"))
        self.assertFalse(is_equation_line("Đây là một đoạn văn xuôi học thuật bình thường không phải công thức."))

        tbl_boxes = [
            OCRBox("Năm", 40, 100, 50, 20),
            OCRBox("Tác", 220, 100, 40, 20),
            OCRBox("giả", 265, 100, 35, 20),
            OCRBox("Điểm", 420, 100, 55, 20),
            OCRBox("2025", 40, 130, 50, 20),
            OCRBox("Nguyễn", 220, 130, 75, 20),
            OCRBox("95", 420, 130, 30, 20),
            OCRBox("2026", 40, 160, 50, 20),
            OCRBox("Trần", 220, 160, 50, 20),
            OCRBox("98", 420, 160, 30, 20),
        ]
        found_tbls = detect_table_blocks(tbl_boxes, page_num=1)
        self.assertEqual(len(found_tbls), 1)
        self.assertEqual(len(found_tbls[0][2].rows), 3)
        self.assertEqual(found_tbls[0][2].rows[0], ["Năm", "Tác giả", "Điểm"])

        # 4. Hybrid Vision-LLM Verification cho khối độ tin cậy thấp
        low_doc = CanonicalDocument(
            blocks=[
                DocBlock(text="Đoạn chuẩn rõ nét.", confidence_avg=98.0),
                DocBlock(text="Đoạn [?lỗi_dâu] mờ cần sửa.", confidence_avg=45.0, needs_review=True),
            ]
        )

        def fake_verify(url: str, headers: Dict[str, str], payload: Dict[str, Any], timeout: int) -> Dict[str, Any]:
            return {
                "candidates": [
                    {"content": {"parts": [{"text": '[{"index": 1, "text": "Đoạn lỗi dấu đã được hậu kiểm."}]'}]}}
                ]
            }

        vclient = VisionLLMClient(VisionLLMConfig(provider="gemini", api_key="test-key"), transport=fake_verify)
        hv = verify_low_confidence_blocks(low_doc, fig_page, vision_client=vclient)
        self.assertEqual(hv["repaired"], 1)
        self.assertEqual(low_doc.blocks[1].text, "Đoạn lỗi dấu đã được hậu kiểm.")
        self.assertFalse(low_doc.blocks[1].needs_review)

        # 5. HTR Review Loop + PersonalLexicon tự học bền vững
        htr_doc = CanonicalDocument(
            blocks=[
                DocBlock(text="Khái niệm [?biên_chứng] trong triết học.", confidence_avg=62.0, needs_review=True),
            ]
        )
        rq = extract_review_queue(htr_doc)
        self.assertEqual(len(rq), 1)
        self.assertEqual(rq[0]["uncertain_tokens"], ["[?biên_chứng]"])

        lex = PersonalLexicon(self.base / "lex.json")
        applied = apply_review_corrections(
            htr_doc,
            [{"block_index": 0, "text": "Khái niệm biện chứng trong triết học.", "resolved": True}],
            lexicon=lex,
            learn_lexicon=True,
        )
        self.assertEqual(applied["applied"], 1)
        self.assertEqual(applied["lexicon_learned"], 1)
        self.assertEqual(applied["remaining_review_items"], 0)
        self.assertEqual(lex.rules.get("biên_chứng"), "biện chứng")

        # Áp dụng lại từ điển đã học cho tài liệu mới
        doc2 = CanonicalDocument(blocks=[DocBlock(text="Phương pháp biên_chứng rất quan trọng.")])
        doc2, rep2 = normalize_document(doc2, mode="htr", lexicon=PersonalLexicon(self.base / "lex.json"))
        self.assertIn("biện chứng", doc2.blocks[0].text)
        self.assertGreaterEqual(rep2.orthographic_fixes, 1)

    def test_audio_wav_vad_chunking_and_offset_stitching(self) -> None:
        wav_p = _make_long_wav(self.base / "lecture_long.wav", dur_sec=6.0)
        ivs, metrics = detect_speech_segments_wav(wav_p)
        self.assertEqual(len(ivs), 3)
        ranges = plan_audio_chunks(ivs, metrics["duration_sec"], max_chunk_sec=2.5)
        self.assertGreaterEqual(len(ranges), 2)
        sliced = slice_audio_chunks(wav_p, ranges, self.base / "chunks")
        self.assertEqual(len(sliced), len(ranges))
        for _, cp in sliced:
            self.assertTrue(cp.is_file() and cp.stat().st_size > 44)

        call_count = 0

        def fake_gemini_audio(url: str, headers: Dict[str, str], payload: Dict[str, Any], timeout: int) -> Dict[str, Any]:
            nonlocal call_count
            call_count += 1
            txt = json.dumps({"segments": [{"start_sec": 0.2, "end_sec": 1.1, "speaker": "Giảng viên", "text": f"Đoạn bài giảng số {call_count}."}]})
            return {"candidates": [{"content": {"parts": [{"text": txt}]}}]}

        vc = VisionLLMClient(VisionLLMConfig(provider="gemini", api_key="k"), transport=fake_gemini_audio)
        doc, tr = transcribe_audio_file(wav_p, engine="gemini_audio", max_chunk_sec=2.5, vision_client=vc)
        self.assertGreaterEqual(call_count, 2)
        self.assertGreaterEqual(len(tr.segments), 2)
        # Đảm bảo segment thứ 2 đã được cộng offset > 2.0s
        self.assertGreater(tr.segments[-1].start_sec, 2.0)
        self.assertIn("Đoạn bài giảng số 1", doc.plain_text())


class TestV290BuildersSecondBrainBatchAndBridge(_IsolatedV29Base):
    def test_epub_latex_pdf_fallback_watermark_and_second_brain_exporter(self) -> None:
        img_p = _make_figure_page(self.base / "fig.png")
        doc = _make_sample_doc(img_p)

        # 1. Word DOCX kèm Watermark, Header/Footer & Bibliography
        dx = build_docx(
            doc,
            self.base / "out.docx",
            preset="academic_vn",
            header_text="KAS Academic Report",
            footer_text="Bản quyền KAS",
            watermark="BẢN THẢO",
        )
        dx_chk = verify_docx(dx)
        self.assertTrue(dx_chk["ok"] and dx_chk["has_footnotes"])

        # 2. PDF cả chế độ fallback KHÔNG có TTF (xác minh sửa triệt để lỗi UnicodeEncodeError!)
        with mock.patch("karius_academic_system.studio.builders.pdf_builder.find_unicode_ttf_font", return_value=None):
            pdf_no_ttf = build_pdf(
                doc,
                self.base / "out_no_ttf.pdf",
                engine="pure",
                header_text="KAS v2.9 · Header",
                footer_text="Trang {page}/{total}",
                watermark="DRAFT KAS",
            )
            pchk_fb = verify_pdf(pdf_no_ttf)
            self.assertTrue(pchk_fb["ok"] and pchk_fb["pages"] >= 2)

        # 3. EPUB 3.3 thuần Python
        ep = build_epub(doc, self.base / "book.epub")
        ep_chk = verify_epub(ep)
        self.assertTrue(ep_chk["ok"] and ep_chk["chapters"] == 2 and ep_chk["media_files"] == 1)

        # 4. LaTeX 3 mẫu + BibTeX
        for tpl in ("article_vn", "thesis_vn", "beamer"):
            tex_p = build_latex(doc, self.base / f"doc_{tpl}.tex", template=tpl)
            tchk = verify_latex(tex_p)
            self.assertTrue(tchk["ok"], f"LaTeX {tpl} lỗi: {tchk}")
            if tpl != "beamer":
                self.assertTrue(tchk["has_bib_file"])

        # 5. QA Auditor kiểm định cả EPUB & LaTeX
        qa = audit_canonical_document(doc, artifact_paths=[dx, ep, self.base / "doc_article_vn.tex"])
        self.assertTrue(qa.passed)
        self.assertTrue(qa.artifact_checks["book.epub"]["ok"])
        self.assertTrue(qa.artifact_checks["doc_article_vn.tex"]["ok"])

        # 6. KAS Second Brain Exporter (MOC + Chương Wikilinks + FSRS Flashcards + JSON Canvas 1.0 + SQLite DB)
        sb = export_to_second_brain(doc, self.base / "second_brain_out", register_in_db=True)
        self.assertTrue(sb["ok"])
        self.assertTrue(Path(sb["moc_path"]).is_file())
        self.assertEqual(len(sb["chapters"]), 2)
        self.assertTrue(Path(sb["flashcards_path"]).is_file())
        self.assertGreaterEqual(sb["flashcards_count"], 3)
        canvas_p = Path(sb["canvas_path"])
        self.assertTrue(canvas_p.is_file())
        canvas_data = json.loads(canvas_p.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(canvas_data["nodes"]), 4)
        self.assertTrue(sb["db_sync"]["registered"])
        self.assertGreaterEqual(sb["db_sync"]["notes_upserted"], 3)

        # 7. Export đa định dạng qua export_document & run_studio_pipeline
        self.assertTrue(export_document(doc, self.base / "auto.epub").is_file())
        self.assertTrue(export_document(doc, self.base / "auto.tex").is_file())
        md_in = self.vault_dir / "[01] HOC THUAT" / "Bai_Mau.md"
        pipe_res = run_studio_pipeline(md_in, self.base / "pipe_all", formats=("docx", "pdf", "epub", "tex", "second_brain"))
        self.assertTrue(pipe_res.qa_report and pipe_res.qa_report.passed)
        self.assertIn("epub", pipe_res.outputs)
        self.assertIn("tex", pipe_res.outputs)
        self.assertIn("second_brain", pipe_res.outputs)

    def test_batch_checkpoint_resume_rolling_book_and_legacy_digitizer_bridge(self) -> None:
        mgr = StudioProjectManager(self.base / "projects")
        f1 = self.base / "doc1.md"
        f2 = self.base / "doc2.md"
        f1.write_text("# Bài 1\n\nNội dung bài một.\n", encoding="utf-8")
        f2.write_text("# Bài 2\n\nNội dung bài hai.\n", encoding="utf-8")

        # 1. Batch project + tạm dừng sau mục 1 + Resume bỏ qua mục 1 từ checkpoint!
        proj = mgr.create_batch_project("Dự án Kiểm thử Batch", [f1, f2], formats=("md", "epub"))
        self.assertEqual(len(proj.items), 2)

        calls = 0

        def pause_after_first() -> bool:
            nonlocal calls
            calls += 1
            return calls >= 2  # dừng sau khi xử lý xong mục đầu tiên

        r1 = mgr.run_project(proj.project_id, resume=True, max_workers=1, cancel_check=pause_after_first)
        self.assertEqual(r1["project"]["status"], "paused")
        self.assertEqual(r1["project"]["progress"]["completed"], 1)

        r2 = mgr.run_project(proj.project_id, resume=True, max_workers=1, merge_outputs=True)
        self.assertTrue(r2["ok"])
        self.assertEqual(r2["skipped_from_checkpoint"], 1)
        self.assertEqual(r2["project"]["progress"]["completed"], 2)
        self.assertTrue(r2["merged"] and Path(r2["merged"]["outputs"]["epub"]).is_file())

        # 2. Rolling book project + split_unit + merge_units
        book_p = mgr.create_rolling_book_project("Sách Triết học 120tr", f1, max_pages_per_unit=40, total_pages_override=120)
        self.assertEqual(len(book_p.items), 3)
        split_p = mgr.split_unit(book_p.project_id, "unit_01", 21)
        self.assertEqual(len(split_p.items), 4)
        self.assertEqual(split_p.items[0].page_to, 20)
        self.assertEqual(split_p.items[1].page_from, 21)
        merged_p = mgr.merge_units(book_p.project_id, "unit_01", "unit_02")
        self.assertEqual(len(merged_p.items), 3)

        # 3. Legacy `digitizer/` bridge → `StudioProject` & xuất đa định dạng v2
        leg_dir = self.base / "legacy_book"
        (leg_dir / "blocks").mkdir(parents=True)
        b_path = leg_dir / "blocks" / "unit_01_blocks.json"
        b_path.write_text(
            json.dumps(
                [
                    DocumentBlock(block_type="heading_1", text="Chương I. Nhập môn").to_dict(),
                    DocumentBlock(block_type="paragraph", text="Nội dung kế thừa từ digitizer v1.").to_dict(),
                ],
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        manifest = PipelineManifest(
            project_id="legacy_triet_hoc",
            document_title="Giáo trình Kế thừa",
            document_authors="Tác giả A",
            publisher_info="NXB Học thuật KAS",
            source_profile=SourceProfile(source_path=str(f1), original_name="sach.pdf", detected_format="pdf_scanned", total_pages=30),
            units=[
                ContentUnit(
                    unit_id="unit_01",
                    order=1,
                    title="Chương I",
                    pdf_page_start=1,
                    pdf_page_end=30,
                    status="confirmed",
                    output_json_blocks_path=str(b_path),
                )
            ],
        )
        mp = leg_dir / "manifest.json"
        save_manifest(manifest, mp)
        ir_unit = load_digitizer_unit_as_canonical(b_path, title="Chương I")
        self.assertIn("kế thừa từ digitizer", ir_unit.plain_text())
        bridged_proj = manifest_to_studio_project(mp, manager=mgr)
        self.assertEqual(bridged_proj.status, "completed")
        exp_multi = export_digitizer_manifest_multiformat(mp, self.base / "legacy_exported", formats=("docx", "epub", "tex", "second_brain"))
        self.assertTrue(exp_multi["ok"] and Path(exp_multi["outputs"]["epub"]).is_file() and Path(exp_multi["outputs"]["tex"]).is_file())


class TestV290RoutesParityCliMcpAndWorkbenchUi(_IsolatedV29Base):
    def test_19_studio_routes_parity_and_live_http_endpoints(self) -> None:
        from fastapi.testclient import TestClient

        studio_routes = build_studio_routes(routes_v2.Route)
        self.assertGreaterEqual(len(studio_routes), 19)
        self.assertIn("studio-batch", routes_v2.JOB_KINDS)

        fa_client = TestClient(create_app())
        port = _free_port()
        _, stop_fn, engine = start_embedded_server("127.0.0.1", port, prefer_stdlib=True)
        self.assertEqual(engine, "stdlib-http")
        try:
            base = f"http://127.0.0.1:{port}"

            # 1. Parity GET /api/studio/engines & GET /api/studio/lexicon & GET /api/studio/projects
            for ep in ("/api/studio/engines", "/api/studio/lexicon", "/api/studio/projects"):
                st_s, raw_s = _http_req(f"{base}{ep}")
                r_f = fa_client.get(ep)
                self.assertEqual(st_s, 200)
                self.assertEqual(r_f.status_code, 200)
                self.assertEqual(set(json.loads(raw_s).keys()), set(r_f.json().keys()))

            # 2. Upload ảnh Base64 + Preview Image + Pipeline + Document + Review Apply + Lexicon + Batch Project + Export Brain
            img_p = _make_figure_page(self.base / "up_src.png")
            b64_img = base64.b64encode(img_p.read_bytes()).decode("ascii")
            st_u, raw_u = _http_req(f"{base}/api/studio/upload", method="POST", body={"filename": "scan_test.png", "content_base64": b64_img})
            self.assertEqual(st_u, 200)
            up_j = json.loads(raw_u)
            self.assertTrue(up_j["ok"] and Path(up_j["path"]).is_file())

            st_pv, raw_pv = _http_req(f"{base}/api/studio/preview-image?path=" + urllib.request.quote(up_j["path"], safe=""))
            self.assertEqual(st_pv, 200)
            self.assertTrue(json.loads(raw_pv)["data_uri"].startswith("data:image/png;base64,"))

            # Pipeline trên tệp trong Kho KAS (đường dẫn tương đối!)
            st_p, raw_p = _http_req(
                f"{base}/api/studio/pipeline",
                method="POST",
                body={"source_path": "[01] HOC THUAT/Bai_Mau.md", "formats": ["epub", "tex", "md"]},
            )
            self.assertEqual(st_p, 200)
            pipe_j = json.loads(raw_p)
            ir_path = pipe_j["result"]["ir_json_path"]
            self.assertTrue(Path(ir_path).is_file())

            # Đọc tài liệu + áp dụng hậu kiểm + học từ điển
            st_d, raw_d = _http_req(f"{base}/api/studio/document?path=" + urllib.request.quote(ir_path, safe=""))
            self.assertEqual(st_d, 200)
            self.assertTrue(json.loads(raw_d)["ok"])

            st_rv, raw_rv = _http_req(
                f"{base}/api/studio/review/apply",
                method="POST",
                body={"ir_path": ir_path, "corrections": [{"block_index": 0, "text": "Chương 1. Triết học Hiện đại", "resolved": True}], "reexport_formats": ["epub"]},
            )
            self.assertEqual(st_rv, 200)
            self.assertTrue(json.loads(raw_rv)["ok"])

            # Lexicon POST add & remove
            st_l, raw_l = _http_req(f"{base}/api/studio/lexicon", method="POST", body={"action": "add", "wrong": "triểt", "right": "triết"})
            self.assertEqual(st_l, 200)
            self.assertEqual(json.loads(raw_l)["lexicon"]["rules"]["triểt"], "triết")

            # Projects create & run sync
            st_pr, raw_pr = _http_req(
                f"{base}/api/studio/projects",
                method="POST",
                body={"action": "create_batch", "name": "HTTP Batch", "sources": ["[01] HOC THUAT/Bai_Mau.md"], "formats": ["md", "epub"]},
            )
            self.assertEqual(st_pr, 200)
            pid = json.loads(raw_pr)["project"]["project_id"]
            st_run, raw_run = _http_req(f"{base}/api/studio/projects/run", method="POST", body={"project_id": pid, "resume": True})
            self.assertEqual(st_run, 200)
            self.assertTrue(json.loads(raw_run)["ok"])

            # Export Second Brain
            st_eb, raw_eb = _http_req(f"{base}/api/studio/export-brain", method="POST", body={"source_path": ir_path})
            self.assertEqual(st_eb, 200)
            self.assertTrue(json.loads(raw_eb)["ok"])
        finally:
            stop_fn()

    def test_cli_11_mcp_tools_and_workbench_dom_integrity(self) -> None:
        md_src = self.vault_dir / "[01] HOC THUAT" / "Bai_Mau.md"

        # 1. CLI mới: `kas studio lexicon`, `kas studio to-brain`, `kas studio batch`, `kas studio review`
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main(["studio", "lexicon", "--add", "nghiên_cửu", "nghiên cứu"])
        self.assertEqual(rc, 0)
        self.assertTrue(json.loads(buf.getvalue())["ok"])

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main(["studio", "to-brain", str(md_src), "--out-dir", str(self.base / "cli_brain")])
        self.assertEqual(rc, 0)
        self.assertTrue(Path(json.loads(buf.getvalue())["moc_path"]).is_file())

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main(["studio", "batch", str(md_src), "--name", "CLI Batch", "--formats", "epub,tex"])
        self.assertEqual(rc, 0)
        self.assertTrue(json.loads(buf.getvalue())["ok"])

        # 2. 11 Công cụ MCP 2026-07-28 cho Digitizer Studio
        expected_mcp = {
            "kas_studio_engines",
            "kas_studio_ocr",
            "kas_studio_htr",
            "kas_studio_transcribe",
            "kas_studio_analyze_media",
            "kas_studio_build_document",
            "kas_studio_pipeline",
            "kas_studio_batch_project",
            "kas_studio_review_apply",
            "kas_studio_export_second_brain",
            "kas_studio_lexicon",
        }
        schema_names = {t["name"] for t in get_agent_tool_schemas()}
        self.assertTrue(expected_mcp.issubset(schema_names))
        mcp_list = handle_mcp_jsonrpc({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
        assert mcp_list is not None
        self.assertTrue(expected_mcp.issubset({t["name"] for t in mcp_list["result"]["tools"]}))

        self.assertTrue(execute_agent_tool("kas_studio_lexicon", {"action": "list"})["ok"])
        self.assertTrue(execute_agent_tool("kas_studio_batch_project", {"action": "list"})["ok"])
        sb_mcp = execute_agent_tool(
            "kas_studio_export_second_brain",
            {"source_path": str(md_src), "output_dir": str(self.base / "mcp_brain"), "register_in_db": True},
        )
        self.assertTrue(sb_mcp["ok"] and Path(sb_mcp["canvas_path"]).is_file())

        # 3. Toàn vẹn DOM ID, Service Worker & CSS cho Digitizer Studio Workbench
        static_dir = REPO_ROOT / "src" / "karius_academic_system" / "web" / "static"
        html = (static_dir / "index.html").read_text(encoding="utf-8")
        js = (static_dir / "js" / "digitizer_studio.js").read_text(encoding="utf-8")
        sw = (static_dir / "sw.js").read_text(encoding="utf-8")
        css = (static_dir / "styles.css").read_text(encoding="utf-8")

        html_ids = set(re.findall(r'\bid="([^"]+)"', html))
        js_ids = set(re.findall(r"getElementById\(['\"]([^'\"]+)['\"]\)", js))
        missing = js_ids - html_ids
        self.assertEqual(missing, set(), f"Thiếu DOM ID trong index.html cho digitizer_studio.js: {missing}")
        self.assertIn("/static/js/digitizer_studio.js", sw)
        self.assertIn('data-tab="studio"', html)
        self.assertIn('id="tab-studio"', html)
        for forbidden_hex in ("#6366f1", "#8b5cf6", "#a855f7", "#4f46e5"):
            self.assertNotIn(forbidden_hex, css.lower())


if __name__ == "__main__":
    unittest.main()
