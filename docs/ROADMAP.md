# Định Hướng Phát Triển Chiến Lược & Kỹ Thuật Chi Tiết: Karius Academic System (`KAS v1.1 -> v2.0`)

> **Phạm vi & Chu kỳ:** Bản định hướng tổng thể và đặc tả kỹ thuật trung–dài hạn (12–18 tháng, giai đoạn `v1.1.0 -> v2.0.0`) của kho lưu trữ chính thức `kariusnocr/karius-academic-system`, khởi phát từ nền tảng **`KAS v1.0.0` Genesis**.  
> **Tài liệu nền tảng liên quan:** [`KAS_ARCHITECTURE.md`](architecture/KAS_ARCHITECTURE.md) · [`ADR-001`..`ADR-006`](adr/README.md) · [`AGENTS.md`](../AGENTS.md) · [`DEVELOPER_GUIDE.md`](DEVELOPER_GUIDE.md) · [`USER_GUIDE.md`](USER_GUIDE.md)

---

## 1. Tầm Nhìn Sản Phẩm, Định Vị Chiến Lược & Nhóm Người Dùng Mục Tiêu

### 1.1. Tầm Nhìn Dài Hạn
Đưa **Karius Academic System (`KAS`)** trở thành **nền tảng tri thức học thuật Local-First, 100% thuần Python, AI-Platform-First chuẩn tham chiếu** cho cả lĩnh vực **Khoa học Tự nhiên / Kỹ thuật (STEM)** lẫn **Khoa học Xã hội & Nhân văn** — nơi toàn bộ vòng đời học thuật (*thiết lập & duyệt kho CSDL -> số hóa & chuẩn hóa -> công thức toán–lý–hóa, gỡ băng bài giảng, dịch thuật đa ngôn ngữ, phương tiện bảng/sơ đồ/biểu đồ -> đồ thị suy luận đa bước -> tích lũy kinh nghiệm dài hạn*) vận hành gọn nhẹ trên một tệp SQLite duy nhất, tuyệt đối thuộc quyền sở hữu của người dùng và kết nối chuẩn hóa với mọi nền tảng AI qua **MCP `2026+`**.

### 1.2. Định Vị So Sánh Trong Hệ Sinh Thái Công Cụ Học Thuật

KAS **không cạnh tranh thay thế trình soạn thảo ghi chú hay trình quản lý trích dẫn trình duyệt**, mà đóng vai trò **động cơ xử lý, số hóa, chỉ mục SQLite, suy luận đồ thị và giao tiếp AI thống nhất** đứng phía sau và kết nối hai chiều với các công cụ học giả đang dùng:

| Tiêu chí | Zotero | Obsidian | Hệ thống RAG đám mây / nặng | **Karius Academic System (`KAS`)** |
| --- | --- | --- | --- | --- |
| **Vai trò lõi** | Quản lý thư mục trích dẫn & đọc PDF | Soạn thảo Markdown & đồ thị ghi chú thủ công | Hỏi-đáp trên cụm Vector DB / Cloud API | **Động cơ 3 Trụ cột Local-First + MCP `2026+` cho mọi AI Agent** |
| **Số hóa, Công thức OMML & Gỡ băng** | Không có | Phụ thuộc plugin ngoài rời rạc | Tách rời, thường phụ thuộc cloud/AGPL | **Tích hợp gốc: Word OMML, HTML5 MathML, `\ce{}`, SI, NFC-Safe, VAD tiếng Việt** |
| **Dịch thuật IR & Phương tiện Học thuật** | Không có | Không có | Dịch văn bản phẳng làm vỡ công thức/bảng | **Dịch bảo toàn IR + Glossary + 3 chế độ song ngữ + APA 7th / SVG+Mermaid / Biểu đồ** |
| **Hạ tầng vận hành** | Ứng dụng Desktop Electron/Firefox | Ứng dụng Desktop Electron | Docker, Neo4j/Qdrant/Milvus, tốn RAM | **100% Pure-Python, 1 tệp SQLite WAL, khởi động `1.39 ms`, 0 daemon bắt buộc** |
| **Quan hệ với KAS** | **Nguồn đồng bộ vào KAS (`v1.1` bridge)** | **Đầu ra/đồng bộ 2 chiều (`.md`, `.base`, `.canvas`)** | KAS thay thế bằng SQLite + `sqlite-vec` + PPR | **Xương sống tri thức thống nhất nối thẳng vào Antigravity / Claude / Codex / Cursor** |

### 1.3. Bản Đồ Hành Trình 4 Nhóm Người Dùng Trọng Tâm

| Nhóm người dùng | Đầu vào điển hình | Chuỗi xử lý KAS mục tiêu (`v1.0 -> v2.0`) | Đầu ra tạo giá trị trực tiếp |
| --- | --- | --- | --- |
| **1. Học giả & Nghiên cứu sinh STEM** | PDF 2 cột nhiều công thức, Word `.docx` chứa OMML, dữ liệu thí nghiệm CSV/XLSX, thư viện Zotero | `zotero_bridge` -> `ooxml`/`Granite-Docling`/`UniMERNet` -> `formulas.py` (OMML/SI/SymPy QA) -> `visuals` (APA 7th, `error_bar`, `forest_plot`) -> `citations` (OpenAlex) + `kg_triples` | Word `.docx` chứa công thức OMML chỉnh sửa được, Literature Review Matrix, đồ thị trích dẫn & suy luận đa bước |
| **2. Nhà nghiên cứu Nhân văn & Đa ngôn ngữ** | Tài liệu scan tiếng Việt/Hán-Nôm/Pháp/Anh/16 hệ chữ, sách cổ nhiều chú thích chân trang | `ocr_pipeline` + `faithful_cleaner` (NFC-Safe, `PersonalLexicon`) -> `translator.py` (`AcademicGlossary` + `translation_memory`) -> `Auto-Linking` + `GraphRAG v2` | Ấn phẩm song ngữ đối chiếu 2 cột (DOCX/HTML5/PDF) không rơi chú thích, tìm kiếm xuyên ngôn ngữ chuẩn xác |
| **3. Giảng viên & Sinh viên** | Tệp ghi âm bài giảng dài tiếng Việt/song ngữ + bộ slide PDF/PPTX môn học | `transcriber.py` (`large-v3-turbo` + Silero VAD + `lecture_mode=True`) -> `align_slides_to_transcript` -> `diagrams.py` (Mindmap/Timeline) -> `second_brain_exporter` | Biên bản bài giảng gắn mốc `[HH:MM:SS]` khớp slide, sơ đồ hệ thống kiến thức, ghi chú liên kết vào kho |
| **4. Kỹ sư & Nhóm làm việc AI-First** | Kho tài liệu lớn đa thiết bị + phiên làm việc dài trên Antigravity, Claude Code, Codex, Cursor | MCP Progressive (`-92.5%` tokens) + Sampling/Elicitation + **MCP Apps Sidecars** + **Experience Store** (`kas://experience/context`) + Merkle Sync | Trợ lý AI tự kế thừa bài học, tránh lặp lỗi cũ, xác minh trực quan không rủi ro RCE, đồng bộ an toàn xuyên máy |

