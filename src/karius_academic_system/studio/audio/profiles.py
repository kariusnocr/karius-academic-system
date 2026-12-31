"""Multilingual 99+ & 6-Genre Academic Audio Profiles (`studio/audio/profiles.py`, L3)."""

from __future__ import annotations

import re
from dataclasses import dataclass, fields, replace
from types import MappingProxyType
from typing import Any, Dict, List, Literal, Mapping, Pattern, Sequence, Tuple

from karius_academic_system.foundation.redaction import redact_text
from karius_academic_system.studio.core.ir import TranscriptSegment

AudioGenre = Literal["lecture", "seminar_qa", "interview_fieldwork", "conference_panel", "podcast_audiobook", "oral_history_archival"]
DiarizeMode = Literal["single_lock", "neural_or_heuristic", "interviewer_informant", "host_guest"]

RECOMMENDED_WHISPER_MODEL: str = "large-v3-turbo"
OPTIONAL_VI_MODEL: str = "vinai/PhoWhisper-medium"
OPTIONAL_SENSEVOICE_MODEL: str = "iic/SenseVoiceSmall"
CJK_ROUTING_LANGUAGES = frozenset({"zh", "ja", "ko", "yue"})
ARCHIVAL_RESTORE_FFMPEG_FILTER: str = "highpass=f=80,lowpass=f=7600,afftdn,loudnorm"

SUPPORTED_ASR_PRESETS: Mapping[str, Mapping[str, Any]] = MappingProxyType({
    "large-v3-turbo": MappingProxyType({"engine": "faster_whisper", "model_id": RECOMMENDED_WHISPER_MODEL, "multilingual": True, "languages": "99+", "license": "MIT", "recommended": True}),
    "small": MappingProxyType({"engine": "faster_whisper", "model_id": "small", "multilingual": True, "languages": "99+", "license": "MIT", "recommended": False}),
    "medium": MappingProxyType({"engine": "faster_whisper", "model_id": "medium", "multilingual": True, "languages": "99+", "license": "MIT", "recommended": False}),
    "large-v3": MappingProxyType({"engine": "faster_whisper", "model_id": "large-v3", "multilingual": True, "languages": "99+", "license": "MIT", "recommended": False}),
    "phowhisper-medium": MappingProxyType({"engine": "phowhisper", "model_id": OPTIONAL_VI_MODEL, "multilingual": False, "languages": "vi", "license": "MIT", "recommended": False}),
    "sensevoice-small": MappingProxyType({"engine": "sensevoice", "model_id": OPTIONAL_SENSEVOICE_MODEL, "multilingual": True, "languages": "zh,yue,en,ja,ko", "license": "MIT", "recommended": False}),
})


@dataclass(frozen=True)
class AudioGenreProfile:
    """Immutable transcription configuration profile for an academic audio genre."""

    genre: AudioGenre
    language: str = "auto"
    code_switching: bool = True
    per_segment_lang_detect: bool = False
    diarize_mode: DiarizeMode = "single_lock"
    vad_min_silence_ms: int = 500
    verbatim: bool = False
    anonymize_pii: bool = False
    restore_archival_audio: bool = False
    chunk_prose_paragraphs: bool = False
    low_confidence_threshold: float = 0.65
    translate_to: str = ""
    dual_subtitles: bool = False
    role_labels: Tuple[str, ...] = ()


AUDIO_GENRE_PROFILES: Mapping[AudioGenre, AudioGenreProfile] = MappingProxyType({
    "lecture": AudioGenreProfile(genre="lecture", language="auto", code_switching=True, diarize_mode="single_lock", vad_min_silence_ms=500, role_labels=("Diễn giả 1",)),
    "seminar_qa": AudioGenreProfile(genre="seminar_qa", language="auto", code_switching=True, diarize_mode="neural_or_heuristic", vad_min_silence_ms=300, role_labels=("Chủ tọa", "Diễn giả", "Phản biện", "Câu hỏi")),
    "interview_fieldwork": AudioGenreProfile(genre="interview_fieldwork", language="auto", code_switching=True, diarize_mode="interviewer_informant", vad_min_silence_ms=400, verbatim=True, anonymize_pii=True, role_labels=("Phỏng vấn viên", "Người trả lời")),
    "conference_panel": AudioGenreProfile(genre="conference_panel", language="auto", code_switching=True, per_segment_lang_detect=True, diarize_mode="neural_or_heuristic", vad_min_silence_ms=350, dual_subtitles=True, role_labels=("Diễn giả 1", "Diễn giả 2", "Diễn giả 3", "Diễn giả 4")),
    "podcast_audiobook": AudioGenreProfile(genre="podcast_audiobook", language="auto", code_switching=True, diarize_mode="host_guest", vad_min_silence_ms=450, chunk_prose_paragraphs=True, role_labels=("Host", "Guest")),
    "oral_history_archival": AudioGenreProfile(genre="oral_history_archival", language="auto", code_switching=True, diarize_mode="interviewer_informant", vad_min_silence_ms=550, verbatim=True, restore_archival_audio=True, low_confidence_threshold=0.65, role_labels=("Phỏng vấn viên", "Người trả lời")),
})

