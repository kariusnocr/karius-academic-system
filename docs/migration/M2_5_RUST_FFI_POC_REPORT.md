# Báo cáo PoC M2.5 — Rust FFI File Engine vs Dart Baseline (`ADR-013`)

> **Ngày kiểm chứng:** 2026-12-07  
> **Nhánh:** `reengineering/kas-next`  
> **Phạm vi PoC:** `rust/kas_file_engine` + `rust/kas_ffi` ↔ `packages/kas_ffi` (`DartFileEngine` vs `RustFileEngine`)  
> **Môi trường đo thực tế:** Linux x86_64 (Ubuntu 24.04 VM, 2 vCPUs), `rustc 1.100.0`, `Dart 3.14.0`, `Flutter 3.50.0`

---

## 1. Mục tiêu PoC

Theo [`ADR-013`](../adr/ADR-013-native-ffi-multimodal-processing.md) và `.agents/rules/03-rust-ffi-and-cross-platform.md`, PoC M2.5 phải xác thực bằng dữ liệu đo thực tế trước khi mở rộng Rust sang các mốc sau:
1. Xây dựng crate Rust thuần (`rust/kas_file_engine`) không phụ thuộc Flutter/SQLite cho 3 tác vụ nặng đại diện của File Studio:
   - Streaming file hashing (`SHA-256` & `BLAKE3`) với bộ đệm cố định 64 KiB ($O(1)$ RAM).
   - Bounded line-level Myers diff (`similar`).
   - Linear-time regex (`regex` crate) miễn nhiễm ReDoS.
2. Xây dựng ranh giới FFI an toàn (`rust/kas_ffi`) với:
   - `FFI_API_VERSION = 1` kiểm tra tương thích lúc nạp.
   - `std::panic::catch_unwind` trên 100% điểm vào `extern "C"`.
   - `Isolate.run` phía Dart đảm bảo **không chặn UI thread**.
   - Cancellation token xuyên biên FFI (`kas_ffi_cancel_token_{new,cancel,free}`).
   - Giải phóng bộ nhớ tường minh (`kas_ffi_string_free`).
3. So sánh định lượng giữa **Dart Baseline** (`DartFileEngine`) và **Rust FFI** (`RustFileEngine`), đánh giá **C ABI thuần (`dart:ffi`) vs `flutter_rust_bridge` v2**, và kiểm chứng **16 KB ELF page alignment** cho Android 15 (`targetSdk 35`).

---

## 2. Kết quả Benchmark thực tế (chạy bằng `dart run tool/benchmark_m25.dart`)

| # | Tác vụ kiểm thử | Dart Baseline (`dart_baseline`) | Rust FFI (`rust_ffi_v1`) | Hệ số tăng tốc / Kết luận |
|---:| :--- | :--- | :--- | :--- |
| 1 | **100 MiB Streaming Single-File Hash** | SHA-256: `2,416.70 ms` (`41.4 MiB/s`) | SHA-256: `678.85 ms` (`147.3 MiB/s`)<br>BLAKE3: **`54.87 ms` (`1,822.4 MiB/s`)** | **3.56×** (SHA-256)<br>**44.04×** (BLAKE3) |
| 2 | **5,000-File Batch Hash (~20 MiB)** | SHA-256: `2,760.11 ms` | SHA-256: `205.37 ms`<br>BLAKE3: **`77.03 ms`** | **13.44×** (SHA-256)<br>**35.83×** (BLAKE3) |
| 3 | **1,500-Line Text Diff** | DP LCS: `70.90 ms` | Myers (`similar`): **`1.02 ms`** | **69.79×** |
| 4 | **10,000-Line Text Diff** | `DIFF_BUDGET_EXCEEDED` (vượt ngân sách $O(N \times M)$) | Myers (`similar`): **`11.99 ms`** (`+499/-499`) | **Xử lý mượt** trong khi DP cạn ngân sách |
| 5 | **Pathological ReDoS `(a+)+$`** | `n = 24`: **`4,225.32 ms`** (treo hàm mũ) | `n = 24`: **`0.17 ms`**<br>`n = 50,000`: **`0.09 ms`** | **> 24,800×**, miễn nhiễm hoàn toàn ReDoS |

