# KAS Python AI-Agent & MCP Hub (`python_mcp_hub/`)

Khu trung tâm kết nối **100% bằng Python** — cho phép kéo trực tiếp repository `kariusnocr/karius-academic-system` vào **Antigravity**, **OpenAI Codex**, **Claude Code**, **Claude Desktop**, **Cursor**, **Gemini CLI** và **Windsurf** để sử dụng ngay **54 công cụ MCP `2026-07-28`** (+ **4 MCP Apps Sidecars chỉ-đọc `ui://kas/*`**), **Digitizer Studio (23 kỹ năng Advanced / 8 kỹ năng Compact, OCR/HTR/ASR/OMML v2/DOCX/PDF/EPUB/LaTeX/ODT)**, **File Studio**, **Second Brain & HippoRAG 2**, **Unified GraphRAG v2** và **Đa kho (Local FS & Google Drive API v3)**.

> **Ưu điểm:** Không cần biên dịch Flutter/Rust, không cần FastAPI/uvicorn để chạy MCP (dùng 100% thư viện chuẩn Python), tự động thiết lập `PYTHONPATH` nên chạy ngay lập tức sau khi `git clone`.

---

## 1. Kết nối 1 lệnh cho mọi nền tảng AI

### Antigravity (`~/.gemini/antigravity/mcp_config.json`)
```bash
python3 python_mcp_hub/connect.py install --platform antigravity
```

### OpenAI Codex (`~/.codex/config.toml` hoặc `.codex/config.toml` chuẩn TOML)
```bash
# Cài cấp người dùng (~/.codex/config.toml — gộp TOML nguyên tử + sao lưu .bak)
python3 python_mcp_hub/connect.py install --platform codex

# Hoặc cài cấp dự án (.codex/config.toml)
python3 python_mcp_hub/connect.py install --platform codex-project

# Hoặc lấy lệnh `codex mcp add` sẵn để dán:
python3 python_mcp_hub/connect.py config --platform codex
```

### Claude Code (`~/.claude.json` toàn cục hoặc `.mcp.json` dự án)
*(Tệp `.mcp.json` ở thư mục gốc đã cấu hình sẵn khi bạn kéo repo vào Claude Code.)*
```bash
python3 python_mcp_hub/connect.py install --platform claude-code
python3 python_mcp_hub/connect.py config --platform claude-code
```

### Cursor, Claude Desktop, Gemini CLI & Windsurf (hoặc cài đồng loạt tất cả)
```bash
python3 python_mcp_hub/connect.py install --platform cursor
python3 python_mcp_hub/connect.py install --platform claude-desktop
python3 python_mcp_hub/connect.py install --platform gemini-cli
python3 python_mcp_hub/connect.py install --platform windsurf

# Cài đồng loạt toàn bộ 7 nền tảng cấp người dùng:
python3 python_mcp_hub/connect.py install --platform all
```

> Mọi thao tác `install` / `uninstall` đều **gộp JSON/TOML nguyên tử kèm bản sao lưu `.bak`** — tuyệt đối không ghi đè các máy chủ MCP khác của bạn.

---

## 2. Kiểm tra kết nối & Chẩn đoán trực tiếp (`doctor` / `status`)

```bash
python3 python_mcp_hub/connect.py doctor
python3 python_mcp_hub/connect.py status
```

---

## 3. Chạy trực tiếp máy chủ Python MCP (`stdio` & `Streamable HTTP`)

### Chế độ `stdio` (mặc định cho Antigravity, Codex, Claude, Cursor, Gemini CLI, Windsurf)
```bash
python3 python_mcp_hub/server.py serve --stdio --policy read_only
```
- Hỗ trợ tự động cả **NDJSON** và **LSP `Content-Length`**.
- Thêm `--progressive` để bật **Progressive Tool Discovery** (`kas_discover_tools`) tiết kiệm token ngữ cảnh.
- Thêm `--vault <slug>` để chỉ định kho mặc định.

### Chế độ Streamable HTTP (`/mcp` thuần Python stdlib)
```bash
export KAS_MCP_TOKEN="your-local-secret-token"
python3 python_mcp_hub/server.py serve --http --host 127.0.0.1 --port 8765 --policy read_only
```
- Chỉ lắng nghe trên loopback `127.0.0.1`.
- Xác thực `Authorization: Bearer <token>` theo thời gian hằng (`hmac.compare_digest`).
- Chặn `Origin: null` và mọi origin ngoài danh sách loopback (`403 Forbidden`).
- Phản hồi chuẩn RFC `204 No Content` (0 byte) cho notification, quản lý phiên `Mcp-Session-Id` (`DELETE /mcp`) và **tự động hạ cấp phiên về `read_only` khi phát hiện IPI**.

---

## 4. Chính sách bảo mật & Gói mở rộng tùy chọn

| Chính sách (`--policy`) | Mức quyền |
| :--- | :--- |
| `read_only` *(mặc định)* | Chỉ đọc, tìm kiếm Hybrid RAG, đọc ghi chú/tài liệu và 4 MCP Apps chỉ-đọc (tất cả nội dung được bọc `<untrusted_vault_data>` & quét IPI). |
| `scoped_write` | Cho phép tạo/sửa ghi chú, chú thích, thẻ FSRS và trích dẫn có kiểm soát, nhưng chặn công cụ ghi đè/xóa tệp phá hủy. |
| `full_local` | Mở toàn bộ 54 công cụ cục bộ (kể cả File Studio ghi tệp & Digitizer Studio xuất tài liệu; vẫn tự hạ cấp về `read_only` nếu phát hiện IPI). |

Cài đặt tùy chọn OCR/HTR/ASR/Google Drive:
```bash
pip install -e ".[studio,drive-api,rag]"
```
