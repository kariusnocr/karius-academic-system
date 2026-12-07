# KAS M0 — Database & Data Migration Map (`DATABASE_MIGRATION_MAP.md`)

> **Trạng thái kiểm kê:** Read-Only Audit (M0) — Xác minh trực tiếp từ `store/sqlite_store.py`, `store/academic_store.py`, `store/legacy_compat.py`, `core/accounts.py`, `core/job_queue.py`, `sync/hlc_crdt.py`, `ops/sync_engine.py`, `core/config.py`, và chạy introspection trên DB tạm trong `/tmp` (không chạm DB thật).  
> **Quy ước nhãn:** `[VERIFIED]`, `[INFERRED]`, `[UNKNOWN]`.

---

## 1. Cấu trúc đa cơ sở dữ liệu (3 tệp SQLite + Sidecars JSON/File) `[VERIFIED]`

| Vai trò | Phạm vi | Đường dẫn thực tế (`file:line`) | Phiên bản Schema | PRAGMA thực tế |
| :--- | :--- | :--- | :--- | :--- |
| **1. Vault DB chính** | Mỗi kho | `kas.db` (fallback `storage.db` cũ) tại `$KAS_DATA_DIR` > `app_settings.data_dir_override` > `~/.local/share/kas/vaults/<slug>` (`core/config.py:339-377`). **Cảnh báo:** Khi `$KAS_DATA_DIR` được đặt (mặc định trên Android APK!), `slug` bị bỏ qua! | `PRAGMA user_version = 9` (`SCHEMA_VERSION = 9`, `sqlite_store.py:125`), **không** có bảng `schema_migrations` | `journal_mode=WAL`, `synchronous=NORMAL`, `foreign_keys=ON`. **KHÔNG có `busy_timeout`** (dùng mặc định 5s của Python `sqlite3`) |
| **2. Auth Sessions DB** | Toàn cục | `<KAS_CONFIG_DIR hoặc ~/.config/kas>/sessions.db` (`core/accounts.py:72-73,113-143`) | Không version hóa (`0`) | `journal_mode=WAL`, `timeout=10.0`. Không `foreign_keys`, không `busy_timeout` |
| **3. Background Jobs DB** | Toàn cục | `<KAS_CONFIG_DIR hoặc ~/.config/kas>/jobs.db` (`core/job_queue.py:130-136`) | Không version hóa (`0`) | `journal_mode=WAL`. Không `synchronous`, không `foreign_keys`, không `busy_timeout` |

### Dữ liệu ngoài SQLite (phải đưa vào phạm vi kiểm kê & di trú) `[VERIFIED]`
- **Thư mục cấu hình (`~/.config/kas` hoặc `<filesDir>/kas/config` trên Android):** `vaults.toml`, `app_settings.json`, `account.json`, `integrations.json`, `credentials.json`, `token.json`, `ai_config.json`, `naming_rules.json`, `smart_rules.json`, `plugins_state.json`, `plugins/*.py`, `command_history.json`, `runtime.json`.
- **Thư mục dữ liệu kho (`<data_dir>`):** `storage_index.json` (chỉ mục JSON di sản), `naming_rules.json` (theo kho), `file_revisions/rev_*` (ảnh chụp nhị phân không giới hạn dung lượng), `thumbs/<sha24>.jpg`, `drive_preview_cache/` (LRU 256MB), `file_studio_cache/`, `content_cache/{records,text}/`, `media_cache/`, `studio/personal_lexicon.json`, `studio/projects/<id>/studio_project.json`, `ai_naming_cache.json`, `snapshots/`, `reports/`, `logs/`, và các tệp nhật ký JSON cũ (`quarantine_log.json`, `transfer_log.json`, `sheets_sync_state.json`, `sync_manifest.json`, `folder_metadata.json`, `shortcut_cache.json`).
- **Trong thư mục gốc kho người dùng (`<vault_root>`):** Dữ liệu tệp thực của người dùng (KHÔNG thuộc DB) và thư mục cách ly `<vault_root>/.kas_quarantine/<stamp>/`.

---

## 2. Lịch sử di trú Schema `kas.db` (v1 → v9) & Kiểm kê đầy đủ 36+1 bảng `[VERIFIED]`

