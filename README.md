# KAS — Karius Academic System

[![Version](https://img.shields.io/badge/release-v2.4.0-0ea5e9?style=flat-square)](https://github.com/kariusnocr/karius-academic-system/releases/latest)
[![Website](https://img.shields.io/badge/website-kariusnocr.github.io-0d9488?style=flat-square)](https://kariusnocr.github.io/karius-academic-system/)
[![Platforms](https://img.shields.io/badge/platforms-Windows%20%7C%20Linux%20%7C%20Android-10b981?style=flat-square)](#nền-tảng-hỗ-trợ)
[![Python](https://img.shields.io/badge/python-3.11%2B-3776ab?style=flat-square)](pyproject.toml)
[![CI](https://github.com/kariusnocr/karius-academic-system/actions/workflows/ci.yml/badge.svg)](https://github.com/kariusnocr/karius-academic-system/actions/workflows/ci.yml)

> **Website chính thức**: [https://kariusnocr.github.io/karius-academic-system/](https://kariusnocr.github.io/karius-academic-system/)

Phần mềm quản trị tri thức & đa kho dữ liệu (**Local FS, Google Drive, WebDAV, S3/R2, rclone**) dành riêng cho **Windows, Linux và Android** — tích hợp **Explorer v2 đọc-ghi**, **SQLite FTS5**, **Academic Workspace**, **Hybrid RAG & Study Studio**, **MCP 2026-07-28 (19 công cụ)**, **Android APK v2** và **Plugin (`kas.plugins`)**.

---

## Nền tảng hỗ trợ

| Nền tảng | Hình thức cài đặt | Gói phát hành |
| :--- | :--- | :--- |
| **Windows 10 / 11** *(an toàn Smart App Control)* | 1 lệnh PowerShell hoặc nhấp đúp `.cmd` | [`kas-windows-sac-safe.zip`](https://github.com/kariusnocr/karius-academic-system/releases/latest) · [`kas-windows-x64.exe`](https://github.com/kariusnocr/karius-academic-system/releases/latest) |
| **Linux** *(x86_64 / Docker GHCR)* | Binary độc lập, `pip` hoặc Docker `ghcr.io` | [`kas-linux-x64`](https://github.com/kariusnocr/karius-academic-system/releases/latest) · `.whl` |
| **Android 8.0+** *(API 26–35)* | Ứng dụng gốc độc lập (Python 3.11 nhúng) hoặc Termux | [`kas-android.apk`](https://github.com/kariusnocr/karius-academic-system/releases/latest/download/kas-android.apk) |

> **Phạm vi hỗ trợ**: KAS tập trung phát triển và kiểm thử chính thức trên **Windows, Linux và Android**.

---

## Tính năng chính (`v2.4.0`)

| Nhóm | Khả năng cốt lõi |
| :--- | :--- |
| **Đa kho dữ liệu (5 Backends)** | Quản lý song song thư mục cục bộ/NAS, Google Drive, WebDAV (Nextcloud/ownCloud), S3/Cloudflare R2/MinIO và `rclone` trên cùng chỉ mục **SQLite WAL v5**. |
| **Vault Explorer v2 & FTS5 (`kas duyet`)** | Đọc-ghi an toàn qua `.kas_quarantine/` + Hoàn tác (**Undo Journal**), cuộn ảo 10.000+ tệp, xem trước đa định dạng, ảnh thu nhỏ & tìm kiếm toàn văn **FTS5** xuyên kho. |
| **Không gian Học thuật & Chuẩn V6/V7** | **Reader Studio** (`[[Wikilinks]]`, xuất Obsidian), trích dẫn **DOI/ISBN/arXiv → BibTeX/RIS/APA 7/IEEE**, Bases/Kanban, **Smart Rules** và 4 preset đặt tên Chuẩn V6 + 5 mã kiểm toán V7. |
| **Số hóa & Digitizer Studio (`kas so-hoa` / `kas studio`)** | **OCR 2 cột / OCRmyPDF**, **HTR chữ viết tay** (tẩy dòng kẻ, tách dòng), **Gỡ băng ASR + diễn giả**, **Video Slide+Audio**, xuất **Word (`.docx`), PDF Unicode & Searchable PDF, PowerPoint (`.pptx`), MD/HTML/SRT**. |
| **Hybrid RAG & Study Studio Cục bộ** | Kết hợp **BM25 (FTS5) + Vector RRF (`k=60`)** cục bộ; tự sinh tóm tắt có trích dẫn, ma trận so sánh, Mermaid Mindmap và Flashcards Anki; hỗ trợ Ollama, Gemini, OpenAI. |
| **Chatbot AI v2 & MCP `2026-07-28`** | Máy chủ **MCP `2026-07-28`** (stdio + Streamable HTTP `/mcp`) với **26 công cụ** & 3 mẫu tài nguyên `kas://` cho Claude Desktop, Cursor và Antigravity. |
| **Android APK v2 & Đồng bộ 2 chiều** | Ứng dụng gốc **`KAS`** ký số **SHA-1 cố định**, SAF, Share-to-KAS, quét QR ghép đôi LAN & mã ISBN, `JobScheduler` chạy nền và đồng bộ 2 chiều **3-way hash bisync**. |
| **Hệ sinh thái Plugin & Bảo mật** | Mở rộng qua `kas.plugins` (5 hooks cô lập lỗi); App Lock PBKDF2 200k vòng, ghép đôi LAN PIN 6 số/QR, tuyến HTTP đồng nhất FastAPI ↔ `stdlib-http` và xác thực `SHA256SUMS.txt`. |

---

## Cài đặt nhanh

### Windows 11 (Khuyến nghị — an toàn Smart App Control)
Mở PowerShell và chạy 1 lệnh (tự cài KAS, công cụ CLI, OCR tiếng Việt và tạo lối tắt **`KAS`** trên Desktop):
```powershell
irm https://raw.githubusercontent.com/kariusnocr/karius-academic-system/main/packaging/windows/install_windows_sac_safe.ps1 | iex
```
- **Cài offline**: Tải [`kas-windows-sac-safe.zip`](https://github.com/kariusnocr/karius-academic-system/releases/latest) → giải nén → nhấp đúp **`Cai_Dat_KAS_Windows11.cmd`**.
- **Cập nhật** *(từ `v1.4.0+`)*: Bấm **Cập nhật tự động ngay** trong ứng dụng hoặc chạy `kas update`.
- **Gỡ cài đặt**: Qua *Windows Settings → Apps → Installed Apps*, tab *Cài Đặt* hoặc:
  ```powershell
  irm https://raw.githubusercontent.com/kariusnocr/karius-academic-system/main/packaging/windows/uninstall_windows_sac_safe.ps1 | iex
  ```

### Android (Điện thoại & Máy tính bảng)
1. **Ứng dụng gốc (`KAS`)**: Tải [`kas-android.apk`](https://github.com/kariusnocr/karius-academic-system/releases/latest/download/kas-android.apk) và chạm để cài đặt.
   *(Nếu nâng cấp từ bản `<= v1.8.0`, hãy gỡ bản cũ 1 lần để chuyển sang chứng chỉ ký số cố định; từ `v1.9.0+` mọi bản cập nhật đều nâng cấp tại chỗ.)*
2. **Android Termux (1 lệnh)**:
   ```bash
   curl -fsSL https://raw.githubusercontent.com/kariusnocr/karius-academic-system/main/packaging/android/install_android_termux.sh | bash
   ```

### Linux & Docker
```bash
# Cài từ mã nguồn (Python 3.11+)
pip install -e ".[all]"

# Hoặc chạy bằng Docker Compose (truy cập http://127.0.0.1:8765)
docker compose up --build -d
```
Hoặc tải trực tiếp binary [`kas-linux-x64`](https://github.com/kariusnocr/karius-academic-system/releases/latest) đã kiểm chứng `SHA256SUMS.txt`.

---

## Bắt đầu nhanh (`kas`)

```bash
# Kết nối kho cục bộ hoặc Google Drive bất kỳ
kas vault add "Tài Liệu" "E:\SÁCH"
kas vault add "Kho Drive" "https://drive.google.com/drive/folders/<FOLDER_ID>"

# Quét chỉ mục, duyệt thư mục & tìm kiếm tức thì
kas quet
kas duyet
kas db search "triet hoc"

# Số hóa & chuyển đổi sách quét / tài liệu đa định dạng sang Word (.docx)
kas so-hoa plan --input sach.pdf --work-dir ./du_an_so_hoa --scan-toc
kas so-hoa process-rolling --work-dir ./du_an_so_hoa
kas so-hoa assemble-master --work-dir ./du_an_so_hoa --confirmed

# Digitizer Studio (OCR, HTR viết tay, gỡ băng, ảnh/video → Word/PDF/PPTX)
kas studio pipeline tai_lieu.md --out-dir ./outputs --formats docx,pdf,pptx,md
kas studio htr trang_vo.jpg -o ./outputs/ghi_chep.docx && kas studio transcribe bai_giang.mp3 -o ./outputs/bien_ban.docx

# Mở ứng dụng giao diện & ghép nối điện thoại Android qua Wi-Fi
kas desktop --browser --stdlib
kas android serve --port 8765

# Trợ lý AI, MCP Server, nhật kí lỗi & cập nhật
kas ai ask "Thống kê kho và kiểm tra lỗi đặt tên"
kas mcp config --client claude
kas logs export --format txt
kas update
```

---

## Chứng chỉ Android cố định (`io.github.kariusnocr.kas`)

Dùng để đăng ký OAuth trên **Google Auth Platform** và xác minh tính toàn vẹn của `kas-android.apk`:

- **SHA-1**: `FF:D4:BA:CE:3C:48:C1:53:AF:BC:44:B3:AD:FE:6D:5C:31:8B:61:BC`
- **SHA-256**: `EC:65:9D:B8:08:53:33:6C:CE:BA:66:46:F2:3F:19:21:D6:2F:12:D3:DB:8B:6C:08:BE:7F:1F:51:14:1E:A0:96`

---

## Cấu trúc dự án & Tài liệu

```text
src/karius_academic_system/
├── core/        # Đa kho, LocalFS, Google Drive OAuth, Cài đặt, Tài khoản, Quy tắc tên, Nhật kí lỗi
├── store/       # SQLite WAL + FTS5 & Unified Undo Journal
├── ops/         # Duyệt kho, Quét chỉ mục, Kiểm toán, Chuẩn hóa, V7, Trùng lặp, Setup, Update, Uninstall
├── media/       # Đọc đa định dạng, phân tích nội dung, ảnh/OCR, âm thanh, video
├── digitizer/   # Số hóa tài liệu đa định dạng, TSV OCR, hậu kiểm QA & xuất bản Word (.docx) chuẩn học thuật
├── studio/      # KAS Digitizer Studio: OCR 2 cột, HTR chữ viết tay, Gỡ băng ASR, Ảnh/Video & Xây dựng Word/PDF/PPTX
├── ai/          # Công cụ Agent, MCP Server (JSON-RPC 2.0) & Chatbot AI
├── web/         # Máy chủ Web (FastAPI / stdlib), Desktop Shell, Cầu nối Android & Giao diện tĩnh
├── cli/         # Điểm vào CLI `kas` & Trình nhập lệnh tích hợp (Console)
└── sync/        # Đồng bộ Google Drive & kiểm toán bảo mật GitHub
packaging/       # Bộ cài Windows SAC-safe, dự án Android Gradle/Chaquopy & PyInstaller (Windows/Linux)
tests/           # Bộ kiểm thử tự động ngoại tuyến (100+ kiểm thử)
docs/            # Hướng dẫn cài đặt, tổng quan kiến trúc & quy ước Danh Mục V7
```

- [Hướng dẫn cài đặt & sử dụng chi tiết](docs/H%C6%B0%E1%BB%9Bng%20D%E1%BA%ABn%20C%C3%A0i%20%C4%90%E1%BA%B7t%20Ph%E1%BA%A7n%20M%E1%BB%81m%20-%20Storage.md)
- [Tổng quan kiến trúc hệ thống](docs/T%E1%BB%95ng%20Quan%20H%E1%BB%87%20Th%E1%BB%91ng%20-%20Qu%E1%BA%A3n%20L%C3%BD.md)
- [Quy ước Danh Mục V7](docs/T%E1%BB%95ng%20Quan%20H%E1%BB%87%20Th%E1%BB%91ng%20-%20Quy%20%C6%AF%E1%BB%9Bc%20Danh%20M%E1%BB%A5c%20V7.md)
- [Tải bản phát hành mới nhất (GitHub Releases)](https://github.com/kariusnocr/karius-academic-system/releases/latest)