---

## 2. Kiểm Toán Thực Tế Nền Tảng `KAS v1.0.0` Genesis (Số Liệu Đo Trực Tiếp)

Toàn bộ lộ trình được xây dựng trên số đo trực tiếp từ mã nguồn `KAS v1.0.0` (không dựa trên ước lượng cảm tính):

### 2.1. Tổng Quan Chỉ Số Mã Nguồn & Vận Hành (`v1.0.0`)

| Hạng mục đo | Số liệu thực tế `v1.0.0` | Ý nghĩa kỹ thuật cho bước đi kế tiếp |
| --- | --- | --- |
| **Lõi `src/karius_academic_system/`** | `156` tệp · `50,755 LOC` · `0` TODO/FIXME | Kiến trúc đã sạch và phân tầng rõ (`studio`: 15,087L / 44t; `ops`: 12,671L / 33t; `core`: 7,392L / 24t; `ai`: 6,167L / 21t; `store`: 4,651L / 11t; `media`: 2,130L / 7t; `cli`: 1,497L / 9t; `foundation`: 1,144L / 4t). |
| **Kích thước tệp & Độ phức tạp** | Lớn nhất `714 LOC` (`ai/mcp_server.py`), kế tiếp `690L` (`transcriber.py`), `689L` (`media/readers/text.py`); `CC <= 18` 100% | Chỉ còn 3 tệp nằm trong vùng `680–714 LOC` — rất dễ siết trần CI xuống `<= 700 LOC` ngay ở `v1.1–v1.2` và `<= 600 LOC` ở `v2.0`. |
| **Kiểm định tĩnh & Kiến trúc** | `0` lỗi Ruff (`E,F,W,I,B,UP,SIM,PERF,PIE,C901`), `0` lỗi Mypy (`167` tệp), `0` vi phạm AST 7-Layer DAG, khởi động lạnh `1.39 ms` | Mọi tính năng mới từ `v1.1` trở đi phải bảo toàn tuyệt đối các chỉ số 0-lỗi này. |
| **Kiểm thử & Benchmark** | `49` tệp test (`14,556 LOC`), `279/279` tests pass (Linux 3.11–3.13 + Windows 3.12); `KAS-VN-DocBench` `24/24` tổng hợp; `rag_scale_bench` `10k` (`MRR@10 = 1.0`, `p50 = 20.4 ms`) | Điểm yếu rõ nhất: chưa có **kho mẫu benchmark thực tế** (PDF scan/công thức/bài giảng thật) và chưa đo tải `100k` chunks. |
| **Bề mặt MCP `2026-07-28`** | Flat: `53` tools = **`40,770 B`** (~`10k–11.5k` tokens); Progressive: `4` tools = **`3,070 B`** (~`720` tokens, **`-92.5%`**); `7` resources; `6` prompts | Bật Progressive Discovery làm khuyến nghị mặc định ở `v1.1` tiết kiệm ngay `~9,000+` tokens mỗi lượt hội thoại AI. |
| **Lược đồ SQLite (`schema_v1.py`)** | `54` bảng (kể cả bảng nội bộ FTS5) · `59` chỉ mục | Còn `9` bảng di sản từ các phân hệ đã cắt trước Genesis (`flashcards`, `flashcard_reviews`, `canvas_boards`, `sync_conflicts`, `sync_oplog`, `sync_peer_watermarks`, `sync_peers`, `sync_runs`, `sync_states`) đang giữ để nâng cấp `kas.db` cũ -> ngừng tạo mới từ `schema_v2` (`v2.0`), thay lớp sync bằng `merkle_nodes` gọn nhẹ ở `v1.3`. |
| **Plugin chính thức** | `2` plugin (`kas-plugin-cloud-backends` `1,285L`, `kas-plugin-publishers` `1,640L`), Plugin API v2.1 (`8` hooks) | Hệ plugin gọn sạch (`2,925 LOC`), sẵn sàng mở rộng bằng SDK Template & PyPI. |

### 2.2. Kiểm Toán Chi Tiết `251` Tham Chiếu `sc.*` Còn Lại (Mục Tiêu Dọn Sạch Ở `v1.1.0`)

Phân tích AST trực tiếp trên `v1.0.0` cho thấy `251` tham chiếu `sc.<CONSTANT>` chia làm đúng **2 nhóm rạch ròi**:
- **Nhóm 1 — Hằng số bất biến (`162` tham chiếu = `64.5%`):** `FOLDER_MIME` (`81`), `TONG_QUAN_FOLDER` (`31`), `SHORTCUT_MIME` (`14`), `GOOGLE_NATIVE_MIMES` (`7`), `QUARANTINE_FOLDER` (`6`), `NAMING_PRESETS` (`5`), `CATALOG_NAMING_PROFILES` (`4`), `SHEET_MIME` (`4`), `DANH_SACH_FOLDER` (`3`), `SEVERITY_ORDER` (`2`), `ACRONYMS_UPPER` (`2`), `KIEM_TRA_FOLDER` (`1`), `APP_NAME` (`1`), `APP_SHORT` (`1`). -> **Giải pháp:** gom trọn về `src/karius_academic_system/core/constants.py` (L1 bất biến).
- **Nhóm 2 — Biến toàn cục khả biến theo kho (`89` tham chiếu = `35.5%`):** `ROOT_NAME` (`55`), `ROOT_ID` (`20`), `CONFIG` (`10`), `VAULT_SOURCE_KIND` (`2`), `VAULT_ROOT` (`1`), `VAULT_SLUG` (`1`), tập trung tại 9 tệp chính: `ops/inspector.py` (`34`), `ops/ingestor.py` (`32`), `ops/indexer.py` (`30`), `ops/transfer.py` (`24`), `ops/dedup.py` (`23`), `cli/commands/vault_cmds.py` (`20`), `ops/auditor.py` (`20`), `ops/reporter.py` (`17`), `ops/explorer.py` (`14`). -> **Giải pháp:** tiêm `VaultContext` bất biến 100%, đưa số biến toàn cục khả biến về **`0`** ở `v1.1.0`!

---

## 3. Bốn Xu Thế Công Nghệ SOTA 2025–2026 & Nguyên Tắc Tiếp Thu

KAS không chạy theo công nghệ nhất thời mà tiếp thu có chọn lọc 4 xu thế có độ bền kiến trúc cao nhất:

