# KAS NEXT --- Master Re-engineering Plan (Flutter/Dart + Rust)

## Tài liệu bàn giao cho Google Antigravity

**Dự án:** Karius Academic System (KAS)\
**Repository:** https://github.com/kariusnocr/karius-academic-system\
**Mục tiêu:** Cải tổ toàn diện KAS theo kiến trúc Flutter/Dart, triển
khai theo từng giai đoạn an toàn, bảo toàn dữ liệu và chức năng hiện có.

> **Chỉ thị quan trọng:** Đây là tài liệu định hướng và đặc tả công việc
> cho Agent. Không được hiểu rằng các thay đổi đã được thực hiện. Trước
> khi sửa mã nguồn, Agent phải kiểm kê repository thực tế, xác minh mọi
> giả định và trình bày kế hoạch cụ thể. Không được xóa hoặc thay thế hệ
> thống cũ trong giai đoạn đầu.

------------------------------------------------------------------------

# 1. Vai trò và cách làm việc của Agent

Bạn là **Principal Software Architect, Staff Flutter Engineer, Migration
Engineer và QA Lead** chịu trách nhiệm hỗ trợ tái cấu trúc KAS.

Làm việc theo mô hình phối hợp:

1.  **Planner:** khảo sát repository, xác định hiện trạng, lập kế hoạch
    và phân rã nhiệm vụ.
2.  **Architect:** thiết kế kiến trúc đích, hợp đồng module, ADR và
    chiến lược migration.
3.  **Developer:** triển khai từng module theo phạm vi đã được duyệt.
4.  **Reviewer:** rà soát code, bảo mật, tương thích, hiệu năng và khả
    năng bảo trì.
5.  **QA:** kiểm thử chức năng, dữ liệu, nền tảng và hồi quy.

Có thể dùng nhiều Agent song song khi các phần việc độc lập và interface
đã được thống nhất. Không để nhiều Agent cùng sửa một vùng mã nguồn hoặc
schema nếu chưa có cơ chế phối hợp rõ ràng.

## Nguyên tắc giao việc

-   Bắt đầu bằng **Analyze → Plan → Approve → Implement → Test →
    Report**.
-   Với nhiệm vụ lớn: lập kế hoạch tổng thể trước, sau đó chia thành các
    task nhỏ có tiêu chí nghiệm thu.
-   Không tự ý mở rộng phạm vi.
-   Không tự ý thay đổi kiến trúc đã được chốt trong ADR.
-   Nếu phát hiện mâu thuẫn giữa tài liệu và mã nguồn, ưu tiên bằng
    chứng từ repository hiện tại; ghi nhận sai khác và đề xuất cập nhật
    tài liệu.
-   Không tuyên bố hoàn thành nếu chưa chạy kiểm thử phù hợp và cung cấp
    bằng chứng.
-   Ưu tiên cân bằng tốc độ và chất lượng; không over-engineering, nhưng
    không đánh đổi tính toàn vẹn dữ liệu.

------------------------------------------------------------------------

# 2. Bối cảnh và hiện trạng KAS

KAS là một hệ thống phục vụ học tập, nghiên cứu và quản trị tri thức cá
nhân. Repository hiện hữu đã có nhiều thành phần và tính năng; đây là
**dự án đang hoạt động cần tái kiến trúc**, không phải dự án mới xây từ
đầu.

Các tài liệu công khai của repository từng mô tả hệ thống với những
thành phần sau. Đây chỉ là **danh sách giả thuyết để kiểm kê**, không
phải sự thật đã được xác minh ở phiên làm việc hiện tại:

-   Python 3.11+ làm core/backend.
-   SQLite, WAL, FTS5.
-   FastAPI hoặc HTTP server dựa trên Python/stdlib.
-   SPA dùng HTML/CSS/ES Modules, PWA.
-   Windows Desktop Shell.
-   Android APK tích hợp Python/Chaquopy và Android Bridge.
-   Multi-vault: Local/NAS, Google Drive, WebDAV, S3/R2/MinIO, rclone.
-   Digitizer Studio: OCR, HTR, ASR, VAD, xử lý hàng loạt và tạo tài
    liệu.
-   File Studio: PDF, EPUB, PPTX, ảnh, âm thanh, video, ZIP/TAR,
    Markdown, code, JSON/YAML/XML/CSV/XLSX/DOCX; diff, regex, SHA-256,
    snapshots, undo.
-   Second Brain: Wikilinks, backlinks, graph, PageRank, daily notes,
    MOC, đồng bộ Obsidian.
-   Canvas, FSRS, Dataview, GraphRAG.
-   Hybrid RAG: BM25 + vector retrieval + GraphRAG.
-   MCP server, plugin SDK.
-   Android: SAF, Share-to-KAS, QR/ISBN, bisync, App Lock.

Tài liệu công khai trước đây có các thông tin chưa nhất quán, ví dụ
phiên bản schema SQLite và số lượng API routes. Vì vậy, Agent phải xác
minh bằng code, migration scripts, tests, runtime behavior và Git
history; không được sao chép số liệu trong README/Developer Guide thành
kết luận nếu chưa kiểm chứng.

## Những gì phải kiểm kê

-   Cấu trúc repository và trạng thái Git.
-   Entry points, build scripts, dependency manifests.
-   Python packages, UI, API routes, CLI, desktop shell, Android
    project.
-   Database schema, migration history, indexes, FTS, triggers, views.
-   Data models, identifiers, serialization formats.
-   Storage adapters và semantics của từng backend.
-   Sync protocol, HLC/CRDT, conflict resolution, tombstones,
    watermarks.
-   AI/RAG pipelines, embeddings, vector store, prompt templates.
-   MCP tools/resources/prompts và transport.
-   Plugin contracts, permissions, extension points.
-   Test suite, fixtures, CI/CD, release process.
-   Các tính năng đã hoàn thiện, đang phát triển, lỗi, deprecated và
    không còn sử dụng.
-   Các định dạng dữ liệu/tệp mà người dùng đang có thể lưu trữ.

------------------------------------------------------------------------

# 3. Mục tiêu tái kiến trúc

## 3.1. Đích kiến trúc

Chuyển dần toàn bộ hệ thống sang:

-   **Flutter + Dart** cho ứng dụng Windows và Android.
-   **Dart-first:** nghiệp vụ cốt lõi và lớp ứng dụng mới viết bằng
    Dart.
-   **Local-first:** dữ liệu cốt lõi hoạt động offline, đồng bộ là một
    lớp riêng.
