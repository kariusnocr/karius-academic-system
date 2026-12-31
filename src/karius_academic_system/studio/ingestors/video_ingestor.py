"""Video Ingestor with FFmpeg Audio Track Extraction & Scene Keyframes (`studio/ingestors/video_ingestor.py`, L3)."""

from __future__ import annotations

import contextlib
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, FrozenSet, List, Optional, Tuple

from karius_academic_system.studio.audio.profiles import AudioGenreProfile, resolve_audio_genre_profile
from karius_academic_system.studio.audio.transcriber import probe_audio_file, transcribe_audio_with_profile
from karius_academic_system.studio.core.engines import find_cli_tool
from karius_academic_system.studio.core.ir import (
    BlockType,
    CanonicalDocument,
    DocBlock,
    DocumentMetadata,
    MediaAsset,
    format_timestamp,
)
from karius_academic_system.studio.ingestors.universal_ingestor import TimeROI

VIDEO_EXTENSIONS: FrozenSet[str] = frozenset({".mp4", ".mkv", ".mov", ".webm", ".avi", ".m4v", ".ts", ".flv", ".wmv"})
_PTS_TIME_RE = re.compile(r"pts_time:(\d+(?:\.\d+)?)")


def _probe_video_metadata(video_path: Path) -> Dict[str, Any]:
    p = Path(video_path).resolve()
    am = probe_audio_file(p).to_dict()
    meta: Dict[str, Any] = {
        "source_path": str(p), "ext": p.suffix.lower(), "size_bytes": p.stat().st_size if p.is_file() else 0,
        "duration_sec": float(am.get("duration_sec") or 0.0), "audio_codec": str(am.get("codec") or ""),
        "sample_rate_hz": int(am.get("sample_rate_hz") or 0), "channels": int(am.get("channels") or 0),
        "video_codec": "", "width": 0, "height": 0, "has_audio_stream": bool(am.get("codec")),
    }
    if p.is_file() and (ffprobe := find_cli_tool("ffprobe")):
        with contextlib.suppress(Exception):
            proc = subprocess.run([ffprobe, "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", str(p)], capture_output=True, text=True, timeout=30)
            if proc.returncode == 0 and proc.stdout.strip():
                data = json.loads(proc.stdout)
                if dur_raw := (data.get("format") or {}).get("duration"):
                    meta["duration_sec"] = round(float(dur_raw), 2)
                for st in data.get("streams") or []:
                    if st.get("codec_type") == "video" and not meta["video_codec"]:
                        meta.update(video_codec=str(st.get("codec_name") or "").lower(), width=int(st.get("width") or 0), height=int(st.get("height") or 0))
                    elif st.get("codec_type") == "audio":
                        meta["has_audio_stream"] = True
    return meta


def _roi_ffmpeg_args(time_roi: Optional[TimeROI]) -> Tuple[List[str], float]:
    if time_roi is None or not time_roi.is_active:
        return [], 0.0
    args: List[str] = []
    offset = float(time_roi.start_sec) if time_roi.start_sec is not None else 0.0
    if time_roi.start_sec is not None:
        args.extend(["-ss", f"{offset:.3f}"])
    if time_roi.end_sec is not None:
        args.extend(["-t", f"{max(0.1, float(time_roi.end_sec) - offset):.3f}"])
    return args, offset


def _extract_keyframes(
    ffmpeg_bin: str, video_path: Path, kf_dir: Path, *, scene_threshold: float, roi_args: List[str], roi_offset: float
) -> List[Tuple[Path, float]]:
    kf_dir.mkdir(parents=True, exist_ok=True)
    vf_expr = f"select='gt(scene,{max(0.05, min(0.95, float(scene_threshold))):.3f})',showinfo"
    cmd = [ffmpeg_bin, "-v", "info", "-y", *roi_args, "-i", str(video_path), "-vf", vf_expr, "-vsync", "vfr", str(kf_dir / "keyframe_%04d.jpg")]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    except Exception:
        return []
    files = sorted(kf_dir.glob("keyframe_*.jpg"))
    pts_vals = [round(float(m.group(1)) + roi_offset, 2) for m in _PTS_TIME_RE.finditer(proc.stderr or "")]
    return [(f, pts_vals[i] if i < len(pts_vals) else round(roi_offset + float(i), 2)) for i, f in enumerate(files)]


def _build_metadata_only_video_doc(
    p: Path, title: str, video_meta: Dict[str, Any], profile: AudioGenreProfile, time_roi: Optional[TimeROI], warnings: List[str]
) -> Tuple[CanonicalDocument, Dict[str, Any]]:
    dur = float(video_meta.get("duration_sec") or 0.0)
    roi_note = (
        f" · ROI: {time_roi.start_sec or 0.0:.1f}s..{time_roi.end_sec:.1f}s"
        if (time_roi and time_roi.end_sec is not None)
        else (f" · ROI từ {time_roi.start_sec:.1f}s" if (time_roi and time_roi.start_sec is not None) else "")
    )
    summary = f"Tệp video: {p.name} · Thời lượng: {format_timestamp(dur)} · Dung lượng: {video_meta.get('size_bytes', 0)} bytes{roi_note} · Hồ sơ âm thanh: {profile.genre}."
    blocks = [DocBlock(BlockType.CALLOUT, callout_kind="note", text=summary), *(DocBlock(BlockType.CALLOUT, callout_kind="warning", text=w) for w in warnings)]
    doc = CanonicalDocument(
        metadata=DocumentMetadata(
            title=title or p.stem, source_path=str(p), source_type="video", pipeline_used="video:metadata_only",
            extra={"video_info": video_meta, "genre_profile": profile.genre, "time_roi": time_roi.to_dict() if time_roi else None, "keyframes": [], "warnings": list(warnings)},
        ),
        blocks=blocks,
    )
    return doc, {"ok": True, "mode": "metadata_only", "ffmpeg_available": False, "video_info": video_meta, "keyframes": [], "warnings": list(warnings)}


