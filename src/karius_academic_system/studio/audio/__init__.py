"""Phân hệ Xử lý Âm thanh & Gỡ băng Ghi âm (ASR)."""

from __future__ import annotations

from karius_academic_system.studio.audio.transcriber import (
    AUDIO_EXTENSIONS,
    AudioInfo,
    TranscriptionResult,
    convert_audio_to_wav,
    diarize_segments,
    parse_srt_or_vtt,
    probe_audio_file,
    segments_to_canonical_document,
    transcribe_audio_file,
)

__all__ = [
    "AUDIO_EXTENSIONS",
    "AudioInfo",
    "TranscriptionResult",
    "convert_audio_to_wav",
    "diarize_segments",
    "parse_srt_or_vtt",
    "probe_audio_file",
    "segments_to_canonical_document",
    "transcribe_audio_file",
]
