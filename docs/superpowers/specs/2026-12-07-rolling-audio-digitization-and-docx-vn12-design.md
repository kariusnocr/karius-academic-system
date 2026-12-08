# Thiết Kế: Nâng Cấp KAS Digitizer Studio (Rolling Audio, ADTS AAC, Word `standard_vn_12`) & Số Hóa Bài Giảng Ghi Âm

- **Ngày**: 2026-12-07
- **Hệ thống**: Karius Academic System (`karius-academic-system`, v3.0.0)
- **Phương án đã chọn**: Phương án A (Nâng cấp lõi KAS + cắt khoảng lặng + gỡ băng nghe trực tiếp đa phương thức nguyên văn) + Định dạng Lựa chọn 1 (Biên bản bài giảng học thuật có mốc `[HH:MM:SS]` và phân vai `Giảng viên` / `Sinh viên`)

---

## 1. Mục Tiêu & Lý Do (Intent & Why)

Người dùng cần số hóa, chuẩn hóa và chuyển đổi tài liệu đa định dạng sang Microsoft Word (`.docx`) chuẩn học thuật, lưu trữ mỗi đơn vị nội dung vào tệp riêng có xác nhận từng bước, sau đó chờ xác nhận để tổng hợp thành một bản hoàn chỉnh duy nhất và lưu vào thư mục mới trên Google Drive. Đồng thời, các chương trình con được xây dựng/nâng cấp phải cập nhật trực tiếp lên hệ thống KAS để tối ưu quy trình và tái sử dụng lâu dài.

Nguồn dữ liệu cụ thể hiện có trong thư mục Google Drive `Số hóa bài giảng/` (`1uo64VOcikKgqPqPZs7tKZ7bjqGLvXqpK`) là tệp ghi âm buổi học trực tuyến:
- **Tên tệp**: `c064d981-5af0-43c2-84fb-ab3fd772736e_19.06, 2 thg 12​.m4a` (ID: `1a8visu-K9L-D4X8rmfNMINugiT-mL5-4`, có ký tự zero-width `\u200b` trước `.m4a`).
- **Định dạng thực tế**: Luồng **MPEG ADTS AAC-LC** thuần (48 kHz, stereo, 194,6 kbps, 334.311 khung sạch không lỗi — không phải container MP4/M4A), dung lượng 165,47 MB, thời lượng chính xác **1 giờ 58 phút 52 giây** (`7.131,97` giây ≈ 118,9 phút).
- **Nội dung mẫu**: Giảng viên điểm danh, trao đổi, nhận xét và sinh viên thuyết trình bằng tiếng Việt học thuật (ví dụ chủ đề tín ngưỡng phồn thực).

---

## 2. Mục Tiêu, Phi Mục Tiêu & Điều Tuyệt Đối Tránh

### Mục tiêu (Goals)
1. Nâng cấp trực tiếp 4 phân hệ của `karius_academic_system.studio` để hỗ trợ toàn diện quy trình số hóa cuốn chiếu cho tệp âm thanh/video lớn (kể cả raw ADTS AAC) và xuất Word `.docx` chuẩn **Times New Roman, màu đen `#000000`, cỡ chữ 12pt, căn lề đều hai bên, phân cấp tiêu đề & mục lục đánh số tự động**.
2. Đảm bảo toàn bộ nâng cấp trên KAS giữ 0 phụ thuộc C-extension bắt buộc (tương thích Windows 11 SAC & Android APK), đạt 0 lỗi `mypy src`, `ruff check`, `packaging/sync_version.py --check`, và có bộ kiểm thử tự động mới kèm toàn bộ test cũ đi qua.
3. Thực thi số hóa trọn vẹn tệp ghi âm ~118,9 phút theo từng đơn vị nội dung (~15 phút/đơn vị, cắt tại điểm im lặng tự nhiên), lưu từng tệp `.docx` riêng lên thư mục mới trong `Số hóa bài giảng/` trên Google Drive, dừng chờ người dùng xác nhận sau mỗi đơn vị, hỗ trợ chia nhỏ/gộp đơn vị nếu cần, và chỉ tổng hợp bản hoàn chỉnh khi có xác nhận cuối cùng.
4. Xử lý trung thực nội dung đa ngôn ngữ (thuật ngữ ngoại ngữ, phiên âm, tên riêng) và ghi nhận các yếu tố phi ngôn ngữ (bảng biểu, sơ đồ, slide hoặc hình ảnh nếu được đọc/mô tả hoặc đính kèm từ nguồn bổ sung).

