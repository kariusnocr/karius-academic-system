"""Thin OCR Facade (`< 150 LOC`, L3) re-exporting `ocr_backends` and `ocr_pipeline`."""

from __future__ import annotations

import subprocess

from karius_academic_system.studio.core.engines import find_cli_tool
from karius_academic_system.studio.vision.ocr_backends import (
    OCRBox,
    OCRPageResult,
    _run_easyocr_page,
    _run_paddleocr_page,
    _run_tesseract_page,
    enrich_equation_blocks,
    extract_document_with_docling,
    make_searchable_pdfa,
    ocr_image_file,
    ocr_pdf_pages,
    ocr_pil_image,
    ocrmypdf_available,
    parse_tesseract_tsv,
    recognize_formula_rapid_latex,
    reset_ocr_cache,
    resolve_tesseract_lang,
)
from karius_academic_system.studio.vision.ocr_pipeline import (
    _lines_to_blocks,
    detect_columns_and_sort_boxes,
    detect_table_blocks,
    is_equation_line,
    ocr_image_to_document,
    ocr_pdf_to_document,
    ocr_single_image,
    verify_low_confidence_blocks,
)

__all__ = [
    "OCRBox",
    "OCRPageResult",
    "_lines_to_blocks",
    "_run_easyocr_page",
    "_run_paddleocr_page",
    "_run_tesseract_page",
    "detect_columns_and_sort_boxes",
    "detect_table_blocks",
    "enrich_equation_blocks",
    "extract_document_with_docling",
    "find_cli_tool",
    "is_equation_line",
    "make_searchable_pdfa",
    "ocr_image_file",
    "ocr_image_to_document",
    "ocr_pdf_pages",
    "ocr_pdf_to_document",
    "ocr_pil_image",
    "ocr_single_image",
    "ocrmypdf_available",
    "parse_tesseract_tsv",
    "recognize_formula_rapid_latex",
    "reset_ocr_cache",
    "resolve_tesseract_lang",
    "subprocess",
    "verify_low_confidence_blocks",
]