-   **Modular Monolith:** một ứng dụng logic thống nhất, chia module rõ
    ràng; chưa chuyển sang microservices.
-   **Clean Architecture + Feature-first:** tách presentation,
    application, domain và infrastructure.
-   **Database-first migration discipline:** schema, migration và tính
    toàn vẹn dữ liệu được quản trị như một sản phẩm độc lập.
-   **Adapter-based infrastructure:** storage, AI provider, search
    engine, sync transport và platform APIs được trừu tượng hóa.

## 3.2. Không làm

-   Không big-bang rewrite.
-   Không xóa SPA/PWA hoặc Python core ngay từ đầu.
-   Không bỏ dữ liệu cũ để tạo database rỗng.
-   Không thay đổi định danh tài liệu, vault, người dùng hoặc bản ghi
    nếu không có migration map.
-   Không thay thế thuật toán sync, HLC/CRDT hoặc conflict resolution
    bằng giải pháp đơn giản hơn khi chưa có kiểm chứng tương đương.
-   Không giả định mọi thư viện Flutter/Dart đều hỗ trợ Windows và
    Android như nhau.
-   Không đưa dynamic code loading tùy tiện vào plugin system.
-   Không đưa AI/GraphRAG/OCR/ASR vào MVP nếu chưa cần thiết.

## 3.3. Chiến lược chuyển đổi

Duy trì hệ thống hiện tại trong giai đoạn chuyển tiếp. Xây Flutter app
song song, dùng chung dữ liệu thông qua migration/importer hoặc
interface được kiểm soát. Chuyển từng nhóm chức năng, kiểm chứng feature
parity, rồi mới cut over. Chỉ nghỉ hưu SPA/Python components khi đã đạt
các điều kiện release và rollback.

Python có thể được giữ tạm thời như một **worker/bridge độc lập** cho
các tác vụ khó chuyển như OCR/HTR/ASR, nếu PoC chứng minh Dart/native/Rust
chưa đạt chất lượng hoặc hiệu năng. Đây là ngoại lệ chuyển tiếp, không
phải kiến trúc đích.

Rust không phải backend thứ hai và không được biến KAS thành hệ thống
đa dịch vụ không cần thiết. Ưu tiên Rust library được nhúng vào ứng dụng
qua FFI; chỉ dùng process/worker riêng khi cần isolation, crash boundary,
khả năng tái sử dụng độc lập hoặc workload dài hạn.

------------------------------------------------------------------------

# 4. Kiến trúc mục tiêu

## 4.1. Các tầng

1.  **Presentation**
    -   Flutter UI.
    -   Responsive layouts cho Windows và Android.
    -   Navigation, view models/controllers, accessibility và design
        system.
2.  **Application**
    -   Use cases.
    -   Commands/queries.
    -   Job orchestration.
    -   State management bằng Riverpod.
    -   Validation và application-level policies.
3.  **Domain**
    -   Entities, value objects, domain services, domain events.
    -   Quy tắc nghiệp vụ độc lập framework.
    -   Không phụ thuộc Flutter, SQLite hay network.
4.  **Infrastructure**
    -   Repository implementations.
    -   SQLite/Drift.
    -   File system và vault adapters.
    -   Cloud storage adapters.
    -   Native bridges, FFI, HTTP clients.
    -   AI provider implementations.
5.  **Rust Core Engine (selective native layer)**
    - Các engine độc lập với UI và framework Flutter.
    - Chỉ chứa thuật toán/workload đã được xác định có lợi ích khi viết bằng Rust.
    - Cung cấp API ổn định qua FFI; không expose cấu trúc nội bộ Rust trực tiếp.
    - Có unit tests, integration tests, benchmarks và cross-platform build riêng.
    - Không nắm quyền sở hữu database chính nếu database đang do Drift quản lý.
6.  **Data & External Systems**
    -   SQLite local database.
    -   Local file vaults.
    -   Cloud/NAS storage.
    -   External AI providers và sync endpoints.

## 4.2. Module logic đề xuất

Không bắt buộc tạo tất cả thành package độc lập ngay ngày đầu. Có thể
bắt đầu bằng feature/module folders trong monorepo, sau đó tách package
khi có lợi ích thực tế.

-   `kas_core`
-   `kas_domain`
-   `kas_application`
-   `kas_database`
-   `kas_vault`
-   `kas_documents`
-   `kas_file_studio`
-   `kas_digitizer`
-   `kas_academic`
-   `kas_brain`
-   `kas_canvas`
-   `kas_fsrs`
-   `kas_search`
-   `kas_rag`
-   `kas_ai`
-   `kas_mcp`
-   `kas_sync`
-   `kas_plugins`
-   `kas_platform`

## 4.3. Stack công nghệ đề xuất

  -------------------------------------------------------------------------------
  Lĩnh vực                Lựa chọn định hướng       Ghi chú
  ----------------------- ------------------------- -----------------------------
  Ngôn ngữ/UI             Dart, Flutter, Material 3 Nền tảng chính cho Windows +
                                                    Android

  State management        Riverpod                  Chốt sau ADR và PoC nhỏ

  Routing                 go_router                 Deep links và navigation

  Database                SQLite + Drift            Migration có version, kiểm
                                                    thử cả hai nền tảng

  Full-text search        SQLite FTS5               Kiểm tra cách đóng gói SQLite
                                                    trên Windows/Android

  Vector search           Adapter cho sqlite-vec    Bắt buộc PoC và benchmark
                          hoặc lựa chọn tương đương 

  Rust core                Rust stable + Cargo        Dùng cho engine được benchmark
                                                    và phê duyệt; không dùng cho UI

  Flutter-Rust bridge      flutter_rust_bridge hoặc   PoC Windows + Android; đánh giá
                          C ABI/FFI thuần             ABI, ownership, async, errors,
                                                    cancellation và build pipeline

  Rust testing             cargo test, clippy,        Unit/integration tests, fuzzing
                          rustfmt, criterion         và benchmark khi phù hợp

  Networking              Dio hoặc package:http     Chuẩn hóa timeout, retry,
                                                    cancellation

  Serialization           json_serializable         Versioned serialization

  PDF                     pdfrx hoặc thư viện đã    Kiểm tra render, annotation,
                          kiểm chứng                search, platform support

  File access             dart:io, file_selector và Android SAF cần adapter riêng
                          native APIs               

  Graph                   Dart graph                Benchmark với dữ liệu lớn
                          model/algorithms          

  AI                      Provider abstraction      Không khóa vào một nhà cung
                                                    cấp

  MCP                     Dart                      PoC stdio và Streamable HTTP
                          implementation/protocol   
                          adapter                   

  CLI                     package:args              Chỉ khi phạm vi CLI được giữ

  Logging                 logging hoặc giải pháp    Có levels, redaction,
                          tương đương               structured context

  Testing                 test, flutter_test,       Unit/widget/integration/e2e
                          integration_test          

  Monorepo                Melos                     Áp dụng khi số package đủ lớn
  -------------------------------------------------------------------------------

