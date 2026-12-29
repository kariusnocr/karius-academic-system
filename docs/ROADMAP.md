# Định Hướng Phát Triển Chiến Lược: Karius Academic System (`KAS v1.1 -> v2.0`)

> **Trạng thái:** Tài liệu định hướng chính thức của kho `kariusnocr/karius-academic-system` (chu kỳ 12–18 tháng kể từ nền tảng khởi nguyên **`KAS v1.0.0` Genesis**).  
> **Tài liệu nền tảng liên quan:** [`KAS_ARCHITECTURE.md`](architecture/KAS_ARCHITECTURE.md) · [`ADR-001`..`ADR-006`](adr/README.md) · [`AGENTS.md`](../AGENTS.md) · [`DEVELOPER_GUIDE.md`](DEVELOPER_GUIDE.md)

---

## 1. Tầm Nhìn, Định Vị & Nhóm Người Dùng Mục Tiêu

### 1.1. Tầm Nhìn Sản Phẩm
Xây dựng **Karius Academic System (`KAS`)** trở thành **nền tảng tri thức học thuật Local-First, 100% thuần Python, AI-Platform-First chuẩn tham chiếu** cho cả lĩnh vực **Khoa học Tự nhiên / Kỹ thuật (STEM)** lẫn **Khoa học Xã hội & Nhân văn** — nơi toàn bộ vòng đời học thuật (*lưu trữ CSDL -> số hóa & chuẩn hóa -> xử lý công thức/bài giảng/đa ngôn ngữ/phương tiện -> liên kết đồ thị suy luận -> tích lũy kinh nghiệm dài hạn*) vận hành gọn nhẹ, minh bạch, tuyệt đối thuộc quyền sở hữu của người dùng và kết nối tức thì với mọi trợ lý AI qua chuẩn **MCP `2026+`**.

### 1.2. Bản Đồ Giá Trị Theo 4 Nhóm Người Dùng Trọng Tâm

| Nhóm người dùng | Nhu cầu cốt lõi | Điểm chạm chính trong KAS (`v1.0 -> v2.0`) |
| --- | --- | --- |
| **1. Nghiên cứu sinh & Học giả STEM** | Đọc/xuất tài liệu nhiều công thức Toán–Lý–Hóa (Word OMML, LaTeX, PDF scan), quản lý trích dẫn Zotero/OpenAlex, lập bảng APA 7th và biểu đồ khoa học tái lập được. | Trụ cột 2 (`formulas.py`, `Granite-Docling V2`/`UniMERNet`, `studio/visuals/`) + Trụ cột 3 (`citations.py`, HippoRAG 2 `kg_triples`). |
| **2. Nhà nghiên cứu Nhân văn & Đa ngôn ngữ** | Bảo toàn tuyệt đối dấu tiếng Việt NFC, chữ cổ/IPA/16 hệ chữ, dịch thuật song ngữ nhất quán thuật ngữ chuyên ngành, chú thích & đọc sâu trên hàng nghìn tài liệu. | Trụ cột 2 (`multilingual.py`, `translator.py` + `AcademicGlossary` + `translation_memory`) + Trụ cột 1 (`schema_v1` FTS5 16 hệ chữ). |
| **3. Giảng viên & Sinh viên Học thuật** | Gỡ băng bài giảng tiếng Việt chính xác (không ảo giác, không lật diễn giả), khớp nội dung nói với slide bài giảng, tạo sơ đồ tư duy/dòng thời gian và ghi chú liên kết. | Trụ cột 2 (`transcriber.py` `large-v3-turbo` + Silero VAD + Slide-to-Transcript Alignment, `diagrams.py`) + Trụ cột 3 (Auto-Linking, MOC). |
| **4. Nhà phát triển & Nhóm dùng AI Agent** | Làm việc trực tiếp trên Antigravity, Claude Code, Codex, Cursor, Gemini CLI với ngữ cảnh tối ưu token, bảo mật 3 lớp không RCE, và trí nhớ kinh nghiệm tích lũy xuyên thiết bị. | Giao tiếp MCP `2026+` (Progressive Discovery, Sampling, Elicitation, MCP Apps Sidecars) + **Kho Kinh nghiệm Tích lũy** (`ops/experience_store.py` + Merkle Sync). |

---

## 2. Hiện Trạng Đo Lường `KAS v1.0.0` Genesis & Khoảng Trống Chiến Lược

Số liệu kiểm toán thực tế trên nhánh `main` tại thời điểm phát hành **`KAS v1.0.0`**:

