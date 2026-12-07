# Rule 01 — Architecture, Module Boundaries & CLI Scope

> **Áp dụng cho:** Toàn bộ mã nguồn KAS NEXT trên nhánh `reengineering/kas-next` (Flutter/Dart + Rust).  
> **Tham chiếu ADR:** `ADR-001`, `ADR-002`, `ADR-003`, `ADR-006`, `ADR-007`, `ADR-008`.

## 1. Quy Tắc Chiều Phụ Thuộc (Clean Architecture)

```text
Presentation (Flutter UI / kas_cli)
        │
        ▼
Application (Riverpod UseCases / Commands / Queries / Job Orchestration)
        │
        ▼
Domain (Pure Dart Entities, Value Objects, Repository Contracts, Domain Services)
        ▲
        │ (implements interfaces only)
Infrastructure (Drift SQLite, Vault Adapters, Dio HTTP, Platform Channels, Rust FFI Facades)
```

- **Cấm đảo ngược tầng:**
  - `kas_domain` **KHÔNG** được import `package:flutter/*`, `package:drift/*`, `package:dio/*`, `package:riverpod/*`, hay FFI bindings.
  - `kas_application` chỉ phụ thuộc `kas_domain` (và `riverpod` thuần Dart — không import `flutter/material.dart`), để **`apps/kas_cli`** tái sử dụng 100% use cases mà không kéo Flutter SDK!
  - `kas_database` không được import ngược lên `kas_brain`, `kas_academic` hay `kas_file_studio` (loại bỏ vòng phụ thuộc `store ↔ ops` của legacy).
  - Không tạo biến toàn cục khả biến cho kho đang hoạt động (cấm mô hình `core/config.py:ROOT_NAME`); mọi thao tác nhận `VaultContext` bất biến qua DI.

## 2. Ranh Giới Module Logic

Khởi đầu bằng thư mục feature/module rõ ranh giới (tách thành Dart packages bằng Melos khi số package ≥ 4):

| Nhóm | Module | Trách nhiệm duy nhất |
| :--- | :--- | :--- |
| **Apps** | `apps/kas_desktop`, `apps/kas_mobile`, `apps/kas_cli` | Vỏ khởi chạy Windows, Android (có thể dùng chung 1 Flutter app multi-platform với entrypoint/layout responsive) và **full Dart CLI `kas`** (`package:args`) |
| **Core & App** | `kas_core`, `kas_domain`, `kas_application` | Primitives, logging/redaction, settings, entities/contracts, Riverpod use cases & isolate job queue |
| **Data & Vault** | `kas_database`, `kas_vault`, `kas_platform` | Drift SQLite WAL + FTS5, `StorageAdapter` (LocalFS, Android SAF, Google Drive API, WebDAV, S3, rclone), Windows/Android native bridges |
| **Knowledge** | `kas_documents`, `kas_academic`, `kas_brain`, `kas_canvas`, `kas_fsrs`, `kas_file_studio`, `kas_digitizer` | Document Library, Citations/Naming V8/Catalog V7/Smart Rules, Notes/Graph/PPR/Dataview, JSON Canvas 1.0, Hybrid FSRS, File Studio, Digitizer IR v2 (+ Python worker bridge chuyển tiếp) |
| **AI & Ext** | `kas_search`, `kas_rag`, `kas_ai`, `kas_sync`, `kas_mcp`, `kas_plugins` | FTS5/Vector/NFC search, Hybrid RAG & Study Studio, AI Provider abstraction, HLC/CRDT + Bisync + LAN TLS/PAKE, MCP `2026-07-28`, Capability Plugin SDK |
| **Native** | `rust/kas_ffi`, `rust/kas_file_engine`, ... | Chỉ thêm crate sau khi có profiling + Dart baseline + benchmark + ADR được duyệt |

## 3. Hợp Đồng CLI Đầy Đủ (`apps/kas_cli`)

- `apps/kas_cli` viết thuần Dart (`package:args`), gọi trực tiếp `kas_application` & `kas_domain` (0 phụ thuộc Flutter UI engine).
- Tương thích ngược tên lệnh chính và cờ `--kho` / `--vault` của `kas` v3.0 (52 lệnh + bí danh); các tác vụ OCR/HTR/ASR nặng gọi qua `kas_digitizer` worker bridge có version cho đến khi PoC native đạt chất lượng.
- Không đột biến `sys.argv`/env toàn cục; trả mã thoát POSIX chuẩn (`0` thành công, khác `0` lỗi) và hỗ trợ `--json` ổn định.
