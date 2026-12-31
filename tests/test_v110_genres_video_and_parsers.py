"""Comprehensive tests for KAS v1.1.0 Wave 2A: 8 Content Genres, Video/Structured Parsers, and QA Verifiers."""

from __future__ import annotations

import json
import subprocess
import unicodedata
import zipfile
from pathlib import Path
from typing import Any, List
from unittest import mock

import pytest

from karius_academic_system.studio.audio.profiles import resolve_audio_genre_profile
from karius_academic_system.studio.audio.transcriber import TranscriptionResult
from karius_academic_system.studio.core.genres import (
    CONTENT_GENRE_PROFILES,
    ContentGenreProfile,
    classify_content_genre,
    resolve_content_genre_profile,
)
from karius_academic_system.studio.core.ir import (
    BlockType,
    CanonicalDocument,
    DocBlock,
    DocumentMetadata,
    FootnoteItem,
    FormulaData,
    SlideHint,
    TableData,
    TranscriptSegment,
)
from karius_academic_system.studio.ingestors.structured_parsers import (
    parse_bibtex_file,
    parse_jupyter_ipynb,
    parse_latex_source,
    parse_legacy_ebook_or_ole,
    parse_opendocument_odp,
    parse_opendocument_ods,
    parse_opendocument_odt,
    split_multipage_tiff_frames,
)
from karius_academic_system.studio.ingestors.universal_ingestor import TimeROI
from karius_academic_system.studio.ingestors.video_ingestor import VIDEO_EXTENSIONS, ingest_video_to_canonical
from karius_academic_system.studio.pipelines.qa import (
    audit_canonical_document,
    verify_html,
    verify_markdown,
    verify_output_artifact,
    verify_subtitles,
    verify_svg,
)
from karius_academic_system.studio.pipelines.studio import (
    detect_input_kind,
    ingest_to_canonical,
    run_studio_pipeline,
)


def _write_zip(path: Path, files: dict[str, str | bytes]) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return path


# ---------------------------------------------------------------------------
# 1. 8 Content Genre Profiles & Classifier
# ---------------------------------------------------------------------------

def test_all_eight_content_genre_profiles_defined() -> None:
    expected = {
        "stem_paper_thesis",
        "humanities_monograph",
        "textbook_courseware",
        "legal_administrative",
        "literary_archival_poetry",
        "tabular_dataset_report",
        "code_notebook_spec",
        "multimedia_transcript_dossier",
    }
    assert set(CONTENT_GENRE_PROFILES.keys()) == expected
    for key, prof in CONTENT_GENRE_PROFILES.items():
        assert isinstance(prof, ContentGenreProfile)
        assert prof.genre == key
        assert isinstance(prof.preserve_hard_linebreaks, bool)
        assert isinstance(prof.archival_diplomatic, bool)
        assert isinstance(prof.protect_formulas_strict, bool)
        assert isinstance(prof.protect_code_blocks_strict, bool)
        assert isinstance(prof.bind_footnotes_strict, bool)
        assert isinstance(prof.preserve_legal_hierarchy, bool)
        assert isinstance(prof.default_docx_preset, str) and prof.default_docx_preset
        assert isinstance(prof.default_latex_template, str) and prof.default_latex_template
        assert isinstance(prof.anonymize_pii_default, bool)

    assert CONTENT_GENRE_PROFILES["legal_administrative"].preserve_legal_hierarchy is True
    assert CONTENT_GENRE_PROFILES["legal_administrative"].preserve_hard_linebreaks is True
    assert CONTENT_GENRE_PROFILES["literary_archival_poetry"].archival_diplomatic is True
    assert CONTENT_GENRE_PROFILES["multimedia_transcript_dossier"].anonymize_pii_default is True


