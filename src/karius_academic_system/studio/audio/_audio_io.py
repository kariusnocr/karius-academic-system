"""Audio Probing, Conversion, Chunking, Subtitle Parsing & Prompt Helpers (`_audio_io.py`, L3)."""

from __future__ import annotations

import contextlib
import json
import re
import subprocess
import wave
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from karius_academic_system.studio.audio import profiles as _ap
from karius_academic_system.studio.core.engines import find_cli_tool
from karius_academic_system.studio.core.ir import TranscriptSegment
from karius_academic_system.studio.core.normalizer import PersonalLexicon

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


def convert_audio_to_wav(
    source_path: Path, output_wav: Path, *, denoise: bool = False, restore_archival: bool = False, ffmpeg_path: Optional[str] = None
) -> Path:
    """Convert audio into 16 kHz Mono PCM WAV optimized for ASR or archival restoration."""
    src, out = Path(source_path).resolve(), Path(output_wav).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    ff = ffmpeg_path or find_cli_tool("ffmpeg")
    if not ff:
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
