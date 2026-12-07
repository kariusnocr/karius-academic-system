# KAS M0 — Legacy Module Inventory (`LEGACY_MODULE_INVENTORY.md`)

> **Trạng thái kiểm kê:** Read-Only Audit (M0) — Branch `reengineering/kas-next` (HEAD `6ac8843`, không chỉnh sửa mã nguồn)  
> **Phiên bản mã nguồn xác minh:** KAS `v3.0.0` (`pyproject.toml:7`, `src/karius_academic_system/__init__.py:5`, Android `versionCode 30000`)  
> **Quy ước nhãn bằng chứng:** `[VERIFIED]` (xác minh trực tiếp từ mã nguồn / lệnh kiểm chứng read-only), `[INFERRED]` (suy luận kiến trúc từ bằng chứng đã xác minh), `[UNKNOWN]` (không thể xác minh tĩnh nếu không chạy production/môi trường ngoài).

---

## 1. Tổng quan cấu trúc Repository & Thống kê định lượng `[VERIFIED]`

| Phân vùng | Số tệp | Tổng dòng (LOC) | Chi tiết định dạng / vai trò |
| :--- | ---: | ---: | :--- |
| `src/karius_academic_system/` (root) | 2 | 13 | `__init__.py` (`__version__ = "3.0.0"`), `__main__.py` |
| `src/karius_academic_system/core/` | 24 | 12,206 | Đa kho (`vaults.py`), 5 backend lưu trữ, cấu hình, auth/sessions, job queue, plugin SDK, naming V6/V8, catalog V7/V8, logger, QR SVG, OCR cơ bản |
| `src/karius_academic_system/data/` | 2 | 137 | `kas_config.json` (136L, cấu hình mặc định không hardcode ID kho) |
| `src/karius_academic_system/store/` | 4 | 2,341 | `sqlite_store.py` (WAL Schema v9, 1,770L), `academic_store.py`, `legacy_compat.py` |
| `src/karius_academic_system/ops/` | 29 | 24,131 | Explorer v2, File Studio, Knowledge Graph, PPR, Canvas, FSRS, Dataview/GraphRAG, Bisync, Indexer, Dedup, Normalizer, Catalog, Naming Pipeline, Auditor, Smart Rules, Updater, Uninstaller, Setup, Doctor, FSWatch |
| `src/karius_academic_system/sync/` | 4 | 1,996 | `hlc_crdt.py` (744L), `drive_deploy.py` (538L), `github_sync.py` (709L) |
| `src/karius_academic_system/ai/` | 8 | 6,303 | `tools.py` (50 MCP tools, 1,630L), `mcp_server.py` (1,600L), `bridge.py` (959L), `rag.py` (715L), `naming_ai.py` (591L), `study_studio.py` (436L), `fcc.py` (301L) |
| `src/karius_academic_system/media/` | 7 | 7,179 | `file_reader.py` (1,995L), `video_analyzer.py` (1,401L), `content_analyzer.py` (1,221L), `image_analyzer.py` (1,215L), `audio_analyzer.py` (1,160L), `transcriber.py` (192L) |
| `src/karius_academic_system/digitizer/` | 14 | 3,293 | Pipeline số hóa sách cuốn chiếu cũ (`ocr_engine.py`, `intake_router.py`, `batch_runner.py`, `studio_bridge.py`, ...) — một phần là shim tới `studio/` |
| `src/karius_academic_system/studio/` | 30 | 12,780 | **KAS Digitizer Studio (Canonical IR v2)**: `core/`, `vision/`, `audio/`, `media/`, `builders/` (7 định dạng), `pipelines/`, `cli.py` |
| `src/karius_academic_system/web/` | 39 | 25,644 | Python backend: 7,598L (20 tệp) · SPA/PWA frontend: 18,046L (19 tệp: JS 11,408L, CSS 4,374L, HTML 2,227L, SVG/manifest 37L) |
| `src/karius_academic_system/cli/` | 5 | 3,261 | `main.py` (1,234L), `terminal.py` (1,560L), `console.py` (241L), `pipelines.py` (225L) |
| `packaging/` | 29 | 3,907 | `sync_version.py` (424L), Windows SAC-safe scripts (`.ps1`/`.cmd`), PyInstaller spec, Android Gradle + Chaquopy + 3 lớp Java (`MainActivity.java` 1,536L) |
| `tests/` | 43 | ~18,900 | 40 tệp `test_*.py`, **285 hàm `def test_*`** (gồm 50 test Playwright website E2E parametrized) |
| `website/` | 33 | — | Trang GitHub Pages song ngữ VI/EN (HTML/CSS/JS/JSON tĩnh) |
| `docs/` | 6 | 1,349 | `USER_GUIDE.md`, `DEVELOPER_GUIDE.md`, và 4 tài liệu đặc tả cũ |
| `.github/workflows/` | 3 | 392 | `ci.yml`, `release.yml`, `pages.yml` |
| `.agents/` | 3 | 93 | `environment.json`, `setup.sh`, `skills/storage-suite-context/SKILL.md` (lỗi thời ở v2.4.0) |
| **Tổng `src/karius_academic_system/`** | **168** | **99,284** | **149 tệp `.py` (81,238L) + 19 tệp tài nguyên/web tĩnh** |

### 4 điểm vào CLI đã đăng ký (`pyproject.toml:91-95`) `[VERIFIED]`
1. `kas` → `karius_academic_system.cli.main:main`
2. `kas-desktop` → `karius_academic_system.web.desktop:main`
3. `kas-digitizer` → `karius_academic_system.digitizer.cli:main`
4. `kas-studio` → `karius_academic_system.studio.cli:main`

---

## 2. Kiểm kê chi tiết từng phân hệ mã nguồn

### 2.1. `core/` — Lõi cấu hình, Đa kho, Cloud Backends, Auth & Plugins (24 tệp, 12,206L) `[VERIFIED]`

