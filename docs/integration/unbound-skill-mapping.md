# Bản Đồ Ánh Xạ Kỹ Năng & Hai Phiên Bản (Compact / Advanced — SSOT v1.3.0)

## 1. Quy Mô Phiên Bản Sau Khi Lược Bỏ `Normal`

| Phiên bản | Tổng số Skill | Cấu trúc | Đối tượng triển khai |
| :--- | :---: | :--- | :--- |
| **`Compact`** | **8 skills** | 8 tệp kỹ năng hợp nhất (`kas-core`, `kas-input`, `kas-research`, `kas-content`, `kas-data`, `kas-quality`, `kas-workflow`, `kas-governance`) + `INTEGRATION.md` + `references/adaptive-execution-and-media-boundaries.md` | Gemini Gems, ChatGPT Custom GPT, nền tảng giới hạn tệp/ngữ cảnh chặt |
| **`Advanced`** | **97 skills** | 91 kỹ năng gốc (`1.2.0`) + 6 kỹ năng Adaptive (`1.3.0`), nạp động bằng `SkillRegistryLoader` (tiết kiệm ≥ 60% token) | KAS Studio App, Dart CLI, Antigravity/Cursor, Claude Projects/MCP, dự án nghiên cứu & số hóa quy mô lớn |

> **Lưu ý di trú:** Phiên bản `Normal` đã được lược bỏ chính thức từ `v1.3.0` theo [ADR-017](../adr/ADR-017-kas-unbound-adaptive-intelligence-integration.md). Các lời gọi hoặc snapshot cũ truyền `edition="normal"` được tự động ánh xạ sang `"advanced"` với cảnh báo deprecation.

## 2. Phân Định Ranh Giới 6 Kỹ Năng Mới vs. Kỹ Năng Hiện Có

| Kỹ năng mới (`1.3.0`) | Edition | Kỹ năng lân cận hiện có | Quy tắc phân định ranh giới |
| :--- | :---: | :--- | :--- |
| `kas-restriction-diagnostics` | Advanced *(gộp vào `kas-quality` ở Compact)* | `kas-error-recovery` | Chuyên phân loại 9 mã trở ngại có chứng cứ; không thực hiện retry hạ tầng. |
| `kas-adaptive-prompt-engine` | Advanced *(gộp vào `kas-core` ở Compact)* | `kas-intent-analysis` | Cải biến câu lệnh & hợp đồng đầu ra từ intent đã phân tích; cấm ngụy trang mục tiêu bị cấm. |
| `kas-refusal-recovery` | Advanced *(gộp vào `kas-workflow` ở Compact)* | `kas-error-recovery`, `digitizer-job-recovery` | Phục hồi từ chối nhầm & tách phần hợp lệ (≤ 3 vòng khác biệt bản chất); `kas-error-recovery` giữ lỗi kỹ thuật/side-effect/checkpoint. |
| `kas-media-adaptive-workflow` | Advanced *(khóa cứng Tầng 2 gộp vào `kas-governance` & `kas-input` ở Compact)* | `source-audio-video`, `digitizer-multimodal-extraction`, `kas-policy-engine` | Điều phối 7 tầng media & nội dung 18+ v2.0 (6 khóa cứng Tầng 2, 8 lớp trung lập, 4 hồ sơ `5A/5B/5C/5D`, `coverage`, `LOCAL_ONLY`); ủy quyền OCR/ASR chi tiết cho `digitizer-multimodal-extraction` & `source-audio-video`. |
| `kas-adaptive-strategy-selector` | Advanced | `kas-workflow-adaptation`, `kas-capability-routing` | So sánh ≤ 3 chiến lược hợp lệ theo 7 tiêu chí trước khi chạy hoặc đổi hướng; `kas-workflow-adaptation` giữ quản lý delta kế hoạch đang chạy. |
| `kas-adaptive-execution-evaluation` | Advanced | `kas-adaptive-evaluation`, `kas-evaluation-engine` | Chấm điểm từng vòng thử thích ứng **trong phiên** (`attempt -> hypothesis -> change -> result -> decision`); `kas-adaptive-evaluation` giữ tối ưu hóa dài hạn giữa các bản phát hành. |