### 2.1. Tiến hóa Schema (`StorageDB._migrate`, `store/sqlite_store.py:620-687`)
- **v0/v1 (`_SCHEMA_SQL` L18-100 + `items_fts`):** `kv_meta`, `folders`, `items`, `folder_metadata` *(DEAD)*, `shortcuts` *(DEAD)*, `catalog_state` *(DEAD)*, `undo_batches`, `undo_actions`, `items_fts` (FTS5 hoặc bảng thường fallback).
- **v2 (`_SCHEMA_V2_SQL` L128-162):** `documents`, `doc_chunks`.
- **v3 (`_SCHEMA_V3_SQL` L165-199 + `ALTER doc_chunks`):** `annotations`, `ai_conversations`, `ai_messages`; bổ sung `locator`, `embed_model`, `vector_f32` vào `doc_chunks`.
- **v4 (`_SCHEMA_V4_SQL` L202-268 + `ALTER documents`):** `tags`, `document_tags`, `collections`, `collection_items`, `citations`, `notes` (8 cột đầu); bổ sung `thumb_path`, `reading_status`, `reading_locator`, `reading_progress` vào `documents`.
- **v5 (`_SCHEMA_V5_SQL` L271-332):** `sync_peers`, `sync_states`, `sync_conflicts`, `sync_runs`.
- **v6 (`_SCHEMA_V6_SQL` L335-375 + `ALTER notes`):** `knowledge_links`, `note_templates`, `graph_views`; bổ sung 8 cột vào `notes` (`note_type`, `aliases_json`, `tags_json`, `properties_json`, `folder_path`, `word_count`, `is_pinned`, `daily_date`) + 2 index.
- **v7 (`_SCHEMA_V7_SQL` L378-428):** `canvas_boards`, `flashcards`, `flashcard_reviews`.
- **v8 (`_SCHEMA_V8_SQL` L431-448):** `file_revisions`.
- **v9 (`_SCHEMA_V9_SQL` L451-490):** `sync_oplog`, `sync_peer_watermarks`, `mcp_audit_log`.
- **Mở rộng chạy mỗi lần mở DB:** `chunks_fts` (FTS5), `notes_fts` (FTS5 hoặc fallback); `chunks_vec0` (`USING vec0`, tạo động khi `sqlite-vec` được nạp và `ensure_vec0_index()` được gọi).
- **Triggers & Views:** **0 triggers, 0 views** toàn hệ thống! Toàn bộ `items_fts`, `chunks_fts`, `notes_fts`, `chunks_vec0` được đồng bộ bằng mã Python thủ công.

### 2.2. Bảng ánh xạ toàn bộ 39 bảng (`kas.db` + `sessions.db` + `jobs.db`) sang Drift Target

