"""Lecture Audio ASR, Lecture-Safe Diarization, VAD & SQLite `media_segments` Persistence (`transcriber.py`, L3)."""

from __future__ import annotations

import json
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
from typing import Any, Dict, List, Optional, Sequence, Tuple

from karius_academic_system.core.file_types import AUDIO_EXTS as AUDIO_EXTENSIONS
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

_CHAPTER_CUE_RE = re.compile(
    r"^(?:phần\s+(?:thứ\s+)?\d+|chương\s+\d+|mục\s+\d+|bài\s+\d+|kết\s+luận|tổng\s+kết|giới\s+thiệu|mở\s+đầu)\b",
    re.I,
)
_DEFAULT_VI_ACADEMIC_TERMS: Tuple[str, ...] = (
    "giải tích", "đại số tuyến tính", "xác suất thống kê", "vật lý lượng tử",
    "hóa học hữu cơ", "thuật toán", "phương trình vi phân", "định lý", "chứng minh",
)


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
    p = Path(path).resolve()
    ext = p.suffix.lower()
    if not p.is_file():
        return AudioInfo(source_path=str(p), ext=ext)
    info = AudioInfo(source_path=str(p), ext=ext, size_bytes=p.stat().st_size)
    if ext == ".wav":
        try:
            with wave.open(str(p), "rb") as wf:
                sr = wf.getframerate()
                info.sample_rate_hz, info.channels, info.codec = sr, wf.getnchannels(), f"pcm_s{wf.getsampwidth() * 8}le"
                if sr > 0:
                    info.duration_sec = round(wf.getnframes() / float(sr), 2)
                return info
        except Exception:
            pass
    if ffprobe := find_cli_tool("ffprobe"):
        try:
            proc = subprocess.run([ffprobe, "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", str(p)], capture_output=True, text=True, timeout=30)
            if proc.returncode == 0 and proc.stdout.strip():
                data = json.loads(proc.stdout)
                if dur_raw := (data.get("format") or {}).get("duration"):
                    info.duration_sec = round(float(dur_raw), 2)
                for st in data.get("streams") or []:
                    if st.get("codec_type") == "audio":
                        info.codec = str(st.get("codec_name") or "").lower()
                        if str(st.get("sample_rate", "")).isdigit():
                            info.sample_rate_hz = int(st["sample_rate"])
                        if st.get("channels"):
                            info.channels = int(st["channels"])
                        break
        except Exception:
            pass
    return info


def convert_audio_to_wav(source_path: Path, output_wav: Path, *, denoise: bool = False) -> Path:
    """Convert audio into 16 kHz Mono PCM WAV optimized for ASR."""
    src, out = Path(source_path).resolve(), Path(output_wav).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    ff = find_cli_tool("ffmpeg")
    if not ff:
        if src.suffix.lower() == ".wav":
            out.write_bytes(src.read_bytes())
            return out
        raise RuntimeError("Cần cài `ffmpeg` để chuyển đổi định dạng âm thanh ngoài WAV.")
    af = "highpass=f=80,lowpass=f=7600,loudnorm" if denoise else "loudnorm"
    proc = subprocess.run([ff, "-v", "error", "-y", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000", "-af", af, "-c:a", "pcm_s16le", str(out)], capture_output=True, text=True, timeout=300)
    if proc.returncode != 0 or not out.is_file():
        raise RuntimeError(f"FFmpeg chuyển đổi WAV thất bại: {proc.stderr[:300]}")
    return out


def _slice_audio_chunks(source_path: Path, duration_sec: float, max_chunk_sec: float, out_dir: Path) -> List[Tuple[float, Path]]:
    src = Path(source_path).resolve()
    if duration_sec <= max_chunk_sec or max_chunk_sec <= 0:
        return [(0.0, src)]
    dest_dir = Path(out_dir).resolve()
    dest_dir.mkdir(parents=True, exist_ok=True)
    ranges: List[Tuple[float, float]] = []
    t = 0.0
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
                if f_end <= f_start:
                    continue
                wf.setpos(f_start)
                out_p = dest_dir / f"chunk_{idx:03d}.wav"
                with wave.open(str(out_p), "wb") as owf:
                    owf.setparams(params)
                    owf.writeframes(wf.readframes(f_end - f_start))
                results.append((round(st, 3), out_p))
        return results or [(0.0, src)]

    ff = find_cli_tool("ffmpeg")
    if not ff:
        return [(0.0, src)]
    for idx, (st, en) in enumerate(ranges, 1):
        out_p = dest_dir / f"chunk_{idx:03d}.wav"
        proc = subprocess.run([ff, "-v", "error", "-y", "-ss", f"{st:.3f}", "-t", f"{max(0.2, en - st):.3f}", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(out_p)], capture_output=True, text=True, timeout=120)
        if proc.returncode == 0 and out_p.is_file():
            results.append((round(st, 3), out_p))
    return results or [(0.0, src)]


@dataclass
class TranscriptionResult:
    """Full ASR transcription report with speaker labels, chapters, and warnings."""

    source_path: str
    engine_used: str
    language: str = "vi"
    duration_sec: float = 0.0
    speakers_detected: List[str] = field(default_factory=list)
    segments: List[TranscriptSegment] = field(default_factory=list)
    chapters: List[Dict[str, Any]] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {**asdict(self), "segments": [s.to_dict() for s in self.segments]}


def _parse_ts_to_sec(raw: str) -> float:
    parts = raw.strip().replace(",", ".").split(":")
    try:
        if len(parts) == 3:
            return round(int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2]), 3)
        if len(parts) == 2:
            return round(int(parts[0]) * 60 + float(parts[1]), 3)
        return round(float(parts[0]), 3)
    except ValueError:
        return 0.0


