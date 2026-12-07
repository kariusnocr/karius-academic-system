# AGENTS.md — Karius Academic System (KAS NEXT) Governance & Engineering Charter

> **Repository:** `kariusnocr/karius-academic-system`  
> **Legacy Baseline (Stable on `main`):** KAS `v3.0.0` (Python 3.11+, SQLite WAL Schema v9, 261 API routes, 50 MCP tools, Windows SAC-Safe + Android Chaquopy APK `versionCode 30000`)  
> **Re-engineering Target (on `reengineering/kas-next`):** **Flutter/Dart + Rust (selective native core)** for **Windows 10/11 (x64)** and **Android 8.0–15+ (`arm64-v8a` + `x86_64`, `targetSdk 35`)** + full Dart CLI (`apps/kas_cli`).  
> **Master Specification:** [`docs/architecture/KAS_NEXT_MASTER_PLAN.md`](docs/architecture/KAS_NEXT_MASTER_PLAN.md) · **M0 Audit:** [`docs/migration/`](docs/migration/) · **ADRs:** [`docs/adr/`](docs/adr/)

---

## 1. Workflow Bắt Buộc (Analyze → Plan → Approve → Implement → Test → Report)

Mọi Agent làm việc trên repository này phải tuân thủ chu trình:
1. **Analyze:** Đọc mã nguồn thực tế, tests và tài liệu liên quan; xác minh giả định bằng bằng chứng từ code (không tin mù quáng README/docs).
2. **Plan:** Chia nhỏ nhiệm vụ có phạm vi, ranh giới tệp và tiêu chí nghiệm thu rõ ràng.
3. **Approve:** Trình bày kế hoạch hoặc ADR để chủ dự án phê duyệt trước khi thay đổi kiến trúc, hợp đồng công khai, schema hoặc xóa/di dời mã cũ.
4. **Implement:** Chỉ sửa trong phạm vi đã duyệt; không over-engineering; giữ hệ thống cũ chạy song song cho tới M11.
5. **Test:** Chạy formatter, static analyzer/linter, type-checker, unit/widget/integration tests tương ứng và ghi lại kết quả thực tế.
6. **Report:** Báo cáo đầy đủ theo mẫu Mục 20 của Master Plan (mục tiêu, bằng chứng xác minh, tệp thay đổi, lệnh & kết quả test, rủi ro, bước tiếp theo).

---

## 2. Quyết Định Chủ Dự Án Đã Chốt Sau M0 (2026-12-07)

| # | Chủ đề | Quyết định chính thức |
|---:| :--- | :--- |
| 1 | **Phân phối Windows 11 SAC** | Sử dụng **Microsoft Trusted Signing / chứng chỉ Authenticode / MSIX ký số** cho ứng dụng Flutter Windows. |
| 2 | **Phạm vi CLI `kas`** | Port đầy đủ CLI `kas` sang **`apps/kas_cli`** viết bằng Dart (`package:args`), dùng chung domain/application layer. |
| 3 | **Hotfix bảo mật nhánh `main`** | Tách thành 1 đợt hotfix nhỏ trên `main` trước (`fix/m0-critical-security-hotfix` — R-02, R-03, R-06). |
| 4 | **Mục tiêu Android & Termux** | Rust/Flutter Android ABI: **`arm64-v8a`** (bắt buộc) + **`x86_64`** (emulator); nâng **`targetSdk 35`** (Android 15, bắt buộc kiểm chứng **16 KB ELF page alignment**). Giữ `install_android_termux.sh` ở chế độ **legacy**. |
| 5 | **Cloud Backend ưu tiên M4** | **Google Drive API** là cloud adapter ưu tiên hàng đầu (sau Local FS + Android SAF). |
| 6 | **Thuật toán FSRS v4.5 (Hybrid)** | Giữ FSRS tùy biến hiện tại làm **Legacy** (`fsrs_kas_legacy_v1`) để bảo toàn 100% tương thích & replay dữ liệu KAS v3.0; chuẩn hóa **FSRS-4.5 upstream** (`fsrs_4_5_upstream`) làm scheduler chính thức cho dữ liệu mới; quản lý phiên bản thuật toán **độc lập với `schema_rev`**. |
| 7 | **Kiến trúc mục tiêu** | **Phương án B — Flutter/Dart + Rust**: Dart là mặc định cho UI/Application/Domain/DB/Vault/AI/MCP/CLI; Rust chỉ triển khai các core engine có bằng chứng profiling/benchmark và ADR được duyệt. |

