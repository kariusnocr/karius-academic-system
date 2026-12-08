"""Tests cho rolling audio (ADTS AAC, silencedetect) và Word DOCX preset `standard_vn_12`."""

from __future__ import annotations

import json
import math
import struct
import subprocess
import wave
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

import pytest

from karius_academic_system.studio.audio.processor import (
    AUDIO_EXTENSIONS,
    SpeechInterval,
    analyze_audio_file,
    inspect_adts_aac,
    parse_silencedetect_intervals,
    plan_audio_chunks,
    slice_adts_aac,
    slice_audio_chunks,
)
from karius_academic_system.studio.audio.transcriber import transcribe_audio_file
from karius_academic_system.studio.builders.docx_builder import (
    DOCX_THEMES,
    build_docx,
    verify_docx,
)
from karius_academic_system.studio.cli import main as studio_cli_main
from karius_academic_system.studio.core.ir import (
    BlockType,
    CanonicalDocument,
    DocBlock,
    DocumentMetadata,
    FootnoteItem,
    InlineRun,
    TableData,
    TranscriptSegment,
)
from karius_academic_system.studio.core.normalizer import (
    PersonalLexicon,
    normalize_document,
    normalize_text,
    normalize_v6_filename,
)
from karius_academic_system.studio.pipelines.project import StudioProjectManager
from karius_academic_system.studio.pipelines.qa import audit_canonical_document


def _make_synthetic_adts(
    num_frames: int,
    sr_idx: int = 3,
    channels: int = 2,
    payload_len: int = 16,
    *,
    protection_absent: bool = True,
) -> bytes:
    """Tạo chuỗi byte ADTS AAC tổng hợp (7-byte hoặc 9-byte header) bằng Python thuần."""
    profile = 1  # AAC-LC (objectType - 1)
    header_len = 7 if protection_absent else 9
    frame_len = header_len + payload_len
    b0 = 0xFF
    b1 = 0xF1 if protection_absent else 0xF0
    b2 = ((profile & 0x03) << 6) | ((sr_idx & 0x0F) << 2) | ((channels >> 2) & 0x01)
    b3 = ((channels & 0x03) << 6) | ((frame_len >> 11) & 0x03)
    b4 = (frame_len >> 3) & 0xFF
    b5 = ((frame_len & 0x07) << 5) | 0x1F
    b6 = 0xFC
    header = bytes([b0, b1, b2, b3, b4, b5, b6])
    if not protection_absent:
        header += b"\x00\x00"  # 16-bit CRC placeholder
    frame = header + bytes([0x21] * payload_len)
    return frame * num_frames


