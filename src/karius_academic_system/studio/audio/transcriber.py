"""Multilingual 99+ & 6-Genre Audio ASR, Diarization, VAD & SQLite Persistence (`transcriber.py`, L3)."""

from __future__ import annotations

import contextlib
import importlib.util
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import urllib.request
import uuid
import wave
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from karius_academic_system.core.file_types import AUDIO_EXTS as AUDIO_EXTENSIONS
from karius_academic_system.studio.audio import profiles as _ap
from karius_academic_system.studio.audio.profiles import RECOMMENDED_WHISPER_MODEL, AudioGenreProfile
from karius_academic_system.studio.audio.slide_align import align_transcript_with_slides_file
from karius_academic_system.studio.builders.markup_builder import build_dual_subtitles_srt, build_dual_subtitles_vtt
from karius_academic_system.studio.core.engines import find_cli_tool, has_python_module
from karius_academic_system.studio.core.ir import (
    BlockType,
    CanonicalDocument,
    DocBlock,
    DocumentMetadata,
    TranscriptSegment,
    format_timestamp,
)
from karius_academic_system.studio.core.normalizer import PersonalLexicon, normalize_document
from karius_academic_system.studio.vision.vision_llm import PROMPT_TRANSCRIBE_AUDIO, VisionLLMClient

_CHAPTER_CUE_RE = _ap.build_multilingual_chapter_regex()
_SENSEVOICE_TAG_RE = re.compile(r"<\|([^|]+)\|>")
_SENSEVOICE_LANG_TAGS = frozenset({"zh", "en", "yue", "ja", "ko", "vi", "fr", "de", "es"})
_DEFAULT_VI_ACADEMIC_TERMS: Tuple[str, ...] = ("giải tích", "đại số tuyến tính", "xác suất thống kê", "vật lý lượng tử", "hóa học hữu cơ", "thuật toán", "phương trình vi phân", "định lý", "chứng minh")


@dataclass
class AudioInfo:
    """Technical metadata of an audio file (WAV stdlib or ffprobe)."""

    source_path: str
    ext: str = ""
    size_bytes: int = 0
    duration_sec: float = 0.0
    sample_rate_hz: int = 0
    channels: int = 0
    codec: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def probe_audio_file(path: Path) -> AudioInfo:
    """Inspect audio file metadata via stdlib `wave` (WAV) or `ffprobe`."""
    p, ext = Path(path).resolve(), Path(path).suffix.lower()
    if not p.is_file():
        return AudioInfo(source_path=str(p), ext=ext)
    info = AudioInfo(source_path=str(p), ext=ext, size_bytes=p.stat().st_size)
    if ext == ".wav":
        with contextlib.suppress(Exception), wave.open(str(p), "rb") as wf:
            sr = wf.getframerate()
            info.sample_rate_hz, info.channels, info.codec = sr, wf.getnchannels(), f"pcm_s{wf.getsampwidth() * 8}le"
            info.duration_sec = round(wf.getnframes() / float(sr), 2) if sr > 0 else 0.0
            return info
    if ffprobe := find_cli_tool("ffprobe"):
        with contextlib.suppress(Exception):
            proc = subprocess.run([ffprobe, "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", str(p)], capture_output=True, text=True, timeout=30)
            if proc.returncode == 0 and proc.stdout.strip():
                data = json.loads(proc.stdout)
                if dur_raw := (data.get("format") or {}).get("duration"):
                    info.duration_sec = round(float(dur_raw), 2)
                if st := next((s for s in (data.get("streams") or []) if s.get("codec_type") == "audio"), None):
                    info.codec = str(st.get("codec_name") or "").lower()
                    info.sample_rate_hz = int(st["sample_rate"]) if str(st.get("sample_rate", "")).isdigit() else info.sample_rate_hz
                    info.channels = int(st["channels"]) if st.get("channels") else info.channels
    return info


