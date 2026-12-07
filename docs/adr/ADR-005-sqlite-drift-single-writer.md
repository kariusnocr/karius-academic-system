# ADR-005: SQLite + Drift (Single-Writer Ownership, WAL, FTS5 & 16 KB ELF Alignment)

- Status: Accepted (2026-12-07)
- Date: 2026-12-07
- Owners: KAS project
- Related ADRs: [ADR-001, ADR-002, ADR-008, ADR-010, ADR-012]

## Context
M0 xác minh KAS `v3.0.0` sử dụng 3 tệp SQLite (`kas.db` WAL Schema v9 với 36 bảng logic + 44 index + 3 FTS5 + `chunks_vec0` động; `sessions.db`; `jobs.db`). Tuy nhiên tầng DB cũ có nhiều khiếm khuyết:
- 27+ tệp mở `StorageDB()` ngắn hạn không có pool, chạy `executescript(_SCHEMA_SQL)` mỗi lần mở, **không có `PRAGMA busy_timeout`**, và 3 module gọi `db._conn.execute` không khóa `db._lock`.
- Không có bảng `schema_migrations`, migration không chạy trong 1 transaction nguyên tử, và thiếu index cho `doc_chunks(doc_uid)` & `collection_items(doc_uid)`.
- Khi tích hợp Rust FFI và Android 15 (`targetSdk 35`), cần quy định rõ quyền sở hữu ghi DB để chống `SQLITE_BUSY`/hỏng dữ liệu và đảm bảo binary `libsqlite3.so` đạt 16 KB ELF alignment.

## Decision
1. Sử dụng **SQLite + Drift (`package:drift`, `package:sqlite3`, `sqlite3_flutter_libs`)** làm tầng truy cập dữ liệu duy nhất cho cả Flutter (Windows & Android) và `apps/kas_cli` (dùng `NativeDatabase` với thư viện SQLite đóng gói có **FTS5 bật sẵn**).
2. **Single-Writer Ownership:** Mỗi kho đang mở có duy nhất 1 kết nối ghi Drift quản lý qua `VaultDatabaseManager` (chạy trên background isolate của Drift để không block UI thread). **Rust tuyệt đối không mở kết nối ghi song song vào DB này.**
3. **Chuẩn hóa PRAGMA bắt buộc:**
   - `PRAGMA journal_mode = WAL;`
   - `PRAGMA synchronous = NORMAL;`
   - `PRAGMA foreign_keys = ON;`
   - `PRAGMA busy_timeout = 10000;`
   - `PRAGMA temp_store = MEMORY;`
4. **Quản trị Schema tường minh:** Duy trì bảng `schema_migrations` bên cạnh `PRAGMA user_version` (Target khởi đầu `v10` tương thích cấu trúc dữ liệu `v9` + bổ sung cột/index còn thiếu như `doc_chunks(doc_uid)`, `collection_items(doc_uid)`, `flashcards.scheduler_version`, tách watermark inbound/outbound).
5. **FTS5 (`items_fts`, `chunks_fts`, `notes_fts`):** Sử dụng SQLite FTS5 (`unicode61`) đóng gói đồng nhất trên Windows và Android (loại bỏ nhánh fallback không-FTS5 cũ), đồng bộ cập nhật trong cùng transaction Drift.

## Alternatives
- **`sqflite` / `sqflite_common_ffi`:** Không có compile-time type-safe SQL, phải viết raw SQL thủ công dễ lặp lại lỗi thiếu cột như `StorageDB.get_document()` cũ.
- **Để Rust (`rusqlite` / `sqlx`) sở hữu toàn bộ SQLite:** Bắt buộc đẩy toàn bộ CRUD của 36 bảng qua FFI (tăng chi phí FFI cực lớn, trái nguyên tắc Dart-first & coarse-grained FFI trong Master Plan Mục 5.1).
- **ObjectBox / Isar:** Phá vỡ 100% tương thích định dạng SQLite mở của KAS, khó di trú/kiểm toán dữ liệu và thiếu FTS5 chuẩn.

## Consequences
- **Tích cực:** Compile-time checked SQL queries & schema migrations; hỗ trợ reactive `Stream` tự cập nhật UI; dùng chung 1 codebase DB giữa Windows, Android và `apps/kas_cli`; triệt tiêu lỗi `db._lock` và thiếu `busy_timeout`.
- **Tiêu cực / Trade-offs:** Cần bước `build_runner` sinh mã Drift; phải quản lý cẩn thận native `sqlite3.dll` (cho Windows + `kas_cli`) và `libsqlite3.so` (16 KB aligned cho Android 15).

## Risks
- `sqlite3_flutter_libs` phiên bản cũ có thể không đạt 16 KB ELF page alignment trên Android 15 (`targetSdk 35`) hoặc thiếu cờ `SQLITE_ENABLE_FTS5`.
- Mở DB `kas.db` có sẵn bảng ảo `chunks_vec0` khi chưa nạp extension `sqlite-vec` (chi tiết xử lý trong `ADR-012`).

## Validation Plan
- **M2/M3:** Viết integration test kiểm chứng `PRAGMA compile_options` có `ENABLE_FTS5`, `PRAGMA journal_mode == wal`, `PRAGMA busy_timeout == 10000`, `PRAGMA foreign_keys == 1` trên cả Windows x64 và Android `arm64-v8a`/`x86_64`.
- Kiểm chứng ELF 16 KB alignment của `libsqlite3.so` trong APK debug build ở M2.
- Chạy stress test đọc/ghi đồng thời từ UI + background indexing isolate.

## Rollback / Revisit Conditions
- Nếu `sqlite3_flutter_libs` không đáp ứng cờ biên dịch (ví dụ cần gắn `sqlite-vec` tĩnh), có thể chuyển sang tự cung cấp thư viện SQLite biên dịch chuẩn (vẫn giữ 100% tầng Drift phía trên).
