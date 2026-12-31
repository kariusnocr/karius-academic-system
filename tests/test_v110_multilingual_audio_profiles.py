"""Wave 1B (`WP-1.3`) Tests: Multilingual 99+ & 6-Genre Audio Profiles + Additive `media_segments`."""

from __future__ import annotations

import ast
import sqlite3
import struct
import sys
import types
import wave
from pathlib import Path
from typing import Any, Dict, List, Tuple
from unittest import mock

import pytest

from karius_academic_system.store.schema_v1_v9 import (
    _CHUNKS_FTS5_SQL,
    _FTS5_SCHEMA_SQL,
    _NOTES_FTS5_SQL,
    _SCHEMA_SQL,
    _SCHEMA_V2_SQL,
    _SCHEMA_V3_SQL,
    _SCHEMA_V4_SQL,
    _SCHEMA_V5_SQL,
    _SCHEMA_V6_SQL,
    _SCHEMA_V7_SQL,
    _SCHEMA_V8_SQL,
    _SCHEMA_V9_SQL,
)
from karius_academic_system.store.schema_v10 import apply_schema_v10
from karius_academic_system.store.sqlite_store import StorageDB
from karius_academic_system.studio.audio import (
    ARCHIVAL_RESTORE_FFMPEG_FILTER,
    AUDIO_GENRE_PROFILES,
    OPTIONAL_VI_MODEL,
    RECOMMENDED_WHISPER_MODEL,
    SUPPORTED_ASR_PRESETS,
    AudioGenreProfile,
    build_academic_initial_prompt,
    build_multilingual_chapter_regex,
    redact_fieldwork_pii,
    resolve_audio_genre_profile,
    save_transcript_segments_to_db,
    segment_transcript_chapters,
    transcribe_audio_with_profile,
    transcriber,
)
from karius_academic_system.studio.core.engines import detect_all_engines, detect_asr_engines
from karius_academic_system.studio.core.ir import TranscriptSegment


def _make_wav(path: Path, duration_sec: float = 1.0, sample_rate: int = 16000) -> Path:
    n_frames = int(duration_sec * sample_rate)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(struct.pack("<" + "h" * n_frames, *([0] * n_frames)))
    return path


def _install_fake_whisper(
    segments_spec: List[Dict[str, Any]],
    *,
    info_lang: str = "vi",
    duration: float = 30.0,
) -> Tuple[Any, Dict[str, Any]]:
    captured: Dict[str, Any] = {}

    class _FakeSeg:
        def __init__(self, spec: Dict[str, Any]) -> None:
            self.start = spec["start"]
            self.end = spec["end"]
            self.text = spec["text"]
            if "language" in spec:
                self.language = spec["language"]
            if "confidence" in spec:
                self.confidence = spec["confidence"]
            if "avg_logprob" in spec:
                self.avg_logprob = spec["avg_logprob"]

    lang_val = info_lang
    dur_val = duration

    class _FakeInfo:
        language = lang_val
        duration = dur_val

    class _FakeWhisperModel:
        def __init__(self, model_size: str, **kwargs: Any) -> None:
            captured["model_size"] = model_size
            captured["init_kwargs"] = kwargs

        def transcribe(self, audio_path: str, **kwargs: Any) -> Tuple[List[Any], Any]:
            captured["audio_path"] = audio_path
            captured["transcribe_kwargs"] = kwargs
            return [_FakeSeg(s) for s in segments_spec], _FakeInfo()

    return types.SimpleNamespace(WhisperModel=_FakeWhisperModel), captured


