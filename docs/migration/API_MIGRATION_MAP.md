# KAS M0 — API, Transport, MCP & CLI Migration Map (`API_MIGRATION_MAP.md`)

> **Trạng thái kiểm kê:** Read-Only Audit (M0) — Xác minh trực tiếp bằng runtime introspection trên `web/app.py`, `web/routes_*.py`, `ai/tools.py`, `ai/mcp_server.py`, `cli/main.py` (`v3.0.0`, commit `6ac8843`).  
> **Quy ước nhãn:** `[VERIFIED]`, `[INFERRED]`, `[UNKNOWN]`.

---

## 1. Kiến trúc Web Server hiện tại & Kiểm chứng Route Parity `[VERIFIED]`

KAS hiện chạy **2 động cơ HTTP song song** dùng chung bảng tuyến khai báo:
1. **FastAPI + Uvicorn** (`web/app.py:361-629`): dùng trên Desktop khi không bị chặn DLL; tự sinh thêm 4 tuyến Swagger/OpenAPI.
2. **`stdlib-http` (`ThreadingHTTPServer`)** (`web/app.py:66-358`): thuần thư viện chuẩn Python — bắt buộc cho Windows 11 Smart App Control (SAC-Safe) và Android APK (Chaquopy Python 3.11).

### 1.1. Tổng kiểm kê định lượng tuyến HTTP (đã xác minh bằng introspection) `[VERIFIED]`

| Module định tuyến | Tệp nguồn | Số tuyến | Phân bổ HTTP Method | Tuyến Streaming / Binary |
| :--- | :--- | ---: | :--- | :--- |
| **v1 Compat** | `web/routes_v1_compat.py:362-516` (`v1_handlers_admin.py`, `v1_handlers_ops.py`) | **81** | GET 28 · POST 53 | 2 (`raw_bytes` logs export, `raw_file` Range 206) |
| **v2 Direct** (Core, Jobs, SSE, Upload, RAG, AI/FCC, Study, Annotations, OCR/ASR, MCP, Plugins) | `web/routes_v2.py:766-821` | **37** | GET 15 · POST 19 · DELETE 3 | 4 (`sse`, `upload`, `ai_sse`, `mcp`) |
| **Academic Workspace** | `web/routes_academic.py:328-364` | **29** | GET 10 · POST 18 · DELETE 1 | 2 (`upload_to`, `thumb`) |
| **Sync, Oplog v9, Android v2, Cloud Backends** | `web/routes_sync.py:393-420` | **24** | GET 11 · POST 13 | 2 (`lan_file_get`, `lan_file_put`) |
| **Digitizer Studio** | `web/routes_studio.py:633-655` | **19** *(docstring ghi sai là 18)* | GET 5 · POST 14 | 0 (Base64 JSON) |
| **Naming V8 / AI Pipeline** | `web/routes_naming.py:101-107` | **4** | GET 1 · POST 3 | 0 |
| **Terminal Emulator** | `web/routes_terminal.py:104-115` | **8** | GET 2 · POST 5 · DELETE 1 | 0 (HTTP poll 350ms) |
| **Second Brain (Graph & Notes)** | `web/routes_brain.py:316-341` | **23** | GET 10 · POST 12 · DELETE 1 | 0 |
| **Second Brain Pro (Canvas, FSRS, Dataview, GraphRAG)** | `web/routes_brain_pro.py:242-271` | **23** | GET 8 · POST 13 · DELETE 2 | 0 |
| **File Studio** | `web/routes_file_studio.py:190-205` | **13** | GET 5 · POST 8 | 0 |
| **TỔNG API + MCP** | `V1_ROUTES` (81) + `ROUTES` (180) | **261** | **GET 106 · POST 147 · DELETE 8** | **10 tuyến** (0 trùng lặp, 0 overlap V1/V2) |
| **Static / PWA Shell** | `web/app.py:256-275` vs `429-456` | **4** (FastAPI) / **5** (stdlib) | GET | `/`, `/manifest.webmanifest`, `/sw.js`, `/static/*` (+ `/index.html` trên stdlib) |
| **FastAPI Auto-Docs** | `FastAPI()` mặc định | **4** (chỉ FastAPI) | GET/HEAD | `/openapi.json`, `/docs`, `/docs/oauth2-redirect`, `/redoc` |