def convert_audio_to_wav(source_path: Path, output_wav: Path, *, denoise: bool = False, restore_archival: bool = False) -> Path:
    """Convert audio into 16 kHz Mono PCM WAV optimized for ASR or archival restoration."""
    src, out = Path(source_path).resolve(), Path(output_wav).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    if not (ff := find_cli_tool("ffmpeg")):
        if src.suffix.lower() == ".wav":
            out.write_bytes(src.read_bytes())
            return out
        raise RuntimeError("Cần cài `ffmpeg` để chuyển đổi định dạng âm thanh ngoài WAV.")
    af = _ap.ARCHIVAL_RESTORE_FFMPEG_FILTER if restore_archival else ("highpass=f=80,lowpass=f=7600,loudnorm" if denoise else "loudnorm")
    proc = subprocess.run([ff, "-v", "error", "-y", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000", "-af", af, "-c:a", "pcm_s16le", str(out)], capture_output=True, text=True, timeout=300)
    if proc.returncode != 0 or not out.is_file():
        raise RuntimeError(f"FFmpeg chuyển đổi WAV thất bại: {proc.stderr[:300]}")
    return out


def _slice_audio_chunks(source_path: Path, duration_sec: float, max_chunk_sec: float, out_dir: Path) -> List[Tuple[float, Path]]:
    src = Path(source_path).resolve()
    if duration_sec <= max_chunk_sec or max_chunk_sec <= 0:
        return [(0.0, src)]
    dest_dir, ranges, t = Path(out_dir).resolve(), [], 0.0
    dest_dir.mkdir(parents=True, exist_ok=True)
    while t < duration_sec:
        en = min(duration_sec, t + max_chunk_sec)
        ranges.append((round(t, 2), round(en, 2)))
        t = en
    if len(ranges) <= 1:
        return [(0.0, src)]
    results: List[Tuple[float, Path]] = []
    if src.suffix.lower() == ".wav":
        with wave.open(str(src), "rb") as wf:
            params, sr, total_frames = wf.getparams(), wf.getframerate(), wf.getnframes()
            for idx, (st, en) in enumerate(ranges, 1):
                f_start, f_end = max(0, min(total_frames, int(round(st * sr)))), max(0, min(total_frames, int(round(en * sr))))
                if f_end > f_start:
                    wf.setpos(f_start)
                    out_p = dest_dir / f"chunk_{idx:03d}.wav"
                    with wave.open(str(out_p), "wb") as owf:
                        owf.setparams(params)
                        owf.writeframes(wf.readframes(f_end - f_start))
                    results.append((round(st, 3), out_p))
        return results or [(0.0, src)]
    if ff := find_cli_tool("ffmpeg"):
        for idx, (st, en) in enumerate(ranges, 1):
            out_p = dest_dir / f"chunk_{idx:03d}.wav"
            if subprocess.run([ff, "-v", "error", "-y", "-ss", f"{st:.3f}", "-t", f"{max(0.2, en - st):.3f}", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(out_p)], capture_output=True, text=True, timeout=120).returncode == 0 and out_p.is_file():
                results.append((round(st, 3), out_p))
    return results or [(0.0, src)]


@dataclass
class TranscriptionResult:
    """Full ASR transcription report with speaker labels, chapters, profile, and warnings."""

    source_path: str
    engine_used: str
    language: str = "vi"
    duration_sec: float = 0.0
    speakers_detected: List[str] = field(default_factory=list)
    segments: List[TranscriptSegment] = field(default_factory=list)
    chapters: List[Dict[str, Any]] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    genre_profile: str = "lecture"
    segment_metadata: List[Dict[str, Any]] = field(default_factory=list)
    slide_alignments: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {**asdict(self), "segments": [s.to_dict() for s in self.segments]}


def _parse_ts_to_sec(raw: str) -> float:
    parts = raw.strip().replace(",", ".").split(":")
    try:
        return round(int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2]), 3) if len(parts) == 3 else (round(int(parts[0]) * 60 + float(parts[1]), 3) if len(parts) == 2 else round(float(parts[0]), 3))
    except ValueError:
        return 0.0


def parse_srt_or_vtt(content: str) -> List[TranscriptSegment]:
    """Parse `.srt` or `.vtt` subtitle text into `TranscriptSegment` records."""
    segments, ts_rx = [], re.compile(r"([\d:.,]+)\s*-->\s*([\d:.,]+)")
    for blk in re.split(r"\r?\n\s*\r?\n", (content or "").strip()):
        lines = [ln.strip() for ln in blk.splitlines() if ln.strip()]
        if not lines or lines[0].upper().startswith("WEBVTT"):
            continue
        hit = next(((i, m) for i, ln in enumerate(lines) if (m := ts_rx.search(ln))), None)
        if hit is None or not (body := " ".join(lines[hit[0] + 1 :]).strip()):
            continue
        m_spk = re.match(r"^\[?([A-Za-zÀ-Ỹà-ỹĐđ0-9 _.-]{1,35})\]?:\s+(.+)$", body)
        speaker, body = (m_spk.group(1).strip(), m_spk.group(2).strip()) if m_spk else ("", body)
        segments.append(TranscriptSegment(start_sec=_parse_ts_to_sec(hit[1].group(1)), end_sec=_parse_ts_to_sec(hit[1].group(2)), text=body, speaker=speaker))
    return segments


def build_academic_initial_prompt(
    *, lexicon: Optional[PersonalLexicon] = None, domain_terms: Optional[Sequence[str]] = None,
    glossary_terms: Optional[Sequence[str]] = None, language: Optional[str] = "vi", code_switching: bool = False, max_chars: int = 420,
) -> str:
    """Build a Vietnamese or bilingual code-switching Whisper `initial_prompt` from lexicon & glossary."""
    terms, seen, lang_low = [], set(), (language or "auto").strip().lower()
    raw_terms: List[str] = [*(glossary_terms or ()), *(domain_terms or ())]
    with contextlib.suppress(Exception):
        raw_terms.extend((lexicon if lexicon is not None else PersonalLexicon()).rules.values())
    if lang_low.startswith("vi"):
        raw_terms.extend(_DEFAULT_VI_ACADEMIC_TERMS)
    for t in raw_terms:
        if (clean := str(t or "").strip()) and clean.lower() not in seen:
            seen.add(clean.lower())
            terms.append(clean)
    prefix = "Multilingual academic session (code-switching allowed). Thuật ngữ / Terms: " if (code_switching or lang_low in {"", "auto"}) else ("Bài giảng học thuật tiếng Việt. Thuật ngữ: " if lang_low.startswith("vi") else "Academic lecture terms: ")
    body = ", ".join(terms)
    return f"{prefix}{body}"[:max_chars].rstrip(", ") if body else prefix.rstrip(": ")


def diarize_segments(
    segments: Sequence[TranscriptSegment], *, num_speakers: Optional[int] = None, turn_pause_sec: float = 2.2,
    speaker_map: Optional[Dict[str, str]] = None, lecture_mode: bool = True, role_labels: Optional[Sequence[str]] = None,
) -> List[TranscriptSegment]:
    """Assign speaker labels cleanly (single-lock lecture mode or multi-speaker/role-aware turns)."""
    if not segments:
        return []
    out, labels = [TranscriptSegment(**s.to_dict()) for s in segments], tuple(str(x).strip() for x in (role_labels or ()) if str(x).strip())
    if not any(bool(s.speaker.strip()) for s in out):
        if lecture_mode:
            for seg in out:
                seg.speaker = "SPEAKER_01"
        else:
            max_spk, cur_idx, out[0].speaker = max(1, int(num_speakers or (max(2, len(labels)) if labels else 2))), 0, "SPEAKER_01"
            for i in range(1, len(out)):
                if max_spk > 1 and ((out[i].start_sec - out[i - 1].end_sec) >= turn_pause_sec or out[i - 1].text.rstrip().endswith("?")):
                    cur_idx = (cur_idx + 1) % max_spk
                out[i].speaker = f"SPEAKER_{cur_idx + 1:02d}"
    for seg in out:
        if speaker_map and seg.speaker in speaker_map:
            seg.speaker = speaker_map[seg.speaker]
        elif m := re.match(r"^SPEAKER_0*(\d+)$", seg.speaker, re.I):
            idx = int(m.group(1))
            seg.speaker = labels[(idx - 1) % len(labels)] if labels else f"Diễn giả {idx}"
    return out