def test_six_audio_genre_profiles_and_presets() -> None:
    expected = {
        "lecture",
        "seminar_qa",
        "interview_fieldwork",
        "conference_panel",
        "podcast_audiobook",
        "oral_history_archival",
    }
    assert set(AUDIO_GENRE_PROFILES.keys()) == expected
    assert RECOMMENDED_WHISPER_MODEL == "large-v3-turbo"
    assert OPTIONAL_VI_MODEL == "vinai/PhoWhisper-medium"
    assert "large-v3-turbo" in SUPPORTED_ASR_PRESETS
    assert "phowhisper-medium" in SUPPORTED_ASR_PRESETS

    assert AUDIO_GENRE_PROFILES["lecture"].diarize_mode == "single_lock"
    assert AUDIO_GENRE_PROFILES["lecture"].vad_min_silence_ms == 500
    assert AUDIO_GENRE_PROFILES["lecture"].code_switching is True

    assert AUDIO_GENRE_PROFILES["seminar_qa"].diarize_mode == "neural_or_heuristic"
    assert AUDIO_GENRE_PROFILES["seminar_qa"].vad_min_silence_ms == 300
    assert AUDIO_GENRE_PROFILES["seminar_qa"].role_labels == ("Chủ tọa", "Diễn giả", "Phản biện", "Câu hỏi")

    assert AUDIO_GENRE_PROFILES["interview_fieldwork"].diarize_mode == "interviewer_informant"
    assert AUDIO_GENRE_PROFILES["interview_fieldwork"].verbatim is True
    assert AUDIO_GENRE_PROFILES["interview_fieldwork"].anonymize_pii is True
    assert AUDIO_GENRE_PROFILES["interview_fieldwork"].role_labels == ("Phỏng vấn viên", "Người trả lời")

    assert AUDIO_GENRE_PROFILES["conference_panel"].diarize_mode == "neural_or_heuristic"
    assert AUDIO_GENRE_PROFILES["conference_panel"].vad_min_silence_ms == 350
    assert AUDIO_GENRE_PROFILES["conference_panel"].language == "auto"
    assert AUDIO_GENRE_PROFILES["conference_panel"].per_segment_lang_detect is True
    assert AUDIO_GENRE_PROFILES["conference_panel"].dual_subtitles is True

    assert AUDIO_GENRE_PROFILES["podcast_audiobook"].diarize_mode == "host_guest"
    assert AUDIO_GENRE_PROFILES["podcast_audiobook"].vad_min_silence_ms == 450
    assert AUDIO_GENRE_PROFILES["podcast_audiobook"].chunk_prose_paragraphs is True
    assert AUDIO_GENRE_PROFILES["podcast_audiobook"].role_labels == ("Host", "Guest")

    assert AUDIO_GENRE_PROFILES["oral_history_archival"].diarize_mode == "interviewer_informant"
    assert AUDIO_GENRE_PROFILES["oral_history_archival"].verbatim is True
    assert AUDIO_GENRE_PROFILES["oral_history_archival"].restore_archival_audio is True
    assert AUDIO_GENRE_PROFILES["oral_history_archival"].low_confidence_threshold == 0.65

    custom = resolve_audio_genre_profile("lecture", language="vi", translate_to="en", dual_subtitles=True)
    assert isinstance(custom, AudioGenreProfile)
    assert custom.genre == "lecture"
    assert custom.language == "vi"
    assert custom.translate_to == "en"
    assert custom.dual_subtitles is True

    with pytest.raises(ValueError):
        resolve_audio_genre_profile("unknown_genre")
    with pytest.raises(ValueError):
        resolve_audio_genre_profile("lecture", invalid_flag=True)


