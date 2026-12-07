# KAS M0 — Dependency & Toolchain Migration Map (`DEPENDENCY_MIGRATION_MAP.md`)

> **Trạng thái kiểm kê:** Read-Only Audit (M0) — Xác minh từ `pyproject.toml`, AST scan toàn bộ `import` trong `src/`, `packaging/android/app/build.gradle`, và `.github/workflows/*.yml` (`v3.0.0`, commit `6ac8843`).  
> **Quy ước nhãn:** `[VERIFIED]`, `[INFERRED]`, `[UNKNOWN]`.  
> **Lưu ý nguyên tắc:** Mọi gói Dart/Flutter và Rust đề xuất dưới đây là **ứng viên tham khảo**, bắt buộc kiểm định giấy phép, độ ổn định API, hỗ trợ cả **Windows x64 + Android `arm64-v8a`**, kích thước binary và hiệu năng qua PoC/ADR trước khi chốt.

---

## 1. Kiểm kê Phụ thuộc Python hiện tại (`pyproject.toml` vs Thực tế `src/` vs Android Chaquopy) `[VERIFIED]`

### 1.1. Phụ thuộc Python lõi & tùy chọn
| Gói Python | Khai báo `pyproject.toml` | Đóng gói trên Android Chaquopy (`build.gradle:71-77`) | Nơi sử dụng thực tế trong `src/` | Vấn đề / Khoảng trống `[VERIFIED]` | Ứng viên thay thế Flutter/Dart + Rust `[INFERRED]` |
| :--- | :--- | :---: | :--- | :--- | :--- |
| **`openpyxl>=3.0.9`** | Core dependency (`L24`) | Có | `ops/catalog_engine.py`, `ops/file_studio.py`, `ai/study_studio.py`, `digitizer/intake_router.py`, `studio/pipelines/studio.py` | **Hard exit lúc import** ở `ops/catalog_engine.py:43` (`raise SystemExit`), làm gãy toàn bộ `pytest` collection khi thiếu gói này! | Dart `excel` / `spreadsheet_decoder` hoặc Rust `calamine` (đọc) + `rust_xlsxwriter` (ghi) |
| **`google-api-python-client` + `google-auth*`** | `[drive-api]` (`L28-33`) | Có (3 gói) | `core/drive_api.py` (chủ yếu cho writes/search/changes; reads đã tự viết raw HTTPS!) | Nặng trên Chaquopy; phụ thuộc `httplib2` & CA bundle | Dart `dio` + Google Drive REST v3 trực tiếp + `flutter_appauth` (PKCE Desktop/Android) |
| **`Pillow>=9.4.0`** | `[media]`, `[digitizer]`, `[studio]`, `[htr]` | Có | 17 tệp (`core/ocr.py`, `ops/explorer_ops.py`, `digitizer/*`, `studio/*`, `media/*`) | Tạo thumbnail, tiền xử lý ảnh OCR, EXIF, pHash/dHash | Dart `image` (nhẹ/thumbnail) hoặc Rust `image` crate (nhanh cho xử lý ảnh nặng) |
| **`numpy>=1.24.0`** | `[media]`, `[digitizer]`, `[studio]` | Có | 7 tệp (`digitizer/*`, `media/*`, `studio/*`); **KHÔNG dùng trong `ai/rag.py`** dù docstring nhắc tới! | Native C binary nặng | Rust `ndarray` / slice SIMD cho xử lý ảnh & vector (nếu cần) |
| **`pymupdf>=1.24.0` (`fitz`)** | `[digitizer]`, `[studio]` | **Không** | 8 tệp (`ops/explorer_ops.py`, `ops/file_studio.py`, `digitizer/*`, `studio/*`) | **Giấy phép AGPL-3.0** (hoặc thương mại) — **rủi ro pháp lý nghiêm trọng** cho dự án `license = "Proprietary"` (`pyproject.toml:11`)! | **`pdfrx` (PDFium, Apache-2.0/BSD)** — giải quyết đồng thời hiệu năng render PDF & loại bỏ rủi ro AGPL! |
| **`opencv-python-headless>=4.8.0` (`cv2`)** | `[digitizer]`, `[studio]` | **Không** | 2 tệp (`digitizer/media_extractor.py`, `studio/vision/preprocess.py`) | Binary rất nặng (~60 MB) | Rust `image` / `imageproc` (cho deskew/threshold nhẹ) hoặc giữ trong Python worker chuyển tiếp |
| **`fastapi` + `uvicorn` + `starlette`** | `[web]`, `[desktop]` | **Không** (chạy `stdlib-http`) | `web/app.py` | Gây lỗi trên Windows 11 SAC (`.pyd` chưa ký số); phải bảo trì 2 HTTP engine song song | **Loại bỏ cho UI**; dùng Dart `shelf` / `dart:io HttpServer` chỉ cho `/mcp` và LAN P2P Sync |
| **`pywebview>=5.0`** | `[desktop]` | **Không** | `web/desktop.py` | Bị Windows 11 SAC chặn, thường fallback sang Edge `--app` | **Loại bỏ hoàn toàn** (Flutter Windows native window) |
| **`sqlite-vec>=0.1.6`** | `[rag]` (`L56`) | **Không** | `store/sqlite_store.py:591` (`enable_load_extension`) | Phải nạp `.dll`/`.so` động; không khả dụng trên Android Chaquopy & Windows SAC | **PoC ở M7 (ADR-012):** nạp `sqlite-vec` động trên `sqlite3` Dart vs Rust SIMD vector index (tránh lệ thuộc extension C không ký số trên SAC) |
| **`watchdog>=4.0.0`** | `[watch]` | **Không** | `ops/fswatch.py` | Chỉ có ở desktop, Android dùng fallback polling | Dart `Directory.watch` (Windows) + SAF sync/poll (Android); cân nhắc Rust `notify` cho Windows sau benchmark |
| **`transformers` + `torch`** | `[htr]` | **Không** | `studio/vision/htr.py` (TrOCR) | Hàng GB trên đĩa, không thể nhúng APK | Giữ Python worker / remote Vision-LLM hoặc ONNX Runtime PoC (M6+) |
| **`ocrmypdf` + `markitdown` + `faster-whisper`** | `[ocr-next]` | **Không** | `core/ocr.py`, `media/transcriber.py`, `studio/audio/transcriber.py` | Nặng, kéo thêm `ghostscript`, `ctranslate2` | Giữ Python worker chuyển tiếp; PoC `whisper.cpp` (Rust/FFI) hoặc ONNX ở M6+ |
| **`certifi`** *(KHÔNG khai báo trong `pyproject.toml`!)* | **Thiếu** (chỉ cài trong `build.gradle:71`) | Có | `core/drive_api.py`, `ops/updater.py`, `web/android_bridge.py` | Phụ thuộc ẩn (undeclared dependency) | Không cần (Dart `dart:io` & `dio` dùng chứng chỉ hệ thống Windows/Android gốc) |
| **`paddleocr`, `easyocr`, `docling`, `model2vec`, `weasyprint`** *(KHÔNG khai báo trong `pyproject.toml`!)* | **Thiếu hoàn toàn** | **Không** | `studio/vision/ocr.py`, `media/transcriber.py`, `ai/rag.py`, `studio/builders/pdf_builder.py` | Phụ thuộc tùy chọn ẩn không có trong bất kỳ extras nào (ngay cả `[all]` cũng chỉ gồm `drive-api,media,web,desktop`!) | Giữ trong Python worker (nếu cần) hoặc thay thế dần bằng Rust/Dart/ONNX sau PoC |
| **`pytest`, `ruff`, `mypy`, `httpx`, `playwright`** | `[dev]`, `[e2e]` | **Không** | `tests/` (285 `test_*`, 50 website Playwright E2E) | Playwright E2E chưa chạy trong `ci.yml` | Dart/Flutter: `test`, `flutter_test`, `integration_test`, `dart analyze`, `very_good_analysis`/`flutter_lints`; Rust: `cargo test`, `clippy`, `rustfmt`, `criterion` |

