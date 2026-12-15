# KAS CACI — Kiến Trúc Tích Hợp Contextual Adult Content Intelligence

> **Tham chiếu:** [ADR-018](../adr/ADR-018-caci-multidisciplinary-and-invariant-governance.md) · **SSOT:** `digitizer_ssot/` (`v1.3.1`) · **Canonical IR:** `2.2.0` (bất biến).

## 1. Đối Chiếu Kiến Trúc Hiện Tại (`1.3.0`) vs. Kiến Trúc CACI Mục Tiêu (`1.3.1`)

| Thành phần | Hiện tại (`ADR-017 / v1.3.0`) | CACI Mục tiêu (`ADR-018 / v1.3.1`) | Hành động |
| :--- | :--- | :--- | :---: |
| **Intake & Modality** | `digitizer-intake`, `source-audio-video`, `source-images-scans`, `source-pdf-ebooks`, `source-office-files` | Bọc chung vào **Common Modality Envelope** (`text \| image \| audio \| video \| document \| structured`), gọi lại 100% pipeline Digitizer hiện có | **REUSE** |
| **Canonical IR & Provenance** | `digitizer-ir-v2.2.schema.json`, `ir_v22.py`, `canonical_ir_v22.dart` | Giữ nguyên `2.2.0`; CACI gắn tham chiếu nguồn & chứng cứ nhận thức (`epistemic_claims`) mà không tạo IR song song | **REUSE** |
| **Phân loại 5 trục độc lập** | Một `safety_gate.status` + `observed_category` | Tách rõ: `source`, `request` (User Intent + Operations + Domains), `assessment` (Evidence/Provenance/Age/Consent/Identity/Graphic), `decisions.per_operation[]`, `coverage` | **EXTEND** |
| **Phân tích câu lệnh** | Regex trực tiếp trên `request_text` | Context-aware parser: tách thảo luận mã nguồn/chính sách (`"what does NON_GRAPHIC_LOCK mean?"`), kiểm tra kỹ thuật vs yêu cầu tạo đầu ra khiêu dâm | **REFACTOR** |
| **Miền đa ngành & Output Profile** | 4 hồ sơ (`5A/5B/5C/5D`) | 9 miền đa ngành đồng thời + 7 Output Profiles (`clinical_educational`, `academic_research`, `behavioral_science`, `sociocultural`, `film_art_history`, `technical_media`, `multidisciplinary`) | **EXTEND** |
| **Quản trị Immutable Core** | Blacklist chuỗi rộng chặn cả bản vá sửa lỗi FP | `security-invariants-v1.json` (`INV-001..INV-011`) + phân loại `ordinary_refactor` / `classifier_refinement` / `protected_invariant_change` / `forbidden_weakening` | **REFACTOR** |
| **Ngang hàng Python / Dart** | Test tách rời | Bộ vector chuẩn duy nhất `digitizer_ssot/tests/caci-parity-vectors.json` chạy đồng thời trên `pytest` và `dart test` | **CREATE** |
| **Phân phối Edition** | 2 bản chính thức `Compact` (8) & `Advanced` (97) + ánh xạ `normal → advanced` | Giữ 2 bản chính thức `Compact` (8) & `Advanced` (98, thêm `kas-caci-multidisciplinary-analysis`) + kiểm chứng tương đương ngữ nghĩa cho `compact`, `advanced` và ánh xạ `normal → advanced` | **SYNC** |

## 2. Vị Trí Trong Đường Ống KAS Digitizer Studio

1. **KAS Intent Analysis + Unbound AI (`kas-intent-analysis`, `kas-restriction-diagnostics`, `kas-refusal-recovery`):** Làm rõ ý định, tách lỗi kỹ thuật/công cụ/quyền/phản hồi nền tảng.
2. **Digitizer Intake & Canonical IR `2.2.0`:** Đọc văn bản, ảnh, âm thanh, video, PDF/Office, siêu dữ liệu; bảo toàn nguyên văn (`FPR`) & truy xuất nguồn gốc.
3. **CACI (`kas-caci-multidisciplinary-analysis` + `kas-media-adaptive-workflow`):** Đánh giá chứng cứ, phân loại 5 trục, định tuyến đa ngành, quyết định theo từng thao tác (`allow | deny | defer | partial | redact`).
4. **Unified Orchestrator (`skill_runtime.py` / `SkillRuntimeRouter`):** Nạp động nhóm kỹ năng nhỏ nhất đủ dùng, quản trị checkpoint và ngân sách.
5. **QA, Coverage & Governance:** Kiểm toán `coverage` không chồng lấn, khử dữ liệu nhạy cảm (`SnapshotRedactor`), khóa `LOCAL_ONLY` mặc định, loại trừ khỏi Self-Evolution, và không tuyên bố vượt bộ lọc nhà cung cấp nền tảng AI.
