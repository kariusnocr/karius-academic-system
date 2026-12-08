# KAS Python AI-Agent & MCP Hub (`python_mcp_hub/`)

Khu chuyên biệt chạy **100% bằng Python** — tận dụng toàn bộ lõi mã nguồn Python hiện có (`src/karius_academic_system/`) để kết nối và sử dụng ngay **50 công cụ MCP `2026-07-28`**, **Digitizer Studio (OCR/HTR/ASR/DOCX/PDF/EPUB/LaTeX)**, **File Studio**, **Second Brain**, **Hybrid RAG** và **Đa kho** trực tiếp trên **Antigravity**, **Claude Code**, **Claude Desktop** và **Cursor**.

> **Ưu điểm:** Không cần biên dịch Flutter/Rust, không cần cài FastAPI/uvicorn để chạy MCP (dùng thư viện chuẩn Python + `src/karius_academic_system/`), tự động thiết lập `PYTHONPATH` nên chạy ngay lập tức từ mã nguồn.

---

## 1. Kết nối 1 lệnh cho từng nền tảng AI

### Antigravity (`~/.gemini/antigravity/mcp_config.json`)
```bash
python3 python_mcp_hub/connect.py install --platform antigravity
```
*(Sau khi cài: trong Antigravity mở bảng Agent → `...` → **MCP Servers** → **Manage MCP Servers** → **Refresh**.)*

### Claude Code (`~/.claude.json` toàn cục hoặc `.mcp.json` theo dự án)
```bash
# Cài cấp người dùng (~/.claude.json)
python3 python_mcp_hub/connect.py install --platform claude-code

# Hoặc cài cấp dự án (.mcp.json trong thư mục hiện tại)
python3 python_mcp_hub/connect.py install --platform claude-code-project

# Hoặc lấy lệnh `claude mcp add` sẵn để dán:
python3 python_mcp_hub/connect.py config --platform claude-code
```

### Cursor & Claude Desktop (hoặc cài đồng loạt tất cả)
```bash
python3 python_mcp_hub/connect.py install --platform cursor
python3 python_mcp_hub/connect.py install --platform claude-desktop

# Hoặc cài cùng lúc cho Antigravity + Claude Code + Claude Desktop + Cursor:
python3 python_mcp_hub/connect.py install --platform all
```

> Mọi thao tác `install` / `uninstall` đều **gộp JSON nguyên tử kèm bản sao lưu `.bak`** — tuyệt đối không ghi đè các máy chủ MCP khác của bạn.

---

## 2. Kiểm tra kết nối & Chẩn đoán trực tiếp (`doctor` / `status`)

```bash
# Tự kiểm tra bắt tay MCP 2026-07-28, đủ 50 công cụ, 6 tài nguyên, 5 prompt và gọi thử an toàn:
python3 python_mcp_hub/connect.py doctor

# Xem trạng thái cài đặt trên toàn bộ nền tảng:
python3 python_mcp_hub/connect.py status
```

---

## 3. Chạy trực tiếp máy chủ Python MCP (`stdio` & `Streamable HTTP`)

### Chế độ `stdio` (mặc định cho Antigravity, Claude Code, Cursor, Claude Desktop)
```bash
python3 python_mcp_hub/server.py serve --stdio --policy read_only
```
- Hỗ trợ tự động cả **NDJSON** và **LSP `Content-Length`**.
- Thêm `--progressive` để bật **Progressive Tool Discovery** (`kas_discover_tools`) tiết kiệm token ngữ cảnh.
- Thêm `--vault <slug>` để chỉ định kho mặc định.

### Chế độ Streamable HTTP (`/mcp` thuần Python stdlib, không cần FastAPI)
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
| `read_only` *(mặc định)* | Chỉ đọc, tìm kiếm Hybrid RAG, đọc ghi chú/tài liệu (tất cả nội dung được bọc `<untrusted_vault_data>` & quét IPI). |
| `safe_write` | Cho phép tạo/sửa ghi chú, chú thích, thẻ FSRS, nhưng chặn công cụ ghi đè/xóa tệp phá hủy. |
| `full_access` | Mở toàn bộ 50 công cụ (kể cả File Studio ghi tệp & Digitizer Studio xuất tài liệu; vẫn tự hạ cấp về `read_only` nếu phát hiện IPI). |

Để kích hoạt đầy đủ OCR/HTR/ASR/Google Drive trong các công cụ `kas_studio_*`:
```bash
pip install -e ".[studio,drive-api,rag]"
```