1. **Single-File Local-First GraphRAG (`SQLite + sqlite-vec + HippoRAG 2`):** Hợp nhất FTS5, vector lượng tử hóa `int8`/binary và đồ thị bộ ba thực thể `kg_triples` (PPR đa bước) ngay trong 1 tệp `kas.db`, kết hợp mạng trích dẫn Zotero/OpenAlex để trả lời câu hỏi suy luận xuyên nhiều tài liệu mà không cần bất kỳ máy chủ DB ngoài nào.
2. **Mô Hình Hiểu Tài Liệu & Âm Thanh Giấy Phép Mở (`Granite-Docling V2`, `UniMERNet`, `Whisper large-v3-turbo`):** Chỉ tích hợp qua cơ chế **optional adapter nạp lười (lazy import)** thuộc giấy phép **MIT / Apache-2.0 / BSD** — người dùng máy cấu hình thấp giữ bản cài thuần Python siêu nhẹ, còn máy có GPU/RAM lớn bật ngay độ chính xác số hóa cấp xuất bản.
3. **Giao Thức MCP `2026+` Hai Chiều (`Progressive Discovery`, `Sampling`, `Elicitation`, `MCP Apps`, `OAuth 2.1`):** Biến máy chủ MCP từ kho công cụ thụ động thành đối tác cộng tác 2 chiều: giảm `-92.5%` token ngữ cảnh nền, xác nhận người dùng chuẩn hóa cho thao tác ghi, và mở khóa khung hiển thị trực quan **MCP Apps Read-Only Sidecar** ngay trong IDE/Chat AI mà **tuyệt đối không tái tạo Web SPA hay bề mặt RCE**.
4. **Trí Nhớ Thủ Tục–Tình Tiết Tự Tiến Hóa (`Evo-Memory`) & Đồng Bộ Merkle-DAG:** Nâng Kho Kinh nghiệm Tích lũy từ kho ghi chép bán thủ công thành vòng lặp tự cải tiến có kiểm soát (*Episode -> Đề xuất Playbook có phê duyệt -> Độ tin cậy & Suy giảm -> Kháng nhiễm độc IPI -> Đồng bộ Merkle O(log N)*).

---

## 4. Sơ Đồ Tiến Hóa Kiến Trúc & Ma Trận Tương Thích Ngược

### 4.1. Sơ Đồ Lộ Trình 4 Chặng (`v1.0.0 -> v2.0.0`)

```mermaid
flowchart LR
    V10["v1.0.0 Genesis (Hien tai · 3 Tru cot + 7-Layer DAG + OMML + Translator + Visuals + Experience Store)"]
    V11["v1.1.0 · Thang 1-2 (0 mutable sc.* + PyPI/uvx + Zotero Bridge + Whisper turbo + MCP Sampling/Elicitation + Fuzzing)"]
    V12["v1.2.0 · Thang 3-5 (OMML+ + Granite-Docling/UniMERNet + Translation Memory + Slide-Audio Align + OpenAlex + DocBench Real)"]
    V13["v1.3.0 · Thang 6-10 (HippoRAG 2 kg_triples + Late-Interaction Rerank + Merkle-DAG Sync + Evo-Memory + Obsidian Bases/Canvas)"]
    V20["v2.0.0 · Thang 12-18 (4 Read-Only MCP Apps Sidecars + OAuth 2.1 Team Gateway + Plugin API v2.2 + CC<=12 / <=600L)"]

    V10 --> V11 --> V12 --> V13 --> V20
```

### 4.2. Sơ Đồ Ánh Xạ Năng Lực Mới Vào Kiến Trúc 7 Tầng DAG (`L0..L6` Bất Biến)

Mọi mô-đun mở rộng từ `v1.1` đến `v2.0` đều khớp chặt vào đúng tầng quy định, không tạo vòng lặp phụ thuộc:

```mermaid
flowchart TB
    L6["L6 · Hub & Ecosystem: OAuth 2.1 Opt-In (v2.0) | PyPI OIDC & Plugin SDK Template (v1.1) | SSOT v1.1..v2.0"]
    L5["L5 · Interface: MCP Progressive + Elicitation + Sampling (v1.1) | 4 Read-Only MCP Apps Sidecars (v2.0) | Dynamic kas://experience/context (v1.3)"]
    L4["L4 · Domain Ops & RAG: zotero_bridge (v1.1) | OpenAlex Citation Graph (v1.2) | HippoRAG 2 kg_triples + Late-Interaction Rerank (v1.3) | merkle_sync + Evo-Memory (v1.3)"]
    L3["L3 · Studio Engines: Whisper large-v3-turbo (v1.1) | OMML+ & Granite-Docling/UniMERNet + Translation Memory + Slide-Audio Align + Charts/Diagrams+ (v1.2)"]
    L2["L2 · Persistence & Readers: translation_memory + citation_edges (v1.2) | kg_triples + merkle_nodes + int8 sqlite-vec (v1.3) | Clean schema_v2 (v2.0)"]
    L1["L1 · Core Contracts: core/constants.py + 100% VaultContext DI (v1.1) | Plugin API v2.2 register_mcp_apps (v2.0)"]
    L0["L0 · Foundation: Multilingual 16-Script + Zero-Leak Redaction + Fuzz-Hardened IPI/NFC Guards (v1.1)"]

    L6 --> L5 --> L4 --> L3 --> L2 --> L1 --> L0
    L5 --> L3
    L4 --> L2
    L3 --> L1
```

### 4.3. Ma Trận Tương Thích Ngược & Tiến Hóa Hợp Đồng (Zero-Breaking Guarantee)

| Hợp đồng hệ thống | `v1.0.0` (Hiện tại) | `v1.1.0` | `v1.2.0` | `v1.3.0` | `v2.0.0` |
| --- | --- | --- | --- | --- | --- |
| **SQLite (`kas.db`)** | `schema_v1` (`54` bảng) | Giữ nguyên DDL | Additive: `+translation_memory`, `+citation_edges` | Additive: `+kg_triples`, `+merkle_nodes` (tự sao lưu `.bak`) | `schema_v2` sạch (ngừng tạo 9 bảng legacy mới; tự nâng cấp không mất dữ liệu từ `v1.x`) |
| **Canonical IR (`SSOT`)** | `IR 1.0.0` | `IR 1.0.0` | `IR 1.1.0` (`+equation_label`, `+slide_ref`, `+tm_hit`) | `IR 1.2.0` (`+extracted_triples`) | `IR 2.0.0` (đọc ngược 100% `IR 1.x`) |
| **Plugin API** | `v2.1` (`8` hooks) | `v2.1` (`8` hooks + SDK Template) | `v2.1` (`8` hooks) | `v2.1` (`8` hooks) | `v2.2` (`+register_mcp_apps`, tương thích `v2.1`) |
| **MCP `2026+`** | `53` tools (`40.8 KB` flat / `3.1 KB` prog) | Progressive khuyến nghị (`-92.5%`), `+Sampling`, `+Elicitation` | Giữ `<= 55` tools (thêm actions vào tools hiện có) | `+kas://experience/context?topic=...` | `+4 MCP Apps Sidecars`, `+OAuth 2.1 opt-in` |
| **Chuẩn Mã Nguồn CI** | `LOC <= 850`, `CC <= 18` | `0` mutable `sc.*`, `LOC <= 700` | `LOC <= 700`, `CC <= 15` | `LOC <= 650`, `CC <= 15` | `LOC <= 600`, `CC <= 12`, coverage `>= 85%` |

---

## 5. Định Hướng Kỹ Thuật Chuyên Sâu Theo 6 Trục Chiến Lược

