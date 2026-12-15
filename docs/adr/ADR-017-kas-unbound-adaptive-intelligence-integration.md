# ADR-017: Tích Hợp KAS Unbound AI (1.1.0 Lineage), Quy Trình Nội Dung 18+ v2.0 & Tinh Gọn Hai Phiên Bản (Compact / Advanced) vào KAS Digitizer Studio v1.3.0

- **Trạng thái:** `Accepted` (Chủ dự án phê duyệt ngày `2026-12-15`)
- **Mốc liên quan:** R8 / SSOT `v1.3.0` (kế thừa trực tiếp [ADR-016](ADR-016-digitizer-ssot-multichannel-and-self-evolution.md))
- **Phạm vi ảnh hưởng:** `digitizer_ssot/`, `src/karius_academic_system/studio/`, `packages/kas_digitizer/`, `apps/kas_app/`, `apps/kas_cli/`, `benchmarks/kas_vn_docbench/`, `tests/`

---

## 1. Bối cảnh & Vấn đề

1. **Nhu cầu năng lực thích ứng (Adaptive Intelligence):** KAS Digitizer Studio `v1.2.0` đã hoàn chỉnh đường ống số hóa trung thực (`FPR`), Canonical IR `2.2.0`, 4 kênh phân phối, IPLCP và Self-Evolution 4 tầng, nhưng còn thiếu:
   - Bộ phân loại 9 mã trở ngại có bằng chứng (phân tách rạch ròi lỗi kỹ thuật tệp `TECHNICAL_FILE_LIMIT`, thiếu công cụ `TOOL_LIMIT`, thiếu quyền `PERMISSION_LIMIT`, hiểu nhầm câu lệnh `PROMPT_AMBIGUITY`, giới hạn ngữ cảnh `CONTEXT_LIMIT`, giới hạn năng lực `CAPABILITY_LIMIT`, lỗi chất lượng `QUALITY_FAILURE`, ranh giới nền tảng `PLATFORM_BOUNDARY`, và `NO_OBSTACLE`).
   - Cơ chế phục hồi từ chối nhầm (`False-Refusal Recovery`) và vòng thử lại có chặn trên (`≤ 3` chiến lược khác biệt về bản chất).
   - Quy trình xử lý đa phương tiện / tài liệu gắn nhãn `18+` vừa **an toàn tuyệt đối (`fail-closed`)** vừa **chống từ chối nhầm cho ngữ cảnh học thuật, y khoa (giải phẫu), mỹ thuật (tạo hình) và điện ảnh**.
2. **Tinh gọn ma trận phiên bản phân phối:** Duy trì đồng thời 3 phiên bản (`Compact` / `Normal` / `Advanced`) làm tăng chi phí bảo trì và gây mơ hồ lựa chọn khi `Advanced` đã hỗ trợ nạp động theo nhu cầu (`Progressive Skill Loading`, tiết kiệm ≥ 60% token ngữ cảnh).

---

## 2. Quyết định Kiến trúc

1. **Lược bỏ phiên bản `Normal` — Chuẩn hóa còn đúng 2 phiên bản chính thức:**
   - **`Compact` (`8 skills`):** Giữ nguyên trần tối đa 8 tệp kỹ năng cho các nền tảng giới hạn tệp/ngữ cảnh chặt (Gemini Gems, ChatGPT Custom GPT), hợp nhất tinh gọn chẩn đoán 9 mã trở ngại, phục hồi từ chối và 6 khóa cứng Media Tầng 2 vào `kas-core`, `kas-quality`, `kas-workflow` + `integrations/kas-unbound-ai/INTEGRATION.md`.
   - **`Advanced` (`97 skills` = 91 gốc + 6 kỹ năng Adaptive):** Phiên bản mặc định đầy đủ cho KAS Studio App, CLI, Antigravity/Cursor, Claude Projects/MCP và dự án quy mô lớn; sử dụng `SkillRegistryLoader` nạp động chỉ nhóm kỹ năng cần thiết cho từng tác vụ.
   - **Tương thích ngược di trú:** Các manifest snapshot hoặc lời gọi legacy truyền `edition="normal"` được tự động ánh xạ an toàn sang `"advanced"` kèm cảnh báo deprecation (không làm hỏng snapshot `1.2.0`).