def test_lecture_and_seminar_qa_profiles(tmp_path: Path) -> None:
    wav_p = _make_wav(tmp_path / "session.wav", duration_sec=1.0)
    raw_segs = [
        {"start": 0.0, "end": 3.0, "text": "Hôm nay ta xét eigenvalue trong đại số tuyến tính phải không?"},
        {"start": 8.0, "end": 11.5, "text": "Đúng vậy, định lý phổ áp dụng cho ma trận đối xứng."},
        {"start": 16.0, "end": 19.0, "text": "Phản biện xin đặt câu hỏi về điều kiện biên?"},
        {"start": 23.0, "end": 26.0, "text": "Cảm ơn câu hỏi, ta kiểm chứng ngay."},
    ]
    fake_mod, captured = _install_fake_whisper(raw_segs, info_lang="vi", duration=26.0)
    with (
        mock.patch.dict(sys.modules, {"faster_whisper": fake_mod}),
        mock.patch.object(transcriber, "has_python_module", side_effect=lambda m: m == "faster_whisper"),
    ):
        lec_profile = resolve_audio_genre_profile("lecture")
        lec_doc, lec_tr = transcribe_audio_with_profile(
            wav_p, lec_profile, glossary_terms=["eigenvalue", "định lý phổ"]
        )
        assert captured["model_size"] == "large-v3-turbo"
        assert captured["transcribe_kwargs"]["language"] is None
        assert captured["transcribe_kwargs"]["vad_parameters"] == {"min_silence_duration_ms": 500}
        assert "eigenvalue" in str(captured["transcribe_kwargs"]["initial_prompt"])
        assert {s.speaker for s in lec_tr.segments} == {"Diễn giả 1"}
        assert lec_tr.genre_profile == "lecture"
        assert lec_doc.metadata.extra["genre_profile"] == "lecture"

        sem_profile = resolve_audio_genre_profile("seminar_qa")
        _, sem_tr = transcribe_audio_with_profile(wav_p, sem_profile)
        assert captured["transcribe_kwargs"]["vad_parameters"] == {"min_silence_duration_ms": 300}
        assert [s.speaker for s in sem_tr.segments] == ["Chủ tọa", "Diễn giả", "Phản biện", "Câu hỏi"]
        assert sem_tr.genre_profile == "seminar_qa"


def test_interview_fieldwork_verbatim_and_pii_redaction(tmp_path: Path) -> None:
    fake_key = "sk-" + "proj-" + "1234567890abcdef"
    srt_p = tmp_path / "fieldwork.srt"
    srt_p.write_text(
        "1\n00:00:01,000 --> 00:00:05,000\nPhỏng vấn viên: Xin anh chia sẻ kinh nghiệm thực địa.\n\n"
        f"2\n00:00:06,000 --> 00:00:12,000\nNguyễn Văn An: Ừm, email tôi là an.nguyen@example.org, "
        f"số điện thoại 0912-345-678, CCCD: 079091001234 và khóa {fake_key}.\n\n"
        "3\n00:00:13,000 --> 00:00:16,000\nNguyễn Văn An: Dạ vâng, lưu tại C:\\Users\\An\\field.txt.\n",
        encoding="utf-8",
    )
    profile = resolve_audio_genre_profile("interview_fieldwork")
    doc, tr = transcribe_audio_with_profile(srt_p, profile)

    assert tr.genre_profile == "interview_fieldwork"
    assert len(tr.segments) == 3  # verbatim=True preserves turns without collapsing
    assert tr.segments[0].speaker == "Phỏng vấn viên"
    assert tr.segments[1].speaker == "[INFORMANT_01]"
    assert tr.segments[2].speaker == "[INFORMANT_01]"
    combined = " ".join(s.text for s in tr.segments)
    assert "an.nguyen@example.org" not in combined
    assert "0912-345-678" not in combined
    assert "079091001234" not in combined
    assert fake_key not in combined
    assert "[REDACTED_EMAIL]" in combined
    assert "[REDACTED_PHONE]" in combined
    assert "[REDACTED_ID]" in combined
    assert "[REDACTED_OPENAI_KEY]" in combined
    assert "<USER_HOME>" in combined
    assert doc.metadata.extra["pii_redactions"] >= 5

    clean, hits = redact_fieldwork_pii("Contact +84 988 111 222 or SSN 123-45-6789")
    assert hits >= 2 and "[REDACTED_PHONE]" in clean and "[REDACTED_ID]" in clean


