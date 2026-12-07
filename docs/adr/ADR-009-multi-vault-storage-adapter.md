# ADR-009: Multi-Vault Storage Adapter (Local FS, Android SAF, Google Drive API & Cloud)

- Status: Accepted (2026-12-07)
- Date: 2026-12-07
- Owners: KAS project
- Related ADRs: [ADR-001, ADR-004, ADR-005, ADR-010]

## Context
M0 xác minh KAS v3.0 hỗ trợ 5 loại kho (`local`, `gdrive`, `webdav`, `s3`, `rclone`) thông qua `DriveProtocol` (`core/drive_base.py`, 21 phương thức), nhưng tồn tại các khiếm khuyết lớn:
- **Định danh kho yếu (`core/vaults.py`):** Chỉ dùng `slug` từ tên, không có UUID bất biến; `KAS_DATA_DIR` trên Android làm mọi kho đè chung 1 DB (`R-02`, đã có hotfix trên `main`).
- **LocalFS (`core/local_fs.py`):** ID dạng `loc:<rel_path>` đổi mỗi khi rename/move; thiếu chặn path traversal trong `mkdir`/`rename`/`copy`.
- **Android SAF:** `MainActivity.java` chỉ lưu URI `content://` vào `SharedPreferences`, Python không đọc/ghi trực tiếp được cây SAF.
- **Cloud Backends (`core/cloud_backends.py`):** `S3Backend.ls()` không phân trang (cắt cụt 1.000 mục) và hỏng rename thư mục; `WebDAVBackend` gửi `Overwrite: T` ghi đè âm thầm; 0 retry/backoff; upload/download đọc toàn bộ file vào RAM; `capabilities()` lệch schema giữa các backend.
- Chủ dự án đã chốt: **Google Drive API là cloud adapter ưu tiên đầu tiên ở M4** (sau Local FS + Android SAF).

## Decision
1. **Định danh kho bất biến (`VaultIdentity`):**
   - Mỗi kho có `vault_id` (UUIDv7 bất biến, sinh 1 lần khi tạo/import) bên cạnh `slug` hiển thị và `root_uri`; thư mục dữ liệu luôn tách riêng theo `vault_id` (hoặc `slug` đã chuẩn hóa kèm bảng ánh xạ trong registry) trên cả Windows và Android.
2. **Hợp đồng `StorageAdapter` thống nhất trong `kas_vault`:**
   - Tách rõ khả năng (capability flags: `supportsStreaming`, `supportsChangesFeed`, `supportsTrash`, `supportsRangeRead`, `isCaseSensitive`) thay vì nhồi 21 method vào một protocol duy nhất.
   - Bắt buộc **streaming I/O (`Stream<List<int>>`)** cho mọi read/write/upload/download (cấm nạp toàn tệp vào RAM).
   - Bắt buộc **path normalization + `VaultRootJail`** chống path traversal & symlink escape ngay tại tầng adapter.
   - Bắt buộc **timeout, exponential backoff có jitter, cancellation token và phân trang đầy đủ** trên mọi cloud adapter.
3. **Thứ tự triển khai theo mốc:**
   - **M4 (Cốt lõi MVP):**
     1. `LocalFsStorageAdapter` (Windows NTFS + Android app-private/external paths).
     2. `AndroidSafStorageAdapter` (MethodChannel Kotlin/Java dùng `androidx.documentfile.provider.DocumentFile` & `ContentResolver` với `takePersistableUriPermission` thật sự đọc/ghi/stream được `content://`).
     3. **Google Drive API v3 Adapter (Ưu tiên cloud #1 — Quyết định #5):** Dùng Dart `dio` gọi trực tiếp Google Drive REST v3 + gzip + Changes API (`startPageToken`/`changes.list`), xác thực OAuth 2.0 PKCE (`flutter_appauth` Chrome Custom Tabs trên Android với scheme `io.github.kariusnocr.kas` + loopback `127.0.0.1` trên Windows), lưu token trong OS `SecretStore` (`ADR-004`).
   - **Hậu MVP (M6/M8 theo nhu cầu):** `WebDavStorageAdapter` (RFC 4918, kiểm tra `If-None-Match`/tồn tại trước ghi đè), `S3StorageAdapter` (AWS SigV4 thuần Dart + `ContinuationToken` pagination + multipart upload), và `RcloneStorageAdapter` (Windows desktop tùy chọn).

## Alternatives
- **Giữ nguyên `google-api-python-client` qua worker:** Không dùng được trên Android Flutter không có Chaquopy và gây chi phí IPC cao.
- **Dùng `MANAGE_EXTERNAL_STORAGE` làm đường duy nhất trên Android:** Rủi ro chính sách phân phối, người dùng không muốn cấp quyền toàn bộ bộ nhớ vẫn cần SAF hoạt động thật.

## Consequences
- **Tích cực:** Chấm dứt OOM trên tệp lớn, chấm dứt lỗi cắt cụt 1.000 mục S3, Android SAF hoạt động thật, Google Drive API nhẹ hơn rất nhiều so với SDK Python và đồng nhất trên Windows/Android.
- **Tiêu cực / Trade-offs:** Android SAF (`DocumentFile`) chậm hơn đáng kể so với POSIX `dart:io` khi duyệt cây sâu — cần cache siêu dữ liệu cây trong Drift và chạy quét gia tăng trên background isolate.

## Risks
- Thay đổi hành vi OAuth Google Cloud trên Android/Windows hoặc hết hạn refresh token. *Giảm thiểu:* Giữ nguyên `applicationId` + SHA-1 cố định (`io.github.kariusnocr.kas`), kiểm thử full OAuth PKCE trên cả 2 nền tảng.
- Hiệu năng SAF trên thư mục Android >5.000 tệp. *Giảm thiểu:* Benchmark thực tế trên máy Android ở M4, dùng `ContentResolver.query` trực tiếp thay `DocumentFile.listFiles()` khi cần tăng tốc 10×.

## Validation Plan
- **M4:** Contract test suite chạy cùng 1 bộ test (list, stat, stream read/write, mkdir, rename, move, quarantine, traversal rejection) cho `LocalFsStorageAdapter`, `AndroidSafStorageAdapter` (Android instrumentation test), và `GoogleDriveStorageAdapter` (mock HTTP + live smoke test có opt-in).

## Rollback / Revisit Conditions
- Nếu `DocumentFile` trên Android quá chậm, chuyển nội bộ `AndroidSafStorageAdapter` sang truy vấn trực tiếp `DocumentsContract.buildChildDocumentsUriUsingTree` + `ContentResolver.query` (giữ nguyên hoàn toàn hợp đồng Dart).