### 1.2. 9 sai lệch thực tế giữa FastAPI và `stdlib-http` `[VERIFIED]`
1. **Cắt cụt JSON 4 MiB trên `stdlib-http` (`web/app.py:133`):** `_read_json_any()` giới hạn `4 * 1024 * 1024` byte, trong khi `POST /api/studio/upload` (`routes_studio.py:126`) nhận tệp tối đa 64 MiB (~85 MiB Base64 JSON) → mọi tệp >~3 MiB **hỏng trên Windows SAC-Safe và Android APK** nhưng chạy trên FastAPI.
2. **Rò rỉ xác thực `/openapi.json` & `/docs` trên FastAPI:** `auth_middleware.py:79` chỉ chặn `/api/*` và `/mcp` → thiết bị LAN chưa ghép nối có thể đọc toàn bộ schema 261 tuyến trên FastAPI.
3. **`GET /index.html`:** tồn tại trên `stdlib-http` (`app.py:257`), trả `404` trên FastAPI (`app.py:429`).
4. **Thứ tự khớp tuyến đảo ngược:** `stdlib-http` khớp `v2` trước `v1` (`app.py:304`); FastAPI đăng ký `V1_ROUTES` trước `ROUTES` (`app.py:582-585`).
5. **Phương thức HTTP không hỗ trợ:** `stdlib-http` trả `501` cho `HEAD/OPTIONS/PUT/PATCH`; FastAPI trả `405`.
6. **Vi phạm RFC HTTP 204 tại `DELETE /mcp`:** cả hai động cơ trả thân JSON `{"ok": true}` kèm mã trạng thái `204 No Content`.
7. **Multipart buffering:** `stdlib-http` stream thẳng ra đĩa; FastAPI dùng `SpooledTemporaryFile(8 MiB)`; `lan_file_put` nạp toàn thân vào RAM ở cả hai (`app.py:232,543`).
8. **`Cache-Control` & crash logging:** `stdlib-http` gắn `Cache-Control: no-store` lên mọi response và ghi `record_exception` (trừ `do_DELETE`); FastAPI bỏ qua cả hai.
9. **Range streaming:** `stdlib-http` dùng `stream_raw_file_to_stdlib` (single-range); FastAPI dùng `FileResponse`.

---

## 2. Bản đồ chuyển đổi 261 tuyến HTTP sang Kiến trúc Flutter/Dart `[INFERRED from VERIFIED routes]`

Trong kiến trúc đích **Flutter/Dart Local-First**, ứng dụng giao tiếp trực tiếp với tầng `kas_application` (Dart UseCases) + `kas_database` (Drift/SQLite) + `kas_vault` — **không còn chạy HTTP server nội bộ cho UI**.
- **~245 / 261 tuyến (~94%)** sụp gọn thành **Dart UseCases nội bộ** (hoặc bị nghỉ hưu).
- **Chỉ giữ một HTTP listener nhúng tối giản (`shelf` / `dart:io HttpServer`) cho 2 mục đích ngoại vi:**
  1. **MCP `2026-07-28` Streamable HTTP** trên desktop loopback (`GET/POST/DELETE /mcp`) cho Antigravity / Claude / Cursor.
  2. **Wi-Fi LAN P2P Sync (Opt-in)** giữa PC ↔ Android (~10 tuyến: `health`, `lan-pair`, `lan/manifest`, `lan/diff`, `lan/metadata`, `lan/file`, `oplog/delta`, `oplog/apply`), bắt buộc nâng cấp sang TLS/PAKE thay HTTP trần.