def parse_srt_or_vtt(content: str) -> List[TranscriptSegment]:
    """Parse `.srt` or `.vtt` subtitle text into `TranscriptSegment` records."""
    blocks = re.split(r"\r?\n\s*\r?\n", (content or "").strip())
    segments: List[TranscriptSegment] = []
    ts_rx = re.compile(r"([\d:.,]+)\s*-->\s*([\d:.,]+)")
    for blk in blocks:
        lines = [ln.strip() for ln in blk.splitlines() if ln.strip()]
        if not lines or lines[0].upper().startswith("WEBVTT"):
            continue
        hit = next(((i, m) for i, ln in enumerate(lines) if (m := ts_rx.search(ln))), None)
        if hit is None:
            continue
        ts_idx, m_ts = hit
        body = " ".join(lines[ts_idx + 1 :]).strip()
        if not body:
            continue
        speaker = ""
        if m_spk := re.match(r"^\[?([A-Za-zÀ-Ỹà-ỹĐđ0-9 _.-]{1,35})\]?:\s+(.+)$", body):
            speaker, body = m_spk.group(1).strip(), m_spk.group(2).strip()
        segments.append(TranscriptSegment(start_sec=_parse_ts_to_sec(m_ts.group(1)), end_sec=_parse_ts_to_sec(m_ts.group(2)), text=body, speaker=speaker))
    return segments


def build_academic_initial_prompt(
    *,
    lexicon: Optional[PersonalLexicon] = None,
    domain_terms: Optional[Sequence[str]] = None,
    language: Optional[str] = "vi",
    max_chars: int = 420,
) -> str:
    """Build a Vietnamese/academic Whisper `initial_prompt` seeded from `PersonalLexicon` & domain terms."""
    terms: List[str] = []
    seen: set[str] = set()

    def _add(term: str) -> None:
        clean = str(term or "").strip()
        if clean and clean.lower() not in seen:
            seen.add(clean.lower())
            terms.append(clean)

    for dt in (domain_terms or ()):
        _add(dt)
    try:
        lex = lexicon if lexicon is not None else PersonalLexicon()
        for right_val in lex.rules.values():
            _add(right_val)
    except Exception:
        pass
    if (language or "vi").lower().startswith("vi"):
        for vt in _DEFAULT_VI_ACADEMIC_TERMS:
            _add(vt)
    prefix = "Bài giảng học thuật tiếng Việt. Thuật ngữ: " if (language or "vi").lower().startswith("vi") else "Academic lecture terms: "
    body = ", ".join(terms)
    return f"{prefix}{body}"[:max_chars].rstrip(", ") if body else prefix.rstrip(": ")


