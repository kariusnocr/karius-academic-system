# ADR-002: Modular Monolith thay vì Microservices

- Status: Accepted (2026-12-07)
- Date: 2026-12-07
- Owners: KAS project
- Related ADRs: [ADR-001, ADR-003, ADR-004, ADR-013]

## Context
KAS là ứng dụng học tập & quản trị tri thức cá nhân chạy cục bộ (local-first) trên Windows desktop và điện thoại Android. Kiểm kê M0 cho thấy hệ thống cũ tuy chạy đơn tiến trình nhưng bị phân mảnh bởi tầng HTTP nội bộ (`127.0.0.1:8765`, 261 tuyến) đóng vai trò IPC giữa WebView/SPA và Python core, kéo theo rủi ro CSRF/RCE (`R-03`), giới hạn 4 MiB JSON trên `stdlib-http`, và chi phí serialize JSON lặp lại. Khi đưa thêm Rust vào kiến trúc đích, có nguy cơ biến KAS thành hệ thống nhiều tiến trình/dịch vụ phức tạp không cần thiết.

## Decision
1. Áp dụng kiến trúc **Modular Monolith**: toàn bộ nghiệp vụ KAS chạy trong **một ứng dụng logic thống nhất**, chia thành các module/package có ranh giới hợp đồng rõ ràng (`kas_core`, `kas_domain`, `kas_application`, `kas_database`, `kas_vault`, ...).
2. **Rust là thư viện nhúng qua FFI**, không phải backend/daemon thứ hai. Chỉ ngoại lệ dùng tiến trình phụ độc lập (worker) cho trường hợp cần crash boundary hoặc chuyển tiếp ngắn hạn — cụ thể là **Python Compatibility Worker** cho OCR/HTR/ASR/VAD nặng ở M6–M10 (`ADR-013`).
3. Không chạy HTTP server nội bộ cho giao tiếp UI ↔ Core. Chỉ mở HTTP listener nhúng (`shelf`) cho 2 giao diện ngoại vi rõ ràng: MCP Streamable HTTP (`/mcp`, loopback desktop) và Wi-Fi LAN P2P Sync (opt-in).

## Alternatives
- **Local Microservices / Sidecar Rust Daemon (HTTP/gRPC localhost):** Tách tiến trình giúp cô lập crash nhưng tăng tiêu thụ RAM/pin trên Android, phức tạp hóa vòng đời khởi động/tắt (như `web/lifecycle.py` hiện tại), và tái tạo bề mặt tấn công localhost/port conflict.
- **Monolith không phân module (1 thư mục phẳng):** Nhanh ban đầu nhưng nhanh chóng lặp lại vòng phụ thuộc `store ↔ ops` và `core ↔ web` đã phát hiện trong M0.

## Consequences
- **Tích cực:** Độ trễ gọi nội bộ tính bằng micro giây (gọi hàm Dart trực tiếp); khởi động nhanh trên Android; quản lý vòng đời 1 tiến trình đơn giản; dễ test end-to-end không cần mở cổng mạng.
- **Tiêu cực / Trade-offs:** Cần kỷ luật lint/import chặt chẽ (và Melos package boundaries) để tránh các module phụ thuộc chéo lẫn nhau.

## Risks
- Rủi ro rò rỉ phụ thuộc giữa các feature folder trước khi tách thành Melos packages.
- Crash native trong Rust FFI hoặc PDFium có thể ảnh hưởng tiến trình chính nếu không bắt panic tại biên FFI (`Rule 03`).

## Validation Plan
- Thiết lập quy tắc import (`analysis_options.yaml` / Melos package dependencies) trong M2 để CI tự động phát hiện phụ thuộc ngược tầng.
- Kiểm thử chịu lỗi (fault injection) biên FFI tại PoC M2.5 đảm bảo Rust không bao giờ làm crash tiến trình Flutter.

## Rollback / Revisit Conditions
- Xem xét tách một thành phần cụ thể thành worker process độc lập trên Windows desktop nếu profiling chứng minh thành phần đó (ví dụ: OCR/ASR nặng hoặc plugin bên thứ ba) thường xuyên gây OOM hoặc crash native.
