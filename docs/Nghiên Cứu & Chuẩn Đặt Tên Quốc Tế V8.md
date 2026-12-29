# NGHIÊN CỨU & CHUẨN ĐẶT TÊN DANH MỤC, TỆP/THƯ MỤC QUỐC TẾ TÍCH HỢP AI — KAS V8

Tài liệu này tổng hợp kết quả nghiên cứu chuẩn quốc tế và đặc tả kiến trúc xây dựng lại hệ thống đặt tên danh mục (**Catalog Naming System V8**), bộ quy tắc đặt tên tệp/thư mục đa chuẩn quốc tế (**NamingRuleSet V2**), cùng **Pipeline Xử lý 6 Tầng tích hợp AI** trong **Karius Academic System (KAS)**.

---

## 1. Nghiên cứu Đối chiếu Các Tiêu chuẩn Quốc tế

| Tiêu chuẩn Quốc tế | Phạm vi Áp dụng | Nguyên tắc Cốt lõi | Tích hợp trong KAS V8 |
| :--- | :--- | :--- | :--- |
| **ISO 8601** | Định dạng ngày/thời gian | `YYYY-MM-DD` (hoặc `YYYYMMDD`) giúp sắp xếp tự nhiên theo thứ tự thời gian, không nhầm `DD/MM` vs `MM/DD` | `date_format`, `require_date_iso`, `normalize_dates_to_iso` tự đổi `16-11-2026`, `261019_` → `2026-11-16` |
| **ISO 15489 / NARA / OAIS (ISO 14721)** | Quản trị hồ sơ & bảo tồn số lâu dài | Mã phân loại cấu trúc, tên bất biến, không ký tự đặc biệt, kiểm soát phiên bản & nhật kí hoàn tác | Preset `iso_8601_archival`, hồ sơ danh mục `iso_archival_v8` (`CAT-COL.PHI-01 - ...`), Sổ cái Hoàn tác SQLite |
| **Dublin Core (ISO 15836) / FAIR / DataCite** | Học thuật, thư viện số & dữ liệu mở | Các trường siêu dữ liệu chuẩn: `Title`, `Creator`, `Date`, `Subject`, `Identifier` (DOI/ISBN/arXiv), `Type`, `Language` (ISO 639-1), `Version` | Preset `fair_research_data`, `academic_citation_apa`, bộ kết xuất `render_name_from_metadata()` |
| **Dewey Decimal (DDC) & Johnny.Decimal** | Hệ phân loại danh mục phân tầng | Phân nhóm lĩnh vực tri thức (DDC `100` Triết học, `510` Toán, `610` Y học…) và đánh số thập phân `XX-XX` / `XX.YY` | `INTERNATIONAL_DOMAIN_TAXONOMY`, `infer_category_taxonomy()`, hồ sơ `johnny_decimal_v8` & `bilingual_academic_v8` |
| **SemVer 2.0** | Quản lý phiên bản tài liệu | Dùng `v1.0`, `v2.1` (hoặc `r01`) thay cho `final_final`, `Phiên Bản 2`, `ver2` | `version_style`, `normalize_version_tags` tự chuẩn hóa `ver 2.1`, `Phiên Bản 2` → `v2.1`, `v2.0` |
| **IEEE POSIX 1003.1 & Unicode UAX #15 (NFC)** | An toàn đa hệ điều hành & Đám mây | Cấm tên thiết bị Windows (`CON`, `PRN`, `AUX`, `NUL`, `COM1..9`, `LPT1..9`), cấm chấm/khoảng trắng cuối, cấm ký tự điều khiển/zero-width, chuẩn hóa NFC, giới hạn byte UTF-8 (`≤ 240B`) & `MAX_PATH` | Bật mặc định trong `evaluate_name_with_rules()` và `normalize_name_with_rules()` |

---

## 2. Phân tích Khoảng trống (KAS V6/V7 → KAS V8)