**Quy tắc:** Mọi thư viện trọng yếu phải được kiểm tra license,
maintenance, API stability, platform support, binary size và hiệu năng
trước khi chốt. Không xem bảng này là quyết định bất biến.

------------------------------------------------------------------------

# 5. Kiến trúc Flutter/Dart + Rust

## 5.1. Quyết định kiến trúc đã chọn

**Định hướng được chủ dự án lựa chọn: Phương án B — Flutter/Dart + Rust.**
Ưu tiên tổng thể: **cân bằng hiệu năng, khả năng bảo trì và tốc độ phát triển**.

Đây là định hướng kiến trúc được chọn để tiếp tục thiết kế; các quyết định kỹ thuật chi tiết vẫn phải qua ADR, PoC và benchmark. Không được diễn giải lựa chọn này thành yêu cầu viết lại mọi module bằng Rust.

- Flutter/Dart là application platform chính.
- Dart sở hữu UI, navigation, state management, use cases, domain contracts và phần lớn orchestration.
- Rust cung cấp native core libraries cho các workload cụ thể khi đo lường cho thấy có lợi ích đáng kể.
- SQLite/Drift ban đầu do Dart quản lý; Rust tương tác qua API dữ liệu được định nghĩa rõ, không tự ý mở kết nối ghi song song.
- Python worker chỉ được giữ như compatibility bridge trong giai đoạn chuyển tiếp khi cần thiết.

## 5.2. Phân định trách nhiệm

| Thành phần | Ngôn ngữ | Trách nhiệm |
|---|---|---|
| Windows UI | Flutter/Dart | Desktop experience |
| Android UI | Flutter/Dart | Mobile experience, lifecycle, permissions |
| Domain/Application | Dart | Use cases, rules, orchestration |
| Database/repositories | Dart + Drift | Schema, transactions, repositories |
| Vault/storage adapters | Dart trước | Filesystem, SAF, cloud adapters |
| Search engine nâng cao | Rust nếu benchmark xác nhận | Indexing/ranking hoặc xử lý dữ liệu lớn |
| Graph engine | Dart trước; Rust khi cần | Graph traversal, ranking, batch graph operations |
| Sync engine | Dart contracts + Rust implementation có thể cân nhắc | HLC/CRDT algorithms, merge engine nếu có lợi ích đo được |
| File engine | Rust cho tác vụ nặng phù hợp | Hashing, diff, parsing, compression, streaming |
| RAG | Dart orchestration; Rust cho hot paths nếu cần | Pipeline, chunking/ranking tối ưu |
| AI providers | Dart | HTTP/API integration, auth, provider abstraction |
| MCP | Dart trước | Protocol, tool contracts và app integration |
| OCR/HTR/ASR | Native/Rust/Python/ONNX theo PoC | Chất lượng mô hình quan trọng hơn ngôn ngữ |
| CLI | Dart trước | Tái sử dụng application/domain contracts |

Không mặc định Rust là lựa chọn tốt nhất cho mọi module. Chỉ chuyển workload khi có profiling/benchmark đại diện, yêu cầu rõ ràng và lợi ích vượt chi phí FFI/build/debug.

## 5.3. Sơ đồ tương tác

```text
┌──────────────────────────────────────────────────────┐
│                 Flutter Applications                 │
│             Windows Desktop / Android                │
└──────────────────────────┬───────────────────────────┘
                           │
┌──────────────────────────▼───────────────────────────┐
│                 Dart Application Layer               │
│  Riverpod · go_router · Use Cases · Domain Contracts │
└───────────────┬──────────────────────┬───────────────┘
                │                      │
       ┌────────▼────────┐    ┌────────▼──────────────┐
       │ Dart Services   │    │ Rust Engine Facade   │
       │ Drift/SQLite    │    │ Typed FFI API        │
       │ Vault/AI/MCP    │    │ Async jobs/results   │
       └────────┬────────┘    └────────┬──────────────┘
                │                      │
       ┌────────▼────────┐    ┌────────▼──────────────┐
       │ Local/Cloud     │    │ Rust Core Libraries  │
       │ Data & Storage  │    │ Search/Graph/Sync/...│
       └─────────────────┘    └──────────────────────┘
```

## 5.4. Quy tắc thiết kế FFI

- Ưu tiên API coarse-grained: một lệnh xử lý một batch/job thay vì hàng nghìn lần gọi FFI nhỏ.
- API biên chỉ dùng kiểu dữ liệu ổn định, có thể serialize hoặc biểu diễn an toàn qua bridge.
- Không truyền con trỏ/địa chỉ bộ nhớ không rõ ownership qua ranh giới Dart/Rust.
- Quy định rõ ownership, lifetime, disposal và cleanup.
- Chuẩn hóa error codes/types; không để panic Rust đi xuyên qua FFI.
- Bắt panic ở biên FFI khi phù hợp; không dùng panic như luồng điều khiển bình thường.
- Tác vụ dài phải có progress, cancellation, timeout và cơ chế giải phóng tài nguyên.
- Không block Flutter UI thread; dùng async bridge/background execution phù hợp.
- Không trả dữ liệu khổng lồ một lần nếu có thể stream/chunk an toàn.
- Version API FFI; thay đổi breaking phải có compatibility plan.
- Rust crate không phụ thuộc Flutter UI; core logic có thể test độc lập.
- Không để Rust và Dart cùng ghi SQLite chính nếu chưa có concurrency/locking design và kiểm thử stress.
- Không chia sẻ secrets hoặc raw private content trong logs/crash reports.

## 5.5. Quy tắc build đa nền tảng

Mỗi Rust crate được dùng từ Flutter phải xác định rõ:
- Windows target architectures cần hỗ trợ.
- Android ABI: tối thiểu các ABI phù hợp với phạm vi thiết bị mục tiêu (ví dụ arm64-v8a; chỉ thêm ABI khác khi có yêu cầu).
- Toolchain, NDK, linker và minimum OS/API versions.
- Static/dynamic linking strategy và packaging.
- License và phân phối native dependencies.
- Reproducible build, artifact naming và CI cache.
- Version compatibility giữa Dart wrapper và Rust library.

