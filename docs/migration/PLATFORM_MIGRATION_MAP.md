# KAS M0 — Platform Migration Map: Windows & Android (`PLATFORM_MIGRATION_MAP.md`)

> **Phạm vi nền tảng chính thức:** **Windows 10/11 (x64)** và **Android 8.0+ (API 26+)** — macOS, Linux desktop và Docker/GHCR **không** thuộc phạm vi hỗ trợ phát hành (`README.md:22`, `pyproject.toml:20-21`, `packaging/build_binary.py`).  
> **Quy ước nhãn:** `[VERIFIED]`, `[INFERRED]`, `[UNKNOWN]`.

---

## 1. Kiểm kê nền tảng Windows hiện tại `[VERIFIED]`

### 1.1. Hai phương thức đóng gói & Lý do tồn tại SAC-Safe
| Gói phát hành | Công cụ / Nguồn | Đặc điểm kỹ thuật | Rủi ro / Hạn chế |
| :--- | :--- | :--- | :--- |
| **`kas-windows-sac-safe.zip`** *(khuyến nghị hiện tại)* | `packaging/build_sac_bundle.py`, `packaging/windows/*.{ps1,cmd}` | Chạy thuần Python đã ký số bởi PSF + `stdlib-http` (0 `.exe`/`.dll` tự biên dịch) nhằm vượt **Windows 11 Smart App Control (SAC)**. Bắt buộc 100% **7-bit ASCII + CRLF** (kiểm bởi `sync_version.py --check` & PowerShell 5.1 AST). Đăng ký Add/Remove Programs ở `HKCU` (không cần Admin). Tạo lối tắt `.lnk` qua `WScript.Shell` mở Edge/Chrome `--app=URL` | Phụ thuộc cài đặt Python hệ thống + `winget` cho công cụ ngoài (`tesseract`, `poppler`, `ffmpeg`, `7z`, `gh`, `git`). Giới hạn JSON 4MB của `stdlib-http` làm hỏng Studio upload >3MB |
| **`kas-windows-x64.exe`** | `packaging/pyinstaller.spec` (59L), `packaging/build_binary.py`, `windows_version_info.txt` | One-file PyInstaller (`upx=False`), nhúng `kas_config.json` & `web/static` | **Bị Windows 11 Smart App Control chặn** nếu chưa ký số Authenticode thương mại/EV |

### 1.2. Các API & Hành vi đặc thù Windows trong mã nguồn `[VERIFIED]`
- **Đường dẫn cấu hình & dữ liệu (`core/config.py:73-78,349`):** Hiện dùng `C:\Users\<user>\.config\kas` và `C:\Users\<user>\.local\share\kas` (**KHÔNG** dùng `%APPDATA%` / `%LOCALAPPDATA%` mặc định!), trong khi bộ cài tạo launcher ở `%LOCALAPPDATA%\kas\bin`.
- **Registry (`winreg`):** `core/tools_env.py:55-169` (đọc `HKLM`/`HKCU` `Path`, ghi `HKCU\Environment\Path` không broadcast `WM_SETTINGCHANGE`), `ops/updater.py:543`, `ops/uninstaller.py:89`.
- **Win32 FFI (`ctypes`):** `cli/terminal.py:1501-1507` gọi `ctypes.windll.kernel32` bật `ENABLE_VIRTUAL_TERMINAL_PROCESSING`.
- **Desktop Shell (`web/desktop.py`):** `pywebview` (dễ bị SAC chặn) fallback sang Edge/Chrome/Brave `--app=URL --user-data-dir=<data_dir>/browser_profile`. **Không** có system tray icon.
- **Process cleanup (`web/lifecycle.py:262-443`):** Dùng PowerShell `Win32_Process` CIM + `taskkill /PID /T /F`.
- **Firewall LAN (`web/android_bridge.py:270-328`):** `netsh advfirewall` cho TCP `<port>` + UDP `8766` (cần quyền Admin nếu tạo mới).
- **Reveal in Explorer (`ops/explorer.py:852-858`):** `explorer.exe /select,<path>` và `os.startfile()`.
- **Bảo mật tệp:** `os.chmod(path, 0o600)` trong `core/accounts.py:85` và `drive_api.py:273` **hầu như vô tác dụng trên Windows NTFS** (chỉ chỉnh thuộc tính ReadOnly, không hạn chế NTFS ACL của người dùng khác!).

