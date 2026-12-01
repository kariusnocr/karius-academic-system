"""Phân hệ Phân tích Hình ảnh & Video nâng cao (pHash/dHash, EXIF, Slide-Change & Lecture-to-Notes)."""

from __future__ import annotations

from karius_academic_system.studio.media.image_analyzer import (
    ImageAnalysisResult,
    analyze_image_file,
    compute_dhash64,
    compute_phash64,
    find_visual_duplicates,
    hamming_distance64,
    images_report_to_document,
)
from karius_academic_system.studio.media.video_analyzer import (
    SlideFrame,
    VideoAnalysisResult,
    analyze_video_file,
    build_contact_sheet,
    extract_adaptive_slides,
    video_to_lecture_document,
)

__all__ = [
    "ImageAnalysisResult",
    "SlideFrame",
    "VideoAnalysisResult",
    "analyze_image_file",
    "analyze_video_file",
    "build_contact_sheet",
    "compute_dhash64",
    "compute_phash64",
    "extract_adaptive_slides",
    "find_visual_duplicates",
    "hamming_distance64",
    "images_report_to_document",
    "video_to_lecture_document",
]
