"""Phân tích tín hiệu âm thanh, VAD (Voice Activity Detection), chia đoạn thông minh & chuẩn hóa giọng nói (`processor.py`).

Hoạt động 100% bằng thư viện chuẩn Python (`wave` + `struct` + `math`) với tệp `.wav`
(không bắt buộc `numpy` hay `ffmpeg`), đồng thời tự động dùng `ffprobe`/`ffmpeg` cho mọi định dạng
`.mp3`, `.m4a`, `.flac`, `.ogg`, `.opus`, `.mp4`, `.mkv`, `.webm`.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import struct
import subprocess
import unicodedata
import wave
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from karius_academic_system.studio.core.engines import find_cli_tool

AUDIO_EXTENSIONS = frozenset({".mp3", ".m4a", ".m4b", ".wav", ".flac", ".aac", ".ogg", ".wma", ".opus", ".aiff"})

_ADTS_SAMPLE_RATES: Tuple[int, ...] = (
    96000,
    88200,
    64000,
    48000,
    44100,
    32000,
    24000,
    22050,
    16000,
    12000,
    11025,
    8000,
    7350,
)
_ADTS_CHANNEL_COUNTS: Tuple[int, ...] = (0, 1, 2, 3, 4, 5, 6, 8)
_SILENCEDETECT_EVENT_RE = re.compile(
    r"\b(silence_start|silence_end):\s*([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)"
)


@dataclass
class SpeechInterval:
    """Một khoảng có tiếng nói được phát hiện bởi bộ lọc VAD."""

    start_sec: float
    end_sec: float
    avg_db: float = -20.0

    @property
    def duration_sec(self) -> float:
        return round(max(0.0, self.end_sec - self.start_sec), 3)

    def to_dict(self) -> Dict[str, Any]:
        return {**asdict(self), "duration_sec": self.duration_sec}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "SpeechInterval":
        return cls(
            start_sec=float(data.get("start_sec", 0.0)),
            end_sec=float(data.get("end_sec", 0.0)),
            avg_db=float(data.get("avg_db", -20.0)),
        )


@dataclass
class AudioAnalysisResult:
    """Kết quả kiểm định kỹ thuật & tín hiệu cho một tệp âm thanh."""

    source_path: str
    status: str = "ok"
    ext: str = ""
    size_bytes: int = 0
    sha256: str = ""
    duration_sec: float = 0.0
    sample_rate_hz: int = 0
    channels: int = 0
    bitrate_kbps: int = 0
    codec: str = ""
    mean_volume_db: Optional[float] = None
    max_volume_db: Optional[float] = None
    integrated_lufs: Optional[float] = None
    silence_ratio_pct: float = 0.0
    speech_intervals: List[SpeechInterval] = field(default_factory=list)
    fingerprint_hash: str = ""
    fingerprint_vec: List[float] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    flags: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["speech_intervals"] = [s.to_dict() for s in self.speech_intervals]
        return d

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AudioAnalysisResult":
        d = dict(data)
        raw_ivs = d.pop("speech_intervals", None) or []
        known = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in d.items() if k in known}
        ivs = [
            SpeechInterval.from_dict(iv) if isinstance(iv, dict) else iv
            for iv in raw_ivs
            if isinstance(iv, (dict, SpeechInterval))
        ]
        return cls(**filtered, speech_intervals=ivs)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _read_wav_mono_samples(path: Path, max_seconds: float = 0.0) -> Tuple[List[float], int, int, int]:
    """Đọc mẫu PCM 16-bit/8-bit của tệp WAV về danh sách float [-1.0, 1.0] bằng Python thuần."""
    with wave.open(str(path), "rb") as wf:
        sr = wf.getframerate()
        ch = wf.getnchannels()
        sw = wf.getsampwidth()
        total_frames = wf.getnframes()
        read_n = total_frames if max_seconds <= 0 else min(total_frames, int(sr * max_seconds))
        raw = wf.readframes(read_n)

    if sr <= 0 or not raw:
        return [], sr, ch, sw

    samples: List[float] = []
    if sw == 2:
        count = len(raw) // 2
        ints = struct.unpack(f"<{count}h", raw[: count * 2])
        if ch == 1:
            samples = [v / 32768.0 for v in ints]
        else:
            for i in range(0, len(ints) - ch + 1, ch):
                samples.append(sum(ints[i : i + ch]) / (ch * 32768.0))
    elif sw == 1:
        if ch == 1:
            samples = [(b - 128) / 128.0 for b in raw]
        else:
            for i in range(0, len(raw) - ch + 1, ch):
                samples.append(sum((b - 128) for b in raw[i : i + ch]) / (ch * 128.0))
    return samples, sr, ch, sw


def detect_speech_segments_wav(
    wav_path: Path,
    *,
    frame_sec: float = 0.1,
    silence_db_threshold: float = -38.0,
    min_speech_sec: float = 0.25,
    min_silence_gap_sec: float = 0.45,
) -> Tuple[List[SpeechInterval], Dict[str, Any]]:
    """Phát hiện các đoạn có tiếng nói (VAD) và chỉ số tín hiệu trên tệp WAV bằng thư viện chuẩn Python."""
    samples, sr, ch, sw = _read_wav_mono_samples(wav_path)
    if not samples or sr <= 0:
        return [], {"duration_sec": 0.0, "sample_rate_hz": sr, "channels": ch}

    dur = len(samples) / float(sr)
    peak = max(abs(x) for x in samples)
    mean_sq = sum(x * x for x in samples) / float(len(samples))
    rms = math.sqrt(mean_sq)
    max_db = round(20.0 * math.log10(max(peak, 1e-7)), 2)
    mean_db = round(20.0 * math.log10(max(rms, 1e-7)), 2)

    win = max(1, int(sr * frame_sec))
    n_frames = max(1, len(samples) // win)
    active_flags: List[Tuple[float, float, float, bool]] = []
    silent_frames = 0

    for i in range(n_frames):
        seg = samples[i * win : min(len(samples), (i + 1) * win)]
        if not seg:
            continue
        f_rms = math.sqrt(sum(x * x for x in seg) / float(len(seg)))
        f_db = 20.0 * math.log10(max(f_rms, 1e-7))
        is_speech = f_db >= silence_db_threshold
        if not is_speech:
            silent_frames += 1
        active_flags.append((i * frame_sec, min(dur, (i + 1) * frame_sec), f_db, is_speech))

    # Gộp các khung tiếng nói kề nhau (bỏ qua khoảng lặng ngắn < min_silence_gap_sec)
    raw_intervals: List[SpeechInterval] = []
    cur_start: Optional[float] = None
    cur_end: float = 0.0
    cur_dbs: List[float] = []

    for st, en, db, is_sp in active_flags:
        if is_sp:
            if cur_start is None:
                cur_start = st
                cur_dbs = [db]
            else:
                cur_dbs.append(db)
            cur_end = en
        elif cur_start is not None:
            if st - cur_end >= min_silence_gap_sec:
                if cur_end - cur_start >= min_speech_sec:
                    raw_intervals.append(
                        SpeechInterval(
                            start_sec=round(cur_start, 2),
                            end_sec=round(cur_end, 2),
                            avg_db=round(sum(cur_dbs) / max(1, len(cur_dbs)), 2),
                        )
                    )
                cur_start = None
                cur_dbs = []

    if cur_start is not None and (cur_end - cur_start >= min_speech_sec):
        raw_intervals.append(
            SpeechInterval(
                start_sec=round(cur_start, 2),
                end_sec=round(cur_end, 2),
                avg_db=round(sum(cur_dbs) / max(1, len(cur_dbs)), 2),
            )
        )

    sil_pct = round((silent_frames / float(max(1, n_frames))) * 100.0, 1)
    metrics = {
        "duration_sec": round(dur, 2),
        "sample_rate_hz": sr,
        "channels": ch,
        "bitrate_kbps": round((sr * ch * sw * 8) / 1000),
        "codec": f"pcm_s{sw * 8}le",
        "mean_volume_db": mean_db,
        "max_volume_db": max_db,
        "integrated_lufs": round(mean_db - 1.4, 2),
        "silence_ratio_pct": sil_pct,
    }
    return raw_intervals, metrics


def compute_audio_fingerprint(path: Path) -> Tuple[str, List[float]]:
    """Tính vân tay âm học 64-bit & vector đường bao năng lượng 64 chiều (thuần Python hoặc FFmpeg)."""
    samples: List[float] = []
    ff = find_cli_tool("ffmpeg")
    if ff:
        try:
            proc = subprocess.run(
                [ff, "-v", "error", "-t", "180", "-i", str(path), "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "pipe:1"],
                capture_output=True,
                timeout=60,
            )
            if proc.returncode == 0 and proc.stdout:
                cnt = len(proc.stdout) // 2
                ints = struct.unpack(f"<{cnt}h", proc.stdout[: cnt * 2])
                samples = [v / 32768.0 for v in ints]
        except Exception:
            samples = []

    if not samples and path.suffix.lower() == ".wav":
        try:
            samples, _, _, _ = _read_wav_mono_samples(path, max_seconds=180.0)
        except Exception:
            samples = []

    if len(samples) < 65:
        return "", []

    n_bins = 65
    step = len(samples) / float(n_bins)
    curve: List[float] = []
    for i in range(n_bins):
        a = int(i * step)
        b = max(a + 1, int((i + 1) * step))
        seg = samples[a:b]
        rms = math.sqrt(sum(x * x for x in seg) / float(len(seg)))
        curve.append(math.log10(rms + 1e-6))

    vec64 = curve[:64]
    mean_v = sum(vec64) / 64.0
    centered = [v - mean_v for v in vec64]
    norm = math.sqrt(sum(x * x for x in centered))
    unit_vec = [round(x / norm, 3) for x in centered] if norm > 1e-8 else [0.0] * 64

    bits = 0
    for i in range(64):
        bits = (bits << 1) | (1 if curve[i + 1] > curve[i] else 0)
    return f"{bits:016x}", unit_vec


def read_id3_basic_tags(path: Path) -> Dict[str, str]:
    """Đọc nhanh thẻ ID3v1/v2 cơ bản bằng Python thuần để giữ nguyên Unicode tiếng Việt."""
    tags: Dict[str, str] = {}
    try:
        with open(path, "rb") as f:
            head = f.read(10)
            if len(head) == 10 and head[:3] == b"ID3" and head[3] in (3, 4):
                ver = head[3]
                sz = ((head[6] & 0x7F) << 21) | ((head[7] & 0x7F) << 14) | ((head[8] & 0x7F) << 7) | (head[9] & 0x7F)
                raw = f.read(min(sz, 1024 * 1024))
                pos = 0
                fmap = {"TIT2": "title", "TPE1": "artist", "TALB": "album", "TDRC": "date", "TYER": "date"}
                while pos + 10 <= len(raw):
                    fid = raw[pos : pos + 4].decode("latin-1", errors="ignore")
                    if not re.match(r"^[A-Z0-9]{4}$", fid):
                        break
                    b4 = raw[pos + 4 : pos + 8]
                    fsz = (
                        ((b4[0] & 0x7F) << 21) | ((b4[1] & 0x7F) << 14) | ((b4[2] & 0x7F) << 7) | (b4[3] & 0x7F)
                        if ver == 4
                        else int.from_bytes(b4, "big")
                    )
                    pos += 10
                    if fsz <= 0 or pos + fsz > len(raw):
                        break
                    payload = raw[pos : pos + fsz]
                    pos += fsz
                    if fid in fmap and len(payload) > 1:
                        enc = payload[0]
                        body = payload[1:]
                        dec = (
                            body.decode("utf-16", errors="replace")
                            if enc == 1
                            else (body.decode("utf-16-be", errors="replace") if enc == 2 else body.decode("utf-8", errors="replace"))
                        )
                        clean = unicodedata.normalize("NFC", dec.rstrip("\x00").strip())
                        if clean:
                            tags.setdefault(fmap[fid], clean)
            f.seek(0, os.SEEK_END)
            if f.tell() >= 128:
                f.seek(-128, os.SEEK_END)
                tail = f.read(128)
                if tail[:3] == b"TAG":
                    for sl, k in ((slice(3, 33), "title"), (slice(33, 63), "artist"), (slice(63, 93), "album")):
                        v = tail[sl].rstrip(b"\x00 ").decode("utf-8", errors="ignore").strip()
                        if v:
                            tags.setdefault(k, unicodedata.normalize("NFC", v))
    except OSError:
        pass
    return tags


def _parse_adts_frames(
    path: Path,
) -> Optional[Tuple[bytes, List[Tuple[int, int]], int, int, int, int]]:
    """Quét và lập bảng `(offset, frame_length)` cho luồng ADTS AAC bằng Python thuần."""
    try:
        p = Path(path)
        if not p.is_file():
            return None
        file_size = p.stat().st_size
        if file_size < 7:
            return None
        with open(p, "rb") as f:
            head = f.read(10)
            initial_offset = 0
            if len(head) >= 10 and head[:3] == b"ID3" and head[3] in (2, 3, 4):
                if not all((b & 0x80) == 0 for b in head[6:10]):
                    return None
                id3_body = (
                    ((head[6] & 0x7F) << 21)
                    | ((head[7] & 0x7F) << 14)
                    | ((head[8] & 0x7F) << 7)
                    | (head[9] & 0x7F)
                )
                has_footer = bool(head[5] & 0x10)
                initial_offset = 10 + id3_body + (10 if has_footer else 0)
                if initial_offset + 7 > file_size:
                    return None
                f.seek(initial_offset)
                sync = f.read(2)
                if len(sync) < 2 or sync[0] != 0xFF or (sync[1] & 0xF6) != 0xF0:
                    return None
            elif len(head) < 7 or head[0] != 0xFF or (head[1] & 0xF6) != 0xF0:
                return None
    except OSError:
        return None

    try:
        data = p.read_bytes()
    except OSError:
        return None

    data_len = len(data)
    pos = initial_offset
    skipped_bytes = initial_offset

    if pos + 7 > data_len or data[pos] != 0xFF or (data[pos + 1] & 0xF6) != 0xF0:
        return None

    frames: List[Tuple[int, int]] = []
    first_sr = 0
    first_ch = 0
    total_raw_blocks = 0
    resyncing = False

    while pos < data_len:
        if pos + 7 > data_len:
            skipped_bytes += data_len - pos
            break

        b0 = data[pos]
        b1 = data[pos + 1]
        if b0 == 0xFF and (b1 & 0xF6) == 0xF0:
            protection_absent = b1 & 0x01
            header_size = 7 if protection_absent else 9
            b2 = data[pos + 2]
            sr_idx = (b2 >> 2) & 0x0F
            b3 = data[pos + 3]
            b4 = data[pos + 4]
            b5 = data[pos + 5]
            b6 = data[pos + 6]
            frame_length = ((b3 & 0x03) << 11) | (b4 << 3) | ((b5 >> 5) & 0x07)

            if sr_idx < 13 and frame_length >= header_size:
                if pos + frame_length > data_len:
                    if not frames:
                        return None
                    if not resyncing:
                        skipped_bytes += data_len - pos
                        break
                    skipped_bytes += 1
                    pos += 1
                    continue

                sr = _ADTS_SAMPLE_RATES[sr_idx]
                ch_cfg = ((b2 & 0x01) << 2) | ((b3 >> 6) & 0x03)
                ch = _ADTS_CHANNEL_COUNTS[ch_cfg]
                if not frames:
                    first_sr = sr
                    first_ch = ch
                elif sr != first_sr:
                    skipped_bytes += 1
                    pos += 1
                    resyncing = True
                    continue
                elif resyncing:
                    nxt = pos + frame_length
                    if nxt < data_len and (
                        nxt + 2 > data_len or data[nxt] != 0xFF or (data[nxt + 1] & 0xF6) != 0xF0
                    ):
                        skipped_bytes += 1
                        pos += 1
                        continue
                if first_ch == 0 and ch > 0:
                    first_ch = ch

                frames.append((pos, frame_length))
                total_raw_blocks += (b6 & 0x03) + 1
                pos += frame_length
                resyncing = False
                continue

            if not frames:
                return None

        if not frames:
            return None
        skipped_bytes += 1
        pos += 1
        resyncing = True

    if not frames or first_sr <= 0:
        return None

    # Yêu cầu tối thiểu 2 khung ADTS hợp lệ (hoặc 1 khung chiếm trọn tệp) để loại bỏ dương tính giả.
    if len(frames) < 2 and not (len(frames) == 1 and frames[0][0] == 0 and frames[0][1] == data_len):
        return None

    return data, frames, first_sr, first_ch, total_raw_blocks, skipped_bytes


def inspect_adts_aac(path: Path) -> Optional[Dict[str, Any]]:
    """Kiểm định luồng âm thanh ADTS AAC thuần Python (0 phụ thuộc C / FFmpeg)."""
    parsed = _parse_adts_frames(path)
    if parsed is None:
        return None
    _, frames, sr, ch, total_raw_blocks, skipped_bytes = parsed
    dur_exact = (total_raw_blocks * 1024.0) / float(sr)
    valid_bytes = sum(flen for _, flen in frames)
    bitrate_kbps = round((valid_bytes * 8.0) / (dur_exact * 1000.0)) if dur_exact > 0 else 0
    return {
        "frame_count": len(frames),
        "sample_rate_hz": sr,
        "channels": ch,
        "duration_sec": round(dur_exact, 2),
        "bitrate_kbps": bitrate_kbps,
        "codec": "aac_adts",
        "skipped_bytes": skipped_bytes,
    }


def slice_adts_aac(
    source_path: Path,
    chunk_ranges: List[Tuple[float, float]],
    out_dir: Path,
) -> List[Tuple[float, Path]]:
    """Cắt luồng ADTS AAC thành các tệp `chunk_{idx:03d}.aac` theo biên khung chính xác bằng Python thuần."""
    src = Path(source_path).resolve()
    parsed = _parse_adts_frames(src)
    if parsed is None:
        return []
    if not chunk_ranges:
        return [(0.0, src)]

    data, frames, sr, _, total_raw_blocks, skipped_bytes = parsed
    dest_dir = Path(out_dir).resolve()
    dest_dir.mkdir(parents=True, exist_ok=True)

    total_frames = len(frames)
    avg_samples_per_frame = (total_raw_blocks * 1024.0) / float(total_frames)
    frames_per_sec = float(sr) / avg_samples_per_frame
    results: List[Tuple[float, Path]] = []

    for idx, (st, en) in enumerate(chunk_ranges, 1):
        f_start = max(0, min(total_frames, int(round(st * frames_per_sec))))
        f_end = max(f_start, min(total_frames, int(round(en * frames_per_sec))))
        if f_end <= f_start:
            continue

        if skipped_bytes == 0:
            byte_start = frames[f_start][0]
            last_off, last_len = frames[f_end - 1]
            chunk_bytes = data[byte_start : last_off + last_len]
        else:
            chunk_bytes = b"".join(data[off : off + flen] for off, flen in frames[f_start:f_end])

        out_p = dest_dir / f"chunk_{idx:03d}.aac"
        out_p.write_bytes(chunk_bytes)
        results.append((round(st, 3), out_p))

    return results


def parse_silencedetect_intervals(
    stderr_text: str,
    total_duration_sec: float,
    *,
    min_speech_sec: float = 0.25,
) -> List[SpeechInterval]:
    """Chuyển nhật ký `ffmpeg silencedetect` thành danh sách khoảng có tiếng nói `SpeechInterval`."""
    if total_duration_sec <= 0.0:
        return []

    silences: List[Tuple[float, float]] = []
    cur_sil_start: Optional[float] = None

    for match in _SILENCEDETECT_EVENT_RE.finditer(stderr_text or ""):
        kind = match.group(1)
        ts = max(0.0, min(total_duration_sec, float(match.group(2))))
        if kind == "silence_start":
            if cur_sil_start is None:
                cur_sil_start = ts
            else:
                cur_sil_start = min(cur_sil_start, ts)
        else:
            if cur_sil_start is not None:
                silences.append((cur_sil_start, max(cur_sil_start, ts)))
                cur_sil_start = None
            else:
                silences.append((0.0, ts))

    if cur_sil_start is not None:
        silences.append((cur_sil_start, total_duration_sec))

    silences.sort(key=lambda pair: (pair[0], pair[1]))
    merged_silences: List[Tuple[float, float]] = []
    for s_st, s_en in silences:
        if s_en <= s_st:
            continue
        if merged_silences and s_st <= merged_silences[-1][1]:
            merged_silences[-1] = (merged_silences[-1][0], max(merged_silences[-1][1], s_en))
        else:
            merged_silences.append((s_st, s_en))

    speech: List[SpeechInterval] = []
    cursor = 0.0
    for s_st, s_en in merged_silences:
        if s_st - cursor >= min_speech_sec:
            speech.append(SpeechInterval(start_sec=round(cursor, 2), end_sec=round(s_st, 2)))
        cursor = max(cursor, s_en)
    if total_duration_sec - cursor >= min_speech_sec:
        speech.append(SpeechInterval(start_sec=round(cursor, 2), end_sec=round(total_duration_sec, 2)))
    return speech


def analyze_audio_file(
    path: Path,
    *,
    silence_db: float = -40.0,
    min_silence_sec: float = 1.5,
) -> AudioAnalysisResult:
    """Phân tích toàn diện 1 tệp âm thanh (metadata, thông số kỹ thuật, LUFS/dB, VAD, vân tay âm học)."""
    p = Path(path).resolve()
    ext = p.suffix.lower()
    if not p.is_file():
        return AudioAnalysisResult(source_path=str(p), status="missing", ext=ext, flags=["khong_ton_tai"])

    size = p.stat().st_size
    sha = _sha256_file(p)
    if size == 0:
        return AudioAnalysisResult(source_path=str(p), status="empty", ext=ext, size_bytes=0, sha256=sha, flags=["tep_rong"])

    res = AudioAnalysisResult(source_path=str(p), ext=ext, size_bytes=size, sha256=sha)
    res.metadata.update(read_id3_basic_tags(p))

    ffprobe = find_cli_tool("ffprobe")
    if ffprobe:
        try:
            proc = subprocess.run(
                [ffprobe, "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", str(p)],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                info = json.loads(proc.stdout)
                fmt = info.get("format") or {}
                if fmt.get("duration"):
                    res.duration_sec = round(float(fmt["duration"]), 2)
                if fmt.get("bit_rate") and str(fmt["bit_rate"]).isdigit():
                    res.bitrate_kbps = round(int(fmt["bit_rate"]) / 1000)
                for k, v in (fmt.get("tags") or {}).items():
                    if k.lower() in {"title", "artist", "album", "date", "genre"} and str(v).strip():
                        res.metadata.setdefault(k.lower(), unicodedata.normalize("NFC", str(v).strip()))
                for st in info.get("streams") or []:
                    if st.get("codec_type") == "audio":
                        res.codec = str(st.get("codec_name") or "").lower()
                        if str(st.get("sample_rate", "")).isdigit():
                            res.sample_rate_hz = int(st["sample_rate"])
                        if st.get("channels"):
                            res.channels = int(st["channels"])
                        break
        except Exception:
            pass

    if ext == ".wav":
        wav_kwargs: Dict[str, Any] = {}
        if silence_db != -40.0:
            wav_kwargs["silence_db_threshold"] = silence_db
        if min_silence_sec != 1.5:
            wav_kwargs["min_silence_gap_sec"] = min_silence_sec
        intervals, m = detect_speech_segments_wav(p, **wav_kwargs)
        res.speech_intervals = intervals
        res.duration_sec = res.duration_sec or float(m.get("duration_sec", 0.0))
        res.sample_rate_hz = res.sample_rate_hz or int(m.get("sample_rate_hz", 0))
        res.channels = res.channels or int(m.get("channels", 0))
        res.bitrate_kbps = res.bitrate_kbps or int(m.get("bitrate_kbps", 0))
        res.codec = res.codec or str(m.get("codec", ""))
        res.mean_volume_db = m.get("mean_volume_db")
        res.max_volume_db = m.get("max_volume_db")
        res.integrated_lufs = m.get("integrated_lufs")
        res.silence_ratio_pct = float(m.get("silence_ratio_pct", 0.0))
    else:
        if res.duration_sec <= 0.0 or res.sample_rate_hz <= 0 or not res.codec:
            adts = inspect_adts_aac(p)
            if adts:
                res.duration_sec = res.duration_sec or float(adts["duration_sec"])
                res.sample_rate_hz = res.sample_rate_hz or int(adts["sample_rate_hz"])
                res.channels = res.channels or int(adts["channels"])
                res.bitrate_kbps = res.bitrate_kbps or int(adts["bitrate_kbps"])
                res.codec = res.codec or str(adts["codec"])

        ff = find_cli_tool("ffmpeg")
        if ff:
            try:
                af_expr = f"volumedetect,silencedetect=noise={silence_db:g}dB:d={min_silence_sec:g}"
                proc = subprocess.run(
                    [ff, "-hide_banner", "-nostats", "-i", str(p), "-vn", "-af", af_expr, "-f", "null", "-"],
                    capture_output=True,
                    text=True,
                    timeout=180,
                )
                err = proc.stderr or ""
                if res.duration_sec <= 0.0:
                    m_dur = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", err)
                    if m_dur:
                        res.duration_sec = round(
                            int(m_dur.group(1)) * 3600 + int(m_dur.group(2)) * 60 + float(m_dur.group(3)),
                            2,
                        )
                m_mean = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", err)
                m_max = re.search(r"max_volume:\s*([-\d.]+)\s*dB", err)
                if m_mean:
                    res.mean_volume_db = round(float(m_mean.group(1)), 2)
                    res.integrated_lufs = round(res.mean_volume_db - 1.4, 2)
                if m_max:
                    res.max_volume_db = round(float(m_max.group(1)), 2)
                sil_durs = [float(x) for x in re.findall(r"silence_duration:\s*([\d.]+)", err)]
                if res.duration_sec > 0:
                    if proc.returncode == 0:
                        res.speech_intervals = parse_silencedetect_intervals(err, res.duration_sec)
                        speech_dur = sum(iv.duration_sec for iv in res.speech_intervals)
                        sil_total = max(sum(sil_durs), max(0.0, res.duration_sec - speech_dur))
                        res.silence_ratio_pct = round(min(100.0, (sil_total / res.duration_sec) * 100.0), 1)
                    else:
                        res.silence_ratio_pct = round(min(100.0, (sum(sil_durs) / res.duration_sec) * 100.0), 1)
            except Exception:
                pass

    res.fingerprint_hash, res.fingerprint_vec = compute_audio_fingerprint(p)

    # Đánh dấu các cờ cảnh báo chất lượng âm thanh
    if res.duration_sec <= 0.0:
        res.status = "corrupt"
        res.flags.append("am_thanh_hong")
    if res.max_volume_db is not None and res.max_volume_db >= -0.1:
        res.flags.append("bi_re_tieng")
    if res.silence_ratio_pct >= 95.0:
        res.flags.append("am_thanh_rong_im_lang")
    elif res.silence_ratio_pct >= 40.0:
        res.flags.append("nhieu_khoang_lang")
    if res.mean_volume_db is not None and res.mean_volume_db < -32.0:
        res.flags.append("am_luong_nho")
    return res


def plan_audio_chunks(
    speech_intervals: List[SpeechInterval],
    total_duration_sec: float,
    *,
    max_chunk_sec: float = 300.0,
    contiguous: bool = False,
) -> List[Tuple[float, float]]:
    """Chia tệp ghi âm dài thành các đoạn cắt đúng tại điểm im lặng (không cắt ngang câu nói)."""
    if total_duration_sec <= 0:
        return []
    if max_chunk_sec <= 0:
        return [(0.0, round(total_duration_sec, 2))]

    chunks: List[Tuple[float, float]] = []

    def _emit_span(st: float, en: float) -> None:
        if en <= st:
            return
        if en - st <= max_chunk_sec + 1e-6:
            chunks.append((round(st, 2), round(en, 2)))
            return
        t = st
        while t < en - 1e-6:
            nxt = min(en, t + max_chunk_sec)
            chunks.append((round(t, 2), round(nxt, 2)))
            t = nxt

    if total_duration_sec <= max_chunk_sec or not speech_intervals:
        _emit_span(0.0, total_duration_sec)
        return chunks

    ordered = sorted(speech_intervals, key=lambda iv: (iv.start_sec, iv.end_sec))
    cur_start = ordered[0].start_sec
    cur_end = ordered[0].end_sec
    for iv in ordered[1:]:
        if iv.end_sec - cur_start <= max_chunk_sec:
            cur_end = max(cur_end, iv.end_sec)
        else:
            _emit_span(cur_start, cur_end)
            cur_start = iv.start_sec
            cur_end = iv.end_sec
    _emit_span(cur_start, cur_end)

    if not contiguous:
        return chunks

    total_end = round(total_duration_sec, 2)
    if total_end <= 0.0:
        return chunks

    clamped_raw = [
        (max(0.0, min(total_end, st)), max(0.0, min(total_end, en)))
        for st, en in chunks
    ]
    clamped_raw = [(st, en) for st, en in clamped_raw if en > st]
    if not clamped_raw:
        chunks.clear()
        _emit_span(0.0, total_duration_sec)
        return chunks

    # Nối liền ranh giới giữa các đoạn tại trung điểm khoảng lặng và neo chặt [0.0, total_end]
    boundaries: List[float] = [0.0]
    for i in range(len(clamped_raw) - 1):
        prev_end = clamped_raw[i][1]
        next_start = clamped_raw[i + 1][0]
        mid = round((prev_end + next_start) / 2.0, 2)
        mid = max(boundaries[-1], min(total_end, mid))
        boundaries.append(mid)
    boundaries.append(total_end)

    oversized_limit = max_chunk_sec * 1.25 + 1e-6
    bridged: List[Tuple[float, float]] = []
    for idx, (raw_st, raw_en) in enumerate(clamped_raw):
        a = boundaries[idx]
        b = boundaries[idx + 1]
        if b <= a:
            continue
        eff_raw_st = max(a, min(b, raw_st))
        eff_raw_en = max(eff_raw_st, min(b, raw_en))
        cur_a = a
        while b - cur_a > oversized_limit:
            if eff_raw_st > cur_a and eff_raw_en - cur_a > max_chunk_sec:
                cut = round(min(eff_raw_st, cur_a + max_chunk_sec), 2)
            elif b > eff_raw_en:
                cut = round(min(b, max(eff_raw_en, cur_a + max_chunk_sec)), 2)
            else:
                cut = round(min(b, cur_a + max_chunk_sec), 2)
            if cut <= cur_a + 1e-6 or cut >= b - 1e-6:
                break
            bridged.append((cur_a, cut))
            cur_a = cut
            eff_raw_st = max(cur_a, eff_raw_st)
            eff_raw_en = max(cur_a, eff_raw_en)
        if b > cur_a:
            bridged.append((cur_a, b))

    return bridged or [(0.0, total_end)]


def prepare_speech_wav(
    source_path: Path,
    output_wav: Path,
    *,
    denoise: bool = True,
) -> Path:
    """Chuyển đổi & lọc nhiễu âm thanh sang chuẩn tối ưu cho ASR (16 kHz, Mono, 16-bit PCM WAV)."""
    src = Path(source_path).resolve()
    out = Path(output_wav).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    ff = find_cli_tool("ffmpeg")
    if not ff:
        if src.suffix.lower() == ".wav":
            out.write_bytes(src.read_bytes())
            return out
        raise RuntimeError("Cần cài `ffmpeg` để chuyển đổi/lọc nhiễu định dạng âm thanh ngoài WAV.")

    af = "highpass=f=80,lowpass=f=7600,loudnorm" if denoise else "loudnorm"
    proc = subprocess.run(
        [ff, "-v", "error", "-y", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000", "-af", af, "-c:a", "pcm_s16le", str(out)],
        capture_output=True,
        text=True,
        timeout=300,
    )
    if proc.returncode != 0 or not out.is_file():
        raise RuntimeError(f"FFmpeg chuẩn hóa giọng nói thất bại: {proc.stderr[:300]}")
    return out


def slice_audio_chunks(
    source_path: Path,
    chunk_ranges: List[Tuple[float, float]],
    out_dir: Path,
    *,
    output_format: str = "wav",
) -> List[Tuple[float, Path]]:
    """Cắt tệp âm thanh thành các tệp đoạn nhỏ theo danh sách `(start_sec, end_sec)`.

    - Với tệp `.wav`: cắt trực tiếp bằng mô-đun `wave` chuẩn Python (0 phụ thuộc ngoài, an toàn Windows SAC & Android).
    - Với luồng ADTS `.aac`: cắt trực tiếp bằng Python thuần (`slice_adts_aac`) khi `output_format="aac"` hoặc khi không có `ffmpeg`.
    - Với định dạng nén khác (`.mp3`, `.m4a`, `.ogg`, ...): tự dùng `ffmpeg` nếu có.
    Trả về danh sách `(offset_start_sec, chunk_file_path)`.
    """
    src = Path(source_path).resolve()
    dest_dir = Path(out_dir).resolve()
    dest_dir.mkdir(parents=True, exist_ok=True)
    if not chunk_ranges:
        return [(0.0, src)]

    fmt = (output_format or "wav").lower().strip().lstrip(".")
    if fmt == "aac":
        adts_chunks = slice_adts_aac(src, chunk_ranges, dest_dir)
        if adts_chunks:
            return adts_chunks

    ff = find_cli_tool("ffmpeg")
    results: List[Tuple[float, Path]] = []
    if src.suffix.lower() == ".wav" and (fmt == "wav" or not ff):
        with wave.open(str(src), "rb") as wf:
            params = wf.getparams()
            sr = wf.getframerate()
            total_frames = wf.getnframes()
            for idx, (st, en) in enumerate(chunk_ranges, 1):
                f_start = max(0, min(total_frames, int(round(st * sr))))
                f_end = max(f_start, min(total_frames, int(round(en * sr))))
                if f_end <= f_start:
                    continue
                wf.setpos(f_start)
                raw = wf.readframes(f_end - f_start)
                out_p = dest_dir / f"chunk_{idx:03d}.wav"
                with wave.open(str(out_p), "wb") as owf:
                    owf.setparams(params)
                    owf.writeframes(raw)
                results.append((round(st, 3), out_p))
        return results or [(0.0, src)]

    if not ff:
        adts_chunks = slice_adts_aac(src, chunk_ranges, dest_dir)
        return adts_chunks or [(0.0, src)]

    for idx, (st, en) in enumerate(chunk_ranges, 1):
        dur_s = max(0.2, en - st)
        if fmt == "aac":
            out_p = dest_dir / f"chunk_{idx:03d}.aac"
            cmd = [
                ff,
                "-v",
                "error",
                "-y",
                "-ss",
                f"{st:.3f}",
                "-t",
                f"{dur_s:.3f}",
                "-i",
                str(src),
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-c:a",
                "aac",
                "-b:a",
                "64k",
                str(out_p),
            ]
        else:
            out_p = dest_dir / f"chunk_{idx:03d}.wav"
            cmd = [
                ff,
                "-v",
                "error",
                "-y",
                "-ss",
                f"{st:.3f}",
                "-t",
                f"{dur_s:.3f}",
                "-i",
                str(src),
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-c:a",
                "pcm_s16le",
                str(out_p),
            ]
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=120,
        )
        if proc.returncode == 0 and out_p.is_file():
            results.append((round(st, 3), out_p))
    return results or [(0.0, src)]