| # | Bảng (DB) | Version | Khóa chính / Khóa ngoại / Index | Định dạng ID / Cột đặc biệt | Trạng thái sử dụng `[VERIFIED]` | Chiến lược ánh xạ Drift (`kas_database`) `[INFERRED]` |
|---:| :--- | :---: | :--- | :--- | :--- | :--- |
| 1 | `kv_meta` (`kas.db`) | v1 | PK `key` | `value` JSON (`last_import_utc`, `vec0_index_meta`) | Đang dùng | Giữ nguyên 1:1 |
| 2 | `folders` | v1 | PK `path`; 3 idx (`id`, `parent_path`, `depth`) | `path` chuẩn NFC; `id` (`loc:...` hoặc Drive ID) | Đang dùng | Giữ nguyên; bổ sung `vault_id` hoặc tách DB theo `vault_id` |
| 3 | `items` | v1 | PK `id`; 5 idx (`parent`, `mime`, `size`, `mod`, `name_ascii`) | `id` là `loc:<rel>` (Local) hoặc Drive ID; `extra_json` | Đang dùng | Giữ nguyên; cân nhắc chuẩn hóa `is_folder` thay vì phụ thuộc MIME Google Drive |
| 4 | `folder_metadata` | v1 | PK `folder_id` | `data_json` | **DEAD (0 caller)** | Không nhập (hoặc giữ đọc tương thích nếu tồn tại dữ liệu ngoài dự kiến) |
| 5 | `shortcuts` | v1 | PK `shortcut_id` | `data_json` | **DEAD (0 caller)** | Không nhập (chuyển dữ liệu từ `shortcut_cache.json` nếu cần) |
| 6 | `catalog_state` | v1 | PK `folder_path` | `content_hash`, `schema_version` | **DEAD (0 caller)** | Hợp nhất `sheets_sync_state.json` vào đây ở M6 |
| 7 | `undo_batches` | v1 | PK `batch_id` | `f"{kind}_{YYYYMMDD_HHMMSS}"` (lỗi trùng giây!) | Đang dùng | Bảo toàn lịch sử; sinh ID mới có hậu tố ngẫu nhiên tránh ghi đè |
| 8 | `undo_actions` | v1 | PK `seq` (AI); **FK** `batch_id → undo_batches` CASCADE; idx `batch_id` | `op`, `item_id`, `extra_json` | Đang dùng | Bảo toàn 1:1; bổ sung handler cho `mkdir`, `copy`, `ai_naming_rename` |
| 9 | `documents` | v2/v4 | PK `doc_uid`, UNIQUE `item_id`; idx `sha256`; **không FK → `items`** | `doc_uid` = 32-hex time-sortable (`48-bit ms + 80-bit random`) | **CỐT LÕI** | **Bảo toàn tuyệt đối 32-hex `doc_uid`**; relink theo `sha256` trước khi rơi về `size+mtime`, không tự ý xóa mất metadata! |
| 10 | `doc_chunks` | v2/v3 | PK `chunk_id` (AI); idx `item_id` (**thiếu idx `doc_uid`!**) | `vector_f32 BLOB` (float32 LE, L2-norm), `embed_model` | **CỐT LÕI RAG** | Bảo toàn 1:1 + **thêm index `doc_uid`**; ghi rõ endianness `<f` |
| 11 | `annotations` | v3 | PK `ann_id`; 2 idx (`doc_uid`, `item_id`) | `ann_` + `doc_uid[:16]` | **CỐT LÕI** | Bảo toàn 1:1; kết nối `sync_oplog` |
| 12 | `ai_conversations` | v3 | PK `conv_id`; idx `updated_at DESC` | `conv_` + `doc_uid[:16]`, `scope_json` | Đang dùng | Bảo toàn 1:1 |
| 13 | `ai_messages` | v3 | PK `msg_id` (AI); **FK** `conv_id → ai_conversations` CASCADE; idx `(conv_id, msg_id)` | `citations_json`, `tool_calls_json` | Đang dùng | Bảo toàn 1:1 |
| 14 | `tags` | v4 | PK `tag_id` (AI), UNIQUE `name`; idx `parent_tag` | `color`, phân cấp `parent_tag` | Đang dùng | Bảo toàn 1:1; bổ sung vào `sync_oplog` |
| 15 | `document_tags` | v4 | PK `(doc_uid, tag_id)`; **FK** `tag_id → tags` CASCADE; idx `tag_id` | Thiếu FK trên `doc_uid` | Đang dùng | Bảo toàn 1:1 |
| 16 | `collections` | v4 | PK `col_id` | `col_` + 14-hex (hoặc SHA1 tên), `filter_json` | Đang dùng | Bảo toàn 1:1 |
| 17 | `collection_items` | v4 | PK `(col_id, doc_uid)`; **FK** `col_id → collections` CASCADE | **Thiếu idx `doc_uid`** | Đang dùng | Bảo toàn 1:1 + thêm idx `doc_uid` |
| 18 | `citations` | v4 | PK `doc_uid`; 3 idx (`cite_key`, `doi`, `isbn`) | `authors_json`, `bibtex_raw` | Đang dùng | Bảo toàn 1:1 |
| 19 | `notes` | v4/v6 | PK `note_id`; 4 idx (`doc_uid`, `title`, `note_type`, `daily_date`) | **16 cột** (`note_` + 14-hex — chỉ 8-bit random!), `aliases/tags/properties/links_json` | **CỐT LÕI** | Bảo toàn đủ 16 cột & `note_id` cũ; ID mới dùng đủ ≥64-bit random |
| 20 | `sync_peers` | v5 | PK `peer_id` | `changes_page_token`, `device_id`, `meta_json` | Đang dùng | Bảo toàn 1:1 |
| 21 | `sync_states` | v5 | PK `(peer_id, rel_path)`; 2 idx (`pinned`, `doc_uid`) | `base_local_sha256`, `base_remote_hash`, `pinned` | Đang dùng | Bảo toàn 1:1; dọn hàng khi xóa/quarantine |
| 22 | `sync_conflicts` | v5 | PK `conflict_id`; idx `(status, peer_id)` | `reason`, `status`, `resolution`, `backup_path` | Đang dùng | Bảo toàn 1:1 + thêm idx `(peer_id, rel_path, status)` |
| 23 | `sync_runs` | v5 | PK `run_id`; idx `(peer_id, started_at DESC)` | `summary_json` | Đang dùng | Bảo toàn 1:1 |
| 24 | `knowledge_links` | v6 | PK `link_id` (AI); 4 idx (`source`, `target`, `relation`, `raw`) | Thiếu UNIQUE trên 6-tuple tự nhiên | **CỐT LÕI** | Bảo toàn 1:1; cân nhắc thêm UNIQUE index chống trùng lặp khi sync |
| 25 | `note_templates` | v6 | PK `template_id` | `tpl_` + 12-hex (**0 bit random!**) | Đang dùng | Bảo toàn 1:1; sửa bộ sinh ID |
| 26 | `graph_views` | v6 | PK `view_id` | `gview_` + 12-hex (**0 bit random!**) | Đang dùng | Bảo toàn 1:1; sửa bộ sinh ID |
| 27 | `canvas_boards` | v7 | PK `canvas_id`; idx `updated_at DESC` | `nodes_json`, `edges_json`, `viewport_json` (JSON Canvas 1.0) | Đang dùng | Bảo toàn 1:1 |
| 28 | `flashcards` | v7 | PK `card_id`; 3 idx (`due`, `source`, `deck`) | Synced: `fc_` + SHA1[:16]; Manual: `fc_` + 14-hex; trạng thái FSRS v4.5 | Đang dùng | Bảo toàn 1:1 + bảo toàn công thức xác định `card_id` |
| 29 | `flashcard_reviews` | v7 | PK `review_id` (AI); **FK** `card_id → flashcards` CASCADE; 2 idx | Nhật ký G-Set để replay FSRS | Đang dùng | Bảo toàn 1:1 |
| 30 | `file_revisions` | v8 | PK `rev_id`; 3 idx (`path`, `item`, `time`) | `rev_<stamp>_<12hex>`, `snapshot_path` | Đang dùng | Bảo toàn 1:1 + chính sách lưu giữ snapshot |
| 31 | `sync_oplog` | v9 | PK `op_id`; 2 idx (`hlc`, `entity+hlc`) | `op_` + SHA256[:24], `hlc_wall_ms`, `hlc_logical`, `device_id`, `is_deleted` | Có bảng, chưa nối CRUD | Bảo toàn 1:1 + nối mọi thao tác ghi |
| 32 | `sync_peer_watermarks` | v9 | PK `peer_id` | Lỗi gộp chung watermark inbound & outbound! | Có bảng (có lỗi) | **Mở rộng v10:** tách rõ `last_pulled_hlc_*` và `last_pushed_hlc_*` (hoặc thêm bảng riêng) |
| 33 | `mcp_audit_log` | v9 | PK `audit_id` (AI); idx `ts_utc DESC` | `args_sha256`, `policy`, `decision`, `ipi_flagged` | Đang dùng | Bảo toàn 1:1; bỏ `executescript` lặp lại mỗi lần ghi |
| 34–36 | `items_fts`, `chunks_fts`, `notes_fts` | v1/v2/v6 | Virtual FTS5 (`unicode61`) hoặc bảng fallback thường | Không có SQL trigger | **CỐT LÕI** | Dùng SQLite FTS5 đóng gói sẵn (`sqlite3_flutter_libs`) cả Windows & Android; cân nhắc đồng bộ bằng Drift transaction hoặc trigger có kiểm soát |
| 37 | `chunks_vec0` (động) | v9+ | `USING vec0(chunk_id PK, embedding float[dim])` | Phụ thuộc extension C `sqlite-vec` | Tùy chọn | Xem ADR-012: nếu thiếu `sqlite-vec` trên target, bảng này là tái tạo được (derived index) từ `doc_chunks.vector_f32`! |
| 38 | `sessions` (`sessions.db`) | — | PK `token_hash`; 2 idx (`scope`, `expires_at`) | SHA-256 token, TTL float giây | Đang dùng | Tách sang Drift/secure storage cho LAN paired devices |
| 39 | `jobs` (`jobs.db`) | — | PK `job_id`; idx `created_at` | `log_json`, `params_json`, `result_json` | Đang dùng | Tách sang bảng Drift riêng hoặc hàng đợi tác vụ Dart |