### Phi mục tiêu (Non-Goals)
- Không tăng số phiên bản phát hành `3.0.0` hay build lại Android APK / bộ cài Windows trong đợt này.
- Không cài đặt mô hình ASR nặng đòi hỏi GPU hay dịch vụ trả phí yêu cầu API key ngoài.
- Không tự ý thay đổi giao diện Web/Desktop hay các phân hệ ngoài `studio/` và `tests/`.

### Điều tuyệt đối tránh (Anti-Goals)
- **Tuyệt đối không tóm tắt, rút gọn hoặc bỏ qua bất kỳ đoạn lời nói nào** (kể cả phần điểm danh, nhắc bật camera, trao đổi ngắn, câu hỏi đáp, nhận xét cuối giờ).
- Không cắt ranh giới đơn vị hay tiểu đoạn ngang giữa câu nói.
- Không để sót định dạng màu xanh/xám, font ngoài Times New Roman (cho văn bản thường/tiêu đề/mốc thời gian/chú thích), hay cỡ chữ 13pt/12,5pt ở thân văn khi dùng preset `standard_vn_12`.
- Không tự động xử lý nối tiếp sang đơn vị sau hoặc tự tổng hợp bản hoàn chỉnh khi chưa có xác nhận từ người dùng.

---

## 3. Ràng Buộc Kỹ Thuật (Constraints)

- **Môi trường chạy**: Máy ảo Linux Ubuntu 24.04, 2 vCPU, 7,8 GB RAM, không GPU, có `sudo apt-get` (cho phép cài `ffmpeg` nhẹ để chạy `silencedetect`), có `gdrive` CLI đã xác thực và quyền push GitHub cho `kariusnocr/karius-academic-system`.
- **Ràng buộc kho KAS**:
  - 100% mô-đun trong `src/` phải vượt qua `mypy src` (0 lỗi) và `ruff check`.
  - Không phá vỡ tương thích ngược của các preset `.docx` hiện có (`academic_vn`, `report`, `transcript`, `minimal`) và các tệp `studio_project.json` đã lưu trước đó.
  - `python3 packaging/sync_version.py --check` phải đạt `[OK]`.
  - Mọi tệp `.docx` sinh ra phải vượt qua `verify_docx()` (ZIP + mọi XML/rels well-formed) và `audit_canonical_document()`.
- **Ngưỡng kích thước tệp nghe đa phương thức**: Mỗi tiểu đoạn `.aac` cắt ra để nghe trực tiếp dài ~3–4 phút (~4–6 MB, nhỏ hơn rất nhiều so với giới hạn 100 MB), đảm bảo bám sát 100% chi tiết lời nói và mốc thời gian chính xác đến giây.

---

## 4. Phương Án Đã Cân Nhắc & Lựa Chọn (Approaches)

| Phương án | Tóm tắt | Đánh đổi | Quyết định |
| :--- | :--- | :--- | :--- |
| **Phương án A** | Nâng cấp 4 mô-đun KAS + phát hiện khoảng lặng (`ffmpeg silencedetect`) + cắt tiểu đoạn 3–4 phút bằng lõi KAS + nghe gỡ băng nguyên văn đa phương thức + hậu kiểm chuẩn hóa KAS & xuất `.docx` `standard_vn_12` từng đơn vị. | Mất vài phút xử lý cẩn thận cho mỗi đơn vị ~15 phút, nhưng độ chính xác tiếng Việt học thuật, tên riêng sinh viên, phân vai giọng nói và cấu trúc đề mục vượt trội. | **Đã chọn** |
| **Phương án B** | Nâng cấp 4 mô-đun KAS + cài `faster-whisper` (`small`/`medium`) chạy CPU `int8` cục bộ rồi hậu kiểm. | Tự động hoàn toàn offline, nhưng CPU 2 nhân không GPU khiến `medium` rất chậm (20–40 phút/đơn vị) còn `small` sai dấu/tên riêng nhiều và không nhận diện giọng nói thực để phân vai. | Không chọn |

