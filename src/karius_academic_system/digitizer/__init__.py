"""Phân hệ Chuẩn hoá Số hóa & Chuyển đổi Tài liệu Đa định dạng (`karius_academic_system.digitizer`).

Cung cấp quy trình khép kín biến các tài liệu quét ảnh, PDF, sách điện tử và tệp văn phòng
thành tài liệu Microsoft Word (`.docx`) chuẩn học thuật (**Times New Roman**, khổ A4, Mục lục tự động
& trực quan, phân cấp `Heading 1–3`, căn đều `Justify`, bảo toàn 100% ký tự, chú thích & hình ảnh/bảng biểu):

- `models`             : Mô hình dữ liệu chuẩn hoá (`SourceProfile`, `TOCEntry`, `ContentUnit`, `DocumentBlock`, `PipelineManifest`).
- `intake_router`      : Nhận diện `magic bytes`, lọc watermark rác và chuyển đổi đa định dạng.
- `toc_planner`        : Trích xuất Mục lục in/nhúng, chia nhỏ (`split-unit`), gộp (`merge-units`) và neo cắt tiêu đề giữa trang.
- `image_preprocessor` : Khử viền đen gáy sách, cân chỉnh nghiêng (`deskew`), tách đường kẻ chú thích cuối trang & làm mượt ảnh 1-bit.
- `media_extractor`    : Trích xuất ảnh bìa, sơ đồ, hình minh họa và bóc tách bảng kẻ ô sang bảng Word gốc (`w:tbl`).
- `ocr_engine`         : Động cơ TSV OCR đa tiến trình (`vie` / đa ngôn ngữ), bộ nhớ đệm trang (`page_cache`) & nối đoạn xuyên trang.
- `text_normalizer`    : Chuẩn hoá Unicode `NFC`, sửa lỗi quang học ngữ cảnh tiếng Việt học thuật & bảo toàn thuật ngữ đa ngôn ngữ.
- `qa_auditor`         : Hậu kiểm đối soát Mục lục, chốt chặn chống thiếu hụt ký tự và kiểm định gói OOXML `.docx`.
- `docx_builder`       : Xuất bản `.docx` Times New Roman (tương thích Smart App Control thuần Python & `python-docx`) và tổng hợp bản hoàn chỉnh.
- `batch_runner`       : Điều phối xử lý cuốn chiếu tự động qua toàn bộ các đơn vị nội dung.
- `drive_sync`         : Đồng bộ kết quả và sao lưu mã nguồn lên Google Drive.
- `cli`                : Điểm vào lệnh `kas so-hoa` / `kas digitize`.
"""

from karius_academic_system.digitizer.models import (
    ContentUnit,
    DocumentBlock,
    MediaAsset,
    PipelineManifest,
    SourceProfile,
    TableData,
    TOCEntry,
    UnitQAReport,
)

__all__ = [
    "ContentUnit",
    "DocumentBlock",
    "MediaAsset",
    "PipelineManifest",
    "SourceProfile",
    "TOCEntry",
    "TableData",
    "UnitQAReport",
]