| Chỉ số nền tảng | Giá trị đo thực tế (`v1.0.0`) | Dư địa nâng cấp trọng tâm cho `v1.1 -> v2.0` |
| --- | --- | --- |
| **Quy mô mã nguồn lõi (`src/`)** | `156` tệp · `50,755 LOC` · `0` TODO · lớn nhất `714 LOC` (`<= 850` trần CI) | Siết trần xuống `<= 700 LOC` (`v1.2`) -> `<= 600 LOC` (`v2.0`); tách sạch `251` tham chiếu `sc.<CONSTANT>` còn lại sang `core/constants.py` + `100% VaultContext` DI. |
| **Chất lượng tĩnh & Hiệu năng** | `0` lỗi Ruff (`E,F,W,I,B,UP,SIM,PERF,PIE,C901 <= 18`), `0` lỗi Mypy (`167` tệp), `0` vi phạm AST 7-Layer DAG, khởi động lạnh `1.39 ms` | Siết `CC <= 15` (`v1.2`) -> `CC <= 12` (`v2.0`); thêm property-based fuzzing (`hypothesis`) cho `formulas`, `redaction`, `mcp_security`; phát hành chuẩn lên **PyPI** (`pip`/`uvx`). |
| **Kiểm thử & Benchmark** | `279/279` pytest xanh (Linux 3.11–3.13 + Windows 3.12); `KAS-VN-DocBench` `24/24` tổng hợp; `rag_scale_bench` `10k` (`MRR@10 = 1.0`) | Mở rộng `KAS-VN-DocBench` sang kho mẫu STEM/Nhân văn thực tế (đo CER/WER/TEDS/OMML fidelity); mở rộng `rag_scale_bench` tới `100k` đoạn với lượng tử hóa `sqlite-vec`. |
| **Kho, Số hóa & Công thức** | SQLite WAL `schema_v1`, O(1) delta Explorer, đọc/xuất Word OMML + HTML5 MathML + `\ce{}`/SI/NFC-Safe, IR Translator, APA 7th / SVG+Mermaid / 5 Charts, `faster-whisper` VAD | Cầu nối đọc `zotero.sqlite`; OMML nâng cao (`align`, `cases`, Dirac bra-ket, `\eqref`); adapter tùy chọn `Granite-Docling V2` & `UniMERNet`; `translation_memory` SQLite; khớp slide bài giảng `[HH:MM:SS]`. |
| **Đồ thị Tri thức & MCP `2026`** | Auto-Linking 5 luồng, `KG_RELATION_WEIGHTS` thống nhất, SQLite PPR, `53` MCP tools + `7` resources + `6` prompts, 2 plugin chính thức (`2,925 LOC`) | Bảng thực thể–quan hệ `kg_triples` (HippoRAG 2 đa bước); làm giàu mạng trích dẫn OpenAlex/CrossRef; bộ xếp hạng lại tương tác muộn; MCP Sampling, Elicitation & 4 MCP Apps Sidecars; đồng bộ Merkle-DAG đa thiết bị. |
| **Kho Kinh nghiệm Tích lũy** | `ops/experience_store.py` 5 phân mục MD+YAML, cache FTS5 cục bộ, Zero-Leak Gate, đồng bộ `.conflict`, Resource `kas://experience/lessons` | Chưng cất tự động từ review/benchmark -> đề xuất Playbook có phê duyệt người dùng; chấm điểm độ tin cậy & chống nhiễm độc (`Evo-Memory`); đồng bộ Merkle O(log N); Resource động theo chủ đề. |

---

## 3. Bốn Xu Thế Công Nghệ SOTA 2025–2026 & Nguyên Tắc Tiếp Thu

KAS đón đầu 4 xu thế trọng yếu mà **không đánh đổi** bản chất 100% Pure-Python, nhẹ, ngoại tuyến và Zero-AGPL/GPL:

1. **Single-File Local-First GraphRAG (`SQLite + sqlite-vec + HippoRAG 2`):** Hợp nhất toàn văn FTS5, vector `vec0` lượng tử hóa và đồ thị bộ ba thực thể `kg_triples` (PPR đa bước) trong **1 tệp SQLite duy nhất**, tránh hoàn toàn chi phí vận hành cụm Graph DB / Vector DB rời.
2. **Mô Hình Tài Liệu Chuyên Biệt Giấy Phép Mở (`Granite-Docling V2`, `UniMERNet`, `Whisper large-v3-turbo`):** Chỉ tích hợp dưới dạng **optional adapter nạp lười (lazy import)** thuộc giấy phép **MIT / Apache-2.0 / BSD**, giúp người dùng có GPU/máy mạnh đạt độ chính xác số hóa đỉnh cao trong khi bản cài chuẩn vẫn siêu nhẹ và chạy thuần CPU.
3. **Giao Thức MCP `2026+` Hai Chiều (`Progressive Discovery`, `Sampling`, `Elicitation`, `MCP Apps`, `OAuth 2.1`):** Chuyển từ gọi công cụ 1 chiều sang tương tác 2 chiều an toàn: tiết kiệm `-95%` token ngữ cảnh khởi động, xác nhận trực quan thao tác ghi, và hiển thị trực quan ngay trong IDE/Chat AI qua **MCP Apps Read-Only Sidecar** mà không cần tái dựng ứng dụng desktop/Web SPA riêng.
4. **Trí Nhớ Thủ Tục–Tình Tiết Tự Tiến Hóa (`Evo-Memory`) & Đồng Bộ Merkle Local-First:** Biến mọi lỗi đã khắc phục, từ điển OCR/thuật ngữ và mốc hiệu năng thành tài sản tích lũy có kiểm soát chất lượng (Regret Reduction Rate, Poisoning Guard) và đồng bộ đa thiết bị không cần máy chủ tập trung.