---

## 3. Quyền sở hữu Database & Bản đồ xung đột truy cập đồng thời (Drift vs Python vs Rust) `[VERIFIED → INFERRED]`

### 3.1. Thực trạng truy cập đồng thời hiện tại `[VERIFIED]`
- **12 tệp ghi trực tiếp `._conn`** và **27+ tệp khởi tạo `StorageDB()` ngắn hạn** mà không có connection pool!
- Mỗi lần gọi `StorageDB()` đều chạy `executescript(_SCHEMA_SQL)` (vào trạng thái autocommit + xin khóa schema/WAL), không có `PRAGMA busy_timeout` (chỉ có 5s mặc định của `sqlite3`), không có retry `SQLITE_BUSY`.
- **3 module (`explorer.py`, `explorer_ops.py`, `file_studio.py`) gọi `db._conn.execute(...)` không qua `db._lock`**!
- `legacy_compat.py:46-78` so sánh `st_mtime` của `kas.db` với `storage_index.json` — trong chế độ WAL, ghi vào `kas.db-wal` **không đổi `st_mtime` của `kas.db`** cho đến khi checkpoint, dẫn tới nguy cơ ghi đè dữ liệu mới trong SQLite bằng JSON cũ!
- `JobQueue.__init__` (`core/job_queue.py:139-142`) đánh dấu `interrupted` cho mọi job `queued`/`running` mỗi khi khởi tạo → **hỏng nếu 2 tiến trình cùng mở `jobs.db`**.

