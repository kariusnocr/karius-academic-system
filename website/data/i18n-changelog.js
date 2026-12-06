/**
 * Karius Academic System (KAS v3.0.0) — Architecture & Changelog Bilingual Dictionary (VI / EN)
 */
export const PAGE_DICT = {
  vi: {
    "meta.changelog.title": "Kiến trúc & Lịch sử Phiên bản KAS (v1.9.0 → v3.0.0)",
    "meta.changelog.description":
      "Sơ đồ kiến trúc 5 tầng của Karius Academic System (KAS v3.0.0) và dòng thời gian phát hành chi tiết từ v1.9.0 đến v3.0.0 (Digitizer Studio Complete, Second Brain & File Studio).",

    "chg.kicker": "KIẾN TRÚC HỆ THỐNG & LỘ TRÌNH PHÁT HÀNH",
    "chg.h1": "Kiến trúc 5 tầng & Lịch sử Phiên bản",
    "chg.lead":
      "Toàn cảnh cách KAS hợp nhất 5 backend lưu trữ, SQLite WAL Schema v9 (HLC/CRDT + MCP Audit), KAS Digitizer Studio v2 (OCR/HTR/VAD/Batch/EPUB/LaTeX), 261 HTTP routes (FastAPI ↔ stdlib), 50 công cụ MCP 2026-07-28 bảo mật 3 lớp và ứng dụng Android APK v2.",

    "chg.archTitle": "Sơ đồ Kiến trúc 5 Tầng (KAS v3.0.0)",
    "chg.archDesc":
      "Thiết kế tách biệt tầng lưu trữ, chỉ mục cục bộ và giao vận giúp Windows SAC-Safe (stdlib-http), FastAPI Desktop và Android Chaquopy dùng chung 100% logic lõi.",

    "chg.timelineKicker": "DÒNG THỜI GIAN PHÁT HÀNH",
    "chg.timelineTitle": "Lịch sử nâng cấp từ v1.9.0 đến v3.0.0",
    "chg.timelineLead":
      "Mỗi phiên bản đều được kiểm thử tự động cho Windows 11 SAC và Android Gradle trước khi gắn thẻ phát hành.",
  },
  en: {
    "meta.changelog.title": "KAS Architecture & Release Changelog (v1.9.0 → v3.0.0)",
    "meta.changelog.description":
      "5-layer architecture diagram of Karius Academic System (KAS v3.0.0) and full release timeline from v1.9.0 through v3.0.0 (Digitizer Studio Complete, Second Brain, HLC/CRDT & 3-Layer MCP Defense).",

    "chg.kicker": "SYSTEM ARCHITECTURE & RELEASE TIMELINE",
    "chg.h1": "5-Layer Architecture & Release History",
    "chg.lead":
      "How KAS unifies 5 storage backends, SQLite WAL Schema v9 (HLC/CRDT + MCP Audit), KAS Digitizer Studio v2 (OCR/HTR/VAD/Batch/EPUB/LaTeX), 261 HTTP routes (FastAPI ↔ stdlib), 50 3-layer defended MCP 2026-07-28 tools, and Native Android APK v2.",

    "chg.archTitle": "5-Layer System Architecture (KAS v3.0.0)",
    "chg.archDesc":
      "Clean separation between storage adapters, local indexing, and transport layers allows Windows SAC-Safe (stdlib-http), FastAPI Desktop, and Android Chaquopy to share 100% of core logic.",

    "chg.timelineKicker": "RELEASE TIMELINE",
    "chg.timelineTitle": "Upgrade History from v1.9.0 to v3.0.0",
    "chg.timelineLead":
      "Every release is validated on Windows 11 SAC and Android Gradle CI before publishing signed artifacts.",
  },
};