### 1.3. Chuyển đổi Windows sang Flutter/Dart + Rust `[INFERRED]`
| Hạng mục | Thực hiện đích (Flutter Windows x64) | Cảnh báo / Rủi ro quan trọng |
| :--- | :--- | :--- |
| **Phân phối & Smart App Control (SAC)** | **CRITICAL:** Flutter Windows biên dịch `kas.exe` + `flutter_windows.dll` + các DLL plugin + Rust FFI `.dll`! Trên máy bật **Windows 11 SAC**, mọi binary không ký số đều bị chặn ngay khi chạy | **Bắt buộc quyết định sớm (M1/M10):** Cần **Microsoft Trusted Signing / EV Authenticode** hoặc đóng gói **MSIX ký số** để đạt SAC-safe! Nếu chưa có chứng chỉ ký số thương mại, phải xác định rõ chính sách phát hành song song |
| **Đường dẫn dữ liệu** | Đọc tương thích ngược cả `~/.config/kas` + `~/.local/share/kas` (di sản Python) khi migration; cân nhắc giữ tương thích hoặc chuẩn hóa `%APPDATA%`/`%LOCALAPPDATA%` (cần ADR) | Không để mất cấu hình/kho của người dùng KAS v3.0 nâng cấp lên |
| **Lưu trữ bí mật** | Dùng Windows Credential Manager / DPAPI (`flutter_secure_storage` / `win32` CryptProtectData) thay JSON trần | Khắc phục hoàn toàn lỗi `chmod 0o600` vô hiệu trên NTFS |
| **Target ABI Rust** | `x86_64-pc-windows-msvc` (bắt buộc MSVC toolchain đồng nhất với Flutter Windows CMake/Visual Studio 2022) | Đóng gói `.dll` cùng thư mục executable, kiểm chứng phụ thuộc `vcruntime140.dll` |
| **OS Integration** | `file_selector` (File/Folder picker), `url_launcher` / `explorer.exe /select`, `window_manager` (kích thước, tối thiểu 960×640, single-instance mutex) | Bỏ hoàn toàn `pywebview`, Edge `--app`, PowerShell process sweeping |

---

## 2. Kiểm kê nền tảng Android hiện tại (`packaging/android/`) `[VERIFIED]`

### 2.1. Cấu hình Build, Chaquopy & Chứng chỉ cố định
- **ID ứng dụng & Chứng chỉ phát hành cố định (BẤT BIẾN — KHÔNG ĐƯỢC THAY ĐỔI):**
  - `applicationId`: `io.github.kariusnocr.kas` (`packaging/android/app/build.gradle:11`)
  - **SHA-1:** `FF:D4:BA:CE:3C:48:C1:53:AF:BC:44:B3:AD:FE:6D:5C:31:8B:61:BC`
  - **SHA-256:** `EC:65:9D:B8:08:53:33:6C:CE:BA:66:46:F2:3F:19:21:D6:2F:12:D3:DB:8B:6C:08:BE:7F:1F:51:14:1E:A0:96`
  - Keystore nạp từ GitHub Secrets (`KAS_ANDROID_KEYSTORE_*`, fallback debug nếu không có).
- **SDK & Version:** `compileSdk 34`, `minSdk 26` (Android 8.0), `targetSdk 34` (Android 14; lưu ý README ghi nhầm API 35), `versionCode 30000`, `versionName "3.0.0"`.
- **ABI Filters (`build.gradle:18`):** **`arm64-v8a` và `x86_64`** (không build `armeabi-v7a`; hỗ trợ `-PkasSplitAbi=true` + `universalApk true`).
- **Toolchain hiện tại:** AGP `8.3.2`, Gradle `8.7`, Java `17`, Chaquopy `15.0.1` (Python `3.11`), **0 thư viện AndroidX/Jetpack** (`dependencies {}` trống).
- **7 gói Python đóng gói trên Android:** `certifi`, `openpyxl`, `google-api-python-client`, `google-auth-oauthlib`, `google-auth-httplib2`, `Pillow`, `numpy` (**KHÔNG** có `pymupdf`, `opencv`, `fastapi`, `uvicorn`, `sqlite-vec`, `faster-whisper`, `torch`, `weasyprint`).