| Tệp (`core/...`) | LOC | Biểu tượng chính (`line`) | Trách nhiệm & Phụ thuộc | Độ phức tạp `[INFERRED]` | Nhóm đích Flutter/Rust `[INFERRED]` |
| :--- | ---: | :--- | :--- | :--- | :--- |
| `__init__.py` | 303 | `_LAZY_STORE_EXPORTS` (L268), `__getattr__` (L274) | Facade xuất lại toàn bộ `core/*` + lazy `store/*`; bị `config._sync_core_facade()` monkey-patch khi đổi kho | Medium | Retire (thay bằng DI/Riverpod) |
| `accounts.py` | 1,089 | `_hash_password` (L146), `create_session` (L237), `pair_lan_device_with_pin` (L376), `start_google_oauth_login_async` (L706) | App Lock PBKDF2-200k, `sessions.db`, LAN PIN 6 số, OAuth Google (Desktop/Android), GitHub PAT, webhooks. **Layer inversion:** import `web.android_bridge` (L699), `ai.load_ai_config` (L1081) | **Critical** | `kas_core` + `kas_platform` (DPAPI / Android Keystore) |
| `catalog_spec.py` | 1,330 | `should_have_catalog` (L171), `compute_catalog_titles` (L248), `audit_catalog_tree` (L369), `infer_category_taxonomy` (L1034) | Quy chuẩn Danh mục V7 (smart-pruning, zero-collision) & V8 (ISO 15489, DDC, Johnny.Decimal) | Medium | `kas_academic` (Dart) |
| `cloud_backends.py` | 1,224 | `WebDAVBackend` (L100), `sign_s3_v4_headers` (L482), `S3Backend` (L565), `RcloneBackend` (L950) | Adapter thuần stdlib cho WebDAV (RFC 4918), S3/R2/MinIO (SigV4), `rclone`. Thiếu retry, thiếu phân trang S3 (>1000 mục), đọc toàn bộ file vào RAM | **High** | `kas_vault` (Dart `dio` + streaming) |
| `config.py` | 495 | `user_config_dir` (L73), `load_config` (L108), `reload_config` (L193), `activate_vault` (L220), `data_dir_for` (L339), `db_path_for` (L356) | Quản lý đường dẫn & biến toàn cục khả biến (`ROOT_NAME`, `VAULT_SLUG`, ...). Chạy `reload_config()` lúc import (L495). **Lỗi nghiêm trọng:** `KAS_DATA_DIR` bỏ qua `slug` (L344-350) | **Critical** | `kas_core` + `kas_vault` (immutable `VaultContext`) |
| `context.py` | 150 | `VaultContext` (L21), `iter_vault_dbs` (L104), `cross_vault_search` (L116) | Ngữ cảnh kho bất biến, tìm kiếm xuyên kho. Import ngược `store.sqlite_store.StorageDB` (L16) | Medium | `kas_vault` |
| `drive_api.py` | 1,605 | `build_pkce_pair` (L147), `GoogleDriveAPIClient` (L822), `auth_login` (L730), `list_changes` (L1306) | Google Drive API v3 lai (raw HTTPS+gzip cho read, `googleapiclient` cho write/changes), OAuth Desktop Loopback + Android PKCE Custom Scheme | **Critical** | `kas_vault` + `kas_platform` (AppAuth/OAuth2) |
| `drive_base.py` | 114 | `DriveError` (L11), `TokenBucket` (L33), `DriveProtocol` (L58, 21 methods) | Hợp đồng giao diện chung cho 5 backend lưu trữ | Low | `kas_vault` (abstract interface) |
| `drive_cli.py` | 534 | `GDriveCLIClient` (L97), `Drive` alias (L534) | Wrapper CLI Go `gdrive` (chủ yếu dùng trong cloud VM/Antigravity) | Medium | Legacy / Optional desktop adapter |
| `drive_factory.py` | 145 | `detect_drive_backends` (L27), `create_backend` (L82) | Khởi tạo adapter theo độ ưu tiên (`webdav`/`s3`/`rclone`/`local`/`api`/`cli`) | Low | `kas_vault` |
| `job_queue.py` | 360 | `EventBus` (L37), `JobQueue` (L127), `get_job_queue` (L324) | Hàng đợi tác vụ SQLite WAL (`jobs.db`) + `ThreadPoolExecutor(3)` + SSE ring buffer (500 sự kiện) | Medium | `kas_application` (Dart Isolates / Rust async jobs) |
| `local_fs.py` | 321 | `make_local_id` (L37), `local_path_from_id` (L42), `LocalFSBackend` (L60) | Backend ổ cục bộ (`loc:<rel_path>`). Thiếu kiểm tra path traversal trong `mkdir`/`rename`/`copy`/`create_shortcut` | Medium | `kas_vault` + `kas_platform` (Android SAF) |
| `logger.py` | 517 | `_RE_SECRET_PATTERNS` (L35), `redact_secrets` (L64), `record_event` (L122), `export_logs_bundle` (L455) | Ghi log xoay vòng (`kas_events.jsonl` + `kas.log`, 2MB×3), ghép `android_native.log`, ẩn bí mật (còn thiếu Basic/AWS/PIN/cookie) | Low | `kas_core` |
| `models.py` | 112 | `AuditFinding` (L50), `CatalogDecision` (L76), `UndoAction` (L91); **`StorageItem` (L10) & `PipelineStepResult` (L105) UNUSED** | Dataclass chia sẻ | Low | `kas_domain` |
| `naming.py` | 343 | `title_case_vn` (L208), `check_folder_name` (L257), `check_file_name` (L283), `safe_fix_name` (L322) | Chuẩn đặt tên V6 cũ (vẫn được 7+ module gọi). Snapshot `CONFIG` lúc import (L34-37) | Medium | Hợp nhất vào `kas_academic` (V8) |
| `naming_rules.py` | 1,240 | `NamingRuleSet` (L242), `NAMING_PRESETS` (9 preset, L344), `evaluate_name_with_rules` (L847), `normalize_name_with_rules` (L1012) | Động cơ chuẩn đặt tên quốc tế V8 thuần logic | Medium | `kas_academic` (Dart) |
| `ocr.py` | 313 | `resolve_tesseract_lang` (L25), `ocr_pil_image` (L72), `ocr_pdf_pages` (L148), `make_searchable_pdfa` (L196) | Wrapper Tesseract + `pdftoppm` + `ocrmypdf` | Medium | `kas_digitizer` (PoC native/bridge) |
| `plugins.py` | 467 | `KasPlugin` (L27), `PluginRegistry` (L161), `scaffold_plugin` (L392) | Nạp `entry_points("kas.plugins")` + drop-in `.py`. **Chỉ 2/5 hook được nối dây**, chạy không sandbox, thực thi cả plugin đang bị disable! | **Critical** | Thiết kế lại (`kas_plugins`, ADR-015) |
| `qrcode_svg.py` | 374 | `encode_qr_matrix` (L328), `render_qr_svg` (L356) | Bộ mã hóa QR ISO/IEC 18004 thuần Python (v1–v10, ECC-M) | Low | Thay bằng package Dart `qr` / `qr_flutter` |
| `settings.py` | 193 | `AppSettings` (L25, 16 trường), `check_latest_release` (L137) | Đọc/ghi `app_settings.json` (`VALID_BACKENDS` thiếu `webdav/s3/rclone`) | Low | `kas_core` |
| `stream_capture.py` | 85 | `_ThreadRoutingStream` (L16), `capture_thread_output` (L70) | Monkey-patch `sys.stdout`/`sys.stderr` theo luồng | Low | Retire (không cần trong Dart) |
| `tools_env.py` | 193 | `discover_standard_tool_dirs` (L78), `find_cli_tool` (L176) | Quét Windows Registry (`winreg`), WinGet, Scoop, Termux cho CLI ngoài | Medium | `kas_platform` (Windows desktop) |
| `utils.py` | 278 | `nfc`, `strip_accents`, `sha256_file`, `write_json`, `drive_url` | Tiện ích chuẩn hóa Unicode, hash, ghi JSON nguyên tử (`drive_url` sai cho `dav:/s3:/rclone:`) | Low | `kas_core` |
| `vaults.py` | 421 | `VaultConfig` (L149), `VaultRegistry` (L255), `detect_vault_layout` (L89) | Sổ đăng ký `vaults.toml` (không có UUID bất biến, định danh theo `slug`) | Medium | `kas_vault` (bổ sung UUID bất biến) |

