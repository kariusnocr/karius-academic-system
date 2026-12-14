# ADR-016: KAS – Digitizer Studio SSOT Đa Kênh (4 Phương Thức), Canonical IR v2.2, Lưu Mã Nguồn Dự Án & Cơ Chế Tự Hoàn Thiện 4 Tầng

- Status: Accepted (2026-12-14 — Approved by Project Owner, R0 Foundation Implemented)
- Date: 2026-12-14
- Owners: KAS project
- Related ADRs: [ADR-001, ADR-003, ADR-004, ADR-005, ADR-008, ADR-009, ADR-011, ADR-013, ADR-014, ADR-015]

## Context

Kiểm toán Mốc R0 (2026-12-14) xác minh ba trụ cột tài sản của **KAS – Digitizer Studio** đang tồn tại song song nhưng chưa được hợp nhất:
1. **Đặc tả & Bộ Kỹ năng AI `v1.1.0` (`Compact` / `Normal` / `Advanced`):** Định nghĩa quy chuẩn 3 giai đoạn (Số hóa đa phương thức → Làm sạch & Phôi trung gian → Chuẩn hóa đa định dạng), yêu cầu bảo toàn 100% nguyên văn (*Faithful Preservation*), kiến trúc 8 tầng, **Canonical IR v2.2.0** (`digitizer-ir-v2.2.schema.json`), `kas-skill-evolution`, `kas-skill-lifecycle-governance`, và `platform-compatibility.md`. Tuy nhiên bộ gói mới ở dạng đặc tả tĩnh, `platform-adapters/` còn trống, giấy phép để `UNSPECIFIED`, và chưa có trình biên dịch đa kênh sang Prompt văn bản / Prompt tệp tin.
2. **Lõi Python Legacy (`src/karius_academic_system/digitizer/` + `studio/` — 16.079 LOC):** Đã có pipeline OCR 2 cột, HTR tẩy dòng kẻ, ASR đa động cơ, Rolling Book và 7 builders, nhưng còn các lỗi đã ghi nhận (`R-06`, `R-07`, `R-10`, `R-21`), dùng dataclass `CanonicalDocument` lệch schema với IR v2.2.0, và chưa có cơ chế tự động lưu giữ mã nguồn dự án hay vòng tự hoàn thiện có kiểm soát.
3. **Khung KAS NEXT 4.0.0 (`packages/kas_digitizer`, `scripts/kas_digitizer_worker.py`, `packages/kas_mcp`, `packages/kas_plugins`):** Mới dừng ở `DigitizerDocumentIr` v2.0 tối giản (4 loại block) và worker Python dạng stub, chưa có giao diện Flutter Digitizer Studio và chưa có bộ benchmark định lượng tiếng Việt (`KAS-VN-DocBench`).

Chủ dự án yêu cầu (2026-12-14):
- KAS phải vận hành đồng nhất qua **4 phương thức**: (1) Phần mềm KAS; (2) Plugin & Skill tích hợp các nền tảng AI (Gemini, ChatGPT, Claude, Antigravity, Cursor...); (3) Prompt dạng văn bản; và (4) Prompt dạng tệp tin.
- KAS – Digitizer Studio phải có **cơ chế tự hoàn thiện và phát triển có kiểm soát trong quá trình vận hành**.
- Mọi dự án số hóa – chuẩn hóa phải có **cơ chế tự động lưu giữ mã nguồn hiện hành** (chương trình con, prompt/skill đang dùng, bản vá diff, manifest, checkpoint) để tái lập 100% và thu hoạch cải tiến ngược về lõi.

## Decision

### 1. Monorepo Single Source of Truth (`digitizer_ssot/`) & Giấy Phép Hai Làn (Dual-Track Licensing)
- Đặt kho nguồn chân lý duy nhất `digitizer_ssot/` trực tiếp trong repository `karius-academic-system` để CI kiểm định, chạy test bảo mật/hợp đồng và biên dịch đồng bộ cả 4 phương thức phân phối, loại bỏ hoàn toàn nguy cơ lệch phiên bản.
- **Giấy phép Hai Làn (giải quyết dứt điểm trạng thái `UNSPECIFIED`):**
  - Lõi phần mềm KAS (`apps/`, `packages/`, `src/`, `rust/`) giữ nguyên giấy phép **Proprietary** theo `pyproject.toml`.
  - Bộ đặc tả kỹ năng, schema JSON, platform adapters, thư viện bootstrap di động và gói Prompt dưới `digitizer_ssot/` phát hành theo giấy phép **Apache-2.0**, cho phép tích hợp hợp pháp, chia sẻ và chạy trên các nền tảng AI bên ngoài (Gemini, ChatGPT, Claude, Cursor, Antigravity) trong khi bảo vệ quyền sở hữu trí tuệ của ứng dụng KAS.

