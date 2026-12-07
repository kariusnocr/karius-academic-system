# ADR-014: Dart MCP `2026-07-28` Server (stdio + Streamable HTTP) & Phòng thủ 3 Lớp Hoàn chỉnh

- Status: Accepted (2026-12-07)
- Date: 2026-12-07
- Owners: KAS project
- Related ADRs: [ADR-001, ADR-004, ADR-005, ADR-009, ADR-015]

## Context
KAS v3.0 sở hữu bề mặt tích hợp AI Agent/IDE phong phú theo đặc tả MCP `2026-07-28`:
- **50 MCP tools** + meta-tool **`kas_discover_tools`** (progressive tool discovery) + **6 static resources** + **4 resource templates** + **5 prompts** + trình cài đặt cấu hình 1-click cho Antigravity / Cursor / Claude Desktop.
- Kiểm kê M0 (và đợt hotfix bảo mật `fix/m0-critical-security-hotfix` trên nhánh `main`) đã bộc lộ hàng loạt lỗ hổng kiến trúc cần giải quyết tận gốc khi tái kỹ nghệ sang Dart:
  1. **Lỗ hổng bảo mật đường vòng (bypass):** Các endpoint legacy `POST /api/mcp` và `POST /api/agent/execute` từng bỏ qua chính sách mặc định `read_only`, thiếu audit log hoặc thiếu kiểm soát phạm vi kho.
  2. **Thiếu đồng bộ phòng thủ IPI (Indirect Prompt Injection):** Phòng thủ 3 lớp (Policy Gate, Content Fencing `<untrusted_vault_data>`, IPI Scanning + tự động hạ cấp phiên về `read_only`) cần áp dụng đồng nhất cho cả `resources/read` lẫn mọi `tools/call` trả nội dung từ kho, trên **cả stdio và Streamable HTTP**.
  3. **Thiếu khóa phạm vi đường dẫn (`VaultRootJail`):** Các tool nhận tham số đường dẫn (`kas_studio_*`, `kas_ai_suggest_name`, v.v.) cần bị ràng buộc tuyệt đối trong thư mục gốc kho hiện hành hoặc thư mục dữ liệu hợp lệ của kho đó.
  4. **Sai lệch giao thức HTTP & annotation:** Phản hồi HTTP `204 No Content` trên endpoint `/mcp` từng gửi kèm thân body (vi phạm RFC HTTP), thiếu tùy chọn `Mcp-Session-Id`, và một số tool ghi đè tệp/studio gắn sai `destructiveHint = false`.

## Decision
1. **Port toàn bộ MCP `2026-07-28` Server sang package `packages/kas_mcp` (Dart thuần):**
   - Dùng chung lõi `kas_mcp` giữa **`apps/kas_cli`** (cho chế độ `kas mcp serve --stdio` / `--http` khởi chạy trực tiếp từ Antigravity, Cursor, Claude Desktop mà không cần bật UI) và **ứng dụng Flutter Desktop** (khi người dùng bật dịch vụ MCP tích hợp).
   - **Tương thích hợp đồng 100%:** Bảo toàn nguyên vẹn tên, JSON Schema đầu vào/đầu ra và ngữ nghĩa của toàn bộ **50 MCP tools**, **`kas_discover_tools`**, **6 static resources**, **4 resource templates**, **5 prompts**, cùng công cụ 1-click cấu hình Antigravity / Cursor / Claude Desktop.
2. **Hỗ trợ đầy đủ 2 giao vận chuẩn mực theo đặc tả MCP `2026-07-28`:**
   - **stdio:** Tự động nhận diện và xử lý đúng cả framing **NDJSON** (từng dòng JSON) lẫn **LSP `Content-Length`**; tuyệt đối không in log rác ra `stdout` (mọi log đi vào `stderr` hoặc tệp log).
   - **Streamable HTTP (`GET / POST / DELETE /mcp`):**
     - Chỉ lắng nghe trên loopback `127.0.0.1` mặc định; xác thực token + kiểm tra nghiêm ngặt `Origin` (từ chối `Origin: null` và mọi origin ngoài danh sách cho phép).
     - Sửa triệt để lỗi HTTP `204 No Content` (không gửi body trên 204).
     - Hỗ trợ quản lý phiên tùy chọn qua header `Mcp-Session-Id` (`DELETE /mcp` đóng phiên và giải phóng trạng thái).
