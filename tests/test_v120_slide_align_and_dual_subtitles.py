"""Wave 1D (`WP-2.4`) Tests: Slide-to-Transcript Alignment, Dual-Subtitles & SenseVoice/FunASR Adapter."""

from __future__ import annotations

import ast
import importlib.util
import struct
import sys
import types
import unicodedata
import wave
import zipfile
from pathlib import Path
from typing import Any, Dict, List
from unittest import mock

import pytest

from karius_academic_system.studio.audio import profiles, transcriber
from karius_academic_system.studio.audio.slide_align import (
    SlideAnchor,
    align_slides_to_transcript,
    extract_slides_summary,
    format_slide_aligned_markdown,
)
from karius_academic_system.studio.builders.markup_builder import (
    build_dual_subtitles_srt,
    build_dual_subtitles_vtt,
)
from karius_academic_system.studio.core.ir import TranscriptSegment


def _make_wav(path: Path, duration_sec: float = 1.0, sample_rate: int = 16000) -> Path:
    n_frames = int(duration_sec * sample_rate)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(struct.pack("<" + "h" * n_frames, *([0] * n_frames)))
    return path


def _make_synthetic_pptx(path: Path, slides_lines: List[List[str]]) -> Path:
    ns_a = "http://schemas.openxmlformats.org/drawingml/2006/main"
    ns_p = "http://schemas.openxmlformats.org/presentationml/2006/main"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(
            "docProps/core.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Linear Algebra Deck</dc:title></cp:coreProperties>',
        )
        for idx, lines in enumerate(slides_lines, 1):
            paras = "".join(f"<a:p><a:r><a:t>{ln}</a:t></a:r></a:p>" for ln in lines)
            xml = (
                f'<?xml version="1.0" encoding="UTF-8"?>'
                f'<p:sld xmlns:a="{ns_a}" xmlns:p="{ns_p}"><p:cSld><p:spTree>'
                f"<p:sp><p:txBody>{paras}</p:txBody></p:sp>"
                f"</p:spTree></p:cSld></p:sld>"
            )
            zf.writestr(f"ppt/slides/slide{idx}.xml", xml)
    return path


def test_extract_slides_summary_markdown_and_pptx(tmp_path: Path) -> None:
    md_deck = tmp_path / "lecture_slides.md"
    md_deck.write_text(
        "---\n"
        "title: Đại số tuyến tính ứng dụng\n"
        "author: TS. Nguyễn Minh\n"
        "---\n"
        "# Không gian vector và ma trận\n"
        "- Định nghĩa không gian vector\n"
        "- Phép biến đổi tuyến tính và hạng ma trận\n"
        "\n---\n\n"
        "# Giá trị riêng và Eigenvalues\n"
        "- Phương trình đặc trưng det(A - lambda I) = 0\n"
        "- Vector riêng eigenvector và chéo hóa ma trận\n"
        "\n---\n\n"
        "# Phân rã SVD (Singular Value Decomposition)\n"
        "- Phân tích ma trận U Sigma V^T\n"
        "- Ứng dụng nén ảnh và giảm chiều PCA\n",
        encoding="utf-8",
    )

    md_anchors = extract_slides_summary(md_deck)
    assert len(md_anchors) == 3
    assert [a.slide_index for a in md_anchors] == [1, 2, 3]
    assert md_anchors[0].title == "Không gian vector và ma trận"
    assert "eigenvalues" in md_anchors[1].keywords
    assert "svd" in md_anchors[2].keywords
    assert "PCA" in md_anchors[2].text_excerpt

    pptx_deck = _make_synthetic_pptx(
        tmp_path / "deck.pptx",
        [
            ["Giới thiệu Học sâu (Deep Learning)", "Mạng nơ-ron nhân tạo và perceptron"],
            ["Backpropagation và Gradient Descent", "Đạo hàm chuỗi chain rule cập nhật trọng số"],
            ["Transformer Self-Attention", "Cơ chế Query Key Value và multi-head attention"],
        ],
    )
    pptx_anchors = extract_slides_summary(pptx_deck)
    assert len(pptx_anchors) == 3
    assert [a.slide_index for a in pptx_anchors] == [1, 2, 3]
    assert "Deep Learning" in pptx_anchors[0].title
    assert "backpropagation" in pptx_anchors[1].keywords
    assert "transformer" in pptx_anchors[2].keywords

    with pytest.raises(FileNotFoundError):
        extract_slides_summary(tmp_path / "missing.pptx")
    bad_ext = tmp_path / "slides.docx"
    bad_ext.write_text("dummy", encoding="utf-8")
    with pytest.raises(ValueError):
        extract_slides_summary(bad_ext)