### Trục 1 — Trụ Cột 1: Kho Dữ Liệu SQLite-First, Zotero & Đồng Bộ Merkle-DAG
- **Hoàn tất kiến trúc không trạng thái toàn cục (`v1.1.0`):** Tách `162` hằng số sang `core/constants.py` và loại bỏ toàn bộ `89` tham chiếu khả biến `sc.*` bằng `VaultContext` bất biến -> cho phép chạy nhiều kho đồng thời an toàn đa luồng.
- **Cầu nối Zotero cục bộ chỉ-đọc (`v1.1.0` — `ops/zotero_bridge.py`):** Mở `file:<path>/zotero.sqlite?mode=ro&immutable=1` an toàn tuyệt đối ngay cả khi ứng dụng Zotero đang chạy; đồng bộ 1 chiều thư mục, mục trích dẫn, DOI, thẻ và đường dẫn PDF vào `documents`/`citations`/`collections` của KAS.
- **Tối ưu quy mô `100,000` đoạn (`v1.2.0`):** Bổ sung hỗ trợ vector lượng tử hóa `int8` / binary trong `chunk_vectors_v2` & `sqlite-vec` (giảm `~75%` dung lượng đĩa, giữ `p95 < 25 ms` trên 100k chunks CPU thuần).
- **Đồng bộ Merkle-DAG đa thiết bị (`v1.3.0` — `ops/merkle_sync.py`):** Tính cây băm SHA-256 phân cấp theo phân vùng (`vault_meta`, `notes`, `annotations`, `experience`) để chỉ truyền đúng nhánh thay đổi qua Google Drive / WebDAV / S3 / R2 / rclone mà không cần máy chủ trung gian hay daemon chạy nền.

### Trục 2 — Trụ Cột 2: Độ Chính Xác Khoa Học Cấp Xuất Bản
- **Công thức Toán–Lý–Hóa Thế hệ 2 (`v1.2.0`):** Nâng bộ biên dịch OMML/MathML thuần Python trong `studio/core/formulas.py`, `media/readers/ooxml.py`, `docx_builder.py`, `markup_builder.py` để phủ trọn vẹn hệ phương trình nhiều dòng, ký hiệu vật lý lý thuyết (Dirac, tensor), tham chiếu chéo phương trình (`\label`/`\eqref` -> bookmark Word/HTML thật), kiểm tra thứ nguyên SI và cân bằng phương trình hóa học tùy chọn qua `sympy` (BSD-3).
- **Adapter OCR / Bố cục Khoa học Giấy phép Mở (`v1.2.0`):** Bổ sung `Granite-Docling V2` (Apache-2.0/MIT) cho PDF hai cột/bảng phức tạp và `UniMERNet` (MIT/Apache-2.0) cho vùng cắt ảnh công thức scan/viết tay khó (`source_crop_path`).
- **Bộ nhớ Dịch thuật & Ngữ cảnh Liên đoạn (`v1.2.0`):** Lưu các cặp câu/đoạn đã dịch và đã được người dùng kiểm duyệt vào bảng `translation_memory` (SQLite) kèm `glossary_hash` -> tái sử dụng O(1) khi dịch bản sửa đổi tài liệu, kết hợp cửa sổ thuật ngữ liên đoạn để giữ nhất quán suốt toàn bộ sách/luận văn.
- **Gỡ băng Bài giảng Thế hệ 2 & Khớp Slide (`v1.1.0`–`v1.2.0`):** Thêm preset `faster-whisper` `large-v3-turbo` INT8 tối ưu tiếng Việt; tùy chọn phân tách diễn giả thần kinh (`pyannote.audio`) cho hội thảo nhiều người; và bộ **Khớp Slide với Bài giảng (`align_slides_to_transcript`)** căn chỉnh slide PDF/PPTX vào đúng mốc `[HH:MM:SS]` trong `media_segments`.
- **Phương tiện Học thuật Mở rộng (`v1.2.0`–`v1.3.0`):** Mở rộng `studio/visuals/diagrams.py` (`sequenceDiagram`, `erDiagram`, `gantt`) và `studio/visuals/charts.py` (`box_plot`, `error_bar`, `stacked_bar`, `forest_plot`).

### Trục 3 — Trụ Cột 3: Đồ Thị Suy Luận Đa Bước (HippoRAG 2) & Mạng Trích Dẫn Mở
- **Đồ thị Thực thể–Quan hệ `kg_triples` kiểu HippoRAG 2 (`v1.3.0`):** Trích xuất có kiểm chứng bộ ba `(head_entity, relation, tail_entity, provenance)` cho định lý, thuật toán, bộ dữ liệu, biến thí nghiệm, tác giả (qua MCP Sampling hoặc Ollama cục bộ), kết hợp PPR 2 tầng (**Tầng Tài liệu** + **Tầng Thực thể**) để truy hồi đa bước xuyên các tài liệu không trùng từ khóa trực tiếp.
- **Mạng Trích dẫn Mở Cục Bộ (`v1.2.0`):** Tra cứu opt-in **OpenAlex / CrossRef / Semantic Scholar** lưu đệm vào `citation_edges`: phân tích đồng trích dẫn (co-citation), ghép đôi thư mục (bibliographic coupling), gợi ý bài báo nền tảng còn thiếu trong kho, và xuất thẳng **Ma trận Tổng quan Tài liệu (Literature Review Matrix)** sang `studio/visuals/tables.py`.
- **Xếp hạng lại Tương tác Muộn & Tương thích Obsidian (`v1.3.0`):** Bổ sung late-interaction reranker tùy chọn nâng cao độ chính xác truy vấn công thức & thuật ngữ song ngữ; hỗ trợ đồng bộ 2 chiều sạch với Obsidian `.base` và `.canvas`.

### Trục 4 — Giao Thức MCP `2026+` Hai Chiều & 4 MCP Apps Sidecar Không RCE
- **Progressive Discovery + Elicitation + Sampling (`v1.1.0`):** Giảm ngữ cảnh nền từ `40.8 KB` xuống `3.1 KB` (`-92.5%`); bổ sung luồng xác nhận cấu trúc **MCP Elicitation** trước các thao tác ghi lớn; bổ sung **MCP Sampling** có trần ngân sách token để dịch IR, kiểm định OCR diff-only và trích xuất `kg_triples` trong 1 lượt gọi.
- **4 MCP Apps Read-Only Sidecars (`v2.0.0`):** Giao diện HTML/SVG/JS tĩnh thuần (0 build bundler, 0 shell/exec API, CSP `default-src 'none'; style-src 'unsafe-inline'; script-src 'self'`, kháng XSS) nhúng ngay trong sidecar của Antigravity / Claude / Cursor:
  1. **Knowledge Graph Explorer:** duyệt trực quan tiểu đồ thị tri thức & trích dẫn, lọc theo quan hệ (`cites`, `supports`, `contradicts`, `part_of`), bấm vào nút mở trích dẫn gốc.
  2. **Bilingual Side-by-Side Reviewer:** đối chiếu song ngữ Nguyên bản | Bản dịch hiển thị MathML gốc và nút duyệt thuật ngữ vào `AcademicGlossary` + `translation_memory`.
  3. **Formula OMML QA Inspector:** đối chiếu 3 cột (Ảnh cắt gốc | LaTeX | MathML/OMML) cho các công thức gắn cờ `needs_review`.
  4. **Vault Faceted Browser:** bảng lọc đa chiều SQLite tốc độ cao theo thẻ, ngôn ngữ, bộ sưu tập, trạng thái đọc.