---

## 4. Lộ Trình Tiến Hóa 4 Chặng & Ma Trận Tương Thích Ngược

### 4.1. Sơ Đồ Lộ Trình (`v1.0.0 -> v2.0.0`, 12–18 Tháng)

```mermaid
flowchart LR
    V10["v1.0.0 Genesis (Hien tai: 3 Tru cot + 7-Layer DAG + OMML + Translator + Visuals + Experience Store)"]
    V11["v1.1.0 · Thang 1-2 (0 mutable sc.* + PyPI/uvx + Zotero Bridge + Whisper turbo + MCP Sampling/Elicitation + Fuzzing)"]
    V12["v1.2.0 · Thang 3-5 (OMML+ + Granite-Docling/UniMERNet + Translation Memory + Slide-Audio Align + OpenAlex + DocBench Real + CC<=15)"]
    V13["v1.3.0 · Thang 6-10 (HippoRAG 2 kg_triples + Late-Interaction Rerank + Merkle-DAG Sync + Evo-Memory + Obsidian Bases/Canvas)"]
    V20["v2.0.0 · Thang 12-18 (4 Read-Only MCP Apps Sidecars + OAuth 2.1 Team Gateway + Plugin API v2.2 + CC<=12 / <=600L)"]

    V10 --> V11 --> V12 --> V13 --> V20
```

### 4.2. Ma Trận Tiến Hóa Hợp Đồng & Tương Thích Ngược (Zero-Breaking Guarantee)

Mọi bản nâng cấp từ `v1.0.0` đến `v2.0.0` tuân thủ nghiêm nguyên tắc **không phá hủy dữ liệu kho người dùng (`kas.db`) và tệp kinh nghiệm Markdown**:

| Hợp đồng | `v1.0.0` (Hiện tại) | `v1.1.0` | `v1.2.0` | `v1.3.0` | `v2.0.0` |
| --- | --- | --- | --- | --- | --- |
| **SQLite Schema (`kas.db`)** | `schema_v1` (tương thích v1..v10) | Không đổi DDL (tối ưu query/DI) | Thêm bảng mở rộng `translation_memory`, `citation_edges` (additive) | Thêm bảng `kg_triples`, `merkle_state` (additive, `auto_upgrade` tự sao lưu) | Hợp nhất `schema_v2` (tự động nâng cấp không mất dữ liệu từ `v1.x`) |
| **Canonical IR (`digitizer_ssot`)** | `IR 1.0.0` | `IR 1.0.0` (tương thích 100%) | `IR 1.1.0` (thêm trường tùy chọn `equation_label`, `slide_ref`, `tm_hit`) | `IR 1.2.0` (thêm `extracted_triples` tùy chọn) | `IR 2.0.0` (giữ bộ đọc tương thích `IR 1.x`) |
| **Plugin API (`kas.plugins`)** | `v2.1` (8 hooks) | `v2.1` (8 hooks + SDK template) | `v2.1` (8 hooks) | `v2.1` (8 hooks) | `v2.2` (+hook tùy chọn `register_mcp_apps`, tương thích plugin `v2.1`) |
| **Giao thức MCP** | `2026-07-28` (`53` tools) | `+Progressive default opt`, `+Sampling`, `+Elicitation` | `+OpenAlex/TM actions` (giữ gọn `<= 55` tools) | `+kas://experience/context` dynamic resource | `+4 MCP Apps Sidecars`, `+OAuth 2.1 opt-in` |
| **Chuẩn Mã Nguồn CI** | `LOC <= 850`, `CC <= 18` | `0` mutable `sc.*`, `LOC <= 700` | `LOC <= 700`, `CC <= 15` | `LOC <= 650`, `CC <= 15` | `LOC <= 600`, `CC <= 12`, coverage `>= 85%` |

---

## 5. Định Hướng Chi Tiết Theo 6 Trục Chiến Lược