3. **Áp dụng bắt buộc Phòng thủ 3 Lớp Hoàn chỉnh (Zero-Bypass Security Pipeline):**
   - **Lớp 1 — Policy & Confirmation Gate:** Mặc định phiên khởi động ở chế độ `read_only` (trừ khi người dùng cấp quyền tường minh qua cờ/cấu hình có xác nhận). Khai báo chính xác `readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint` cho toàn bộ 50 tools (mọi tool ghi đè tệp/studio hoặc xóa dữ liệu bắt buộc `destructiveHint: true`).
   - **Lớp 2 — `VaultRootJail` & Single-Writer Enforcement:** Mọi tham số đường dẫn từ AI Agent đều đi qua `VaultRootJail` (chuẩn hóa đường dẫn thực `resolveSymbolicLinks`, chặn traversal `..`, chặn symlink thoát kho). Mọi thao tác ghi SQLite đi qua cùng tầng Repository/Single-Writer (`ADR-005`).
   - **Lớp 3 — Content Fencing, IPI Scanner & Auto-Downgrade:**
     - Áp dụng đồng nhất trên cả `resources/read` và toàn bộ `tools/call` trả nội dung từ tài liệu/kho (kể cả OCR, diff, trích đoạn RAG, ghi chú).
     - Thoát thẻ đóng chống giả mạo bằng regex không phân biệt hoa thường/khoảng trắng (tương thích chuẩn `</untrusted_vault_data_escaped>`).
     - Khi phát hiện dấu hiệu `security.ipi_suspected`, lập tức gắn cờ cảnh báo, ghi audit log và **tự động hạ cấp `session_policy` về `read_only`** cho phần còn lại của phiên trên cả stdio lẫn HTTP.
   - **Audit Logging:** Ghi nhật ký có cấu trúc (timestamp, transport, session_id, tool_name, policy_decision, redaction/ipi flags — không lưu bí mật) vào bảng `mcp_audit_log`.
4. **Khai tử hoàn toàn các cổng legacy không chuẩn:**
   - Không tái tạo `/api/mcp` và `/api/agent/execute` cũ trong KAS NEXT; mọi tích hợp AI chỉ đi qua một cửa duy nhất là MCP `2026-07-28`.

## Alternatives
- **Giữ Python MCP server cũ chạy song song với Flutter app:** Buộc đóng gói Python runtime chỉ để phục vụ MCP, và gây ra xung đột ghi SQLite với Drift (`ADR-005`).
- **Tự định nghĩa REST API AI riêng thay cho MCP:** Phá vỡ khả năng tương thích trực tiếp với Antigravity, Cursor, Claude Desktop và các IDE chuẩn MCP.

## Consequences
- **Tích cực:** Một đường ống bảo mật duy nhất không có cửa hậu; khởi động CLI `kas mcp serve` tức thì (< 50 ms so với Python); tuân thủ đầy đủ chuẩn MCP `2026-07-28` và bảo toàn hệ sinh thái 50 tools.
- **Tiêu cực / Trade-offs:** Cần kiểm thử kỹ JSON Schema của toàn bộ 50 tools để tránh sai lệch tên trường hoặc kiểu dữ liệu khiến client IDE cũ gặp lỗi phân tích.

## Risks
- **Tranh chấp truy cập SQLite khi `apps/kas_cli` (`kas mcp serve`) chạy đồng thời với Flutter Desktop app:** *Giảm thiểu:* Khi Flutter app đang mở cùng kho, `kas_cli` ưu tiên định tuyến qua IPC/loopback Streamable HTTP của tiến trình chủ (`ADR-005`) hoặc dùng SQLite WAL + `busy_timeout` có kiểm soát khi app không chạy.
- **Bỏ sót tool mới thêm vào danh sách kiểm tra IPI:** *Giảm thiểu:* Mặc định **fail-safe** (mọi tool trả nội dung văn bản đều qua lớp fencing/IPI trừ khi được đánh dấu tường minh là metadata hệ thống thuần trong danh sách trắng có review).

## Validation Plan
- **M9:**
  - Bộ contract test tự động xác minh chữ ký & JSON Schema của 50 tools + `kas_discover_tools` + 6 resources + 4 templates + 5 prompts.
  - Bộ security test (port từ `test_v301_security_and_multivault_hotfix.py` và mở rộng): kiểm thử path traversal, symlink escape, `Origin: null`, HTTP 204 không body, bypass thẻ `</UNTRUSTED_VAULT_DATA >`, tự động hạ cấp phiên khi gặp IPI trên cả stdio và Streamable HTTP.
  - Kiểm thử end-to-end kết nối thực tế với MCP client qua cả NDJSON stdio, LSP `Content-Length` stdio, và Streamable HTTP.

## Rollback / Revisit Conditions
- Nếu đặc tả MCP cập nhật phiên bản mới sau `2026-07-28`, tầng protocol adapter trong `packages/kas_mcp` được tách riêng khỏi registry 50 tool handlers để đàm phán phiên bản (`protocolVersion` negotiation) mà không cần viết lại nghiệp vụ công cụ.
