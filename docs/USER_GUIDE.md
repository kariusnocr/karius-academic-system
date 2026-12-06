# Hướng Dẫn Sử Dụng Chi Tiết — Karius Academic System (KAS v3.0.0)

> **Phiên bản áp dụng**: KAS `v3.0.0` (`versionCode 30000` · SQLite WAL Schema v9)  
> **Nền tảng hỗ trợ chính thức**: **Windows 10/11** (tương thích Smart App Control) và **Android 8.0+** (API 26–35)  
> **Trang chủ & Tài liệu trực tuyến**: https://kariusnocr.github.io/karius-academic-system/

---

## Mục Lục

1. [Tổng quan hệ thống & Triết lý Local-First](#1-tổng-quan-hệ-thống--triết-lý-local-first)
2. [Cài đặt, Xác minh SHA-256 & Cập nhật](#2-cài-đặt-xác-minh-sha-256--cập-nhật)
3. [Bắt đầu nhanh trong 5 phút](#3-bắt-đầu-nhanh-trong-5-phút)
4. [Quản lý Đa kho & Vault Explorer v2](#4-quản-lý-đa-kho--vault-explorer-v2)
5. [KAS File Studio — Đọc & Chỉnh sửa Tệp Đa định dạng](#5-kas-file-studio--đọc--chỉnh-sửa-tệp-đa-định-dạng)
6. [Second Brain Hoàn chỉnh (Obsidian-Style Knowledge Graph)](#6-second-brain-hoàn-chỉnh-obsidian-style-knowledge-graph)
7. [Spatial JSON Canvas 1.0, FSRS v4.5, KAS Dataview & GraphRAG](#7-spatial-json-canvas-10-fsrs-v45-kas-dataview--graphrag)
8. [Chuẩn Đặt Tên V6/V8, Danh Mục V7, Trích dẫn & Smart Rules](#8-chuẩn-đặt-tên-v6v8-danh-mục-v7-trích-dẫn--smart-rules)
9. [KAS Digitizer Studio — Số hóa OCR, HTR, Whisper & Media](#9-kas-digitizer-studio--số-hóa-ocr-htr-whisper--media)
10. [Trợ lý AI, Hybrid RAG, Study Studio & Kết nối MCP 2026-07-28](#10-trợ-lý-ai-hybrid-rag-study-studio--kết-nối-mcp-2026-07-28)
11. [Android APK v2, Ghép đôi Wi-Fi LAN & Đồng bộ 2 Chiều](#11-android-apk-v2-ghép-đôi-wi-fi-lan--đồng-bộ-2-chiều)
12. [Terminal tích hợp, Bảo mật, Sao lưu & Khắc phục sự cố](#12-terminal-tích-hợp-bảo-mật-sao-lưu--khắc-phục-sự-cố)

---

## 1. Tổng quan hệ thống & Triết lý Local-First

**Karius Academic System (KAS)** là bộ công cụ quản trị tri thức học thuật toàn diện, hoạt động **ưu tiên cục bộ (Local-First)** và **không thu thập dữ liệu người dùng (Zero Telemetry)**:

- **Sở hữu 100% dữ liệu**: Mọi tệp tài liệu, chỉ mục SQLite WAL v8 (`kas.db`), vector tìm kiếm Hybrid RAG, mạng lưới tri thức Second Brain, từ điển cá nhân Digitizer (`lexicon.json`) và ảnh chụp lịch sử tệp (`file_revisions`) đều nằm trực tiếp trên máy tính hoặc điện thoại của bạn.
- **Một lõi duy nhất cho mọi bề mặt**: Giao diện Desktop (`kas desktop`), Web Workspace (`kas ui`), dòng lệnh (`kas` với **52 lệnh chuẩn + 16 bí danh**), ứng dụng gốc Android (`kas-android.apk`) và máy chủ **MCP `2026-07-28` (50 công cụ)** dùng chung 100% logic nghiệp vụ.
- **An toàn mặc định**: Lệnh quét `kas quet` luôn **chỉ đọc (read-only)**; các thao tác di chuyển/đổi tên/xóa đi qua vùng cách ly `.kas_quarantine/` và **Sổ cái Hoàn tác hợp nhất (`kas undo`)**; mọi lần lưu trong **KAS File Studio** đều kiểm tra xung đột `SHA-256` và tự chụp **Revision Snapshot**.

```mermaid
flowchart LR
    A["1. Thu thập & Đa kho\n(Local, Drive, WebDAV, S3, rclone)"] --> B["2. Lập chỉ mục & Chuẩn hóa\n(SQLite WAL v8 + FTS5 + V6/V7)"]
    B --> C["3. Số hóa & Biên tập\n(Digitizer Studio Workbench + File Studio)"]
    C --> D["4. Second Brain\n(Graph, Canvas 1.0, FSRS v4.5, Dataview)"]
    D --> E["5. AI & Đồng bộ\n(GraphRAG, 50 MCP Tools, Android LAN Sync)"]
```

---

## 2. Cài đặt, Xác minh SHA-256 & Cập nhật

### 2.1. Windows 10 / 11 (Khuyến nghị: Gói SAC-Safe)

Windows 11 có thể bật tính năng **Smart App Control (SAC)** chặn các tệp `.exe` tự biên dịch không có chữ ký thương mại. KAS cung cấp gói **SAC-Safe** chạy thuần Python/stdlib-http, vượt SAC 100% và không yêu cầu quyền Administrator:

```powershell
# Cài đặt mới hoặc cập nhật tự động (1 dòng PowerShell)
irm https://raw.githubusercontent.com/kariusnocr/karius-academic-system/main/packaging/windows/install_windows_sac_safe.ps1 | iex
```

**Cài đặt ngoại tuyến (không cần Internet lúc cài):**
1. Tải `kas-windows-sac-safe.zip` từ [GitHub Releases](https://github.com/kariusnocr/karius-academic-system/releases/latest).
2. Giải nén vào một thư mục cố định.
3. Nhấp đúp `Cai_Dat_KAS_Windows11.cmd` để cài đặt và tạo lối tắt Desktop.
4. Khi chạy hằng ngày, nhấp đúp `Chay_Karius_Academic_System.cmd` hoặc chạy `kas desktop --browser --stdlib`.

**Tệp thực thi độc lập (`.exe`)**: Nếu máy Windows 10/11 tắt SAC và không muốn cài sẵn Python, có thể tải trực tiếp `kas-windows-x64.exe`.

**Gỡ cài đặt an toàn (không bao giờ chạm vào kho tài liệu gốc của bạn):**
```powershell
irm https://raw.githubusercontent.com/kariusnocr/karius-academic-system/main/packaging/windows/uninstall_windows_sac_safe.ps1 | iex
# Hoặc qua CLI (mặc định chỉ xem trước - dry-run):
kas uninstall --thuc-thi
```

### 2.2. Android 8.0+ (APK Gốc hoặc Termux)

1. **Ứng dụng Native Android APK v2 (Khuyên dùng)**:
   - Tải [`kas-android.apk`](https://github.com/kariusnocr/karius-academic-system/releases/latest/download/kas-android.apk) (nhúng sẵn Python 3.11 qua Chaquopy).
   - Chạm để cài đặt trực tiếp. Mọi phiên bản chính thức đều ký bằng **cùng một chứng chỉ phát hành cố định**, giúp cài đè cập nhật không mất dữ liệu kho:
     - **Package ID**: `io.github.kariusnocr.kas` (`versionCode 20900` cho `v2.9.0`)
     - **SHA-1**: `FF:D4:BA:CE:3C:48:C1:53:AF:BC:44:B3:AD:FE:6D:5C:31:8B:61:BC`
     - **SHA-256**: `EC:65:9D:B8:08:53:33:6C:CE:BA:66:46:F2:3F:19:21:D6:2F:12:D3:DB:8B:6C:08:BE:7F:1F:51:14:1E:A0:96`
2. **Android Termux (dành cho người dùng CLI nâng cao)**:
   ```bash
   curl -fsSL https://raw.githubusercontent.com/kariusnocr/karius-academic-system/main/packaging/android/install_android_termux.sh | bash
   ```

### 2.3. Kiểm chứng toàn vẹn tệp bằng `SHA256SUMS.txt`

Trước khi cài tệp tải về từ GitHub Releases, bạn có thể đối chiếu mã băm `SHA-256` trên trang [Trung tâm Tải xuống](https://kariusnocr.github.io/karius-academic-system/download.html#sha256-verifier) hoặc bằng dòng lệnh:

```powershell
# Windows PowerShell
(Get-FileHash .\kas-windows-sac-safe.zip -Algorithm SHA256).Hash.ToLower()
```

```bash
# Android Termux
sha256sum kas-android.apk
```

### 2.4. Kiểm tra môi trường & Tự động cập nhật

```bash
# Chẩn đoán đầy đủ Python, SQLite/FTS5, công cụ OCR/FFmpeg/Whisper và backend
kas doctor

# Tự động cài đặt công cụ phụ trợ (tesseract, poppler, ffmpeg, dữ liệu OCR vie+eng)
kas setup --ocr-data --chay-thu   # Xem trước
kas setup --ocr-data              # Thực thi

# Kiểm tra và cập nhật KAS có xác thực SHA-256
kas update --check
kas update                        # Cập nhật (hỗ trợ quay lui: kas update --rollback)
```

---

## 3. Bắt đầu nhanh trong 5 phút

```bash
# Bước 1: Kiểm tra phiên bản đang cài
kas version

# Bước 2: Kết nối kho tài liệu cục bộ đầu tiên
kas vault add "Hoc Thuat" "D:\TaiLieuHocTap"
kas vault list

# Bước 3: Quét chỉ mục SQLite WAL v8 + FTS5 (chỉ đọc, 100% an toàn)
kas quet --tang-cuong

# Bước 4: Tìm kiếm tức thì (<20 ms) theo tên và nội dung
kas db search "kinh te luong" --noi-dung

# Bước 5: Đồng bộ mạng lưới Second Brain & tạo ghi chú hằng ngày
kas brain sync
kas brain daily

# Bước 6: Mở giao diện Desktop Workspace đầy đủ (Explorer, File Studio, Graph, Canvas, AI, Terminal)
kas desktop --browser --stdlib
```

> **Mẹo chọn kho nhanh**: Mọi lệnh `kas` đều hỗ trợ cờ toàn cục `--kho <slug>` (hoặc `--vault <slug>`) để thao tác trên một kho cụ thể mà không làm đổi kho mặc định trong `vaults.toml`.

---

## 4. Quản lý Đa kho & Vault Explorer v2

### 4.1. Kết nối 5 loại Backend lưu trữ

| Backend | Mô tả & Tình huống sử dụng | Cách thiết lập nhanh |
| :--- | :--- | :--- |
| **Local FS / NAS** | Thư mục ổ cứng nội bộ, ổ rời, ổ mạng NAS | `kas vault add "Ten Kho" "D:\Sach"` |
| **Google Drive API** | Kho học thuật trên Google Drive qua OAuth 2.0 độc lập | `kas auth login` → `kas vault add "Drive" --backend gdrive` |
| **WebDAV (RFC 4918)** | Nextcloud, ownCloud, Synology WebDAV | Thêm trong tab *Kho dữ liệu* của UI hoặc `vaults.toml` |
| **S3 / R2 / MinIO** | AWS S3, Cloudflare R2, MinIO (ký số SigV4) | Thêm endpoint + bucket + credentials trong UI/config |
| **rclone** | Tích hợp mọi remote mà `rclone` hỗ trợ (OneDrive, Dropbox...) | Chỉ định remote `rclone` khi thêm kho |

### 4.2. Các thao tác thường dùng với Kho & Explorer v2

```bash
# Liệt kê, chuyển kho mặc định, xem thông tin và khởi tạo cấu trúc thư mục Chuẩn V7
kas vault list
kas vault use hoc-thuat
kas vault info
kas vault init-structure

# Duyệt thư mục, sắp xếp và xem trước ngay trên terminal
kas duyet "[01] HỌC THUẬT" --sort size --desc

# Tìm kiếm đa tiêu chí (regex, đuôi tệp, dung lượng, xuất CSV)
kas tra-cuu tim-kiem --duoi pdf,epub --min-mb 5 --xuat-csv ket_qua.csv

# Tìm kiếm xuyên TẤT CẢ các kho đang kết nối
kas db search "triet hoc" --noi-dung --tat-ca-kho

# Theo dõi biến động kho theo thời gian thực (tự cập nhật chỉ mục)
kas watch --truc-tiep

# Báo cáo sức khỏe kho & biến động giữa 2 ảnh chụp (snapshots/)
kas bao-cao --gan-day 14 --top 25
```

### 4.3. Vùng Cách ly An toàn & Hoàn tác (`kas undo`)

Mọi thao tác sửa đổi hàng loạt (chuẩn hóa tên, di chuyển, cách ly tệp trùng, chỉnh sửa tệp trong File Studio) đều ghi vào **Unified Undo Journal** trong SQLite:

```bash
# Xem lịch sử các lô thao tác có thể hoàn tác
kas undo list

# Xem trước kế hoạch hoàn tác (dry-run mặc định)
kas undo run <batch_id>

# Thực thi hoàn tác
kas undo run <batch_id> --thuc-thi
```

---

## 5. KAS File Studio — Đọc & Chỉnh sửa Tệp Đa định dạng

**KAS File Studio** (ra mắt ở `v2.8.0`) biến KAS thành không gian đọc và chỉnh sửa tệp trực tiếp theo **nhiều thẻ (multi-tab)** ngay trong Web/Desktop Workspace và CLI (`kas file` / bí danh `kas tep`).

### 5.1. Ma trận định dạng hỗ trợ

| Nhóm tệp | Định dạng | Chế độ hỗ trợ trong KAS File Studio |
| :--- | :--- | :--- |
| **Văn bản & Ghi chú** | `.md`, `.txt`, `.bib`, `.tex`, `.log`, `.ini`, `.toml` | Đọc + Chỉnh sửa trực tiếp, Preview Markdown, TOC, đếm từ |
| **Mã nguồn & Cấu hình** | `.py`, `.js`, `.ts`, `.html`, `.css`, `.sql`, `.sh`, `.ps1`, `.json`, `.yaml`, `.yml`, `.xml` | Chỉnh sửa có kiểm tra cú pháp JSON/YAML/XML, định dạng đẹp |
| **Bảng tính** | `.csv`, `.tsv`, `.xlsx` | Trình sửa bảng lưới trực quan (thêm/xóa hàng cột, nhiều sheet `.xlsx`) |
| **Tài liệu Word** | `.docx` | Đọc & chỉnh sửa cấu trúc qua Markdown học thuật (xuất chuẩn Times New Roman) |
| **Tài liệu phân trang** | `.pdf`, `.epub`, `.pptx` | Đọc phân trang, trích văn bản từng trang/slide, xem mục lục |
| **Đa phương tiện & Khác** | Ảnh (`.png`, `.jpg`, `.webp`, `.svg`), Audio/Video, `.zip`/`.tar`, Nhị phân | Xem ảnh (zoom/xoay), phát media, duyệt cây tệp nén, xem Hex dump |

### 5.2. Cơ chế an toàn khi chỉnh sửa tệp

1. **Bảo vệ xung đột (`expected_sha256`)**: Nếu tệp trên ổ đĩa bị ứng dụng ngoài sửa đổi trong lúc bạn đang mở, File Studio tự phát hiện lệch mã `SHA-256` và cảnh báo trước khi ghi đè.
2. **Ảnh chụp Lịch sử (`File Revisions`)**: Trước mỗi lần lưu, KAS tự động lưu bản chụp vào bảng `file_revisions` (SQLite WAL v8), cho phép xem Diff so sánh và **khôi phục về bất kỳ phiên bản cũ nào chỉ với 1 chạm**.
3. **Tích hợp Undo Journal**: Thao tác `file_edit` và `file_create` đều được ghi vào sổ cái hoàn tác thống nhất.

### 5.3. Hướng dẫn CLI `kas file` (bí danh `kas tep`)

```bash
# Xem thông tin định dạng, dung lượng, SHA-256 và khả năng chỉnh sửa
kas file info "GhiChu/Luan_An.md"

# Tạo tệp mới từ mẫu chuẩn (markdown, docx, csv, xlsx, json, yaml, python, bibtex, txt)
kas file create "GhiChu/Luan_An.md" --template markdown
kas file create "Bang/KhaoSat.csv" --template csv

# Đọc nội dung (hỗ trợ phân trang cho PDF/EPUB/PPTX)
kas file read "Sach/GiaoTrinh.pdf" --page 12

# Tìm & thay thế hàng loạt (hỗ trợ Regex; mặc định dry-run hiển thị Diff)
kas file replace "GhiChu/Luan_An.md" "kinh nghiệm" "thực nghiệm"
kas file replace "GhiChu/Luan_An.md" "chương (\d+)" "Chương \1" --regex --apply

# So sánh phiên bản, xem lịch sử snapshot và khôi phục
kas file revisions "GhiChu/Luan_An.md"
kas file restore "GhiChu/Luan_An.md" --rev <rev_id>

# Chuyển đổi định dạng nhanh (Markdown <-> DOCX, CSV <-> XLSX, JSON <-> YAML...)
kas file convert "GhiChu/Luan_An.md" --to docx
```

---

## 6. Second Brain Hoàn chỉnh (Obsidian-Style Knowledge Graph)

Bắt đầu từ `v2.6.0` và hoàn thiện ở `v2.7.0`, KAS vận hành như một **Second Brain** tương thích hoàn toàn với hệ sinh thái Markdown / Obsidian thông qua phân hệ **`kas brain`** (bí danh `kas mang-tri-thuc`, `kas ghi-chu`).

### 6.1. Cú pháp ghi chú & Liên kết tri thức

Mỗi ghi chú Markdown trong kho có thể dùng đầy đủ:

- **YAML Frontmatter**: `title`, `type` (`fleeting`, `literature`, `permanent`, `moc`, `daily`), `tags`, `aliases`, `status`, `rating`.
- **Liên kết 2 chiều (`[[Wikilinks]]`)**: `[[Kinh tế học vĩ mô]]`, `[[Kinh tế học vĩ mô|Vĩ mô]]`, `[[Ghi chú#Tiêu đề mục]]`.
- **Nhúng sống (Live Transclusion)**:
  - Nhúng toàn bộ ghi chú: `![[Khái niệm cốt lõi]]`
  - Nhúng riêng một mục tiêu đề: `![[Triết học Kant#Phê phán lý tính thuần túy]]`
  - Nhúng riêng một đoạn theo Block ID: `![[Luận điểm chính#^dinh-nghia-1]]`
- **Liên kết ngữ nghĩa có kiểu (Typed Semantic Links)**:
  - `supports:: [[Luận điểm A]]`
  - `contradicts:: [[Giả thuyết B]]`
  - `extends:: [[Lý thuyết C]]`
  - `cites:: [[Bài báo 2025]]`

### 6.2. Khai thác Mạng lưới Tri thức (Knowledge Graph)

```bash
# Quét & đồng bộ toàn bộ ghi chú, frontmatter, #tags và [[Wikilinks]] vào SQLite v8
kas brain sync

# Thống kê sức khỏe Second Brain (PageRank Hubs, Nút cô lập Orphans, Cụm cộng đồng)
kas brain stats

# Tạo hoặc mở ghi chú hằng ngày (Daily Note)
kas brain daily

# Tìm đường đi tri thức ngắn nhất giữa 2 khái niệm
kas brain path "Kant" "Học máy"

# Tự động tổng hợp bản đồ chủ đề (Auto-MOC - Map of Content)
kas brain moc --tag "#triet-hoc" --title "MOC - Triết Học Hiện Đại"

# Đồng bộ 2 chiều với kho Obsidian hiện có trên máy
kas brain obsidian-import "D:\MyObsidianVault"
kas brain obsidian-export "D:\ExportObsidian"
```

Trong giao diện Web/Desktop, mục **Second Brain / Đồ thị Tri thức** cung cấp:
- **Force-Directed Graph** tương tác trực tiếp (lọc theo `#tag`, loại liên kết, phóng to/kéo thả, tô sáng PageRank Hubs).
- **Backlinks ngữ cảnh** & **Unlinked Mentions** (gợi ý tự động những chỗ nhắc tới tên ghi chú nhưng chưa gắn `[[...]]`).
- **Inbox Triage**: Xử lý nhanh ghi chú nháp (`fleeting` → `literature` / `permanent`).

---

## 7. Spatial JSON Canvas 1.0, FSRS v4.5, KAS Dataview & GraphRAG

### 7.1. Spatial JSON Canvas 1.0 (Tương thích Obsidian Canvas)

Cho phép sắp xếp ghi chú, tệp PDF, thẻ văn bản và đường nối có nhãn trên bảng không gian vô hạn, lưu đúng chuẩn **JSON Canvas 1.0** (`.canvas`):

```bash
# Tự động dựng 1 bảng Canvas không gian từ cụm chủ đề trong Knowledge Graph
kas brain canvas from-graph --title "Bản Đồ Nghiên Cứu AI" --topic "RAG"
```

### 7.2. Ôn tập lặp lại ngắt quãng FSRS v4.5 & Xuất Anki

KAS tích hợp thuật toán **FSRS v4.5** tự động trích xuất thẻ ghi nhớ ngay từ ghi chú Markdown và Highlight của bạn:

- **Thẻ Hỏi – Đáp 1 dòng**: `Định lý Bayes phát biểu điều gì? :: P(A|B) = P(B|A)P(A)/P(B)`
- **Thẻ điền khuyết Cloze**: `Thuật toán ==Reciprocal Rank Fusion== kết hợp BM25 và Vector` hoặc `{{c1::SQLite WAL}} cho phép đọc ghi đồng thời.`

```bash
# Quét ghi chú & đồng bộ thẻ vào lịch ôn FSRS v4.5
kas brain cards sync

# Xem thẻ đến hạn ôn hôm nay và xuất ra Anki (.tsv)
kas brain cards due
kas brain cards export --out flashcards_anki.tsv
```

### 7.3. Truy vấn động KAS Dataview (`TABLE` / `LIST` / `TASK`)

Tương tự Obsidian Dataview nhưng chạy trực tiếp trên SQLite cục bộ siêu tốc:

```sql
-- Ví dụ truy vấn TABLE lọc các ghi chú nghiên cứu đã hoàn thiện
TABLE type, status, rating, updated_at
FROM #nghien-cuu
WHERE status = "done"
SORT rating DESC
LIMIT 20
```

```bash
# Chạy truy vấn Dataview từ CLI
kas brain query 'LIST FROM #triet-hoc WHERE type = "permanent" SORT title ASC'
kas brain query 'TASK WHERE completed = false LIMIT 15'
```

### 7.4. GraphRAG 2-Hop & Kiểm toán Lỗ hổng Tri thức

- **GraphRAG 2-hop**: Khi bạn đặt câu hỏi, KAS không chỉ tìm các đoạn văn khớp BM25 + Vector mà còn duyệt mở rộng **2 bước nhảy (2-hop)** qua đồ thị `[[Wikilinks]]` và liên kết ngữ nghĩa để trả lời sâu hơn kèm nguồn trích dẫn.
- **Knowledge Gap Auditor**: Phát hiện ghi chú cô lập (Orphans), cụm chủ đề thiếu tài liệu nền, liên kết gãy và cầu nối tri thức tiềm năng.

```bash
kas brain graphrag "So sánh phương pháp của Kant và Hume trong các ghi chú của tôi"
kas brain gaps
```

---

## 8. Chuẩn Đặt Tên V6/V8, Danh Mục V7, Trích dẫn & Smart Rules

### 8.1. Chuẩn Đặt Tên V6 & 4 Preset Tích Hợp

| Preset ID | Định dạng đích | Phù hợp cho |
| :--- | :--- | :--- |
| `academic_v6` | Giữ dấu tiếng Việt, viết hoa thư mục, đuôi chữ thường, bỏ nhãn rác `(final)`, `(copy)` | Kho học thuật, luận văn, giáo trình |
| `general_clean` | Làm sạch ký tự cấm OS, gom khoảng trắng thừa, giữ phong cách tự nhiên | Tài liệu văn phòng / cá nhân |
| `snake_case_dev` | Không dấu ASCII, chữ thường `snake_case` | Mã nguồn, tập dữ liệu nghiên cứu |
| `kebab_web` | Không dấu ASCII, chữ thường `kebab-case` | Tài nguyên web, xuất bản trực tuyến |

```bash
# Kiểm thử xem trước trước khi áp dụng (không sửa tệp thật)
kas rules test "[01] giao_trinh_triet_hoc_vnu (final).PDF" --preset academic_v6

# Kiểm toán toàn kho & tự sửa lỗi cơ học an toàn
kas kiem-tra
kas kiem-tra --sua-an-toan --thuc-thi

# Lập kế hoạch & chuẩn hóa tên hàng loạt (có checkpoint + Undo)
kas chuan-hoa --plan
kas chuan-hoa --execute

# Gợi ý tên thông minh từ nội dung tài liệu (AI Naming V8)
kas dat-ten thu "tai_lieu_chua_dat_ten.pdf"
kas dat-ten catalog-profiles
```

### 8.2. Danh Mục Hệ Thống V7 & 5 Mã Kiểm Toán

KAS tự sinh và cập nhật bảng Danh Mục `.xlsx`/Google Sheets kèm cơ chế **Smart Pruning** (tinh gọn nhánh 1-con):

- `DANH_MUC_RAC_KY_THUAT`: Thư mục rác kỹ thuật (`.git`, `__pycache__`, `node_modules`, `.DS_Store`).
- `DANH_MUC_MO_COI`: Thư mục rỗng / mồ côi không chứa tài liệu hợp lệ.
- `DANH_MUC_TRUNG_TEN`: Trùng tên sau khi chuẩn hóa không dấu.
- `DANH_MUC_SAI_TEN`: Vi phạm Chuẩn V6.
- `DANH_MUC_CO_THE_TINH_GON`: Nhánh lồng sâu thừa có thể gộp gọn.

```bash
kas danh-muc-chuan --thuc-thi
# Hoặc chạy trọn quy trình bảo trì định kỳ 7-8 bước:
kas bao-tri-dinh-ki --tang-cuong --thuc-thi
```

### 8.3. Quản lý Trích dẫn Học thuật & Smart Rules

```bash
# Tra cứu tự động từ CrossRef, OpenAlex, OpenLibrary, arXiv và xuất BibTeX / APA 7 / IEEE
kas trich-dan lookup --doi 10.1038/s41586-021-03819-2 --save-for doc_01
kas trich-dan export --format bibtex
kas trich-dan export --format apa

# Tự động gắn thẻ / đổi tên / phân loại tệp mới bằng Smart Rules
kas smart-rules list
kas smart-rules test "HoaDon_2026.pdf"
kas smart-rules run ./inbox/file.pdf --thuc-thi
```

---

## 9. KAS Digitizer Studio — Số hóa OCR, HTR, Whisper & Media

Phân hệ **KAS Digitizer Studio v2.9.0** (`kas studio` / `kas-studio`, tích hợp trực tiếp thẻ **Digitizer Studio Workbench** ngay trong giao diện Web/Desktop và cầu nối cuốn chiếu `kas so-hoa` / `digitizer/studio_bridge.py`) biến tài liệu scan, chữ viết tay, âm thanh và video bài giảng thành tài liệu học thuật chỉnh chu ở mọi định dạng:

- **Digitizer Studio Workbench (UI 4 khung)**: Kéo-thả tải nguồn hoặc chọn trực tiếp tệp từ kho hiện hành, theo dõi tiến độ **SSE thời gian thực** (`studio-pipeline`, `studio-batch`), đối chiếu song song **Side-by-Side ảnh gốc ↔ khối văn bản**, sửa trực tiếp hàng đợi hậu kiểm **HTR/OCR Review Queue** để **Personal Lexicon** tự học, quản lý dự án **Batch / Rolling Book Checkpoint** và xuất 1 chạm sang **File Studio** hoặc **Second Brain**.
- **Vision / Audio Core v2**: Tiền xử lý ảnh vector hóa NumPy (fallback thuần Pillow), tự động **Auto-Deskew** căn thẳng trang nghiêng, tách **hình minh họa (`extract_figure_regions`)**, nhận diện **bảng & công thức toán**, xác minh **Hybrid Vision-LLM** cho khối độ tin cậy thấp, và tự động cắt đoạn âm thanh **VAD Chunking** ghép lại mốc thời gian cho bản ghi bài giảng dài.
- **Document Builders v2**: Xuất đồng thời **Word (`.docx`)**, **PDF** (hỗ trợ header/footer động, watermark chéo, tài liệu tham khảo & chế độ an toàn khi thiếu font TTF), **PowerPoint (`.pptx`)**, **EPUB 3.3 thuần Python (`.epub`)**, **LaTeX học thuật tiếng Việt (`.tex` + `.bib`)**, **Markdown/HTML/SRT** và **KAS Second Brain Bundle** (MOC + ghi chú từng chương `[[Wikilinks]]` + Flashcards FSRS + Obsidian JSON Canvas 1.0 + đăng ký SQLite).

```bash
# Kiểm tra động cơ hiện có (Tesseract, OCRmyPDF, RapidOCR, Docling, faster-whisper, FFmpeg)
kas studio engines

# Chạy OCR đa động cơ (tự động căn thẳng Auto-Deskew, 2 cột, bảng/công thức, xác minh Hybrid VLM)
kas studio ocr sach_scan.pdf --lang vie+eng --hybrid-verify

# Nhận dạng chữ viết tay (HTR) & hậu kiểm với Từ điển cá nhân (Personal Lexicon)
kas studio htr ghi_chep_viet_tay.jpg
kas studio review ./outputs/document.json --export-queue queue.json
kas studio lexicon list && kas studio lexicon add "triet hoc" "triết học"

# Gỡ băng âm thanh/video dài (tự cắt đoạn VAD & ghép mốc thời gian) và nạp thẳng vào FTS5/RAG
kas phien-am bai_giang_01.mp3 --lang vi --model small --nap-fts

# Chạy dây chuyền đầu-cuối xuất đồng thời DOCX, PDF (watermark), PPTX, EPUB 3.3, LaTeX & Second Brain
kas studio pipeline tai_lieu.pdf --out-dir ./outputs --formats docx,pdf,pptx,epub,tex,second_brain \
  --watermark "BẢN THẢO" --header "Giáo trình KAS" --latex-template article_vn

# Số hóa hàng loạt (Batch) & Sách cuốn chiếu (Rolling Book) có Checkpoint Pause/Resume
kas studio batch create "GiaoTrinh_TrietHoc" ./scans --formats docx,epub,tex
kas studio batch run <project_id> --resume --workers 2 --merge
kas studio book create "Sach_300_Trang" ./sach_scan.pdf --pages-per-unit 25 --formats docx,pdf,epub
kas studio to-brain ./outputs/document.json --out-dir ./vault/SecondBrain

# Cầu nối kế thừa `kas so-hoa` (100% tương thích ngược)
kas so-hoa plan --input sach_scan.pdf --work-dir ./work --scan-toc
kas so-hoa process-rolling --work-dir ./work
kas so-hoa assemble-master --work-dir ./work
```

---

## 10. Trợ lý AI, Hybrid RAG, Study Studio & Kết nối MCP 2026-07-28

### 10.1. Hybrid RAG Cục bộ & Study Studio

KAS kết hợp **FTS5 BM25** và **Vector KNN** qua **Reciprocal Rank Fusion (`RRF k=60`)**, hỗ trợ chạy hoàn toàn ngoại tuyến (`local_tfidf`, **Ollama**) hoặc kết nối **Gemini / OpenAI-compatible API**:

```bash
# Tạo chỉ mục vector cục bộ (không cần API key)
kas ai rag-index

# Hỏi đáp có trích dẫn nguồn và số trang
kas ai ask "Tóm tắt các lập luận chính về tăng trưởng nội sinh trong kho của tôi"

# Study Studio 1 chạm: Tóm tắt, Ma trận so sánh CSV, Mindmap Mermaid, Flashcards Anki TSV
kas ai study summary --topic "Kinh tế vĩ mô"
kas ai study matrix --topic "Học sâu"
kas ai study mindmap --topic "Triết học"
kas ai study flashcards --topic "Kinh tế vĩ mô" --format tsv
```

### 10.2. Kết nối Antigravity, Claude Desktop & Cursor qua MCP `2026-07-28`

Máy chủ MCP tích hợp cung cấp **50 công cụ** (19 lõi + **11 Digitizer Studio** + 3 AI Naming + 12 Second Brain + 5 File Studio), **5 tài nguyên tĩnh**, **4 mẫu URI `kas://`** và **5 Prompts**:

```bash
# Kết nối tự động 1 lệnh vào Antigravity (tự ghi & sao lưu .bak cho ~/.gemini/config/mcp_config.json)
kas mcp install --client antigravity                 # Chế độ stdio (khuyên dùng, Antigravity tự bật KAS)
kas mcp install --client antigravity-http            # Chế độ Streamable HTTP dùng serverUrl (/mcp)
kas mcp install --client antigravity --vault my-lib  # Gắn cố định 1 kho KAS (KAS_VAULT)

# Kiểm tra trạng thái kết nối, tự kiểm chứng bắt tay MCP & gỡ kết nối an toàn
kas mcp status
kas mcp doctor --transport stdio                     # Hoặc --transport both khi KAS Web/Desktop đang mở
kas mcp uninstall --client antigravity

# Hoặc in JSON thủ công cho từng ứng dụng AI
kas mcp config --client antigravity
kas mcp config --client antigravity-http             # Chuẩn serverUrl cho Antigravity 2.0 / IDE / CLI
kas mcp config --client claude
kas mcp config --client cursor
kas mcp config --client http                         # Streamable HTTP tại POST http://127.0.0.1:8765/mcp
```

> **Mẹo giao diện Desktop / Web**: Mở tab **Trợ lý AI** → thẻ **Kết nối Antigravity & AI Agent (MCP 2026-07-28)** → bấm **Kết nối tự động vào Antigravity** (hỗ trợ cả Antigravity 2.0 `~/.gemini/config/mcp_config.json` lẫn bản cũ `~/.gemini/antigravity/mcp_config.json`), sau đó bấm **Kiểm tra kết nối MCP**.

Ví dụ cấu hình `stdio` dán thẳng vào Antigravity / Claude Desktop / Cursor:

```json
{
  "mcpServers": {
    "karius-academic-system": {
      "command": "python3",
      "args": ["-m", "karius_academic_system", "mcp", "serve"],
      "env": { "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8" }
    }
  }
}
```

Ví dụ cấu hình Streamable HTTP dành riêng cho Antigravity (dùng khóa `serverUrl`):

```json
{
  "mcpServers": {
    "karius-academic-system": {
      "serverUrl": "http://127.0.0.1:8765/mcp"
    }
  }
}
```

### 10.3. Kết nối Free Claude Code (FCC) + Antigravity CLI (`fcc-agy`) + KAS

KAS tích hợp trực tiếp máy chủ proxy cục bộ [**Free Claude Code (FCC)**](https://github.com/Alishahryar1/free-claude-code) (`http://127.0.0.1:8082`) để dùng chung 30+ nhà cung cấp AI miễn phí/fallback (NVIDIA NIM, OpenRouter, Groq, Gemini, DeepSeek, Ollama, ChatGPT/Copilot OAuth...) cho **KAS Chat/RAG, Đặt tên AI V8, Digitizer Studio Vision-LLM** và **Antigravity CLI (`fcc-agy`)**:

```powershell
# 1. Cài đặt & khởi động Free Claude Code trên Windows (mở app Free Claude Code hoặc chạy fcc-server)
& ([scriptblock]::Create((irm "https://raw.githubusercontent.com/Alishahryar1/free-claude-code/main/scripts/install.ps1")))

# 2. Kiểm tra máy chủ FCC, tự khám phá danh sách model & kết nối thẳng vào KAS
kas ai fcc status
kas ai fcc connect --url http://127.0.0.1:8082

# 3. Xuất gói cấu hình hợp nhất Antigravity (`fcc-agy`) + FCC + KAS MCP
kas ai fcc antigravity
kas mcp config --client antigravity-fcc

# 4. Chạy Antigravity CLI thông qua proxy FCC (yêu cầu Antigravity CLI >= 1.5.9)
fcc-agy
```

- **Trong Web/Desktop Workspace**: mở tab **Trợ Lý AI & MCP** → bấm **Kiểm tra FCC & Tải Model** để tải tự động toàn bộ model đang chạy trên `127.0.0.1:8082` → bấm **Kết nối nhanh FCC → KAS** → sao chép cấu hình **Antigravity + Free Claude Code (FCC + KAS MCP)**.
- **Trong KAS Digitizer Studio (Vision-LLM)**: thiết lập biến môi trường `KAS_AI_PROVIDER=free_claude_code` (hoặc `KAS_FCC_URL=http://127.0.0.1:8082`) để gửi tác vụ OCR/HTR/Phân tích ảnh qua FCC.

---

## 11. Android APK v2, Ghép đôi Wi-Fi LAN & Đồng bộ 2 Chiều

### 11.1. Tính năng nổi bật trên Android APK v2

- **Storage Access Framework (SAF)**: Chọn thư mục kho trực tiếp trên bộ nhớ trong / thẻ SD mà không cần quyền root.
- **Share-to-KAS**: Chia sẻ PDF, ảnh, liên kết hoặc ghi chú từ bất kỳ ứng dụng Android nào thẳng vào kho KAS.
- **Quét mã QR & ISBN**: Quét mã QR trên màn hình PC để ghép đôi Wi-Fi LAN tức thì; quét mã vạch ISBN bìa sách để tự điền siêu dữ liệu trích dẫn.
- **Offline Pinning & JobScheduler**: Ghim tệp quan trọng luôn sẵn sàng ngoại tuyến và tự đồng bộ ngầm theo chu kỳ.

### 11.2. Ghép đôi PC ↔ Android qua Wi-Fi LAN

1. Trên **PC**, mở Web/Desktop Workspace → tab **Đồng bộ** → nhấn **Tạo mã ghép đôi LAN** (hiển thị **Mã QR** và **PIN 6 số** có thời hạn). Hoặc chạy `kas android serve --port 8765`.
2. Trên **Android**, mở KAS → **Đồng bộ LAN** → quét mã QR (hoặc nhập mã PIN 6 số).
3. Chạy đồng bộ 2 chiều **3-Way SHA-256 Bisync** (tự động hợp nhất tệp mới, ghi chú, highlight, đồ thị Second Brain và xử lý xung đột an toàn):

```bash
kas sync status
kas sync lan http://192.168.1.10:8765 --token <TOKEN> --thuc-thi
kas sync conflicts
```

---

## 12. Terminal tích hợp, Bảo mật, Sao lưu & Khắc phục sự cố

### 12.1. Terminal & Virtual Vault Shell (`kas shell`)

Chạy `kas shell` (bí danh `kas sh`) hoặc mở ngăn **Terminal** ngay trong Desktop/Web Workspace để điều hướng kho, thực thi lệnh `kas` với hiển thị màu ANSI, hỗ trợ đa phiên tab và tự động bật lớp bảo vệ sandbox trên Android.

### 12.2. Bảo mật tài khoản & Khóa ứng dụng

```bash
# Thiết lập tài khoản cục bộ (băm mật khẩu PBKDF2-HMAC-SHA256 200.000 vòng) và bật App Lock
kas account register admin --require-login
kas account status
```

### 12.3. Khắc phục sự cố nhanh (FAQ)

| Vấn đề | Nguyên nhân & Cách xử lý |
| :--- | :--- |
| **Windows 11 Smart App Control chặn `.exe`** | Dùng gói **`kas-windows-sac-safe.zip`** hoặc lệnh 1 dòng `install_windows_sac_safe.ps1` (chạy `--stdlib`, 100% vượt SAC). |
| **Lỗi font hoặc tiếng Việt bị vỡ khi chạy PowerShell** | Luôn dùng kịch bản `.ps1`/`.cmd` chính thức của KAS và đặt `PYTHONUTF8=1`. |
| **Cập nhật Android APK báo xung đột chữ ký** | Chỉ tải `kas-android.apk` từ GitHub Releases chính thức (chữ ký SHA-1 `FF:D4:BA…61:BC` cố định). Nếu trước đó cài bản tự biên dịch debug, cần gỡ bản debug trước. |
| **Tìm kiếm nội dung chưa thấy tệp PDF scan** | PDF dạng ảnh cần chạy `kas ocr <file.pdf>` hoặc `kas doc-tep trich-xuat --ocr` để tạo lớp chữ và nạp vào FTS5. |
| **Thu thập nhật ký để báo lỗi** | Chạy `kas logs --level ERROR --limit 50` hoặc xuất gói chẩn đoán `kas logs export --out kas_diag.json --format json`. |