Không giả định một lệnh build duy nhất đủ cho cả Windows và Android. Phải có CI kiểm chứng artifact cho từng target.

## 5.6. Quy trình quyết định đưa module sang Rust

Một module chỉ được chuyển sang Rust khi đáp ứng phần lớn điều kiện:
1. Có profiling hoặc benchmark xác định bottleneck.
2. Workload đủ độc lập để tạo API boundary rõ.
3. Có tiêu chí hiệu năng/latency/memory cụ thể.
4. Rust có lợi thế đáng kể so với Dart/native solution hiện có.
5. Có thể test độc lập và tạo test vectors.
6. Chi phí FFI, build, debugging và bảo trì chấp nhận được.
7. Không làm suy giảm khả năng tương thích Windows/Android.
8. Có kế hoạch fallback/rollback.

Nếu chưa có bằng chứng, giữ module bằng Dart.

## 5.7. PoC bắt buộc trước khi chọn Rust production

Tạo một vertical slice nhỏ gồm:
- Một Rust crate thuần, không phụ thuộc Flutter.
- Dart facade/wrapper.
- Gọi từ Flutter trên Windows và Android.
- Một tác vụ batch đại diện.
- Async execution, progress, cancellation và error mapping.
- Unit tests phía Rust, tests phía Dart và integration tests trên hai nền tảng.
- Benchmark so với triển khai Dart baseline.
- Build artifact và hướng dẫn tái tạo.

Đề xuất PoC đầu tiên: **File hashing/batch metadata hoặc một thuật toán graph/search nhỏ**, không bắt đầu bằng việc port toàn bộ Sync/CRDT hay OCR.

------------------------------------------------------------------------

# 6. Chiến lược chuyển đổi theo nhóm chức năng

## 5.1. Chuyển trước

1.  Core primitives và shared contracts.
2.  Vault identity và storage abstractions.
3.  Database schema, repository layer và migration.
4.  Academic store và document library.
5.  Second Brain: notes, links, backlinks, MOC.
6.  Canvas và FSRS.
7.  File Studio ở các chức năng phổ biến.
8.  Search: metadata, FTS5, filters.

## 5.2. Chuyển sau

1.  Sync engine, HLC/CRDT và conflict resolution.
2.  RAG, embeddings, vector search, GraphRAG.
3.  AI provider orchestration.
4.  MCP server/tool contracts.
5.  Plugin SDK.
6.  OCR/HTR/ASR/VAD và batch digitization nâng cao.

## 5.3. Xử lý các phần khó

### OCR/HTR/ASR/VAD

-   Tạo benchmark bằng bộ dữ liệu đại diện và được phép sử dụng.
-   Đo CER/WER, độ chính xác layout, throughput, latency, memory, model
    size.
-   So sánh Dart/native/FFI/ONNX/remote provider.
-   Nếu giải pháp Dart chưa đạt, giữ Python worker độc lập qua một
    protocol có version.
-   Không chuyển đổi chỉ vì muốn đồng nhất ngôn ngữ; phải đạt chất lượng
    tương đương.

### HLC/CRDT và đồng bộ

-   Giữ semantics hiện tại cho đến khi hiểu rõ.
-   Xây shared test vectors cho ordering, merge, duplicate delivery,
    retry, offline edits, tombstones và conflict cases.
-   Kiểm thử tính idempotent, eventual convergence và recovery.
-   Không thay thuật toán bằng last-write-wins đơn giản nếu hệ thống
    hiện tại có semantics phong phú hơn.

### MCP

-   Lập inventory toàn bộ tools, schemas, resources, prompts và
    transport.
-   Bảo toàn tên tool, input/output schema và semantics ở mức tương
    thích.
-   PoC stdio và Streamable HTTP trước khi port.
-   Duy trì backward compatibility hoặc versioning rõ ràng.

### Plugin system

-   Thiết kế manifest, capability, permission, lifecycle và extension
    points.
-   Không cho plugin thực thi tùy ý trong process có quyền truy cập toàn
    bộ dữ liệu.
-   Phân biệt desktop và Android; không giả định Android hỗ trợ dynamic
    loading như desktop.
-   Có thể dùng process isolation hoặc declarative extensions tùy yêu
    cầu thực tế.

------------------------------------------------------------------------

# 7. Database và data migration

Đây là một trong những phần có rủi ro cao nhất và phải được thực hiện
như một workstream độc lập.

## 6.1. Nguyên tắc bảo toàn

-   Không tạo database mới rồi bỏ database cũ.
-   Bảo toàn các ID/UID ổn định, quan hệ và semantics.
-   Bảo toàn foreign keys, indexes, triggers, views, FTS5, embeddings,
    revisions, snapshots, undo journals, sync oplog, watermarks và audit
    records nếu đang tồn tại.
-   Bảo toàn dữ liệu file trong vault; phân biệt database metadata với
    file content.
-   Không cho hai ứng dụng cùng ghi vào một database trong thời gian
    chuyển tiếp trừ khi concurrency model được thiết kế và kiểm chứng rõ
    ràng.
-   Có backup trước migration; source database không bị sửa/xóa trong
    quá trình import.
-   Migration phải idempotent hoặc có cơ chế resume an toàn.
-   Có integrity report và conflict report.
-   Có rollback/restore procedure đã thử nghiệm.

## 6.2. Công cụ migration đề xuất

``` text
migration/
  kas_migration/
    inventory.dart
    schema_mapper.dart
    data_exporter.dart
    data_importer.dart
    integrity_checker.dart
    migration_report.dart
    rollback_manager.dart
  fixtures/
  test_vectors/
  reports/
```

Có thể thay đổi cấu trúc sau audit. Không tạo code migration trước khi
schema inventory được xác nhận.

## 6.3. Quy trình migration bắt buộc

1.  Inventory source database và vaults.
2.  Tạo backup và xác minh backup có thể restore.
3.  Mapping source schema → target schema.
4.  Chạy migration trên bản sao dữ liệu.
5.  Kiểm tra row counts, IDs, foreign keys, indexes, FTS, checksums và
    file references.
6.  Chạy functional tests trên database đã chuyển.
7.  Sinh report các bản ghi lỗi, thiếu hoặc xung đột.
8.  Chỉ cut over sau khi đạt acceptance criteria.
9.  Giữ source data ở trạng thái read-only trong thời gian rollback
    window.
10. Chỉ retire legacy data path khi đã được phê duyệt.

------------------------------------------------------------------------

# 8. Cấu trúc repository mục tiêu

