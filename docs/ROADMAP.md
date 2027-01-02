# Định Hướng Phát Triển Chiến Lược & Đặc Tả Kỹ Thuật Toàn Diện: Karius Academic System (`KAS v1.1 -> v2.0`)

> **Trạng thái:** Tài liệu định hướng chiến lược và đặc tả kỹ thuật chuẩn mực của kho chính thức `kariusnocr/karius-academic-system` cho chu kỳ 12–18 tháng (`v1.1.0 -> v2.0.0`), xây dựng trên nền tảng khởi nguyên **`KAS v1.0.0` Genesis**. **Cập nhật tiến độ:** Toàn bộ 4 chặng lộ trình — `KAS v1.1.0` (`ADR-007`, `WP-1.1..WP-1.8`), `KAS v1.2.0` (`ADR-008`, `WP-2.1..WP-2.8`), `KAS v1.3.0` (`ADR-009`, `WP-3.1..WP-3.5`) và **`KAS v2.0.0`** (`ADR-010`, `WP-4.1..WP-4.4`, `Gate 4`) — đã hoàn thành phát hành (bản vá gia cố hiện hành: **`KAS v2.0.2`**).  
> **Tài liệu liên quan:** [`KAS_ARCHITECTURE.md`](architecture/KAS_ARCHITECTURE.md) · [`ADR-001`..`ADR-010`](adr/README.md) · [`AGENTS.md`](../AGENTS.md) · [`DEVELOPER_GUIDE.md`](DEVELOPER_GUIDE.md) · [`USER_GUIDE.md`](USER_GUIDE.md)

---

## Mục Lục