---

### 2.2. `store/` & `sync/` — Tầng SQLite, Tương thích cũ & Đồng bộ (8 tệp, 4,337L) `[VERIFIED]`

| Tệp | LOC | Biểu tượng chính (`line`) | Trách nhiệm & Phát hiện trọng yếu | Độ phức tạp `[INFERRED]` | Nhóm đích `[INFERRED]` |
| :--- | ---: | :--- | :--- | :--- | :--- |
| `store/sqlite_store.py` | 1,770 | `SCHEMA_VERSION = 9` (L125), `new_doc_uid` (L529), `StorageDB` (L573), `_migrate` (L620), `import_index_dict` (L720), `_relink_orphan_documents` (L837), `ensure_vec0_index` (L991), `undo_batch` (L1690) | Lõi SQLite WAL (33 bảng thường + 3 FTS5 + `chunks_vec0` động, 0 trigger, 0 view). Thiếu `PRAGMA busy_timeout`; `_relink_orphan_documents` không kiểm `sha256` gây rủi ro mất `documents`; `chunks_vec0` rò rỉ vector cũ | **Critical** | `kas_database` (Drift + SQLite WAL + Migration tool) |
| `store/academic_store.py` | 467 | `AcademicStore` (L14), `bases_view`, `upsert_collection` (L197), `get_note` (L324) | Quản lý tags, collections/Bases, citations, reading state, notes. **Vòng phụ thuộc ngược** với `ops.knowledge_graph` (L313, L385); `get_note()` quét toàn bảng `notes` thay vì dùng `knowledge_links` | High | `kas_database` + `kas_academic` |
| `store/legacy_compat.py` | 101 | `load_index` (L15), `save_index` (L68), `build_id_map` (L81) | Đồng bộ 2 chiều `kas.db` ↔ `storage_index.json` bằng `st_mtime` (lỗi WAL `st_mtime` + nuốt exception SQLite!) | High | Retire sau M3 (chỉ giữ importer 1 chiều) |
| `sync/hlc_crdt.py` | 744 | `HLCTimestamp` (L41), `HybridLogicalClock` (L52), `SyncOplogEngine` (L128), `apply_remote_ops` (L246), `_replay_flashcard_fsrs_state` (L665), `compact_oplog` (L712) | Động cơ HLC/CRDT Schema v9 cho 9 loại thực thể (`lww_register` + `gset_append`). **Chưa nối với CRUD thường**, thiếu kiểm tra lệch đồng hồ tương lai, lỗi watermark hợp nhất, nén tombstone bỏ qua peer | **Critical** | `kas_sync` (Dart contracts; cân nhắc Rust PoC sau benchmark) |
| `sync/drive_deploy.py` | 538 | `archive_legacy_module_folders` (L404), `sync_manifest.json` | Đồng bộ mã nguồn/tài liệu phát triển lên Google Drive `[03] QUẢN LÝ` (nhiều code di sản v1/v3) | Low | Legacy DevOps tool (không đưa vào Flutter app) |
| `sync/github_sync.py` | 709 | `audit_repo_security` (L90), `push_to_github` (L320) | Tiện ích quản trị Git/GitHub CLI cho maintainer | Low | Legacy DevOps tool (không đưa vào Flutter app) |

---

### 2.3. `ops/` — Nghiệp vụ Kho, File Studio, Second Brain & Quản trị (29 tệp, 24,131L) `[VERIFIED]`