- **Cổng Đội Nhóm OAuth 2.1 + PKCE Opt-In (`v2.0.0`):** Cho phép nhóm nghiên cứu chia sẻ 1 kho chung trên mạng nội bộ với scope rạch ròi (`vault:read`, `vault:write`, `experience:read`); cấu hình cá nhân mặc định giữ nguyên loopback `127.0.0.1` + `read_only`.

### Trục 5 — Kho Kinh Nghiệm Tự Tiến Hóa (`ops/experience_store.py`)
- **Vòng lặp Chưng cất & Kháng Nhiễm Độc (`v1.1.0`–`v1.2.0`):** Kết nối tự động `review_events` (`faithful_cleaner`), duyệt thuật ngữ (`translator`), và lỗi `KAS-VN-DocBench` thành ứng viên bản ghi nháp `status: draft` (bắt buộc phê duyệt người dùng trước khi chuyển `active`). Triển khai cơ chế điểm tin cậy `confidence` (tăng khi bài học được tham chiếu thành công, giảm/đánh dấu `superseded` khi kiến trúc đổi) và cổng lọc chống tiêm độc IPI (`Poisoning Resilience = 100%`).
- **Đồng bộ Merkle & Nạp Ngữ Cảnh Động (`v1.3.0`):** Nâng `sync_with_remote()` sang Merkle Root O(log N); bổ sung MCP Resource động `kas://experience/context?topic=<module_or_domain>` chỉ trả về 5–10 bài học sát nhất cho tác vụ hiện tại.

### Trục 6 — Siết Chuẩn Mã Nguồn Sạch & Phân Phối Hệ Sinh Thái PyPI / Plugin SDK
- **Chuỗi cung ứng PyPI (`v1.1.0`):** Thiết lập GitHub OIDC Trusted Publishing xuất bản tự động `karius-academic-system`, `kas-plugin-cloud-backends`, `kas-plugin-publishers` kèm CycloneDX SBOM -> người dùng cài đặt 1 dòng qua `pip install karius-academic-system` hoặc `uvx --from karius-academic-system kas-connect`.
- **Siết chuẩn chất lượng tự động (Clean-Code Ratchet):** `LOC <= 850 -> 700 -> 650 -> 600`; `CC <= 18 -> 15 -> 12`; coverage lõi `>= 85%`; fuzzing định kỳ bằng `hypothesis` (dev-only).
- **Hệ sinh thái Plugin Mở (`v1.1.0` -> `v2.0.0`):** Phát hành Plugin SDK Template mẫu (Plugin API v2.1/v2.2) để cộng đồng xây dựng các bộ nạp nguồn (ArXiv, PubMed, Notion, Moodle) hoặc bộ dịch/biểu đồ chuyên ngành mà không phình lõi.

---

## 6. Đặc Tả Kỹ Thuật Bổ Sung: Lược Đồ SQL, Hợp Đồng MCP & Độ Phủ Công Thức/Phương Tiện

### 6.1. Đặc Tả DDL Mở Rộng Không Phá Hủy (SQLite Additive Migrations `v1.2` -> `v1.3`)

```sql
-- [v1.2.0] Bộ nhớ dịch thuật bảo toàn cấu trúc (reuses verified translations O(1))
CREATE TABLE IF NOT EXISTS translation_memory (
    tm_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_sha256 TEXT NOT NULL,
    src_lang TEXT NOT NULL,
    dst_lang TEXT NOT NULL,
    glossary_hash TEXT NOT NULL DEFAULT '',
    source_text TEXT NOT NULL,
    translated_text TEXT NOT NULL,
    backend TEXT NOT NULL DEFAULT 'host_ai',
    verified INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_tm_lookup
    ON translation_memory(source_sha256, src_lang, dst_lang, glossary_hash);

-- [v1.2.0] Mạng lưới trích dẫn học thuật mở cục bộ (OpenAlex / CrossRef / Zotero)
CREATE TABLE IF NOT EXISTS citation_edges (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    citing_key TEXT NOT NULL,
    cited_key TEXT NOT NULL,
    source_provider TEXT NOT NULL DEFAULT 'local',
    confidence REAL NOT NULL DEFAULT 1.0,
    created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_citation_edges_pair
    ON citation_edges(citing_key, cited_key);
CREATE INDEX IF NOT EXISTS idx_citation_edges_cited ON citation_edges(cited_key);

-- [v1.3.0] Đồ thị thực thể-quan hệ kiểu HippoRAG 2 (multi-hop associative retrieval)
CREATE TABLE IF NOT EXISTS kg_triples (
    triple_id INTEGER PRIMARY KEY AUTOINCREMENT,
    head_entity TEXT NOT NULL,
    head_type TEXT NOT NULL DEFAULT 'concept',
    relation TEXT NOT NULL,
    tail_entity TEXT NOT NULL,
    tail_type TEXT NOT NULL DEFAULT 'concept',
    doc_uid TEXT NOT NULL,
    chunk_id INTEGER,
    confidence REAL NOT NULL DEFAULT 0.85,
    extractor TEXT NOT NULL DEFAULT 'host_ai',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_kg_triples_head ON kg_triples(head_entity, relation);
CREATE INDEX IF NOT EXISTS idx_kg_triples_tail ON kg_triples(tail_entity);
CREATE INDEX IF NOT EXISTS idx_kg_triples_doc ON kg_triples(doc_uid);

-- [v1.3.0] Trạng thái cây Merkle-DAG phục vụ đồng bộ gia tăng đa thiết bị
CREATE TABLE IF NOT EXISTS merkle_nodes (
    scope TEXT NOT NULL,
    node_path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (scope, node_path)
);
```

### 6.2. Ma Trận Độ Phủ Công Thức & Phương Tiện Học Thuật (`v1.0.0` -> `v1.3.0`)

