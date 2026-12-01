"""Bộ kiểm thử tích hợp toàn diện KAS Digitizer Studio trong lõi Karius Academic System (`studio/`).

Bao phủ:
1. Canonical IR v2 (`CanonicalDocument`), tương thích KAS legacy `digitizer` & PR #33 `textlayer`, chuẩn hóa Unicode/SymbolMT/OCR/ASR.
2. Thị giác máy tính: tiền xử lý ảnh, tẩy dòng kẻ vở viết tay (HTR), tách dòng, OCR 2 cột, mock Vision-LLM OCR/HTR.
3. Âm thanh & Media: WAV VAD thuần Python, gỡ băng + diarization + SRT/VTT, phân tích ảnh pHash/dHash, đồng bộ bài giảng Video Slide + Audio.
4. Công cụ xây dựng tài liệu thuần Python/OOXML: Word `.docx` (4 preset + footnotes), PDF `.pdf` Unicode TTF + Searchable PDF, PowerPoint `.pptx` (4 theme + Speaker Notes), Markdown/HTML/SRT/VTT.
5. Tích hợp sâu vào KAS: CLI `kas studio`, 7 công cụ MCP `kas_studio_*`, tuyến REST `/api/studio/*` (Route-Parity `routes_v2`) và tác vụ nền `studio-pipeline`.
"""

from __future__ import annotations

import json
import math
import struct
import wave
import zipfile
from pathlib import Path
from typing import Any, Dict

from PIL import Image, ImageDraw

from karius_academic_system.ai.tools import execute_agent_tool, get_agent_tool_schemas
from karius_academic_system.cli.main import main as kas_cli_main
from karius_academic_system.studio.audio.processor import analyze_audio_file, detect_speech_segments_wav, plan_audio_chunks
from karius_academic_system.studio.audio.transcriber import diarize_segments, parse_srt_or_vtt, transcribe_audio_file
from karius_academic_system.studio.builders import (
    DOCX_THEMES,
    PPTX_THEMES,
    build_docx,
    build_html,
    build_markdown,
    build_pdf,
    build_pptx,
    build_searchable_pdf,
    build_subtitles,
    export_document,
    verify_docx,
    verify_pdf,
    verify_pptx,
)
from karius_academic_system.studio.core.ir import (
    BlockType,
    CanonicalDocument,
    DocBlock,
    DocumentMetadata,
    FootnoteItem,
    InlineRun,
    MediaAsset,
    SlideHint,
    TableData,
    TranscriptSegment,
)
from karius_academic_system.studio.core.normalizer import map_symbol_pua, normalize_document, normalize_text, normalize_v6_filename
from karius_academic_system.studio.media.image_analyzer import analyze_image_file, find_visual_duplicates, images_report_to_document
from karius_academic_system.studio.media.video_analyzer import align_slides_and_transcript, build_contact_sheet, deduplicate_slide_frames
from karius_academic_system.studio.pipelines.qa import audit_canonical_document
from karius_academic_system.studio.pipelines.studio import ingest_to_canonical, run_studio_pipeline
from karius_academic_system.studio.vision.htr import estimate_handwriting_probability, recognize_handwriting
from karius_academic_system.studio.vision.ocr import OCRBox, detect_columns_and_sort_boxes, ocr_image_to_document, parse_tesseract_tsv
from karius_academic_system.studio.vision.preprocess import preprocess_document_image, remove_ruled_lines, segment_handwriting_lines
from karius_academic_system.studio.vision.vision_llm import VisionLLMClient, VisionLLMConfig
from karius_academic_system.web import routes_v2


def _make_notebook_image(path: Path) -> Path:
    img = Image.new("RGB", (800, 420), (252, 250, 244))
    draw = ImageDraw.Draw(img)
    for y in range(60, 400, 45):
        draw.line([(20, y), (780, y)], fill=(150, 175, 205), width=2)
    for y0 in (42, 87, 132, 177):
        for x in range(80, 620, 28):
            draw.line([(x, y0), (x + 12, y0 + 22), (x + 22, y0 + 4)], fill=(20, 45, 160), width=3)
    img.save(path, format="PNG")
    return path


def _make_speech_wav(path: Path) -> Path:
    sr = 8000
    frames = bytearray()
    for i in range(int(sr * 4.0)):
        t = i / float(sr)
        val = int(16000 * math.sin(2.0 * math.pi * 440.0 * t)) if ((0.5 <= t <= 1.5) or (2.3 <= t <= 3.4)) else 0
        frames.extend(struct.pack("<h", val))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(frames))
    return path