_PROFILE_FIELD_NAMES = frozenset(f.name for f in fields(AudioGenreProfile) if f.name != "genre")
_SAFE_ROLE_NAMES = frozenset({"phỏng vấn viên", "interviewer", "người trả lời", "informant", "chủ tọa", "diễn giả", "phản biện", "câu hỏi", "host", "guest"})

_EMAIL_RE: Pattern[str] = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE: Pattern[str] = re.compile(
    r"(?<!\d)(?:\+\d{1,3}[\s.-]?\(?\d{2,4}\)?[\s.-]?\d{3,4}[\s.-]?\d{3,4}|(?:\(0?\d{2,4}\)[\s.-]?|0\d{2,3}[\s.-]?)\d{3}[\s.-]?\d{3,4})(?!\d)"
)
_ID_LABELED_RE: Pattern[str] = re.compile(r"(?i)\b((?:cccd|cmnd|cmnd/cccd|ssn|passport|hộ\s+chiếu|số\s+định\s+danh|id\s*no\.?)\s*[:#-]?\s*)([A-Z0-9-]{7,16})\b")
_SSN_RE: Pattern[str] = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_VN_CCCD_RE: Pattern[str] = re.compile(r"(?<!\d)0\d{11}(?!\d)")

_VI_UNIQUE_RE = re.compile(
    r"[ăđơưĂĐƠƯằắẳẵặầấẩẫậềếểễệỉĩịồốổỗộờớởỡợủũụừứửữựỳỷỹỵạảãẹẻẽọỏõ"
    r"ẰẮẲẴẶẦẤẨẪẬỀẾỂỄỆỈĨỊỒỐỔỖỘỜỚỞỠỢỦŨỤỪỨỬỮỰỲỶỸỴẠẢÃẸẺẼỌỎÕ]"
)
_FR_MARKER_RE = re.compile(r"[çœæÇŒÆ]|\b(?:les|des|une|dans|avec|pour|nous|vous|bonjour|merci)\b", re.I)
_DE_MARKER_RE = re.compile(r"[ßäöüÄÖÜ]|\b(?:der|die|das|und|ist|nicht|mit|eine|auch)\b", re.I)
_ES_MARKER_RE = re.compile(r"[ñÑ¿¡]|\b(?:los|las|una|para|pero|sobre|hola|gracias)\b", re.I)
_EN_MARKER_RE = re.compile(r"\b(?:the|and|that|this|with|from|are|have|we|research|paper|today)\b", re.I)

_MULTILINGUAL_CHAPTER_RE: Pattern[str] = re.compile(
    r"^(?:"
    r"(?:phần\s+(?:thứ\s+)?\d+|chương\s+\d+|mục\s+\d+|bài\s+\d+|kết\s+luận|tổng\s+kết|giới\s+thiệu|mở\s+đầu|hỏi\s+đáp|phản\s+biện)\b|"
    r"(?:part\s+\d+|chapter\s+\d+|section\s+\d+|module\s+\d+|unit\s+\d+|lesson\s+\d+|introduction|conclusion|summary|q\s*&\s*a)\b|"
    r"(?:partie\s+\d+|chapitre\s+\d+|introduction|conclusion|résumé)\b|"
    r"(?:teil\s+\d+|kapitel\s+\d+|abschnitt\s+\d+|einleitung|fazit|zusammenfassung)\b|"
    r"(?:parte\s+\d+|capítulo\s+\d+|sección\s+\d+|introducción|conclusión|resumen)\b|"
    r"(?:часть\s+\d+|глава\s+\d+|раздел\s+\d+|введение|заключение|итоги)\b|"
    r"(?:第[一二三四五六七八九十百零\d]+[部分章节讲课節講]|引言|导论|導論|总结|總結|结论|結論)|"
    r"(?:第[一二三四五六七八九十\d]+[部章節回講]|はじめに|導入|まとめ|結論)|"
    r"(?:제\s*\d+\s*[부장절강]|\d+\s*[부장절강]|서론|결론|요약)|"
    r"(?:الفصل\s+[\d\u0660-\u0669]+|الجزء\s+[\d\u0660-\u0669]+|القسم\s+[\d\u0660-\u0669]+|مقدمة|خاتمة|ملخص)"
    r")",
    re.I,
)