| Nhóm | Tệp (`ops/...`) | LOC | Trách nhiệm chính & Lỗi/Ràng buộc đã xác minh | Độ phức tạp `[INFERRED]` | Đích `[INFERRED]` |
| :--- | :--- | ---: | :--- | :--- | :--- |
| **Explorer** | `explorer.py` | 868 | Duyệt thư mục local-live & SQLite-index, preview, `open_in_os` (Windows). Truy cập `db._conn` không giữ `db._lock`; N+1 query trong `list_folder_children_tree` (L525) | Medium | `kas_vault` + `kas_documents` |
| **Explorer** | `explorer_ops.py` | 607 | Tạo/đổi tên/di chuyển/sao chép/cách ly `.kas_quarantine/`, thumbnail (PIL/PyMuPDF), Drive LRU 256MB, faceted search. **Layer inversion:** import `web.streaming` (L26); gọi full crawl sau mỗi thao tác; `mkdir`/`copy` undo bị bỏ qua | **High** | `kas_vault` + `kas_documents` |
| **File Studio** | `file_studio.py` | 2,307 | Đọc/sửa đa định dạng (MD, Code 40 ext, JSON/YAML/XML, CSV/TSV/XLSX, DOCX↔MD, PDF/EPUB/PPTX phân trang, ZIP/TAR, Hex), diff, regex, SHA-256 optimistic lock, `file_revisions`. `open_file_document` đọc toàn bộ file vào RAM (`L1323`); XLSX lưu đọc lại ZIP O(S²); Python `re` có nguy cơ ReDoS | **Critical** | `kas_file_studio` (Dart UI + **ứng viên Rust** cho hash/diff/regex/archive) |
| **Academic** | `reader_notes.py` | 140 | Xuất highlights & ghi chú sang Markdown/Obsidian (`kas://vault/...`) | Low | `kas_academic` |
| **Academic** | `citations.py` | 452 | Trích DOI/ISBN/arXiv, tra cứu HTTP CrossRef/OpenAlex/OpenLibrary/arXiv, xuất BibTeX/RIS/CSL-JSON/APA7/IEEE/Chicago | Low | `kas_academic` |
| **Second Brain** | `knowledge_graph.py` | 3,067 | Lõi Second Brain chạm 12 bảng SQLite: YAML+Markdown+Wikilinks parser, FTS5, backlinks, unlinked mentions, PageRank, Label Propagation, TF-IDF link suggestions, Daily Notes, MOC, Obsidian 2-way sync. **Hotspots:** O(N²) semantic edges (L1912), regex biên dịch trong vòng lặp lồng (L1424), O(N²) bulk import | **Critical** | `kas_brain` (Dart CRUD + **ứng viên Rust PoC** cho parser/Aho-Corasick/graph/TF-IDF) |
| **Second Brain** | `graph_ppr.py` | 218 | Personalized PageRank có trọng số quan hệ (`contradicts=1.35` ... `semantic=0.65`) + bộ đệm kề theo chữ ký DB | Medium | `kas_brain` / `kas_rag` |
| **Second Brain** | `knowledge_canvas.py` | 348 | Bảng không gian chuẩn Obsidian JSON Canvas 1.0 (thiếu bảo toàn `fromEnd`/`toEnd`/`background` khi nhập) | Low | `kas_canvas` (Dart) |
| **Second Brain** | `spaced_repetition.py` | 508 | FSRS v4.5 (19 trọng số, `w[17..18]` chưa dùng, có post-multiplier 0.8/1.25 riêng; **`sync/hlc_crdt.py:667` phụ thuộc chặt vào `fsrs_schedule`**), trích thẻ `Q::A`/`==cloze==`, xuất Anki `.tsv` | Medium | `kas_fsrs` (Dart — bắt buộc giữ parity toán học với CRDT!) |
| **Second Brain** | `second_brain_pro.py` | 987 | KAS Dataview DSL (lỗi cắt `limit=500` trước khi lọc `WHERE`), Live Transclusion `![[...]]`, Inbox Triage (O(K×N) TF-IDF!), GraphRAG 2-hop + PPR, Knowledge Gap Auditor | **High** | `kas_brain` + `kas_rag` (đẩy Dataview xuống SQLite) |
| **Sync** | `sync_engine.py` | 1,958 | 3-way hash bisync (SHA256+MD5 full-tree), LAN Delta Sync, Legacy snapshot metadata merge (không tombstone), bọc HLC/CRDT (lỗi conflated watermark!). Ghi file LAN không nguyên tử, đọc toàn bộ file vào RAM | **Critical** | `kas_sync` (Dart + **ứng viên Rust** cho parallel hash/diff/CRDT) |
| **Indexing / Watch** | `indexer.py`, `fswatch.py`, `watcher.py` | 1,030 | Quét BFS theo sóng, theo dõi thay đổi cục bộ (`watchdog`/polling). `fswatch` hiện ghi lại toàn bộ `storage_index.json` + xóa/nạp lại toàn bộ `folders`/`items` SQLite sau mỗi thay đổi! | **High** | `kas_vault` (**ứng viên Rust** `notify` + delta SQLite) |
| **Catalog / Naming** | `catalog_engine.py`, `normalizer.py`, `naming_pipeline.py`, `auditor.py`, `smart_rules.py` | 4,806 | Xuất Excel Danh mục V7 (`openpyxl`), chuẩn hóa dấu tiếng Việt DP (V6 cũ), pipeline đặt tên 6 tầng V8 (lỗi `c.get("text")` tại L283, `ai_naming_rename` không undo được), kiểm toán & quy tắc tự động | High | `kas_academic` (gộp V6 vào V8, bỏ từ điển cá nhân cứng) |
| **Maintenance / Ops** | `dedup.py`, `ingestor.py`, `inspector.py`, `reporter.py`, `transfer.py` | 3,795 | Quét trùng lặp/rác, nhập liệu phân tuyến (cũ, thay bằng `smart_rules`), tra cứu/báo cáo sức khỏe kho, chuyển tệp lô (nhiều log JSON rời rạc thay vì Undo Journal) | Medium–High | `kas_vault` / `kas_academic` (hợp nhất vào SQLite/Undo) |
| **Lifecycle / Python Env** | `doctor.py`, `setup_tools.py`, `updater.py`, `uninstaller.py` | 3,039 | Chẩn đoán môi trường Python/CLI, cài wheel thủ công trên Android Chaquopy, tự cập nhật SHA-256, gỡ cài đặt | Medium | Thay bằng cơ chế native Windows/Android trong Flutter (`kas_platform`) |

---

### 2.4. `ai/` — Hybrid RAG, Study Studio, AI Providers, FCC & MCP `2026-07-28` (8 tệp, 6,303L) `[VERIFIED]`

| Tệp (`ai/...`) | LOC | Biểu tượng chính (`line`) | Trách nhiệm & Phát hiện trọng yếu | Độ phức tạp `[INFERRED]` | Đích `[INFERRED]` |
| :--- | ---: | :--- | :--- | :--- | :--- |
| `mcp_server.py` | 1,600 | `MCP_PROTOCOL_VERSION = "2026-07-28"` (L35), `handle_mcp_jsonrpc` (L606), `serve_mcp_stdio` (L1340), `install_mcp_client` (L1045), 3-Layer Security (L38-272) | MCP stdio (NDJSON + LSP Content-Length) & Stateless Streamable HTTP `/mcp`; 6 static resources, 4 templates, 5 prompts; 1-click Antigravity/Cursor/Claude. **Lỗ hổng:** Layer-3 fencing/IPI chỉ chạy ở `resources/read`, không chạy ở `tools/call`; `/api/mcp` cũ bỏ qua default `read_only` | **Critical** | `kas_mcp` (Dart; PoC stdio + Streamable HTTP bắt buộc) |
| `tools.py` | 1,630 | `_TOOLS` (50 tools, L345-1092), `execute_agent_tool` (L1593) | Định nghĩa JSON Schema + bộ thực thi 50 công cụ (19 core, 11 studio, 3 naming, 12 brain, 5 file_studio). **Lỗ hổng:** 9 tool `kas_studio_*` + `kas_ai_suggest_name` không giam đường dẫn trong kho (arbitrary host read/write); 18/19 write tool để `destructiveHint=False`; `_tool_doctor_report` hardcode `db_schema_version: 3` (L287) | **High** | `kas_mcp` + `kas_application` (ủy quyền thẳng tới UseCase Dart) |
| `rag.py` | 715 | `LOCAL_EMBED_DIM = 256` (L26), `local_tfidf_embed` (L139), `embed_texts` (L187), `index_embeddings` (L280), `hybrid_search` (L415), `find_related_documents` (L639) | Hybrid RAG 3 kênh: BM25 FTS5 + Vector (`chunks_vec0` hoặc scan `vector_f32` qua `memoryview`/`math.sumprod`) + Vietnamese NFC reranker + RRF (`k=60`). **Lỗi:** mismatch `"openai_compat:"` vs `"openai:"` (L299 vs L230); `model2vec` load model lại mỗi batch; `find_related_documents` nạp toàn bộ nội dung kho vào RAM | **High** | `kas_rag` + `kas_search` (Dart orchestration + **ứng viên Rust/sqlite-vec PoC** cho vector KNN & NFC feature hashing) |
| `bridge.py` | 959 | `AI_PROVIDERS` (5 provider, L18), `AIConfig` (L64), `chat_with_agent` (L628), `stream_chat_with_agent` (L697) | Điều phối AI (builtin offline, OpenAI-compat, Gemini, Anthropic, FCC) bằng `urllib` (0 retry, streaming giả lập sau khi xong, key Gemini đặt trên URL query, vòng tool-calling chat không có khóa read-only) | Medium | `kas_ai` (Dart `dio` + true SSE streaming) |
| `study_studio.py` | 436 | `generate_summary`, `generate_comparison_matrix`, `generate_mindmap`, `generate_flashcards`, `run_study_studio` | 100% offline, trích xuất tất định (không gọi LLM), hỗ trợ xuất `.xlsx`/`Anki .tsv`/Mermaid | Low | `kas_academic` / `kas_rag` (Dart) |
| `naming_ai.py` | 591 | `suggest_name_with_ai` (L426), SHA-256 cache (`ai_naming_cache.json`) | Gợi ý tên lai 2 tầng (offline taxonomy + LLM JSON) kèm guardrail luật V8 | Medium | `kas_ai` + `kas_academic` |
| `fcc.py` | 301 | `probe_fcc_server`, `connect_fcc_to_kas`, `generate_antigravity_fcc_bundle` | Tích hợp proxy Free Claude Code (127.0.0.1:8082) & Antigravity CLI | Low | `kas_ai` (tùy chọn cấu hình) |

