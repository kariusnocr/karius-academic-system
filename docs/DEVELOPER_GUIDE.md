# Hướng Dẫn Nhà Phát Triển & Kiến Trúc Hệ Thống — Karius Academic System (KAS v3.0.0)

> **Phiên bản mã nguồn**: KAS `v3.0.0` (`versionCode 30000` · SQLite WAL Schema v9 · Python 3.11+)  
> **Kho mã nguồn**: https://github.com/kariusnocr/karius-academic-system  
> **Tài liệu người dùng**: [`docs/USER_GUIDE.md`](USER_GUIDE.md)

---

## Mục Lục

1. [Kiến trúc 5 Tầng & Nguyên tắc Thiết kế](#1-kiến-trúc-5-tầng--nguyên-tắc-thiết-kế)
2. [Bản đồ Cấu trúc Mã nguồn](#2-bản-đồ-cấu-trúc-mã-nguồn)
3. [Thiết lập Môi trường Phát triển](#3-thiết-lập-môi-trường-phát-triển)
4. [Tầng Dữ liệu SQLite WAL Schema v9 & Migration](#4-tầng-dữ-liệu-sqlite-wal-schema-v9--migration)
5. [Tầng Backend Lưu trữ (5 Adapters)](#5-tầng-backend-lưu-trữ-5-adapters)
6. [Máy chủ Web Thống nhất (`routes_v2` ↔ FastAPI ↔ `stdlib-http`)](#6-máy-chủ-web-thống-nhất-routes_v2--fastapi--stdlib-http)
7. [Giao diện SPA, Virtual Scrolling & Android Bridge](#7-giao-diện-spa-virtual-scrolling--android-bridge)
8. [Máy chủ MCP 2026-07-28 & AI Agent (50 Tools)](#8-máy-chủ-mcp-2026-07-28--ai-agent-50-tools)
9. [Phát triển Plugin với KAS Plugin SDK (`kas.plugins`)](#9-phát-triển-plugin-với-kas-plugin-sdk-kasplugins)
10. [Kiểm thử, Bảo mật & Các Bất biến Bắt buộc](#10-kiểm-thử-bảo-mật--các-bất-biến-bắt-buộc)
11. [Đồng bộ Phiên bản (SSOT), Đóng gói & Quy trình CI/CD](#11-đồng-bộ-phiên-bản-ssot-đóng-gói--quy-trình-cicd)

---

## 1. Kiến trúc 5 Tầng & Nguyên tắc Thiết kế

KAS được thiết kế theo kiến trúc **5 tầng tách biệt chặt chẽ** để cùng một lõi Python vận hành đồng nhất trên **Windows 11 SAC-Safe (`stdlib-http` thuần không cần thư viện C biên dịch ngoài)**, **Desktop FastAPI/Uvicorn**, **CLI**, **MCP Server** và **Android APK v2 (Chaquopy Python 3.11)**.

```mermaid
flowchart TD
    L5["L5 · Clients & Surfaces\nDesktop Workspace · Digitizer Workbench · File Studio · Web PWA · Android APK v2 (v30000) · CLI · MCP Clients"]
    L4["L4 · Unified Transport & Plugin Bus\n261 HTTP Routes (100% FastAPI ↔ stdlib-http) · HLC Oplog & MCP Audit APIs · SSE JobQueue (6 kinds) · Terminal Shell · MCP 2026-07-28 (50 tools) · kas.plugins"]
    L3["L3 · Domain Services & AI Engines\nExplorer v2 · Digitizer Studio v2 (OCR/HTR/VAD/Batch/Builders) · File Studio · Second Brain · Hybrid GraphRAG PPR · HLC/CRDT Bisync"]
    L2["L2 · Local-First SQLite Data Plane (WAL Schema v9)\n36 Tables · doc_uid · 3 FTS5 Indexes · Vector Embeddings/vec0 · HLC Oplog · MCP Audit Log · File Revisions · Undo Journal · PBKDF2 Auth"]
    L1["L1 · Multi-Vault Storage Backends (5 Adapters)\nLocal FS/NAS · Google Drive API · WebDAV (RFC 4918) · S3 / R2 / MinIO (SigV4) · rclone"]

    L5 --> L4
    L4 --> L3
    L3 --> L2
    L2 --> L1
```

### Nguyên tắc kiến trúc bất biến

1. **100% Route-Parity (`FastAPI` ↔ `stdlib-http`)**: Mọi endpoint mới phải đăng ký qua hệ thống `Route(...)` dùng chung trong `web/routes_*.py` để chế độ Windows 11 SAC-Safe (`kas ui --stdlib`) và Android Chaquopy có đầy đủ 100% chức năng như FastAPI/Uvicorn.
2. **An toàn mặc định (Dry-run & Reversible)**: Các lệnh/API biến đổi tệp hàng loạt ưu tiên `dry_run=True` mặc định, sử dụng `.kas_quarantine/`, kiểm tra xung đột `SHA-256` (`expected_sha256`), chụp `file_revisions` và ghi `undo_batches` / `undo_actions`.
3. **Zero Hardcoded IDs & Zero Telemetry**: Tuyệt đối không ghi cứng Folder ID, API key, token cá nhân hoặc gửi dữ liệu ra ngoài khi người dùng không chủ động cấu hình.
4. **Windows SAC-Safe**: Mọi kịch bản `.ps1` / `.cmd` dưới `packaging/windows/` bắt buộc thuần **7-bit ASCII** và xuống dòng **CRLF** (`\r\n`) để PowerShell 5.1 đọc chuẩn trên Windows 10/11 không cần BOM UTF-8.

---

## 2. Bản đồ Cấu trúc Mã nguồn

```text
karius-academic-system/
├── src/karius_academic_system/
│   ├── core/          # Vaults, VaultContext, 5 backends, OAuth, settings, accounts,
│   │                  # naming/naming_rules, catalog_spec, JobQueue, plugins.py, logger
│   ├── store/         # sqlite_store.py (WAL Schema v9, 36 bảng), academic_store.py, legacy_compat.py
│   ├── ops/           # explorer_ops.py, file_studio.py, knowledge_graph.py, graph_ppr.py, knowledge_canvas.py,
│   │                  # spaced_repetition.py, second_brain_pro.py, citations.py, reader_notes.py,
│   │                  # smart_rules.py, sync_engine.py, naming_pipeline.py, auditor/normalizer/dedup,
│   │                  # indexer/ingestor/transfer/watcher/fswatch/updater/uninstaller/doctor
│   ├── media/         # file_reader.py, content_analyzer.py, image/audio/video_analyzer.py, transcriber.py
│   ├── digitizer/     # Dây chuyền số hóa cuốn chiếu PDF/EPUB/DJVU -> DOCX + studio_bridge.py (IR v2)
│   ├── studio/        # KAS Digitizer Studio v2.9: core/normalizer (PersonalLexicon), vision (Auto-Deskew,
│   │                  # Figure/Table/Equation, Hybrid VLM, HTR Review), audio (VAD chunking),
│   │                  # builders (DOCX/PDF/PPTX/EPUB 3.3/LaTeX/SecondBrain/Markup),
│   │                  # pipelines/studio.py & pipelines/project.py (Batch/Rolling Checkpoint) & cli.py
│   ├── ai/            # rag.py (BM25 + Vector RRF/vec0), study_studio.py, bridge.py (LLM/SSE),
│   │                  # naming_ai.py, tools.py (50 tool schemas + executors), mcp_server.py
│   ├── web/           # app.py (85 core routes + FastAPI/stdlib dispatcher),
│   │                  # 9 module routes_*.py (176 routes_v2), streaming.py, desktop.py,
│   │                  # lifecycle.py, android_bridge.py, static/ (SPA ES Modules + PWA)
│   ├── cli/           # main.py (52 lệnh + 16 bí danh), pipelines.py, terminal.py, console.py
│   └── sync/          # hlc_crdt.py (HLC + CRDT Oplog), drive_deploy.py, github_sync.py
├── packaging/         # sync_version.py (SSOT), build_sac_bundle.py, build_binary.py,
│                      # build_android_apk.py, windows/, android/ (Gradle + Chaquopy)
├── website/           # Website chính thức GitHub Pages (song ngữ VI/EN, Archival Paper / Obsidian Ink)
├── docs/              # USER_GUIDE.md, DEVELOPER_GUIDE.md & đặc tả Chuẩn V7/V8
├── tests/             # Unit tests, route-parity, security, và tests/e2e/website/ (50 Playwright tests)
└── .github/workflows/ # ci.yml, release.yml, pages.yml
```

### 4 Điểm vào CLI (`pyproject.toml`)

| Entrypoint | Target | Mục đích |
| :--- | :--- | :--- |
| `kas` | `karius_academic_system.cli.main:main` | CLI hợp nhất (52 lệnh + 16 bí danh) |
| `kas-desktop` | `karius_academic_system.web.desktop:main` | Cửa sổ Desktop độc lập / SAC-safe App Mode |
| `kas-digitizer` | `karius_academic_system.digitizer.cli:main` | Số hóa sách cuốn chiếu sang `.docx` |
| `kas-studio` | `karius_academic_system.studio.cli:main` | KAS Digitizer Studio (OCR/HTR/ASR/Builders) |

---

## 3. Thiết lập Môi trường Phát triển

```bash
# 1. Clone kho mã nguồn và tạo môi trường ảo Python 3.11+ / 3.12
git clone https://github.com/kariusnocr/karius-academic-system.git
cd karius-academic-system
python3 -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .\.venv\Scripts\Activate.ps1

# 2. Cài đặt ở chế độ editable kèm nhóm phụ thuộc phát triển
pip install -e ".[dev,web]"

# 3. Cài đặt tùy chọn cho kiểm thử Playwright E2E (website & web UI)
pip install playwright
playwright install chromium

# 4. Kiểm tra nhanh trạng thái dự án
python3 packaging/sync_version.py --check
kas doctor --json
```

---

## 4. Tầng Dữ liệu SQLite WAL Schema v9 & Migration

Tất cả dữ liệu chỉ mục và trạng thái của mỗi kho được lưu trong `kas.db` (bật `PRAGMA journal_mode=WAL`, `PRAGMA foreign_keys=ON`, `busy_timeout`) quản lý bởi [`src/karius_academic_system/store/sqlite_store.py`](../src/karius_academic_system/store/sqlite_store.py) (`SCHEMA_VERSION = 9`).

### 4.1. Tiến hóa Schema (`v1` → `v9`)

| Schema | Phiên bản KAS | Nhóm bảng bổ sung |
| :---: | :---: | :--- |
| **v1** | v1.9.x | `kv_meta`, `folders`, `items`, `shortcuts`, `catalog_state`, `folder_metadata` |
| **v2** | v2.0.0 | `doc_uid` bền vững, `documents`, `doc_chunks`, `items_fts`, `chunks_fts`, `undo_batches`, `undo_actions` |
| **v3** | v2.1.0 | Vector embeddings cục bộ trong `doc_chunks`, `ai_conversations`, `ai_messages` |
| **v4** | v2.2.0 | `AcademicStore`: `annotations`, `citations`, `tags`, `document_tags`, `collections`, `collection_items` |
| **v5** | v2.3.0 | 3-way Bisync: `sync_peers`, `sync_states`, `sync_conflicts`, `sync_runs` |
| **v6** | v2.6.0 | Second Brain Knowledge Graph: `notes`, `notes_fts`, `knowledge_links`, `graph_views`, `note_templates` |
| **v7** | v2.7.0 | Second Brain Complete: `canvas_boards`, `flashcards`, `flashcard_reviews` |
| **v8** | v2.8.0 | KAS File Studio: `file_revisions` (lưu ảnh chụp lịch sử trước khi ghi & khôi phục 1 chạm) |
| **v9** | v3.0.0+ | Đồng bộ HLC/CRDT & Kiểm toán MCP: `sync_oplog`, `sync_peer_watermarks`, `mcp_audit_log` |

Tổng cộng **36 bảng** (gồm **3 bảng ảo FTS5**: `items_fts`, `chunks_fts`, `notes_fts`).

### 4.2. Quy tắc viết Migration mới (`v9` → `v10`)

1. Tăng `SCHEMA_VERSION` trong `src/karius_academic_system/store/sqlite_store.py`.
2. Thêm khối `CREATE TABLE IF NOT EXISTS ...` và chỉ mục cần thiết vào `DDL` / hàm `_migrate(...)` sao cho **idempotent** (chạy lại nhiều lần không lỗi).
3. Nếu bổ sung cột trên bảng cũ, luôn kiểm tra `PRAGMA table_info(<table>)` trước khi `ALTER TABLE ... ADD COLUMN`.
4. Luôn sử dụng `VaultContext` (`core/context.py`) để mở đúng `kas.db` theo `slug` kho — không dùng biến toàn cục đơn kho để tránh rò rỉ dữ liệu giữa các kho.
5. Bổ sung unit test xác minh nâng cấp từ schema cũ lên schema mới mà không mất dữ liệu hiện có.

---

## 5. Tầng Backend Lưu trữ (5 Adapters)

Mọi kho dữ liệu triển khai giao diện chung trong [`src/karius_academic_system/core/drive_base.py`](../src/karius_academic_system/core/drive_base.py) và được khởi tạo qua [`src/karius_academic_system/core/drive_factory.py`](../src/karius_academic_system/core/drive_factory.py):

| Backend | Module triển khai | Ghi chú kỹ thuật |
| :--- | :--- | :--- |
| `local` | `core/local_fs.py` | Truy cập trực tiếp ổ cục bộ / NAS, tính SHA-256 streaming |
| `gdrive` | `core/drive_api.py`, `core/drive_cli.py` | Google Drive API v3 OAuth 2.0 độc lập + Changes API tăng cường |
| `webdav` | `core/cloud_backends.py` | Chuẩn WebDAV RFC 4918 (PROPFIND/GET/PUT/MKCOL/MOVE/DELETE) |
| `s3` | `core/cloud_backends.py` | S3 / Cloudflare R2 / MinIO ký số AWS Signature V4 thuần Python |
| `rclone` | `core/cloud_backends.py` | Ủy quyền thao tác qua CLI `rclone` cho mọi remote cloud |

---

## 6. Máy chủ Web Thống nhất (`routes_v2` ↔ FastAPI ↔ `stdlib-http`)

### 6.1. Cơ chế 100% Route-Parity (251 HTTP Routes)

Thay vì viết logic trùng lặp cho FastAPI và `http.server` thuần Python, KAS gom toàn bộ API v2 vào bảng định tuyến khai báo thống nhất (`Route(method, pattern, handler)`):

| Module định tuyến | Số Route | Chức năng chính |
| :--- | :---: | :--- |
| `web/app.py` (core routes) | 85 | Khởi động, cấu hình, kho, quét, chuẩn hóa, danh mục, AI chat, MCP `/mcp` |
| `web/routes_v2.py` | 28 | Explorer v2, FTS5, Hybrid RAG, Study Studio, JobQueue SSE (6 loại tác vụ), Plugins |
| `web/routes_academic.py` | 29 | Reader Studio, Annotations, Citations, Tags, Collections/Bases, Smart Rules |
| `web/routes_brain.py` | 23 | Knowledge Graph, Backlinks, Unlinked Mentions, PageRank, Daily Notes, MOC, Obsidian Sync |
| `web/routes_brain_pro.py` | 23 | JSON Canvas 1.0, FSRS v4.5 Flashcards, KAS Dataview, Inbox Triage, GraphRAG, Gap Auditor |
| `web/routes_sync.py` | 19 | LAN Pairing (QR/PIN), 3-way SHA-256 Bisync, Offline Pinning, Conflicts |
| `web/routes_studio.py` | 19 | Digitizer Studio engines, upload, preview-image, OCR/HTR/ASR/Media, document IR, review/apply, lexicon, batch/book projects & run, export-brain, builders, pipelines |
| `web/routes_file_studio.py` | 13 | File Info, Read/Paginate, Create, Save (SHA-256 guard), Diff, Replace, Revisions, Restore, Convert |
| `web/routes_terminal.py` | 8 | Embedded Terminal Emulator sessions, ANSI stream, Virtual Vault Shell |
| `web/routes_naming.py` | 4 | AI Naming V8 suggestions, Catalog taxonomy plan, Batch naming dry-run |
| **Tổng cộng** | **251** | **Đồng nhất 100% giữa FastAPI/Uvicorn và `stdlib-http`** |

### 6.2. Thêm một Endpoint API mới đúng chuẩn

1. Viết logic nghiệp vụ thuần Python trong tầng `ops/` hoặc `studio/` (không phụ thuộc `fastapi.Request` hay `BaseHTTPRequestHandler`).
2. Đăng ký route bằng `Route("POST", "/api/v2/my-feature", handle_my_feature)` trong module `web/routes_*.py` tương ứng và nạp vào `ROUTES` tổng của `web/routes_v2.py`.
3. Xử lý đầu vào từ đối tượng ngữ cảnh request thống nhất (query params, path params, JSON body, `VaultContext`) và trả về `(status_code, dict_payload)`.
4. Nếu tác vụ chạy dài (OCR, số hóa Batch/Book, quét toàn kho, lập chỉ mục RAG), đẩy vào `JobQueue` (`core/job_queue.py`) qua các `JOB_KINDS` (`studio-pipeline`, `studio-batch`, `index-content`, `rag-embed`, `ocr-pdfa`, `transcribe-media`) và phát tiến độ qua SSE (`/api/events`).
5. Chạy kiểm thử đối chiếu tuyến (`route-parity`) để xác nhận cả FastAPI và `stdlib-http` trả về kết quả giống hệt nhau.

### 6.3. Bảo mật tầng HTTP

- **App Lock**: Mật khẩu cục bộ băm bằng `PBKDF2-HMAC-SHA256` (200.000 vòng) trong `core/accounts.py`.
- **CSRF & Origin Guard**: Mọi request ghi (`POST`/`PUT`/`PATCH`/`DELETE`) kiểm tra nghiêm ngặt header `Origin` / `Referer` trên `127.0.0.1` / `localhost` hoặc Bearer Token đã ghép đôi LAN.
- **LAN Pairing & Rate Limiting**: Ghép đôi PC ↔ Android yêu cầu mã PIN 6 số / QR dùng một lần có giới hạn tốc độ thử sai.
- **Path Traversal & Android Sandbox Guard**: Mọi đường dẫn tệp trong File Studio, Digitizer Studio và Terminal đều được chuẩn hóa `Path.resolve()` và ràng buộc chặt bên trong thư mục gốc kho hiện hành hoặc workspace hợp lệ.

---

## 7. Giao diện SPA, Virtual Scrolling & Android Bridge

- **Không cần bước build Node/Webpack cho Web App**: Toàn bộ giao diện ứng dụng nằm tại `src/karius_academic_system/web/static/` dùng thuần HTML/CSS/ES Modules (`js/main.js`, `digitizer_studio.js`, `file_studio.js`, `knowledge_graph.js`, `second_brain_pro.js`, `academic_workspace.js`, `rag_studio.js`, `sync_backends.js`, `virtual-list.js`).
- **Cuộn ảo (`KASVirtual`)**: `web/static/js/virtual-list.js` xử lý hiển thị mượt mà danh sách 10.000+ tệp mà không làm nặng DOM.
- **PWA & Offline**: `manifest.webmanifest` và `sw.js` (precache `digitizer_studio.js` cùng toàn bộ module lõi) tự động được cập nhật cache version qua `packaging/sync_version.py`.
- **Android Bridge (`web/android_bridge.py`)**: Kết nối WebView Android (`MainActivity.java`) với máy chủ Python Chaquopy nội bộ (SAF folder URI, Share-to-KAS intent, QR/ISBN camera callback).

---

## 8. Máy chủ MCP 2026-07-28 & AI Agent (50 Tools)

Máy chủ Model Context Protocol nằm tại [`src/karius_academic_system/ai/mcp_server.py`](../src/karius_academic_system/ai/mcp_server.py), dùng chung định nghĩa & bộ thực thi công cụ từ [`src/karius_academic_system/ai/tools.py`](../src/karius_academic_system/ai/tools.py).

- **Giao thức hỗ trợ**: `2026-07-28` (mặc định), tương thích ngược `2025-11-25` và `2024-11-05`.
- **2 Kênh giao vận**:
  - `stdio` (NDJSON & Content-Length LSP framing): `kas mcp serve`
  - Stateless Streamable HTTP: `POST http://127.0.0.1:8765/mcp` (và legacy `/api/mcp`) kèm header `MCP-Protocol-Version`.
- **Danh mục hiện có (v2.9.0)**:
  - **50 Tools**: 19 lõi (`kas_list_vaults`, `kas_search`, `kas_hybrid_search`, `kas_study_studio`...), **11 Digitizer Studio** (`kas_studio_engines`, `kas_studio_ocr`, `kas_studio_htr`, `kas_studio_transcribe`, `kas_studio_analyze_media`, `kas_studio_build_document`, `kas_studio_pipeline`, `kas_studio_batch_project`, `kas_studio_review_apply`, `kas_studio_export_second_brain`, `kas_studio_lexicon`), 3 AI Naming (`kas_ai_suggest_name`, `kas_catalog_taxonomy_plan`, `kas_naming_pipeline_batch`), 12 Second Brain (`kas_brain_*`), 5 File Studio (`kas_file_*`).
  - **5 Static Resources**: `kas://vaults`, `kas://active/stats`, `kas://active/naming-rules`, `kas://active/rag-status`, `kas://active/knowledge-graph`.
  - **4 Resource Templates**: `kas://vault/{slug}/file/{doc_uid}`, `kas://vault/{slug}/content/{doc_uid}`, `kas://vault/{slug}/annotations/{doc_uid}`, `kas://vault/{slug}/note/{note_id}`.
  - **5 Prompts**: `kas_audit_advisor`, `kas_organize_vault`, `kas_study_guide`, `kas_research_synthesis`, `kas_second_brain_synthesis`.

- **Tích hợp tự động với Antigravity (2.0 / IDE / CLI), Cursor & Claude Desktop**:
  - Hàm lõi trong `ai/mcp_server.py`: `get_mcp_client_paths()`, `generate_mcp_client_config()` (hỗ trợ `serverUrl` cho `antigravity-http`), `get_mcp_client_status()`, `install_mcp_client()` (gộp JSON nguyên tử + sao lưu `.bak` + đồng bộ bản cũ `~/.gemini/antigravity/mcp_config.json` nếu có), `uninstall_mcp_client()` và `verify_mcp_connection()`.
  - CLI: `kas mcp install --client antigravity`, `kas mcp uninstall`, `kas mcp status`, `kas mcp doctor`.
  - HTTP API (100% parity FastAPI ↔ `stdlib-http` trong `web/routes_v2.py`): `GET /api/mcp/clients`, `POST /api/mcp/install`, `POST /api/mcp/uninstall`, `POST /api/mcp/verify`.

### Quy ước thêm công cụ MCP mới

1. Khai báo schema trong `ai/tools.py` với đầy đủ `name`, `description`, `inputSchema` (JSON Schema rõ ràng) và `annotations` (`title`, `readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`).
2. Cài đặt nhánh thực thi trong `execute_agent_tool(...)` đảm bảo trả về JSON serializable, có giới hạn kích thước đầu ra và kiểm tra an toàn đường dẫn/tham số.
3. Nếu cập nhật công cụ công khai, đồng bộ lại `website/data/mcp-tools.json` và `tests/e2e/website/conftest.py`.

---

## 9. Phát triển Plugin với KAS Plugin SDK (`kas.plugins`)

Hệ thống Plugin trong [`src/karius_academic_system/core/plugins.py`](../src/karius_academic_system/core/plugins.py) hỗ trợ **cô lập lỗi hoàn toàn** — nếu một plugin gặp ngoại lệ khi nạp hoặc chạy, lõi KAS ghi nhật ký lỗi vào `PluginRecord.error` và tiếp tục vận hành bình thường.

### 9.1. 5 Hooks mở rộng của lớp `KasPlugin`

| Hook | Giá trị trả về | Tác dụng |
| :--- | :--- | :--- |
| `register_file_parsers()` | `Dict[str, Callable[[Path], str]]` | Thêm trình trích xuất văn bản cho định dạng tệp tùy biến (vd: `.rst`, `.org`) |
| `register_smart_rules()` | `List[Dict[str, Any]]` | Bổ sung quy tắc tự động gắn thẻ/định tuyến cho Smart Rules Engine |
| `register_mcp_tools()` | `List[Dict[str, Any]]` | Đăng ký công cụ mới cho cả MCP `2026-07-28` và Chatbot AI v2 |
| `register_web_routes(route_cls)` | `List[Route]` | Đăng ký HTTP route mới tự động chạy trên cả FastAPI và `stdlib-http` |
| `register_backends()` | `Dict[str, Callable[..., Any]]` | Thêm adapter backend lưu trữ mới |

### 9.2. Ví dụ Plugin Drop-in (`~/.config/kas/plugins/my_academic_plugin.py`)

Bạn có thể tạo khung mẫu nhanh bằng `kas plugins scaffold my_academic_plugin` hoặc tự viết tệp Python:

```python
from pathlib import Path
from typing import Any, Callable, Dict, List
from karius_academic_system.core.plugins import KasPlugin


class MyAcademicPlugin(KasPlugin):
    name = "my-academic-plugin"
    version = "1.0.0"
    description = "Hỗ trợ trích xuất tệp .org và công cụ MCP đếm từ tùy chỉnh"
    author = "your-name"

    def register_file_parsers(self) -> Dict[str, Callable[[Path], str]]:
        return {".org": lambda p: p.read_text(encoding="utf-8", errors="replace")}

    def register_mcp_tools(self) -> List[Dict[str, Any]]:
        return [
            {
                "name": "plugin_word_count",
                "description": "Đếm số từ trong một chuỗi văn bản học thuật.",
                "inputSchema": {
                    "type": "object",
                    "properties": {"text": {"type": "string"}},
                    "required": ["text"],
                },
                "annotations": {"readOnlyHint": True, "destructiveHint": False},
                "handler": lambda args: {
                    "words": len(str(args.get("text", "")).split())
                },
            }
        ]

    def register_web_routes(self, route_cls: Callable[..., Any]) -> List[Any]:
        def _ping(_ctx: Any) -> tuple[int, dict[str, Any]]:
            return 200, {"ok": True, "plugin": self.name}

        return [route_cls("GET", "/api/v2/plugins/my-academic/ping", _ping)]


PLUGIN = MyAcademicPlugin()
```

### 9.3. Đóng gói Plugin phân phối qua `pyproject.toml`

```toml
[project.entry-points."kas.plugins"]
my_academic_plugin = "my_academic_plugin:MyAcademicPlugin"
```

Quản lý trực tiếp bằng CLI: `kas plugins list`, `kas plugins reload`, `kas plugins enable <name>`, `kas plugins disable <name>`.

---

## 10. Kiểm thử, Bảo mật & Các Bất biến Bắt buộc

### 10.1. Các lệnh kiểm tra tiêu chuẩn trước khi mở PR

```bash
# 1. Đồng nhất phiên bản & kiểm tra chuẩn ASCII + CRLF cho Windows SAC scripts
python3 packaging/sync_version.py --check

# 2. Kiểm tra phong cách mã nguồn (Ruff) & kiểu tĩnh (Mypy)
ruff check src tests packaging
mypy src

# 3. Bộ kiểm thử lõi (không yêu cầu Playwright — giống GitHub Actions CI)
pytest -m "not e2e"

# 4. Kiểm tra website tĩnh (giống .github/workflows/pages.yml)
for f in website/js/*.js website/data/*.js; do node --check "$f"; done
python3 -c 'import json, glob; [json.load(open(f, encoding="utf-8")) for f in glob.glob("website/data/*.json")]'

# 5. Bộ kiểm thử Playwright E2E cho website/ (50 tests, 4 tiers, Desktop/Tablet/Mobile, Light/Dark, VI/EN)
pytest tests/e2e/website/ -v
```

### 10.2. Danh sách bất biến không được phá vỡ

- **Phạm vi nền tảng**: Chỉ hỗ trợ chính thức **Windows 10/11** và **Android 8.0+**. Không thêm liên kết cài đặt `.dmg`/`.pkg`/Linux binary trên `website/`.
- **Chứng chỉ Android cố định**: Không thay đổi `applicationId` (`io.github.kariusnocr.kas`) hay keystore phát hành (SHA-1 `FF:D4:BA:CE:3C:48:C1:53:AF:BC:44:B3:AD:FE:6D:5C:31:8B:61:BC`).
- **Website Design System**: Mặc định luôn là giao diện sáng **Archival Paper (`#f6f5f1`)**, chế độ tối **Obsidian Ink** tuyệt đối không dùng tông màu tím neon (được kiểm tra tự động bằng hàm `is_purple_hue` trong `tests/e2e/website/test_tier4_workflows.py`).
- **Song ngữ VI/EN 100% Parity**: Mọi khóa trong `website/data/i18n-*.js` phải tồn tại đồng thời ở cả `vi` và `en`.

---

## 11. Đồng bộ Phiên bản (SSOT), Đóng gói & Quy trình CI/CD

### 11.1. Single Source of Truth (`packaging/sync_version.py`)

`pyproject.toml` là nguồn duy nhất cho số phiên bản SemVer `X.Y.Z`. Khi nâng phiên bản, **không sửa tay từng tệp** — hãy chạy:

```bash
# Nâng phiên bản đồng loạt (tự tính versionCode = major*10000 + minor*100 + patch)
python3 packaging/sync_version.py --set 2.9.0

# Xác minh đồng bộ & chuẩn Windows SAC ASCII+CRLF
python3 packaging/sync_version.py --check
```

Công cụ tự động đồng bộ `pyproject.toml`, `__init__.py`, `kas_config.json`, `web/static/index.html`, `sw.js`, `packaging/android/app/build.gradle`, `MainActivity.java`, `kas_android_boot.py`, `install_android_termux.sh`, `packaging/windows_version_info.txt` và các script Windows `.ps1`/`.cmd`.

### 11.2. Đóng gói các bản phát hành cục bộ

```bash
# 1. Gói Windows 11 SAC-Safe ZIP (thuần Python, không .exe PyInstaller)
python3 packaging/build_sac_bundle.py

# 2. Tệp thực thi độc lập Windows x64 (.exe qua PyInstaller — chạy trên Windows)
python3 packaging/build_binary.py

# 3. Ứng dụng Native Android APK v2 (Gradle + Chaquopy)
python3 packaging/build_android_apk.py
```

### 11.3. Quy trình GitHub Actions CI/CD

| Workflow | Trigger | Vai trò |
| :--- | :--- | :--- |
| [`.github/workflows/ci.yml`](../.github/workflows/ci.yml) | PR & Push vào `main` | Chạy `sync_version.py --check`, `ruff`, `mypy`, `pytest` trên Python 3.11/3.12, Windows 11 SAC-Safe PowerShell 5.1 và Android Gradle `assembleDebug`. |
| [`.github/workflows/release.yml`](../.github/workflows/release.yml) | Đẩy thẻ tag `v*` | Build tự động `kas-windows-sac-safe.zip`, `kas-windows-x64.exe`, `kas-android.apk` (ký bằng secret keystore cố định), wheel/sdist, sinh `SHA256SUMS.txt` và xuất bản GitHub Release. |
| [`.github/workflows/pages.yml`](../.github/workflows/pages.yml) | Push vào `main` sửa `website/` | Kiểm tra cú pháp `node --check` & JSON schema rồi triển khai `website/` lên GitHub Pages. |

### Quy trình đóng góp (Pull Request)

1. Tạo nhánh tính năng từ `main` (`feat/...`, `fix/...`, `docs/...`).
2. Viết mã kèm unit tests / route-parity tests / E2E tests tương ứng.
3. Chạy đầy đủ các bước kiểm tra ở Mục 10.1.
4. Mở Pull Request nhắm vào `main`, đảm bảo toàn bộ 4 jobs CI xanh trước khi gộp.
