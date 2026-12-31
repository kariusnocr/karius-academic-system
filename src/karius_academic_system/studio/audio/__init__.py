"""Phân hệ Xử lý Âm thanh Đa ngôn ngữ & 6 Thể loại Gỡ băng Ghi âm (ASR)."""

from __future__ import annotations

from karius_academic_system.studio.audio.profiles import (
    ARCHIVAL_RESTORE_FFMPEG_FILTER,
    AUDIO_GENRE_PROFILES,
    OPTIONAL_VI_MODEL,
    RECOMMENDED_WHISPER_MODEL,
    SUPPORTED_ASR_PRESETS,
    AudioGenre,
    AudioGenreProfile,
    DiarizeMode,
    build_multilingual_chapter_regex,
    redact_fieldwork_pii,
    resolve_audio_genre_profile,
)
from karius_academic_system.studio.audio.transcriber import (
    AUDIO_EXTENSIONS,
    AudioInfo,
    TranscriptionResult,
    build_academic_initial_prompt,
    convert_audio_to_wav,
    diarize_segments,
    parse_srt_or_vtt,
    probe_audio_file,
    save_transcript_segments_to_db,
    segment_transcript_chapters,
    segments_to_canonical_document,
    transcribe_audio_file,
    transcribe_audio_with_profile,
)

__all__ = [
    "ARCHIVAL_RESTORE_FFMPEG_FILTER",
    "AUDIO_EXTENSIONS",
    "AUDIO_GENRE_PROFILES",
    "AudioGenre",
    "AudioGenreProfile",
    "AudioInfo",
    "DiarizeMode",
    "OPTIONAL_VI_MODEL",
    "RECOMMENDED_WHISPER_MODEL",
    "SUPPORTED_ASR_PRESETS",
    "TranscriptionResult",
    "build_academic_initial_prompt",
    "build_multilingual_chapter_regex",
    "convert_audio_to_wav",
    "diarize_segments",
    "parse_srt_or_vtt",
    "probe_audio_file",
    "redact_fieldwork_pii",
    "resolve_audio_genre_profile",
    "save_transcript_segments_to_db",
    "segment_transcript_chapters",
    "segments_to_canonical_document",
    "transcribe_audio_file",
    "transcribe_audio_with_profile",
]
