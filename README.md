# KAS — Karius Academic System

[![Release](https://img.shields.io/badge/release-v2.8.0-0ea5e9?style=flat-square)](https://github.com/kariusnocr/karius-academic-system/releases/latest)
[![Website](https://img.shields.io/badge/website-kariusnocr.github.io-0d9488?style=flat-square)](https://kariusnocr.github.io/karius-academic-system/)
[![Platforms](https://img.shields.io/badge/platforms-Windows%20%7C%20Android-10b981?style=flat-square)](#cài-đặt-nhanh)
[![Python](https://img.shields.io/badge/python-3.11%2B-3776ab?style=flat-square)](pyproject.toml)
[![CI](https://github.com/kariusnocr/karius-academic-system/actions/workflows/ci.yml/badge.svg)](https://github.com/kariusnocr/karius-academic-system/actions/workflows/ci.yml)

Nền tảng quản trị tri thức học thuật **Second Brain**, **Đọc & Chỉnh sửa Tệp Đa định dạng (KAS File Studio)** & đa kho dữ liệu (**Local FS, Google Drive, WebDAV, S3/R2, rclone**) dành riêng cho **Windows và Android** — tích hợp **Knowledge Graph**, **Spatial JSON Canvas 1.0**, **FSRS v4.5**, **KAS Dataview & GraphRAG**, **Vault Explorer v2**, **SQLite FTS5**, **Digitizer Studio**, **MCP `2026-07-28`**, **Android APK v2** và **Plugin SDK**.

> **Trang chủ & Tài liệu trực tuyến**: [kariusnocr.github.io/karius-academic-system](https://kariusnocr.github.io/karius-academic-system/)

---

## Cài đặt nhanh

| Nền tảng | Cách cài đặt | Gói phát hành |
| :--- | :--- | :--- |
| **Windows 10 / 11** *(an toàn Smart App Control)* | 1 lệnh PowerShell hoặc nhấp đúp `.cmd` | [`kas-windows-sac-safe.zip`](https://github.com/kariusnocr/karius-academic-system/releases/latest) · [`kas-windows-x64.exe`](https://github.com/kariusnocr/karius-academic-system/releases/latest) |
| **Android 8.0+** *(API 26–35)* | Cài trực tiếp APK gốc (Python 3.11 nhúng) hoặc Termux | [`kas-android.apk`](https://github.com/kariusnocr/karius-academic-system/releases/latest/download/kas-android.apk) |

> **Phạm vi hỗ trợ**: KAS phát triển và kiểm thử chính thức cho **Windows 10/11** và **Android 8.0+**.

### Windows 11 (Khuyến nghị)
```powershell
# Cài đặt mới hoặc cập nhật (tự cài công cụ, OCR tiếng Việt & lối tắt KAS)
irm https://raw.githubusercontent.com/kariusnocr/karius-academic-system/main/packaging/windows/install_windows_sac_safe.ps1 | iex

# Gỡ cài đặt an toàn (không chạm dữ liệu người dùng)
irm https://raw.githubusercontent.com/kariusnocr/karius-academic-system/main/packaging/windows/uninstall_windows_sac_safe.ps1 | iex
```
*Cài ngoại tuyến*: tải [`kas-windows-sac-safe.zip`](https://github.com/kariusnocr/karius-academic-system/releases/latest) → giải nén → nhấp đúp `Cai_Dat_KAS_Windows11.cmd`.

### Android (APK gốc hoặc Termux)
- **Ứng dụng gốc (`KAS`)**: Tải [`kas-android.apk`](https://github.com/kariusnocr/karius-academic-system/releases/latest/download/kas-android.apk) và chạm để cài đặt.
- **Android Termux (1 lệnh)**:
  ```bash
  curl -fsSL https://raw.githubusercontent.com/kariusnocr/karius-academic-system/main/packaging/android/install_android_termux.sh | bash
  ```

---

## Tính năng cốt lõi

| Phân hệ | Khả năng chính |
| :--- | :--- |
| **KAS File Studio (`kas file`)** | **Đọc & Chỉnh sửa tệp đa định dạng** (mở nhiều thẻ song song): đọc phân trang **PDF/EPUB/PPTX**, Ảnh (zoom/xoay), Audio/Video, ZIP/TAR; sửa & lưu trực tiếp **Markdown/Code, JSON/YAML/XML, Bảng CSV/TSV/XLSX & Word (`.docx`)** với **Diff**, Tìm/Thay thế Regex, kiểm tra xung đột `SHA-256`, **Lịch sử phiên bản (Snapshots)**, chuyển đổi định dạng & **Undo Journal**. |
| **Second Brain & Mạng Tri Thức (`kas brain`)** | Liên kết 2 chiều kiểu **Obsidian** (`[[Wikilinks]]`, Live Transclusion `![[Note#Heading]]`/`![[Note#^block]]`, `supports::`/`contradicts::`/`extends::`), **Đồ thị Lực**, Backlinks, Unlinked Mentions, **PageRank Hubs**, **Daily Notes**, **Auto-MOC**, **Inbox Triage**, đồng bộ 2 chiều Obsidian Vault. |
| **Spatial Canvas, FSRS & Dataview** | **Knowledge Canvas** chuẩn **Obsidian JSON Canvas 1.0**, **Ôn tập FSRS v4.5** tự trích thẻ (`Q :: A`, `==cloze==`, `{{c1::...}}`, Highlights + xuất Anki `.tsv`), truy vấn động **KAS Dataview** (`TABLE`/`LIST`/`TASK`), **GraphRAG 2-hop**, tổng hợp Literature Note & **Kiểm toán Lỗ hổng Tri thức**. |
| **Đa kho & Vault Explorer v2** | Quản lý song song Local/NAS, Google Drive, WebDAV, S3/R2/MinIO và `rclone` trên **SQLite WAL v8 + FTS5**; đọc-ghi an toàn qua `.kas_quarantine/`, cuộn ảo 10.000+ tệp, Bases/Kanban & Smart Rules. |
| **Digitizer Studio (`kas studio`)** | **OCR 2 cột / OCRmyPDF**, **HTR chữ viết tay**, **Gỡ băng ASR**, **Video Slide+Audio** → xuất **Word (`.docx`), PDF, PowerPoint (`.pptx`), MD/HTML/SRT**. |
| **Hybrid RAG & MCP `2026-07-28`** | Tìm kiếm lai **BM25 + Vector RRF (`k=60`)** kết hợp **GraphRAG**; máy chủ **MCP** (stdio + HTTP `/mcp`) với **43+ công cụ** (Second Brain + File Studio) cho Claude, Cursor, Antigravity. |
| **Android APK v2, Bảo mật & Plugin** | Ứng dụng gốc **`KAS`** ký số SHA-1 cố định, SAF, Share-to-KAS, quét QR/ISBN, đồng bộ **3-way bisync**, App Lock PBKDF2, PIN/QR LAN và **Plugin SDK (`kas.plugins`)**. |

---

## Bắt đầu nhanh (`kas`)

```bash
# 1. Kết nối kho & lập chỉ mục
kas vault add "Tài Liệu" "E:\SÁCH"
kas quet && kas duyet && kas db search "triet hoc"

# 2. Đọc & Chỉnh sửa tệp đa định dạng (KAS File Studio)
kas file create "GhiChu/Luan_An.md" --template markdown
kas file open "GhiChu/Luan_An.md" && kas file replace "GhiChu/Luan_An.md" "cũ" "mới" --apply
kas file convert "GhiChu/Luan_An.md" --to docx && kas file history "GhiChu/Luan_An.md"

# 3. Second Brain Complete (Obsidian Graph, Canvas, FSRS, Dataview & GraphRAG)
kas brain daily && kas brain canvas from-graph --title "Bản Đồ Tri Thức"
kas brain cards sync && kas brain graphrag "Kant phê phán kinh nghiệm luận như thế nào?"

# 4. Số hóa, Desktop, Android & AI / MCP
kas studio pipeline tai_lieu.md --out-dir ./outputs --formats docx,pdf,pptx,md
kas desktop --browser --stdlib && kas mcp config --client claude
```

---

## Kiến trúc & Tài liệu

```text
├── src/karius_academic_system/
│   ├── core/        # Đa kho, LocalFS/Cloud, OAuth, Cài đặt, Tài khoản, Quy tắc tên, Nhật kí
│   ├── store/       # SQLite WAL v8 + FTS5, AcademicStore, File Revisions & Undo Journal
│   ├── ops/         # Explorer v2, File Studio, Knowledge Graph, Canvas, FSRS, Dataview, GraphRAG, Bisync
│   ├── media/       # Đọc đa định dạng, OCR, phân tích ảnh/âm thanh/video
│   ├── digitizer/   # Số hóa tài liệu đa định dạng & kiểm toán QA học thuật
│   ├── studio/      # KAS Digitizer Studio (OCR 2 cột, HTR, ASR, Video & xuất Word/PDF/PPTX)
│   ├── ai/          # Hybrid RAG, GraphRAG, Study Studio, Chatbot AI v2 & MCP Server 2026-07-28
│   ├── web/         # Máy chủ Web (FastAPI / stdlib-http), Desktop Shell & Android Bridge
│   ├── cli/         # CLI hợp nhất `kas` & Console tích hợp
│   └── sync/        # Đồng bộ Google Drive & kiểm toán bảo mật GitHub
├── packaging/       # Bộ cài Windows SAC-safe, Android Gradle/Chaquopy & PyInstaller (Windows)
├── website/         # Website chính thức KAS (GitHub Pages)
├── docs/            # Hướng dẫn cài đặt, tổng quan kiến trúc & quy ước Danh Mục V7
└── tests/           # Kiểm thử đơn vị, route-parity, bảo mật & Playwright E2E
```

### Chứng chỉ Android cố định (`io.github.kariusnocr.kas`)
- **SHA-1**: `FF:D4:BA:CE:3C:48:C1:53:AF:BC:44:B3:AD:FE:6D:5C:31:8B:61:BC`
- **SHA-256**: `EC:65:9D:B8:08:53:33:6C:CE:BA:66:46:F2:3F:19:21:D6:2F:12:D3:DB:8B:6C:08:BE:7F:1F:51:14:1E:A0:96`

### Tài liệu tham khảo
- [**Hướng dẫn Sử dụng chi tiết (User Guide — KAS v2.8.0)**](docs/USER_GUIDE.md)
- [**Hướng dẫn Nhà phát triển & Kiến trúc hệ thống (Developer Guide — KAS v2.8.0)**](docs/DEVELOPER_GUIDE.md)
- [Hướng dẫn cài đặt & sử dụng](docs/H%C6%B0%E1%BB%9Bng%20D%E1%BA%ABn%20C%C3%A0i%20%C4%90%E1%BA%B7t%20Ph%E1%BA%A7n%20M%E1%BB%81m%20-%20Storage.md)
- [Tổng quan kiến trúc hệ thống](docs/T%E1%BB%95ng%20Quan%20H%E1%BB%87%20Th%E1%BB%91ng%20-%20Qu%E1%BA%A3n%20L%C3%BD.md)
- [Quy ước Danh Mục V7](docs/T%E1%BB%95ng%20Quan%20H%E1%BB%87%20Th%E1%BB%91ng%20-%20Quy%20%C6%AF%E1%BB%9Bc%20Danh%20M%E1%BB%A5c%20V7.md)
- [Bản phát hành mới nhất (GitHub Releases)](https://github.com/kariusnocr/karius-academic-system/releases/latest)
