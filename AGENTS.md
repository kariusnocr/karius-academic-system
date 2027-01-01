# AGENTS.md — Karius Academic System (`KAS v2.0.0`) Governance & Engineering Charter

> **Repository:** `kariusnocr/karius-academic-system`  
> **Architecture (`ADR-001`..`ADR-010`):** **100% Pure-Python AI-Platform-First Academic Knowledge Platform** — 3 Core Pillars, 4 Read-Only MCP Apps Sidecars (`ui://kas/*`, CSP & WCAG 2.2 AA), Plugin API `v2.2` (`9` hooks including `register_mcp_apps`), Opt-In OAuth 2.1 + PKCE (`S256`) + RFC 9728/8707 Team Gateway, Clean SQLite WAL (`schema_v2.py` with lossless `v1.x -> v2.0` auto-upgrade, `kg_triples`, `kg_entity_synonyms`, `merkle_nodes`, `translation_memory`, `citation_edges`, `web_cache`), Accumulated Experience Vault (`HLC + Merkle-DAG` & OWASP ASI06 Quarantine), MCP `2026-07-28` (`54` Core Tools, `11` Resources, `kas://experience/context`, Sampling/Elicitation/Progressive), HippoRAG 2 + Late-Interaction MaxSim Reranker, Obsidian `.base`/`.canvas` 2-Way Sync, FAIR `RO-Crate 1.1` Export, Zotero 7 EAV Bridge, Scientific Formulas OMML v2, Multilingual IR Translation + TM, 16+ Output Formats, Tiered Web Research (`W0`/`W1`/`W2`), Academic Visuals+, Digitizer SSOT `v2.0.0` (IR `2.0.0`), and 2 Official Plugins (`kas-plugin-cloud-backends`, `kas-plugin-publishers`).  
> **Blueprint, Guides & Policy:** [`docs/architecture/KAS_ARCHITECTURE.md`](docs/architecture/KAS_ARCHITECTURE.md) · [`docs/adr/README.md`](docs/adr/README.md) · [`docs/PLUGIN_SDK_TEMPLATE.md`](docs/PLUGIN_SDK_TEMPLATE.md) · [`examples/`](examples/) · [`CONTRIBUTING.md`](CONTRIBUTING.md) · [`SECURITY.md`](SECURITY.md) · **Dual-Track License:** [`LICENSE`](LICENSE) + [`digitizer_ssot/LICENSE`](digitizer_ssot/LICENSE)

---

## 1. Workflow Bắt Buộc (Analyze -> Plan -> Approve -> Implement -> Test -> Report)

1. **Analyze:** Đọc mã nguồn thực tế, tests và tài liệu liên quan; xác minh giả định bằng bằng chứng từ code.
2. **Plan:** Chia nhỏ nhiệm vụ có phạm vi, ranh giới tệp và tiêu chí nghiệm thu rõ ràng.
3. **Approve:** Trình bày kế hoạch hoặc ADR để chủ dự án phê duyệt trước khi thay đổi kiến trúc, hợp đồng công khai, schema hoặc xóa/di dời mã lõi.
4. **Implement:** Chỉ sửa trong phạm vi đã duyệt; giữ repo gọn nhẹ, thuần Python, tuân thủ nghiêm 7-Layer DAG, `<= 600 LOC`/tệp và `CC <= 12`.
5. **Test:** Chạy đầy đủ bộ cổng kiểm định tại Mục 3 trước khi báo cáo hoàn thành.
6. **Report:** Báo cáo rõ ràng mục tiêu, tệp thay đổi, lệnh và kết quả kiểm chứng thực tế.

---

## 2. Các Bất Biến Không Được Phá Vỡ (`ADR-001`..`ADR-010`)

