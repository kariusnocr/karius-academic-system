"""Hệ thống chuẩn hóa chung: khối trung gian JSON IR → Word `.docx` (Times New Roman, chú thích Word gốc, Mục lục tự động,
bảng, công thức, phụ lục tra cứu) + kiểm định QA/audit độc lập so với PDF nguồn.

Bộ trích xuất PDF → IR là phần riêng theo từng tài liệu nên nằm ngoài mã nguồn chung; hồ sơ tài liệu đặt tại
`<KAS_TEXTLAYER_WORK_DIR>/profiles/<tên>/`. Lệnh: `kas so-hoa textlayer {units,build,qa,merge,audit}`.
"""