### 2. Kiến Trúc Biên Dịch Đa Kênh 4 Phương Thức (`kas_dist_compiler`)
Mọi nâng cấp chỉ được sửa trong `digitizer_ssot/` rồi biên dịch tự động sang 4 kênh đồng bộ phiên bản SemVer:
1. **Kênh 1 — Phần mềm KAS (Native App, Dart CLI, MCP `2026-07-28`, Capability Plugins):** Tích hợp trực tiếp `packages/kas_digitizer` (Dart) + Python Compatibility Worker (`ADR-013` Pha 1) / Native ONNX (`ADR-013` Pha 2) + Drift SQLite single-writer (`ADR-005`).
2. **Kênh 2 — Plugin & Skill Nền tảng AI:** Xuất 3 gói `Compact` (≤8 skills), `Normal`, `Advanced` kèm bộ `platform-adapters/` thực chiến (ưu tiên **P0: Gemini Gems/AI Studio & Antigravity/Claude MCP/Skills** → **P1: ChatGPT Custom GPTs/Projects/OpenAPI Action & Cursor** → **P2: Ollama/Local WebUI**).
3. **Kênh 3 — Prompt dạng Văn bản (`dist/prompts/text/`):** Tự động biên dịch 4 biến thể tự đủ kiểm soát chặt độ dài ký tự (`KAS-Lite` ≤2.000 ký tự, `KAS-Faithful-Standard` ≤6.000 ký tự, `KAS-Multimodal-Media`, `KAS-Orchestrator-MultiAgent`).
4. **Kênh 4 — Prompt dạng Tệp tin (`dist/prompts/files/`):** Tự động sinh `KAS_Master_Prompt_vX.Y.{md,docx,json}` và `KAS_Agent_Starter_Bundle_vX.Y.zip` (nhúng sẵn `digitizer-ir-v2.2.schema.json` + `kas_project_bootstrap.py`) để người dùng tải lên trực tiếp cùng tài liệu nguồn.

### 3. Hợp Nhất Canonical IR v2.2.0 (Single Source of Truth)
- Chuẩn hóa `digitizer_ssot/schemas/digitizer-ir-v2.2.schema.json` làm chuẩn trao đổi dữ liệu duy nhất giữa Dart (`packages/kas_digitizer`), Python (`src/karius_academic_system/studio/core/ir_v22.py`) và mọi AI Agent Skill.
- Hỗ trợ song song hai làn dữ liệu (`raw_observed_text` vs `canonical_text`), tọa độ `bbox`, `language_profile` đa chữ viết (`Latn`/`Hani`/`Hans`/`Hant` + hướng viết ngang/dọc), `source_assets` kèm SHA-256, `transformations`, `review_events` và tương thích ngược có kiểm soát với `DigitizerDocumentIr` v2.0 qua bộ chuyển đổi tường minh.

### 4. Chuẩn Lưu Giữ Mã Nguồn Hiện Hành Trong Mọi Dự Án (IPLCP — `KAS-Project-Archive v1.0`)
- Mọi dự án số hóa – chuẩn hóa trên cả 4 phương thức bắt buộc khởi tạo và duy trì cấu trúc chuẩn gồm `00_source/`, `01_units/`, `02_outputs/`, `03_qa_reports/`, **`04_source_code_snapshot/`** (chứa `snapshot_manifest.json`, `active_instructions/`, `subprograms/`, `patches/`, `lexicon_delta.json`, `workflow_checkpoint.json`, `REPRODUCE.md`) và **`05_evolution_packet/`** (`telemetry_summary.json`, `lessons_learned.md`, `proposal_draft.json`).
- Bắt buộc đi qua `SnapshotRedactor` trước khi ghi đĩa để loại bỏ 100% API keys, tokens, đường dẫn máy cá nhân và PII (`AGENTS.md` Mục 5 & `Rule 04`).
- Trong phần mềm KAS dùng cơ chế chống trùng lặp (SHA-256 manifest + diff cục bộ) và hỗ trợ xuất gói chạy độc lập (*Portable Archive*) để tái lập 100% qua `kas replay`.