def test_classify_all_eight_content_genres() -> None:
    doc_stem = CanonicalDocument(
        metadata=DocumentMetadata(title="Quantum Eigenvalues"),
        blocks=[
            DocBlock(BlockType.PARAGRAPH, text="Abstract: We prove Theorem 1 and give a complete Proof."),
            DocBlock(BlockType.EQUATION, text="E = mc^2", formula_data=FormulaData(raw="$$E=mc^2$$", latex="E=mc^2")),
        ],
    )
    assert classify_content_genre(doc_stem) == "stem_paper_thesis"

    doc_hum = CanonicalDocument(
        metadata=DocumentMetadata(title="Chuyên khảo Lịch sử Hán-Việt"),
        blocks=[
            DocBlock(BlockType.PARAGRAPH, text="Nghiên cứu nhân học và sử ký triều đại cổ."),
            DocBlock(BlockType.BLOCKQUOTE, text="Trích dẫn tư liệu lưu trữ thế kỷ 18."),
            DocBlock(BlockType.BLOCKQUOTE, text="Trích dẫn văn bia cổ."),
        ],
        footnotes=[FootnoteItem("1", "Chú thích 1"), FootnoteItem("2", "Chú thích 2")],
    )
    assert classify_content_genre(doc_hum) == "humanities_monograph"

    doc_course = CanonicalDocument(
        metadata=DocumentMetadata(title="Giáo trình Giải tích"),
        blocks=[
            DocBlock(BlockType.HEADING_2, text="Slide 1", slide_hint=SlideHint(speaker_notes="Nhấn mạnh ví dụ")),
            DocBlock(BlockType.CALLOUT, text="Định nghĩa đạo hàm và Ví dụ minh họa."),
            DocBlock(BlockType.CALLOUT, text="Bài tập tự luyện cuối chương."),
        ],
    )
    assert classify_content_genre(doc_course) == "textbook_courseware"

    doc_legal = CanonicalDocument(
        metadata=DocumentMetadata(title="Nghị định 30/2020/NĐ-CP"),
        blocks=[
            DocBlock(BlockType.HEADING_1, text="Chương I. QUY ĐỊNH CHUNG"),
            DocBlock(BlockType.PARAGRAPH, text="Điều 1. Phạm vi điều chỉnh. Khoản 1 quy định về công tác văn thư."),
        ],
    )
    assert classify_content_genre(doc_legal) == "legal_administrative"

    doc_lit = CanonicalDocument(
        metadata=DocumentMetadata(title="Bài thơ Mùa thu"),
        blocks=[
            DocBlock(BlockType.PARAGRAPH, text="Trời thu xanh ngắt mấy tầng cao\nCần trúc lơ phơ gió hắt hiu\nNước biếc trông như tầng khói phủ\nSong thưa để mặc bóng trăng vào"),
        ],
    )
    assert classify_content_genre(doc_lit) == "literary_archival_poetry"

    doc_tab = CanonicalDocument(
        metadata=DocumentMetadata(title="Experimental Dataset"),
        blocks=[
            DocBlock(BlockType.TABLE, table_data=TableData("t1", [["Model", "F1"], ["A", "0.91"]])),
            DocBlock(BlockType.TABLE, table_data=TableData("t2", [["Model", "Latency"], ["A", "12ms"]])),
        ],
    )
    assert classify_content_genre(doc_tab) == "tabular_dataset_report"

    doc_code = CanonicalDocument(
        metadata=DocumentMetadata(title="REST API OpenAPI Spec"),
        blocks=[
            DocBlock(BlockType.CODE, text="def compute(x: int) -> int:\n    return x * 2", language="python"),
            DocBlock(BlockType.CODE, text="class Runner:\n    pass", language="python"),
        ],
    )
    assert classify_content_genre(doc_code) == "code_notebook_spec"

    doc_mm = CanonicalDocument(
        metadata=DocumentMetadata(title="Lecture Recording"),
        blocks=[DocBlock(BlockType.TRANSCRIPT_TURN, text="Xin chào các bạn.", speaker="Giảng viên", timestamp_start=0.0, timestamp_end=3.0)],
        transcript_segments=[TranscriptSegment(0.0, 3.0, "Xin chào các bạn.", speaker="Giảng viên")],
    )
    assert classify_content_genre(doc_mm) == "multimedia_transcript_dossier"

    assert resolve_content_genre_profile("legal_administrative").default_docx_preset == "legal_vn"
    assert resolve_content_genre_profile("auto", doc=doc_hum).genre == "humanities_monograph"
    with pytest.raises(ValueError):
        resolve_content_genre_profile("unknown_genre_xyz")


# ---------------------------------------------------------------------------
# 2. OpenDocument (.odt / .ods / .odp) Real ZIP Fixtures
# ---------------------------------------------------------------------------

