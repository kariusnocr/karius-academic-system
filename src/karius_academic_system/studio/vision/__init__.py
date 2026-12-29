"""Phân hệ Thị giác máy tính: Tiền xử lý ảnh, OCR đa động cơ, HTR chữ viết tay & Vision-LLM."""

from __future__ import annotations

from karius_academic_system.studio.vision.htr import (
    HTRLineResult,
    HTRPageResult,
    apply_review_corrections,
    estimate_handwriting_probability,
    extract_review_queue,
    recognize_handwriting,
)
from karius_academic_system.studio.vision.ocr import (
    OCRBox,
    OCRPageResult,
    detect_columns_and_sort_boxes,
    detect_table_blocks,
    is_equation_line,
    ocr_image_to_document,
    ocr_pdf_to_document,
    verify_low_confidence_blocks,
)
from karius_academic_system.studio.vision.preprocess import (
    PreprocessResult,
    deskew_image,
    estimate_skew_angle,
    extract_figure_regions,
    preprocess_document_image,
    remove_ruled_lines,
    segment_handwriting_lines,
)
from karius_academic_system.studio.vision.vision_llm import VisionLLMClient, VisionLLMConfig

__all__ = [
    "HTRLineResult",
    "HTRPageResult",
    "OCRBox",
    "OCRPageResult",
    "PreprocessResult",
    "VisionLLMClient",
    "VisionLLMConfig",
    "apply_review_corrections",
    "deskew_image",
    "detect_columns_and_sort_boxes",
    "detect_table_blocks",
    "estimate_handwriting_probability",
    "estimate_skew_angle",
    "extract_figure_regions",
    "extract_review_queue",
    "is_equation_line",
    "ocr_image_to_document",
    "ocr_pdf_to_document",
    "preprocess_document_image",
    "recognize_handwriting",
    "remove_ruled_lines",
    "segment_handwriting_lines",
    "verify_low_confidence_blocks",
]