### Ghi nhận thêm về kích thước & an toàn nhị phân
- Kích thước `target/release/libkas_ffi.so` (stripped, `lto = "thin"`, `opt-level = 3`): **`2.0 MB`**.
- Kiểm chứng **16 KB ELF Page Alignment** (`RUSTFLAGS="-C link-arg=-Wl,-z,max-page-size=16384"`):
  - `python3 scripts/verify_elf_16kb.py rust/target/release/libkas_ffi.so` → **`PASS: PT_LOAD p_align=[0x4000, 0x4000, 0x4000, 0x4000] (>= 16 KB)`**.
- Kiểm chứng tương đương & an toàn:
  - `cargo fmt --check`, `cargo clippy --workspace --all-targets -- -D warnings`: **0 warnings/errors**.
  - `cargo test --workspace`: **9/9 PASS** (`kas_file_engine` 6/6, `kas_ffi` 3/3).
  - `dart test` trong `packages/kas_ffi`: **3/3 PASS** (xác nhận digest SHA-256 trùng khớp 100% với Dart baseline, hủy tác vụ qua `KasCancellationToken` thành công, ReDoS 50.000 ký tự hoàn tất dưới 500 ms).
  - `apps/kas_cli` biên dịch AOT (`dart compile exe`) tự động nạp `rust_ffi_v1` thành công.

---

## 3. Đánh giá Cơ chế Binding: Versioned C ABI (`dart:ffi`) vs `flutter_rust_bridge` v2

| Tiêu chí | Versioned C ABI (`dart:ffi` + JSON envelope + `Isolate.run`) — **Đã PoC** | `flutter_rust_bridge` v2 |
| :--- | :--- | :--- |
| **Tốc độ build CI & ổn định toolchain** | Rất nhanh (~36s cold build), 0 codegen ngoài, tương thích tức thì với Dart `3.14` + Rust `1.100` | Phụ thuộc `flutter_rust_bridge_codegen` CLI khớp chính xác phiên bản Rust/Dart/Flutter |
| **Kích thước nhị phân** | `2.0 MB` (không kéo Tokio runtime nặng) | Lớn hơn do runtime async + code sinh tự động |
| **Kiểm soát 16 KB ELF & panic boundary** | Toàn quyền kiểm soát `RUSTFLAGS`, `catch_unwind`, `FFI_API_VERSION` và vòng đời bộ nhớ | Tốt nhưng che khuất lớp C ABI bên dưới |
| **Độ gọn API coarse-grained** | Rất gọn cho các lệnh batch (`hash_batch`, `diff`, `regex`, tương lai `vector_knn`) | Tiện hơn nếu có hàng trăm hàm fine-grained (nhưng Rule 03 cấm fine-grained FFI) |

**Khuyến nghị kiến trúc:** Chốt **Versioned C ABI (`dart:ffi` + `Isolate.run` + JSON/binary envelope)** làm chuẩn cầu nối FFI chính thức cho KAS NEXT ở các mốc M6–M7 (riêng tác vụ trả mảng float32 lớn ở M7 có thể dùng buffer nhị phân trực tiếp qua `Pointer<Float>` kèm `kas_ffi_bytes_free`).

---

## 4. Kết luận & Đề xuất Cập nhật Trạng thái `ADR-013`

- **Rust File Engine PoC (M2.5):** **ĐẠT 100% TIÊU CHÍ** (tăng tốc **3.56× – 69.79×** trên hash/diff, **44×** với BLAKE3, triệt tiêu hoàn toàn ReDoS, dung lượng `2.0 MB`, đạt chuẩn 16 KB ELF, có fallback tự động sang `DartFileEngine`).
- **Phần còn chờ PoC trong `ADR-013`:** Giữ nguyên trạng thái chờ thực nghiệm M6 đối với phần thay thế **OCR/HTR/ASR/VAD** (Pha 2 benchmark Vietnamese CER/WER); riêng phần **Rust FFI C ABI + `kas_file_engine`** đã sẵn sàng chuyển sang production ở M6.