def test_parse_opendocument_odt_ods_odp(tmp_path: Path) -> None:
    odt_path = _write_zip(
        tmp_path / "monograph.odt",
        {
            "mimetype": "application/vnd.oasis.opendocument.text",
            "meta.xml": (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<office:document-meta xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
                'xmlns:dc="http://purl.org/dc/elements/1.1/">'
                "<office:meta><dc:title>Chuyên khảo ODT</dc:title><dc:creator>Nguyễn Văn A</dc:creator><dc:language>vi</dc:language></office:meta>"
                "</office:document-meta>"
            ),
            "content.xml": (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
                'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
                'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0">'
                "<office:body><office:text>"
                '<text:h text:outline-level="1">Chương 1: Mở đầu</text:h>'
                '<text:p>Đoạn văn có chú thích<text:note text:note-class="footnote">'
                "<text:note-citation>1</text:note-citation>"
                "<text:note-body><text:p>Tư liệu gốc năm 1945.</text:p></text:note-body>"
                "</text:note> tại đây.</text:p>"
                '<table:table table:name="BangThongKe">'
                "<table:table-row><table:table-cell><text:p>Chỉ số</text:p></table:table-cell><table:table-cell><text:p>Giá trị</text:p></table:table-cell></table:table-row>"
                "<table:table-row><table:table-cell><text:p>Độ chính xác</text:p></table:table-cell><table:table-cell><text:p>98.5%</text:p></table:table-cell></table:table-row>"
                "</table:table>"
                "</office:text></office:body></office:document-content>"
            ),
        },
    )
    assert detect_input_kind(odt_path) == "odt"
    doc_odt = parse_opendocument_odt(odt_path)
    assert doc_odt.metadata.title == "Chuyên khảo ODT"
    assert doc_odt.metadata.authors == ["Nguyễn Văn A"]
    assert any(b.block_type == BlockType.HEADING_1 and "Chương 1" in b.text for b in doc_odt.blocks)
    assert any(b.block_type == BlockType.TABLE and b.table_data and len(b.table_data.rows) == 2 for b in doc_odt.blocks)
    assert len(doc_odt.footnotes) == 1 and doc_odt.footnotes[0].footnote_id == "1"
    qa_odt = audit_canonical_document(doc_odt)
    assert qa_odt.orphan_footnotes == []

    ods_path = _write_zip(
        tmp_path / "metrics.ods",
        {
            "mimetype": "application/vnd.oasis.opendocument.spreadsheet",
            "content.xml": (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
                'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
                'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0">'
                "<office:body><office:spreadsheet>"
                '<table:table table:name="Benchmarks">'
                "<table:table-row><table:table-cell><text:p>Scale</text:p></table:table-cell><table:table-cell><text:p>Latency</text:p></table:table-cell></table:table-row>"
                '<table:table-row><table:table-cell><text:p>10k</text:p></table:table-cell><table:table-cell><text:p>20ms</text:p></table:table-cell><table:table-cell table:number-columns-repeated="500"/></table:table-row>'
                "</table:table>"
                "</office:spreadsheet></office:body></office:document-content>"
            ),
        },
    )
    assert detect_input_kind(ods_path) == "ods"
    assert parse_opendocument_ods(ods_path).metadata.source_type == "ods"
    doc_ods, kind_ods = ingest_to_canonical(ods_path)
    assert kind_ods == "ods"
    assert doc_ods.metadata.extra["content_genre"] == "tabular_dataset_report"
    tbls = [b for b in doc_ods.blocks if b.block_type == BlockType.TABLE]
    assert len(tbls) == 1 and tbls[0].table_data is not None and tbls[0].table_data.rows[1] == ["10k", "20ms"]

    odp_path = _write_zip(
        tmp_path / "lecture_slides.odp",
        {
            "mimetype": "application/vnd.oasis.opendocument.presentation",
            "content.xml": (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
                'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" '
                'xmlns:presentation="urn:oasis:names:tc:opendocument:xmlns:presentation:1.0" '
                'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">'
                "<office:body><office:presentation>"
                '<draw:page draw:name="page1">'
                "<draw:frame><draw:text-box><text:p>Tổng quan GraphRAG</text:p></draw:text-box></draw:frame>"
                "<draw:frame><draw:text-box><text:p>Kết hợp FTS5 và Personalized PageRank.</text:p></draw:text-box></draw:frame>"
                "<presentation:notes><draw:frame><draw:text-box><text:p>Giải thích kỹ hệ số damping alpha=0.15.</text:p></draw:text-box></draw:frame></presentation:notes>"
                "</draw:page>"
                "</office:presentation></office:body></office:document-content>"
            ),
        },
    )
    assert detect_input_kind(odp_path) == "odp"
    assert parse_opendocument_odp(odp_path).metadata.source_type == "odp"
    doc_odp, kind_odp = ingest_to_canonical(odp_path)
    assert kind_odp == "odp"
    assert doc_odp.metadata.extra["content_genre"] == "textbook_courseware"
    h2s = [b for b in doc_odp.blocks if b.block_type == BlockType.HEADING_2]
    assert len(h2s) == 1 and h2s[0].text == "Tổng quan GraphRAG"
    assert h2s[0].slide_hint is not None and "alpha=0.15" in h2s[0].slide_hint.speaker_notes