### Trục 1 — Trụ Cột 1: Kho Dữ Liệu SQLite-First, Cầu Nối Hệ Sinh Thái & Đồng Bộ Merkle
1. **Xóa triệt để `251` tham chiếu `sc.*` (`v1.1.0`):** Chuyển toàn bộ hằng số bất biến (`FOLDER_MIME`, `SHORTCUT_MIME`, `GOOGLE_NATIVE_MIMES`, cấu trúc thư mục V7) sang `core/constants.py`; mọi thao tác kho trong `ops/` và `cli/` nhận `VaultContext` tường minh -> loại bỏ hoàn toàn rủi ro tranh chấp trạng thái khi làm việc đồng thời trên nhiều kho.
2. **Cầu nối Zotero cục bộ (`v1.1.0` — `ops/zotero_bridge.py`):** Đọc chỉ-đọc (`sqlite3` chế độ `immutable=1`) từ `zotero.sqlite` cục bộ, ánh xạ mượt mục thư mục, DOI, thẻ, bộ sưu tập và tệp PDF đính kèm sang kho KAS mà không gây xung đột khóa khi Zotero đang chạy.
3. **Năng lực chịu tải `100,000` đoạn (`v1.2.0`):** Tối ưu `store/search_repo.py` và `ai/rag/embedder.py` hỗ trợ vector lượng tử hóa `int8` / binary trên `sqlite-vec`, giữ độ trễ tìm kiếm đa chiều + hybrid p95 `< 25 ms` trên 50.000 tệp / 100.000 đoạn.
4. **Đồng bộ Merkle-DAG thuần Python (`v1.3.0` — `ops/merkle_sync.py`):** Xây dựng cây băm SHA-256 phân cấp cho siêu dữ liệu kho (tags, annotations, notes, collections) và Kho Kinh nghiệm -> đồng bộ gia tăng O(log N) qua `drive_factory.py` (Google Drive / WebDAV / S3 / R2 / rclone) hoặc thư mục cloud OS, chống ghi đè mất dữ liệu bằng bản `.conflict`.

### Trục 2 — Trụ Cột 2: Độ Chính Xác Khoa Học Cấp Ấn Phẩm
1. **Công thức Toán–Lý–Hóa Thế hệ 2 (`v1.2.0` — `studio/core/formulas.py`):**
   - Mở rộng trình biên dịch OMML/MathML thuần Python cho hệ phương trình nhiều dòng (`\begin{align}`, `\begin{cases}`), ký hiệu lượng tử Dirac (`\langle \psi | \hat{H} | \phi \rangle`), tensor chỉ số hỗn hợp, nhãn & tham chiếu chéo phương trình (`\label`/`\eqref` -> bookmark thật trên Word/HTML).
   - Bổ sung kiểm tra thứ nguyên đơn vị SI cơ bản và cân bằng phương trình hóa học tùy chọn qua `sympy` (BSD-3).
   - Thêm 2 adapter OCR/Layout tùy chọn giấy phép mở: **`Granite-Docling V2`** (Apache-2.0/MIT) cho bố cục học thuật phức tạp và **`UniMERNet`** (MIT/Apache-2.0) cho ảnh công thức scan/viết tay khó.
2. **Nâng cấp `KAS-VN-DocBench` thành Bộ Chuẩn Thực Tế (`v1.2.0`):**
   - Bổ sung tập dữ liệu đối chiếu chuẩn (ground truth) gồm trang PDF học thuật tiếng Việt & song ngữ STEM/Nhân văn thật (không dính bản quyền), tự động đo 6 chỉ số: **CER/WER (NFC)**, **FPR**, **TEDS (bảng biểu)**, **OMML Round-Trip Fidelity**, **Formula Lock Integrity** và **Glossary Compliance Rate**.
3. **Dịch thuật Đa ngôn ngữ có Bộ Nhớ Dịch Thuật (`v1.2.0` — `studio/core/translator.py`):**
   - Bổ sung bảng `translation_memory` trong SQLite lưu theo `(source_sha256, src_lang, dst_lang, glossary_hash)` giúp tái dùng tức thì O(1) các đoạn đã duyệt khi dịch tài liệu chỉnh sửa nhiều phiên bản.
   - Bổ sung cửa sổ ngữ cảnh thuật ngữ liên đoạn (cross-paragraph terminology window) để nhất quán ký hiệu & thuật ngữ suốt toàn bộ luận văn/sách.
4. **Gỡ băng Bài giảng Thế hệ 2 (`v1.1.0`–`v1.2.0` — `studio/audio/transcriber.py`):**
   - Hỗ trợ preset **`faster-whisper` `large-v3-turbo` INT8** tối ưu tốc độ & chất lượng tiếng Việt học thuật.
   - Bổ sung tùy chọn phân tách diễn giả thần kinh (`pyannote.audio` / speaker-embedding clustering) cho hội thảo đa diễn giả (`lecture_mode=False`).
   - Xây dựng bộ **Khớp Slide với Bài giảng (`Slide-to-Transcript Alignment`)**: căn chỉnh nội dung slide PDF/PPTX theo mốc `[HH:MM:SS]` trong `media_segments` để xuất biên bản học thuật có tiêu đề & hình slide gắn đúng đoạn giảng.