---

## 5. Thiết Kế Chi Tiết

### Phần 1: Nâng cấp Chương trình Con trên Hệ thống KAS

#### 5.1. `src/karius_academic_system/studio/audio/processor.py`
1. Thêm `.aac` vào `AUDIO_EXTENSIONS`.
2. Bổ sung trình phân tích **MPEG ADTS AAC thuần Python** (`0` phụ thuộc ngoài):
   - `inspect_adts_aac(path: Path) -> Optional[Dict[str, Any]]`: kiểm tra syncword 12-bit (`0xFFF`), quét tuần tự từng khung ADTS (header 7/9 byte), trả về `frame_count`, `sample_rate_hz`, `channels`, `duration_sec`, `bitrate_kbps`, `codec="aac_adts"`, `skipped_bytes`.
   - `slice_adts_aac(source_path: Path, chunk_ranges: List[Tuple[float, float]], out_dir: Path) -> List[Tuple[float, Path]]`: cắt trực tiếp các khung ADTS theo `(start_sec, end_sec)` (1024 mẫu/khung) ra tệp `chunk_001.aac`, `chunk_002.aac`, ... nguyên vẹn không cần giải mã/tái nén (hoạt động cả khi máy không cài `ffmpeg`).
3. Sửa lỗi `analyze_audio_file(path)`:
   - Nếu `ffprobe` không có hoặc trả về `duration_sec <= 0`, tự động gọi `inspect_adts_aac(p)` để điền đầy đủ thông số kỹ thuật.
   - Khi chạy `ffmpeg silencedetect` cho tệp ngoài `.wav`: phân tích các cặp `silence_start` / `silence_end` từ stderr để dựng danh sách `SpeechInterval` thực tế (khoảng bù giữa các đoạn im lặng) và gán vào `res.speech_intervals`. Đảm bảo mọi khoảng tiếng nói trước khoảng lặng đầu và sau khoảng lặng cuối đều được giữ nguyên.
4. Cập nhật `plan_audio_chunks()`:
   - Giữ tương thích chữ ký hiện có; khi có `speech_intervals`, cắt tại khoảng lặng gần nhất không vượt quá `max_chunk_sec`. Nếu một khoảng `SpeechInterval` đơn lẻ dài hơn `max_chunk_sec`, chia phụ an toàn thay vì bỏ qua hoặc tạo đoạn quá dài.
5. Cập nhật `slice_audio_chunks()`:
   - Bổ sung tham số tùy chọn `output_format: str = "wav"` (`"wav"` mặc định giữ tương thích ngược; `"aac"` xuất trực tiếp ADTS `.aac` bằng `slice_adts_aac` nếu đầu vào là ADTS, hoặc qua `ffmpeg` nếu đầu vào là định dạng nén khác).

#### 5.2. `src/karius_academic_system/studio/builders/docx_builder.py`
1. Mở rộng `DocxTheme` với các trường có giá trị mặc định tương thích ngược:
   - `text_hex: str = "111111"`
   - `auto_number_headings: bool = False`
   - `heading_sizes_pt: Tuple[float, float, float, float] = (16.0, 14.0, 13.0, 12.5)`
   - `h1_align: str = "left"` (riêng `academic_vn` giữ `"center"`)
   - `h1_uppercase: bool = False`
   - `transcript_ts_code: bool = True`
   - `body_align: str = "both"`
   - `callout_monochrome: bool = False`
