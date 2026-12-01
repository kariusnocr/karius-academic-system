/**
 * Karius Academic System (KAS v2.4.0) — Docs Hub Bilingual Dictionary (VI / EN)
 */
export const PAGE_DICT = {
  vi: {
    "meta.docs.title": "Tài liệu KAS v2.4.0 — Quickstart, CLI Explorer, Chuẩn V6/V7 & MCP 2026-07-28",
    "meta.docs.description":
      "Hướng dẫn bắt đầu nhanh 5 phút, tra cứu 47 lệnh CLI kas, quy ước Chuẩn V6/Danh mục V7, cấu hình MCP 2026-07-28 (19 công cụ) và Plugin SDK kas.plugins.",

    "docs.tocTitle": "MỤC LỤC TÀI LIỆU",
    "docs.tocQuickstart": "1. Bắt đầu nhanh 5 phút",
    "docs.tocCli": "2. Trình khám phá CLI",
    "docs.tocV6V7": "3. Chuẩn V6 & Danh mục V7",
    "docs.tocMcp": "4. AI & MCP 2026-07-28",
    "docs.tocPlugins": "5. Plugin SDK (kas.plugins)",
    "docs.tocFaq": "6. Khắc phục sự cố (FAQ)",

    "docs.kicker": "TÀI LIỆU KỸ THUẬT · KAS v2.4.0",
    "docs.h1": "Tài liệu & Hướng dẫn Vận hành KAS",
    "docs.lead":
      "Mọi lệnh dòng lệnh, quy ước đặt tên Chuẩn V6/V7, cấu hình tích hợp AI qua MCP 2026-07-28 và giao diện mở rộng Plugin được tập trung tại một nơi.",

    "docs.qsTitle": "1. Bắt đầu nhanh trong 5 phút",
    "docs.qsDesc":
      "Khởi tạo kho học thuật đầu tiên, quét chỉ mục SQLite FTS5 và mở giao diện Desktop Workspace trên Windows, Linux hoặc Android.",

    "docs.cliTitle": "2. Trình khám phá lệnh CLI (47 lệnh + 9 bí danh)",
    "docs.cliDesc":
      "Tìm kiếm tức thì theo tên lệnh, bí danh hoặc mô tả, hoặc lọc theo từng nhóm tính năng để sao chép ví dụ chuẩn.",
    "docs.cliSearchPlaceholder": "Tìm lệnh CLI (ví dụ: quet, mcp, so-hoa, sync, android)...",

    "docs.v6Title": "3. Quy ước Chuẩn V6 & Danh mục V7",
    "docs.v6Desc":
      "Chuẩn V6 chuẩn hóa tên tệp/thư mục học thuật nhất quán trên Windows/Linux/Android; Danh mục V7 cung cấp bộ quy tắc tỉa nhánh thông minh và 5 mã lỗi kiểm toán.",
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
    "docs.mcpToolsTitle": "Danh mục đầy đủ 19 công cụ MCP & 3 mẫu tài nguyên kas://",

    "docs.plugTitle": "5. Plugin SDK (kas.plugins — 5 Hooks cô lập lỗi)",
    "docs.plugDesc":
      "Mở rộng KAS qua Python entry_points (group = \"kas.plugins\") hoặc tệp thả vào ~/.config/kas/plugins/*.py. Mọi lỗi plugin đều được cô lập để không ảnh hưởng lõi hệ thống.",

    "docs.faqTitle": "6. Khắc phục sự cố nhanh (FAQ)",
    "docs.faq1Q": "Windows 11 Smart App Control chặn tệp .exe thì xử lý thế nào?",
    "docs.faq1A": "Hãy dùng gói kas-windows-sac-safe.zip hoặc lệnh cài PowerShell 1 dòng trên trang Tải xuống — gói này chạy thuần Python/stdlib-http, 100% tương thích SAC.",
    "docs.faq2Q": "Chạy kas quet có sửa đổi hay xóa tệp gốc trong kho không?",
    "docs.faq2A": "Không. kas quet luôn chỉ đọc (read-only). Mọi thao tác sửa/xóa từ Explorer v2 đều đi qua .kas_quarantine/ và có thể hoàn tác.",
    "docs.faq3Q": "Cập nhật Android APK v2 có làm mất dữ liệu kho trên điện thoại không?",
    "docs.faq3A": "Không. Mọi bản phát hành kas-android.apk đều dùng cùng chứng chỉ ký phát hành vĩnh viễn SHA-1 cố định nên có thể cài đè trực tiếp.",
  },
  en: {
    "meta.docs.title": "KAS v2.4.0 Docs — Quickstart, CLI Explorer, V6/V7 & MCP 2026-07-28",
    "meta.docs.description":
      "5-minute quickstart, searchable 47-command CLI explorer, Chuẩn V6/V7 catalog rules, MCP 2026-07-28 JSON config generator (19 tools), and kas.plugins SDK.",

    "docs.tocTitle": "DOCUMENTATION",
    "docs.tocQuickstart": "1. 5-Minute Quickstart",
    "docs.tocCli": "2. CLI Command Explorer",
    "docs.tocV6V7": "3. Chuẩn V6 & V7 Catalog",
    "docs.tocMcp": "4. AI & MCP 2026-07-28",
    "docs.tocPlugins": "5. Plugin SDK (kas.plugins)",
    "docs.tocFaq": "6. Troubleshooting (FAQ)",

    "docs.kicker": "TECHNICAL DOCUMENTATION · KAS v2.4.0",
    "docs.h1": "KAS Documentation & Operations Guide",
    "docs.lead":
      "Every CLI command, Chuẩn V6/V7 naming convention, MCP 2026-07-28 AI integration snippet, and plugin hook documented in one place.",

    "docs.qsTitle": "1. 5-Minute Quickstart",
    "docs.qsDesc":
      "Connect your first academic vault, build the SQLite FTS5 index, and launch the Desktop Workspace on Windows, Linux, or Android.",

    "docs.cliTitle": "2. CLI Command Explorer (47 Commands + 9 Aliases)",
    "docs.cliDesc":
      "Search live by command name, alias, or description, or filter by functional category with 1-click copy examples.",
    "docs.cliSearchPlaceholder": "Search CLI commands (e.g. quet, mcp, so-hoa, sync, android)...",

    "docs.v6Title": "3. Chuẩn V6 Naming & Danh mục V7 Catalog",
    "docs.v6Desc":
      "Chuẩn V6 normalizes academic filenames across Windows/Linux/Android; Danh mục V7 defines Smart Pruning rules and 5 structured audit codes.",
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
    "docs.mcpToolsTitle": "Complete Catalog of 19 MCP Tools & 3 kas:// Resource Templates",

    "docs.plugTitle": "5. Plugin SDK (kas.plugins — 5 Fault-Isolated Hooks)",
    "docs.plugDesc":
      "Extend KAS via Python entry_points (group = \"kas.plugins\") or drop-in files under ~/.config/kas/plugins/*.py. Plugin errors are isolated from core runtime.",

    "docs.faqTitle": "6. Quick Troubleshooting (FAQ)",
    "docs.faq1Q": "What if Windows 11 Smart App Control blocks the standalone .exe?",
    "docs.faq1A": "Use kas-windows-sac-safe.zip or the 1-line PowerShell installer on the Download page — it runs pure Python/stdlib-http and is 100% SAC-compatible.",
    "docs.faq2Q": "Does kas quet modify or delete original files in my vault?",
    "docs.faq2A": "No. kas quet is strictly read-only. Destructive moves or deletes in Explorer v2 route through .kas_quarantine/ with SQLite undo.",
    "docs.faq3Q": "Will updating Android APK v2 wipe my local vault data?",
    "docs.faq3A": "No. Every official kas-android.apk release is signed with the same permanent SHA-1 release certificate for safe in-place upgrades.",
  },
};
