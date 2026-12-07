# ADR-012: Chiến lược Vector Search trên SQLite (`sqlite-vec` vs Rust SIMD) & Vietnamese NFC RAG

- Status: Accepted (2026-12-07 — M7 PoC Verified: Candidate B Rust SIMD + Paged Scan + Document Centroids)
- Date: 2026-12-07
- Owners: KAS project
- Related ADRs: [ADR-004, ADR-005, ADR-010, ADR-013]

## Context
Kiểm kê M0 đối với [`ai/rag.py`](../../src/karius_academic_system/ai/rag.py) và [`store/sqlite_store.py`](../../src/karius_academic_system/store/sqlite_store.py) ghi nhận thực trạng truy hồi ngữ nghĩa (Hybrid RAG) của KAS v3.0:
- Hệ thống lưu vector nhúng trong cột `chunks.vector_f32` (BLOB `float32` little-endian đã chuẩn hóa L2, kích thước mặc định cục bộ `LOCAL_EMBED_DIM = 256` với model `local_vi_nfc:256` dùng blake2b signed feature hashing) kết hợp FTS5 (`chunks_fts`), bộ xếp hạng lại tiếng Việt chuẩn hóa NFC và Reciprocal Rank Fusion (`RRF k = 60`).
- Bảng ảo `chunks_vec0` (`sqlite-vec`) hiện ở chế độ tùy chọn (optional):
  - Không khả dụng trên Android Chaquopy và dễ bị chặn bởi Windows 11 Smart App Control (SAC) khi nạp extension rời chưa ký số.
  - Có lỗi rò rỉ dòng cũ trong `chunks_vec0` khi `upsert_doc_chunks()` cập nhật lại tài liệu.
- Tồn tại hai khiếm khuyết hiệu năng/đúng đắn khác trong v3.0:
  - Lệch tiền tố model `openai_compat:` và `openai:` gây kích hoạt re-embed toàn bộ kho ngoài ý muốn.
  - `model2vec` không được cache trong bộ nhớ và `find_related_documents()` tải toàn bộ văn bản của cả kho vào RAM.
- Kho người dùng mục tiêu đạt quy mô **20.000+ tài liệu / 200.000+ chunks**, cần tìm kiếm kết hợp bộ lọc (`branch`, `item_ids`, `tags`) trong ngân sách độ trễ tương tác `< 150 ms` trên cả Windows x64 và Android `arm64-v8a` (API 35, căn chỉnh trang 16 KB).

## Decision
1. **Giữ `chunks.vector_f32` (BLOB `float32` LE trong SQLite chuẩn) là nguồn chân lý duy nhất (Single Source of Truth) cho embeddings:**
   - Đảm bảo 100% dữ liệu embedding di trú từ KAS v3.0 (`ADR-010`) đọc được ngay không cần re-embed, và hoạt động không phụ thuộc extension đặc thù.
   - Bảng chỉ mục phụ (nếu dùng `sqlite-vec` hoặc chỉ mục trong bộ nhớ) luôn là **dữ liệu dẫn xuất tái tạo được**, không làm hỏng tính toàn vẹn khi chuyển nền tảng.
2. **Giữ cơ chế Hybrid Retrieval (FTS5 + Dense Vector + Vietnamese NFC Reranker + RRF `k = 60`):**
   - Chuẩn hóa định danh provider/model embedding dạng chuẩn (`provider:model:dim`, hợp nhất `openai` / `openai_compat` theo khóa chuẩn hóa) để triệt tiêu lỗi re-embed lặp.
   - Bổ sung bảng/cột centroid tài liệu được tính trước (`document_centroids`) để thay thế việc `find_related_documents()` nạp toàn bộ văn bản vào RAM.
   - Dọn sạch hoàn toàn các chunk/vector cũ theo `doc_uid` trong cùng transaction trước khi chèn chunk mới, chấm dứt rò rỉ chỉ mục.
3. **Thực hiện PoC & Benchmark bắt buộc tại M7 để chốt engine thực thi Vector Search giữa 3 phương án:**
   - **Ứng viên A — `sqlite-vec` tích hợp có ký số:** Biên dịch tĩnh hoặc đóng gói thư viện động đã ký Authenticode/MSIX (Windows) và căn chỉnh 16 KB ELF (Android `arm64-v8a` + `x86_64`), kiểm chứng hiệu năng truy vấn có lọc (`branch`/`item_ids`).
   - **Ứng viên B — Rust SIMD Vector Engine (`rust/kas_vector_engine` qua FFI của `ADR-013`):** Đọc trực tiếp BLOB `vector_f32` theo trang/phân đoạn, thực thi dot-product SIMD (AVX2/SSE4.2 trên Windows x64, NEON trên Android `arm64-v8a`) kèm bộ lọc `branch`/`item_ids` ngay trong bước quét và hỗ trợ tạo `local_vi_nfc:256` siêu nhanh bằng Rust (tương thích bit-level với blake2b feature hashing của v3.0).
   - **Ứng viên C — Dart thuần (baseline):** Quét `Float32List` trong background Isolate cho kho nhỏ (`< 20.000` chunks) làm chuẩn so sánh và fallback an toàn.
   - Tiêu chí chốt lựa chọn tại M7: (1) p95 latency trên tập 200.000 chunks × 256d và 768d có bộ lọc `< 150 ms` trên máy Android tầm trung & Windows x64; (2) RAM đỉnh `< 120 MB` trên Android; (3) tuân thủ 100% Windows SAC & Android 16 KB page alignment; (4) Recall@10 ≥ 99% so với brute-force chính xác.