# ---------------------------------------------------------------------------
# 3. Jupyter Notebook (.ipynb), LaTeX (.tex), BibTeX (.bib), Legacy & TIFF
# ---------------------------------------------------------------------------

def test_parse_jupyter_ipynb(tmp_path: Path) -> None:
    nb_path = tmp_path / "analysis.ipynb"
    nb_data = {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {"kernelspec": {"language": "python"}},
        "cells": [
            {"cell_type": "markdown", "source": ["# Phân tích Hồi quy\n", "\n", "$$\n", "y = \\beta_0 + \\beta_1 x\n", "$$\n"]},
            {
                "cell_type": "code",
                "source": ["import math\n", "print(round(math.pi, 4))\n"],
                "outputs": [
                    {"output_type": "stream", "name": "stdout", "text": ["3.1416\n"]},
                    {
                        "output_type": "execute_result",
                        "data": {"text/html": ["<table><tr><th>Metric</th><th>Val</th></tr><tr><td>R2</td><td>0.97</td></tr></table>"]},
                    },
                ],
            },
        ],
    }
    nb_path.write_text(json.dumps(nb_data), encoding="utf-8")
    assert detect_input_kind(nb_path) == "ipynb"
    assert parse_jupyter_ipynb(nb_path).metadata.source_type == "ipynb"
    doc, kind = ingest_to_canonical(nb_path)
    assert kind == "ipynb"
    assert doc.metadata.extra["content_genre"] == "code_notebook_spec"
    assert doc.metadata.title == "Phân tích Hồi quy"
    assert any(b.block_type == BlockType.EQUATION and "\\beta_1" in b.text for b in doc.blocks)
    assert any(b.block_type == BlockType.CODE and b.language == "python" for b in doc.blocks)
    assert any(b.block_type == BlockType.TABLE and b.table_data and b.table_data.rows[1] == ["R2", "0.97"] for b in doc.blocks)
    assert any(b.block_type == BlockType.CALLOUT and "3.1416" in b.text for b in doc.blocks)