### 3.2. Quy tắc sở hữu DB bắt buộc cho kiến trúc Flutter/Dart + Rust `[INFERRED — tuân thủ Mục 5.1 & 6.1 Master Plan]`
1. **Single Writer Ownership (Drift làm chủ duy nhất):** Trong giai đoạn chuyển tiếp và kiến trúc đích, **Drift (Dart) sở hữu duy nhất kết nối ghi vào DB mục tiêu (`kas_next.db` hoặc bản sao đã migration của `kas.db`)**.
2. **Rust KHÔNG mở kết nối ghi SQLite song song:** Mọi Rust engine (hashing, diff, vector search, graph/markdown parser) nhận dữ liệu đầu vào qua FFI từ Dart và trả kết quả để Drift ghi trong transaction nguyên tử. Ngoại lệ duy nhất (nếu có cho vector index) bắt buộc phải có ADR và stress-test đồng thời.
3. **Cấm chạy ghi đồng thời Python legacy + Flutter trên cùng 1 tệp `kas.db`:**
   - Trong quá trình chuyển tiếp (M3–M10), Flutter đọc/nhập dữ liệu từ **bản sao** hoặc khóa độc quyền (advisory lock file `kas.lock`) để ngăn người dùng mở song song KAS Python v3.0 và KAS Flutter trên cùng 1 kho mà không có kiểm soát.
   - `chunks_vec0` là **chỉ mục dẫn xuất (derived index)**: nếu mở `kas.db` từ Drift/Rust khi chưa nạp `sqlite-vec`, tuyệt đối không tạo trigger tham chiếu `chunks_vec0` để tránh lỗi `no such module: vec0`.
4. **Cấu hình PRAGMA chuẩn hóa ở Drift (`kas_database`):**
   - `PRAGMA journal_mode = WAL;`
   - `PRAGMA synchronous = NORMAL;`
   - `PRAGMA foreign_keys = ON;`
   - `PRAGMA busy_timeout = 10000;` (vá thiếu sót hiện tại!)
   - `PRAGMA temp_store = MEMORY;`
   - Ghi nhận rõ bảng `schema_migrations` bên cạnh `PRAGMA user_version` và bọc mỗi bước migration trong transaction nguyên tử.

---

## 4. Rủi ro mất dữ liệu trọng yếu cần xử lý ngay ở M3 `[VERIFIED]`

