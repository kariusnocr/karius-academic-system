# Changelog — Karius Academic System (`KAS`)

Tất cả thay đổi đáng chú ý của dự án được ghi nhận tại đây theo chuẩn Keep a Changelog. Xem thêm tại [website chính thức](https://kariusnocr.github.io/karius-academic-system/changelog.html).

---

## [1.1.0] - 2026-12-31 (Hardening, Multimodal Audio/Content, Adaptive Pre-Flight, Token & Web Research Release)

### WP-1.1 — Architectural Purity: 0 Mutable `sc.*` Globals & `<= 700 LOC` Ceiling
- Loại bỏ hoàn toàn mọi lệnh đọc biến toàn cục khả biến `sc.{ROOT_NAME, ROOT_ID, CONFIG, VAULT_SOURCE_KIND, VAULT_ROOT, VAULT_SLUG}` ngoài `core/config.py`, thống nhất truyền ngữ cảnh kho qua `VaultContext` bất biến và thêm kiểm tra AST tự động (`check_zero_mutable_sc_globals`) vào `scripts/verify_security_gate.py`.
- Siết trần kích thước tệp CI từ `<= 850 LOC` xuống `<= 700 LOC` (`0` tệp vượt ngưỡng trong toàn bộ `src/karius_academic_system/`, độ phức tạp `CC <= 18`, đồ thị phụ thuộc 7 tầng DAG một chiều).

### WP-1.2 — Zotero 7 EAV SQLite Bridge
- Bổ sung cầu nối nhập trực tiếp thư viện Zotero 7 (`ops/zotero_bridge.py`) đọc an toàn từ lược đồ EAV SQLite (URI `mode=ro&immutable=1`), ánh xạ đầy đủ metadata học thuật, DOI, thẻ, bộ sưu tập và tệp đính kèm PDF mà không khóa CSDL Zotero đang mở.
- Tích hợp lệnh `kas vault import-zotero` và hành động `import_zotero` trên công cụ MCP `kas_vault_browse` với chế độ `dry_run=True` mặc định.

### WP-1.3 — 99+ Multilingual Audio, 6 Audio Genres & Additive `media_segments`
- Mở rộng `studio/audio/transcriber.py` hỗ trợ nhận dạng ngôn ngữ mở rộng 99+ ngôn ngữ Whisper cùng 6 hồ sơ thể loại âm thanh (`lecture`, `interview`, `meeting`, `podcast`, `dictation`, `field_recording`) với cấu hình Silero VAD và `initial_prompt` tối ưu.
- Nâng cấp không phá hủy bảng `media_segments` trong `store/schema_v1.py` bổ sung cột cộng thêm (speaker/language/genre/confidence) vẫn tương thích hoàn toàn với dữ liệu `v1.0.0` hiện có.

### WP-1.4 — 8 Content Genres, Universal Readers & 4 QA Verifiers
- Hỗ trợ nhận diện và chuẩn hóa 8 thể loại nội dung học thuật cùng bộ đọc mở rộng cho Video, OpenDocument (`ODT`/`ODS`/`ODP`), Jupyter Notebook (`IPYNB`), LaTeX/BibTeX (`TeX`/`Bib`), Ebook và ảnh `TIFF` đa trang.
- Bổ sung bộ 4 trình kiểm định chất lượng (QA verifiers) cho công thức khoa học, dịch thuật bảo toàn IR, cấu trúc tài liệu và tính toàn vẹn phương tiện.

### WP-1.5 — Adaptive Pre-Flight Multiple-Choice Engine & MCP `2026-07-28` Extensions
- Triển khai **Adaptive Pre-Flight Multiple-Choice Engine** phân tích độ mơ hồ yêu cầu và sinh bộ câu hỏi trắc nghiệm thích ứng trước khi chạy tác vụ số hóa/xử lý dài.
- Nâng cấp máy chủ MCP `2026-07-28` hỗ trợ đầy đủ **MCP Sampling**, **Elicitation** và chế độ **Progressive Disclosure** (`--progressive` chỉ nạp 4 meta-tool khởi động gọn nhẹ trước khi mở rộng theo nhu cầu).

### WP-1.6 — 8-Layer Token Optimizer, Tiered Web Research (`W0`/`W1`), SSRF/Hidden-DOM IPI & `kas_web_research`
- Xây dựng **8-Layer Token Optimizer** theo dõi ngân sách token theo phiên và tự động nén/cắt gọn ngữ cảnh truy hồi không mất trích dẫn nguồn.
- Bổ sung động cơ nghiên cứu Web phân tầng (`W0` HTTP thuần stdlib + `W1` Playwright opt-in qua extra `web-js = ["playwright>=1.45.0"]` Apache-2.0), tích hợp chặn **Redirect-SSRF** trên từng bước chuyển hướng, phát hiện **Hidden-DOM Indirect Prompt Injection**, bảng đệm `web_cache` trong SQLite và công cụ MCP mới `kas_web_research` (nâng tổng lõi lên đúng `54` công cụ MCP).

### WP-1.7 — Experience Drafts, `db-snapshot`/`db-restore` & `>= 2,000` Fuzz Cases
- Nâng cấp Kho Kinh nghiệm Tích lũy với quy trình **Experience Drafts** (nháp đề xuất tách biệt trước khi phê duyệt qua cổng Zero-Leak Redaction Gate).
- Bổ sung lệnh sao lưu/khôi phục nguyên tử `kas db snapshot` / `kas db restore` cho SQLite WAL cùng bộ kiểm thử Hypothesis fuzzing `>= 2,000` ca kiểm chứng biên bảo mật, đường dẫn, Unicode NFC-Safe và bộ phân tích công thức.

### WP-1.8 — RQI Release Evaluator, 10-Asset Deterministic Packaging & PyPI OIDC
- Triển khai trình đánh giá chất lượng phát hành **RQI Evaluator** (`scripts/evaluate_release.py`), bộ đóng gói phát hành xác định **10 tài nguyên chuẩn hóa** (`scripts/build_release_assets.py` gồm 2 core dist, 2 plugin wheel, 3 zip SSOT/starter, CycloneDX SBOM, release manifest JSON và `SHA256SUMS-v1.1.0.txt`), cùng quy trình xuất bản **PyPI OIDC Trusted Publishing**.
- Bổ sung tài liệu cộng đồng và nhà phát triển: `CONTRIBUTING.md`, `SECURITY.md`, `docs/PLUGIN_SDK_TEMPLATE.md` và thư mục `examples/`.

---

## [1.0.0] — 2026-12-29 (Genesis Clean-Slate Release)

### Kiến Trúc Khởi Nguyên 7 Tầng & 3 Trụ Cột (`ADR-001`, `ADR-002`)
- **100% Pure-Python AI-Platform-First (`ADR-001`):** Khởi tạo sạch hoàn toàn trên Python 3.11+ với đồ thị phụ thuộc một chiều 7 tầng (`L0 foundation` -> `L1 core` -> `L2 store/media` -> `L3 studio` -> `L4 ops/ai.rag` -> `L5 cli/ai.mcp` -> `L6 python_mcp_hub/plugins/digitizer_ssot/scripts`), nạp lạnh `< 30 ms` (PEP 562 lazy exports), `0` tệp `>= 1,000 LOC` (trần CI `<= 850 LOC`), `CC <= 18` và `0` biến toàn cục `sc.*` (dùng `VaultContext` bất biến làm trục DI duy nhất).
- **Trụ cột 1 — Thiết lập & Trình duyệt Kho SQLite-First (`ADR-002`):**
  - Lệnh `kas vault init` dựng chuẩn khung thư mục học thuật `[00]..[07]` (bao gồm `[03] QUẢN LÝ` và 4 thư mục cách ly), xác thực đường dẫn, chống ghi đè slug và khởi tạo chỉ mục ban đầu.
  - Lược đồ hợp nhất `store/schema_v1.py` (SQLite WAL, 5 B-tree index tối ưu, FTS5 16 hệ chữ + chỉ mục kép công thức `formula_tokens`, `chunk_vectors_v2`, `media_segments`, `document_tags` hợp nhất, `knowledge_links`), kèm `auto_upgrade_legacy_db()` nâng cấp không phá hủy tệp `kas.db` cục bộ sẵn có.
  - Cập nhật ghi/sửa `O(1)` SQLite delta, `faceted_search()` thuần SQL không cắt cụt 1.000 dòng, `kas db maintain`, MCP `kas_vault_browse`, và File Studio an toàn qua `VaultRootJail`.

### Trụ Cột 2 — Số Hóa, Gỡ Băng Bài Giảng, Công Thức Khoa Học, Dịch Thuật & Phương Tiện (`ADR-004`)
- **Đọc Đa Định Dạng Hợp Nhất & Gỡ Băng Bài Giảng:**
  - Hợp nhất toàn bộ bộ đọc vào `media/readers/{pdf,ooxml,ebooks,text}.py` (`pypdfium2` + tùy chọn `Docling`/`MarkItDown` MIT), hợp nhất đặt tên vào `core/naming/{rules,evaluator,profiles}.py` + `ops/smart_rules.py`, và cache `documents.sha256` cho `ops/dedup.py`.
  - Nâng cấp `studio/audio/transcriber.py` với `lecture_mode=True`, Silero VAD, `initial_prompt` tiếng Việt ghép từ `PersonalLexicon`, lưu mốc `[HH:MM:SS]` vào `media_segments` SQLite và nối thẳng `register_in_vault=True` sang CSDL & KG.
- **Công Thức Toán-Lý-Hóa & Ký Tự Đặc Biệt (`studio/core/formulas.py` + `kas_studio_formula`):**
  - Canonical IR `1.0.0` bổ sung `InlineRun.latex` và `FormulaData`; đọc Word OOXML OMML (`<m:oMath>`) -> LaTeX, trích MathML/KaTeX/MathJax từ Web, tùy chọn `RapidLaTeXOCR` (MIT) / `Docling` (MIT).
  - Xử lý ký tự Hy Lạp, Toán/Logic/Tập hợp, đơn vị SI vật lý, hóa học `\ce{...}` và IPA theo chuẩn **NFC-Safe** (cấm `NFKC` toàn văn); `mask_formulas()` khóa công thức qua bước làm sạch/dịch/chia đoạn; xuất **Word OMML chỉnh sửa trực tiếp** (`latex2mathml` MIT + `mathml2omml` MIT), **HTML5 MathML gốc**, `FormulaQA` (tùy chọn `sympy` BSD-3) và chỉ mục kép FTS5.
- **Dịch Thuật Đa Ngôn Ngữ (`studio/core/translator.py` + `kas_studio_translate`):**
  - Hỗ trợ 16 hệ chữ + thẻ `lang:*` tự động, dịch trên Canonical IR khóa 100% công thức/code/bảng/trích dẫn/wikilinks, `AcademicGlossary`, 4 backend (`host_ai`, `ollama`, `argos` MIT, cloud API opt-in), 3 chế độ đầu ra (`translated_only`, `bilingual_interlinear`, `bilingual_side_by_side`) và `TranslationQA`.
- **Phương Tiện Học Thuật (`studio/visuals/{tables,diagrams,charts}.py` + `kas_studio_visuals`):**
  - Bảng 3 đường kẻ chuẩn **APA 7th** (DOCX/XLSX/PDF/HTML/MD), ghép bảng đa trang và ma trận tổng hợp tài liệu.
  - Sơ đồ xuất kép **Mermaid + SVG vector** (`flowchart`, `mindmap`, `timeline`, `knowledge_graph`).
  - 5 biểu đồ Unicode 16 hệ chữ thuần **SVG + PNG** (`bar`, `grouped_bar`, `line`, `scatter`, `heatmap`).

### Trụ Cột 3 — Mạng Lưới Tri Thức & Hệ Thống Hóa
- Đóng kín toàn bộ 5 điểm đứt gãy Auto-Linking (`annotations`, File Studio `.md`, `second_brain_exporter`, `graph_ppr`, `citations`/`collections` -> cạnh `cites`/`part_of`) và hợp nhất bảng trọng số `ops/kg/weights.py` (`KG_RELATION_WEIGHTS`).
- Nâng cấp Unified GraphRAG v2 dùng `bm25()` + `chunk_vectors_v2` + SQLite PPR không cắt trần 400 nút; mở khóa đầy đủ bộ lọc `kas_hybrid_search` (`tags`, `exclude_tags`, `lang`, `source_kinds`, `collection_id`, `rerank`); bổ sung `kas_citations_manage`, `kas_collections_manage`, `kas_brain_systematize` và xuất tiểu đồ thị KG ra SVG/Mermaid.

### Kho Kinh Nghiệm Phát Triển Tích Lũy (`ADR-006`)
- Bổ sung `ops/experience_store.py` + `foundation/redaction.py` quản lý 5 phân mục Markdown + YAML (`01_decisions`, `02_postmortems`, `03_playbooks`, `04_lexicons_glossaries`, `05_benchmarks`) tại `KAS_EXPERIENCE_DIR`, tách cache FTS5 cục bộ chống khóa WAL trên đám mây, đồng bộ chủ động `kas experience sync` (Google Drive / WebDAV / S3 / R2 / rclone) chống ghi đè bằng `.conflict-<host>.md`, cổng **Zero-Leak Redaction Gate** và MCP Resource `kas://experience/lessons` + công cụ `kas_experience_manage`.

### MCP `2026-07-28`, 2 Plugin Chính Thức, SSOT `v1.0.0` & Giấy Phép Dual-Track (`ADR-003`, `ADR-005`)
- **MCP `2026-07-28` Phòng Thủ 3 Lớp Zero-Bypass (`ADR-003`):** Máy chủ stdlib (`python_mcp_hub/server.py`, `stdio` + loopback HTTP `/mcp` + `_meta.progressToken` + `.kas_jobs/`), trình kết nối 1 lệnh `python_mcp_hub/connect.py`, mặc định `read_only`, `VaultRootJail`, bọc `<untrusted_vault_data>` + phát hiện IPI 10 ngôn ngữ + BiDi Trojan, và `~50` công cụ MCP gọn nhẹ + `25` lệnh CLI chính quy.
- **Hệ sinh thái 2 Plugin (`Plugin API v2.1`, 8 hooks):** `kas-plugin-cloud-backends` và `kas-plugin-publishers`, bổ sung 2 hooks mới `register_translators()` và `register_visual_renderers()`.
- **Dual-Track Licensing & Digitizer SSOT `v1.0.0` (`ADR-005`):** Track 1 Proprietary (`src/`, `python_mcp_hub/`, `plugins/`, `scripts/`, `website/`) + Track 2 Apache-2.0 (`digitizer_ssot/` `v1.0.0` / Canonical IR `1.0.0`), 0 phụ thuộc AGPL/GPL, CycloneDX 1.5 SBOM và cổng CI tự động kiểm tra AST 7-Layer DAG, File LOC ceiling (`<= 850L`), `ruff`, `mypy`, `pytest`, DocBench và `website/`.