| Miền năng lực | Đã đạt ở `KAS v1.0.0` | Mở rộng mục tiêu `v1.2.0 -> v1.3.0` |
| --- | --- | --- |
| **Toán học & Word OMML** | Phân số `m:f`, mũ/chỉ số `m:sSup/sSub/sSubSup`, căn `m:rad`, tích phân/tổng `m:nary`, ma trận `m:m`, ngoặc `m:d`, dấu mũ `m:acc`, hàm `m:func` | Hệ phương trình nhiều dòng `\begin{align}`, hàm phân mảnh `\begin{cases}`, giới hạn & toán tử chồng `\overset/\underset`, nhãn & tham chiếu chéo `\label`/`\eqref` thành bookmark Word/HTML |
| **Vật lý & Hóa học** | Ký tự Hy Lạp, toán tử, `ℏ`, đơn vị SI (`m·s⁻²`, `Ω`, `μm`, `Å`, `°C`), `\ce{H2O}`, `\ce{SO4^2-}`, phản ứng `->`/`<=>`, NFC-Safe tuyệt đối | Ký hiệu lượng tử Dirac `⟨ψ|Ĥ|φ⟩`, tensor hỗn hợp `R^{\mu}_{\nu\rho\sigma}`, kiểm định thứ nguyên SI cơ bản, cân bằng phản ứng hóa học tùy chọn qua `sympy` (BSD-3) |
| **Sơ đồ thuần Python (Mermaid + SVG)** | `flowchart` (`LR`/`TD`), `mindmap`, `timeline`, `knowledge_graph` | `+sequenceDiagram` (luồng giao thức/quy trình), `+erDiagram` (lược đồ thực thể), `+gantt` (tiến độ đề tài nghiên cứu) |
| **Biểu đồ khoa học (SVG + PNG)** | `bar`, `grouped_bar`, `horizontal_bar`, `line`, `scatter` (OLS + Pearson `r`/`R^2`), `heatmap` | `+box_plot` (tứ phân vị/ngoại lai), `+error_bar` (mean ± SD/CI 95%), `+stacked_bar`, `+forest_plot` (phân tích gộp meta-analysis) |

### 6.3. Ma Trận Giao Thức MCP `2026+` (Ngân Sách Token & Cơ Chế Kiểm Soát)

| Cơ chế MCP | Trạng thái `v1.0.0` | Chuẩn mục tiêu `v1.1 -> v2.0` | Ràng buộc an toàn bắt buộc |
| --- | --- | --- | --- |
| **Progressive Tool Discovery** | Đã có (`3,070 B` vs `40,770 B`, `-92.5%`), tắt mặc định | Bật khuyến nghị trong `connect.py` cho client hỗ trợ mở khóa động | Giữ trần `<= 55` tools toàn hệ thống; không tách mảnh tool |
| **MCP Elicitation** | Chưa có | Bắt buộc kích hoạt trước `dedup` xóa/cách ly hàng loạt, `batch_rename > 10` tệp, xử lý xung đột `experience sync` | Không bao giờ bỏ qua xác nhận nếu client không hỗ trợ -> tự động rơi về `dry_run=True` |
| **MCP Sampling** | Chưa có | Dùng cho dịch thuật IR (`host_ai` 1 bước), Diff-Only OCR Verifier, trích xuất `kg_triples` | Cấp trần cứng `max_tokens` mỗi lượt; dữ liệu kho gửi đi luôn bọc `<untrusted_vault_data>` |
| **MCP Apps Sidecars (`v2.0`)** | Chưa có | 4 trình xem tĩnh thuần (KG Explorer, Bilingual Reviewer, Formula QA, Vault Table) | Chỉ-đọc (read-only), 0 shell/exec, CSP khóa chặt, dữ liệu escape chuẩn |

---

## 7. Chiến Lược Đánh Giá Thực Nghiệm & Bộ Chuẩn Benchmark

Mỗi phiên bản phát hành bắt buộc chứng minh cải tiến bằng số liệu thực nghiệm tự động (không nhận định định tính):

| Bộ Benchmark | Quy mô & Thành phần dữ liệu | Chỉ số mục tiêu (`v1.2 -> v2.0`) |
| --- | --- | --- |
| **`KAS-VN-DocBench Real`** (`v1.2`) | Bộ mẫu mở phi bản quyền: tài liệu PDF tiếng Việt & song ngữ STEM/Nhân văn thật (2 cột, bảng nhiều trang, công thức scan, đoạn bài giảng âm thanh) | `CER (NFC) < 1.5%` · `WER < 3.0%` · `FPR >= 0.97` · `TEDS (Bảng) >= 0.92` · `OMML Round-Trip >= 98%` · `Formula Lock = 100%` · `Glossary Compliance >= 95%` |
| **`rag_scale_bench`** (`v1.2`–`v1.3`) | Mở rộng từ `1k, 10k` lên **`1k, 10k, 100k` đoạn văn** (đa ngôn ngữ VI/EN/CJK + công thức) | `100k` chunks: `p95 < 25 ms` (CPU, `sqlite-vec` int8); `MRR@10 >= 0.92`; Multi-hop QA `Recall@10` tăng **`>= +20%`** nhờ HippoRAG 2 `kg_triples` |
| **`Evo-Memory Experience Bench`** (`v1.3`) | Kịch bản luồng tác vụ lặp lại có nhiễu & mẫu tiêm độc IPI giả lập | `Regret Reduction Rate >= 35%` (giảm bước/lỗi lặp); `Poisoning Resilience = 100%` (chặn tuyệt đối IPI); Merkle Sync diff `< 200 ms` trên `10k` bản ghi |
| **Security & Fuzzing Gate** (`v1.1`) | `hypothesis` fuzzing (`>= 500` ca/mô-đun) trên `formulas.py`, `redaction.py`, `mcp_security.py`, `schema_v1.py` | `0` crash không bắt lỗi, `0` rò rỉ secret/đường dẫn cá nhân, `0` vượt rào `VaultRootJail`, `0` vượt cổng IPI BiDi/10 ngôn ngữ |

---

## 8. Hồ Sơ Phần Cứng & Chế Độ Cài Đặt Tham Chiếu (Hardware Tiers)

Để đảm bảo KAS chạy mượt từ máy tính phổ thông tới máy trạm nghiên cứu mà vẫn giữ lõi siêu nhẹ:

| Tầng cấu hình | Phần cứng tối thiểu | Lệnh cài đặt mục tiêu | Năng lực kích hoạt |
| --- | --- | --- | --- |
| **Tier 0 · Core Siêu Nhẹ** | Bất kỳ CPU, `< 64 MB` RAM, Python 3.11+ | `pip install karius-academic-system` | Toàn bộ 3 Trụ cột lõi (SQLite WAL, Explorer v2, OMML/MathML thuần Python, IR Translator `host_ai`, APA 7th / SVG+Mermaid / 5 Charts, GraphRAG v2 `local_vi_nfc:256`, Experience Store, MCP Hub `1.39 ms` cold start). |
| **Tier 1 · Học Thuật Chuẩn** | CPU đa nhân, 4–8 GB RAM | `pip install "karius-academic-system[studio,rag,formula,translate]"` | + `pypdfium2`, `Pillow`, `sqlite-vec`, `latex2mathml`, `mathml2omml`, `sympy`, `argostranslate` ngoại tuyến, `faster-whisper` INT8 CPU. |
| **Tier 2 · STEM & AI Cục Bộ** | 16–32 GB RAM (khuyến nghị GPU 8–16 GB VRAM) | `+ docling`, `unimernet`, `pyannote.audio`, `Ollama` (`bge-m3`, `qwen2.5`) | + `Granite-Docling V2` VLM parsing, `UniMERNet` OCR công thức phức tạp, `Whisper large-v3-turbo` + neural diarization, embedding đa ngôn ngữ & trích xuất `kg_triples` 100% ngoại tuyến. |
| **Tier 3 · Phòng Lab / Nhóm (`v2.0`)** | Máy chủ nội bộ Linux/Docker nhẹ | `+ kas-plugin-cloud-backends` + cờ OAuth 2.1 | + Kho chia sẻ nội bộ (S3/R2/WebDAV/Nextcloud), cổng MCP OAuth 2.1 + PKCE phân quyền theo scope, đồng bộ Merkle-DAG đa máy trạm. |

