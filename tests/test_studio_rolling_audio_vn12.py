"""Tests cho Task 1: Pure-Python ADTS AAC parser/slicer & ffmpeg silencedetect speech intervals."""

from __future__ import annotations

import json
import subprocess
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
