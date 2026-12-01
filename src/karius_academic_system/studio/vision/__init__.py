"""Phân hệ Thị giác máy tính: Tiền xử lý ảnh, OCR đa động cơ, HTR chữ viết tay & Vision-LLM."""

from __future__ import annotations

from karius_academic_system.studio.vision.htr import (
    HTRLineResult,
    HTRPageResult,
    estimate_handwriting_probability,
    recognize_handwriting,
)
from karius_academic_system.studio.vision.ocr import (
    OCRBox,
    OCRPageResult,
    detect_columns_and_sort_boxes,
    ocr_image_to_document,
    ocr_pdf_to_document,
)
from karius_academic_system.studio.vision.preprocess import (
    PreprocessResult,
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
    "detect_columns_and_sort_boxes",
    "estimate_handwriting_probability",
    "ocr_image_to_document",
    "ocr_pdf_to_document",
    "preprocess_document_image",
    "recognize_handwriting",
    "remove_ruled_lines",
    "segment_handwriting_lines",
]