2. Bổ sung preset **`standard_vn_12`** vào `DOCX_THEMES`:
   - `font_body="Times New Roman"`, `font_code="Times New Roman"` (khối `CODE` thực sự vẫn dùng `"Consolas"`, còn thân văn, tiêu đề, bảng, mục lục, mốc thời gian, chú thích 100% dùng **Times New Roman**).
   - `body_size_pt=12.0`
   - `text_hex="000000"`, `primary_hex="000000"`, `secondary_hex="000000"`, `accent_hex="000000"`, `muted_hex="000000"`
   - `table_header_bg="EAEAEA"`, `table_header_fg="000000"`, `table_zebra_bg="F9F9F9"`
   - `first_indent_cm=1.0`, `line_mult=1.3`
   - Lề trang A4 chuẩn Nghị định 30: Trái `3.0 cm` (`1701 dxa`), Phải `2.0 cm` (`1134 dxa`), Trên `2.0 cm` (`1134 dxa`), Dưới `2.0 cm` (`1134 dxa`).
   - `auto_number_headings=True`, `heading_sizes_pt=(14.0, 13.0, 12.5, 12.0)`, `h1_align="left"`, `h1_uppercase=False`, `transcript_ts_code=False`, `callout_monochrome=True`.
3. Cơ chế **Đánh số tiêu đề đa cấp tự động (`word/numbering.xml`)** khi `theme.auto_number_headings=True`:
   - Tạo `word/numbering.xml` với `abstractNumId="1"`, `numId="1"` định nghĩa 4 cấp:
     - `ilvl=0` (`Heading1`): `%1.` (decimal)
     - `ilvl=1` (`Heading2`): `%1.%2.` (decimal)
     - `ilvl=2` (`Heading3`): `%1.%2.%3.` (decimal)
     - `ilvl=3` (`Heading4`): `%1.%2.%3.%4.` (decimal)
   - Gắn `<w:numPr><w:ilvl w:val="..."/><w:numId w:val="1"/></w:numPr>` vào định nghĩa `Heading1`..`Heading4` trong `word/styles.xml`.
   - Khai báo `rIdNumbering` trong `word/_rels/document.xml.rels` và `Override` cho `/word/numbering.xml` trong `[Content_Types].xml`.
   - Khi dựng `Heading1`..`Heading4` với `auto_number_headings=True`, tự động tước tiền tố số thủ công trùng lặp nếu đầu tiêu đề đã vô tình chứa dạng `^(\d+(?:\.\d+)*)\.\s+` (tránh lỗi `1. 1. Tiêu đề`).
4. Cơ chế **Mục lục đánh số tự động (`_hybrid_toc_xml`)**:
   - Khi `auto_number_headings=True`: tính bộ đếm phân cấp `[c1, c2, c3, c4]` đồng bộ tuyệt đối với `word/numbering.xml` để hiển thị số mục (`1.`, `1.1.`, `1.1.1.`, ...) ngay trong bảng Mục lục tức thì (font Times New Roman 12pt màu đen `#000000`), kèm trường động Microsoft Word `TOC \o "1-4" \h \z \u` + `<w:updateFields w:val="true"/>` để Word tự cập nhật số trang khi mở.
5. Đồng nhất màu đen & căn lề đều hai bên trong `standard_vn_12`:
   - `PARAGRAPH`, `TRANSCRIPT_TURN`, `LIST_ITEM`, `NUMBERED_ITEM`, `BLOCKQUOTE`, `FOOTNOTE`, `CALLOUT` đều dùng `align="both"` và màu `theme.text_hex` (`#000000`).
   - `TRANSCRIPT_TURN` trong `standard_vn_12`: `[HH:MM:SS] Diễn giả:` in đậm màu đen Times New Roman 12pt, nội dung lời nói màu đen Times New Roman 12pt, căn đều hai bên, không nền xám/xanh.
   - `CALLOUT` khi `callout_monochrome=True`: viền trái đen mảnh, nền `#F5F5F5`, chữ đen `#000000` Times New Roman 12pt.
   - `HEADER` / `FOOTER` / `TRANG BÌA` đều dùng `theme.font_body` và `theme.muted_hex`/`theme.primary_hex` (tức `#000000` trong `standard_vn_12`).