def diarize_segments(
    segments: Sequence[TranscriptSegment],
    *,
    num_speakers: Optional[int] = None,
    turn_pause_sec: float = 2.2,
    speaker_map: Optional[Dict[str, str]] = None,
    lecture_mode: bool = True,
) -> List[TranscriptSegment]:
    """Assign speaker labels cleanly.

    Defaults to `lecture_mode=True` so a single lecturer pausing `>= 2.2s` or asking a
    rhetorical `?` is NEVER erroneously alternated between `SPEAKER_01` and `SPEAKER_02`.
    Multi-speaker pause/question turn alternation runs only when `lecture_mode=False`.
    """
    if not segments:
        return []
    out = [TranscriptSegment(**s.to_dict()) for s in segments]

    if not any(bool(s.speaker.strip()) for s in out):
        if lecture_mode:
            for seg in out:
                seg.speaker = "SPEAKER_01"
        else:
            max_spk = max(1, int(num_speakers or 2))
            cur_spk_idx = 0
            out[0].speaker = "SPEAKER_01"
            for i in range(1, len(out)):
                gap = out[i].start_sec - out[i - 1].end_sec
                prev_q = out[i - 1].text.rstrip().endswith("?")
                if max_spk > 1 and (gap >= turn_pause_sec or prev_q):
                    cur_spk_idx = (cur_spk_idx + 1) % max_spk
                out[i].speaker = f"SPEAKER_{cur_spk_idx + 1:02d}"

    if speaker_map:
        for seg in out:
            if seg.speaker in speaker_map:
                seg.speaker = speaker_map[seg.speaker]
    else:
        for seg in out:
            if m := re.match(r"^SPEAKER_0*(\d+)$", seg.speaker, re.I):
                seg.speaker = f"Diễn giả {int(m.group(1))}"
    return out


def _format_hms_bracket(seconds: float) -> str:
    total = max(0, int(round(float(seconds or 0.0))))
    hrs, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    return f"[{hrs:02d}:{mins:02d}:{secs:02d}]"


def save_transcript_segments_to_db(
    db: Any,
    file_id: str,
    segments: Sequence[TranscriptSegment],
    *,
    replace: bool = True,
) -> Dict[str, Any]:
    """Persist `[HH:MM:SS]` lecture transcript segments into SQLite `media_segments` (L2 store)."""
    payload: List[Dict[str, Any]] = []
    for idx, seg in enumerate(segments):
        hms = _format_hms_bracket(seg.start_sec)
        spk_prefix = f"{seg.speaker}: " if seg.speaker else ""
        payload.append(
            {
                "segment_idx": idx,
                "start_sec": float(seg.start_sec),
                "end_sec": max(float(seg.start_sec), float(seg.end_sec)),
                "transcript": f"{hms} {spk_prefix}{seg.text.strip()}".strip(),
                "visual_summary": "",
                "anatomy": {
                    "speaker": seg.speaker,
                    "confidence": seg.confidence,
                    "language": seg.language,
                    "timestamp_hms": hms,
                    "slide_asset_id": seg.slide_asset_id,
                },
                "keyframe_relpath": "",
            }
        )
    return dict(db.upsert_media_segments(file_id, payload, replace=replace))