## Alternatives
- **Chốt cứng `sqlite-vec` ngay từ M1 mà chưa đo:** Rủi ro cao về phân phối nhị phân 16 KB trên Android, tương thích `sqlite3_flutter_libs`, và hạn chế hiệu năng khi lọc theo `branch`/`item_ids` trên bảng ảo `vec0`.
- **Nhúng cơ sở dữ liệu vector rời (Qdrant, LanceDB, Milvus):** Vi phạm mô hình Single-File/Single-Writer SQLite (`ADR-005`), tăng mạnh kích thước APK/MSIX và phức tạp hóa backup/di trú (`ADR-010`).
- **Chỉ dùng FTS5 và bỏ dense vector:** Suy giảm chất lượng truy hồi ngữ nghĩa đa ngôn ngữ và tài liệu học thuật đồng nghĩa (Việt–Anh).

## Consequences
- **Tích cực:** Không bị khóa sớm vào extension rủi ro trước khi có số đo thực tế; bảo toàn 100% embeddings `vector_f32` từ v3.0; giải quyết triệt để lỗi OOM `find_related_documents`, rò rỉ `chunks_vec0`, và lệch prefix `openai_compat:`.
- **Tiêu cực / Trade-offs:** Cần dành thời gian chạy benchmark so sánh ở đầu M7 trước khi khóa implementation cuối cùng cho lớp vector index.

## Risks
- **Thay đổi phân phối điểm tương đồng giữa `local_vi_nfc:256` bản Python và Dart/Rust:** *Giảm thiểu:* Xuất bộ golden vectors (100 đoạn văn tiếng Việt có dấu tổ hợp NFD/NFC, thuật ngữ học thuật, công thức) từ `ai/rag.py` và kiểm chứng sai số tuyệt đối `< 1e-6`.
- **Embedding chiều cao (1536d/3072d từ provider ngoài) làm phình dung lượng DB:** *Giảm thiểu:* Hỗ trợ tùy chọn lưu lượng tử hóa (int8 scalar quantization cho chỉ mục phụ nếu cần) và cho phép loại trừ vector dẫn xuất khi tạo gói backup nhẹ.

## Validation Plan
- **M7:**
  - Chạy benchmark định lượng A vs B vs C trên bộ dữ liệu chuẩn 50k và 200k chunks (Windows x64 + Android `arm64-v8a` / emulator `x86_64`), ghi nhận p50/p95 latency, peak RSS, binary size và Recall@10.
  - Kiểm thử tương đương `local_vi_nfc:256` + RRF `k=60` trên bộ golden Vietnamese NFC fixtures.
  - Kiểm thử cập nhật/xóa tài liệu lặp lại 100 lần xác nhận 0 dòng mồ côi trong chỉ mục vector và `chunks_fts`.

## Rollback / Revisit Conditions
- Nếu cả `sqlite-vec` và Rust SIMD đều gặp rào cản đóng gói trên một mục tiêu cụ thể, Dart `Float32List` Isolate (ứng viên C) kết hợp lọc trước bằng FTS5 + centroid tài liệu vẫn đảm bảo hoạt động 100% mà không mất chức năng tìm kiếm ngữ nghĩa.

## M7 PoC Measured Outcome (2026-12-07)
- Báo cáo đầy đủ: [`docs/migration/M7_VECTOR_SEARCH_POC_REPORT.md`](../migration/M7_VECTOR_SEARCH_POC_REPORT.md).
- **Khuyến nghị chốt: Ứng viên B (Rust SIMD `kas_vector_engine` + quét phân trang `scanPageSize = 4096` + `document_centroids`)**, giữ Ứng viên C (`DartVectorEngine`) làm fallback tự động:
  - `50k × 256d`: Rust SIMD p95 **6.96 ms** vs Dart p95 **41.33 ms** (**5.82×**).
  - `200k × 256d`: Rust SIMD p95 **26.74 ms** (PASS `< 150 ms`) vs Dart p95 **157.05 ms** (FAIL) (**6.52×**).
  - `200k × 768d`: Rust SIMD p95 **79.68 ms** (PASS `< 150 ms`) vs Dart p95 **476.75 ms** (FAIL) (**6.93×**).
  - Recall@10 = **100.0%**, sai số tối đa vs Python `local_tfidf_embed` = **`1.728e-08`** (`< 1e-6`), `libkas_ffi.so` = `2.2 MB` đạt chuẩn 16 KB ELF (`0x4000`).