6. Mở rộng `verify_docx()` trả về thêm:
   - `has_numbering: bool`, `heading_count: int`, `fonts_used: List[str]`, `colors_used: List[str]`.

#### 5.3. `src/karius_academic_system/studio/core/normalizer.py`
1. Cập nhật `normalize_v6_filename()`: lọc toàn bộ ký tự zero-width & BOM (`[\ufeff\u200b-\u200d\u2060]`) cùng ký tự điều khiển.
2. Thêm tham số `preserve_verbatim: bool = False` vào `normalize_text()` và `normalize_document()` *(quyết định kiến trúc)*:
   - Khi `preserve_verbatim=True`: chỉ thực hiện **chuẩn hóa kỹ thuật thuần túy** — chuẩn hóa Unicode NFC, xóa ký tự điều khiển/zero-width, ánh xạ Symbol PUA, chuẩn hóa khoảng trắng thừa và khoảng trắng quanh dấu ngoặc/dấu câu.
   - **Bỏ qua hoàn toàn** khi `preserve_verbatim=True`: xóa từ đệm (`_ASR_FILLER_RX`), xóa từ lặp (`_STUTTER_RX`), bảng sửa lỗi chính tả OCR (`VIETNAMESE_OCR_FIXES`), tự động nạp `PersonalLexicon` mặc định (chỉ áp dụng nếu caller truyền tường minh `lexicon=...` hoặc `custom_replacements=...`), và tự động viết hoa ký tự đầu đoạn/run.
   - Đồng thời sửa lỗi nền trong `normalize_document()` (áp dụng cả khi `preserve_verbatim=False`): chỉ viết hoa ký tự đầu cho `InlineRun` đầu tiên (`run_idx == 0`), tuyệt đối không tự ý viết hoa các run nằm giữa câu (ví dụ thuật ngữ ngoại ngữ in nghiêng).

#### 5.4. `src/karius_academic_system/studio/audio/transcriber.py`, `studio/pipelines/studio.py`, `studio/pipelines/project.py` & `studio/cli.py`
1. **Ranh giới thực thi `rolling_audio` (hỗ trợ cả quy trình đa phương thức lẫn ASR tự động)** *(quyết định kiến trúc)*:
   - `transcribe_audio_file()` & `ingest_to_canonical()` & `run_studio_pipeline()` bổ sung tham số tùy chọn `start_sec: Optional[float] = None`, `end_sec: Optional[float] = None`, `preserve_verbatim: bool = False`: khi truyền khung thời gian, tự động cắt đúng đoạn âm thanh `[start_sec, end_sec]` trước khi chạy ASR và cộng bù `+start_sec` vào mọi mốc thời gian phân đoạn đầu ra.
   - `StudioProjectManager.run_project()` bổ sung `step_by_step: bool = False`: khi `project_type == "rolling_audio"` và `step_by_step=True`, chỉ xử lý **1 đơn vị pending tiếp theo**, đặt trạng thái `awaiting_confirmation` và dừng lại chờ xác nhận (và `progress_summary()` đếm tách biệt trường `awaiting_confirmation` thay vì gộp vào `pending`).
   - Với **Phương án A** (gỡ băng đa phương thức trực tiếp), sử dụng luồng `create_rolling_audio_project()` → `slice_unit_audio()` → nghe chép nguyên văn → `record_unit_document()` → dừng chờ người dùng xác nhận → `confirm_unit()`.
2. Mở rộng `StudioTaskItem`:
   - Thêm các trường mặc định tương thích ngược: `start_sec: Optional[float] = None`, `end_sec: Optional[float] = None`, `confirmed: bool = False`, `char_count: int = 0`.
   - Trạng thái hợp lệ: `pending | running | awaiting_confirmation | completed | failed | skipped`.