def segment_transcript_chapters(segments: Sequence[TranscriptSegment], *, chapter_interval_sec: float = 600.0) -> List[Dict[str, Any]]:
    """Split long transcripts into logical chapters using cue phrases or time intervals."""
    if not segments:
        return []
    chapters: List[Dict[str, Any]] = []
    cur_start = segments[0].start_sec
    cur_title = f"Phần 1 ({format_timestamp(cur_start)})"
    cur_indices: List[int] = []
    for idx, seg in enumerate(segments):
        cue = bool(_CHAPTER_CUE_RE.match(seg.text.strip()))
        time_jump = (seg.start_sec - cur_start) >= chapter_interval_sec and len(cur_indices) >= 3
        if idx > 0 and (cue or time_jump):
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
    segments: Sequence[TranscriptSegment],
    *,
    title: str = "Biên bản Gỡ băng Ghi âm",
    source_path: str = "",
    language: str = "vi",
    engine_used: str = "asr",
    duration_sec: float = 0.0,
    remove_fillers: bool = False,
    merge_consecutive_speaker: bool = True,
) -> CanonicalDocument:
    """Convert transcript segments into a normalized `CanonicalDocument`."""
    chapters = segment_transcript_chapters(segments)
    speakers = sorted({s.speaker for s in segments if s.speaker})
    meta_summary = (
        f"Thời lượng: {format_timestamp(duration_sec)} · Số phân đoạn: {len(segments)} · "
        f"Diễn giả: {', '.join(speakers) if speakers else 'Chưa phân tách'} · Động cơ: {engine_used}"
    )
    blocks: List[DocBlock] = [DocBlock(block_type=BlockType.CALLOUT, callout_kind="note", text=meta_summary)]
    for ch in chapters:
        blocks.append(DocBlock(block_type=BlockType.HEADING_2, text=ch["title"]))
        ch_segs = [segments[i] for i in ch["segment_indices"]]
        if merge_consecutive_speaker:
            grouped: List[TranscriptSegment] = []
            for s in ch_segs:
                if grouped and grouped[-1].speaker == s.speaker and (s.start_sec - grouped[-1].end_sec) <= 4.0 and len(grouped[-1].text) < 420:
                    grouped[-1] = TranscriptSegment(
                        start_sec=grouped[-1].start_sec, end_sec=s.end_sec,
                        text=f"{grouped[-1].text} {s.text}".strip(), speaker=s.speaker,
                        confidence=round((grouped[-1].confidence + s.confidence) / 2.0, 2),
                        language=s.language, slide_asset_id=grouped[-1].slide_asset_id or s.slide_asset_id,
                    )
                else:
                    grouped.append(s)
        else:
            grouped = list(ch_segs)
        blocks.extend(
            DocBlock(block_type=BlockType.TRANSCRIPT_TURN, text=seg.text, speaker=seg.speaker or "Diễn giả", timestamp_start=seg.start_sec, timestamp_end=seg.end_sec, confidence_avg=seg.confidence)
            for seg in grouped
        )

    doc = CanonicalDocument(
        metadata=DocumentMetadata(
            title=title, subtitle="Biên bản gỡ băng & chuẩn hóa học thuật KAS Digitizer Studio",
            language=language, source_path=source_path, source_type="audio_transcript",
            pipeline_used=f"asr:{engine_used}", extra={"duration_sec": duration_sec, "speakers": speakers, "chapter_count": len(chapters)},
        ),
        blocks=blocks,
        transcript_segments=list(segments),
    )
    doc, _ = normalize_document(doc, mode="asr", remove_asr_fillers=remove_fillers)
    return doc


def _transcribe_faster_whisper(
    audio_path: Path,
    *,
    language: Optional[str],
    model_size: str,
    initial_prompt: Optional[str] = None,
    domain_terms: Optional[Sequence[str]] = None,
) -> Tuple[List[TranscriptSegment], str, float]:
    from faster_whisper import WhisperModel  # type: ignore

    model = WhisperModel(model_size, device="auto", compute_type="int8")
    prompt = initial_prompt if initial_prompt is not None else build_academic_initial_prompt(domain_terms=domain_terms, language=language)
    raw_segs, info = model.transcribe(
        str(audio_path),
        language=language or None,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 500},
        initial_prompt=prompt or None,
    )
    det_lang = str(getattr(info, "language", "") or language or "vi")
    segs = [
        TranscriptSegment(
            start_sec=round(float(getattr(s, "start", 0.0)), 2),
            end_sec=round(float(getattr(s, "end", 0.0)), 2),
            text=txt,
            confidence=90.0,
            language=det_lang,
        )
        for s in raw_segs
        if (txt := str(getattr(s, "text", "") or "").strip())
    ]
    return segs, det_lang, round(float(getattr(info, "duration", 0.0) or 0.0), 2)


