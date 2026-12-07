# ADR-008: Repository Pattern, Domain Contracts & Hybrid FSRS Scheduler

- Status: Accepted (2026-12-07)
- Date: 2026-12-07
- Owners: KAS project
- Related ADRs: [ADR-003, ADR-005, ADR-006, ADR-010, ADR-011]

## Context
Trong mã nguồn KAS v3.0.0:
- 10 module trong `ops/`, `ai/`, `sync/` truy cập trực tiếp `db._conn.execute(...)` (không có lớp Repository ngăn cách), làm rò rỉ chi tiết SQLite/JSON khắp tầng nghiệp vụ và gây lỗi thiếu đồng bộ (ví dụ CRUD ghi thẳng SQLite mà không ghi `sync_oplog`, `AcademicStore.get_note()` quét toàn bảng `notes` bỏ qua `knowledge_links`).
- **Phát hiện đặc biệt về FSRS (`R-22`):** `ops/spaced_repetition.py:29-168` khai báo 19 trọng số FSRS v4.5 (`FSRS_W`), nhưng áp dụng thêm hệ số tùy biến sau tính toán (`interval * 0.8` cho Hard, `interval * 1.25` cho Easy) và không dùng `w[17..18]` (same-day review). Quan trọng hơn, `sync/hlc_crdt.py:667` gọi trực tiếp `fsrs_schedule` để tái tính toán trạng thái thẻ khi đồng bộ G-Set `flashcard_reviews`.
- Chủ dự án đã chốt **phương án Hybrid cho FSRS (Quyết định #6):** giữ FSRS tùy biến hiện tại làm Legacy để bảo toàn tương thích và replay 100% dữ liệu KAS v3.0, đồng thời chuẩn hóa FSRS-4.5 upstream làm scheduler chính thức cho dữ liệu mới, quản lý phiên bản thuật toán **độc lập với `schema_rev`**.

## Decision
1. **Repository Pattern chuẩn hóa tại `kas_domain`:**
   - Mọi truy cập dữ liệu đi qua các abstract interfaces trong `kas_domain` (`VaultRepository`, `DocumentRepository`, `NoteRepository`, `AnnotationRepository`, `CitationRepository`, `CanvasRepository`, `FlashcardRepository`, `RevisionRepository`, `SyncOplogRepository`, `UndoRepository`, `SearchRepository`).
   - Mọi mutation nghiệp vụ trên thực thể đồng bộ đều đi qua Repository implementation trong `kas_database` (Drift), bảo đảm **trong cùng 1 transaction nguyên tử** cập nhật cả bảng đích + FTS5 + `sync_oplog` (khi M8 kích hoạt) + `undo_batches` (nếu có).
2. **Định danh & Hợp đồng Domain bất biến:**
   - Bảo toàn 100% định dạng ID cũ khi đọc/di trú (`doc_uid`, `note_id`, `ann_id`, `card_id`, `canvas_id`, `rev_id`, `op_id`).
   - Sinh ID mới bằng **UUIDv7** (48-bit timestamp + ≥74-bit ngẫu nhiên) — chấm dứt lỗi trùng khóa do cắt `[:12]` / `[:14]` hoặc `batch_id` theo giây trong legacy (`R-13`).
   - Chuẩn hóa kết quả lỗi bằng sealed class `KasResult<T>` / `KasFailure` thay vì trả dict `{"ok": False}` rời rạc.
3. **Hybrid FSRS Scheduler (`kas_fsrs` — Độc lập với `schema_rev`):**
   - Định nghĩa giao diện `FsrsScheduler` và enum/identifier độc lập `FsrsAlgorithmVersion`:
     - `fsrs_kas_legacy_v1`: triển khai khớp 100% toán học với `ops/spaced_repetition.py:29-168` (gồm post-multiplier `0.8`/`1.25` và bỏ qua `w[17..18]`). Dùng mặc định cho **toàn bộ thẻ di trú từ KAS v3.0** và khi replay `flashcard_reviews` của thẻ legacy.
     - `fsrs_4_5_upstream`: triển khai chuẩn xác theo đặc tả Open Spaced Repetition FSRS-4.5 upstream (bao gồm `w[17..18]` cho ôn tập cùng ngày, không post-multiplier ngoài chuẩn). Dùng làm **scheduler chính thức mặc định cho mọi thẻ tạo mới** trong KAS NEXT.
   - Lưu tường minh cột `scheduler_version TEXT NOT NULL` trên bảng `flashcards` (và trong payload `sync_oplog` của `flashcard`/`flashcard_review`) — **tách biệt hoàn toàn khỏi `schema_rev` của SQLite/oplog**, cho phép nâng cấp FSRS-5/FSRS-6 sau này mà không cần sửa cấu trúc migration schema tổng.

## Alternatives
- **Ghi đè toàn bộ bằng FSRS-4.5 upstream:** Gây sai lệch lịch ôn tập khi replay `flashcard_reviews` giữa thiết bị KAS v3.0 và KAS NEXT (phá vỡ tính hội tụ CRDT).
- **Giữ mãi công thức tùy biến KAS v3.0:** Kém chính xác hơn chuẩn FSRS-4.5 upstream (bỏ qua same-day reviews) và khó áp dụng tối ưu trọng số chuẩn trong tương lai.
- **Gắn phiên bản FSRS vào `schema_rev`:** Ràng buộc cứng logic thuật toán vào phiên bản bảng DB, khiến mọi nâng cấp thuật toán phải bump schema DB không cần thiết.

## Consequences
- **Tích cực:** Cô lập hoàn toàn Domain khỏi SQLite/Drift; chấm dứt lỗi CRUD quên ghi `sync_oplog` hay quên đồng bộ FTS5; bảo toàn 100% tương thích replay dữ liệu v3.0 đồng thời mở đường chuẩn hóa FSRS-4.5+ sạch sẽ.
- **Tiêu cực / Trade-offs:** Phải duy trì và kiểm thử 2 bộ test vectors song song cho `fsrs_kas_legacy_v1` và `fsrs_4_5_upstream` trong `kas_fsrs`.

## Risks
- Sai lệch dấu phẩy động (floating-point rounding) giữa Python `math.pow/exp` và Dart `dart:math` khi replay `fsrs_kas_legacy_v1`. *Giảm thiểu:* Sinh bộ **golden test vectors JSON** trực tiếp từ `ops/spaced_repetition.py` (≥100 chuỗi review đa dạng) và xác minh sai số `< 1e-6` ngày trên Dart!

## Validation Plan
- **M3:** Kiểm chứng mọi Repository contract có in-memory fake + Drift integration tests.
- **M5:** Chạy golden test vectors đối chiếu `fsrs_kas_legacy_v1` (Dart) với `ops/spaced_repetition.py` (Python) đạt khớp 100%, và đối chiếu `fsrs_4_5_upstream` với bộ test chuẩn của Open Spaced Repetition.
- **M8:** Kiểm chứng CRDT replay hội tụ trên cả thẻ `fsrs_kas_legacy_v1` lẫn `fsrs_4_5_upstream`.

## Rollback / Revisit Conditions
- Có thể cung cấp công cụ opt-in "Chuyển thẻ Legacy sang FSRS-4.5 chuẩn" cho người dùng ở M5+; chỉ nghỉ hưu `fsrs_kas_legacy_v1` khi 100% thiết bị KAS v3.0 đã ngừng hoạt động và người dùng đã hoàn tất chuyển đổi.
