# ADR-015: Dart Plugin SDK & Mô hình Capability Ít Đặc Quyền (Thay Dynamic Python Execution)

- Status: Accepted (2026-12-07)
- Date: 2026-12-07
- Owners: KAS project
- Related ADRs: [ADR-001, ADR-004, ADR-014]

## Context
Kiểm kê M0 đối với [`core/plugins.py`](../../src/karius_academic_system/core/plugins.py) ghi nhận các hạn chế nghiêm trọng về bảo mật, tính đầy đủ và khả năng tương thích nền tảng của hệ thống plugin v3.0:
- **Thực thi mã tùy ý không cô lập:** v3.0 nạp trực tiếp mã Python trong cùng tiến trình chính (`in-process`), cho phép bất kỳ plugin nào toàn quyền truy cập hệ thống tệp, biến môi trường, bí mật và kết nối SQLite.
- **Lỗi thực thi plugin đang tắt:** Bước `discover()` hiện nạp/chạy module plugin ngay cả khi plugin đó đang ở trạng thái `disabled`.
- **Hooks chưa hoàn thiện:** Chỉ 2/5 điểm mở rộng (`mcp_tools`, `smart_rules`) thực sự được nối vào runtime; 3 hook còn lại chưa hoạt động đầy đủ.
- **Ràng buộc nền tảng đích (`ADR-001`):**
  - Flutter/Dart biên dịch AOT không hỗ trợ nạp mã Dart động tùy ý trên Android và Windows đóng gói.
  - **Windows 11 Smart App Control (SAC)** và chính sách kho ứng dụng Android nghiêm cấm tải về/nạp mã thực thi gốc (`.dll`/`.so`/`.exe`) không ký số từ bên thứ ba vào tiến trình ứng dụng chính.

## Decision
1. **Cấm tuyệt đối nạp mã động tùy ý trong tiến trình chính (No Arbitrary In-Process Dynamic Code Loading):**
   - Ứng dụng Flutter (`kas_app`) và `kas_cli` **không bao giờ** thực thi mã nhị phân hoặc script không cô lập trong cùng không gian địa chỉ bộ nhớ với ứng dụng chính.
   - **Bất biến trạng thái tắt:** Một plugin ở trạng thái `disabled` chỉ được đọc tệp manifest tĩnh (`plugin.json` / `plugin.yaml` thuần dữ liệu) để hiển thị danh sách — **tuyệt đối không khởi tạo, không khởi chạy tiến trình, không cấp quyền**.
2. **Thiết kế hệ thống mở rộng 3 tầng theo Mô hình Capability Ít Đặc Quyền (Least-Privilege Capability Model):**
   - **Mọi plugin đều phải khai báo `manifest.json` có phiên bản (`api_version`), chữ ký/checksum và danh sách quyền tường minh (`capabilities`):**
     - Ví dụ quyền hạt mịn: `vault.metadata.read`, `vault.notes.write`, `smart_rules.register`, `export.template`, `mcp.tool.register`, `network.egress:<specific-host>` (mặc định **từ chối mọi truy cập mạng và hệ thống tệp ngoài kho**).
     - Người dùng phải xem và chấp thuận quyền trước khi bật plugin; có thể thu hồi bất kỳ lúc nào.
   - **Tầng 1 — Declarative Extensions (Hoạt động 100% trên cả Windows & Android):**
     - Mở rộng thuần dữ liệu (JSON/YAML/Template có schema kiểm định chặt) cho: **Smart Rules**, **Naming Rules**, **Export/Citation Templates**, **Metadata Parsers (regex tuyến tính)**, và **Theme/Layout Presets**.
     - Không chứa mã thực thi tùy ý, an toàn tuyệt đối với SAC và Android.
   - **Tầng 2 — External MCP / Out-of-Process Extensions (Windows Desktop):**
     - Các plugin cần logic phức tạp hoặc tích hợp công cụ ngoài (CLI, dịch vụ học thuật, trình trích xuất tùy chỉnh) được triển khai dưới dạng **tiến trình ngoài giao tiếp qua MCP (`ADR-014`) hoặc stdio JSON-RPC có giới hạn tài nguyên/timeout**.
     - Tiến trình chính kiểm soát chặt dữ liệu vào/ra theo danh sách `capabilities` đã cấp và áp dụng cùng bộ lọc IPI/fencing đối với nội dung trả về.
   - **Tầng 3 — Sandboxed WASM Extensions (Tùy chọn mở rộng giai đoạn sau trên Desktop, chỉ kích hoạt khi có nhu cầu thực tế):**
     - Đánh giá khả năng chạy plugin tính toán thuần trong sandbox WebAssembly (WASI không cấp quyền FS/mạng mặc định) với giới hạn CPU fuel và bộ nhớ cứng.