### 2.2. Thành phần Native Java (3 lớp, 1,824L; 0 Kotlin) & Lỗ hổng đã xác minh `[VERIFIED]`
1. **`MainActivity.java` (1,536L):**
   - Khởi động Chaquopy trên background thread → `kas_android_boot.py` → `web/android_bridge.py` (`stdlib-http` trên `127.0.0.1:8765`), hiển thị toàn bộ UI bằng `WebView` + `KasJsBridge` (20 phương thức `@JavascriptInterface`).
   - **OAuth 2.0:** Custom URI scheme `io.github.kariusnocr.kas:/oauth2redirect` mở trình duyệt ngoài (`ACTION_VIEW`, không dùng Chrome Custom Tabs).
   - **Share-to-KAS:** `ACTION_SEND` / `ACTION_SEND_MULTIPLE` (`application/pdf`, `image/*`, `text/plain`, `*/*`) chép stream vào `<filesDir>/kas/data/inbox/`.
   - **SAF (`ACTION_OPEN_DOCUMENT_TREE`):** Lưu `takePersistableUriPermission` trong `SharedPreferences` (`saf_tree_uris`), nhưng **Python không đọc được trực tiếp `content://` URI**!
   - **UDP 8766 LAN Discovery:** Broadcast `KAS_DISCOVER_V1` tìm PC trong mạng Wi-Fi.
   - **QR / ISBN Scanner:** Cấp quyền Camera cho WebView để JS chạy `BarcodeDetector` (không dùng ZXing/MLKit; dễ lỗi trên WebView Android cũ không hỗ trợ `BarcodeDetector`).
   - **APK Self-Update:** `KasFileProvider` (`io.github.kariusnocr.kas.provider`) chia sẻ tệp trong `{updates,logs}/` kèm `REQUEST_INSTALL_PACKAGES`.
   - **App Lock:** Thực hiện bằng Python PBKDF2, không dùng Android KeyStore hay `BiometricPrompt`.
2. **`KasSyncJobService.java` (136L):** `JobService` định kỳ ≥15 phút trên Wi-Fi (`NETWORK_TYPE_UNMETERED`), POST `http://127.0.0.1:<port>/api/sync/lan/run`. **Lỗi thực tế:** Không khởi động lại Python/Chaquopy nếu hệ điều hành đã kill tiến trình nền → đồng bộ nền thất bại khi cold wakeup!
3. **`AndroidManifest.xml` (89L) — Cảnh báo bảo mật & chính sách:**
   - `android:allowBackup="true"` (`L20`): **Rủi ro rò rỉ dữ liệu** (DB, `account.json`, `token.json`, `ai_config.json` có thể bị Android Auto Backup tải lên đám mây ngoài ý muốn!).
   - `android:usesCleartextTraffic="true"` + `network_security_config.xml`: mở rộng cho mọi tên miền thay vì chỉ loopback/LAN RFC1918.
   - `MANAGE_EXTERNAL_STORAGE` + `REQUEST_INSTALL_PACKAGES`: phù hợp phân phối APK trực tiếp (GitHub Releases), nhưng bị hạn chế nghiêm ngặt nếu sau này phát hành qua Google Play.

