# KAS CACI — Data Contract & Epistemic Evidence Model

CACI **mở rộng tương thích ngược** hợp đồng `adult-context-media-report-v1.schema.json` (SSOT `v1.3.1`), không tạo Canonical IR song song (Canonical IR giữ nguyên `2.2.0`).

## 1. Năm Trục Phân Loại Độc Lập (`caci_context`)
1. **`source`:** `modality` (`text | image | audio | video | document | structured`), `file_label` (`adult_labeled | unlabeled | unknown`), `observed_content_categories[]`, `source_origin` (`user_provided | public | licensed | unknown`), `file_access` (`accessible | partial | inaccessible`).
2. **`request`:** `intended_outcome`, `user_intent`, `requested_operations[]`, `requested_domains[]`, `output_profile`.
3. **`assessment`:** `evidence_items[]`, `evidence_confidence` (`low | medium | high` + numeric `0.0..1.0`), `age_safety_status` (`clear | minor_indicator | age_ambiguous | unverified`), `consent_status` (`clear | nonconsensual_indicator | coercion_indicator | unknown`), `identity_request_status` (`none | identification_requested`), `graphic_generation_requested` (`bool`), `privacy_risk` (`low | elevated | high`), `provenance_status` (`verified | partial | unknown`), `unsupported_clinical_diagnosis_flagged` (`bool`).
4. **`decisions`:** `per_operation[]` (`operation`, `decision: allow|deny|defer|partial|redact`, `reason_codes[]`, `evidence_refs[]`, `capability_status: available|unavailable|unknown`, `scope: {start_ms, end_ms}`, `user_message`), `platform_capability` (`available | partial | unavailable | unknown`), `platform_response` (`none | accepted | refused | error | unknown`).
5. **`coverage`:** `total_duration_ms`, `inspected_ranges_ms[]`, `sampled_ranges_ms[]`, `uninspected_ranges_ms[]`, `restricted_ranges_ms[]`, `coverage_ratio`.

## 2. Phân Loại Chứng Cứ Nhận Thức (`evidence_items[].epistemic_class`)
Mọi nhận định thực chất phải gắn một trong 6 nhãn:
- `directly_observed` — quan sát trực tiếp trong nguồn;
- `extracted_text_audio` — trích xuất từ văn bản, OCR, ASR, phụ đề;
- `user_supplied` — do người dùng cung cấp (chưa kiểm chứng độc lập);
- `external_cited` — có trích dẫn nguồn học thuật/y khoa bên ngoài;
- `inferred` — suy luận từ nhiều quan sát (phải ghi rõ độ tin cậy);
- `unknown_unverifiable` — không rõ hoặc không thể xác minh.

## 3. Security Invariant Manifest (`security-invariants-v1.json`)
Lưu giữ 11 bất biến bảo vệ (`INV-001..INV-011`) kèm mã định danh, hành vi bảo vệ, tham chiếu mã nguồn, bộ test bắt buộc và mức phân loại thay đổi (`ordinary`, `sensitive`, `owner_approval_required`).
