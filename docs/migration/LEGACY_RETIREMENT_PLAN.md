# KAS M0 — Legacy Retirement Plan (`LEGACY_RETIREMENT_PLAN.md`)

> **Nguyên tắc bất di bất dịch (Mục 3.2 & 3.3 Master Plan):** **Không big-bang rewrite. Không xóa SPA/PWA hoặc Python core trong giai đoạn đầu.** Hệ thống cũ (`src/karius_academic_system/`, `packaging/`) tiếp tục duy trì ổn định trên nhánh `main` trong suốt quá trình xây dựng song song cho đến khi từng phân hệ đạt đầy đủ tiêu chí Quality Gates (`G0`–`G6`) và được chủ dự án phê duyệt nghỉ hưu.  
> **Quy ước nhãn:** `[VERIFIED]`, `[INFERRED]`, `[UNKNOWN]`.

---

## 1. Phân loại lộ trình nghỉ hưu theo từng nhóm thành phần cũ

| Nhóm thành phần Legacy | Đường dẫn nguồn `[VERIFIED]` | Chiến lược chuyển tiếp `[INFERRED]` | Mốc sớm nhất có thể đóng băng / nghỉ hưu | Điều kiện tiên quyết để nghỉ hưu (Exit Criteria) |
| :--- | :--- | :--- | :---: | :--- |
| **1. Mã chết & Bảng chết (Zero-risk cleanup sau M0/M1)** | `core/models.py` (`StorageItem`, `PipelineStepResult`); 3 bảng DB chết (`folder_metadata`, `shortcuts`, `catalog_state`); `ops/ingestor.py` (`TOPIC_ROUTES` đã bị thay bởi `smart_rules.py`); `digitizer/{docx_builder,drive_sync,text_normalizer}.py` | Không port sang Flutter/Dart; đánh dấu `@deprecated` (không xóa ngay trong M0) | M11 (hoặc tách đợt dọn legacy riêng được duyệt) | Xác nhận 0 người dùng/plugin phụ thuộc |
| **2. Đường dẫn nguy hiểm bảo mật (Cần tắt/cô lập sớm)** | `web/routes_terminal.py` + `cli/terminal.py` (`host` shell qua HTTP); `web/v1_handlers_admin.py` (`POST /api/agent/execute`, legacy `POST /api/mcp`); `web/routes_v1_compat.py` (`/api/console/run`) | **Tuyệt đối không port sang HTTP API mới.** Nếu Python legacy tiếp tục phục vụ người dùng trong thời gian chuyển đổi, cần bản vá bảo mật nóng (hotfix riêng trên `main` nếu chủ dự án duyệt) | Khuyến nghị tắt ngay trong nhánh KAS NEXT; nghỉ hưu hoàn toàn ở M11 | Không còn bề mặt RCE qua HTTP; người dùng dùng UI Flutter hoặc MCP `/mcp` chuẩn |
| **3. Cơ chế Dual-Write JSON ↔ SQLite** | `store/legacy_compat.py` (`storage_index.json`), các file log JSON rời (`quarantine_log.json`, `transfer_log.json`, `sheets_sync_state.json`) | Chỉ viết **One-Way Read-Only Importer** trong `migration/kas_migration/` (M3); không ghi lại `storage_index.json` từ Flutter | M3 (ngừng phụ thuộc trong KAS NEXT) → M11 (xóa legacy) | 100% kiểm chứng integrity import từ bản sao `kas.db` + `storage.db` + `storage_index.json` |
| **4. Web SPA/PWA & Dual HTTP Server (UI Layer)** | `web/static/*` (19 tệp, 18,046L), `web/app.py`, `web/routes_*.py` (261 tuyến), `web/desktop.py`, `web/lifecycle.py` | Giữ nguyên hệ thống cũ vận hành song song suốt M2–M10; mỗi mốc M5/M6/M7/M8/M9 đóng dấu Feature Parity tương ứng | **M11 (Cutover)** | Đạt Feature Parity đã duyệt trên Windows & Android; 0 lỗi Critical/High; rollback window hoàn tất |
| **5. Android Chaquopy APK Shell** | `packaging/android/` (`MainActivity.java` 1,536L, `KasSyncJobService.java`, `KasFileProvider.java`, `kas_android_boot.py`, Chaquopy Python 3.11) | Thay thế tại M11 bằng Flutter Android APK dùng **cùng `applicationId = io.github.kariusnocr.kas`** và **cùng Release Keystore (SHA-1 cố định)** với `versionCode > 30000` | **M11 (Cutover)** | Kiểm thử cài đè nâng cấp trực tiếp từ `v3.0.0` (Chaquopy) → Flutter APK trên máy thật/emulator bảo toàn 100% dữ liệu `<filesDir>/kas/` |
| **6. Windows SAC-Safe Python Installer & PyInstaller `.exe`** | `packaging/windows/*.{ps1,cmd}`, `packaging/build_sac_bundle.py`, `packaging/pyinstaller.spec`, `ops/{setup_tools,updater,uninstaller}.py` | Giữ song song trong toàn bộ quá trình chuyển đổi; **chỉ nghỉ hưu sau khi bài toán Windows 11 Smart App Control (code signing / MSIX) cho Flutter Windows được giải quyết triệt để!** | **M11 (hoặc giữ làm fallback nếu chưa có chứng chỉ ký số Windows)** | Flutter Windows build vượt Windows 11 SAC (ký số Authenticode/Trusted Signing hoặc MSIX); có bộ cài & gỡ cài đặt an toàn đã kiểm thử |
| **7. Python Core Business Logic (`core/`, `store/`, `ops/`, `ai/`, `sync/`)** | ~55,000 LOC Python nghiệp vụ (Vaults, DB, Explorer, Second Brain, Canvas, FSRS, RAG, Sync, MCP) | Chuyển dần theo từng nhóm module (M3→M9), di dời mã cũ vào `legacy/python_core/` ở giai đoạn cuối trước khi xóa | **M11** | Mọi module đạt G3 (Functional Parity), G4 (Data Integrity), G5 (Cross-Platform) |
| **8. Digitizer Studio & Media Heavy Engines (Ngoại lệ chuyển tiếp)** | `studio/` (OCR/HTR/ASR/VAD/Vision-LLM/Builders), `media/`, `digitizer/` | **Giữ làm Python Worker / Sidecar Bridge độc lập có version (JSON-RPC stdio)** trên Windows desktop sau M6 nếu PoC Dart/Rust/ONNX chưa đạt CER/WER tiếng Việt tương đương | **Sau M11 (M12+ / hậu cutover)** | PoC native/ONNX/Rust chứng minh chất lượng CER/WER, layout, tốc độ, bộ nhớ tương đương hoặc tốt hơn trên tập dữ liệu chuẩn tiếng Việt |
| **9. DevOps Tools & Official Website** | `sync/drive_deploy.py`, `sync/github_sync.py`, `packaging/sync_version.py`, `website/` | `website/` tiếp tục là trang chủ GitHub Pages (cập nhật nội dung cho KAS NEXT khi M11 phát hành); `sync_version.py` mở rộng để đồng bộ cả `pubspec.yaml` & `Cargo.toml`; `drive_deploy`/`github_sync` tách thành scripts bảo trì nội bộ | Cập nhật dần ở M2 & M11 | `website/` Playwright E2E (50 tests) xanh; SSOT versioning đồng bộ đa ngôn ngữ |