### 2.1. Bảng ánh xạ đầy đủ theo nhóm tuyến

| Nhóm tuyến (Số lượng) | Tuyến tiêu biểu (`file:line`) | Xác thực hiện tại `[VERIFIED]` | Số tuyến SPA không gọi `[VERIFIED]` | Đích chuyển đổi Flutter/Dart `[INFERRED]` | Mốc |
| :--- | :--- | :--- | ---: | :--- | :---: |
| **Health & Lifecycle (2)** | `GET /api/health`, `POST /api/shutdown` (`routes_v1_compat.py:362-363`) | Public / Guarded | 0 | `health` giữ cho LAN probe; **Retire** `/api/shutdown` (native lifecycle) | M2 / M8 |
| **Android & LAN Pairing (9)** | `/api/android/{info,lan-pin,lan-pair,lan-devices/revoke,init-vault,lan-mode}` (`v1`), `/api/android/{pairing-qr,share-inbox}` (`routes_sync.py:320-372`) | Public (`lan-pair`), Guarded | 1 (`share-inbox`) | Giữ HTTP `lan-pair` + UDP 8766 cho LAN P2P (nâng cấp TLS/PAKE); phần còn lại → `kas_platform` / `kas_sync` UseCase | M4 / M8 |
| **Account, App Lock & Integrations (17)** | `/api/account/*` (7), `/api/integrations/*` (10) (`v1_handlers_admin.py:514-634`) | Public (`status`/`login`), RegGuard (`register`), Guarded | 2 (`account/delete`, `oauth-callback`) | `kas_core` + `kas_platform` (Biometric/Keystore/DPAPI, native AppAuth OAuth 2.0 PKCE) | M3–M4 |
| **Settings, Logs, Doctor, Update, Setup, Uninstall (23)** | `/api/settings/*` (6), `/api/logs/*` (4), `/api/doctor`, `/api/setup/*` (3), `/api/uninstall/*` (2), `/api/update/*` (5), `/api/tasks/*` (2) | Guarded | 3 (`check-update`, `settings/import`, `setup/plan`) | Settings/Logs/Doctor/Update → `kas_core` & `kas_platform`; **Retire** Python `setup`/`uninstall`/`tasks/run`/`logs/client` | M2–M10 |
| **Vaults, Overview, Search, Explorer v1/v2, Undo (22)** | `/api/vaults/*` (6), `/api/overview`, `/api/search`, `/api/explorer/*` (13 gồm `raw`, `thumb`, `upload-to`, `facets`), `/api/undo/*` (2) | Guarded | 3 (`vaults/contexts`, `explorer/copy`, `explorer/thumb`) | **Internal UseCases** (`kas_vault`, `kas_documents`, `kas_search`) — truy cập thẳng LocalFS/SAF & Drift SQLite | M4–M5 |
| **Jobs, SSE & Upload (8)** | `/api/routes`, `/api/jobs/*` (4), `GET /api/events` (SSE), `POST /api/upload` | Guarded | 2 (`/api/routes`, `/api/upload`) | **Dart Streams + Isolates** (`kas_application`); **Retire** `/api/routes` & `/api/events` SSE | M2–M3 |
| **Academic: Reader, Notes, Citations, Tags, Bases, Smart Rules (21)** | `/api/reader/*` (2), `/api/notes/*` (4), `/api/citations/*` (4), `/api/tags` (2), `/api/documents/{tags,star}`, `/api/collections` (2), `/api/bases/view`, `/api/smart-rules/*` (4) (`routes_academic.py`) | Guarded | 8 (`citations/save,export`, `tags`, `collections`, 4 `smart-rules`) | **Internal UseCases** (`kas_academic`, `kas_database`); gọi HTTP trực tiếp tới CrossRef/OpenAlex/OpenLibrary/arXiv | M5 |
| **Second Brain Graph & Notes (23)** | `/api/brain/{graph,analytics,node,path,links*,suggest,search,notes*,daily,capture,moc,templates,rebuild,obsidian/*,views}` (`routes_brain.py`) | Guarded | 3 (`suggest`, `views` GET/POST) | **Internal UseCases** (`kas_brain`) + Flutter Canvas 2D force graph | M5 |
| **Second Brain Pro (23)** | `/api/brain/canvases*` (7), `/api/brain/cards*` (8), `/api/brain/{dataview,transclude,inbox*,tasks/toggle}` (5), `/api/brain/{graphrag,synthesize-doc,gaps}` (3) (`routes_brain_pro.py`) | Guarded | 0 | **Internal UseCases** (`kas_canvas`, `kas_fsrs`, `kas_brain`, `kas_rag`) | M5–M7 |
| **File Studio (13)** | `/api/files/{open,recent,templates,create,save,diff,search,replace,format,convert,revisions*}` (`routes_file_studio.py`) | Guarded | 0 | **Internal UseCases** (`kas_file_studio` + Rust FFI hash/diff/regex) | M6 |
| **Naming V8, Audit, Catalog V7 & Junk (12)** | `/api/rules/*` (4), `/api/v2/naming/*` (4), `/api/audit`, `/api/catalog-v7/*` (2), `/api/junk` | Guarded | 4 (`junk`, 3 `v2/naming`) | **Internal UseCases** (`kas_academic`, `kas_ai`) | M5–M6 |
| **Digitizer Studio & OCR/ASR (21)** | `/api/studio/*` (19 trong `routes_studio.py`), `/api/ocr/pdfa`, `/api/media/transcribe` (`routes_v2.py`) | Guarded | 8 (6 `studio/*`, `ocr/pdfa`, `media/transcribe`) | **Internal UseCases** + **Python Worker Bridge có version** cho OCR/HTR/ASR trong giai đoạn chuyển tiếp; **Retire** Base64 `/studio/upload` | M6+ |
| **Hybrid RAG, Study Studio, AI Chat & FCC (20)** | `/api/rag/*` (4), `/api/study/generate`, `/api/ai/{config,chat,chat/stream,conversations*,fcc/*}` (10), `/api/annotations/*` (3), `/api/agent/{tools,execute}` (2) | Guarded | 4 (`rag/search`, `fcc/antigravity`, `agent/tools`, `agent/execute`) | **Internal UseCases** (`kas_rag`, `kas_ai` với true SSE streaming); **Retire khẩn cấp** `POST /api/agent/execute` (bỏ qua MCP policy!) | M7 |
| **Sync, HLC/CRDT Oplog & Cloud Backends (22)** | `/api/sync/{status,peers,pins,pin,conflicts*,bisync}` (8), `/api/sync/lan/*` (7), `/api/sync/oplog/*` (5), `/api/backends/*` (2) (`routes_sync.py`) | Guarded | 9 (`peers`, 6 `lan/*`, `oplog/append`, ...) | **Giữ HTTP cho LAN P2P** (`lan/*` + `oplog/delta,apply`); điều khiển bisync/conflicts/backends → `kas_sync` / `kas_vault` | M8 |
| **MCP `2026-07-28` (10)** | `GET/POST/DELETE /mcp`, `/api/mcp/{clients,install,uninstall,verify,audit,security}` (`routes_v2.py`) + legacy `POST /api/mcp` (`v1`) | Guarded | 1 (`mcp/clients`, + `/mcp` dùng bởi client ngoài) | **Giữ `GET/POST/DELETE /mcp` (Streamable HTTP) + `stdio`** trong `kas_mcp` (Dart); **Retire** legacy `POST /api/mcp` (lỗ hổng `full_local`!); quản lý client/audit → Internal UseCase | M9 |
| **Plugins (3)** | `/api/plugins`, `/api/plugins/reload`, `/api/plugins/{name}/toggle` (`routes_v2.py:733-755`) | Guarded | 3 | **Retire** Python entry_points; thay bằng `kas_plugins` capability UI | M9 |
| **Console v1 & Terminal Emulator (12)** | `/api/console/*` (4), `/api/terminal/*` (8) (`routes_terminal.py`) | Guarded | 2 (`console/run`, `console/jobs`) | **RETIRE HOÀN TOÀN HTTP API** (lỗ hổng RCE Critical!); nếu cần trên desktop chỉ làm command bar cục bộ không mở cổng HTTP | M11 (ngắt sớm) |