def _make_rich_doc(img_path: Path) -> CanonicalDocument:
    return CanonicalDocument(
        metadata=DocumentMetadata(
            title="Báo cáo Số hóa & Chuẩn hóa KAS Studio",
            subtitle="Word, PDF Unicode & PowerPoint thuần Python",
            authors=["Nguyễn Minh Anh"],
            organization="Karius Academic System",
            date="2026-12-01",
            language="vi",
        ),
        blocks=[
            DocBlock(block_type=BlockType.HEADING_1, text="Chương 1. Số hóa Đa phương thức"),
            DocBlock(
                block_type=BlockType.PARAGRAPH,
                text="Hỗ trợ tiếng Việt có dấu (ă â đ ê ô ơ ư ế ề ể ễ ệ) và chú thích.",
                runs=[
                    InlineRun(text="Hỗ trợ "),
                    InlineRun(text="tiếng Việt có dấu", bold=True),
                    InlineRun(text=" (ă â đ ê ô ơ ư ế ề ể ễ ệ) với "),
                    InlineRun(text="CanonicalDocument", code=True),
                    InlineRun(text="[1]", superscript=True, footnote_ref="1"),
                    InlineRun(text="."),
                ],
            ),
            DocBlock(block_type=BlockType.CALLOUT, callout_kind="tip", text="Tương thích 100% Windows 11 SAC, Linux & Android."),
            DocBlock(block_type=BlockType.HEADING_2, text="1.1. Bảng chuẩn hóa", slide_hint=SlideHint(speaker_notes="Ghi chú thuyết trình KAS.")),
            DocBlock(
                block_type=BlockType.TABLE,
                table_data=TableData(
                    table_id="t1",
                    caption="Tổng hợp định dạng xuất",
                    rows=[
                        ["Định dạng", "Kiến trúc", "Tiếng Việt"],
                        ["DOCX", "OOXML", "Times New Roman"],
                        ["PDF", "Type0 TTF", "Unicode + Bookmarks"],
                        ["PPTX", "PresentationML", "16:9 + Notes"],
                    ],
                ),
            ),
            DocBlock(block_type=BlockType.MEDIA, media_asset=MediaAsset(asset_id="m1", image_path=str(img_path), caption="Minh họa KAS")),
            DocBlock(block_type=BlockType.EQUATION, text="F1 = 2 * P * R / (P + R)"),
            DocBlock(block_type=BlockType.CODE, language="python", text='print("KAS Studio")'),
            DocBlock(block_type=BlockType.TRANSCRIPT_TURN, speaker="Giảng viên", timestamp_start=10.0, timestamp_end=22.0, text="Tổng kết quy trình chuẩn hóa."),
        ],
        footnotes=[FootnoteItem(footnote_id="1", text="Tài liệu học thuật KAS v2.5.")],
        transcript_segments=[TranscriptSegment(10.0, 22.0, "Tổng kết quy trình chuẩn hóa.", speaker="Giảng viên")],
    )


def test_studio_ir_normalizer_and_compatibility(tmp_path: Path) -> None:
    mapped, cnt = map_symbol_pua("Công thức \uf061 \uf0a3 \uf062")
    assert cnt == 3 and "α" in mapped and "≤" in mapped
    cleaned, stats = normalize_text("Vấn để nghiên cửu triểt học. nhưng con ngưởi cần biết.", mode="ocr")
    assert "Vấn đề nghiên cứu triết học, nhưng con người" in cleaned and stats["total"] >= 4
    assert normalize_v6_filename("Bài: 01 / Mở đầu", author="A", year="2026", ext="pdf") == "Bài 01 Mở đầu - A - 2026.pdf"

    doc = CanonicalDocument.from_markdown("# Mở đầu\n\nNội dung **đậm** và `code`.\n")
    saved = doc.save(tmp_path / "ir.kasdoc.json")
    assert CanonicalDocument.load(saved).metadata.title == "Mở đầu"
    legacy = doc.to_kas_legacy_blocks()
    assert len(CanonicalDocument.from_kas_legacy_blocks(legacy).blocks) == len(doc.blocks)

    doc_n, rep = normalize_document(CanonicalDocument(blocks=[DocBlock(text="Lịch sữ và hệ thổng.")]), mode="ocr")
    assert "Lịch sử và hệ thống." in doc_n.blocks[0].text and rep.orthographic_fixes >= 2


