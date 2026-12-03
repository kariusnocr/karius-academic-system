/**
 * Karius Academic System (KAS v2.9.0) — Docs Hub Bilingual Dictionary (VI / EN)
 */
export const PAGE_DICT = {
  vi: {
    "meta.docs.title": "Tài liệu KAS v2.9.0 — Quickstart, 52 CLI, Digitizer Studio, Second Brain & 50 MCP",
    "meta.docs.description":
      "Hướng dẫn bắt đầu nhanh 5 phút, tra cứu 52 lệnh CLI kas (studio, brain, file, shell, dat-ten), quy ước Chuẩn V6/Danh mục V7, cấu hình MCP 2026-07-28 (50 công cụ) và Plugin SDK kas.plugins.",

    "docs.tocTitle": "MỤC LỤC TÀI LIỆU",
    "docs.tocQuickstart": "1. Bắt đầu nhanh 5 phút",
    "docs.tocCli": "2. Trình khám phá CLI",
    "docs.tocV6V7": "3. Chuẩn V6 & Danh mục V7",
    "docs.tocMcp": "4. AI & MCP 2026-07-28",
    "docs.tocPlugins": "5. Plugin SDK (kas.plugins)",
    "docs.tocFaq": "6. Khắc phục sự cố (FAQ)",

    "docs.kicker": "TÀI LIỆU KỸ THUẬT · KAS v2.9.0",
    "docs.h1": "Tài liệu & Hướng dẫn Vận hành KAS",
    "docs.lead":
      "Mọi lệnh dòng lệnh (Digitizer Studio, Second Brain, File Studio, Terminal), quy ước Chuẩn V6/V7, cấu hình tích hợp AI qua MCP 2026-07-28 (50 công cụ) và Plugin SDK được tập trung tại một nơi.",

    "docs.qsTitle": "1. Bắt đầu nhanh trong 5 phút",
    "docs.qsDesc":
      "Khởi tạo kho học thuật đầu tiên, quét chỉ mục SQLite WAL v8, số hóa tài liệu đa định dạng bằng Digitizer Studio, đồng bộ Second Brain hoặc khởi chạy Desktop Workspace trên Windows / Android.",

    "docs.cliTitle": "2. Trình khám phá lệnh CLI (52 lệnh + 16 bí danh)",
    "docs.cliDesc":
      "Tìm kiếm tức thì theo tên lệnh, bí danh hoặc mô tả, hoặc lọc theo từng nhóm tính năng để sao chép ví dụ chuẩn.",
    "docs.cliSearchPlaceholder": "Tìm lệnh CLI (ví dụ: studio, file, brain, shell, quet, mcp, sync)...",

    "docs.v6Title": "3. Quy ước Chuẩn V6 & Danh mục V7",
    "docs.v6Desc":
      "Chuẩn V6 chuẩn hóa tên tệp/thư mục học thuật nhất quán trên Windows và Android; Danh mục V7 cung cấp bộ quy tắc tỉa nhánh thông minh và 5 mã lỗi kiểm toán.",
    "docs.v7AuditTitle": "5 Mã lỗi kiểm toán Danh mục V7",
    "docs.v7ColCode": "Mã kiểm toán",
    "docs.v7ColMeaning": "Ý nghĩa & cách xử lý an toàn",
    "docs.v7Code1Desc": "Phát hiện thư mục kỹ thuật/rác (.git, __pycache__, node_modules, .DS_Store) cần bỏ qua khi quét.",
    "docs.v7Code2Desc": "Thư mục rỗng hoặc mồ côi không chứa tài liệu học thuật hợp lệ.",
    "docs.v7Code3Desc": "Trùng tên thư mục/tệp khi chuẩn hóa về cùng khóa không dấu.",
    "docs.v7Code4Desc": "Tên vi phạm quy tắc Chuẩn V6 (ký tự cấm, khoảng trắng thừa, đuôi viết hoa, nhãn rác).",
    "docs.v7Code5Desc": "Nhánh thư mục lồng sâu 1-con có thể tinh gọn (Smart Pruning) mà không mất ngữ cảnh.",

    "docs.mcpTitle": "4. Tích hợp AI & Máy chủ MCP 2026-07-28",
    "docs.mcpDesc":
      "Chọn ứng dụng AI của bạn để sinh nhanh tệp cấu hình JSON chuẩn kết nối máy chủ MCP của KAS qua stdio hoặc Streamable HTTP.",
    "docs.mcpToolsTitle": "Danh mục đầy đủ 50 công cụ MCP & 4 mẫu tài nguyên kas://",

    "docs.plugTitle": "5. Plugin SDK (kas.plugins — 5 Hooks cô lập lỗi)",
    "docs.plugDesc":
      "Mở rộng KAS qua Python entry_points (group = \"kas.plugins\") hoặc tệp thả vào ~/.config/kas/plugins/*.py. Mọi lỗi plugin đều được cô lập để không ảnh hưởng lõi hệ thống.",

    "docs.faqTitle": "6. Khắc phục sự cố nhanh (FAQ)",
    "docs.faq1Q": "Windows 11 Smart App Control chặn tệp .exe thì xử lý thế nào?",
    "docs.faq1A": "Hãy dùng gói kas-windows-sac-safe.zip hoặc lệnh cài PowerShell 1 dòng trên trang Tải xuống — gói này chạy thuần Python/stdlib-http, 100% tương thích SAC.",
    "docs.faq2Q": "Chỉnh sửa tệp trong KAS File Studio hay chạy kas quet có làm mất dữ liệu không?",
    "docs.faq2A": "Không. kas quet luôn chỉ đọc (read-only). Mọi lần lưu trong File Studio đều kiểm tra xung đột SHA-256, tự tạo Revision Snapshot có thể khôi phục 1 chạm và ghi vào Sổ cái Hoàn tác SQLite.",
    "docs.faq3Q": "Cập nhật Android APK v2 có làm mất dữ liệu kho trên điện thoại không?",
    "docs.faq3A": "Không. Mọi bản phát hành kas-android.apk đều dùng cùng chứng chỉ ký phát hành vĩnh viễn SHA-1 cố định nên có thể cài đè trực tiếp.",
  },
  en: {
    "meta.docs.title": "KAS v2.9.0 Docs — Quickstart, 52 CLI, Digitizer Studio, Second Brain & 50 MCP",
    "meta.docs.description":
      "5-minute quickstart, searchable 52-command CLI explorer (studio, brain, file, shell, dat-ten), Chuẩn V6/V7 catalog rules, MCP 2026-07-28 JSON config generator (50 tools), and kas.plugins SDK.",

    "docs.tocTitle": "DOCUMENTATION",
    "docs.tocQuickstart": "1. 5-Minute Quickstart",
    "docs.tocCli": "2. CLI Command Explorer",
    "docs.tocV6V7": "3. Chuẩn V6 & V7 Catalog",
    "docs.tocMcp": "4. AI & MCP 2026-07-28",
    "docs.tocPlugins": "5. Plugin SDK (kas.plugins)",
    "docs.tocFaq": "6. Troubleshooting (FAQ)",

    "docs.kicker": "TECHNICAL DOCUMENTATION · KAS v2.9.0",
    "docs.h1": "KAS Documentation & Operations Guide",
    "docs.lead":
      "Every CLI command (Digitizer Studio, Second Brain, File Studio, Terminal), Chuẩn V6/V7 naming convention, MCP 2026-07-28 (50 tools) config snippet, and plugin hook documented in one place.",

    "docs.qsTitle": "1. 5-Minute Quickstart",
    "docs.qsDesc":
      "Connect your first academic vault, build the SQLite WAL v8 index, digitize scans to DOCX/EPUB/LaTeX/Second Brain with Digitizer Studio, or launch the Desktop Workspace on Windows / Android.",

    "docs.cliTitle": "2. CLI Command Explorer (52 Commands + 16 Aliases)",
    "docs.cliDesc":
      "Search live by command name, alias, or description, or filter by functional category with 1-click copy examples.",
    "docs.cliSearchPlaceholder": "Search CLI commands (e.g. studio, file, brain, shell, quet, mcp, sync)...",

    "docs.v6Title": "3. Chuẩn V6 Naming & Danh mục V7 Catalog",
    "docs.v6Desc":
      "Chuẩn V6 normalizes academic filenames across Windows and Android; Danh mục V7 defines Smart Pruning rules and 5 structured audit codes.",
    "docs.v7AuditTitle": "5 Danh mục V7 Audit Codes",
    "docs.v7ColCode": "Audit code",
    "docs.v7ColMeaning": "Meaning & safe remediation",
    "docs.v7Code1Desc": "Technical/junk folders (.git, __pycache__, node_modules, .DS_Store) excluded from academic indexing.",
    "docs.v7Code2Desc": "Empty or orphaned directory containing no valid academic files.",
    "docs.v7Code3Desc": "Name collision after diacritic-insensitive normalization.",
    "docs.v7Code4Desc": "Filename violates Chuẩn V6 rules (illegal chars, redundant whitespace, uppercase ext, noise tags).",
    "docs.v7Code5Desc": "Redundant single-child folder nesting eligible for Smart Pruning without losing context.",

    "docs.mcpTitle": "4. AI Integration & MCP 2026-07-28 Server",
    "docs.mcpDesc":
      "Choose your AI client to generate a ready-to-paste JSON config connecting KAS over stdio or Streamable HTTP.",
    "docs.mcpToolsTitle": "Complete Catalog of 50 MCP Tools & 4 kas:// Resource Templates",

    "docs.plugTitle": "5. Plugin SDK (kas.plugins — 5 Fault-Isolated Hooks)",
    "docs.plugDesc":
      "Extend KAS via Python entry_points (group = \"kas.plugins\") or drop-in files under ~/.config/kas/plugins/*.py. Plugin errors are isolated from core runtime.",

    "docs.faqTitle": "6. Quick Troubleshooting (FAQ)",
    "docs.faq1Q": "What if Windows 11 Smart App Control blocks the standalone .exe?",
    "docs.faq1A": "Use kas-windows-sac-safe.zip or the 1-line PowerShell installer on the Download page — it runs pure Python/stdlib-http and is 100% SAC-compatible.",
    "docs.faq2Q": "Can editing in KAS File Studio or running kas quet corrupt or lose original files?",
    "docs.faq2A": "No. kas quet is strictly read-only. Every save in KAS File Studio enforces SHA-256 conflict detection, creates a 1-click restorable Revision Snapshot, and logs to the SQLite Undo Journal.",
    "docs.faq3Q": "Will updating Android APK v2 wipe my local vault data?",
    "docs.faq3A": "No. Every official kas-android.apk release is signed with the same permanent SHA-1 release certificate for safe in-place upgrades.",
  },
};
