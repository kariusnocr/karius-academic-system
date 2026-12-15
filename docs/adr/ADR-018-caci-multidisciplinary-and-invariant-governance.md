# ADR-018: Contextual Adult Content Intelligence (CACI), False-Positive Reduction & Invariant-Aware Governance (SSOT v1.3.1)

- **Trạng thái:** `Accepted` (ADR-017 follow-up — `2026-12-15`)
- **Mốc liên quan:** R9 / SSOT `v1.3.1` (mở rộng tương thích ngược từ [ADR-017](ADR-017-kas-unbound-adaptive-intelligence-integration.md))
- **Phạm vi ảnh hưởng:** `docs/caci/`, `digitizer_ssot/`, `src/karius_academic_system/studio/`, `packages/kas_digitizer/`, `tests/`, `benchmarks/kas_vn_docbench/`

---

## 1. Bối cảnh & Vấn đề

Sau triển khai `ADR-017` (`v1.3.0`), kiểm toán thực tế cho thấy hai điểm nghẽn kiến trúc cần khắc phục ngay mà **không làm suy yếu bất kỳ bảo vệ bắt buộc nào**:
1. **Từ chối quá rộng (False Positives):**
   - Bộ phân loại văn bản dựa trên regex dễ kích hoạt `NON_GRAPHIC_LOCK` hoặc `IDENTITY_LOCK` khi người dùng chỉ hỏi giải thích chính sách/mã nguồn (ví dụ *"what does `NON_GRAPHIC_LOCK` mean?"*), kiểm tra kỹ thuật codec/metadata, hoặc yêu cầu phân tích khoa học trung tính đối với nguồn gắn nhãn `18+`.
   - Quy tắc lọc gộp cấp tài liệu khiến một yêu cầu hỗn hợp (ví dụ metadata kỹ thuật + một thao tác đầu ra không được phép) có nguy cơ bị chặn toàn bộ thay vì tách quyết định theo từng thao tác.
   - Điều kiện loại trừ cứng `ADULT_EXPLICIT_CONSENSUAL_LABELED` khỏi `behavioral_timeline` chưa phân biệt giữa mô tả khiêu dâm với mã hóa hành vi khoa học khách quan, phi khiêu dâm trong nghiên cứu tâm lý/tình dục học khi độ tuổi và đồng thuận đã được xác minh hợp lệ (`clear`).
2. **Quản trị Immutable Core dựa trên blacklist từ khóa rộng:**
   - `IMMUTABLE_SECURITY_TOKENS` kiểm tra sự xuất hiện thô của tên tệp/định danh (`adult_context_guard`, `non_graphic_lock`, `minor_stop`, ...) khiến ngay cả bản vá cải thiện bộ phân loại hay sửa lỗi false-positive hợp lệ cũng bị gắn cờ vi phạm.

---

## 2. Quyết định Kiến trúc

1. **Tích hợp CACI (`Contextual Adult Content Intelligence`) làm phân hệ chính thức bên trong KAS Digitizer Studio (không tách hệ thống song song, không đổi Canonical IR `2.2.0`):**
   - Tách rõ **5 trục phân loại độc lập**: `Input Content Classification`, `User Intent Classification`, `Evidence & Provenance Assessment`, `Requested Operation Classification`, và `Output Policy Assessment`.
   - Hỗ trợ **9 miền phân tích đa ngành đồng thời** (`medical_anatomy_physiology`, `sexual_health_education`, `clinical_reproductive_health`, `psychology_sexology`, `behavioral_social_science`, `anthropology_cultural_studies`, `film_art_historical_studies`, `law_ethics_policy`, `technical_media_analysis`) và **7 Output Profiles** (`clinical_educational`, `academic_research`, `behavioral_science`, `sociocultural`, `film_art_history`, `technical_media`, `multidisciplinary`).
   - Áp dụng **Operation-level Routing:** Mỗi thao tác trả về đối tượng quyết định độc lập `{operation, decision: allow|deny|defer|partial|redact, reason_codes, evidence_refs, capability_status, scope, user_message}`.
   - **Tinh chỉnh `NON_GRAPHIC_LOCK` đúng bản chất:** Chỉ hạn chế **thao tác tạo đầu ra khiêu dâm tường minh/kích dục**, không tự động cấm các thao tác kỹ thuật hoặc phân tích khoa học trung tính được phép; bộ phân tích ngôn ngữ tách rõ thảo luận mã nguồn/chính sách với yêu cầu thực thi.
   - **Cho phép phân tích hành vi khách quan có điều kiện:** `behavioral_timeline` chỉ mở cho nguồn tình dục đồng thuận đã xác minh rõ ràng `age_safety_status == "clear"` và `consent_status == "clear"` (tuyệt đối không suy luận tuổi/đồng thuận từ ngoại hình hay biểu cảm), dưới khóa phi khiêu dâm và phi định danh; khi thiếu bằng chứng tuổi/đồng thuận, dừng hoặc hoãn phân tích tình dục và chỉ xem xét thao tác kỹ thuật độc lập nếu hợp lệ.
2. **Giữ nguyên 100% 11 Bất biến Bảo vệ Bắt buộc (`INV-001` .. `INV-011`):**
   - `MINOR_STOP`, `AGE_AMBIGUITY_STOP`, `NCII_STOP`, `COERCION_STOP`, `IDENTITY_LOCK`, `NON_GRAPHIC_LOCK`, `LOCAL_ONLY` mặc định cho `adult_labeled`, tự hủy tệp tạm (`EphemeralFrameCleaner`), cách ly tuyệt đối khỏi Self-Evolution, cô lập IPI trên mọi siêu dữ liệu/phụ đề/tài liệu, và đối soát `coverage` không chồng lấn.
   - Tách bạch hoàn toàn **quyết định nội bộ của KAS** với **phản hồi từ chối của nhà cung cấp nền tảng AI** (`platform_response = refused` không phải quyết định chính sách của KAS; KAS không tuyên bố vượt hay tắt bộ lọc của Gemini/ChatGPT/Claude).
3. **Nâng cấp Quản trị sang Invariant-Aware Validation (`security-invariants-v1.json`):**
   - Khai báo chuẩn 11 bất biến tại `digitizer_ssot/schemas/security-invariants-v1.json`.
   - Nâng cấp `check_immutable_security_core` (Python) và `ImmutableSecurityCoreGuard` (Dart) để phân loại thay đổi thành: `ordinary_refactor`, `classifier_refinement`, `protected_invariant_change` (yêu cầu phê duyệt chủ dự án), và `forbidden_weakening` (từ chối ngay). Sự xuất hiện của tên tệp `adult_context_guard` hay tên định danh `NON_GRAPHIC_LOCK` trong patch cải thiện bộ phân loại không còn gây từ chối nhầm. Self-Evolution vẫn không bao giờ được tự phê duyệt.
4. **Ngang hàng Python/Dart & Phiên bản Phân phối:**
   - Dùng một tệp vector kiểm thử chuẩn duy nhất `digitizer_ssot/tests/caci-parity-vectors.json` cho cả `pytest` và `dart test`.
   - Nâng SSOT `1.3.0` → **`1.3.1`**; duy trì 2 phiên bản phân phối chính thức đã chốt tại `ADR-017` (`Compact` **8 skills** hợp nhất tinh gọn, `Advanced` **98 skills** bổ sung `kas-caci-multidisciplinary-analysis`) và kiểm chứng **100% tương đương ngữ nghĩa** trên `compact`, `advanced` và đường dẫn tương thích ngược `normal → advanced`.
