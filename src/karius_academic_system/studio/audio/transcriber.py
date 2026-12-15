"""Hệ thống Gỡ băng Ghi âm (ASR), Phân tách Người nói (Diarization) & Phân chương Bài giảng (`transcriber.py`).

Hỗ trợ đa động cơ linh hoạt:
- `faster_whisper` (cục bộ tốc độ cao, tích hợp VAD filter)
- `whisper_cli` (`whisper.cpp` / `whisper-cli` JSON)
- `openai_api` (OpenAI Whisper API qua `urllib` thuần stdlib)
- `gemini_audio` (Google Gemini Multimodal Audio API — hỗ trợ tiếng Việt & phân tách người nói trực tiếp)
- Nhập trực tiếp tệp phụ đề `.srt` / `.vtt` có sẵn để chuẩn hóa, phân tách người nói và xuất bản `.docx`/`.pdf`/`.pptx`!
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.request
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from karius_academic_system.studio.audio.processor import (
    analyze_audio_file,
    plan_audio_chunks,
    prepare_speech_wav,
    slice_audio_chunks,
)
from karius_academic_system.studio.core.engines import find_cli_tool, has_python_module
from karius_academic_system.studio.core.ir import (
    BlockType,
    CanonicalDocument,
    DocBlock,
    DocumentMetadata,
    TranscriptSegment,
    format_timestamp,
)
from karius_academic_system.studio.core.normalizer import normalize_document
from karius_academic_system.studio.vision.vision_llm import PROMPT_TRANSCRIBE_AUDIO, VisionLLMClient

_CHAPTER_CUE_RE = re.compile(
    r"^(?:phần\s+(?:thứ\s+)?\d+|chương\s+\d+|mục\s+\d+|bài\s+\d+|kết\s+luận|tổng\s+kết|giới\s+thiệu|mở\s+đầu)\b",
    re.I,
)


@dataclass
class TranscriptionResult:
    """Kết quả gỡ băng ghi âm đầy đủ kèm thống kê diễn giả và văn bản chuẩn hóa."""

    source_path: str
    engine_used: str
    language: str = "vi"
    duration_sec: float = 0.0
    speakers_detected: List[str] = field(default_factory=list)
    segments: List[TranscriptSegment] = field(default_factory=list)
    chapters: List[Dict[str, Any]] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            **asdict(self),
            "segments": [s.to_dict() for s in self.segments],
        }


def _parse_ts_to_sec(raw: str) -> float:
    s = raw.strip().replace(",", ".")
    parts = s.split(":")
    try:
        if len(parts) == 3:
            return round(int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2]), 3)
        if len(parts) == 2:
            return round(int(parts[0]) * 60 + float(parts[1]), 3)
        return round(float(s), 3)
    except ValueError:
        return 0.0


def parse_srt_or_vtt(content: str) -> List[TranscriptSegment]:
    """Phân tích nội dung phụ đề `.srt` hoặc `.vtt` thành danh sách `TranscriptSegment`."""
    blocks = re.split(r"\r?\n\s*\r?\n", (content or "").strip())
    segments: List[TranscriptSegment] = []
    ts_rx = re.compile(r"([\d:.,]+)\s*-->\s*([\d:.,]+)")

    for blk in blocks:
        lines = [ln.strip() for ln in blk.splitlines() if ln.strip()]
        if not lines or lines[0].upper().startswith("WEBVTT"):
            continue
        ts_idx = -1
        m_ts = None
        for i, ln in enumerate(lines):
            m = ts_rx.search(ln)
            if m:
                ts_idx = i
                m_ts = m
                break
        if m_ts is None or ts_idx < 0:
            continue
        start_s = _parse_ts_to_sec(m_ts.group(1))
        end_s = _parse_ts_to_sec(m_ts.group(2))
        body = " ".join(lines[ts_idx + 1 :]).strip()
        if not body:
            continue
        speaker = ""
        m_spk = re.match(r"^\[?([A-Za-zÀ-Ỹà-ỹĐđ0-9 _.-]{1,35})\]?:\s+(.+)$", body)
        if m_spk:
            speaker = m_spk.group(1).strip()
            body = m_spk.group(2).strip()
        segments.append(TranscriptSegment(start_sec=start_s, end_sec=end_s, text=body, speaker=speaker))
    return segments


def diarize_segments(
    segments: Sequence[TranscriptSegment],
    *,
    num_speakers: Optional[int] = None,
    turn_pause_sec: float = 2.2,
    speaker_map: Optional[Dict[str, str]] = None,
) -> List[TranscriptSegment]:
    """Phân tách lượt nói & chuẩn hóa nhãn diễn giả (giữ nguyên nhãn từ engine nếu đã có, dự phòng theo khoảng ngắt)."""
    if not segments:
        return []
    out = [TranscriptSegment(**s.to_dict()) for s in segments]

    has_existing_speakers = any(bool(s.speaker.strip()) for s in out)
    if not has_existing_speakers:
        max_spk = max(1, int(num_speakers or 2))
        cur_spk_idx = 0
        out[0].speaker = "SPEAKER_01"
        for i in range(1, len(out)):
            gap = out[i].start_sec - out[i - 1].end_sec
            prev_q = out[i - 1].text.rstrip().endswith("?")
            if max_spk > 1 and (gap >= turn_pause_sec or prev_q):
                cur_spk_idx = (cur_spk_idx + 1) % max_spk
            out[i].speaker = f"SPEAKER_{cur_spk_idx + 1:02d}"

    # Gán tên diễn giả thân thiện nếu người dùng truyền `speaker_map`
    if speaker_map:
        for seg in out:
            if seg.speaker in speaker_map:
                seg.speaker = speaker_map[seg.speaker]
    else:
        # Chuyển SPEAKER_01 -> Diễn giả 1 cho báo cáo tiếng Việt dễ đọc
        for seg in out:
            m = re.match(r"^SPEAKER_0*(\d+)$", seg.speaker, re.I)
            if m:
                seg.speaker = f"Diễn giả {int(m.group(1))}"
    return out


def segment_transcript_chapters(
    segments: Sequence[TranscriptSegment],
    *,
    chapter_interval_sec: float = 600.0,
) -> List[Dict[str, Any]]:
    """Tự động chia biên bản gỡ băng dài thành các chương/mục dựa trên tín hiệu chuyển mục hoặc mốc thời gian."""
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
            chapters.append(
                {
                    "title": cur_title,
                    "start_sec": cur_start,
                    "end_sec": segments[idx - 1].end_sec,
                    "segment_indices": list(cur_indices),
                }
            )
            cur_start = seg.start_sec
            if cue:
                short_head = seg.text.strip()[:70].rstrip(".,;:")
                cur_title = f"{short_head} ({format_timestamp(cur_start)})"
            else:
                cur_title = f"Phần {len(chapters) + 1} ({format_timestamp(cur_start)})"
            cur_indices = [idx]
        else:
            cur_indices.append(idx)

    if cur_indices:
        chapters.append(
            {
                "title": cur_title,
                "start_sec": cur_start,
                "end_sec": segments[-1].end_sec,
                "segment_indices": list(cur_indices),
            }
        )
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
    """Chuyển đổi danh sách phân đoạn gỡ băng thành `CanonicalDocument` chuẩn hóa sẵn sàng xuất Word/PDF/PPTX."""
    chapters = segment_transcript_chapters(segments)
    speakers = sorted({s.speaker for s in segments if s.speaker})
    blocks: List[DocBlock] = []

    meta_summary = (
        f"Thời lượng: {format_timestamp(duration_sec)} · "
        f"Số phân đoạn: {len(segments)} · "
        f"Diễn giả: {', '.join(speakers) if speakers else 'Chưa phân tách'} · "
        f"Động cơ: {engine_used}"
    )
    blocks.append(DocBlock(block_type=BlockType.CALLOUT, callout_kind="note", text=meta_summary))

    for ch in chapters:
        blocks.append(DocBlock(block_type=BlockType.HEADING_2, text=ch["title"]))
        ch_segs = [segments[i] for i in ch["segment_indices"]]

        if merge_consecutive_speaker:
            grouped: List[TranscriptSegment] = []
            for s in ch_segs:
                if grouped and grouped[-1].speaker == s.speaker and (s.start_sec - grouped[-1].end_sec) <= 4.0 and len(grouped[-1].text) < 420:
                    grouped[-1] = TranscriptSegment(
                        start_sec=grouped[-1].start_sec,
                        end_sec=s.end_sec,
                        text=f"{grouped[-1].text} {s.text}".strip(),
                        speaker=s.speaker,
                        confidence=round((grouped[-1].confidence + s.confidence) / 2.0, 2),
                        language=s.language,
                        slide_asset_id=grouped[-1].slide_asset_id or s.slide_asset_id,
                    )
                else:
                    grouped.append(s)
        else:
            grouped = list(ch_segs)

        for seg in grouped:
            blocks.append(
                DocBlock(
                    block_type=BlockType.TRANSCRIPT_TURN,
                    text=seg.text,
                    speaker=seg.speaker or "Diễn giả",
                    timestamp_start=seg.start_sec,
                    timestamp_end=seg.end_sec,
                    confidence_avg=seg.confidence,
                )
            )

    doc = CanonicalDocument(
        metadata=DocumentMetadata(
            title=title,
            subtitle="Biên bản gỡ băng & chuẩn hóa học thuật KAS Digitizer Studio",
            language=language,
            source_path=source_path,
            source_type="audio_transcript",
            pipeline_used=f"asr:{engine_used}",
            extra={"duration_sec": duration_sec, "speakers": speakers, "chapter_count": len(chapters)},
        ),
        blocks=blocks,
        transcript_segments=list(segments),
    )
    doc, _ = normalize_document(doc, mode="asr", remove_asr_fillers=remove_fillers)
    return doc


def _transcribe_faster_whisper(audio_path: Path, *, language: Optional[str], model_size: str) -> Tuple[List[TranscriptSegment], str, float]:
    from faster_whisper import WhisperModel  # type: ignore

    model = WhisperModel(model_size, device="auto", compute_type="int8")
    raw_segs, info = model.transcribe(str(audio_path), language=language or None, vad_filter=True)
    segs: List[TranscriptSegment] = []
    for s in raw_segs:
        txt = str(getattr(s, "text", "") or "").strip()
        if txt:
            segs.append(
                TranscriptSegment(
                    start_sec=round(float(getattr(s, "start", 0.0)), 2),
                    end_sec=round(float(getattr(s, "end", 0.0)), 2),
                    text=txt,
                    confidence=90.0,
                    language=str(getattr(info, "language", "") or language or "vi"),
                )
            )
    det_lang = str(getattr(info, "language", "") or language or "vi")
    dur = round(float(getattr(info, "duration", 0.0) or 0.0), 2)
    return segs, det_lang, dur


def _transcribe_openai_api(audio_path: Path, *, language: Optional[str]) -> Tuple[List[TranscriptSegment], str, float]:
    api_key = os.environ.get("OPENAI_API_KEY") or ""
    if not api_key:
        raise RuntimeError("Chưa cấu hình OPENAI_API_KEY để gọi OpenAI Whisper API.")
    base = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.environ.get("KAS_OPENAI_ASR_MODEL", "whisper-1")
    boundary = f"----KASBoundary{uuid.uuid4().hex}"
    fields = [("model", model), ("response_format", "verbose_json")]
    if language:
        fields.append(("language", language))

    parts: List[bytes] = []
    for k, v in fields:
        parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode("utf-8"))
    parts.append(
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{audio_path.name}\"\r\n"
        f"Content-Type: application/octet-stream\r\n\r\n".encode("utf-8")
        + audio_path.read_bytes()
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    body = b"".join(parts)
    req = urllib.request.Request(
        f"{base}/audio/transcriptions",
        data=body,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=180) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    segs: List[TranscriptSegment] = []
    for item in data.get("segments") or []:
        txt = str(item.get("text") or "").strip()
        if txt:
            segs.append(
                TranscriptSegment(
                    start_sec=round(float(item.get("start") or 0.0), 2),
                    end_sec=round(float(item.get("end") or 0.0), 2),
                    text=txt,
                    confidence=92.0,
                )
            )
    if not segs and data.get("text"):
        segs.append(TranscriptSegment(start_sec=0.0, end_sec=float(data.get("duration") or 0.0), text=str(data["text"]).strip()))
    return segs, str(data.get("language") or language or "vi"), round(float(data.get("duration") or 0.0), 2)


def _transcribe_gemini_audio(
    audio_path: Path,
    *,
    vision_client: Optional[VisionLLMClient] = None,
) -> List[TranscriptSegment]:
    client = vision_client or VisionLLMClient()
    res = client.transcribe_audio_gemini(audio_path, prompt=PROMPT_TRANSCRIBE_AUDIO)
    if not res.get("ok"):
        raise RuntimeError(str(res.get("error") or "Gemini Audio API thất bại."))
    raw = str(res["text"]).strip()
    # Trích JSON từ khối ```json ... ``` nếu mô hình bọc markdown
    m_json = re.search(r"```(?:json)?\s*([\{\[].*?[\}\]])\s*```", raw, re.S)
    cand = m_json.group(1) if m_json else raw
    try:
        parsed = json.loads(cand)
        items = parsed.get("segments") if isinstance(parsed, dict) else parsed
        if isinstance(items, list):
            segs: List[TranscriptSegment] = []
            for it in items:
                if isinstance(it, dict) and str(it.get("text") or "").strip():
                    st_val = it.get("start_sec")
                    if st_val is None:
                        st_val = it.get("start")
                    en_val = it.get("end_sec")
                    if en_val is None:
                        en_val = it.get("end")
                    segs.append(
                        TranscriptSegment(
                            start_sec=round(float(st_val or 0.0), 2),
                            end_sec=round(float(en_val or 0.0), 2),
                            speaker=str(it.get("speaker") or ""),
                            text=str(it.get("text") or "").strip(),
                            confidence=90.0,
                        )
                    )
            if segs:
                return segs
    except Exception:
        pass
    return [TranscriptSegment(start_sec=0.0, end_sec=0.0, text=raw, confidence=85.0)]


def _is_audio_cloud_egress_allowed(allow_cloud_egress: bool) -> bool:
    if allow_cloud_egress:
        return True
    for env_name in ("KAS_ALLOW_AUDIO_CLOUD_EGRESS", "KAS_ALLOW_CLOUD_EGRESS"):
        if os.environ.get(env_name, "").strip().lower() in ("1", "true", "yes", "on"):
            return True
    return False


def build_whisper_cli_command(
    binary_path: str,
    audio_path: Path,
    out_dir: Path,
    *,
    language: Optional[str] = None,
    model_path: Optional[str] = None,
) -> Tuple[List[str], Optional[str]]:
    """Sinh lệnh đúng cờ cho cả `whisper-cli` (`whisper.cpp`) lẫn `whisper` (`openai-whisper`)."""
    bin_name = Path(binary_path).name.lower()
    is_whisper_cpp = bin_name in {"whisper-cli", "whisper-cli.exe", "whisper-cpp", "whisper-cpp.exe"} or "whisper-cli" in bin_name
    if is_whisper_cpp:
        resolved_model = (model_path or os.environ.get("KAS_WHISPER_CPP_MODEL") or "").strip()
        if not resolved_model or not Path(resolved_model).is_file():
            return (
                [],
                "Phát hiện `whisper-cli` (whisper.cpp) nhưng chưa chỉ định tệp mô hình GGML/GGUF (`KAS_WHISPER_CPP_MODEL`).",
            )
        cmd = [
            binary_path,
            "-m",
            resolved_model,
            "-f",
            str(audio_path),
            "-osrt",
            "-of",
            str(out_dir / "transcript"),
        ]
        if language:
            cmd.extend(["-l", language])
        return cmd, None

    # Python `openai-whisper` CLI
    cmd = [
        binary_path,
        str(audio_path),
        "--output_format",
        "srt",
        "--output_dir",
        str(out_dir),
    ]
    if language:
        cmd.extend(["--language", language])
    return cmd, None


def _try_pyannote_diarization(
    audio_path: Path,
    segments: List[TranscriptSegment],
    *,
    num_speakers: Optional[int] = None,
) -> Tuple[List[TranscriptSegment], bool]:
    """Thử phân tách diễn giả bằng `pyannote.audio` nếu đã cài đặt & cấu hình token; fallback an toàn nếu chưa có."""
    if not segments or not has_python_module("pyannote.audio"):
        return segments, False
    token = (os.environ.get("KAS_PYANNOTE_TOKEN") or os.environ.get("HF_TOKEN") or "").strip()
    if not token:
        return segments, False
    try:
        from pyannote.audio import Pipeline  # type: ignore

        pipeline = Pipeline.from_pretrained("pyannote/speaker-diarization-3.1", use_auth_token=token)
        diar_kwargs: Dict[str, Any] = {}
        if num_speakers and num_speakers > 0:
            diar_kwargs["num_speakers"] = int(num_speakers)
        diarization = pipeline(str(audio_path), **diar_kwargs)
        turns: List[Tuple[float, float, str]] = [
            (float(turn.start), float(turn.end), str(spk))
            for turn, _, spk in diarization.itertracks(yield_label=True)
        ]
        if not turns:
            return segments, False
        updated = [TranscriptSegment(**s.to_dict()) for s in segments]
        for seg in updated:
            best_spk = ""
            best_overlap = 0.0
            for t_start, t_end, spk in turns:
                overlap = max(0.0, min(seg.end_sec, t_end) - max(seg.start_sec, t_start))
                if overlap > best_overlap:
                    best_overlap = overlap
                    best_spk = spk
            if best_spk:
                seg.speaker = best_spk
        return updated, True
    except Exception:
        return segments, False


def transcribe_audio_file(
    source_path: Path,
    *,
    title: str = "",
    engine: str = "auto",  # auto | faster_whisper | whisper_cli | openai_api | gemini_audio | subtitle
    language: Optional[str] = "vi",
    model_size: str = "small",
    diarize: bool = True,
    num_speakers: Optional[int] = None,
    speaker_map: Optional[Dict[str, str]] = None,
    denoise: bool = False,
    remove_fillers: bool = False,
    max_chunk_sec: float = 600.0,
    max_api_bytes: int = 18 * 1024 * 1024,
    vision_client: Optional[VisionLLMClient] = None,
    allow_cloud_egress: bool = False,
    whisper_model_path: Optional[str] = None,
) -> Tuple[CanonicalDocument, TranscriptionResult]:
    """Gỡ băng trọn gói tệp âm thanh/video hoặc chuẩn hóa phụ đề `.srt`/`.vtt` → `(CanonicalDocument, TranscriptionResult)`."""
    p = Path(source_path).resolve()
    warnings: List[str] = []

    if p.suffix.lower() in {".srt", ".vtt"}:
        sub_segs = parse_srt_or_vtt(p.read_text(encoding="utf-8", errors="replace"))
        dur = max((s.end_sec for s in sub_segs), default=0.0)
        if diarize:
            sub_segs = diarize_segments(sub_segs, num_speakers=num_speakers, speaker_map=speaker_map)
        tr = TranscriptionResult(
            source_path=str(p),
            engine_used=f"subtitle_{p.suffix.lstrip('.').lower()}",
            language=language or "vi",
            duration_sec=dur,
            speakers_detected=sorted({s.speaker for s in sub_segs if s.speaker}),
            segments=sub_segs,
            chapters=segment_transcript_chapters(sub_segs),
        )
        doc = segments_to_canonical_document(
            sub_segs,
            title=title or p.stem,
            source_path=str(p),
            language=tr.language,
            engine_used=tr.engine_used,
            duration_sec=dur,
            remove_fillers=remove_fillers,
        )
        return doc, tr

    analysis = analyze_audio_file(p)
    dur = analysis.duration_sec
    cloud_allowed = _is_audio_cloud_egress_allowed(allow_cloud_egress)

    chosen = engine.lower().strip()
    if chosen == "auto":
        if has_python_module("faster_whisper"):
            chosen = "faster_whisper"
        elif find_cli_tool("whisper-cli") or find_cli_tool("whisper"):
            chosen = "whisper_cli"
        elif cloud_allowed and os.environ.get("OPENAI_API_KEY"):
            chosen = "openai_api"
        elif cloud_allowed and (
            (vision_client and vision_client.is_configured())
            or os.environ.get("GEMINI_API_KEY")
            or os.environ.get("GOOGLE_API_KEY")
        ):
            chosen = "gemini_audio"
        else:
            chosen = "vad_only"

    work_audio = p
    tmp_dir: Optional[Path] = None
    if denoise and find_cli_tool("ffmpeg"):
        tmp_dir = Path(tempfile.mkdtemp(prefix="kas_asr_"))
        work_audio = prepare_speech_wav(p, tmp_dir / "speech_16k.wav", denoise=True)

    segs: List[TranscriptSegment] = []
    det_lang = language or "vi"
    eng_label = chosen

    def _prepare_api_chunks(audio_file: Path) -> List[Tuple[float, Path]]:
        nonlocal tmp_dir
        file_sz = audio_file.stat().st_size if audio_file.is_file() else 0
        need_chunk = (dur > max_chunk_sec > 0) or (file_sz > max_api_bytes > 0)
        if not need_chunk:
            return [(0.0, audio_file)]
        ranges = plan_audio_chunks(analysis.speech_intervals, dur, max_chunk_sec=max_chunk_sec)
        if len(ranges) <= 1:
            return [(0.0, audio_file)]
        if tmp_dir is None:
            tmp_dir = Path(tempfile.mkdtemp(prefix="kas_asr_"))
        return slice_audio_chunks(audio_file, ranges, tmp_dir / "chunks")

    try:
        if chosen == "faster_whisper" and has_python_module("faster_whisper"):
            segs, det_lang, w_dur = _transcribe_faster_whisper(work_audio, language=language, model_size=model_size)
            dur = dur or w_dur
            eng_label = f"faster-whisper({model_size})"
        elif chosen == "whisper_cli" and (find_cli_tool("whisper-cli") or find_cli_tool("whisper")):
            wbin = find_cli_tool("whisper-cli") or find_cli_tool("whisper") or "whisper"
            out_tmp = Path(tempfile.mkdtemp(prefix="kas_wcli_"))
            try:
                cmd, cmd_warn = build_whisper_cli_command(
                    wbin,
                    work_audio,
                    out_tmp,
                    language=language,
                    model_path=whisper_model_path,
                )
                if cmd_warn:
                    warnings.append(cmd_warn)
                elif cmd:
                    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
                    srts = sorted(out_tmp.glob("*.srt"))
                    if srts:
                        segs = parse_srt_or_vtt(srts[0].read_text(encoding="utf-8", errors="replace"))
                    elif proc.returncode != 0:
                        warnings.append(f"whisper_cli thoát với mã {proc.returncode}.")
            finally:
                shutil.rmtree(out_tmp, ignore_errors=True)
        elif chosen == "openai_api":
            chunk_files = _prepare_api_chunks(work_audio)
            for offset_s, cf in chunk_files:
                c_segs, c_lang, c_dur = _transcribe_openai_api(cf, language=language)
                det_lang = c_lang or det_lang
                for sg in c_segs:
                    sg.start_sec = round(sg.start_sec + offset_s, 2)
                    sg.end_sec = round(sg.end_sec + offset_s, 2)
                    segs.append(sg)
                dur = max(dur, offset_s + c_dur)
            eng_label = f"openai_whisper_api({len(chunk_files)}ch)" if len(chunk_files) > 1 else "openai_whisper_api"
        elif chosen == "gemini_audio":
            chunk_files = _prepare_api_chunks(work_audio)
            for offset_s, cf in chunk_files:
                c_segs = _transcribe_gemini_audio(cf, vision_client=vision_client)
                for sg in c_segs:
                    sg.start_sec = round(sg.start_sec + offset_s, 2)
                    sg.end_sec = round(sg.end_sec + offset_s, 2)
                    segs.append(sg)
            eng_label = f"gemini_audio({len(chunk_files)}ch)" if len(chunk_files) > 1 else "gemini_audio"
        else:
            eng_label = "vad_only"
            warnings.append(
                "Chưa cài động cơ gỡ băng cục bộ (`faster-whisper`, `whisper-cli`) và đang tắt cloud egress mặc định (ADR-004). "
                "Đã chạy phân tích VAD để đánh dấu các mốc tiếng nói."
            )
            for idx, iv in enumerate(analysis.speech_intervals, 1):
                segs.append(
                    TranscriptSegment(
                        start_sec=iv.start_sec,
                        end_sec=iv.end_sec,
                        text=f"[Đoạn tiếng nói #{idx} — {format_timestamp(iv.start_sec)} → {format_timestamp(iv.end_sec)}, cần gỡ băng]",
                        confidence=0.0,
                    )
                )
    finally:
        if tmp_dir is not None:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    if diarize and segs:
        segs, used_pyannote = _try_pyannote_diarization(p, segs, num_speakers=num_speakers)
        segs = diarize_segments(segs, num_speakers=num_speakers, speaker_map=speaker_map)
        if used_pyannote:
            eng_label = f"{eng_label}+pyannote"

    chapters = segment_transcript_chapters(segs)
    speakers = sorted({s.speaker for s in segs if s.speaker})
    tr = TranscriptionResult(
        source_path=str(p),
        engine_used=eng_label,
        language=det_lang,
        duration_sec=dur,
        speakers_detected=speakers,
        segments=segs,
        chapters=chapters,
        warnings=warnings,
    )
    doc = segments_to_canonical_document(
        segs,
        title=title or p.stem,
        source_path=str(p),
        language=det_lang,
        engine_used=eng_label,
        duration_sec=dur,
        remove_fillers=remove_fillers,
    )
    return doc, tr