def test_studio_vision_ocr_and_htr(tmp_path: Path) -> None:
    nb = _make_notebook_image(tmp_path / "nb.png")
    assert estimate_handwriting_probability(nb) >= 0.65
    with Image.open(nb) as im:
        _, removed = remove_ruled_lines(im.convert("L"))
        assert removed >= 4
    prep = preprocess_document_image(nb, mode="handwriting", output_path=tmp_path / "clean.png", segment_lines=True)
    assert prep.ruled_lines_removed >= 4 and len(segment_handwriting_lines(prep.enhanced_image)) >= 3

    tsv = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n5\t1\t1\t1\t1\t1\t10\t10\t50\t20\t95\tKAS\n"
    words, lines = parse_tesseract_tsv(tsv)
    assert len(words) == 1 and lines[0].text == "KAS"

    mixed = [
        OCRBox("BANNER", 100, 20, 800, 30, 98.0),
        OCRBox("R1", 560, 100, 350, 20, 95.0),
        OCRBox("L1", 60, 100, 350, 20, 95.0),
        OCRBox("R2", 560, 140, 350, 20, 95.0),
        OCRBox("L2", 60, 140, 350, 20, 95.0),
        OCRBox("R3", 560, 180, 350, 20, 95.0),
        OCRBox("L3", 60, 180, 350, 20, 95.0),
    ]
    ordered, cols = detect_columns_and_sort_boxes(mixed, 1000)
    assert cols == 2 and [b.text for b in ordered] == ["BANNER", "L1", "L2", "L3", "R1", "R2", "R3"]

    def fake_gemini(url: str, headers: Dict[str, str], payload: Dict[str, Any], timeout: int) -> Dict[str, Any]:
        return {"candidates": [{"content": {"parts": [{"text": "Ghi chép triểt học về [?nhận_thức]"}]}}]}

    client = VisionLLMClient(VisionLLMConfig(provider="gemini", api_key="k"), transport=fake_gemini)
    ocr_doc, _ = ocr_image_to_document(nb, engine="vision_llm", vision_client=client)
    assert "triết học" in ocr_doc.plain_text()
    htr_doc, htr_pages = recognize_handwriting(nb, engine="vision_llm", vision_client=client)
    assert "triết học" in htr_doc.plain_text() and len(htr_pages[0].review_queue) == 1


def test_studio_audio_media_and_lecture_sync(tmp_path: Path) -> None:
    wav_p = _make_speech_wav(tmp_path / "audio.wav")
    ivs, metrics = detect_speech_segments_wav(wav_p)
    assert len(ivs) == 2 and metrics["duration_sec"] == 4.0
    assert analyze_audio_file(wav_p).status == "ok"
    assert len(plan_audio_chunks(ivs, 4.0, max_chunk_sec=2.0)) == 2

    srt_p = tmp_path / "lec.srt"
    srt_p.write_text("1\n00:00:01,000 --> 00:00:05,000\nGiảng viên: Giới thiệu hệ thổng.\n", encoding="utf-8")
    assert len(parse_srt_or_vtt(srt_p.read_text(encoding="utf-8"))) == 1
    doc_tr, tr = transcribe_audio_file(srt_p)
    assert tr.engine_used == "subtitle_srt" and "hệ thống" in doc_tr.plain_text()
    assert diarize_segments([TranscriptSegment(0.0, 2.0, "Hỏi?"), TranscriptSegment(5.0, 7.0, "Đáp.")])[1].speaker == "Diễn giả 2"

    im1 = Image.new("RGB", (640, 360), (20, 45, 90))
    ImageDraw.Draw(im1).rectangle([40, 40, 580, 160], fill=(240, 200, 40))
    p1 = tmp_path / "s1.png"
    p2 = tmp_path / "s1_small.jpg"
    im1.save(p1)
    im1.resize((320, 180)).save(p2, format="JPEG")
    im3 = Image.new("RGB", (640, 360), (245, 240, 230))
    ImageDraw.Draw(im3).ellipse([200, 40, 440, 320], fill=(180, 40, 40))
    p3 = tmp_path / "s2.png"
    im3.save(p3)

    r1, r2, r3 = analyze_image_file(p1), analyze_image_file(p2), analyze_image_file(p3)
    assert len(find_visual_duplicates([r1, r2, r3], max_hamming=8)["visual_duplicate_groups"]) == 1
    assert images_report_to_document([r1, r3]).word_count() > 10

    slides = deduplicate_slide_frames([(0.0, p1), (10.0, p2), (25.0, p3)], total_duration_sec=40.0)
    assert len(slides) == 2
    cs = build_contact_sheet(slides, tmp_path / "cs.jpg")
    assert cs is not None and cs.is_file()
    lec_doc = align_slides_and_transcript(slides, [TranscriptSegment(3.0, 12.0, "Slide 1 text", speaker="GV")])
    assert lec_doc.metadata.source_type == "video_lecture_notes"


