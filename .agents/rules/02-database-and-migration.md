# Rule 02 — Database Ownership, Schema Migration & Hybrid FSRS

> **Áp dụng cho:** `kas_database`, `migration/kas_migration/`, `kas_fsrs`, `kas_sync`, và mọi tầng truy cập SQLite.  
> **Tham chiếu ADR:** `ADR-005`, `ADR-008`, `ADR-010`, `ADR-011`.

## 1. Quyền Sở Hữu SQLite & PRAGMA Bắt Buộc

1. **Single-Writer Ownership:** `kas_database` (Drift/Dart) là chủ sở hữu **duy nhất** kết nối ghi vào cơ sở dữ liệu kho (`kas.db` mục tiêu).
2. **Rust không tự mở kết nối ghi SQLite:** Mọi Rust crate nhận dữ liệu đầu vào qua FFI và trả kết quả để Drift ghi trong transaction nguyên tử. Ngoại lệ đòi hỏi ADR riêng + stress-test concurrency.
3. **Cấm đồng ghi Legacy Python + Flutter trên cùng một `kas.db`:** Dùng khóa tệp tư vấn (`.kas_lock`) và tách thư mục dữ liệu trong suốt giai đoạn chuyển tiếp (M2–M10).
4. **PRAGMA bắt buộc khi mở mọi kết nối Drift:**
   ```sql
   PRAGMA journal_mode = WAL;
   PRAGMA synchronous = NORMAL;
   PRAGMA foreign_keys = ON;
   PRAGMA busy_timeout = 10000;
   PRAGMA temp_store = MEMORY;
   ```
5. **Cô lập tuyệt đối theo `vault_id`:** Mỗi kho có một `vault_id` (UUIDv7 bất biến) và thư mục dữ liệu riêng trên cả Windows lẫn Android — nghiêm cấm lặp lại lỗi `KAS_DATA_DIR` đè kho trên Android (`R-02`).

## 2. Kỷ Luật Migration (Schema v9 → Target v10+)

- **Không bao giờ sửa/xóa DB nguồn trong quá trình import:** Mở `kas.db` / `storage.db` cũ ở chế độ read-only hoặc thao tác trên bản sao tạm đã kiểm chứng SHA-256 backup.
- **Bảo toàn 100% định danh ổn định:** Giữ nguyên `doc_uid` (32-hex), `note_id`, `ann_id`, `col_id`, `canvas_id`, `card_id`, `rev_id`, `op_id`. Sinh ID mới phải dùng UUIDv7 / ≥64-bit ngẫu nhiên (không cắt 12-hex không có bit ngẫu nhiên như legacy!).
- **Không xóa mất `documents` khi relink:** Khắc phục triệt để `R-01` — relink theo thứ tự `sha256` → `(size, modified_time)` → gắn trạng thái `missing` có thể khôi phục, **không bao giờ `DELETE FROM documents` tự động** làm mồ côi `annotations`/`tags`/`citations`/`notes`.
- **Quản lý `schema_migrations` tường minh:** Duy trì bảng `schema_migrations` bên cạnh `PRAGMA user_version`; mỗi bước nâng cấp chạy trong 1 transaction nguyên tử và có unit test nâng cấp từ fixture v5/v8/v9.
- **Chỉ mục dẫn xuất (`chunks_vec0`):** Phải được đồng bộ xóa khi cập nhật/xóa `doc_chunks`, và tuyệt đối không tạo SQL trigger tham chiếu `vec0` để tránh lỗi mở DB ở môi trường chưa nạp `sqlite-vec`.
- **Android Pre-Upgrade Backup:** Trước khi cài đè nâng cấp APK từ `versionCode 30000` (Chaquopy) sang Flutter APK (`versionCode >= 40000`), bắt buộc có cơ chế xuất backup ra SAF vì Android không cho downgrade `versionCode`.

## 3. Quy Tắc Hybrid FSRS Scheduler (Quyết Định Chủ Dự Án #6)

- **Hai bộ lập lịch đồng tồn tại, quản lý phiên bản thuật toán ĐỘC LẬP với `schema_rev`:**
  1. **`fsrs_kas_legacy_v1` (Legacy):** Bảo toàn 100% công thức KAS v3.0 (`ops/spaced_repetition.py:29-168`, gồm hệ số `0.8` Hard / `1.25` Easy và bỏ qua `w[17..18]`) để đọc & replay tất định 100% thẻ và `flashcard_reviews` di trú từ KAS v3.0 cũng như đồng bộ với thiết bị cũ.
  2. **`fsrs_4_5_upstream` (Mặc định cho thẻ mới):** Chuẩn hóa theo đặc tả FSRS-4.5 upstream (bao gồm xử lý same-day review `w[17..18]`, không có post-multiplier tùy biến ngoài chuẩn).
- **Lưu vết phiên bản thuật toán:** Mỗi thẻ (`flashcards.scheduler_version`) và mỗi thao tác `sync_oplog` mang trường `scheduler_version` độc lập với `schema_rev`; thẻ cũ mặc định gắn `fsrs_kas_legacy_v1` khi di trú (chỉ chuyển sang `fsrs_4_5_upstream` khi người dùng chủ động nâng cấp/tái tối ưu), đảm bảo replay CRDT hội tụ 100%.