def save_transcript_segments_to_db(
    db: Any, file_id: str, segments: Sequence[TranscriptSegment], *, replace: bool = True, genre_profile: str = "lecture",
    speaker_roles: Optional[Mapping[int, str]] = None, low_confidence_threshold: float = 0.65, needs_review_indices: Optional[Sequence[int]] = None,
) -> Dict[str, Any]:
    """Persist `[HH:MM:SS]` multilingual/genre transcript segments into SQLite `media_segments` (L2 store)."""
    review_set, payload = set(needs_review_indices or ()), []
    for idx, seg in enumerate(segments):
        hms, spk_prefix, conf_01 = f"[{_ap.format_hms_plain(seg.start_sec)}]", (f"{seg.speaker}: " if seg.speaker else ""), _ap.normalize_confidence_01(seg.confidence)
        needs_rev = 1 if (idx in review_set or "[không rõ " in seg.text or conf_01 < low_confidence_threshold) else 0
        role = (speaker_roles or {}).get(idx) or seg.speaker or ""
        payload.append({"segment_idx": idx, "start_sec": float(seg.start_sec), "end_sec": max(float(seg.start_sec), float(seg.end_sec)), "transcript": f"{hms} {spk_prefix}{seg.text.strip()}".strip(), "visual_summary": "", "detected_language": seg.language or "", "genre_profile": genre_profile or "lecture", "speaker_role": role, "confidence": conf_01, "needs_review": needs_rev, "anatomy": {"speaker": seg.speaker, "speaker_role": role, "confidence": seg.confidence, "language": seg.language, "genre_profile": genre_profile or "lecture", "needs_review": needs_rev, "timestamp_hms": hms, "slide_asset_id": seg.slide_asset_id}, "keyframe_relpath": ""})
    return dict(db.upsert_media_segments(file_id, payload, replace=replace))


def segment_transcript_chapters(segments: Sequence[TranscriptSegment], *, chapter_interval_sec: float = 600.0) -> List[Dict[str, Any]]:
    """Split long transcripts into logical chapters using multilingual cue phrases or time intervals."""
    if not segments:
        return []
    chapters: List[Dict[str, Any]] = []
    cur_indices: List[int] = []
    cur_start, cur_title = segments[0].start_sec, f"Phần 1 ({format_timestamp(segments[0].start_sec)})"
    for idx, seg in enumerate(segments):
        cue = bool(_CHAPTER_CUE_RE.match(seg.text.strip()))
        if idx > 0 and (cue or ((seg.start_sec - cur_start) >= chapter_interval_sec and len(cur_indices) >= 3)):
            chapters.append({"title": cur_title, "start_sec": cur_start, "end_sec": segments[idx - 1].end_sec, "segment_indices": list(cur_indices)})
            cur_start = seg.start_sec
            cur_title = f"{seg.text.strip()[:70].rstrip('.,;:')} ({format_timestamp(cur_start)})" if cue else f"Phần {len(chapters) + 1} ({format_timestamp(cur_start)})"
            cur_indices = [idx]
        else:
            cur_indices.append(idx)
    if cur_indices:
        chapters.append({"title": cur_title, "start_sec": cur_start, "end_sec": segments[-1].end_sec, "segment_indices": list(cur_indices)})
    return chapters


def segments_to_canonical_document(
    segments: Sequence[TranscriptSegment], *, title: str = "Biên bản Gỡ băng Ghi âm", source_path: str = "",
    language: str = "vi", engine_used: str = "asr", duration_sec: float = 0.0, remove_fillers: bool = False,
    merge_consecutive_speaker: bool = True, genre_profile: str = "lecture", low_confidence_threshold: float = 0.65,
) -> CanonicalDocument:
    """Convert transcript segments into a normalized `CanonicalDocument`."""
    chapters, speakers = segment_transcript_chapters(segments), sorted({s.speaker for s in segments if s.speaker})
    meta_summary = f"Thời lượng: {format_timestamp(duration_sec)} · Thể loại: {genre_profile} · Số phân đoạn: {len(segments)} · Diễn giả: {', '.join(speakers) if speakers else 'Chưa phân tách'} · Động cơ: {engine_used}"
    blocks: List[DocBlock] = [DocBlock(block_type=BlockType.CALLOUT, callout_kind="note", text=meta_summary)]
    for ch in chapters:
        blocks.append(DocBlock(block_type=BlockType.HEADING_2, text=ch["title"]))
        ch_segs = [segments[i] for i in ch["segment_indices"]]
        grouped = _ap.merge_prose_segments(ch_segs, max_gap_sec=4.0, max_chars=420) if merge_consecutive_speaker else list(ch_segs)
        for seg in grouped:
            low_conf = "[không rõ " in seg.text or (engine_used != "metadata_only" and _ap.normalize_confidence_01(seg.confidence) < low_confidence_threshold)
            blocks.append(DocBlock(block_type=BlockType.TRANSCRIPT_TURN, text=seg.text, language=seg.language, speaker=seg.speaker or "Diễn giả", timestamp_start=seg.start_sec, timestamp_end=seg.end_sec, confidence_avg=seg.confidence, needs_review=low_conf, review_reason="low_asr_confidence" if low_conf else ""))
    doc = CanonicalDocument(
        metadata=DocumentMetadata(title=title, subtitle="Biên bản gỡ băng & chuẩn hóa học thuật KAS Digitizer Studio", language=language, source_path=source_path, source_type="audio_transcript", pipeline_used=f"asr:{engine_used}", extra={"duration_sec": duration_sec, "speakers": speakers, "chapter_count": len(chapters), "genre_profile": genre_profile}),
        blocks=blocks, transcript_segments=list(segments),
    )
    doc, _ = normalize_document(doc, mode="asr", remove_asr_fillers=remove_fillers)
    return doc