### 2.3. Chuyển đổi Android sang Flutter/Dart + Rust `[INFERRED]`
| Hạng mục | Giải pháp đích (Flutter Android) | Ràng buộc bắt buộc |
| :--- | :--- | :--- |
| **Kế thừa nâng cấp liền mạch** | Giữ nguyên `applicationId = "io.github.kariusnocr.kas"`, ký bằng cùng Release Keystore (SHA-1 cố định), tăng `versionCode > 30000` (ví dụ `40000` cho `v4.0.0`) | Đảm bảo cài đè APK mới không mất dữ liệu trong `<filesDir>/kas/` |
| **Di trú dữ liệu từ Chaquopy** | Đọc trực tiếp `<filesDir>/kas/config/` và `<filesDir>/kas/data/` (phát hiện cả trường hợp nhiều kho bị gộp do lỗi `KAS_DATA_DIR`!) để tách/nhập an toàn vào kho Drift mới | Backup bản sao trước khi chuyển; giữ bản cũ read-only trong rollback window |
| **Target SDK & ABI Rust** | Nâng `compileSdk`/`targetSdk` lên 35 (Android 15, hỗ trợ 16 KB page size cho native `.so`!). Rust target: **`aarch64-linux-android` (`arm64-v8a`)** bắt buộc + `x86_64-linux-android` cho emulator/CI (dùng `cargo-ndk` + NDK r27+) | **Bắt buộc kiểm chứng 16 KB ELF alignment** cho cả `sqlite3_flutter_libs`, `pdfrx` và Rust `.so` trên Android 15+! |
| **Android SAF thật** | Viết plugin Kotlin/Java `MethodChannel` dùng `androidx.documentfile` / `ContentResolver` cung cấp list/stat/openReadStream/createFile/delete qua URI bền vững cho `kas_vault` | Khắc phục hạn chế chí mạng hiện nay khi người dùng không cấp `MANAGE_EXTERNAL_STORAGE` |
| **Share-to-KAS & OAuth PKCE** | Kế thừa nguyên `intent-filter` `ACTION_SEND`/`ACTION_SEND_MULTIPLE` và custom scheme `io.github.kariusnocr.kas`; nâng OAuth lên Chrome Custom Tabs (`flutter_appauth`) | Tương thích ngược Google Cloud OAuth Client đã đăng ký với SHA-1 cố định |
| **Background Sync** | Thay `KasSyncJobService` (lỗi cold-start) bằng `WorkManager` (AndroidX) chạy trực tiếp Dart headless isolate | Hoạt động tin cậy ngay cả khi app đã bị đóng hẳn |
| **Bảo mật** | Đặt `android:allowBackup="false"` (hoặc `fullBackupContent` loại trừ toàn bộ DB/tokens), hạn chế cleartext chỉ cho `127.0.0.1`/LAN (hoặc dùng TLS LAN), lưu bí mật trong **Android Keystore (`EncryptedSharedPreferences`)** + `BiometricPrompt` | Đáp ứng Mục 14 Master Plan |
| **QR / ISBN Scanner** | Dùng thư viện native camera (`mobile_scanner` / ML Kit hoặc ZXing) thay `WebView BarcodeDetector` | Hoạt động ổn định trên mọi máy Android 8.0+ |
| **Android Termux** | `install_android_termux.sh` hiện dùng Python CLI — **không** thuộc Flutter APK | Xác định rõ có nghỉ hưu hay tách nhánh bảo trì riêng |

---

## 3. Bản đồ ranh giới Native / FFI hiện có & Mục tiêu `[VERIFIED → INFERRED]`

- **Hiện tại trong repo (`[VERIFIED]`):** **0 tệp** C/C++/Rust/Kotlin/Dart; chỉ có 3 ranh giới native: `ctypes.windll.kernel32` (Win VT), `winreg` (Win Registry), và Chaquopy JNI (`MainActivity.java` ↔ `kas_android_boot.py`).
- **Mục tiêu (`[INFERRED]`):**
  - **Flutter ↔ Rust FFI (`rust/kas_ffi`):** Ưu tiên PoC `flutter_rust_bridge` v2 (hỗ trợ async, progress stream, cancellation, typed error, không để panic xuyên biên) đối chiếu với C ABI thuần; build riêng cho `x86_64-pc-windows-msvc` và `aarch64-linux-android` (+ `x86_64-linux-android`) trên GitHub Actions CI.
  - **Flutter ↔ OS Native (`native/windows`, `native/android`):** Chỉ dùng cho các API hệ điều hành mà Dart không có sẵn (Windows DPAPI/Credential Manager, Single-Instance, File Explorer reveal; Android SAF `DocumentFile`, Share Intent, WorkManager, Biometric/Keystore, APK Intent install).
  - **Python Compatibility Worker (Chuyển tiếp M6–M10):** Trên **Windows**, có thể gọi tiến trình Python phụ (giao tiếp JSON-RPC qua stdio có version) cho OCR/HTR/ASR/VAD nếu PoC native/ONNX chưa đạt chất lượng tiếng Việt. Trên **Android**, không nhúng lại Chaquopy trong Flutter APK (kích thước + RAM quá lớn); xử lý OCR/ASR trên Android bằng on-device ML Kit / ONNX nhẹ hoặc ủy quyền sang PC LAN / remote provider do người dùng chọn.
