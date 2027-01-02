/**
 * Karius Academic System (KAS v2.0.2) — Docs Hub Bilingual Dictionary (VI / EN)
 */

export const PAGE_DICT = {
  vi: {
    "meta.docs.title":
      "Tài liệu KAS v2.0.2 — Quickstart, CLI Explorer, Chuẩn V6/V7, MCP Apps, OAuth 2.1 & Plugin API v2.2",
    "meta.docs.description":
      "Hướng dẫn kết nối nhanh 2 phút cho 7 nền tảng AI, trình khám phá lệnh CLI kas, quy ước Chuẩn V6/V7, MCP 2026-07-28 + 4 MCP Apps Sidecars + Opt-In OAuth 2.1, SQLite schema_v2 và Plugin API v2.2 (9 hooks & Danh mục Plugin Cộng đồng).",

    "docs.tocTitle": "MỤC LỤC",
    "docs.tocQuickstart": "1. Kết nối nhanh 2 phút",
    "docs.tocCli": "2. Trình khám phá CLI",
    "docs.tocV6V7": "3. Chuẩn V6 & Danh mục V7",
    "docs.tocMcp": "4. MCP 2026-07-28 & Apps",
    "docs.tocPlugins": "5. Plugin API v2.2 (9 Hooks)",
    "docs.tocFaq": "6. Giấy phép & FAQ",

    "docs.kicker": "TÀI LIỆU KỸ THUẬT · KAS v2.0.2",
    "docs.h1": "Tài liệu Vận hành KAS v2.0.2",
    "docs.lead":
      "Tra cứu nhanh lệnh CLI, quy ước Chuẩn V6/V7, cấu hình MCP 2026-07-28 kèm 4 MCP Apps Sidecars chỉ-đọc (ui://kas/*), Opt-In OAuth 2.1 + PKCE Team Gateway, Kho Kinh nghiệm (kas://experience/context) và Plugin API v2.2 (9 hooks, 2 plugin chính thức & Danh mục Plugin Cộng đồng).",

    "docs.qsTitle": "1. Kết nối nhanh trong 2 phút",
    "docs.qsDesc":
      "Clone kho Python thuần khiết, chạy connect.py cho 7 nền tảng AI, kiểm tra doctor và khởi tạo chỉ mục SQLite WAL tinh gọn (schema_v2.py, nâng cấp tự động không mất dữ liệu từ v1.x).",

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

    "docs.mcpTitle": "4. Máy chủ MCP 2026-07-28, 4 MCP Apps Sidecars & Opt-In OAuth 2.1",
    "docs.mcpDesc":
      "Chọn nền tảng AI (gồm TOML chuẩn cho OpenAI Codex) để sao chép cấu hình, hoặc chạy python3 python_mcp_hub/connect.py install --platform all. Mặc định chỉ chạy cục bộ 127.0.0.1 read_only; OAuth 2.1 + PKCE S256 (RFC 9728/8707) chỉ kích hoạt khi bật tường minh.",
    "docs.mcpToolsTitle": "Danh mục công cụ MCP 2026-07-28, Prompts, 4 MCP Apps (ui://kas/*) & tài nguyên kas://",

    "docs.plugTitle": "5. Plugin API v2.2 (kas.plugins — 9 Hooks & Danh mục Plugin Cộng đồng)",
    "docs.plugDesc":
      "Mở rộng KAS qua Python entry_points (group = \"kas.plugins\") hoặc tệp thả vào ~/.config/kas/plugins/*.py. Hỗ trợ 9 hooks cô lập lỗi: parsers, smart rules, MCP tools, storage backends, ingestors, RAG rerankers, translators, visual renderers và register_mcp_apps (sidecars ui:// chỉ-đọc) — kèm 2 plugin chính thức và tiêu chuẩn Danh mục Plugin Cộng đồng.",
    "docs.plugCatTitle": "Danh mục Plugin Chính thức & Tiêu chuẩn Kiểm duyệt Cộng đồng (Plugin API v2.2)",
    "docs.plugCatColName": "Gói Plugin",
    "docs.plugCatColTier": "Trạng thái & API",
    "docs.plugCatColScope": "Phạm vi chức năng & Hooks",
    "docs.plugCatCloudTier": "Chính thức · API v2.2",
    "docs.plugCatCloudScope": "Lưu trữ đám mây thuần Python (WebDAV/Nextcloud, S3/R2/MinIO SigV4, rclone) qua register_backends.",
    "docs.plugCatPubTier": "Chính thức · API v2.2",
    "docs.plugCatPubScope": "Xuất bản học thuật thuần Python (EPUB 3.3, PPTX OOXML, LaTeX/BibTeX, ODT) qua builders & register_mcp_tools.",
    "docs.plugCatCommTier": "Cộng đồng · SDK Template",
    "docs.plugCatCommScope": "Tiêu chuẩn gửi duyệt: đặt tên kas-plugin-*, 0 phụ thuộc AGPL/GPL, trần LOC <= 600 & CC <= 12, mọi register_mcp_apps bắt buộc chỉ-đọc (CSP & WCAG 2.2 AA).",

    "docs.faqTitle": "6. Giấy phép Dual-Track & Câu hỏi thường gặp",
    "docs.faq1Q": "Giấy phép Dual-Track của KAS v2.0.2 áp dụng ra sao?",
    "docs.faq1A":
      "Track 1 (Proprietary — LICENSE) bảo hộ mã nguồn lõi src/, python_mcp_hub/, plugins/ (2 plugin chính thức), scripts/ và website/. Track 2 (Apache-2.0 — digitizer_ssot/LICENSE) mở hoàn toàn Digitizer SSOT v2.0.2 (Canonical IR 2.0.0, 100% stdlib) với 0 phụ thuộc AGPL/GPL.",
    "docs.faq2Q": "Tác tử AI gọi MCP hoặc mở MCP Apps có thể làm hỏng tài liệu gốc hay lộ bí mật không?",
    "docs.faq2A":
      "Không. Cổng MCP mặc định chạy ở chế độ read_only trên 127.0.0.1, chặn thoát thư mục bằng VaultRootJail, bọc dữ liệu bằng <untrusted_vault_data> chống IPI 10 ngôn ngữ + BiDi, 4 MCP Apps Sidecars chỉ-đọc kiểm định CSP (default-src 'none', connect-src 'none', script-src 'self') & WCAG 2.2 AA, OAuth 2.1 + PKCE chỉ bật tường minh, và Kho Kinh nghiệm qua ExperienceSanitizer Zero-Leak + cách ly OWASP ASI06.",
    "docs.faq3Q": "KAS v2.0.2 chạy trên môi trường nào và có nâng cấp mượt từ v1.x không?",
    "docs.faq3A":
      "100% thuần Python 3.11+ trên Windows 10/11, macOS và Linux; kết nối trực tiếp vào Antigravity, OpenAI Codex, Claude Code/Desktop, Cursor, Gemini CLI và Windsurf. Kho mới dùng SQLite schema_v2 tinh gọn (bỏ 9 bảng di sản), còn mọi kho v1.x cũ tự động nâng cấp không mất dữ liệu.",
  },

  en: {
    "meta.docs.title":
      "KAS v2.0.2 Docs — Quickstart, CLI Explorer, V6/V7, MCP Apps, OAuth 2.1 & Plugin API v2.2",
    "meta.docs.description":
      "2-minute setup for 7 AI platforms, searchable CLI explorer, Chuẩn V6/V7 naming rules, MCP 2026-07-28 + 4 Read-Only MCP Apps Sidecars + Opt-In OAuth 2.1, clean SQLite schema_v2, and Plugin API v2.2 (9 hooks & Community Plugin Catalog).",

    "docs.tocTitle": "CONTENTS",
    "docs.tocQuickstart": "1. 2-Minute Quickstart",
    "docs.tocCli": "2. CLI Explorer",
    "docs.tocV6V7": "3. Chuẩn V6 & V7 Catalog",
    "docs.tocMcp": "4. MCP 2026-07-28 & Apps",
    "docs.tocPlugins": "5. Plugin API v2.2 (9 Hooks)",
    "docs.tocFaq": "6. License & FAQ",

    "docs.kicker": "TECHNICAL DOCUMENTATION · KAS v2.0.2",
    "docs.h1": "KAS v2.0.2 Operator Documentation",
    "docs.lead":
      "Search CLI commands, Chuẩn V6/V7 rules, MCP 2026-07-28 configs with 4 Read-Only MCP Apps Sidecars (ui://kas/*), Opt-In OAuth 2.1 + PKCE Team Gateway, the Accumulated Experience Vault (kas://experience/context), and Plugin API v2.2 (9 hooks, 2 official plugins & Community Plugin Catalog).",

    "docs.qsTitle": "1. 2-Minute AI Quickstart",
    "docs.qsDesc":
      "Clone the pure-Python repo, auto-wire all 7 AI platforms via connect.py, run doctor, and initialize your clean SQLite WAL vault index (schema_v2.py with lossless v1.x -> v2.0 auto-upgrade).",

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

    "docs.mcpTitle": "4. MCP 2026-07-28 Server, 4 MCP Apps Sidecars & Opt-In OAuth 2.1",
    "docs.mcpDesc":
      "Select an AI client (including native TOML for OpenAI Codex) to copy its config, or run python3 python_mcp_hub/connect.py install --platform all. Loopback 127.0.0.1 read_only remains the default; OAuth 2.1 + PKCE S256 (RFC 9728/8707) activates only when explicitly opted in.",
    "docs.mcpToolsTitle": "MCP 2026-07-28 Tools, Prompts, 4 MCP Apps (ui://kas/*) & kas:// Resources",

    "docs.plugTitle": "5. Plugin API v2.2 (kas.plugins — 9 Hooks & Community Plugin Catalog)",
    "docs.plugDesc":
      "Extend KAS via Python entry_points (group = \"kas.plugins\") or drop-in files in ~/.config/kas/plugins/*.py. Supports 9 fault-isolated hooks: parsers, smart rules, MCP tools, storage backends, ingestors, RAG rerankers, translators, visual renderers, and register_mcp_apps (read-only ui:// sidecars) — plus 2 official plugins and Community Plugin Catalog criteria.",
    "docs.plugCatTitle": "Verified Official Plugins & Community Plugin Catalog Criteria (Plugin API v2.2)",
    "docs.plugCatColName": "Plugin Package",
    "docs.plugCatColTier": "Status & API",
    "docs.plugCatColScope": "Capabilities & Submission Criteria",
    "docs.plugCatCloudTier": "Official · API v2.2",
    "docs.plugCatCloudScope": "Pure-Python cloud storage backends (WebDAV/Nextcloud, S3/R2/MinIO SigV4, rclone) via register_backends.",
    "docs.plugCatPubTier": "Official · API v2.2",
    "docs.plugCatPubScope": "Pure-Python academic publishers (EPUB 3.3, PPTX OOXML, LaTeX/BibTeX, ODT) via builders & register_mcp_tools.",
    "docs.plugCatCommTier": "Community · SDK Template",
    "docs.plugCatCommScope": "Verified submission criteria: kas-plugin-* naming, zero AGPL/GPL dependencies, <= 600 LOC & CC <= 12 ceilings, and strictly read-only register_mcp_apps bundles (CSP & WCAG 2.2 AA).",

    "docs.faqTitle": "6. Dual-Track License & FAQ",
    "docs.faq1Q": "How does KAS v2.0.2 Dual-Track Licensing work?",
    "docs.faq1A":
      "Track 1 (Proprietary — LICENSE) covers core runtime code in src/, python_mcp_hub/, plugins/ (2 official plugins), scripts/, and website/. Track 2 (Apache-2.0 — digitizer_ssot/LICENSE) open-sources Digitizer SSOT v2.0.2 (Canonical IR 2.0.0, 100% stdlib) with zero AGPL/GPL dependencies.",
    "docs.faq2Q": "Can an AI agent calling MCP tools or MCP Apps corrupt vault files or leak secrets?",
    "docs.faq2A":
      "No. The MCP gateway defaults to loopback 127.0.0.1 read_only, enforces VaultRootJail path boundaries, wraps vault data in <untrusted_vault_data> with 10-language + BiDi IPI detection, audits all 4 read-only MCP Apps sidecars for strict CSP (default-src 'none', connect-src 'none', script-src 'self') & WCAG 2.2 AA, keeps OAuth 2.1 + PKCE opt-in, and filters Experience Vault writes through Zero-Leak ExperienceSanitizer + OWASP ASI06 quarantine.",
    "docs.faq3Q": "Which platforms are supported and is v1.x -> v2.0 upgrade lossless?",
    "docs.faq3A":
      "100% pure Python 3.11+ across Windows 10/11, macOS, and Linux, connecting directly to Antigravity, OpenAI Codex, Claude Code/Desktop, Cursor, Gemini CLI, and Windsurf. Fresh vaults initialize with clean SQLite schema_v2 (dropping 9 retired tables), while existing v1.x vaults upgrade losslessly.",
  },
};