3. Mở rộng `StudioProjectManager`:
   - `create_rolling_audio_project(name, source_path, *, max_unit_sec=900.0, output_dir=None, formats=("docx", "json"), engine="auto", docx_preset="standard_vn_12", drive_folder_id="") -> StudioProject`: phân tích tệp âm thanh (`analyze_audio_file`), lập kế hoạch đơn vị `unit_01..unit_NN` theo khoảng lặng (`plan_audio_chunks`) với `project_type="rolling_audio"`.
   - `slice_unit_audio(project_id, item_id, *, max_subchunk_sec=240.0, output_format="aac", out_dir=None) -> List[Dict[str, Any]]`: cắt 1 đơn vị cụ thể thành các tiểu đoạn ngắn (~3–4 phút) đúng tại điểm im lặng để phục vụ nghe đa phương thức hoặc kiểm tra.
   - `split_audio_unit(project_id, item_id, split_at_sec: float) -> StudioProject` *(quyết định kiến trúc — bảo toàn bản đã gỡ băng)*:
     - Nếu đơn vị đang `pending`: chia đôi khung thời gian `[start_sec, split_at_sec]` và `[split_at_sec, end_sec]`.
     - Nếu đơn vị đã có `ir_json_path` (`awaiting_confirmation` hoặc `completed`): phân tách trực tiếp `CanonicalDocument` theo mốc `timestamp_start >= split_at_sec` (mang theo ngữ cảnh `Heading 1` đang mở sang Phần B với `metadata={"continuation_heading": True}` để Phần B độc lập hợp lệ), lưu 2 `.kasdoc.json`, xuất lại 2 `.docx`, đặt cả 2 về `awaiting_confirmation` — **tuyệt đối không hủy công gỡ băng đã làm**.
     - Để tránh làm lệch tên tệp các đơn vị trước/sau đã xác nhận và tải lên Drive, giữ nguyên `item_id` ổn định cho các đơn vị không bị tác động (sinh `item_id` con như `unit_02a`, `unit_02b` khi chia một đơn vị đã/đang có bản xuất; chỉ đánh lại số thuần `unit_01..unit_NN` khi toàn bộ các đơn vị phía sau vẫn đang `pending`).
   - `merge_units(project_id, item_id_a, item_id_b) -> StudioProject` *(quyết định kiến trúc)*:
     - Hỗ trợ cả đơn vị theo trang (`page_from`/`page_to`) lẫn đơn vị theo thời gian (`start_sec`/`end_sec`).
     - Nếu cả 2 đều `pending`: gộp khung trang/thời gian.
     - Nếu cả 2 đều đã có `ir_json_path`: nối trực tiếp 2 `CanonicalDocument` (tự động loại bỏ khối `continuation_heading` / `unit_only` ở ranh giới giữa A và B), xuất lại `.docx`, đặt `awaiting_confirmation`.
     - Nếu một đơn vị đã xử lý và một đơn vị đang `pending`: từ chối kèm thông báo lỗi rõ ràng để không mất dữ liệu.
   - `record_unit_document(project_id, item_id, doc: CanonicalDocument, *, preserve_verbatim=True, upload_to_drive=False, drive_units_folder_id="") -> Dict[str, Any]`:
     - Chuẩn hóa `doc` với `preserve_verbatim=preserve_verbatim`, lưu `.kasdoc.json`, xuất định dạng theo `project.formats` & `project.docx_preset`, chạy `audit_canonical_document()`, lưu `word_count`, `char_count`, `qa_score`, `outputs`, đặt `status="awaiting_confirmation"`, `confirmed=False`.
     - Nếu `upload_to_drive=True` và có folder ID: tải tệp `.docx` đơn vị lên Google Drive và lưu `drive_url`.
   - `confirm_unit(project_id, item_id) -> StudioProject`: chuyển đơn vị sang `status="completed"`, `confirmed=True`, lưu checkpoint nguyên tử.
   - **Liên tục đề mục & Tổng hợp toàn tập (`merge_project_documents`)** *(quyết định kiến trúc)*:
     - Mỗi tệp `.docx` đơn vị độc lập có Trang bìa riêng, Mục lục riêng đánh số từ `1.`, và cấu trúc đề mục đầy đủ. Nếu một đơn vị nối tiếp chủ đề đang dở từ đơn vị trước, tiêu đề mở đầu lặp lại (ví dụ `... (tiếp theo)`) được gắn `block.metadata["continuation_heading"] = True`, còn callout tóm tắt phạm vi riêng của đơn vị được gắn `block.metadata["unit_only"] = True`.
     - Khi gọi `merge_project_documents(project, *, formats=None, require_all_confirmed=False, add_unit_headings=False, metadata_override=None)`:
       - Nếu `require_all_confirmed=True` và còn đơn vị chưa `confirmed`: ném `ValueError` liệt kê rõ các đơn vị chưa xác nhận.
       - Kế thừa đầy đủ `DocumentMetadata` dùng chung (`authors`, `organization`, `subtitle`, `publisher`, `date`, `language`, `extra["citations"]`) từ đơn vị đầu tiên hoàn tất hoặc `metadata_override`.
       - Tự động lọc bỏ các khối khung cục bộ (`unit_only=True` hoặc `continuation_heading=True`) khi ghép vào bản tổng hợp để đề mục & mục lục tổng nối tiếp mạch lạc không trùng lặp.
       - Tính và trả về báo cáo kiểm toán ký tự: `content_chars_master`, `content_chars_units_sum`, `char_retention_ratio` (trên toàn bộ khối nội dung thực — bắt buộc đạt `1.0`, tức 100,0%, 0 thất thoát ký tự) và `raw_total_chars`.
