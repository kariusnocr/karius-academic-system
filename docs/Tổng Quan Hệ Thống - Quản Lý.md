# TỔNG QUAN HỆ THỐNG — KARIUS ACADEMIC SYSTEM (KAS `v2.4.0`)

**Karius Academic System (KAS `v2.4.0`)** là nền tảng quản trị tri thức học thuật & đa kho dữ liệu cho **Windows, Linux và Android**. Hệ thống kết hợp **5 backend lưu trữ** (Local FS/NAS, Google Drive, WebDAV, S3/R2/MinIO, `rclone`), **SQLite WAL v5 + FTS5**, **Vault Explorer v2 đọc-ghi**, **Không gian Học thuật** (Reader Studio, trích dẫn DOI/ISBN/arXiv, Bases/Kanban, Smart Rules), **KAS Digitizer Studio** (OCR 2 cột, HTR chữ viết tay, gỡ băng ASR, Video Slide+Audio, xuất Word/PDF/PPTX), **Hybrid RAG & Study Studio**, **MCP `2026-07-28`**, **Ứng dụng Android APK v2** và **Plugin SDK (`kas.plugins`)**.

- **Kho mã nguồn**: `kariusnocr/karius-academic-system`
- **Website chính thức**: `https://kariusnocr.github.io/karius-academic-system/`
- **Gói phát hành**: `karius-academic-system` (Python 3.11+) · `io.github.kariusnocr.kas` (`kas-android.apk`, `versionCode 20400`)

---

## 1. Kiến trúc Gói Phần Mềm (`src/karius_academic_system/`)

| Phân hệ | Mô-đun chính | Lệnh `kas` | Vai trò cốt lõi |
| :--- | :--- | :--- | :--- |
| `core/` | `vaults`, `context`, `local_fs`, `cloud_backends`, `drive_api`, `settings`, `accounts`, `logger`, `naming_rules`, `job_queue`, `plugins` | `vault`, `settings`, `account`, `logs`, `rules`, `plugins`, `auth` | Sổ đăng ký đa kho (`vaults.toml`), `VaultContext`, 5 backend lưu trữ, cài đặt ứng dụng, App Lock PBKDF2 200k vòng, nhật kí xoay vòng ẩn bí mật, hàng đợi tác vụ nền `JobQueue`/SSE và `kas.plugins` (5 hooks). |
| `store/` | `sqlite_store`, `academic_store`, `legacy_compat` | `db`, `undo` | Cơ sở dữ liệu SQLite WAL v5 riêng từng kho (`kas.db`), FTS5 toàn văn + phân đoạn nội dung, vector nhúng cục bộ, siêu dữ liệu học thuật và Sổ cái Hoàn tác (`Undo Journal`). |
| `ops/` | `explorer`, `explorer_ops`, `indexer`, `auditor`, `normalizer`, `catalog_engine`, `citations`, `reader_notes`, `smart_rules`, `sync_engine`, `dedup`, `setup_tools`, `updater`, `uninstaller` | `duyet`, `quet`, `kiem-tra`, `chuan-hoa`, `danh-muc-chuan`, `sync`, `setup`, `update`, `uninstall`, `doctor` | Vault Explorer v2 đọc-ghi qua `.kas_quarantine/`, quét tăng cường, kiểm toán & tinh gọn Danh Mục V7, trích dẫn BibTeX/APA 7/IEEE, ghi chú `[[Wikilinks]]`, đồng bộ 2 chiều 3-way bisync, cập nhật SHA-256 & gỡ cài đặt an toàn. |
| `media/` | `file_reader`, `content_analyzer`, `image_analyzer`, `audio_analyzer`, `video_analyzer`, `transcriber` | `doc-tep`, `phan-tich`, `phan-tich-anh`, `phan-tich-am-thanh`, `phan-tich-video` | Đọc đa định dạng, trích xuất nội dung, EXIF/dHash/OCR `vie+eng`, phân tích âm thanh/video và phiên âm ASR cục bộ. |
| `digitizer/` | `intake_router`, `toc_planner`, `image_preprocessor`, `ocr_engine`, `text_normalizer`, `docx_builder`, `qa_auditor`, `batch_runner` | `so-hoa` | Quy trình số hóa sách/tài liệu đa định dạng theo mục lục cuốn chiếu, hậu kiểm QA và xuất bản `.docx` chuẩn học thuật. |
| `studio/` | `core/`, `vision/`, `audio/`, `media/`, `builders/`, `pipelines/`, `cli` | `studio` (`kas-studio`) | **KAS Digitizer Studio**: Canonical IR v2, OCR 2 cột, HTR chữ viết tay, gỡ băng ASR kèm diễn giả, phân tích ảnh/video slide+audio và xuất **Word (`.docx`), PDF, PowerPoint (`.pptx`), MD/HTML/SRT**. |
| `ai/` | `rag`, `study_studio`, `tools`, `mcp_server`, `bridge` | `ai`, `mcp` | Hybrid RAG cục bộ (BM25 + Vector RRF `k=60`), Study Studio (tóm tắt có nguồn, ma trận so sánh, Mermaid, Anki), Chatbot AI v2 SSE và máy chủ **MCP `2026-07-28`** (26 công cụ + 3 mẫu tài nguyên `kas://`). |
| `web/` & `cli/` | `web/app`, `routes_v2`, `routes_academic`, `routes_sync`, `routes_studio`, `desktop`, `lifecycle`, `android_bridge`, `cli/main`, `cli/console` | `ui`, `desktop`, `android`, `quy-trinh-nhanh` | Máy chủ Web đồng nhất tuyến FastAPI ↔ `stdlib-http`, Desktop Workspace Shell (`Obsidian Ink` / `Archival Paper`), `Ctrl+K` Command Palette, cuộn ảo `KASVirtual`, cầu nối Android LAN PIN/QR & CLI tích hợp. |
| `sync/` | `drive_deploy`, `github_sync` | `trien-khai`, `github` | Xuất bản tài liệu/gói lên Google Drive và kiểm toán bảo mật rò rỉ khóa/token. |
| `packaging/` & `website/` | `windows/`, `android/`, `sync_version.py`, `website/` | — | Bộ cài Windows 11 SAC-Safe (7-bit ASCII + CRLF), Android APK v2 (Gradle + Chaquopy + SHA-1 cố định), SSOT đồng bộ phiên bản và Website chính thức trên GitHub Pages. |

---

## 2. Quy trình Vận hành Chuẩn

```bash
# Kết nối kho & kiểm tra môi trường
kas vault add "Tủ Sách" "E:\SÁCH"
kas vault add "Kho Drive" "https://drive.google.com/drive/folders/<FOLDER_ID>"
kas doctor

# Lập chỉ mục, duyệt kho & chuẩn hóa V6/V7
kas quet --tang-cuong
kas duyet
kas kiem-tra
kas danh-muc-chuan

# Số hóa & xuất bản tài liệu (Digitizer Studio)
kas studio pipeline tai_lieu.md --out-dir ./outputs --formats docx,pdf,pptx,md
kas studio htr trang_vo.jpg -o ./outputs/ghi_chep.docx
kas studio transcribe bai_giang.mp3 -o ./outputs/bien_ban.docx

# Đồng bộ 2 chiều, AI / MCP & giao diện
kas sync status
kas ai chat
kas mcp config --client claude
kas android serve --port 8765
kas desktop --browser --stdlib
```
