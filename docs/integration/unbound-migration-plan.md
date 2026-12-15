# Kế Hoạch Di Trú & Kiểm Định Chất Lượng (`1.2.0` → `1.3.0`)

## 1. Phạm Vi Di Trú & Bảo Toàn Tương Thích
- **SSOT Version:** `1.2.0` → **`1.3.0`** (đồng bộ 4 kênh: App Contract, 2 Skill Editions, 4 Text Prompts, 4 File Prompts).
- **Editions:** `compact` (8 skills) & `advanced` (97 skills); lược bỏ `digitizer_ssot/editions/normal/`.
- **Backward Compatibility:**
  - `SkillRegistryLoader.load_edition_index("normal")` & Dart `SkillRuntimePlanner.selectForTask(edition: 'normal')` tự động ánh xạ sang `"advanced"` và ghi cảnh báo deprecation (không làm gãy project snapshot `1.2.0`).
  - `digitizer_ssot/schemas/project-snapshot-manifest-v1.schema.json` giữ `"normal"` trong enum lịch sử để đọc/kiểm định an toàn mọi snapshot cũ.
  - **Canonical IR `2.2.0`** và **KAS Legacy App `v3.0.0`** không có breaking change.

## 2. Lộ Trình Thực Thi (Nhánh `feat/kas-digitizer-unbound-1.3.0`)
1. **GĐ 1:** Khóa `ADR-017` và 4 tài liệu tích hợp dưới `docs/integration/`.
2. **GĐ 2:** Lược bỏ `digitizer_ssot/editions/normal/`, thêm 3 JSON Schema, 6 kỹ năng mới, `INTEGRATION.md`, `references/adaptive-execution-and-media-boundaries.md`, 2 mẫu prompt, `unbound-behavioral-cases.jsonl` (26 ca), nâng `validate_package.py` và `kas_dist_compiler.py`.
3. **GĐ 3:** Triển khai `adaptive_diagnostics.py`, `adult_context_guard.py`, tích hợp `skill_runtime.py`, `video_analyzer.py`, `self_evolution_engine.py`; mirror thuần Dart trong `packages/kas_digitizer/` và cập nhật Flutter UI / CLI sang 2 phiên bản `compact` / `advanced`.
4. **GĐ 4:** Cập nhật 4 platform adapters + `openapi-kas-digitizer-action.yaml` lên `1.3.0` (2 phiên bản), biên dịch & xác thực 4 kênh bằng `kas_dist_compiler.py --verify`.
5. **GĐ 5:** Chạy đủ bộ kiểm định (`pytest`, `ruff`, `mypy`, `dart analyze/test`, `flutter analyze/test`, `cargo test`, `KAS-VN-DocBench 26/26`, `verify_g6_security_gate.py`, `sync_version.py --check`), ghi nhận `rel-1.3.0-unbound` trong `evolution_store/known_good_releases.jsonl`, mở PR chờ duyệt merge.

## 3. Kế Hoạch Rollback
- Nếu phát hiện bất kỳ hồi quy nào sau khi tích hợp, có thể hoàn nguyên ngay lập tức về bản đã kiểm định `rel-1.2.0-r7-g6` (nhánh `main @ 2015c5d`) thông qua `SelfEvolutionEngine.rollback_to_known_good("rel-1.2.0-r7-g6")` hoặc `git revert` trên PR.
