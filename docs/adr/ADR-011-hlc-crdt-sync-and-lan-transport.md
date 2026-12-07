# ADR-011: Đồng bộ HLC/CRDT, Shared Test Vectors & Giao vận LAN TLS/PAKE

- Status: Accepted (2026-12-07 — M8 Shared Vectors & TLS/PAKE Verified)
- Date: 2026-12-07
- Owners: KAS project
- Related ADRs: [ADR-004, ADR-005, ADR-008, ADR-009, ADR-010]

## Context
Kiểm kê M0 đối với [`sync/hlc_crdt.py`](../../src/karius_academic_system/sync/hlc_crdt.py), [`ops/sync_engine.py`](../../src/karius_academic_system/ops/sync_engine.py) và [`web/routes_sync.py`](../../src/karius_academic_system/web/routes_sync.py) phát hiện nhiều lỗ hổng đồng bộ và bảo mật nghiêm trọng cần giải quyết triệt để khi chuyển sang KAS NEXT:
- **HLC/CRDT (9 loại thực thể: `lww_register` + `gset_append` kèm FSRS replay):**
  1. Các thao tác CRUD hiện tại không tự động gọi `append_op()`, dẫn đến `sync_oplog` không phản ánh đầy đủ thay đổi thực tế.
  2. `run_lan_delta_sync` gộp chung một dòng `sync_peer_watermarks` cho cả chiều pull và push, khiến các op tạo ngoại tuyến trên máy cục bộ có thể bị bỏ sót khi đẩy lên peer.
  3. Giá trị mặc định `device_id = "kas-local"` làm hỏng cơ chế phá hòa (tie-breaking) HLC giữa các thiết bị.
  4. Thiếu kiểm tra độ lệch đồng hồ tương lai (`max_drift_ms`), cho phép một thiết bị sai giờ làm "đóng băng" LWW thắng vĩnh viễn.
  5. Cập nhật `flashcard` dạng LWW có nguy cơ ghi đè trạng thái lịch FSRS nếu không tái phát nhật ký ôn tập (`review_log`) theo đúng phiên bản thuật toán (`ADR-008`).
  6. `compact_oplog()` xóa tombstones sau 90 ngày mà không đối chiếu watermark của các peer, dễ gây "hồi sinh" bản ghi đã xóa.
  7. `merge_metadata_bundle()` chưa có tombstone, dẫn tới không đồng bộ được thao tác xóa.
- **Giao vận LAN (`web/routes_sync.py` + `ops/sync_engine.py`):**
  1. Chạy HTTP thuần (plaintext) trong mạng LAN.
  2. Dùng mã PIN 6 chữ số có thể tái sử dụng nhiều lần, thiếu cơ chế hết hạn một lần.
  3. Ghi tệp không nguyên tử và nạp toàn bộ tệp vào bộ nhớ đệm RAM (dễ gây OOM trên Android với tệp PDF/âm thanh lớn).

## Decision
1. **Triển khai engine đồng bộ chuẩn hóa tại `packages/kas_sync` (Dart thuần):**
   - Duy trì cùng mô hình HLC (`physical_ms`, `logical_counter`, `device_id`) và 9 nhóm thực thể với ngữ nghĩa CRDT rõ ràng (`lww_register` cho metadata/tài liệu/ghi chú, `gset_append` + replay xác định cho `review_logs` và trạng thái FSRS theo `scheduler_version` của `ADR-008`).
   - **Shared Test Vectors (`tests/vectors/hlc_crdt/`):** Định nghĩa bộ vector kiểm thử JSON dùng chung để kiểm chứng tính tương đương 100% giữa HLC/CRDT legacy Python v3.0 và Dart `kas_sync` (so sánh HLC, phân giải xung đột đồng thời, tombstone, Hybrid FSRS replay).
2. **Khắc phục triệt để các khiếm khuyết giao thức CRDT:**
   - **Device ID bền vững:** Sinh UUIDv4 cố định một lần cho từng cài đặt (lưu trong `device_identity`), cấm fallback sang hằng số `"kas-local"`.
   - **Tách riêng watermark hai chiều:** Lưu `last_pulled_hlc` (inbound) và `last_pushed_hlc` (outbound) độc lập theo từng `peer_id` trong Schema v10 (`ADR-010`).
   - **Gắn hook bắt buộc tại Repository/UoW (`ADR-005`, `ADR-008`):** Mọi mutation đồng bộ được đều ghi `sync_oplog` trong **cùng SQLite transaction** với thay đổi dữ liệu.
   - **Clock-skew guard:** Từ chối hoặc cách ly op có `physical_ms > local_now_ms + max_drift_ms` (mặc định `max_drift_ms = 300_000` ms / 5 phút), cảnh báo người dùng kiểm tra đồng hồ hệ thống.
   - **Tombstone & Safe Compaction:** Mọi thao tác xóa đều phát op tombstone; `compact_oplog()` chỉ được cắt gọn op/tombstone cũ hơn `min(peer_watermark)` đã xác nhận hoặc khi peer bị gỡ ghép nối chủ động.
   - **Bảo toàn FSRS khi merge:** Trạng thái thẻ (`stability`, `difficulty`, `due_at`, `reps`, `lapses`) luôn được tái tính từ tập hợp hợp nhất `review_logs` theo `scheduler_version` của thẻ, không cho phép LWW ghi đè thô.