def _transcribe_openai_api(audio_path: Path, *, language: Optional[str]) -> Tuple[List[TranscriptSegment], str, float]:
    api_key = os.environ.get("OPENAI_API_KEY") or ""
    if not api_key:
        raise RuntimeError("Chưa cấu hình OPENAI_API_KEY để gọi OpenAI Whisper API.")
    base = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.environ.get("KAS_OPENAI_ASR_MODEL", "whisper-1")
    boundary = f"----KASBoundary{uuid.uuid4().hex}"
    fields = [("model", model), ("response_format", "verbose_json")] + ([("language", language)] if language else [])
    parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields]
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{audio_path.name}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode() + audio_path.read_bytes() + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    req = urllib.request.Request(f"{base}/audio/transcriptions", data=b"".join(parts), headers={"Authorization": f"Bearer {api_key}", "Content-Type": f"multipart/form-data; boundary={boundary}"}, method="POST")
    with urllib.request.urlopen(req, timeout=180) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    segs = [
        TranscriptSegment(start_sec=round(float(it.get("start") or 0.0), 2), end_sec=round(float(it.get("end") or 0.0), 2), text=txt, confidence=92.0)
        for it in (data.get("segments") or [])
        if (txt := str(it.get("text") or "").strip())
    ]
    if not segs and data.get("text"):
        segs.append(TranscriptSegment(start_sec=0.0, end_sec=float(data.get("duration") or 0.0), text=str(data["text"]).strip()))
    return segs, str(data.get("language") or language or "vi"), round(float(data.get("duration") or 0.0), 2)


def _is_audio_cloud_egress_allowed(allow_cloud_egress: bool) -> bool:
    if allow_cloud_egress:
        return True
    return any(os.environ.get(env_name, "").strip().lower() in ("1", "true", "yes", "on") for env_name in ("KAS_ALLOW_AUDIO_CLOUD_EGRESS", "KAS_ALLOW_CLOUD_EGRESS"))


def build_whisper_cli_command(binary_path: str, audio_path: Path, out_dir: Path, *, language: Optional[str] = None, model_path: Optional[str] = None) -> Tuple[List[str], Optional[str]]:
    """Build CLI args for either `whisper-cli` (whisper.cpp) or `whisper` (openai-whisper)."""
    bin_name = Path(binary_path).name.lower()
    if bin_name in {"whisper-cli", "whisper-cli.exe", "whisper-cpp", "whisper-cpp.exe"} or "whisper-cli" in bin_name:
        resolved_model = (model_path or os.environ.get("KAS_WHISPER_CPP_MODEL") or "").strip()
        if not resolved_model or not Path(resolved_model).is_file():
            return [], "Phát hiện `whisper-cli` (whisper.cpp) nhưng chưa chỉ định tệp mô hình GGML/GGUF (`KAS_WHISPER_CPP_MODEL`)."
        cmd = [binary_path, "-m", resolved_model, "-f", str(audio_path), "-osrt", "-of", str(out_dir / "transcript")]
        return (cmd + ["-l", language]) if language else cmd, None
    cmd = [binary_path, str(audio_path), "--output_format", "srt", "--output_dir", str(out_dir)]
    return (cmd + ["--language", language]) if language else cmd, None


def _try_pyannote_diarization(audio_path: Path, segments: List[TranscriptSegment], *, num_speakers: Optional[int] = None) -> Tuple[List[TranscriptSegment], bool]:
    if not segments or not has_python_module("pyannote.audio"):
        return segments, False
    token = (os.environ.get("KAS_PYANNOTE_TOKEN") or os.environ.get("HF_TOKEN") or "").strip()
    if not token:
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
            best_spk, best_ov = "", 0.0
            for t_start, t_end, spk in turns:
                ov = max(0.0, min(seg.end_sec, t_end) - max(seg.start_sec, t_start))
                if ov > best_ov:
                    best_ov, best_spk = ov, spk
            if best_spk:
                seg.speaker = best_spk
        return updated, True
    except Exception:
        return segments, False