---

## 2. Kiểm kê Công cụ CLI & Thư viện hệ thống bên ngoài `[VERIFIED]`

| Công cụ ngoài | Nơi gọi (`src/`) | Vai trò hiện tại | Chiến lược chuyển đổi Flutter/Dart + Rust `[INFERRED]` |
| :--- | :--- | :--- | :--- |
| **`tesseract` + `vie/eng/osd.traineddata`** | `core/ocr.py`, `digitizer/*`, `studio/vision/ocr.py`, `media/file_reader.py` | OCR chính cho tiếng Việt/Anh | Giữ làm CLI ngoài trên Windows / Python worker chuyển tiếp; trên Android đánh giá ML Kit Text Recognition hoặc Tesseract/ONNX qua PoC (M6+) |
| **`poppler` (`pdftoppm`, `pdftotext`, `pdfinfo`)** | `core/ocr.py`, `digitizer/*`, `media/file_reader.py`, `studio/vision/ocr.py` | Raster PDF & trích văn bản | **Thay thế hoàn toàn bằng `pdfrx` (PDFium)** cho render & trích text đa nền tảng (loại bỏ dependency Poppler) |
| **`ffmpeg` / `ffprobe`** | `media/audio_analyzer.py`, `media/video_analyzer.py`, `studio/audio/*`, `studio/media/video_analyzer.py` | Tách/khử nhiễu/phân tích âm thanh & khung hình video | Desktop: giữ CLI `ffmpeg` tùy chọn hoặc worker; phát media cơ bản dùng `media_kit` / native player |
| **`libreoffice` / `soffice`** | `digitizer/intake_router.py`, `studio/builders/pdf_builder.py` | Chuyển `.doc`/`.docx` → PDF | Tùy chọn desktop nâng cao; không bắt buộc cho MVP |
| **`rclone`** | `core/cloud_backends.py` | Backend cloud tổng quát | Giữ adapter CLI tùy chọn trên Windows desktop (không khả dụng mặc định trên Android) |
| **`7z` (`p7zip`)** | `media/file_reader.py:1282` | Đọc `.rar`/`.7z` | ZIP/TAR xử lý thuần bằng Dart `archive` / Rust `zip`+`tar`; `.7z`/`.rar` tùy chọn |
| **`git` / `gh` / `winget` / `powershell` / `netsh`** | `sync/github_sync.py`, `ops/setup_tools.py`, `ops/updater.py`, `ops/uninstaller.py`, `web/lifecycle.py`, `web/android_bridge.py` | Quản trị repo dev, tự cài Python/tools, dọn tiến trình Windows | **Phần lớn loại bỏ** khi không còn Python runtime/browser-shell; chỉ giữ công cụ dev tách riêng |

