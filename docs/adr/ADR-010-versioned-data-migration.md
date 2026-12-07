# ADR-010: Chiến lược Versioned Data Migration (Schema v9 → Target v10+) & Integrity Verification

- Status: Accepted (2026-12-07)
- Date: 2026-12-07
- Owners: KAS project
- Related ADRs: [ADR-004, ADR-005, ADR-008, ADR-009, ADR-011]

## Context
M0 xác định di trú dữ liệu là luồng công việc có rủi ro cao nhất:
- Người dùng hiện hữu có dữ liệu trải rộng trên: `kas.db` (hoặc `storage.db` cũ, Schema v1–v9, tối đa 36 bảng logic), `vaults.toml`, `sessions.db`, `jobs.db`, `storage_index.json`, `file_revisions/*`, `thumbs/*`, `studio/personal_lexicon.json`, `app_settings.json`, và các kho tệp vật lý.
- Đã xác minh nhiều rủi ro mất dữ liệu trong hệ thống cũ: `_relink_orphan_documents` xóa mất `documents` (`R-01`), Android `KAS_DATA_DIR` gộp nhiều kho vào 1 DB (`R-02`), `legacy_compat.py` so `st_mtime` bị sai trong chế độ WAL (`R-08`), và bảng `documents`/`annotations`/`citations`/`notes` thiếu FK nên có thể tồn tại bản ghi mồ côi trong DB thực của người dùng.
- Trên Android, cài đè nâng cấp APK cùng `applicationId` (`versionCode 30000` → `>= 40000`) không thể hạ cấp ngược về Chaquopy nếu không gỡ ứng dụng.

## Decision
1. **Xây dựng bộ công cụ di trú độc lập tại `migration/kas_migration/` (Dart thuần, dùng được cả trong Flutter app và `apps/kas_cli`):**
   - `inventory.dart`: quét & lập kiểm kê toàn bộ DB cũ (`kas.db`/`storage.db`), `vaults.toml`, `storage_index.json`, và sidecar directories mà **không sửa bất kỳ tệp nào**.
   - `rollback_manager.dart`: tạo bản sao lưu nguyên vẹn kèm `SHA-256` (và hỗ trợ xuất gói backup ra SAF trên Android trước cutover), **bắt buộc xác minh giải nén/restore thành công** trước khi chạy import.
   - `schema_mapper.dart` + `data_importer.dart`: mở nguồn ở chế độ **read-only** (nếu nguồn `< v9`, nâng cấp tạm trên bản sao trong thư mục scratch, không bao giờ đụng nguồn), ánh xạ toàn bộ 30 bảng hoạt động (bỏ qua 3 bảng chết rỗng `folder_metadata`/`shortcuts`/`catalog_state`) sang Drift Target **Schema v10**:
     - Bảo toàn 100% IDs (`doc_uid`, `note_id`, `ann_id`, `col_id`, `canvas_id`, `card_id`, `rev_id`, `op_id`).
     - Gắn `flashcards.scheduler_version = 'fsrs_kas_legacy_v1'` cho toàn bộ thẻ di trú từ v3.0 (`ADR-008`).
     - Tách `sync_peer_watermarks` sang inbound/outbound riêng (`ADR-011`).
     - Tái tạo sạch các bảng FTS5 (`items_fts`, `chunks_fts`, `notes_fts`) và chuẩn hóa NFC.
     - Bảo toàn mọi bản ghi mồ côi (ví dụ `annotations`/`notes` trỏ tới `doc_uid` không còn trong `documents`) và liệt kê trong `conflict_report`, **tuyệt đối không tự động xóa**.
   - `integrity_checker.dart` + `migration_report.dart`: đối chiếu row counts 30 bảng, tập PK/UID 100%, checksum BLOB `vector_f32`, `PRAGMA integrity_check`, `PRAGMA foreign_key_check`, truy vấn FTS5 tiếng Việt mẫu, và kiểm tra tham chiếu đường dẫn `file_revisions.snapshot_path` / `documents.thumb_path`.
2. **Idempotent & Resumable:** Quá trình import chạy trên tệp đích tạm (`kas_next.db.importing`) trong transaction theo lô; chỉ `rename` nguyên tử sang DB chính khi `integrity_checker` đạt 100%.
3. **Read-only Source Retention (Rollback Window):** Giữ nguyên `kas.db` và `vaults.toml` gốc ở trạng thái chỉ đọc trong suốt cửa sổ rollback (tối thiểu 30 ngày sau M11).

## Alternatives
- **Mở trực tiếp `kas.db` cũ bằng Drift và `ALTER TABLE` tại chỗ:** Rủi ro cực cao nếu migration gặp lỗi giữa chừng, xung đột nếu người dùng mở lại bản Python cũ, và không xử lý được dữ liệu gộp từ `storage_index.json` hoặc lỗi `KAS_DATA_DIR` Android.
- **Tạo DB rỗng và bắt người dùng quét lại kho:** Vi phạm nguyên tắc #1 (làm mất toàn bộ `doc_uid`, highlights, ghi chú, đồ thị, canvas, lịch sử FSRS, embeddings).

## Consequences
- **Tích cực:** Zero data loss; kiểm chứng được bằng số liệu khách quan (`IntegrityReport`); dễ dàng rollback; chạy lại nhiều lần không tạo trùng lặp.
- **Tiêu cực / Trade-offs:** Tạm thời cần dung lượng đĩa trống gấp ~2× kích thước `kas.db` (cho bản backup + DB đích) trong lúc di trú (nhưng `kas.db` thường nhỏ vài MB – vài trăm MB so với tệp kho).

## Risks
- DB thực của người dùng có thể chứa JSON lỗi cú pháp trong các cột `*_json` hoặc dữ liệu v5 chưa từng nâng cấp lên v9. *Giảm thiểu:* Tạo bộ fixture kiểm thử đầy đủ từ v5, v8, v9, kèm case dữ liệu bẩn/mồ côi và kiểm tra `conflict_report`.

## Validation Plan
- **M3:** Chạy tự động bộ fixture migration (v5 → v10, v8 → v10, v9 → v10, DB có mồ côi, DB có `vector_f32` BLOB, DB đa kho Android) + backup/restore drill trên cả Windows và Android, yêu cầu 0 mất bản ghi và 100% pass `integrity_checker`.

## Rollback / Revisit Conditions
- Nếu người dùng có `kas.db` quá lớn (>2 GB do embeddings) trên điện thoại Android thiếu dung lượng, bổ sung chế độ streaming migration không sao chép `chunks_vec0` (chỉ mục dẫn xuất tái tạo được) và kiểm tra dung lượng đĩa trống trước khi bắt đầu.