def _select_asr_engine(engine: str, cloud_allowed: bool, vision_client: Optional[VisionLLMClient]) -> str:
    chosen = engine.lower().strip()
    if chosen != "auto":
        return chosen
    if has_python_module("faster_whisper"):
        return "faster_whisper"
    if find_cli_tool("whisper-cli") or find_cli_tool("whisper"):
        return "whisper_cli"
    if cloud_allowed and os.environ.get("OPENAI_API_KEY"):
        return "openai_api"
    if cloud_allowed and ((vision_client and vision_client.is_configured()) or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")):
        return "gemini_audio"
    return "metadata_only"


def _run_whisper_cli_engine(work_audio: Path, *, language: Optional[str], whisper_model_path: Optional[str], warnings: List[str]) -> List[TranscriptSegment]:
    wbin = find_cli_tool("whisper-cli") or find_cli_tool("whisper") or "whisper"
    out_tmp = Path(tempfile.mkdtemp(prefix="kas_wcli_"))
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
    segs: List[TranscriptSegment] = []
    vc = vision_client or VisionLLMClient()
    for offset_s, cf in chunk_files:
        res_g = vc.transcribe_audio_gemini(cf, prompt=PROMPT_TRANSCRIBE_AUDIO)
        if not (res_g.get("ok") and res_g.get("text")):
            continue
        raw_g = str(res_g["text"])
        m_json = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw_g, re.S)
        try:
            parsed_g = json.loads(m_json.group(1) if m_json else raw_g)
            g_segs = [
                TranscriptSegment(start_sec=float(it.get("start_sec") or 0.0), end_sec=float(it.get("end_sec") or 0.0), text=txt_g, speaker=str(it.get("speaker") or ""))
                for it in (parsed_g.get("segments") or [])
                if (txt_g := str(it.get("text") or "").strip())
            ]
        except Exception:
            g_segs = [TranscriptSegment(start_sec=0.0, end_sec=dur, text=raw_g.strip())]
        for sg in g_segs:
            sg.start_sec, sg.end_sec = round(sg.start_sec + offset_s, 2), round(sg.end_sec + offset_s, 2)
            segs.append(sg)
    return segs


def _execute_asr_backend(
    chosen: str,
    work_audio: Path,
    orig_path: Path,
    dur: float,
    *,
    language: Optional[str],
    model_size: str,
    max_chunk_sec: float,
    max_api_bytes: int,
    whisper_model_path: Optional[str],
    vision_client: Optional[VisionLLMClient],
    domain_terms: Optional[Sequence[str]],
    warnings: List[str],
    tmp_dir_box: List[Optional[Path]],
) -> Tuple[List[TranscriptSegment], str, float, str]:
    def _api_chunks() -> List[Tuple[float, Path]]:
        file_sz = work_audio.stat().st_size if work_audio.is_file() else 0
        if not ((dur > max_chunk_sec > 0) or (file_sz > max_api_bytes > 0)):
            return [(0.0, work_audio)]
        if tmp_dir_box[0] is None:
            tmp_dir_box[0] = Path(tempfile.mkdtemp(prefix="kas_asr_"))
        td = tmp_dir_box[0]
        assert td is not None
        return _slice_audio_chunks(work_audio, dur, max_chunk_sec, td / "chunks")

    det_lang = language or "vi"
    if chosen == "faster_whisper" and has_python_module("faster_whisper"):
        segs, det_lang, w_dur = _transcribe_faster_whisper(work_audio, language=language, model_size=model_size, domain_terms=domain_terms)
        return segs, det_lang, (dur or w_dur), f"faster-whisper({model_size})"
    if chosen == "whisper_cli" and (find_cli_tool("whisper-cli") or find_cli_tool("whisper")):
        return _run_whisper_cli_engine(work_audio, language=language, whisper_model_path=whisper_model_path, warnings=warnings), det_lang, dur, "whisper_cli"
    if chosen == "openai_api":
        chunks = _api_chunks()
        api_segs: List[TranscriptSegment] = []
        for offset_s, cf in chunks:
            c_segs, c_lang, c_dur = _transcribe_openai_api(cf, language=language)
            det_lang = c_lang or det_lang
            for sg in c_segs:
                sg.start_sec, sg.end_sec = round(sg.start_sec + offset_s, 2), round(sg.end_sec + offset_s, 2)
                api_segs.append(sg)
            dur = max(dur, offset_s + c_dur)
        return api_segs, det_lang, dur, (f"openai_whisper_api({len(chunks)}ch)" if len(chunks) > 1 else "openai_whisper_api")
    if chosen == "gemini_audio":
        chunks = _api_chunks()
        return _run_gemini_chunks(chunks, dur, vision_client), det_lang, dur, (f"gemini_audio({len(chunks)}ch)" if len(chunks) > 1 else "gemini_audio")

    warnings.append("Chưa cài động cơ gỡ băng cục bộ (`faster-whisper`, `whisper-cli`) và đang tắt cloud egress mặc định (ADR-004). Đã ghi nhận thông tin kỹ thuật tệp âm thanh.")
    fallback = [TranscriptSegment(start_sec=0.0, end_sec=dur, text=f"[Tệp âm thanh {orig_path.name} — thời lượng {format_timestamp(dur)}, cần động cơ ASR để gỡ băng]", confidence=0.0)] if dur > 0.0 else []
    return fallback, det_lang, dur, "metadata_only"


