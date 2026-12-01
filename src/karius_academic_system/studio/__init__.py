"""KAS Digitizer Studio — Hệ thống Số hóa, Chuẩn hóa Đa phương thức & Xây dựng Tài liệu.

Gói độc lập (kiêm Plugin chuẩn `kas.plugins`) thiết kế cho Karius Academic System (KAS):
- Số hóa & chuẩn hóa dữ liệu: OCR đa động cơ, HTR chữ viết tay, Gỡ băng ghi âm + phân tách người nói,
  Phân tích Ảnh & Video chuyên sâu (bao gồm quy trình Bài giảng đồng bộ Slide + Audio).
- Xây dựng tài liệu đa định dạng từ JSON IR thống nhất (`CanonicalDocument`):
  Word (`.docx`), PDF (`.pdf` Unicode TTF & Searchable PDF), PowerPoint (`.pptx`),
  Markdown (`.md`), HTML5 (`.html`), Phụ đề (`.srt`, `.vtt`).
- Tương thích Windows 11 Smart App Control, Linux và Android (lõi thuần Python/OOXML không cần C-extension).
"""

from __future__ import annotations

__version__ = "0.1.0"

from karius_academic_system.studio.core.engines import detect_all_engines
from karius_academic_system.studio.core.ir import (
    BlockType,
    CanonicalDocument,
    DocBlock,
    DocumentMetadata,
    FootnoteItem,
    InlineRun,
    MediaAsset,
    QAReport,
    SlideHint,
    TableData,
    TranscriptSegment,
)

__all__ = [
    "__version__",
    "BlockType",
    "CanonicalDocument",
    "DocBlock",
    "DocumentMetadata",
    "FootnoteItem",
    "InlineRun",
    "MediaAsset",
    "QAReport",
    "SlideHint",
    "TableData",
    "TranscriptSegment",
    "detect_all_engines",
]