---

## 2. Cơ chế vận hành song song (Coexistence) & Bảo vệ dữ liệu trong giai đoạn chuyển tiếp `[INFERRED]`

1. **Tách biệt thư mục dữ liệu trong giai đoạn thử nghiệm (M2–M10):**
   - Trong suốt giai đoạn phát triển & beta, KAS NEXT (Flutter) mặc định lưu dữ liệu đích tại thư mục riêng (ví dụ `~/.local/share/kas_next/` hoặc bản sao được import), **tuyệt đối không ghi trực tiếp vào `kas.db` đang được KAS Python v3.0 sử dụng**.
   - Nếu mở cùng một thư mục kho tệp (`<vault_root>`), không cho phép chạy đồng thời cả hai tiến trình ghi (dùng khóa tệp tư vấn `.kas_lock` + cảnh báo rõ cho người dùng).
2. **Import 1 chiều, không phá hủy nguồn:**
   - Công cụ `kas_migration` đọc `vaults.toml` và `kas.db` / `storage.db` cũ ở chế độ read-only, tạo bản sao lưu có `SHA-256`, import sang Drift DB, sinh `IntegrityReport` và `ConflictReport`.
   - Nguồn dữ liệu cũ (`~/.local/share/kas/` và `<filesDir>/kas/`) được giữ nguyên ở trạng thái chỉ đọc trong suốt **Rollback Window** (khuyến nghị tối thiểu 30 ngày sau cutover).
