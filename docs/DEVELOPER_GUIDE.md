# Hướng Dẫn Nhà Phát Triển — Karius Academic System (`KAS v1.0.0`)

> **Phiên bản mã nguồn:** KAS `v1.0.0` Genesis (`ADR-001`..`ADR-006` · Python 3.11+ · 7-Layer DAG · Plugin API v2.1)  
> **Tài liệu kiến trúc chuẩn:** [`docs/architecture/KAS_ARCHITECTURE.md`](architecture/KAS_ARCHITECTURE.md) · [`docs/adr/README.md`](adr/README.md) · [`AGENTS.md`](../AGENTS.md)

---

## 1. Nguyên Lý Thiết Kế & 7-Layer Strict Acyclic DAG

`KAS v1.0.0` tuân thủ nghiêm ngặt kiến trúc phân tầng một chiều (`L0` -> `L6`), được kiểm chứng tự động bằng phân tích AST trong `scripts/verify_security_gate.py`:

| Tầng | Gói / Thư mục | Trách nhiệm chính |
| :--- | :--- | :--- |
| **L0** | `foundation/` | Không phụ thuộc ngoài: động cơ 16 hệ chữ (`multilingual.py`, `scripts_data.py`), bộ lọc Zero-Leak (`redaction.py`) |
| **L1** | `core/` | `VaultContext` bất biến (0 biến toàn cục `sc.*`), `vaults.py`, `file_types.py`, `local_fs.py` (`VaultRootJail`), `drive/{client,mutations,sync_delta}.py`, `naming/{rules,evaluator,profiles}.py`, `plugins.py` (API v2.1), `settings.py` |
| **L2** | `store/`, `media/readers/` | `schema_v1.py` (+ `auto_upgrade_legacy_db`), `sqlite_core.py`, `items_repo.py`, `search_repo.py`, `academic_store.py`, `media_repo.py`, `fts.py`; bộ đọc hợp nhất `media/readers/{pdf,ooxml,ebooks,text}.py` |
| **L3** | `studio/` | `core/{ir,formulas,translator,faithful_cleaner,normalizer,engines,unit_orchestrator}.py`, `visuals/{tables,diagrams,charts}.py`, `vision/{preprocess,ocr_backends,ocr_pipeline,htr,hybrid_perception,vision_llm}.py`, `audio/transcriber.py`, `ingestors/web/{fetch,parser,crawl}.py`, `builders/{docx_builder,docx_elements,pdf_builder,pdf_writer,markup_builder,academic_3a_exporter,second_brain_exporter}.py`, `pipelines/` |
| **L4** | `ops/`, `ai/rag/`, `ai/naming_ai.py` | Explorer v2 (`O(1)` delta + SQL facets), `smart_rules.py`, `dedup.py` (cached SHA-256), `citations.py`, `file_studio_pkg/`, `kg/{weights,algorithms,parser,templates,obsidian_sync}.py`, `graph_ppr.py`, `dataview_engine.py`, `experience_store.py`; Hybrid RAG v2 `ai/rag/{chunker,embedder,lexical,fusion,reranker,service}.py` |
| **L5** | `cli/`, `ai/mcp_server.py`, `ai/tool_domains/`, `ai/tools.py` | CLI dispatcher mỏng `< 220 LOC` (`cli/commands/{vault,studio,brain,experience,system}_cmds.py`, 25 lệnh); máy chủ MCP `2026-07-28` (`~50` tools, `mcp_security.py`, `mcp_jobs.py`) |
| **L6** | `python_mcp_hub/`, `plugins/`, `digitizer_ssot/`, `scripts/` | Giao vận MCP stdlib (`server.py`, `connect.py`), 2 plugin chính thức (`cloud-backends`, `publishers`), SSOT `v1.0.0` (Apache-2.0, stdlib thuần), cổng bảo mật & SBOM |

---

## 2. Thiết Lập Môi Trường Phát Triển

```bash
git clone https://github.com/kariusnocr/karius-academic-system.git
cd karius-academic-system
python3 -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .\.venv\Scripts\Activate.ps1

pip install -e ".[media,formula,translate,dev]"
pip install -e plugins/kas-plugin-cloud-backends -e plugins/kas-plugin-publishers
```

---

## 3. Quy Ước Mã Sạch & Dependency Injection

1. **Không dùng trạng thái toàn cục `sc.*`:** Mọi thao tác trên kho nhận `ctx: VaultContext` bất biến (`core/context.py`) và mở kết nối luồng an toàn qua `ctx.open_db()`.
2. **Trần kích thước tệp & độ phức tạp:**
   - Mục tiêu `<= 650 LOC`/tệp; trần CI cứng `<= 850 LOC` (`0` tệp `>= 1,000 LOC`).
   - Độ phức tạp vòng lặp `CC <= 18` (`ruff` bật đủ bộ quy tắc `E, F, W, I, B, UP, SIM, PERF, PIE, C901`).
   - `mypy src python_mcp_hub plugins` đạt **0 lỗi**.