1. **Pure-Python AI-Platform-First & 3 Trụ Cột (`ADR-001`):**
   - Không thêm mã nguồn ứng dụng cài đặt riêng (Flutter/Dart, Rust FFI, Android APK, Windows MSIX/PyInstaller, Web SPA/FastAPI) vào nhánh `main`. Giao diện trực quan đi qua 4 MCP Apps Sidecars chỉ-đọc (`ui://kas/*`).
   - Duy trì đúng 2 plugin chính thức (`kas-plugin-cloud-backends`, `kas-plugin-publishers`) trên Plugin API v2.2 (9 hooks gồm `register_mcp_apps`); không thêm mã thừa ngoài 3 Trụ cột và Kho Kinh nghiệm.
   - Duy trì nạp lạnh `< 30 ms` bằng PEP 562 lazy imports.
2. **Strict 7-Layer Acyclic Import DAG & Clean Code (`ADR-001`, `ADR-002`, `ADR-010`):**
   - Chỉ import một chiều từ tầng cao xuống tầng thấp (`L0 foundation` -> `L1 core` -> `L2 store/media` -> `L3 studio` -> `L4 ops/ai.rag` -> `L5 cli/ai.mcp` -> `L6 python_mcp_hub/plugins/digitizer_ssot/scripts`); `0` vòng lặp import.
   - Trần kích thước tệp CI `<= 600 LOC` (`0` tệp `> 600 LOC`); độ phức tạp `CC <= 12`.
   - Tuyệt đối không dùng trạng thái toàn cục `sc.*`; mọi thao tác kho đi qua `VaultContext` bất biến (`core/context.py`).
3. **SQLite WAL Single Source of Truth (`ADR-002`, `ADR-010`):**
   - `store/schema_v2.py` là nguồn chân lý sạch cho kho mới (bỏ 9 bảng di sản đã nghỉ hưu, giữ đủ 5 B-tree index, FTS5 16 hệ chữ + `formula_tokens`, `chunk_vectors_v2`, `media_segments`, `document_tags` hợp nhất, `knowledge_links`, `kg_triples`, `kg_entity_synonyms`, `merkle_nodes`), kèm `auto_upgrade_legacy_db()` nâng cấp không mất dữ liệu `v1.x -> v2.0` cho tệp `kas.db` cũ.
   - Mọi thao tác ghi cập nhật gia tăng `O(1)` SQLite delta; `faceted_search()` chạy thuần SQL không cắt cụt 1.000 dòng.
4. **MCP `2026-07-28` Phòng Thủ 3 Lớp Zero-Bypass, 4 MCP Apps & Opt-In OAuth 2.1 (`ADR-003`, `ADR-010`):**
   - Chính sách mặc định là `read_only`; 4 MCP Apps Sidecars (`ui://kas/*`) bắt buộc chỉ-đọc và vượt qua kiểm định CSP (`default-src 'none'`, `connect-src 'none'`, `script-src 'self'`) + WCAG 2.2 AA.
   - Mọi thao tác tệp bắt buộc qua `VaultRootJail` (chặn symlink escape & path traversal).
   - Bọc dữ liệu tài liệu bằng `<untrusted_vault_data>` và tự động hạ cấp phiên về `read_only` khi phát hiện Indirect Prompt Injection (10 ngôn ngữ + BiDi Trojan).
   - Streamable HTTP `/mcp` mặc định chỉ lắng nghe `127.0.0.1`, xác thực Bearer hằng thời gian (`hmac.compare_digest`), chặn `Origin: null` (`403`), phản hồi RFC `204` rỗng; chế độ Team Gateway OAuth 2.1 + PKCE (`S256`) + RFC 9728/8707 chỉ chạy khi bật tường minh. Tuyệt đối không mở bề mặt RCE qua HTTP.