---

## 3. Các Bất Biến Không Được Phá Vỡ

1. **Nền tảng hỗ trợ chính thức:** Chỉ **Windows 10/11 (x64)** và **Android 8.0+ (API 26–35)**. Không thêm cấu hình/liên kết phát hành macOS, Linux desktop binary hay Docker/GHCR.
2. **Chứng chỉ Android cố định (`io.github.kariusnocr.kas`):**
   - **SHA-1:** `FF:D4:BA:CE:3C:48:C1:53:AF:BC:44:B3:AD:FE:6D:5C:31:8B:61:BC`
   - **SHA-256:** `EC:65:9D:B8:08:53:33:6C:CE:BA:66:46:F2:3F:19:21:D6:2F:12:D3:DB:8B:6C:08:BE:7F:1F:51:14:1E:A0:96`
   - Không bao giờ thay đổi `applicationId`, keystore phát hành hoặc commit keystore/secrets vào Git.
3. **Không big-bang rewrite & Không xóa legacy sớm:** Không xóa `src/karius_academic_system/`, SPA/PWA, hoặc `packaging/` trước khi M11 đạt đầy đủ Quality Gates và được chủ dự án phê duyệt.
4. **An toàn dữ liệu (Ưu tiên #1):** Không bao giờ sửa/xóa `kas.db` nguồn hay dữ liệu tệp trong kho khi chưa có backup, migration map, integrity tests và rollback plan. **Drift (Dart)** là single-writer duy nhất cho SQLite đích; Rust tuyệt đối không tự mở kết nối ghi song song.
5. **Quy tắc Windows Legacy SAC-Safe:** Mọi `.ps1` và `.cmd` dưới `packaging/windows/` phải giữ **100% 7-bit ASCII + CRLF**, và `python3 packaging/sync_version.py --check` phải luôn xanh trên các nhánh chứa mã Python legacy.
6. **Zero Hardcoded Secrets/IDs & Zero Telemetry:** Không hardcode Folder ID, đường dẫn máy cá nhân, token, API key; không tự động gửi dữ liệu kho ra dịch vụ ngoài khi người dùng chưa bật tường minh.

---

## 4. Chiến Lược Git, Nhánh & Quy Ước Commit

- **`main`:** Nhánh sản xuất ổn định của hệ thống hiện hành (KAS v3.x). Chỉ nhận hotfix an toàn (`fix/*`) hoặc phát hành đã qua đầy đủ cổng kiểm thử.
- **`reengineering/kas-next`:** Nhánh tích hợp chính cho KAS NEXT (M0 → M11).
- **Feature branches:** Tách từ `reengineering/kas-next` theo quy ước `feat/kas-next-<module>`, `poc/<topic>`, `docs/<topic>`, `fix/<topic>`.
- **Cấm tuyệt đối:** Không `git push --force`, không xóa branch/tag/release, không viết lại lịch sử Git, không ghi đè thay đổi chưa commit của người dùng, không commit database thật/credentials.
- **Conventional Commits:** `<type>(<scope>): <concise summary>` với `<type>` ∈ `{feat, fix, docs, refactor, test, perf, build, ci, chore}`.

---

## 5. Chuẩn Mã Nguồn, Xử Lý Lỗi, Logging & Kiểm Thử

### Coding Standards
- **Dart / Flutter:** `dart format --set-exit-if-changed`, `dart analyze` / `flutter analyze` đạt **0 warnings/errors**; tuân thủ Clean Architecture (tầng `domain` không import `package:flutter/*`, `package:drift/*`, hay `dart:io` trực tiếp trừ kiểu giá trị an toàn); không dùng biến toàn cục khả biến cho active vault (dùng `VaultContext` bất biến qua Riverpod DI).
- **Rust (`rust/`):** `cargo fmt --check`, `cargo clippy --all-targets -- -D warnings`, `cargo test`; không `unwrap()`/`expect()` ở biên FFI; mọi panic bắt tại ranh giới FFI; cung cấp benchmark `criterion` so với Dart baseline.
- **Python Legacy (`src/`):** `ruff check src tests packaging`, `mypy src` (0 lỗi trên 100% tệp), `python3 packaging/sync_version.py --check`.

### Error Handling & Logging
- Dùng lớp lỗi miền có mã phân loại rõ ràng (`KasFailure` / sealed error hierarchy) ở Dart và enum mã lỗi chuẩn ở biên Rust FFI — không nuốt exception âm thầm (`except Exception: pass`).
- Structured logging có cấp độ (`DEBUG/INFO/WARN/ERROR`), **bắt buộc redaction** cho: Bearer/Basic auth, URL `user:pass@`, API keys (`sk-`, `AIza`, `ghp_`, `github_pat_`, `AKIA`), `x-goog-api-key`, query `?key=`, session cookies (`kas_session`, `kas_lan_device`), mã PIN ghép nối, và nội dung văn bản tài liệu riêng tư.

### Testing Policy
- **Domain & Application (Dart):** Unit tests thuần Dart cho mọi use case, quy tắc đặt tên, FSRS (cả 2 phiên bản), HLC/CRDT test vectors, Dataview, MCP policy.
- **Database & Migration:** Test di trú trên fixture `kas.db` v5/v8/v9 (bản sao), `PRAGMA integrity_check`, `foreign_key_check`, FTS5 tiếng Việt NFC/không dấu, backup & restore roundtrip.
- **UI & Cross-Platform:** Widget tests + `integration_test` trên Windows và Android.
- **Rust / FFI:** `cargo test`, test lỗi/cancellation/memory cleanup, benchmark so với Dart baseline, và kiểm thử artifact trên cả Windows x64 MSVC và Android `arm64-v8a` + `x86_64`.

---

## 6. Quality Gates & Definition of Done

### Quality Gates
- **G0 — Inventory:** Hiện trạng & rủi ro đã kiểm kê từ mã nguồn thực tế có bằng chứng (`docs/migration/`). *(Đã hoàn tất & review 2026-12-07)*
- **G1 — Design:** Governance (`AGENTS.md`, `.agents/rules/`), ranh giới module và ADR-001..ADR-015 được review & phê duyệt.
- **G2 — Implementation:** Code đúng phạm vi, formatter & analyzer/clippy/mypy sạch 0 lỗi.
- **G3 — Functional Parity:** Hành vi đáp ứng `FEATURE_PARITY_MATRIX.md` cho mốc tương ứng.
- **G4 — Data Integrity:** Migration, backup, restore, checksum, FK & consistency tests đạt 100%.
- **G5 — Cross-Platform:** Build và kiểm thử thành công trên cả **Windows x64** và **Android `arm64-v8a`/`x86_64`**.
- **G6 — Release Readiness:** Security review, Windows SAC signing/MSIX, Android 16 KB alignment & permanent SHA-1 upgrade test, rollback drill & docs hoàn tất.

### Definition of Done (Cho Mọi Task)
- [ ] Có mô tả phạm vi & acceptance criteria rõ ràng.
- [ ] Có unit/widget/integration/platform tests phù hợp và **đã chạy thực tế kèm bằng chứng**.
- [ ] 0 lỗi mới từ linter/analyzer/type-checker (`dart analyze`, `clippy`, `ruff`, `mypy`).
- [ ] Không phá vỡ ID ổn định (`doc_uid`, `note_id`, ...) hay hợp đồng công khai nếu chưa có versioning/migration.
- [ ] Không hardcode IDs, secrets, đường dẫn cục bộ; không thêm telemetry không có consent.
- [ ] Xử lý lỗi tường minh, log có redaction bí mật.
- [ ] Cập nhật docs/ADR liên quan và nộp báo cáo tiến độ chuẩn.

---

## 7. Quy Tắc Chi Tiết Theo Chuyên Đề

Xem thêm các quy tắc bắt buộc trong `.agents/rules/`:
- [`.agents/rules/01-architecture-and-boundaries.md`](.agents/rules/01-architecture-and-boundaries.md)
- [`.agents/rules/02-database-and-migration.md`](.agents/rules/02-database-and-migration.md)
- [`.agents/rules/03-rust-ffi-and-cross-platform.md`](.agents/rules/03-rust-ffi-and-cross-platform.md)
- [`.agents/rules/04-security-privacy-and-dod.md`](.agents/rules/04-security-privacy-and-dod.md)