def test_conference_panel_multilingual_auto_and_code_switching(tmp_path: Path) -> None:
    wav_p = _make_wav(tmp_path / "panel.wav", duration_sec=1.0)
    raw_segs = [
        {"start": 0.0, "end": 4.0, "text": "Welcome to the international research panel today."},
        {"start": 7.5, "end": 12.0, "text": "Nghiên cứu định lượng tiếng Việt về chuyển mã học thuật."},
        {"start": 16.0, "end": 20.0, "text": "本研究では多言語モデルの評価を行います。"},
        {"start": 24.0, "end": 28.0, "text": "Bonjour, nous présentons les résultats expérimentaux."},
    ]
    fake_mod, captured = _install_fake_whisper(raw_segs, info_lang="en", duration=28.0)
    with (
        mock.patch.dict(sys.modules, {"faster_whisper": fake_mod}),
        mock.patch.object(transcriber, "has_python_module", side_effect=lambda m: m == "faster_whisper"),
    ):
        profile = resolve_audio_genre_profile("conference_panel")
        doc, tr = transcribe_audio_with_profile(wav_p, profile, glossary_terms=["HippoRAG", "GraphRAG"])

    assert captured["transcribe_kwargs"]["language"] is None
    assert captured["transcribe_kwargs"]["vad_parameters"] == {"min_silence_duration_ms": 350}
    assert [s.language for s in tr.segments] == ["en", "vi", "ja", "fr"]
    assert doc.metadata.extra["dual_subtitles"] is True
    prompt = build_academic_initial_prompt(glossary_terms=["HippoRAG"], language="auto", code_switching=True)
    assert "code-switching" in prompt.lower() and "HippoRAG" in prompt


def test_podcast_audiobook_prose_merge_and_host_guest_labels(tmp_path: Path) -> None:
    srt_p = tmp_path / "podcast.srt"
    srt_p.write_text(
        "1\n00:00:00,000 --> 00:00:03,000\nHost: Welcome back to the science podcast.\n\n"
        "2\n00:00:03,500 --> 00:00:06,500\nHost: Today we examine SQLite vector indexing.\n\n"
        "3\n00:00:07,000 --> 00:00:10,000\nHost: Let us hear from our guest researcher.\n\n"
        "4\n00:00:11,000 --> 00:00:15,000\nGuest: Thanks for having me on the show.\n",
        encoding="utf-8",
    )
    profile = resolve_audio_genre_profile("podcast_audiobook")
    _, tr = transcribe_audio_with_profile(srt_p, profile)
    assert len(tr.segments) == 2
    assert tr.segments[0].speaker == "Host"
    assert tr.segments[0].start_sec == 0.0 and tr.segments[0].end_sec == 10.0
    assert "SQLite vector indexing" in tr.segments[0].text
    assert tr.segments[1].speaker == "Guest"


def test_oral_history_archival_restore_anti_hallucination_and_low_confidence(tmp_path: Path) -> None:
    wav_p = _make_wav(tmp_path / "cassette.wav", duration_sec=1.0)
    raw_segs = [
        {"start": 0.0, "end": 5.0, "text": "Câu chuyện năm 1968 tại làng cổ.", "confidence": 0.92},
        {"start": 65.0, "end": 71.0, "text": "Đoạn băng bị rè nền không nghe rõ tên địa danh.", "confidence": 0.42},
    ]
    fake_mod, captured = _install_fake_whisper(raw_segs, info_lang="vi", duration=72.0)
    ffmpeg_cmds: List[List[str]] = []

    def _fake_run(cmd: List[str], **kwargs: Any) -> Any:
        ffmpeg_cmds.append(list(cmd))
        out_path = Path(cmd[-1])
        out_path.write_bytes(wav_p.read_bytes())
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    with (
        mock.patch.dict(sys.modules, {"faster_whisper": fake_mod}),
        mock.patch.object(transcriber, "has_python_module", side_effect=lambda m: m == "faster_whisper"),
        mock.patch.object(transcriber, "find_cli_tool", side_effect=lambda name: "ffmpeg" if name == "ffmpeg" else None),
        mock.patch.object(transcriber.subprocess, "run", side_effect=_fake_run),
    ):
        profile = resolve_audio_genre_profile("oral_history_archival")
        doc, tr = transcribe_audio_with_profile(wav_p, profile)

    assert len(ffmpeg_cmds) == 1
    assert ARCHIVAL_RESTORE_FFMPEG_FILTER in ffmpeg_cmds[0]
    assert captured["transcribe_kwargs"]["condition_on_previous_text"] is False
    assert "[không rõ 00:01:05]" in tr.segments[1].text
    assert "[không rõ " not in tr.segments[0].text
    assert tr.segment_metadata[0]["needs_review"] == 0
    assert tr.segment_metadata[1]["needs_review"] == 1
    assert doc.metadata.extra["needs_review_count"] == 1
    assert any(b.needs_review for b in doc.blocks)

    with StorageDB(tmp_path / "archival.db") as db:
        saved = save_transcript_segments_to_db(db, "tape_01", tr.segments, genre_profile=profile.genre)
        assert saved["ok"] is True and saved["count"] == 2
        rows = db.get_media_segments("tape_01")
        assert rows[0]["genre_profile"] == "oral_history_archival"
        assert rows[0]["needs_review"] == 0
        assert rows[1]["needs_review"] == 1
        assert rows[1]["confidence"] == pytest.approx(0.42, abs=0.01)