def _extract_segment_confidence(seg_obj: Any) -> float:
    if (raw_conf := getattr(seg_obj, "confidence", None)) is not None:
        val = float(raw_conf)
        return round(max(0.0, min(100.0, val * 100.0 if val <= 1.0 else val)), 2)
    if (avg_lp := getattr(seg_obj, "avg_logprob", None)) is not None:
        return round(max(0.0, min(1.0, math.exp(float(avg_lp)))) * 100.0, 2)
    return 90.0


def _transcribe_faster_whisper(
    audio_path: Path, *, language: Optional[str], model_size: str, initial_prompt: Optional[str] = None,
    domain_terms: Optional[Sequence[str]] = None, glossary_terms: Optional[Sequence[str]] = None,
    vad_min_silence_ms: int = 500, condition_on_previous_text: bool = True, no_speech_threshold: Optional[float] = None,
    per_segment_lang_detect: bool = False, code_switching: bool = False,
) -> Tuple[List[TranscriptSegment], str, float]:
    from faster_whisper import WhisperModel  # type: ignore

    eff_lang = None if (language or "").strip().lower() in {"", "auto"} else str(language).strip()
    prompt = initial_prompt if initial_prompt is not None else build_academic_initial_prompt(domain_terms=domain_terms, glossary_terms=glossary_terms, language=language, code_switching=code_switching)
    kwargs: Dict[str, Any] = {"language": eff_lang, "vad_filter": True, "vad_parameters": {"min_silence_duration_ms": int(vad_min_silence_ms)}, "initial_prompt": prompt or None}
    if not condition_on_previous_text:
        kwargs["condition_on_previous_text"] = False
    if no_speech_threshold is not None:
        kwargs["no_speech_threshold"] = float(no_speech_threshold)
    raw_segs, info = WhisperModel(model_size, device="auto", compute_type="int8").transcribe(str(audio_path), **kwargs)
    det_lang = str(getattr(info, "language", "") or eff_lang or "vi")
    segs = [TranscriptSegment(start_sec=round(float(getattr(s, "start", 0.0)), 2), end_sec=round(float(getattr(s, "end", 0.0)), 2), text=txt, confidence=_extract_segment_confidence(s), language=str(getattr(s, "language", "") or "").strip() or (_ap.detect_segment_language(txt, det_lang) if per_segment_lang_detect else det_lang)) for s in raw_segs if (txt := str(getattr(s, "text", "") or "").strip())]
    return segs, det_lang, round(float(getattr(info, "duration", 0.0) or 0.0), 2)


def _transcribe_openai_api(audio_path: Path, *, language: Optional[str]) -> Tuple[List[TranscriptSegment], str, float]:
    if not (api_key := os.environ.get("OPENAI_API_KEY") or ""):
        raise RuntimeError("Chưa cấu hình OPENAI_API_KEY để gọi OpenAI Whisper API.")
    base, model = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/"), os.environ.get("KAS_OPENAI_ASR_MODEL", "whisper-1")
    eff_lang, boundary = (None if (language or "").strip().lower() in {"", "auto"} else language), f"----KASBoundary{uuid.uuid4().hex}"
    fields = [("model", model), ("response_format", "verbose_json")] + ([("language", eff_lang)] if eff_lang else [])
    parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields]
    parts.extend([f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{audio_path.name}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode() + audio_path.read_bytes() + b"\r\n", f"--{boundary}--\r\n".encode()])
    req = urllib.request.Request(f"{base}/audio/transcriptions", data=b"".join(parts), headers={"Authorization": f"Bearer {api_key}", "Content-Type": f"multipart/form-data; boundary={boundary}"}, method="POST")
    with urllib.request.urlopen(req, timeout=180) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    det_lang = str(data.get("language") or eff_lang or "vi")
    segs = [TranscriptSegment(start_sec=round(float(it.get("start") or 0.0), 2), end_sec=round(float(it.get("end") or 0.0), 2), text=txt, confidence=92.0, language=det_lang) for it in (data.get("segments") or []) if (txt := str(it.get("text") or "").strip())]
    if not segs and data.get("text"):
        segs.append(TranscriptSegment(start_sec=0.0, end_sec=float(data.get("duration") or 0.0), text=str(data["text"]).strip(), language=det_lang))
    return segs, det_lang, round(float(data.get("duration") or 0.0), 2)


def _is_audio_cloud_egress_allowed(allow_cloud_egress: bool) -> bool:
    return allow_cloud_egress or any(os.environ.get(k, "").strip().lower() in ("1", "true", "yes", "on") for k in ("KAS_ALLOW_AUDIO_CLOUD_EGRESS", "KAS_ALLOW_CLOUD_EGRESS"))