def _shift_doc_timestamps(doc: CanonicalDocument, offset: float) -> None:
    if offset <= 0.0:
        return
    for seg in doc.transcript_segments:
        seg.start_sec, seg.end_sec = round(seg.start_sec + offset, 2), round(seg.end_sec + offset, 2)
    for b in doc.blocks:
        if b.timestamp_start is not None:
            b.timestamp_start = round(b.timestamp_start + offset, 2)
        if b.timestamp_end is not None:
            b.timestamp_end = round(b.timestamp_end + offset, 2)


def ingest_video_to_canonical(
    video_path: Path,
    *,
    audio_profile: Optional[AudioGenreProfile] = None,
    extract_slide_keyframes: bool = True,
    scene_threshold: float = 0.32,
    time_roi: Optional[TimeROI] = None,
    title: str = "",
    engine: str = "auto",
    work_dir: Optional[Path] = None,
) -> Tuple[CanonicalDocument, Dict[str, Any]]:
    """Ingest a video file into `(CanonicalDocument, report)` via FFmpeg audio + keyframes or safe metadata fallback."""
    p = Path(video_path).resolve()
    profile = audio_profile if audio_profile is not None else resolve_audio_genre_profile("lecture")
    video_meta = _probe_video_metadata(p)
    warnings: List[str] = []

    if not p.is_file():
        warnings.append(f"Không tìm thấy tệp video: {p}")
        return _build_metadata_only_video_doc(p, title, video_meta, profile, time_roi, warnings)

    ffmpeg_bin = find_cli_tool("ffmpeg")
    if not ffmpeg_bin:
        warnings.append("Chưa tìm thấy `ffmpeg` trong PATH; trả về hồ sơ siêu dữ liệu video an toàn (metadata-only).")
        return _build_metadata_only_video_doc(p, title, video_meta, profile, time_roi, warnings)

    roi_args, roi_offset = _roi_ffmpeg_args(time_roi)
    own_tmp = Path(tempfile.mkdtemp(prefix="kas_vid_audio_"))
    extracted_wav = own_tmp / f"{p.stem}_track.wav"
    try:
        proc = subprocess.run([ffmpeg_bin, "-v", "error", "-y", *roi_args, "-i", str(p), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(extracted_wav)], capture_output=True, text=True, timeout=300)
        if proc.returncode != 0 or not extracted_wav.is_file():
            warnings.append(f"FFmpeg không thể tách luồng âm thanh từ `{p.name}`: {(proc.stderr or '').strip()[:200]}")
            return _build_metadata_only_video_doc(p, title, video_meta, profile, time_roi, warnings)
        doc, tr = transcribe_audio_with_profile(extracted_wav, profile, engine=engine, title=title or p.stem)
        _shift_doc_timestamps(doc, roi_offset)
        warnings.extend(tr.warnings)
    finally:
        shutil.rmtree(own_tmp, ignore_errors=True)

    keyframes_info: List[Dict[str, Any]] = []
    if extract_slide_keyframes:
        kf_dir = (Path(work_dir).resolve() / "video_keyframes") if work_dir is not None else Path(tempfile.mkdtemp(prefix="kas_vid_kf_"))
        for idx, (kf_path, ts_sec) in enumerate(_extract_keyframes(ffmpeg_bin, p, kf_dir, scene_threshold=scene_threshold, roi_args=roi_args, roi_offset=roi_offset), 1):
            asset = MediaAsset(f"video_kf_{idx}", "slide_keyframe", source_page=idx, image_path=str(kf_path), caption=f"Khung hình chuyển cảnh {idx} ({format_timestamp(ts_sec)})", timestamp_sec=ts_sec)
            doc.blocks.append(DocBlock(BlockType.MEDIA, media_asset=asset, timestamp_start=ts_sec, source_page_start=idx, source_page_end=idx))
            keyframes_info.append({"asset_id": asset.asset_id, "image_path": str(kf_path), "timestamp_sec": ts_sec})

    doc.metadata.source_path, doc.metadata.source_type, doc.metadata.pipeline_used = str(p), "video", f"video:{tr.engine_used}"
    doc.metadata.extra.update({"video_info": video_meta, "time_roi": time_roi.to_dict() if time_roi else None, "keyframes": keyframes_info, "warnings": warnings})
    return doc, {
        "ok": True, "mode": "ffmpeg_transcribed", "ffmpeg_available": True, "engine_used": tr.engine_used,
        "video_info": video_meta, "keyframes": keyframes_info, "segment_count": len(doc.transcript_segments), "warnings": warnings,
    }


__all__ = ["VIDEO_EXTENSIONS", "ingest_video_to_canonical"]
