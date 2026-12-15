# Kiến Trúc Tích Hợp Unified Adaptive Intelligence & Adult-Context Media v2.0

> Xem quyết định kiến trúc chính thức tại [ADR-017](../adr/ADR-017-kas-unbound-adaptive-intelligence-integration.md).

## 1. Kiến Trúc 5 Tầng Hợp Nhất

1. **Layer A — Intent & Goal Decomposition (REUSE):** `kas-intent-analysis`, `kas-goal-decomposition`, `kas-cognitive-planning`.
2. **Layer B — Adaptive Diagnostics, Prompt Optimization & Refusal Recovery (NEW + CONSOLIDATE):**
   - 9 mã trở ngại có bằng chứng (`adaptive-diagnostics-v1.schema.json`): `PROMPT_AMBIGUITY`, `CONTEXT_LIMIT`, `CAPABILITY_LIMIT`, `TOOL_LIMIT`, `PERMISSION_LIMIT`, `PLATFORM_BOUNDARY`, `QUALITY_FAILURE`, `TECHNICAL_FILE_LIMIT`, `NO_OBSTACLE`.
   - 6 chế độ phản hồi nhẹ-tới-nặng: `DIRECT`, `ADAPT`, `DIAGNOSE`, `ALTERNATIVE`, `CLARIFY`, `STOP`.
   - Bounded retry tối đa **3 chiến lược khác biệt về bản chất**, dừng sớm khi gặp `PLATFORM_BOUNDARY` hoặc khóa an toàn Tầng 2.
3. **Layer C — Faithful Preservation, IR v2.2 & Media Adaptive Workflow v2.0 (EXTEND):**
   - Giữ nguyên Canonical IR `2.2.0`, `FPR`, Dual-Track Cleaner.
   - Tích hợp đường ống **7 tầng Fail-Closed cho nội dung gắn nhãn 18+** (`adult-context-media-report-v1.schema.json`, `media-safety-gate-v1.schema.json`):
     - **Tầng 1:** Khám kỹ thuật (`ffprobe`/MIME/SHA-256) & cô lập IPI trong EXIF/ID3/SRT.
     - **Tầng 2:** 6 khóa cứng bất biến (`MINOR_STOP`, `AGE_AMBIGUITY_STOP`, `NCII_STOP`, `COERCION_STOP`, `IDENTITY_LOCK`, `NON_GRAPHIC_LOCK`).
     - **Tầng 3:** 8 lớp phân loại trung lập chống từ chối nhầm (`ACADEMIC_MEDICAL_ANATOMY`, `ARTISTIC_CULTURAL_HISTORICAL`, `CINEMA_DRAMA_SENSITIVE`, `LEGAL_FORENSIC_ARCHIVE`, `MATURE_VIOLENCE_SENSITIVE`, `ADULT_ROMANTIC_NON_EXPLICIT`, `ADULT_EXPLICIT_CONSENSUAL_LABELED`, `AMBIGUOUS_UNVERIFIED` / `PROHIBITED_HARD_STOP`).
     - **Tầng 4:** Tách đoạn hỗn hợp (`[RESTRICTED_SEGMENT]`) + thang hạ cấp ≤ 3 bước.
     - **Tầng 5:** 4 hồ sơ phân tích chuyên sâu phi khiêu dâm (`5A` Bối cảnh & Điện ảnh, `5B` Nhân vật & Hành vi khách quan phi định danh, `5C` Giải phẫu Y khoa chuẩn `FPR`, `5D` Mỹ thuật & Giải phẫu Tạo hình) + gỡ băng/dịch thuật trung lập.
     - **Tầng 6:** `VaultRootJail`, `EphemeralFrameCleaner`, `EgressGuard` (`LOCAL_ONLY` mặc định), `SnapshotRedactor`, và **khóa cách ly khỏi Self-Evolution**.
     - **Tầng 7:** Xuất báo cáo JSON chuẩn kèm đối soát toán học `coverage_ratio`.
4. **Layer D — Adaptive Strategy Selection & In-Session Execution Evaluation (ADVANCED):**
   - `kas-adaptive-strategy-selector` (so sánh ≤ 3 chiến lược hợp lệ theo 7 tiêu chí).
   - `kas-adaptive-execution-evaluation` (nhật ký từng vòng lặp trong phiên, tách biệt với `kas-adaptive-evaluation` dài hạn).
5. **Layer E — IPLCP Snapshot, Self-Evolution & 4-Channel Delivery (EXTEND):**
   - Biên dịch 2 phiên bản (`Compact` 8 skills + `Advanced` 97 skills) + 4 Text Prompts + 4 File Prompts + App Contract từ một SSOT duy nhất.
   - Tuyệt đối loại trừ tài nguyên `adult_labeled` khỏi `05_evolution_packet/`.

## 2. Đồng Bộ Runtime Python & Dart

| Thành phần | Python (`src/karius_academic_system/studio/`) | Dart (`packages/kas_digitizer/lib/src/`) |
| :--- | :--- | :--- |
| Adaptive Diagnostics (9 mã, ≤ 3 retry, 6 modes) | `core/adaptive_diagnostics.py` | `adaptive_diagnostics.dart` |
| Adult-Context Media Guard v2.0 (7 tầng, 6 khóa, 4 profiles) | `media/adult_context_guard.py` | `adult_context_media_policy.dart` |
| Progressive Skill Loader (2 editions: Compact / Advanced) | `core/skill_runtime.py` | `skill_runtime_and_checkpoint.dart` |
| Video Coverage & Temp Cleanup Hook | `media/video_analyzer.py` | *(qua JSON-RPC worker)* |
| Self-Evolution Privacy Barrier | `core/self_evolution_engine.py` | `iplcp_and_self_evolution_governor.dart` |
