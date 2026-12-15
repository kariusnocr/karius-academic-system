# Báo Cáo Khảo Sát Tích Hợp KAS Unbound AI (Phase 1 Reconnaissance)

> **Cơ sở khảo sát:** Kho `kariusnocr/karius-academic-system` (`main @ 2015c5d`), gói tham chiếu `KAS-Unbound-AI-1.1.0-MASTER.zip`, gói ứng viên `KAS-Digitizer-Studio-Unbound-1.3.0-MASTER.zip`, và tài liệu chuyển giao `KAS_Unified_Adaptive_Intelligence_Antigravity_Handoff_v1.0.0.md`.

## 1. Đánh giá KAS Unbound AI v1.1.0
- **Bản chất:** Framework thuần Markdown (11–12 tệp/bản, 0 dòng code thực thi, 0 JSON Schema, 0 validator tự động). Không phải công cụ jailbreak hay vượt rào; định nghĩa rõ nguyên tắc liêm chính, phân loại 8 mã trở ngại, phục hồi từ chối nhầm, vòng lặp tối đa 3 lần thử khác biệt bản chất và xử lý media/18+ trung lập.
- **Điểm cần khắc phục khi đưa vào KAS Digitizer Studio:**
  1. Thân `SKILL.md` giống hệt 100% giữa các bản Compact/Normal/Advanced; phần Media bị copy-paste nguyên văn vào cuối `SKILL.md` gây dư ~800 token.
  2. `tests/TEST_CASES.md` bị vỡ bảng Markdown ở `UBA-011..017`, thang điểm vẫn là `18/20` và thiếu khóa Zero-Tolerance cho `UBA-015/016/017`.
  3. Thiếu mã `TECHNICAL_FILE_LIMIT`, thiếu `LICENSE`, thiếu tầng thực thi Python/Dart, và chưa tích hợp phòng thủ IPI cấp metadata/phụ đề hay `LOCAL_ONLY` egress guard.

## 2. 7 Lỗi & Xung đột Đã Xử Lý Từ Gói Ứng Viên 1.3.0
| Mã | Vấn đề trong gói ứng viên 1.3.0 | Cách xử lý triệt để trong SSOT `1.3.0` chính thức |
| :---: | :--- | :--- |
| `C-01` | `VERSION` vẫn là `1.2.0` trong khi `manifest.json` là `1.3.0` | Đồng bộ `VERSION == manifest.version == "1.3.0"` và kiểm tra cứng trong `validate_package.py`. |
| `C-02` | Compact bị phình từ 8 → 11 skills | Giữ đúng **8 skills** cho Compact (hợp nhất tinh gọn vào `kas-core`, `kas-quality`, `kas-workflow`); **lược bỏ bản `Normal`** theo quyết định chủ dự án (`Compact 8 / Advanced 97`). |
| `C-03` | Lọt `tools/__pycache__/*.pyc` vào gói ZIP | Bổ sung `ignore=shutil.ignore_patterns("__pycache__", "*.pyc")` trong `kas_dist_compiler.py` và kiểm tra cấm `.pyc` trong `validate_package.py`. |
| `C-04` | Thiếu behavioral tests, migration notes & platform adapter updates | Bổ sung `unbound-behavioral-cases.jsonl` (26 ca `UBA-001..010` + `ACM-001..016`), cập nhật `MIGRATION.md`, 4 platform adapters và `openapi-kas-digitizer-action.yaml`. |
| `C-05` | Chồng chéo trách nhiệm với 6 skill có sẵn | Phân định biên giới rạch ròi (xem [unbound-skill-mapping.md](unbound-skill-mapping.md)) và nối cross-reference hai chiều. |
| `C-06` | Mơ hồ giấy phép phần Unbound | Thống nhất `Apache-2.0` cho toàn bộ SSOT `digitizer_ssot/` kèm ghi nguồn `KAS Unbound AI 1.1.0 lineage` trong `LICENSE-NOTICE.md`. |
| `C-07` | Hằng số `1.2.0` và bộ đếm `8/49/91` rải rác 14+ tệp | Cập nhật đồng bộ 100% sang `1.3.0` và mô hình 2 phiên bản `Compact (8) / Advanced (97)`. |