---

## 3. Đề xuất Stack Phụ thuộc Mục tiêu (Flutter/Dart + Rust) `[INFERRED]`

> **Môi trường phát triển hiện sẵn có trên VM `[VERIFIED]`:** Flutter `3.50.0` (Dart `3.14.0`), `rustc 1.100.0`, `cargo 1.100.0`, Java 17, Gradle, Python `3.12.16`.

### 3.1. Stack Dart / Flutter (cần kiểm chứng license + Win/Android support trước khi chốt ADR)
| Lĩnh vực | Ứng viên chính | Giấy phép `[INFERRED — cần xác minh pub.dev trước M2]` | Windows | Android | Ghi chú rủi ro |
| :--- | :--- | :--- | :---: | :---: | :--- |
| State management | `flutter_riverpod` / `riverpod` | MIT | Có | Có | Chốt ở ADR-006 |
| Routing | `go_router` | BSD-3 | Có | Có | Hỗ trợ deep link `kas://` (ADR-007) |
| Database + FTS5 | `drift` + `sqlite3` + `sqlite3_flutter_libs` | MIT / BSD | Có | Có | Kiểm chứng cờ biên dịch `ENABLE_FTS5` & **16 KB page alignment** trên Android 15 (ADR-005) |
| PDF Reader | `pdfrx` (PDFium) | MIT (PDFium: Apache-2.0/BSD) | Có | Có | Thay thế `pymupdf` (loại bỏ rủi ro AGPL!); cần PoC tìm kiếm văn bản + annotation overlay + binary size |
| Networking | `dio` | MIT | Có | Có | Chuẩn hóa timeout, retry/backoff có jitter, `CancelToken`, streaming file |
| Serialization | `json_serializable` + `freezed` (hoặc thuần) | BSD-3 / MIT | Có | Có | Schema có version |
| Secure Storage | `flutter_secure_storage` (hoặc native channel DPAPI/Keystore) | BSD-3 | Có | Có | Kiểm chứng Windows Credential Manager / DPAPI & Android EncryptedSharedPreferences |
| File Picker & OS | `file_selector`, `path_provider`, `url_launcher`, `window_manager` | BSD-3 / MIT | Có | Có | Android SAF bắt buộc viết MethodChannel `DocumentFile` riêng (`file_selector` không cấp quyền cây thư mục bền vững) |
| Embedded HTTP (MCP + LAN Sync) | `shelf` + `shelf_router` (`dart:io`) | BSD-3 | Có | Có | Chỉ chạy cho `/mcp` (desktop loopback) và LAN P2P Sync (opt-in) |
| QR / Barcode & Camera | `qr_flutter` (sinh QR) + `mobile_scanner` (quét Android) | BSD-3 | Có (sinh QR) | Có | Thay thế `qrcode_svg.py` & WebView `BarcodeDetector` |
| Monorepo | `melos` | Apache-2.0 | Có | Có | Áp dụng khi tách từ ≥4 packages |