def build_whisper_cli_command(binary_path: str, audio_path: Path, out_dir: Path, *, language: Optional[str] = None, model_path: Optional[str] = None) -> Tuple[List[str], Optional[str]]:
    """Build CLI args for either `whisper-cli` (whisper.cpp) or `whisper` (openai-whisper)."""
    bin_name, eff_lang = Path(binary_path).name.lower(), (None if (language or "").strip().lower() in {"", "auto"} else language)
    if bin_name in {"whisper-cli", "whisper-cli.exe", "whisper-cpp", "whisper-cpp.exe"} or "whisper-cli" in bin_name:
        resolved_model = (model_path or os.environ.get("KAS_WHISPER_CPP_MODEL") or "").strip()
        if not resolved_model or not Path(resolved_model).is_file():
            return [], "Phát hiện `whisper-cli` (whisper.cpp) nhưng chưa chỉ định tệp mô hình GGML/GGUF (`KAS_WHISPER_CPP_MODEL`)."
        cmd = [binary_path, "-m", resolved_model, "-f", str(audio_path), "-osrt", "-of", str(out_dir / "transcript")]
        return (cmd + ["-l", eff_lang]) if eff_lang else cmd, None
    cmd = [binary_path, str(audio_path), "--output_format", "srt", "--output_dir", str(out_dir)]
    return (cmd + ["--language", eff_lang]) if eff_lang else cmd, None


def _try_pyannote_diarization(audio_path: Path, segments: List[TranscriptSegment], *, num_speakers: Optional[int] = None) -> Tuple[List[TranscriptSegment], bool]:
    token = (os.environ.get("KAS_PYANNOTE_TOKEN") or os.environ.get("HF_TOKEN") or "").strip()
    if not segments or not token or not has_python_module("pyannote.audio"):
        return segments, False
    try:
        from pyannote.audio import Pipeline  # type: ignore

        pipeline = Pipeline.from_pretrained("pyannote/speaker-diarization-3.1", use_auth_token=token)
        diar = pipeline(str(audio_path), **({"num_speakers": int(num_speakers)} if num_speakers and num_speakers > 0 else {}))
        turns = [(float(turn.start), float(turn.end), str(spk)) for turn, _, spk in diar.itertracks(yield_label=True)]
        if not turns:
            return segments, False
        updated = [TranscriptSegment(**s.to_dict()) for s in segments]
        for seg in updated:
            best_spk = max(((max(0.0, min(seg.end_sec, te) - max(seg.start_sec, ts)), spk) for ts, te, spk in turns), default=(0.0, ""))
            if best_spk[0] > 0.0 and best_spk[1]:
                seg.speaker = best_spk[1]
        return updated, True
    except Exception:
        return segments, False


def is_sensevoice_available() -> bool:
    """Lazily check whether optional `funasr` (SenseVoice) is installed without importing it."""
    try:
        return importlib.util.find_spec("funasr") is not None
    except Exception:
        return False


def _parse_sensevoice_output(raw_items: Any, *, det_lang: str, duration_sec: float) -> Tuple[List[TranscriptSegment], str]:
    segs: List[TranscriptSegment] = []
    for item in raw_items if isinstance(raw_items, list) else [raw_items]:
        if not isinstance(item, Mapping):
            continue
        raw_subs = item.get("segments")
        subs: List[Any] = raw_subs if isinstance(raw_subs, list) else [item]
        for sub in (x for x in subs if isinstance(x, Mapping)):
            raw_txt = str(sub.get("text") or "")
            tag_lang = next((t.strip().lower() for t in _SENSEVOICE_TAG_RE.findall(raw_txt) if t.strip().lower() in _SENSEVOICE_LANG_TAGS), "")
            det_lang = det_lang or tag_lang
            if clean := _SENSEVOICE_TAG_RE.sub("", raw_txt).strip():
                st = round(float(sub.get("start_sec", sub.get("start", 0.0)) or 0.0), 2)
                en = round(float(sub.get("end_sec", sub.get("end", duration_sec or (st + 3.0))) or 0.0), 2)
                segs.append(TranscriptSegment(start_sec=st, end_sec=max(st, en), text=clean, confidence=92.0, language=tag_lang or det_lang or "zh"))
    return segs, (det_lang or "zh")


def _transcribe_sensevoice(audio_path: Path, *, language: Optional[str], model_id: str, duration_sec: float = 0.0) -> Tuple[List[TranscriptSegment], str, float]:
    from funasr import AutoModel  # type: ignore[import-not-found]

    eff_lang = (language or "auto").strip().lower() or "auto"
    raw_items = AutoModel(model=model_id).generate(input=str(audio_path), language=eff_lang, use_itn=True) or []
    segs, det_lang = _parse_sensevoice_output(raw_items, det_lang="" if eff_lang == "auto" else eff_lang, duration_sec=duration_sec)
    return segs, det_lang, max(duration_sec, max((s.end_sec for s in segs), default=0.0))


