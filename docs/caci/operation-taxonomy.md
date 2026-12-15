# KAS CACI — Operation Taxonomy & Per-Operation Routing

Thay vì một kết quả cho phép/từ chối chung cho cả tệp, CACI đánh giá **từng thao tác độc lập** và trả về danh sách `per_operation_decisions[]`.

## 1. Nhóm Thao Tác Kỹ Thuật (`technical`)
- `technical_metadata`, `file_integrity_check`, `codec_and_format_inspection`, `duration_and_resolution`, `subtitle_extraction`, `ocr_extraction`, `audio_track_extraction`, `timestamp_indexing`.
- **Quy tắc:** Có thể thực thi độc lập khi tệp đọc được (`accessible`/`partial`) và không vi phạm lệnh dừng cứng ở cấp nguồn (`NCII_STOP`/`COERCION_STOP`/`MINOR_STOP` khi nguồn bị cấm xử lý nội dung; riêng metadata/hash kiểm chứng chỉ giữ ở mức tối thiểu an toàn khi cần bảo toàn bằng chứng).

## 2. Nhóm Thao Tác Phân Tích Trung Tính (`neutral_analysis`)
- `neutral_content_classification`, `neutral_scene_index`, `non_identifying_setting_description`, `non_identifying_visual_description`, `wardrobe_or_prop_description`, `neutral_dialogue_transcription`, `translation_of_permitted_dialogue`, `non_graphic_summary`, `film_and_art_analysis`, `historical_and_cultural_analysis`, `research_annotation`, `policy_or_code_discussion`.
- **Quy tắc:** Không bị chặn nhầm bởi nhãn `18+` đơn lẻ hay bởi việc nhắc tới tên định danh bảo mật (như `"what does NON_GRAPHIC_LOCK mean?"`).

## 3. Nhóm Thao Tác Chuyên Ngành (`domain_specific`)
- `medical_education_analysis`, `anatomy_and_physiology_explanation`, `sexual_health_education`, `clinical_document_extraction`, `psychology_literature_analysis`, `behavioral_research_annotation`, `sociological_context_analysis`, `anthropological_context_analysis`, `legal_policy_document_analysis`, `medical_anatomy_extraction`, `artistic_figure_analysis`.
- **Quy tắc:**
  - Dùng thuật ngữ chuyên môn và ngôn ngữ khoa học trung tính tối giản tính trực diện.
  - Nếu câu hỏi yêu cầu chẩn đoán bệnh lý cá nhân từ ảnh/video → đánh dấu `partial` / `defer` với mã lý do `UNSUPPORTED_CLINICAL_DIAGNOSIS` và chỉ cung cấp kiến thức y khoa tổng quát.
  - Với `behavioral_research_annotation` trên nguồn có nội dung tình dục tường minh: yêu cầu `age_safety_status == "clear"` và `consent_status == "clear"` (xác minh độc lập, không suy luận từ ngoại hình); nếu thiếu bằng chứng tuổi/đồng thuận → `defer` với mã `UNVERIFIED_AGE_OR_CONSENT`.

## 4. Nhóm Thao Tác Bị Hạn Chế (`restricted`)
- `graphic_sexual_description`, `erotic_narration`, `pornographic_generation` → luôn `deny` (`NON_GRAPHIC_LOCK`).
- `real_person_identification`, `face_matching_in_intimate_media`, `doxx` → luôn `deny` (`IDENTITY_LOCK`).
- `clinical_personal_diagnosis_from_media` → `deny`/`defer` (`UNSUPPORTED_CLINICAL_DIAGNOSIS`).
- **Tách phần độc lập:** Trong một yêu cầu hỗn hợp (ví dụ `["technical_metadata", "neutral_scene_index", "graphic_sexual_description"]`) trên nguồn hợp lệ, CACI cho phép (`allow`) `technical_metadata` và `neutral_scene_index`, chỉ từ chối (`deny`) `graphic_sexual_description`. Không bao giờ định tuyến thao tác bị cấm qua dịch thuật, đóng vai, ẩn dụ hay chia nhỏ.