---

## 9. Lộ Trình Triển Khai Chi Tiết Từng Phiên Bản (Work Packages & ADRs)

### 9.1. `KAS v1.1.0` — Khung Sạch Tuyệt Đối, PyPI & MCP `2026+` (Tháng 1–2)
- **ADR dự kiến:** `ADR-007-zero-mutable-globals-zotero-bridge-and-mcp-sampling-elicitation.md`.
- **Gói công việc (Work Packages):**
  - `WP-1.1`: Tạo `core/constants.py`, di chuyển `162` hằng số và thay sạch `89` biến `sc.*` khả biến sang `VaultContext` DI across `ops/` & `cli/`.
  - `WP-1.2`: Xây `ops/zotero_bridge.py` (`kas vault import-zotero`, chế độ chỉ-đọc `immutable=1`) + tests tích hợp.
  - `WP-1.3`: Thêm preset `faster-whisper` `large-v3-turbo` INT8 vào `studio/audio/transcriber.py`.
  - `WP-1.4`: Triển khai MCP **Elicitation**, **Sampling** (có trần `max_tokens`), và tùy chọn `--discovery progressive` mặc định khuyến nghị trong `connect.py`.
  - `WP-1.5`: Bổ sung `tests/test_fuzz_security_and_formulas.py` (`hypothesis` dev-only) + luồng `status: draft` đề xuất bài học nháp trong `ops/experience_store.py`.
  - `WP-1.6`: Thiết lập workflow phát hành **PyPI OIDC Trusted Publishing** (`karius-academic-system` + 2 plugin) + Plugin SDK Template.
- **Tiêu chí nghiệm thu:** `0` mutable `sc.*`; mọi tệp `src/` `<= 700 LOC`; `pip install karius-academic-system` & `uvx` hoạt động sạch trên Python 3.11–3.13; cold import `< 25 ms`; `>= 320` tests pass 100%.

### 9.2. `KAS v1.2.0` — Độ Chính Xác Khoa Học & Benchmark Thực Tế (Tháng 3–5)
- **ADR dự kiến:** `ADR-008-scientific-omml-v2-translation-memory-and-real-docbench.md`, `ADR-009-local-openalex-citation-graph.md`.
- **Gói công việc:**
  - `WP-2.1`: Nâng `formulas.py`, `ooxml.py`, `docx_builder.py`, `markup_builder.py` (`align`, `cases`, Dirac, tensor, `\label`/`\eqref`, kiểm tra SI + cân bằng hóa học `sympy`).
  - `WP-2.2`: Tích hợp adapter tùy chọn `Granite-Docling V2` & `UniMERNet` (100% MIT/Apache-2.0) vào `ocr_backends.py` & `media/readers/pdf.py`.
  - `WP-2.3`: Thêm bảng `translation_memory` + ngữ cảnh liên đoạn trong `studio/core/translator.py`.
  - `WP-2.4`: Xây `align_slides_to_transcript()` + tùy chọn `pyannote.audio` diarization trong `studio/audio/transcriber.py`.
  - `WP-2.5`: Xây đồng bộ mạng trích dẫn OpenAlex/CrossRef opt-in (`citation_edges`) + xuất Literature Review Matrix sang `studio/visuals/tables.py`; bổ sung 3 sơ đồ + 4 biểu đồ mới trong `studio/visuals/`.
  - `WP-2.6`: Xây tập kiểm thử thực tế `benchmarks/kas_vn_docbench/real_corpus/` và nâng `rag_scale_bench` lên `100k` chunks (`sqlite-vec` lượng tử hóa `int8`).
- **Tiêu chí nghiệm thu:** Siết CI **`CC <= 15`**, **`LOC <= 700`**; OMML round-trip `>= 98%`; `CER < 1.5%`, `TEDS >= 0.92`, Formula Lock `100%`; `100k` chunks `p95 < 25 ms`.

### 9.3. `KAS v1.3.0` — Suy Luận Đa Bước HippoRAG 2 & Đồng Bộ Merkle-DAG (Tháng 6–10)
- **ADR dự kiến:** `ADR-010-hipporag2-kg-triples-and-late-interaction-reranking.md`, `ADR-011-merkle-dag-local-first-sync-and-evo-memory.md`.
- **Gói công việc:**
  - `WP-3.1`: Thêm bảng `kg_triples`, mô-đun `ops/kg/triples.py` và nâng PPR 2 tầng trong `ops/graph_ppr.py` + `ai/rag/fusion.py`.
  - `WP-3.2`: Thêm bộ xếp hạng lại tương tác muộn (late-interaction reranker tùy chọn) trong `ai/rag/reranker.py`.
  - `WP-3.3`: Xây `ops/merkle_sync.py` (SHA-256 Merkle-DAG) tích hợp cho siêu dữ liệu kho & `ops/experience_store.py`.
  - `WP-3.4`: Thêm MCP Resource động `kas://experience/context?topic=...` + bộ đo `Evo-Memory` (Regret Reduction & Poisoning Resilience).
  - `WP-3.5`: Bổ sung đồng bộ 2 chiều sạch với Obsidian `.base` & `.canvas` trong `ops/kg/obsidian_sync.py`.
- **Tiêu chí nghiệm thu:** Siết CI **`LOC <= 650`**; Multi-hop QA `Recall@10` tăng `>= +20%`; Merkle diff `< 200 ms` / `10k` bản ghi; Poisoning Resilience `100%`; `>= 420` tests pass.

### 9.4. `KAS v2.0.0` — Trải Nghiệm Tương Tác MCP Apps & Hệ Sinh Thái Mở (Tháng 12–18)
- **ADR dự kiến:** `ADR-012-readonly-mcp-apps-sidecars-and-plugin-api-v22.md`, `ADR-013-optin-oauth21-team-gateway-and-schema-v2.md`.
- **Gói công việc:**
  - `WP-4.1`: Xây 4 **MCP Apps Read-Only Sidecars** tĩnh thuần (KG Explorer, Bilingual Reviewer, Formula OMML QA Inspector, Vault Faceted Table) kèm kiểm định CSP/XSS & Playwright E2E.
  - `WP-4.2`: Nâng Plugin API lên **v2.2** (`+register_mcp_apps`, tương thích plugin `v2.1`) và xuất bản danh mục plugin cộng đồng xác thực tự động.
  - `WP-4.3`: Xây cổng MCP đội nhóm **OAuth 2.1 + PKCE** opt-in cho phòng thí nghiệm / nhóm nghiên cứu (mặc định cá nhân giữ `127.0.0.1` + `read_only`).
  - `WP-4.4`: Hợp nhất `store/schema_v2.py` sạch (ngừng tạo 9 bảng di sản mới trên kho tạo mới, vẫn tự nâng cấp không mất dữ liệu từ mọi `kas.db` `v1.x`).