1. **Hệ thống đặt tên danh mục cũ (`V7`)**: Chỉ hỗ trợ duy nhất công thức tiếng Việt `Danh Mục Hệ Thống - <Tên>[, <Ngữ Cảnh>]`, chưa có mã định danh phân loại quốc tế (ISO Area/Domain, DDC, Johnny.Decimal) và chưa hỗ trợ tên danh mục máy đọc (POSIX/S3/FAIR).
2. **Quy tắc đặt tên tệp/thư mục cũ (`V6`)**: Thiếu kiểm soát tên cấm Windows NTFS (`CON`, `NUL`…), thiếu kiểm soát giới hạn **byte UTF-8** (tiếng Việt có dấu tốn 2–3 byte/ký tự), thiếu chuẩn ngày ISO 8601, chuẩn phiên bản SemVer, mẫu kết xuất có cấu trúc (`file_template`), và thiếu các preset quốc tế (ISO 15489, Johnny.Decimal, FAIR, APA).
3. **Phân mảnh chương trình xử lý**: Các bộ đọc PDF/EPUB/DOCX (`media/file_reader.py`), tra cứu DOI/ISBN/arXiv (`ops/citations.py`), phân tích ảnh/âm thanh/video & OCR (`core/ocr.py`), khôi phục dấu (`ops/normalizer.py`) và AI (`ai/bridge.py`) trước đây chạy rời rạc, chưa hợp nhất thành một dây chuyền đặt tên khép kín.

---

## 3. Kiến trúc Mới trong KAS V8

### 3.1. Hệ thống Đặt tên Danh mục Thế hệ Mới (`core/catalog_spec.py`)
Hỗ trợ **5 hồ sơ danh mục chuẩn quốc tế** bảo đảm **0 va chạm tên trên toàn kho (Zero-Collision)** và tương thích ngược 100% với Chuẩn V7:

| Hồ sơ (`profile`) | Chuẩn tham chiếu | Ví dụ đầu ra |
| :--- | :--- | :--- |
| `academic_v7` | KAS V7 (Zero-Collision) | `Danh Mục Hệ Thống - Triết Học Phương Tây, Sách` |
| `iso_archival_v8` | ISO 15489 / Dublin Core / DDC | `CAT-COL.PHI-01 - Triết Học Phương Tây, Sách` |
| `johnny_decimal_v8` | Johnny.Decimal (`XX.YY`) | `51.01 Triết Học Phương Tây, Sách` |
| `bilingual_academic_v8` | Song ngữ Học thuật + DDC | `Catalog [COL-PHI · DDC 100] - Triết Học Phương Tây` |
| `posix_flat_v8` | IEEE POSIX / FAIR / S3 | `cat_col_phi_01_triet_hoc_phuong_tay` |

### 3.2. Chín Bộ Mẫu Quy Tắc Đặt Tên Tệp/Thư Mục (`core/naming_rules.py`)
- **`kas_v8_international`**: Chuẩn học thuật quốc tế KAS V8 (tiếng Việt NFC + ISO 8601 + SemVer + bảo vệ NTFS/UTF-8 220B).
- **`iso_8601_archival`**: Chuẩn lưu trữ văn thư ISO 15489 / ISO 8601 / NARA (`YYYY-MM-DD_Category_Title_Creator_v1.0.ext`, thuần POSIX).
- **`johnny_decimal`**: Chuẩn phân tầng Johnny.Decimal (`11.01 Title - Author, YYYY-MM-DD.ext`).
- **`fair_research_data`**: Chuẩn dữ liệu nghiên cứu mở FAIR / DataCite (kebab-case POSIX + SemVer).
- **`academic_citation_apa`**: Chuẩn trích dẫn thư mục `Author (YYYY) - Title.ext` (Zotero / Obsidian / BibTeX).
- Cùng 4 bộ mẫu tương thích ngược: `academic_v6`, `general_clean`, `snake_case_dev`, `kebab_web`.