def test_align_slides_to_transcript_monotonic_bilingual_and_markdown() -> None:
    slides = [
        SlideAnchor(
            slide_index=1,
            title="Không gian vector và ma trận",
            keywords=["vector", "ma trận", "tuyến tính", "linear"],
            text_excerpt="Không gian vector và phép biến đổi tuyến tính trong đại số.",
        ),
        SlideAnchor(
            slide_index=2,
            title="Eigenvalues và Eigenvectors",
            keywords=["eigenvalue", "eigenvector", "giá trị riêng", "chéo hóa"],
            text_excerpt="Phương trình đặc trưng tìm giá trị riêng eigenvalue và eigenvector.",
        ),
        SlideAnchor(
            slide_index=3,
            title="Singular Value Decomposition (SVD)",
            keywords=["svd", "singular", "decomposition", "phân rã", "pca"],
            text_excerpt="Phân rã giá trị kỳ dị SVD ứng dụng giảm chiều dữ liệu PCA.",
        ),
    ]
    segments: List[Dict[str, Any]] = [
        {"start_sec": 0.0, "end_sec": 12.0, "text": "Hôm nay ta bắt đầu với không gian vector và đại số tuyến tính.", "speaker_label": "Giảng viên"},
        {"start_sec": 12.5, "end_sec": 24.0, "text": "Mỗi phép biến đổi tuyến tính tương ứng với một ma trận.", "speaker_label": "Giảng viên"},
        {"start_sec": 65.0, "end_sec": 80.0, "text": "Tiếp theo ta xét eigenvalue và giá trị riêng của ma trận vuông.", "speaker_label": "Giảng viên"},
        {"start_sec": 81.0, "end_sec": 95.0, "text": "Quá trình chéo hóa dựa trên eigenvector độc lập tuyến tính.", "speaker_label": "Giảng viên"},
        {"start_sec": 130.0, "end_sec": 148.0, "text": "Sang phần phân rã giá trị kỳ dị SVD singular value decomposition.", "speaker_label": "Giảng viên"},
        {"start_sec": 149.0, "end_sec": 165.0, "text": "SVD giúp giảm chiều PCA ngay cả khi ma trận không vuông như bài vector đầu giờ.", "speaker_label": "Giảng viên", "translated_text": "SVD enables PCA dimensionality reduction even for non-square matrices."},
    ]

    alignments = align_slides_to_transcript(segments, slides)
    assert len(alignments) == 3
    assert [a["slide_index"] for a in alignments] == [1, 2, 3]
    assert alignments[0]["segment_indices"] == [0, 1]
    assert alignments[1]["segment_indices"] == [2, 3]
    assert alignments[2]["segment_indices"] == [4, 5]

    assert alignments[0]["timestamp_hhmmss"] == "00:00:00"
    assert alignments[1]["timestamp_hhmmss"] == "00:01:05"
    assert alignments[2]["timestamp_hhmmss"] == "00:02:10"
    assert all(0.0 < a["confidence"] <= 1.0 for a in alignments)
    assert any("eigenvalue" in t for t in alignments[1]["matched_terms"])
    assert any("svd" in t for t in alignments[2]["matched_terms"])

    # Monotonic segment slide_index annotations must never jump backward
    assigned = [seg["slide_index"] for seg in segments]
    assert assigned == [1, 1, 2, 2, 3, 3]
    assert assigned == sorted(assigned)

    md = format_slide_aligned_markdown(alignments, segments)
    assert "## [00:00:00] Slide 1: Không gian vector và ma trận" in md
    assert "## [00:01:05] Slide 2: Eigenvalues và Eigenvectors" in md
    assert "## [00:02:10] Slide 3: Singular Value Decomposition (SVD)" in md
    assert "SVD enables PCA dimensionality reduction" in md

    # Also works directly on TranscriptSegment dataclass objects
    ts_segs = [
        TranscriptSegment(start_sec=0.0, end_sec=10.0, text="Không gian vector tuyến tính"),
        TranscriptSegment(start_sec=20.0, end_sec=30.0, text="Tính eigenvalue và eigenvector"),
        TranscriptSegment(start_sec=40.0, end_sec=55.0, text="Ứng dụng phân rã SVD và PCA"),
    ]
    ts_alignments = align_slides_to_transcript(ts_segs, slides)
    assert [a["slide_index"] for a in ts_alignments] == [1, 2, 3]
    assert [s.slide_asset_id for s in ts_segs] == ["slide_1", "slide_2", "slide_3"]