5. **Phương tiện Học thuật Mở rộng (`v1.2.0`–`v1.3.0` — `studio/visuals/`):**
   - Bổ sung 3 loại sơ đồ SVG+Mermaid (`sequenceDiagram`, `erDiagram`, `gantt`) và 4 biểu đồ khoa học thuần SVG+PNG (`box_plot`, `error_bar`, `stacked_bar`, `forest_plot` cho tổng hợp phân tích gộp).

### Trục 3 — Trụ Cột 3: Đồ Thị Suy Luận Đa Bước (HippoRAG 2) & Hệ Sinh Thái Tri Thức
1. **Đồ thị Thực thể–Quan hệ `kg_triples` kiểu HippoRAG 2 (`v1.3.0`):**
   - Trích xuất bộ ba `(head_entity, relation, tail_entity, provenance)` cho định lý, phương pháp, bộ dữ liệu, khái niệm qua Host AI (MCP Sampling) hoặc Ollama cục bộ, lưu trực tiếp trong SQLite.
   - Chạy Personalized PageRank (PPR) hợp nhất trên cả 2 tầng (**Tầng Tài liệu/Trích dẫn/Highlight** + **Tầng Thực thể/Khái niệm**) để truy hồi suy luận đa bước xuyên nhiều tài liệu không trùng từ khóa trực tiếp.
2. **Làm giàu Mạng Trích dẫn Cục Bộ (`v1.2.0` — `ops/citations.py`):**
   - Bổ sung đồng bộ tùy chọn (opt-in) từ **OpenAlex / CrossRef / Semantic Scholar** vào bảng `citation_edges`: dựng đồ thị `cited_by` / `references`, phát hiện cụm đồng trích dẫn (co-citation), chỉ ra bài báo nền tảng bị thiếu trong kho, và tự động xuất **Ma trận Tổng quan Tài liệu (Literature Matrix)** sang `studio/visuals/tables.py`.
3. **Truy hồi Tương tác Muộn & Tương thích Obsidian (`v1.3.0`):**
   - Thêm bộ xếp hạng lại chính xác cao ở mức token/cụm công thức (late-interaction reranker tùy chọn) cho truy vấn STEM & thuật ngữ song ngữ.
   - Hỗ trợ đồng bộ 2 chiều sạch với **Obsidian Bases (`.base`)** và **Obsidian JSON Canvas (`.canvas`)**.

### Trục 4 — Giao Thức MCP `2026+` & Trải Nghiệm Trực Quan Không RCE
1. **Progressive Discovery, Elicitation & Sampling (`v1.1.0`):**
   - Cho phép bật `--discovery progressive` (`~600` tokens khởi động, `-95%`) ngay trong `kas-connect` cho các nền tảng hỗ trợ.
   - Triển khai **MCP Elicitation** cho thao tác ghi nhạy cảm (cách ly trùng lặp hàng loạt, đổi tên hàng loạt, giải quyết xung đột đồng bộ).
   - Triển khai **MCP Sampling** có trần ngân sách token để máy chủ ủy quyền trực tiếp cho Host AI thực hiện dịch thuật IR, kiểm định OCR diff-only và trích xuất `kg_triples` trong một lượt gọi duy nhất.
2. **Bốn MCP Apps Sidecar Tương Tác Read-Only (`v2.0.0`):**
   - Giao diện HTML/SVG/JS tĩnh thuần (0 build toolchain, 0 backend exec, CSP chặt, phòng thủ XSS) nhúng trực tiếp trong sidecar của Antigravity / Claude / Cursor:
     1. **Knowledge Graph Explorer:** duyệt trực quan đồ thị tri thức & mạng trích dẫn, lọc cụm, mở trích dẫn gốc.
     2. **Bilingual Side-by-Side Reviewer:** đối chiếu song ngữ Nguyên bản | Bản dịch có hiển thị MathML và duyệt thuật ngữ vào `AcademicGlossary`.
     3. **Formula OMML QA Inspector:** so sánh ảnh gốc <-> LaTeX <-> MathML/OMML cho các công thức gắn cờ `needs_review`.
     4. **Vault Faceted Browser:** bảng kết quả SQLite đa chiều theo thẻ, ngôn ngữ, bộ sưu tập và trạng thái đọc.
3. **Cổng MCP Đội Nhóm OAuth 2.1 + PKCE Opt-In (`v2.0.0`):**
   - Phục vụ phòng thí nghiệm / nhóm nghiên cứu tự vận hành kho tri thức chung với phân quyền theo phạm vi (`vault:read`, `vault:write`, `experience:read`), trong khi cấu hình cá nhân mặc định vẫn khóa cứng `127.0.0.1` + `read_only`.

