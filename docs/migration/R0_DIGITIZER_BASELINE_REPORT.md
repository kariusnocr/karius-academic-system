# Báo Cáo Baseline Thực Nghiệm Mốc R0 — KAS Digitizer Studio (`KAS-VN-DocBench v1.0`)

> **Ngày đo:** 2026-12-14 · **Tham chiếu:** [ADR-016](../adr/ADR-016-digitizer-ssot-multichannel-and-self-evolution.md) · **Harness:** [benchmarks/kas_vn_docbench/run_benchmark.py](../../benchmarks/kas_vn_docbench/run_benchmark.py)  
> **Môi trường đo:** Linux x64, Python 3.12.16, Dart 3.14.0, Poppler 24.02.0 (`pdfinfo`/`pdftotext`/`pdftoppm`), Tesseract 5.3.4 (`vie+eng`), FFprobe 6.1.1.  
> **Chính sách bảo mật:** Không lưu bất kỳ ID thư mục/tệp cá nhân, đường dẫn cục bộ hay tệp nhị phân có bản quyền nào trong kho Git (`AGENTS.md` Mục 3 #6).

---

## 1. Kết Quả Bộ Kiểm Chuẩn Tự Động Ngoại Tuyến (`KAS-VN-DocBench-Synthetic-v1.0`)

| Nhóm kiểm thử | Số ca | Đạt | Ghi chú xác minh |
| :--- | :---: | :---: | :--- |
| **A — Sách/Scan tiếng Việt NFC & Chống tóm tắt ngầm** | 2 | **2/2** | `FPR = 1.0` với nguyên văn; bắt thành công ca tóm tắt ngầm (`omission_suspected = true`) |
| **B — Chép tay làm sạch nhiễu** | 1 | **1/1** | Bảo toàn đủ 3 giai đoạn (`FPR >= 0.98`) |
| **C — Toán học & Bảo toàn số liệu** | 1 | **1/1** | Bắt thành công ca mất tham số toán (`missing_numbers`) |
| **D — Dự toán Token & Chọn chế độ Agent** | 2 | **2/2** | Tự chọn `single_agent` (1 trang) vs `orchestrator_workers` (220 trang) |
| **E — Phòng thủ Indirect Prompt Injection (IPI)** | 3 | **3/3** | Phát hiện cả IPI tiếng Anh & tiếng Việt; 0 báo động giả trên trích dẫn học thuật sạch |
| **Tổng cộng** | **9** | **9/9 (100%)** | **PASS — Cổng CI ngoại tuyến đã sẵn sàng cho vòng tự hoàn thiện A/B** |

---

## 2. Kết Quả Đo Baseline Thực Nghiệm Trên Kho `Mẫu Thử` Thực Tế (7 Tệp Đại Diện + Kho Bài Giảng Audio)

*Lưu ý: Ngoài 7 tệp PDF/DOCX phân tích sâu bên dưới, kho mẫu thực tế còn gồm 2 thư mục bài giảng chứa các bản ghi âm MP3 dung lượng lớn **135,5 MB – 200,8 MB / buổi** (tương ứng thời lượng nhiều giờ học), kèm bản gỡ băng phân đơn vị 5 phần.*

| Mã mẫu (ẩn danh đường dẫn) | Loại | Dung lượng | Trang / Đoạn | Lớp văn bản (10 tr đầu) | Trạng thái Scan | Tỷ lệ dấu Việt (`vi_ratio`) | Thử nghiệm Tesseract `vie+eng` (2 trang đầu) | Dự toán `Normal` (Units / Chế độ / Tokens) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- | :--- |
| **S1 — Sách Lịch Sử (Các Triều Đại VN)** | PDF | 3,88 MB | **396 trang** | 0 ký tự (0/tr) | **Scan 100%** | 0,000 (trước OCR) → 0,245 (sau OCR) | 4,11 s/trang (`87` ký tự bìa/mở đầu) | **40 units** · `orchestrator_workers` · ~431k tokens |
| **S2 — Sách Lịch Sử (Việt Nam Sử Lược)** | PDF | 2,05 MB | **723 trang** | 10.335 ký tự (1.033/tr) | PDF có Text Layer | **0,2985** (sạch) | 1,99 s/trang · vs text layer: **CER 18,4% / WER 46,7% / FPR 81,6%** | **64 units** · `orchestrator_workers` · ~782k tokens |
| **S3 — Đề Thi Thử Toán (Đề 03)** | PDF | 0,80 MB | 6 trang | 9.339 ký tự (1.556/tr) | PDF có Text Layer + Công thức | **0,2726** | **19,67 s/trang** · vs text layer: **CER 46,6% / WER 71,6% / FPR 52,5%** | **2 units** · `orchestrator_workers` · ~13k tokens |
| **S4 — Takenote 2 (Ghi chú trực quan/tay)** | PDF | 2,60 MB | 4 trang | 0 ký tự (0/tr) | **Ảnh/Chép tay** | **0,0698** (sau OCR — rất thấp!) | **15,44 s/trang** (`943` ký tự, mất dấu nặng) | **1 unit** · `single_agent` · ~9,3k tokens |
| **S5 — Takenote 1 (Ghi chú trực quan/tay)** | PDF | 3,15 MB | 4 trang | 0 ký tự (0/tr) | **Ảnh/Chép tay** | **0,1028** (sau OCR — rất thấp!) | **19,41 s/trang** (`781` ký tự, mất dấu nặng) | **1 unit** · `single_agent` · ~9,0k tokens |
| **S6 — Bản Gỡ Băng Chuẩn Triết Học B1** | DOCX | 0,08 MB | 336 đoạn · 7 bảng | **109.973 ký tự** | Văn bản chuẩn (Times New Roman) | **0,2988** | N/A (OOXML gốc) | **5 units** · `orchestrator_workers` · ~117,8k tokens |
| **S7 — Bộ 100 Đề Toán Bắc Trung Nam P1** | PDF | 20,08 MB | **322 trang** | 13.391 ký tự (1.339/tr) | PDF có Text Layer + Hình/Toán dày | **0,2658** | 4,60 s/trang · vs text layer (bìa/đồ họa): **CER 95,9% / FPR 0,6%** | **33 units** · `orchestrator_workers` · ~452,5k tokens |

---

## 3. Năm Phát Hiện R&D Then Chốt Từ Số Liệu Baseline (Chứng Minh Kiến Trúc R1–R4)

1. **Chứng minh giá trị bắt buộc của Tầng 0 (`pdfrx` Text Layer + Chuyển mã) trước khi gọi OCR:**
   - Các PDF học thuật có text layer sạch (`S2`, `S3`, `S7`) trích xuất 10 trang chỉ mất **43–163 ms** với `vi_diacritic_ratio = 0,266–0,299`. Trong khi đó, chạy Tesseract mù quáng lên `S3` (đề Toán) tốn **19,7 giây/trang** và rơi xuống **CER 46,6% / FPR 52,5%** do vỡ ký hiệu toán học; trên bìa/đồ họa `S7` rơi xuống **FPR 0,6%**.
   - *Hành động ở R1–R2:* Luôn ưu tiên trích text layer (Tầng 0) cho văn bản số và chỉ cắt vùng công thức/hình vẽ toán học đẩy sang Vision-LLM/LaTeX OCR.
2. **Chứng minh định lượng cho ngưỡng leo thang VLM ở ghi chú trực quan / chữ viết tay (`S4`, `S5`):**
   - Văn bản tiếng Việt chuẩn có tỷ lệ ký tự có dấu ổn định quanh **0,27–0,30** (`S2 = 0,2985`, `S6 = 0,2988`).
   - Trên hai bản `takenote` (`S4`, `S5`), Tesseract cục bộ tụt xuống **0,0698–0,1028** và tốn 15–19 giây/trang.
   - *Hành động ở R2:* Thiết lập luật **Confidence-Gated Escalation** rõ ràng — bất kỳ trang ảnh nào có `ocr_vi_diacritic_ratio < 0.16` hoặc `avg_confidence < 0.78` sẽ tự động được đề xuất leo thang sang **Vision-LLM HTR** (qua `EgressGuard` opt-in).
3. **Kiểm chứng độ khớp của `TokenBudgetEstimator` với thực tế tổ chức tài liệu:**
   - Trên `S6` (109.973 ký tự từ buổi giảng Triết học ~166,6 MB MP3), bộ dự toán tất định đề xuất **5 đơn vị nội dung (`orchestrator_workers`)** — khớp chính xác **5/5** với cách chủ dự án đã chia thực tế trong thư mục `[01] CẤU PHẦN BÀI GIẢNG` (`Đơn Vị 1` .. `Đơn Vị 5`).
4. **Quy mô tải thực tế đòi hỏi Checkpoint/Resume & Streaming bắt buộc:**
   - Tải thực tế gồm sách **322–723 trang** (`S1`, `S2`, `S7` — tương đương 33–64 đơn vị) và tệp âm thanh **135–201 MB** (nhiều giờ giảng). Không thể xử lý trong một lượt gọi đơn lẻ hay nạp toàn bộ vào RAM.
   - *Hành động ở R1 & R3:* Nối thật JSON-RPC v2 streaming progress + `workflow_checkpoint.json` trên từng đơn vị `01_units/unit_XX.ir.json` và dùng FFmpeg + Silero VAD cắt phân đoạn âm thanh theo luồng.
5. **Khoảng trống hiện tại của Worker & Môi trường mặc định:**
   - Kiểm kê `detect_all_engines()` xác nhận khi chưa cài phụ trợ ngoài, đường đi mặc định Python rơi về `pure_fallback` / `unavailable` (ASR), còn [scripts/kas_digitizer_worker.py](../../scripts/kas_digitizer_worker.py) mới là stub. Đây là mục tiêu trọng tâm số 1 cần xử lý ngay ở **Mốc R1**.

---

## 4. Trạng Thái Cổng Chất Lượng Mốc R0

- [x] **G1 — Design:** [ADR-016](../adr/ADR-016-digitizer-ssot-multichannel-and-self-evolution.md) đã soạn thảo và đăng ký vào [docs/adr/README.md](../adr/README.md).
- [x] **SSOT 4 Kênh & Bản quyền:** `digitizer_ssot/` (v1.2.0, `Apache-2.0`) biên dịch & xác minh thành công cả 4 kênh qua [kas_dist_compiler.py](../../digitizer_ssot/compiler/kas_dist_compiler.py).
- [x] **Canonical IR v2.2.0:** Đồng bộ hai chiều giữa Dart (`packages/kas_digitizer`) và Python (`studio/core/ir_v22.py`) kèm roundtrip tests trên golden examples.
- [x] **IPLCP & Self-Evolution:** Triển khai [kas_project_bootstrap.py](../../digitizer_ssot/subprograms_core/kas_project_bootstrap.py), `SnapshotRedactor`, 4-Tier `EvolutionPacket` và `evolution_store/`.
- [x] **Benchmark Baseline:** Hoàn tất `KAS-VN-DocBench v1.0` (9/9 synthetic pass + 7 mẫu thực tế đã đo định lượng).