3. **Diễn tập Rollback (Bắt buộc trước M11):**
   - **Windows:** Gỡ bản Flutter hoặc chạy lại bản KAS v3.0 SAC-safe trỏ về bản backup/read-only `kas.db` cũ và xác minh dữ liệu nguyên vẹn.
   - **Android:** Lưu ý Android **không cho hạ cấp (downgrade) `versionCode` khi cài đè APK** (từ `40000` xuống `30000`) nếu không gỡ app — vì vậy bản Flutter Android **bắt buộc** hỗ trợ xuất bản sao lưu nén toàn bộ kho + DB ra thư mục người dùng chọn (SAF) trước khi nâng cấp!

---

## 3. Cổng phê duyệt Cutover & Nghỉ hưu (M11 Checklist — Gắn với Mục 9 Master Plan) `[INFERRED]`

Chỉ thực hiện đóng băng/gỡ bỏ SPA/PWA và Python core khi **100% điều kiện sau đạt bằng chứng thực tế**:
- [ ] **Feature Parity (`G3`):** Toàn bộ tính năng trong phạm vi cutover đã phê duyệt đạt parity (đã xử lý hoặc quyết định rõ các phần giữ Python worker chuyển tiếp như OCR/HTR/ASR).
- [ ] **Data Integrity (`G4`):** Di trú thử nghiệm trên tập kho thật/mô phỏng đa dạng (Schema v5/v8/v9, nhiều kho, tiếng Việt NFC, embeddings, FSRS, HLC oplog) đạt 0 mất dữ liệu; `integrity_checker` đạt 100%; backup & restore drill thành công trên cả Windows và Android.
- [ ] **Cross-Platform (`G5`):** Build và integration test tự động xanh trên cả **Windows x64** và **Android `arm64-v8a`** (kiểm chứng cả Android 15 16 KB page size & cài đè nâng cấp APK cùng chứng chỉ SHA-1 cố định).
- [ ] **Windows SAC Readiness (`G6`):** Chiến lược phân phối trên Windows 11 Smart App Control (ký số Authenticode/Trusted Signing hoặc MSIX) đã được xác minh thực tế.
- [ ] **Security Review (`G6`):** Đã xử lý toàn bộ rủi ro Critical/High trong `MIGRATION_RISK_REGISTER.md` (không còn RCE HTTP, không lưu bí mật dạng JSON trần, vá đầy đủ 3 lớp MCP, tắt `allowBackup` Android, mã hóa LAN Sync).
- [ ] **Rollback Plan (`G6`):** Có hướng dẫn & diễn tập rollback đã xác minh và quy định rõ thời gian Rollback Window.
- [ ] **Owner Sign-off:** Chủ dự án phê duyệt chính thức bằng văn bản trước khi chuyển `src/karius_academic_system/` vào `legacy/python_core/` hoặc gỡ bỏ.