def test_build_dual_subtitles_srt_and_vtt_formatting_bilingual_speaker_and_nfc() -> None:
    nfd_vi = unicodedata.normalize("NFD", "Phương trình nước H₂O tại 25 °C với x² ∈ ℝ và 10 μm, 5 Ω.")
    assert nfd_vi != unicodedata.normalize("NFC", nfd_vi)

    segs = [
        {
            "start_sec": 1.25,
            "end_sec": 5.5,
            "text": nfd_vi,
            "translated_text": "Water equation H₂O at 25 °C with x² ∈ ℝ and 10 μm, 5 Ω.",
            "speaker_label": "Prof. An",
        },
        {
            "start_sec": 3661.005,
            "end_sec": 3665.75,
            "text": "Single language fallback segment.",
            "translated_text": "",
            "speaker_label": "[Guest]",
        },
        {
            "start_sec": 3670.0,
            "end_sec": 3672.0,
            "text": "No speaker line.",
        },
    ]

    srt = build_dual_subtitles_srt(segs)
    vtt = build_dual_subtitles_vtt(segs)

    # Exact SRT timestamps (comma) and 1-based numbering
    assert "1\n00:00:01,250 --> 00:00:05,500\n" in srt
    assert "2\n01:01:01,005 --> 01:01:05,750\n" in srt
    assert "3\n01:01:10,000 --> 01:01:12,000\nNo speaker line." in srt

    # Exact WebVTT header and dot timestamps
    assert vtt.startswith("WEBVTT\n\n")
    assert "00:00:01.250 --> 00:00:05.500\n" in vtt
    assert "01:01:01.005 --> 01:01:05.750\n" in vtt

    # Speaker prefix without double bracketing + 2-line bilingual cue + single-line fallback
    nfc_expected = unicodedata.normalize("NFC", nfd_vi)
    assert f"[Prof. An] {nfc_expected}\nWater equation H₂O at 25 °C with x² ∈ ℝ and 10 μm, 5 Ω." in srt
    assert f"[Prof. An] {nfc_expected}\nWater equation H₂O at 25 °C with x² ∈ ℝ and 10 μm, 5 Ω." in vtt
    assert "[Guest] Single language fallback segment.\n\n3\n" in srt
    assert "[[Guest]]" not in srt

    # NFC safety: composed Vietnamese and scientific subscripts/superscripts preserved (never NFKC-mangled)
    assert unicodedata.is_normalized("NFC", srt)
    assert unicodedata.is_normalized("NFC", vtt)
    assert "H₂O" in srt and "x²" in srt and "ℝ" in srt and "μm" in srt and "Ω" in srt

    # Empty input handling
    assert build_dual_subtitles_srt([]) == ""
    assert build_dual_subtitles_vtt([]) == "WEBVTT\n"