1. **`_relink_orphan_documents()` xóa mất `documents` (`sqlite_store.py:837-869`):** Không kiểm `sha256`, xóa hẳn `documents` (mất sao, tiến độ đọc, `doc_uid`, embeddings) và làm mồ côi `annotations`/`tags`/`citations`/`notes` nếu tệp cục bộ đổi tên kèm sửa nội dung hoặc `size=0`.
2. **Rò rỉ vector ma trong `chunks_vec0` (`sqlite_store.py:865,958`):** `upsert_doc_chunks` và `_relink_orphan_documents` quên xóa `chunk_id` cũ khỏi `chunks_vec0`.
3. **HLC/CRDT mất thao tác offline:** CRUD chưa ghi `sync_oplog`; `run_lan_delta_sync` gộp chung watermark inbound/outbound bỏ sót local ops có `hlc < remote_max_hlc`; `device_id="kas-local"` trùng nhau giữa thiết bị; `flashcard` LWW đè trạng thái FSRS; `merge_metadata_bundle` (không tombstone) hồi sinh bản ghi đã xóa.
4. **Xung đột sinh ID (PK Collision):** `tpl_` và `gview_` cắt `new_doc_uid()[:12]` (0 bit ngẫu nhiên!), `note_`/`canvas_`/`fc_`/`col_` cắt `[:14]` (chỉ 8 bit ngẫu nhiên), `undo_batches.batch_id` phân giải theo giây (`INSERT OR REPLACE` xóa lô trước đó trong cùng giây!).
5. **Dual-write JSON ↔ SQLite (`legacy_compat.py`):** Lỗi WAL `st_mtime` + nuốt exception (`except Exception: pass`) gây lệch âm thầm.
6. **Chạm kho trên Android (`KAS_DATA_DIR`):** `core/config.py:344-350` bỏ qua `slug`, làm kho thứ 2 ghi đè lên `kas.db` của kho thứ 1!
7. **Không có cơ chế dọn rác sidecar:** `file_revisions/`, `thumbs/`, `file_studio_cache/`, `.kas_quarantine/` phình to không giới hạn.

---

## 5. Quy trình & Tiêu chí kiểm chứng Migration (M3 Blueprint) `[INFERRED]`

1. **Inventory & Snapshot Backup:** Tự động phát hiện cả `kas.db` lẫn `storage.db` cũ, `vaults.toml`, `sessions.db`, và các thư mục sidecar; tạo bản sao lưu nén kèm `SHA-256` và kiểm thử restore thành công trước khi đọc/nhập.
2. **Read-Only Source Import:** Mở `kas.db` nguồn ở chế độ `mode=ro&immutable=0` (chỉ đọc, không gọi `_migrate` ghi đè nguồn); nếu nguồn `< v9` thì nâng cấp trên **bản sao tạm** rồi mới ánh xạ sang Drift target.
3. **Integrity Checker (`kas_migration/integrity_checker.dart`):**
   - Đối chiếu `COUNT(*)` của toàn bộ 30 bảng hoạt động (trừ 3 bảng chết đã xác nhận rỗng).
   - Đối chiếu 100% tập `doc_uid`, `note_id`, `ann_id`, `card_id`, `canvas_id`, `rev_id`, `op_id`.
   - Kiểm tra `PRAGMA integrity_check` và `PRAGMA foreign_key_check` + báo cáo bản ghi mồ côi (`annotations`/`document_tags`/`citations`/`notes` trỏ tới `doc_uid` không tồn tại trong `documents` — **bảo toàn và gắn cờ trong conflict report, không tự ý xóa!**).
   - Kiểm tra độ dài byte & checksum các BLOB `doc_chunks.vector_f32`.
   - Kiểm tra tái lập chỉ mục FTS5 (`items_fts`, `chunks_fts`, `notes_fts`) khớp 100% truy vấn mẫu tiếng Việt có/không dấu.
   - Xác minh tham chiếu đường dẫn tệp trong `file_revisions.snapshot_path` và `documents.thumb_path`.
4. **Rollback Window:** Giữ nguyên `kas.db` nguồn ở trạng thái read-only + tệp backup trong suốt cửa sổ chuyển đổi; mọi bước importer đều idempotent / resumable.