3. **PEP 562 Lazy Imports:** Duy trì `import karius_academic_system < 30 ms`; không import nặng (`numpy`, `PIL`, `faster_whisper`, `sympy`, `docling`) ở cấp mô-đun tại `L1`/`L2`.
4. **Chuẩn Unicode NFC-Safe cho nội dung khoa học:** Tuyệt đối không chạy `unicodedata.normalize("NFKC", ...)` trên toàn văn bản chứa công thức, đơn vị SI hoặc ký hiệu hóa học vì `NFKC` phá hủy chỉ số trên/dưới (`²`, `₂`) và ký tự toán học (`ℏ`, `ℕ`, `ℝ`). Luôn gọi `studio/core/formulas.py` (`mask_formulas` / `normalize_unicode_nfc`).

---

## 4. Tầng Dữ Liệu `store/schema_v1.py` & Tách Biệt Experience Cache

- `store/schema_v1.py` hợp nhất toàn bộ lược đồ SQLite WAL từ ngày đầu: `folders`, `items`, `shortcuts`, `documents` (gồm `sha256`, `language`, `formula_count`), `doc_chunks` (gồm `chunk_sha256`, `formula_tokens`), `items_fts`, `chunks_fts`, `media_segments`, `document_tags` hợp nhất, `embedding_spaces`, `chunk_vectors_v2`, `annotations`, `citations`, `collections`, `collection_items`, `notes`, `notes_fts`, `knowledge_links`, `file_revisions`, `undo_batches`, `undo_actions`, `mcp_audit_log`, kèm 5 B-tree index tối ưu truy vấn facet `< 15 ms`.
- `auto_upgrade_legacy_db()` xử lý nâng cấp không phá hủy mọi tệp `kas.db` cục bộ cũ (tạo bản sao lưu SQLite Backup API trước khi chạy DDL idempotent và kiểm chứng `PRAGMA integrity_check`).
- `ops/experience_store.py` lưu tệp nguồn thuần Markdown + YAML + `manifest.json` trong `KAS_EXPERIENCE_DIR` và luôn đặt tệp `experience_index_<hash>.sqlite` trong thư mục cache cục bộ của máy để không bao giờ khóa CSDL trên ổ đồng bộ đám mây.

---

## 5. Phát Triển Plugin Với Plugin API v2.1 (8 Hooks)

Khai báo entry point trong nhóm `kas.plugins` của `pyproject.toml` và kế thừa `KasPlugin` (`src/karius_academic_system/core/plugins.py`):

| # | Hook | Vai trò |
| :-: | :--- | :--- |
| 1 | `register_file_parsers()` | Đăng ký trình đọc cho định dạng tệp tùy chỉnh |
| 2 | `register_smart_rules()` | Bổ sung quy tắc phân loại / gắn thẻ tự động |
| 3 | `register_mcp_tools()` | Đăng ký công cụ mở rộng cho máy chủ MCP `2026-07-28` |
| 4 | `register_backends()` | Đăng ký storage adapter (`webdav`, `s3`, `r2`, `rclone`, ...) |
| 5 | `register_ingestors()` | Đăng ký ingestor hoặc publisher đầu ra mở rộng |
| 6 | `register_rag_rerankers()` | Đăng ký bộ xếp hạng lại kết quả cho Hybrid RAG v2 |
| 7 | `register_translators()` | Đăng ký `TranslationBackend` mới (tự động thừa hưởng khóa công thức IR + `AcademicGlossary`) |
| 8 | `register_visual_renderers()` | Đăng ký bộ kết xuất bảng/sơ đồ/biểu đồ mới cho `kas_studio_visuals` |

Kiểm tra tương thích và cô lập lỗi bằng `kas plugins doctor`.

---

## 6. Digitizer SSOT `v1.0.0` (Apache-2.0) & KAS-VN-DocBench

- Toàn bộ kỹ năng, lược đồ Canonical IR `1.0.0` và trình biên dịch 4 kênh nằm trong `digitizer_ssot/` (giấy phép **Apache-2.0**, 100% Python stdlib, không kéo phụ thuộc lõi Track 1).
- Mọi chỉnh sửa kỹ năng hoặc IR phải được kiểm định bằng trình biên dịch SSOT và bộ kiểm chuẩn `KAS-VN-DocBench` (bao gồm kiểm chuẩn công thức OMML/LaTeX/SI/Hóa học và NFC-Safe).

---

## 7. Bộ Lệnh Kiểm Định Chất Lượng Trước Khi Commit / PR

```bash
python3 scripts/verify_security_gate.py
python3 scripts/generate_sbom.py --verify-only
python3 scripts/export_website_catalog.py --check
ruff check src python_mcp_hub tests scripts plugins digitizer_ssot/subprograms_core digitizer_ssot/compiler benchmarks/kas_vn_docbench
mypy src python_mcp_hub plugins
python3 -m pytest -v -m "not e2e"
python3 digitizer_ssot/compiler/kas_dist_compiler.py --verify
PYTHONPATH=src python3 benchmarks/kas_vn_docbench/run_benchmark.py
PYTHONPATH=src python3 benchmarks/rag_scale_bench.py --scales 1000,10000
python3 python_mcp_hub/connect.py doctor
```

Kiểm tra cú pháp toàn bộ JavaScript của `website/`:

```bash
node --check website/js/main.js
```