4. Cập nhật `src/karius_academic_system/studio/cli.py`:
   - Thêm đầy đủ các lệnh: `rolling-audio` (`cuon-chieu-am-thanh`), `slice-unit` (`cat-don-vi`), `record-unit` (`ghi-nhan-don-vi`), `confirm-unit` (`xac-nhan-don-vi`), `split-unit` (`chia-don-vi`), `merge-units` (`gop-don-vi`), `merge-project` (`tong-hop-du-an`).
   - Đăng ký `standard_vn_12` trong các tham số `--preset` của CLI.

---

### Phần 2: Quy Trình Thực Thi Số Hóa Tệp Ghi Âm Bài Giảng (~118,9 phút)

1. **Chuẩn bị môi trường & công cụ**:
   - Cài `ffmpeg` qua `sudo apt-get update && sudo apt-get install -y ffmpeg` để chạy `silencedetect` chính xác trên toàn bộ 118,9 phút âm thanh.
   - Chạy kiểm thử đầy đủ cho toàn bộ nâng cấp KAS (`pytest`, `ruff`, `mypy src`, `packaging/sync_version.py --check`) trước khi bắt đầu số hóa.
2. **Phân tích cấu trúc & Lập kế hoạch đơn vị**:
   - Chạy `analyze_audio_file` trên `/tmp/source_audio.m4a` và khởi tạo `StudioProject` chế độ `rolling_audio` (~8 đơn vị, mỗi đơn vị ~15 phút, cắt đúng tại điểm im lặng tự nhiên).
   - Nghe đoạn mở đầu của Đơn vị 01 để xác định tên môn học/buổi học thực tế, sau đó tạo cấu trúc thư mục mới trong `Số hóa bài giảng/` trên Google Drive:
     - `<Ten_Thu_Muc_Moi>/`
       - `01_Don_Vi_Noi_Dung_DOCX/`
       - `02_Ban_Tong_Hop_Hoan_Chinh/`
       - `03_Ma_Nguon_Chuong_Trinh_Con/`
