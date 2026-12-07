# Rule 04 — Security, Privacy, MCP/Plugin Safety & Definition of Done

> **Áp dụng cho:** Toàn bộ mã nguồn mới (Flutter/Dart + Rust) và các bản vá bảo mật cho hệ thống cũ.  
> **Tham chiếu ADR:** `ADR-004`, `ADR-011`, `ADR-014`, `ADR-015`.

## 1. Bảo Mật Bí Mật & Dữ Liệu Cục Bộ

- **Cấm lưu bí mật dưới dạng JSON trần:** Không lưu OAuth tokens, API keys, GitHub PAT, mật khẩu WebDAV/S3 hay session tokens trong tệp văn bản thuần trên đĩa.
  - **Windows:** Dùng Windows Credential Manager / DPAPI (`CryptProtectData`).
  - **Android:** Dùng **Android Keystore** (`EncryptedSharedPreferences`) + `BiometricPrompt` (tùy chọn App Lock).
- **Android Auto Backup:** Đặt `android:allowBackup="false"` (hoặc cấu hình `dataExtractionRules` loại trừ hoàn toàn DB, tokens, cấu hình và tệp kho) để ngăn rò rỉ dữ liệu lên Google Backup.
- **Logging Redaction:** Không bao giờ log nội dung tài liệu, tokens, credentials, `Basic`/`Bearer` headers, `user:pass@`, `?key=`, AWS keys, cookies hay mã PIN.

## 2. Bảo Mật Mạng, LAN Sync & HTTP Nhúng

- **Không bao giờ phơi OS Shell qua HTTP/LAN:** Không port `/api/terminal/*` (`host` mode) sang HTTP API của KAS NEXT.
- **Hạn chế tối đa bề mặt HTTP:** Chỉ mở HTTP listener nhúng cho:
  1. **MCP Streamable HTTP** (`/mcp`) trên loopback desktop (`127.0.0.1`).
  2. **Wi-Fi LAN P2P Sync** (opt-in tường minh bởi người dùng).
- **LAN Transport Security:** Thay thế HTTP trần + mã PIN đa dụng bằng **TLS tự ký ghim vân tay (fingerprint pinning qua QR) / PAKE**, mã PIN 1 lần dùng (tự hủy sau khi ghép đôi thành công), rate-limiting bền vững, và `Origin` guard nghiêm ngặt (từ chối `Origin: null`).
- **Cloud Adapters:** Mọi kết nối mạng (Google Drive, WebDAV, S3, CrossRef/OpenAlex/arXiv, AI providers) bắt buộc có `timeout`, `retry/backoff` kèm jitter, `cancellation`, streaming I/O (không nạp toàn file lớn vào RAM) và error mapping rõ ràng.

## 3. Bảo Mật AI, MCP `2026-07-28` & Plugin System

- **Kiểm soát dữ liệu rời khỏi máy (AI Egress):**
  - Mặc định 100% offline (`builtin_offline` + `local_tfidf`/local search).
  - Tách cấu hình & opt-in tường minh riêng biệt cho Chat, Embedding, Naming AI và Vision/Audio LLM — bật AI cho Chat không được âm thầm bật gửi dữ liệu cho batch naming hay vision.
  - Không truyền API key trên URL query string (dùng HTTP headers như `x-goog-api-key`, `Authorization: Bearer`).
- **MCP 3-Layer Defense hoàn chỉnh:**
  1. Progressive Tool Discovery (chỉ mở công cụ được phép / đã khám phá).
  2. Capability Policy (`read_only` mặc định, `scoped_write` gắn `destructiveHint=True` cho mọi thao tác ghi đè/sửa đĩa, `full_local` opt-in) + immutable `mcp_audit_log`.
  3. Untrusted Content Fencing (chống escape không phân biệt hoa/thường) + IPI Scanner áp dụng cho **CẢ `resources/read` VÀ mọi `tools/call` trả nội dung kho**, kèm **VaultRootJail** bắt buộc trên mọi công cụ nhận đường dẫn.
- **Plugin Capability Model:** Nghiêm cấm dynamic arbitrary code loading trong tiến trình chính. Mọi plugin phải khai báo manifest + least-privilege capabilities, bị cô lập (declarative / out-of-process MCP / WASM) và plugin đang tắt **tuyệt đối không được nạp hay thực thi bất kỳ mã nào**.

## 4. Cổng Nghiệm Thu Tối Thiểu Trước Khi Báo Hoàn Thành

Không agent nào được báo hoàn thành nhiệm vụ nếu chưa:
1. Chạy đầy đủ formatter + linter + type-checker tương ứng với ngôn ngữ đã sửa.
2. Chạy test tự động chứng minh cả happy path lẫn edge/failure cases.
3. Đối chiếu rằng không vi phạm bất biến nền tảng (Windows + Android, SHA-1 cố định, không phá dữ liệu cũ).
4. Báo cáo rõ: phạm vi, tệp thay đổi, lệnh đã chạy & kết quả thực tế, rủi ro/giới hạn còn lại.