Đây là cấu trúc đích tham khảo; không được di chuyển toàn bộ repository
ngay trong M0.

``` text
karius-academic-system/
├── .agents/
│   ├── rules/
│   └── skills/
├── apps/
│   ├── kas_desktop/
│   ├── kas_mobile/
│   └── kas_cli/
├── packages/
│   ├── kas_core/
│   ├── kas_domain/
│   ├── kas_application/
│   ├── kas_database/
│   ├── kas_vault/
│   ├── kas_documents/
│   ├── kas_file_studio/
│   ├── kas_digitizer/
│   ├── kas_academic/
│   ├── kas_brain/
│   ├── kas_canvas/
│   ├── kas_fsrs/
│   ├── kas_search/
│   ├── kas_rag/
│   ├── kas_ai/
│   ├── kas_mcp/
│   ├── kas_sync/
│   ├── kas_plugins/
│   └── kas_platform/
├── rust/
│   ├── kas_core/
│   ├── kas_search/
│   ├── kas_graph/
│   ├── kas_sync/
│   ├── kas_file_engine/
│   └── kas_ffi/
├── native/
│   ├── windows/
│   └── android/
├── migration/
│   ├── legacy_import/
│   ├── schema_mapping/
│   └── validation/
├── legacy/
│   └── python_core/
├── docs/
│   ├── architecture/
│   ├── adr/
│   ├── api/
│   ├── database/
│   ├── migration/
│   ├── testing/
│   └── roadmap/
├── integration_test/
├── scripts/
├── .github/
│   └── workflows/
├── AGENTS.md
├── README.md
└── melos.yaml
```

------------------------------------------------------------------------

# 9. Roadmap triển khai

Các mốc thời gian chỉ là ước lượng sơ bộ để lập kế hoạch. Agent phải cập
nhật sau M0; không được cam kết lịch khi chưa biết quy mô và độ phức tạp
thực tế.

  Milestone   Phạm vi                                          Ước lượng sơ bộ
  ----------- ---------------------------------------------- -----------------
  M0          Repository audit và legacy inventory                   1--2 tuần
  M1          Governance, architecture, ADR, quality gates              1 tuần
  M2          Flutter foundation và CI                                  2 tuần
  M3          Database/data migration foundation                     2--3 tuần
  M4          Vault/storage adapters                                 2--3 tuần
  M5          Academic store, documents, Second Brain                3--4 tuần
  M6          File Studio và Digitizer cơ bản                        3--5 tuần
  M7          Search, RAG, AI                                        3--5 tuần
  M8          Sync, HLC/CRDT                                         3--4 tuần
  M9          MCP và Plugin                                          2--4 tuần
  M10         Platform hardening, performance, security              2--3 tuần
  M11         Cutover, legacy shutdown, release                      1--2 tuần

Một số workstream có thể chạy song song sau khi interface và ADR được
chốt. Tổng thời gian thực tế có thể dài hơn đáng kể.

## M0 --- Repository audit

Chỉ đọc và báo cáo; chưa refactor hoặc xóa code.

Deliverables: - `LEGACY_MODULE_INVENTORY.md` -
`FEATURE_PARITY_MATRIX.md` - `API_MIGRATION_MAP.md` -
`DATABASE_MIGRATION_MAP.md` - `PLATFORM_MIGRATION_MAP.md` -
`DEPENDENCY_MIGRATION_MAP.md` - `LEGACY_RETIREMENT_PLAN.md` -
`MIGRATION_RISK_REGISTER.md`

## M1 --- Governance và architecture

-   Thiết lập `AGENTS.md` và `.agents/rules/`.
-   Xác định coding standards, branch strategy, commit conventions.
-   Viết và review ADR.
-   Chốt module boundaries, naming, error handling, logging, testing
    policy.
-   Định nghĩa Definition of Done.

## M2 --- Flutter foundation

-   Tạo Flutter app cho Windows và Android.
-   Thiết lập routing, theme, Riverpod, localization nếu cần.
-   CI build/test cho hai nền tảng.
-   Tạo shell UI và design system tối thiểu.
-   Chưa tích hợp toàn bộ legacy.

## M3 --- Database foundation

-   Chốt schema target dựa trên inventory.
-   Drift models và versioned migrations.
-   Import prototype trên bản sao database.
-   Integrity checker và migration report.
-   Backup/restore tests.

## M4 --- Vault/storage

-   Vault model và stable identity.
-   Local file storage.
-   Storage adapter contract.
-   Android SAF.
-   PoC cho cloud adapters theo mức ưu tiên thực tế.

## M5 --- Academic và Second Brain

-   Dashboard.
-   Vault Explorer.
-   Document Library.
-   Notes, wikilinks, backlinks.
-   Search cơ bản.
-   Các workflow học tập/nghiên cứu thiết yếu.

## M6 --- File Studio và Digitizer cơ bản

-   PDF viewer.
-   Preview và metadata.
-   Các thao tác file phổ biến.
-   Import/export.
-   Chỉ thêm OCR/HTR/ASR khi đã có benchmark và quyết định kỹ thuật.

## M7 --- Search, RAG và AI

-   FTS5.
-   Retrieval abstractions.
-   Embedding lifecycle.
-   Vector search PoC.
-   RAG provider abstraction.
-   GraphRAG sau khi graph model và retrieval semantics đã được kiểm
    chứng.

## M8 --- Sync

-   Sync protocol inventory.
-   HLC/CRDT test vectors.
-   Conflict handling.
-   Offline/online transitions.
-   Recovery và idempotency.

## M9 --- MCP và Plugin

-   MCP compatibility.
-   Tool/resource/prompt registry.
-   Plugin manifest/capabilities.
-   Permission model.
-   Desktop/mobile behavior differences.

## M10 --- Hardening

-   Windows và Android integration tests.
-   Performance, memory, battery và startup.
-   Security review.
-   Backup/restore drills.
-   Accessibility và usability.
-   Crash/error reporting với privacy controls.

## M11 --- Cutover và retirement

Chỉ gỡ SPA/PWA hoặc Python components sau khi: - Feature parity đạt phạm
vi cutover được phê duyệt. - Migration integrity đạt tiêu chí. - Backup
và restore đã được kiểm thử. - Không còn lỗi Critical/High chưa xử lý. -
Windows và Android build/release ổn định. - Security review đạt yêu
cầu. - Có rollback plan và thời gian rollback window. - Người dùng/chủ
dự án chấp thuận.

------------------------------------------------------------------------

# 10. Flutter MVP --- phạm vi đầu tiên

