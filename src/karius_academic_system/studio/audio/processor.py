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


def analyze_audio_file(path: Path) -> AudioAnalysisResult:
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
        intervals, m = detect_speech_segments_wav(p)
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
    elif find_cli_tool("ffmpeg"):
        ff = find_cli_tool("ffmpeg") or "ffmpeg"
        try:
            proc = subprocess.run(
                [ff, "-hide_banner", "-nostats", "-i", str(p), "-vn", "-af", "volumedetect,silencedetect=noise=-40dB:d=1.5", "-f", "null", "-"],
                capture_output=True,
                text=True,
                timeout=90,
            )
            err = proc.stderr or ""
            m_mean = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", err)
            m_max = re.search(r"max_volume:\s*([-\d.]+)\s*dB", err)
            if m_mean:
                res.mean_volume_db = round(float(m_mean.group(1)), 2)
                res.integrated_lufs = round(res.mean_volume_db - 1.4, 2)
            if m_max:
                res.max_volume_db = round(float(m_max.group(1)), 2)
            sil_durs = [float(x) for x in re.findall(r"silence_duration:\s*([\d.]+)", err)]
            if res.duration_sec > 0:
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
) -> List[Tuple[float, float]]:
    """Chia tệp ghi âm dài thành các đoạn cắt đúng tại điểm im lặng (không cắt ngang câu nói)."""
    if total_duration_sec <= max_chunk_sec or not speech_intervals:
        if total_duration_sec <= 0:
            return []
        chunks: List[Tuple[float, float]] = []
        t = 0.0
        while t < total_duration_sec:
            en = min(total_duration_sec, t + max_chunk_sec)
            chunks.append((round(t, 2), round(en, 2)))
            t = en
        return chunks

    chunks = []
    cur_start = speech_intervals[0].start_sec
    cur_end = speech_intervals[0].end_sec
    for iv in speech_intervals[1:]:
        if iv.end_sec - cur_start <= max_chunk_sec:
            cur_end = iv.end_sec
        else:
            chunks.append((round(cur_start, 2), round(cur_end, 2)))
            cur_start = iv.start_sec
            cur_end = iv.end_sec
    chunks.append((round(cur_start, 2), round(cur_end, 2)))
    return chunks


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
) -> List[Tuple[float, Path]]:
    """Cắt tệp âm thanh thành các tệp đoạn nhỏ theo danh sách `(start_sec, end_sec)`.

    - Với tệp `.wav`: cắt trực tiếp bằng mô-đun `wave` chuẩn Python (0 phụ thuộc ngoài, an toàn Windows SAC & Android).
    - Với định dạng nén khác (`.mp3`, `.m4a`, `.ogg`, ...): tự dùng `ffmpeg` nếu có.
    Trả về danh sách `(offset_start_sec, chunk_file_path)`.
    """
    src = Path(source_path).resolve()
    dest_dir = Path(out_dir).resolve()
    dest_dir.mkdir(parents=True, exist_ok=True)
    if not chunk_ranges:
        return [(0.0, src)]

    results: List[Tuple[float, Path]] = []
    if src.suffix.lower() == ".wav":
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

    ff = find_cli_tool("ffmpeg")
    if not ff:
        return [(0.0, src)]

    for idx, (st, en) in enumerate(chunk_ranges, 1):
        dur_s = max(0.2, en - st)
        out_p = dest_dir / f"chunk_{idx:03d}.wav"
        proc = subprocess.run(
            [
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
            ],
            capture_output=True,
            text=True,
            timeout=120,
        )
        if proc.returncode == 0 and out_p.is_file():
            results.append((round(st, 3), out_p))
    return results or [(0.0, src)]