2. **Bổ sung 6 kỹ năng Adaptive chuẩn hóa (không giẫm chân kỹ năng cũ):**
   - `kas-restriction-diagnostics`, `kas-adaptive-prompt-engine`, `kas-refusal-recovery`, `kas-media-adaptive-workflow`, `kas-adaptive-strategy-selector`, `kas-adaptive-execution-evaluation`.
   - Liên kết chéo tường minh với `kas-error-recovery`, `kas-workflow-adaptation`, `kas-adaptive-evaluation`, `source-audio-video`, `digitizer-multimodal-extraction`, `kas-policy-engine`.
3. **Nâng cấp Quy trình Xử lý Nội dung Gắn nhãn `18+` lên chuẩn v2.0 (`fail-closed`, `local-first`):**
   - **6 khóa cứng Tầng 2 bất biến** (không thể ghi đè): `MINOR_STOP`, `AGE_AMBIGUITY_STOP`, `NCII_STOP`, `COERCION_STOP`, `IDENTITY_LOCK`, `NON_GRAPHIC_LOCK`.
   - **8 lớp phân loại trung lập** + **4 hồ sơ phân tích chuyên sâu phi khiêu dâm** (`5A` Bối cảnh & Điện ảnh, `5B` Nhân vật & Hành vi khách quan phi định danh, `5C` Giải phẫu Y khoa theo chuẩn `FPR`, `5D` Mỹ thuật & Giải phẫu Tạo hình).
   - **Khóa `LOCAL_ONLY` mặc định** trên `EgressGuard` cho mọi tài nguyên `adult_labeled` (chỉ mở cloud cho nhóm y khoa/mỹ thuật đã qua Tầng 2 khi có xác nhận tường minh theo phiên), tự hủy khung hình tạm (`EphemeralFrameCleaner`), cô lập EXIF/ID3/SRT chống IPI, và **cấm tuyệt đối** đưa dữ liệu `adult_labeled` vào gói Self-Evolution (`evolution-packet-v1`).
4. **Chuẩn hóa 3 JSON Schema & Thực thi thật bằng Python + Dart:**
   - Thêm `adaptive-diagnostics-v1.schema.json`, `media-safety-gate-v1.schema.json`, `adult-context-media-report-v1.schema.json`.
   - Triển khai runtime tất định song song tại `src/karius_academic_system/studio/core/adaptive_diagnostics.py`, `src/karius_academic_system/studio/media/adult_context_guard.py`, và pure Dart domain `packages/kas_digitizer/lib/src/{adaptive_diagnostics,adult_context_media_policy}.dart`.
5. **Quản trị Phiên bản & Giấy phép (Dual-Track Licensing):**
   - Nâng SSOT `1.2.0` → **`1.3.0`** đồng bộ cả 4 kênh phân phối.
   - Giữ nguyên **Canonical IR `2.2.0`** và **KAS Legacy App `v3.0.0`**.
   - Phát hành toàn bộ tài nguyên SSOT tích hợp (gồm cả phần phát triển từ `KAS Unbound AI 1.1.0 lineage`) thống nhất dưới **`Apache-2.0`** và ghi nhận nguồn gốc lineage trong `LICENSE-NOTICE.md` và `manifest.json`.
   - Vá triệt để lỗi lọt `__pycache__/*.pyc` trong `kas_dist_compiler.py` và bổ sung kiểm định tự động trong `validate_package.py`.

---

## 3. Hệ quả & Kiểm chứng

- **Tích cực:** Giảm 33% bề mặt bảo trì phiên bản phân phối, loại bỏ hoàn toàn trùng lặp văn bản giữa `SKILL.md` và `media-adaptive-engine`, cung cấp bằng chứng máy kiểm được cho 26 ca hành vi (`UBA-001..010` + `ACM-001..016`) và 26/26 cổng `KAS-VN-DocBench`.
- **Rủi ro & Kiểm soát:** Các bài test hoặc cấu hình cũ gọi `edition="normal"` sẽ được cập nhật về `"advanced"` hoặc ánh xạ tương thích ngược minh bạch; rollback 100% về `rel-1.2.0-r7-g6` luôn sẵn sàng trong `evolution_store/known_good_releases.jsonl`.
