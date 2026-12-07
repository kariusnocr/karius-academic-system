# ADR-007: `go_router` cho Điều hướng Responsive & Deep Links (`kas://`)

- Status: Accepted (2026-12-07)
- Date: 2026-12-07
- Owners: KAS project
- Related ADRs: [ADR-001, ADR-003, ADR-006]

## Context
KAS có giao diện đa phân hệ (16 tab trong SPA cũ: Dashboard, Vault Explorer, File Studio, Digitizer Workbench, Second Brain Graph/Canvas/FSRS, Vaults, Search, Catalog, Rules, Audit, Undo, AI/RAG, Account, Doctor, Settings) và phải vận hành mượt trên 2 hình thái khác biệt:
- **Windows Desktop:** NavigationRail / Sidebar cố định + hỗ trợ nhiều bảng/pane làm việc.
- **Android Mobile:** NavigationBar (Material 3 bottom bar) + Drawer + nút Back hệ thống.
Ngoài ra KAS đã định nghĩa sẵn nhiều **deep link & URI scheme** đang hoạt động:
- `kas://vault/<slug>/content/<doc_uid>#<locator>` (`ops/reader_notes.py:67`)
- `kas://vault/<slug>/note/<note_id>`
- `kas://pair?url=...&pin=...` (`web/routes_sync.py:327`)
- `io.github.kariusnocr.kas:/oauth2redirect` (`AndroidManifest.xml:58`)
- Android `ACTION_SEND` / `ACTION_SEND_MULTIPLE` (Share-to-KAS).

## Decision
1. Chọn **`go_router`** (gói chính thức do đội ngũ Flutter duy trì) làm bộ định tuyến duy nhất cho ứng dụng Flutter (Windows + Android).
2. Sử dụng `StatefulShellRoute.indexedStack` để giữ trạng thái độc lập cho các nhánh chính (Dashboard, Explorer, Library/Reader, Notes/Brain, Search, Settings) đồng thời thích ứng layout giữa Windows (`NavigationRail`) và Android (`NavigationBar`).
3. Tập trung hóa toàn bộ redirect bảo vệ phiên (**App Lock guard**) và phân giải deep links (`kas://vault/...`, `kas://pair`, Share-to-KAS intake) tại một bảng tuyến khai báo duy nhất (`kas_router.dart`).
4. Giữ OAuth callback `io.github.kariusnocr.kas:/oauth2redirect` xử lý ở tầng `kas_platform` (`flutter_appauth`) thay vì route UI thông thường.

## Alternatives
- **`Navigator 2.0` viết tay:** Nhiều boilerplate, dễ lỗi với nút Back Android và nested shell state.
- **`auto_route`:** Mạnh về type-safe nhưng phụ thuộc thêm codegen `build_runner` và không phải gói chính thức của Flutter team.

## Consequences
- **Tích cực:** Hỗ trợ sẵn deep links, App Lock redirect tập trung, bảo toàn trạng thái tab khi chuyển qua lại, xử lý nút Back Android chuẩn xác (thay thế `window.kasHandleAndroidBack()` thủ công cũ).
- **Tiêu cực / Trade-offs:** Tham số đường dẫn truyền qua URI/query cần ánh xạ cẩn thận với ký tự tiếng Việt / khoảng trắng (luôn dùng `doc_uid`/`note_id` làm path parameter, tránh nhét đường dẫn tệp thô vào path segment).

## Risks
- Xung đột khi có nhiều tab tài liệu mở trong File Studio nếu cố nhét toàn bộ danh sách tab vào URL. *Giảm thiểu:* `go_router` chỉ quản lý route cấp màn hình/đối tượng chính; danh sách tab mở bên trong File Studio quản lý bởi Riverpod state.

## Validation Plan
- **M2:** Widget tests kiểm chứng chuyển nhánh giữ state trên layout Desktop (1320×860) và Mobile (390×844), redirect App Lock, và phân giải deep link `kas://vault/test/content/uid123#page:5`.

## Rollback / Revisit Conditions
- Đánh giá lại ở M5 nếu nhu cầu multi-window desktop trên Windows đòi hỏi mô hình quản lý cửa sổ độc lập vượt khả năng `StatefulShellRoute`.
