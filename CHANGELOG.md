# Changelog — Karius Academic System (`KAS`)

Tất cả thay đổi đáng chú ý của dự án được ghi nhận tại đây theo chuẩn Keep a Changelog. Xem thêm tại [website chính thức](https://kariusnocr.github.io/karius-academic-system/changelog.html).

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