def transcribe_audio_file(
    source_path: Path,
    *,
    title: str = "",
    engine: str = "auto",
    language: Optional[str] = "vi",
    model_size: str = "small",
    diarize: bool = True,
    lecture_mode: bool = True,
    num_speakers: Optional[int] = None,
    speaker_map: Optional[Dict[str, str]] = None,
    denoise: bool = False,
    remove_fillers: bool = False,
    max_chunk_sec: float = 600.0,
    max_api_bytes: int = 18 * 1024 * 1024,
    vision_client: Optional[VisionLLMClient] = None,
    allow_cloud_egress: bool = False,
    whisper_model_path: Optional[str] = None,
    domain_terms: Optional[Sequence[str]] = None,
) -> Tuple[CanonicalDocument, TranscriptionResult]:
    """End-to-end audio/subtitle transcription into `(CanonicalDocument, TranscriptionResult)`."""
    p = Path(source_path).resolve()
    warnings: List[str] = []

    if p.suffix.lower() in {".srt", ".vtt"}:
        sub_segs = parse_srt_or_vtt(p.read_text(encoding="utf-8", errors="replace"))
        dur = max((s.end_sec for s in sub_segs), default=0.0)
        if diarize:
            sub_segs = diarize_segments(sub_segs, num_speakers=num_speakers, speaker_map=speaker_map, lecture_mode=lecture_mode)
        tr = TranscriptionResult(str(p), f"subtitle_{p.suffix.lstrip('.').lower()}", language or "vi", dur, sorted({s.speaker for s in sub_segs if s.speaker}), sub_segs, segment_transcript_chapters(sub_segs))
        doc = segments_to_canonical_document(sub_segs, title=title or p.stem, source_path=str(p), language=tr.language, engine_used=tr.engine_used, duration_sec=dur, remove_fillers=remove_fillers)
        return doc, tr

    audio_info = probe_audio_file(p)
    chosen = _select_asr_engine(engine, _is_audio_cloud_egress_allowed(allow_cloud_egress), vision_client)
    tmp_dir_box: List[Optional[Path]] = [None]
    work_audio = p
    if denoise and find_cli_tool("ffmpeg"):
        td_dn = Path(tempfile.mkdtemp(prefix="kas_asr_"))
        tmp_dir_box[0] = td_dn
        work_audio = convert_audio_to_wav(p, td_dn / "speech_16k.wav", denoise=True)

    try:
        segs, det_lang, dur, eng_label = _execute_asr_backend(
            chosen, work_audio, p, audio_info.duration_sec, language=language, model_size=model_size,
            max_chunk_sec=max_chunk_sec, max_api_bytes=max_api_bytes, whisper_model_path=whisper_model_path,
            vision_client=vision_client, domain_terms=domain_terms, warnings=warnings, tmp_dir_box=tmp_dir_box,
        )
    finally:
        if tmp_dir_box[0] is not None:
            shutil.rmtree(tmp_dir_box[0], ignore_errors=True)

    if diarize and segs:
        segs, used_pyannote = _try_pyannote_diarization(p, segs, num_speakers=num_speakers)
        segs = diarize_segments(segs, num_speakers=num_speakers, speaker_map=speaker_map, lecture_mode=lecture_mode)
        if used_pyannote:
            eng_label = f"{eng_label}+pyannote"

    tr = TranscriptionResult(str(p), eng_label, det_lang, dur, sorted({s.speaker for s in segs if s.speaker}), segs, segment_transcript_chapters(segs), warnings)
    doc = segments_to_canonical_document(segs, title=title or p.stem, source_path=str(p), language=det_lang, engine_used=eng_label, duration_sec=dur, remove_fillers=remove_fillers)
    doc.metadata.extra["audio_info"] = audio_info.to_dict()
    return doc, tr


__all__ = [
    "AUDIO_EXTENSIONS",
    "AudioInfo",
    "TranscriptionResult",
    "build_academic_initial_prompt",
    "build_whisper_cli_command",
    "convert_audio_to_wav",
    "diarize_segments",
    "parse_srt_or_vtt",
    "probe_audio_file",
    "save_transcript_segments_to_db",
    "segment_transcript_chapters",
    "segments_to_canonical_document",
    "transcribe_audio_file",
]