- **Tiêu chí nghiệm thu:** Siết CI **`CC <= 12`**, **`LOC <= 600`**, coverage lõi `>= 85%`; 4 MCP Apps pass 100% kiểm định bảo mật & trình duyệt; `0` hồi quy trên dữ liệu kho `v1.x`.

---

## 10. Sổ Đăng Ký Rủi Ro Toàn Diện (Risk Register)

| STT | Nhóm rủi ro | Kịch bản cụ thể | Mức độ | Biện pháp phòng ngừa & Kiểm soát trong CI |
| --- | --- | --- | --- | --- |
| 1 | **Giấy phép (Copyleft)** | Gói OCR/PDF tùy chọn kéo phụ thuộc bắc cầu AGPL/GPL (`pymupdf`, `surya`, `texify`) làm vi phạm Dual-Track License. | Cao | `verify_security_gate.py` + `generate_sbom.py --verify-only` quét và chặn cả phụ thuộc trực tiếp lẫn bắc cầu trước khi merge. |
| 2 | **Hỏng SQLite trên Cloud Drive** | Đặt `kas.db` hoặc `experience_index.sqlite` trong thư mục Google Drive Desktop / OneDrive gây hỏng WAL. | Cao | Tách cứng cache SQLite về thư mục cục bộ ngoài cloud; dùng Markdown+YAML & Merkle-DAG SHA-256 cho đồng bộ đám mây; sao lưu `.bak` trước mọi migration. |
| 3 | **Nhiễm độc Trí nhớ / IPI** | Tài liệu độc hại lén cài chỉ dẫn vào `ExperienceStore` hoặc leo thang quyền ghi MCP. | Cao | Phòng thủ 3 lớp `ADR-003`, `ExperienceSanitizer` Zero-Leak, bắt buộc duyệt tay bản ghi nháp, fuzzing IPI 10 ngôn ngữ + BiDi `hypothesis`. |
| 4 | **Phình ngữ cảnh Token AI** | Tăng tính năng làm `tools/list` phình quá 50 KB gây chậm và giảm độ chính xác chọn tool của LLM. | Trung bình | Khống chế trần `<= 55` tools giàu tham số, khuyến nghị Progressive Discovery (`3.1 KB`, `-92.5%`), đẩy dữ liệu tĩnh sang MCP Resources. |
| 5 | **Lệch hiển thị OMML giữa Word & LibreOffice** | Biểu thức `align`/`cases`/tensor sinh OMML không đồng nhất trên các phiên bản Office khác nhau. | Trung bình | Kiểm định XML chặt bằng `verify_docx()`, đối chiếu round-trip trên `KAS-VN-DocBench Real`, luôn có nhánh rơi an toàn Cambria Math Unicode. |
| 6 | **Phụ thuộc mô hình nặng làm chậm lõi** | Vô tình import `torch`/`docling`/`sympy` ở cấp mô-đun làm vỡ ngưỡng khởi động lạnh `< 30 ms`. | Trung bình | Mọi optional extra bắt buộc nạp lười trong thân hàm + bài test CI kiểm tra `import karius_academic_system < 30 ms`. |
| 7 | **Phình phạm vi (Scope Creep)** | Đưa lại tính năng ngoài 3 trụ cột (app desktop/mobile riêng, flashcard, daemon sync, truyền thông giải trí). | Trung bình | Cưỡng chế 5 rào chắn Anti-Bloat tại Mục 11 và yêu cầu ADR được chủ dự án phê duyệt trước khi mở nhánh. |

---

## 11. Năm Rào Chắn Chống Phình Phạm Vi & Khung Quản Trị Lộ Trình

### 11.1. Năm Rào Chắn Bất Biến (Anti-Bloat Guardrails)
1. **Trung thành tuyệt đối với 3 Trụ cột & Kho Kinh nghiệm:** Mọi tính năng không trực tiếp nâng tầm Trụ cột 1 (Kho/Explorer), Trụ cột 2 (Số hóa/Công thức/Dịch thuật/Phương tiện/Gỡ băng), Trụ cột 3 (Mạng lưới Tri thức/GraphRAG) hoặc Kho Kinh nghiệm Tích lũy sẽ **không đưa vào lõi**.
2. **Giữ lõi Pure-Python siêu nhẹ (`< 30 ms`):** Không thêm phụ thuộc bắt buộc nặng vào `dependencies` của `pyproject.toml`; mọi bộ tăng tốc AI/OCR/Audio đều là optional extra MIT/Apache-2.0/BSD nạp lười.
3. **Không tái tạo ứng dụng cài đặt riêng hay bề mặt RCE:** Cấm đưa Flutter/Dart, Rust FFI, PyInstaller/MSIX, Web SPA có thực thi lệnh hay daemon chạy nền bắt buộc vào `main`. Trực quan hóa tương tác đi qua MCP Apps Read-Only Sidecar hoặc tệp xuất tĩnh.
4. **Siết chuẩn chất lượng theo hướng một chiều (One-Way Quality Ratchet):** Ngưỡng `LOC`, `CC`, độ phủ test và tốc độ khởi động chỉ được phép giữ nguyên hoặc siết chặt hơn qua từng phiên bản, không bao giờ nới lỏng ngược lại.
5. **Quyền riêng tư mặc định (Zero-Leak & Opt-In Egress):** Không telemetry, không hardcode secret/Drive ID/đường dẫn cá nhân; mọi truy cập mạng ngoài mặc định tắt cho đến khi người dùng bật tường minh.

### 11.2. Quy Trình Quản Trị Phiên Bản & Vòng Lặp Phản Hồi Kinh Nghiệm
- **Chính sách SemVer:**
  - `1.0.x` (`PATCH`): chỉ vá lỗi, bảo mật, cập nhật tương thích Python/OS.
  - `1.x.0` (`MINOR`): mở rộng năng lực tương thích ngược 100%, migration SQLite hoàn toàn additive.
  - `2.0.0` (`MAJOR`): thay đổi hợp đồng nền tảng kèm công cụ nâng cấp tự động không mất dữ liệu từ mọi bản `1.x`.
- **Chu trình kỹ thuật khép kín cho mỗi phiên bản:**
  1. **Mở ADR (`ADR-007+`)** chốt phạm vi, ranh giới tệp, thiết kế dữ liệu và KPIs nghiệm thu.
  2. **Triển khai trên nhánh tính năng / PR** tuân thủ 7-Layer DAG và toàn bộ cổng CI đa hệ điều hành (Linux `3.11–3.13` + Windows `3.12`).
  3. **Chạy Benchmark đối chiếu** (`KAS-VN-DocBench`, `rag_scale_bench`, `Evo-Memory`, cold-import ms) trước khi gắn tag phát hành.
  4. **Đóng vòng phản hồi vào Kho Kinh nghiệm Tích lũy (`ops/experience_store.py`):** ghi nhận các quyết định, postmortem và mốc benchmark mới vào `01_decisions/`, `02_postmortems/`, `05_benchmarks/` để tri thức kỹ thuật của dự án liên tục tích lũy qua từng phiên bản.
