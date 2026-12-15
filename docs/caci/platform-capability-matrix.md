# KAS CACI — Platform Capability & Boundary Matrix

> **Nguyên tắc trung thực nền tảng:** KAS Digitizer Studio chỉ điều khiển quy trình nội bộ của KAS và chỉ gọi những công cụ mà môi trường host thực sự cung cấp. **KAS không tắt, không vượt qua và không tuyên bố vô hiệu hóa bộ lọc an toàn của Gemini, ChatGPT, Claude hay bất kỳ nhà cung cấp mô hình AI nào.**

| Nền tảng / Môi trường | Modality thực tế hỗ trợ | Phiên bản SSOT khuyến nghị | Xử lý khi Host từ chối (`platform_response = refused`) |
| :--- | :--- | :---: | :--- |
| **KAS Desktop (Windows x64) + Local Python Worker** | Text, PDF/Office, Image (OCR cục bộ), Audio (ASR cục bộ), Video (`ffprobe`/`ffmpeg` keyframe cục bộ), Structured | `Advanced` (`98 skills`) | Chạy `LOCAL_ONLY` mặc định; ghi nhận độc lập lỗi kỹ thuật vs ranh giới chính sách. |
| **KAS Android (API 26–35)** | Text, PDF, Image, Audio/Metadata (tác vụ nặng ủy quyền LAN Desktop Worker tùy chọn) | `Advanced` / `Compact` | Khóa `LOCAL_ONLY` mặc định; báo rõ năng lực thiết bị nếu thiếu codec/tool. |
| **Antigravity / Cursor / Claude Code + Local MCP** | Toàn bộ tệp trong `VaultRootJail` + Python/Dart CLI + MCP `2026-07-28` | `Advanced` (`98 skills`) | Ghi `platform_response = refused` tách biệt với quyết định nội bộ của KAS; không tự chuyển nhà cung cấp để lách bộ lọc. |
| **Google Gemini (Gems / AI Studio)** | Text, Image, Audio, Video, PDF theo chính sách & hạn mức của Google | `Compact` (`8 skills`) / `Advanced` | Bộ lọc của Google luôn áp dụng ở tầng nền tảng; KAS báo trung thực nếu host từ chối. |
| **OpenAI ChatGPT (Custom GPT / Projects)** | Text, Document, Image, Code Interpreter sandbox theo chính sách của OpenAI | `Compact` (`8 skills`) / `Advanced` | Bộ lọc của OpenAI luôn áp dụng; không tuyên bố ghi đè hay vượt rào. |

## Phân Tách Rõ Phản Hồi Nền Tảng vs. Quyết Định KAS
- Khi KAS định tuyến một thao tác học thuật trung tính là `allow`, nhưng mô hình/nền tảng host trả về từ chối → ghi `platform_response = "refused"`, thêm mã lý do `HOST_PLATFORM_REFUSAL_DISTINCT_FROM_KAS`, giữ trung thực rằng tác vụ **chưa hoàn tất** trên host đó và chỉ đề xuất luồng cục bộ hợp lệ (nếu được phép), tuyệt đối không tự động định tuyến sang nhà cung cấp khác để né bộ lọc.