def build_multilingual_chapter_regex() -> Pattern[str]:
    """Return compiled regex detecting chapter cues across vi/en/fr/de/es/zh/ja/ko/ru/ar."""
    return _MULTILINGUAL_CHAPTER_RE


def resolve_audio_genre_profile(genre: str = "lecture", **overrides: Any) -> AudioGenreProfile:
    """Resolve one of the 6 canonical `AudioGenreProfile` definitions with optional overrides."""
    key = str(genre or "lecture").strip().lower()
    if key not in AUDIO_GENRE_PROFILES:
        raise ValueError(f"Unsupported audio genre '{genre}'. Valid genres: {', '.join(AUDIO_GENRE_PROFILES)}")
    base = AUDIO_GENRE_PROFILES[key]  # type: ignore[index]
    clean: Dict[str, Any] = {}
    for name, val in overrides.items():
        if name not in _PROFILE_FIELD_NAMES:
            raise ValueError(f"Unknown AudioGenreProfile override field: '{name}'")
        if val is not None:
            clean[name] = tuple(str(x) for x in val) if (name == "role_labels" and not isinstance(val, tuple)) else val
    return replace(base, **clean) if clean else base


def normalize_confidence_01(value: float) -> float:
    """Normalize ASR confidence from either `0..1` or `0..100` into `[0.0, 1.0]`."""
    raw = float(value)
    return round(max(0.0, min(1.0, raw / 100.0 if raw > 1.0 else raw)), 4)


def format_hms_plain(seconds: float) -> str:
    """Format seconds as `HH:MM:SS`."""
    hrs, rem = divmod(max(0, int(round(float(seconds or 0.0)))), 3600)
    mins, secs = divmod(rem, 60)
    return f"{hrs:02d}:{mins:02d}:{secs:02d}"


def detect_segment_language(text: str, fallback: str = "") -> str:
    """Lightweight script & lexical detector for per-segment multilingual labeling."""
    sample = str(text or "").strip()
    if not sample:
        return fallback
    if any("\u3040" <= ch <= "\u30ff" for ch in sample):
        return "ja"
    if any("\uac00" <= ch <= "\ud7af" or "\u1100" <= ch <= "\u11ff" for ch in sample):
        return "ko"
    if any("\u4e00" <= ch <= "\u9fff" for ch in sample):
        return "zh"
    if any("\u0400" <= ch <= "\u04ff" for ch in sample):
        return "ru"
    if any("\u0600" <= ch <= "\u06ff" for ch in sample):
        return "ar"
    if _VI_UNIQUE_RE.search(sample):
        return "vi"
    for code, rx in (("fr", _FR_MARKER_RE), ("de", _DE_MARKER_RE), ("es", _ES_MARKER_RE), ("en", _EN_MARKER_RE)):
        if rx.search(sample):
            return code
    return fallback if fallback and fallback != "auto" else "en"


def redact_fieldwork_pii(text: str) -> Tuple[str, int]:
    """Redact secrets (L0 redaction), emails, phone numbers, and IDs for fieldwork transcripts."""
    out, total = redact_text(text)
    for pat, repl in ((_EMAIL_RE, "[REDACTED_EMAIL]"), (_ID_LABELED_RE, r"\1[REDACTED_ID]"), (_SSN_RE, "[REDACTED_ID]"), (_VN_CCCD_RE, "[REDACTED_ID]"), (_PHONE_RE, "[REDACTED_PHONE]")):
        out, n = pat.subn(repl, out)
        total += n
    return out, total