3. **Vòng lặp xử lý từng đơn vị (dừng xác nhận từng bước)**:
   - Với mỗi đơn vị `unit_XX` (`start_sec` → `end_sec`):
     1. Dùng `slice_unit_audio(..., max_subchunk_sec=240.0, output_format="aac")` cắt thành 4–5 tiểu đoạn ngắn (~3–4 phút, cắt đúng điểm im lặng).
     2. Nghe trực tiếp từng tiểu đoạn liên tiếp bằng công cụ đa phương thức, chép **nguyên văn 100%** mọi câu chữ (tiếng Việt + thuật ngữ ngoại ngữ nếu có + đánh dấu rõ `[HH:MM:SS]`, `Giảng viên:` / `Sinh viên (<Tên nếu nêu>):`), đặt phân cấp tiêu đề logic (`H1`/`H2`/`H3`) theo diễn biến thực tế buổi học. Nếu đơn vị tiếp nối chủ đề từ đơn vị trước, gắn thẻ `continuation_heading=True` cho tiêu đề nối tiếp và `unit_only=True` cho hộp thông tin đơn vị.
     3. Dựng `CanonicalDocument`, gọi `StudioProjectManager.record_unit_document(..., preserve_verbatim=True, upload_to_drive=True)` để xuất `.docx` chuẩn `standard_vn_12`, chạy `verify_docx()` + `audit_canonical_document()`, và tải tệp `.docx` riêng của đơn vị đó lên `01_Don_Vi_Noi_Dung_DOCX/` trên Google Drive.
     4. Báo cáo kết quả đơn vị (mốc thời gian, các đề mục chính, số ký tự, số từ, điểm QA, đường dẫn Google Drive) và **dừng chờ bạn xác nhận** trước khi tiếp tục đơn vị kế tiếp (hoặc chia nhỏ/gộp/hiệu chỉnh theo yêu cầu).
4. **Tổng hợp bản hoàn chỉnh & Đồng bộ KAS**:
   - Sau khi đơn vị cuối cùng hoàn tất, **chờ bạn xác nhận tổng hợp**.
   - Gọi `merge_project_documents(..., require_all_confirmed=True, add_unit_headings=False)` tạo bản `.docx` hoàn chỉnh duy nhất (kiểm toán tỷ lệ bảo toàn ký tự nội dung = 100%, đánh số đề mục & mục lục tự động toàn văn), tải lên `02_Ban_Tong_Hop_Hoan_Chinh/` và tải gói mã nguồn chương trình con lên `03_Ma_Nguon_Chuong_Trinh_Con/`.
   - Commit sạch sẽ các nâng cấp trên nhánh mới của `karius-academic-system` (và push nếu bạn muốn).

---

## 6. Phần Để Lại Cho Người Triển Khai (Left to Builder)

- Viết bộ unit/integration test chi tiết trong `tests/test_studio_rolling_audio_vn12.py` phủ đủ: đọc/cắt ADTS AAC thuần Python, trích `SpeechInterval` từ stderr `silencedetect`, kiểm chứng XML OOXML của preset `standard_vn_12` (font Times New Roman, màu `#000000`, cỡ 12pt, căn đều `both`, `word/numbering.xml`, mục lục đánh số tự động), lọc zero-width trong `normalize_v6_filename`, `preserve_verbatim=True` và sửa lỗi viết hoa giữa câu trên multi-run, vòng đời `create_rolling_audio_project` → `slice_unit_audio` → `record_unit_document` → `split_audio_unit` / `merge_units` (cả pending lẫn đã gỡ băng) → `confirm_unit` → `merge_project_documents` (kiểm toán `char_retention_ratio == 1.0`).
- Đặt tên nhánh git (ví dụ `feat/studio-rolling-audio-vn12`) và tổ chức thư mục làm việc tạm cục bộ (`/tmp/kas_lecture_work/`).
- Lựa chọn ngưỡng `silencedetect` (`-35dB` / `-40dB`, `d=0.8s..1.5s`) sao cho phát hiện được các điểm ngắt tự nhiên nhất trên băng ghi âm thực tế.

