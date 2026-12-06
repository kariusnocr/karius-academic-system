# HƯỚNG DẪN CÀI ĐẶT & SỬ DỤNG — KARIUS ACADEMIC SYSTEM (KAS `v3.0.0`)

## 1. Cài đặt theo nền tảng

### Windows 10 / 11 (Khuyến nghị — an toàn Smart App Control)

> [!IMPORTANT]
> **Windows 11 Smart App Control (SAC)** chặn tệp `.exe` chưa ký số thương mại. Bộ cài KAS sử dụng Python chính chủ + máy chủ thuần chuẩn (`--stdlib`) + cửa sổ Microsoft Edge (`--app`) nên hoạt động trực tiếp mà **không cần tắt Smart App Control**.

- **Cài đặt 1 lệnh PowerShell** (tự cài KAS, công cụ CLI, OCR tiếng Việt và lối tắt **`KAS`** trên Desktop):
  ```powershell
  irm https://raw.githubusercontent.com/kariusnocr/karius-academic-system/main/packaging/windows/install_windows_sac_safe.ps1 | iex
  ```
- **Cài ngoại tuyến (Offline ZIP)**: Tải `kas-windows-sac-safe.zip` từ [GitHub Releases](https://github.com/kariusnocr/karius-academic-system/releases/latest) → giải nén → nhấp đúp **`Cai_Dat_KAS_Windows11.cmd`**.

### Android 8.0+ (Điện thoại & Máy tính bảng)

1. **Ứng dụng Android gốc (`kas-android.apk` · tên hiển thị `KAS`)**: Tải từ [GitHub Releases](https://github.com/kariusnocr/karius-academic-system/releases/latest/download/kas-android.apk) và chạm để cài đặt. Ứng dụng nhúng sẵn Python 3.11 + SQLite, hỗ trợ SAF, Share-to-KAS, quét QR/ISBN và tự cập nhật tại chỗ nhờ chứng chỉ ký số SHA-1 cố định.
2. **Android Termux (1 lệnh)**:
   ```bash
   curl -fsSL https://raw.githubusercontent.com/kariusnocr/karius-academic-system/main/packaging/android/install_android_termux.sh | bash
   ```

### Cài từ mã nguồn Python hoặc tệp thực thi Windows độc lập

- Tải tệp `kas-windows-x64.exe` từ [GitHub Releases](https://github.com/kariusnocr/karius-academic-system/releases/latest) và đối chiếu mã băm trong `SHA256SUMS.txt`.
- Hoặc cài đặt trực tiếp bằng Python 3.11+:
  ```powershell
  pip install -e ".[all]"
  ```

---

## 2. Kết nối Kho dữ liệu, Tài khoản & Cài đặt

### A. Kết nối Đa kho (5 Backends)
```bash
kas vault add "Kho Sách" "E:\SÁCH"                                              # Thư mục cục bộ / NAS
kas vault add "Kho Drive" "https://drive.google.com/drive/folders/<FOLDER_ID>"  # Google Drive
kas quet --tang-cuong                                                           # Lập chỉ mục SQLite FTS5
kas db search "triet hoc"                                                       # Tìm kiếm toàn văn
```
Ngoài Local FS và Google Drive, KAS hỗ trợ **WebDAV** (Nextcloud/ownCloud), **S3 / Cloudflare R2 / MinIO** và **`rclone`** trong mục *Kho Dữ Liệu*.

### B. Google Drive OAuth 2.0 & Khóa ứng dụng (App Lock)
- Mở tab **Tài Khoản & Kết Nối** để nạp `credentials.json` (OAuth Client loại *Desktop App*) và bấm **Đăng nhập Google**; mã phiên được lưu cục bộ tại `~/.config/kas/token.json`.
- Bật khóa ứng dụng cục bộ (PBKDF2-HMAC-SHA256, 200.000 vòng) hoặc quản lý qua CLI:
  ```bash
  kas account register admin --password "<mat-khau>" --require-login
  kas account lock on|off
  kas account connect-github --token "<ghp_...>"
  kas account status
  ```

### C. Cài đặt & Bảng lệnh toàn cục (`Ctrl+K`)
- Nhấn **`Ctrl+K`** trong giao diện KAS để tìm nhanh tệp FTS5, chuyển kho, đổi giao diện **Obsidian Ink (Tối) / Archival Paper (Sáng)** hoặc chạy lệnh `kas ...` trực tiếp.
- Nhấn **`Ctrl+B`** để thu gọn/mở rộng thanh điều hướng bên trái.
```bash
kas settings show
kas settings set theme light
kas settings check-update
```

---

## 3. Duyệt kho, Không gian Học thuật & Quy tắc Đặt tên

- **Vault Explorer v2 (`kas duyet`)**: Duyệt cây thư mục, lọc không dấu, xem trước đa định dạng (Ảnh, PDF, Audio/Video, Office, Markdown, ZIP), thao tác tệp an toàn qua `.kas_quarantine/` kèm hoàn tác (`kas undo list`).
- **Không gian Học thuật**: Mở **Reader Studio** để ghi chú theo định dạng `[[Wikilinks]]` (xuất Obsidian), tra cứu/trích dẫn **DOI / ISBN / arXiv → BibTeX / RIS / APA 7 / IEEE**, xem **Bases/Kanban** và tự động phân loại với **Smart Rules**.
- **Quy tắc đặt tên V6 & Danh Mục V7**:
  ```bash
  kas rules presets
  kas rules apply-preset general_clean
  kas rules test "01_bai_tap_cuoi_ky.PDF"
  kas danh-muc-chuan
  ```

---

## 4. Số hóa & KAS Digitizer Studio (`kas so-hoa` / `kas studio`)

- **Số hóa cuốn chiếu sách/tài liệu lớn (`kas so-hoa`)**:
  ```bash
  kas so-hoa plan --input sach.pdf --work-dir ./du_an_so_hoa --scan-toc
  kas so-hoa process-rolling --work-dir ./du_an_so_hoa
  kas so-hoa assemble-master --work-dir ./du_an_so_hoa --confirmed
  ```
- **KAS Digitizer Studio (`kas studio` / `kas-studio`)**: Hỗ trợ OCR 2 cột, HTR chữ viết tay, gỡ băng ghi âm ASR + phân tách diễn giả, phân tích ảnh/video slide+audio và xuất đồng loạt **Word (`.docx`), PDF Unicode, PowerPoint (`.pptx`), Markdown/HTML/SRT**:
  ```bash
  kas studio pipeline tai_lieu.md --out-dir ./outputs --formats docx,pdf,pptx,md
  kas studio htr trang_vo.jpg -o ./outputs/ghi_chep.docx
  kas studio transcribe bai_giang.mp3 -o ./outputs/bien_ban.docx
  ```

---

## 5. Hybrid RAG, Study Studio & Máy chủ MCP `2026-07-28`

- **Hybrid RAG cục bộ**: Kết hợp FTS5 BM25 + Vector RRF (`k=60`), hỗ trợ Study Studio (tóm tắt có trích dẫn, ma trận so sánh, Mermaid Mindmap, Flashcards Anki).
- **Trợ lý AI & MCP Server** (stdio + Streamable HTTP `/mcp`, 26 công cụ cho Claude Desktop, Cursor, Antigravity):
  ```bash
  kas ai config --provider gemini --model gemini-2.5-flash --api-key "<API_KEY>"
  kas ai ask "Thống kê kho hiện tại và kiểm tra lỗi đặt tên"
  kas mcp config --client claude
  kas mcp serve
  ```

---

## 6. Ghép nối Android Wi-Fi LAN, Đồng bộ 2 chiều & Plugin

- **Chứng chỉ Android cố định (`io.github.kariusnocr.kas`)**:
  - **SHA-1**: `FF:D4:BA:CE:3C:48:C1:53:AF:BC:44:B3:AD:FE:6D:5C:31:8B:61:BC`
  - **SHA-256**: `EC:65:9D:B8:08:53:33:6C:CE:BA:66:46:F2:3F:19:21:D6:2F:12:D3:DB:8B:6C:08:BE:7F:1F:51:14:1E:A0:96`
- **Ghép nối PC ↔ Android (PIN 6 số / QR & tự tìm UDP `8766`)**:
  ```bash
  kas android info                    # Xem trạng thái, SHA-1, IP LAN & mã ghép đôi
  kas android init-vault              # Khởi tạo kho cục bộ trên Android
  kas android serve --port 8765       # Mở máy chủ LAN + khám phá UDP 8766
  ```
- **Đồng bộ 2 chiều (`kas sync`) & Plugin (`kas plugins`)**:
  ```bash
  kas sync status
  kas plugins list
  ```

---

## 7. Cập nhật Tự động, Nhật kí Lỗi & Gỡ Cài Đặt An Toàn

- **Cập nhật xác thực SHA-256 (`kas update`)**:
  ```bash
  kas update --check                  # Kiểm tra phiên bản mới từ GitHub Releases
  kas update                          # Tải, xác thực SHA256SUMS.txt và nâng cấp
  kas update --rollback               # Quay về phiên bản trước đó
  ```
- **Nhật kí hệ thống & báo lỗi (`kas logs`, xoay vòng `2 MB × 3`, tự ẩn token/mật khẩu)**:
  ```bash
  kas logs --level ERROR --limit 50
  kas logs export --format txt
  ```
- **Gỡ cài đặt an toàn (`kas uninstall`)** *(không bao giờ xóa tài liệu cục bộ hay dữ liệu trên Cloud)*:
  - Trên Windows: *Settings → Apps → Installed Apps → Karius Academic System (KAS) → Uninstall*, hoặc trong tab *Cài Đặt*, hoặc chạy lệnh PowerShell:
    ```powershell
    irm https://raw.githubusercontent.com/kariusnocr/karius-academic-system/main/packaging/windows/uninstall_windows_sac_safe.ps1 | iex
    ```
  - Qua CLI đa nền tảng:
    ```bash
    kas uninstall                       # Xem trước danh sách thành phần
    kas uninstall --thuc-thi            # Gỡ phần mềm (giữ cấu hình & chỉ mục)
    kas uninstall --xoa-sach --thuc-thi # Gỡ sạch cả ~/.config/kas và ~/.local/share/kas
    ```
