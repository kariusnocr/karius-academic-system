"""Bộ nạp Đa Phương Thức & Trang Web Không Giới Hạn cho KAS Digitizer Studio (ADR-020)."""

from karius_academic_system.studio.ingestors.universal_ingestor import (
    CODE_EXTENSIONS,
    STRUCTURED_TEXT_EXTENSIONS,
    TimeROI,
    UniversalProcessResult,
    detect_universal_kind,
    extract_eml_to_document,
    extract_rtf_text,
    extract_svg_text,
    extract_zip_archive_to_document,
    load_checkpoint_json,
    process_universal_content,
)
from karius_academic_system.studio.ingestors.web_ingestor import (
    WebExtractionResult,
    WebFetchResult,
    extract_web_content,
    fetch_web_url,
    ingest_web_to_canonical,
    is_web_url,
)

__all__ = [
    "CODE_EXTENSIONS",
    "STRUCTURED_TEXT_EXTENSIONS",
    "TimeROI",
    "UniversalProcessResult",
    "WebExtractionResult",
    "WebFetchResult",
    "detect_universal_kind",
    "extract_eml_to_document",
    "extract_rtf_text",
    "extract_svg_text",
    "extract_web_content",
    "extract_zip_archive_to_document",
    "fetch_web_url",
    "ingest_web_to_canonical",
    "is_web_url",
    "load_checkpoint_json",
    "process_universal_content",
]