def test_studio_builders_docx_pdf_pptx_and_markup(tmp_path: Path) -> None:
    img_p = _make_notebook_image(tmp_path / "fig.png")
    doc = _make_rich_doc(img_p)

    for preset in DOCX_THEMES:
        dx = build_docx(doc, tmp_path / f"d_{preset}.docx", preset=preset)
        chk = verify_docx(dx)
        assert chk["ok"] is True and chk["has_footnotes"] is True and chk["media_files"] == 1

    pdf_p = build_pdf(doc, tmp_path / "out.pdf", engine="pure")
    pchk = verify_pdf(pdf_p)
    assert pchk["ok"] is True and pchk["has_unicode_font"] is True and pchk["has_bookmarks"] is True

    spdf = build_searchable_pdf([(img_p, [OCRBox("Tiếng", 20, 20, 40, 18), OCRBox("Việt", 70, 20, 40, 18)])], tmp_path / "search.pdf")
    assert verify_pdf(spdf)["ok"] is True

    for theme in PPTX_THEMES:
        pp = build_pptx(doc, tmp_path / f"p_{theme}.pptx", theme=theme)
        c = verify_pptx(pp)
        assert c["ok"] is True and c["slides"] >= 4 and c["notes_slides"] >= 1
        with zipfile.ZipFile(pp, "r") as zf:
            assert any(n.startswith("ppt/media/") for n in zf.namelist())

    assert build_markdown(doc, tmp_path / "out.md").is_file()
    assert "data:image/png;base64," in build_html(doc, tmp_path / "out.html").read_text(encoding="utf-8")
    assert build_subtitles(doc, tmp_path / "out.srt", fmt="srt").is_file()
    assert export_document(doc, tmp_path / "u.vtt").read_text(encoding="utf-8").startswith("WEBVTT")


def test_kas_native_cli_mcp_and_routes_v2_integration(tmp_path: Path, capsys) -> None:
    md_p = tmp_path / "input.md"
    md_p.write_text("# Bài nghiên cứu KAS\n\nNội dung triểt học và nghiên cửu.\n", encoding="utf-8")

    # 1. Pipeline end-to-end + đọc ngược DOCX/PPTX
    res = run_studio_pipeline(md_p, tmp_path / "pipe", formats=("docx", "pdf", "pptx", "md"))
    assert res.qa_report is not None and res.qa_report.passed is True
    assert "nghiên cứu" in ingest_to_canonical(Path(res.outputs["docx"]))[0].plain_text()

    # 2. CLI `kas studio` & bí danh tiếng Việt `kas xuong-so-hoa`
    assert kas_cli_main(["studio", "engines"]) == 0
    assert "recommended" in json.loads(capsys.readouterr().out)
    out_pptx = tmp_path / "cli_out.pptx"
    assert kas_cli_main(["xuong-so-hoa", "build", str(md_p), "-o", str(out_pptx), "--theme", "dark_tech"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True and out_pptx.is_file()

    # 3. 7 Công cụ MCP chuẩn 2026-07-28 tích hợp trong `ai/tools.py`
    tool_names = {t["name"] for t in get_agent_tool_schemas()}
    for expected in (
        "kas_studio_engines",
        "kas_studio_ocr",
        "kas_studio_htr",
        "kas_studio_transcribe",
        "kas_studio_analyze_media",
        "kas_studio_build_document",
        "kas_studio_pipeline",
    ):
        assert expected in tool_names

    assert execute_agent_tool("kas_studio_engines", {})["ok"] is True
    out_pdf = tmp_path / "mcp_out.pdf"
    mcp_res = execute_agent_tool("kas_studio_build_document", {"source_path": str(md_p), "output_path": str(out_pdf)})
    assert mcp_res["ok"] is True and out_pdf.is_file()

    # 4. Tuyến Web API `/api/studio/*` qua `routes_v2` (dùng chung FastAPI & stdlib-http) + JobKind
    assert "studio-pipeline" in routes_v2.JOB_KINDS
    m_eng = routes_v2.match("GET", "/api/studio/engines")
    assert m_eng is not None
    status, payload = routes_v2.dispatch(m_eng[0], m_eng[1], {}, {})
    assert status == 200 and payload["ok"] is True and "pptx" in payload["formats"]

    m_bld = routes_v2.match("POST", "/api/studio/build")
    assert m_bld is not None
    out_dx = tmp_path / "api_out.docx"
    st_b, pay_b = routes_v2.dispatch(m_bld[0], m_bld[1], {}, {"source_path": str(md_p), "output_path": str(out_dx)})
    assert st_b == 200 and pay_b["ok"] is True and out_dx.is_file()

    qa = audit_canonical_document(CanonicalDocument.from_markdown("# OK\n\nNội dung chuẩn."), artifact_paths=[out_dx, out_pdf, out_pptx])
    assert qa.passed is True
