"""Phân hệ Xử lý Âm thanh, VAD, Phân tách Người nói & Gỡ băng Ghi âm (ASR)."""

from __future__ import annotations

from karius_academic_system.studio.audio.processor import (
    AudioAnalysisResult,
    SpeechInterval,
    analyze_audio_file,
    compute_audio_fingerprint,
    detect_speech_segments_wav,
    plan_audio_chunks,
    prepare_speech_wav,
)
from karius_academic_system.studio.audio.transcriber import (
    TranscriptionResult,
    diarize_segments,
    parse_srt_or_vtt,
    segments_to_canonical_document,
    transcribe_audio_file,
)

__all__ = [
    "AudioAnalysisResult",
    "SpeechInterval",
    "TranscriptionResult",
    "analyze_audio_file",
    "compute_audio_fingerprint",
    "detect_speech_segments_wav",
    "diarize_segments",
    "parse_srt_or_vtt",
    "plan_audio_chunks",
    "prepare_speech_wav",
    "segments_to_canonical_document",
    "transcribe_audio_file",
]