---

## 3. Kiểm kê Hợp đồng MCP `2026-07-28` (`ai/mcp_server.py`, `ai/tools.py`) `[VERIFIED]`

### 3.1. Giao thức, Giao vận & Tích hợp Client
- **Phiên bản giao thức:** `2026-07-28` (mặc định), tương thích ngược `2025-11-25`, `2024-11-05` (`ai/mcp_server.py:35-36`).
- **2 giao vận:**
  1. `stdio` (`kas mcp serve`): hỗ trợ cả NDJSON và LSP `Content-Length`, duy trì phiên `session_policy` + `unlocked_domains` và tự hạ quyền xuống `read_only` khi phát hiện IPI.
  2. Stateless Streamable HTTP (`POST /mcp`): hỗ trợ batch JSON-RPC, phản hồi header `MCP-Protocol-Version` & `X-KAS-MCP-Policy`; không có `Mcp-Session-Id` và không có SSE trên `GET /mcp`.
- **Không triển khai:** `resources/subscribe`, `logging/setLevel`, `completion/complete`, `sampling/createMessage`, `roots/list`, `nextCursor`, và chưa phát `notifications/tools/list_changed` dù `initialize` khai báo `listChanged: true`.
- **1-Click Client Config:** Antigravity 2.0 (`~/.gemini/config/mcp_config.json`, khóa `serverUrl` cho HTTP), Antigravity legacy (`~/.gemini/antigravity/mcp_config.json`), Cursor (`~/.cursor/mcp.json`), Claude Desktop.

