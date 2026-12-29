# Hướng Dẫn Sử Dụng Chi Tiết — Karius Academic System (`KAS v1.0.0`)

> **Phiên bản áp dụng:** KAS `v1.0.0` Genesis (`ADR-001`..`ADR-006` · Python 3.11+ thuần · MCP `2026-07-28`)  
> **Nền tảng hỗ trợ:** Windows, macOS và Linux (kết nối trực tiếp tới Antigravity, OpenAI Codex, Claude Code/Desktop, Cursor, Gemini CLI, ChatGPT và Windsurf)  
> **Tài liệu liên quan:** [Kiến trúc Hệ thống](architecture/KAS_ARCHITECTURE.md) · [Hướng dẫn Nhà phát triển](DEVELOPER_GUIDE.md) · [ADR Index](adr/README.md) · [Digitizer SSOT](../digitizer_ssot/README.md)

---

## Mục Lục

1. [Tổng Quan KAS v1.0.0: 3 Trụ Cột & Kho Kinh Nghiệm Tích Lũy](#1-tổng-quan-kas-v100-3-trụ-cột--kho-kinh-nghiệm-tích-lũy)
2. [Cài Đặt Từ Mã Nguồn & GitHub Releases](#2-cài-đặt-từ-mã-nguồn--github-releases)
3. [Kết Nối 1 Lệnh Cho Các Nền Tảng AI (`kas connect`)](#3-kết-nối-1-lệnh-cho-các-nền-tảng-ai-kas-connect)
4. [Trụ Cột 1: Thiết Lập & Trình Duyệt Kho SQLite-First](#4-trụ-cột-1-thiết-lập--trình-duyệt-kho-sqlite-first)
5. [Trụ Cột 2: Số Hóa, Gỡ Băng Bài Giảng, Công Thức OMML, Dịch Thuật & Phương Tiện](#5-trụ-cột-2-số-hóa-gỡ-băng-bài-giảng-công-thức-omml-dịch-thuật--phương-tiện)
6. [Trụ Cột 3: Mạng Lưới Tri Thức, GraphRAG v2 & Hệ Thống Hóa](#6-trụ-cột-3-mạng-lưới-tri-thức-graphrag-v2--hệ-thống-hóa)
7. [Kho Kinh Nghiệm Phát Triển Tích Lũy (Thiết Bị / Đám Mây)](#7-kho-kinh-nghiệm-phát-triển-tích-lũy-thiết-bị--đám-mây)
8. [2 Plugin Mở Rộng Chính Thức (`Plugin API v2.1`)](#8-2-plugin-mở-rộng-chính-thức-plugin-api-v21)
9. [Máy Chủ MCP `2026-07-28`: Bảo Mật 3 Lớp & Tác Vụ Dài](#9-máy-chủ-mcp-2026-07-28-bảo-mật-3-lớp--tác-vụ-dài)
10. [Danh Mục 25 Lệnh CLI Chính Quy & Chẩn Đoán Sự Cố](#10-danh-mục-25-lệnh-cli-chính-quy--chẩn-đoán-sự-cố)

---

## 1. Tổng Quan KAS v1.0.0: 3 Trụ Cột & Kho Kinh Nghiệm Tích Lũy

**Karius Academic System (`KAS v1.0.0`)** là nền tảng quản trị tri thức học thuật thuần Python theo triết lý **AI-Platform-First (`ADR-001`)**. Hệ thống tập trung gọn gàng vào **3 Trụ cột cốt lõi** cùng tầng **Kho Kinh nghiệm Tích lũy**:

- **Trụ cột 1 — Thiết lập & Trình duyệt Kho:** Khởi tạo chuẩn khung kho học thuật `[00]..[07]` (bao gồm `[03] QUẢN LÝ` và 4 thư mục cách ly), đồng bộ gia tăng `O(1)` trên SQLite WAL (`schema_v1.py`), tìm kiếm đa chiều thuần SQL không giới hạn 1.000 dòng và chỉnh sửa an toàn qua File Studio + `VaultRootJail`.
- **Trụ cột 2 — Số hóa, Chuẩn hóa, Công thức Khoa học, Dịch thuật Đa ngôn ngữ & Phương tiện:**
  - Tiếp nhận thống nhất PDF, DOCX/PPTX/XLSX, EPUB, Web và **Gỡ băng bài giảng** (Faster-Whisper + Silero VAD + `lecture_mode=True` + `initial_prompt` tiếng Việt, lưu mốc `[HH:MM:SS]` vào `media_segments`).
  - Xử lý **Công thức Toán-Lý-Hóa & Ký tự Đặc biệt** hai chiều Word OOXML OMML (`<m:oMath>`) / HTML5 MathML / LaTeX, hóa học `\ce{...}`, đơn vị SI, bảo toàn chuẩn **NFC-Safe** (cấm `NFKC` toàn văn) và chỉ mục kép FTS5.
  - **Dịch thuật Đa ngôn ngữ** 16 hệ chữ khóa 100% công thức/code/bảng/trích dẫn trên Canonical IR `1.0.0`, hỗ trợ `AcademicGlossary`, 4 backend (`host_ai`, `ollama`, `argos`, cloud API opt-in) và 3 chế độ song ngữ.
  - **Phương tiện Học thuật:** Bảng 3 đường kẻ chuẩn **APA 7th**, sơ đồ xuất kép **Mermaid + SVG vector**, và 5 loại biểu đồ Unicode thuần **SVG + PNG**.
- **Trụ cột 3 — Mạng lưới Tri thức & Hệ thống hóa:** Auto-Linking khép kín (tài liệu, ghi chú, highlight, trích dẫn `cites`, bộ sưu tập `part_of`), Unified GraphRAG v2 (`bm25()` + `chunk_vectors_v2` + SQLite PPR), báo cáo sức khỏe hệ thống hóa 2 tầng (vật lý + ngữ nghĩa) và xuất tiểu đồ thị KG ra SVG/Mermaid.
- **Kho Kinh nghiệm Tích lũy (`KAS Experience Store`):** Lưu quyết định kiến trúc, postmortem, playbook, từ vựng và benchmark dưới dạng Markdown+YAML an toàn cho đồng bộ đám mây, tách riêng cache FTS cục bộ, bắt buộc qua **Zero-Leak Redaction Gate** và tự nạp cho AI qua MCP Resource `kas://experience/lessons`.

---

## 2. Cài Đặt Từ Mã Nguồn & GitHub Releases

### Yêu cầu môi trường

- Python `3.11` trở lên (khuyến nghị dùng môi trường ảo `.venv`).
- (Tùy chọn) `ffmpeg` cho gỡ băng bài giảng; `tesseract` cho OCR cục bộ; `ollama` cho dense embedding `bge-m3` hoặc dịch cục bộ.

### Cách 1 — Cài đặt từ mã nguồn (`pip install -e .`, khuyến nghị)

```bash
git clone https://github.com/kariusnocr/karius-academic-system.git
cd karius-academic-system

python3 -m venv .venv
source .venv/bin/activate                  # Linux / macOS
# .\.venv\Scripts\Activate.ps1             # Windows PowerShell

# Cài lõi thuần Python
pip install -e .

# Cài thêm nhóm mở rộng theo nhu cầu:
pip install -e ".[drive-api,media,studio,rag,formula,translate]"
# Tùy chọn thêm:
#   .[formula]   -> latex2mathml, mathml2omml, sympy (OMML/MathML & FormulaQA)
#   .[translate] -> argostranslate (dịch ngoại tuyến MIT)
#   .[ocr-next]  -> markitdown, faster-whisper, docling, rapid-latex-ocr
#   .[htr]       -> transformers, torch (nhận diện chữ viết tay)
#   .[dev]       -> pytest, ruff, mypy, build, wheel
```

### Cách 2 — Cài đặt từ GitHub Releases (Wheel + Xác minh SHA-256 & SBOM)

```bash
sha256sum -c SHA256SUMS.txt --ignore-missing
pip install karius_academic_system-1.0.0-py3-none-any.whl
```

### 5 Điểm Vào Dòng Lệnh

| Lệnh | Mục đích |
| :--- | :--- |
| `kas` | CLI chính gồm 25 lệnh chính quy theo 3 Trụ cột + Kinh nghiệm + Hệ thống |
| `kas-mcp` | Máy chủ MCP `2026-07-28` (`stdio` hoặc Streamable HTTP `127.0.0.1`) |
| `kas-connect` | Trình cài đặt & chẩn đoán MCP 1 lệnh cho các nền tảng AI |
| `kas-studio` | Giao diện trực tiếp cho KAS Digitizer Studio |
| `kas-digitizer` | Bí danh của `kas-studio` |

---

## 3. Kết Nối 1 Lệnh Cho Các Nền Tảng AI (`kas connect`)

| Tham số `--client` | Nền tảng AI | Tệp cấu hình đích |
| :--- | :--- | :--- |
| `antigravity` | Google Antigravity | `~/.gemini/antigravity/mcp_config.json` |
| `codex` / `codex-project` | OpenAI Codex (TOML) | `~/.codex/config.toml` / `.codex/config.toml` |
| `claude-code` / `claude-code-project` | Claude Code | `~/.claude.json` / `.mcp.json` |
| `claude-desktop` | Claude Desktop | `claude_desktop_config.json` |
| `cursor` | Cursor IDE | `~/.cursor/mcp.json` |
| `gemini-cli` | Gemini CLI | `~/.gemini/settings.json` |
| `windsurf` | Windsurf IDE | `~/.codeium/windsurf/mcp_config.json` |

```bash
# Cài cấu hình MCP an toàn mặc định (read_only) cho toàn bộ nền tảng
kas connect install --client all

# Hoặc bật quyền ghi cục bộ có chủ đích cho một nền tảng cụ thể
kas connect install --client antigravity --policy scoped_write

# Kiểm tra trạng thái & xác minh handshake thật
kas connect status
kas connect doctor --all-installed
```

---

## 4. Trụ Cột 1: Thiết Lập & Trình Duyệt Kho SQLite-First

### Khởi tạo & đăng ký kho mới (`kas vault init`)

```bash
# Khởi tạo kho chuẩn [00]..[07] (gồm [03] QUẢN LÝ + 4 thư mục cách ly), dựng schema_v1.py và quét ban đầu
kas vault init "Hoc Thuat" "/path/to/TaiLieu"

# Hoặc gắn một thư mục sẵn có / Google Drive Folder (cần .[drive-api])
kas vault add "Nghien Cuu" "/path/to/ExistingVault"
kas auth login --credentials /path/to/credentials.json
kas vault add "Kho Drive" "https://drive.google.com/drive/folders/<FOLDER_ID>"

kas vault list
kas vault use hoc-thuat
```

### Quét chỉ mục, duyệt kho SQL & bảo trì cơ sở dữ liệu

```bash
# Quét tăng cường (cập nhật SQLite WAL)
kas quet --tang-cuong

# Duyệt cây thư mục và lọc đa chiều thuần SQL (không giới hạn 1.000 dòng)
kas duyet --lang vi --has-formulas --tag "giai-tich"

# Bảo trì CSDL (ANALYZE, WAL checkpoint, kiểm tra toàn vẹn)
kas db maintain

# File Studio an toàn (SHA-256 guard + lịch sử phiên bản) & hoàn tác
kas file read "GhiChu/tong-hop.md"
kas file revisions "GhiChu/tong-hop.md"
kas undo list
```

Lưu ý: Nếu bạn đã có tệp `kas.db` cũ từ trước, `auto_upgrade_legacy_db()` sẽ tự động sao lưu nguyên tử và nâng cấp không phá hủy sang `schema_v1.py` mà không làm mất dữ liệu.

---

## 5. Trụ Cột 2: Số Hóa, Gỡ Băng Bài Giảng, Công Thức OMML, Dịch Thuật & Phương Tiện

### 5.1. Số hóa, Chuẩn hóa & Gỡ băng Bài giảng

```bash
# Kiểm tra động cơ khả dụng trên máy (Tesseract, Faster-Whisper, latex2mathml, mathml2omml, Docling, SymPy)
kas studio engines

# Quy trình số hóa khép kín -> DOCX OMML / PDF / HTML5 MathML / Markdown & đăng ký thẳng vào Kho + KG
kas studio pipeline ./tai_lieu.pdf --out-dir ./outputs --formats docx,pdf,html,md --register-in-vault

# Gỡ băng bài giảng tiếng Việt (mặc định lecture_mode=True + Silero VAD + PersonalLexicon -> media_segments)
kas studio transcribe ./bai_giang_tuan03.m4a --language vi --out-dir ./outputs

# Nhập, chuẩn hóa đặt tên V6-V8, áp dụng Smart Rules và khử trùng lặp (SHA-256 cache)
kas nhap-du-lieu ./hop_thu_den
kas dat-ten --preview
kas trung-lap --scan
```

### 5.2. Công Thức Toán-Lý-Hóa & Ký Tự Đặc Biệt (`kas studio formula`)

- Đọc nguyên vẹn công thức Word OOXML OMML (`<m:oMath>`) sang LaTeX, trích MathML/KaTeX/MathJax từ Web và hỗ trợ OCR công thức tùy chọn (`RapidLaTeXOCR` MIT / `Docling` MIT).
- Bảo toàn tuyệt đối ký tự Hy Lạp, Toán/Logic/Tập hợp, đơn vị SI (`m·s⁻²`, `ℏ`, `Ω`, `μm`, `Å`, `°C`), phương trình hóa học `\ce{...}` và IPA theo chuẩn **NFC-Safe** (không bao giờ áp `NFKC` làm hỏng số mũ/chỉ số dưới).
- Xuất **Word `.docx` với công thức OMML chỉnh sửa trực tiếp** (`latex2mathml` + `mathml2omml`, 0 phụ thuộc độc quyền), **HTML5 MathML gốc** và kiểm định tự động bằng `FormulaQA`.

```bash
kas studio formula ./de_cuong_vat_ly.docx --action validate --export-format docx --out ./out/de_cuong_omml.docx
```

### 5.3. Dịch Thuật Đa Ngôn Ngữ Bảo Toàn Cấu Trúc IR (`kas studio translate`)

- Khóa 100% công thức (`mask_formulas`), khối mã, bảng biểu, trích dẫn và `[[wikilinks]]` trên Canonical IR `1.0.0`.
- Hỗ trợ `AcademicGlossary`, 4 backend (`host_ai`, `ollama`, `argos`, cloud API opt-in), tự động gắn thẻ ngôn ngữ `lang:*` và 3 chế độ đầu ra: `translated_only`, `bilingual_interlinear`, `bilingual_side_by_side`.

```bash
kas studio translate ./paper_en.pdf --src en --dst vi --mode bilingual_side_by_side --backend ollama --out ./out/paper_song_ngu.docx
```

### 5.4. Phương Tiện Học Thuật (`kas studio table`, `diagram`, `chart`)

- **Bảng APA 7th (`studio/visuals/tables.py`):** Bảng 3 đường kẻ ngang chuẩn APA 7th cho DOCX/XLSX/PDF/HTML/MD, ghép bảng đa trang và lập ma trận tổng hợp tài liệu.
- **Sơ đồ (`studio/visuals/diagrams.py`):** Xuất kép **Mermaid + SVG vector** cho `flowchart`, `mindmap`, `timeline`, `knowledge_graph`.
- **Biểu đồ (`studio/visuals/charts.py`):** Xuất **SVG + PNG Unicode** 16 hệ chữ cho `bar`, `grouped_bar`, `line`, `scatter`, `heatmap`.

```bash
kas studio table ./bang_du_lieu.csv --style apa7 --format docx --out ./out/bang_apa7.docx
kas studio diagram ./quy_trinh.json --kind flowchart --formats mermaid,svg --out-dir ./out/diagrams
kas studio chart ./ket_qua.csv --kind grouped_bar --formats svg,png --out-dir ./out/charts
```

---

## 6. Trụ Cột 3: Mạng Lưới Tri Thức, GraphRAG v2 & Hệ Thống Hóa

- **Auto-Linking Khép Kín:** Mọi tài liệu, highlight (`annotations`), tệp Markdown từ File Studio, ghi chú xuất từ Studio, trích dẫn (`cites`) và bộ sưu tập (`part_of`) tự động tạo cạnh liên kết vào `knowledge_links` với bảng trọng số thống nhất `KG_RELATION_WEIGHTS`.
- **Unified GraphRAG v2:** Kết hợp SQLite FTS5 BM25 (16 hệ chữ + chỉ mục kép công thức `formula_tokens`), `chunk_vectors_v2` (NumPy L2 cache / `sqlite-vec` / Ollama `bge-m3`), RRF `k=60`, SQLite Personalized PageRank không cắt trần 400 nút và bộ lọc đầy đủ (`tags`, `exclude_tags`, `lang`, `source_kinds`, `collection_id`, `rerank`).

```bash
# Đồng bộ mạng lưới tri thức, tạo MOC và xuất tiểu đồ thị KG ra SVG/Mermaid
kas brain sync
kas brain moc "Giai Tich Ham"
kas brain systematize --export-svg ./out/kg_overview.svg

# Quản trị trích dẫn, danh mục và tra cứu lai GraphRAG v2
kas trich-dan list
kas tra-cuu "phuong trinh Schrodinger" --lang vi --rerank
```

---

## 7. Kho Kinh Nghiệm Phát Triển Tích Lũy (Thiết Bị / Đám Mây)

`KAS Experience Store` lưu trữ bền vững kinh nghiệm kỹ thuật và từ vựng chuyên ngành theo 5 phân mục Markdown + YAML (`01_decisions`, `02_postmortems`, `03_playbooks`, `04_lexicons_glossaries`, `05_benchmarks`) tại thư mục cấu hình qua biến môi trường `KAS_EXPERIENCE_DIR`.

- **An toàn tuyệt đối cho đồng bộ đám mây:** Thư mục kinh nghiệm chỉ chứa tệp văn bản thuần Markdown + `manifest.json`; tệp chỉ mục tìm kiếm `experience_index.sqlite` luôn tách riêng về thư mục cache cục bộ của máy nên có thể đặt `KAS_EXPERIENCE_DIR` trực tiếp trong Google Drive Desktop / OneDrive / Syncthing mà không bao giờ hỏng khóa WAL.
- **Đồng bộ chủ động & Chống mất dữ liệu:** Lệnh `kas experience sync` sử dụng `drive_factory.py` (Google Drive / WebDAV / S3 / R2 / rclone), giữ bản xung đột dưới tên `<id>.conflict-<host>.md`.
- **Zero-Leak Redaction Gate:** Tự động chặn hoặc ẩn mọi API key, token, Folder ID và đường dẫn người dùng trước khi ghi/đồng bộ.
- **Tự động nạp cho AI:** Mọi AI Agent kết nối MCP đều đọc được kinh nghiệm đã lọc sạch qua Resource `kas://experience/lessons` và công cụ `kas_experience_manage`.

```bash
kas experience init
kas experience add --category 02_postmortems --title "NFC Safe cho cong thuc SI" --tags "formula,unicode"
kas experience search "SQLite WAL"
kas experience sync
```

---

## 8. 2 Plugin Mở Rộng Chính Thức (`Plugin API v2.1`)

KAS `v1.0.0` giữ đúng **2 plugin tinh gọn** bổ trợ trực tiếp cho Trụ cột 1, Trụ cột 2 và đồng bộ Kinh nghiệm, tự động phát hiện qua `entry_points(group="kas.plugins")`:

| Plugin | Vai trò | Lệnh cài đặt |
| :--- | :--- | :--- |
| `kas-plugin-cloud-backends` | Backend lưu trữ WebDAV, S3 / Cloudflare R2 / MinIO (SigV4), `rclone` (Trụ cột 1 + đồng bộ Experience Store) | `pip install -e plugins/kas-plugin-cloud-backends` |
| `kas-plugin-publishers` | Bộ xuất bản thuần Python: EPUB 3.3, PowerPoint `.pptx`, LaTeX / BibTeX học thuật (Trụ cột 2) | `pip install -e plugins/kas-plugin-publishers` |

```bash
kas plugins list
kas plugins doctor
```

---

## 9. Máy Chủ MCP `2026-07-28`: Bảo Mật 3 Lớp & Tác Vụ Dài

- **Chính sách mặc định `read_only` (`ADR-003`):** Chỉ mở quyền ghi khi người dùng chỉ định tường minh `--policy scoped_write` hoặc `--policy full_local`.
- **Phòng thủ Zero-Bypass:** `VaultRootJail` chặn path traversal & symlink escape; dữ liệu từ kho luôn bọc `<untrusted_vault_data>` kèm phát hiện IPI 10 ngôn ngữ + ký tự BiDi tự động hạ phiên về `read_only`; HTTP `/mcp` chỉ lắng nghe `127.0.0.1`, xác thực Bearer hằng thời gian (`hmac.compare_digest`), chặn `Origin: null` (`403`) và trả `204` rỗng cho notification.
- **Tiến độ & Phục hồi:** Hỗ trợ `_meta.progressToken` (`notifications/progress`) và tác vụ lưu checkpoint trong `.kas_jobs/`.

```bash
kas mcp serve --stdio --policy read_only
kas mcp serve --http --port 8765 --policy read_only
```

---

## 10. Danh Mục 25 Lệnh CLI Chính Quy & Chẩn Đoán Sự Cố

| Nhóm | Các lệnh chính quy (`25` lệnh) |
| :--- | :--- |
| **Trụ cột 1 · Kho & CSDL (`8`)** | `vault`, `auth`, `quet`, `duyet`, `db`, `file`, `bao-cao`, `undo` |
| **Trụ cột 2 · Số hóa & Chuẩn hóa (`7`)** | `studio`, `nhap-du-lieu`, `kiem-tra`, `chuan-hoa`, `dat-ten`, `rules`, `trung-lap` |
| **Trụ cột 3 · Tri thức & Hệ thống hóa (`5`)** | `brain`, `danh-muc`, `trich-dan`, `tra-cuu`, `sao-chep-di-chuyen` |
| **Kho Kinh nghiệm (`1`)** | `experience` |
| **Hệ thống & MCP (`4`)** | `connect`, `mcp`, `doctor`, `plugins` |

### Khắc phục sự cố nhanh

```bash
kas doctor --json
kas connect doctor --all-installed
kas plugins doctor
```

- **AI bị từ chối ghi (`policy_denied`):** Chạy `kas connect install --client <client> --policy scoped_write` nếu bạn chủ động cấp quyền ghi.
- **Thiếu xuất công thức Word OMML:** Cài `pip install -e ".[formula]"` (`latex2mathml`, `mathml2omml`, `sympy`).
- **Thiếu gỡ băng bài giảng hoặc dịch ngoại tuyến:** Cài `pip install -e ".[ocr-next,translate]"` và đảm bảo `ffmpeg` có trên `PATH`.
- **Tìm kiếm tiếng Việt muốn tăng độ chính xác ngữ nghĩa:** Cài Ollama, chạy `ollama pull bge-m3` và lập chỉ mục bằng `kas tra-cuu --reindex --provider ollama --model bge-m3`.