def test_parse_latex_and_bibtex(tmp_path: Path) -> None:
    tex_path = tmp_path / "paper.tex"
    tex_path.write_text(
        r"""
% Preamble comment ignored
\documentclass{article}
\title{Phương trình Schrödinger Trong Vật lý Lượng tử}
\author{Trần Minh Khoa}
\begin{document}
\maketitle

\section{Giới thiệu}

Bài báo trình bày nghiệm chính xác\footnote{Xem phụ lục A để biết chi tiết chứng minh.} cho giếng thế.

\subsection{Phương trình cơ bản}

\begin{equation}
i\hbar \frac{\partial \psi}{\partial t} = \hat{H}\psi
\end{equation}

\begin{align}
\Delta x \Delta p &\ge \frac{\hbar}{2}
\end{align}

\begin{itemize}
\item Độc lập thời gian
\item Phụ thuộc thời gian
\end{itemize}
\end{document}
""",
        encoding="utf-8",
    )
    assert detect_input_kind(tex_path) == "latex"
    assert parse_latex_source(tex_path).metadata.source_type == "latex"
    doc_tex, kind_tex = ingest_to_canonical(tex_path)
    assert kind_tex == "latex"
    assert doc_tex.metadata.extra["content_genre"] == "stem_paper_thesis"
    assert "Schrödinger" in doc_tex.metadata.title
    assert doc_tex.metadata.authors == ["Trần Minh Khoa"]
    eqs = [b for b in doc_tex.blocks if b.block_type == BlockType.EQUATION]
    assert len(eqs) == 2
    assert any(b.block_type == BlockType.HEADING_1 and b.text == "Giới thiệu" for b in doc_tex.blocks)
    assert any(b.block_type == BlockType.HEADING_2 and b.text == "Phương trình cơ bản" for b in doc_tex.blocks)
    assert len(doc_tex.footnotes) == 1 and "phụ lục A" in doc_tex.footnotes[0].text
    assert audit_canonical_document(doc_tex).orphan_footnotes == []

    bib_path = tmp_path / "refs.bib"
    bib_path.write_text(
        """
@comment{ignored note}
@article{vaswani2017attention,
  author = {Ashish Vaswani and Noam Shazeer},
  title = {Attention Is All You Need},
  journal = {NeurIPS},
  year = {2017},
  doi = {10.48550/arXiv.1706.03762}
}
@book{knuth1984texbook,
  author = {Donald E. Knuth},
  title = {The TeXbook},
  publisher = {Addison-Wesley},
  year = 1984
}
@inproceedings{gutierrez2025hipporag2,
  author = "Bernal Jimenez Gutierrez",
  title = "From RAG to Memory: Non-Parametric Continual Learning",
  booktitle = "ICML",
  year = "2025"
}
""",
        encoding="utf-8",
    )
    assert detect_input_kind(bib_path) == "bibtex"
    doc_bib = parse_bibtex_file(bib_path)
    parsed = doc_bib.metadata.extra["citations_parsed"]
    assert len(parsed) == 3
    assert {e["cite_key"] for e in parsed} == {"vaswani2017attention", "knuth1984texbook", "gutierrez2025hipporag2"}
    assert any(b.block_type == BlockType.TABLE and b.table_data and len(b.table_data.rows) == 4 for b in doc_bib.blocks)


def test_parse_legacy_ebook_ole_and_tiff(tmp_path: Path) -> None:
    fb2_path = tmp_path / "novel.fb2"
    fb2_path.write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        "<FictionBook><description><title-info><book-title>Truyện Kiều</book-title><lang>vi</lang></title-info></description>"
        "<body><section><p>Trăm năm trong cõi người ta.</p></section></body></FictionBook>",
        encoding="utf-8",
    )
    assert detect_input_kind(fb2_path) == "fb2"
    doc_fb2, kind_fb2 = ingest_to_canonical(fb2_path)
    assert kind_fb2 == "fb2"
    assert doc_fb2.metadata.title == "Truyện Kiều"
    assert "Trăm năm" in doc_fb2.plain_text()

    djvu_path = tmp_path / "scan.djvu"
    djvu_path.write_bytes(b"AT&TFORM\x00\x00\x00\x10DJVUINFO")
    assert detect_input_kind(djvu_path) == "djvu"
    doc_djvu = parse_legacy_ebook_or_ole(djvu_path, "djvu")
    assert doc_djvu.metadata.source_type == "djvu"
    assert len(doc_djvu.blocks) >= 1

    doc_ole_path = tmp_path / "legacy.doc"
    doc_ole_path.write_text("Nội dung văn bản di sản.", encoding="utf-8")
    assert detect_input_kind(doc_ole_path) == "doc"
    doc_ole = parse_legacy_ebook_or_ole(doc_ole_path, "doc")
    assert "Nội dung văn bản di sản" in doc_ole.plain_text()

    # Multipage TIFF helper fallback on non-TIFF or missing Pillow
    fake_tif = tmp_path / "single.tif"
    fake_tif.write_bytes(b"not-a-real-tiff")
    assert split_multipage_tiff_frames(fake_tif, tmp_path / "frames") == [fake_tif.resolve()]


# ---------------------------------------------------------------------------
# 4. Video Detection, Graceful Fallback & Mocked FFmpeg Flow
# ---------------------------------------------------------------------------

