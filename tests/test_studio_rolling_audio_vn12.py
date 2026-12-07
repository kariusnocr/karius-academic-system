"""Tests cho rolling audio (ADTS AAC, silencedetect) và Word DOCX preset `standard_vn_12`."""

from __future__ import annotations

import json
import subprocess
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
from karius_academic_system.studio.builders.docx_builder import (
    DOCX_THEMES,
    build_docx,
    verify_docx,
)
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