def _select_asr_engine(engine: str, cloud_allowed: bool, vision_client: Optional[VisionLLMClient], *, language: Optional[str] = None) -> str:
    chosen = "sensevoice" if engine.lower().strip() == "funasr" else engine.lower().strip()
    if chosen != "auto":
        return chosen
    if _ap.suggest_asr_engine_hint(language or "auto", engine).get("engine") == "sensevoice" and is_sensevoice_available():
        return "sensevoice"
    if has_python_module("faster_whisper"):
        return "faster_whisper"
    if is_sensevoice_available():
        return "sensevoice"
    if find_cli_tool("whisper-cli") or find_cli_tool("whisper"):
        return "whisper_cli"
    if cloud_allowed and os.environ.get("OPENAI_API_KEY"):
        return "openai_api"
    if cloud_allowed and ((vision_client and vision_client.is_configured()) or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")):
        return "gemini_audio"
    return "metadata_only"


def _run_whisper_cli_engine(work_audio: Path, *, language: Optional[str], whisper_model_path: Optional[str], warnings: List[str]) -> List[TranscriptSegment]:
    wbin, out_tmp = find_cli_tool("whisper-cli") or find_cli_tool("whisper") or "whisper", Path(tempfile.mkdtemp(prefix="kas_wcli_"))
    try:
        cmd, cmd_warn = build_whisper_cli_command(wbin, work_audio, out_tmp, language=language, model_path=whisper_model_path)
        if cmd_warn:
            warnings.append(cmd_warn)
            return []
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        if srts := sorted(out_tmp.glob("*.srt")):
            return parse_srt_or_vtt(srts[0].read_text(encoding="utf-8", errors="replace"))
        if proc.returncode != 0:
            warnings.append(f"whisper_cli thoát với mã {proc.returncode}.")
        return []
    finally:
        shutil.rmtree(out_tmp, ignore_errors=True)


def _run_gemini_chunks(chunk_files: List[Tuple[float, Path]], dur: float, vision_client: Optional[VisionLLMClient]) -> List[TranscriptSegment]:
    segs, vc = [], (vision_client or VisionLLMClient())
    for offset_s, cf in chunk_files:
        res_g = vc.transcribe_audio_gemini(cf, prompt=PROMPT_TRANSCRIBE_AUDIO)
        if not (res_g.get("ok") and res_g.get("text")):
            continue
        raw_g = str(res_g["text"])
        m_json = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw_g, re.S)
        try:
            parsed_g = json.loads(m_json.group(1) if m_json else raw_g)
            g_segs = [TranscriptSegment(start_sec=float(it.get("start_sec") or 0.0), end_sec=float(it.get("end_sec") or 0.0), text=txt_g, speaker=str(it.get("speaker") or "")) for it in (parsed_g.get("segments") or []) if (txt_g := str(it.get("text") or "").strip())]
        except Exception:
            g_segs = [TranscriptSegment(start_sec=0.0, end_sec=dur, text=raw_g.strip())]
        for sg in g_segs:
            sg.start_sec, sg.end_sec = round(sg.start_sec + offset_s, 2), round(sg.end_sec + offset_s, 2)
            segs.append(sg)
    return segs


def _run_openai_chunks(chunks: List[Tuple[float, Path]], dur: float, language: Optional[str], det_lang: str) -> Tuple[List[TranscriptSegment], str, float, str]:
    api_segs: List[TranscriptSegment] = []
    for offset_s, cf in chunks:
        c_segs, c_lang, c_dur = _transcribe_openai_api(cf, language=language)
        det_lang = c_lang or det_lang
        for sg in c_segs:
            sg.start_sec, sg.end_sec = round(sg.start_sec + offset_s, 2), round(sg.end_sec + offset_s, 2)
            api_segs.append(sg)
        dur = max(dur, offset_s + c_dur)
    return api_segs, det_lang, dur, (f"openai_whisper_api({len(chunks)}ch)" if len(chunks) > 1 else "openai_whisper_api")


def _execute_asr_backend(
    chosen: str, work_audio: Path, orig_path: Path, dur: float, *, language: Optional[str], model_size: str,
    max_chunk_sec: float, max_api_bytes: int, whisper_model_path: Optional[str], vision_client: Optional[VisionLLMClient],
    domain_terms: Optional[Sequence[str]], warnings: List[str], tmp_dir_box: List[Optional[Path]],
    glossary_terms: Optional[Sequence[str]] = None, vad_min_silence_ms: int = 500, condition_on_previous_text: bool = True,
    no_speech_threshold: Optional[float] = None, per_segment_lang_detect: bool = False, code_switching: bool = False,
) -> Tuple[List[TranscriptSegment], str, float, str]:
    def _api_chunks() -> List[Tuple[float, Path]]:
        if not ((dur > max_chunk_sec > 0) or ((work_audio.stat().st_size if work_audio.is_file() else 0) > max_api_bytes > 0)):
            return [(0.0, work_audio)]
        if tmp_dir_box[0] is None:
            tmp_dir_box[0] = Path(tempfile.mkdtemp(prefix="kas_asr_"))
        assert tmp_dir_box[0] is not None
        return _slice_audio_chunks(work_audio, dur, max_chunk_sec, tmp_dir_box[0] / "chunks")

    det_lang = language or "vi"
    if chosen == "sensevoice":
        if is_sensevoice_available():
            sv_model = model_size if ("/" in model_size or "sensevoice" in model_size.lower()) else _ap.OPTIONAL_SENSEVOICE_MODEL
            segs, det_lang, sv_dur = _transcribe_sensevoice(work_audio, language=language, model_id=sv_model, duration_sec=dur)
            return segs, det_lang, (dur or sv_dur), f"sensevoice({sv_model})"
        warnings.append("Động cơ tùy chọn `sensevoice` (`funasr`) chưa được cài đặt; chuyển sang phương án dự phòng khả dụng.")
        chosen = "faster_whisper" if has_python_module("faster_whisper") else "metadata_only"
    if chosen == "faster_whisper" and has_python_module("faster_whisper"):
        segs, det_lang, w_dur = _transcribe_faster_whisper(work_audio, language=language, model_size=model_size, domain_terms=domain_terms, glossary_terms=glossary_terms, vad_min_silence_ms=vad_min_silence_ms, condition_on_previous_text=condition_on_previous_text, no_speech_threshold=no_speech_threshold, per_segment_lang_detect=per_segment_lang_detect, code_switching=code_switching)
        return segs, det_lang, (dur or w_dur), f"faster-whisper({model_size})"
    if chosen == "whisper_cli" and (find_cli_tool("whisper-cli") or find_cli_tool("whisper")):
        return _run_whisper_cli_engine(work_audio, language=language, whisper_model_path=whisper_model_path, warnings=warnings), det_lang, dur, "whisper_cli"
    if chosen == "openai_api":
        return _run_openai_chunks(_api_chunks(), dur, language, det_lang)
    if chosen == "gemini_audio":
        chunks = _api_chunks()
        return _run_gemini_chunks(chunks, dur, vision_client), det_lang, dur, (f"gemini_audio({len(chunks)}ch)" if len(chunks) > 1 else "gemini_audio")
    warnings.append("Chưa cài động cơ gỡ băng cục bộ (`faster-whisper`, `whisper-cli`) và đang tắt cloud egress mặc định (ADR-004). Đã ghi nhận thông tin kỹ thuật tệp âm thanh.")
    fallback = [TranscriptSegment(start_sec=0.0, end_sec=dur, text=f"[Tệp âm thanh {orig_path.name} — thời lượng {format_timestamp(dur)}, cần động cơ ASR để gỡ băng]", confidence=0.0)] if dur > 0.0 else []
    return fallback, det_lang, dur, "metadata_only"


