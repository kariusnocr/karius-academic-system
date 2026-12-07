# ADR-001: Flutter/Dart + Rust làm nền tảng đích, Full Dart CLI, Windows Trusted Signing/MSIX & Android API 35

- Status: Accepted (2026-12-07)
- Date: 2026-12-07
- Owners: KAS project
- Related ADRs: [ADR-002, ADR-003, ADR-005, ADR-013]

## Context
Hệ thống KAS `v3.0.0` hiện hành gồm ~99,284 LOC chia làm Python core (`81,238` LOC), SPA/PWA vanilla JS/HTML/CSS (`18,046` LOC), 2 HTTP engine song song (`FastAPI` + `stdlib-http` cho 261 tuyến), vỏ Desktop (`pywebview`/Edge `--app`) và vỏ Android Java + Chaquopy Python 3.11 (`MainActivity.java` 1,536L). Kiểm kê M0 chỉ ra:
- Duy trì đồng thời 2 HTTP engine, 18k LOC SPA không có type-checking và Chaquopy WebView làm tăng chi phí bảo trì, gây sai lệch hành vi (ví dụ: giới hạn 4 MiB JSON trên `stdlib-http`, lỗi `KAS_DATA_DIR` đè đa kho Android, `KasSyncJobService` lỗi cold-start).
- Chủ dự án yêu cầu phạm vi nền tảng chính thức **chỉ Windows 10/11 (x64) và Android 8.0+**, giữ nguyên chứng chỉ ký số Android cố định (`io.github.kariusnocr.kas`, SHA-1 `FF:D4:BA:CE:3C:48:C1:53:AF:BC:44:B3:AD:FE:6D:5C:31:8B:61:BC`), và đã chọn **Phương án B — Flutter/Dart + Rust** cùng các quyết định bổ sung:
  1. Ký số ứng dụng Flutter Windows bằng **Microsoft Trusted Signing / chứng chỉ Authenticode / MSIX ký số** để tương thích Windows 11 Smart App Control (SAC).
  2. Port đầy đủ CLI `kas` sang **`apps/kas_cli`** viết bằng Dart.
  3. Android đích: ABI **`arm64-v8a`** (bắt buộc) + **`x86_64`** (emulator), **`targetSdk 35`** (Android 15, hỗ trợ 16 KB ELF page size); giữ **Android Termux** (`install_android_termux.sh`) ở chế độ legacy.

## Decision
1. Chọn **Flutter + Dart** làm nền tảng ứng dụng mặc định cho **Windows 10/11 (x64)**, **Android 8.0–15+ (`minSdk 26`, `compileSdk 35`, `targetSdk 35`, ABI `arm64-v8a` + `x86_64`)**, và **Full Dart CLI (`apps/kas_cli`)**.
2. Chọn **Rust** làm lớp native core có chọn lọc (nhúng qua FFI, không phải backend dịch vụ thứ hai), chỉ áp dụng cho các workload có bằng chứng profiling/benchmark vượt trội Dart baseline (bắt đầu từ PoC M2.5).
3. Chuẩn hóa kênh phát hành Windows mới theo mô hình **Microsoft Trusted Signing / Authenticode / MSIX ký số** để đạt Windows 11 Smart App Control (SAC) mà không cần phụ thuộc Python/Edge `--app`.
4. Giữ hệ thống Python/SPA hiện hành trên `main` và `install_android_termux.sh` làm đường legacy song song cho tới khi đạt đầy đủ Quality Gates M11.

## Alternatives
- **Thuần Flutter/Dart (không Rust):** Đơn giản hóa toolchain, nhưng yếu ở streaming diff/linear regex/SIMD vector KNN cho kho lớn trên Android không có `sqlite-vec`.
- **Tauri (Rust + WebView2/WebView):** Tái dùng một phần SPA cũ nhưng vẫn phụ thuộc WebView2 trên Windows, yếu hơn Flutter về native Android UI/PDF/Canvas 60fps và không thống nhất 1 ngôn ngữ UI/Application.
- **Giữ Python + Chaquopy và chỉ nâng cấp UI:** Không giải quyết được gánh nặng Chaquopy RAM/cold-start, duy trì 2 HTTP engine, và hạn chế SAF trên Android.

## Consequences
- **Tích cực:** 1 codebase Dart duy nhất cho Windows UI, Android UI và `apps/kas_cli`; bỏ hẳn 261 HTTP route nội bộ (~245 route sụp thành Dart UseCases); loại bỏ Chaquopy WebView & Edge `--app`; đạt hiệu năng AOT native và type safety 100%.
- **Tiêu cực / Trade-offs:** Tăng độ phức tạp build đa nền tảng khi thêm Rust FFI (`x86_64-pc-windows-msvc`, `aarch64-linux-android`, `x86_64-linux-android`); phát sinh chi phí thiết lập Microsoft Trusted Signing / MSIX cho Windows SAC.

## Risks
- `R-04`: Nếu chậm thiết lập chứng chỉ ký số Windows (Trusted Signing/MSIX), Flutter Windows sẽ bị chặn trên máy Windows 11 bật SAC.
- `R-11`: Thiếu 16 KB ELF page alignment trên Android 15 (`targetSdk 35`) gây crash khi nạp `.so` (`sqlite3`, `pdfrx`, `libkas_ffi.so`).
- `R-16`: Chi phí bảo trì biên FFI Flutter ↔ Rust nếu không giữ API coarse-grained.

## Validation Plan
- **M2:** Build và chạy thử shell Flutter trên `windows-latest` và Android (`arm64-v8a`/`x86_64`, `targetSdk 35`) + `apps/kas_cli` (`dart compile exe` / `dart test`) trên GitHub Actions CI.
- **M2.5:** Hoàn tất Rust FFI PoC trên cả Windows MSVC x64 và Android `arm64-v8a`/`x86_64`, kiểm chứng ELF 16 KB alignment (`readelf -l`).
- **M10:** Kiểm thử thực tế cài đặt gói MSIX/Authenticode ký số trên máy Windows 11 bật Smart App Control và cài đè nâng cấp APK Android từ `v3.0.0` (`versionCode 30000`) lên Flutter APK (`versionCode >= 40000`) cùng SHA-1 cố định.

## Rollback / Revisit Conditions
- Nếu chi phí FFI Rust trên Windows/Android vượt lợi ích benchmark ở PoC M2.5, có thể giữ toàn bộ core bằng Dart AOT (bỏ Rust) mà không ảnh hưởng kiến trúc tầng Domain/Application.
- Nếu chứng chỉ Windows Trusted Signing bị trì hoãn, duy trì gói Python SAC-Safe song song làm fallback cho Windows 11 SAC cho tới khi hoàn tất ký số.