3. **Di trú plugin v3.0 hiện hữu:**
   - Cung cấp công cụ chuyển đổi bán tự động cho các rule/template khai báo (`smart_rules`) sang Tầng 1.
   - Các plugin Python cũ có mã tùy ý sẽ được phát hiện khi di trú và hiển thị hướng dẫn chuyển sang Tầng 2 (External MCP/stdio) hoặc giữ tạm ở chế độ tương thích có cảnh báo trên Windows Desktop; **không tự động kích hoạt**.

## Alternatives
- **Nhúng trình thông dịch script (Lua / QuickJS / Dart eval) trực tiếp vào Flutter app:** Tăng diện tích tấn công bảo mật, phức tạp hóa kiểm soát bộ nhớ/timeout, và khó duy trì cầu nối API cho cả Windows lẫn Android so với sự kết hợp Declarative (Tầng 1) + Out-of-Process MCP (Tầng 2).
- **Cho phép nạp thư viện native `.dll`/`.so` của bên thứ ba:** Vi phạm trực tiếp Windows 11 SAC, Google Play policy, và gây rủi ro sập toàn bộ ứng dụng/hỏng SQLite.
- **Loại bỏ hoàn toàn khả năng mở rộng:** Làm mất tính linh hoạt học thuật (Smart Rules tùy biến, mẫu trích dẫn, công cụ MCP mở rộng) mà người dùng KAS chuyên sâu cần.

## Consequences
- **Tích cực:** Triệt tiêu hoàn toàn bề mặt tấn công RCE từ plugin độc hại; sửa dứt điểm lỗi thực thi plugin bị tắt; tuân thủ 100% Windows 11 SAC và chính sách bảo mật Android; thống nhất hệ sinh thái mở rộng xoay quanh chuẩn MCP (`ADR-014`).
- **Tiêu cực / Trade-offs:** Plugin có mã lập trình tùy chỉnh (Tầng 2) chỉ chạy trên Windows Desktop (Android giới hạn ở Tầng 1 Declarative + kết nối công cụ ngoài qua giao thức mạng cục bộ nếu người dùng bật); không tương thích ngược trực tiếp với mã Python in-process của v3.0.

## Risks
- **Người dùng cấp quá nhiều quyền cho plugin Tầng 2 trên Desktop:** *Giảm thiểu:* Phân loại quyền theo mức rủi ro (Read / Write / Network / External Process), hiển thị cảnh báo rõ khi bật quyền cao, và ghi audit log mọi lời gọi capability.
- **Thiết kế schema Declarative (Tầng 1) quá chật hẹp:** *Giảm thiểu:* Phiên bản hóa `manifest.api_version` và thiết kế schema từ tập hợp toàn bộ Smart Rules, Naming Rules và Citation/Export templates thực tế đã kiểm kê ở M0.

## Validation Plan
- **M9:**
  - Kiểm thử bảo mật: xác minh plugin ở trạng thái `disabled` không bao giờ khởi tạo hay đọc tệp kho; plugin không khai báo capability bị từ chối truy cập ngay tại lớp cổng (`PermissionDeniedException`).
  - Kiểm thử Tầng 1 trên cả Windows và Android với mẫu Smart Rule, Naming Rule và Export Template.
  - Kiểm thử Tầng 2 trên Windows Desktop với một plugin mẫu chạy ngoài tiến trình (timeout, crash isolation không làm sập Flutter app, thu hồi quyền tức thời).

## Rollback / Revisit Conditions
- Nếu cộng đồng người dùng Android có nhu cầu mạnh mẽ chạy plugin logic tùy chỉnh ngoại tuyến mà Tầng 1 không đáp ứng được, mở khóa Tầng 3 (WASM sandbox với giới hạn fuel/memory và chỉ cấp quyền qua host functions đã kiểm định) trong một ADR kế tiếp.
