"""Mô hình dữ liệu chuẩn hoá cho toàn bộ quy trình số hóa và chuyển đổi tài liệu."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class SourceProfile:
    """Hồ sơ phân tích tệp nguồn đầu vào."""

    source_path: str
    original_name: str
    detected_format: str
    mime_type: str = ""
    file_size_bytes: int = 0
    total_pages: int = 1
    languages_detected: List[str] = field(default_factory=lambda: ["vie", "eng"])
    has_embedded_toc: bool = False
    has_printed_toc: bool = False
    printed_toc_pages: List[int] = field(default_factory=list)
    non_linguistic_pages: List[int] = field(default_factory=list)
    watermark_patterns: List[str] = field(default_factory=list)
    recommended_pipeline: str = "ocr_academic_book"
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class TOCEntry:
    """Một mục trong Mục lục của tài liệu."""

    level: int  # 1 = Phần/Chương, 2 = Mục lớn (1., 2.), 3 = Tiểu mục
    title: str
    printed_page: Optional[int] = None
    pdf_page: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class MediaAsset:
    """Phương tiện phi ngôn ngữ được trích xuất (ảnh bìa, sơ đồ, hình vẽ, khung biểu)."""

    asset_id: str
    kind: str  # cover | figure | diagram | emblem | table_snapshot
    source_page: int
    image_path: str
    width_px: int
    height_px: int
    bbox: Optional[List[int]] = None
    caption: str = ""
    ocr_inside_text: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class TableData:
    """Cấu trúc bảng biểu trích xuất để dựng bảng Word gốc (`w:tbl`)."""

    table_id: str
    source_page: int
    rows: List[List[str]]
    caption: str = ""
    has_header: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class DocumentBlock:
    """Khối nội dung đã phân loại cấu trúc hình học & ngữ nghĩa."""

    block_type: str
    text: str = ""
    source_page_start: int = 1
    source_page_end: int = 1
    printed_page_start: Optional[int] = None
    italic: bool = False
    bold: bool = False
    media_asset: Optional[MediaAsset] = None
    table_data: Optional[TableData] = None
    confidence_avg: float = 100.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class UnitQAReport:
    """Báo cáo kiểm định chất lượng và toàn vẹn ký tự cho từng đơn vị nội dung."""

    unit_id: str
    pages_expected: int
    pages_processed: int
    raw_ocr_chars: int
    normalized_chars: int
    word_count: int
    paragraph_count: int
    heading_count: int
    footnote_count: int
    media_count: int
    table_count: int
    avg_ocr_confidence: float
    low_confidence_repaired: int
    orthographic_fixes_count: int
    char_retention_ratio: float
    sample_repairs: List[Dict[str, str]] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ContentUnit:
    """Một đơn vị nội dung xử lý độc lập, lưu thành tệp `.docx` riêng và hỗ trợ xác nhận từng bước."""

    unit_id: str
    order: int
    title: str
    subtitle: str = ""
    pdf_page_start: int = 1
    pdf_page_end: int = 1
    printed_page_start: Optional[int] = None
    printed_page_end: Optional[int] = None
    start_heading_anchor: str = ""
    end_before_heading_anchor: str = ""
    toc_entries: List[TOCEntry] = field(default_factory=list)
    status: str = "pending"
    output_docx_path: str = ""
    output_json_blocks_path: str = ""
    drive_file_id: str = ""
    drive_web_url: str = ""
    qa_report: Optional[UnitQAReport] = None

    @property
    def page_count(self) -> int:
        return max(0, self.pdf_page_end - self.pdf_page_start + 1)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class PipelineManifest:
    """Trạng thái tổng thể của dự án số hóa — hỗ trợ tạm dừng, xác nhận, chia nhỏ, gộp và tổng hợp."""

    project_id: str
    document_title: str
    document_authors: str
    publisher_info: str
    source_profile: SourceProfile
    master_toc: List[TOCEntry] = field(default_factory=list)
    units: List[ContentUnit] = field(default_factory=list)
    drive_root_folder_id: str = ""
    drive_units_folder_id: str = ""
    drive_master_folder_id: str = ""
    drive_code_folder_id: str = ""
    master_docx_path: str = ""
    master_drive_file_id: str = ""
    awaiting_final_merge_confirmation: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