5. **Scientific NFC-Safe & Zero Hardcoded Secrets / Zero-Leak (`ADR-004`, `ADR-006`):**
   - Cấm áp `NFKC` toàn văn trên văn bản chứa công thức/SI/hóa học; luôn bảo vệ công thức qua `studio/core/formulas.py` (`mask_formulas` + `normalize_unicode_nfc`).
   - Không hardcode Folder ID, đường dẫn máy cá nhân, token, API key; không gửi dữ liệu kho ra ngoài khi người dùng chưa bật tường minh.
   - Mọi thao tác ghi/đồng bộ Kho Kinh nghiệm Tích lũy bắt buộc qua **Experience Store Zero-Leak Redaction Gate** (`foundation/redaction.py`) và cổng cách ly nhiễm độc **OWASP ASI06** (`merkle_nodes.is_poisoned_flag`), tách tệp `experience_index.sqlite` về cache cục bộ ngoài thư mục đám mây.
6. **Dual-Track Licensing & Zero-AGPL/GPL (`ADR-005`):**
   - Track 1 (`Proprietary`): `src/`, `python_mcp_hub/`, `plugins/`, `scripts/`, `website/`.
   - Track 2 (`Apache-2.0`): `digitizer_ssot/` (`v2.0.0`, Canonical IR `2.0.0`, 100% stdlib).
   - Cấm đưa thư viện AGPL/GPL (như `pymupdf`, `surya`, `texify`) vào `pyproject.toml`.

---

## 3. Chuẩn Mã Nguồn, Kiểm Thử & Git

- **Python (`src/`, `python_mcp_hub/`, `plugins/`, `tests/`, `scripts/`, `digitizer_ssot/`, `benchmarks/`):**
  - `ruff check src python_mcp_hub tests scripts plugins digitizer_ssot/subprograms_core digitizer_ssot/compiler benchmarks/kas_vn_docbench` -> **0 lỗi** (bật `E, F, W, I, B, UP, SIM, PERF, PIE, C901`, `max-complexity = 12`).
  - `mypy src python_mcp_hub plugins` -> **0 lỗi trên 100% tệp**.
  - `pytest -v -m "not e2e"` -> **100% pass** (cả Linux & Windows parity).
  - `python3 digitizer_ssot/compiler/kas_dist_compiler.py --verify` -> **PASS (`v2.0.0` / IR `2.0.0`)**.
  - `PYTHONPATH=src python3 benchmarks/kas_vn_docbench/run_benchmark.py` -> **100% pass (gồm OMML/LaTeX/SI/NFC)**.
  - `PYTHONPATH=src python3 benchmarks/rag_scale_bench.py --scales 1000,10000` -> **PASS**.
  - `PYTHONPATH=src python3 benchmarks/evo_memory_bench.py` -> **PASS (`Regret Reduction >= 35%`, `Poisoning Resilience = 100%`, `Merkle diff < 200 ms`)**.
  - `python3 python_mcp_hub/connect.py doctor` -> **PASS (`54` core MCP tools + `11` resources including 4 `ui://kas/*` MCP Apps + `kas://experience/context`)**.
  - `python3 scripts/verify_security_gate.py` -> **PASS (AST 7-Layer DAG + `<= 600 LOC` & `CC <= 12` ceilings + 0 mutable `sc.*` globals + Zero-Leak + Zero-AGPL/GPL + MCP 3-layer)**.
  - `python3 scripts/generate_sbom.py --verify-only` & `python3 scripts/export_website_catalog.py --check` -> **PASS**.
- **Website & MCP Apps JS (`website/`, `src/karius_academic_system/ai/mcp_apps/sidecar_bridge.js`):** Mọi tệp JS đạt `node --check` và mọi JSON hợp lệ.
- **Git:** Conventional Commits (`feat`, `fix`, `docs`, `refactor`, `test`, `ci`, `chore`). Cấm `git push --force`.

---

## 4. Quy Tắc Chi Tiết Theo Chuyên Đề

- [`.agents/rules/01-architecture-and-boundaries.md`](.agents/rules/01-architecture-and-boundaries.md)
- [`.agents/rules/02-database-and-migration.md`](.agents/rules/02-database-and-migration.md)
- [`.agents/rules/03-mcp-and-ai-platforms.md`](.agents/rules/03-mcp-and-ai-platforms.md)
- [`.agents/rules/04-security-privacy-and-dod.md`](.agents/rules/04-security-privacy-and-dod.md)