def test_video_detection_and_graceful_fallback(tmp_path: Path) -> None:
    for ext in VIDEO_EXTENSIONS:
        p = tmp_path / f"sample{ext}"
        assert detect_input_kind(p) == "video"

    vid = tmp_path / "lecture_week1.mp4"
    vid.write_bytes(b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom")
    roi = TimeROI(start_sec=15.0, end_sec=75.0)
    with mock.patch("karius_academic_system.studio.ingestors.video_ingestor.find_cli_tool", return_value=None):
        doc, report = ingest_video_to_canonical(vid, time_roi=roi, title="Bài giảng Tuần 1")
    assert report["ok"] is True
    assert report["mode"] == "metadata_only"
    assert report["ffmpeg_available"] is False
    assert report["warnings"]
    assert doc.metadata.source_type == "video"
    assert doc.metadata.title == "Bài giảng Tuần 1"
    assert doc.metadata.extra["time_roi"]["start_sec"] == 15.0

    # End-to-end via ingest_to_canonical & run_studio_pipeline
    with mock.patch("karius_academic_system.studio.ingestors.video_ingestor.find_cli_tool", return_value=None):
        doc_pipe, det_kind = ingest_to_canonical(vid, time_roi=roi, content_genre="auto")
        assert det_kind == "video"
        assert doc_pipe.metadata.extra["content_genre"] == "multimedia_transcript_dossier"
        res = run_studio_pipeline(vid, tmp_path / "out_vid", formats=("md",), time_roi=roi)
        assert res.detected_kind == "video"
        assert res.qa_report is not None and res.qa_report.passed


def test_video_ingestor_mocked_ffmpeg_with_keyframes(tmp_path: Path) -> None:
    vid = tmp_path / "seminar.mp4"
    vid.write_bytes(b"\x00\x00\x00\x18ftypmp42")
    roi = TimeROI(start_sec=30.0, end_sec=90.0)
    seen_cmds: List[List[str]] = []

    def _fake_run(cmd: List[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        seen_cmds.append(list(cmd))
        out_arg = Path(cmd[-1])
        if out_arg.suffix == ".wav":
            out_arg.write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt ")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        kf1 = out_arg.parent / "keyframe_0001.jpg"
        kf1.write_bytes(b"\xff\xd8\xff\xd9")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="[Parsed_showinfo_1] n:0 pts_time:12.50")

    fake_doc = CanonicalDocument(
        metadata=DocumentMetadata(title="Seminar", source_type="audio_transcript"),
        blocks=[DocBlock(BlockType.TRANSCRIPT_TURN, text="Nội dung mở đầu.", speaker="Diễn giả 1", timestamp_start=1.0, timestamp_end=5.0)],
        transcript_segments=[TranscriptSegment(1.0, 5.0, "Nội dung mở đầu.", speaker="Diễn giả 1")],
    )
    fake_tr = TranscriptionResult(str(vid), "faster-whisper(large-v3-turbo)", "vi", 60.0, ["Diễn giả 1"], fake_doc.transcript_segments)

    with (
        mock.patch("karius_academic_system.studio.ingestors.video_ingestor.find_cli_tool", side_effect=lambda name: "ffmpeg" if name == "ffmpeg" else None),
        mock.patch("karius_academic_system.studio.ingestors.video_ingestor.subprocess.run", side_effect=_fake_run),
        mock.patch("karius_academic_system.studio.ingestors.video_ingestor.transcribe_audio_with_profile", return_value=(fake_doc, fake_tr)),
    ):
        doc, rep = ingest_video_to_canonical(
            vid, audio_profile=resolve_audio_genre_profile("seminar_qa"),
            extract_slide_keyframes=True, scene_threshold=0.32, time_roi=roi, work_dir=tmp_path / "work",
        )

    assert rep["mode"] == "ffmpeg_transcribed"
    assert rep["ffmpeg_available"] is True
    assert len(rep["keyframes"]) == 1
    assert rep["keyframes"][0]["timestamp_sec"] == 42.5
    assert doc.transcript_segments[0].start_sec == 31.0
    assert any(b.block_type == BlockType.MEDIA and b.media_asset and b.media_asset.kind == "slide_keyframe" for b in doc.blocks)
    assert any("-ss" in c and "30.000" in c and "-t" in c and "60.000" in c for c in seen_cmds)


# ---------------------------------------------------------------------------
# 5. Output QA Verifiers (HTML, Markdown, Subtitles, SVG & Unified Dispatcher)
# ---------------------------------------------------------------------------

def test_verify_html_markdown_subtitles_svg_and_dispatcher(tmp_path: Path) -> None:
    # HTML: valid vs broken
    good_html = tmp_path / "good.html"
    good_html.write_text(
        '<!DOCTYPE html><html lang="vi"><head><title>Báo cáo</title></head>'
        '<body><header><h1>Tiêu đề</h1></header><main><p><math><mi>x</mi></math></p>'
        '<img src="data:image/png;base64,AA==" alt="ok"/></main></body></html>',
        encoding="utf-8",
    )
    res_h = verify_html(good_html)
    assert res_h["ok"] is True and res_h["has_lang"] is True and res_h["math_elements"] == 1

    bad_html = tmp_path / "bad.html"
    bad_html.write_text('<html><body><img src="missing_local.png"/></p></body></html>', encoding="utf-8")
    res_bh = verify_html(bad_html)
    assert res_bh["ok"] is False and "missing_local.png" in res_bh["broken_local_images"]

    # Markdown: valid vs unbalanced/NFD
    good_md = tmp_path / "good.md"
    good_md.write_text('---\ntitle: "Tiếng Việt chuẩn NFC"\n---\n\n# Mục 1\n\n$$\nE = mc^2\n$$\n\n```python\nx = 1\n```\n', encoding="utf-8")
    res_m = verify_markdown(good_md)
    assert res_m["ok"] is True and res_m["is_nfc"] is True and res_m["has_frontmatter"] is True

    bad_md_nfd = tmp_path / "bad_nfd.md"
    bad_md_nfd.write_text(unicodedata.normalize("NFD", "# Tiếng Việt chưa NFC\n\n$$\na+b\n"), encoding="utf-8")
    res_bm = verify_markdown(bad_md_nfd)
    assert res_bm["ok"] is False and res_bm["is_nfc"] is False and res_bm["balanced_display_math"] is False

    # Subtitles: valid SRT & VTT vs broken
    good_srt = tmp_path / "good.srt"
    good_srt.write_text("1\n00:00:01,000 --> 00:00:04,500\nXin chào mọi người.\n\n2\n00:00:05,000 --> 00:00:08,000\nBắt đầu bài giảng.\n", encoding="utf-8")
    assert verify_subtitles(good_srt)["ok"] is True

    good_vtt = tmp_path / "good.vtt"
    good_vtt.write_text("WEBVTT\n\n00:00:01.000 --> 00:00:03.500\nSpeaker 1: Welcome.\n", encoding="utf-8")
    res_vtt = verify_subtitles(good_vtt)
    assert res_vtt["ok"] is True and res_vtt["format"] == "vtt" and res_vtt["cue_count"] == 1

    bad_srt = tmp_path / "bad.srt"
    bad_srt.write_text("1\n00:00:10,000 --> 00:00:05,000\n\n2\n00:00:02,000 --> 00:00:04,000\nLùi thời gian.\n", encoding="utf-8")
    res_bs = verify_subtitles(bad_srt)
    assert res_bs["ok"] is False and res_bs["inverted_cues"] == 1 and res_bs["non_monotonic_cues"] == 1 and res_bs["empty_cues"] == 1

    # SVG: valid vs missing viewBox / accessibility / malformed
    good_svg = tmp_path / "chart.svg"
    good_svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 200"><title>Biểu đồ</title><rect width="100" height="50"/></svg>', encoding="utf-8")
    assert verify_svg(good_svg)["ok"] is True

    bad_svg = tmp_path / "no_a11y.svg"
    bad_svg.write_text('<svg xmlns="http://www.w3.org/2000/svg"><rect width="10" height="10"/></svg>', encoding="utf-8")
    res_bsvg = verify_svg(bad_svg)
    assert res_bsvg["ok"] is False and res_bsvg["has_viewbox"] is False and res_bsvg["has_title"] is False

    # Unified dispatcher & QA wiring
    assert verify_output_artifact(good_html)["ok"] is True
    assert verify_output_artifact(good_md, fmt="markdown")["ok"] is True
    assert verify_output_artifact(good_srt)["ok"] is True
    assert verify_output_artifact(good_svg)["ok"] is True

    sample_doc = CanonicalDocument(blocks=[DocBlock(BlockType.PARAGRAPH, text="Kiểm định đầu ra.")])
    qa_pass = audit_canonical_document(sample_doc, artifact_paths=[good_html, good_md, good_srt, good_vtt, good_svg])
    assert qa_pass.passed is True
    assert all(chk["ok"] for chk in qa_pass.artifact_checks.values())

    qa_fail = audit_canonical_document(sample_doc, artifact_paths=[good_md, bad_svg])
    assert qa_fail.passed is False
    assert qa_fail.artifact_checks["no_a11y.svg"]["ok"] is False
