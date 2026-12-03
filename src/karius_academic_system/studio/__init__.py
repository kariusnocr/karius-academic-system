"""KAS Digitizer Studio v2 — Hệ thống Số hóa, Chuẩn hóa Đa phương thức, Batch/Cuốn chiếu & Xây dựng Tài liệu.

Phân hệ lõi tích hợp trực tiếp trong Karius Academic System (KAS v2.9.0):
- Số hóa & chuẩn hóa đa phương thức: OCR 2 cột/bảng/công thức + Hybrid Vision-LLM, HTR chữ viết tay
  kèm tẩy dòng kẻ + vòng lặp hậu kiểm & Từ điển cá nhân (`PersonalLexicon`), Gỡ băng ghi âm ASR +
  VAD Auto-Chunking + phân tách diễn giả, Phân tích Ảnh & Video (Lecture-to-Notes).
- Dự án Số hóa Hàng loạt & Sách Cuốn chiếu có Checkpoint/Resume (`StudioProjectManager`) hợp nhất với `digitizer/`.
- Xây dựng tài liệu thuần Python/OOXML từ JSON IR thống nhất (`CanonicalDocument`):
  Word (`.docx`), PDF (`.pdf` Unicode TTF & Searchable PDF), PowerPoint (`.pptx`), EPUB 3 (`.epub`),
  LaTeX (`.tex` + `.bib`), Markdown (`.md`), HTML5 (`.html`), Phụ đề (`.srt`, `.vtt`) và gói **KAS Second Brain**.
- Tương thích tuyệt đối Windows 11 Smart App Control và Android APK (lõi thuần Python/OOXML).
"""

from __future__ import annotations

__version__ = "2.9.0"

from karius_academic_system.studio.builders import (
    SUPPORTED_EXPORT_FORMATS,
    build_docx,
    build_epub,
    build_latex,
    build_pdf,
    build_pptx,
    export_document,
    export_to_second_brain,
)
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
from karius_academic_system.studio.core.normalizer import PersonalLexicon
from karius_academic_system.studio.pipelines.project import (
    StudioProject,
    StudioProjectManager,
    StudioTaskItem,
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
    "PersonalLexicon",
    "QAReport",
    "SUPPORTED_EXPORT_FORMATS",
    "SlideHint",
    "StudioProject",
    "StudioProjectManager",
    "StudioTaskItem",
    "TableData",
    "TranscriptSegment",
    "build_docx",
    "build_epub",
    "build_latex",
    "build_pdf",
    "build_pptx",
    "detect_all_engines",
    "export_document",
    "export_to_second_brain",
]