### Trục 5 — Kho Kinh Nghiệm Phát Triển Tự Tiến Hóa (`ops/experience_store.py`)
1. **Chưng cất Tự động & Chống Nhiễm Độc (`v1.1.0`–`v1.2.0`):**
   - Tự động thu nhận ứng viên bài học từ `review_events` (`faithful_cleaner`), duyệt thuật ngữ (`AcademicGlossary`), lỗi CI/benchmark (`KAS-VN-DocBench`) và đề xuất bản ghi nháp (luôn yêu cầu người dùng phê duyệt trước khi kích hoạt).
   - Áp dụng cơ chế chấm điểm độ tin cậy (`confidence`), suy giảm/thay thế bài học lỗi thời (`superseded`), và bộ kiểm thử đo **Regret Reduction Rate** + **Poisoning Resilience** (chặn 100% bài học mang mẫu IPI tiêm độc).
2. **Đồng bộ Merkle & Nạp Ngữ Cảnh Theo Chủ Đề (`v1.3.0`):**
   - Nâng cấp `sync_with_remote()` dùng **Merkle Root** để đồng bộ tức thì O(log N) xuyên thiết bị.
   - Bổ sung MCP Resource động **`kas://experience/context?topic=<module_or_domain>`** trả về đúng nhóm bài học liên quan nhất cho tác vụ hiện tại.

### Trục 6 — Siết Chuẩn Mã Nguồn Sạch & Hệ Sinh Thái Phân Phối Mở
1. **Phân phối PyPI Chuẩn Chuỗi Cung Ứng (`v1.1.0`):**
   - Thiết lập GitHub Actions OIDC Trusted Publishing xuất bản `karius-academic-system`, `kas-plugin-cloud-backends`, `kas-plugin-publishers` lên **PyPI** kèm **CycloneDX SBOM** -> cài đặt 1 dòng qua `pip install karius-academic-system` hoặc `uvx --from karius-academic-system kas-connect`.
2. **Siết Chuẩn Chất Lượng Tự Động (Clean-Code Ratchet):**
   - Nâng dần kỷ luật CI qua từng phiên bản (`LOC <= 850 -> 700 -> 600`; `CC <= 18 -> 15 -> 12`; độ phủ kiểm thử lõi `>= 85%`) kèm bộ fuzzing bảo mật định kỳ (`hypothesis` dev-only).
3. **Plugin SDK Template (`v1.1.0` -> `v2.0.0`):**
   - Cung cấp kho mẫu chuẩn Plugin API v2.1/v2.2 (8–9 hooks) có sẵn CI `ruff`/`mypy`/`pytest` để mở rộng nguồn nạp (ArXiv, PubMed, Notion, Moodle) và bộ dịch/biểu đồ mới ngoài lõi.

---

## 6. Đặc Tả Từng Phiên Bản & Tiêu Chí Nghiệm Thu (KPIs)

### 6.1. `KAS v1.1.0` — Khung Sạch Tuyệt Đối, Phân Phối PyPI & MCP `2026+` (Tháng 1–2)
- **Hạng mục kỹ thuật:**
  - Tạo `core/constants.py`, xóa sạch `251` ref `sc.*` khả biến -> 100% `VaultContext` DI.
  - Tạo `ops/zotero_bridge.py` (`kas vault import-zotero`, read-only immutable SQLite).
  - Thêm preset `faster-whisper` `large-v3-turbo` INT8 trong `studio/audio/transcriber.py`.
  - Hỗ trợ MCP `--discovery progressive` trong `connect.py`, bổ sung MCP **Elicitation** & **Sampling** trong `ai/mcp_server.py`.
  - Thêm bộ fuzzing (`tests/test_fuzz_security_and_formulas.py`, dev-only `hypothesis`) cho `formulas.py`, `redaction.py`, `mcp_security.py`.
  - Thêm workflow phát hành PyPI (OIDC Trusted Publishing) và cơ chế đề xuất bài học nháp trong `ops/experience_store.py`.
- **Phụ thuộc tùy chọn mới:** Không tăng core deps; dev-only `hypothesis` (MPL-2.0).
- **KPIs nghiệm thu:** `0` mutable `sc.*`; mọi tệp `src/` `<= 700 LOC`; `pip install karius-academic-system` chạy sạch trên Python 3.11–3.13; cold import `< 25 ms`; `>= 320` tests pass 100% trên Linux & Windows.