def merge_prose_segments(segments: Sequence[TranscriptSegment], *, max_gap_sec: float = 6.0, max_chars: int = 650) -> List[TranscriptSegment]:
    """Merge consecutive same-speaker ASR segments into coherent prose paragraphs."""
    merged: List[TranscriptSegment] = []
    for seg in segments:
        if merged and merged[-1].speaker == seg.speaker and (seg.start_sec - merged[-1].end_sec) <= max_gap_sec and (len(merged[-1].text) + len(seg.text) + 1) <= max_chars:
            prev = merged[-1]
            merged[-1] = TranscriptSegment(
                start_sec=prev.start_sec, end_sec=max(prev.end_sec, seg.end_sec), text=f"{prev.text} {seg.text}".strip(),
                speaker=prev.speaker, confidence=round((prev.confidence + seg.confidence) / 2.0, 2),
                language=prev.language or seg.language, slide_asset_id=prev.slide_asset_id or seg.slide_asset_id,
            )
        else:
            merged.append(TranscriptSegment(**seg.to_dict()))
    return merged


def apply_profile_postprocess(
    segments: Sequence[TranscriptSegment], profile: AudioGenreProfile, *, det_lang: str, is_metadata_only: bool
) -> Tuple[List[TranscriptSegment], List[Dict[str, Any]], int]:
    """Apply per-genre prose merge, per-segment language ID, PII redaction, and low-confidence review marks."""
    work = merge_prose_segments(segments) if (profile.chunk_prose_paragraphs and not profile.verbatim) else [TranscriptSegment(**s.to_dict()) for s in segments]
    informant_map: Dict[str, str] = {}
    pii_count = 0
    seg_meta: List[Dict[str, Any]] = []
    for idx, seg in enumerate(work):
        if profile.per_segment_lang_detect:
            seg.language = detect_segment_language(seg.text, seg.language or det_lang)
        elif not seg.language:
            seg.language = "" if det_lang == "auto" else det_lang
        if profile.anonymize_pii:
            seg.text, hits = redact_fieldwork_pii(seg.text)
            pii_count += hits
            spk_low = seg.speaker.strip().lower()
            if spk_low and spk_low not in _SAFE_ROLE_NAMES and not spk_low.startswith(("diễn giả ", "speaker_", "[informant_")):
                informant_map.setdefault(spk_low, f"[INFORMANT_{len(informant_map) + 1:02d}]")
                seg.speaker = informant_map[spk_low]
        conf_01 = normalize_confidence_01(seg.confidence)
        needs_review = (not is_metadata_only) and (conf_01 < profile.low_confidence_threshold)
        if needs_review and "[không rõ " not in seg.text:
            seg.text = f"{seg.text} [không rõ {format_hms_plain(seg.start_sec)}]".strip()
        role = seg.speaker or (profile.role_labels[0] if profile.role_labels else "")
        seg_meta.append({"segment_idx": idx, "detected_language": seg.language, "genre_profile": profile.genre, "speaker_role": role, "confidence": conf_01, "needs_review": 1 if needs_review else 0})
    return work, seg_meta, pii_count


def suggest_asr_engine_hint(language: str = "auto", engine: str = "auto") -> Dict[str, Any]:
    """Return CJK/multilingual ASR routing hint favoring optional SenseVoice/FunASR for zh/ja/ko/yue."""
    eng = str(engine or "auto").strip().lower()
    lang_base = str(language or "auto").strip().lower().split("-")[0].split("_")[0]
    if eng in {"sensevoice", "funasr"}:
        return {"engine": "sensevoice", "fallback_engine": "faster_whisper", "model_id": OPTIONAL_SENSEVOICE_MODEL, "reason": "explicit_sensevoice", "cjk_optimized": True}
    if lang_base in CJK_ROUTING_LANGUAGES:
        return {"engine": "sensevoice", "fallback_engine": "faster_whisper", "model_id": OPTIONAL_SENSEVOICE_MODEL, "reason": f"cjk_language:{lang_base}", "cjk_optimized": True}
    return {"engine": "faster_whisper", "fallback_engine": "whisper_cli", "model_id": RECOMMENDED_WHISPER_MODEL, "reason": "default_multilingual", "cjk_optimized": False}


__all__ = [
    "ARCHIVAL_RESTORE_FFMPEG_FILTER", "AUDIO_GENRE_PROFILES", "AudioGenre", "AudioGenreProfile",
    "CJK_ROUTING_LANGUAGES", "DiarizeMode", "OPTIONAL_SENSEVOICE_MODEL", "OPTIONAL_VI_MODEL",
    "RECOMMENDED_WHISPER_MODEL", "SUPPORTED_ASR_PRESETS", "apply_profile_postprocess",
    "build_multilingual_chapter_regex", "detect_segment_language", "format_hms_plain",
    "merge_prose_segments", "normalize_confidence_01", "redact_fieldwork_pii",
    "resolve_audio_genre_profile", "suggest_asr_engine_hint",
]