3. **Nâng cấp giao vận LAN Sync sang TLS + Ghép nối An toàn + Streaming:**
   - Sinh cặp khóa & chứng chỉ tự ký per-device cho máy chủ LAN HTTPS cục bộ (`TLS 1.3`), ghim dấu vân tay chứng chỉ (certificate fingerprint pinning) qua mã QR hoặc PAKE với mã PIN **dùng một lần** (hết hạn sau 120 giây, giới hạn số lần thử).
   - Truyền tải tệp nhị phân theo luồng (chunked streaming + xác minh `SHA-256` từng khối), ghi ra tệp tạm `.kas.part` rồi `rename` nguyên tử sang đích; hỗ trợ resume khi rớt Wi-Fi.
   - Vận hành hoàn toàn cục bộ trong mạng LAN (không phụ thuộc máy chủ relay ngoài, phù hợp `ADR-004`).

## Alternatives
- **Giữ nguyên giao thức LAN HTTP + PIN cũ và chỉ bọc lại bằng Dart:** Giữ lại lỗ hổng lộ dữ liệu trên Wi-Fi công cộng/trường học, mất op ngoại tuyến do gộp watermark, và OOM khi đồng bộ tệp lớn.
- **Viết toàn bộ sync engine bằng Rust FFI:** Tăng chi phí marshaling cho thao tác vốn chủ yếu là JSON/SQLite I/O; Dart + Drift transaction trực tiếp đơn giản hơn, dễ kiểm thử đơn vị và đủ tốc độ cho hàng chục nghìn op.
- **Dùng dịch vụ đồng bộ đám mây tập trung (Firebase/Supabase):** Vi phạm kiến trúc Local-First (`ADR-004`) và phát sinh chi phí/phụ thuộc hạ tầng bên thứ ba.

## Consequences
- **Tích cực:** Đồng bộ đa thiết bị Windows ↔ Android đáng tin cậy, không mất op ngoại tuyến, chống nghe lén trên LAN, không OOM với PDF/audio lớn, và giữ nguyên lịch ôn tập Hybrid FSRS.
- **Tiêu cực / Trade-offs:** Không tương thích trực tiếp trên đường dây (wire-level) với LAN HTTP plaintext của v3.0 — thiết bị v3.0 cũ cần nâng cấp lên KAS NEXT hoặc trao đổi qua gói backup/metadata export có phiên bản.

## Risks
- **Chặn cổng/mDNS trên Wi-Fi trường đại học hoặc tường lửa Windows:** *Giảm thiểu:* Hỗ trợ nhập thủ công `IP:port` + quét QR pinning bên cạnh mDNS/NSD discovery; cung cấp kiểm tra chẩn đoán kết nối trong màn hình Sync.
- **Khác biệt vi mô khi replay FSRS giữa các nền tảng (floating-point):** *Giảm thiểu:* Chuẩn hóa phép toán IEEE-754 double + bộ Shared Test Vectors với ngưỡng sai số kiểm định tường minh.

## Validation Plan
- **M8:**
  - Bộ unit test chạy 100% Shared Test Vectors HLC/CRDT (gồm cả case sai lệch đồng hồ, đồng thời cùng timestamp, tombstone, compaction an toàn, và Hybrid FSRS replay).
  - Kiểm thử tích hợp hai chiều Windows ↔ Android (cùng sửa ngoại tuyến trên 2 thiết bị rồi nối lại LAN, ngắt Wi-Fi giữa chừng khi truyền tệp 200 MB, thử sai PIN/chứng chỉ giả mạo).

## Rollback / Revisit Conditions
- Nếu người dùng có nhu cầu đồng bộ xuyên NAT/Internet mà không dùng Google Drive (`ADR-009`), có thể mở rộng thêm lớp giao vận P2P/Relay mã hóa đầu cuối (E2EE) ở giai đoạn sau mà không thay đổi định dạng `sync_oplog` HLC/CRDT.

## M8 Validation Outcome (2026-12-07)
- Đã hoàn tất [`packages/kas_sync`](../../packages/kas_sync/) cùng bộ Shared Test Vectors [`tests/vectors/hlc_crdt/vectors_v1.json`](../../tests/vectors/hlc_crdt/vectors_v1.json):
  - **100% tương đương** chuỗi HLC tick/receive, `_deterministic_op_id`, và tie-breaking với Python v3.0 (`sync/hlc_crdt.py`).
  - **Khắc phục đủ 7 khiếm khuyết CRDT & 3 lỗ hổng LAN:** Permanent UUIDv4 `device_identity` (cấm `"kas-local"`), watermark tách biệt inbound/outbound (`last_pulled_hlc_*` vs `last_pushed_hlc_*`), clock-skew guard `300_000 ms`, tombstone bắt buộc + compaction an toàn theo `min(last_pushed_hlc)`, Hybrid FSRS replay bảo toàn `scheduler_version`, TLS 1.3 + SHA-256 certificate pinning, PAKE PIN 1 lần (120s TTL, khóa sau 5 lần sai, không gửi PIN thô), và streaming phân mảnh `.kas.part` hỗ trợ resume + `rename` nguyên tử.