### 6.2. `KAS v1.2.0` — Độ Chính Xác Khoa Học & Benchmark Thực Tế (Tháng 3–5)
- **Hạng mục kỹ thuật:**
  - Nâng `studio/core/formulas.py` & `docx_builder.py` / `markup_builder.py`: hỗ trợ `align`, `cases`, Dirac bra-ket, tensor, `\label`/`\eqref` và kiểm định đơn vị SI.
  - Thêm adapter tùy chọn `Granite-Docling V2` & `UniMERNet` trong `studio/vision/ocr_backends.py` và `media/readers/pdf.py`.
  - Thêm bảng `translation_memory` (additive migration trong `store/schema_v1.py`) & ngữ cảnh liên đoạn trong `studio/core/translator.py`.
  - Thêm `align_slides_to_transcript()` trong `studio/audio/transcriber.py` + tùy chọn `pyannote.audio` diarization.
  - Nâng `ops/citations.py`: đồng bộ mạng trích dẫn OpenAlex/CrossRef opt-in + xuất thẳng Literature Matrix sang `studio/visuals/tables.py`.
  - Mở rộng `studio/visuals/`: thêm `sequenceDiagram`, `erDiagram`, `gantt`, `box_plot`, `error_bar`, `stacked_bar`, `forest_plot`.
  - Xây dựng tập kiểm thử thực tế `benchmarks/kas_vn_docbench/real_corpus/` (mở, phi bản quyền) và nâng `rag_scale_bench` lên mốc `100k` đoạn.
- **Phụ thuộc tùy chọn mới (100% MIT/Apache/BSD):** `docling` (MIT), `unimernet` (MIT/Apache), `pyannote.audio` (MIT).
- **KPIs nghiệm thu:** Siết CI **`CC <= 15`** & **`LOC <= 700`**; OMML round-trip `>= 98%`; Translation Memory lookup `< 5 ms`; DocBench Real `CER < 1.5%`, `TEDS >= 0.92`, Formula Lock `100%`; `rag_scale_bench` `100k` chunks p95 `< 25 ms`.

### 6.3. `KAS v1.3.0` — Suy Luận Đa Bước HippoRAG 2 & Đồng Bộ Merkle-DAG (Tháng 6–10)
- **Hạng mục kỹ thuật:**
  - Thêm bảng `kg_triples` & bộ trích xuất thực thể học thuật (`ops/kg/triples.py`) + hợp nhất PPR 2 tầng trong `ops/graph_ppr.py` & `ai/rag/fusion.py`.
  - Thêm bộ xếp hạng lại tương tác muộn (`ai/rag/reranker.py`) tối ưu công thức & thuật ngữ song ngữ.
  - Tạo `ops/merkle_sync.py` (SHA-256 Merkle-DAG) tích hợp cho siêu dữ liệu kho & `ops/experience_store.py`.
  - Thêm MCP Resource động `kas://experience/context?topic=...` + bộ đo `Evo-Memory` (Regret Reduction & Poisoning Resilience).
  - Thêm đồng bộ 2 chiều sạch với Obsidian `.base` & `.canvas` trong `ops/kg/obsidian_sync.py`.
- **KPIs nghiệm thu:** Multi-hop QA Recall@10 tăng `>= +20%` so với `v1.0.0`; Merkle sync diff `< 200 ms` trên `10k` bản ghi; Poisoning Resilience chặn `100%` IPI; `>= 420` tests xanh.

### 6.4. `KAS v2.0.0` — Trải Nghiệm Tương Tác MCP Apps & Hệ Sinh Thái Mở (Tháng 12–18)
- **Hạng mục kỹ thuật:**
  - Phát hành 4 **MCP Apps Read-Only Sidecars** tĩnh thuần (KG Explorer, Bilingual Reviewer, Formula OMML QA Inspector, Vault Faceted Table) tích hợp qua Plugin API v2.2 (`register_mcp_apps`).
  - Bổ sung cổng MCP nhóm nghiên cứu **OAuth 2.1 + PKCE** tùy chọn (mặc định cá nhân giữ nguyên `127.0.0.1` + `read_only`).
  - Xuất bản Plugin SDK Template & Danh mục Plugin cộng đồng xác thực tự động.
  - Hợp nhất `schema_v2.py` (tự động nâng cấp không mất dữ liệu từ mọi `kas.db` `v1.x`).
- **KPIs nghiệm thu:** Siết CI **`CC <= 12`** & **`LOC <= 600`**; coverage lõi `>= 85%`; 4 MCP Apps vượt qua kiểm định CSP/XSS & trình duyệt tự động; `0` lỗi hồi quy trên dữ liệu kho `v1.x`.

---

## 7. Sổ Đăng Ký Rủi Ro & Biện Pháp Giảm Thiểu (Risk Register)