def test_multilingual_chapter_cues_across_ten_languages() -> None:
    rx = build_multilingual_chapter_regex()
    samples = {
        "vi": "Chương 2: Phương trình vi phân",
        "en": "Chapter 3: Spectral Methods",
        "fr": "Chapitre 4: Analyse numérique",
        "de": "Kapitel 5: Lineare Operatoren",
        "es": "Capítulo 6: Teoría de grafos",
        "zh": "第二章 量子力学基础",
        "ja": "第3章 統計力学入門",
        "ko": "제2장 확률 과정",
        "ru": "Глава 4: Дифференциальные уравнения",
        "ar": "الفصل 2: التحليل الرياضي",
    }
    for lang, text in samples.items():
        assert rx.match(text), f"Failed to match chapter cue for {lang}: {text}"

    segs = [
        TranscriptSegment(0.0, 5.0, "Mở đầu bài giảng."),
        TranscriptSegment(10.0, 15.0, "Chapter 2: Methodology"),
        TranscriptSegment(20.0, 25.0, "第二章 结果分析"),
        TranscriptSegment(30.0, 35.0, "Глава 3: Выводы"),
    ]
    chapters = segment_transcript_chapters(segs)
    assert len(chapters) == 4


def _create_legacy_v10_db_without_v110_columns(db_path: Path) -> None:
    conn = sqlite3.connect(str(db_path))
    try:
        for script in (
            _SCHEMA_SQL,
            _FTS5_SCHEMA_SQL,
            _SCHEMA_V2_SQL,
            _SCHEMA_V3_SQL,
            _SCHEMA_V4_SQL,
            _SCHEMA_V5_SQL,
            _SCHEMA_V6_SQL,
            _SCHEMA_V7_SQL,
            _SCHEMA_V8_SQL,
            _SCHEMA_V9_SQL,
            _CHUNKS_FTS5_SQL,
            _NOTES_FTS5_SQL,
        ):
            conn.executescript(script)
        conn.execute("PRAGMA user_version = 9")
        apply_schema_v10(conn, previous_version=9)
        conn.execute(
            "INSERT INTO media_segments(file_id, segment_idx, start_sec, end_sec, transcript, visual_summary, anatomy_json, keyframe_relpath, created_at) "
            "VALUES ('legacy_audio', 0, 0.0, 12.0, '[00:00:00] Diễn giả 1: Dữ liệu v1.0.0 cũ.', '', '{}', '', '2026-01-01T00:00:00Z')"
        )
        conn.commit()
    finally:
        conn.close()


