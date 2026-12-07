# ADR-004: Kiến trúc Local-First, Bảo mật Bí mật & Kiểm soát Dữ liệu Egress

- Status: Accepted (2026-12-07)
- Date: 2026-12-07
- Owners: KAS project
- Related ADRs: [ADR-005, ADR-009, ADR-011, ADR-014, ADR-015]

## Context
KAS phục vụ học tập và nghiên cứu cá nhân chứa tài liệu bản quyền, ghi chú nghiên cứu riêng tư và thông tin xác thực đám mây/AI. Kiểm kê M0 phát hiện các khoảng trống bảo mật đáng kể dù KAS mang triết lý Local-First:
- Bí mật (`account.json`, `token.json`, `credentials.json`, `integrations.json`, `ai_config.json`) lưu JSON văn bản thuần (`chmod 0o600` vô hiệu trên Windows NTFS).
- `AndroidManifest.xml:20` bật `android:allowBackup="true"` có nguy cơ tải DB/token lên Google Auto Backup.
- Bật AI provider cho Chat tự động cho phép gửi nội dung tệp ở batch naming (`ai/naming_ai.py`) và biến môi trường tự kích hoạt Vision-LLM (`vision_llm.py`).
- Đồng bộ LAN và mã PIN ghép nối truyền qua HTTP không mã hóa.

## Decision
1. **Local-First tuyệt đối:** 100% tính năng cốt lõi (Vault Explorer, Document Library, PDF Reader, Notes, Wikilinks, Graph, Canvas, FSRS, FTS5 Search, Study Studio offline) hoạt động hoàn toàn offline không cần Internet hay tài khoản đám mây.
2. **Lưu trữ bí mật chuẩn OS:**
   - Windows: **Windows Credential Manager / DPAPI** (không lưu token/API key dạng JSON trần).
   - Android: **Android Keystore (`EncryptedSharedPreferences`)** + `BiometricPrompt` (tùy chọn App Lock), kèm `android:allowBackup="false"` (hoặc `dataExtractionRules` loại trừ toàn bộ DB & secrets).
3. **Chính sách kiểm soát Egress tường minh:**
   - Zero telemetry mặc định.
   - Tách quyền opt-in độc lập cho từng kênh ra ngoài: Cloud Storage Sync, Citation API Lookup, AI Chat, Remote Embeddings, Naming AI, Vision/Audio LLM.
   - Không truyền API key trên URL query string; redaction tự động mọi thông tin nhạy cảm trong logs/crash reports.
4. **Phân tách đồng bộ thành tầng độc lập (`kas_sync`):** Đồng bộ Cloud/LAN không bao giờ chặn thao tác đọc/ghi cục bộ.

## Alternatives
- **Cloud-First / Server tập trung:** Trái hoàn toàn triết lý sở hữu dữ liệu cá nhân của KAS, tốn hạ tầng vận hành và không dùng được offline.
- **Giữ file JSON + tự mã hóa bằng mật khẩu ứng dụng:** Tăng gánh nặng UX khi người dùng không bật App Lock và kém an toàn hơn Keystore/DPAPI của hệ điều hành.

## Consequences
- **Tích cực:** Bảo vệ mạnh mẽ bí mật trên cả Windows đa người dùng và Android; người dùng kiểm soát 100% dữ liệu rời máy; ứng dụng phản hồi tức thì khi offline.
- **Tiêu cực / Trade-offs:** Cần viết/tích hợp lớp `SecretStore` riêng cho Windows & Android trong `kas_platform`; quá trình di trú từ v3.0 cần nhập một lần các token từ JSON cũ sang OS secure storage rồi cảnh báo xóa tệp trần.

## Risks
- Khác biệt hành vi của `flutter_secure_storage` trên một số bản Windows/Android cũ (ví dụ lỗi Android Keystore khi khôi phục thiết bị). *Giảm thiểu:* Kiểm thử trên cả 2 nền tảng và có cơ chế phát hiện khóa hỏng + hướng dẫn xác thực lại an toàn.

## Validation Plan
- Unit tests kiểm tra 0 outbound HTTP calls trong mọi workflow offline (MVP M5).
- Integration tests xác minh `SecretStore` đọc/ghi/xóa trên Windows Credential Manager & Android Keystore và kiểm tra `AndroidManifest.xml` có `allowBackup="false"`.
- Security review kiểm tra log output không rò rỉ token/PIN/key/nội dung tài liệu.

## Rollback / Revisit Conditions
- Nếu người dùng doanh nghiệp/nhóm nghiên cứu yêu cầu chế độ portable USB trên Windows không gắn DPAPI máy cục bộ, có thể cân nhắc tùy chọn vault-encrypted keyring mở bằng passphrase riêng trong bản phát hành hậu M11.
