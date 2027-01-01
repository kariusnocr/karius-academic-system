# Changelog — Karius Academic System (`KAS`)

Tất cả thay đổi đáng chú ý của dự án được ghi nhận tại đây theo chuẩn Keep a Changelog. Xem thêm tại [website chính thức](https://kariusnocr.github.io/karius-academic-system/changelog.html).

---

## [2.0.1] - 2027-01-01 (Deep-Audit Hardening Patch — 47 Fixes: 9 CRITICAL, 17 HIGH, 16 MEDIUM, 5 LOW)

### Wave 1A — Security, MCP `2026-07-28`, OAuth 2.1, SSRF, Merkle & RO-Crate Hardening
- **Read-Only Policy & Path Jailing (`C2`, `C3`):** Đánh dấu `readOnlyHint: false` cho `kas_web_research` và `kas_vault_browse`, chặn toàn bộ hành động ghi/tạo ảnh chụp (`save_to_vault`, `save_snapshot`, `snapshot_dir`, `import_zotero` với `dry_run=False`) dưới chính sách `read_only`; giam đường dẫn Zotero & Kho Kinh nghiệm qua `VaultRootJail`, chặn `dry_run` tạo thư mục ngoài ý muốn và kích hoạt cổng cách ly **OWASP ASI06** ngay khi thêm kinh nghiệm.
- **Anti-SSRF & DNS Rebinding Defense (`C4`, `H11`):** Chặn dải CGNAT (`100.64.0.0/10`), IP không chuẩn hóa, fail-closed khi phân giải DNS lỗi và ghim trực tiếp IP đã duyệt vào kết nối HTTP (`Host` header giữ nguyên); gắn chặn route/ServiceWorker/redirect trên ngữ cảnh Playwright (`W2`).
- **Merkle-DAG, RO-Crate & MCP Apps Sidecars (`C5`, `H7`, `H8`, `H9`, `H10`, `M1`..`M6`, `L1`..`L3`):** Chặn NUL-byte, thư mục ẩn và symlink trong đồng bộ Merkle-DAG kèm lưu bền vững cờ cách ly ASI06; chống rò rỉ nội dung kinh nghiệm thô trong gói lưu trữ FAIR RO-Crate 1.1 và đối chiếu chéo metadata/manifest; gia cố kiểm định HTML MCP Apps (`audit_mcp_app_html`), tài nguyên `sidecar_bridge.js`, lan truyền phát hiện IPI trên web research/file resource, cùng kiểm soát `Origin`/session/OAuth 2.1 HTTP.

### Wave 1B — Data Integrity, HippoRAG 2, OMML v2, Translation Memory & Archive Guards
- **Cold Import & HippoRAG 2 Multi-Hop (`C1`, `H1`, `M9`):** Gỡ vòng lặp nạp lạnh `ops/graph_ppr.py`, nối thực `two_tier_hipporag_ppr` vào `hybrid_search(multi_hop_triples=True)` với bộ lọc nhánh nghiêm ngặt, và tôn trọng `commit=False` để bảo toàn rollback trên `kg_triples_repo`.
- **SQLite `schema_v2`, Archives & Obsidian (`H2`, `H3`, `M8`, `M11`, `L4`):** Chuyển tiếp đủ cờ `use_schema_v2` trong `StorageDB`, xử lý an toàn thẻ trùng chữ hoa/thường khi nâng cấp `document_tags`, siết chống Zip-Bomb (header giả, giới hạn tệp cùng cấp, tỷ lệ giải nén lồng nhau), chặn path traversal khi xuất thư mục Obsidian và vá các lỗi dự phòng PDF/web_cache/PPR cache.
- **Scientific Formulas, OMML v2, Translation & Exports (`H4`, `H5`, `H6`, `M7`, `M10`, `M12`):** Chống nhiễm độc Translation Memory & mở khóa thuật ngữ trước kiểm định `AcademicGlossary`, chống formula injection CSV/XLSX (kể cả ký tự trắng đầu ô) & ép kiểu số chặt trên `.xlsx`, đánh số phương trình & bookmark duy nhất trên `.docx`, thoát ngoặc/gỡ macro kiểu trong OMML và sửa ưu tiên toán tử/khoảng trắng hẹp trong kiểm định thứ nguyên SI.

### Wave 1C — CLI, PEP 440 Packaging, Workflows & Website Parity
- **CLI & Studio Parity (`H12`, `H13`, `H16`, `H17`, `M15`):** Bổ sung đủ cờ `--use-tm`/`--verify-tm`/`--tm-db`/`--no-tm` trên `kas-studio translate`, sửa phân giải `kas connect` khi cài từ wheel (không rơi về `mcp_server`), phơi bày `odt` trong `studio.builders`, nối đầy đủ `kas db snapshot`/`restore` và làm sạch trợ giúp `brain`/`doctor`.
- **Packaging, Website & SSOT (`C6`..`C9`, `H14`, `H15`, `M13`, `M14`):** Chuẩn hóa tên wheel/sdist PEP 440 cho pre-release (`build_release_assets.py`), đưa `validate_package.py` đạt 0 lỗi `ruff`, xóa sạch chuỗi băm giả trong `website/data/release-fallback.json`, đồng bộ `website/data/{cli-commands,mcp-tools}.json`, và đồng nhất lệnh/chính sách trên `README.md`, `python_mcp_hub/README.md` và trang tài liệu.

### Wave 2 — Version Parity (`v2.0.1`), SSOT `v2.0.1` (`IR 2.0.0`) & Gate 4 Verification
- Đồng bộ phiên bản **`2.0.1`** xuyên suốt lõi Core, 2 plugin chính thức (`kas-plugin-cloud-backends`, `kas-plugin-publishers`), `digitizer_ssot/` (giữ nguyên **Canonical IR `2.0.0`** không đổi), Website, SBOM CycloneDX 1.5 và GitHub Workflows (`--baseline benchmarks/baselines/v2.0.0.json`).
- Xác minh toàn bộ Gate 4 (`ruff`, `mypy`, `verify_security_gate.py`, `kas_dist_compiler.py --verify`, `validate_package.py`, `generate_sbom.py --verify-only`, `export_website_catalog.py --check`, `build_release_assets.py --dry-run`, `node --check`, `evo_memory_bench.py`, `pytest`, và `evaluate_release.py` đạt **RQI 100.0/100 Grade S** với `0` hồi quy).

---

## [2.0.0] - 2027-01-01 (4 Read-Only MCP Apps Sidecars, Plugin API v2.2, Opt-In OAuth 2.1 + PKCE Team Gateway, Clean SQLite `schema_v2`, SSOT v2.0.0 & `LOC <= 600` / `CC <= 12` Release)

### WP-4.1 — 4 Read-Only MCP Apps Sidecars (`ui://kas/*`, CSP/XSS & WCAG 2.2 AA) (`ADR-010`)
- Bổ sung 4 giao diện MCP Apps Sidecars chỉ-đọc (`ui://kas/kg-explorer.html`, `ui://kas/bilingual-reviewer.html`, `ui://kas/formula-qa.html`, `ui://kas/vault-table.html`) cùng `sidecar_bridge.js` đóng gói sẵn trong wheel (`[tool.setuptools.package-data]`), phục vụ theo chuẩn `text/html+mcp`.
- Áp dụng bộ kiểm định tự động `audit_mcp_app_html()` kiểm soát nghiêm ngặt CSP (`default-src 'none'`, `connect-src 'none'`, `script-src 'self'`), chặn hoàn toàn inline script/event handler/`innerHTML`/CDN ngoài, bảo đảm chuẩn tiếp cận **WCAG 2.2 AA** (`lang`, `<main>`, `aria-label`, `aria-live`, `:focus-visible`) và giữ 100% chỉ-đọc.

### WP-4.2 — Plugin API v2.2 (`9` Hooks với `register_mcp_apps`) & Community Plugin Catalog
- Nâng cấp `core/plugins.py` và `core/_plugin_cli.py` lên **Plugin API v2.2 (`9` hooks)** bổ sung `KasPlugin.register_mcp_apps()`, `McpAppDescriptor` và `PluginRegistry.collect_mcp_apps()` cô lập lỗi, đồng thời giữ tương thích ngược 100% với plugin API v2.1.
- Đồng bộ 2 plugin chính thức (`kas-plugin-cloud-backends`, `kas-plugin-publishers`) lên `v2.0.0` và công bố tiêu chuẩn **Danh mục Plugin Cộng đồng** (`kas-plugin-*`, 0 AGPL/GPL, `<= 600 LOC`, `CC <= 12`, sidecar chỉ-đọc CSP/WCAG) trên trang tài liệu chính thức.

### WP-4.3 — Opt-In OAuth 2.1 + PKCE (`S256`) + RFC 9728 / RFC 8707 Team Gateway
- Duy trì mặc định bất biến chỉ lắng nghe loopback `127.0.0.1` ở chế độ `read_only` cho người dùng đơn lẻ (`ADR-003`).
- Bổ sung chế độ Team Gateway chỉ kích hoạt khi bật tường minh, hỗ trợ **OAuth 2.1 Authorization Code + PKCE (`S256`)**, **RFC 9728** Protected Resource Metadata (`/.well-known/oauth-protected-resource`), **RFC 8707** Resource Indicator audience binding, xác thực hằng thời gian `hmac.compare_digest` và kiểm soát `Origin`.

### WP-4.4 — Clean SQLite `schema_v2.py` Consolidation, SSOT `v2.0.0` (`IR 2.0.0`) & `LOC <= 600` / `CC <= 12` Ratchet
- Hợp nhất lược đồ SQLite WAL sạch `store/schema_v2.py` cho kho `KAS v2.0.0` mới (bỏ 9 bảng di sản đã nghỉ hưu trên kho mới) trong khi bảo toàn nâng cấp tự động không mất dữ liệu `v1.x -> v2.0` (`auto_upgrade_legacy_db()`).
- Nâng cấp Track-2 `digitizer_ssot/` lên **`v2.0.0` / Canonical IR `2.0.0`** (`digitizer-ir-v2.0.schema.json` bổ sung `mcp_apps_sidecars`, `schema_v2_meta`, `plugin_api_v22_hooks`, tương thích ngược 100% `IR 1.2.0`/`1.1.0`/`1.0.0`/`2.3.0`/`2.2.0`).
- Khóa một chiều trần chất lượng mã CI xuống **`<= 600 LOC`** và **`CC <= 12`** trên 100% tệp `src/karius_academic_system/**/*.py` (`ruff`, `scripts/verify_security_gate.py`, `scripts/evaluate_release.py`).

---

## [1.3.0] - 2027-01-01 (HippoRAG 2 Associative GraphRAG, Late-Interaction Reranker, HLC + Merkle-DAG Sync & ASI06 Quarantine, Evo-Memory, Obsidian Bases/Canvas, RO-Crate 1.1 & LOC <= 650 Release)

### WP-3.1 — HippoRAG 2 Single-File Associative GraphRAG (`ADR-009`)
- Bổ sung hai bảng cộng thêm không phá hủy `kg_triples` và `kg_entity_synonyms` vào `store/schema_v1.py` cùng đường dẫn nâng cấp `auto_upgrade_legacy_db()` cho các CSDL `v1.0`..`v1.2`.
- Triển khai trích xuất bộ ba chủ thể–quan hệ–tân ngữ (`ops/kg/triples.py`, CLI `kas brain extract-triples`), bộ lọc hạt giống Recognition Memory và 2-Tier Personalized PageRank (`alpha = 0.15`) chạy hoàn toàn trên một tệp SQLite WAL duy nhất không cần dịch vụ đồ thị ngoài.

### WP-3.2 — Late-Interaction Formula & Bilingual Term Reranker
- Nâng cấp `ai/rag/reranker.py` với thuật toán tái xếp hạng **Late-Interaction MaxSim** thuần Python chấm điểm căn chỉnh token và biểu thức công thức NFC/LaTeX/SI cùng thuật ngữ học thuật song ngữ Việt–Anh mà không cần runtime cross-encoder nặng.

### WP-3.3 — Multi-Device `HLC + Merkle-DAG` Sync & OWASP ASI06 Poisoning Quarantine
- Bổ sung bảng cộng thêm `merkle_nodes` và động cơ `ops/merkle_sync.py` (CLI `kas vault sync-merkle`) kết hợp Hybrid Logical Clock (`hlc_pt_ms`, `hlc_counter`, `hlc_node_id`) với so sai phân cây Merkle `< 200 ms` trên `10,000` bản ghi.
- Tự động tách xung đột đồng thời sang tệp không phá hủy `.conflict-<host>.md` và kích hoạt cổng cách ly nhiễm độc bộ nhớ **OWASP Agentic AI ASI06** (`is_poisoned_flag = 1`) chặn bản ghi tiêm nhiễm đi vào ngữ cảnh truy hồi.

### WP-3.4 — Prompt-Cache-Optimized `kas://experience/context` & `Evo-Memory Bench`
- Cung cấp mẫu tài nguyên MCP động tối ưu Prompt-Cache `kas://experience/context?topic={topic}&limit={limit}` với thứ tự tiền tố ổn định, lọc Zero-Leak (`foundation/redaction.py`), bọc `<untrusted_vault_data>` và loại trừ bản ghi bị cách ly ASI06 trong khi vẫn giữ lõi MCP `<= 55` công cụ.
- Bổ sung bộ kiểm chuẩn tự động `benchmarks/evo_memory_bench.py` (CLI `kas experience bench-evo`) xác minh `Regret Reduction >= 35%`, `Poisoning Resilience = 100%` và tốc độ diff Merkle `< 200 ms` ở quy mô `10k`.

### WP-3.5 — Obsidian `.base`/`.canvas` 2-Way Sync, FAIR `RO-Crate 1.1`, `SSOT v1.3.0` (`IR 1.2.0`) & `LOC <= 650` Ratchet
- Triển khai đồng bộ hai chiều không phá hủy với **Obsidian Bases (`.base`)** và **JSON Canvas 1.0 (`.canvas`)** qua `kas brain sync-obsidian` cùng trình xuất lưu trữ chuẩn mở **FAIR Data `RO-Crate 1.1`** (`ro-crate-metadata.json` + `manifest-sha256.txt`) qua `kas vault export-archive --format ro-crate`.
- Nâng cấp Track-2 `digitizer_ssot/` lên **`v1.3.0` / Canonical IR `1.2.0`** (`digitizer-ir-v1.2.schema.json` bổ sung `extracted_triples`, `ro_crate_manifest`, `merkle_hlc_meta`, tương thích ngược 100% `IR 1.1.0`/`1.0.0`/`2.3.0`/`2.2.0`) và khóa một chiều trần kích thước tệp CI xuống **`<= 650 LOC`** (`CC <= 15`, `0` biến `sc.*`).

---

## [1.2.0] - 2027-01-01 (Publication-Grade OMML v2, 16 Output Formats, Translation Memory, Slide-Align, OpenAlex Graph & Tier W2 Web Release)

### WP-2.1 — Word OOXML OMML v2 & Scientific Dimensional Fidelity (`ADR-008`)
- Nâng cấp `studio/core/formulas.py` hỗ trợ phương trình nhiều dòng (`\begin{align}`, `\begin{cases}`) qua `<m:eqArr>` + `<m:eqArrPr>`, ký hiệu Dirac bra-ket / tensor, và kiểm định thứ nguyên đơn vị SI (`check_si_dimensions` qua `kas studio formula validate` & MCP `kas_studio_formula`).
- Nâng cấp `studio/builders/docx_elements.py` sinh bảng đánh số phương trình chuẩn xuất bản 1 hàng x 3 cột không viền (`17% / 70% / 13%`, căn phải kèm `<w:bookmarkStart>` cho `\eqref`) tương thích đồng nhất Microsoft Word và LibreOffice Writer.

### WP-2.2 — Lazy MIT/Apache OCR & Math Adapters + Page-Level PDF Hybrid Router
- Tích hợp adapter nạp lười giấy phép MIT/Apache-2.0 cho **`Granite-Docling-258M`** (tài liệu 2 cột/bảng biểu) và **`UniMERNet`** (ảnh công thức scan/viết tay), đi kèm optional extra `ocr-vlm` (0 phụ thuộc AGPL/GPL).
- Bổ sung bộ định tuyến PDF cấp từng trang (`text` / `OCR` / `VLM` / `HTR`) chỉ gọi mô hình thị giác trên các trang thiếu lớp chữ hoặc chứa công thức/ảnh phức tạp.

### WP-2.3 — SQLite `translation_memory` & Cross-Paragraph Context Window
- Thêm bảng cộng thêm không phá hủy `translation_memory` vào `store/schema_v1.py` khóa theo `(source_sha256, src_lang, dst_lang, glossary_hash)` giúp tra cứu tái dùng O(1) kết hợp cửa sổ ngữ cảnh thuật ngữ liên đoạn qua cờ `kas studio translate --use-tm` và MCP `kas_studio_translate`.

### WP-2.4 — Slide-to-Transcript Alignment, Dual `.srt`/`.vtt` Subtitles & Optional `SenseVoice`
- Bổ sung `studio/audio/slide_align.py` khớp slide PDF/PPTX vào mốc `[HH:MM:SS]` trong biên bản gỡ băng, xuất phụ đề song ngữ `.srt`/`.vtt` (`build_dual_subtitles_srt`/`build_dual_subtitles_vtt`), phục chế âm thanh lưu trữ FFmpeg (`archival_restore`) + ẩn danh PII (`anonymize_pii`), và adapter nạp lười **`SenseVoice`/`FunASR`** (MIT/Apache-2.0) cho âm thanh CJK.

### WP-2.5 — OpenAlex 50-DOI Citation Graph (`citation_edges`), Literature Matrix & Visuals+
- Thêm bảng cộng thêm `citation_edges` và luồng làm giàu trích dẫn theo lô 50 DOI/request trên OpenAlex (`ops/citations.py`, `kas_citations_manage` `enrich_graph` / `literature_matrix`) cùng xuất **Literature Review Matrix** (`.xlsx`/`.docx`).
- Mở rộng `studio/visuals/{diagrams,charts}.py` lên `7` loại sơ đồ (thêm `sequenceDiagram`, `erDiagram`, `gantt`) và `10` loại biểu đồ khoa học (thêm `box_plot`, `error_bar`, `stacked_bar`, `forest_plot`, `radar`) sử dụng bảng màu chuẩn tiếp cận **Okabe-Ito** (`WCAG 2.2 AA`).

### WP-2.6 — `KAS-VN-DocBench Real`, `100k` int8 RAG Benchmark, `SSOT v1.2.0` (`IR 1.1.0`) & `CC <= 15` Ratchet
- Mở rộng kiểm chuẩn thực nghiệm `KAS-VN-DocBench Real` và `benchmarks/rag_scale_bench.py` với lượng tử hóa vector `int8` quy mô `100k` chunks (`p95 < 25 ms`).
- Nâng cấp Track-2 `digitizer_ssot/` lên **`v1.2.0` / Canonical IR `1.1.0`** và khóa một chiều trần độ phức tạp vòng lặp CI từ `CC <= 18` xuống **`CC <= 15`** (`pyproject.toml`, `scripts/verify_security_gate.py`, `scripts/evaluate_release.py`).

### WP-2.7 — 16+ Canonical Output Formats, `odt` Publisher, JATS/TEI XML, Anti-Zip-Bomb ZIP & `16/16` QA Verifiers
- Hoàn thiện đủ `16+` định dạng đầu ra (`docx`, `pdf`, `pdf_a`, `html`, `md`, `xlsx`, `csv`/`tsv` UTF-8 BOM, `bib`, `ris`, `csl_json`, `pptx`, `epub`, `tex`, `odt` trong `kas-plugin-publishers`, `srt`, `vtt`, `second_brain`) cùng `16/16` trình kiểm định `verify_*` trong `studio/pipelines/qa.py`.
- Bổ sung bộ đọc JATS/TEI XML và giải nén hộp cát đệ quy `.zip` chống Zip-Bomb & Path Traversal trong `studio/ingestors/universal_ingestor.py`.

### WP-2.8 — Tier W2 Optional Playwright JS Browser & Archival Snapshots
- Triển khai tầng `W2` nạp lười (`studio/ingestors/web/browser.py`, extra `[web-js]` `playwright>=1.45.0` Apache-2.0) hỗ trợ tự phát hiện SPA, chặn tài nguyên rác, trích công thức KaTeX/MathJax, điều hướng đọc-chỉ nhiều bước và lưu bản chụp lưu trữ **MHTML/HTML + `SHA-256`** chống link rot.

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