### 3.2. Stack Rust (Chỉ đưa vào sau PoC M2.5 & Benchmark đạt chuẩn)
| Thành phần | Ứng viên crate | Mục đích | Ghi chú Cross-Platform |
| :--- | :--- | :--- | :--- |
| FFI Bridge | `flutter_rust_bridge` v2 (so sánh với C ABI thuần ở PoC M2.5) | Async jobs, stream progress, cancellation, typed error, bắt panic biên FFI | Kiểm chứng CI trên `x86_64-pc-windows-msvc` và `aarch64-linux-android` + `x86_64-linux-android` (`cargo-ndk`) |
| File Engine (PoC M2.5) | `sha2`, `blake3`, `similar` / `imara-diff`, `regex` (linear O(n)) | Streaming hash, diff tốc độ cao, regex chống ReDoS | 100% pure Rust, không phụ thuộc thư viện C hệ thống |
| Vector / NFC Search (PoC M7) | `unicode-normalization`, `blake3`, SIMD cosine (hoặc `usearch` / `sqlite-vec`) | Tăng tốc Hybrid RAG khi thiếu `sqlite-vec` hoặc lọc `branch`/`item_ids` | Benchmark NEON (Android ARM64) & AVX2/SSE2 (Windows x64) |
| Benchmark & QA | `cargo test`, `clippy`, `rustfmt`, `criterion` | Đảm bảo chất lượng & đo bằng chứng tốc độ so với Dart baseline | Chạy bắt buộc trong GitHub Actions CI |

---

## 4. Rủi ro Giấy phép & Sức khỏe Phụ thuộc phát hiện trong M0 `[VERIFIED]`
1. **Rủi ro giấy phép AGPL-3.0 (`pymupdf`):** `pyproject.toml:11` khai báo `license = { text = "Proprietary" }` nhưng kéo `pymupdf>=1.24.0` (AGPL-3.0) trong `[digitizer]`/`[studio]`. Chuyển sang `pdfrx` (PDFium — BSD/Apache-2.0) trong Flutter sẽ loại bỏ hoàn toàn rủi ro pháp lý này.
2. **Phụ thuộc ẩn không khai báo (`certifi`, `paddleocr`, `easyocr`, `docling`, `model2vec`, `weasyprint`):** Gây khó tái tạo môi trường; trong KAS NEXT mọi phụ thuộc phải khai báo tường minh trong `pubspec.lock` và `Cargo.lock`.
3. **Import-time `SystemExit` khi thiếu `openpyxl` (`ops/catalog_engine.py:43`):** Làm sập quá trình thu thập test (`pytest`) ở môi trường tối giản.
4. **Chưa có kiểm thử E2E trong CI (`ci.yml`):** 50 Playwright website E2E tests chưa bao giờ chạy tự động trên GitHub Actions, và `release.yml` không có cổng `pytest`/`ruff`/`mypy` trước khi phát hành tag.