---

### 2.5. `studio/`, `digitizer/` & `media/` — Đa phương thức & Số hóa (51 tệp, 23,252L) `[VERIFIED]`

| Phân hệ | Số tệp / LOC | Trạng thái kiến trúc | Phụ thuộc nặng / Ràng buộc | Độ phức tạp `[INFERRED]` | Chiến lược chuyển đổi `[INFERRED]` |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`studio/`** | 30 tệp / 12,780L | **Tầng chuẩn (Canonical IR v2 — `kas.ir.v2`)**: Vision OCR/HTR/VLM, Audio VAD/Whisper, Image/Video analyzer, 7 builders (DOCX/PDF/PPTX/EPUB 3.3/LaTeX/Markup/SecondBrain), Batch/Rolling Book checkpoint (`studio_project.json`). **Lỗi:** `studio/__init__.py:16` vẫn để `"2.9.0"`; `whisper-cli` gọi sai cờ (L484); `pyannote` chưa nối | `tesseract`, `poppler`, `ffmpeg`, `ffprobe`, `pymupdf`, `opencv`, `Pillow`, `numpy`, optional `faster-whisper`/`transformers`/`torch`/`paddleocr`/`easyocr`/`weasyprint`/`libreoffice`. Riêng 6/7 builders là 100% pure Python stdlib! | **Critical** | **Giữ Python worker/bridge chuyển tiếp** cho OCR/HTR/ASR nặng (theo mục 3.3 & 5.3 Master Plan); chuyển dần IR v2 & builders nhẹ sang Dart/Rust sau PoC |
| **`digitizer/`** | 14 tệp / 3,293L | **Pipeline cũ đang chuyển tiếp**: 3 tệp là shim 100% sang `studio/` (`docx_builder`, `drive_sync`, `text_normalizer`); `studio_bridge.py` chuyển `manifest.json` sang `StudioProject`. Còn hardcode đặc thù sách cũ (`ocr_engine.py:219`, `qa_auditor.py:19-98`) | `pymupdf`, `opencv`, `tesseract`, `pdftoppm`, `libreoffice` | High (nhưng **nên hợp nhất/retire**, không port 1:1) | Retire sau khi xác nhận `studio/` phủ 100% quy trình sách cuốn chiếu |
| **`media/`** | 7 tệp / 7,179L | Trình đọc tệp toàn kho (`file_reader.py` 1,995L) + phân tích ảnh/âm thanh/video gắn chặt với Drive/SQLite/V6 rename. **Vi phạm bất biến:** hardcode Drive ID `"1oT10jMXJuS_Av8y_bAzPC_PVZzuj5LXK"` ở `image_analyzer.py:734` và `audio_analyzer.py:728` | `Pillow`, `numpy`, `ffmpeg`, `ffprobe`, `pdfinfo`, `pdftotext`, `tesseract`, `7z`, optional `docling`/`markitdown` | High | Tách text extraction cơ bản sang `kas_file_studio`/`kas_documents`; giữ phân tích media nâng cao ở worker chuyển tiếp |

---

### 2.6. `web/` & `cli/` — Giao diện SPA/PWA, Dual HTTP Server, Desktop & CLI (44 tệp, 28,905L) `[VERIFIED]`

| Thành phần | Quy mô | Thực trạng xác minh | Độ phức tạp `[INFERRED]` | Chiến lược chuyển đổi `[INFERRED]` |
| :--- | :--- | :--- | :--- | :--- |
| **`web/` Python backend** (20 tệp) | 7,598L | **261 tuyến API+MCP** chia sẻ 100% giữa FastAPI và `stdlib-http` (81 `V1_ROUTES` + 180 `ROUTES`) + 4/5 tuyến tĩnh. Có **9 điểm lệch hành vi** (nổi bật: giới hạn JSON 4MB trên `stdlib-http` làm hỏng `/api/studio/upload`; `/openapi.json` & `/docs` lọt qua App Lock; `Origin: null` bỏ qua CSRF!) | High | **Retire ~245 tuyến** (chuyển thành UseCase Dart nội bộ); giữ HTTP nhúng tối giản cho `/mcp` và LAN Sync (~10 tuyến) |
| **`web/static/` SPA/PWA** (19 tệp) | 18,046L | 16 tab, 0 bundler/CDN, `app.js` nguyên khối 4,635L + 12 ES modules (`knowledge_graph.js` 1,933L, `file_studio.js` 1,172L, `digitizer_studio.js` 848L, `second_brain_pro.js` 802L, ...). **Lỗi UI:** Modal Sync Center (`sync_backends.js:605-630`) tìm selector không tồn tại → không thể mở từ UI! | **Critical** | Thay thế từng giai đoạn bằng **Flutter Windows + Android** (Material 3, Riverpod, `go_router`) |
| **`web/desktop.py` & `lifecycle.py`** | 646L | `pywebview` fallback sang Edge/Chrome `--app=URL` (SAC-safe); `runtime.json` không khóa OS; **không** có tray icon, **không** có heartbeat/idle-shutdown | Medium | Thay bằng cửa sổ native Flutter Windows |
| **`web/android_bridge.py`** | 638L | Khởi chạy `stdlib-http` trong Chaquopy, UDP 8766 discovery (`KAS_DISCOVER_V1`), cầu nối SSL/CA Android | High | Thay bằng Flutter Android + Dart UDP/LAN service + MethodChannel SAF/Share |
| **`cli/`** (`main`, `pipelines`, `console`, `terminal`) | 3,261L | 52 lệnh chuẩn + 16 bí danh (`file`/`tep` bị thiếu trong `all_cmds` của `--help`); `pipelines.py` thay đổi `sys.argv` toàn cục không khóa; **Lỗ hổng CRITICAL:** `terminal.py` chế độ `host` thực thi shell OS qua HTTP + `cat` trong chế độ `kas` bị path traversal! | High | Giữ CLI bằng `kas_cli` (Dart `package:args`) nếu chủ dự án duyệt; **tuyệt đối không mở HTTP host terminal** |

