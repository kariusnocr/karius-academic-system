# ADR-013: Rust FFI PoC (M2.5), `pdfrx` PDF Engine & Python Compatibility Worker cho OCR/HTR/ASR

- Status: Accepted (2026-12-07 — M2.5 Rust FFI PoC & M6 pdfrx/Worker Verified on Windows x64 + Android API 35)
- Date: 2026-12-07
- Owners: KAS project
- Related ADRs: [ADR-001, ADR-003, ADR-004, ADR-005, ADR-012]

## Context
M0 xác định bốn nhóm tác vụ xử lý nặng / bản địa có rủi ro bản quyền, hiệu năng hoặc phụ thuộc hệ sinh thái sâu trong KAS v3.0:
1. **PDF Rendering & Text/Annotation Extraction:** v3.0 phụ thuộc `pymupdf` (PyMuPDF / MuPDF) mang giấy phép **AGPL-3.0**, xung đột trực tiếp với tuyên bố `license = "Proprietary"` trong [`pyproject.toml`](../../pyproject.toml) (rủi ro pháp lý nghiêm trọng cần loại bỏ).
2. **Xử lý tệp hiệu năng cao (`file_studio.py`):** v3.0 đọc toàn bộ tệp vào RAM (`read_bytes()`), dùng `difflib` độ phức tạp $O(N \times M)$, và biểu thức chính quy có nguy cơ ReDoS khi chạy batch rename / diff / hashing trên kho lớn.
3. **Đa phương tiện & Số hóa học thuật (`studio/` — ~12,8k LOC):** Bao gồm OCR tiếng Việt, HTR chữ viết tay, ASR/Whisper kèm VAD, tiền xử lý ảnh/tài liệu quét, xử lý Word/Excel (`python-docx`, `openpyxl` — vốn còn lỗi `SystemExit` khi thiếu thư viện). Đây là khu vực có yêu cầu chất lượng nhận dạng tiếng Việt (CER/WER) rất nhạy cảm và có chuỗi phụ thuộc ML phức tạp.
4. **Ràng buộc nền tảng (quyết định chủ dự án `2026-12-07`):**
   - Windows 10/11 x64 ký số Microsoft Trusted Signing / Authenticode / MSIX (tương thích SAC).
   - Android API 35 (`arm64-v8a` bắt buộc + `x86_64` cho emulator), mọi tệp `.so` native **bắt buộc căn chỉnh 16 KB ELF page size**.
   - Rust chỉ được dùng có chọn lọc cho lõi tính toán/I/O nặng, **không viết logic UI hoặc sở hữu trực tiếp kết nối SQLite ghi (`ADR-005`)**.

## Decision
1. **Thay thế `pymupdf` (AGPL-3.0) bằng `pdfrx` (PDFium — BSD/Apache-2.0):**
   - Sử dụng `pdfrx` làm engine hiển thị PDF, trích xuất văn bản, tọa độ vùng chọn (highlight/annotation) và tạo thumbnail thống nhất trên cả Windows x64 và Android (`arm64-v8a`, `x86_64`).
   - Chấm dứt hoàn toàn sự phụ thuộc vào giấy phép AGPL-3.0 trong ứng dụng phân phối.
2. **Triển khai Rust FFI PoC bắt buộc tại M2.5 cho bài toán đầu tiên: File Hashing / Streaming Diff / Linear Regex:**
   - Khởi tạo workspace Rust: `rust/kas_file_engine` (lõi thuần) + `rust/kas_ffi` (tầng cầu nối).
   - Cung cấp 3 năng lực cốt lõi:
     - Streaming multi-hash (`SHA-256` / `BLAKE3`) trên tệp lớn với bộ nhớ cố định (O(1) RAM), có progress & cancellation token.
     - Streaming/line-level Myers/Patience diff giới hạn bộ nhớ và cắt ngưỡng an toàn cho tệp lớn/nhị phân.
     - Regex tuyến tính (`regex` crate của Rust) triệt tiêu hoàn toàn ReDoS cho bộ lọc/đổi tên hàng loạt.
   - Đánh giá cơ chế binding trong PoC M2.5 (`flutter_rust_bridge` v2 vs `dart:ffi` + `ffigen` C ABI thuần) dựa trên: tốc độ build CI, kích thước nhị phân, độ ổn định async/cancellation, và khả năng kiểm soát căn chỉnh 16 KB ELF.
   - Mọi thư viện `.dll` (Windows) và `.so` (Android `arm64-v8a`, `x86_64`) đều phải được đóng gói trong pipeline ký số MSIX/APK và vượt qua bước kiểm tra `readelf -l` (LOAD segment `p_align >= 0x4000` / 16 KB).