### 3.3. Pipeline Xử Lý 6 Tầng & Tích Hợp AI (`ops/naming_pipeline.py` + `ai/naming_ai.py`)

```mermaid
flowchart LR
    A["Tên gốc / Tệp / Thư mục"] --> B["Tầng 1: Khử nhiễu, ISO 8601 & SemVer"]
    B --> C["Tầng 2: Đọc Nội dung & Siêu dữ liệu (PDF/EPUB/DOCX/MD/YAML)"]
    C --> D["Tầng 3: Nhận diện & Tra cứu DOI / ISBN / arXiv"]
    D --> E["Tầng 4: Đa phương tiện (EXIF/ID3/Video) & OCR"]
    E --> F["Tầng 5: Khôi phục dấu VN & Phân loại Quốc tế (DDC/ISO/JD)"]
    F --> G["Tầng 6: AI Đặt tên (Offline Hybrid / LLM JSON) + Hàng rào Quy tắc"]
    G --> H["Chống đụng độ + Thực thi có Hoàn tác (Undo Journal)"]
```

- **Chế độ AI Ngoại tuyến (`builtin_offline`)**: Hoạt động 100% không cần API key, hợp nhất đa tín hiệu và tính điểm tin cậy (`0.0–1.0`), tự gắn cờ `needs_review` khi tên quá mơ hồ.
- **Chế độ LLM (`openai_compat` / Ollama / `gemini` / `anthropic`)**: Yêu cầu phản hồi JSON chuẩn cấu trúc, lưu bộ đệm SHA-256 (`ai_naming_cache.json`) để tiết kiệm chi phí, và **luôn ép qua Hàng rào Quy tắc (`normalize_name_with_rules`)** nhằm bảo đảm LLM không bao giờ tạo ký tự cấm, tên thiết bị Windows hoặc làm mất đuôi tệp.

---

## 4. Hướng dẫn Sử dụng Nhanh (CLI, Web UI & MCP Agent)

```bash
# 1. Xem toàn bộ chuẩn quốc tế, hồ sơ danh mục V8 & 6 chương trình xử lý
kas dat-ten chuan

# 2. Thử đặt tên 1 tệp/thư mục bằng Pipeline 6 tầng + AI
kas dat-ten thu "Copy of 01_giao_trinh_triet_hoc_16-11-2026_ver2.PDF" --preset kas_v8_international
kas dat-ten thu ./paper.pdf --preset academic_citation_apa --doi --ocr

# 3. Xem bản đồ đặt tên danh mục V8 (0 va chạm) cho toàn kho
kas dat-ten danh-muc --profile iso_archival_v8
kas dat-ten danh-muc --profile johnny_decimal_v8

# 4. Lập kế hoạch đặt tên hàng loạt (dry-run mặc định) và thực thi có Hoàn tác
kas dat-ten lo --preset kas_v8_international --chi-loi --toi-da 50
kas dat-ten lo --preset kas_v8_international --thuc-thi --dong-y

# 5. Hoàn tác chỉ bằng 1 lệnh nếu cần
kas undo list
kas undo run <batch_id> --thuc-thi --dong-y
```

### API Web (FastAPI ↔ `stdlib-http`) & Công cụ MCP
- `GET /api/v2/naming/standards` — chuẩn quốc tế, hồ sơ danh mục V8 & trạng thái Pipeline.
- `POST /api/v2/naming/ai-suggest` — đặt tên & phân loại 1 mục qua Pipeline + AI.
- `POST /api/v2/naming/catalog-plan` — lập bản đồ danh mục V8 (0 trùng tên).
- `POST /api/v2/naming/batch-plan` — lập kế hoạch / thực thi lô có Undo Journal.
- Công cụ MCP Agent: `kas_ai_suggest_name`, `kas_catalog_taxonomy_plan`, `kas_naming_pipeline_batch`.