### 3.2. Danh mục 50 Công cụ, 6 Tài nguyên, 4 Mẫu tài nguyên & 5 Prompts
- **50 công cụ lõi (`ai/tools.py:_TOOLS`):**
  - `core_vault_rag` (**19**): `kas_list_vaults`, `kas_switch_vault`, `kas_vault_stats`, `kas_search`, `kas_list_folder`, `kas_audit`, `kas_preview_rename`, `kas_naming_rules_get`, `kas_naming_rules_set`, `kas_undo_list`, `kas_hybrid_search`, `kas_related_documents`, `kas_read_document_chunks`, `kas_rag_index_embeddings`, `kas_study_studio`, `kas_cross_vault_search`, `kas_jobs_status`, `kas_doctor_report`, `kas_annotations_manage` (duy nhất `destructiveHint=True`).
  - `digitizer_studio` (**11**): `kas_studio_engines`, `kas_studio_ocr`, `kas_studio_htr`, `kas_studio_transcribe`, `kas_studio_analyze_media`, `kas_studio_build_document`, `kas_studio_pipeline`, `kas_studio_batch_project`, `kas_studio_review_apply`, `kas_studio_export_second_brain`, `kas_studio_lexicon`.
  - `naming_v8` (**3**): `kas_ai_suggest_name`, `kas_catalog_taxonomy_plan`, `kas_naming_pipeline_batch`.
  - `second_brain` (**12**): `kas_brain_graph`, `kas_brain_analytics`, `kas_brain_node_context`, `kas_brain_upsert_note`, `kas_brain_create_link`, `kas_brain_shortest_path`, `kas_brain_generate_moc`, `kas_brain_graphrag`, `kas_brain_dataview`, `kas_brain_gaps`, `kas_brain_cards_sync`, `kas_brain_canvas_from_graph`.
  - `file_studio` (**5**): `kas_file_read`, `kas_file_create`, `kas_file_write`, `kas_file_replace`, `kas_file_revisions`.
  - *Meta-tool chế độ progressive:* `kas_discover_tools` (giảm 92.95% kích thước schema bootstrap: 50 → 4 công cụ).