def test_sqlite_media_segments_additive_migration_fresh_and_legacy(tmp_path: Path) -> None:
    expected_cols = {"detected_language", "genre_profile", "speaker_role", "confidence", "needs_review"}
    expected_idxs = {"idx_media_segments_lang_genre", "idx_media_segments_review"}

    # 1. Fresh DB
    with StorageDB(tmp_path / "fresh.db") as db:
        cols = {r[1] for r in db._conn.execute("PRAGMA table_info(media_segments)").fetchall()}
        idxs = {r[0] for r in db._conn.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()}
        assert expected_cols.issubset(cols)
        assert expected_idxs.issubset(idxs)

        # Legacy caller omitting the 5 new columns still works cleanly with defaults
        res = db.upsert_media_segments(
            "vid_legacy_caller",
            [{"segment_idx": 0, "start_sec": 0.0, "end_sec": 10.0, "transcript": "Nội dung bài giảng."}],
        )
        assert res["ok"] is True
        row = db.get_media_segments("vid_legacy_caller")[0]
        assert row["detected_language"] == ""
        assert row["genre_profile"] == "lecture"
        assert row["speaker_role"] == ""
        assert row["confidence"] == 1.0
        assert row["needs_review"] == 0

        # Full multilingual + review metadata round-trip
        db.upsert_media_segments(
            "panel_01",
            [
                {
                    "segment_idx": 0,
                    "start_sec": 0.0,
                    "end_sec": 15.0,
                    "transcript": "[00:00:00] Diễn giả 1: Quantum optics review.",
                    "detected_language": "en",
                    "genre_profile": "conference_panel",
                    "speaker_role": "Diễn giả 1",
                    "confidence": 0.94,
                    "needs_review": 0,
                },
                {
                    "segment_idx": 1,
                    "start_sec": 16.0,
                    "end_sec": 30.0,
                    "transcript": "[00:00:16] Diễn giả 2: Thảo luận quang học lượng tử [không rõ 00:00:16].",
                    "detected_language": "vi",
                    "genre_profile": "conference_panel",
                    "speaker_role": "Diễn giả 2",
                    "confidence": 0.51,
                    "needs_review": 1,
                },
            ],
        )
        all_rows = db.get_media_segments("panel_01")
        assert len(all_rows) == 2
        assert all_rows[0]["detected_language"] == "en"
        assert all_rows[1]["detected_language"] == "vi"
        assert all_rows[1]["needs_review"] == 1
        assert all_rows[1]["speaker_role"] == "Diễn giả 2"

        hits = db.search_media_segments("quang học lượng tử")
        assert len(hits) == 1
        assert hits[0]["genre_profile"] == "conference_panel"
        assert hits[0]["needs_review"] == 1

    # 2. Non-destructive upgrade of legacy v1.0.0 DB
    legacy_db_path = tmp_path / "legacy_v10.db"
    _create_legacy_v10_db_without_v110_columns(legacy_db_path)
    with StorageDB(legacy_db_path) as db:
        cols = {r[1] for r in db._conn.execute("PRAGMA table_info(media_segments)").fetchall()}
        idxs = {r[0] for r in db._conn.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()}
        assert expected_cols.issubset(cols)
        assert expected_idxs.issubset(idxs)
        assert db._conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"

        preserved = db.get_media_segments("legacy_audio")
        assert len(preserved) == 1
        assert "Dữ liệu v1.0.0 cũ." in preserved[0]["transcript"]
        assert preserved[0]["genre_profile"] == "lecture"
        assert preserved[0]["confidence"] == 1.0
        assert preserved[0]["needs_review"] == 0


def test_engines_report_multilingual_whisper_and_optional_phowhisper_without_heavy_imports() -> None:
    asr = detect_asr_engines()
    assert asr["faster_whisper"]["recommended_model"] == "large-v3-turbo"
    assert asr["faster_whisper"]["multilingual"] is True
    assert isinstance(asr["faster_whisper"]["available"], bool)
    assert asr["phowhisper"]["recommended_model"] == "vinai/PhoWhisper-medium"
    assert asr["phowhisper"]["optional"] is True
    assert isinstance(asr["phowhisper"]["available"], bool)

    report = detect_all_engines()
    assert "phowhisper" in report["python_modules"]
    assert "asr_models" in report
    assert report["recommended"]["asr_model"] == "large-v3-turbo"


def test_audio_profiles_and_transcriber_obey_l3_dag_and_loc_limits() -> None:
    root = Path(__file__).resolve().parents[1] / "src" / "karius_academic_system"
    profiles_p = root / "studio" / "audio" / "profiles.py"
    transcriber_p = root / "studio" / "audio" / "transcriber.py"
    assert len(profiles_p.read_text(encoding="utf-8").splitlines()) <= 240
    assert len(transcriber_p.read_text(encoding="utf-8").splitlines()) <= 620

    for fp in (profiles_p, transcriber_p):
        tree = ast.parse(fp.read_text(encoding="utf-8"))
        mods: List[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods.extend(a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                mods.append(node.module)
        for forbidden in ("karius_academic_system.ops", "karius_academic_system.ai", "karius_academic_system.cli", "python_mcp_hub"):
            assert not any(m == forbidden or m.startswith(forbidden + ".") for m in mods), f"L3 DAG violation in {fp.name}: {forbidden}"