1. [Tầm Nhìn, Định Vị Hệ Sinh Thái & 4 Hành Trình Người Dùng](#1-tầm-nhìn-định-vị-hệ-sinh-thái--4-hành-trình-người-dùng)
2. [Kiểm Toán Thực Nghiệm Nền Tảng `KAS v1.0.0` Genesis](#2-kiểm-toán-thực-nghiệm-nền-tảng-kas-v100-genesis)
3. [Bốn Làn Sóng Công Nghệ SOTA 2025–2026 & Nguyên Tắc Tiếp Thu](#3-bốn-làn-sóng-công-nghệ-sota-20252026--nguyên-tắc-tiếp-thu)
4. [Lộ Trình 4 Chặng, Bản Đồ 7-Layer DAG & Ma Trận Tương Thích Ngược](#4-lộ-trình-4-chặng-bản-đồ-7-layer-dag--ma-trận-tương-thích-ngược)
5. [Định Hướng Kỹ Thuật Chuyên Sâu Theo 6 Trục Chiến Lược](#5-định-hướng-kỹ-thuật-chuyên-sâu-theo-6-trục-chiến-lược)
6. [Đặc Tả Luồng Tương Tác Chuẩn Bằng Sơ Đồ Tuần Tự](#6-đặc-tả-luồng-tương-tác-chuẩn-bằng-sơ-đồ-tuần-tự)
7. [Đặc Tả Hợp Đồng Giao Diện Python (`Protocols` & Chữ Ký API)](#7-đặc-tả-hợp-đồng-giao-diện-python-protocols--chữ-ký-api)
8. [Đặc Tả Lược Đồ SQLite Mở Rộng (`v1.2 -> v2.0` Additive DDL)](#8-đặc-tả-lược-đồ-sqlite-mở-rộng-v12---v20-additive-ddl)
9. [Đặc Tả Tiến Hóa Bề Mặt CLI (`25` Lệnh) & MCP (`<= 55` Tools)](#9-đặc-tả-tiến-hóa-bề-mặt-cli-25-lệnh--mcp--55-tools)
10. [Lộ Trình Đa Ngôn Ngữ 16 Hệ Chữ, Công Thức Khoa Học & Phương Tiện](#10-lộ-trình-đa-ngôn-ngữ-16-hệ-chữ-công-thức-khoa-học--phương-tiện)
11. [Quy Trình Xử Lý Mọi Định Dạng, Thể Loại, Trắc Nghiệm Tiền Xử Lý & Duyệt Web Học Thuật](#11-quy-trình-xử-lý-mọi-định-dạng-thể-loại-trắc-nghiệm-tiền-xử-lý--duyệt-web-học-thuật)
12. [Kiến Trúc Bảo Mật Cho 4 MCP Apps Sidecars, OAuth 2.1 (`RFC 9728/8707`) & OWASP Agentic AI Top 10](#12-kiến-trúc-bảo-mật-cho-4-mcp-apps-sidecars-oauth-21-rfc-97288707--đối-chiếu-owasp-agentic-ai-top-10)
13. [Lộ Trình Track-2 `Digitizer SSOT` (`Apache-2.0`) & Hệ Sinh Thái Plugin](#13-lộ-trình-track-2-digitizer-ssot-apache-20--hệ-sinh-thái-plugin)
14. [Chiến Lược Benchmark Thực Nghiệm, Ngân Sách Tài Nguyên & 4 Tầng Phần Cứng](#14-chiến-lược-benchmark-thực-nghiệm-ngân-sách-tài-nguyên--4-tầng-phần-cứng)
15. [Đồ Thị Phụ Thuộc Gói Công Việc (`WP DAG`) & Đặc Tả `WP-1.1 -> WP-4.4`](#15-đồ-thị-phụ-thuộc-gói-công-việc-wp-dag--đặc-tả-wp-11---wp-44)
16. [Sổ Đăng Ký Rủi Ro, Chỉ Số Bắc Đẩu & Tiêu Chuẩn Đánh Giá Bản Cập Nhật](#16-sổ-đăng-ký-rủi-ro-chỉ-số-bắc-đẩu--tiêu-chuẩn-đánh-giá-bản-cập-nhật)
17. [Bảo Tồn Dữ Liệu Học Thuật Dài Hạn (10–30 Năm) & Chiến Lược Thoát Khóa](#17-bảo-tồn-dữ-liệu-học-thuật-dài-hạn-1030-năm--chiến-lược-thoát-khóa)
18. [Liêm Chính Học Thuật, Đạo Đức AI, Bản Quyền & Quyền Riêng Tư Dữ Liệu](#18-liêm-chính-học-thuật-đạo-đức-ai-bản-quyền--quyền-riêng-tư-dữ-liệu)
19. [Chuẩn Xuất Bản Học Thuật Quốc Tế & Quy Trình Biên Tập Thực Tiễn](#19-chuẩn-xuất-bản-học-thuật-quốc-tế--quy-trình-biên-tập-thực-tiễn)
20. [Trải Nghiệm Người Dùng (UX/DX), Tiếp Cận `WCAG 2.2 AA` & Tương Thích Đa Hệ Điều Hành](#20-trải-nghiệm-người-dùng-uxdx-tiếp-cận-wcag-22-aa--tương-thích-đa-hệ-điều-hành)
21. [Vận Hành Bền Bỉ, Quan Sát Cục Bộ, Sao Lưu & Khôi Phục Thảm Họa (`RPO/RTO`)](#21-vận-hành-bền-bỉ-quan-sát-cục-bộ-sao-lưu--khôi-phục-thảm-họa-rporto)
22. [Kinh Tế Token & Kiến Trúc Tối Ưu Tiêu Hao Token 8 Lớp (`Token FinOps`)](#22-kinh-tế-token--kiến-trúc-tối-ưu-tiêu-hao-token-8-lớp-token-finops)
23. [Cộng Đồng, Tài Liệu Sống (`Cookbook`) & Mô Hình Bền Vững Dài Hạn](#23-cộng-đồng-tài-liệu-sống-cookbook--mô-hình-bền-vững-dài-hạn)
24. [Năm Rào Chắn Anti-Bloat, Cổng `Go/No-Go`, Chuẩn Hóa Tệp Releases & Checklist Sprint `v1.1.0`](#24-năm-rào-chắn-anti-bloat-cổng-gono-go-chuẩn-hóa-tệp-releases--checklist-sprint-v110)

---

## 1. Tầm Nhìn, Định Vị Hệ Sinh Thái & 4 Hành Trình Người Dùng

### 1.1. Tầm Nhìn Dài Hạn
Đưa **Karius Academic System (`KAS`)** trở thành **nền tảng tri thức học thuật Local-First, 100% thuần Python, AI-Platform-First chuẩn tham chiếu** cho cả **Khoa học Tự nhiên / Kỹ thuật (STEM)** lẫn **Khoa học Xã hội & Nhân văn** — nơi toàn bộ vòng đời học thuật (*thiết lập & duyệt kho CSDL -> số hóa & chuẩn hóa -> công thức toán–lý–hóa, gỡ băng bài giảng, dịch thuật đa ngôn ngữ, phương tiện bảng/sơ đồ/biểu đồ -> đồ thị suy luận đa bước -> tích lũy kinh nghiệm dài hạn*) vận hành gọn nhẹ trên một tệp SQLite duy nhất, thuộc 100% quyền sở hữu dữ liệu của người dùng và kết nối chuẩn hóa với mọi nền tảng AI qua **MCP `2026+`**.

### 1.2. Định Vị Bổ Trợ Trong Hệ Sinh Thái Học Thuật

KAS không thay thế trình soạn thảo ghi chú hay trình quản lý thư mục trình duyệt, mà là **động cơ dữ liệu, số hóa khoa học, suy luận đồ thị và giao thức AI thống nhất** kết nối hai chiều với công cụ hiện hữu:

| Tiêu chí | Zotero | Obsidian | Cụm RAG đám mây / nặng | **Karius Academic System (`KAS`)** |
| --- | --- | --- | --- | --- |
| **Vai trò cốt lõi** | Quản lý thư mục trích dẫn & PDF | Soạn thảo Markdown & liên kết tay | Hỏi-đáp trên Vector DB / Cloud API | **Động cơ 3 Trụ cột Local-First + MCP `2026+` cho mọi AI Agent** |
| **Số hóa, Công thức OMML & Gỡ băng** | Không có | Phụ thuộc plugin rời rạc | Tách rời, dễ vướng cloud/AGPL | **Tích hợp gốc: Word OMML, HTML5 MathML, `\ce{}`, SI, NFC-Safe, gỡ băng `99+` ngôn ngữ & `6` thể loại** |
| **Dịch thuật IR & Phương tiện Học thuật** | Không có | Không có | Dịch phẳng dễ vỡ công thức & bảng | **Dịch bảo toàn IR + Glossary + 3 chế độ song ngữ + APA 7th / SVG+Mermaid / Biểu đồ** |
| **Hạ tầng vận hành** | Desktop Electron/Firefox | Desktop Electron | Docker, Neo4j/Qdrant/Milvus | **100% Pure-Python, 1 tệp SQLite WAL, khởi động `1.39 ms`, 0 daemon bắt buộc** |
| **Quan hệ tích hợp với KAS** | **Nguồn đồng bộ chỉ-đọc (`v1.1`)** | **Đầu ra & đồng bộ 2 chiều (`.md`, `.base`, `.canvas`)** | KAS thay thế gọn bằng SQLite + `sqlite-vec` + PPR | **Xương sống nối thẳng Antigravity, Claude, Codex, Cursor, Gemini, Windsurf** |

### 1.3. Bốn Hành Trình Người Dùng Đầu-Cuối

| Nhóm người dùng | Đầu vào thực tế | Chuỗi xử lý KAS (`v1.0 -> v2.0`) | Đầu ra học thuật kiểm chứng được |
| --- | --- | --- | --- |
| **1. Học giả & Nghiên cứu sinh STEM** | PDF 2 cột nhiều phương trình, `.docx` chứa OMML, bảng số liệu CSV/XLSX, thư viện Zotero, trang arXiv/PMC/docs | `zotero_bridge` / `kas_web_research` (`W0/W1`) -> `ooxml`/`Granite-Docling`/`UniMERNet` -> `formulas.py` (OMML/SI/SymPy QA) -> `visuals` (APA 7th, `error_bar`, `forest_plot`) -> `citations` (OpenAlex) + `kg_triples` | Tệp `.docx` chứa công thức OMML nhấp đúp sửa được, Literature Review Matrix, nguồn web có `SHA-256` chống link rot, đồ thị suy luận đa bước |
| **2. Nhà nghiên cứu Nhân văn, Điền dã & Đa ngôn ngữ** | Sách scan tiếng Việt, Hán–Việt, Pháp, Anh, CJK, cổ ngữ (16 hệ chữ), băng phỏng vấn định tính & tư liệu truyền miệng | `ocr_pipeline` / `transcriber` (`interview_fieldwork`, `oral_history_archival`, `--anonymize-pii`) -> `faithful_cleaner` (NFC-Safe, `PersonalLexicon`) -> `translator.py` (`AcademicGlossary` + `translation_memory`) -> `Auto-Linking` + `GraphRAG v2` | Ấn phẩm & biên bản song ngữ đối chiếu 2 cột (DOCX/HTML5/PDF) giữ nguyên chú thích, nguyên văn định tính ẩn danh PII, truy hồi xuyên ngôn ngữ chuẩn xác |
| **3. Giảng viên, Sinh viên & Hội nghị Quốc tế** | Ghi âm/video 60–180 phút đa ngôn ngữ & đa thể loại (bài giảng đơn/song ngữ, seminar phản biện Q&A, tọa đàm quốc tế, podcast khoa học) + bộ slide PDF/PPTX | `transcriber.py` + `profiles.py` (`99+` ngôn ngữ + code-switching + `6` hồ sơ thể loại `AudioGenreProfile` + Silero VAD) -> `align_slides_to_transcript` -> `translator.py` (phụ đề song ngữ `.srt`/`.vtt`) -> `diagrams.py` -> `second_brain_exporter` | Biên bản đa ngôn ngữ gắn mốc `[HH:MM:SS]` khớp từng slide & vai trò diễn giả, phụ đề song ngữ, sơ đồ tổng kết chương nối thẳng vào CSDL |
| **4. Kỹ sư & Nhóm làm việc AI-First** | Kho tài liệu lớn đa thiết bị + tra cứu web học thuật/tài liệu kỹ thuật + phiên làm việc liên tục trên Antigravity / Claude / Codex / Cursor | Kiến trúc Tối ưu Token 8 Lớp (`-92.5%` schema, `compact` handles, đọc 3 tầng Zoom-In, `TokenLedger`) + `kas_web_research` (3 tầng W0/W1/W2, `web_cache`) + **MCP Apps Sidecars** + **Experience Store** + Merkle Sync | AI tiết kiệm 70–92% token, duyệt web đọc-chỉ an toàn chống IPI/SSRF (0 RCE), tự động nạp bài học liên quan, đồng bộ đa máy O(log N) |

---

## 2. Kiểm Toán Thực Nghiệm Nền Tảng `KAS v1.0.0` Genesis

Toàn bộ mục tiêu kỹ thuật của lộ trình được neo trên số đo thực tế của nhánh `main` `KAS v1.0.0`:

### 2.1. Bảng Đo Lường Hệ Thống Hiện Tại (`v1.0.0` Baseline)

| Phân hệ / Chỉ số | Số đo thực tế trên `KAS v1.0.0` | Nhận định & Hướng nâng cấp |
| --- | --- | --- |
| **Tổng quy mô lõi (`src/`)** | `156` tệp · `50,755 LOC` · `0` TODO/FIXME | Phân bổ gọn: `studio/` (`15,087L`, 44 tệp), `ops/` (`12,671L`, 33 tệp), `core/` (`7,392L`, 24 tệp), `ai/` (`6,167L`, 21 tệp), `store/` (`4,651L`, 11 tệp), `media/` (`2,130L`, 7 tệp), `cli/` (`1,497L`, 9 tệp), `foundation/` (`1,144L`, 4 tệp). |
| **Top tệp lớn nhất trong `src/`** | `ai/mcp_server.py` (`714L`), `studio/audio/transcriber.py` (`690L`), `media/readers/text.py` (`689L`), `studio/core/normalizer.py` (`656L`), `ops/experience_store.py` (`647L`), `studio/core/formulas.py` (`646L`) | Chỉ duy nhất `mcp_server.py` vượt nhẹ `700 LOC` (`14` dòng) -> thuận lợi tuyệt đối để khóa cứng trần `<= 700 LOC` ngay ở `v1.1.0`. |
| **Chất lượng tĩnh & Tốc độ nạp** | `0` lỗi Ruff (`E,F,W,I,B,UP,SIM,PERF,PIE,C901 <= 18`), `0` lỗi Mypy (`167` tệp), `0` vi phạm AST 7-Layer DAG, cold import **`1.39 ms`** | Nền móng cực sạch; mục tiêu tiếp theo là hạ dần `CC <= 15 -> 12` và bổ sung fuzzing tự động `hypothesis`. |
| **Bộ kiểm thử & Benchmark** | `49` tệp test (`14,556 LOC`), `279/279` pass (Linux 3.11–3.13 + Windows 3.12); `KAS-VN-DocBench` `24/24` tổng hợp; `rag_scale_bench` `10k` (`MRR@10 = 1.0`, `p50 = 20.4 ms`) | Cần bổ sung tập tài liệu thực tế (`KAS-VN-DocBench Real`) và mở rộng benchmark quy mô `100k` chunks. |
| **Bề mặt MCP `2026-07-28`** | Flat: `53` tools = **`40,770 B`**; Progressive: `4` bootstrap tools = **`3,070 B`** (**`-92.5%`**); `7` resources (`kas://vaults`, `kas://active/*`, `kas://experience/lessons`); `6` prompts | Đưa Progressive Discovery thành cấu hình khuyến nghị giúp tiết kiệm ~`9,000+` tokens mỗi lượt gọi AI. |
| **Lược đồ SQLite (`schema_v1.py`)** | `54` bảng · `59` chỉ mục | Chứa `9` bảng di sản không còn dùng trong 3 trụ cột mới (`flashcards`, `flashcard_reviews`, `canvas_boards`, `sync_conflicts`, `sync_oplog`, `sync_peer_watermarks`, `sync_peers`, `sync_runs`, `sync_states`) được giữ tạm cho `auto_upgrade_legacy_db` -> sẽ ngừng tạo mới ở `schema_v2` (`v2.0.0`). |
| **Hệ sinh thái Plugin** | `2` plugin (`kas-plugin-cloud-backends` `1,285L`, `kas-plugin-publishers` `1,640L`), Plugin API v2.1 (`8` hooks) | Giữ nguyên 2 plugin chính thức trong kho lõi; phát hành PyPI & SDK Template cho plugin cộng đồng. |
| **Gói GitHub Release (`v1.0.0`)** | `9` tệp (`1.65 MB`), gồm `release-ai-hub.yml` nén tay `advanced` overlay (`17 KB`, thiếu 23 skills/tools) và `sbom.cdx.json`/`SHA256SUMS.txt` chưa gắn số phiên bản | Chuẩn hóa thành bộ **`10` tệp gắn phiên bản tái lập bit-for-bit (`< 3 MB`)** biên dịch trực tiếp qua `kas_dist_compiler.py` + `build_release_assets.py` + OIDC SLSA Attestation (`WP-1.6`, Mục 24.4). |

### 2.2. Bản Đồ Xóa Sạch `251` Tham Chiếu `sc.*` (Thực Thi Ngay Ở `v1.1.0`)

| Phân loại | Số lượng | Danh sách thuộc tính & Tệp chịu tác động chính | Hành động kỹ thuật ở `WP-1.1` |
| --- | ---: | --- | --- |
| **Hằng số bất biến** | `162` (`64.5%`) | `FOLDER_MIME` (81), `TONG_QUAN_FOLDER` (31), `SHORTCUT_MIME` (14), `GOOGLE_NATIVE_MIMES` (7), `QUARANTINE_FOLDER` (6), `NAMING_PRESETS` (5), `CATALOG_NAMING_PROFILES` (4), `SHEET_MIME` (4), `DANH_SACH_FOLDER` (3), `SEVERITY_ORDER` (2), `ACRONYMS_UPPER` (2), `KIEM_TRA_FOLDER` (1), `APP_NAME` (1), `APP_SHORT` (1) | Chuyển sang mô-đun thuần hằng `src/karius_academic_system/core/constants.py` (`Final[str]`, `frozenset`, `MappingProxyType`). |
| **Biến toàn cục khả biến** | `89` (`35.5%`) | `ROOT_NAME` (55), `ROOT_ID` (20), `CONFIG` (10), `VAULT_SOURCE_KIND` (2), `VAULT_ROOT` (1), `VAULT_SLUG` (1) tại: `ops/inspector.py` (34), `ops/ingestor.py` (32), `ops/indexer.py` (30), `ops/transfer.py` (24), `ops/dedup.py` (23), `cli/commands/vault_cmds.py` (20), `ops/auditor.py` (20), `ops/reporter.py` (17), `ops/explorer.py` (14) | Truyền tường minh `ctx: VaultContext` (bất biến); thêm quy tắc AST vào `verify_security_gate.py` cấm truy cập biến toàn cục khả biến. |

---

## 3. Bốn Làn Sóng Công Nghệ SOTA 2025–2026 & Nguyên Tắc Tiếp Thu

1. **Single-File Associative GraphRAG (`SQLite + sqlite-vec + HippoRAG 2`, ICML 2025):** Khác với HippoRAG 1 (dễ suy giảm độ chính xác trên truy vấn sự kiện đơn giản), **HippoRAG 2** hợp nhất đồng thời **Passage Nodes** (đoạn văn dày đặc) và **Phrase/Triple Nodes** (thực thể thưa) trong cùng 1 đồ thị SQLite nối bằng 3 loại cạnh (`contains`, `triple`, và cạnh đồng nghĩa `synonym` theo ngưỡng cosine), kết hợp lọc **Recognition Memory** loại bỏ hạt giống thực thể nhiễu trước khi chạy **Personalized PageRank ($\alpha = 0.15$)** và chấm lại bằng vector lượng tử hóa `int8` (nhỏ hơn 4x) / `binary` (nhỏ hơn 32x) -> `float32` exact rescore.
2. **Mô Hình Tài Liệu & Giọng Nói Đa Ngôn Ngữ Giấy Phép MIT/Apache-2.0 (`Granite-Docling-258M`, `UniMERNet`, `Whisper large-v3-turbo`, `PhoWhisper`, `SenseVoice/FunASR`):**
   - **`Granite-Docling-258M` (IBM, MIT License):** Mô hình VLM hiểu tài liệu siêu nhỏ gọn `258M` tham số, chạy được ngay trên CPU/Edge để phân tích bố cục 2 cột, bảng biểu và công thức sang chuỗi có cấu trúc thay thế chuỗi OCR rời rạc.
   - **Hệ động cơ ASR Đa ngôn ngữ (`99+` ngôn ngữ) & Đa thể loại:** Kết hợp **`faster-whisper` `large-v3-turbo` INT8 (MIT)** làm nền phổ quát hỗ trợ `99+` ngôn ngữ, tự nhận diện ngôn ngữ từng phân đoạn (`language="auto"`) và **chuyển mã trong câu / liên đoạn (code-switching)**; bổ sung adapter chuyên sâu **`PhoWhisper` (VinAI, MIT)** cho tiếng Việt đa vùng miền & tư liệu truyền miệng, cùng tùy chọn **`SenseVoice` / `FunASR` (MIT/Apache-2.0)** cho âm thanh Đông Á (`zh`/`ja`/`ko`/`yue`) tốc độ cao, thích ứng theo **`6` hồ sơ thể loại học thuật (`AudioGenreProfile`)** thay vì chỉ chế độ độc thoại đơn ngữ.
   - **`UniMERNet` (OpenDataLab, MIT/Apache-2.0):** Chuyên trị vùng ảnh công thức scan mờ/viết tay phức tạp. Tuyệt đối tránh `MinerU`/`PyMuPDF` (AGPL) và `Surya`/`Texify` (GPLv3).
   - Toàn bộ các mô hình trên chỉ tích hợp dạng **optional adapter nạp lười**, giữ lõi cài mặc định nhẹ `0` phụ thuộc nặng.
3. **MCP `2026-07-28` Cộng Tác Hai Chiều (`Progressive Discovery`, `Sampling`, `Elicitation`, `MCP Apps ui://`, `OAuth 2.1 RFC 9728/8707`):** Tiết kiệm `-92.5%` token khởi động (`3,070 B`), chuẩn hóa hộp thoại xác nhận `elicitation/create` cho thao tác ghi hàng loạt, gọi ngược LLM chủ nhà qua `sampling/createMessage`, trả về giao diện sidecar hộp cát chuẩn `ui://` (`mimeType: "text/html+mcp"`), và bảo vệ cổng nhóm bằng OAuth 2.1 chuẩn **RFC 9728** (`/.well-known/oauth-protected-resource`) + **RFC 8707** (`resource` indicator chống tấn công confused-deputy token replay) thuần stdlib Python (0 FastAPI/uvicorn).
4. **Trí Nhớ Tự Tiến Hóa (`Evo-Memory`) & Đồng Bộ `HLC + Merkle-DAG` Kháng Nhiễm Độc (`OWASP Agentic AI Top 10`):** Đối chiếu trực tiếp với rủi ro **ASI06 (Memory & Context Poisoning)** của OWASP Agentic AI Top 10 (2025–2026): kết hợp **Hybrid Logical Clock (HLC `(pt_ms, logical_counter, node_id)`)** cho thứ tự nhân quả trên siêu dữ liệu + **Merkle Tree SHA-256** phát hiện sai lệch nhánh + cờ cách ly kiểm dịch (`is_poisoned_flag`) + giữ cả hai bản `.conflict-<host>.md` cho văn bản tri thức.

---

## 4. Lộ Trình 4 Chặng, Bản Đồ 7-Layer DAG & Ma Trận Tương Thích Ngược

### 4.1. Sơ Đồ Tiến Hóa 4 Chặng (`v1.0.0 -> v2.0.0`)

```mermaid
flowchart LR
    V10["v1.0.0 Genesis (Hien tai · 3 Tru cot + 7-Layer DAG + OMML + Translator + Visuals + Experience Store)"]
    V11["v1.1.0 · Thang 1-2 (0 mutable sc.* + PyPI/uvx + Zotero + 6-Genre Audio + 8-Genre I/O + Preflight Quiz + Token Optimizer + Web W0/W1)"]
    V12["v1.2.0 · Thang 3-5 (OMML+ + Granite-Docling/UniMERNet + TM + Slide-Align + 16 Outputs + Web W2 Playwright JS + OpenAlex + DocBench Real)"]
    V13["v1.3.0 · Thang 6-10 (HippoRAG 2 kg_triples + Late-Interaction Rerank + Merkle-DAG Sync + Evo-Memory + Obsidian Bases/Canvas)"]
    V20["v2.0.0 · Thang 12-18 (4 Read-Only MCP Apps Sidecars + OAuth 2.1 Team Gateway + Plugin API v2.2 + CC<=12 / <=600L)"]

    V10 --> V11 --> V12 --> V13 --> V20
```

### 4.2. Ánh Xạ Toàn Bộ Mô-Đun Tương Lai Vào Kiến Trúc 7-Layer DAG (`L0..L6`)

```mermaid
flowchart TB
    L6["L6 · Hub & Ecosystem: OAuth 2.1 Opt-In (v2.0) | PyPI OIDC & Plugin SDK Template (v1.1) | SSOT v1.1..v2.0"]
    L5["L5 · Interface: MCP Progressive/compact + Elicitation + Sampling + kas_web_research (v1.1) | 4 Read-Only MCP Apps Sidecars (v2.0) | Dynamic kas://experience/context (v1.3)"]
    L4["L4 · Domain Ops & RAG: zotero_bridge + ai/token_budget.py 8-Layer FinOps (v1.1) | OpenAlex Citation Graph (v1.2) | HippoRAG 2 kg_triples + Late-Interaction Rerank (v1.3) | merkle_sync + Evo-Memory (v1.3)"]
    L3["L3 · Studio Engines: genres.py 8 Genres + preflight.py + video_ingestor + audio/profiles.py + web/{browser,scholar_search}.py (v1.1) | OMML+ & Granite-Docling/UniMERNet + TM + Web W2 Playwright + 16-Format Builders & QA (v1.2)"]
    L2["L2 · Persistence & Readers: media_segments +lang/genre + web_cache (v1.1) | translation_memory + citation_edges (v1.2) | kg_triples + merkle_nodes + int8 sqlite-vec (v1.3) | Clean schema_v2 (v2.0)"]
    L1["L1 · Core Contracts: core/constants.py + 100% VaultContext DI (v1.1) | Plugin API v2.2 register_mcp_apps (v2.0)"]
    L0["L0 · Foundation: Multilingual 16-Script + Zero-Leak Redaction + Fuzz-Hardened IPI/NFC Guards (v1.1)"]

    L6 --> L5 --> L4 --> L3 --> L2 --> L1 --> L0
    L5 --> L3
    L4 --> L2
    L3 --> L1
```

### 4.3. Ma Trận Tiến Hóa Hợp Đồng Không Đứt Gãy (Zero-Breaking Evolution Matrix)

| Hợp đồng | `v1.0.0` | `v1.1.0` | `v1.2.0` | `v1.3.0` | `v2.0.0` |
| --- | --- | --- | --- | --- | --- |
| **SQLite (`kas.db`)** | `schema_v1` (`54` bảng) | Additive: `+5` cột đa ngôn ngữ/thể loại trên `media_segments` + bảng `web_cache` | Additive: `+translation_memory`, `+citation_edges` | Additive: `+kg_triples`, `+merkle_nodes` (sao lưu `.bak` tự động) | `schema_v2` sạch (ngừng tạo 9 bảng di sản trên kho mới; tự nâng cấp không mất dữ liệu từ `v1.x`) |
| **Canonical IR (`SSOT`)** | `IR 1.0.0` | `IR 1.0.0` | `IR 1.1.0` (`+equation_label`, `+slide_ref`, `+genre_profile`, `+tm_hit`) | `IR 1.2.0` (`+extracted_triples`) | `IR 2.0.0` (bộ nạp đọc ngược 100% `IR 1.x`) |
| **Plugin API** | `v2.1` (`8` hooks) | `v2.1` (+SDK Template) | `v2.1` | `v2.1` | `v2.2` (`+register_mcp_apps`, tương thích hoàn toàn plugin `v2.1`) |
| **MCP `2026+`** | `53` tools (`40.8 KB` / `3.1 KB` prog) | `54 <= 55` tools (`+kas_web_research`), Progressive + `compact` verbosity, `+Sampling`, `+Elicitation` | Giữ `<= 55` tools (mở rộng `action` nội bộ + W2 JS render) | `+kas://experience/context?topic={topic}` | `+4 MCP Apps Sidecars`, `+OAuth 2.1 PKCE opt-in` |
| **Trần Chất Lượng CI** | `LOC <= 850`, `CC <= 18` | `0` mutable `sc.*`, `LOC <= 700` | `LOC <= 700`, `CC <= 15` | `LOC <= 650`, `CC <= 15` | `LOC <= 600`, `CC <= 12`, coverage `>= 85%` |

---

## 5. Định Hướng Kỹ Thuật Chuyên Sâu Theo 6 Trục Chiến Lược

1. **Trục 1 — Kho Dữ Liệu SQLite-First, Zotero 7 EAV Bridge & Đồng Bộ `HLC + Merkle-DAG` (`Trụ cột 1`):**
   - Triệt tiêu `89` biến toàn cục khả biến bằng `core/constants.py` + `VaultContext` (`v1.1`).
   - **Cầu nối Zotero 7 (`ops/zotero_bridge.py`, `v1.1`):** Truy vấn trực tiếp mô hình EAV thật của `zotero.sqlite` (`items`, `itemData`, `itemDataValues`, `fieldsCombined`, `itemCreators`/`creators`, `itemAttachments`, `collections`/`collectionItems`, `tags`/`itemTags`, loại trừ `deletedItems`), giải mã đường dẫn tệp đính kèm `storage:<filename>` -> `<zotero_dir>/storage/<attachment_item.key>/<filename>`. Trên Windows khi Zotero đang giữ khóa ghi độc quyền, tự động rơi an toàn từ URI `?mode=ro&immutable=1` sang bản chụp tạm nguyên tử (`zotero.sqlite` + `-wal`/`-shm`) rồi xóa sạch ngay sau khi đọc.
   - **Lượng tử hóa Vector 2 tầng (`v1.2`):** Lưu song song vector lượng tử hóa bất đối xứng `int8` (`scale`, `zero_point`, giảm `4x` dung lượng) hoặc `1-bit binary` (`np.packbits`, giảm `32x`) phục vụ lọc thô `4x` oversampling -> chấm lại chính xác bằng `float32` (rescore), vận hành thống nhất trên cả `sqlite-vec` lẫn NumPy thuần Python (`p95 < 25 ms` trên `100k` đoạn).
   - **Đồng bộ Đa thiết bị `HLC + Merkle-DAG` (`ops/merkle_sync.py`, `v1.3`):** Dùng đồng hồ logic lai **HLC `(pt_ms, logical_counter, node_id)`** phân giải LWW đơn điệu cho cờ siêu dữ liệu (`is_starred`, `reading_status`), kết hợp giữ nguyên hai bản `.conflict-<host>.md` cho nội dung ghi chú/kinh nghiệm, so khớp nhánh qua cây băm SHA-256 `O(log N)` không cần daemon nền.
2. **Trục 2 — Độ Chính Xác Khoa Học Cấp Ấn Phẩm (`Trụ cột 2`):**
   - **Word OOXML OMML v2 chuẩn ISO/IEC 29500-1 (`v1.2`):** Biểu diễn phương trình nhiều dòng (`\begin{align}`, `\begin{cases}`) bằng `<m:eqArr>` + `<m:eqArrPr>` (`m:val="r"|"l"|"c"`); đánh số phương trình căn lề phải chuẩn xuất bản bằng **bảng Word 1 hàng 3 cột không viền (`w:tbl`, tỷ lệ `17% / 70% / 13%`, cột phải `<w:jc w:val="right"/>` kèm `<w:bookmarkStart>` cho `\eqref`)** để hiển thị đồng nhất trên cả Microsoft Word lẫn LibreOffice Writer; mở rộng Dirac bra-ket, tensor, kiểm tra thứ nguyên SI và cân bằng hóa học tùy chọn qua `sympy` (BSD-3).
   - **Adapter OCR / Tài liệu Giấy phép MIT/Apache (`v1.2`):** Tích hợp nạp lười **`Granite-Docling-258M` (MIT)** cho PDF khoa học 2 cột/bảng phức tạp và **`UniMERNet` (MIT/Apache-2.0)** cho ảnh cắt công thức scan/viết tay.
   - **Bộ nhớ Dịch thuật & Ngữ cảnh Liên đoạn (`v1.2`):** Bảng `translation_memory` (SQLite) khóa theo `(source_sha256, src_lang, dst_lang, glossary_hash)` tái dùng O(1) kết hợp cửa sổ thuật ngữ liên đoạn.
   - **Gỡ băng Âm thanh Học thuật Đa ngôn ngữ (`99+` ngôn ngữ) & 6 Thể loại (`v1.1`–`v1.2`):** Tách mô-đun **`studio/audio/profiles.py`** thay thế cờ nhị phân `lecture_mode` bằng **`6` hồ sơ thể loại chuẩn hóa (`lecture`, `seminar_qa`, `interview_fieldwork`, `conference_panel`, `podcast_audiobook`, `oral_history_archival`)**; hỗ trợ **`faster-whisper` `large-v3-turbo` INT8 (MIT)** (`99+` ngôn ngữ, `language="auto"` từng phân đoạn, chuyển mã code-switching bơm `AcademicGlossary` + `PersonalLexicon`), tùy chọn **`PhoWhisper` (MIT)** cho tiếng Việt chuyên sâu và **`SenseVoice`/`FunASR` (MIT/Apache-2.0)** cho CJK; nối trực tiếp sang `translator.py` xuất **biên bản song ngữ & phụ đề kép `.srt`/`.vtt`**, khớp slide PDF/PPTX (`align_slides_to_transcript()`), diarization thần kinh tùy chọn (`pyannote.audio`, MIT), phục chế băng tư liệu FFmpeg (`highpass/lowpass/afftdn/loudnorm` + chống lặp ảo giác) và ẩn danh PII điền dã (`--anonymize-pii`).
   - **Phương tiện Học thuật Mở rộng (`v1.2`–`v1.3`):** Mở rộng lên `7` sơ đồ Mermaid+SVG và `10` biểu đồ khoa học thuần SVG/PNG.
   - **Đường ống Đầu vào – Đầu ra Toàn diện & Duyệt Web Học thuật 3 Tầng (`v1.1`–`v1.2`, chi tiết Mục 11):** Đóng sạch mọi khoảng trống định dạng trên `v1.0.0` (Video `.mp4/.mkv/.webm`, OpenDocument `.odt/.ods/.odp`, Jupyter `.ipynb`, LaTeX/JATS/TEI, Ebook/OLE di sản `.djvu/.mobi/.fb2/.doc`, định tuyến PDF cấp từng trang, giải nén hộp cát `.zip`) qua **8 Thể loại Nội dung (`ContentGenreProfile`)** + **Cơ chế Trắc nghiệm Tiền xử lý (`preflight.py`)** + **Kiến trúc Duyệt Web Học thuật 3 tầng (`W0` stdlib + `llms.txt`/`robots.txt`/`web_cache`, `W1` API học thuật mở OpenAlex/arXiv/Crossref/Europe PMC/Wikipedia, `W2` tùy chọn `playwright` Apache-2.0 cho trang JS/SPA, đọc-chỉ chống Redirect-SSRF & Hidden-DOM IPI)** -> hội tụ về `CanonicalDocument` -> xuất song song **16 định dạng đầu ra** kèm `verify_*`.
3. **Trục 3 — Đồ Thị Suy Luận HippoRAG 2 & Mạng Trích Dẫn OpenAlex (`Trụ cột 3`):**
   - **Mạng Trích dẫn Mở Cục Bộ (`v1.2`):** Gọi **OpenAlex Works API** theo lô tối đa **50 DOI/request** qua bộ lọc nối `filter=doi:https://doi.org/d1|https://doi.org/d2&per-page=50` kèm header Polite Pool tùy chọn (`mailto:<opt_in>`), lưu đệm `openalex_id`, `cited_by_count`, `referenced_works` vào `citation_edges` -> tính đồng trích dẫn, phát hiện bài báo nền tảng còn thiếu và xuất thẳng **Literature Review Matrix** sang `studio/visuals/tables.py`.
   - **HippoRAG 2 Trên SQLite (`v1.3`):** Triển khai đúng 4 trụ cột của bài báo ICML 2025: (a) Đồ thị hợp nhất **Passage Nodes (`doc_chunks`) + Phrase Nodes (`kg_triples`)**; (b) 3 loại cạnh (`contains`, `triple`, `synonym` theo ngưỡng cosine `>= 0.82`); (c) Lọc hạt giống **Recognition Memory** loại thực thể nhiễu; (d) PPR ($\alpha = 0.15$) + rescore đoạn văn, cộng xếp hạng lại tương tác muộn kiểu ColBERT & đồng bộ 2 chiều Obsidian `.base`/`.canvas`.
4. **Trục 4 — Giao Thức MCP `2026-07-28` Hai Chiều, Kiến Trúc Tối Ưu Token 8 Lớp & 4 MCP Apps Sidecars:**
   - Bật Progressive Discovery (`3,070 B`, `-92.5%`), chế độ phản hồi nén **`verbosity="compact"`** (handle/URI thay vì đổ nguyên văn), đọc ngữ cảnh 3 tầng Zoom-In (`max_context_tokens`), **`ai/token_budget.py`** (`TokenLedger` + circuit breaker `--max-tokens`/`--offline-only`), `kas_web_research` (`54 <= 55` tools), `elicitation/create` và `sampling/createMessage` (`v1.1`, chi tiết Mục 22).
   - Xây 4 **MCP Apps Read-Only Sidecars** trả về chuẩn `{"type": "resource", "resource": {"uri": "ui://kas/<app>.html", "mimeType": "text/html+mcp"}}` + `_meta.ui.resourceUri` (tĩnh thuần 0 RCE) và cổng đội nhóm **OAuth 2.1 + PKCE (`S256`) + RFC 9728 + RFC 8707** thuần stdlib (`v2.0`).
5. **Trục 5 — Kho Kinh Nghiệm Tự Tiến Hóa Kháng Nhiễm Độc (`ops/experience_store.py`):**
   - Chưng cất tự động các sửa lỗi đã xác nhận từ `faithful_cleaner`, `translator`, `KAS-VN-DocBench` thành bản ghi `draft` chờ người dùng duyệt, tính điểm tin cậy `confidence`, gắn cờ cách ly `is_poisoned_flag` phòng vệ **OWASP ASI06** (`v1.1`–`v1.2`), đồng bộ `HLC + Merkle-DAG` O(log N) và cấp ngữ cảnh động `kas://experience/context?topic=...` (`v1.3`).
6. **Trục 6 — Siết Chuẩn Mã Sạch & Chuỗi Cung Ứng PyPI / Plugin SDK:**
   - Xuất bản tự động lên PyPI qua GitHub OIDC Trusted Publishing kèm CycloneDX SBOM (`pip install` / `uvx`), phát hành Plugin SDK Template và siết một chiều trần `LOC`/`CC`/fuzzing qua từng bản phát hành.

---

## 6. Đặc Tả Luồng Tương Tác Chuẩn Bằng Sơ Đồ Tuần Tự

### 6.1. Luồng MCP `2026+` Hai Chiều (Trắc Nghiệm Tiền Xử Lý, Sampling & Elicitation Kèm Rơi An Toàn)

```mermaid
sequenceDiagram
    participant User as Nguoi dung
    participant Host as AI Host (Antigravity / Claude / Cursor)
    participant MCP as KAS MCP Server (L5)
    participant Preflight as Preflight Quiz Engine (L3)
    participant Engine as Pipeline / Translator / Dedup (L3-L4)
    participant DB as SQLite WAL (L2)

    Host->>MCP: tools/call kas_studio_pipeline (path, preflight_only=true hoac chua du tham so)
    MCP->>Preflight: Probe <150ms (magic-bytes, so trang/thoi luong, doan Genre/Lang, uoc tinh token)
    Preflight-->>MCP: PreflightQuestionnaire (2-5 cau trac nghiem khoa enum + phuong an De xuat)
    alt Client ho tro MCP Elicitation
        MCP->>Host: elicitation/create (Flat JSON Schema 2-5 cau hoi + mac dinh an toan)
        Host->>User: Hien hop thoai trac nghiem chuan
        User-->>Host: Chon phuong an hoac xac nhan De xuat
        Host-->>MCP: action="accept" + content (PreflightAnswers)
    else Client dung Choice UI rieng / Chat
        MCP-->>Host: Tra PreflightQuestionnaire JSON (de Host goi ask_question hoac hoi 1A/2B/3A,C)
        Host->>User: Hien the trac nghiem 1 luot duy nhat
        User-->>Host: Chon nhanh (vd: "1A 2D 3A,B" hoac "OK")
        Host->>MCP: tools/call kas_studio_pipeline (path, preflight_answers={...})
    end
    MCP->>Engine: Bien dich PreflightAnswers -> PipelineOptions & thuc thi

    Host->>MCP: tools/call kas_studio_translate (path, dst_lang="vi", backend="host_ai", use_tm=true)
    MCP->>Engine: Tach Canonical IR + Khoa Cong thuc/Code/Bang + Tra translation_memory
    alt Client ho tro MCP Sampling
        MCP->>Host: sampling/createMessage (untrusted_vault_data + AcademicGlossary + max_tokens)
        Host-->>MCP: Cac doan van da dich
        MCP->>Engine: Lap ghep IR + Chay TranslationQA + Luu translation_memory
        MCP-->>Host: Ket qua hoan chinh (DOCX OMML / HTML5 MathML + QA Score)
    else Client khong ho tro Sampling
        MCP-->>Host: Tra TranslationPacket JSON (2-step fallback tuong thich 100%)
    end

    Host->>MCP: tools/call kas_dedup_quarantine (batch_size=25, dry_run=false)
    alt Client ho tro MCP Elicitation
        MCP->>Host: elicitation/create (Danh sach 25 tep + SHA-256 + Kich thuoc)
        Host->>User: Hien hop thoai xac nhan chuan
        User-->>Host: Phe duyet
        Host-->>MCP: action="accept"
        MCP->>DB: Chuyen vao .kas_quarantine + Ghi Undo Journal + O(1) Delta
    else Client khong ho tro Elicitation
        MCP-->>Host: Tu dong ha ve dry_run=true + Bao cao xem truoc an toan
    end
```

### 6.2. Luồng Truy Hồi Liên Kết Đa Bước HippoRAG 2 (`v1.3.0`)

```mermaid
sequenceDiagram
    participant Query as Truy van Hoc thuat / Cong thuc
    participant Lex as FTS5 (16-Script + Formula Dual-Index)
    participant Vec as sqlite-vec (int8 Quantized Vectors)
    participant PPR as Two-Tier SQLite PPR (Docs + kg_triples)
    participant Rerank as Late-Interaction Reranker

    Query->>Lex: Tim tu khoa NFC + Ky hieu LaTeX/Unicode
    Query->>Vec: Tim KNN tren chunk_vectors_v2
    Lex-->>PPR: Top Seed Chunks & Seed Entities
    Vec-->>PPR: Top Semantic Seed Chunks
    PPR->>PPR: Lan truyen PageRank tren Do thi 2 tang (Documents/Citations/Notes <-> kg_triples)
    PPR-->>Rerank: Top-K Ung vien Da buoc (kem duong dan suy luan)
    Rerank-->>Query: Ket qua xep hang chinh xac + Provenance + <untrusted_vault_data>
```

### 6.3. Luồng Đồng Bộ Đa Thiết Bị Merkle-DAG & Chống Nhiễm Độc Kinh Nghiệm (`v1.3.0`)

```mermaid
sequenceDiagram
    participant DevA as Thiet bi A (ExperienceStore / Vault)
    participant Gate as ExperienceSanitizer (Zero-Leak + IPI Guard)
    participant Cloud as Backend Dam may (Drive / S3 / R2 / WebDAV)
    participant DevB as Thiet bi B (Local FTS5 Cache Ngoai Cloud)

    DevA->>DevA: Tinh Merkle Root & Subtree Hashes (SHA-256)
    DevA->>Cloud: Tai manifest Merkle Root tu xa
    Cloud-->>DevA: So khop nhanh khac biet O(log N)
    DevA->>Gate: Quet Secret + Duong dan Ca nhan + Mau IPI tren nhanh thay doi
    Gate-->>Cloud: Day cac tep Markdown+YAML da lam sach
    DevB->>Cloud: Kiem tra Merkle Diff & keo nhanh moi ve
    Cloud->>Gate: Quet lai Zero-Leak + IPI truoc khi ghi dia Thiet bi B
    alt Xung dot sua dong thoi tren cung ID
        Gate-->>DevB: Ghi <id>.conflict-<host>.md (0 mat du lieu)
    else Khong xung dot
        Gate-->>DevB: Cap nhat nguyen tu (.tmp -> os.replace) + Cap nhat FTS5 cuc bo O(1)
    end
```

---

## 7. Đặc Tả Hợp Đồng Giao Diện Python (`Protocols` & Chữ Ký API)

Các giao diện mở rộng từ `v1.1` đến `v2.0` được cố định bằng kiểu tĩnh nghiêm ngặt (`mypy` 0 lỗi) để các gói công việc triển khai độc lập mà không xung đột:

```python
# 1. [v1.1.0] ops/zotero_bridge.py (L4)
@dataclass(frozen=True)
class ZoteroImportOptions:
    zotero_db_path: Path
    collection_filter: tuple[str, ...] = ()
    attachment_mode: Literal["link_metadata", "copy_into_vault"] = "link_metadata"
    dry_run: bool = True

def import_zotero_library(ctx: VaultContext, opts: ZoteroImportOptions) -> dict[str, Any]: ...

# 2. [v1.2.0] studio/core/formulas.py (L3) — Kiểm định thứ nguyên SI & tham chiếu chéo
@dataclass(frozen=True)
class DimensionalCheckResult:
    consistent: bool
    lhs_dimension: str
    rhs_dimension: str
    warnings: tuple[str, ...] = ()

def check_si_dimensions(latex: str) -> DimensionalCheckResult: ...
def resolve_equation_xrefs(doc: CanonicalDocument) -> CanonicalDocument: ...

# 3. [v1.1.0 -> v1.2.0] studio/audio/{profiles,transcriber,slide_align}.py (L3) — Đa ngôn ngữ, 6 thể loại & Khớp Slide
AudioGenre = Literal[
    "lecture",               # Bai giang 1 dien gia + khoa cong thuc + khop slide
    "seminar_qa",            # Hoi thao / bao ve luan van + phan tach vai tro & khoi Q&A
    "interview_fieldwork",   # Phong van dinh tinh nguyen van (verbatim) + an danh PII
    "conference_panel",      # Toa dam quoc te da ngon ngu / chuyen ma + phu de song ngu
    "podcast_audiobook",     # Podcast khoa hoc / sach noi + gop doan van xuoi & phan chuong
    "oral_history_archival", # Tu lieu truyen mieng / bang cu + phuc che FFmpeg + co needs_review
]

@dataclass(frozen=True)
class AudioGenreProfile:
    genre: AudioGenre
    language: str = "auto"                  # "auto" (99+ ngon ngu) hoac ma ISO-639-1 ("vi","en","ja"...)
    code_switching: bool = True             # Cho phep chuyen ma trong cau / lien doan
    per_segment_lang_detect: bool = False   # Bat mac dinh cho conference_panel
    diarize_mode: Literal["single_lock", "neural_or_heuristic", "interviewer_informant", "host_guest"] = "single_lock"
    vad_min_silence_ms: int = 500
    verbatim: bool = False                  # True: giu nguyen tu dem/ngap ngung (dinh tinh/luu tru)
    anonymize_pii: bool = False             # True: ap foundation/redaction.py -> [INFORMANT_01]
    restore_archival_audio: bool = False    # True: FFmpeg highpass/lowpass/afftdn + anti-hallucination
    chunk_prose_paragraphs: bool = False    # True: gop dong ASR vun thanh doan van xuoi mach lac
    low_confidence_threshold: float = 0.65  # Gan [khong ro HH:MM:SS] & needs_review=1 khi duoi nguong
    translate_to: str = ""                  # Ma ngon ngu dich tu dong qua studio/core/translator.py
    dual_subtitles: bool = False            # Xuat phu de song ngu .srt/.vtt

AUDIO_GENRE_PROFILES: Mapping[AudioGenre, AudioGenreProfile]

def transcribe_audio_with_profile(
    source_path: Path,
    profile: AudioGenreProfile,
    *,
    engine: str = "auto",
    slides_path: Path | None = None,
    glossary_path: Path | None = None,
) -> tuple[CanonicalDocument, TranscriptionResult]: ...

@dataclass(frozen=True)
class SlideAlignment:
    segment_idx: int
    start_sec: float
    end_sec: float
    slide_number: int
    slide_title: str
    similarity: float

def align_slides_to_transcript(
    slides_doc: CanonicalDocument,
    segments: Sequence[TranscriptSegment],
    *,
    min_similarity: float = 0.35,
) -> list[SlideAlignment]: ...

# 3b. [v1.1.0 -> v1.2.0] studio/core/genres.py & studio/ingestors/video_ingestor.py (L3) — 8 Thể loại Nội dung, Video & Kiểm định Đầu ra
ContentGenre = Literal[
    "stem_paper_thesis",            # Bai bao STEM, luan van 2 cot, cong thuc OMML, bang APA/IEEE
    "humanities_monograph",         # Chuyen khao Nhan van, Han-Viet, chu thich day dac, bao tang
    "textbook_courseware",          # Giao trinh, slide bai giang, hop Dinh nghia/Vi du
    "legal_administrative",         # Luat/Nghi dinh 30 VN: giu tuyet doi Chuong/Muc/Dieu/Khoan/Diem
    "literary_archival_poetry",     # Van hoc, tho ca, thu tin EML, ban thao viet tay HTR (giu ngat dong)
    "tabular_dataset_report",       # Bang tinh XLSX/ODS/CSV, so lieu thuc nghiem/tai chinh
    "code_notebook_spec",           # Ma nguon, Jupyter .ipynb, tai lieu API/RFC (khoa khong dich code)
    "multimedia_transcript_dossier",# Am thanh 6 the loai, video co keyframe slide, phu de, goi web/ZIP
]

@dataclass(frozen=True)
class ContentGenreProfile:
    genre: ContentGenre
    preserve_hard_linebreaks: bool = False
    archival_diplomatic: bool = False
    protect_formulas_strict: bool = True
    protect_code_blocks_strict: bool = True
    bind_footnotes_strict: bool = True
    preserve_legal_hierarchy: bool = False
    default_docx_preset: str = "academic_vn"
    default_latex_template: str = "article_vn"
    anonymize_pii_default: bool = False

CONTENT_GENRE_PROFILES: Mapping[ContentGenre, ContentGenreProfile]

def classify_content_genre(doc: CanonicalDocument, *, source_kind: str = "") -> ContentGenre: ...

def ingest_video_to_canonical(
    video_path: Path,
    *,
    audio_profile: AudioGenreProfile,
    extract_slide_keyframes: bool = True,
    scene_threshold: float = 0.32,
    time_roi: TimeROI | None = None,
) -> tuple[CanonicalDocument, dict[str, Any]]: ...

def verify_output_artifact(path: Path, *, fmt: str = "auto") -> dict[str, Any]: ...

# 3c. [v1.1.0] studio/core/preflight.py (L3) — Cơ chế Tạo Câu Hỏi Trắc Nghiệm Tiền Xử Lý
@dataclass(frozen=True)
class QuestionOption:
    option_id: str                  # Khoa enum cung (khong bao gio sinh dong tu noi dung tep)
    label: str
    description: str = ""
    recommended: bool = False       # Cam dat True cho allow_cloud_egress=True hoac dry_run=False

@dataclass(frozen=True)
class PreflightQuestion:
    question_id: str                # "content_genre" | "audio_genre" | "lang_translate" | "output_formats" | "engine_tier" | "privacy_post"
    prompt: str
    multi_select: bool
    options: tuple[QuestionOption, ...]
    default_ids: tuple[str, ...]
    skippable_if_set: tuple[str, ...] = ()

@dataclass(frozen=True)
class PreflightQuestionnaire:
    probe_summary: Mapping[str, Any]
    detected_kind: str
    predicted_genre: str
    confidence: float
    estimated_duration_sec: float
    estimated_tokens: int
    questions: tuple[PreflightQuestion, ...]  # Tran cung <= 5 cau hoi / 1 luot duy nhat
    auto_skipped: tuple[str, ...] = ()
    suggested_profile: str = ""

def build_preflight_questionnaire(
    source: Path | str,
    *,
    explicit_args: Mapping[str, Any] | None = None,
    saved_profile: str = "",
) -> PreflightQuestionnaire: ...

def questionnaire_to_mcp_elicitation_schema(q: PreflightQuestionnaire) -> dict[str, Any]: ...

def compile_answers_to_pipeline_options(
    q: PreflightQuestionnaire,
    answers: Mapping[str, str | Sequence[str]],
) -> dict[str, Any]: ...

# 3d. [v1.1.0 -> v1.2.0] studio/ingestors/web/{browser,scholar_search}.py (L3) — Duyệt Web 3 Tầng An Toàn
@dataclass(frozen=True)
class WebBrowseOptions:
    render_mode: Literal["auto", "static_only", "js_playwright"] = "auto"
    respect_robots_txt: bool = True
    prefer_llms_txt: bool = True
    strip_hidden_dom_ipi: bool = True       # Loai bo display:none / opacity:0 / font-size:0
    max_redirects: int = 5                  # Kiem tra lai IP/SSRF o moi buoc redirect
    max_depth: int = 2
    max_tokens: int = 2000                  # Cat gon Markdown chiet xuat theo ngan sach token
    focus_query: str = ""                   # Chi trich doan khop tu khoa de tiet kiem 85-95% token
    use_cache: bool = True
    cache_ttl_sec: int = 86400
    allow_domains: tuple[str, ...] = ()
    deny_domains: tuple[str, ...] = ()
    save_archival_snapshot: bool = False    # Luu MHTML/HTML kem SHA-256 chong link rot

@dataclass(frozen=True)
class WebPageOutline:
    canonical_url: str
    title: str
    fetched_via: Literal["cache", "llms_txt", "static_w0", "open_api_w1", "playwright_w2"]
    token_count: int
    sections: tuple[dict[str, Any], ...]    # [{section_id, heading, approx_tokens, preview}]
    numbered_links: tuple[dict[str, str], ...]  # [{id: "L1", text, url}]
    equations_count: int = 0
    ipi_flagged: bool = False

def browse_web_page(
    url: str,
    opts: WebBrowseOptions = WebBrowseOptions(),
    *,
    action: Literal["outline", "read_section", "follow_link", "search_in_page", "save_to_vault"] = "outline",
    section_id: str = "",
    link_id: str = "",
) -> dict[str, Any]: ...

def search_academic_web(
    query: str,
    *,
    providers: Sequence[Literal["openalex", "arxiv", "crossref", "europepmc", "wikipedia"]] = ("openalex", "arxiv"),
    limit: int = 10,
    allow_web_egress: bool = False,
) -> list[dict[str, Any]]: ...

# 3e. [v1.1.0] ai/token_budget.py (L4/L5) — Bộ Tối Ưu & Kế Toán Ngân Sách Token 8 Lớp
@dataclass(frozen=True)
class TokenBudgetPolicy:
    verbosity: Literal["compact", "standard", "full"] = "compact"
    max_context_tokens: int = 4000
    max_tool_output_tokens: int = 1200
    max_session_tokens: int = 0             # 0 = khong khoa cung; >0 = bat Circuit Breaker
    offline_only: bool = False
    prefix_stable_ordering: bool = True

def estimate_tokens(text: str, *, script_hint: str = "auto") -> int: ...

def compress_tool_payload(
    payload: Mapping[str, Any],
    policy: TokenBudgetPolicy,
    *,
    resource_uri_prefix: str = "",
) -> dict[str, Any]: ...

# 4. [v1.3.0] ops/kg/triples.py (L4) — Bộ ba thực thể HippoRAG 2
@dataclass(frozen=True)
class AcademicTriple:
    head_entity: str
    head_type: str
    relation: str
    tail_entity: str
    tail_type: str
    doc_uid: str
    chunk_id: int | None = None
    confidence: float = 0.85

def two_tier_hipporag_ppr(
    db: StorageDB,
    *,
    seed_doc_weights: Mapping[str, float],
    seed_entity_weights: Mapping[str, float],
    damping: float = 0.85,
    max_iter: int = 25,
) -> dict[str, float]: ...

# 5. [v1.3.0] ops/merkle_sync.py (L4) — Đồng bộ cây Merkle-DAG
@dataclass(frozen=True)
class MerkleDiff:
    scope: str
    local_only: tuple[str, ...]
    remote_only: tuple[str, ...]
    modified_local: tuple[str, ...]
    modified_remote: tuple[str, ...]
    conflicts: tuple[str, ...]

def compute_merkle_root(entries: Mapping[str, str]) -> str: ...

# 6. [v2.0.0] core/plugins.py (L1) — Plugin API v2.2 Read-Only MCP Apps
@dataclass(frozen=True)
class McpAppDescriptor:
    app_uri: str           # vi du: "ui://kas/kg-explorer"
    title: str
    html_bundle_path: Path # tinh thuan, 0 inline script, CSP khoa chat
    read_only: bool = True

class KasPlugin:  # mo rong tuong thich nguoc tren v2.1
    def register_mcp_apps(self) -> list[McpAppDescriptor]:
        return []
```

---

## 8. Đặc Tả Lược Đồ SQLite Mở Rộng (`v1.2 -> v2.0` Additive DDL)

### 8.1. Bốn Bảng Mở Rộng Không Phá Hủy (`v1.2.0` & `v1.3.0`)

```sql
-- [v1.1.0 / v1.2.0] Mở rộng không phá hủy `media_segments` cho gỡ băng đa ngôn ngữ & 6 thể loại
ALTER TABLE media_segments ADD COLUMN detected_language TEXT NOT NULL DEFAULT '';
ALTER TABLE media_segments ADD COLUMN genre_profile TEXT NOT NULL DEFAULT 'lecture';
ALTER TABLE media_segments ADD COLUMN speaker_role TEXT NOT NULL DEFAULT '';
ALTER TABLE media_segments ADD COLUMN confidence REAL NOT NULL DEFAULT 1.0;
ALTER TABLE media_segments ADD COLUMN needs_review INTEGER NOT NULL DEFAULT 0;
CREATE INDEX IF NOT EXISTS idx_media_segments_lang_genre
    ON media_segments(detected_language, genre_profile);
CREATE INDEX IF NOT EXISTS idx_media_segments_review
    ON media_segments(file_id, needs_review);

-- [v1.1.0] Bộ đệm duyệt web cục bộ có ETag, outline & ngân sách token (0 re-fetch / 0 re-parse)
CREATE TABLE IF NOT EXISTS web_cache (
    url_norm TEXT PRIMARY KEY,
    final_url TEXT NOT NULL,
    etag TEXT NOT NULL DEFAULT '',
    last_modified TEXT NOT NULL DEFAULT '',
    content_sha256 TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    fetched_via TEXT NOT NULL DEFAULT 'static_w0',
    outline_json TEXT NOT NULL DEFAULT '[]',
    clean_markdown TEXT NOT NULL DEFAULT '',
    token_count INTEGER NOT NULL DEFAULT 0,
    ipi_flagged INTEGER NOT NULL DEFAULT 0,
    fetched_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_web_cache_expires ON web_cache(expires_at);
CREATE INDEX IF NOT EXISTS idx_web_cache_sha ON web_cache(content_sha256);

-- [v1.2.0] Bộ nhớ dịch thuật bảo toàn cấu trúc (tái dùng đoạn dịch đã duyệt O(1))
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

-- [v1.2.0] Đồ thị trích dẫn học thuật mở cục bộ (OpenAlex / CrossRef / Zotero)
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

-- [v1.3.0] Đồ thị thực thể-quan hệ & cạnh đồng nghĩa chuẩn HippoRAG 2 (ICML 2025)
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

CREATE TABLE IF NOT EXISTS kg_entity_synonyms (
    entity_a TEXT NOT NULL,
    entity_b TEXT NOT NULL,
    cosine_sim REAL NOT NULL,
    space_id TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (entity_a, entity_b, space_id)
);

-- [v1.3.0] Cây băm Merkle-DAG kết hợp HLC & cờ cách ly chống nhiễm độc ASI06
CREATE TABLE IF NOT EXISTS merkle_nodes (
    scope TEXT NOT NULL,
    node_path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    hlc_pt_ms INTEGER NOT NULL DEFAULT 0,
    hlc_counter INTEGER NOT NULL DEFAULT 0,
    hlc_node_id TEXT NOT NULL DEFAULT '',
    is_poisoned_flag INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (scope, node_path)
);
CREATE INDEX IF NOT EXISTS idx_merkle_scope_poison ON merkle_nodes(scope, is_poisoned_flag);
```

### 8.2. Quy Tắc Di Trú An Toàn & Thu Hồi Bảng Di Sản Ở `v2.0.0`
- **Trong suốt `v1.1 -> v1.3`:** Chỉ dùng `CREATE TABLE IF NOT EXISTS` / `CREATE INDEX IF NOT EXISTS` và `ALTER TABLE ADD COLUMN` có giá trị `DEFAULT` an toàn; luôn tạo bản sao lưu trực tuyến qua `sqlite3.Connection.backup()` và kiểm tra `PRAGMA integrity_check` trước khi nâng `PRAGMA user_version`.
- **Tại `v2.0.0` (`store/schema_v2.py`):** Các kho tạo mới sẽ ngừng sinh `9` bảng di sản không còn sử dụng (`flashcards`, `flashcard_reviews`, `canvas_boards`, `sync_conflicts`, `sync_oplog`, `sync_peer_watermarks`, `sync_peers`, `sync_runs`, `sync_states`), giảm từ `54` xuống `49` bảng gọn sạch; các kho cũ nâng cấp lên `v2.0.0` **không bị xóa bảng cũ** (giữ nguyên dữ liệu lịch sử nếu có).

---

## 9. Đặc Tả Tiến Hóa Bề Mặt CLI (`25` Lệnh) & MCP (`<= 55` Tools)

Để chống phình bề mặt giao diện, **số lệnh CLI cấp 1 được giữ cố định ở `25` lệnh** và **tổng số công cụ MCP lõi giữ `<= 55` tools** (mở rộng qua lệnh con / tham số `action`):

| Phiên bản | Mở rộng lệnh con CLI (trong 25 lệnh hiện có) | Mở rộng `action` / tham số trong MCP hiện có |
| --- | --- | --- |
| **`v1.1.0`** | `kas vault import-zotero <db_path> [--copy-pdfs] [--dry-run]`<br>`kas studio pipeline\|universal <input> [--content-genre auto\|<8_genres>] [--time-roi <start:end>] [--interactive \| --preflight-json] [--profile <name>] [--save-profile <name>] [--yes] [--max-tokens <n>] [--offline-only]`<br>`kas studio web <url> [--outline-only] [--focus <query>] [--follow-links <n>] [--crawl --max-pages <n>] [--search-academic <query>] [--max-tokens <n>] [--save-vault] [--allow-domains <list>]`<br>`kas studio estimate <input>`<br>`kas studio transcribe --model large-v3-turbo --language auto\|<iso> --genre <6_audio_genres> [--verbatim] [--interactive]`<br>`kas experience drafts [--approve <id> \| --reject <id>]`<br>`kas-connect install --discovery progressive` | `kas_vault_browse`: `+action="import_zotero"`<br>**`kas_web_research`** *(mới, tổng `54 <= 55` tools, miền `digitizer_studio`)*: `action="outline" \| "read_section" \| "follow_link" \| "crawl" \| "search_academic" \| "save_to_vault"` + `focus_query`, `max_tokens`, `allow_web_egress`<br>**Chuẩn chung toàn bộ công cụ đọc/RAG:** `+verbosity="compact"\|"standard"\|"full"`, `+max_context_tokens`, `+reading_stage=1\|2\|3`<br>`kas_studio_pipeline`: `+content_genre`, `+time_roi`, `+preflight_only`, `+preflight_answers`, `+profile`, `+save_profile`, `+max_tokens`, hỗ trợ Video/ODT/IPYNB/TeX/Ebook<br>`kas_studio_transcribe`: `+genre`, `+language="auto"\|<iso>`, `+code_switching`, `+verbatim`, `+preflight_only`, `+preflight_answers`<br>`kas_studio_translate`: `+via_sampling=True`, `+preflight_only`, `+preflight_answers`<br>`kas_experience_manage`: `+action="list_drafts" \| "approve_draft"` |
| **`v1.2.0`** | `kas studio web <url> --render-js [--screenshot] [--save-snapshot]` *(tùy chọn Playwright W2)*<br>`kas studio build\|pipeline --formats docx,pdf,pdf_a,html,md,xlsx,csv,bib,ris,csl_json,pptx,epub,tex,odt,srt,vtt,second_brain`<br>`kas studio transcribe --slides <deck.pdf\|pptx> [--diarize-neural] [--translate-to <iso>] [--dual-subtitles] [--anonymize-pii]`<br>`kas studio translate --use-tm [--verify-tm]`<br>`kas studio formula --check-si`<br>`kas trich-dan enrich-graph --provider openalex [--export-matrix <xlsx>]` | `kas_web_research`: `+render_mode="auto"\|"js_playwright"`, `+save_archival_snapshot`<br>`kas_studio_build_document`: mở rộng đủ `16` định dạng đầu ra (`+xlsx`, `+csv`, `+bib`, `+ris`, `+csl_json`, `+pdf_a`, `+odt`) + kiểm định cấu trúc tự động<br>`kas_studio_transcribe`: `+slides_path`, `+diarize_neural`, `+translate_to`, `+dual_subtitles`, `+anonymize_pii`<br>`kas_studio_formula`: `+action="check_si_dimensions"`<br>`kas_studio_translate`: `+use_tm=True`<br>`kas_studio_visuals`: thêm `sequenceDiagram`, `erDiagram`, `gantt`, `box_plot`, `error_bar`, `stacked_bar`, `forest_plot`<br>`kas_citations_manage`: `+action="enrich_graph" \| "literature_matrix"` |
| **`v1.3.0`** | `kas vault sync-merkle --remote <uri> [--scope all\|meta\|notes]`<br>`kas brain extract-triples [--backend sampling\|ollama]`<br>`kas brain sync-obsidian [--bases] [--canvas]`<br>`kas experience bench-evo` | `kas_brain_systematize`: `+action="extract_triples" \| "sync_obsidian"`<br>`kas_hybrid_search`: `+multi_hop_triples=True`, `+late_interaction=True`<br>MCP Resource Template mới: `kas://experience/context?topic={topic}&limit={limit}` |
| **`v2.0.0`** | `kas mcp --oauth2-team-gateway --host <bind> --issuer <url>` | Đăng ký 4 tài nguyên giao diện `ui://kas/{kg-explorer,bilingual-reviewer,formula-qa,vault-table}` |

---

## 10. Lộ Trình Đa Ngôn Ngữ 16 Hệ Chữ, Công Thức Khoa Học & Phương Tiện

### 10.1. Lộ Trình Ngôn Ngữ Học Chuyên Sâu Theo Nhóm Hệ Chữ

| Nhóm hệ chữ | Trạng thái `v1.0.0` | Nâng cấp chuyên sâu `v1.1 -> v1.3` |
| --- | --- | --- |
| **Tiếng Việt hiện đại, Quốc ngữ cổ & Thuật ngữ Hán–Việt** | Chuẩn hóa NFC, 4 gói `DOMAIN_LEXICON_PACKS`, đặt dấu thanh hiện đại/cổ điển | Bảo toàn chữ Quốc ngữ cổ thế kỷ 17–19 (`ꞗ`, dấu móc cổ) ở chế độ bảo tàng (`archival_diplomatic=True`); bộ phân giải đa nghĩa thuật ngữ Hán–Việt theo chuyên ngành trong `AcademicGlossary`. |
| **CJK (`zh`, `ja`, `ko`) & Abugida không khoảng trắng (`th`, `lo`, `km`, `my`)** | Nhận diện hệ chữ, tách cụm FTS5 cơ bản & font fallback | Tối ưu hóa tách n-gram lai từ vựng học thuật cho FTS5 & `chunker.py` giúp độ phủ tìm kiếm CJK/Thái/Khmer ngang bằng hệ chữ Latin mà không cần thư viện C++ ngoài. |
| **Hệ chữ RTL (`ar`, `he`, `fa`) & Cổ ngữ (`el` Hy Lạp đa âm, `sa` Devanagari/IAST, `ru`)** | Nhận diện hệ chữ & chặn BiDi Trojan `U+202E` | Hỗ trợ xuất đoạn văn RTL chuẩn `<w:bidi/>` trong `docx_builder.py` & `dir="auto"` trong HTML5; phân biệt chính xác ký tự cô lập BiDi hợp lệ (`U+2066..U+2069`) với chuỗi tấn công đảo chiều BiDi Trojan trong `mcp_security.py`. |

### 10.2. Độ Phủ Công Thức Khoa Học & Phương Tiện (`v1.0 -> v1.3`)
- **Toán–Lý–Hóa (`studio/core/formulas.py`):** Từ nền tảng `v1.0.0` (`m:f`, `m:sSup/sSub/sSubSup`, `m:rad`, `m:nary`, `m:m`, `m:d`, `m:acc`, `m:func`, `\ce{}`, SI, NFC-Safe) mở rộng lên `align`, `cases`, `\overset/\underset`, ký hiệu lượng tử Dirac `⟨ψ|Ĥ|φ⟩`, tensor hỗn hợp `R^{\mu}_{\nu\rho\sigma}`, liên kết chéo `\label`/`\eqref` thành bookmark thật, kiểm tra thứ nguyên SI và cân bằng phản ứng hóa học qua `sympy` (BSD-3).
- **Sơ đồ & Biểu đồ (`studio/visuals/`):** Từ `4` sơ đồ + `6` chế độ biểu đồ hiện có mở rộng lên **`7` sơ đồ** (`+sequenceDiagram`, `+erDiagram`, `+gantt`) và **`10` biểu đồ khoa học** (`+box_plot`, `+error_bar`, `+stacked_bar`, `+forest_plot`), giữ nguyên 100% thuần Python SVG + `openpyxl` + optional `Pillow`.

### 10.3. Ma Trận Gỡ Băng Âm Thanh Đa Ngôn Ngữ (`99+` Ngôn Ngữ & Chuyển Mã) & 6 Thể Loại Học Thuật

Gỡ băng âm thanh trong KAS không bị giới hạn ở độc thoại tiếng Việt, mà được thiết kế thành **đường ống thích ứng theo ngôn ngữ và thể loại (`studio/audio/profiles.py`, `v1.1 -> v1.2`)**, kết nối thẳng với `studio/core/translator.py`, `foundation/redaction.py`, `media_segments` (SQLite) và Hybrid RAG xuyên ngôn ngữ:

1. **Chiến lược Đa ngôn ngữ & Chuyển mã (`99+` Ngôn ngữ):**
   - **Động cơ mặc định phổ quát:** `faster-whisper` `large-v3-turbo` INT8 (MIT) với `--language auto` hỗ trợ `99+` ngôn ngữ, tự nhận diện ngôn ngữ từng phân đoạn (`detected_language` lưu trong `media_segments`) và xử lý mượt chuyển mã trong câu / liên đoạn (ví dụ: bài giảng STEM tiếng Việt chèn thuật ngữ tiếng Anh, hoặc tọa đàm quốc tế EN/VI/FR/JA/ZH/DE/RU/AR).
   - **Adapter chuyên biệt theo ngữ hệ (Optional MIT/Apache-2.0):** `PhoWhisper` (VinAI, MIT) tối ưu âm sắc đa vùng miền Việt Nam; tùy chọn `SenseVoice` / `FunASR` (MIT/Apache-2.0) tối ưu tiếng Trung/Nhật/Hàn (`zh`, `ja`, `ko`, `yue`); `whisper-cli` (whisper.cpp GGML/GGUF, MIT) cho máy RAM thấp / Apple Silicon.
   - **Bơm ngữ cảnh & phân chương đa ngôn ngữ:** Nâng cấp `build_academic_initial_prompt()` và bộ nhận diện mốc chương `_CHAPTER_CUE_RE` hỗ trợ đồng thời thuật ngữ song ngữ từ `AcademicGlossary` + `PersonalLexicon` và các dấu hiệu phân mục học thuật đa ngữ (`vi`, `en`, `fr`, `de`, `es`, `zh`, `ja`, `ko`, `ru`, `ar`).
   - **Biên bản & Phụ đề Song ngữ Đầu-Cuối:** Tham số `--translate-to <iso>` + `--dual-subtitles` đẩy thẳng `CanonicalDocument` qua `translator.py` (tái dùng `translation_memory`), bảo toàn nguyên vẹn mốc `[HH:MM:SS]`, nhãn vai trò diễn giả và công thức để xuất đồng thời văn bản song ngữ đối chiếu 2 cột (DOCX/HTML5/MD) và phụ đề kép `.srt`/`.vtt`.

2. **Bảng 6 Hồ Sơ Thể Loại Âm Thanh Học Thuật (`AudioGenreProfile`):**

| Mã hồ sơ (`--genre`) | Ngữ cảnh học thuật tiêu biểu | Phân tách diễn giả & VAD | Ngôn ngữ, Tiền/Hậu xử lý & Chống ảo giác | Đầu ra chuẩn & Kiểm định chất lượng |
| --- | --- | --- | --- | --- |
| **`lecture`** *(mặc định)* | Bài giảng đại học, môn STEM/Xã hội 60–180 phút | `single_lock` (khóa 1 giảng viên, chống nhảy nhầm khi dừng/hỏi tu từ); Silero VAD `500ms` | Đa ngôn ngữ + code-switching (`AcademicGlossary`); gợi ý chuẩn hóa công thức đọc thành lời; phân chương đa ngữ | Biên bản gắn `[HH:MM:SS]` khớp slide PDF/PPTX (`SlideAlignment`), Mindmap tổng kết, lập chỉ mục `media_segments` |
| **`seminar_qa`** | Hội thảo chuyên đề, bảo vệ luận văn, phản biện học thuật | `neural_or_heuristic` (`pyannote.audio` MIT hoặc heuristic lượt); VAD nhạy `300ms`; nhãn `Chủ tọa / Diễn giả / Phản biện / Câu hỏi` | Tự nhận diện chuyển đoạn Trình bày -> Hỏi–Đáp (`Q&A block`); hỗ trợ đa ngôn ngữ theo từng diễn giả | Biên bản tách rõ khối Thuyết trình & Bảng tổng hợp Hỏi–Đáp/Phản biện gắn mốc thời gian |
| **`interview_fieldwork`** | Phỏng vấn định tính xã hội học, nhân học, y tế, giáo dục | `interviewer_informant` (`Phỏng vấn viên / Người trả lời`, hỗ trợ `--speaker-map`); không gộp gãy lượt ngắn | **Nguyên văn (`verbatim=True`)** giữ từ đệm/ngập ngừng/khoảng lặng cho mã hóa NVivo/ATLAS.ti; tùy chọn **`--anonymize-pii`** (`[INFORMANT_01]` chuẩn Nghị định 13 VN & GDPR Điều 89) | Biên bản nguyên văn ẩn danh sạch PII, xuất DOCX/MD/CSV sẵn sàng mã hóa định tính |
| **`conference_panel`** | Hội nghị quốc tế, tọa đàm đa quốc gia, bàn tròn chính sách | `neural_or_heuristic` đa diễn giả; VAD `350ms` | Bật bắt buộc `language="auto"` + `per_segment_lang_detect=True` + `code_switching=True`; trích xuất nhắc tên bài báo/tác giả/thuật ngữ | Biên bản song ngữ đối chiếu 2 cột + phụ đề song ngữ `.srt`/`.vtt` (`--dual-subtitles --translate-to <iso>`) |
| **`podcast_audiobook`** | Podcast khoa học, sách nói học thuật, bài diễn thuyết dài | `host_guest` (`Host / Guest` hoặc 1 người đọc); VAD `450ms` | **Gộp đoạn văn xuôi (`chunk_prose_paragraphs=True`)** nối câu ASR vụn thành đoạn mạch lạc; phân chương theo chủ đề ngữ nghĩa; lọc nhẹ từ đệm | Ấn phẩm đọc mượt xuất MD/DOCX/HTML5/EPUB (`kas-plugin-publishers`), liên kết ghi chú vào GraphRAG |
| **`oral_history_archival`** | Lịch sử truyền miệng, băng cassette/tư liệu lịch sử nhiễu nền | `interviewer_informant` hoặc đơn diễn giả; VAD chịu nhiễu cao | **Phục chế FFmpeg (`highpass=80,lowpass=7600,afftdn,loudnorm`)**; chống lặp ảo giác (`condition_on_previous_text=False`, tăng chặt `no_speech_threshold`); giữ nguyên phương ngữ (`archival_diplomatic=True`) | Đánh dấu tường minh `[không rõ HH:MM:SS]` và đặt cờ `needs_review=1` khi `confidence < 0.65` để hậu kiểm qua `kas studio review` |

---

## 11. Quy Trình Xử Lý Mọi Định Dạng, Thể Loại, Trắc Nghiệm Tiền Xử Lý & Duyệt Web Học Thuật

Qua kiểm toán trực tiếp `core/file_types.py`, `media/readers/`, `studio/ingestors/universal_ingestor.py`, `studio/pipelines/studio.py`, `studio/builders/` và `studio/pipelines/qa.py` trên nền tảng `v1.0.0`, KAS chuẩn hóa toàn bộ vòng đời xử lý đa phương thức theo nguyên lý **mọi đầu vào hội tụ về một `CanonicalDocument` bất biến -> biến đổi thích ứng theo thể loại nội dung -> xuất song song sang mọi định dạng đầu ra kèm kiểm định cấu trúc tự động**.

### 11.1. Kiến Trúc Đường Ống Hợp Nhất 7 Chặng Kèm Cổng Trắc Nghiệm Tiền Xử Lý (`Stage 0 -> Stage 6`)

```mermaid
flowchart TB
    S0["Stage 0 · Magic-Byte, Archive & Security Gate (L0/L2): nhan dien magic bytes, decode_bytes_smart, chan Zip-Slip/Zip-Bomb/XXE/SSRF/IPI"]
    S1["Stage 1 · Page & Unit-Level Modality Router (L2/L3): dinh tuyen cap trang PDF (text/OCR/Granite-Docling/UniMERNet/HTR), Video FFmpeg, ODT/IPYNB/TeX/JATS/TEI, ZIP de quy"]
    S2["Stage 2 · Content-Genre Classifier & Probe (L3): genres.py doan 8 The loai Noi dung + 6 The loai Am thanh, do text-layer, uoc tinh thoi gian/token (<150ms)"]
    S25["Gate Tien Xu Ly · Adaptive Preflight Quiz (L3/L5): sinh 2-5 cau hoi trac nghiem 1 luot co (De xuat) qua MCP Elicitation / AI Choice UI / CLI --interactive (bo qua khi --yes/--profile)"]
    S3["Stage 3 · Genre-Aware Clean & Enrichment (L3): NFC-Safe mask_formulas, PersonalLexicon, faithful_cleaner Diff-Only, Translator+TM, Slide-Align, OpenAlex, Visuals"]
    S4["Stage 4 · Canonical IR & Unit Checkpoint (L3): luu .kasdoc.json (IR 1.0->2.0) + checkpoint tung trang/chuong/doan am thanh trong .kas_jobs/ (phuc hoi dut dien)"]
    S5["Stage 5 · Multi-Format Lossless Fan-Out (L3 + publishers): xuat song song 16 dinh dang dau ra (10 loi + 4 plugin + 2 luu tru/trich dan), song ngu 3 che do, RTL, WCAG 2.2 AA"]
    S6["Stage 6 · Structural QA Gate & SQLite O(1) Vault Sync (L2/L3/L4): chay verify_* theo tung dinh dang, Formula Lock 100%, .qa.json -> nap items/doc_chunks/media_segments/citations"]

    S0 --> S1 --> S2 --> S25 --> S3 --> S4 --> S5 --> S6
```

### 11.2. Ma Trận 10 Họ Định Dạng Đầu Vào (`55+` Định Dạng & URL) — Khắc Phục Khoảng Trống `v1.0.0`

| STT | Họ định dạng đầu vào | Phần mở rộng / Nguồn hỗ trợ | Khoảng trống thực tế phát hiện trên `v1.0.0` | Thiết kế hoàn thiện (`v1.1 -> v1.2`) |
| ---: | --- | --- | --- | --- |
| **1** | **PDF Học thuật, Scan & Hỗn hợp** | `.pdf` (text native, scan, 2 cột STEM, viết tay, xoay nghiêng, bảng đa trang) | `studio.py` định tuyến toàn tệp (all-or-nothing), chưa chọn động theo từng trang | **Page-Level Hybrid Router (`v1.2`):** từng trang tự chọn nhánh tối ưu: lớp chữ thật -> `pypdfium2`+OCR -> `Granite-Docling-258M` (2 cột/bảng) -> `UniMERNet` (công thức mờ) -> `HTR` (viết tay); bảo toàn bookmark & footnote. |
| **2** | **Tài liệu Văn phòng & Sách điện tử Mở** | `.docx`, `.odt`, `.rtf`, `.doc` (OLE); `.epub`, `.djvu`, `.mobi`, `.azw3`, `.fb2` | `media/readers` có đọc `.djvu`/`.mobi`/`.fb2`/`.doc` nhưng chưa nối vào `studio.py`; thiếu parser `.odt` | Nối 100% reader di sản vào `ingest_to_canonical` (`v1.1`); bổ sung parser **`.odt` thuần stdlib ZIP XML** (`content.xml` giữ heading, bảng, footnote, MathML); trích đầy đủ ảnh, chú thích & OMML từ `.docx`. |
| **3** | **Trình chiếu & Bảng tính Cấu trúc** | `.pptx`, `.odp`, `.ppt`; `.xlsx`, `.ods`, `.xls`, `.csv`, `.tsv` | Thiếu `.odp`/`.ods`; `_ingest_pptx` mới đọc dòng chữ, chưa lấy `speaker_notes` & ảnh slide | Bổ sung parser **`.odp`/`.ods` thuần stdlib XML** (`v1.1`); nạp `speaker_notes` vào `SlideHint` và hình slide vào `MediaAsset`; giữ nguyên bảng nhiều sheet, ô gộp (`merged_cells`) và kiểu số/đơn vị. |
| **4** | **Ấn phẩm Khoa học Cấu trúc & Thư mục** | `.tex`, `.bib`, `.ris`, `.csl.json`, JATS XML (PMC), TEI XML (Nhân văn), `.md`, `.rst`, `.txt` | `.tex`/`.bib` hiện bị gói phẳng thành 1 khối `BlockType.CODE` mất toàn bộ cấu trúc chương & công thức | Bổ sung parser cấu trúc **`.tex`** (tách `\section`, `\begin{equation/align/table}`, `\cite`, `\footnote`), parser **`.bib`/`.ris`/`CSL-JSON`** nạp thẳng `citations`, cùng parser **JATS XML / TEI XML** thuần `xml.etree.ElementTree` (`v1.1–v1.2`). |
| **5** | **Hình ảnh, Trang chụp, Sơ đồ & Viết tay** | `.png`, `.jpg`/`.jpeg`, `.webp`, `.tif`/`.tiff` (đa trang), `.bmp`, `.heic`/`.heif`, `.avif`, `.svg`, thư mục ảnh | Chưa tự tách khung trang `.tiff` đa trang; chưa tách nhánh bảng trắng/slide vs ảnh viết tay HTR vs công thức | Tách khung đa trang `.tiff` (`v1.1`); tự phân loại chế độ tiền xử lý (`scan`, `photo`, `whiteboard`, `handwriting`, `formula_crop`); trích `<title>/<desc>/<text>` từ `.svg`. |
| **6** | **Âm thanh & Phụ đề** | `.mp3`, `.m4a`, `.m4b`, `.wav`, `.flac`, `.aac`, `.ogg`, `.opus`, `.wma`, `.aiff`, `.amr`, `.mka`, `.weba`; `.srt`, `.vtt` | Mới khóa mặc định tiếng Việt & cờ nhị phân `lecture_mode` | Đường ống **`99+` ngôn ngữ + chuyển mã + 6 thể loại `AudioGenreProfile`** (Mục 10.3), khớp slide PDF/PPTX, hỗ trợ `TimeROI`, xuất phụ đề kép `.srt`/`.vtt`. |
| **7** | **Video Bài giảng, Hội nghị & Tư liệu** | `.mp4`, `.mkv`, `.mov`, `.webm`, `.avi`, `.m4v`, `.ts`, `.flv`, `.wmv` | **Lỗ hổng thực tế `v1.0.0`:** có trong `core/file_types.py` nhưng chưa nối vào `detect_input_kind()`/`studio.py` (rơi về `txt`) | Tạo **`studio/ingestors/video_ingestor.py` (`v1.1`)**: FFmpeg tách track âm thanh -> `transcribe_audio_with_profile` + rút keyframe chuyển cảnh slide (`scene > 0.32`) -> OCR tiêu đề khung hình -> tự khớp `SlideAlignment` & lưu `keyframe_relpath` vào `media_segments` (hỗ trợ `TimeROI`). |
| **8** | **Web, Lưu trữ Web, Feed & Thư tín** | `URL HTTP/HTTPS`, `.html`/`.htm`/`.xhtml`, `.mhtml`/`.mht`, `.rss`/`.atom`, `.eml` | `web/parser.py` đã có `<math>`/`math/tex` nhưng `v1.0.0` thiếu: (a) kiểm tra SSRF trên bước HTTP Redirect & DNS pinning, (b) `robots.txt` + `web_cache`, (c) render trang SPA/JS động, (d) lọc phần tử DOM ẩn chống IPI & công cụ MCP duyệt đa bước, (e) tách tệp đính kèm `.eml` | **Kiến trúc Duyệt Web Học thuật 3 Tầng (`W0/W1/W2`, Mục 11.7):** siết Redirect-SSRF + `robots.txt` + `web_cache` (`ETag`) + ưu tiên `llms.txt` + API học thuật mở + tùy chọn `playwright` (Apache-2.0) cho trang JS + lọc DOM ẩn chống IPI + tách đính kèm `.eml` hộp cát. |
| **9** | **Mã nguồn, Sổ tay Khoa học & Dữ liệu** | `.ipynb` (Jupyter Notebook), `25+` ngôn ngữ lập trình, `.json`, `.jsonl`, `.yaml`/`.yml`, `.toml`, `.xml`, `.sql`, `.log` | Chưa có parser cấu trúc `.ipynb` (bị đọc như JSON thô) | Bổ sung parser **`.ipynb` (`v1.1`)** tách chuẩn ô Markdown + công thức LaTeX + ô Code + đầu ra bảng HTML/ảnh base64 PNG thành `DocBlock` nguyên vẹn; khóa không dịch mã nguồn/khóa JSON khi qua `translator.py`. |
| **10** | **Kho nén & Thư mục Hỗn hợp Đa nguồn** | `.zip`, `.tar`/`.tgz`/`.tar.gz`, thư mục chứa hỗn hợp PDF + DOCX + ảnh + âm thanh + CSV | `extract_zip_archive_to_document` bỏ qua tệp nhị phân trong ZIP; thư mục chỉ xử lý chuyên biệt `image_folder` | Giải nén hộp cát tạm với rào Zip-Slip / Zip-Bomb (`max_depth=3`, `max_ratio=100`, `max_total_bytes`) rồi điều phối đệ quy qua `ingest_to_canonical` / `unit_orchestrator` kèm checkpoint từng mục (`v1.2`). |

### 11.3. Ma Trận 8 Thể Loại Nội Dung Học Thuật Phổ Quát (`ContentGenreProfile` — `studio/core/genres.py`)

Mọi nguồn đầu vào sau Stage 1 đều được gán (tự động hoặc qua `--content-genre`) một trong **8 hồ sơ thể loại học thuật** để bảo vệ đúng bản chất học thuật của tài liệu thay vì xử lý phẳng đồng loạt:

| Mã thể loại (`--content-genre`) | Dấu hiệu nhận diện tự động | Quy tắc Chuẩn hóa & Bảo toàn Cấu trúc | Quy tắc Dịch thuật, Trích dẫn & PII | Preset đầu ra & Kiểm định QA chuyên biệt |
| --- | --- | --- | --- | --- |
| **`stem_paper_thesis`** | Mật độ công thức/ký hiệu cao, từ khóa `Abstract/Theorem/Proof/Equation`, bố cục 2 cột, bảng số liệu | Khóa công thức tuyệt đối (`mask_formulas`, NFC-Safe), giữ định lý/chứng minh, đánh số phương trình `\label`/`\eqref` & bảng APA/IEEE | Dùng `AcademicGlossary` chuyên ngành + `translation_memory`; trích DOI/arXiv/ORCID -> `citation_edges` | DOCX `academic_vn`/IEEE (OMML + bảng 1x3 đánh số), LaTeX `ieee_vn`/`thesis_vn`, HTML5 MathML; QA `Formula Lock = 100%`, `OMML Round-Trip >= 98%` |
| **`humanities_monograph`** | Chương hồi dài, chú thích chân trang dày đặc (`[^n]`), trích dẫn khối, chữ Hán–Việt/cổ ngữ/16 hệ chữ | Bảo toàn 100% liên kết chú thích chân trang (`orphan_footnotes = 0`), hỗ trợ `archival_diplomatic=True` giữ nguyên chính tả cổ/Quốc ngữ thế kỷ 17–19 | Dịch đối chiếu 2 cột (`bilingual_side_by_side`) bảo toàn tên riêng, thuật ngữ Hán–Việt và số chú thích nguyên bản | DOCX/PDF chuẩn sách chuyên khảo, EPUB 3, HTML5 `dir="auto"` (RTL); QA `Omission Guard` `FPR >= 0.97`, `orphan_footnotes = 0` |
| **`textbook_courseware`** | Slide `.pptx`/`.odp`, giáo trình có hộp `Định nghĩa / Ví dụ / Bài tập`, đề cương môn học | Biến hộp kiến thức thành `BlockType.CALLOUT` phân loại rõ; giữ `SlideHint` (`speaker_notes`) và tách cấu trúc chương–bài | Hỗ trợ sinh song song bộ slide ôn tập, sơ đồ Mindmap chương và khớp âm thanh bài giảng (`SlideAlignment`) | DOCX giáo trình, PPTX 4 theme, Second Brain (MOC + `[[wikilinks]]`); QA đối chiếu số mục tiêu & hình minh họa |
| **`legal_administrative`** | Mẫu `Phần/Chương/Mục/Điều/Khoản/Điểm`, số hiệu văn bản (`.../NĐ-CP`, `.../QH15`), Quốc hiệu – Tiêu ngữ | **Cấm tuyệt đối gộp dòng điều khoản** (`preserve_legal_hierarchy=True`, `preserve_hard_linebreaks=True`); giữ chính xác số hiệu, ngày ban hành, chữ ký/phụ lục | Không tự ý diễn giải lại thuật ngữ pháp lý; trích tham chiếu liên văn bản (`Căn cứ Luật...`) thành `knowledge_links` | DOCX chuẩn **Nghị định 30/2020/NĐ-CP** (Times New Roman 13pt, A4, lề 3-2-2.5-2.5 cm), PDF tìm kiếm; QA `100%` khớp số thứ tự Điều/Khoản |
| **`literary_archival_poetry`** | Dòng ngắn theo khổ thơ, hội thoại kịch bản, thư tín `.eml`, bản thảo viết tay (`HTR`) | **Giữ nguyên ngắt dòng cứng (`preserve_hard_linebreaks=True`)**, khổ thơ, dấu câu & từ cổ; không lọc từ đệm hay sửa văn phong tác giả | Dịch văn học hỗ trợ chế độ đối chiếu từng dòng (`bilingual_interlinear`); giữ hàng đợi hậu kiểm HTR (`needs_review`) | DOCX/EPUB/HTML5 bảo toàn bố cục dòng thơ/thư tín; QA báo cáo rõ tỷ lệ khối `needs_review` thay vì tự bịa chữ |
| **`tabular_dataset_report`** | Tệp `.xlsx`/`.ods`/`.csv`/`.tsv`, tài liệu >50% khối `BlockType.TABLE` & số liệu thống kê/tài chính | Giữ nguyên cấu trúc tiêu đề gộp nhiều tầng, dấu thập phân, đơn vị đo SI/tiền tệ; không làm tròn hay đảo cột số liệu | Chỉ dịch tiêu đề cột/chú thích bảng, khóa tuyệt đối trị số; cho phép sinh thẳng biểu đồ khoa học (`studio/visuals/charts.py`) | **XLSX nhiều sheet**, **CSV (UTF-8 BOM)**, bảng APA 7th (DOCX/LaTeX) + SVG biểu đồ WCAG 2.2 AA; QA `TEDS >= 0.92`, khớp số hàng/cột `100%` |
| **`code_notebook_spec`** | Tệp `.ipynb`, mã nguồn `25+` ngôn ngữ, đặc tả API/RFC/OpenAPI, tệp cấu hình/log | Bảo toàn thụt lề, thẻ ngôn ngữ `BlockType.CODE`, tách chuẩn ô Markdown/LaTeX/Code/Output của Jupyter | **Khóa tuyệt đối không dịch mã nguồn/định danh/CLI**; chỉ dịch phần mô tả Markdown & bình luận nếu người dùng bật tường minh | Markdown kỹ thuật, HTML5 tô màu cú pháp, DOCX/PDF báo cáo kỹ thuật; QA kiểm tra tính nguyên vẹn 100% khối mã & JSON/YAML hợp lệ |
| **`multimedia_transcript_dossier`** | Âm thanh, video `.mp4`/`.mkv`, phụ đề `.srt`/`.vtt`, gói tổng hợp web/RSS/ZIP đa nguồn | Kế thừa trọn vẹn **6 hồ sơ `AudioGenreProfile`** (Mục 10.3) + gắn `keyframe_relpath` video + `canonical_url` web | Bật chuyển mã `99+` ngôn ngữ, dịch song ngữ `.srt`/`.vtt`, và mặc định hỗ trợ `--anonymize-pii` cho điền dã | DOCX/HTML5 gắn mốc `[HH:MM:SS]` & khung slide, **SRT/VTT đơn & song ngữ**, Second Brain + `media_segments` SQLite; QA đơn điệu thời gian `start <= end` |

### 11.4. Ma Trận 16 Định Dạng Đầu Ra & Bộ Kiểm Định Cấu Trúc Tự Động (`QA Verifiers`)

Mọi định dạng đầu ra đều phát sinh từ cùng một `CanonicalDocument` (1 nguồn chân lý), hỗ trợ đầy đủ tiếng Việt NFC, `16` hệ chữ (gồm RTL), `3` chế độ song ngữ (trên các định dạng văn bản) và vượt qua cổng kiểm định cấu trúc trước khi trả kết quả:

| Cụm đầu ra | Định dạng (`--formats`) | Phạm vi gói | Năng lực xuất bản chuẩn mực (`v1.0 -> v1.3`) | Bộ kiểm định cấu trúc bắt buộc (`studio/pipelines/qa.py`) |
| --- | --- | --- | --- | --- |
| **A · Ấn phẩm Tài liệu & Web** | **`docx`** | Lõi | Thuần OOXML ISO/IEC 29500-1: công thức OMML (`<m:eqArr>` + bảng 1x3 đánh số), bảng APA 7th, Nghị định 30 VN, `<w:bidi/>` RTL, 3 chế độ song ngữ | `verify_docx()`: ZIP hợp lệ, `word/document.xml` well-formed XML, mọi ảnh `rId` tồn tại, 0 thẻ OMML rỗng |
| **A · Ấn phẩm Tài liệu & Web** | **`pdf`** · **`pdf_a`** (`v1.2`) | Lõi | 3 động cơ (`pure`, `weasyprint`, `libreoffice`), **Searchable PDF** (lớp chữ OCR ẩn trên ảnh scan), **PDF/A-2b** lưu trữ thư viện dài hạn | `verify_pdf()`: header `%PDF-`, bảng `xref` & `%%EOF`, số trang `>= 1`, kiểm tra lớp text/font Unicode nhúng |
| **A · Ấn phẩm Tài liệu & Web** | **`html`** | Lõi | HTML5 + **MathML gốc** tự chứa 1 tệp (0 CDN ngoài), `dir="auto"` cho RTL, chế độ song ngữ 2 cột responsive, chuẩn `WCAG 2.2 AA` | `verify_html()` (`v1.1`): parser HTML5 không lỗi cấu trúc, 0 link ảnh data/local hỏng, có `lang` & thẻ ngữ nghĩa ARIA |
| **A · Ấn phẩm Tài liệu & Web** | **`md`** | Lõi | UTF-8 NFC + YAML Frontmatter + LaTeX `$/$$` + GFM Tables & Callouts + `[[wikilinks]]` sẵn sàng cho Git/Obsidian/Pandoc | `verify_markdown()` (`v1.1`): YAML Frontmatter parse hợp lệ, cân bằng dấu rào code/math (`$$`, ```` ``` ````), NFC 100% |
| **B · Dữ liệu, Phụ đề & Trích dẫn** | **`xlsx`** (`v1.2`) | Lõi (`openpyxl`) | Xuất trực tiếp toàn bộ bảng `BlockType.TABLE` & Literature Review Matrix sang nhiều sheet sạch, tự định dạng tiêu đề/độ rộng cột/kiểu số | `verify_xlsx()` (`v1.2`): ZIP OOXML hợp lệ, đối khớp số sheet & số hàng/cột `100%` với `CanonicalDocument` |
| **B · Dữ liệu, Phụ đề & Trích dẫn** | **`csv`** / **`tsv`** (`v1.2`) | Lõi (stdlib) | Xuất bảng sạch mã hóa **UTF-8 with BOM** (mở trực tiếp trên Excel Windows không vỡ dấu tiếng Việt) hoặc chuẩn RFC 4180 | `verify_tabular()` (`v1.2`): đồng nhất số cột trên mọi dòng, giải mã UTF-8 0 lỗi ký tự |
| **B · Dữ liệu, Phụ đề & Trích dẫn** | **`srt`** / **`vtt`** | Lõi (stdlib) | Phụ đề đơn ngữ & **phụ đề song ngữ (`--dual-subtitles`, `v1.2`)** giữ vai trò diễn giả & ngắt dòng tối ưu tốc độ đọc (`<= 42` ký tự/dòng) | `verify_subtitles()` (`v1.1`): cú pháp mốc thời gian hợp lệ, thứ tự đơn điệu `start_sec <= end_sec`, 0 cue rỗng |
| **B · Dữ liệu, Phụ đề & Trích dẫn** | **`bib`** / **`ris`** / **`csl_json`** (`v1.2`) | Lõi (stdlib) | Xuất toàn bộ thư mục trích dẫn đã trích/làm giàu OpenAlex sang BibTeX/BibLaTeX, RIS (Zotero/EndNote) và CSL-JSON (Pandoc/APA/IEEE/Chicago/Vancouver) | `verify_bibliography()` (`v1.2`): cân bằng ngoặc BibTeX, khóa `cite_key` duy nhất, lược đồ CSL-JSON hợp lệ |
| **B · Dữ liệu, Phụ đề & Trích dẫn** | **`svg`** | Lõi (stdlib) | Gói vector độc lập `7` sơ đồ Mermaid+SVG và `10` biểu đồ khoa học bảng màu **Okabe-Ito** gắn `<title>`/`<desc>`/`aria-labelledby` | `verify_svg()` (`v1.1`): `xml.etree.ElementTree` well-formed, có `viewBox` + thẻ tiếp cận `<title>`/`role="img"` |
| **C · Xuất bản Nâng cao** | **`pptx`** | Plugin (`publishers`) | 4 theme học thuật, tự chia slide theo heading/bảng/hình/biểu đồ, giữ `speaker_notes` (từ bài báo/bài giảng -> bộ slide bảo vệ) | `verify_pptx()`: OOXML presentation hợp lệ, `>= 1` slide, mọi ảnh nhúng khớp `rels` |
| **C · Xuất bản Nâng cao** | **`epub`** | Plugin (`publishers`) | EPUB 3 chuẩn mở kèm mục lục `nav.xhtml`, MathML công thức và bìa sách cho máy đọc sách & thiết bị di động | `verify_epub()`: kiểm tra `mimetype` không nén đầu tiên, `META-INF/container.xml` và mọi chương XHTML hợp lệ |
| **C · Xuất bản Nâng cao** | **`tex`** | Plugin (`publishers`) | 4 mẫu (`article_vn`, `thesis_vn`, `ieee_vn`, `report_vn`) hỗ trợ `XeLaTeX`/`LuaLaTeX` tiếng Việt, phương trình `align`/`cases` & `\bibliography` | `verify_latex()`: cân bằng `\begin{...}`/`\end{...}` và ngoặc nhọn `{}`, thoát ký tự đặc biệt an toàn |
| **C · Xuất bản Nâng cao** | **`odt`** (`v1.2`) | Plugin (`publishers`) | Định dạng OpenDocument Text (`.odt`) chuẩn mở cho LibreOffice Writer & môi trường Linux/cơ quan nhà nước | `verify_odt()` (`v1.2`): `mimetype` + `content.xml`/`styles.xml` well-formed XML |
| **D · Tri thức & Lưu trữ 10–30 Năm** | **`json`** | Lõi (stdlib) | Tệp **Canonical IR `.kasdoc.json`** bảo toàn `100%` khối nội dung, tọa độ trang, công thức, `TranscriptSegment`, `QAReport` | `verify_ir_json()`: kiểm tra lược đồ JSON `CanonicalDocument.load()` round-trip không mất dữ liệu |
| **D · Tri thức & Lưu trữ 10–30 Năm** | **`second_brain`** | Lõi (stdlib) | Gói Obsidian hoàn chỉnh: MOC + ghi chú chương `[[wikilinks]]` + `.base` + `.canvas` (`v1.3`) + đăng ký thẳng vào SQLite WAL | `verify_second_brain()`: xác nhận tệp MOC tồn tại, `0` wikilink gãy nội bộ, đồng bộ hàng SQLite |
| **D · Tri thức & Lưu trữ 10–30 Năm** | **`ro_crate`** (`v1.3`) | Lõi (stdlib) | Gói lưu trữ khoa học mở FAIR Data gồm tài liệu nguồn, đầu ra, ghi chú, trích dẫn, `ro-crate-metadata.json` và `manifest-sha256.txt` | `verify_ro_crate()` (`v1.3`): kiểm định JSON-LD metadata & khớp `100%` hàm băm SHA-256 mọi tệp thành phần |

### 11.5. Sáu Luồng Chuyển Đổi Thực Chiến Đầu-Cuối (`Canonical Cross-Format Recipes`)

| Luồng thực chiến | Đầu vào | Thể loại tự nhận diện | Lệnh / Chuỗi hội tụ qua `CanonicalDocument` | Tổ hợp đầu ra thu được trong 1 lần chạy |
| --- | --- | --- | --- | --- |
| **1. Bài báo STEM 2 cột scan** | `paper_2col.pdf` | `stem_paper_thesis` | Page-level router (`Granite-Docling` + `UniMERNet`) -> `formulas` (OMML + SI) -> `OpenAlex` -> `translator` (`en->vi`) | `DOCX` song ngữ chứa OMML sửa được + `XLSX` bảng số liệu + `BIB` trích dẫn + `PPTX` báo cáo nhóm |
| **2. Video bài giảng đa ngữ + Slide** | `lecture.mp4` + `slides.pptx` | `multimedia_transcript_dossier` (`lecture`) | `video_ingestor` (FFmpeg audio + keyframes) -> `Whisper large-v3-turbo` (`auto`) -> `align_slides_to_transcript` -> `translator` | `DOCX`/`MD` biên bản gắn `[HH:MM:SS]` & hình slide + `SRT`/`VTT` song ngữ + `Second Brain` + `media_segments` |
| **3. Sổ tay nghiên cứu Jupyter** | `experiment.ipynb` | `code_notebook_spec` | Parser `.ipynb` (khóa ô code, bảo toàn LaTeX & hình biểu đồ output) -> `normalize` -> `export_document` | `DOCX`/`PDF` báo cáo thực nghiệm + `HTML5` MathML + `MD` tài liệu kỹ thuật |
| **4. Văn bản pháp quy / Hồ sơ hành chính** | `nghi_dinh_scan.pdf` hoặc `.doc` | `legal_administrative` | OCR/OLE -> khóa cấu trúc `Chương/Mục/Điều/Khoản/Điểm` -> chuẩn hóa chính tả tiếng Việt | `DOCX` chuẩn Nghị định 30/2020/NĐ-CP + `PDF` tìm kiếm (`Searchable PDF`) + `MD` lập chỉ mục kho |
| **5. Phỏng vấn điền dã xã hội học** | `interview_01.m4a` | `multimedia_transcript_dossier` (`interview_fieldwork`) | `transcriber` (`verbatim=True`, `Phỏng vấn viên/Người trả lời`) -> `--anonymize-pii` (`[INFORMANT_01]`) | `DOCX` biên bản nguyên văn sạch PII + `CSV` (UTF-8 BOM) sẵn sàng nhập NVivo/ATLAS.ti |
| **6. Kho nén tư liệu hỗn hợp** | `dossier_2026.zip` (PDF + DOCX + CSV + MP3) | Tự phân loại từng tệp thành phần | Giải nén hộp cát đệ quy + checkpoint `.kas_jobs/` -> hợp nhất Literature Matrix & GraphRAG | `XLSX` Literature Matrix + `Second Brain` liên kết chéo + gói lưu trữ `RO-Crate` (`SHA-256`) |

### 11.6. Cơ Chế Tạo Câu Hỏi Trắc Nghiệm Tiền Xử Lý (`Adaptive Pre-Flight Multiple-Choice Engine` — `studio/core/preflight.py`)

Trước khi chạy các tác vụ tốn thời gian/tài nguyên (số hóa PDF nhiều trang, gỡ băng bài giảng/video dài, dịch thuật song ngữ, xử lý kho nén hỗn hợp hoặc đổi tên/cách ly hàng loạt), KAS triển khai **Cơ chế Tạo Câu Hỏi Trắc Nghiệm Thích Ứng (`v1.1.0`)** giúp người dùng chốt chính xác toàn bộ cấu hình xử lý chỉ trong **1 lượt chọn `3–5` giây**, chấm dứt tình trạng hệ thống đoán sai mặc định hoặc hỏi tự do lan man nhiều vòng:

#### 11.6.1. Nguyên Lý "Quét Trước — Chỉ Hỏi Điều Mơ Hồ" & 4 Luật Chống Mệt Mỏi
- **Quét nhanh chỉ-đọc (`< 150 ms`, `0` chi phí AI):** `build_preflight_questionnaire()` đọc siêu dữ liệu, magic-bytes, số trang/thời lượng, tỷ lệ lớp chữ PDF (native vs scan vs hỗn hợp), dự đoán ngôn ngữ & thể loại (`ContentGenre` / `AudioGenre`) kèm độ tin cậy `confidence`, kiểm tra động cơ cục bộ khả dụng và ước tính thời gian + token (`kas studio estimate`).
- **4 Luật Chống Hỏi Thừa (Zero-Fatigue Adaptive Pruning):**
  1. **Tự bỏ qua (`auto_skip`) mọi tham số đã rõ:** Bất kỳ câu hỏi nào đã có giá trị tường minh từ cờ CLI, tham số MCP, câu lệnh chat hoặc chỉ có 1 lựa chọn khả dĩ sẽ bị loại tự động khỏi phiếu hỏi.
  2. **Trần cứng `2–5` câu hỏi trong ĐÚNG 1 lượt duy nhất:** Gom trọn các điểm cần quyết định thành 1 bảng trắc nghiệm gọn, tuyệt đối không hỏi từng câu rải rác qua nhiều vòng hội thoại.
  3. **Luôn đặt phương án `(Đề xuất)` đứng đầu:** Suy luận trực tiếp từ kết quả quét thực tế + thói quen lưu trong `ExperienceStore`, cho phép người dùng xác nhận tức thì bằng `Enter` (CLI) hoặc `"OK"` / chọn tất cả đề xuất (AI chat).
  4. **Tự động tắt trong luồng tự động hóa:** Khi phát hiện cờ `--yes`, `--profile <saved_name>`, hoặc luồng phi tương tác (`!sys.stdin.isatty()` trong CI/cron), bỏ qua bước hỏi và áp dụng cấu hình an toàn (`read_only` / `allow_cloud_egress=False`).

#### 11.6.2. Ma Trận 5 Nhóm Câu Hỏi Trắc Nghiệm Động Theo Ngữ Cảnh Nguồn

| Thứ tự | Mã câu hỏi (`question_id`) | Kiểu chọn | Điều kiện kích hoạt | Các phương án trắc nghiệm sinh động theo kết quả quét (`(Đề xuất)` đứng đầu) |
| ---: | --- | --- | --- | --- |
| **1** | `content_genre` / `audio_genre` | `single_select` | Khi chưa chỉ định `--content-genre` / `--genre` hoặc `confidence < 0.90` | **Tự thích ứng theo nguồn:** hiện `6` thể loại `AudioGenreProfile` (nếu là âm thanh/video), `8` thể loại `ContentGenreProfile` (nếu là tài liệu/ảnh/web/code), hoặc phạm vi tác vụ kho (`dry_run` / chuẩn hóa tên / cách ly trùng lặp / nhập Zotero). |
| **2** | `lang_translate` | `single_select` | Khi nguồn có văn bản/lời nói và chưa chốt chế độ dịch | `(A)` Giữ nguyên ngôn ngữ gốc (NFC-Safe, khóa công thức); `(B)` Tự nhận diện đa ngôn ngữ & chuyển mã (`auto`, `99+` ngôn ngữ); `(C)` Dịch toàn văn sang ngôn ngữ đích (`translated_only`); `(D)` Song ngữ đối chiếu 2 cột (`bilingual_side_by_side`) hoặc xen dòng (`bilingual_interlinear`) + phụ đề kép `.srt`/`.vtt`. |
| **3** | `output_formats` | `multi_select` | Khi chưa truyền tường minh `--formats` | **Lọc thông minh `4–6` định dạng phù hợp nhất với thể loại** thay vì liệt kê tràn lan 16 định dạng (vd: STEM -> `DOCX OMML`, `PDF`, `XLSX`, `BIB`, `LaTeX`, `Second Brain`; Audio/Video -> `DOCX+MD gắn mốc`, `SRT/VTT`, `Second Brain`, `Mindmap SVG`; Pháp lý/Điền dã -> `DOCX NĐ30/Nguyên văn`, `CSV UTF-8 BOM`, `Searchable PDF`). |
| **4** | `engine_tier` | `single_select` | Khi tệp lớn (`>= 20` trang / `>= 15` phút / PDF scan / nhiều công thức) | Hiển thị kèm **ước tính thời gian & token**: `(A)` Cục bộ nhanh miễn phí (Tier 0/1, `0` gửi dữ liệu ngoài); `(B)` Cục bộ chuyên sâu (Tier 2: `Granite-Docling`/`UniMERNet`/`PhoWhisper`/`pyannote`/`Ollama`); `(C)` Hỗn hợp Kiểm định AI (`hybrid_verify` / MCP Sampling có trần `--max-tokens`). |
| **5** | `privacy_post` | `multi_select` | **Chỉ hiện khi kích hoạt ngữ cảnh** (phỏng vấn/PII, bài giảng có slide, băng cũ nhiễu, ghi vào kho) | Tích chọn tùy ý: `Ẩn danh PII (--anonymize-pii, chuẩn NĐ 13/GDPR)`, `Khớp bộ slide PDF/PPTX đính kèm`, `Phục chế âm thanh băng cũ + cờ needs_review`, `Đăng ký thẳng SQLite & dựng GraphRAG`, `Chỉ chạy thử xem trước (dry_run)`. |

#### 11.6.3. Bốn Kênh Hiển Thị Từ Một Lược Đồ JSON Duy Nhất (`PreflightQuestionnaire`)
1. **Kênh 1 · MCP `2026-07-28` Native Elicitation (`elicitation/create`):** `questionnaire_to_mcp_elicitation_schema()` biên dịch trực tiếp phiếu hỏi sang flat JSON Schema (`string`/`enum`/`boolean`/`array`) chuẩn giao thức MCP để máy chủ yêu cầu hộp thoại lựa chọn gốc từ MCP Host.
2. **Kênh 2 · AI Platform Native Choice UI & Cú Pháp Trả Lời Ngắn (Antigravity `ask_question`, Claude, ChatGPT, Cursor, Gemini):** Khi Host không dùng `elicitation/create` hoặc chạy Track-2 `digitizer_ssot`, công cụ trả về JSON `PreflightQuestionnaire` (`preflight_only=True`) để AI hiển thị ngay widget trắc nghiệm gốc hoặc bảng đánh số cho phép người dùng gõ cực ngắn (ví dụ `"1A 2D 3A,B"` hoặc `"OK"`).
3. **Kênh 3 · CLI Tương Tác Thuần Stdlib (`--interactive`):** Chạy 100% thư viện chuẩn trên Windows PowerShell, Linux và macOS (0 phụ thuộc nặng): chọn bằng phím số `1–9`, chọn nhiều `1,3`, bấm `Enter` nhận toàn bộ `(Đề xuất)`, tự tắt an toàn trong script/CI (`!isatty()`).
4. **Kênh 4 · Hồ Sơ Lưu Sẵn & Học Thói Quen (`--save-profile` / `--profile` + `ExperienceStore`):** Lưu bộ lựa chọn đã chốt thành hồ sơ đặt tên (ví dụ `thesis_stem_vi`, `fieldwork_pii_safe`, `bilingual_panel_en_vi`); những lần sau chỉ hỏi 1 câu xác nhận *"Dùng lại hồ sơ `thesis_stem_vi`?"* hoặc chạy thẳng với `--profile thesis_stem_vi --yes`.

#### 11.6.4. Rào Chắn Bảo Mật Chống Tiêm Lựa Chọn (Enum-Locked Anti-IPI Guard)
- **Khóa Enum Cứng (Chống OWASP ASI01/ASI02):** Mọi tiêu đề/đoạn mẫu trích từ tệp đầu vào để hiện tóm tắt trong phiếu hỏi bắt buộc qua `fence_untrusted_content()` & `scan_untrusted_content_ipi()`. Toàn bộ `question_id` và `option_id` chỉ lấy từ danh mục enum tĩnh trong `studio/core/preflight.py` — nội dung tệp đầu vào **tuyệt đối không thể tự tạo câu hỏi hay tiêm phương án lạ** (như bật cloud egress hay đổi đường dẫn ghi ngoài `VaultRootJail`).
- **Mặc Định An Toàn Tuyệt Đối:** Các phương án nhạy cảm (`allow_cloud_egress=True`, `dry_run=False` trên thao tác ghi/xóa hàng loạt) **cấm đặt `recommended=True`**, luôn bắt buộc người dùng tự chọn tường minh.

### 11.7. Kiến Trúc Duyệt Web Học Thuật An Toàn & Tiết Kiệm Token (`Tiered Academic Web Browsing` — `studio/ingestors/web/`)

Nâng cấp từ bộ đọc tĩnh `web/{fetch,parser,crawl}.py` của `v1.0.0`, KAS bổ sung **năng lực duyệt web học thuật đọc-chỉ đa bước** phục vụ nghiên cứu tài liệu trực tuyến, tra cứu bài báo mở và đọc trang tài liệu kỹ thuật hiện đại (kể cả trang render bằng JavaScript) mà vẫn giữ lõi Pure-Python nhẹ, **tiết kiệm 85–95% token** và tuân thủ tuyệt đối `ADR-001` / `ADR-003` / `ADR-004`:

#### 11.7.1. Kiến Trúc Phân Tầng 3 Lớp (`W0 -> W1 -> W2`, Tự Chọn Nhánh Nhẹ Nhất Trước)

| Tầng duyệt web | Công nghệ & Bản quyền | Khi nào kích hoạt | Chi phí tốc độ / Token & Giá trị học thuật |
| --- | --- | --- | --- |
| **`W0` · Fast Stdlib Distiller** *(mặc định, `v1.1`)* | `urllib` + `urllib.robotparser` + `_RichWebHTMLParser` (100% stdlib, `0` phụ thuộc) | Mọi URL mặc định; ưu tiên kiểm tra **`web_cache`** (`ETag`/`If-None-Match`) và tự dò **`/llms.txt`**, **RSS/Atom**, **Sitemap**, **arXiv HTML** trước khi tải HTML nặng | `< 300 ms`; lọc sạch script/CSS/nav/footer/cookie/quảng cáo thành **Semantic Markdown + MathML/LaTeX** (`-85% đến -95%` token so với HTML gốc). |
| **`W1` · Scholarly Open-API Search** *(opt-in, `v1.1`)* | Thuần stdlib JSON/XML gọi **OpenAlex**, **arXiv API**, **Crossref**, **Europe PMC / PubMed**, **Wikipedia/Wikidata REST** | Khi gọi `kas_web_research(action="search_academic")` hoặc `kas studio web --search-academic <query>` | Không cào HTML rác; trả trực tiếp tiêu đề, DOI/ORCID, tóm tắt, số trích dẫn, URL PDF Open-Access với **~`80–150` tokens/kết quả**. |
| **`W2` · Optional Headless JS Renderer** *(nạp lười, `v1.2`)* | Optional extra `pip install "karius-academic-system[web-js]"` dùng **`playwright` (Apache-2.0)** | Tự đề xuất hoặc bật khi `--render-js` / phát hiện vỏ SPA rỗng (`plain_text < 200` ký tự kèm `#root`/`#app`/`__next`/`<noscript>`) | Render đọc-chỉ trong hộp cát, **chặn tải ảnh quảng cáo/font/tracker/video** để nhanh gấp `3–5x`, trích Accessibility Tree + công thức sau KaTeX/MathJax + chụp ảnh bảng làm `MediaAsset`. |

#### 11.7.2. Phiên Duyệt Đa Bước Tiết Kiệm Token (`Read-Only Guided Navigation`)
Thay vì đổ toàn bộ 50.000 từ từ 5 trang web vào ngữ cảnh AI gây tràn token, công cụ `kas_web_research` vận hành theo chuỗi 5 bước **Zoom-In**:
1. **`outline` (~`150–300` tokens):** Trả về tiêu đề, ngày xuất bản, tác giả, cây mục lục (`section_id`, `heading`, `approx_tokens`), danh sách liên kết học thuật đã đánh số `[L1]..[Ln]` và cảnh báo IPI (nếu có).
2. **`read_section` / `search_in_page` (~`400–1,000` tokens):** Chỉ đọc đúng mục `section_id` hoặc các đoạn khớp `focus_query` kèm giới hạn cứng `max_tokens` (mặc định `2,000`).
3. **`follow_link` (giới hạn `max_depth <= 3`):** Agent chỉ cần truyền `link_id="L4"` để mở trang tham chiếu tiếp theo (tự lọc bỏ UTM/tracking params qua `normalize_canonical_url` và chống trùng lặp `content_sha256`).
4. **`crawl` có kiểm soát:** Tận dụng `crawl_web_sources()` kèm `robots.txt`, độ trễ lịch sự theo từng tên miền (`per-domain rate limiter`), tôn trọng `Retry-After` (HTTP `429`/`503`) và giới hạn cứng `max_pages`.
5. **`save_to_vault` (Chống Link Rot):** Chuyển trang đã chọn lọc thành `CanonicalDocument` (kèm tùy chọn lưu snapshot MHTML/HTML + `content_sha256` + `fetched_at` vào kho), lập chỉ mục FTS5/Vector/GraphRAG và tự tạo mục trích dẫn `.bib`/CSL-JSON.

#### 11.7.3. Bốn Tuyến Phòng Thủ Bảo Mật Duyệt Web (`Web Security Hardening` — `v1.1.0`)
1. **Chống SSRF Đa Bước Trên Mọi Redirect & DNS Pinning:** Thay `urllib.request.urlopen()` mặc định trong `web/fetch.py` bằng custom `HTTPRedirectHandler` kiểm tra lại `_is_private_or_loopback_host()` ở **từng bước HTTP `301/302/303/307/308`** (chặn triệt để kỹ thuật redirect về `127.0.0.1` hay `169.254.169.254`), khóa tối đa `5` chuyển hướng và ghim IP đã phân giải chống DNS Rebinding.
2. **Tẩy Lọc Phần Tử DOM Ẩn Chống Tiêm Lệnh Web (Hidden-DOM Anti-IPI):** Trước khi trích xuất văn bản, bộ phân tích loại bỏ các phần tử ẩn (`display:none`, `visibility:hidden`, `opacity:0`, `font-size:0`, `aria-hidden="true"`, comment HTML) vốn thường bị lợi dụng để giấu prompt độc hại; mọi dữ liệu web trả ra MCP bắt buộc đi qua `scan_untrusted_content_ipi()` và bọc `<untrusted_vault_data>` (tự hạ phiên về `read_only` ngay nếu phát hiện IPI).
3. **Duyệt Phi Trạng Thái & Cô Lập Danh Tính (Ephemeral Zero-Cookie Browsing):** Mặc định `allow_web_egress=False` (opt-in tường minh); không dùng cookie xuyên phiên, không đọc hồ sơ trình duyệt cá nhân của người dùng, không tự động đăng nhập/lách tường phí hay gửi biểu mẫu giao dịch; hỗ trợ danh sách kiểm soát `--allow-domains` / `--deny-domains` cho phòng lab.
4. **Hợp Nhất Bộ Đệm `web_cache` Ngoại Tuyến:** Trang đã duyệt được lưu có TTL trong bảng SQLite `web_cache` (kèm cờ `ipi_flagged`), cho phép tra cứu lại ngoại tuyến với `0` yêu cầu mạng và `0` tốn token trích xuất lại.

---

## 12. Kiến Trúc Bảo Mật Cho 4 MCP Apps Sidecars, OAuth 2.1 (`RFC 9728/8707`) & Đối Chiếu OWASP Agentic AI Top 10

Để mở rộng trải nghiệm trực quan và làm việc nhóm ở `v2.0.0` mà **không bao giờ vi phạm `ADR-001` & `ADR-003`**:

1. **Mô hình Hộp Cát Cho 4 MCP Apps Sidecars (`ui://kas/*`):**
   - Công cụ MCP trả về tài nguyên chuẩn `{"type": "resource", "resource": {"uri": "ui://kas/<app>.html", "mimeType": "text/html+mcp", ...}}` kết hợp `_meta.ui.resourceUri`.
   - Tệp giao diện là gói HTML + SVG + JS tĩnh thuần (0 React/Vite bundler, 0 tải CDN ngoài, 0 web server RCE riêng).
   - Chính sách CSP khóa cứng: `default-src 'none'; img-src data: blob:; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'none'`.
   - Giao tiếp duy nhất qua cầu `window.parent.postMessage` của MCP Host theo lược đồ JSON cố định; mọi thao tác ghi (như bấm duyệt thuật ngữ vào `AcademicGlossary`) bắt buộc đi qua công cụ MCP có kiểm tra chính sách + **`elicitation/create`**, tuyệt đối không có API thực thi lệnh hệ thống.
2. **Mô hình Phân Quyền Cổng Đội Nhóm OAuth 2.1 + PKCE Thuần Stdlib (`v2.0.0` Opt-In):**
   - Mặc định khi chạy `kas-mcp --http` vẫn chỉ lắng nghe `127.0.0.1` với Bearer token hằng thời gian (`hmac.compare_digest`) và chính sách `read_only`.
   - Khi quản trị viên phòng lab bật tường minh `--oauth2-team-gateway` (triển khai 100% stdlib trong `python_mcp_hub/oauth2_guard.py`, không phụ thuộc FastAPI/uvicorn):
     - Phơi bày endpoint khám phá chuẩn **RFC 9728**: `GET /.well-known/oauth-protected-resource` trả về `resource`, `authorization_servers`, `bearer_methods_supported: ["header"]`.
     - Khi thiếu/sai token trả về `HTTP 401` kèm header chuẩn `WWW-Authenticate: Bearer resource="<mcp_uri>", scope="vault:read"`.
     - Bắt buộc ràng buộc **RFC 8707 Resource Indicators** (`aud` / `resource` khớp chính xác URI máy chủ KAS) chống tấn công chuyển tiếp token (confused-deputy token replay), kết hợp PKCE `S256` và tách bạch 4 scope (`vault:read`, `vault:write`, `experience:read`, `experience:write`).
3. **Ma Trận Đối Chiếu Phòng Thủ Theo OWASP Agentic AI Top 10 (2025–2026):**

| Mã rủi ro OWASP Agentic | Nguy cơ cụ thể trên hệ thống tri thức học thuật | Tuyến phòng thủ cứng của KAS (`v1.0 -> v2.0`) |
| --- | --- | --- |
| **ASI01 · Agent Goal Hijack (IPI)** | PDF/Web (DOM ẩn `display:none`)/ghi chú chứa lệnh ẩn đánh lừa AI xóa kho hoặc gửi dữ liệu ra ngoài | Tẩy lọc DOM ẩn web, bọc nonce `<untrusted_vault_data>`, quét IPI 10 ngôn ngữ + BiDi Trojan, tự động hạ phiên về `read_only` + fuzzing `hypothesis` (`v1.1`). |
| **ASI02 · Tool Misuse & Privilege Escalation** | AI gọi sai thao tác ghi/xóa hàng loạt hoặc vượt giới hạn thư mục kho | Mặc định `read_only`, `VaultRootJail` chặn `..`/symlink escape, bắt buộc `elicitation/create` (`v1.1`) hoặc `dry_run=True` cho thao tác ghi lô lớn. |
| **ASI04 · Agentic Supply Chain / Copyleft** | Kéo nhầm thư viện AGPL/GPL (`pymupdf`, `surya`, `texify`, `mineru`) hoặc plugin lỗi làm sập lõi | `verify_security_gate.py` + CycloneDX SBOM chặn cứng copyleft; hộp cát cô lập lỗi trên `PluginRegistry`; PyPI OIDC Trusted Publishing (`v1.1`). |
| **ASI05 · Unexpected Code Execution (RCE)** | Bề mặt Web SPA / terminal HTTP cho phép thực thi mã tùy ý | Cấm tuyệt đối Web SPA/host shell (`ADR-001`), chặn `Origin: null` (`403`), 4 MCP Apps tĩnh thuần CSP `connect-src 'none'` (`v2.0`). |
| **ASI06 · Memory & Context Poisoning** | Tài liệu độc hoặc máy bị xâm nhập tiêm chỉ dẫn sai vào Kho Kinh nghiệm / Đồ thị | `ExperienceSanitizer` Zero-Leak, quy trình duyệt tay `draft -> active`, cờ cách ly `is_poisoned_flag` trên `merkle_nodes` (`v1.3`), kiểm thử `Poisoning Resilience = 100%`. |
| **ASI09/10 · Data Exfiltration, SSRF & Token Replay** | Rò rỉ API key, đường dẫn cá nhân, dữ liệu kho ra cloud ngoài ý muốn hoặc SSRF qua HTTP redirect | Opt-in egress tuyệt đối (`allow_cloud_egress=False`, `allow_web_egress=False` mặc định), kiểm tra SSRF ở mọi bước redirect + DNS pinning + duyệt web 0-cookie (`v1.1`), `foundation/redaction.py`, RFC 8707 Resource Indicators (`v2.0`), ghi `mcp_audit_log`. |

---

## 13. Lộ Trình Track-2 `Digitizer SSOT` (`Apache-2.0`) & Hệ Sinh Thái Plugin

### 13.1. Đồng Tiến Hóa `digitizer_ssot/` (100% Stdlib, Apache-2.0)
Track-2 luôn tiến hóa song hành với lõi Python nhưng giữ độc lập tuyệt đối 100% thư viện chuẩn để chạy trực tiếp trên ChatGPT, Claude, Gemini, Antigravity, Codex, Cursor:
- **`SSOT v1.1.0`:** Bổ sung hướng dẫn chuẩn hóa nhập thư mục Zotero, **Giao thức Trắc nghiệm Tiền xử lý (`Preflight Multiple-Choice Protocol`)** trong `orchestration-patterns.md` & `tool-interface-contract.md`, **Quy chuẩn Đọc 3 Tầng Tiết Kiệm Token & Chưng Cất Web (`Web-to-Markdown Distillation`)**, lược đồ **8 thể loại nội dung (`ContentGenreProfile`)** & 6 thể loại gỡ băng đa ngôn ngữ trong `source-audio-video`, quy ước đầu vào Video/ODT/IPYNB/TeX & quy trình MCP Sampling 1 bước.
- **`SSOT v1.2.0` (`IR 1.1.0`):** Nâng cấp skill `digitizer-tables-formulas` (môi trường `align`/`cases`/Dirac/SI), `digitizer-multilingual-translation` (quy ước Translation Memory & phụ đề song ngữ `.srt`/`.vtt`), quy ước đầu ra `xlsx`/`bib`/`csl_json`/`pdf_a`/`odt`, và thêm skill `digitizer-lecture-slide-alignment` (khớp slide + quy chuẩn 6 thể loại âm thanh).
- **`SSOT v1.3.0` (`IR 1.2.0`):** Thêm skill `digitizer-hipporag-triple-curation` chuẩn hóa trích xuất bộ ba thực thể học thuật không ảo giác & đóng gói lưu trữ `RO-Crate`.
- **`SSOT v2.0.0` (`IR 2.0.0`):** Chuẩn hóa schema đầu ra cho 4 MCP Apps Sidecars (giữ bộ đọc tương thích ngược 100% với `IR 1.x`).

### 13.2. Ba Tầng Hệ Sinh Thái Plugin Mở
1. **Lõi (`karius-academic-system`):** Chỉ chứa 3 Trụ cột + Kho Kinh nghiệm + MCP Hub.
2. **2 Plugin Chính Thức Trong Kho (`plugins/`):** Chỉ duy trì đúng `kas-plugin-cloud-backends` và `kas-plugin-publishers`.
3. **Plugin Cộng Đồng Ngoài Kho (`kas-plugin-*` trên PyPI / GitHub):** Tạo từ **KAS Plugin SDK Template** (`v1.1.0`), ví dụ: `kas-plugin-arxiv-pubmed`, `kas-plugin-notion-import`, `kas-plugin-moodle-lms`, `kas-plugin-deepl-translator` — cài qua `kas plugins install` trong hộp cát cô lập lỗi.

---

## 14. Chiến Lược Benchmark Thực Nghiệm, Ngân Sách Tài Nguyên & 4 Tầng Phần Cứng

### 14.1. Bốn Bộ Chuẩn Thực Nghiệm Bắt Buộc Trong CI / Release
- **`KAS-VN-DocBench Real` (`v1.2+`):** Tài liệu mở thực tế đa thể loại (PDF 2 cột STEM, văn bản pháp quy, bảng đa trang, công thức scan, `.ipynb`, `.odt`, video/âm thanh CC-BY đa ngôn ngữ thuộc 6 thể loại) -> `CER (NFC) < 1.5%`, `WER < 3.0%`, `FPR >= 0.97`, `TEDS >= 0.92`, `OMML Round-Trip >= 98%`, `Formula Lock = 100%`, `Glossary Compliance >= 95%`, `16/16` bộ kiểm định đầu ra xanh.
- **`rag_scale_bench` (`v1.2+`):** Quy mô `1k, 10k, 100k` đoạn -> `100k` chunks `p95 < 25 ms` (CPU `sqlite-vec` int8), `MRR@10 >= 0.92`, Multi-hop QA `Recall@10 >= +20%` (`v1.3`).
- **`Evo-Memory Bench` (`v1.3+`):** Luồng tác vụ lặp lại + mẫu tiêm độc IPI -> `Regret Reduction Rate >= 35%`, `Poisoning Resilience = 100%`, Merkle diff `< 200 ms` trên `10k` bản ghi.
- **Security & Formula Fuzzing (`v1.1+`):** `hypothesis` (`>= 500` mẫu ngẫu nhiên/mô-đun) trên `formulas.py`, `redaction.py`, `mcp_security.py`, `schema_v1.py`, parser đầu vào (`ODT/IPYNB/TeX/ZIP`) -> `0` crash, `0` rò rỉ secret, `0` vượt rào IPI/`VaultRootJail`.

### 14.2. Ngân Sách Kích Thước Mã Nguồn, Bộ Nhớ & Độ Trễ Toàn Chu Kỳ

| Ngân sách kỹ thuật | `v1.0.0` (Đo thực tế) | Trần cứng xuyên suốt `v1.1 -> v2.0` |
| --- | ---: | ---: |
| **Tổng quy mô lõi `src/`** | `50,755 LOC` | **`<= 58,000 LOC`** (mỗi WP tăng ròng `<= +350–500 LOC`, bù trừ bằng tái cấu trúc gọn) |
| **Độ trễ `import karius_academic_system`** | `1.39 ms` | **`< 25 ms`** (bắt buộc PEP 562 lazy import cho mọi mô-đun mới) |
| **RAM nền máy chủ MCP (`stdio`/`HTTP`)** | `~28 MB` | **`<= 45 MB`** (ở cấu hình Tier 0/1 không nạp mô hình local) |
| **Wire schema MCP khởi động (Progressive)** | `3,070 B` (`~720` tokens) | **`<= 3,500 B`** (`<= 850` tokens) |
| **Độ trễ cập nhật Explorer O(1) delta** | `< 5 ms` | **`< 10 ms`** |

### 14.3. Bốn Hồ Sơ Phần Cứng & Lệnh Cài Đặt Tham Chiếu
- **Tier 0 · Core Siêu Nhẹ (`< 64 MB` RAM, mọi CPU):** `pip install karius-academic-system` -> đủ 3 Trụ cột thuần Python + OMML/MathML + IR Translator `host_ai` + Visuals SVG/XLSX + GraphRAG `local_vi_nfc:256` + Experience Store + MCP Hub.
- **Tier 1 · Học Thuật Chuẩn (`4–8 GB` RAM CPU):** `pip install "karius-academic-system[studio,rag,formula,translate]"` -> thêm `pypdfium2`, `Pillow`, `sqlite-vec`, `latex2mathml`, `mathml2omml`, `sympy`, `argostranslate`, `faster-whisper` INT8 (tùy chọn thêm `[web-js]` với `playwright` Apache-2.0 để render trang SPA/JS ở tầng W2).
- **Tier 2 · STEM & AI Cục Bộ (`16–32 GB` RAM, khuyến nghị GPU `8–16 GB`):** thêm `docling` (`Granite-Docling V2`), `unimernet`, `pyannote.audio`, `funasr`/`sensevoice` (CJK ASR tùy chọn) và `Ollama` (`bge-m3`, `qwen2.5`) chạy 100% ngoại tuyến.
- **Tier 3 · Phòng Lab / Nhóm Nghiên Cứu (`v2.0`):** máy chủ Linux nội bộ + `kas-plugin-cloud-backends` (S3/R2/WebDAV) + cổng OAuth 2.1 + đồng bộ Merkle-DAG.

---

## 15. Đồ Thị Phụ Thuộc Gói Công Việc (`WP DAG`) & Đặc Tả `WP-1.1 -> WP-4.4`

### 15.1. Sơ Đồ Phụ Thuộc & Khả Năng Chạy Song Song (Sub-Agent Parallel Execution DAG)

```mermaid
flowchart TD
    subgraph R11["Sprint v1.1.0"]
        WP11["WP-1.1: core/constants.py & 0 mutable sc.*"]
        WP12["WP-1.2: Zotero Read-Only Bridge"]
        WP13["WP-1.3: Multilingual 99+ & 6-Genre Audio Profiles"]
        WP14["WP-1.4: Preflight Quiz Engine + MCP Progressive/Sampling/Elicitation"]
        WP15["WP-1.5: Hypothesis Fuzzing & Experience Drafts"]
        WP16["WP-1.6: PyPI OIDC, 10-Asset Release Pipeline & Plugin SDK"]
        WP17["WP-1.7: 8 Content Genres, Video & Universal Input Parity"]
        WP18["WP-1.8: 8-Layer Token Optimizer & Tiered Web W0/W1 + SSRF/IPI"]
        WP11 --> WP12
        WP11 --> WP14
        WP13 --> WP17
        WP14 --> WP18
    end

    subgraph R12["Sprint v1.2.0"]
        WP21["WP-2.1: OMML v2 (align/cases/Dirac/SI/xref)"]
        WP22["WP-2.2: Granite-Docling V2 & UniMERNet Adapters"]
        WP23["WP-2.3: SQLite Translation Memory & Context Window"]
        WP24["WP-2.4: Slide-Align, Dual-Subtitles & Archival/PII Audio"]
        WP25["WP-2.5: OpenAlex Citation Graph & Visuals+"]
        WP26["WP-2.6: KAS-VN-DocBench Real & RAG 100k int8"]
        WP27["WP-2.7: 16-Format Output Parity, Page PDF Router & QA"]
        WP28["WP-2.8: Web W2 Playwright JS, Guided Nav & Archival Snapshot"]
        WP13 --> WP24
        WP14 --> WP23
        WP17 --> WP27
        WP18 --> WP28
        WP21 --> WP26
        WP22 --> WP26
        WP27 --> WP26
    end

    subgraph R13["Sprint v1.3.0"]
        WP31["WP-3.1: HippoRAG 2 kg_triples & 2-Tier PPR"]
        WP32["WP-3.2: Late-Interaction Formula/Term Reranker"]
        WP33["WP-3.3: Merkle-DAG Multi-Device Sync"]
        WP34["WP-3.4: Dynamic kas://experience/context & Evo-Memory Bench"]
        WP35["WP-3.5: Obsidian .base & .canvas Bidirectional Sync"]
        WP25 --> WP31
        WP26 --> WP32
        WP15 --> WP34
        WP33 --> WP34
    end

    subgraph R20["Sprint v2.0.0"]
        WP41["WP-4.1: 4 Read-Only MCP Apps Sidecars"]
        WP42["WP-4.2: Plugin API v2.2 & Community Catalog"]
        WP43["WP-4.3: Opt-In OAuth 2.1 + PKCE Team Gateway"]
        WP44["WP-4.4: Clean schema_v2 Consolidation"]
        WP31 --> WP41
        WP23 --> WP41
        WP21 --> WP41
        WP16 --> WP42
        WP33 --> WP44
    end
```

### 15.2. Bảng Đặc Tả Chi Tiết 25 Gói Công Việc (`WP-1.1 -> WP-4.4`)

| Mã WP | Phiên bản | Tệp / Mô-đun Đích Chính | Ngân sách LOC ròng | Kiểm thử & Cổng nghiệm thu bắt buộc |
| --- | --- | --- | ---: | --- |
| **`WP-1.1`** | `v1.1.0` | `core/constants.py` (mới), `core/config.py`, `ops/{inspector,ingestor,indexer,transfer,dedup,auditor,reporter,explorer}.py`, `cli/commands/vault_cmds.py`, `ai/mcp_server.py` (`714 -> <= 660L`) | `-50 LOC` | `0` biến `sc.*` khả biến toàn kho (cưỡng chế AST trong `verify_security_gate.py`); mọi tệp `src/` `<= 700 LOC`. |
| **`WP-1.2`** | `v1.1.0` | `ops/zotero_bridge.py` (mới), `cli/commands/vault_cmds.py`, `ai/tool_domains/core_vault_rag.py` | `+280 LOC` | Truy vấn EAV `zotero.sqlite` (`itemData/itemDataValues/fieldsCombined/itemAttachments/deletedItems`) với `?mode=ro&immutable=1` + fallback chụp tạm trên Windows, giải mã `storage:<file>`. |
| **`WP-1.3`** | `v1.1.0` | `studio/audio/profiles.py` (mới), `studio/audio/transcriber.py` (`690 -> <= 620L`), `store/schema_v1.py`, `studio/core/engines.py` | `+190 LOC` | Tách `AudioGenreProfile` (6 thể loại học thuật), hỗ trợ `99+` ngôn ngữ + code-switching (`large-v3-turbo` INT8 MIT + tùy chọn `PhoWhisper` MIT), nhận diện ngôn ngữ từng phân đoạn + mốc chương đa ngữ, bổ sung cột additive `media_segments` (`detected_language`, `genre_profile`, `speaker_role`, `confidence`, `needs_review`); mọi tệp `<= 700 LOC`. |
| **`WP-1.4`** | `v1.1.0` | `studio/core/preflight.py` (mới, `<= 320L`), `ai/mcp_server.py`, `python_mcp_hub/{server,connect}.py`, `studio/core/translator.py`, `studio/cli.py` | `+340 LOC` | Triển khai `PreflightQuestionnaire` (probe `< 150 ms`, 5 nhóm câu hỏi trắc nghiệm thích ứng, 4 luật auto-skip, 4 kênh hiển thị MCP `elicitation/create` / AI Host JSON / CLI `--interactive` / `--profile`, khóa enum chống IPI); test JSON-RPC `sampling/createMessage` & `elicitation/create` + fallback an toàn. |
| **`WP-1.5`** | `v1.1.0` | `ops/experience_store.py`, `tests/test_fuzz_security_and_formulas.py` (mới) | `+220 LOC` | `>= 2,000` ca fuzzing `hypothesis` 0 lỗi; luồng đề xuất `draft -> approve -> active` hoạt động kèm Redaction Gate. |
| **`WP-1.6`** | `v1.1.0` | `scripts/build_release_assets.py` (mới), `scripts/evaluate_release.py` (mới), `benchmarks/baselines/v1.0.0.json` (mới), `.github/workflows/release-ai-hub.yml`, `.github/workflows/publish-pypi.yml` (mới), `docs/PLUGIN_SDK_TEMPLATE.md` (mới) | `+290 LOC` | Sửa lỗi `release-ai-hub.yml` gọi thẳng `kas_dist_compiler.py` (đầy đủ 23 skills + validator cho `advanced`); triển khai `scripts/evaluate_release.py` chấm tự động `RQI / 100` + `7 Hard Blockers` + `Delta Regression` so với `v1.0.0` baseline; đóng gói bộ **10 tệp chuẩn gắn phiên bản** (`<= 3 MB`, ZIP tái lập bit-for-bit, `kas-release-manifest-vX.Y.Z.json` kèm `rqi_scorecard`, `kas-sbom-vX.Y.Z.cdx.json`, `SHA256SUMS-vX.Y.Z.txt`) + GitHub OIDC SLSA Attestation + dry-run `twine check` / PyPI & TestPyPI OIDC. |
| **`WP-1.7`** | `v1.1.0` | `studio/core/genres.py` (mới), `studio/ingestors/video_ingestor.py` (mới), `studio/ingestors/structured_parsers.py` (mới), `studio/pipelines/studio.py` | `+340 LOC` | Triển khai `8` thể loại `ContentGenreProfile` + bộ phân loại tự động; đóng lỗ hổng Video (`.mp4/.mkv/.webm` + `TimeROI` + keyframe slide), nối hoàn chỉnh `.djvu/.mobi/.fb2/.doc`, thêm parser stdlib `.odt/.ods/.odp`, `.ipynb`, `.tex`/`.bib` và `.tiff` đa trang; bổ sung `verify_html`/`verify_markdown`/`verify_subtitles`/`verify_svg` trong `qa.py`. |
| **`WP-1.8`** | `v1.1.0` | `ai/token_budget.py` (mới, `<= 280L`), `studio/ingestors/web/{fetch,parser,scholar_search}.py`, `store/schema_v1.py`, `ai/tool_domains/digitizer_studio.py` | `+340 LOC` | Triển khai **Kiến trúc Tối ưu Token 8 Lớp** (`verbosity="compact"`, đọc 3 tầng Zoom-In, `max_context_tokens`, `estimate_tokens`, `TokenLedger` + `--max-tokens`/`--offline-only`); siết Redirect-SSRF + DNS pinning + `robots.txt` + tẩy DOM ẩn chống IPI; thêm bảng `web_cache`, dò `llms.txt`, tìm kiếm API học thuật mở `W1` và công cụ MCP `kas_web_research` (tổng `54 <= 55` tools). |
| **`WP-2.1`** | `v1.2.0` | `studio/core/formulas.py`, `media/readers/ooxml.py`, `studio/builders/{docx_elements,markup_builder}.py` | `+320 LOC` | Round-trip OMML <-> LaTeX `>= 98%` với `<m:eqArr>` + bảng Word 1x3 không viền đánh số căn phải + bookmark `\eqref`; Dirac, tensor, kiểm định SI. |
| **`WP-2.2`** | `v1.2.0` | `studio/vision/ocr_backends.py`, `media/readers/pdf.py`, `studio/core/engines.py` | `+240 LOC` | Adapter nạp lười `Granite-Docling-258M` (MIT) & `UniMERNet` (MIT/Apache-2.0) — 0 tăng cold-import ms; kiểm tra SBOM 0 copyleft (chặn `MinerU`/`PyMuPDF`/`Surya`). |
| **`WP-2.3`** | `v1.2.0` | `store/schema_v1.py`, `studio/core/translator.py` | `+260 LOC` | Bảng `translation_memory` tra cứu `< 5 ms`, khớp `glossary_hash`, giữ nguyên 100% công thức & cấu trúc bảng. |
| **`WP-2.4`** | `v1.2.0` | `studio/audio/slide_align.py` (mới), `studio/audio/profiles.py`, `studio/audio/transcriber.py`, `studio/core/translator.py` | `+320 LOC` | Khớp đúng `>= 90%` slide PDF/PPTX vào `[HH:MM:SS]`; diarization thần kinh cho `seminar_qa`/`conference_panel`; xuất biên bản & phụ đề song ngữ `.srt`/`.vtt` (`--translate-to`, `--dual-subtitles`); phục chế FFmpeg + chống lặp ảo giác cho `oral_history_archival`; ẩn danh `--anonymize-pii` cho `interview_fieldwork`; tùy chọn adapter CJK `SenseVoice`/`FunASR`. |
| **`WP-2.5`** | `v1.2.0` | `ops/citations.py`, `studio/visuals/{tables,diagrams,charts}.py` | `+380 LOC` | Gọi lô OpenAlex 50 DOI/request (`filter=doi:...\|...`, Polite Pool opt-in) vào `citation_edges`, sinh Literature Matrix `.xlsx/.docx`, validate XML 7 sơ đồ + 10 biểu đồ. |
| **`WP-2.6`** | `v1.2.0` | `benchmarks/kas_vn_docbench/`, `benchmarks/rag_scale_bench.py`, `store/search_repo.py`, `pyproject.toml` | `+310 LOC` | `KAS-VN-DocBench Real` đạt `CER < 1.5%`, `TEDS >= 0.92`; `100k` chunks `p95 < 25 ms`; siết CI `CC <= 15`, `LOC <= 700`. |
| **`WP-2.7`** | `v1.2.0` | `studio/builders/__init__.py`, `studio/builders/data_biblio_builder.py` (mới), `studio/pipelines/qa.py`, `studio/ingestors/universal_ingestor.py`, `plugins/kas-plugin-publishers/` | `+310 LOC` | Hoàn thiện đủ `16` định dạng đầu ra (`+xlsx`, `+csv/tsv` UTF-8 BOM, `+bib/ris/csl_json`, `+pdf_a`, `+odt` trong publishers); định tuyến PDF cấp từng trang (`text/OCR/VLM/HTR`); parser JATS/TEI XML; giải nén hộp cát đệ quy `.zip`/thư mục hỗn hợp chống Zip-Bomb; xanh `16/16` bộ `verify_*` trong `qa.py`. |
| **`WP-2.8`** | `v1.2.0` | `studio/ingestors/web/browser.py` (mới, `<= 280L`), `studio/cli.py`, `ai/tool_domains/digitizer_studio.py` | `+270 LOC` | Tích hợp nạp lười **`playwright` (Apache-2.0)** tầng `W2` (tự phát hiện vỏ SPA rỗng, chặn tài nguyên rác tăng tốc `3–5x`, trích Accessibility Tree + công thức KaTeX/MathJax), phiên duyệt đa bước `outline -> read_section -> follow_link -> save_to_vault` và lưu snapshot MHTML/HTML + `SHA-256` chống link rot. |
| **`WP-3.1`** | `v1.3.0` | `store/schema_v1.py`, `ops/kg/triples.py` (mới), `ops/graph_ppr.py`, `ai/rag/fusion.py` | `+360 LOC` | HippoRAG 2 (Passage + Phrase + `kg_entity_synonyms` + Recognition Memory + PPR `alpha=0.15`) nâng Multi-hop QA `Recall@10 >= +20%`. |
| **`WP-3.2`** | `v1.3.0` | `ai/rag/reranker.py` | `+190 LOC` | Late-interaction reranker cải thiện `nDCG@10` trên tập câu hỏi công thức STEM & thuật ngữ song ngữ Anh–Việt. |
| **`WP-3.3`** | `v1.3.0` | `ops/merkle_sync.py` (mới), `ops/experience_store.py` | `+340 LOC` | Đồng bộ `HLC + Merkle-DAG` + cờ cách ly `is_poisoned_flag` (OWASP ASI06), diff `< 200 ms` trên `10k` bản ghi, 0 mất dữ liệu khi xung đột. |
| **`WP-3.4`** | `v1.3.0` | `ai/mcp_server.py`, `ops/experience_store.py`, `benchmarks/evo_memory_bench.py` (mới) | `+250 LOC` | Resource `kas://experience/context?topic=...` hoạt động; `Regret Reduction >= 35%`, `Poisoning Resilience = 100%`. |
| **`WP-3.5`** | `v1.3.0` | `ops/kg/obsidian_sync.py` | `+230 LOC` | Đồng bộ 2 chiều không mất trường tùy chỉnh với tệp `.base` (Obsidian Bases) và `.canvas` (JSON Canvas 1.0). |
| **`WP-4.1`** | `v2.0.0` | `src/karius_academic_system/ai/mcp_apps/` (mới, 4 gói tĩnh thuần) | `+480 LOC` | 4 MCP Apps Sidecars vượt qua 100% kiểm định CSP/XSS, 0 inline JS nguy hiểm, Playwright E2E xanh. |
| **`WP-4.2`** | `v2.0.0` | `core/plugins.py` (v2.2), `website/` (trang danh mục plugin xác thực) | `+180 LOC` | Hook `register_mcp_apps` tương thích ngược 100% với plugin `v2.1`. |
| **`WP-4.3`** | `v2.0.0` | `python_mcp_hub/oauth2_guard.py` (mới), `python_mcp_hub/server.py` | `+310 LOC` | OAuth 2.1 + PKCE (`S256`) + RFC 9728 (`/.well-known/oauth-protected-resource`) + RFC 8707 Resource Indicators thuần stdlib; mặc định giữ `127.0.0.1` + `read_only`. |
| **`WP-4.4`** | `v2.0.0` | `store/schema_v2.py` (mới), `store/sqlite_core.py`, `pyproject.toml` | `-120 LOC` | Kho mới chỉ tạo `49` bảng chuẩn; nâng cấp tự động không mất dữ liệu từ mọi `kas.db` `v1.x`; siết CI `CC <= 12`, `LOC <= 600`, coverage `>= 85%`. |

---

## 16. Sổ Đăng Ký Rủi Ro, Chỉ Số Bắc Đẩu & Tiêu Chuẩn Đánh Giá Bản Cập Nhật

### 16.1. Sổ Đăng Ký Rủi Ro & Cơ Chế Phòng Vệ Tự Động

| STT | Rủi ro | Mức độ | Cổng chặn & Phương án giảm thiểu |
| --- | --- | --- | --- |
| 1 | **Ô nhiễm giấy phép AGPL/GPL bắc cầu** | Cao | `verify_security_gate.py` + `generate_sbom.py --verify-only` chặn cứng cả phụ thuộc trực tiếp và bắc cầu trong CI. |
| 2 | **Khóa/hỏng tệp SQLite trên thư mục đồng bộ đám mây OS** | Cao | Cấm đặt `experience_index.sqlite` trong `KAS_EXPERIENCE_DIR`; đồng bộ đa máy qua Markdown+YAML & `merkle_sync.py`. |
| 3 | **Tiêm lệnh gián tiếp (IPI) làm nhiễm độc Kho Kinh nghiệm** | Cao | Bọc `<untrusted_vault_data>`, tự hạ quyền `read_only`, `ExperienceSanitizer`, duyệt tay bản ghi `draft`, fuzzing `hypothesis`. |
| 4 | **Phình schema MCP làm giảm trí thông minh chọn tool** | Trung bình | Khóa trần `<= 55` tools, bật Progressive Discovery (`3.1 KB`, `-92.5%`), đẩy ngữ cảnh tham chiếu sang MCP Resources. |
| 5 | **Khác biệt render OMML giữa MS Word & LibreOffice Writer** | Trung bình | Kiểm định DOM qua `verify_docx()`, đo round-trip trên `KAS-VN-DocBench Real`, nhánh rơi an toàn Cambria Math Unicode. |
| 6 | **Import nhầm thư viện AI nặng ở đỉnh tệp làm chậm khởi động** | Trung bình | Nạp lười trong thân hàm + bài kiểm thử CI bắt buộc `import karius_academic_system < 25 ms`. |
| 7 | **Trượt phạm vi (Scope Creep) về lại mô hình ứng dụng đa năng cũ** | Trung bình | Áp dụng 5 rào chắn Anti-Bloat tại Mục 24 và bắt buộc phê duyệt ADR trước mọi nhánh kiến trúc mới. |

### 16.2. Bảng Chỉ Số Sức Khỏe Bắc Đẩu (`North-Star Engineering Scorecard`)

| Chỉ số Bắc Đẩu | `v1.0.0` (Hiện tại) | `v1.1.0` | `v1.2.0` | `v1.3.0` | `v2.0.0` |
| --- | ---: | ---: | ---: | ---: | ---: |
| **Trần kích thước tệp `src/` (CI)** | `<= 850L` (max `714L`) | `<= 700L` | `<= 700L` | `<= 650L` | **`<= 600L`** |
| **Trần độ phức tạp hàm `C901` (CI)** | `<= 18` | `<= 18` | `<= 15` | `<= 15` | **`<= 12`** |
| **Biến toàn cục khả biến (`sc.*`)** | `89` (tổng `251` ref) | **`0`** | **`0`** | **`0`** | **`0`** |
| **Vi phạm AST 7-Layer DAG / Ruff / Mypy** | `0 / 0 / 0` | `0 / 0 / 0` | `0 / 0 / 0` | `0 / 0 / 0` | **`0 / 0 / 0`** |
| **Độ trễ nạp lạnh gói lõi** | `1.39 ms` | `< 25 ms` | `< 25 ms` | `< 25 ms` | **`< 20 ms`** |
| **Wire schema MCP khởi động (Progressive)** | `3,070 B` | `<= 3,200 B` | `<= 3,300 B` | `<= 3,400 B` | **`<= 3,500 B`** |
| **Quy mô kiểm chứng `rag_scale_bench`** | `10k` chunks | `10k` chunks | `100k` chunks | `100k` (+Multi-hop) | **`100k` (`p95 < 20 ms`)** |
| **Số lượng bài kiểm thử tự động (`pytest`)** | `279` | `>= 320` | `>= 370` | `>= 420` | **`>= 480` (cov `>= 85%`)** |

### 16.3. Tiêu Chuẩn & Hệ Thống Đánh Giá Toàn Diện Cho Mỗi Bản Cập Nhật (`KAS Release Quality Index — RQI`)

Mỗi bản cập nhật của KAS (`PATCH`, `Pre-release`, `MINOR`, `MAJOR`) không bao giờ được phát hành theo cảm tính mà bắt buộc vượt qua **hệ thống đánh giá định lượng 2 tầng + quy trình khép kín 3 pha** thực thi tự động bằng **`scripts/evaluate_release.py` (`v1.1.0`)**:

#### 16.3.1. Tầng 1 — 7 Cổng Chặn Cứng Không Thương Lượng (`Zero-Tolerance Hard Blockers`)
Chỉ cần **1 trong 7 cổng** dưới đây thất bại, hệ thống đánh dấu **`NO-GO`** tuyệt đối (chặn xuất bản trong CI, bất kể tổng điểm RQI):

1. **Kiến trúc & Mã sạch (`Architecture & Clean Code`):** `0` vi phạm AST 7-Layer DAG, `0` lỗi Ruff (`E,F,W,I,B,UP,SIM,PERF,PIE` + trần `C901` của phiên bản), `0` lỗi Mypy trên `100%` tệp, `0` tệp vượt trần `LOC`, `0` biến `sc.*` khả biến (`v1.1+`), `0` TODO/FIXME mới trong lõi `src/`.
2. **Bảo mật, Bản quyền & Zero-Leak (`Security & Supply Chain`):** `0` secret / Drive ID / đường dẫn cá nhân hardcode, `0` phụ thuộc AGPL/GPL (kể cả bắc cầu qua `generate_sbom.py --verify-only`), `0` lỗi fuzzing `hypothesis` (`v1.1+`), nguyên vẹn 3 lớp phòng vệ MCP `2026-07-28` (`read_only` mặc định, `VaultRootJail`, `<untrusted_vault_data>` + IPI auto-downgrade), `0` lộ PII.
3. **Toàn vẹn Dữ liệu & Di trú Không Mất Mát (`Zero Data Loss`):** `auto_upgrade_legacy_db()` nâng cấp sạch mọi ảnh chụp `kas.db` cũ (`v1.0 -> vN`) đạt `PRAGMA integrity_check = ok`, `0` mất bản ghi, `RPO = 0` và `RTO < 60s`.
4. **Kiểm thử Đa Hệ Điều Hành (`Cross-OS Parity`):** `100%` `pytest` xanh trên Linux Python `3.11 / 3.12 / 3.13` và Windows `3.12` (`PYTHONUTF8=1`), `0` test bỏ qua âm thầm (`silent skip`).
5. **Độ Chính Xác Học Thuật & Đa Định Dạng (`Academic Fidelity`):** `KAS-VN-DocBench` đạt `100%` pass (`Formula Lock = 100%`, `FPR >= 0.97`, `OMML Round-Trip >= 98%`), xanh toàn bộ bộ kiểm định cấu trúc đầu ra `verify_*` (`16/16` từ `v1.2`), Track-2 SSOT pass `kas_dist_compiler.py --verify` + `validate_package.py`.
6. **Tương Thích Hợp Đồng, Plugin & Tài Liệu Sống (`Contract Parity`):** `export_website_catalog.py --check` PASS, `100%` cân bằng 5 từ điển `i18n` VI/EN của `website/`, `2` plugin chính thức (`cloud-backends`, `publishers`) xanh smoke-test, `connect.py doctor` xanh.
7. **Đóng Gói & Chứng Thực Release (`Reproducible Packaging`):** Đúng bộ `10` tệp chuẩn gắn phiên bản (`< 3.0 MB`), ZIP tái lập bit-for-bit, `twine check` + `sha256sum -c` PASS, `0` emoji trong mã nguồn/tài liệu/commit.

#### 16.3.2. Tầng 2 — Thang Điểm Định Lượng 7 Chiều (`KAS Release Quality Index — RQI / 100 Điểm`)

| Chiều đánh giá | Trọng số | Bộ chỉ số đo tự động bởi `scripts/evaluate_release.py` |
| --- | ---: | --- |
| **1. Kiến trúc & Chất lượng Mã nguồn** | **`15%`** | `max_loc`/`avg_loc` của `src/`, `p95_cc`/`max_cc`, độ phủ `pytest-cov %`, số cảnh báo tĩnh = `0`. |
| **2. Bảo mật, Quyền riêng tư & An toàn Agentic** | **`20%`** | Độ phủ phòng vệ OWASP Agentic Top 10 (`ASI01..ASI10`), `Poisoning Resilience`, chống Redirect-SSRF & Hidden-DOM IPI trên web, số ca `hypothesis` fuzzing xanh, SBOM & SLSA Attestation. |
| **3. Độ chính xác Học thuật, Đa ngữ & Đa định dạng** | **`20%`** | `CER (NFC)`, `WER` (đa ngôn ngữ & 6 thể loại âm thanh), `FPR`, `TEDS`, `OMML Round-Trip`, `Glossary Compliance`, điểm QA trên `8` thể loại & `16` đầu ra. |
| **4. Hiệu năng, Độ trễ & Khả năng Mở rộng** | **`15%`** | Cold import (`< 25 ms`), RAM nền MCP (`<= 45 MB`), `rag_scale_bench` (`p50`/`p95` trên `10k`/`100k`, `MRR@10`, `nDCG@10`, Multi-hop `Recall@10`), tốc độ Merkle diff & `O(1)` delta. |
| **5. Giao thức AI, Kinh tế Token & UX/DX** | **`15%`** | Wire schema Progressive (`<= 3,500 B`), hiệu quả nén 8 lớp Token Optimizer (`compact` handles `-65..85%`, chưng cất web `-85..95%`, `Translation Memory`, Diff-Only), chất lượng `PreflightQuestionnaire` (`TTFV < 120s`, `<= 5` câu 1 lượt), `WCAG 2.2 AA`. |
| **6. Bền bỉ Vận hành, Di trú & Lưu trữ Dài hạn** | **`10%`** | Tỷ lệ pass nâng cấp `kas.db` từ mọi phiên bản cũ, checkpoint/resume khi ngắt giữa chừng, `kas doctor --deep`, xác minh SHA-256 `RO-Crate`. |
| **7. Đóng gói, Tài liệu Sống & Tính Tái Lập** | **`5%`** | Tái lập bit-for-bit ZIP/Wheel, đồng bộ `website/` + `README` + `CHANGELOG` + `examples/` Cookbook + bảng *"Tôi nên tải tệp nào?"* trong Release Notes. |

- **Thang xếp hạng phát hành (`RQI Grade`):**
  - **`Hạng S` (`>= 95.0 / 100` + `7/7` Hard Blockers PASS):** Chuẩn xuất sắc — bắt buộc cho bản **`MAJOR` (`v2.0.0`)** và mốc **LTS**.
  - **`Hạng A` (`88.0 – 94.9 / 100` + `7/7` Hard Blockers PASS):** Chuẩn Production — đủ điều kiện phát hành **`MINOR`** & **`PATCH`** chính thức lên GitHub Releases & PyPI.
  - **`Hạng B` (`80.0 – 87.9 / 100` + `7/7` Hard Blockers PASS):** Chỉ được phép phát hành **`Pre-release` (`-rc`/`-beta`)** lên `TestPyPI`, bắt buộc khắc phục hạng mục yếu trước khi nâng bản chính thức.
  - **`NO-GO` (`< 80.0 / 100` hoặc thiếu bất kỳ Hard Blocker nào):** Chặn phát hành tự động.

#### 16.3.3. Ngân Sách Chống Thoái Lui Một Chiều (`Delta Regression Budget` So Với Bản `v_{n-1}`)
Mọi bản cập nhật đều được đối chiếu tự động với ảnh chuẩn của bản tiền nhiệm (`benchmarks/baselines/v<prev>.json`):
- **Độ chính xác học thuật & Bảo mật (`Zero Regression`):** `CER` và `WER` không được xấu hơn quá `+0.1%`; `OMML Round-Trip`, `FPR`, `TEDS`, `MRR@10` và `Poisoning Resilience` **tuyệt đối không giảm (`delta >= 0`)**.
- **Hiệu năng & Bộ nhớ (`Bounded Budget`):** Cold import tăng tối đa `<= +2 ms` (và luôn `< 25 ms`); `rag_scale_bench p95` tăng tối đa `<= +5%`; RAM nền MCP tăng tối đa `<= +3 MB`; tổng `src/` tăng ròng đúng ngân sách WP (`<= 58,000 LOC`).
- **Kỷ luật Kiểm thử (`Test Ratchet`):** Mỗi commit `fix:` bắt buộc kèm tối thiểu `1` regression test; tổng số bài test và `% coverage` chỉ được giữ nguyên hoặc tăng.

#### 16.3.4. Ma Trận Phạm Vi Đánh Giá Theo Loại Bản Cập Nhật

| Loại bản cập nhật | Ngưỡng `RQI` tối thiểu | Phạm vi đánh giá bổ sung bắt buộc (ngoài `7/7` Hard Blockers & `Delta Regression`) |
| --- | :---: | --- |
| **`PATCH`** (`v1.x.y`) | **`>= 88` (Hạng A)** | Regression test khóa chết lỗi vừa sửa + kiểm tra di trú `kas.db` không phá hủy + SLA vá bảo mật `<= 7 ngày`. |
| **`Pre-release`** (`-rc`/`-beta`) | **`>= 80` (Hạng B)** | Chạy đủ benchmark mở rộng (`100k` / `DocBench Real`), công bố rõ `Known Limitations`, chỉ xuất bản lên `TestPyPI`. |
| **`MINOR`** (`v1.1`–`v1.3`) | **`>= 88` (Hạng A)** | Đạt `100%` `Stage-Gate Go` + kiểm thử trực tiếp trên ít nhất `2` AI Host thật (`Antigravity` / `Claude Code` / `Codex` / `Cursor`) + **Clean-Room Install Test** trên virtualenv trắng (Linux & Windows). |
| **`MAJOR`** (`v2.0.0`) | **`>= 95` (Hạng S)** | Toàn bộ yêu cầu `MINOR` + kiểm toán bảo mật độc lập (CSP/XSS/OAuth 2.1/OWASP ASI01..10) + diễn tập nâng cấp từ mọi `kas.db` `v1.0 -> v1.3` + kiểm chứng thoát khóa `RO-Crate` 100% + Playwright E2E cho 4 MCP Apps Sidecars. |

#### 16.3.5. Chu Trình Đánh Giá 3 Pha Khép Kín Cho Mỗi Bản Phát Hành
1. **Pha 1 · Tiền Phát Hành (`Pre-Release Automated Gate`):** Chạy `scripts/evaluate_release.py --baseline benchmarks/baselines/v<prev>.json` -> sinh kết quả chấm điểm `rqi_scorecard` nhúng trực tiếp vào `kas-release-manifest-vX.Y.Z.json` (giữ nguyên trần `10` tệp release) và chèn bảng tóm tắt vào Release Notes.
2. **Pha 2 · Kiểm Định Phòng Sạch & Smoke-Test Trực Tiếp (`<= 15 phút` sau khi publish):** Cài mới 100% từ tệp `.whl`/PyPI trong môi trường trắng (không có cây mã nguồn git) -> kiểm chứng `kas version`, `kas vault init`, 1 quy trình `kas studio pipeline` mẫu, `kas-connect doctor`, `sha256sum -c`, `gh attestation verify` và xác nhận `HTTP 200` trên GitHub Pages.
3. **Pha 3 · Hậu Kiểm `72 giờ` & Kết Tinh Kinh Nghiệm (`Post-Release Review`):** Giám sát Issue/báo cáo cài đặt đa OS trong 72 giờ đầu (sẵn sàng quy trình yank PyPI / phát hành `PATCH` khẩn nếu có lỗi nghiêm trọng P0); khóa chuẩn `benchmarks/baselines/vX.Y.Z.json` làm sàn so sánh cho bản sau và lưu kết quả + bài học rút ra vào **Kho Kinh Nghiệm Tích Lũy (`ExperienceStore`)**.

---

## 17. Bảo Tồn Dữ Liệu Học Thuật Dài Hạn (10–30 Năm) & Chiến Lược Thoát Khóa

Một kho tri thức học thuật có vòng đời dài hơn bất kỳ phần mềm hay mô hình AI cụ thể nào. Do đó, KAS cam kết **tuyệt đối không khóa chặt dữ liệu người dùng (Zero Vendor/Format Lock-In)**:

1. **Chuẩn Định Dạng Lưu Trữ Mở & Trường Tồn (Archival Standards):**
   - **Văn bản & Ghi chú:** 100% UTF-8 chuẩn **Unicode NFC** Markdown + YAML Frontmatter (`notes`, `experience_store`).
   - **Thư mục Trích dẫn:** Xuất chuẩn **BibTeX (`.bib`)**, **RIS (`.ris`)** và **CSL-JSON** (`v1.2`) đọc thẳng trên Zotero, JabRef, Pandoc, LaTeX.
   - **Ấn phẩm & Hình ảnh:** Word **OOXML `.docx`** chuẩn ISO/IEC 29500-1 (OMML), **HTML5 + MathML** không phụ thuộc CDN, **SVG vector** độc lập, và **PDF/A-2b** (khi bật `ocrmypdf`) phục vụ lưu trữ thư viện dài hạn.
   - **Gói Nghiên cứu Tái lập (`v1.3` — `RO-Crate` / `BagIt`):** Bổ sung lệnh `kas vault export-archive --format ro-crate` đóng gói toàn bộ tài liệu, ghi chú, trích dẫn, sơ đồ và đồ thị tri thức kèm `ro-crate-metadata.json` + bảng kiểm toàn vẹn **SHA-256** (`manifest-sha256.txt`) đạt chuẩn khoa học mở (FAIR Data: Findable, Accessible, Interoperable, Reusable).
2. **Chiến Lược Thoát Khóa 1 Lệnh (Guaranteed Exit Strategy):**
   - Ngay cả khi không còn cài đặt KAS sau 10–20 năm, `100%` tài liệu gốc, ghi chú liên kết `[[wikilinks]]`, bài học kinh nghiệm, trích dẫn `.bib`, bảng biểu `.xlsx` và sơ đồ `.svg` vẫn đọc, tìm kiếm và biên tập nguyên vẹn bằng công cụ hệ điều hành tiêu chuẩn, Obsidian, Zotero hoặc Microsoft Word/LibreOffice.

---

## 18. Liêm Chính Học Thuật, Đạo Đức AI, Bản Quyền & Quyền Riêng Tư Dữ Liệu

Trong môi trường đại học và viện nghiên cứu, tính xác thực, đạo đức dữ liệu và tuân thủ pháp lý là điều kiện tiên quyết để được tin dùng:

1. **Chuỗi Truy Xuất Nguồn Gốc Bất Biến (Zero-Fabrication Provenance):**
   - Mọi kết quả truy hồi RAG, ô trong Ma trận Tổng quan Tài liệu (`Literature Matrix`), đoạn dịch thuật và trích xuất `kg_triples` đều bắt buộc gắn tọa độ nguồn kiểm chứng được (`doc_uid`, `sha256`, `page`, `chunk_id` hoặc mốc `[HH:MM:SS]`).
   - Nghiêm cấm tự ý bịa trích dẫn (hallucinated DOI/citation) hoặc tóm tắt lược bỏ ngầm (được kiểm soát tự động bằng `Omission Guard` & `FPR >= 0.92` trong `faithful_cleaner.py` và `kas_project_bootstrap.py`).
2. **Ẩn Danh Dữ Liệu Nghiên Cứu & Tuân Thủ Pháp Lý Dữ Liệu Cá Nhân (`GDPR` / `Nghị định 13/2023/NĐ-CP`):**
   - Mở rộng `foundation/redaction.py` ở `v1.2` thêm chế độ tùy chọn **Academic PII Anonymization** (`--anonymize-pii`): tự động thay thế tên đối tượng phỏng vấn, số điện thoại, số CCCD/CMND, email, địa chỉ trong biên bản gỡ băng điền dã/y tế/xã hội học thành mã giả danh nhất quán (`[INFORMANT_01]`, `[PHONE_REDACTED]`) trước khi đưa qua bước dịch thuật hoặc xử lý AI, đáp ứng nguyên tắc bảo vệ dữ liệu nghiên cứu theo **Nghị định 13/2023/NĐ-CP (Việt Nam)** và **Điều 89 GDPR**.
3. **Quản Trị Bản Quyền Tập Dữ Liệu Kiểm Thử (`KAS-VN-DocBench Real`):**
   - Mọi mẫu tài liệu thật đưa vào `benchmarks/kas_vn_docbench/real_corpus/` (`v1.2`) bắt buộc thuộc giấy phép mở (**CC0**, **CC-BY 4.0**, **Public Domain**) hoặc do tác giả đóng góp có ghi rõ nguồn trong `THIRD_PARTY_NOTICES.md`; cấm tuyệt đối đưa sách giáo trình hay bài báo thương mại có bản quyền vào kho git.
4. **Ranh Giới Đóng Góp Bản Quyền Hai Luồng (`ADR-005`):**
   - Track 2 (`digitizer_ssot/`, **Apache-2.0**) giữ độc lập hoàn toàn với Track 1 (`src/`, `python_mcp_hub/`, `plugins/`, **Proprietary**); mọi đóng góp vào `digitizer_ssot/` tuân thủ tiêu chuẩn DCO (Developer Certificate of Origin) và chỉ dùng thư viện chuẩn Python.

---

## 19. Chuẩn Xuất Bản Học Thuật Quốc Tế & Quy Trình Biên Tập Thực Tiễn

Để đầu ra của KAS đi thẳng vào luận văn, bài báo tạp chí và hồ sơ khoa học mà không cần định dạng lại thủ công:

| Chuẩn xuất bản / Nhận diện | Hỗ trợ ở `v1.0.0` | Hoàn thiện ở `v1.1 -> v1.3` |
| --- | --- | --- |
| **Chuẩn Hành chính & Luận văn VN (Nghị định 30/2020/NĐ-CP & TCVN)** | Preset `academic_vn` (Times New Roman 13pt, A4, lề 3-2-2.5-2.5 cm, `kas_academic_12pt`) | Bổ sung mẫu tiêu đề chương/mục lục bảng biểu/mục lục hình vẽ tự động chuẩn đại học Việt Nam và kiểm tra lỗi chính tả thanh điệu hiện đại/cổ điển. |
| **Chuẩn Bảng & Trích dẫn APA 7th** | Bảng 3 đường kẻ APA 7th (`DOCX/XLSX/PDF/HTML/MD/LaTeX`), xuất BibTeX/APA7 cơ bản | Đồng bộ trọn bộ **CSL-JSON** (`v1.2`), hỗ trợ thêm định dạng trích dẫn **IEEE**, **Chicago/Turabian** và **Vancouver** (y sinh). |
| **Định danh Bền vững Học thuật (PIDs)** | Trích DOI, arXiv, ISBN cục bộ | Mở rộng nhận diện & liên kết **ORCID** (tác giả), **ISSN** (tạp chí), **ROR** (viện/trường) qua OpenAlex opt-in để hợp nhất tên tác giả trùng nhau trong đồ thị tri thức. |
| **Luồng Bài báo -> Thuyết trình & Tổng quan** | Xuất PPTX qua `kas-plugin-publishers`, bảng ma trận tài liệu cơ bản | Tự động hóa chuỗi 1 lệnh: `Tập PDF/Zotero` -> `Literature Review Matrix (.xlsx/.docx)` + `Sơ đồ tiến triển lịch sử (Timeline SVG)` + `Bộ slide bảo vệ (.pptx)`. |

---

## 20. Trải Nghiệm Người Dùng (UX/DX), Tiếp Cận `WCAG 2.2 AA` & Tương Thích Đa Hệ Điều Hành

### 20.1. Ma Trận Tương Thích Đa Nền Tảng (Cross-OS Engineering Parity)

| Nền tảng / Môi trường | Thách thức đặc thù | Cam kết kỹ thuật của KAS (`v1.0 -> v2.0`) |
| --- | --- | --- |
| **Windows 11 (kể cả Smart App Control)** | Chặn tệp `.exe`/`.dll` không ký số, giới hạn đường dẫn `260` ký tự, bảng mã CP1252/CP1258, khóa tệp SQLite (`WinError 32`) | Lõi 100% Pure Python không nhị phân rời; hỗ trợ tiền tố đường dẫn dài `\\?\` (`v1.1`); ép `UTF-8` toàn cục; đóng handle SQLite an toàn trong `try/except`; CI chạy thật trên `windows-latest` mọi PR. |
| **macOS (Apple Silicon M-series)** | Đường dẫn `/Users/...`, phông chữ hệ thống, tận dụng Metal/CoreML | Chuẩn hóa đường dẫn POSIX + redaction `<USER_HOME>`; hỗ trợ mượt `Ollama` (Metal) và `faster-whisper` CPU/CoreML; bổ sung job CI macOS tự chọn cho bản phát hành. |
| **Linux Desktop & Server Không Màn Hình** | Tuân thủ `XDG_CONFIG_HOME` / `XDG_CACHE_HOME`, cài đặt trong container không quyền root | Tự phát hiện thư mục XDG chuẩn, chạy tốt với `pip install --user` hoặc `uvx`; CI chạy ma trận 3 phiên bản Python `3.11`, `3.12`, `3.13`. |
| **WSL2 & Android (Termux)** | Ánh xạ đường dẫn `/mnt/c/...`, bộ nhớ RAM hạn chế | Chạy trọn vẹn ở **Tier 0** (`< 64 MB` RAM) mà không cần cài ứng dụng APK riêng; hỗ trợ phát hiện đường dẫn kho an toàn qua `VaultRootJail`. |

### 20.2. Trải Nghiệm Khởi Tạo (DX/UX) & Khả Năng Tiếp Cận (`WCAG 2.2 AA`)
- **Mục tiêu Thời gian Đạt Giá trị Đầu tiên (`TTFV < 120 giây`):** Từ lúc chạy `pip install karius-academic-system` (hoặc `uvx`) -> `kas-connect install` -> `kas vault init` -> truy vấn Hybrid RAG & dựng công thức OMML đầu tiên mất dưới 2 phút.
- **Trải Nghiệm Lựa Chọn Trắc Nghiệm 1 Lượt Không Mệt Mỏi (`Preflight Quiz`):** Trước tác vụ lớn, người dùng chỉ cần xác nhận `2–5` câu hỏi trắc nghiệm có sẵn `(Đề xuất)` (bằng `Enter`, click widget AI Host, hoặc gõ tắt `"1A 2D 3A,B"` / `"OK"`) và có thể lưu thành `--profile` tái dùng cho mọi lần sau.
- **Chẩn đoán Có Hướng dẫn Hành động:** Mọi thông báo lỗi CLI song ngữ VI/EN đều kèm mã lỗi và lệnh khắc phục gợi ý; bổ sung `kas doctor --fix` (tự tạo thư mục thiếu, sửa quyền, chạy `maintain_db`) và sinh auto-completion cho `PowerShell`, `bash`, `zsh` (`v1.1`–`v1.2`).
- **Tiêu chuẩn Tiếp cận `WCAG 2.2 AA`:**
  - Mọi sơ đồ và biểu đồ SVG sinh bởi `studio/visuals/` (`v1.1`–`v1.2`) tự động gắn `<title>`, `<desc>`, `role="img"`, `aria-labelledby` cho trình đọc màn hình, đồng thời hỗ trợ bảng màu **Okabe-Ito** an toàn cho người khiếm thị màu (colorblind-safe palette).
  - Trang web chính thức `website/` và 4 **MCP Apps Sidecars** (`v2.0`) đạt độ tương phản `>= 4.5:1` ở cả hai chế độ Sáng/Tối, điều hướng đầy đủ bằng bàn phím (`Tab`/`Esc`/phím tắt) và đúng ngữ nghĩa ARIA.

---

## 21. Vận Hành Bền Bỉ, Quan Sát Cục Bộ, Sao Lưu & Khôi Phục Thảm Họa (`RPO/RTO`)

1. **Quan Sát Hệ Thống 100% Cục Bộ (Local-Only Structured Observability):**
   - Nhật ký vận hành định dạng JSONL xoay vòng có giới hạn dung lượng (mặc định tối đa `10 MB x 3` tệp), mọi dòng log bắt buộc chạy qua `foundation/redaction.py` để tuyệt đối không ghi lọt token hay đường dẫn cá nhân; **0 gửi telemetry ra ngoài**.
   - Nâng cấp `kas doctor --deep` (`v1.1`) kiểm tra đồng bộ 6 lớp: `PRAGMA integrity_check`, đối khớp số hàng `items <-> items_fts` & `doc_chunks <-> chunks_fts`, phát hiện vector mồ côi, dung lượng đĩa còn trống, tình trạng optional engines và xác minh cache `ExperienceStore` nằm ngoài thư mục cloud.
2. **Cam Kết Sao Lưu & Khôi Phục Thảm Họa (`RPO / RTO`):**
   - **`RPO = 0`** cho mọi ghi nhận đã commit nhờ `SQLite WAL` + ghi nguyên tử (`.tmp -> os.replace`) trên tệp Markdown/JSON.
   - **`RTO < 60 giây`** qua lệnh mới `kas db snapshot` / `kas db restore` (`v1.1`) dùng SQLite Online Backup API kèm kiểm chứng `SHA-256`.
   - **Phục hồi Đứt Điện Giữa Chừng:** Mọi tác vụ số hóa/dịch thuật/OCR hàng trăm trang lưu checkpoint từng đơn vị vào `.kas_jobs/`, chạy lại tiếp nối ngay từ trang đang dở mà không mất công xử lý lại từ đầu.
   - **Hoàn tác Tức thì:** Mọi thao tác đổi tên, di chuyển, cách ly trùng lặp đều ghi vào **Unified Undo Journal** để khôi phục bằng 1 lệnh `kas undo`.
3. **Quy Trình Xử Lý Lỗ Hổng Bảo Mật (`SECURITY.md`):**
   - Thiết lập chính sách báo cáo lỗ hổng có trách nhiệm qua GitHub Security Advisories (GHSA) với cam kết phản hồi trong `<= 48 giờ`, phát hành bản vá `PATCH` cho lỗ hổng nghiêm trọng trong `<= 7 ngày` kèm cập nhật CycloneDX SBOM.

---

## 22. Kinh Tế Token & Kiến Trúc Tối Ưu Tiêu Hao Token 8 Lớp (`Token FinOps`)

Sinh viên, nghiên cứu sinh và phòng thí nghiệm thường làm việc với hạn mức token / API giới hạn. Thay vì chỉ tối ưu đơn lẻ một vài khâu, KAS thiết kế **Kiến Trúc Tối Ưu Tiêu Hao Token 8 Lớp (`ai/token_budget.py`, `v1.1 -> v1.2`)** bịt kín toàn bộ 8 điểm rò rỉ token trong vòng đời làm việc giữa người dùng, tài liệu/web và nền tảng AI:

### 22.1. Ma Trận 8 Lớp Giảm Tiêu Hao Token Xuyên Suốt Hệ Thống

| Lớp | Tên cơ chế (`Mô-đun`) | Cơ chế kỹ thuật cụ thể | Mức giảm tiêu hao token đo được / mục tiêu |
| ---: | --- | --- | --- |
| **1** | **Nén Giao Thức MCP & Phản Hồi Handle** (`ai/mcp_server.py`, `ai/token_budget.py`, `v1.0`–`v1.1`) | **Progressive Discovery** nạp `4` công cụ định tuyến (`3,070 B` thay vì `53–54` tool = `41 KB`) + tự thu hồi miền công cụ không dùng; chuẩn **`verbosity="compact"`** (mặc định trên MCP) cắt trường `null`/rỗng và trả **URI Handle** (`kas://vault/.../chunk/42`) thay vì đổ 50 KB nguyên văn vào lịch sử chat. | **`-92.5%` schema nền**; **`-65% đến -85%` tool-result tokens** |
| **2** | **Đọc Ngữ Cảnh 3 Tầng Zoom-In** (`ai/rag/service.py`, `ai/tool_domains/`, `v1.1`) | Thay vì nạp trọn tệp PDF/DOCX dài vào cửa sổ ngữ cảnh: **Tầng 1** chỉ trả Mục lục + thống kê (`~150` tokens) -> **Tầng 2** trích đúng đoạn/trang/mốc `[HH:MM:SS]` khớp truy vấn (`~400–800` tokens, khử trùng lặp đoạn gối đầu, cắt đúng ranh giới câu) -> **Tầng 3** chỉ đọc toàn văn khi có yêu cầu tường minh; khóa trần cứng `max_context_tokens` (mặc định `4,000`). | **`-70% đến -90%` input tokens** trên phiên hỏi-đáp tài liệu dài |
| **3** | **Chưng Cất Web Sang Markdown Có Trọng Tâm** (`studio/ingestors/web/`, `v1.1`–`v1.2`) | Ưu tiên đọc **`/llms.txt`** và **API học thuật mở (`W1`)** trước HTML; lọc bỏ 100% script/CSS/nav/footer/cookie/quảng cáo/DOM ẩn (`150–500 KB` HTML -> `3–8 KB` Markdown+LaTeX); chế độ `outline` (`~200` tokens) + `focus_query` chỉ trích đoạn liên quan. | **`-85% đến -95%` tokens** mỗi trang web nghiên cứu |
| **4** | **Bộ Nhớ Đệm Đa Tầng SQLite** (`web_cache` `v1.1`, `translation_memory` `v1.2`, `chunk_sha256`) | Tra cứu `O(1)` theo `source_sha256 + glossary_hash` (`translation_memory`), theo `url_norm + ETag + content_sha256` (`web_cache`) và `chunk_sha256` (chỉ trích xuất lại `kg_triples`/embedding cho đoạn thực sự thay đổi nội dung). | **`-60% đến -90%` tokens** khi sửa bản thảo lặp lại & tra cứu web lặp lại |
| **5** | **Tối Ưu Prompt Caching Của AI Host** (`ai/mcp_server.py`, `ops/experience_store.py`, `v1.1`) | Đóng gói MCP Resources (`kas://experience/context`, `AcademicGlossary`, quy tắc định dạng) theo cấu trúc **Tiền tố tĩnh bất biến đặt trước — Dữ liệu thay đổi đặt sau** kèm `sort_keys=True` để tối đa hóa tỷ lệ hit **Prompt Cache** trên Claude, Gemini và OpenAI/Codex. | **`-50% đến -90%` chi phí input cached tokens** trên phiên dài nhiều lượt |
| **6** | **Vá Chỉ-Khác-Biệt & Mặt Nạ Giữ Chỗ** (`faithful_cleaner.py`, `formulas.py`, `translator.py`) | **Diff-Only Verifier** yêu cầu AI chỉ trả mảng vá JSON `{block_id, before, after}` thay vì chép lại toàn trang; **`mask_formulas()` & `mask_code_blocks()`** thay khối LaTeX/OMML/mã nguồn dài bằng thẻ ngắn `⟦EQ_01⟧`, `⟦CODE_02⟧` trước khi gửi AI. | **`-75%` output tokens** soát lỗi; **`-20% đến -40%` tokens** trên tài liệu STEM/Code |
| **7** | **Đẩy Tác Vụ Xác Định Về Thuần Python (`0` Token)** (`genres.py`, `preflight.py`, `formulas.py`, `visuals/`) | Chạy 100% cục bộ bằng thuật toán Python (**0 token LLM**) cho: nhận diện 55+ định dạng & 8 thể loại, quét phiếu hỏi tiền xử lý (`< 150 ms`), chuẩn hóa NFC/`PersonalLexicon`, chuyển đổi `OMML <-> LaTeX <-> MathML`, sinh 7 sơ đồ/10 biểu đồ/bảng APA 7th, lọc BM25 + `sqlite-vec` + PPR. | **`-100%` token** cho mọi bước tiền/hậu xử lý và cấu trúc xác định |
| **8** | **Đồng Hồ Ngân Sách & Bộ Ngắt Mạch** (`ai/token_budget.py`, `v1.1`) | Hàm `estimate_tokens()` thuần Python (tính chính xác cả tiếng Việt đa dấu, Latin và CJK không phụ thuộc `tiktoken`); dự báo trước qua `kas studio estimate` & phiếu `PreflightQuestionnaire`; ghi sổ **`TokenLedger`** cục bộ (0 telemetry); tự động ngắt an toàn khi chạm trần `--max-tokens` hoặc chạy **`--offline-only`** (`Ollama`/`Argos`/`local_vi_nfc:256`). | **0 phát sinh chi phí ngoài dự kiến**; cho phép vận hành **`0` token cloud** toàn phần |

### 22.2. Dự Toán Tiết Kiệm Thực Chiến Theo Kịch Bản Nghiên Cứu

| Kịch bản làm việc thực tế | Cách làm thông thường (đổ thô vào LLM) | Chạy qua KAS (`v1.1 -> v1.2` Token Optimizer) | Mức tiết kiệm ròng |
| --- | ---: | ---: | ---: |
| **1. Phiên hỏi-đáp MCP 15 lượt trên kho 500 PDF** | `~280,000` tokens (nạp 53 tool schema + đổ đoạn dài lặp lại) | `~32,000` tokens (Progressive + `compact` handles + Zoom-In 3 tầng) | **`-88.6%`** |
| **2. Đọc & tổng hợp 5 trang tài liệu kỹ thuật/bài báo web** | `~240,000` tokens (HTML thô 5 trang đầy nav/script) | `~14,000` tokens (`W0`/`llms.txt` + `outline` + `focus_query` + `web_cache`) | **`-94.2%`** |
| **3. Dịch song ngữ & sửa 3 vòng bản thảo luận văn 40 trang STEM** | `~195,000` tokens (dịch lại toàn văn & công thức qua 3 vòng) | `~42,000` tokens (`mask_formulas` + `translation_memory` + Diff-Only) | **`-78.5%`** |
| **4. Tiền xử lý, chuẩn hóa NFC, tạo bảng APA & biểu đồ SVG** | `~35,000` tokens (nhờ LLM viết lại & kiểm tra thủ công) | **`0` tokens** (100% Pure-Python deterministic offloading) | **`-100%`** |

---

## 23. Cộng Đồng, Tài Liệu Sống (`Cookbook`) & Mô Hình Bền Vững Dài Hạn

1. **Hệ Thống Tài Liệu Sống Chống Lệch Mã (Living Docs Parity):**
   - Toàn bộ danh mục lệnh CLI và công cụ MCP trên `website/` được xuất tự động từ mã nguồn qua `scripts/export_website_catalog.py --check` (chặn PR nếu tài liệu lệch code).
   - Bổ sung thư mục **`examples/` Academic Cookbook (`v1.1`–`v1.2`)** gồm 4 kịch bản thực hành chạy được ngay: (1) Xử lý luận văn STEM nhiều công thức OMML; (2) Số hóa & dịch song ngữ tài liệu Nhân văn/Hán–Việt; (3) Gỡ băng âm thanh đa ngôn ngữ & đa thể loại (bài giảng khớp slide, hội thảo Q&A song ngữ, phỏng vấn điền dã ẩn danh PII); (4) Kết nối Zotero + Obsidian + Antigravity/Claude Code.
2. **Hạ Tầng Đóng Góp Mở Chuẩn Mực (`v1.1`):**
   - Bổ sung `CONTRIBUTING.md`, `SECURITY.md`, mẫu Issue/PR (kèm checklist 7-Layer DAG, Zero-AGPL, Dual-Track License) và phân loại tác vụ khởi đầu cho cộng đồng (`DOMAIN_LEXICON_PACKS` theo chuyên ngành Y/Luật/Kinh tế/Triết học, bộ mẫu `CC-BY` cho `KAS-VN-DocBench`, bảng màu/biểu đồ mới, và plugin cộng đồng trên SDK Template).
3. **Tính Bền Vững Dài Hạn Của Mô Hình Bản Quyền Hai Luồng (`ADR-005`):**
   - **Track 2 (`digitizer_ssot/`, Apache-2.0)** và **Plugin API mở** bảo đảm sự lan tỏa rộng rãi trên toàn bộ hệ sinh thái AI và học thuật mở.
   - **Track 1 (`src/`, `python_mcp_hub/`, `plugins/`, Proprietary)** giữ quyền định hướng kiến trúc nhất quán, bảo vệ chất lượng lõi không bị phân mảnh, đồng thời tạo tiền đề bền vững cho các gói hỗ trợ triển khai phòng thí nghiệm / trường đại học (`Tier 3`) trong tương lai mà **không bao giờ thu phí hay khóa dữ liệu cá nhân của người nghiên cứu**.

---

## 24. Năm Rào Chắn Anti-Bloat, Cổng `Go/No-Go`, Chuẩn Hóa Tệp Releases & Checklist Sprint `v1.1.0`

### 24.1. Năm Rào Chắn Bất Biến (Anti-Bloat Guardrails)
1. **Chỉ phục vụ 3 Trụ cột & Kho Kinh nghiệm:** Mọi đề xuất ngoài 3 Trụ cột học thuật và Kho Kinh nghiệm Tích lũy đều bị từ chối khỏi lõi (chuyển sang plugin cộng đồng ngoài kho nếu phù hợp).
2. **Giữ lõi Pure-Python siêu nhẹ:** Không đưa thư viện nặng vào `dependencies` mặc định; mọi mô hình AI/OCR/Audio chỉ được kết nối qua optional extra nạp lười với giấy phép MIT/Apache-2.0/BSD.
3. **Không tái tạo ứng dụng cài đặt riêng hay bề mặt RCE:** Cấm tuyệt đối Flutter/Dart, Rust FFI, PyInstaller/MSIX, Web SPA có thực thi lệnh hay daemon chạy nền bắt buộc. Mọi giao diện trực quan mới đi qua **MCP Apps Read-Only Sidecar** hoặc xuất tệp tĩnh.
4. **Kỷ luật chất lượng một chiều (One-Way Ratchet):** Ngưỡng `LOC`, `CC`, độ phủ kiểm thử, hiệu năng và bảo mật chỉ được giữ nguyên hoặc siết chặt hơn sau mỗi lần phát hành.
5. **Quyền riêng tư mặc định (Zero-Leak & Opt-In Egress):** Không telemetry, không hardcode secret/Drive ID/đường dẫn cá nhân; mọi kết nối mạng ngoài mặc định tắt cho tới khi người dùng bật tường minh.

### 24.2. Ma Trận Cổng Chuyển Pha (`Stage-Gate Go/No-Go Criteria`)

Một phiên bản **chỉ được phép chuyển sang chặng kế tiếp** khi vượt qua 100% điều kiện `Go` tương ứng:

| Cổng chuyển pha | Điều kiện `Go` bắt buộc (Tất cả phải đạt 100%) |
| --- | --- |
| **`Gate 1` (`v1.0 -> v1.1`)** | `7/7` Hard Blockers & `Delta Regression` PASS + **`RQI >= 88` (Hạng A)**; `0` biến `sc.*` khả biến; toàn bộ `src/` `<= 700 LOC`; `zotero_bridge` xanh trên cả Windows & Linux; `PreflightQuestionnaire`, `AudioGenreProfile` (6 thể loại/99+ ngôn ngữ), `ContentGenreProfile` (8 thể loại + Video/ODT/IPYNB/TeX), **Token Optimizer 8 Lớp (`ai/token_budget.py`) & Duyệt Web W0/W1 (`kas_web_research` + Redirect-SSRF/Hidden-DOM IPI + `web_cache`)** pass 100%; fuzzing `hypothesis` 0 lỗi; bộ **10 tệp Release tái lập** & PyPI OIDC kiểm chứng thành công. |
| **`Gate 2` (`v1.1 -> v1.2`) — DELIVERED (`v1.2.0`)** | `7/7` Hard Blockers & `Delta Regression` PASS + **`RQI >= 88` (Hạng A)**; siết CI `CC <= 15` xanh 100%; `KAS-VN-DocBench Real` đạt `CER < 1.5%`, `OMML Round-Trip >= 98%`, `TEDS >= 0.92`; `16/16` bộ `verify_*` đầu ra xanh; **Web W2 Playwright JS & Guided Nav** xanh kiểm định bảo mật; `rag_scale_bench 100k` đạt `p95 < 25 ms`; `translation_memory` & OpenAlex opt-in hoạt động ổn định. *(Trạng thái: Đã hoàn tất `WP-2.1..WP-2.8` & `ADR-008` trên `KAS v1.2.0`.)* |
| **`Gate 3` (`v1.2 -> v1.3`) — DELIVERED (`v1.3.0`)** | `7/7` Hard Blockers & `Delta Regression` PASS + **`RQI >= 88` (Hạng A)**; siết CI `LOC <= 650` & `CC <= 15`; HippoRAG 2 (`kg_triples`, `kg_entity_synonyms`, Recognition Memory + 2-Tier PPR) nâng Multi-hop `Recall@10 >= +20%`; Late-Interaction MaxSim reranker; `HLC + Merkle-DAG` (`merkle_nodes`) diff `< 200 ms` / `10k` bản ghi; `Evo-Memory` đạt `Regret Reduction >= 35%` & `Poisoning Resilience = 100%`; `kas://experience/context`; đồng bộ 2 chiều Obsidian `.base`/`.canvas`; `RO-Crate 1.1` exit export xác minh SHA-256 100%; `SSOT v1.3.0` (`IR 1.2.0`). *(Trạng thái: Đã hoàn tất `WP-3.1..WP-3.5` & `ADR-009` trên `KAS v1.3.0`.)* |
| **`Gate 4` (`v1.3 -> v2.0`) — DELIVERED (`v2.0.0`)** | `7/7` Hard Blockers & `Delta Regression` PASS + **`RQI >= 95` (Hạng S)**; 4 MCP Apps Sidecars (`ui://kas/*`) đạt kiểm định CSP/XSS & WCAG 2.2 AA; Plugin API `v2.2` (`9` hooks với `register_mcp_apps`) & Danh mục Plugin Cộng đồng; Opt-In OAuth 2.1 + PKCE (`S256`) RFC 9728/8707 Team Gateway pass kiểm thử bảo mật; `schema_v2` bỏ 9 bảng di sản trên kho mới và nâng cấp không mất dữ liệu từ mọi DB `v1.x`; `SSOT v2.0.0` (`IR 2.0.0`); siết CI `CC <= 12`, `LOC <= 600`. *(Trạng thái: Đã hoàn tất `WP-4.1..WP-4.4` & `ADR-010` trên `KAS v2.0.0`.)* |

### 24.3. Quy Trình Quản Trị Phiên Bản (`SemVer` & Chu Trình ADR -> Experience)
- **SemVer:** `1.0.x` chỉ vá lỗi/bảo mật; `1.x.0` mở rộng tính năng tương thích ngược 100% (SQLite additive); `2.0.0` nâng hợp đồng nền tảng kèm `auto_upgrade` không mất dữ liệu.
- **Vòng lặp chuẩn cho mỗi phiên bản:** `Soạn ADR-007+` -> `Phê duyệt` -> `Triển khai WP song song trên nhánh riêng` -> `Vượt 7/7 Hard Blockers + Chấm RQI & Delta Regression (Mục 16.3)` -> `Đạt Stage-Gate Go` -> `Phát hành 10 tệp Release + PyPI OIDC + Clean-Room Smoke Test` -> `Hậu kiểm 72h, khóa baseline & kết tinh bài học vào Kho Kinh nghiệm Tích lũy`.

### 24.4. Chuẩn Hóa & Tối Ưu Danh Sách Tệp Releases Cho Mọi Bản Cập Nhật (`v1.1 -> v2.0`)

Kiểm toán trực tiếp `.github/workflows/release-ai-hub.yml` và `9` tệp phát hành trên `v1.0.0` (`1.65 MB`) chỉ ra 4 điểm cần tối ưu triệt để ngay từ `v1.1.0` (`WP-1.6`):
1. **Khắc phục lỗi đóng gói thiếu tệp trên `v1.0.0`:** Workflow `v1.0.0` nén tay thư mục overlay `digitizer_ssot/editions/advanced/` (`17.3 KB`) thay vì gọi **`digitizer_ssot/compiler/kas_dist_compiler.py`**, làm thiếu 23 specialist skills, `schemas/`, `references/`, `templates/`, `tools/` và `tests/validate_package.py`. Từ `v1.1.0`, mọi gói Track-2 bắt buộc biên dịch từ trình biên dịch SSOT duy nhất và chạy `validate_package.py` trên gói đầu ra trước khi tải lên.
2. **Thống nhất quy tắc đặt tên & gắn phiên bản chống ghi đè:** Trên `v1.0.0`, `sbom.cdx.json` và `SHA256SUMS.txt` không có số phiên bản (dễ ghi đè nhau khi tải nhiều bản về cùng thư mục) và cách viết hoa/thường không đồng nhất (`KAS_Digitizer_*` vs `karius_academic_system-*`). Từ `v1.1.0`, mọi gói ZIP/JSON/checksum đều thống nhất dạng `kebab-case` có gắn `-vX.Y.Z` (giữ chuẩn PEP 427 `snake_case` cho `.whl`/`.tar.gz`).
3. **Bổ sung siêu dữ liệu máy đọc & chứng thực mật mã chuỗi cung ứng (SLSA):** Bổ sung `kas-release-manifest-vX.Y.Z.json` (giúp `website/`, `kas doctor` và trình cập nhật đọc tự động vai trò, bản quyền, SHA-256, phiên bản IR/Python) cùng **GitHub OIDC Build Provenance Attestation (`actions/attest-build-provenance`, `0` secret)** chống giả mạo gói phát hành.
4. **Cố định trần `<= 10` tệp / `< 3.0 MB` & ZIP tái lập bit-for-bit:** Loại bỏ hoàn toàn tệp thừa, gộp **4 Text Prompt Packs** trực tiếp vào gói Compact/Starter, cố định timestamp ZIP `1980-01-01 00:00:00` + sắp xếp từ điển để dựng lại cùng tag cho ra đúng 1 mã SHA-256 duy nhất.

#### Bảng Danh Sách 10 Tệp Releases Chuẩn Mực Cho Mỗi Bản Cập Nhật (`v1.1.0 -> v2.0.0`)

| STT | Nhóm & Đối tượng tải | Tên tệp chuẩn hóa (`vX.Y.Z`) | Track bản quyền | Dung lượng trần | Vai trò & Kênh phân phối song song |
| ---: | --- | --- | --- | ---: | --- |
| **1** | **1 · Lõi Python** *(Người dùng CLI/MCP/IDE)* | `karius_academic_system-X.Y.Z-py3-none-any.whl` | Track 1 (Proprietary) | `<= 1.2 MB` | Cài nhanh bằng `pip`/`uvx`; phát hành song song lên **PyPI** qua GitHub OIDC (`TestPyPI` cho bản pre-release). |
| **2** | **1 · Mã nguồn Lõi** *(Kiểm toán / Linux / Nix)* | `karius_academic_system-X.Y.Z.tar.gz` | Track 1 (Proprietary) | `<= 1.3 MB` | Gói nguồn chuẩn PEP 517 đầy đủ metadata & bản quyền để dựng từ mã nguồn. |
| **3** | **2 · Plugin Chính thức** *(Cloud Storage)* | `kas_plugin_cloud_backends-X.Y.Z-py3-none-any.whl` | Track 1 (Proprietary) | `<= 60 KB` | Wheel plugin WebDAV / S3 / Cloudflare R2 / rclone (song song trên PyPI). |
| **4** | **2 · Plugin Chính thức** *(Xuất bản)* | `kas_plugin_publishers-X.Y.Z-py3-none-any.whl` | Track 1 (Proprietary) | `<= 80 KB` | Wheel plugin PPTX / EPUB 3 / LaTeX / ODT (`v1.2+`, song song trên PyPI). |
| **5** | **3 · AI Web & Prompts** *(ChatGPT, Gemini Gems, Claude Projects)* | `kas-digitizer-compact-vX.Y.Z.zip` | Track 2 (**Apache-2.0**) | `<= 80 KB` | Biên dịch từ `kas_dist_compiler.py`: gói skill rút gọn + **4 Text Prompt Packs** + `LICENSE` Apache-2.0. |
| **6** | **3 · AI IDE & SSOT Đầy đủ** *(Antigravity, Codex, Cursor, Claude Code)* | `kas-digitizer-advanced-vX.Y.Z.zip` | Track 2 (**Apache-2.0**) | `<= 350 KB` | Biên dịch đầy đủ từ `kas_dist_compiler.py`: 23 specialist skills + `schemas/` + `references/` + `templates/` + `tools/` (stdlib) + `platform-adapters/` + `validate_package.py` + `LICENSE` Apache-2.0. |
| **7** | **3 · Kết nối 1-Click AI Host** *(Thiết lập MCP nhanh)* | `kas-agent-starter-vX.Y.Z.zip` | Dual-Track (kèm rõ 2 `LICENSE`) | `<= 80 KB` | Gồm `.mcp.json`, `.codex/config.toml.example`, `CLAUDE.md`, `python_mcp_hub/configs/*`, mẫu `Preflight Profiles` (`v1.1+`) và `examples/` Cookbook rút gọn. |
| **8** | **4 · An ninh Chuỗi cung ứng** *(Kiểm toán viên)* | `kas-sbom-vX.Y.Z.cdx.json` | Metadata công khai | `<= 60 KB` | CycloneDX 1.5 SBOM chứng minh `0` phụ thuộc AGPL/GPL (kể cả bắc cầu). |
| **9** | **4 · Siêu dữ liệu Máy đọc** *(Website / `kas doctor` / Updater)* | `kas-release-manifest-vX.Y.Z.json` | Metadata công khai | `<= 25 KB` | Khai báo JSON danh sách 10 tệp, vai trò, bản quyền, SHA-256, `ssot_unchanged`, `ir_version`, `min_python`, tọa độ PyPI và tóm tắt **`rqi_scorecard`** (Mục 16.3). |
| **10** | **4 · Toàn vẹn & Chứng thực** *(Mọi người dùng)* | `SHA256SUMS-vX.Y.Z.txt` | Metadata công khai | `<= 4 KB` | Bảng hàm băm SHA-256 của 9 tệp còn lại, kèm **GitHub OIDC Build Provenance Attestation** xác minh bằng `gh attestation verify`. |

#### Quy Tắc Tối Ưu Theo Loại Bản Cập Nhật & 5 Rào Chắn Đóng Gói CI
- **`MINOR` (`v1.1.0`, `v1.2.0`, `v1.3.0`) & `MAJOR` (`v2.0.0`):** Đẩy đủ 10 tệp chuẩn + phát hành 3 gói Python lên **PyPI** (OIDC) + kích hoạt tự động cập nhật `website/` catalog.
- **`PATCH` vá lỗi/bảo mật (`v1.x.y`):** Giữ đúng 10 tệp đã đồng bộ phiên bản; nếu `digitizer_ssot/` không đổi thì gắn cờ `"ssot_unchanged": true` kèm `ssot_version` trong `kas-release-manifest-vX.Y.Z.json` & Release Notes để người dùng AI Web biết không cần tải lại gói SSOT; SLA vá lỗ hổng bảo mật `<= 7 ngày`.
- **`Pre-release` (`vX.Y.Z-rc.N` / `-beta.N`):** Tự động gắn `--prerelease`, chỉ đẩy lên **TestPyPI** (khóa không đẩy PyPI chính thức), giữ đủ 10 tệp kiểm thử trước `Stage-Gate Go`.
- **5 Rào Chắn Tự Động Trong `scripts/build_release_assets.py` (chạy `--dry-run` trên mọi PR):**
  1. Khóa cứng số tệp `== 10` và tổng dung lượng `< 3.0 MB` (trừ nguồn git mặc định của GitHub).
  2. Cấm tuyệt đối đính kèm `.exe`, `.dmg`, `.apk`, `.msix`, Docker image hoặc trọng số AI (`.gguf`, `.onnx`, `.bin`, `.safetensors`).
  3. Mọi tệp `.zip` bắt buộc tái lập bit-for-bit (`date_time=(1980,1,1,0,0,0)`, sắp xếp tên tệp, `0` `__pycache__`/`.DS_Store`) và vượt qua `zf.testzip()` + `validate_package.py`.
  4. Tự động kiểm chứng `sha256sum -c SHA256SUMS-vX.Y.Z.txt` và `twine check` trên mọi `.whl`/`.tar.gz` trước khi gọi `gh release create`.
  5. Release Notes tự sinh luôn mở đầu bằng bảng **"Tôi nên tải tệp nào?"** (4 dòng theo đúng 4 nhóm người dùng) + bảng tóm tắt điểm **`RQI / 100` & `Delta Regression`** + lệnh cài 1 dòng `pip`/`uvx` + lệnh xác minh `sha256sum` & `gh attestation verify`.

### 24.5. Checklist Sẵn Sàng Khởi Chạy Ngay Sprint `KAS v1.1.0`
Khi bắt đầu chu kỳ phát triển tiếp theo, đội ngũ / hệ thống AI sub-agent có thể khởi chạy ngay theo đúng thứ tự chuẩn bị sẵn:
1. Mở `docs/adr/ADR-007-zero-mutable-globals-zotero-bridge-and-mcp-sampling-elicitation.md` (cùng bổ sung `CONTRIBUTING.md`, `SECURITY.md`).
2. Thực thi trước **`WP-1.1`** (tách `core/constants.py`, xóa sạch `89` biến `sc.*` khả biến, hạ `ai/mcp_server.py` từ `714` xuống `<= 660 LOC`, bật cổng khóa `LOC <= 700` & `0 mutable sc.*` trong `scripts/verify_security_gate.py`).
3. Sau khi `WP-1.1` xanh, chạy song song các nhánh độc lập không đụng tệp: **`WP-1.2` (Zotero 7 EAV Bridge)**, **`WP-1.3` (Gỡ băng Đa ngôn ngữ `99+` & 6 Thể loại `AudioGenreProfile`)** -> **`WP-1.7` (8 Thể loại `ContentGenreProfile`, Video/ODT/IPYNB/TeX/Ebook Parity & Verifiers)**, **`WP-1.4` (Trắc nghiệm Tiền xử lý `PreflightQuestionnaire` + MCP Sampling/Elicitation/Progressive)** -> **`WP-1.8` (Tối ưu Token 8 Lớp `ai/token_budget.py` + Duyệt Web W0/W1 `kas_web_research` + Redirect-SSRF/Hidden-DOM IPI + `web_cache`)**, và **`WP-1.5` (`hypothesis` Fuzzing + Experience Drafts + `kas db snapshot`)**, rồi khép lại bằng **`WP-1.6` (Hệ thống đánh giá `evaluate_release.py` RQI/Delta + Bộ 10 tệp Release tái lập `build_release_assets.py` + vá `kas-digitizer-advanced` + SLSA Attestation + PyPI OIDC + Plugin SDK Template & `examples/` Cookbook)** để vượt `Gate 1` và phát hành `KAS v1.1.0`.
