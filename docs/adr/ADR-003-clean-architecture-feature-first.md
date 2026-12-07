# ADR-003: Clean Architecture + Feature-First Module Boundaries

- Status: Accepted (2026-12-07)
- Date: 2026-12-07
- Owners: KAS project
- Related ADRs: [ADR-001, ADR-002, ADR-006, ADR-008]

## Context
M0 đã phát hiện nhiều nút thắt kiến trúc nghiêm trọng trong mã Python hiện tại:
- Đảo ngược tầng (`core/context.py` import `StorageDB`; `core/accounts.py` & `core/logger.py` import `web/android_bridge.py`; `ops/explorer_ops.py` import `web/streaming.py` và trả mã HTTP 400/201; `store/academic_store.py` ↔ `ops/knowledge_graph.py` phụ thuộc vòng).
- 17 biến toàn cục khả biến ở `core/config.py` bị 6 module snapshot lúc import → rò rỉ dữ liệu giữa các kho khi hot-switch.
- Cần chia sẻ 100% logic nghiệp vụ giữa **Flutter Windows**, **Flutter Android** và **Full Dart CLI (`apps/kas_cli`)** — trong khi `apps/kas_cli` không thể import Flutter SDK.

## Decision
1. Áp dụng **Clean Architecture 4 tầng** (Presentation → Application → Domain ← Infrastructure) kết hợp tổ chức **Feature-First** cho từng miền nghiệp vụ (`kas_vault`, `kas_documents`, `kas_academic`, `kas_brain`, `kas_canvas`, `kas_fsrs`, `kas_file_studio`, `kas_search`, `kas_rag`, `kas_ai`, `kas_sync`, `kas_mcp`, `kas_plugins`).
2. `kas_domain` và `kas_application` là **100% pure Dart packages** (không import `package:flutter/*`) để `apps/kas_cli` và các Flutter apps dùng chung trực tiếp cùng một mã nguồn nghiệp vụ.
3. Khởi đầu với các module/package tối thiểu ở M2–M3 (`kas_core`, `kas_domain`, `kas_application`, `kas_database`, `kas_vault`, `apps/kas_app`, `apps/kas_cli`), chỉ tách thêm Melos package khi module đạt quy mô và hợp đồng ổn định.
4. Cấm tuyệt đối global mutable active-vault state; mọi use case nhận `VaultContext` bất biến qua Dependency Injection (`ADR-006`).

## Alternatives
- **Layer-First toàn cục (`models/`, `services/`, `screens/`):** Khó điều hướng khi KAS có >15 phân hệ chức năng; dễ làm phình các tệp god-object (như `app.js` 4,635L và `knowledge_graph.py` 3,067L).
- **Đưa logic nghiệp vụ trực tiếp vào Flutter Widgets / ChangeNotifiers:** Làm `apps/kas_cli` không thể tái sử dụng code và khóa chặt unit tests vào Flutter engine.

## Consequences
- **Tích cực:** `apps/kas_cli` dùng lại nguyên vẹn `kas_domain`/`kas_application`/`kas_database`; test đơn vị chạy siêu nhanh bằng `dart test` không cần Flutter; triệt tiêu 100% phụ thuộc vòng và lỗi hot-switch kho.
- **Tiêu cực / Trade-offs:** Cần thêm mã chuyển đổi (DTO/mapper) giữa hàng Drift và entity Domain ở tầng Infrastructure.

## Risks
- Over-engineering tạo quá nhiều boilerplate cho các CRUD đơn giản nếu lạm dụng tầng trung gian. *Giảm thiểu:* Chỉ tạo UseCase khi có quy tắc nghiệp vụ/orchestration; giữ DTO đơn giản.

## Validation Plan
- Ở M2, chứng minh `dart test` chạy độc lập trên `kas_domain`, `kas_application`, và `apps/kas_cli` mà không cần `flutter_test`.
- Kiểm tra đồ thị phụ thuộc `pubspec.yaml` trong CI (không có cạnh nào từ `domain` sang `flutter` hoặc `infrastructure`).

## Rollback / Revisit Conditions
- Điều chỉnh ranh giới gộp/tách package (ví dụ gộp `kas_canvas` và `kas_fsrs` vào `kas_brain` nếu chi phí Melos vượt lợi ích) sau khi hoàn tất M5 MVP.
