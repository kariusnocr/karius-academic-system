/**
 * Karius Academic System (KAS v1.3.0) — Docs Hub Bilingual Dictionary (VI / EN)
 */

export const PAGE_DICT = {
  vi: {
    "meta.docs.title":
      "Tài liệu KAS v1.3.0 — Quickstart, CLI Explorer, Chuẩn V6/V7, MCP 2026-07-28 & Plugin API v2.1",
    "meta.docs.description":
      "Hướng dẫn kết nối nhanh 2 phút cho 7 nền tảng AI, trình khám phá lệnh CLI kas, quy ước Chuẩn V6/V7, cấu hình JSON/TOML cho MCP 2026-07-28, Kho Kinh nghiệm Merkle-DAG + ASI06 và Plugin API v2.1 (8 hooks).",

    "docs.tocTitle": "MỤC LỤC",
    "docs.tocQuickstart": "1. Kết nối nhanh 2 phút",
    "docs.tocCli": "2. Trình khám phá CLI",
    "docs.tocV6V7": "3. Chuẩn V6 & Danh mục V7",
    "docs.tocMcp": "4. MCP 2026-07-28",
    "docs.tocPlugins": "5. Plugin API v2.1 (8 Hooks)",
    "docs.tocFaq": "6. Giấy phép & FAQ",

    "docs.kicker": "TÀI LIỆU KỸ THUẬT · KAS v1.3.0",
    "docs.h1": "Tài liệu Vận hành KAS v1.3.0",
    "docs.lead":
      "Tra cứu nhanh lệnh CLI, quy ước Chuẩn V6/V7, cấu hình MCP 2026-07-28 kèm Kho Kinh nghiệm Tích lũy (kas://experience/lessons & kas://experience/context) và Plugin API v2.1 (8 hooks, 2 plugin chính thức).",

    "docs.qsTitle": "1. Kết nối nhanh trong 2 phút",
    "docs.qsDesc":
      "Clone kho Python thuần khiết, chạy connect.py cho 7 nền tảng AI, kiểm tra doctor và khởi tạo chỉ mục SQLite WAL hợp nhất (schema_v1.py).",

    "docs.cliTitle": "2. Trình khám phá CLI (Tự động đồng bộ từ mã nguồn)",
    "docs.cliDesc":
      "Tìm tức thì theo tên lệnh, bí danh hoặc mô tả và sao chép câu lệnh mẫu.",
    "docs.cliSearchPlaceholder":
      "Tìm lệnh CLI (vault, studio, file, brain, quet, mcp, plugins, experience)...",

    "docs.v6Title": "3. Chuẩn đặt tên V6 & Danh mục V7",
    "docs.v6Desc":
      "Chuẩn V6 chuẩn hóa tên tệp học thuật đa hệ điều hành (NFC-safe, không làm biến dạng ký hiệu khoa học); Danh mục V7 định nghĩa tỉa nhánh thông minh và 5 mã kiểm toán.",
    "docs.v7ColCode": "Mã kiểm toán",
    "docs.v7ColMeaning": "Ý nghĩa & hướng xử lý",
    "docs.v7Code1Desc": "Thư mục kỹ thuật/rác (.git, __pycache__, node_modules, .DS_Store) được bỏ qua khi quét.",
    "docs.v7Code2Desc": "Thư mục rỗng hoặc mồ côi không chứa tài liệu học thuật hợp lệ.",
    "docs.v7Code3Desc": "Trùng tên tệp/thư mục sau khi chuẩn hóa về khóa không dấu.",
    "docs.v7Code4Desc": "Tên vi phạm quy tắc Chuẩn V6 (ký tự cấm, khoảng trắng thừa, đuôi viết hoa, nhãn rác).",
    "docs.v7Code5Desc": "Nhánh thư mục lồng sâu 1-con có thể tinh gọn (Smart Pruning) mà không mất ngữ cảnh.",

    "docs.mcpTitle": "4. Máy chủ MCP 2026-07-28 (Phòng thủ 3 Lớp & Kho Kinh nghiệm)",
    "docs.mcpDesc":
      "Chọn nền tảng AI (gồm TOML chuẩn cho OpenAI Codex) để sao chép cấu hình, hoặc chạy python3 python_mcp_hub/connect.py install --client all.",
    "docs.mcpToolsTitle": "Danh mục công cụ MCP 2026-07-28, Prompts & tài nguyên kas://",

    "docs.plugTitle": "5. Plugin API v2.1 (kas.plugins — 8 Hooks cô lập lỗi)",
    "docs.plugDesc":
      "Mở rộng KAS qua Python entry_points (group = \"kas.plugins\") hoặc tệp thả vào ~/.config/kas/plugins/*.py. Hỗ trợ 8 hooks: parsers, smart rules, MCP tools, storage backends, ingestors, RAG rerankers, translators và visual renderers — kèm 2 plugin chính thức: kas-plugin-cloud-backends và kas-plugin-publishers.",

    "docs.faqTitle": "6. Giấy phép Dual-Track & Câu hỏi thường gặp",
    "docs.faq1Q": "Giấy phép Dual-Track của KAS v1.3.0 áp dụng ra sao?",
    "docs.faq1A":
      "Track 1 (Proprietary — LICENSE) bảo hộ mã nguồn lõi src/, python_mcp_hub/, plugins/ (2 plugin chính thức), scripts/ và website/. Track 2 (Apache-2.0 — digitizer_ssot/LICENSE) mở hoàn toàn Digitizer SSOT v1.3.0 (Canonical IR 1.2.0, 100% stdlib) với 0 phụ thuộc AGPL/GPL.",
    "docs.faq2Q": "Tác tử AI gọi MCP có thể làm hỏng tài liệu gốc hoặc lộ bí mật không?",
    "docs.faq2A":
      "Không. Cổng MCP mặc định chạy ở chế độ read_only, chặn thoát thư mục bằng VaultRootJail, bọc dữ liệu bằng <untrusted_vault_data> chống IPI 10 ngôn ngữ + BiDi, ghi mcp_audit_log, bảo vệ ghi bằng .kas_quarantine/ + SHA-256 + Undo SQLite, và lọc Kho Kinh nghiệm qua ExperienceSanitizer Zero-Leak + cổng cách ly OWASP ASI06.",
    "docs.faq3Q": "KAS v1.3.0 chạy trên môi trường nào?",
    "docs.faq3A":
      "100% thuần Python 3.11+ trên Windows 10/11, macOS và Linux; kết nối trực tiếp vào Antigravity, OpenAI Codex, Claude Code/Desktop, Cursor, Gemini CLI và Windsurf.",
  },

  en: {
    "meta.docs.title":
      "KAS v1.3.0 Docs — Quickstart, CLI Explorer, V6/V7, MCP 2026-07-28 & Plugin API v2.1",
    "meta.docs.description":
      "2-minute setup for 7 AI platforms, searchable CLI explorer, Chuẩn V6/V7 naming rules, MCP 2026-07-28 JSON/TOML configs, Merkle-DAG + ASI06 Experience Vault, and Plugin API v2.1 (8 hooks).",

    "docs.tocTitle": "CONTENTS",
    "docs.tocQuickstart": "1. 2-Minute Quickstart",
    "docs.tocCli": "2. CLI Explorer",
    "docs.tocV6V7": "3. Chuẩn V6 & V7 Catalog",
    "docs.tocMcp": "4. MCP 2026-07-28",
    "docs.tocPlugins": "5. Plugin API v2.1 (8 Hooks)",
    "docs.tocFaq": "6. License & FAQ",

    "docs.kicker": "TECHNICAL DOCUMENTATION · KAS v1.3.0",
    "docs.h1": "KAS v1.3.0 Operator Documentation",
    "docs.lead":
      "Search CLI commands, Chuẩn V6/V7 rules, MCP 2026-07-28 configs with the Accumulated Experience Vault (kas://experience/lessons & kas://experience/context), and Plugin API v2.1 (8 hooks, 2 official plugins).",

    "docs.qsTitle": "1. 2-Minute AI Quickstart",
    "docs.qsDesc":
      "Clone the pure-Python repo, auto-wire all 7 AI platforms via connect.py, run doctor, and initialize your unified SQLite WAL vault index (schema_v1.py).",

    "docs.cliTitle": "2. CLI Explorer (Auto-Synced from Source)",
    "docs.cliDesc":
      "Filter live by command, alias, category, or description and copy runnable examples.",
    "docs.cliSearchPlaceholder":
      "Search CLI commands (vault, studio, file, brain, quet, mcp, plugins, experience)...",

    "docs.v6Title": "3. Chuẩn V6 Naming & Danh mục V7",
    "docs.v6Desc":
      "Chuẩn V6 standardizes cross-OS academic filenames (NFC-safe, preserving scientific notation); Danh mục V7 defines Smart Pruning and 5 audit codes.",
    "docs.v7ColCode": "Audit code",
    "docs.v7ColMeaning": "Meaning & remediation",
    "docs.v7Code1Desc": "Technical/junk directories (.git, __pycache__, node_modules, .DS_Store) skipped during scans.",
    "docs.v7Code2Desc": "Empty or orphaned folder containing no valid academic files.",
    "docs.v7Code3Desc": "Name collision after diacritic-insensitive normalization.",
    "docs.v7Code4Desc": "Filename violates Chuẩn V6 (illegal chars, extra spaces, uppercase ext, noise tags).",
    "docs.v7Code5Desc": "Single-child nested directory eligible for Smart Pruning without losing context.",

    "docs.mcpTitle": "4. MCP 2026-07-28 Server (3-Layer Defense & Experience Vault)",
    "docs.mcpDesc":
      "Select an AI client (including native TOML for OpenAI Codex) to copy its config, or run python3 python_mcp_hub/connect.py install --client all.",
    "docs.mcpToolsTitle": "MCP 2026-07-28 Tools, Prompts & kas:// Resources",

    "docs.plugTitle": "5. Plugin API v2.1 (kas.plugins — 8 Fault-Isolated Hooks)",
    "docs.plugDesc":
      "Extend KAS via Python entry_points (group = \"kas.plugins\") or drop-in files in ~/.config/kas/plugins/*.py. Supports 8 hooks: parsers, smart rules, MCP tools, storage backends, ingestors, RAG rerankers, translators, and visual renderers — plus 2 official plugins: kas-plugin-cloud-backends and kas-plugin-publishers.",

    "docs.faqTitle": "6. Dual-Track License & FAQ",
    "docs.faq1Q": "How does KAS v1.3.0 Dual-Track Licensing work?",
    "docs.faq1A":
      "Track 1 (Proprietary — LICENSE) covers core runtime code in src/, python_mcp_hub/, plugins/ (2 official plugins), scripts/, and website/. Track 2 (Apache-2.0 — digitizer_ssot/LICENSE) open-sources Digitizer SSOT v1.3.0 (Canonical IR 1.2.0, 100% stdlib) with zero AGPL/GPL dependencies.",
    "docs.faq2Q": "Can an AI agent calling MCP tools corrupt vault files or leak secrets?",
    "docs.faq2A":
      "No. The MCP gateway defaults to read_only, enforces VaultRootJail path boundaries, wraps vault data in <untrusted_vault_data> with 10-language + BiDi IPI detection, logs to mcp_audit_log, guards writes with .kas_quarantine/, SHA-256 checks, and SQLite Undo, and filters Experience Vault writes through the Zero-Leak ExperienceSanitizer + OWASP ASI06 poisoning quarantine.",
    "docs.faq3Q": "Which platforms and Python versions are supported?",
    "docs.faq3A":
      "100% pure Python 3.11+ across Windows 10/11, macOS, and Linux, connecting directly to Antigravity, OpenAI Codex, Claude Code/Desktop, Cursor, Gemini CLI, and Windsurf.",
  },
};