---

## 3. Bảng tổng hợp mâu thuẫn giữa Tài liệu và Mã nguồn `[VERIFIED]`

| # | Chủ đề | Tài liệu tuyên bố | Sự thật xác minh trong mã nguồn | Nguồn đối chứng |
|---:| :--- | :--- | :--- | :--- |
| 1 | **Phiên bản SQLite Schema** | `README.md:51,83` & `USER_GUIDE.md:30,36,124` ghi **WAL v8**; `Tổng Quan Hệ Thống - Quản Lý.md:3` ghi **WAL v5**; `SKILL.md` ghi **v5** | **`SCHEMA_VERSION = 9`** (`PRAGMA user_version = 9`), 36 bảng logic trong `kas.db` (33 bảng + 3 FTS5) + `chunks_vec0` động + 2 DB riêng (`sessions.db`, `jobs.db`) | `store/sqlite_store.py:125`, `core/accounts.py:73`, `core/job_queue.py:135` |
| 2 | **`PRAGMA busy_timeout`** | `DEVELOPER_GUIDE.md:121` tuyên bố `kas.db` bật `busy_timeout` | **Không có `PRAGMA busy_timeout`** trong `sqlite_store.py` (chỉ dùng mặc định 5s của Python `sqlite3.connect`) | `store/sqlite_store.py:19-21, 580` |
| 3 | **Số lượng tuyến API HTTP** | `DEVELOPER_GUIDE.md:165,181` & `web/app.py:3` ghi **251**; `DEVELOPER_GUIDE.md:72-73` ghi `85 core + 176 routes_v2`; `routes_studio.py:634` ghi **18** | Thực tế: **`81 V1_ROUTES + 180 ROUTES = 261`** tuyến API+MCP (+ 4/5 tuyến tĩnh + 4 Swagger trên FastAPI); `routes_studio` có **19** tuyến | Live introspection `routes_v1_compat.V1_ROUTES`, `routes_v2.ROUTES`, `web/app.py` |
| 4 | **Plugin SDK Hooks** | `README.md:53`, `DEVELOPER_GUIDE.md:240-248`, `SKILL.md` khẳng định có **5 hook hoạt động & cô lập hoàn toàn** | Chỉ **2/5 hook được nối dây** (`register_mcp_tools`, `register_smart_rules`). 3 hook (`file_parsers`, `backends`, `web_routes`) **có 0 caller** (`collect_web_routes` không tồn tại!). Plugin chạy không sandbox và **plugin bị disable vẫn bị thực thi mã lúc nạp** | `core/plugins.py:155, 230-296, 331-382` |
| 5 | **Số công cụ & tài nguyên MCP** | `Quản Lý.md:21` & `SKILL.md` ghi **26 công cụ, 3 templates**; `DEVELOPER_GUIDE.md:219`, `USER_GUIDE.md:475`, `website/data/mcp-tools.json` ghi **5 static resources**, `listChanged: false` | Thực tế: **50 công cụ** (+ `kas_discover_tools` ở chế độ progressive), **6 static resources** (có thêm `kas://active/mcp-audit`), **4 templates**, **5 prompts**, `tools.listChanged: true` | `ai/tools.py:_TOOLS`, `ai/mcp_server.py:303-370, 636` |
| 6 | **Tính năng không tồn tại (DJVU, RapidOCR, Pyannote)** | `README.md:86`, `DEVELOPER_GUIDE.md:65` ghi hỗ trợ **DJVU**; `USER_GUIDE.md:421` & `mcp-tools.json:808` ghi **RapidOCR** | **0 mã nguồn** xử lý DJVU hoặc RapidOCR trong `src/`; `pyannote.audio` chỉ được probe nhưng chưa bao giờ import/chạy (diarization là heuristic 2.2s) | `digitizer/intake_router.py:170-213`, `studio/audio/transcriber.py:116-151` |
| 7 | **Bất biến "Zero Hardcoded IDs"** | `DEVELOPER_GUIDE.md:47` khẳng định không ghi cứng Folder ID | Tồn tại Drive Folder ID cứng `"1oT10jMXJuS_Av8y_bAzPC_PVZzuj5LXK"` ở 2 module | `media/image_analyzer.py:734`, `media/audio_analyzer.py:728` |
| 8 | **Android `targetSdk` & `versionCode`** | `README.md:20` & `USER_GUIDE.md:4` ghi **API 26–35**; `USER_GUIDE.md:75` ghi **`versionCode 20900` (v2.9.0)** | Gradle thực tế: `compileSdk 34`, `targetSdk 34` (Android 14), `versionCode 30000` (`3.0.0`) | `packaging/android/app/build.gradle:8-15` |
| 9 | **Phiên bản `studio` & `kas_doctor_report`** | SSOT là `3.0.0` & Schema v9 | `studio/__init__.py:16` vẫn là `"2.9.0"`; `_tool_doctor_report` hardcode `"db_schema_version": 3` | `studio/__init__.py:16`, `ai/tools.py:287` |
| 10 | **Vector RAG 512-dim / NumPy** | `ai/rag.py:4, 140` ghi **512 chiều** và dùng **NumPy** | Thực tế `LOCAL_EMBED_DIM = 256` (`local_vi_nfc:256`) và **không import `numpy`** (dùng `memoryview` + `math.sumprod`) | `ai/rag.py:26-30, 139-171, 480-487` |
| 11 | **Cú pháp lệnh CLI trong `README`/`USER_GUIDE`** | Ví dụ `kas studio batch create`, `book create`, `lexicon list`, `--export-queue` | Không khớp `argparse` thực tế trong `studio/cli.py` (sẽ báo lỗi khi chạy); `kas file`/`tep` bị thiếu khỏi `all_cmds` nên ẩn trong `kas --help` | `studio/cli.py:374-529`, `cli/main.py:1016-1060, 1144` |
| 12 | **Lịch sử Schema v1–v4** | `DEVELOPER_GUIDE.md:127-131` ghi `undo_*` ở v2 và `annotations` ở v4 | Trong mã nguồn: `undo_batches`/`undo_actions` ở **v1** (`_SCHEMA_SQL:78-99`), `annotations` ở **v3** (`_SCHEMA_V3_SQL:166`) | `store/sqlite_store.py:78-179` |

---

## 4. Ràng buộc ẩn (Hidden Coupling) & Mã nguồn không còn dùng `[VERIFIED]`