| Nhóm rủi ro | Kịch bản cụ thể | Mức độ | Biện pháp phòng ngừa bắt buộc |
| --- | --- | --- | --- |
| **Giấy phép (Copyleft)** | Phụ thuộc gián tiếp kéo theo thư viện AGPL/GPL (`pymupdf`, `surya`, `texify`) làm vỡ Dual-Track License. | Cao | `verify_security_gate.py` + `generate_sbom.py --verify-only` chặn cứng cả phụ thuộc trực tiếp lẫn bắc cầu trong CI. |
| **Hỏng dữ liệu SQLite trên Cloud Drive** | Người dùng đặt tệp `.sqlite` vào thư mục đồng bộ Google Drive Desktop / OneDrive gây hỏng WAL. | Cao | Tách cứng `experience_index.sqlite` về cache cục bộ ngoài thư mục cloud; dùng Markdown+YAML làm nguồn di động & Merkle Sync theo hash SHA-256. |
| **Nhiễm độc Trí nhớ / IPI** | Tài liệu ngoài chứa lệnh ẩn làm nhiễm độc `ExperienceStore` hoặc leo thang quyền ghi MCP. | Cao | Phòng thủ 3 lớp `ADR-003`, `ExperienceSanitizer` Zero-Leak, bắt buộc phê duyệt người dùng cho mọi đề xuất Playbook, và fuzzing IPI 10 ngôn ngữ + BiDi. |
| **Phình ngữ cảnh Token AI** | Thêm tính năng mới làm schema MCP phình lớn, gây tốn token và giảm độ chính xác gọi công cụ. | Trung bình | Khống chế trần `<= 55` công cụ giàu tham số (gộp theo miền thay vì tách lẻ), bật Progressive Tool Discovery (`~600` tokens) và chuyển dữ liệu tham chiếu sang MCP Resources. |
| **Lệch hiển thị OMML giữa Word & LibreOffice** | Biểu thức LaTeX phức tạp sinh OMML không khớp hoàn toàn giữa các phiên bản Word/LibreOffice. | Trung bình | Kiểm định XML chặt bằng `verify_docx()`, bộ test đối chiếu round-trip trong `KAS-VN-DocBench Real`, luôn có nhánh rơi an toàn về Cambria Math Unicode. |
| **Phình phạm vi (Scope Creep)** | Đưa lại tính năng ngoài 3 trụ cột (app desktop riêng, flashcard, daemon sync, giải trí). | Trung bình | Áp dụng tuyệt đối 5 rào chắn Anti-Bloat tại Mục 8 và yêu cầu ADR phê duyệt trước mọi mở rộng kiến trúc. |

---

## 8. Năm Rào Chắn Chống Phình To Phạm Vi & Quy Trình Quản Trị Lộ Trình

### 8.1. Năm Rào Chắn Bất Biến (Anti-Bloat Guardrails)
1. **Bám sát 3 Trụ cột & Kho Kinh nghiệm:** Mọi đề xuất không phục vụ trực tiếp 1 trong 3 Trụ cột (Kho/Explorer, Số hóa/Công thức/Dịch thuật/Phương tiện/Gỡ băng, Mạng lưới Tri thức/GraphRAG) hoặc Kho Kinh nghiệm Tích lũy sẽ **không đưa vào lõi** (chuyển thành plugin cộng đồng nếu phù hợp).
2. **Giữ lõi Pure-Python siêu nhẹ (`< 30 ms`):** Mọi thư viện AI/OCR/Audio nặng chỉ được nạp lười dưới dạng optional extra với giấy phép MIT/Apache-2.0/BSD.
3. **Không tái dựng ứng dụng cài đặt riêng hay bề mặt RCE:** Cấm đưa Flutter/Dart, Rust FFI, PyInstaller/MSIX, Web SPA có thực thi shell hay daemon chạy nền bắt buộc vào `main`. Mọi hiển thị tương tác đi qua MCP Apps Read-Only Sidecar hoặc tệp xuất tĩnh.
4. **Không thỏa hiệp chất lượng mã nguồn:** Mọi PR phải vượt qua 100% AST 7-Layer DAG, trần LOC, trần `CC`, `ruff`, `mypy`, `pytest`, `SBOM`, `SSOT` và `KAS-VN-DocBench`.
5. **Quyền riêng tư mặc định (Opt-In Egress & Zero-Leak):** Không telemetry, không hardcode secret/Drive ID, mọi kết nối mạng (OpenAlex, Cloud API, Remote Sync) mặc định tắt cho đến khi người dùng bật tường minh.

### 8.2. Quy Trình Quản Trị Phiên Bản & Vòng Lặp Phản Hồi Kinh Nghiệm
- **SemVer nghiêm ngặt:** `PATCH` (`1.0.x`) chỉ sửa lỗi & bảo mật; `MINOR` (`1.x.0`) thêm năng lực không phá vỡ tương thích ngược; `MAJOR` (`2.0.0`) thay đổi hợp đồng nền tảng kèm công cụ nâng cấp tự động không mất dữ liệu.
- **Quy trình thay đổi chuẩn (`ADR -> Branch/PR -> CI Gates -> Release -> Experience Record`):** Mọi hạng mục lớn trong lộ trình phải mở ADR bổ sung (tiếp nối `ADR-007+`), vượt qua toàn bộ cổng CI đa hệ điều hành (Linux 3.11–3.13 + Windows 3.12), và kết thúc bằng việc ghi nhận bài học kiến trúc/hiệu năng mới vào **Kho Kinh nghiệm Tích lũy** để các phiên bản sau tiếp tục sắc bén hơn.
