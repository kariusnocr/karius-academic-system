/**
 * Karius Academic System (KAS v2.4.0) — Homepage Bilingual Dictionary (VI / EN)
 */
export const PAGE_DICT = {
  vi: {
    "meta.home.title": "Karius Academic System (KAS v2.4.0) — Quản trị Tri thức Học thuật Cục bộ",
    "meta.home.description":
      "Hệ thống quản trị kho tài liệu học thuật cho Windows và Android: tìm kiếm FTS5, Chuẩn V6/V7, Hybrid RAG cục bộ, MCP 2026-07-28 và đồng bộ 2 chiều.",

    "home.eyebrow": "KAS v2.4.0 · LOCAL-FIRST · WINDOWS · ANDROID",
    "home.h1": "Quản trị kho tri thức học thuật chuẩn mực, hoàn toàn cục bộ.",
    "home.lead":
      "Hợp nhất thư mục máy tính, Google Drive, WebDAV, S3/R2 và Android vào một chỉ mục SQLite FTS5 tốc độ cao — tích hợp Chuẩn V6/V7, Hybrid RAG, 19 công cụ MCP 2026-07-28 và đồng bộ 2 chiều không phụ thuộc đám mây.",
    "home.ctaPrimary": "Tải KAS v2.4.0",
    "home.ctaDocs": "Đọc tài liệu & CLI",
    "home.osNote1": "Miễn phí & mã nguồn mở",
    "home.osNote2": "Không telemetry",
    "home.osNote3": "Tối ưu cho Windows & Android",

    "home.wsTitle": "Không gian làm việc KAS v2.4.0",
    "home.wsTabExplorer": "Explorer v2",
    "home.wsTabRag": "Hybrid RAG",
    "home.wsTabAndroid": "Android APK v2",
    "home.wsTabMcp": "MCP 2026-07-28",

    "home.proof1Val": "5 Kho",
    "home.proof1Lbl": "Local · Drive · WebDAV · S3/R2 · rclone",
    "home.proof2Val": "19 MCP",
    "home.proof2Lbl": "Công cụ chuẩn MCP 2026-07-28 + 3 kas://",
    "home.proof3Val": "160 API",
    "home.proof3Lbl": "Đồng nhất 100% FastAPI ↔ stdlib-http",
    "home.proof4Val": "100% Local",
    "home.proof4Lbl": "SQLite WAL + FTS5 + Hybrid Vector cục bộ",
    "home.proof5Val": "166+ Test",
    "home.proof5Lbl": "CI xanh cho Windows 11 & Android APK v2",

    "home.pillarsKicker": "5 TRỤ CỘT KIẾN TRÚC v2.4.0",
    "home.pillarsTitle": "Một lõi dữ liệu thống nhất cho toàn bộ vòng đời tài liệu học thuật",
    "home.pillarsLead":
      "Từ lúc thu thập, chuẩn hóa tên Chuẩn V6, số hóa OCR/Whisper, nghiên cứu bằng Hybrid RAG đến đồng bộ 2 chiều sang điện thoại Android.",
    "home.pillarTab1": "1. Đa kho & Explorer v2",
    "home.pillarTab2": "2. Học thuật & Số hóa",
    "home.pillarTab3": "3. Hybrid RAG & Study Studio",
    "home.pillarTab4": "4. Chatbot AI & MCP 2026-07-28",
    "home.pillarTab5": "5. Android APK v2 & Đồng bộ",

    "home.v6Kicker": "TRÌNH MÔ PHỎNG TRỰC TIẾP · CORE/NAMING_RULES.PY",
    "home.v6Title": "Trải nghiệm Chuẩn đặt tên V6 ngay trên trình duyệt",
    "home.v6Lead":
      "Thử nhập tên tệp hoặc thư mục bất kỳ và chuyển đổi giữa 4 bộ quy tắc thật của KAS để xem cách hệ thống loại bỏ ký tự rác, chuẩn hóa tiếng Việt/ngoại lệ công nghệ và kiểm toán lỗi V6/V7.",
    "home.v6InputLabel": "Tên tệp hoặc thư mục đầu vào",
    "home.v6InputPlaceholder": "Ví dụ: [01] giao_trinh_triet_hoc_vnu (final).PDF",
    "home.v6TypeLabel": "Loại đối tượng",
    "home.v6TypeFile": "Tệp tin",
    "home.v6TypeFolder": "Thư mục",
    "home.v6PresetLabel": "Bộ quy tắc (Preset)",
    "home.v6SamplesLabel": "Mẫu thử nhanh:",
    "home.v6OutputTitle": "Kết quả chuẩn hóa",
    "home.v6RulesTitle": "Quy tắc & kiểm toán đã áp dụng",

    "home.platKicker": "NỀN TẢNG HỖ TRỢ & CAM KẾT BẢO MẬT",
    "home.platTitle": "Tối ưu cho Windows 11 SAC và Android 8.0+",
    "home.platLead":
      "KAS tập trung chuyên sâu vào hai nền tảng Windows 10/11 và Android 8.0+ cho sinh viên và nhà nghiên cứu.",
    "home.platWinTitle": "Windows 10/11 (SAC-Safe)",
    "home.platWinBadge": "Khuyên dùng",
    "home.platWin1": "Gói ZIP SAC-Safe không cần biên dịch, vượt Smart App Control.",
    "home.platWin2": "Tệp thực thi độc lập kas-windows-x64.exe hoặc cài qua PowerShell.",
    "home.platWin3": "Toàn bộ script .ps1/.cmd chuẩn 7-bit ASCII + CRLF.",
    "home.platWinCta": "Tải cho Windows",

    "home.platAndTitle": "Android 8.0+ (APK v2)",
    "home.platAndBadge": "Chứng chỉ vĩnh viễn",
    "home.platAnd1": "APK gốc nhúng Python 3.11 (Chaquopy), ký bằng khoá SHA-1 cố định.",
    "home.platAnd2": "Chọn thư mục SAF, Share-to-KAS, quét QR ghép đôi & mã ISBN.",
    "home.platAnd3": "Đồng bộ nền JobScheduler và đồng bộ 2 chiều qua Wi-Fi LAN.",
    "home.platAndCta": "Tải APK Android",

    "home.sec1Title": "Không Telemetry & Không ID cứng",
    "home.sec1Desc": "Mọi chỉ mục SQLite, vector nhúng và ghi chú nằm trên thiết bị của bạn; cấu hình sạch hoàn toàn.",
    "home.sec2Title": "App Lock PBKDF2 200.000 vòng",
    "home.sec2Desc": "Khóa ứng dụng cục bộ, ghép đôi LAN bằng mã PIN 6 số/QR và kiểm tra CSRF/Origin nghiêm ngặt.",
    "home.sec3Title": "Cách ly An toàn & Hoàn tác",
    "home.sec3Desc": "Mọi thao tác xóa/di chuyển đi qua .kas_quarantine/ và nhật ký hoàn tác SQLite cùng xác minh SHA-256.",
  },
  en: {
    "meta.home.title": "Karius Academic System (KAS v2.4.0) — Local-First Academic Knowledge Suite",
    "meta.home.description":
      "Local-first multi-vault academic knowledge management for Windows and Android: SQLite FTS5, V6/V7 standards, Local Hybrid RAG, MCP 2026-07-28, and two-way sync.",

    "home.eyebrow": "KAS v2.4.0 · LOCAL-FIRST · WINDOWS · ANDROID",
    "home.h1": "Scholarly knowledge management, engineered to run locally.",
    "home.lead":
      "Unify local folders, Google Drive, WebDAV, S3/R2, and Android under one SQLite FTS5 index — with V6/V7 naming standards, Local Hybrid RAG, 19 MCP 2026-07-28 tools, and two-way sync without cloud lock-in.",
    "home.ctaPrimary": "Download KAS v2.4.0",
    "home.ctaDocs": "Read Docs & CLI",
    "home.osNote1": "Free & open source",
    "home.osNote2": "Zero telemetry",
    "home.osNote3": "Built for Windows & Android",

    "home.wsTitle": "KAS v2.4.0 Workspace",
    "home.wsTabExplorer": "Explorer v2",
    "home.wsTabRag": "Hybrid RAG",
    "home.wsTabAndroid": "Android APK v2",
    "home.wsTabMcp": "MCP 2026-07-28",

    "home.proof1Val": "5 Backends",
    "home.proof1Lbl": "Local · Drive · WebDAV · S3/R2 · rclone",
    "home.proof2Val": "19 MCP",
    "home.proof2Lbl": "MCP 2026-07-28 tools + 3 kas:// URIs",
    "home.proof3Val": "160 APIs",
    "home.proof3Lbl": "100% FastAPI ↔ stdlib-http parity",
    "home.proof4Val": "100% Local",
    "home.proof4Lbl": "SQLite WAL + FTS5 + local Hybrid Vector",
    "home.proof5Val": "166+ Tests",
    "home.proof5Lbl": "Green CI for Windows 11 & Android APK v2",

    "home.pillarsKicker": "5 ARCHITECTURAL PILLARS · v2.4.0",
    "home.pillarsTitle": "One unified core for the entire academic document lifecycle",
    "home.pillarsLead":
      "From ingestion, V6 normalization, and OCR/Whisper digitization to Hybrid RAG study tools and two-way Android LAN sync.",
    "home.pillarTab1": "1. Multi-Vault & Explorer v2",
    "home.pillarTab2": "2. Academic & Digitizer",
    "home.pillarTab3": "3. Hybrid RAG & Study Studio",
    "home.pillarTab4": "4. AI Chatbot & MCP 2026-07-28",
    "home.pillarTab5": "5. Android APK v2 & Sync",

    "home.v6Kicker": "LIVE SIMULATOR · CORE/NAMING_RULES.PY",
    "home.v6Title": "Try the Chuẩn V6 naming engine right in your browser",
    "home.v6Lead":
      "Enter any file or folder name and switch across all 4 real KAS naming presets to see how noise is stripped, technical exceptions are preserved, and V6/V7 audit codes trigger.",
    "home.v6InputLabel": "Input file or folder name",
    "home.v6InputPlaceholder": "Example: [01] giao_trinh_triet_hoc_vnu (final).PDF",
    "home.v6TypeLabel": "Item type",
    "home.v6TypeFile": "File",
    "home.v6TypeFolder": "Folder",
    "home.v6PresetLabel": "Naming preset",
    "home.v6SamplesLabel": "Quick samples:",
    "home.v6OutputTitle": "Normalized output",
    "home.v6RulesTitle": "Applied rules & audit findings",

    "home.platKicker": "SUPPORTED PLATFORMS & SECURITY GUARANTEES",
    "home.platTitle": "Built for Windows 11 SAC and Android 8.0+",
    "home.platLead":
      "KAS focuses exclusively on Windows 10/11 and Android 8.0+ for students and researchers.",
    "home.platWinTitle": "Windows 10/11 (SAC-Safe)",
    "home.platWinBadge": "Recommended",
    "home.platWin1": "Zero-binary SAC-Safe ZIP designed for Windows 11 Smart App Control.",
    "home.platWin2": "Standalone kas-windows-x64.exe or 1-line PowerShell installer.",
    "home.platWin3": "All .ps1/.cmd scripts enforced pure 7-bit ASCII + CRLF.",
    "home.platWinCta": "Download for Windows",

    "home.platAndTitle": "Android 8.0+ (APK v2)",
    "home.platAndBadge": "Permanent signing",
    "home.platAnd1": "Native APK embedding Python 3.11 (Chaquopy), permanently SHA-1 signed.",
    "home.platAnd2": "SAF folder picker, Share-to-KAS, QR LAN pairing & ISBN barcode scanner.",
    "home.platAnd3": "JobScheduler background sync and two-way Wi-Fi LAN delta merge.",
    "home.platAndCta": "Download Android APK",

    "home.sec1Title": "Zero Telemetry & No Hardcoded IDs",
    "home.sec1Desc": "Every SQLite index, embedding, and note stays on your device with clean default config.",
    "home.sec2Title": "PBKDF2 200k-Round App Lock",
    "home.sec2Desc": "Local app lock, 6-digit PIN/QR LAN pairing, and strict CSRF/Origin enforcement.",
    "home.sec3Title": "Safe Quarantine & Undo Journal",
    "home.sec3Desc": "Destructive moves route through .kas_quarantine/ with SQLite undo and SHA-256 verification.",
  },
};
