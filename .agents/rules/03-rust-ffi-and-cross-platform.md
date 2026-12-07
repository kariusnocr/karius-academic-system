# Rule 03 — Rust FFI Discipline & Cross-Platform Build Policy (Windows + Android)

> **Áp dụng cho:** `rust/*`, `native/*`, `kas_platform`, CI/CD build pipelines.  
> **Tham chiếu ADR:** `ADR-001`, `ADR-012`, `ADR-013`.

## 1. Quy Trình Quyết Định Chuyển Module Sang Rust

**Dart là ngôn ngữ mặc định.** Chỉ được chuyển một workload sang Rust khi thỏa mãn:
1. Có profiling/benchmark đại diện so với **Dart baseline** chứng minh bottleneck thật.
2. Workload độc lập, tạo được API boundary coarse-grained (xử lý theo batch/file/job).
3. Chi phí FFI, build, debug và đóng gói đa nền tảng nhỏ hơn lợi ích đo được.
4. Có unit tests + test vectors độc lập phía Rust, wrapper tests phía Dart, và kế hoạch fallback/rollback.
5. Được duyệt qua ADR (bắt đầu từ PoC M2.5: File Hashing / Diff / Linear Regex).

## 2. Quy Tắc Thiết Kế Biên FFI (`rust/kas_ffi`)

- **Coarse-grained & Typed:** Một lệnh xử lý 1 batch/job, không gọi hàng nghìn lần FFI li ti trong vòng lặp UI.
- **Không để panic xuyên biên FFI:** Bắt mọi panic tại biên (`catch_unwind` hoặc cơ chế safe bridge của `flutter_rust_bridge`); ánh xạ toàn bộ lỗi sang mã lỗi có cấu trúc (`KasNativeError`).
- **Không chặn Flutter UI thread:** Tác vụ dài chạy async trên worker pool Rust/isolate; hỗ trợ **progress stream**, **cancellation token**, **timeout** và **cleanup/disposal** rõ ràng.
- **Ownership & Streaming:** Không truyền con trỏ thô không rõ lifetime; không trả payload khổng lồ một lần nếu có thể stream/chunk an toàn.
- **Độc lập UI & DB:** Rust crate không phụ thuộc Flutter UI và **không mở kết nối ghi vào SQLite chính do Drift quản lý**.
- **Versioned API:** Khai báo `FFI_API_VERSION`; mọi thay đổi breaking phải tăng version và có kiểm tra tương thích lúc khởi động.

## 3. Ràng Buộc Build & Phát Hành Hai Nền Tảng

### Windows 10/11 (x64)
- **Rust target:** `x86_64-pc-windows-msvc` (bắt buộc MSVC khớp Flutter Windows CMake).
- **Smart App Control (SAC) & Ký số (Quyết định chủ dự án #1):**
  - Mọi binary phát hành Windows (`kas.exe`, `flutter_windows.dll`, plugin DLLs, Rust FFI `.dll`, bộ cài **MSIX**) phải được thiết kế sẵn sàng cho pipeline ký số **Microsoft Trusted Signing / EV Authenticode**.
  - Kiểm thử chạy thực tế trên Windows 11 bật SAC trước M11 Cutover.
- **Windows Legacy Guardrail:** Giữ nguyên 7-bit ASCII + CRLF cho `packaging/windows/*.{ps1,cmd}` trong suốt thời gian duy trì nhánh legacy.

### Android 8.0–15+ (`io.github.kariusnocr.kas`)
- **SDK:** `minSdk 26`, **`compileSdk 35`**, **`targetSdk 35`** (Android 15 — Quyết định chủ dự án #4).
- **ABI mục tiêu:** **`arm64-v8a`** (bắt buộc cho thiết bị thật) + **`x86_64`** (emulator/CI). Không bắt buộc `armeabi-v7a`.
- **16 KB Page Size Alignment (BẮT BUỘC cho Android 15+):** Mọi thư viện native `.so` (Flutter engine, `sqlite3_flutter_libs`, `pdfrx`/PDFium, Rust `libkas_ffi.so`) phải biên dịch bằng NDK r27+ với cờ linker `-z max-page-size=16384` và được kiểm chứng ELF alignment trong CI.
- **Chứng chỉ cố định:** Bắt buộc giữ nguyên `applicationId = io.github.kariusnocr.kas` và keystore SHA-1 cố định (`FF:D4:BA:CE:3C:48:C1:53:AF:BC:44:B3:AD:FE:6D:5C:31:8B:61:BC`), `versionCode > 30000`.
- **Android Termux (`install_android_termux.sh`):** Duy trì ở chế độ **legacy** (không mở rộng tính năng mới sang Termux trong phạm vi KAS NEXT).