### 5. Cơ Chế Tự Hoàn Thiện & Phát Triển Có Kiểm Soát 4 Tầng (Governed Self-Evolution)
Áp dụng mô hình quản trị 4 tầng kế thừa `kas-skill-evolution` và `sandbox-and-release-gates.md`:
- **Tầng 1 (Auto-Safe Local + Undo 1 chạm):** Tự động cập nhật `Personal Lexicon` từ `review_events` đã được người dùng xác nhận và hiệu chỉnh hệ số dự toán token.
- **Tầng 2 (Prompt/Skill Patch):** Đề xuất `skill-change-proposal-v1` → bắt buộc vượt Sandbox Static/Security/A-B Benchmark (`KAS-VN-DocBench`) → Chủ dự án duyệt 1 chạm.
- **Tầng 3 (Sub-program Code Promotion):** Trích diff từ `04_source_code_snapshot/subprograms/` → tự sinh unit test → vượt `dart analyze`/`ruff`/`mypy` + benchmark → Chủ dự án duyệt merge PR.
- **Tầng 4 (Schema/Architecture/Permission):** Bắt buộc ADR mới + đầy đủ Quality Gates `G1`–`G6`.
- **Ba bất biến an toàn:** (1) Tác nhân đề xuất không bao giờ tự phê duyệt (*Separation of Duties*); (2) Khóa bất biến lõi bảo mật (`EgressGuard`, `VaultRootJail`, `SnapshotRedactor`, bộ lọc IPI); (3) *Anti-Regression Lock* — tự động từ chối mọi đề xuất làm giảm FPR, tăng CER/WER hoặc trượt test IPI và lưu vào `rejected_proposals.jsonl`.

### 6. Thứ Tự Ưu Tiên Sản Phẩm GĐ 3 & Bộ Kiểm Chuẩn `KAS-VN-DocBench`
- **Thứ tự ưu tiên GĐ 3 (sau chuẩn hóa nguyên văn `.docx`/`.pdf`/`.pptx`):** **P0** Second Brain + FSRS-4.5 Flashcards (`ADR-008`) & Đề cương có `block_id` → **P1** Đề thi/Bài tập (Bloom + trích dẫn trang gốc) & Mind Map (Mermaid/SVG/`.mm`) → **P2** Kịch bản & Video bài giảng (TTS + FFmpeg).
- Xây dựng bộ kiểm chuẩn **`benchmarks/kas_vn_docbench/`** gồm micro-fixtures tổng hợp công khai (chạy offline trên CI) kết hợp runner đo thực nghiệm trên kho mẫu thực tế bên ngoài (`--corpus-dir`, **tuyệt đối không hardcode Folder/File ID hay đường dẫn cá nhân trong Git**).

## Alternatives

- **Tách `digitizer_ssot/` thành repository độc lập:** Gây trôi phiên bản giữa Dart IR, Python Worker và Skill/Prompt packs; phức tạp hóa vòng tự tiến hóa A/B trên cùng bộ benchmark.
- **Cho phép AI tự động sửa trực tiếp Prompt/Code lõi không cần Sandbox A/B và duyệt người dùng:** Rủi ro cực cao về trôi chuẩn (*prompt drift*), thoái hóa chất lượng tiếng Việt, và tấn công *self-modification poisoning* từ tài liệu độc hại (IPI).
- **Giữ giấy phép `UNSPECIFIED` hoặc đóng kín toàn bộ Skill/Prompt:** Gây cản trở pháp lý khi nạp Skill vào các nền tảng AI thương mại/cộng đồng và không đáp ứng cổng phát hành.

## Consequences

- **Tích cực:** Một bản sửa lỗi hoặc cải tiến đã qua kiểm định sẽ đồng thời nâng cấp cả Phần mềm KAS, Skill/Plugin trên Gemini/ChatGPT/Claude/Antigravity/Cursor, Prompt văn bản và Prompt tệp tin; mọi dự án số hóa đều tái lập được 100% và đóng góp tri thức kỹ thuật vào vòng tiến hóa.
- **Chi phí / Trade-offs:** Cần duy trì kỷ luật không chỉnh sửa tay các artifact trong `dist/` mà luôn đi qua `digitizer_ssot/` + `kas_dist_compiler.py`.

## Validation Plan

- **R0:**
  - `validate_package.py` pass trên cả 3 editions (`Compact`, `Normal`, `Advanced`).
  - `kas_dist_compiler.py --verify` xuất thành công và kiểm chứng checksum cho cả 4 phương thức.
  - Roundtrip tests **Canonical IR v2.2** Dart (`packages/kas_digitizer`) ↔ Python (`studio/core/ir_v22.py`) đạt 100%.
  - Chạy thực nghiệm `benchmarks/kas_vn_docbench/` trên micro-fixtures công khai + tập mẫu thực tế và xuất báo cáo `docs/migration/R0_DIGITIZER_BASELINE_REPORT.md`.
  - Toàn bộ linter/analyzer/tests xanh (`dart format`, `dart analyze`, `dart test`, `ruff`, `mypy`, `pytest`, `sync_version.py --check`).

## Rollback / Revisit Conditions

- Mọi phát hành đa kênh từ `kas_dist_compiler` giữ lại bản `known-good` liền trước cùng SHA-256 trong `evolution_store/`. Nếu một bản nâng cấp Skill/Prompt gây lỗi trên nền tảng AI đích, khôi phục tức thì bản liền trước mà không làm ảnh hưởng dữ liệu kho SQLite của người dùng.
