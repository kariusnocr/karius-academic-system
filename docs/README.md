# Tài Liệu Karius Academic System (`KAS v2.0.2`)

Cổng tra cứu tài liệu chính thức cho **Karius Academic System (`v2.0.2`)** — nền tảng tri thức học thuật 100% thuần Python AI-Platform-First gồm 3 Trụ cột cốt lõi, 4 MCP Apps Sidecars chỉ-đọc (`ui://kas/*`), Kho Kinh nghiệm Tích lũy (`HLC + Merkle-DAG + OWASP ASI06`), máy chủ MCP `2026-07-28`, SQLite WAL tinh gọn (`schema_v2.py`), Công thức Toán-Lý-Hóa OMML v2, Dịch thuật Đa ngôn ngữ IR + Translation Memory, Phương tiện Học thuật+, HippoRAG 2 và Digitizer SSOT `v2.0.2` (`IR 2.0.0`, Apache-2.0).

---

## 1. Hướng Dẫn Sử Dụng (User Guides)

| Tài liệu | Nội dung chính |
| :--- | :--- |
| [`USER_GUIDE.md`](USER_GUIDE.md) | Cài đặt, kết nối 1 lệnh cho các nền tảng AI, 3 Trụ cột (Thiết lập/Duyệt Kho, Số hóa/Công thức OMML/Dịch thuật/Phương tiện/Gỡ băng bài giảng, Mạng lưới Tri thức GraphRAG v2), Kho Kinh nghiệm Tích lũy và 2 plugin chính thức. |
| [`../README.md`](../README.md) | Tổng quan nhanh `KAS v2.0.2`, Quickstart 2 phút, bản đồ mã nguồn, 2 plugin tùy chọn và giấy phép Dual-Track. |

---

## 2. Kiến Trúc & Phát Triển (Architecture & Engineering)

| Tài liệu | Nội dung chính |
| :--- | :--- |
| [`architecture/KAS_ARCHITECTURE.md`](architecture/KAS_ARCHITECTURE.md) | Bản thiết kế kiến trúc tổng thể: sơ đồ C4, luồng dữ liệu đầu-cuối, DAG 7 tầng (`L0..L6`), lược đồ ER SQLite WAL, Plugin API v2.1 (8 hooks) và cổng kiểm định CI tự động. |
| [`ROADMAP.md`](ROADMAP.md) | Định hướng phát triển chiến lược `KAS v1.1 -> v2.0` (12–18 tháng): 6 trục tiến hóa, ma trận tương thích ngược, đặc tả từng phiên bản, KPIs nghiệm thu, sổ rủi ro và 5 rào chắn chống phình phạm vi. |
| [`adr/README.md`](adr/README.md) | Bộ 6 Quyết định Kiến trúc Khởi nguyên (`ADR-001`..`ADR-006`) cho `KAS v1.0.0`. |
| [`DEVELOPER_GUIDE.md`](DEVELOPER_GUIDE.md) | Hướng dẫn nhà phát triển: cấu trúc 7 tầng, chuẩn mã sạch (`<= 850 LOC`, `CC <= 18`), `VaultContext` DI, `schema_v1.py`, phát triển Plugin API v2.1 và kiểm thử CI. |
| [`../AGENTS.md`](../AGENTS.md) | Hiến chương kỹ thuật, quy trình bắt buộc, bất biến bảo mật MCP 3 lớp, Zero-Leak Experience Gate và Quality Gates. |
| [`../digitizer_ssot/README.md`](../digitizer_ssot/README.md) | Đặc tả Digitizer SSOT `v2.0.2` (Apache-2.0, Canonical IR `2.0.0`), ấn bản Compact và Advanced. |
| [`../python_mcp_hub/README.md`](../python_mcp_hub/README.md) | Chi tiết máy chủ MCP `2026-07-28` (`stdio` + loopback HTTP `/mcp`), `connect.py` và chẩn đoán kết nối. |

---

## 3. Quy Ước Đặt Tên & Quản Trị Học Thuật (Academic Reference Specifications)

| Tài liệu | Nội dung chính |
| :--- | :--- |
| [`Tổng Quan Hệ Thống - Quy Ước Danh Mục V7.md`](T%E1%BB%95ng%20Quan%20H%E1%BB%87%20Th%E1%BB%91ng%20-%20Quy%20%C6%AF%E1%BB%9Bc%20Danh%20M%E1%BB%A5c%20V7.md) | Quy ước phân loại học thuật và chuẩn danh mục thư mục `[00]..[07]` V7. |
| [`Nghiên Cứu & Chuẩn Đặt Tên Quốc Tế V8.md`](Nghi%C3%AAn%20C%E1%BB%A9u%20%26%20Chu%E1%BA%A9n%20%C4%90%E1%BA%B7t%20T%C3%AAn%20Qu%E1%BB%91c%20T%E1%BA%BF%20V8.md) | Nghiên cứu đối chiếu và quy tắc đặt tên tệp học thuật quốc tế V8. |
| [`Tổng Quan Hệ Thống - Quản Lý.md`](T%E1%BB%95ng%20Quan%20H%E1%BB%87%20Th%E1%BB%91ng%20-%20Qu%E1%BA%A3n%20L%C3%BD.md) | Tài liệu tổng quan quản trị kho học liệu và vận hành hệ thống. |