### 4.1. Các nút thắt phụ thuộc chéo nguy hiểm
1. **Biến toàn cục khả biến ở tầng `core`:** `core/config.py:147-217` duy trì 17 biến toàn cục (`ACTIVE_VAULT`, `ROOT_NAME`, `VAULT_SLUG`, ...) và monkey-patch `sys.modules["karius_academic_system.core"]`. Ít nhất 6 module (`core/naming.py:34`, `ops/normalizer.py:30`, `ops/dedup.py:32`, `ops/reporter.py:42`, `ops/catalog_engine.py:49`, `sync/drive_deploy.py:27`) snapshot giá trị lúc import → sai kho khi hot-switch!
2. **Đảo ngược tầng kiến trúc (Layer Inversion):**
   - `core/context.py:16` → `store.sqlite_store.StorageDB`
   - `core/accounts.py:699,1081` → `web.android_bridge`, `ai.load_ai_config`
   - `core/logger.py:434` → `web.android_bridge`
   - `store/academic_store.py:313,385` ↔ `ops/knowledge_graph.py:31` (phụ thuộc vòng!)
   - `ops/explorer_ops.py:26` → `web.streaming` (domain import HTTP multipart handler!)
   - `sync/hlc_crdt.py:667` → `ops.spaced_repetition.fsrs_schedule` (CRDT ràng buộc chặt vào hàm toán học FSRS cụ thể!)
3. **Truy cập trực tiếp biến riêng tư `db._conn`:** 10 module bên ngoài `store/` chạy raw SQL lên `db._conn`; riêng `ops/explorer.py`, `ops/explorer_ops.py` và `ops/file_studio.py` gọi `db._conn.execute(...)` **không khóa `db._lock`**!
4. **Đột biến `sys.argv` & `os.environ` không an toàn đa luồng:** `cli/pipelines.py:65-82` ghi đè `sys.argv` không khóa; `config.py:226`, `settings.py:112`, `drive_api.py:725` dùng `os.environ` làm kênh truyền trạng thái ngầm.

### 4.2. Thành phần chết / trùng lặp không nên port 1:1
- **3 bảng SQLite chết:** `folder_metadata`, `shortcuts`, `catalog_state` trong `kas.db` (chưa bao giờ đọc/ghi).
- **2 dataclass chết:** `StorageItem` và `PipelineStepResult` trong `core/models.py`.
- **3 hook Plugin chết:** `register_file_parsers`, `register_backends`, `register_web_routes` (`core/plugins.py`).
- **55/261 tuyến API không được SPA gọi** (một số vẫn dùng cho CLI/LAN/MCP, riêng `/api/console/run`, `/api/console/jobs/{id}`, `/api/agent/execute`, `/api/mcp` v1 là dư thừa/nguy hiểm).
- **`digitizer/` trùng lặp với `studio/`:** `docx_builder`, `drive_sync`, `text_normalizer` đã là shim; phần còn lại nên hội tụ vào `studio/` thay vì port song song 2 pipeline.

---

## 5. Ma trận đánh giá ứng viên Rust (Rust Candidacy Matrix) `[VERIFIED evidence → INFERRED recommendation]`

> Tuân thủ Mục 5.6 Master Plan: **Dart là mặc định**. Chỉ đề xuất `Rust` hoặc `PoC` khi có bằng chứng bottleneck rõ ràng trong mã nguồn và lợi ích vượt chi phí FFI + build đa nền tảng (Windows x64 + Android `arm64-v8a`).

| Module / Workload | Bằng chứng bottleneck trong mã nguồn hiện tại `[VERIFIED]` | Lợi ích kỳ vọng `[INFERRED]` | Chi phí FFI & Build `[INFERRED]` | Rủi ro nền tảng (Win/Android) `[INFERRED]` | Khuyến nghị |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **File Hashing, Streaming Diff & Linear Regex** (`ops/file_studio.py`, `ops/sync_engine.py`, `ops/dedup.py`) | `file_studio.py:1323` đọc toàn file vào RAM để hash; `difflib.unified_diff` O(N×M); Python `re` có nguy cơ ReDoS (`L1799`); `sync_engine.py:554` hash SHA256+MD5 toàn cây tuần tự; `dedup.py` hash thủ công | **Cao** (10–50× throughput, streaming 0-OOM, regex tuyến tính O(n) chống ReDoS, dùng chung cho Explorer/File Studio/Sync/Dedup) | **Thấp** (API coarse-grained theo batch/file path, kiểu dữ liệu đơn giản, không chạm SQLite) | **Thấp** (pure Rust crates `sha2`, `similar`/`imara-diff`, `regex`, build sạch trên Win x64 & Android `arm64-v8a`) | **PoC đầu tiên (M2.5)** → **Rust** nếu benchmark vượt trội Dart |
| **Vector KNN, Feature Hashing (Vi NFC) & Doc Centroids** (`ai/rag.py`, `ops/knowledge_graph.py:1912`, `ops/second_brain_pro.py:697`) | `rag.py:473-506` scan toàn bảng BLOB khi thiếu `sqlite-vec` hoặc có lọc `branch`/`item_ids`; `local_tfidf_embed` chạy blake2b từng n-gram bằng Python; `knowledge_graph` giới hạn 120 nút vì O(N²) cosine; `find_related_documents` nạp toàn bộ nội dung kho | **Rất cao** (30–100× với SIMD cosine + blake3/NFC hashing; giải quyết bài toán không có `sqlite-vec` trên Android & Windows SAC) | **Trung bình** (truyền buffer `Float32List` / batch chunk IDs; cần quản lý bộ nhớ & benchmark so với `sqlite-vec`) | **Trung bình** (cần kiểm chứng SIMD ARM NEON vs AVX2 và tích hợp `sqlite-vec` trên Android) | **PoC (M7)** — so sánh `sqlite-vec` vs Rust SIMD engine vs Dart baseline |
| **Markdown / Wikilink / Unlinked Mention Scanner & Graph Algos (PageRank/PPR)** (`ops/knowledge_graph.py`, `ops/graph_ppr.py`) | `_mask_code_preserve_offsets` tạo `list(text)` từng ký tự; `find_unlinked_mentions` biên dịch regex trong vòng lặp lồng O(N×T×L) (`L1424`); `rebuild_graph`/`import_obsidian` O(N²); PageRank/PPR vòng lặp dict Python | **Trung bình–Cao** (Aho-Corasick + single-pass parser cho kho >1.000 ghi chú; với kho <1.000 ghi chú, Dart AOT đã đủ nhanh <10ms) | **Trung bình** (cần serialize AST/links/graph qua FFI; tránh để Rust tự ghi SQLite) | **Thấp–Trung bình** (pure Rust `aho-corasick`, `petgraph`) | **Dart trước (M5)** → **PoC Rust** nếu benchmark kho 5k+ ghi chú vượt ngưỡng latency |
| **Local FS Watcher & Incremental Scanner** (`ops/fswatch.py`, `ops/indexer.py`) | `fswatch.py:263` đọc/ghi lại toàn bộ JSON & xóa/nạp lại toàn bộ SQLite; `LocalFSBackend` tuần tự | **Trung bình** (Dart `Directory.watch` + Isolate đủ cho đa số kho; Rust `notify` + `jwalk` lợi thế rõ ở kho >50.000 tệp trên Windows NTFS) | **Trung bình** (stream event qua FFI, Android SAF không dùng `notify` POSIX được!) | **Cao trên Android** (Android dùng SAF `ContentResolver`, không phải FS POSIX chuẩn) | **Dart trước (M4)**; chỉ cân nhắc Rust cho Windows desktop sau profiling |
| **HLC/CRDT Merge Engine & 3-Way Bisync Planner** (`sync/hlc_crdt.py`, `ops/sync_engine.py`) | Hiện tại bottleneck nằm ở lỗi thiết kế (không nối CRUD, lỗi watermark, full-tree hash), không phải CPU merge oplog | **Thấp–Trung bình** cho CPU merge; lợi ích chính nếu cần dùng chung binary cho CLI/server ngoài Flutter | **Cao** (phải đồng bộ chặt với Drift SQLite & FSRS replay mà không vi phạm quy tắc sở hữu DB!) | **Cao** (rủi ro concurrency ghi SQLite nếu Rust chạm DB cùng Drift) | **Dart (M8)** (kèm shared test vectors JSON để có thể tách Rust sau nếu cần) |
| **OOXML/Archive/PDF Parsing & Builders** (`ops/file_studio.py`, `studio/builders/*`) | `file_studio.py` parse ZIP/XML bằng Python; `pdf_builder.py` viết PDF 1.4 thuần Python; PDF rendering cần `pdfrx` (PDFium) | **Trung bình** (PDF đã có `pdfrx`/PDFium; `archive`/`xml` Dart đủ cho tệp vừa, Rust `zip`/`quick-xml` lợi cho tệp >10MB) | **Trung bình–Cao** (nhiều kiểu cấu trúc bảng/slide/PDF phức tạp) | **Trung bình** (binary size & PDFium packaging) | **Dart + `pdfrx` (M6)**; cân nhắc Rust cho archive/XLSX lớn sau benchmark |
| **OCR / HTR / ASR / VAD** (`studio/vision/*`, `studio/audio/*`) | Phụ thuộc mô hình AI/native (`tesseract`, `pymupdf`, `faster-whisper`, `trocr`, `ffmpeg`, `paddleocr`) — chất lượng mô hình tiếng Việt là yếu tố quyết định | **Không rõ / Phụ thuộc mô hình** (ONNX Runtime / whisper.cpp / ML Kit / Python worker) | **Rất cao** (kích thước model/binary lớn trên Android) | **Rất cao** (Windows SAC ký số DLL, Android ABI & RAM) | **PoC riêng (M6+) / Giữ Python Worker chuyển tiếp** |
| **Naming V8, Catalog V7, Citations, Canvas, FSRS, Dataview, Auth, AI HTTP, MCP Protocol** | Thuần logic nghiệp vụ, I/O mạng HTTP hoặc truy vấn SQLite (Dataview nên biên dịch sang SQL thay vì lọc RAM) | **Thấp** (Dart AOT nhanh hơn Python ~10–30× sẵn rồi) | Không tương xứng | Không cần thiết | **Dart** |