- **6 Static Resources (`mcp_server.py:303-341`):** `kas://vaults`, `kas://active/stats`, `kas://active/naming-rules`, `kas://active/rag-status`, `kas://active/knowledge-graph`, `kas://active/mcp-audit`.
- **4 Resource Templates (`mcp_server.py:344-370`):** `kas://vault/{slug}/{file|content|annotations}/{doc_uid}` và `kas://vault/{slug}/note/{note_id}`.
- **5 Prompts (`mcp_server.py:471-599`):** `kas_audit_advisor`, `kas_organize_vault`, `kas_study_guide`, `kas_research_synthesis`, `kas_second_brain_synthesis`.

### 3.3. Yêu cầu khắc phục bảo mật bắt buộc khi chuyển sang `kas_mcp` (Dart, M9) `[INFERRED from VERIFIED gaps]`
1. Áp dụng **Layer-3 Content Fencing & IPI Scanner** lên cả mọi `tools/call` trả nội dung kho (không chỉ `resources/read`) và xử lý escape không phân biệt hoa/thường.
2. **Giam cứng đường dẫn trong kho (`VaultRootJail`)** cho toàn bộ 9 công cụ `kas_studio_*` và `kas_ai_suggest_name` (hiện đọc/ghi tùy ý trên host!).
3. Gắn `destructiveHint=True` cho mọi công cụ ghi đè/tạo/sửa tệp (`kas_file_write`, `kas_file_create`, `kas_file_replace`, `kas_file_revisions(restore)`, `kas_studio_build_document`, `kas_studio_pipeline`) để `scoped_write` có tác dụng thật.
4. Bỏ hoàn toàn đường vòng `POST /api/mcp` (default `full_local`) và `POST /api/agent/execute` (không policy, không audit log); chặn `tools/call` gọi công cụ chưa được mở khóa trong chế độ `progressive` hoặc thêm allowlist rõ ràng.

---

## 4. Kiểm kê CLI (`kas`, `kas-desktop`, `kas-studio`, `kas-digitizer`) `[VERIFIED]`

- **`kas` (`cli/main.py`, 1,234L):** Cờ toàn cục `--kho`/`--vault`; **52 lệnh chuẩn + 16 bí danh** (quản lý kho, duyệt, chuẩn tên V8, OAuth, DB/FTS5, Undo, Settings, Account, Android, Logs, OCR, Transcribe, Smart Rules, Citations, Second Brain, File Studio, Sync/Oplog, Plugins, AI/RAG/FCC, MCP, Workflows `quy-trinh-nhanh` & `bao-tri-dinh-ki`). Lưu ý: `file`/`tep` chạy được tại `L1144` nhưng thiếu khỏi `all_cmds` (`L1016-1060`).
- **`kas-desktop` (`web/desktop.py`):** Mở `pywebview` hoặc Edge/Chrome `--app=URL` → sẽ được thay bằng thực thi Flutter Windows trực tiếp.
- **`kas-studio` (`studio/cli.py`, 18 lệnh) & `kas-digitizer` (`digitizer/cli.py`, 10 lệnh):** Gắn chặt với stack OCR/HTR/ASR Python → giữ làm CLI worker chuyển tiếp cho tới khi PoC hoàn tất.
- **Quyết định cần chủ dự án chốt (xem Câu hỏi chủ dự án):** Có duy trì CLI `kas` viết bằng Dart (`apps/kas_cli/` dùng `package:args`) song song với Flutter Desktop/Android hay chỉ giữ CLI tối giản (MCP stdio + migration/admin)?