def test_transcriber_wires_slides_and_dual_subtitles_backward_compat(tmp_path: Path) -> None:
    slides_md = tmp_path / "slides.md"
    slides_md.write_text(
        "# GraphRAG Architecture\nKnowledge graph retrieval with SQLite.\n---\n# Evaluation Metrics\nRecall and latency benchmarks.\n",
        encoding="utf-8",
    )
    srt_in = tmp_path / "talk.srt"
    srt_in.write_text(
        "1\n00:00:00,000 --> 00:00:08,000\nSpeaker A: Today we introduce GraphRAG architecture and knowledge graph retrieval.\n\n"
        "2\n00:00:10,000 --> 00:00:18,000\nSpeaker A: Next we report evaluation metrics including recall and latency benchmarks.\n",
        encoding="utf-8",
    )

    # 1. Backward-compatible call without new args
    base_doc, base_tr = transcriber.transcribe_audio_file(srt_in)
    assert len(base_tr.segments) == 2
    assert "subtitles_srt" not in base_doc.metadata.extra
    assert base_tr.slide_alignments == []

    # 2. Full WP-2.4 call with slides_path, dual_subtitles, translate_to
    doc, tr = transcriber.transcribe_audio_file(
        srt_in,
        slides_path=slides_md,
        dual_subtitles=True,
        translate_to="vi",
    )
    assert len(tr.slide_alignments) == 2
    assert [a["slide_index"] for a in tr.slide_alignments] == [1, 2]
    assert "## [00:00:00] Slide 1: GraphRAG Architecture" in doc.metadata.extra["slide_aligned_markdown"]
    assert "## [00:00:10] Slide 2: Evaluation Metrics" in doc.metadata.extra["slide_aligned_markdown"]
    assert doc.metadata.extra["dual_subtitles"] is True
    assert doc.metadata.extra["translate_to"] == "vi"
    assert "00:00:00,000 --> 00:00:08,000" in doc.metadata.extra["subtitles_srt"]
    assert doc.metadata.extra["subtitles_vtt"].startswith("WEBVTT\n")

    # 3. Profile-based call with slides_path + dual_subtitles override
    lec_profile = profiles.resolve_audio_genre_profile("lecture")
    p_doc, p_tr = transcriber.transcribe_audio_with_profile(
        srt_in,
        lec_profile,
        slides_path=slides_md,
        dual_subtitles=True,
        translate_to="en",
    )
    assert len(p_tr.slide_alignments) == 2
    assert p_doc.metadata.extra["translate_to"] == "en"
    assert "subtitles_vtt" in p_doc.metadata.extra