3. **Chiến lược chuyển tiếp hai pha cho KAS Digitizer Studio (`OCR / HTR / ASR / VAD`):**
   - **Pha 1 (M6 — Windows Desktop):** Giữ **Python Compatibility Worker** chạy ngoài tiến trình (out-of-process) giao tiếp qua giao thức **stdio JSON-RPC có phiên bản** (cô lập bộ nhớ, timeout, hủy tác vụ, không nhúng vào lõi UI/DB của Flutter). Flutter app là chủ điều phối job (`job_runs` trong SQLite) và lưu kết quả đầu ra.
   - **Pha 1 (M6 — Android):** Tích hợp đường dẫn nhẹ tại chỗ (Android ML Kit / nền tảng OCR hệ thống hoặc chuyển việc nặng sang nút Desktop/Cloud theo lựa chọn người dùng trong cài đặt egress `ADR-004`), không nhúng lại Chaquopy + Python runtime nặng.
   - **Pha 2 (M6+ — Native/ONNX thay thế dần):** Chỉ thay thế từng pipeline trong Python Worker (OCR, HTR, ASR, VAD) sang ONNX Runtime / `whisper.cpp` / Rust+C++ FFI sau khi vượt qua bộ benchmark định lượng **Vietnamese CER/WER** trên tập tài liệu học thuật mẫu của KAS mà không suy giảm chất lượng.
4. **Xử lý định dạng văn phòng (DOCX/XLSX/EPUB/Markdown):**
   - Tách bộ phân tích đọc/trích xuất văn bản thuần sang Dart/Rust nhẹ (không lỗi hard-exit như `openpyxl` cũ); các thao tác xuất định dạng phức tạp có thể dùng Dart package thuần hoặc ủy quyền có kiểm soát qua Worker ở Pha 1.

## Alternatives
- **Viết lại toàn bộ OCR/HTR/ASR sang Dart/Rust ngay từ M6:** Rủi ro cực lớn về tiến độ và nguy cơ tụt giảm độ chính xác nhận dạng tiếng Việt (đặc biệt chữ viết tay và tài liệu scan học thuật).
- **Giữ lại Chaquopy trên Android để chạy `studio/`:** Đi ngược mục tiêu cốt lõi của KAS NEXT (loại bỏ APK > 100 MB, khởi động chậm, lỗi đa luồng và rủi ro không tương thích Android 15 16 KB page size).
- **Viết File Hashing/Diff/Regex bằng Dart thuần và bỏ qua Rust:** Thiếu chứng cứ hiệu năng cho kho lớn (hàng chục GB PDF/media) và không xác thực sớm chuỗi build đa nền tảng Rust FFI trước khi bước vào M6–M7.

## Consequences
- **Tích cực:** Loại bỏ ngay rủi ro bản quyền AGPL-3.0 (`pymupdf`); xác thực sớm chuỗi build/ký số/16 KB của Rust FFI ở M2.5 với bài toán nhỏ và đo được; bảo toàn 100% chất lượng OCR/HTR/ASR tiếng Việt trên Windows trong quá trình chuyển đổi.
- **Tiêu cực / Trade-offs:** Duy trì tạm thời Python Compatibility Worker (tùy chọn cài đặt hoặc gói bổ trợ) trên Windows Desktop trong Pha 1 cho các tác vụ Digitizer chuyên sâu cho đến khi bản native đạt chuẩn CER/WER.

## Risks
- **Build chuỗi biên dịch chéo Rust → Android NDK + Windows MSVC phức tạp trong CI:** *Giảm thiểu:* Kiểm chứng ngay tại **M2.5** trước khi mở rộng thêm bất kỳ crate Rust nào khác; cố định phiên bản Rust toolchain và Android NDK trong CI.
- **Tăng dung lượng ứng dụng do nhúng PDFium (`pdfrx`) + Rust `.so`/`.dll`:** *Giảm thiểu:* Tách ABI APK (`arm64-v8a` riêng cho phát hành thực tế, `x86_64` cho emulator/CI), bật `strip`, `lto = true`, `opt-level = "z"` cho bản release.

## Validation Plan
- **M2.5 (Rust FFI PoC):**
  - Build & chạy kiểm thử thành công `kas_file_engine` + `kas_ffi` trên `x86_64-pc-windows-msvc`, `aarch64-linux-android` và `x86_64-linux-android`.
  - Xác minh `16 KB ELF page alignment` trên mọi `.so` sinh ra.
  - Benchmark trực tiếp (throughput MB/s, peak RAM, độ trễ hủy tác vụ) giữa Rust FFI và Dart baseline trên tệp 100 MB, tập 5.000 tệp, và mẫu regex độc hại (ReDoS).
- **M6 (Multimodal & PDF):**
  - Kiểm thử `pdfrx` trên 50 PDF học thuật thực tế (PDF scan, tiếng Việt Unicode, công thức toán, PDF mã hóa) trên Windows và Android.
  - Kiểm thử giao thức stdio JSON-RPC của Python Compatibility Worker (crash recovery, cancel, timeout, tiến độ) và thiết lập bộ chuẩn đo Vietnamese CER/WER cho Pha 2.

## Rollback / Revisit Conditions
- Nếu PoC M2.5 chứng minh Dart Isolate đáp ứng đủ ngưỡng hiệu năng/RAM cho File Engine trong khi Rust FFI gây chi phí bảo trì vượt trội, có thể trì hoãn Rust FFI tới M7 (Vector SIMD) — nhưng vẫn giữ `pdfrx` và Python Compatibility Worker theo thiết kế trên.