MVP phải chứng minh kiến trúc đích hoạt động trên cả Windows và Android,
không cần port toàn bộ tính năng nâng cao.

## Tính năng MVP

1.  **Dashboard:** tổng quan và lối tắt.
2.  **Vault Explorer:** mở/chọn vault, duyệt thư mục.
3.  **Document Library:** liệt kê, lọc và mở tài liệu.
4.  **PDF Reader:** mở và đọc PDF.
5.  **Notes:** tạo, sửa, lưu ghi chú.
6.  **Search:** tìm kiếm tài liệu và ghi chú cơ bản.

## Acceptance criteria

-   Build được Windows và Android.
-   Cùng một Dart domain/application/data layer được dùng trên hai nền
    tảng.
-   Có thể mở vault hợp lệ.
-   Có thể duyệt và tìm tài liệu.
-   Có thể mở PDF.
-   Có thể tạo/sửa/lưu note offline.
-   Dữ liệu không mất sau khi đóng/mở ứng dụng.
-   Backup/restore hoạt động và được kiểm thử.
-   Không có lỗi dữ liệu nghiêm trọng.
-   Có test tự động cho các use cases cốt lõi.

MVP chưa bắt buộc có OCR/HTR/ASR nâng cao, GraphRAG, MCP hoặc Plugin
SDK.

------------------------------------------------------------------------

# 11. Architecture Decision Records (ADR)

Tạo ADR trong `docs/adr/`. Mỗi ADR gồm: Context, Decision, Alternatives,
Consequences, Risks, Validation Plan và Status.

Danh sách ADR ban đầu:

  -----------------------------------------------------------------------
  ID                      Chủ đề                  Trạng thái khởi tạo
  ----------------------- ----------------------- -----------------------
  ADR-001                 Flutter/Dart làm target Proposed
                          platform và ngôn ngữ    
                          chính                   

  ADR-002                 Modular Monolith thay   Proposed
                          vì Microservices        

  ADR-003                 Clean Architecture +    Proposed
                          Feature-first           

  ADR-004                 Local-first             Proposed
                          architecture            

  ADR-005                 SQLite + Drift          Proposed

  ADR-006                 Riverpod state          Proposed
                          management              

  ADR-007                 go_router navigation    Proposed

  ADR-008                 Repository pattern và   Proposed
                          domain contracts        

  ADR-009                 Multi-vault storage     Proposed
                          adapter                 

  ADR-010                 Versioned data          Proposed
                          migration               

  ADR-011                 HLC/CRDT sync           Proposed
                          compatibility và PoC    

  ADR-012                 SQLite vector search    Proposed
                          strategy và PoC         

  ADR-013                 Native/FFI multimodal   Proposed
                          processing và PoC       

  ADR-014                 Dart MCP server và      Proposed
                          protocol compatibility  
                          PoC                     

  ADR-015                 Dart Plugin SDK và      Proposed
                          capability model        
  -----------------------------------------------------------------------

Không được đánh dấu ADR là Accepted chỉ vì nó xuất hiện trong tài liệu
này. Phải có phân tích và phê duyệt.

------------------------------------------------------------------------

# 12. Quality gates và Definition of Done

## Quality gates

-   **G0 --- Inventory:** hiện trạng và phạm vi đã được kiểm kê, có bằng
    chứng.
-   **G1 --- Design:** interface, data model, ADR và migration plan được
    review.
-   **G2 --- Implementation:** code hoàn thành theo scope, lint/analyzer
    sạch.
-   **G3 --- Functional parity:** hành vi mới đáp ứng yêu cầu đã xác
    định.
-   **G4 --- Data integrity:** migration, backup, restore và consistency
    tests đạt.
-   **G5 --- Cross-platform:** Windows và Android được build/test.
-   **G6 --- Release readiness:** security, performance, docs, rollback
    và release checklist đạt.

## Definition of Done cho mỗi task

-   Có mô tả phạm vi và acceptance criteria.
-   Có test phù hợp: unit/widget/integration/platform.
-   Không có analyzer/linter errors mới.
-   Không phá API/schema đã công bố nếu chưa có versioning/migration.
-   Không hardcode IDs, secrets, local paths hoặc environment-specific
    values.
-   Không thêm telemetry thu thập dữ liệu cá nhân khi chưa có chính
    sách/consent.
-   Có xử lý lỗi, logging phù hợp và không làm lộ secrets.
-   Cập nhật docs/ADR khi có thay đổi kiến trúc.
-   Báo cáo file thay đổi, lệnh đã chạy, kết quả test và vấn đề còn lại.

------------------------------------------------------------------------

# 13. Git, branch và an toàn thay đổi

-   Giữ `main` là nhánh ổn định.
-   Tạo nhánh phát triển: `reengineering/kas-next`.
-   Mỗi module/feature lớn dùng feature branch riêng nếu phù hợp.
-   Trước khi thao tác: kiểm tra `git status`, branch hiện tại và
    working tree.
-   Không ghi đè thay đổi chưa commit của người dùng.
-   Không force push.
-   Không xóa branch/tag/release.
-   Không sửa lịch sử Git.
-   Commit theo nhóm logic, message rõ ràng.
-   Không commit secrets, credentials, database cá nhân hoặc file dữ
    liệu thật.
-   Tạo backup trước mọi migration/destructive operation.
-   Mọi thao tác destructive phải có xác nhận rõ ràng.

------------------------------------------------------------------------

# 14. Bảo mật, quyền riêng tư và độ tin cậy

-   Local-first không đồng nghĩa với bỏ qua encryption hoặc access
    control.
-   Không log nội dung tài liệu, tokens, credentials hoặc dữ liệu nhạy
    cảm.
-   Secrets phải nằm trong secure storage/environment, không hardcode.
-   Android cần xem xét Android Keystore, SAF permissions và backup
    policy.
-   Windows cần xem xét credential storage và file permission.
-   Cloud adapters phải có retry/backoff, cancellation, timeout và error
    mapping.
-   Plugin capabilities phải theo nguyên tắc least privilege.
-   AI provider phải có chính sách rõ ràng về dữ liệu gửi ra ngoài.
-   Không tự động upload nội dung vault lên dịch vụ bên ngoài.
-   Người dùng phải kiểm soát được AI provider, sync và telemetry.

------------------------------------------------------------------------

# 15. Prompt 1 --- Master Prompt cho Antigravity

Dùng prompt này làm chỉ thị cấp cao cho Agent:

``` text
Bạn đang làm việc trên repository Karius Academic System (KAS):
https://github.com/kariusnocr/karius-academic-system

Hãy sử dụng tài liệu KAS_NEXT_MASTER_PLAN.md làm nguồn định hướng chính cho quá trình re-engineering.

MỤC TIÊU:
Chuyển đổi KAS sang kiến trúc Flutter/Dart + Rust cho Windows và Android. Flutter/Dart là application platform và ngôn ngữ mặc định; Rust chỉ triển khai các core engine được chứng minh có lợi ích qua profiling/benchmark. Ưu tiên cân bằng hiệu năng, khả năng bảo trì và tốc độ phát triển. Áp dụng incremental migration, local-first, modular monolith, Clean Architecture và feature-first.

NGUYÊN TẮC BẮT BUỘC:
1. Đây là dự án hiện hữu. Không được xem như dự án mới.
2. Không big-bang rewrite.
3. Không xóa SPA/PWA hoặc Python core trong giai đoạn đầu.
4. Không thay đổi hoặc xóa dữ liệu cũ khi chưa có backup, migration map, integrity tests và rollback plan.
5. Trước khi sửa code phải audit repository và xác minh tài liệu với implementation.
6. Không tự suy đoán schema, API contracts, IDs, sync semantics hoặc platform behavior.
7. Chia công việc thành milestone và task nhỏ có acceptance criteria.
8. Với mỗi task, thực hiện Analyze → Plan → Approve → Implement → Test → Report.
9. Giữ backward compatibility ở nơi có thể; mọi breaking change phải có versioning và migration.
10. Không báo cáo thành công nếu chưa có bằng chứng test.
11. Không port module sang Rust chỉ vì kỳ vọng hiệu năng; phải có profiling, Dart baseline, benchmark và ADR.
12. FFI phải coarse-grained, typed, versioned; quy định ownership, error mapping, async, cancellation và cleanup.
13. Rust không được tự ý ghi vào SQLite chính do Drift quản lý; mọi ngoại lệ cần ADR và concurrency tests.
14. Mọi Rust crate tích hợp Flutter phải build/test trên Windows và Android ABI mục tiêu.
15. Không để panic Rust đi xuyên FFI; không block UI thread.

CÁCH LÀM VIỆC:
- Đầu tiên kiểm tra Git status, branch, repository structure và build/test scripts.
- Thực hiện M0 Repository Audit ở chế độ read-only.
- Tạo các tài liệu inventory theo danh sách trong master plan.
- Trình bày phát hiện, rủi ro, mâu thuẫn tài liệu và đề xuất thứ tự migration.
- Dừng để chủ dự án review trước khi bắt đầu thay đổi kiến trúc hoặc code.
- Sau khi M0 được duyệt, tiến hành M1 và M2.
- Chỉ triển khai các milestone tiếp theo khi dependencies và quality gates đã đạt.

MỖI BÁO CÁO PHẢI CÓ:
- Mục tiêu và phạm vi.
- Hiện trạng đã xác minh.
- Files inspected/changed.
- Quyết định kiến trúc.
- Rủi ro và giả định.
- Test commands và kết quả thực tế.
- Những việc chưa hoàn thành.
- Bước tiếp theo đề xuất.

Ưu tiên bảo toàn dữ liệu và hành vi hiện có hơn tốc độ viết lại.
```

------------------------------------------------------------------------

# 16. Prompt 2 --- M0 Legacy Migration Inventory (READ-ONLY)

``` text
TASK: KAS M0 — LEGACY MIGRATION INVENTORY

ROLE:
Bạn là Principal Software Architect và Legacy Systems Auditor.

OBJECTIVE:
Kiểm kê toàn diện KAS hiện tại để chuẩn bị migration sang Flutter/Dart. Đây là nhiệm vụ READ-ONLY.

ABSOLUTE RESTRICTIONS:
- Không sửa source code.
- Không xóa, đổi tên hoặc di chuyển file.
- Không chạy migration trên database thật.
- Không thay đổi dependencies.
- Không format hàng loạt.
- Không tạo commit.
- Không truy cập hoặc in secrets.
- Không coi README là bằng chứng duy nhất.

AUDIT:
1. Repository structure, entry points, build/release.
2. Python modules, UI, APIs, CLI, Windows shell, Android integration.
3. Database schema, migration history, FTS, indexes, triggers, views.
4. Domain entities, IDs, serialization, data relationships.
5. Storage/vault adapters.
6. Sync, HLC/CRDT, conflict resolution, watermarks, tombstones.
7. Search, embeddings, RAG, GraphRAG, AI providers.
8. Digitizer: OCR, HTR, ASR, VAD, batch jobs.
9. MCP tools/resources/prompts/transports.
10. Plugin SDK and permissions.
11. Tests, CI/CD, dependency health, security-sensitive areas.
12. Platform-specific behavior for Windows and Android.
13. Existing native libraries, FFI boundaries, C/C++/Rust dependencies (if any), binary artifacts and ABI constraints.
14. Identify candidate workloads for Rust using evidence; do not infer Rust is needed without profiling/benchmark opportunities.
15. Map database ownership and any concurrent access paths that could conflict with a Rust engine.

CREATE THESE REPORTS:
- docs/migration/LEGACY_MODULE_INVENTORY.md
- docs/migration/FEATURE_PARITY_MATRIX.md
- docs/migration/API_MIGRATION_MAP.md
- docs/migration/DATABASE_MIGRATION_MAP.md
- docs/migration/PLATFORM_MIGRATION_MAP.md
- docs/migration/DEPENDENCY_MIGRATION_MAP.md
- docs/migration/LEGACY_RETIREMENT_PLAN.md
- docs/migration/MIGRATION_RISK_REGISTER.md

REPORT REQUIREMENTS:
- Distinguish VERIFIED, INFERRED, UNKNOWN.
- Cite exact file paths and symbols; include line references where practical.
- Record evidence for each feature and module.
- Identify conflicts between README, developer docs and implementation.
- Identify data-loss risks and hidden coupling.
- Estimate migration complexity: Low / Medium / High / Critical.
- Propose migration order based on dependencies and risk.
- Do not invent missing facts.

At the end, provide:
A. Executive summary.
B. Top 10 risks.
C. Recommended target module boundaries.
D. Recommended first Flutter MVP scope.
E. Questions that require owner decisions.
F. Rust candidacy matrix: module, current bottleneck evidence, expected gain, FFI cost, platform risk, recommendation (Dart/Rust/PoC/unknown).

STOP after producing the audit. Do not begin implementation.
```

------------------------------------------------------------------------

# 17. Prompt 3 --- Module Migration (dùng lặp lại cho từng module)