---

## 6. Thứ tự chuyển đổi đề xuất dựa trên Phụ thuộc & Rủi ro `[INFERRED]`

1. **M0 (Hiện tại) — Audit & Chốt hợp đồng:** Hoàn tất 8 báo cáo kiểm kê, chủ dự án phê duyệt phạm vi MVP, ranh giới module và sửa các lỗ hổng bảo mật khẩn cấp trên nhánh hiện hành nếu legacy vẫn phục vụ người dùng.
2. **M1 — Governance & ADRs:** Chốt `AGENTS.md`, `.agents/rules/`, và viết ADR-001..ADR-015 (ưu tiên duyệt ADR-001..010 trước khi viết code).
3. **M2 + M2.5 — Flutter Foundation & Rust FFI PoC:** Dựng shell Flutter Windows + Android (Riverpod, `go_router`, Material 3, CI 2 nền tảng) + chạy **PoC Rust FFI đầu tiên** trên **File Hashing + Batch Metadata / Diff** để kiểm chứng build pipeline Windows x64 + Android `arm64-v8a`, error mapping, async, cancellation và benchmark so với Dart baseline.
4. **M3 — Database & Data Migration Foundation:** Thiết kế Drift Schema v10 (tương thích ngược 100% với Schema v9 của `kas.db`, vá các lỗ hổng thiếu `busy_timeout`, FK mềm, rò rỉ `chunks_vec0`, ID 12-hex không ngẫu nhiên), công cụ importer từ bản sao `kas.db`/`storage.db`/`vaults.toml`, integrity checker và backup/restore tests.
5. **M4 — Vault & Storage Adapters:** Khắc phục triệt để lỗi `KAS_DATA_DIR` đa kho Android; triển khai `VaultIdentity` (UUID + slug), `LocalStorageAdapter`, **Android SAF adapter thật** (`MethodChannel`/`DocumentFile`), rồi mới tới Cloud adapters (Google Drive REST v3 + PKCE, WebDAV, S3 có phân trang + retry/backoff).
6. **M5 — MVP & Second Brain Core:** Dashboard, Vault Explorer, Document Library, PDF Reader (`pdfrx`), Notes/Wikilinks/Backlinks, FTS5 Search → **Cán mốc Flutter MVP trên Windows & Android**; tiếp tục Knowledge Graph, Canvas 1.0, FSRS v4.5, Citations, Dataview (đẩy xuống SQLite).
7. **M6 — File Studio & Digitizer cơ bản:** Trình đọc/sửa MD/Code/JSON/CSV/XLSX/DOCX, Diff/Regex/Revisions/Undo; giữ Python worker qua protocol versioned cho OCR/HTR/ASR/VAD đến khi PoC native/ONNX đạt chuẩn chất lượng tiếng Việt.
8. **M7 — Search, Hybrid RAG & AI:** FTS5 + Vietnamese NFC reranker + `sqlite-vec` / Rust SIMD vector PoC + AI Provider abstraction (true SSE streaming, bảo mật API key, giới hạn tool read-only mặc định).
9. **M8 — Sync & HLC/CRDT:** Chốt test vectors dùng chung, sửa dứt điểm lỗi watermark 1 chiều, lỗi `device_id="kas-local"`, nối oplog vào mọi thao tác CRUD, thay HTTP LAN trần bằng TLS/PAKE.
10. **M9 — MCP `2026-07-28` & Plugin Capability Model:** Cổng MCP Dart (stdio + Streamable HTTP `/mcp`) với đầy đủ 3 tầng bảo mật áp dụng cả cho `tools/call` + vault jail; thay thế Python in-process plugin bằng mô hình capability-based an toàn.
11. **M10–M11 — Hardening, Code Signing (Windows SAC!), Cutover & Retirement:** Giải quyết bài toán ký số Authenticode/MSIX cho Flutter Windows trên Smart App Control, kiểm thử tải/pin/bảo mật, chạy song song có cửa sổ rollback trước khi nghỉ hưu hệ thống Python/SPA.
