# KẾ HOẠCH NÂNG CẤP TOÀN DIỆN HỆ THỐNG — KARIUS ACADEMIC SYSTEM (KAS `v1.9.1` → `v2.4.0`)

> **Ngày lập:** 29-11-2026 · **Phạm vi nền tảng:** Windows · Linux · Android (an toàn Smart App Control, 100% Local-First, bảo toàn dữ liệu gốc) · **Kho mã nguồn:** [`kariusnocr/storage-management-suite`](https://github.com/kariusnocr/storage-management-suite)

---

## Tóm tắt Điều hành & Định vị Chiến lược

**Karius Academic System (KAS)** hiện đã xây dựng được nền móng khác biệt: quản lý đa kho (**Local FS + Google Drive**), chuẩn hóa tên học thuật tiếng Việt **Chuẩn V6 / Danh Mục V7**, bộ số hóa tài liệu học thuật đa định dạng (`kas so-hoa`), OCR `vie+eng`, **Undo Journal**, giao diện Desktop & Mobile Material 3, **Android APK độc lập ký số cố định SHA-1**, tự cập nhật **SHA-256**, nhật kí chẩn đoán và **MCP Server**.

Qua nghiên cứu đối chiếu **12 phần mềm & chuẩn công nghệ đầu ngành (2025–2026)** kết hợp **kiểm toán chuyên sâu toàn bộ mã nguồn KAS**, kế hoạch này định hướng nâng cấp KAS từ một công cụ quản trị tệp & chuẩn hóa tên thành một **Hệ điều hành Tri thức Học thuật cục bộ toàn diện (Unified Local-First Academic Knowledge OS)** theo 5 giai đoạn (`v1.9.1` → `v2.4.0`):

1. **Khép kín dữ liệu toàn văn**: Kết nối trực tiếp văn bản đã trích xuất/OCR (`file_reader.py`, `digitizer/`) vào bảng **SQLite FTS5 + `sqlite-vec`** thay vì chỉ tìm theo tên tệp.
2. **Hoàn thiện vòng đời học thuật**: Tích hợp trình đọc & ghi chú PDF/EPUB (`PDF.js` / `Foliate-js`), quản lý trích dẫn học thuật (`DOI`/`ISBN`/`arXiv` → `BibTeX`/`CSL`), thẻ đa chiều, *Smart Views* (kiểu Obsidian Bases) và *Smart Automation Rules*.
3. **Nâng tầm AI & MCP**: Triển khai **Hybrid RAG 1 tệp SQLite (`FTS5 BM25 + sqlite-vec + RRF`)** có trích dẫn trang, Streaming Chat, Study Studio cục bộ và nâng cấp MCP Server lên chuẩn **`2026-07-28`**.
4. **Liên thiết bị thực thụ (PC ↔ Android ↔ Cloud)**: Bảo mật ghép nối Wi-Fi LAN bằng **PIN 6 số + mã QR**, nâng cấp Android v2 (SAF, Share-to-KAS, WorkManager), đồng bộ 2 chiều (*Bisync*) Local ↔ Drive ↔ Android LAN và mở rộng backend WebDAV/Nextcloud, S3/R2, rclone.

---

## Phần I — Nghiên cứu Đối chiếu Phần mềm & Công nghệ Liên quan (2025–2026)

### 1. Ma trận So sánh 12 Hệ thống Đầu ngành

| Nhóm | Phần mềm / Chuẩn tiêu biểu | Năng lực nổi bật nhất (2025–2026) | Điểm hạn chế so với KAS | Giá trị cốt lõi KAS tiếp thu |
| :--- | :--- | :--- | :--- | :--- |
| **Học thuật & Trích dẫn** | **Zotero 7 / 8** *(Desktop + Android ổn định 2025)* | Trình đọc **PDF + EPUB + Web Snapshot** tích hợp highlight/ghi chú đồng bộ; nhập nhanh **DOI/ISBN/arXiv** (*Magic Wand*); quét mã vạch sách trên Android; trích dẫn Word/Docs/BibTeX/CSL; hệ plugin mở. | Không quản lý cây thư mục tổng quát/đa phương tiện lớn; lưu trữ cloud tính phí ($20–$120/năm); không có chuẩn hóa tên tiếng Việt & kiểm toán kho. | **Reader PDF/EPUB có highlight**, tra cứu **DOI/ISBN/arXiv**, xuất **BibTeX/CSL**, **Share URL/PDF vào Android**. |
| **Học thuật & Thư viện** | **JabRef** & **Calibre 9.x** | **JabRef**: Sinh Citation Key linh hoạt, sửa siêu dữ liệu hàng loạt (*Bulk Field Editor*), tra cứu CrossRef/OpenAlex/arXiv/PubMed, GSoC 2026 OCR PDF. **Calibre 9**: Chỉ mục toàn văn sách điện tử, Thư viện ảo (*Virtual Libraries*), OPDS 2.0, CLI `calibredb`. | JabRef chỉ chạy Desktop và không có trình đọc PDF; Calibre sao chép toàn bộ sách vào cấu trúc thư mục riêng (khó giữ nguyên cấu trúc người dùng). | **Metadata Fetcher học thuật** (CrossRef/OpenAlex/OpenLibrary), **Bulk Metadata Editor**, **Virtual Libraries / Saved Views**. |
| **PKM Local-First** | **Obsidian (2026)** & **TagSpaces** | **Obsidian Bases (2026)**: Biến Properties thành bảng dữ liệu, thẻ, Kanban ngoại tuyến 100% ngay trên tệp cục bộ; `[[wikilinks]]`, Backlinks, Canvas, 4.350+ plugins, Ollama air-gapped. **TagSpaces**: Gắn thẻ sidecar, AI Ollama tự gắn thẻ & tóm tắt hàng loạt. | Obsidian chỉ mạnh với Markdown (yếu về quản lý kho đa phương tiện, OCR PDF, Google Drive); Obsidian Sync trả phí. | **Markdown Notes + Backlinks** tương thích Vault Obsidian, **Views kiểu Bases** (Table/Card/Board), **Tags đa chiều**. |
| **DMS & OCR Thông minh** | **Paperless-ngx v3.x (2026)** | Thư mục tiếp nhận (*Consumption Inbox*), **OCRmyPDF → PDF/A searchable**, **Native AI v3.0–3.3** (gợi ý tiêu đề/thẻ/loại tài liệu qua Ollama + Workflow tự áp dụng + chỉ mục vector tìm tài liệu tương tự). | Nặng hạ tầng (Docker + PostgreSQL/Redis + Celery), không phải ứng dụng Desktop/Android gọn nhẹ, không hỗ trợ Google Drive gốc. | **Inbox tự động + OCRmyPDF tạo PDF/A searchable + Smart Workflows** (Trigger → Condition → Action + AI gợi ý). |
| **Kho Lưu trữ Lớn & AI** | **DEVONthink 4** & **Eagle 5.0** | **DEVONthink 4**: Công cụ **"See Also"** tìm tài liệu liên quan ngữ nghĩa, **AI trong Smart Rules**, tự động lưu phiên bản tệp (*File Versioning*), MCP Server. **Eagle 5.0**: Tìm kiếm ảnh/tệp dưới 0,5s, **AI Search, AI Action, Eagle MCP**, Smart Folders, lọc màu sắc & thumbnail tức thì. | **DEVONthink chỉ hỗ trợ macOS/iOS** (bỏ trống hoàn toàn Windows/Linux/Android); Eagle 5 trả phí & không hướng học thuật/Drive. | **Định vị khác biệt**: Đưa trải nghiệm **DEVONthink 4 + Eagle 5** lên **Windows, Linux & Android** với *"Tài liệu liên quan"*, *Smart Rules*, *Thumbnail Grid*. |
| **AI RAG & Học tập** | **Gemini Notebook (NotebookLM 2026)**, **AnythingLLM**, **Open WebUI** | Hỏi đáp nhiều tài liệu kèm **trích dẫn bấm nhảy đúng nguồn/trang**; **Studio Panel** tạo *Báo cáo tổng hợp, Mind Map, Flashcards, Quiz, Bảng so sánh dữ liệu*; chạy ngoại tuyến qua Ollama/LM Studio. | Phụ thuộc cloud (NotebookLM) hoặc cần hạ tầng vector DB riêng; không có quản trị kho tệp, chuẩn hóa tên hay đồng bộ Drive/Android. | **Hybrid RAG 1 tệp SQLite (`FTS5 + sqlite-vec + RRF`)**, câu trả lời **kèm trích dẫn trang**, **Study Studio cục bộ** (Summary/Matrix/Mind Map/Flashcards). |
| **Parsing & OCR 2026** | **Docling**, **MarkItDown**, **OCRmyPDF**, **Faster-Whisper** | **Docling/Marker**: Trích xuất bố cục PDF phức tạp, bảng biểu & công thức thành Markdown sạch; **MarkItDown**: siêu nhanh, nhẹ; **OCRmyPDF**: nhúng lớp văn bản tìm kiếm trực tiếp vào PDF/A; **Faster-Whisper**: phiên âm bài giảng audio/video cục bộ. | Cần chọn kiến trúc *tùy chọn (pluggable)* để không làm phình bộ cài SAC-safe hoặc Android APK. | Tầng **Pluggable Extractor**: giữ lõi gọn nhẹ, tự kích hoạt `OCRmyPDF` / `Docling` / `Faster-Whisper` khi cài thêm qua `kas setup`. |
| **Đồng bộ & Lưu trữ** | **Syncthing**, **rclone bisync**, **Immich** | **Syncthing**: Đồng bộ P2P mã hóa TLS đa nền tảng (Windows/Linux/Android) không qua cloud. **rclone**: 40+ dịch vụ cloud, `bisync` 2 chiều, mã hóa phía máy khách. **Immich**: Hàng đợi thumbnail nền, tải lên tự động từ Android. | Không có lớp tri thức học thuật, kiểm toán đặt tên hay AI/RAG. | **Đồng bộ 2 chiều (Bisync)** Local ↔ Drive ↔ Android LAN (delta SHA-256 + Conflict UI) + **Storage Backend mở rộng** (WebDAV/Nextcloud, S3/R2, rclone). |
| **Giao thức AI Agent** | **MCP Specification `2026-07-28`** | **Stateless Streamable HTTP** (chuẩn hóa header `MCP-Protocol-Version`, bỏ gánh nặng session cũ), **Resource Templates**, **Tool Annotations** (`readOnlyHint`, `destructiveHint`), **Elicitation**, **Progress notifications**. | KAS v1.9 đang dừng ở bản spec `2024-11-05` với 10 công cụ chỉ đọc metadata. | Nâng cấp `ai/mcp_server.py` lên **MCP `2026-07-28`** + mở rộng lên **18+ công cụ & Resource Templates** cho toàn văn, RAG, thẻ, trích dẫn. |

### 2. Nguyên lý Kiến trúc Rút ra
- **Kiến trúc "SQLite là đủ" (*SQLite is Enough*)**: Gom Metadata + FTS5 (BM25) + Vector (`sqlite-vec`) + Tags + Citations + Annotations + Jobs + Sync State vào **một tệp `kas.db` duy nhất cho mỗi kho**. Dễ sao lưu, chạy được trên Windows SAC, Linux lẫn Android mà không cần Docker/PostgreSQL/Redis/ChromaDB daemon.
- **Mở rộng cắm-rút (Pluggable Optional Extras)**: Không ép người dùng di chuyển tệp vào hộp đen như Calibre; mọi động cơ AI/OCR nặng (`sqlite-vec`, `ocrmypdf`, `docling`, `faster-whisper`) đều là tùy chọn có phương án dự phòng thuần Python.

---

## Phần II — Kiểm toán Chuyên sâu Mã nguồn KAS `v1.9.0`

### 1. Các Lỗi Nghiêm trọng & Lỗ hổng Bảo mật (`P0` — Đã xử lý trong `v1.9.1` / PR #25)

| Mức độ | Vị trí mã nguồn | Vấn đề phát hiện khi kiểm toán | Trạng thái |
| :--- | :--- | :--- | :---: |
| **CRITICAL (Bảo mật)** | `src/karius_academic_system/web/app.py`, `core/accounts.py` | `/api/account/register` nằm trong `_PUBLIC_API_PATHS` và `register_account()` không kiểm tra tài khoản đã tồn tại → có thể ghi đè `account.json` và chiếm quyền App Lock trên mạng LAN. | ✅ Đã vá (`v1.9.1`, PR #25) |
| **HIGH (Bảo mật LAN)** | `web/app.py`, `core/accounts.py` | Chế độ LAN (`0.0.0.0`) không yêu cầu ghép nối PIN/QR khi App Lock tắt; phiên chỉ lưu RAM (mất khi restart); chưa có rate-limit & CSRF Origin check. | ✅ Đã vá (`v1.9.1`, PR #25) |
| **HIGH (Bug Runtime)** | `web/android_bridge.py` | `bootstrap_android_vault()` gọi nhầm `indexer.scan_local_vault()` và `sc.save_index(idx, snapshot=False)` làm lỗi bước tạo chỉ mục ban đầu trên Android. | ✅ Đã vá (`v1.9.1`, PR #25) |
| **HIGH (Bug Runtime)** | `ai/bridge.py` | Trợ lý AI ngoại tuyến đọc sai tên khóa `actions_count`/`status`/`total_items`/`folders`/`is_folder` → `KeyError` ở nhánh Undo và nhánh thống kê luôn báo trống. | ✅ Đã vá (`v1.9.1`, PR #25) |
| **MEDIUM (Concurrency & Logic)** | `web/app.py`, `cli/console.py`, `ops/watcher.py` | `contextlib.redirect_stdout/stderr` trong luồng nền gây trộn đầu ra toàn tiến trình; `watcher.py` bỏ qua cờ `--nhanh`/`branch`. | ✅ Đã vá (`v1.9.1`, PR #25) |

### 2. Sáu Điểm nghẽn Kiến trúc Cần Giải quyết ở `v2.x`

1. **Đứt gãy Tầng Lưu trữ & Định danh (`sqlite_store.py`, `local_fs.py`, `legacy_compat.py`)**:
   - `local_fs.py` sinh `item_id = loc:<rel_path>` → đổi tên/di chuyển tệp cục bộ làm mất định danh liên kết tới `content_cache`, thẻ, ghi chú, trích dẫn.
   - Ba bảng `folder_metadata`, `shortcuts`, `catalog_state` là schema chưa sử dụng; `save_index()` ghi trùng JSON nguyên khối và `DELETE` + `INSERT` toàn bộ SQLite mỗi lần lưu; chưa có `PRAGMA user_version`.
2. **Biến Toàn cục Xung đột Đa kho (`core/config.py`)**:
   - `ACTIVE_VAULT`, `ROOT_NAME`, `ROOT_ID`, `VAULT_SLUG` là biến toàn cục cấp module → cản trở tìm kiếm xuyên kho (*Cross-Vault Search*) và truy cập đa thiết bị song song.
3. **Nguyên khối & Trùng lặp Backend (`web/app.py` — ~2.500 dòng)**:
   - ~1.120 dòng trùng lặp tuyến giữa `create_stdlib_server()` và `create_app()` (FastAPI); chưa có `multipart/form-data` upload hay SSE; 4 hàng đợi tác vụ nền và 5 log hoàn tác JSON rời rạc.
4. **Frontend Nguyên khối & Chỉ đọc (`app.js` ~3.500 dòng, `styles.css` ~1.925 dòng, `index.html` ~1.290 dòng)**:
   - Explorer chỉ đọc (chưa tạo thư mục, đổi tên, di chuyển, xóa, kéo-thả tải lên, chọn hàng loạt); chưa xem trực tiếp PDF/ảnh/audio từ Google Drive; chưa có thumbnail; chưa có *Virtual Scrolling* cho thư mục lớn.
5. **Hệ thống AI, OCR & Phân loại Chưa Khai thác Hết Nội lực**:
   - `core/ocr.py` chỉ trích xuất văn bản thô (chưa tạo PDF/A searchable); `ops/ingestor.py` dùng `TOPIC_ROUTES` cứng theo tên tệp; `ai/bridge.py` chưa có streaming, RAG/embeddings hay lưu hội thoại; `ai/mcp_server.py` dừng ở spec `2024-11-05`.
6. **Android APK & Kiểm thử Tự động**:
   - `app/build.gradle` chỉ đóng gói `certifi`; chưa có SAF picker, Share-to-KAS intent, WorkManager hay đồng bộ tệp LAN.
   - Chưa có Playwright E2E, Route-Parity Test tự động, `mypy` & Windows/Android Gradle build check trong PR CI.

---

## Phần III — Kiến trúc Mục tiêu KAS `v2.x`

### 1. Sơ đồ Kiến trúc Tổng thể

```mermaid
flowchart TD
    subgraph Clients["Giao diện & Thiết bị (Windows · Linux · Android)"]
        WUI["Desktop & Mobile Web Shell (ES Modules + Virtual Scroll)"]
        READER["Academic Reader Studio (PDF.js · Foliate-js · Markdown Notes)"]
        AND["Native Android APK v2 (SAF · Share Intent · QR LAN Sync · WorkManager)"]
        CLI["Unified CLI & Console (kas)"]
        MCPEXT["External AI Clients (Claude · Cursor · Antigravity)"]
    end

    subgraph Server["Unified Web & Agent Core (1 Route Registry -> FastAPI + stdlib-http)"]
        AUTH["Auth & Security (App Lock · SQLite Sessions · LAN QR/PIN Pairing)"]
        ROUTER["Modular Routes + SSE Event Stream + Multipart Upload"]
        JOBS["Unified Background Job Queue & Scheduler"]
        MCP["MCP Server 2026-07-28 (Streamable HTTP + stdio + 18 Tools + Templates)"]
        RAG["Hybrid RAG & Study Studio (FTS5 BM25 + sqlite-vec + RRF + Citations)"]
    end

    subgraph Engine["VaultContext & Domain Services (Zero Process Globals)"]
        CTX["VaultContext Manager (Multi-Vault Concurrent + Cross-Vault Search)"]
        RULES["Smart Automation Rules Engine (Watch/Intake -> OCR -> DOI -> Route)"]
        MEDIA["Pluggable Media & Academic Pipeline (OCRmyPDF · Docling · CrossRef/OpenAlex · Whisper)"]
        SYNC["Bidirectional Sync Engine (Drive Changes API · LAN Delta Sync · Conflict UI)"]
    end

    subgraph Data["Single-File Per-Vault Data Core (kas.db — SQLite WAL)"]
        DB[("kas.db: documents · doc_chunks · chunks_fts · chunks_vec · tags · citations · annotations · undo · jobs · sync_state")]
        BACK["Pluggable Storage Backends (LocalFS · Google Drive API/CLI · WebDAV/Nextcloud · S3/R2 · rclone)"]
    end

    WUI & READER & AND --> AUTH --> ROUTER
    CLI --> CTX
    MCPEXT --> MCP --> CTX
    ROUTER --> CTX & JOBS & RAG
    JOBS --> RULES & MEDIA & SYNC
    CTX & RAG & RULES & SYNC --> DB
    CTX & SYNC --> BACK
```

### 2. Lược đồ Cơ sở Dữ liệu SQLite Thế hệ 2 (`kas.db` — Schema v2)

```mermaid
erDiagram
    DOCUMENTS ||--o{ DOC_CHUNKS : "splits into"
    DOCUMENTS ||--o{ DOCUMENT_TAGS : "tagged with"
    TAGS ||--o{ DOCUMENT_TAGS : "applies to"
    DOCUMENTS ||--o| CITATIONS : "has scholarly metadata"
    DOCUMENTS ||--o{ ANNOTATIONS : "has highlights and notes"
    DOCUMENTS ||--o{ SYNC_STATE : "tracks sync"
    UNDO_BATCHES ||--o{ UNDO_ACTIONS : "contains"

    DOCUMENTS {
        text doc_uid PK
        text backend_id UK
        text parent_path
        text name
        text name_ascii
        text mime_type
        int size
        text sha256
        text simhash64
        text modified_time
        text content_status
        text thumb_path
        int is_starred
        text extra_json
    }

    DOC_CHUNKS {
        int chunk_id PK
        text doc_uid FK
        int chunk_index
        int page_no
        text heading
        text text_content
        text text_ascii
        text embed_model
        blob vector_f32
    }

    TAGS {
        int tag_id PK
        text name UK
        text color
        text parent_tag
    }

    CITATIONS {
        text doc_uid PK
        text cite_key UK
        text doi
        text isbn
        text arxiv_id
        text title
        text authors_json
        int year
        text venue
        text bibtex_raw
    }

    ANNOTATIONS {
        text ann_id PK
        text doc_uid FK
        text locator
        text quote_text
        text note_md
        text color
        text updated_at
    }

    SYNC_STATE {
        text doc_uid PK
        text remote_id
        text local_hash
        text remote_hash
        text base_hash
        text status
        text updated_at
    }
```

---

## Phần IV — Lộ trình Nâng cấp Toàn diện 5 Giai đoạn (`v1.9.1` → `v2.4.0`)

### Giai đoạn 0 (`v1.9.1`) — ✅ Đã hoàn tất (PR #25): Vá Lỗi Khẩn cấp, Bảo mật LAN & Ổn định (`P0`)
- Chặn ghi đè tài khoản App Lock (`403 account_already_exists`); phiên đăng nhập lưu bền vững trong SQLite `sessions.db` (băm SHA-256); giới hạn tốc độ 5 lần/5 phút (`HTTP 429` + `Retry-After`).
- Ghép nối thiết bị Wi-Fi LAN bắt buộc bằng **mã PIN 6 số + mã QR SVG thuần Python (`core/qrcode_svg.py`)**, hỗ trợ thu hồi từng thiết bị/toàn bộ, chống CSRF xuyên nguồn và thêm Security Headers.
- Vá lỗi đa luồng `capture_thread_output` (`core/stream_capture.py`), lỗi khởi tạo kho Android (`android_bridge.py`), lỗi Trợ lý AI ngoại tuyến (`ai/bridge.py`), lỗi lọc `--nhanh` trong `ops/watcher.py` và đồng bộ FastAPI ↔ `stdlib-http` (106/106 kiểm thử đạt).

---

### Giai đoạn 1 (`v2.0.0`): Tái cấu trúc Kiến trúc Lõi, Tìm kiếm Toàn văn & Tốc độ (`P0/P1` · ~2–3 tuần)
1. **Lõi Dữ liệu SQLite v2 & Toàn văn Nội dung**:
   - Migration tự động theo `PRAGMA user_version` (nâng cấp mượt `kas.db` v1.x).
   - Khóa chính `doc_uid` (UUIDv7 bền vững, đối chiếu lại khi đổi tên/di chuyển cục bộ) + `sha256`, `simhash64`, `created_time`, `md5_remote`.
   - Kết nối trực tiếp `file_reader` / `content_analyzer` / `digitizer` vào bảng `doc_chunks` + `chunks_fts` (FTS5 `unicode61` có dấu & không dấu) → tìm kiếm trong nội dung PDF/EPUB/DOCX/OCR `<30 ms`.
   - Hợp nhất 5 log hoàn tác JSON cũ vào SQLite `undo_batches`/`undo_actions`; chấm dứt ghi trùng `storage_index.json` ở mọi thao tác nhỏ.
2. **`VaultContext` & Tìm kiếm Liên kho (Cross-Vault)**:
   - Đóng gói trạng thái kho vào `VaultContext(slug)` thay biến toàn cục trong `core/config.py` (giữ facade tương thích ngược cho CLI).
   - Hỗ trợ tìm kiếm hợp nhất xuyên nhiều kho Local + Google Drive.
3. **Thống nhất Web Server & Hàng đợi Tác vụ Thời gian thực**:
   - Tách `web/app.py` thành `web/router.py` + `web/routes/*.py` ánh xạ đồng thời cho cả FastAPI và `stdlib-http` (xóa ~1.120 dòng trùng lặp).
   - Bổ sung `multipart/form-data` streaming upload và **Server-Sent Events (`GET /api/events`)**; hợp nhất 4 hàng đợi tác vụ thành `core/job_queue.py` (lưu SQLite, hủy tác vụ, lịch sử).
4. **Module hóa Frontend & Virtual Scrolling**:
   - Tách `app.js` thành ES Modules gốc (`web/static/js/*.js`) không cần bundler; bổ sung **Virtual List / Grid** cho Explorer & Search (mượt 60 FPS với 100.000 mục, xử lý truy vấn N+1 trong `explorer.py`).
5. **Giám sát Thời gian thực & Quét Tăng cường Chuẩn**:
   - LocalFS dùng `watchdog` (debounce 500 ms, tự fallback polling).
   - Google Drive API bổ sung `changes.getStartPageToken` / `changes.list` → quét tăng cường chỉ tốn 1–2 giây.

---

### Giai đoạn 2 (`v2.1.0`): Hybrid RAG Cục Bộ, OCR PDF/A & MCP `2026-07-28` (`P1` · ~2–3 tuần)
1. **Động cơ Hybrid RAG Trong 1 Tệp SQLite (`ai/rag.py`)**:
   - Chunking giữ ngữ cảnh tiêu đề + số trang PDF / EPUB CFI; tìm kiếm lai **FTS5 (BM25) + `sqlite-vec` (Vector KNN)** hợp nhất bằng **Reciprocal Rank Fusion (`k = 60`)** (fallback BM25 + TF-IDF thuần Python).
   - Hỗ trợ Embedding cắm-rút: Ollama cục bộ (`bge-m3`, `nomic-embed-text`), OpenAI/Gemini, hoặc ONNX/Model2Vec ngoại tuyến.
   - Tính năng **"Tài liệu liên quan" (*See Also* kiểu DEVONthink 4)** ngay trong Explorer.
2. **Chatbot AI v2 & Study Studio (kiểu NotebookLM cục bộ)**:
   - Streaming từng token qua SSE, lưu lịch sử hội thoại trong SQLite, chọn phạm vi nguồn (toàn kho / thư mục / tệp đang chọn), gắn **trích dẫn bấm nhảy thẳng tới trang nguồn**.
   - **Study Studio**: Tạo 1 chạm *Tóm tắt có trích dẫn*, *Bảng ma trận so sánh (CSV/XLSX)*, *Mind Map (Mermaid)*, *Flashcards / Quiz* (xuất Anki `.tsv`).
3. **MCP Server chuẩn `2026-07-28` (`ai/mcp_server.py`)**:
   - Thương lượng `2026-07-28` & `2025-11-25` (tương thích ngược `2024-11-05`), Stateless Streamable HTTP, Tool Annotations (`readOnlyHint`, `destructiveHint`), **Resource Templates** (`kas://vault/{slug}/file/{doc_uid}`, `.../content/...`, `.../annotations/...`) và mở rộng lên **18+ công cụ**.
4. **Động cơ OCR & Parsing Thế hệ Mới**:
   - Tùy chọn `ocrmypdf` tạo **PDF/A tìm kiếm được** (chỉnh nghiêng, lọc nhiễu, toàn bộ số trang, giữ bản gốc an toàn).
   - Tùy chọn **Docling / MarkItDown** trích xuất bảng biểu/công thức sang Markdown sạch và **`faster-whisper`** phiên âm bài giảng audio/video tiếng Việt/Anh vào FTS5.

---

### Giai đoạn 3 (`v2.2.0`): Không gian Học thuật — Reader, Ghi chú, Trích dẫn, Thẻ & Smart Rules (`P1/P2` · ~2–3 tuần)
1. **Explorer v2 (Đọc–Ghi Toàn diện & Trực quan)**:
   - Tạo thư mục, đổi tên, di chuyển, sao chép, cách ly, **tải tệp kéo-thả (Drag & Drop)**, chọn nhiều mục & thao tác hàng loạt (mọi hành động ghi vào Undo Journal).
   - Sinh **Thumbnail nền** cho ảnh/bìa PDF/EPUB/video; xem trực tiếp PDF/ảnh/audio Google Drive qua bộ đệm LRU cục bộ; **Faceted Search** (lọc theo loại, thẻ, nhánh, dung lượng, ngày sửa, trạng thái OCR/trích dẫn).
2. **Trình Đọc & Ghi Chú Tích hợp (`Reader Studio`)**:
   - Nhúng ngoại tuyến **PDF.js** và **Foliate-js** (PDF, EPUB, MOBI, AZW3, CBZ) với highlight đa màu, ghi chú lề, lưu vị trí đọc dở.
   - Ghi chú Markdown + `[[Wikilinks]]` + Backlinks tương thích trực tiếp với **Obsidian Vault**; xuất tổng hợp highlight + liên kết ngược từng trang.
3. **Quản lý Thư mục & Trích dẫn (`ops/citations.py`)**:
   - Tự quét `DOI`/`ISBN`/`arXiv` từ PDF/EPUB → tra cứu miễn phí qua **CrossRef**, **OpenAlex**, **OpenLibrary**, **arXiv**; liên kết biến `{author}`, `{year}`, `{title}`, `{venue}`, `{citekey}` vào quy tắc đặt tên; xuất **BibTeX, RIS, CSL-JSON, APA 7 / IEEE / Chicago**.
4. **Thẻ Đa chiều, Smart Views (Bases) & Smart Automation Rules**:
   - Tags phân cấp, Yêu thích, Bộ sưu tập ảo, chế độ xem Table / Gallery / Kanban trạng thái đọc.
   - **Smart Rules Engine (`ops/smart_rules.py`)** thay `TOPIC_ROUTES` cứng: `Inbox → OCRmyPDF → Tra DOI/ISBN → Chuẩn hóa V6 → AI gợi ý thẻ & thư mục đích → Duyệt/Di chuyển`.

---

### Giai đoạn 4 (`v2.3.0`): Android APK v2, Đồng bộ Đa thiết bị 2 Chiều & Đa Kho Đám mây (`P2` · ~3–4 tuần)
1. **Android APK v2 (`packaging/android/`)**:
   - **SAF (`ACTION_OPEN_DOCUMENT_TREE`)** chọn thư mục an toàn trên Android 11–16 + chọn nhiều tệp (`EXTRA_ALLOW_MULTIPLE`).
   - **Share-to-KAS (`ACTION_SEND` / `ACTION_SEND_MULTIPLE`)** nhận PDF/ảnh/URL trực tiếp từ mọi ứng dụng Android vào Inbox KAS.
   - Quét **mã QR ghép nối PC** & **mã vạch ISBN sách giấy** bằng camera; tách APK theo ABI (`arm64-v8a`) giảm ~40% dung lượng và bật R8 an toàn.
2. **Đồng bộ 2 Chiều Thực thụ (`ops/sync_engine.py`)**:
   - **PC ↔ Android LAN Delta Sync** (theo `doc_uid` + `sha256` qua `WorkManager` nền, đồng bộ cả tệp ghim và ghi chú/highlight/thẻ/trích dẫn).
   - **Local ↔ Google Drive Bidirectional Sync (`bisync`)** dùng Changes API + 3-way hash merge + giao diện Giải quyết Xung đột + **Offline Pinning**.
3. **Mở rộng Storage Backends**:
   - **WebDAV / Nextcloud / OwnCloud**, **S3 / Cloudflare R2 / MinIO**, và **Adapter `rclone` tùy chọn** (mở khóa OneDrive, Dropbox, MEGA, SFTP).

---

### Giai đoạn 5 (`v2.4.0`): Hệ sinh thái Plugin, Kiểm thử Toàn diện & CI/CD Chuẩn Sản phẩm (`P2/P3` · ~2 tuần)
- **Plugin API (`core/plugins.py`)** theo chuẩn `importlib.metadata.entry_points(group="kas.plugins")`.
- **Kiểm thử & CI Đa nền tảng**: Thêm **Playwright E2E**, **FastAPI ↔ stdlib Route-Parity Test**, bật `mypy src` & `node --check` trong CI, mở rộng PR CI trên **Windows + Ubuntu** + kiểm tra biên dịch **Android Gradle `assembleDebug`**, xuất bản Docker image tự động (`ghcr.io`) và script đồng bộ phiên bản duy nhất (Single Source of Truth).

---

## Phần V — Chỉ số Mục tiêu (KPIs) & Nguyên tắc Bất biến

### 1. Chỉ số Mục tiêu (`KAS v2.x`)
- **Bảo mật**: 0 lỗ hổng chiếm quyền LAN; mọi phiên LAN đều có xác thực thiết bị; 0 rò rỉ khóa trong `kas logs`.
- **Hiệu năng**: Tìm kiếm toàn văn & Hybrid RAG `<50 ms` trên 50.000 đoạn văn bản; cuộn Explorer 60 FPS với 100.000 mục; quét tăng cường Drive `<3 giây` qua Changes API.
- **Tri thức & Học thuật**: ≥90% tài liệu PDF/EPUB/DOCX tìm được nội dung toàn văn; 100% highlight/ghi chú xuất được Markdown chuẩn tương thích Obsidian; tra cứu DOI/ISBN/BibTeX `<2 giây`.
- **Chất lượng kỹ thuật**: Mỗi tệp nguồn `<800 dòng`; 0 sai lệch tuyến FastAPI ↔ `stdlib-http`; mở rộng bộ kiểm thử lên **250+ kiểm thử** (Unit + Security + Parity + Playwright E2E).

### 2. Nguyên tắc Bất biến (Non-Negotiable Guardrails)
1. **Nền tảng**: Tập trung tối ưu sâu cho **Windows, Linux và Android**.
2. **Windows 11 Smart App Control (SAC-safe)**: Mọi nâng cấp đều giữ chế độ `--stdlib` thuần Python; toàn bộ `.ps1`/`.cmd` trong `packaging/windows/` luôn **7-bit ASCII + CRLF**.
3. **100% Local-First & An toàn Dữ liệu**: Không khóa dữ liệu trong định dạng độc quyền; mọi thao tác ghi/xóa đều có dry-run / vùng cách ly / Undo Journal.
4. **Ký số Android cố định**: Giữ nguyên chứng chỉ phát hành SHA-1 cố định (`FF:D4:BA:CE:3C:48:C1:53:AF:BC:44:B3:AD:FE:6D:5C:31:8B:61:BC`) để nâng cấp tại chỗ và duy trì Google OAuth.
5. **Không mã hóa cứng dữ liệu cá nhân**: `kas_config.json` luôn tổng quát cho mọi kho dữ liệu.