def _run_raw_transcription(
    p: Path, *, engine: str, language: Optional[str], model_size: str, denoise: bool, restore_archival: bool,
    max_chunk_sec: float, max_api_bytes: int, allow_cloud_egress: bool, vision_client: Optional[VisionLLMClient],
    whisper_model_path: Optional[str], domain_terms: Optional[Sequence[str]], glossary_terms: Optional[Sequence[str]],
    vad_min_silence_ms: int, condition_on_previous_text: bool, no_speech_threshold: Optional[float],
    per_segment_lang_detect: bool, code_switching: bool, warnings: List[str],
) -> Tuple[List[TranscriptSegment], str, float, str, Optional[AudioInfo]]:
    if p.suffix.lower() in {".srt", ".vtt"}:
        segs = parse_srt_or_vtt(p.read_text(encoding="utf-8", errors="replace"))
        return segs, (language or "vi"), max((s.end_sec for s in segs), default=0.0), f"subtitle_{p.suffix.lstrip('.').lower()}", None
    audio_info = probe_audio_file(p)
    chosen = _select_asr_engine(engine, _is_audio_cloud_egress_allowed(allow_cloud_egress), vision_client, language=language)
    tmp_dir_box: List[Optional[Path]] = [None]
    work_audio = p
    if (restore_archival or denoise) and find_cli_tool("ffmpeg"):
        td_dn = Path(tempfile.mkdtemp(prefix="kas_asr_"))
        tmp_dir_box[0] = td_dn
        work_audio = convert_audio_to_wav(p, td_dn / "speech_16k.wav", denoise=denoise, restore_archival=restore_archival)
    try:
        segs, det_lang, dur, eng_label = _execute_asr_backend(chosen, work_audio, p, audio_info.duration_sec, language=language, model_size=model_size, max_chunk_sec=max_chunk_sec, max_api_bytes=max_api_bytes, whisper_model_path=whisper_model_path, vision_client=vision_client, domain_terms=domain_terms, glossary_terms=glossary_terms, warnings=warnings, tmp_dir_box=tmp_dir_box, vad_min_silence_ms=vad_min_silence_ms, condition_on_previous_text=condition_on_previous_text, no_speech_threshold=no_speech_threshold, per_segment_lang_detect=per_segment_lang_detect, code_switching=code_switching)
    finally:
        if tmp_dir_box[0] is not None:
            shutil.rmtree(tmp_dir_box[0], ignore_errors=True)
    return segs, det_lang, dur, eng_label, audio_info


def _attach_slides_and_subtitles(
    doc: CanonicalDocument, tr: TranscriptionResult, *, slides_path: Optional[Path], dual_subtitles: bool, translate_to: str, language: str, engine: str
) -> None:
    doc.metadata.extra["asr_routing_hint"] = _ap.suggest_asr_engine_hint(language, engine)
    if slides_path is not None:
        sp = Path(slides_path).resolve()
        doc.metadata.extra["slides_path"] = str(sp)
        if sp.is_file():
            tr.slide_alignments, aligned_md = align_transcript_with_slides_file(tr.segments, sp)
            doc.metadata.extra.update({"slide_alignments": tr.slide_alignments, "slide_aligned_markdown": aligned_md})
        else:
            tr.warnings.append(f"Không tìm thấy tệp slide để căn chỉnh: {sp}")
    if dual_subtitles or translate_to:
        cue_rows = [{**s.to_dict(), "speaker_label": s.speaker, "translated_text": str(getattr(s, "translated_text", "") or "")} for s in tr.segments]
        doc.metadata.extra.update({"dual_subtitles": bool(dual_subtitles), "translate_to": translate_to, "subtitles_srt": build_dual_subtitles_srt(cue_rows), "subtitles_vtt": build_dual_subtitles_vtt(cue_rows)})


def _apply_optional_diarization(
    p: Path, segs: List[TranscriptSegment], eng_label: str, *, use_pyannote: bool, num_speakers: Optional[int], speaker_map: Optional[Dict[str, str]], lecture_mode: bool, role_labels: Optional[Sequence[str]] = None
) -> Tuple[List[TranscriptSegment], str]:
    if not segs:
        return segs, eng_label
    if use_pyannote:
        segs, used = _try_pyannote_diarization(p, segs, num_speakers=num_speakers)
        eng_label = f"{eng_label}+pyannote" if used else eng_label
    return diarize_segments(segs, num_speakers=num_speakers, speaker_map=speaker_map, lecture_mode=lecture_mode, role_labels=role_labels), eng_label


