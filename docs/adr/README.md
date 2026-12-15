# Architecture Decision Records (ADRs) — KAS NEXT

> Toàn bộ ADR dưới đây được soạn thảo trong **M1 (Governance & Architecture)** trên cơ sở bằng chứng kiểm kê thực tế từ **M0** (`docs/migration/`) và các quyết định định hướng của chủ dự án ngày `2026-12-07`.  
> **Quy tắc:** Mọi ADR khởi tạo ở trạng thái **`Proposed`** — chỉ chuyển sang **`Accepted`** sau khi chủ dự án duyệt (và hoàn tất PoC/benchmark đối với các ADR có yêu cầu xác thực thực nghiệm).

| ID | Tiêu đề | Trạng thái | Mốc liên quan |
| :--- | :--- | :---: | :---: |
| [ADR-001](ADR-001-flutter-dart-rust-target-platform.md) | Flutter/Dart + Rust làm nền tảng đích, Full Dart CLI, Windows Trusted Signing/MSIX & Android API 35 | `Accepted` | M1–M2 |
| [ADR-002](ADR-002-modular-monolith.md) | Modular Monolith thay vì Microservices | `Accepted` | M1–M2 |
| [ADR-003](ADR-003-clean-architecture-feature-first.md) | Clean Architecture + Feature-First Module Boundaries | `Accepted` | M1–M2 |
| [ADR-004](ADR-004-local-first-architecture.md) | Kiến trúc Local-First, Bảo mật Bí mật & Kiểm soát Dữ liệu Egress | `Accepted` | M1–M10 |
| [ADR-005](ADR-005-sqlite-drift-single-writer.md) | SQLite + Drift (Single-Writer Ownership, WAL, FTS5 & 16 KB ELF Alignment) | `Accepted` | M3 |
| [ADR-006](ADR-006-riverpod-state-management.md) | Riverpod làm tầng State Management & Dependency Injection | `Accepted` | M2 |
| [ADR-007](ADR-007-go-router-navigation.md) | `go_router` cho Điều hướng Responsive & Deep Links (`kas://`) | `Accepted` | M2 |
| [ADR-008](ADR-008-repository-pattern-and-hybrid-fsrs.md) | Repository Pattern, Domain Contracts & Hybrid FSRS Scheduler | `Accepted` | M3–M5 |
| [ADR-009](ADR-009-multi-vault-storage-adapter.md) | Multi-Vault Storage Adapter (Local FS, Android SAF, Google Drive API & Cloud) | `Accepted` | M4 |
| [ADR-010](ADR-010-versioned-data-migration.md) | Chiến lược Versioned Data Migration (Schema v9 → Target v10+) & Integrity Verification | `Accepted` | M3 |
| [ADR-011](ADR-011-hlc-crdt-sync-and-lan-transport.md) | Đồng bộ HLC/CRDT, Shared Test Vectors & Giao vận LAN TLS/PAKE | `Accepted` | M8 |
| [ADR-012](ADR-012-sqlite-vector-search-strategy.md) | Chiến lược Vector Search trên SQLite (`sqlite-vec` vs Rust SIMD) & Vietnamese NFC RAG | `Accepted` | M7 |
| [ADR-013](ADR-013-native-ffi-multimodal-processing.md) | Rust FFI PoC (M2.5), `pdfrx` PDF Engine & Python Compatibility Worker cho OCR/HTR/ASR | `Accepted` | M2.5 / M6 |
| [ADR-014](ADR-014-dart-mcp-server-and-security.md) | Dart MCP `2026-07-28` Server (stdio + Streamable HTTP) & Phòng thủ 3 Lớp Hoàn chỉnh | `Accepted` | M9 |
| [ADR-015](ADR-015-dart-plugin-sdk-capability-model.md) | Dart Plugin SDK & Mô hình Capability Ít Đặc Quyền (Thay Dynamic Python Execution) | `Accepted` | M9 |
| [ADR-016](ADR-016-digitizer-ssot-multichannel-and-self-evolution.md) | KAS – Digitizer Studio SSOT Đa Kênh (4 Phương Thức), Canonical IR v2.2, Lưu Mã Nguồn Dự Án & Tự Hoàn Thiện 4 Tầng | `Accepted` | R0–R7 |
| [ADR-017](ADR-017-kas-unbound-adaptive-intelligence-integration.md) | Tích Hợp KAS Unbound AI (1.1.0 Lineage), Quy Trình Nội Dung 18+ v2.0 & Tinh Gọn Hai Phiên Bản (Compact / Advanced) trong SSOT v1.3.0 | `Accepted` | R8 |
| [ADR-018](ADR-018-caci-multidisciplinary-and-invariant-governance.md) | Contextual Adult Content Intelligence (CACI), Giảm Từ Chối Nhầm (Operation-Level Routing) & Quản Trị Invariant-Aware (SSOT v1.3.1) | `Accepted` | R9 |


