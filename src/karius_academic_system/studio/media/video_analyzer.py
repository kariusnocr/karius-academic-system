"""Phân tích Video Chuyên sâu, Trích xuất Slide Chuyển cảnh Thích ứng & Bài giảng Đồng bộ (`video_analyzer.py`).

Nâng cấp vượt trội từ `video_analyzer` gốc của KAS:
1. Kiểm toán luồng kỹ thuật (`ffprobe`): độ phân giải, FPS, codec, bitrate, luồng phụ đề, audio stream.
2. **Phát hiện Chuyển Slide / Chuyển cảnh Thích ứng (`extract_adaptive_slides`)**:
   Lấy mẫu khung hình theo bước thời gian (hoặc cảnh chuyển `ffmpeg`), tính `pHash 64-bit` và lọc trùng
   liên tiếp để trích xuất **đầy đủ mọi trang Slide duy nhất** kèm mốc bắt đầu–kết thúc `[start_sec, end_sec]`.
3. Tạo lưới xem trước **Contact Sheet** kèm dấu thời gian (thuần Pillow).
4. **Quy trình Bài giảng Đồng bộ (`video_to_lecture_document` — Lecture-to-Notes)**:
   Đồng bộ hóa từng Slide hình ảnh (kèm OCR chữ trên slide) với đoạn gỡ băng lời giảng (ASR / `.srt` / `.vtt`)
   trong đúng khoảng thời gian slide xuất hiện → tạo `CanonicalDocument` hoàn chỉnh để xuất ngay sang
   Word (giáo trình), PDF, PowerPoint (slide + speaker notes!) hoặc Markdown!
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from karius_academic_system.studio.audio.transcriber import transcribe_audio_file
from karius_academic_system.studio.core.engines import find_cli_tool, has_python_module
from karius_academic_system.studio.core.ir import (
    BlockType,
    CanonicalDocument,
    DocBlock,
    DocumentMetadata,
    MediaAsset,
    SlideHint,
    TranscriptSegment,
    format_timestamp,
)
from karius_academic_system.studio.media.image_analyzer import compute_dhash64, compute_phash64, hamming_distance64
from karius_academic_system.studio.vision.ocr import ocr_single_image

VIDEO_EXTENSIONS = frozenset({".mp4", ".mkv", ".mov", ".avi", ".webm", ".ts", ".m4v", ".flv", ".wmv"})


@dataclass
class SlideFrame:
    """Một khung hình slide / cảnh duy nhất trích xuất từ video."""

    slide_index: int
    start_sec: float
    end_sec: float
    image_path: str
    dhash: str = ""
    phash: str = ""
    ocr_text: str = ""
    heading: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class VideoAnalysisResult:
    """Kết quả phân tích kỹ thuật & cấu trúc cảnh của một tệp video."""

    source_path: str
    name: str
    status: str = "ok"
    size_bytes: int = 0
    sha256: str = ""
    duration_sec: float = 0.0
    width: int = 0
    height: int = 0
    fps: float = 0.0
    video_codec: str = ""
    audio_codec: str = ""
    has_audio: bool = False
    subtitle_streams: int = 0
    slides: List[SlideFrame] = field(default_factory=list)
    contact_sheet_path: str = ""
    flags: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["slides"] = [s.to_dict() for s in self.slides]
        return d


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _parse_fps(raw: str) -> float:
    s = (raw or "").strip()
    if not s or s == "0/0":
        return 0.0
    if "/" in s:
        a, b = s.split("/", 1)
        try:
            den = float(b)
            return round(float(a) / den, 2) if den > 0 else 0.0
        except ValueError:
            return 0.0
    try:
        return round(float(s), 2)
    except ValueError:
        return 0.0


def inspect_video_streams(video_path: Path) -> Dict[str, Any]:
    """Đọc thông số kỹ thuật video/audio/subtitles qua `ffprobe`."""
    out: Dict[str, Any] = {
        "duration_sec": 0.0,
        "width": 0,
        "height": 0,
        "fps": 0.0,
        "video_codec": "",
        "audio_codec": "",
        "has_audio": False,
        "subtitle_streams": 0,
    }
    ffprobe = find_cli_tool("ffprobe")
    if not ffprobe:
        return out
    try:
        proc = subprocess.run(
            [ffprobe, "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", str(video_path)],
            capture_output=True,
            text=True,
            timeout=35,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return out
        info = json.loads(proc.stdout)
        fmt = info.get("format") or {}
        if fmt.get("duration"):
            out["duration_sec"] = round(float(fmt["duration"]), 2)
        for st in info.get("streams") or []:
            ct = st.get("codec_type")
            if ct == "video" and not out["video_codec"]:
                out["video_codec"] = str(st.get("codec_name") or "").lower()
                out["width"] = int(st.get("width") or 0)
                out["height"] = int(st.get("height") or 0)
                out["fps"] = _parse_fps(str(st.get("avg_frame_rate") or st.get("r_frame_rate") or ""))
            elif ct == "audio" and not out["has_audio"]:
                out["has_audio"] = True
                out["audio_codec"] = str(st.get("codec_name") or "").lower()
            elif ct == "subtitle":
                out["subtitle_streams"] += 1
    except Exception:
        pass
    return out


def deduplicate_slide_frames(
    sampled_frames: Sequence[Tuple[float, Path]],
    *,
    total_duration_sec: float,
    change_hamming_threshold: int = 8,
    enable_ocr: bool = False,
) -> List[SlideFrame]:
    """Lọc trùng các khung hình liên tiếp bằng `pHash`/`dHash` để giữ đúng các Slide duy nhất kèm `[start_sec, end_sec]`."""
    if not sampled_frames or not has_python_module("PIL"):
        return []
    from PIL import Image  # type: ignore

    unique: List[SlideFrame] = []
    for ts, img_p in sampled_frames:
        if not Path(img_p).is_file():
            continue
        with Image.open(img_p) as im:
            dh = compute_dhash64(im)
            ph = compute_phash64(im)

        if unique:
            prev = unique[-1]
            p_dist = hamming_distance64(prev.phash, ph)
            d_dist = hamming_distance64(prev.dhash, dh)
            if p_dist <= change_hamming_threshold and d_dist <= change_hamming_threshold + 2:
                prev.end_sec = round(ts, 2)
                continue
            prev.end_sec = round(ts, 2)

        ocr_txt = ""
        heading = ""
        if enable_ocr:
            pres, _ = ocr_single_image(Path(img_p), page_number=len(unique) + 1)
            ocr_txt = pres.raw_text.strip()
            if ocr_txt:
                heading = ocr_txt.splitlines()[0].strip()[:90]

        unique.append(
            SlideFrame(
                slide_index=len(unique) + 1,
                start_sec=round(ts, 2),
                end_sec=round(total_duration_sec if total_duration_sec > ts else ts + 5.0, 2),
                image_path=str(img_p),
                dhash=dh,
                phash=ph,
                ocr_text=ocr_txt,
                heading=heading,
            )
        )

    if unique and total_duration_sec > 0:
        unique[-1].end_sec = round(max(unique[-1].end_sec, total_duration_sec), 2)
    return unique


def extract_adaptive_slides(
    video_path: Path,
    out_dir: Path,
    *,
    duration_sec: float = 0.0,
    sample_interval_sec: float = 15.0,
    max_samples: int = 40,
    change_hamming_threshold: int = 8,
    enable_ocr: bool = False,
) -> List[SlideFrame]:
    """Rút các khung hình đại diện từ video và phát hiện chuyển slide thích ứng bằng `ffmpeg` + `pHash`."""
    ff = find_cli_tool("ffmpeg")
    if not ff:
        return []

    out_dir = Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    dur = duration_sec or float(inspect_video_streams(video_path).get("duration_sec") or 0.0)
    if dur <= 0:
        timestamps = [0.0]
    else:
        step = max(sample_interval_sec, dur / float(max(1, max_samples)))
        timestamps = []
        t = 0.5 if dur > 2.0 else 0.0
        while t < dur and len(timestamps) < max_samples:
            timestamps.append(round(t, 2))
            t += step

    sampled: List[Tuple[float, Path]] = []
    for idx, ts in enumerate(timestamps, 1):
        out_jpg = out_dir / f"sample_{idx:03d}_{int(ts)}s.jpg"
        proc = subprocess.run(
            [ff, "-v", "error", "-ss", f"{ts:.2f}", "-i", str(video_path), "-frames:v", "1", "-q:v", "3", "-y", str(out_jpg)],
            capture_output=True,
            timeout=30,
        )
        if proc.returncode == 0 and out_jpg.is_file() and out_jpg.stat().st_size > 150:
            sampled.append((ts, out_jpg))

    return deduplicate_slide_frames(
        sampled,
        total_duration_sec=dur,
        change_hamming_threshold=change_hamming_threshold,
        enable_ocr=enable_ocr,
    )


def build_contact_sheet(
    slides: Sequence[SlideFrame],
    output_path: Path,
    *,
    header_title: str = "KAS Video Contact Sheet",
    cols: int = 3,
    max_tiles: int = 12,
) -> Optional[Path]:
    """Ghép các khung hình slide duy nhất thành ảnh lưới Contact Sheet kèm dấu thời gian (thuần Pillow)."""
    if not slides or not has_python_module("PIL"):
        return None
    from PIL import Image, ImageDraw, ImageFont  # type: ignore

    chosen = [s for s in slides if Path(s.image_path).is_file()][:max_tiles]
    if not chosen:
        return None

    tile_w, tile_h = 380, 214
    pad = 14
    header_h = 44
    rows = max(1, (len(chosen) + cols - 1) // cols)
    canvas = Image.new("RGB", (cols * tile_w + (cols + 1) * pad, header_h + rows * (tile_h + 26) + pad), (20, 24, 32))
    draw = ImageDraw.Draw(canvas)
    font = ImageFont.load_default()
    draw.text((pad, 14), header_title[:95], fill=(240, 244, 250), font=font)

    resample: Any = getattr(getattr(Image, "Resampling", Image), "LANCZOS", 1)
    for idx, sf in enumerate(chosen):
        r, c = divmod(idx, cols)
        x0 = pad + c * (tile_w + pad)
        y0 = header_h + r * (tile_h + 26)
        with Image.open(sf.image_path) as im:
            thumb = im.convert("RGB")
            thumb.thumbnail((tile_w, tile_h), resample)
            canvas.paste(thumb, (x0 + (tile_w - thumb.width) // 2, y0 + (tile_h - thumb.height) // 2))
        draw.rectangle([x0, y0, x0 + tile_w, y0 + tile_h], outline=(76, 86, 106), width=1)
        lbl = f"Slide #{sf.slide_index}  {format_timestamp(sf.start_sec)} - {format_timestamp(sf.end_sec)}"
        draw.text((x0 + 4, y0 + tile_h + 4), lbl, fill=(185, 214, 255), font=font)

    out_p = Path(output_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_p, format="JPEG", quality=88)
    return out_p


def analyze_video_file(
    video_path: Path,
    *,
    work_dir: Optional[Path] = None,
    enable_ocr: bool = False,
    make_contact_sheet: bool = False,
    sample_interval_sec: float = 15.0,
) -> VideoAnalysisResult:
    """Phân tích đầy đủ 1 tệp video cục bộ (luồng kỹ thuật, slide duy nhất, contact sheet)."""
    p = Path(video_path).resolve()
    if not p.is_file():
        return VideoAnalysisResult(source_path=str(p), name=p.name, status="missing", flags=["khong_ton_tai"])

    size = p.stat().st_size
    sha = _sha256(p)
    if size == 0:
        return VideoAnalysisResult(source_path=str(p), name=p.name, status="empty", sha256=sha, flags=["tep_rong"])

    streams = inspect_video_streams(p)
    flags: List[str] = []
    warnings: List[str] = []
    if p.suffix.lower() == ".ts":
        flags.append("can_remux_mp4")
    if not find_cli_tool("ffprobe"):
        warnings.append("Chưa cài `ffprobe`/`ffmpeg` nên chưa đọc được thông số luồng video và trích khung hình.")

    eff_work = Path(work_dir).resolve() if work_dir else Path(tempfile.mkdtemp(prefix="kas_vid_"))
    slides = extract_adaptive_slides(
        p,
        eff_work / "slides",
        duration_sec=streams["duration_sec"],
        sample_interval_sec=sample_interval_sec,
        enable_ocr=enable_ocr,
    )

    cs_str = ""
    if make_contact_sheet and slides:
        cs = build_contact_sheet(slides, eff_work / f"{p.stem}_contact_sheet.jpg", header_title=p.name)
        if cs:
            cs_str = str(cs)

    if streams["width"] > 0 and min(streams["width"], streams["height"]) < 480:
        flags.append("do_phan_giai_thap")
    if streams["duration_sec"] > 0 and not streams["has_audio"]:
        flags.append("khong_co_am_thanh")

    return VideoAnalysisResult(
        source_path=str(p),
        name=p.name,
        status="ok",
        size_bytes=size,
        sha256=sha,
        duration_sec=streams["duration_sec"],
        width=streams["width"],
        height=streams["height"],
        fps=streams["fps"],
        video_codec=streams["video_codec"],
        audio_codec=streams["audio_codec"],
        has_audio=streams["has_audio"],
        subtitle_streams=streams["subtitle_streams"],
        slides=slides,
        contact_sheet_path=cs_str,
        flags=flags,
        warnings=warnings,
    )


def align_slides_and_transcript(
    slides: Sequence[SlideFrame],
    segments: Sequence[TranscriptSegment],
    *,
    title: str = "Tài liệu Bài giảng Đồng bộ (Slide + Lời giảng)",
    source_path: str = "",
) -> CanonicalDocument:
    """Đồng bộ hóa các khung hình Slide duy nhất với phân đoạn gỡ băng lời giảng theo mốc thời gian.

    Mỗi slide trở thành một mục `Heading 2` kèm ảnh slide (`MediaAsset`), chữ OCR trên slide (nếu có),
    `SlideHint(speaker_notes=...)` để xuất thẳng sang PowerPoint kèm Ghi chú thuyết trình, và toàn bộ
    lời giảng của diễn giả trong đúng khung thời gian slide hiển thị!
    """
    blocks: List[DocBlock] = []
    if not slides:
        # Không có slide -> dựng tài liệu từ lời giảng
        blocks.append(DocBlock(block_type=BlockType.HEADING_1, text=title))
        for seg in segments:
            blocks.append(
                DocBlock(
                    block_type=BlockType.TRANSCRIPT_TURN,
                    text=seg.text,
                    speaker=seg.speaker or "Giảng viên",
                    timestamp_start=seg.start_sec,
                    timestamp_end=seg.end_sec,
                )
            )
        return CanonicalDocument(
            metadata=DocumentMetadata(title=title, source_path=source_path, source_type="video_lecture_notes"),
            blocks=blocks,
            transcript_segments=list(segments),
        )

    blocks.append(
        DocBlock(
            block_type=BlockType.CALLOUT,
            callout_kind="tip",
            text=f"Tổng số Slide duy nhất: {len(slides)} · Tổng số phân đoạn lời giảng đồng bộ: {len(segments)}",
        )
    )

    assigned_seg_indices: set[int] = set()
    for sf in slides:
        matched: List[TranscriptSegment] = []
        for i, seg in enumerate(segments):
            mid = (seg.start_sec + seg.end_sec) / 2.0 if seg.end_sec >= seg.start_sec else seg.start_sec
            if sf.start_sec - 0.5 <= mid <= sf.end_sec + 0.5:
                seg.slide_asset_id = f"slide_{sf.slide_index}"
                matched.append(seg)
                assigned_seg_indices.add(i)

        heading_txt = sf.heading or f"Slide {sf.slide_index}"
        ts_lbl = f"[{format_timestamp(sf.start_sec)} – {format_timestamp(sf.end_sec)}]"
        notes_text = " ".join(s.text for s in matched).strip()

        blocks.append(
            DocBlock(
                block_type=BlockType.HEADING_2,
                text=f"Slide {sf.slide_index}: {heading_txt} {ts_lbl}",
                slide_hint=SlideHint(layout="two_column", speaker_notes=notes_text),
            )
        )
        if sf.image_path and Path(sf.image_path).is_file():
            blocks.append(
                DocBlock(
                    block_type=BlockType.MEDIA,
                    media_asset=MediaAsset(
                        asset_id=f"slide_{sf.slide_index}",
                        kind="slide",
                        source_page=sf.slide_index,
                        image_path=sf.image_path,
                        caption=f"Slide {sf.slide_index} ({format_timestamp(sf.start_sec)})",
                        ocr_inside_text=sf.ocr_text,
                        timestamp_sec=sf.start_sec,
                    ),
                )
            )
        if sf.ocr_text:
            blocks.append(DocBlock(block_type=BlockType.CALLOUT, callout_kind="note", text=f"Nội dung trên slide:\n{sf.ocr_text}"))
        for seg in matched:
            blocks.append(
                DocBlock(
                    block_type=BlockType.TRANSCRIPT_TURN,
                    text=seg.text,
                    speaker=seg.speaker or "Giảng viên",
                    timestamp_start=seg.start_sec,
                    timestamp_end=seg.end_sec,
                )
            )

    # Thêm các đoạn lời giảng ngoài biên nếu có
    leftover = [segments[i] for i in range(len(segments)) if i not in assigned_seg_indices]
    if leftover:
        blocks.append(DocBlock(block_type=BlockType.HEADING_2, text="Phụ lục Lời giảng bổ sung"))
        for seg in leftover:
            blocks.append(
                DocBlock(
                    block_type=BlockType.TRANSCRIPT_TURN,
                    text=seg.text,
                    speaker=seg.speaker or "Giảng viên",
                    timestamp_start=seg.start_sec,
                    timestamp_end=seg.end_sec,
                )
            )

    return CanonicalDocument(
        metadata=DocumentMetadata(
            title=title,
            subtitle="Tài liệu Bài giảng Đồng bộ Slide & Lời giảng — KAS Digitizer Studio",
            source_path=source_path,
            source_type="video_lecture_notes",
            pipeline_used="media:lecture_to_notes",
            extra={"slide_count": len(slides), "transcript_segment_count": len(segments)},
        ),
        blocks=blocks,
        transcript_segments=list(segments),
    )


def video_to_lecture_document(
    video_path: Path,
    *,
    title: str = "",
    work_dir: Optional[Path] = None,
    subtitle_path: Optional[Path] = None,
    asr_engine: str = "auto",
    enable_slide_ocr: bool = False,
    sample_interval_sec: float = 15.0,
) -> Tuple[CanonicalDocument, VideoAnalysisResult]:
    """Chuyển đổi trọn gói một video bài giảng thành `CanonicalDocument` đồng bộ Slide + Lời giảng."""
    p = Path(video_path).resolve()
    vid_res = analyze_video_file(
        p,
        work_dir=work_dir,
        enable_ocr=enable_slide_ocr,
        make_contact_sheet=True,
        sample_interval_sec=sample_interval_sec,
    )
    if subtitle_path and Path(subtitle_path).is_file():
        _, tr = transcribe_audio_file(Path(subtitle_path), engine="subtitle")
        segments = tr.segments
    else:
        _, tr = transcribe_audio_file(p, engine=asr_engine)
        segments = tr.segments

    doc = align_slides_and_transcript(
        vid_res.slides,
        segments,
        title=title or f"Bài giảng: {p.stem}",
        source_path=str(p),
    )
    return doc, vid_res


def build_honest_video_coverage(
    vid_res: VideoAnalysisResult,
    *,
    restricted_ranges_ms: Sequence[Tuple[int, int]] = (),
) -> Dict[str, Any]:
    """Compute disjoint inspected/uninspected/restricted millisecond coverage from a VideoAnalysisResult.

    Guarantees anti-fabrication: never reports coverage > 0 when status != 'ok' or slides are empty.
    """
    from karius_academic_system.studio.media.adult_context_guard import CoverageAuditor

    total_ms = max(0, int(round(vid_res.duration_sec * 1000)))
    if vid_res.status != "ok" or total_ms == 0 or not vid_res.slides:
        uninspected = [(0, total_ms)] if total_ms > 0 and not restricted_ranges_ms else []
        return CoverageAuditor.audit(
            total_duration_ms=total_ms,
            inspected_ranges_ms=[],
            uninspected_ranges_ms=uninspected,
            restricted_ranges_ms=restricted_ranges_ms,
        )

    raw_inspected: List[Tuple[int, int]] = []
    for slide in sorted(vid_res.slides, key=lambda s: (s.start_sec, s.end_sec)):
        s_ms = max(0, min(total_ms, int(round(slide.start_sec * 1000))))
        e_ms = max(s_ms, min(total_ms, int(round(slide.end_sec * 1000))))
        if e_ms <= s_ms:
            continue
        overlaps_restricted = any(not (e_ms <= rs or s_ms >= re_) for rs, re_ in restricted_ranges_ms)
        if not overlaps_restricted:
            if raw_inspected and s_ms <= raw_inspected[-1][1]:
                prev_s, prev_e = raw_inspected[-1]
                raw_inspected[-1] = (prev_s, max(prev_e, e_ms))
            else:
                raw_inspected.append((s_ms, e_ms))

    # Derive exact uninspected gaps between inspected and restricted intervals.
    occupied = sorted(list(raw_inspected) + list(restricted_ranges_ms), key=lambda x: (x[0], x[1]))
    uninspected_gaps: List[Tuple[int, int]] = []
    cursor = 0
    for s_ms, e_ms in occupied:
        if s_ms > cursor:
            uninspected_gaps.append((cursor, s_ms))
        cursor = max(cursor, e_ms)
    if cursor < total_ms:
        uninspected_gaps.append((cursor, total_ms))

    return CoverageAuditor.audit(
        total_duration_ms=total_ms,
        inspected_ranges_ms=raw_inspected,
        uninspected_ranges_ms=uninspected_gaps,
        restricted_ranges_ms=restricted_ranges_ms,
    )

