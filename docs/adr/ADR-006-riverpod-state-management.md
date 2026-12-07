# ADR-006: Riverpod làm tầng State Management & Dependency Injection

- Status: Accepted (2026-12-07)
- Date: 2026-12-07
- Owners: KAS project
- Related ADRs: [ADR-001, ADR-003, ADR-005, ADR-008]

## Context
M0 cho thấy SPA cũ (`web/static/app.js` 4,635L + 12 ES modules) quản lý trạng thái bằng hàng chục biến toàn cục (`_vaultsCache`, `_expState`, `fsState`, `proState`, ...) kết hợp monkey-patch hàm toàn cục giữa các module (ví dụ `rag_studio.js` và `academic_workspace.js` cùng bọc `loadExplorerPreview`), còn backend Python dùng 17 biến toàn cục khả biến ở `core/config.py`. Trong KAS NEXT:
- Cần quản lý trạng thái bất đồng bộ phức tạp (Streams từ Drift, chuyển kho nóng đa kho không rò rỉ dữ liệu, tác vụ nền có progress/cancellation).
- Cần một cơ chế Dependency Injection sạch hoạt động được ở **cả Flutter UI lẫn pure Dart CLI (`apps/kas_cli`)** và dễ override trong unit tests.

## Decision
1. Sử dụng **Riverpod** (`package:riverpod` ở `kas_application` thuần Dart; `package:flutter_riverpod` ở tầng Presentation Flutter).
2. Mọi trạng thái theo kho (DB, Repositories, Explorer, Search, Notes) được scoped theo **`activeVaultContextProvider`** (hoặc `.family` theo `vaultId`), bảo đảm chuyển kho tự động hủy (dispose) và tái khởi tạo tài nguyên sạch sẽ không rò rỉ dữ liệu kho cũ.
3. Sử dụng `AsyncNotifier` / `StreamProvider` gắn trực tiếp vào reactive streams của Drift và `ProviderContainer` thuần Dart cho `apps/kas_cli` và unit tests.
4. Tránh lạm dụng code generation phức tạp ở bước đầu nếu không cần thiết (ưu tiên API Riverpod chuẩn rõ ràng, cân nhắc `riverpod_generator` sau khi đánh giá tốc độ `build_runner` cùng Drift ở M2).

## Alternatives
- **BLoC (`flutter_bloc`):** Mạnh về luồng event chặt chẽ nhưng nhiều boilerplate cho >15 phân hệ và không có đồ thị phụ thuộc DI đa kho tự nhiên như Riverpod providers.
- **Provider (`package:provider`):** Phụ thuộc `BuildContext` của Flutter nên **không dùng được trong `apps/kas_cli`** và dễ lỗi runtime `ProviderNotFoundException`.
- **GetX:** Trộn lẫn routing, DI, state vào global singleton — lặp lại đúng anti-pattern global state của hệ thống cũ.

## Consequences
- **Tích cực:** Compile-time safe DI không cần `BuildContext`; dùng chung `ProviderContainer` giữa Flutter UI và `apps/kas_cli`; chuyển kho nóng an toàn 100%; dễ mock repositories trong tests bằng `overrides`.
- **Tiêu cực / Trade-offs:** Cần quy ước rõ khi nào dùng `autoDispose` vs `keepAlive` (ví dụ `VaultDatabaseManager` phải `keepAlive`, còn màn hình PDF/Search dùng `autoDispose`) để tránh rò rỉ bộ nhớ hoặc đóng DB quá sớm.

## Risks
- Chuỗi phụ thuộc provider phức tạp giữa các feature nếu không tuân thủ `Rule 01` (Application chỉ đọc Domain/Infra interfaces).

## Validation Plan
- **M2 PoC nhỏ:** Dựng `ProviderContainer` chạy song song trên Flutter shell (Windows/Android) và `apps/kas_cli`, kiểm thử chuyển nóng giữa 2 kho (`vault A` ↔ `vault B`) xác nhận 0 rò rỉ state và 0 lỗi dispose.

## Rollback / Revisit Conditions
- Xem xét lại nếu PoC M2 cho thấy xung đột `build_runner` nặng hoặc nhóm phát triển gặp khó khăn rõ rệt về debug đồ thị provider; khi đó tầng `kas_domain` hoàn toàn không bị ảnh hưởng vì không phụ thuộc Riverpod.