def test_sensevoice_lazy_check_fallback_and_cjk_profile_hint(tmp_path: Path) -> None:
    # 1. CJK profile routing hints
    assert "sensevoice-small" in profiles.SUPPORTED_ASR_PRESETS
    assert profiles.SUPPORTED_ASR_PRESETS["sensevoice-small"]["engine"] == "sensevoice"
    for lang in ("zh", "zh-CN", "ja", "ko", "yue"):
        hint = profiles.suggest_asr_engine_hint(language=lang)
        assert hint["engine"] == "sensevoice"
        assert hint["cjk_optimized"] is True
        assert hint["model_id"] == profiles.OPTIONAL_SENSEVOICE_MODEL

    explicit = profiles.suggest_asr_engine_hint(language="vi", engine="sensevoice")
    assert explicit["engine"] == "sensevoice" and explicit["reason"] == "explicit_sensevoice"

    default_hint = profiles.suggest_asr_engine_hint(language="vi")
    assert default_hint["engine"] == "faster_whisper" and default_hint["cjk_optimized"] is False

    # 2. Lazy check uses importlib.util.find_spec without importing funasr
    with mock.patch.object(importlib.util, "find_spec", return_value=None) as spy_spec:
        assert transcriber.is_sensevoice_available() is False
        spy_spec.assert_called_once_with("funasr")
    assert "funasr" not in sys.modules

    # 3. Graceful deterministic fallback when funasr is absent
    wav_p = _make_wav(tmp_path / "cjk_lecture.wav", duration_sec=2.0)
    with (
        mock.patch.object(transcriber, "is_sensevoice_available", return_value=False),
        mock.patch.object(transcriber, "has_python_module", return_value=False),
        mock.patch.object(transcriber, "find_cli_tool", return_value=None),
    ):
        doc, tr = transcriber.transcribe_audio_file(wav_p, engine="sensevoice", language="zh")
    assert tr.engine_used == "metadata_only"
    assert any("sensevoice" in w.lower() or "funasr" in w.lower() for w in tr.warnings)
    assert doc.metadata.extra["asr_routing_hint"]["engine"] == "sensevoice"

    # 4. Mocked SenseVoice / FunASR execution when installed
    captured: Dict[str, Any] = {}

    class _FakeAutoModel:
        def __init__(self, **kwargs: Any) -> None:
            captured["init"] = kwargs

        def generate(self, **kwargs: Any) -> List[Dict[str, Any]]:
            captured["generate"] = kwargs
            return [
                {"text": "<|zh|><|NEUTRAL|><|Speech|>欢迎参加线性代数讲座。", "start": 0.0, "end": 4.2},
                {"text": "<|ja|><|NEUTRAL|><|Speech|>量子力学の基礎を解説します。", "start": 4.5, "end": 9.0},
            ]

    fake_funasr = types.SimpleNamespace(AutoModel=_FakeAutoModel)
    with (
        mock.patch.dict(sys.modules, {"funasr": fake_funasr}),
        mock.patch.object(transcriber, "is_sensevoice_available", return_value=True),
    ):
        sv_doc, sv_tr = transcriber.transcribe_audio_file(wav_p, engine="auto", language="zh")

    assert sv_tr.engine_used.startswith("sensevoice(")
    assert captured["init"]["model"] == profiles.OPTIONAL_SENSEVOICE_MODEL
    assert len(sv_tr.segments) == 2
    assert sv_tr.segments[0].text == "欢迎参加线性代数讲座。"
    assert sv_tr.segments[1].text == "量子力学の基礎を解説します。"
    assert sv_tr.segments[1].language == "ja"
    assert sv_doc.metadata.extra["asr_routing_hint"]["cjk_optimized"] is True


def test_wp24_files_respect_l3_dag_loc_and_zero_top_level_funasr() -> None:
    root = Path(__file__).resolve().parents[1] / "src" / "karius_academic_system"
    limits = {
        root / "studio" / "audio" / "slide_align.py": 450,
        root / "studio" / "audio" / "profiles.py": 240,
        root / "studio" / "audio" / "transcriber.py": 620,
        root / "studio" / "builders" / "markup_builder.py": 650,
    }
    for fp, max_loc in limits.items():
        text = fp.read_text(encoding="utf-8")
        assert len(text.splitlines()) <= max_loc, f"{fp.name} exceeds {max_loc} LOC"
        tree = ast.parse(text)
        top_mods: List[str] = []
        all_mods: List[str] = []
        for node in tree.body:
            if isinstance(node, ast.Import):
                top_mods.extend(a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                top_mods.append(node.module)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                all_mods.extend(a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                all_mods.append(node.module)
        assert not any(m == "funasr" or m.startswith("funasr.") for m in top_mods)
        for forbidden in ("karius_academic_system.ops", "karius_academic_system.ai", "karius_academic_system.cli", "python_mcp_hub"):
            assert not any(m == forbidden or m.startswith(forbidden + ".") for m in all_mods)
