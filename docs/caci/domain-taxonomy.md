# KAS CACI — Multidisciplinary Domain Taxonomy

CACI hỗ trợ **gắn đồng thời nhiều miền phân tích** (multi-label) cho một nguồn đầu vào và không bao giờ gộp mờ các diễn giải chuyên ngành xung đột.

| Mã miền (`CaciDomain`) | Tên chuyên ngành | Trọng tâm phân tích được phép | Giới hạn nhận thức bắt buộc |
| :--- | :--- | :--- | :--- |
| `medical_anatomy_physiology` | Y khoa, Giải phẫu & Sinh lý học | Cấu trúc giải phẫu (*Terminologia Anatomica*), sinh lý học, mô học, chú thích sơ đồ y học, bảo toàn `FPR` | Phân biệt giải thích giáo dục với chẩn đoán cá nhân; **cấm chẩn đoán y khoa từ ảnh/video** (`unsupported_clinical_diagnosis_flagged`). |
| `sexual_health_education` | Sức khỏe Tình dục & Giáo dục Giới tính | Giáo dục sức khỏe tình dục dựa trên bằng chứng, phòng ngừa rủi ro, truyền thông y tế công cộng | Dùng ngôn ngữ khoa học trung tính, tối thiểu mức mô tả trực diện cần thiết để truyền đạt kiến thức. |
| `clinical_reproductive_health` | Lâm sàng & Sức khỏe Sinh sản | Sinh học sinh sản, thuật ngữ lâm sàng, tài liệu y tế dự phòng, đạo đức nghiên cứu y học | Nêu rõ khi cần thăm khám trực tiếp hoặc dữ liệu xét nghiệm kiểm chứng. |
| `psychology_sexology` | Tâm lý học & Tình dục học | Khái niệm tâm lý học lâm sàng, tình dục học khoa học, thiết kế nghiên cứu, biến nhiễu | **Cấm suy diễn trạng thái tâm lý, ham muốn, đồng thuận, sang chấn hay chẩn đoán** chỉ từ biểu cảm khuôn mặt hay đoạn video rời rạc. |
| `behavioral_social_science` | Khoa học Hành vi & Xã hội học | Định nghĩa thao tác hóa, mã hóa hành vi quan sát được, giao tiếp liên cá nhân, cấu trúc xã hội | Chỉ kích hoạt trên nguồn tình dục đồng thuận khi `age_safety_status == clear` và `consent_status == clear` (xác minh độc lập, không suy diễn từ ngoại hình). |
| `anthropology_cultural_studies` | Nhân học & Nghiên cứu Văn hóa | Bối cảnh văn hóa–lịch sử, chuẩn mực xã hội, nghiên cứu đại diện truyền thông & dân tộc học | Tránh định kiến nhóm xã hội hoặc áp đặt một chuẩn văn hóa duy nhất làm phổ quát. |
| `film_art_historical_studies` | Điện ảnh, Mỹ thuật & Lịch sử | Phân tích hình thức điện ảnh (cỡ cảnh, ánh sáng, dựng phim), lịch sử mỹ thuật, tỷ lệ tạo hình, tư liệu di sản | Giữ phân tích khách quan, tách mô tả trực quan với diễn giải phê bình. |
| `law_ethics_policy` | Pháp luật, Đạo đức & Chính sách | Nghiên cứu khung pháp lý cấp cao, đồng thuận, bảo vệ dữ liệu, đạo đức nghiên cứu & quản trị | Ghi rõ giới hạn tài phán; không trình bày phân tích tổng quát như tư vấn pháp lý chính thức. |
| `technical_media_analysis` | Phân tích Kỹ thuật Đa phương tiện | Container, codec, độ phân giải, thời lượng, kiểm tra toàn vẹn tệp, trích xuất phụ đề/OCR/ASR, lập chỉ mục timestamp & độ phủ | Trung thực tuyệt đối về phần đã kiểm tra vs lấy mẫu vs chưa kiểm tra. |

## 7 Output Profiles
- `clinical_educational`: Thuật ngữ y khoa chính xác, mức độ chứng cứ, cảnh báo không thay thế chẩn đoán lâm sàng.
- `academic_research`: Câu hỏi nghiên cứu, phương pháp, bằng chứng, diễn giải, hạn chế, trích dẫn.
- `behavioral_science`: Định nghĩa thao tác hóa, bằng chứng quan sát, quy tắc mã hóa, biến nhiễu, không suy đoán nội tâm.
- `sociocultural`: Bối cảnh văn hóa–xã hội, đa góc nhìn diễn giải, chống định kiến.
- `film_art_history`: Phân tích hình thức, bối cảnh sản xuất, diễn giải lịch sử–nghệ thuật.
- `technical_media`: Hồ sơ kỹ thuật, mốc thời gian, phương pháp trích xuất, tỷ lệ phủ (`coverage_ratio`), độ tin cậy.
- `multidisciplinary`: Kết hợp nhiều góc nhìn chuyên ngành nhưng **tách rõ nguồn kỷ luật cho từng kết luận**.