``` text
TASK: Migrate one KAS module to Flutter/Dart.

MODULE:
[Điền tên module]

SOURCE:
[Điền module/path hiện tại]

TARGET:
[Điền package/feature target]

PREREQUISITES:
- M0 inventory for this module is reviewed.
- Feature parity scope is approved.
- Relevant ADRs are reviewed.
- Dependencies and interface contracts are known.

PHASE 1 — ANALYZE
- Read all source files and tests relevant to the module.
- Map current behavior, inputs, outputs, data contracts and side effects.
- Identify dependencies and hidden coupling.
- List edge cases and failure modes.
- Do not modify code.

PHASE 2 — DESIGN
- Propose Dart domain models and interfaces.
- Define use cases and repository contracts.
- Define infrastructure adapters.
- Define data migration implications.
- Define error handling and logging.
- Define test plan and acceptance criteria.
- Identify platform-specific differences.
- Wait for approval if the design changes an ADR or public contract.

PHASE 3 — IMPLEMENT
- Implement only the approved scope.
- Keep domain independent from Flutter and infrastructure.
- Keep Rust core crates independent from Flutter UI; expose them only through stable Dart facades.
- Avoid unnecessary abstractions and excessive FFI crossings.
- Preserve IDs, data semantics and backward compatibility.
- Do not delete legacy implementation.
- Add tests alongside implementation.

PHASE 4 — VERIFY
- Run formatter and analyzer.
- Run unit, widget and integration tests as appropriate.
- Run Windows and Android checks when relevant.
- For Rust-backed modules, run cargo fmt, cargo clippy, cargo test, Dart wrapper tests and Flutter integration tests on each supported target.
- Record Dart-vs-Rust benchmark results and verify no performance regression.
- Test migration on fixtures/copies, never on the only real data copy.
- Compare behavior against the feature parity matrix.
- Record any known gaps.

PHASE 5 — REPORT
Provide:
1. Summary.
2. Files added/modified.
3. Architecture and design decisions.
4. Tests executed and actual results.
5. Feature parity status.
6. Data migration status.
7. Risks and limitations.
8. Remaining tasks.
9. Suggested next task.

Do not claim full migration if only the happy path is implemented.
```

------------------------------------------------------------------------

# 18. Prompt 4 --- ADR template

``` markdown
# ADR-NNN: [Decision title]

- Status: Proposed
- Date: YYYY-MM-DD
- Owners: KAS project
- Related ADRs: []

## Context
Mô tả vấn đề, yêu cầu và ràng buộc.

## Decision
Quyết định được đề xuất hoặc chấp nhận.

## Alternatives
Các phương án đã cân nhắc và lý do chọn/loại.

## Consequences
Tác động tích cực, tiêu cực và trade-offs.

## Risks
Rủi ro kỹ thuật, vận hành, bảo mật, migration.

## Validation Plan
PoC, benchmark, tests hoặc bằng chứng cần có.

## Rollback / Revisit Conditions
Điều kiện khiến quyết định cần được xem xét lại.
```

------------------------------------------------------------------------

# 19. Execution plan --- những việc làm ngay

Thứ tự khởi động đề xuất:

1.  Mở repository trong Antigravity.
2.  Kiểm tra `git status`, branch hiện tại và working tree.
3.  Xác nhận có backup hoặc bản clone sạch.
4.  Tạo branch `reengineering/kas-next`.
5.  Tạo `docs/migration/` nếu chưa tồn tại.
6.  Đưa file master plan này vào repository, ví dụ
    `docs/architecture/KAS_NEXT_MASTER_PLAN.md`.
7.  Đưa Prompt 2 vào Agent và yêu cầu M0 read-only.
8.  Review toàn bộ inventory và risk register.
9.  Chốt target architecture và ADR.
10. Chỉ sau khi M0/M1 được duyệt mới tạo Flutter foundation.
11. Sau Flutter foundation, thực hiện M2.5 Rust/Flutter FFI PoC trên Windows và Android.
12. Chỉ sau khi PoC đạt tiêu chí và ADR được duyệt mới đưa Rust vào một module production có benchmark chứng minh.

**Không bắt đầu bằng việc tạo hàng loạt package Flutter hoặc di chuyển
code.** Trước hết phải hiểu rõ hiện trạng và dependency graph.

------------------------------------------------------------------------

# 20. Quy tắc báo cáo tiến độ

Mỗi milestone cần có báo cáo ngắn theo mẫu:

``` markdown
# KAS NEXT — Milestone Report

## Status
Not Started / In Progress / Blocked / Completed

## Objective
...

## Scope
...

## Verified Findings
...

## Work Completed
...

## Files Changed
...

## Tests
| Command | Result | Notes |
|---|---|---|

## Rust / FFI (nếu có)
- Crates và target ABI:
- FFI API version:
- cargo fmt/clippy/test:
- Dart/Flutter integration tests:
- Benchmark so với Dart baseline:
- Ownership/concurrency/cancellation checks:

## Quality Gates
- [ ] G0 Inventory
- [ ] G1 Design
- [ ] G2 Implementation
- [ ] G3 Functional parity
- [ ] G4 Data integrity
- [ ] G5 Cross-platform
- [ ] G6 Release readiness

## Risks / Blockers
...

## Decisions Needed
...

## Next Tasks
...
```

Không đánh dấu quality gate đạt nếu chưa có bằng chứng tương ứng.

------------------------------------------------------------------------

# 21. Nguyên tắc ưu tiên cuối cùng

Khi phải lựa chọn giữa các mục tiêu, ưu tiên theo thứ tự:

1.  **Data integrity:** không mất hoặc làm hỏng dữ liệu người dùng.
2.  **Behavioral correctness:** giữ đúng hành vi và semantics đã tồn
    tại.
3.  **Security and privacy:** bảo vệ vault, credentials và dữ liệu
    nghiên cứu.
4.  **Cross-platform reliability:** Windows và Android hoạt động ổn
    định.
5.  **Maintainability:** kiến trúc rõ ràng, module boundaries hợp lý.
6.  **Performance and UX:** nhanh, mượt, dễ sử dụng.
7.  **Migration speed:** tiến độ nhanh nhưng không vượt qua quality
    gates.

Mục tiêu cuối cùng không đơn thuần là viết lại KAS bằng Flutter. Mục
tiêu là xây dựng một nền tảng học tập và nghiên cứu đáng tin cậy, có thể
mở rộng, bảo toàn dữ liệu lâu dài và có kiến trúc đủ rõ để tiếp tục phát
triển trong nhiều năm.