def test_adts_inspect_and_slice_pure_python(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert ".aac" in AUDIO_EXTENSIONS

    aac_path = tmp_path / "lecture_48k.aac"
    aac_path.write_bytes(_make_synthetic_adts(250, sr_idx=3, channels=2, payload_len=16))

    info = inspect_adts_aac(aac_path)
    assert info is not None
    assert info["frame_count"] == 250
    assert info["sample_rate_hz"] == 48000
    assert info["channels"] == 2
    assert info["codec"] == "aac_adts"
    assert abs(info["duration_sec"] - 5.33) < 0.05
    assert info["skipped_bytes"] == 0
    assert info["bitrate_kbps"] > 0

    # Ngay cả khi máy có ffmpeg, output_format="aac" trên ADTS vẫn dùng pure-Python slicer không gọi subprocess
    monkeypatch.setattr("karius_academic_system.studio.audio.processor.find_cli_tool", lambda name: "/usr/bin/ffmpeg" if name == "ffmpeg" else None)

    def _fail_if_called(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("ffmpeg không nên được gọi khi cắt ADTS với output_format='aac'")

    monkeypatch.setattr("karius_academic_system.studio.audio.processor.subprocess.run", _fail_if_called)
    out_dir = tmp_path / "chunks_aac"
    sliced = slice_audio_chunks(aac_path, [(0.0, 2.5), (2.5, 5.33)], out_dir, output_format="aac")
    assert len(sliced) == 2
    total_frames = 0
    for idx, (offset_s, chunk_p) in enumerate(sliced):
        assert chunk_p.is_file()
        assert chunk_p.suffix == ".aac"
        if idx == 0:
            assert offset_s == 0.0
        else:
            assert offset_s == 2.5
        c_info = inspect_adts_aac(chunk_p)
        assert c_info is not None
        assert c_info["skipped_bytes"] == 0
        total_frames += c_info["frame_count"]
    assert total_frames == 250

    # Khi không có ffprobe/ffmpeg, analyze_audio_file và slice_audio_chunks mặc định vẫn dùng pure-Python ADTS
    monkeypatch.setattr("karius_academic_system.studio.audio.processor.find_cli_tool", lambda _name: None)
    analysis = analyze_audio_file(aac_path)
    assert analysis.status == "ok"
    assert analysis.codec == "aac_adts"
    assert analysis.sample_rate_hz == 48000
    assert analysis.channels == 2
    assert abs(analysis.duration_sec - 5.33) < 0.05

    fallback_sliced = slice_audio_chunks(aac_path, [(0.0, 2.5), (2.5, 5.33)], tmp_path / "chunks_fallback")
    assert len(fallback_sliced) == 2
    assert all(p.suffix == ".aac" and p.is_file() for _, p in fallback_sliced)


def test_adts_non_adts_and_truncated_tail(tmp_path: Path) -> None:
    # 1. MP4 ftyp bytes -> None
    mp4_path = tmp_path / "container.m4a"
    mp4_path.write_bytes(b"\x00\x00\x00\x18ftypM4A \x00\x00\x00\x00M4A isom" + b"\x00" * 64)
    assert inspect_adts_aac(mp4_path) is None
    assert slice_adts_aac(mp4_path, [(0.0, 1.0)], tmp_path / "mp4_chunks") == []

    # 2. Invalid sr_idx (>= 13) và frame_length < 7 -> None (không lặp vô hạn)
    bad_sr = tmp_path / "bad_sr.aac"
    bad_sr.write_bytes(_make_synthetic_adts(5, sr_idx=15, channels=2, payload_len=16))
    assert inspect_adts_aac(bad_sr) is None

    bad_len = tmp_path / "bad_len.aac"
    # Syncword 0xFFF, protection_absent=1, sr_idx=3 (48kHz), frame_length=4 (< 7)
    bad_len.write_bytes(bytes([0xFF, 0xF1, 0x4C, 0x80, 0x00, 0x9F, 0xFC]) * 4)
    assert inspect_adts_aac(bad_len) is None

    # 3. Single frame consuming exact file length -> hợp lệ; single frame + rác -> None (chống dương tính giả)
    single_exact = tmp_path / "single_exact.aac"
    single_frame = _make_synthetic_adts(1, sr_idx=3, channels=2, payload_len=16)
    single_exact.write_bytes(single_frame)
    single_info = inspect_adts_aac(single_exact)
    assert single_info is not None
    assert single_info["frame_count"] == 1
    assert single_info["skipped_bytes"] == 0

    single_plus_junk = tmp_path / "single_junk.aac"
    single_plus_junk.write_bytes(single_frame + b"\x01\x02\x03\x04\x05\x06\x07\x08\x09")
    assert inspect_adts_aac(single_plus_junk) is None

    # 4. 9-byte ADTS header (protection_absent=0, có CRC 16-bit)
    crc_path = tmp_path / "crc_9byte.aac"
    crc_path.write_bytes(_make_synthetic_adts(20, sr_idx=4, channels=1, payload_len=16, protection_absent=False))
    crc_info = inspect_adts_aac(crc_path)
    assert crc_info is not None
    assert crc_info["frame_count"] == 20
    assert crc_info["sample_rate_hz"] == 44100
    assert crc_info["channels"] == 1
    assert crc_info["skipped_bytes"] == 0

    # 5. Prefix hợp lệ + khung cuối bị cắt cụt (truncated tail) -> phân tích được phần hợp lệ và báo skipped_bytes > 0
    trunc_path = tmp_path / "truncated.aac"
    valid_prefix = _make_synthetic_adts(12, sr_idx=3, channels=2, payload_len=16)
    truncated_tail = _make_synthetic_adts(1, sr_idx=3, channels=2, payload_len=16)[:11]
    trunc_path.write_bytes(valid_prefix + truncated_tail)
    trunc_info = inspect_adts_aac(trunc_path)
    assert trunc_info is not None
    assert trunc_info["frame_count"] == 12
    assert trunc_info["skipped_bytes"] == 11


def test_silencedetect_edge_boundaries_and_oversized_interval(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stderr_sample = "\n".join(
        [
            "[silencedetect @ 0x55a1] silence_start: 0",
            "[silencedetect @ 0x55a1] silence_end: 2.0 | silence_duration: 2.0",
            "[silencedetect @ 0x55a1] silence_start: 10.0",
            "[silencedetect @ 0x55a1] silence_end: 12.0 | silence_duration: 2.0",
            "[silencedetect @ 0x55a1] silence_start: 58.0",
        ]
    )
    intervals = parse_silencedetect_intervals(stderr_sample, 60.0)
    assert [(iv.start_sec, iv.end_sec) for iv in intervals] == [(2.0, 10.0), (12.0, 58.0)]

    # Toàn bộ im lặng (unclosed silence_start: 0) -> []; không có khoảng lặng -> toàn thời lượng
    assert parse_silencedetect_intervals("[silencedetect] silence_start: 0", 60.0) == []
    no_sil = parse_silencedetect_intervals("", 60.0)
    assert [(iv.start_sec, iv.end_sec) for iv in no_sil] == [(0.0, 60.0)]

    # Oversized single speech interval > max_chunk_sec phải được tách nhỏ không vượt quá max_chunk_sec
    chunks = plan_audio_chunks([SpeechInterval(0.0, 1000.0)], 1000.0, max_chunk_sec=300.0)
    assert len(chunks) == 4
    assert chunks[0][0] == 0.0
    assert chunks[-1][1] == 1000.0
    for idx, (st, en) in enumerate(chunks):
        assert en > st
        assert (en - st) <= 300.01
        if idx > 0:
            assert chunks[idx - 1][1] == st

    # Mixed intervals với một khoảng giữa vượt quá max_chunk_sec
    mixed_chunks = plan_audio_chunks(
        [SpeechInterval(0.0, 80.0), SpeechInterval(85.0, 785.0), SpeechInterval(790.0, 820.0)],
        820.0,
        max_chunk_sec=300.0,
    )
    assert all((en - st) <= 300.01 for st, en in mixed_chunks)
    assert mixed_chunks[0] == (0.0, 80.0)
    assert mixed_chunks[-1] == (790.0, 820.0)

    # Kiểm tra analyze_audio_file điền speech_intervals cho tệp không phải WAV qua silencedetect
    mp3_path = tmp_path / "lecture.mp3"
    mp3_path.write_bytes(b"ID3" + b"\x00" * 64)

    monkeypatch.setattr(
        "karius_academic_system.studio.audio.processor.find_cli_tool",
        lambda name: f"/usr/bin/{name}" if name in {"ffprobe", "ffmpeg"} else None,
    )

    def fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[Any]:
        tool = Path(cmd[0]).name
        if tool == "ffprobe":
            payload = {
                "format": {"duration": "60.0", "bit_rate": "64000"},
                "streams": [{"codec_type": "audio", "codec_name": "mp3", "sample_rate": "44100", "channels": 1}],
            }
            return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(payload), stderr="")
        if "volumedetect,silencedetect" in " ".join(cmd):
            err_out = stderr_sample + "\n[Parsed_volumedetect_0] mean_volume: -18.5 dB\n[Parsed_volumedetect_0] max_volume: -2.0 dB\n"
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr=err_out)
        # fingerprint call (binary stdout)
        return subprocess.CompletedProcess(cmd, 0, stdout=b"", stderr="")

    monkeypatch.setattr("karius_academic_system.studio.audio.processor.subprocess.run", fake_run)
    analysis = analyze_audio_file(mp3_path)
    assert analysis.status == "ok"
    assert analysis.duration_sec == 60.0
    assert [(iv.start_sec, iv.end_sec) for iv in analysis.speech_intervals] == [(2.0, 10.0), (12.0, 58.0)]


_W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _para_text(p_el: ET.Element) -> str:
    return "".join(t.text or "" for t in p_el.iter(f"{_W_NS}t"))


def test_standard_vn_12_docx_black_tnr12_justified_numbering_and_toc(tmp_path: Path) -> None:
    assert "standard_vn_12" in DOCX_THEMES

    doc = CanonicalDocument(
        metadata=DocumentMetadata(
            title="Biên bản Bài giảng Văn hóa Việt Nam",
            subtitle="Số hóa nguyên văn buổi học ngày 02/12",
            authors=["Giảng viên A"],
            organization="Khoa Khoa học Xã hội",
            publisher="KAS Digitizer Studio",
            date="2026-12-07",
            language="vi",
        ),
        blocks=[
            DocBlock(block_type=BlockType.HEADING_1, text="Mở đầu buổi học"),
            DocBlock(
                block_type=BlockType.PARAGRAPH,
                text="Nội dung mở đầu có chú thích.",
                runs=[
                    InlineRun(text="Nội dung mở đầu bằng "),
                    InlineRun(text="tiếng Việt học thuật", italic=True),
                    InlineRun(text="[1]", superscript=True, footnote_ref="1"),
                    InlineRun(text="."),
                ],
            ),
            DocBlock(block_type=BlockType.HEADING_2, text="Nội dung thuyết trình chính"),
            DocBlock(
                block_type=BlockType.TRANSCRIPT_TURN,
                speaker="Giảng viên",
                timestamp_start=65.0,
                timestamp_end=120.0,
                text="Hôm nay chúng ta sẽ cùng phân tích sâu về tín ngưỡng phồn thực.",
            ),
            DocBlock(
                block_type=BlockType.CALLOUT,
                callout_kind="warning",
                text="Ghi chú phạm vi đơn vị nội dung chỉ dùng màu đen đơn sắc.",
            ),
            DocBlock(block_type=BlockType.HEADING_3, text="Luận điểm thảo luận"),
            DocBlock(block_type=BlockType.LIST_ITEM, text="Mục liệt kê thứ nhất được căn đều hai bên."),
            DocBlock(block_type=BlockType.BLOCKQUOTE, text="Trích dẫn học thuật cần giữ nguyên văn màu đen."),
            DocBlock(block_type=BlockType.HEADING_4, text="Chi tiết minh họa"),
            DocBlock(
                block_type=BlockType.TABLE,
                table_data=TableData(
                    table_id="tbl1",
                    caption="Bảng tổng hợp các yếu tố",
                    rows=[
                        ["Tiêu chí", "Nội dung"],
                        ["Phông chữ", "Times New Roman"],
                        ["Màu sắc", "Đen #000000"],
                    ],
                ),
            ),
            DocBlock(block_type=BlockType.FOOTNOTE, footnote_id="1", text="Chú thích nội dòng cuối phần."),
        ],
        footnotes=[FootnoteItem(footnote_id="1", text="Chú thích chân trang thật trong word/footnotes.xml.")],
    )

    out = build_docx(
        doc,
        tmp_path / "standard_vn_12.docx",
        preset="standard_vn_12",
        include_cover=True,
        include_toc=True,
        header_text="Biên bản bài giảng",
        footer_text="KAS Studio",
    )

    chk = verify_docx(out)
    assert chk["ok"] is True
    assert chk["has_numbering"] is True
    assert chk["has_footnotes"] is True
    assert chk["heading_count"] == 4
    assert chk["fonts_used"] == ["Times New Roman"]
    assert chk["colors_used"] == ["000000"]

    with zipfile.ZipFile(out, "r") as zf:
        names = set(zf.namelist())
        assert "word/numbering.xml" in names

        numbering_raw = zf.read("word/numbering.xml").decode("utf-8")
        assert 'abstractNumId="1"' in numbering_raw
        assert 'numId="1"' in numbering_raw
        for lvl_fmt in ("%1.", "%1.%2.", "%1.%2.%3.", "%1.%2.%3.%4."):
            assert f'w:val="{lvl_fmt}"' in numbering_raw

        rels_raw = zf.read("word/_rels/document.xml.rels").decode("utf-8")
        assert 'Id="rIdNumbering"' in rels_raw
        assert 'Target="numbering.xml"' in rels_raw

        ct_raw = zf.read("[Content_Types].xml").decode("utf-8")
        assert 'PartName="/word/numbering.xml"' in ct_raw

        styles_root = ET.fromstring(zf.read("word/styles.xml"))
        style_map: dict[str, ET.Element] = {}
        for st in styles_root.findall(f"{_W_NS}style"):
            sid = st.attrib.get(f"{_W_NS}styleId", "")
            style_map[sid] = st

        # Normal: 12pt (w:sz w:val="24") và căn lề đều (w:jc w:val="both")
        normal_st = style_map["Normal"]
        normal_sz = normal_st.find(f".//{_W_NS}rPr/{_W_NS}sz")
        normal_jc = normal_st.find(f".//{_W_NS}pPr/{_W_NS}jc")
        assert normal_sz is not None and normal_sz.attrib.get(f"{_W_NS}val") == "24"
        assert normal_jc is not None and normal_jc.attrib.get(f"{_W_NS}val") == "both"

        # Heading1..Heading4 gắn numId="1" và ilvl 0..3
        expected_h_sizes = {"Heading1": "28", "Heading2": "26", "Heading3": "25", "Heading4": "24"}
        for expected_ilvl, hid in enumerate(("Heading1", "Heading2", "Heading3", "Heading4")):
            h_st = style_map[hid]
            num_id_el = h_st.find(f".//{_W_NS}pPr/{_W_NS}numPr/{_W_NS}numId")
            ilvl_el = h_st.find(f".//{_W_NS}pPr/{_W_NS}numPr/{_W_NS}ilvl")
            sz_el = h_st.find(f".//{_W_NS}rPr/{_W_NS}sz")
            assert num_id_el is not None and num_id_el.attrib.get(f"{_W_NS}val") == "1"
            assert ilvl_el is not None and ilvl_el.attrib.get(f"{_W_NS}val") == str(expected_ilvl)
            assert sz_el is not None and sz_el.attrib.get(f"{_W_NS}val") == expected_h_sizes[hid]

        doc_raw = zf.read("word/document.xml").decode("utf-8")
        assert 'TOC \\o "1-4" \\h \\z \\u' in doc_raw
        assert 'w:left="1701"' in doc_raw
        assert 'w:right="1134"' in doc_raw
        assert 'w:top="1134"' in doc_raw
        assert 'w:bottom="1134"' in doc_raw

        doc_root = ET.fromstring(doc_raw.encode("utf-8"))
        all_p_texts = [_para_text(p) for p in doc_root.iter(f"{_W_NS}p")]
        assert any(t.startswith("1. Mở đầu buổi học") for t in all_p_texts)
        assert any(t.startswith("1.1. Nội dung thuyết trình chính") for t in all_p_texts)
        assert any(t.startswith("1.1.1. Luận điểm thảo luận") for t in all_p_texts)
        assert any(t.startswith("1.1.1.1. Chi tiết minh họa") for t in all_p_texts)

        # Kiểm tra TRANSCRIPT_TURN: căn đều hai bên, không có font Consolas và không tô nền shading ở mốc thời gian
        turn_paras = [p for p in doc_root.iter(f"{_W_NS}p") if "[01:05]" in _para_text(p)]
        assert len(turn_paras) == 1
        turn_p = turn_paras[0]
        turn_jc = turn_p.find(f"./{_W_NS}pPr/{_W_NS}jc")
        assert turn_jc is not None and turn_jc.attrib.get(f"{_W_NS}val") == "both"
        for r_el in turn_p.findall(f"{_W_NS}r"):
            assert r_el.find(f".//{_W_NS}shd") is None
            rf = r_el.find(f".//{_W_NS}rFonts")
            if rf is not None:
                assert rf.attrib.get(f"{_W_NS}ascii") == "Times New Roman"

        # Kiểm tra CALLOUT: căn đều hai bên và đơn sắc #000000
        callout_paras = [p for p in doc_root.iter(f"{_W_NS}p") if "LƯU Ý:" in _para_text(p)]
        assert len(callout_paras) == 1
        callout_jc = callout_paras[0].find(f"./{_W_NS}pPr/{_W_NS}jc")
        assert callout_jc is not None and callout_jc.attrib.get(f"{_W_NS}val") == "both"
        callout_bdr = callout_paras[0].find(f".//{_W_NS}pBdr/{_W_NS}left")
        assert callout_bdr is not None and callout_bdr.attrib.get(f"{_W_NS}color") == "000000"

        # Kiểm tra header, footer và footnotes đều thuần Times New Roman + #000000
        for part in ("word/header1.xml", "word/footer1.xml", "word/footnotes.xml"):
            part_root = ET.fromstring(zf.read(part))
            part_colors = {
                (el.attrib.get(f"{_W_NS}val") or "").upper()
                for el in part_root.iter(f"{_W_NS}color")
                if (el.attrib.get(f"{_W_NS}val") or "").lower() not in {"", "auto"}
            }
            part_fonts = {
                (el.attrib.get(f"{_W_NS}ascii") or "")
                for el in part_root.iter(f"{_W_NS}rFonts")
                if el.attrib.get(f"{_W_NS}ascii")
            }
            assert part_colors == {"000000"}, f"{part} có màu ngoài đen: {part_colors}"
            assert part_fonts == {"Times New Roman"}, f"{part} có phông ngoài Times New Roman: {part_fonts}"


def test_standard_vn_12_strips_duplicate_heading_numbers_and_escapes_xml(tmp_path: Path) -> None:
    doc = CanonicalDocument(
        metadata=DocumentMetadata(title="Kiểm thử đề mục & thoát ký tự XML <A & B>"),
        blocks=[
            DocBlock(block_type=BlockType.HEADING_1, text="1. Giới thiệu & Tổng quan"),
            DocBlock(block_type=BlockType.PARAGRAPH, text="Đoạn văn kiểm tra ký tự <A & B> > 0."),
            DocBlock(block_type=BlockType.HEADING_2, text="1.1. Phạm vi <A & B>"),
            DocBlock(block_type=BlockType.HEADING_1, text="2026 — Định hướng"),
        ],
    )

    out = build_docx(doc, tmp_path / "strip_escape.docx", preset="standard_vn_12", include_cover=False, include_toc=True)
    chk = verify_docx(out)
    assert chk["ok"] is True
    assert chk["has_numbering"] is True
    assert chk["heading_count"] == 3
    assert chk["fonts_used"] == ["Times New Roman"]
    assert chk["colors_used"] == ["000000"]

    with zipfile.ZipFile(out, "r") as zf:
        doc_root = ET.fromstring(zf.read("word/document.xml"))

    heading_texts: list[str] = []
    toc_texts: list[str] = []
    for p in doc_root.iter(f"{_W_NS}p"):
        ps = p.find(f"./{_W_NS}pPr/{_W_NS}pStyle")
        txt = _para_text(p)
        if ps is not None and ps.attrib.get(f"{_W_NS}val") in {"Heading1", "Heading2", "Heading3", "Heading4"}:
            heading_texts.append(txt)
        else:
            toc_texts.append(txt)

    assert heading_texts == [
        "Giới thiệu & Tổng quan",
        "Phạm vi <A & B>",
        "2026 — Định hướng",
    ]
    assert any(t == "1. Giới thiệu & Tổng quan" for t in toc_texts)
    assert any(t == "1.1. Phạm vi <A & B>" for t in toc_texts)
    assert any(t == "2. 2026 — Định hướng" for t in toc_texts)
    assert not any("1. 1." in t or "1.1. 1.1." in t for t in toc_texts)


def test_legacy_presets_unchanged(tmp_path: Path) -> None:
    doc = CanonicalDocument(
        metadata=DocumentMetadata(title="Kiểm thử tương thích ngược preset cũ"),
        blocks=[
            DocBlock(block_type=BlockType.HEADING_1, text="1. Giới thiệu"),
            DocBlock(block_type=BlockType.PARAGRAPH, text="Nội dung chuẩn học thuật 13pt."),
        ],
    )

    out = build_docx(doc, tmp_path / "academic_vn.docx", preset="academic_vn")
    chk = verify_docx(out)
    assert chk["ok"] is True
    assert chk["has_numbering"] is False
    assert chk["heading_count"] == 1
    assert "Times New Roman" in chk["fonts_used"]

    with zipfile.ZipFile(out, "r") as zf:
        assert "word/numbering.xml" not in zf.namelist()
        styles_root = ET.fromstring(zf.read("word/styles.xml"))
        doc_root = ET.fromstring(zf.read("word/document.xml"))

    style_map = {st.attrib.get(f"{_W_NS}styleId", ""): st for st in styles_root.findall(f"{_W_NS}style")}
    normal_sz = style_map["Normal"].find(f".//{_W_NS}rPr/{_W_NS}sz")
    h1_jc = style_map["Heading1"].find(f".//{_W_NS}pPr/{_W_NS}jc")
    h1_numpr = style_map["Heading1"].find(f".//{_W_NS}pPr/{_W_NS}numPr")
    assert normal_sz is not None and normal_sz.attrib.get(f"{_W_NS}val") == "26"  # 13pt
    assert h1_jc is not None and h1_jc.attrib.get(f"{_W_NS}val") == "center"
    assert h1_numpr is None

    # Tiêu đề không bị tước số thủ công ở preset legacy
    h_texts = [
        _para_text(p)
        for p in doc_root.iter(f"{_W_NS}p")
        if (ps := p.find(f"./{_W_NS}pPr/{_W_NS}pStyle")) is not None and ps.attrib.get(f"{_W_NS}val") == "Heading1"
    ]
    assert h_texts == ["1. Giới thiệu"]


def test_standard_vn_12_code_block_and_colored_inline_runs_stay_pure_black_tnr(tmp_path: Path) -> None:
    doc = CanonicalDocument(
        metadata=DocumentMetadata(title="Kiểm thử CODE và InlineRun có màu"),
        blocks=[
            DocBlock(block_type=BlockType.HEADING_1, text="Mã nguồn và đoạn văn có màu"),
            DocBlock(
                block_type=BlockType.PARAGRAPH,
                text="colored empty",
                runs=[
                    InlineRun(text="colored ", color="#FF0000"),
                    InlineRun(text="empty", color="#"),
                    InlineRun(text=" space", color="   "),
                ],
            ),
            DocBlock(
                block_type=BlockType.TRANSCRIPT_TURN,
                speaker="Giảng viên",
                timestamp_start=12.0,
                text="Lời thoại",
                runs=[InlineRun(text="Nội dung có màu", color="#00AAFF")],
            ),
            DocBlock(block_type=BlockType.CODE, language="python", text='print("Xin chào KAS")'),
        ],
    )

    out = build_docx(doc, tmp_path / "vn12_code_color.docx", preset="standard_vn_12", include_cover=False, include_toc=True)
    chk = verify_docx(out)
    assert chk["ok"] is True
    assert chk["fonts_used"] == ["Times New Roman"]
    assert chk["colors_used"] == ["000000"]

    with zipfile.ZipFile(out, "r") as zf:
        doc_root = ET.fromstring(zf.read("word/document.xml"))
    for color_el in doc_root.iter(f"{_W_NS}color"):
        val = color_el.attrib.get(f"{_W_NS}val", "")
        assert val != "", "Không được sinh <w:color w:val=\"\"/> rỗng"
        assert val.upper() == "000000"

    # Kiểm tra preset legacy (academic_vn) vẫn giữ Consolas cho BlockType.CODE và không sinh w:val="" khi color="#"
    out_legacy = build_docx(doc, tmp_path / "academic_code_color.docx", preset="academic_vn", include_cover=False, include_toc=False)
    chk_legacy = verify_docx(out_legacy)
    assert chk_legacy["ok"] is True
    assert "Consolas" in chk_legacy["fonts_used"]
    assert "FF0000" in chk_legacy["colors_used"]
    with zipfile.ZipFile(out_legacy, "r") as zf:
        legacy_root = ET.fromstring(zf.read("word/document.xml"))
    for color_el in legacy_root.iter(f"{_W_NS}color"):
        assert color_el.attrib.get(f"{_W_NS}val", "") != ""


def test_normalize_v6_filename_strips_zero_width() -> None:
    cleaned = normalize_v6_filename("19.06, 2 thg 12\u200b")
    assert "\u200b" not in cleaned
    assert cleaned == "19.06, 2 thg 12"

    # Kiểm tra toàn bộ nhóm ký tự zero-width / BOM ([\ufeff\u200b-\u200d\u2060]) ở giữa từ và phần mở rộng
    cleaned_all = normalize_v6_filename(
        "\ufeffBài\u200b giảng\u200c số\u200d 01\u2060",
        author="Giảng\u200b viên",
        ext="docx\u200b",
    )
    for zw in ("\ufeff", "\u200b", "\u200c", "\u200d", "\u2060"):
        assert zw not in cleaned_all
    assert cleaned_all == "Bài giảng số 01 - Giảng viên.docx"


def test_preserve_verbatim_ignores_default_lexicon_and_preserves_mid_sentence_runs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    kas_data_dir = tmp_path / "kas_data"
    lex_path = kas_data_dir / "studio" / "personal_lexicon.json"
    lex_path.parent.mkdir(parents=True, exist_ok=True)
    lex_path.write_text(
        json.dumps(
            {
                "version": 1,
                "rules": {"bài giảng": "BÀI_GIẢNG_SỬA"},
                "regex_rules": [],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("KAS_DATA_DIR", str(kas_data_dir))

    doc = CanonicalDocument(
        metadata=DocumentMetadata(title="Biên bản ghi âm", source_type="audio_transcript"),
        blocks=[
            DocBlock(
                block_type=BlockType.TRANSCRIPT_TURN,
                speaker="Giảng viên",
                timestamp_start=0.0,
                timestamp_end=15.0,
                text="ừm và và vấn để bài giảng\u200b",
            ),
            DocBlock(
                block_type=BlockType.PARAGRAPH,
                text="khái niệm phồn thực trong văn hóa",
                runs=[
                    InlineRun(text="khái niệm "),
                    InlineRun(text="phồn thực", italic=True),
                    InlineRun(text=" trong văn hóa"),
                ],
            ),
            DocBlock(
                block_type=BlockType.TABLE,
                table_data=TableData(
                    table_id="t1",
                    caption="vấn để bài giảng\u200b",
                    rows=[["vấn để", "và và bài giảng\u200b"]],
                ),
            ),
        ],
        footnotes=[FootnoteItem(footnote_id="1", text="vấn để bài giảng\u200b")],
        transcript_segments=[
            TranscriptSegment(start_sec=0.0, end_sec=15.0, text="ừm và và vấn để bài giảng\u200b"),
        ],
    )

    doc_v, _ = normalize_document(doc, preserve_verbatim=True, remove_asr_fillers=True)

    turn_text = doc_v.blocks[0].text
    assert "\u200b" not in turn_text
    assert turn_text == "ừm và và vấn để bài giảng"
    assert "BÀI_GIẢNG_SỬA" not in turn_text

    para_runs = [r.text for r in doc_v.blocks[1].runs]
    assert para_runs == ["khái niệm ", "phồn thực", " trong văn hóa"]
    assert doc_v.blocks[1].text == "khái niệm phồn thực trong văn hóa"

    tbl_data = doc_v.blocks[2].table_data
    assert tbl_data is not None
    assert tbl_data.caption == "vấn để bài giảng"
    assert tbl_data.rows == [["vấn để", "và và bài giảng"]]
    assert doc_v.footnotes[0].text == "vấn để bài giảng"
    assert doc_v.transcript_segments[0].text == "ừm và và vấn để bài giảng"

    # Kiểm tra trực tiếp normalize_text(..., preserve_verbatim=True):
    # bỏ qua _BROKEN_COMMA_RX, VIETNAMESE_OCR_FIXES, _ASR_FILLER_RX, _STUTTER_RX và auto-cap,
    # nhưng vẫn chuẩn hóa kỹ thuật (NFC, zero-width, PUA, dehyphen, khoảng trắng dấu câu) và lexicon/custom tường minh
    explicit_lex = PersonalLexicon(tmp_path / "explicit_lex.json")
    explicit_lex.add_rule("từ_cũ", "từ_mới", save=False)
    verbatim_out, _ = normalize_text(
        "ho\u0323c. nhưng vấn để \uf061 ngu-\nyên\u200b ( thử ) từ_cũ mã_x",
        mode="ocr",
        preserve_verbatim=True,
        lexicon=explicit_lex,
        custom_replacements=[(r"mã_x", "MÃ_Y")],
    )
    assert verbatim_out == "học. nhưng vấn để α nguyên (thử) từ_mới MÃ_Y"

    # Đối chứng: khi preserve_verbatim=False và use_default_lexicon=True, từ điển mặc định trên đĩa SẼ được áp dụng
    doc_default_lex = CanonicalDocument(
        metadata=DocumentMetadata(title="Đối chứng lexicon", source_type="audio_transcript"),
        blocks=[DocBlock(block_type=BlockType.TRANSCRIPT_TURN, text="bài giảng")],
    )
    doc_default_lex_norm, _ = normalize_document(doc_default_lex, preserve_verbatim=False, use_default_lexicon=True)
    assert doc_default_lex_norm.blocks[0].text == "BÀI_GIẢNG_SỬA"

    # Kiểm tra multi-run casing ở chế độ ASR thông thường (preserve_verbatim=False):
    # chỉ run đầu tiên được viết hoa, các run giữa câu giữ nguyên chữ thường (kể cả khi run có zero-width ở biên)
    doc2 = CanonicalDocument(
        metadata=DocumentMetadata(title="Kiểm thử multi-run ASR", source_type="audio_transcript"),
        blocks=[
            DocBlock(
                block_type=BlockType.PARAGRAPH,
                text="khái niệm phồn thực trong văn hóa",
                runs=[
                    InlineRun(text="khái niệm "),
                    InlineRun(text="phồn thực", italic=True),
                    InlineRun(text="\u200b trong văn hóa"),
                ],
            ),
            DocBlock(
                block_type=BlockType.PARAGRAPH,
                text="x là biến",
                runs=[
                    InlineRun(text="x", code=True),
                    InlineRun(text=" là biến"),
                ],
            ),
        ],
    )
    doc2_norm, _ = normalize_document(doc2, mode="asr", preserve_verbatim=False, use_default_lexicon=False)
    assert [r.text for r in doc2_norm.blocks[0].runs] == ["Khái niệm ", "phồn thực", " trong văn hóa"]
    assert doc2_norm.blocks[0].text == "Khái niệm phồn thực trong văn hóa"
    assert [r.text for r in doc2_norm.blocks[1].runs] == ["x", " là biến"]
    assert doc2_norm.blocks[1].text == "x là biến"


def _make_synthetic_wav(
    path: Path,
    dur_sec: float = 12.0,
    speech_windows: tuple[tuple[float, float], ...] = ((0.5, 5.2), (6.4, 11.2)),
    sample_rate: int = 8000,
) -> Path:
    """Tạo tệp PCM 16-bit WAV tổng hợp có các khoảng tiếng nói sin rõ nét bằng stdlib."""
    total_samples = int(round(sample_rate * dur_sec))
    buf = bytearray()
    for i in range(total_samples):
        t = i / float(sample_rate)
        speaking = any(st <= t <= en for st, en in speech_windows)
        val = int(15000 * math.sin(2.0 * math.pi * 440.0 * t)) if speaking else 0
        buf.extend(struct.pack("<h", val))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(buf))
    return path


def _non_framing_chars(doc: CanonicalDocument) -> int:
    return sum(
        len(b.plain_text().strip())
        for b in doc.blocks
        if not (b.metadata.get("unit_only") or b.metadata.get("continuation_heading") or b.metadata.get("synthetic_unit_heading"))
        and b.plain_text().strip()
    )


def test_rolling_audio_full_lifecycle_confirm_and_lossless_merge(tmp_path: Path) -> None:
    # 560 khung ADTS @ 48 kHz ~= 11.95s -> chia max_unit_sec=6.0 thành đúng 2 đơn vị (unit_01, unit_02)
    adts_p = tmp_path / "bai_giang_12s.aac"
    adts_p.write_bytes(_make_synthetic_adts(560, sr_idx=3, channels=2, payload_len=16))

    mgr = StudioProjectManager(tmp_path / "projects")
    proj = mgr.create_rolling_audio_project("Bai Giang Test", adts_p, max_unit_sec=6.0)
    assert proj.project_type == "rolling_audio"
    assert proj.docx_preset == "standard_vn_12"
    assert proj.formats == ["docx", "json"]
    assert len(proj.items) == 2
    assert [it.item_id for it in proj.items] == ["unit_01", "unit_02"]
    assert proj.items[0].start_sec == 0.0
    assert proj.items[0].end_sec == 6.0
    assert proj.items[1].start_sec == 6.0
    assert proj.items[1].end_sec is not None and proj.items[1].end_sec > 11.5
    assert proj.items[0].mode == "asr"

    subchunks = mgr.slice_unit_audio(proj.project_id, "unit_01", max_subchunk_sec=3.0, output_format="aac")
    assert len(subchunks) == 2
    assert subchunks[0]["index"] == 1
    assert subchunks[0]["start_sec"] == 0.0
    assert subchunks[0]["end_sec"] == 3.0
    assert subchunks[1]["index"] == 2
    assert subchunks[1]["start_sec"] == 3.0
    assert subchunks[1]["end_sec"] == 6.0
    for sc in subchunks:
        sc_path = Path(sc["path"])
        assert sc_path.is_file()
        assert sc_path.suffix == ".aac"
        assert inspect_adts_aac(sc_path) is not None

    doc1 = CanonicalDocument(
        metadata=DocumentMetadata(
            title="Đơn vị 01 — Mở đầu",
            authors=["GV A"],
            organization="ĐHQGHN",
            subtitle="Số hóa nguyên văn bài giảng",
            date="2026-12-07",
            language="vi",
        ),
        blocks=[
            DocBlock(
                block_type=BlockType.CALLOUT,
                callout_kind="note",
                text="Ghi chú phạm vi riêng đơn vị 1.",
                metadata={"unit_only": True},
            ),
            DocBlock(block_type=BlockType.HEADING_1, text="Chủ đề 1. Nhập môn"),
            DocBlock(
                block_type=BlockType.TRANSCRIPT_TURN,
                speaker="GV A",
                timestamp_start=1.0,
                timestamp_end=5.0,
                text="Xin chào các bạn sinh viên hôm nay chúng ta bắt đầu phần mở đầu.",
            ),
        ],
        transcript_segments=[
            TranscriptSegment(
                start_sec=1.0,
                end_sec=5.0,
                speaker="GV A",
                text="Xin chào các bạn sinh viên hôm nay chúng ta bắt đầu phần mở đầu.",
            )
        ],
    )
    doc2 = CanonicalDocument(
        metadata=DocumentMetadata(
            title="Đơn vị 02 — Nội dung chính",
            authors=["GV A"],
            organization="ĐHQGHN",
            language="vi",
        ),
        blocks=[
            DocBlock(
                block_type=BlockType.HEADING_1,
                text="Chủ đề 1. Nhập môn",
                metadata={"continuation_heading": True},
            ),
            DocBlock(
                block_type=BlockType.CALLOUT,
                callout_kind="note",
                text="Ghi chú phạm vi riêng đơn vị 2.",
                metadata={"unit_only": True},
            ),
            DocBlock(
                block_type=BlockType.TRANSCRIPT_TURN,
                speaker="GV A",
                timestamp_start=6.5,
                timestamp_end=11.0,
                text="Tiếp theo chúng ta sẽ phân tích chi tiết các luận điểm cốt lõi.",
            ),
        ],
        transcript_segments=[
            TranscriptSegment(
                start_sec=6.5,
                end_sec=11.0,
                speaker="GV A",
                text="Tiếp theo chúng ta sẽ phân tích chi tiết các luận điểm cốt lõi.",
            )
        ],
    )

    rec1 = mgr.record_unit_document(proj.project_id, "unit_01", doc1)
    rec2 = mgr.record_unit_document(proj.project_id, "unit_02", doc2)
    assert rec1["ok"] is True and rec2["ok"] is True
    assert Path(rec1["outputs"]["docx"]).is_file()
    assert Path(rec2["outputs"]["docx"]).is_file()

    proj_after_rec = mgr.get_project(proj.project_id)
    assert proj_after_rec is not None
    prog = proj_after_rec.progress_summary()
    assert prog["awaiting_confirmation"] == 2
    assert prog["pending"] == 0
    assert prog["completed"] == 0

    mgr.confirm_unit(proj.project_id, "unit_01")
    proj_confirmed = mgr.confirm_unit(proj.project_id, "unit_02")
    assert proj_confirmed.progress_summary()["completed"] == 2
    assert proj_confirmed.progress_summary()["awaiting_confirmation"] == 0
    assert all(it.confirmed is True for it in proj_confirmed.items)
    assert proj_confirmed.status == "completed"

    res = mgr.merge_project_documents(proj_confirmed, require_all_confirmed=True, add_unit_headings=False)
    assert res["ok"] is True
    assert res["char_retention_ratio"] == 1.0
    assert res["content_chars_master"] == res["content_chars_units_sum"]
    assert res["content_chars_master"] > 0
    assert res["raw_total_chars"] >= res["content_chars_master"]

    master_docx = Path(res["outputs"]["docx"])
    assert master_docx.is_file()
    chk = verify_docx(master_docx)
    assert chk["ok"] is True
    assert chk["has_numbering"] is True
    assert chk["colors_used"] == ["000000"]

    master_doc = CanonicalDocument.load(Path(res["ir_json_path"]))
    assert master_doc.metadata.authors == ["GV A"]
    assert master_doc.metadata.organization == "ĐHQGHN"
    assert all(not b.metadata.get("unit_only") for b in master_doc.blocks)
    assert all(not b.metadata.get("continuation_heading") for b in master_doc.blocks)
    h1_blocks = [b for b in master_doc.blocks if b.block_type == BlockType.HEADING_1]
    assert len(h1_blocks) == 1
    assert h1_blocks[0].text == "Chủ đề 1. Nhập môn"
    assert "Ghi chú phạm vi riêng đơn vị 1." not in master_doc.plain_text()
    assert "Ghi chú phạm vi riêng đơn vị 2." not in master_doc.plain_text()
    assert "Xin chào các bạn sinh viên hôm nay chúng ta bắt đầu phần mở đầu." in master_doc.plain_text()
    assert "Tiếp theo chúng ta sẽ phân tích chi tiết các luận điểm cốt lõi." in master_doc.plain_text()


def test_post_transcription_split_and_merge_preserve_ir_and_stable_ids(tmp_path: Path) -> None:
    # 840 khung ADTS @ 48 kHz ~= 17.92s -> chia max_unit_sec=6.0 thành 3 đơn vị (unit_01, unit_02, unit_03)
    adts_p = tmp_path / "bai_giang_18s.aac"
    adts_p.write_bytes(_make_synthetic_adts(840, sr_idx=3, channels=2, payload_len=16))

    mgr = StudioProjectManager(tmp_path / "projects")
    proj = mgr.create_rolling_audio_project("Bai Giang 3 Units", adts_p, max_unit_sec=6.0)
    assert [it.item_id for it in proj.items] == ["unit_01", "unit_02", "unit_03"]

    doc1 = CanonicalDocument(
        metadata=DocumentMetadata(title="Đơn vị 01", authors=["GV B"], organization="ĐHQGHN"),
        blocks=[
            DocBlock(block_type=BlockType.HEADING_1, text="Chủ đề 1"),
            DocBlock(block_type=BlockType.TRANSCRIPT_TURN, speaker="GV B", timestamp_start=1.0, timestamp_end=4.5, text="Lời giảng đơn vị 1."),
        ],
    )
    mgr.record_unit_document(proj.project_id, "unit_01", doc1)
    mgr.confirm_unit(proj.project_id, "unit_01")

    doc2 = CanonicalDocument(
        metadata=DocumentMetadata(title="Đơn vị 02", authors=["GV B"], organization="ĐHQGHN"),
        blocks=[
            DocBlock(block_type=BlockType.CALLOUT, text="Ghi chú riêng đơn vị 2.", metadata={"unit_only": True}),
            DocBlock(block_type=BlockType.HEADING_1, text="Chủ đề 2"),
            DocBlock(
                block_type=BlockType.TRANSCRIPT_TURN,
                speaker="GV B",
                timestamp_start=6.0,
                timestamp_end=7.5,
                text="Đoạn mở đầu của chủ đề hai trước mốc cắt.",
            ),
            DocBlock(
                block_type=BlockType.TRANSCRIPT_TURN,
                speaker="GV B",
                timestamp_start=9.5,
                timestamp_end=11.5,
                text="Đoạn tiếp theo của chủ đề hai sau mốc cắt.",
            ),
        ],
        transcript_segments=[
            TranscriptSegment(start_sec=6.0, end_sec=7.5, speaker="GV B", text="Đoạn mở đầu của chủ đề hai trước mốc cắt."),
            TranscriptSegment(start_sec=9.5, end_sec=11.5, speaker="GV B", text="Đoạn tiếp theo của chủ đề hai sau mốc cắt."),
        ],
    )
    mgr.record_unit_document(proj.project_id, "unit_02", doc2)
    orig_u2_doc = CanonicalDocument.load(Path(mgr.get_project(proj.project_id).items[1].ir_json_path))  # type: ignore[union-attr]
    orig_u2_content_chars = _non_framing_chars(orig_u2_doc)

    # unit_03 giữ nguyên pending
    proj_split = mgr.split_audio_unit(proj.project_id, "unit_02", split_at_sec=8.0)
    assert [it.item_id for it in proj_split.items] == ["unit_01", "unit_02a", "unit_02b", "unit_03"]
    assert [it.order for it in proj_split.items] == [1, 2, 3, 4]

    u1, u2a, u2b, u3 = proj_split.items
    assert u1.status == "completed" and u1.confirmed is True
    assert u3.status == "pending"
    assert u2a.status == "awaiting_confirmation" and u2a.confirmed is False
    assert u2b.status == "awaiting_confirmation" and u2b.confirmed is False
    assert u2a.start_sec == 6.0 and u2a.end_sec == 8.0
    assert u2b.start_sec == 8.0 and u2b.end_sec == 12.0
    assert Path(u2a.outputs["docx"]).is_file()
    assert Path(u2b.outputs["docx"]).is_file()

    doc_a = CanonicalDocument.load(Path(u2a.ir_json_path))
    doc_b = CanonicalDocument.load(Path(u2b.ir_json_path))
    assert doc_b.blocks[0].block_type == BlockType.HEADING_1
    assert doc_b.blocks[0].metadata.get("continuation_heading") is True
    assert doc_b.blocks[0].text == "Chủ đề 2"
    assert _non_framing_chars(doc_a) + _non_framing_chars(doc_b) == orig_u2_content_chars
    assert len(doc_a.transcript_segments) == 1 and doc_a.transcript_segments[0].start_sec == 6.0
    assert len(doc_b.transcript_segments) == 1 and doc_b.transcript_segments[0].start_sec == 9.5

    # Gộp ngược unit_02a + unit_02b -> khôi phục nguyên vẹn không nhân đôi tiêu đề tiếp nối
    proj_merged = mgr.merge_units(proj.project_id, "unit_02a", "unit_02b")
    assert len(proj_merged.items) == 3
    assert proj_merged.items[0].item_id == "unit_01" and proj_merged.items[0].status == "completed"
    assert proj_merged.items[2].item_id == "unit_03" and proj_merged.items[2].status == "pending"

    merged_mid = proj_merged.items[1]
    assert merged_mid.status == "awaiting_confirmation" and merged_mid.confirmed is False
    assert merged_mid.start_sec == 6.0 and merged_mid.end_sec == 12.0
    assert Path(merged_mid.outputs["docx"]).is_file()

    merged_mid_doc = CanonicalDocument.load(Path(merged_mid.ir_json_path))
    assert all(not b.metadata.get("continuation_heading") for b in merged_mid_doc.blocks)
    h1s = [b for b in merged_mid_doc.blocks if b.block_type == BlockType.HEADING_1]
    assert len(h1s) == 1 and h1s[0].text == "Chủ đề 2"
    assert _non_framing_chars(merged_mid_doc) == orig_u2_content_chars
    assert "Đoạn mở đầu của chủ đề hai trước mốc cắt." in merged_mid_doc.plain_text()
    assert "Đoạn tiếp theo của chủ đề hai sau mốc cắt." in merged_mid_doc.plain_text()


def test_mixed_state_merge_rejected_and_unconfirmed_master_merge_blocked(tmp_path: Path) -> None:
    adts_p = tmp_path / "bai_giang_mixed.aac"
    adts_p.write_bytes(_make_synthetic_adts(840, sr_idx=3, channels=2, payload_len=16))

    mgr = StudioProjectManager(tmp_path / "projects")
    proj = mgr.create_rolling_audio_project("Bai Giang Mixed", adts_p, max_unit_sec=6.0)

    doc1 = CanonicalDocument(
        metadata=DocumentMetadata(title="Đơn vị 01"),
        blocks=[DocBlock(block_type=BlockType.PARAGRAPH, text="Nội dung đơn vị 1.")],
    )
    mgr.record_unit_document(proj.project_id, "unit_01", doc1)
    mgr.confirm_unit(proj.project_id, "unit_01")

    doc3 = CanonicalDocument(
        metadata=DocumentMetadata(title="Đơn vị 03"),
        blocks=[DocBlock(block_type=BlockType.PARAGRAPH, text="Nội dung đơn vị 3.")],
    )
    mgr.record_unit_document(proj.project_id, "unit_03", doc3)

    ckpt_path = Path(proj.work_dir) / "studio_project.json"
    before_bytes = ckpt_path.read_bytes()

    with pytest.raises(ValueError):
        mgr.merge_units(proj.project_id, "unit_01", "unit_02")
    assert ckpt_path.read_bytes() == before_bytes

    with pytest.raises(ValueError):
        mgr.merge_units(proj.project_id, "unit_02", "unit_03")
    assert ckpt_path.read_bytes() == before_bytes

    cur_proj = mgr.get_project(proj.project_id)
    assert cur_proj is not None
    with pytest.raises(ValueError, match="unit_03"):
        mgr.merge_project_documents(cur_proj, require_all_confirmed=True)


def test_run_project_step_by_step_and_time_window_offset(tmp_path: Path) -> None:
    wav_p = _make_synthetic_wav(
        tmp_path / "lecture_12s.wav",
        dur_sec=12.0,
        speech_windows=((0.5, 5.2), (6.4, 11.2)),
    )

    mgr = StudioProjectManager(tmp_path / "projects")
    proj = mgr.create_rolling_audio_project("Bai Giang WAV Step", wav_p, max_unit_sec=6.0, engine="vad_only")
    assert len(proj.items) == 2

    res = mgr.run_project(proj.project_id, step_by_step=True)
    assert res["ok"] is True

    reloaded = mgr.get_project(proj.project_id)
    assert reloaded is not None
    assert reloaded.status == "paused"
    assert reloaded.items[0].status == "awaiting_confirmation"
    assert reloaded.items[0].confirmed is False
    assert Path(reloaded.items[0].ir_json_path).is_file()
    assert reloaded.items[1].status == "pending"

    doc_win, tr_win = transcribe_audio_file(wav_p, start_sec=5.0, end_sec=10.0, engine="vad_only")
    assert len(tr_win.segments) >= 1
    assert all(seg.start_sec >= 5.0 for seg in tr_win.segments)
    assert all(seg.end_sec <= 10.5 for seg in tr_win.segments)
    turn_blocks = [b for b in doc_win.blocks if b.block_type == BlockType.TRANSCRIPT_TURN]
    assert len(turn_blocks) >= 1
    assert all((b.timestamp_start or 0.0) >= 5.0 for b in turn_blocks)


def test_confirmed_missing_ir_blocked_and_step_by_step_resume_semantics(tmp_path: Path) -> None:
    # 1. merge_project_documents(..., require_all_confirmed=True) phải chặn nếu .kasdoc.json của đơn vị đã xác nhận bị xóa
    adts_p = tmp_path / "bai_giang_missing_ir.aac"
    adts_p.write_bytes(_make_synthetic_adts(560, sr_idx=3, channels=2, payload_len=16))

    mgr = StudioProjectManager(tmp_path / "projects")
    proj = mgr.create_rolling_audio_project("Bai Giang Missing IR", adts_p, max_unit_sec=6.0)
    for uid in ("unit_01", "unit_02"):
        mgr.record_unit_document(
            proj.project_id,
            uid,
            CanonicalDocument(
                metadata=DocumentMetadata(title=uid),
                blocks=[DocBlock(block_type=BlockType.PARAGRAPH, text=f"Nội dung {uid}.")],
            ),
        )
        mgr.confirm_unit(proj.project_id, uid)

    confirmed_proj = mgr.get_project(proj.project_id)
    assert confirmed_proj is not None
    u2_ir = Path(confirmed_proj.items[1].ir_json_path)
    assert u2_ir.is_file()
    u2_ir.unlink()

    ckpt_path = Path(confirmed_proj.work_dir) / "studio_project.json"
    before_bytes = ckpt_path.read_bytes()
    merged_dir = Path(confirmed_proj.output_dir) / "_merged"
    assert not merged_dir.exists()

    with pytest.raises(ValueError, match="unit_02"):
        mgr.merge_project_documents(confirmed_proj, require_all_confirmed=True)
    assert ckpt_path.read_bytes() == before_bytes
    assert not merged_dir.exists()

    # 2. run_project(..., resume=False/True, step_by_step=True) tôn trọng resume và kiểm tra _has_valid_ir
    wav_p = _make_synthetic_wav(
        tmp_path / "lecture_resume.wav",
        dur_sec=12.0,
        speech_windows=((0.5, 5.2), (6.4, 11.2)),
    )
    proj2 = mgr.create_rolling_audio_project("Bai Giang Step Resume", wav_p, max_unit_sec=6.0, engine="vad_only")
    assert len(proj2.items) == 2

    res1 = mgr.run_project(proj2.project_id, step_by_step=True)
    assert res1["ok"] is True
    p1 = mgr.get_project(proj2.project_id)
    assert p1 is not None
    assert p1.items[0].status == "awaiting_confirmation"
    assert p1.items[1].status == "pending"

    # Đánh dấu sentinel vào IR của unit_01 để xác nhận resume=False thực sự chạy lại unit_01
    u1_ir_path = Path(p1.items[0].ir_json_path)
    sentinel_doc = CanonicalDocument.load(u1_ir_path)
    sentinel_doc.metadata.extra["sentinel"] = "old_run"
    sentinel_doc.save(u1_ir_path)

    res_rerun = mgr.run_project(proj2.project_id, resume=False, step_by_step=True)
    assert res_rerun["ok"] is True
    assert res_rerun["skipped_from_checkpoint"] == 0
    p_rerun = mgr.get_project(proj2.project_id)
    assert p_rerun is not None
    assert p_rerun.items[0].status == "awaiting_confirmation"
    assert p_rerun.items[1].status == "pending"
    reloaded_u1_doc = CanonicalDocument.load(Path(p_rerun.items[0].ir_json_path))
    assert "sentinel" not in reloaded_u1_doc.metadata.extra

    # Xóa IR của unit_01 -> resume=True + step_by_step=True phải chạy lại unit_01 thay vì bỏ qua
    Path(p_rerun.items[0].ir_json_path).unlink()
    res_missing = mgr.run_project(proj2.project_id, resume=True, step_by_step=True)
    assert res_missing["ok"] is True
    assert res_missing["skipped_from_checkpoint"] == 0
    p_missing = mgr.get_project(proj2.project_id)
    assert p_missing is not None
    assert p_missing.items[0].status == "awaiting_confirmation"
    assert Path(p_missing.items[0].ir_json_path).is_file()
    assert p_missing.items[1].status == "pending"

    # Khi unit_01 đã có IR hợp lệ -> resume=True + step_by_step=True bỏ qua unit_01 (đếm skipped_from_checkpoint=1) và chạy unit_02
    res_next = mgr.run_project(proj2.project_id, resume=True, step_by_step=True)
    assert res_next["ok"] is True
    assert res_next["skipped_from_checkpoint"] == 1
    p_next = mgr.get_project(proj2.project_id)
    assert p_next is not None
    assert p_next.items[0].status == "awaiting_confirmation"
    assert p_next.items[1].status == "awaiting_confirmation"
    assert Path(p_next.items[1].ir_json_path).is_file()


def test_cli_rolling_audio_end_to_end(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("KAS_DATA_DIR", str(tmp_path / "kas_data"))

    def _run_cli(argv: list[str]) -> tuple[int, dict[str, Any]]:
        rc = studio_cli_main(argv)
        captured = capsys.readouterr()
        return rc, json.loads(captured.out)

    # 560 khung ADTS @ 48 kHz ~= 11.95s -> chia --max-unit-sec 6 thành đúng 2 đơn vị (unit_01, unit_02)
    adts_p = tmp_path / "cli_bai_giang.aac"
    adts_p.write_bytes(_make_synthetic_adts(560, sr_idx=3, channels=2, payload_len=16))

    # 1. rolling-audio --plan-only
    rc, plan_res = _run_cli(
        [
            "rolling-audio",
            str(adts_p),
            "--title",
            "Bai Giang CLI",
            "--plan-only",
            "--max-unit-sec",
            "6",
            "--preset",
            "standard_vn_12",
        ]
    )
    assert rc == 0
    assert plan_res["ok"] is True
    pid = str(plan_res["project_id"])
    assert pid
    assert plan_res["project"]["project_id"] == pid
    assert plan_res["project"]["docx_preset"] == "standard_vn_12"
    assert [it["item_id"] for it in plan_res["project"]["items"]] == ["unit_01", "unit_02"]

    # 2. slice-unit -> danh sách các tệp .aac đã cắt
    rc, slice_res = _run_cli(["slice-unit", pid, "unit_01", "--max-subchunk-sec", "3"])
    assert rc == 0
    assert slice_res["ok"] is True
    assert slice_res["count"] == 2
    assert len(slice_res["chunks"]) == 2
    for ch in slice_res["chunks"]:
        ch_p = Path(ch["path"])
        assert ch_p.is_file()
        assert ch_p.suffix == ".aac"

    # 3. record-unit với .kasdoc.json cho unit_01 và .md cho unit_02
    u1_ir_path = tmp_path / "unit_01_input.kasdoc.json"
    u1_doc = CanonicalDocument(
        metadata=DocumentMetadata(title="Đơn vị 01 — Mở đầu", authors=["GV CLI"], organization="ĐHQGHN"),
        blocks=[
            DocBlock(block_type=BlockType.CALLOUT, text="Ghi chú riêng đơn vị 1.", metadata={"unit_only": True}),
            DocBlock(block_type=BlockType.HEADING_1, text="Chủ đề CLI 1"),
            DocBlock(
                block_type=BlockType.TRANSCRIPT_TURN,
                speaker="GV CLI",
                timestamp_start=1.0,
                timestamp_end=2.5,
                text="Phần mở đầu trước mốc cắt ba giây.",
            ),
            DocBlock(
                block_type=BlockType.TRANSCRIPT_TURN,
                speaker="GV CLI",
                timestamp_start=4.0,
                timestamp_end=5.5,
                text="Phần mở đầu sau mốc cắt ba giây.",
            ),
        ],
        transcript_segments=[
            TranscriptSegment(start_sec=1.0, end_sec=2.5, speaker="GV CLI", text="Phần mở đầu trước mốc cắt ba giây."),
            TranscriptSegment(start_sec=4.0, end_sec=5.5, speaker="GV CLI", text="Phần mở đầu sau mốc cắt ba giây."),
        ],
    )
    u1_doc.save(u1_ir_path)

    u2_md_path = tmp_path / "unit_02_input.md"
    u2_md_path.write_text(
        "# Chủ đề CLI 2\n\nNội dung nguyên văn phần hai của bài giảng được nhập từ tệp Markdown.\n",
        encoding="utf-8",
    )

    rc, rec1 = _run_cli(["record-unit", pid, "unit_01", str(u1_ir_path)])
    assert rc == 0
    assert rec1["ok"] is True
    assert rec1["status"] == "awaiting_confirmation"
    assert rec1["confirmed"] is False
    assert Path(rec1["outputs"]["docx"]).is_file()

    rc, rec2 = _run_cli(["record-unit", pid, "unit_02", str(u2_md_path)])
    assert rc == 0
    assert rec2["ok"] is True
    assert rec2["status"] == "awaiting_confirmation"
    assert rec2["confirmed"] is False
    assert Path(rec2["outputs"]["docx"]).is_file()

    # 4. merge-project --require-confirmed khi chưa xác nhận -> exit 1 + JSON lỗi
    rc, blocked_merge = _run_cli(["merge-project", pid, "--require-confirmed"])
    assert rc == 1
    assert blocked_merge["ok"] is False
    assert blocked_merge["error"]

    # 5. split-unit (--at-sec) & merge-units + các nhánh lỗi CLI
    rc, err_missing = _run_cli(["split-unit", pid, "unit_01"])
    assert rc == 1
    assert err_missing["ok"] is False
    assert err_missing["error"]

    rc, err_both = _run_cli(["split-unit", pid, "unit_01", "--at-page", "2", "--at-sec", "3.0"])
    assert rc == 1
    assert err_both["ok"] is False
    assert err_both["error"]

    rc, err_oob = _run_cli(["split-unit", pid, "unit_01", "--at-sec", "99.0"])
    assert rc == 1
    assert err_oob["ok"] is False

    rc, split_res = _run_cli(["split-unit", pid, "unit_01", "--at-sec", "3.0"])
    assert rc == 0
    assert split_res["ok"] is True
    assert [it["item_id"] for it in split_res["project"]["items"]] == ["unit_01a", "unit_01b", "unit_02"]

    rc, merge_u_res = _run_cli(["merge-units", pid, "unit_01a", "unit_01b"])
    assert rc == 0
    assert merge_u_res["ok"] is True
    assert [it["item_id"] for it in merge_u_res["project"]["items"]] == ["unit_01", "unit_02"]

    # Kiểm tra các nhánh lỗi thiếu dự án / thiếu tệp trả về JSON sạch + exit 1
    rc, err_no_file = _run_cli(["record-unit", pid, "unit_01", str(tmp_path / "missing_doc.md")])
    assert rc == 1
    assert err_no_file["ok"] is False

    rc, err_no_proj = _run_cli(["confirm-unit", "nonexistent_proj", "unit_01"])
    assert rc == 1
    assert err_no_proj["ok"] is False

    rc, err_no_proj_merge = _run_cli(["merge-project", "nonexistent_proj"])
    assert rc == 1
    assert err_no_proj_merge["ok"] is False

    rc, err_no_audio = _run_cli(["rolling-audio", str(tmp_path / "missing_audio.aac"), "--plan-only"])
    assert rc == 1
    assert err_no_audio["ok"] is False

    # 6. confirm-unit cho cả hai đơn vị -> status completed
    rc, conf1 = _run_cli(["confirm-unit", pid, "unit_01"])
    assert rc == 0
    assert conf1["ok"] is True
    assert conf1["status"] == "completed"
    assert conf1["confirmed"] is True

    rc, conf2 = _run_cli(["confirm-unit", pid, "unit_02"])
    assert rc == 0
    assert conf2["ok"] is True
    assert conf2["status"] == "completed"
    assert conf2["confirmed"] is True
    assert conf2["project"]["status"] == "completed"

    # 7. merge-project --require-confirmed --no-unit-headings -> char_retention_ratio == 1.0
    rc, merge_res = _run_cli(["merge-project", pid, "--require-confirmed", "--no-unit-headings"])
    assert rc == 0
    assert merge_res["ok"] is True
    assert merge_res["char_retention_ratio"] == 1.0
    assert merge_res["merged_units"] == 2
    master_docx = Path(merge_res["outputs"]["docx"])
    assert master_docx.is_file()
    chk = verify_docx(master_docx)
    assert chk["ok"] is True
    assert chk["has_numbering"] is True
    assert chk["fonts_used"] == ["Times New Roman"]
    assert chk["colors_used"] == ["000000"]


def test_cli_rolling_audio_aliases_step_execution_and_page_split(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("KAS_DATA_DIR", str(tmp_path / "kas_data_aliases"))

    def _run_cli(argv: list[str]) -> tuple[int, dict[str, Any]]:
        rc = studio_cli_main(argv)
        captured = capsys.readouterr()
        return rc, json.loads(captured.out)

    # 1. Chạy không có --plan-only (mặc định step-by-step) qua bí danh tiếng Việt `cuon-chieu-am-thanh`
    wav_p = _make_synthetic_wav(
        tmp_path / "cli_step_12s.wav",
        dur_sec=12.0,
        speech_windows=((0.5, 5.2), (6.4, 11.2)),
    )
    rc, step_res = _run_cli(
        [
            "cuon-chieu-am-thanh",
            str(wav_p),
            "--max-unit-sec",
            "6",
            "--engine",
            "vad_only",
            "--formats",
            "docx,json",
        ]
    )
    assert rc == 0
    assert step_res["ok"] is True
    pid_step = str(step_res["project_id"])
    assert step_res["project"]["status"] == "paused"
    assert step_res["project"]["items"][0]["status"] == "awaiting_confirmation"
    assert step_res["project"]["items"][1]["status"] == "pending"

    # Kiểm tra bí danh `cat-don-vi`, `ghi-nhan-don-vi`, `xac-nhan-don-vi`, `tong-hop-du-an`
    rc, slice_vi = _run_cli(["cat-don-vi", pid_step, "unit_01", "--max-subchunk-sec", "3", "--output-format", "wav"])
    assert rc == 0
    assert slice_vi["ok"] is True
    assert slice_vi["count"] >= 1

    u2_vi_md = tmp_path / "unit_02_vi.md"
    u2_vi_md.write_text("# Phần hai\n\nNội dung ghi nhận qua bí danh tiếng Việt.\n", encoding="utf-8")
    rc, rec_vi = _run_cli(["ghi-nhan-don-vi", pid_step, "unit_02", str(u2_vi_md)])
    assert rc == 0
    assert rec_vi["ok"] is True
    assert rec_vi["status"] == "awaiting_confirmation"

    rc, conf_vi_1 = _run_cli(["xac-nhan-don-vi", pid_step, "unit_01"])
    assert rc == 0
    assert conf_vi_1["status"] == "completed"

    rc, conf_vi_2 = _run_cli(["xac-nhan-don-vi", pid_step, "unit_02"])
    assert rc == 0
    assert conf_vi_2["status"] == "completed"

    rc, merge_vi = _run_cli(["tong-hop-du-an", pid_step, "--formats", "docx,md", "--require-confirmed"])
    assert rc == 0
    assert merge_vi["ok"] is True
    assert merge_vi["char_retention_ratio"] == 1.0
    assert Path(merge_vi["outputs"]["docx"]).is_file()
    assert Path(merge_vi["outputs"]["md"]).is_file()

    # 2. Chạy --auto-continue chạy hết tất cả các đơn vị
    rc, auto_res = _run_cli(
        [
            "rolling-audio",
            str(wav_p),
            "--max-unit-sec",
            "6",
            "--engine",
            "vad_only",
            "--auto-continue",
        ]
    )
    assert rc == 0
    assert auto_res["ok"] is True
    assert auto_res["project"]["status"] == "completed"
    assert all(it["status"] == "completed" for it in auto_res["project"]["items"])

    # 3. Kiểm tra `chia-don-vi --at-page` và `gop-don-vi` trên dự án sách cuốn chiếu
    mgr = StudioProjectManager()
    dummy_book = tmp_path / "book.txt"
    dummy_book.write_text("Trang 1 đến trang 20.", encoding="utf-8")
    book_proj = mgr.create_rolling_book_project("Sach CLI", dummy_book, max_pages_per_unit=20, total_pages_override=20)
    assert len(book_proj.items) == 1

    rc, split_page_res = _run_cli(["chia-don-vi", book_proj.project_id, "unit_01", "--at-page", "11"])
    assert rc == 0
    assert split_page_res["ok"] is True
    assert len(split_page_res["project"]["items"]) == 2
    assert split_page_res["project"]["items"][0]["page_to"] == 10
    assert split_page_res["project"]["items"][1]["page_from"] == 11

    rc, merge_book_res = _run_cli(["gop-don-vi", book_proj.project_id, "unit_01", "unit_02"])
    assert rc == 0
    assert merge_book_res["ok"] is True
    assert len(merge_book_res["project"]["items"]) == 1


def test_contiguous_audio_chunk_planning_and_analysis_cache_reuse(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 1. plan_audio_chunks: mặc định contiguous=False giữ nguyên hành vi cũ; contiguous=True nối trung điểm không bỏ trống
    ivs = [SpeechInterval(10.0, 290.0), SpeechInterval(310.0, 580.0)]
    legacy_chunks = plan_audio_chunks(ivs, 600.0, max_chunk_sec=300.0)
    assert legacy_chunks == [(10.0, 290.0), (310.0, 580.0)]

    contig_chunks = plan_audio_chunks(ivs, 600.0, max_chunk_sec=300.0, contiguous=True)
    assert contig_chunks == [(0.0, 300.0), (300.0, 600.0)]

    # Khoảng lặng đầu/cuối quá lớn vẫn được phủ liên tục [0.0, total] và không cắt ngang tiếng nói
    lead_sil = plan_audio_chunks([SpeechInterval(500.0, 550.0)], 600.0, max_chunk_sec=300.0, contiguous=True)
    assert lead_sil[0][0] == 0.0 and lead_sil[-1][1] == 600.0
    for i in range(1, len(lead_sil)):
        assert lead_sil[i - 1][1] == lead_sil[i][0]
    assert any(st <= 500.0 and en >= 550.0 for st, en in lead_sil)

    # 2. create_rolling_audio_project + slice_unit_audio: phủ kín [0.0, dur] & [u_start, u_end] và tái sử dụng audio_analysis.json
    wav_p = _make_synthetic_wav(
        tmp_path / "silence_mid_12s.wav",
        dur_sec=12.0,
        speech_windows=((1.0, 4.8), (7.2, 11.0)),
    )
    mgr = StudioProjectManager(tmp_path / "projects")
    proj = mgr.create_rolling_audio_project(
        "Contiguous Cache Test",
        wav_p,
        max_unit_sec=6.0,
        silence_db=-38.0,
        min_silence_sec=0.45,
    )
    assert len(proj.items) == 2
    assert proj.items[0].start_sec == 0.0
    assert proj.items[0].end_sec == proj.items[1].start_sec
    assert proj.items[0].end_sec == pytest.approx(6.0, abs=0.25)
    assert proj.items[-1].end_sec == pytest.approx(12.0, abs=0.05)

    cache_file = Path(proj.work_dir) / "audio_analysis.json"
    assert cache_file.is_file()
    cache_payload = json.loads(cache_file.read_text(encoding="utf-8"))
    ck = cache_payload["cache_key"]
    assert ck["source_path"] == str(wav_p.resolve())
    assert ck["size_bytes"] == wav_p.stat().st_size
    assert ck["mtime_ns"] == wav_p.stat().st_mtime_ns
    assert ck["silence_db"] == -38.0
    assert ck["min_silence_sec"] == 0.45

    analyze_calls: list[tuple[float, float]] = []
    real_analyze = analyze_audio_file

    def _spy_analyze(path: Path, *, silence_db: float = -40.0, min_silence_sec: float = 1.5) -> Any:
        analyze_calls.append((silence_db, min_silence_sec))
        return real_analyze(path, silence_db=silence_db, min_silence_sec=min_silence_sec)

    monkeypatch.setattr("karius_academic_system.studio.pipelines.project.analyze_audio_file", _spy_analyze)

    # Gọi slice_unit_audio không ghi đè ngưỡng -> tái sử dụng cache, không gọi analyze_audio_file
    u1 = proj.items[0]
    subchunks = mgr.slice_unit_audio(proj.project_id, "unit_01", max_subchunk_sec=3.0, output_format="wav")
    assert analyze_calls == []
    assert len(subchunks) >= 2
    assert subchunks[0]["start_sec"] == u1.start_sec
    assert subchunks[-1]["end_sec"] == u1.end_sec
    for idx in range(1, len(subchunks)):
        assert subchunks[idx - 1]["end_sec"] == subchunks[idx]["start_sec"]

    # Đổi silence_db khác cache -> phải phân tích lại với ngưỡng mới
    mgr.slice_unit_audio(proj.project_id, "unit_01", max_subchunk_sec=3.0, output_format="wav", silence_db=-52.0)
    assert analyze_calls == [(-52.0, 1.5)]

    # 3. analyze_audio_file truyền tham số silence_db & min_silence_sec vào bộ lọc silencedetect của ffmpeg
    mp3_p = tmp_path / "custom_sil.mp3"
    mp3_p.write_bytes(b"ID3" + b"\x00" * 64)
    seen_af: list[str] = []

    monkeypatch.setattr(
        "karius_academic_system.studio.audio.processor.find_cli_tool",
        lambda name: f"/usr/bin/{name}" if name in {"ffprobe", "ffmpeg"} else None,
    )

    def _fake_ff_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[Any]:
        tool = Path(cmd[0]).name
        if tool == "ffprobe":
            payload = {
                "format": {"duration": "30.0", "bit_rate": "64000"},
                "streams": [{"codec_type": "audio", "codec_name": "mp3", "sample_rate": "44100", "channels": 1}],
            }
            return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(payload), stderr="")
        if "-af" in cmd:
            seen_af.append(cmd[cmd.index("-af") + 1])
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout=b"", stderr="")

    monkeypatch.setattr("karius_academic_system.studio.audio.processor.subprocess.run", _fake_ff_run)
    analyze_audio_file(mp3_p, silence_db=-35.0, min_silence_sec=2.5)
    assert seen_af == ["volumedetect,silencedetect=noise=-35dB:d=2.5"]


def test_footnote_remapping_across_merge_units_and_master_merge(tmp_path: Path) -> None:
    adts_p = tmp_path / "fn_collision.aac"
    adts_p.write_bytes(_make_synthetic_adts(560, sr_idx=3, channels=2, payload_len=16))

    mgr = StudioProjectManager(tmp_path / "projects")
    proj = mgr.create_rolling_audio_project("Footnote Remap Project", adts_p, max_unit_sec=6.0)
    assert [it.item_id for it in proj.items] == ["unit_01", "unit_02"]

    doc1 = CanonicalDocument(
        metadata=DocumentMetadata(title="Đơn vị 01", authors=["GV FN"]),
        blocks=[
            DocBlock(block_type=BlockType.HEADING_1, text="Phần 1"),
            DocBlock(
                block_type=BlockType.TRANSCRIPT_TURN,
                speaker="GV FN",
                timestamp_start=1.0,
                timestamp_end=4.5,
                text="Khái niệm thứ nhất[1].",
                runs=[
                    InlineRun(text="Khái niệm thứ nhất"),
                    InlineRun(text="[1]", superscript=True, footnote_ref="1"),
                    InlineRun(text="."),
                ],
            ),
            DocBlock(block_type=BlockType.FOOTNOTE, footnote_id="1", text="Chú thích nguồn đơn vị 1."),
        ],
        footnotes=[FootnoteItem(footnote_id="1", text="Chú thích nguồn đơn vị 1.")],
    )
    doc2 = CanonicalDocument(
        metadata=DocumentMetadata(title="Đơn vị 02", authors=["GV FN"]),
        blocks=[
            DocBlock(block_type=BlockType.HEADING_1, text="Phần 2"),
            DocBlock(
                block_type=BlockType.TRANSCRIPT_TURN,
                speaker="GV FN",
                timestamp_start=6.5,
                timestamp_end=9.0,
                text="Khái niệm thứ hai[1] và bổ sung[2].",
                runs=[
                    InlineRun(text="Khái niệm thứ hai"),
                    InlineRun(text="[1]", superscript=True, footnote_ref="1"),
                    InlineRun(text=" và bổ sung"),
                    InlineRun(text="[2]", superscript=True, footnote_ref="2"),
                    InlineRun(text="."),
                ],
            ),
            DocBlock(block_type=BlockType.FOOTNOTE, footnote_id="1", text="Chú thích nguồn đơn vị 2."),
        ],
        footnotes=[
            FootnoteItem(footnote_id="1", text="Chú thích nguồn đơn vị 2."),
            FootnoteItem(footnote_id="2", text="Chú thích bổ sung đơn vị 2."),
        ],
    )

    mgr.record_unit_document(proj.project_id, "unit_01", doc1)
    mgr.record_unit_document(proj.project_id, "unit_02", doc2)
    mgr.confirm_unit(proj.project_id, "unit_01")
    proj_conf = mgr.confirm_unit(proj.project_id, "unit_02")

    # 1. merge_project_documents phải đánh số lại toàn cục "1", "2", "3" và đồng bộ run.footnote_ref + BlockType.FOOTNOTE
    master_res = mgr.merge_project_documents(proj_conf, require_all_confirmed=True, add_unit_headings=False)
    assert master_res["ok"] is True
    master_doc = CanonicalDocument.load(Path(master_res["ir_json_path"]))
    assert [(f.footnote_id, f.text) for f in master_doc.footnotes] == [
        ("1", "Chú thích nguồn đơn vị 1."),
        ("2", "Chú thích nguồn đơn vị 2."),
        ("3", "Chú thích bổ sung đơn vị 2."),
    ]
    refs_in_order = [r.footnote_ref for b in master_doc.blocks for r in b.runs if r.footnote_ref]
    ref_texts_in_order = [r.text for b in master_doc.blocks for r in b.runs if r.footnote_ref]
    assert refs_in_order == ["1", "2", "3"]
    assert ref_texts_in_order == ["[1]", "[2]", "[3]"]
    fn_blocks = [b for b in master_doc.blocks if b.block_type == BlockType.FOOTNOTE]
    assert [(b.footnote_id, b.text) for b in fn_blocks] == [
        ("1", "Chú thích nguồn đơn vị 1."),
        ("2", "Chú thích nguồn đơn vị 2."),
    ]
    qa = audit_canonical_document(master_doc)
    assert not any("chú thích" in w.lower() or "footnote" in w.lower() for w in qa.warnings)

    with zipfile.ZipFile(Path(master_res["outputs"]["docx"]), "r") as zf:
        fn_xml = zf.read("word/footnotes.xml").decode("utf-8")
        doc_xml = zf.read("word/document.xml").decode("utf-8")
    assert "Chú thích nguồn đơn vị 1." in fn_xml
    assert "Chú thích nguồn đơn vị 2." in fn_xml
    assert "Chú thích bổ sung đơn vị 2." in fn_xml
    for fid in ("1", "2", "3"):
        assert f'<w:footnoteReference w:id="{fid}"/>' in doc_xml

    # 2. merge_units với 2 đơn vị trùng ID khác nội dung -> đổi mã tuần tự
    proj_merged_u = mgr.merge_units(proj.project_id, "unit_01", "unit_02")
    assert len(proj_merged_u.items) == 1
    merged_u_doc = CanonicalDocument.load(Path(proj_merged_u.items[0].ir_json_path))
    assert [(f.footnote_id, f.text) for f in merged_u_doc.footnotes] == [
        ("1", "Chú thích nguồn đơn vị 1."),
        ("2", "Chú thích nguồn đơn vị 2."),
        ("3", "Chú thích bổ sung đơn vị 2."),
    ]
    assert [r.footnote_ref for b in merged_u_doc.blocks for r in b.runs if r.footnote_ref] == ["1", "2", "3"]

    # 3. split_audio_unit -> merge_units: khử trùng lặp chính xác cặp (orig_id, text) được mang qua mốc chia
    proj_dup = mgr.create_rolling_audio_project("Footnote Split Dedup", adts_p, max_unit_sec=15.0)
    shared_doc = CanonicalDocument(
        metadata=DocumentMetadata(title="Đơn vị dùng chung chú thích"),
        blocks=[
            DocBlock(block_type=BlockType.HEADING_1, text="Chủ đề chung"),
            DocBlock(
                block_type=BlockType.TRANSCRIPT_TURN,
                timestamp_start=1.0,
                timestamp_end=4.0,
                text="Đoạn A tham chiếu[1].",
                runs=[
                    InlineRun(text="Đoạn A tham chiếu"),
                    InlineRun(text="[1]", superscript=True, footnote_ref="1"),
                    InlineRun(text="."),
                ],
            ),
            DocBlock(
                block_type=BlockType.TRANSCRIPT_TURN,
                timestamp_start=8.0,
                timestamp_end=11.0,
                text="Đoạn B cùng tham chiếu[1].",
                runs=[
                    InlineRun(text="Đoạn B cùng tham chiếu"),
                    InlineRun(text="[1]", superscript=True, footnote_ref="1"),
                    InlineRun(text="."),
                ],
            ),
        ],
        footnotes=[FootnoteItem(footnote_id="1", text="Chú thích dùng chung hai phần.")],
    )
    mgr.record_unit_document(proj_dup.project_id, "unit_01", shared_doc)
    mgr.split_audio_unit(proj_dup.project_id, "unit_01", split_at_sec=6.0)
    proj_remerged = mgr.merge_units(proj_dup.project_id, "unit_01a", "unit_01b")
    remerged_doc = CanonicalDocument.load(Path(proj_remerged.items[0].ir_json_path))
    assert [(f.footnote_id, f.text) for f in remerged_doc.footnotes] == [("1", "Chú thích dùng chung hai phần.")]
    assert [r.footnote_ref for b in remerged_doc.blocks for r in b.runs if r.footnote_ref] == ["1", "1"]


def test_split_audio_unit_keeps_leading_heading_stack_with_part_b(tmp_path: Path) -> None:
    adts_p = tmp_path / "heading_split.aac"
    adts_p.write_bytes(_make_synthetic_adts(560, sr_idx=3, channels=2, payload_len=16))

    mgr = StudioProjectManager(tmp_path / "projects")

    # Trường hợp 1: Cụm tiêu đề H1 -> H2 không có timestamp nằm ngay trước lượt nói đầu tiên của Phần B
    proj1 = mgr.create_rolling_audio_project("Split Heading Stack", adts_p, max_unit_sec=15.0)
    doc_h1_h2 = CanonicalDocument(
        metadata=DocumentMetadata(title="Bài giảng hai chủ đề"),
        blocks=[
            DocBlock(block_type=BlockType.CALLOUT, text="Ghi chú riêng đơn vị.", metadata={"unit_only": True}),
            DocBlock(block_type=BlockType.HEADING_1, text="Chủ đề 1"),
            DocBlock(
                block_type=BlockType.TRANSCRIPT_TURN,
                speaker="GV",
                timestamp_start=1.0,
                timestamp_end=4.5,
                text="Nội dung thuộc chủ đề một.",
            ),
            DocBlock(block_type=BlockType.HEADING_1, text="Chủ đề 2"),
            DocBlock(block_type=BlockType.HEADING_2, text="Mục con 2.1"),
            DocBlock(
                block_type=BlockType.TRANSCRIPT_TURN,
                speaker="GV",
                timestamp_start=7.5,
                timestamp_end=11.0,
                text="Nội dung thuộc chủ đề hai.",
            ),
        ],
    )
    mgr.record_unit_document(proj1.project_id, "unit_01", doc_h1_h2)
    orig_chars = _non_framing_chars(CanonicalDocument.load(Path(mgr.get_project(proj1.project_id).items[0].ir_json_path)))  # type: ignore[union-attr]

    proj1_split = mgr.split_audio_unit(proj1.project_id, "unit_01", split_at_sec=6.0)
    doc_a = CanonicalDocument.load(Path(proj1_split.items[0].ir_json_path))
    doc_b = CanonicalDocument.load(Path(proj1_split.items[1].ir_json_path))

    # Phần A kết thúc bằng lượt nói, không để sót tiêu đề mồ côi của Chủ đề 2
    assert doc_a.blocks[-1].block_type == BlockType.TRANSCRIPT_TURN
    assert all(b.text not in {"Chủ đề 2", "Mục con 2.1"} for b in doc_a.blocks)

    # Phần B nhận trọn cụm [H1 Chủ đề 2, H2 Mục con 2.1] mà không chèn continuation_heading thừa từ Chủ đề 1
    assert [(b.block_type, b.text) for b in doc_b.blocks[:3]] == [
        (BlockType.HEADING_1, "Chủ đề 2"),
        (BlockType.HEADING_2, "Mục con 2.1"),
        (BlockType.TRANSCRIPT_TURN, "Nội dung thuộc chủ đề hai."),
    ]
    assert all(not b.metadata.get("continuation_heading") for b in doc_b.blocks)
    assert _non_framing_chars(doc_a) + _non_framing_chars(doc_b) == orig_chars

    # Trường hợp 2: Tiêu đề con H2 nằm trước lượt nói của Phần B -> H2 đi sang Phần B và H1 cha được chèn dạng continuation_heading
    proj2 = mgr.create_rolling_audio_project("Split Subheading Stack", adts_p, max_unit_sec=15.0)
    doc_sub = CanonicalDocument(
        metadata=DocumentMetadata(title="Bài giảng tiểu mục"),
        blocks=[
            DocBlock(block_type=BlockType.HEADING_1, text="Chủ đề chính"),
            DocBlock(
                block_type=BlockType.TRANSCRIPT_TURN,
                timestamp_start=1.0,
                timestamp_end=4.0,
                text="Nội dung mở đầu.",
            ),
            DocBlock(block_type=BlockType.HEADING_2, text="Tiểu mục 1.2"),
            DocBlock(
                block_type=BlockType.TRANSCRIPT_TURN,
                timestamp_start=7.5,
                timestamp_end=11.0,
                text="Nội dung tiểu mục.",
            ),
        ],
    )
    mgr.record_unit_document(proj2.project_id, "unit_01", doc_sub)
    proj2_split = mgr.split_audio_unit(proj2.project_id, "unit_01", split_at_sec=6.0)
    sub_a = CanonicalDocument.load(Path(proj2_split.items[0].ir_json_path))
    sub_b = CanonicalDocument.load(Path(proj2_split.items[1].ir_json_path))

    assert [(b.block_type, b.text) for b in sub_a.blocks] == [
        (BlockType.HEADING_1, "Chủ đề chính"),
        (BlockType.TRANSCRIPT_TURN, "Nội dung mở đầu."),
    ]
    assert [(b.block_type, b.text) for b in sub_b.blocks] == [
        (BlockType.HEADING_1, "Chủ đề chính"),
        (BlockType.HEADING_2, "Tiểu mục 1.2"),
        (BlockType.TRANSCRIPT_TURN, "Nội dung tiểu mục."),
    ]
    assert sub_b.blocks[0].metadata.get("continuation_heading") is True
    assert not sub_b.blocks[1].metadata.get("continuation_heading")

    proj2_remerged = mgr.merge_units(proj2.project_id, "unit_01a", "unit_01b")
    remerged_sub = CanonicalDocument.load(Path(proj2_remerged.items[0].ir_json_path))
    assert [(b.block_type, b.text) for b in remerged_sub.blocks] == [
        (BlockType.HEADING_1, "Chủ đề chính"),
        (BlockType.TRANSCRIPT_TURN, "Nội dung mở đầu."),
        (BlockType.HEADING_2, "Tiểu mục 1.2"),
        (BlockType.TRANSCRIPT_TURN, "Nội dung tiểu mục."),
    ]


def test_standard_vn_12_hybrid_toc_numbering_no_zero_ancestors(tmp_path: Path) -> None:
    # 1. Tài liệu mở đầu bằng H2 (không có H1) -> Mục lục đánh số 1.1., 1.2., 1.2.1. (tuyệt đối không có 0.1.)
    doc_h2_led = CanonicalDocument(
        metadata=DocumentMetadata(title="Tài liệu bắt đầu bằng H2"),
        blocks=[
            DocBlock(block_type=BlockType.HEADING_2, text="Mục phụ thứ nhất"),
            DocBlock(block_type=BlockType.PARAGRAPH, text="Nội dung mục phụ thứ nhất."),
            DocBlock(block_type=BlockType.HEADING_2, text="Mục phụ thứ hai"),
            DocBlock(block_type=BlockType.HEADING_3, text="Chi tiết cấp ba"),
        ],
    )
    out_h2 = build_docx(doc_h2_led, tmp_path / "h2_led.docx", preset="standard_vn_12", include_cover=False, include_toc=True)
    assert verify_docx(out_h2)["ok"] is True
    with zipfile.ZipFile(out_h2, "r") as zf:
        root_h2 = ET.fromstring(zf.read("word/document.xml"))
    texts_h2 = [_para_text(p) for p in root_h2.iter(f"{_W_NS}p")]
    assert any(t == "1.1. Mục phụ thứ nhất" for t in texts_h2)
    assert any(t == "1.2. Mục phụ thứ hai" for t in texts_h2)
    assert any(t == "1.2.1. Chi tiết cấp ba" for t in texts_h2)
    assert not any("0.1." in t or "0.2." in t or "Mục 0." in t for t in texts_h2)

    # 2. Nhảy cấp H1 -> H3 (bỏ qua H2) -> Mục lục đánh số 1.1.1., 1.1.2., sau đó H2 là 1.2. (không có 1.0.1.)
    doc_jump = CanonicalDocument(
        metadata=DocumentMetadata(title="Tài liệu nhảy cấp H1 sang H3"),
        blocks=[
            DocBlock(block_type=BlockType.HEADING_1, text="Chương một"),
            DocBlock(block_type=BlockType.HEADING_3, text="Tiểu mục nhảy cấp A"),
            DocBlock(block_type=BlockType.HEADING_3, text="Tiểu mục nhảy cấp B"),
            DocBlock(block_type=BlockType.HEADING_2, text="Mục cấp hai tiếp theo"),
            DocBlock(block_type=BlockType.HEADING_3, text="Tiểu mục dưới cấp hai"),
        ],
    )
    out_jump = build_docx(doc_jump, tmp_path / "h1_to_h3.docx", preset="standard_vn_12", include_cover=False, include_toc=True)
    assert verify_docx(out_jump)["ok"] is True
    with zipfile.ZipFile(out_jump, "r") as zf:
        root_jump = ET.fromstring(zf.read("word/document.xml"))
    texts_jump = [_para_text(p) for p in root_jump.iter(f"{_W_NS}p")]
    assert any(t == "1. Chương một" for t in texts_jump)
    assert any(t == "1.1.1. Tiểu mục nhảy cấp A" for t in texts_jump)
    assert any(t == "1.1.2. Tiểu mục nhảy cấp B" for t in texts_jump)
    assert any(t == "1.2. Mục cấp hai tiếp theo" for t in texts_jump)
    assert any(t == "1.2.1. Tiểu mục dưới cấp hai" for t in texts_jump)
    assert not any("1.0." in t or "Mục 1.0" in t for t in texts_jump)


def test_record_unit_title_fallback_and_cli_verbatim_and_error_handling(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("KAS_DATA_DIR", str(tmp_path / "kas_data_reg"))

    adts_p = tmp_path / "title_cli.aac"
    adts_p.write_bytes(_make_synthetic_adts(560, sr_idx=3, channels=2, payload_len=16))

    mgr = StudioProjectManager()
    proj = mgr.create_rolling_audio_project("Title Fallback CLI", adts_p, max_unit_sec=6.0)
    u1_title = proj.items[0].title
    u2_title = proj.items[1].title

    # 1. Placeholder mặc định "Tài liệu KAS" và tiêu đề rỗng đều rơi về it.title; tiêu đề tùy chỉnh được giữ nguyên
    doc_default = CanonicalDocument(
        metadata=DocumentMetadata(),  # default title == "Tài liệu KAS"
        blocks=[DocBlock(block_type=BlockType.PARAGRAPH, text="Nội dung dùng tiêu đề mặc định.")],
    )
    rec_def = mgr.record_unit_document(proj.project_id, "unit_01", doc_default)
    assert CanonicalDocument.load(Path(rec_def["ir_json_path"])).metadata.title == u1_title

    doc_empty = CanonicalDocument(
        metadata=DocumentMetadata(title="   "),
        blocks=[DocBlock(block_type=BlockType.PARAGRAPH, text="Nội dung tiêu đề rỗng.")],
    )
    rec_empty = mgr.record_unit_document(proj.project_id, "unit_02", doc_empty)
    assert CanonicalDocument.load(Path(rec_empty["ir_json_path"])).metadata.title == u2_title

    doc_custom = CanonicalDocument(
        metadata=DocumentMetadata(title="Tiêu đề học thuật riêng"),
        blocks=[DocBlock(block_type=BlockType.PARAGRAPH, text="Nội dung có tiêu đề riêng.")],
    )
    rec_custom = mgr.record_unit_document(proj.project_id, "unit_01", doc_custom)
    assert CanonicalDocument.load(Path(rec_custom["ir_json_path"])).metadata.title == "Tiêu đề học thuật riêng"

    # 2. CLI record-unit truyền preserve_verbatim tới ingest_to_canonical và bắt RuntimeError/SubprocessError trả JSON + exit 1
    def _run_cli(argv: list[str]) -> tuple[int, dict[str, Any]]:
        rc = studio_cli_main(argv)
        captured = capsys.readouterr()
        return rc, json.loads(captured.out)

    md_p = tmp_path / "sample_unit.md"
    md_p.write_text("# Tiêu đề mẫu\n\nNội dung kiểm thử CLI.\n", encoding="utf-8")

    captured_verbatim: list[bool] = []

    def _spy_ingest(src: Path, **kwargs: Any) -> tuple[CanonicalDocument, str]:
        captured_verbatim.append(bool(kwargs.get("preserve_verbatim")))
        return (
            CanonicalDocument(
                metadata=DocumentMetadata(title="Tài liệu KAS"),
                blocks=[DocBlock(block_type=BlockType.PARAGRAPH, text="Đoạn văn từ ingest.")],
            ),
            "markdown",
        )

    monkeypatch.setattr("karius_academic_system.studio.cli.ingest_to_canonical", _spy_ingest)

    rc_v, res_v = _run_cli(["record-unit", proj.project_id, "unit_01", str(md_p)])
    assert rc_v == 0 and res_v["ok"] is True
    assert captured_verbatim == [True]
    assert CanonicalDocument.load(Path(res_v["ir_json_path"])).metadata.title == u1_title

    rc_nv, res_nv = _run_cli(["record-unit", proj.project_id, "unit_01", str(md_p), "--no-verbatim"])
    assert rc_nv == 0 and res_nv["ok"] is True
    assert captured_verbatim == [True, False]

    def _raise_runtime(src: Path, **kwargs: Any) -> tuple[CanonicalDocument, str]:
        raise RuntimeError("Mô phỏng lỗi RuntimeError khi ingest")

    monkeypatch.setattr("karius_academic_system.studio.cli.ingest_to_canonical", _raise_runtime)
    rc_rt, res_rt = _run_cli(["record-unit", proj.project_id, "unit_01", str(md_p)])
    assert rc_rt == 1
    assert res_rt == {"ok": False, "error": "Mô phỏng lỗi RuntimeError khi ingest"}

    def _raise_subproc(src: Path, **kwargs: Any) -> tuple[CanonicalDocument, str]:
        raise subprocess.CalledProcessError(2, ["ffmpeg", "-i", str(src)])

    monkeypatch.setattr("karius_academic_system.studio.cli.ingest_to_canonical", _raise_subproc)
    rc_sp, res_sp = _run_cli(["record-unit", proj.project_id, "unit_01", str(md_p)])
    assert rc_sp == 1
    assert res_sp["ok"] is False
    assert "ffmpeg" in res_sp["error"]