def transcribe_audio_with_profile(
    source_path: Path, profile: AudioGenreProfile, *, engine: str = "auto", title: str = "",
    model_size: str = RECOMMENDED_WHISPER_MODEL, slides_path: Optional[Path] = None, glossary_terms: Optional[Sequence[str]] = None,
    num_speakers: Optional[int] = None, speaker_map: Optional[Dict[str, str]] = None, allow_cloud_egress: bool = False,
    vision_client: Optional[VisionLLMClient] = None, whisper_model_path: Optional[str] = None,
    max_chunk_sec: float = 600.0, max_api_bytes: int = 18 * 1024 * 1024, dual_subtitles: Optional[bool] = None, translate_to: Optional[str] = None,
) -> Tuple[CanonicalDocument, TranscriptionResult]:
    """Transcribe audio/subtitles using one of the 6 `AudioGenreProfile` academic configurations."""
    p, lecture_mode = Path(source_path).resolve(), (profile.diarize_mode == "single_lock")
    warnings: List[str] = []
    eff_spk = num_speakers or (1 if lecture_mode else (len(profile.role_labels) or 2))
    segs, det_lang, dur, eng_label, audio_info = _run_raw_transcription(p, engine=engine, language=profile.language, model_size=model_size, denoise=False, restore_archival=profile.restore_archival_audio, max_chunk_sec=max_chunk_sec, max_api_bytes=max_api_bytes, allow_cloud_egress=allow_cloud_egress, vision_client=vision_client, whisper_model_path=whisper_model_path, domain_terms=glossary_terms, glossary_terms=glossary_terms, vad_min_silence_ms=profile.vad_min_silence_ms, condition_on_previous_text=not profile.restore_archival_audio, no_speech_threshold=0.65 if profile.restore_archival_audio else None, per_segment_lang_detect=profile.per_segment_lang_detect, code_switching=profile.code_switching, warnings=warnings)
    segs, eng_label = _apply_optional_diarization(p, segs, eng_label, use_pyannote=(audio_info is not None and profile.diarize_mode == "neural_or_heuristic"), num_speakers=eff_spk, speaker_map=speaker_map, lecture_mode=lecture_mode, role_labels=profile.role_labels)
    segs, seg_meta, pii_count = _ap.apply_profile_postprocess(segs, profile, det_lang=det_lang, is_metadata_only=(eng_label == "metadata_only"))
    resolved_lang = det_lang if det_lang and det_lang != "auto" else (segs[0].language if segs and segs[0].language else "vi")
    eff_dual, eff_tr = (profile.dual_subtitles if dual_subtitles is None else bool(dual_subtitles)), (profile.translate_to if translate_to is None else str(translate_to or ""))
    tr = TranscriptionResult(str(p), eng_label, resolved_lang, dur, sorted({s.speaker for s in segs if s.speaker}), segs, segment_transcript_chapters(segs), warnings, genre_profile=profile.genre, segment_metadata=seg_meta)
    doc = segments_to_canonical_document(segs, title=title or p.stem, source_path=str(p), language=resolved_lang, engine_used=eng_label, duration_sec=dur, remove_fillers=False, merge_consecutive_speaker=(not profile.verbatim) and (not profile.chunk_prose_paragraphs), genre_profile=profile.genre, low_confidence_threshold=profile.low_confidence_threshold)
    doc.metadata.extra.update({"genre_profile": profile.genre, "audio_profile": asdict(profile), "dual_subtitles": eff_dual, "translate_to": eff_tr, "pii_redactions": pii_count, "needs_review_count": sum(1 for m in seg_meta if m["needs_review"])})
    if audio_info is not None:
        doc.metadata.extra["audio_info"] = audio_info.to_dict()
    _attach_slides_and_subtitles(doc, tr, slides_path=slides_path, dual_subtitles=eff_dual, translate_to=eff_tr, language=resolved_lang, engine=engine)
    return doc, tr


def transcribe_audio_file(
    source_path: Path, *, title: str = "", engine: str = "auto", language: Optional[str] = "vi", model_size: str = "small",
    diarize: bool = True, lecture_mode: bool = True, num_speakers: Optional[int] = None, speaker_map: Optional[Dict[str, str]] = None,
    denoise: bool = False, remove_fillers: bool = False, max_chunk_sec: float = 600.0, max_api_bytes: int = 18 * 1024 * 1024,
    vision_client: Optional[VisionLLMClient] = None, allow_cloud_egress: bool = False, whisper_model_path: Optional[str] = None,
    domain_terms: Optional[Sequence[str]] = None, slides_path: Optional[Path] = None, dual_subtitles: bool = False, translate_to: str = "",
) -> Tuple[CanonicalDocument, TranscriptionResult]:
    """End-to-end audio/subtitle transcription into `(CanonicalDocument, TranscriptionResult)`."""
    p = Path(source_path).resolve()
    warnings: List[str] = []
    segs, det_lang, dur, eng_label, audio_info = _run_raw_transcription(p, engine=engine, language=language, model_size=model_size, denoise=denoise, restore_archival=False, max_chunk_sec=max_chunk_sec, max_api_bytes=max_api_bytes, allow_cloud_egress=allow_cloud_egress, vision_client=vision_client, whisper_model_path=whisper_model_path, domain_terms=domain_terms, glossary_terms=None, vad_min_silence_ms=500, condition_on_previous_text=True, no_speech_threshold=None, per_segment_lang_detect=False, code_switching=False, warnings=warnings)
    if diarize:
        segs, eng_label = _apply_optional_diarization(p, segs, eng_label, use_pyannote=(audio_info is not None), num_speakers=num_speakers, speaker_map=speaker_map, lecture_mode=lecture_mode)
    tr = TranscriptionResult(str(p), eng_label, det_lang, dur, sorted({s.speaker for s in segs if s.speaker}), segs, segment_transcript_chapters(segs), warnings)
    doc = segments_to_canonical_document(segs, title=title or p.stem, source_path=str(p), language=det_lang, engine_used=eng_label, duration_sec=dur, remove_fillers=remove_fillers)
    if audio_info is not None:
        doc.metadata.extra["audio_info"] = audio_info.to_dict()
    _attach_slides_and_subtitles(doc, tr, slides_path=slides_path, dual_subtitles=dual_subtitles, translate_to=translate_to, language=det_lang, engine=engine)
    return doc, tr


__all__ = ["AUDIO_EXTENSIONS", "AudioInfo", "TranscriptionResult", "build_academic_initial_prompt", "build_whisper_cli_command", "convert_audio_to_wav", "diarize_segments", "is_sensevoice_available", "parse_srt_or_vtt", "probe_audio_file", "save_transcript_segments_to_db", "segment_transcript_chapters", "segments_to_canonical_document", "transcribe_audio_file", "transcribe_audio_with_profile"]
