/**
 * Karius Academic System (KAS v2.0.2) — Architecture & Changelog Bilingual Dictionary (VI / EN)
 */

export const PAGE_DICT = {
  vi: {
    "meta.changelog.title": "Kiến trúc 7-Layer DAG & 3 Trụ cột — KAS v2.0.2",
    "meta.changelog.description":
      "Sơ đồ kiến trúc 7-Layer DAG (<= 600 LOC, CC <= 12), 4 MCP Apps Sidecars chỉ-đọc, Plugin API v2.2, Opt-In OAuth 2.1 + PKCE Team Gateway, SQLite schema_v2 tinh gọn, SSOT v2.0.2 (IR 2.0.0) và lịch sử phát hành KAS v2.0.2.",

    "chg.kicker": "KIẾN TRÚC & LỊCH SỬ PHÁT HÀNH",
    "chg.h1": "Kiến trúc KAS v2.0.2 & Lịch sử Phát hành",
    "chg.lead":
      "Tổng quan kiến trúc 100% Python trên 7-Layer DAG một chiều (<= 600 LOC, CC <= 12, 0 biến toàn cục sc.*) nối 7 nền tảng AI qua MCP 2026-07-28 (54 công cụ + 4 MCP Apps Sidecars ui://kas/* + Opt-In OAuth 2.1 + PKCE), SQLite schema_v2, Plugin API v2.2 (9 hooks), 2 Plugin chính thức và Digitizer SSOT v2.0.2 (IR 2.0.0, Apache-2.0).",

    "chg.archTitle": "Sơ đồ Kiến trúc 7-Layer DAG & 3 Trụ cột (KAS v2.0.2)",
    "chg.archDesc":
      "Phụ thuộc một chiều nghiêm ngặt L0 -> L6 (0 vòng lặp, <= 600 LOC, CC <= 12), VaultContext bất biến, SQLite WAL schema_v2 tinh gọn và phòng thủ MCP 3 lớp + OAuth 2.1 + ASI06 không đường tắt.",

    "chg.timelineKicker": "LỊCH SỬ PHÁT HÀNH",
    "chg.timelineTitle": "Lịch sử phiên bản — KAS v2.0.2, v2.0.1, v2.0.0, v1.3.0, v1.2.0, v1.1.0 & v1.0.0",
    "chg.timelineLead":
      "Mỗi bản phát hành được kiểm chứng đầy đủ trên Linux và Windows CI với RQI Evaluator, 10 tài nguyên chuẩn hóa, CycloneDX 1.5 SBOM (kas-sbom-v2.0.2.cdx.json) và SHA256SUMS-v2.0.2.txt.",
  },

  en: {
    "meta.changelog.title": "7-Layer DAG & 3 Core Pillars Architecture — KAS v2.0.2",
    "meta.changelog.description":
      "7-Layer DAG pure-Python architecture (<= 600 LOC, CC <= 12), 4 Read-Only MCP Apps Sidecars, Plugin API v2.2, Opt-In OAuth 2.1 + PKCE Team Gateway, clean SQLite schema_v2, SSOT v2.0.2 (IR 2.0.0), and KAS v2.0.2 release notes.",

    "chg.kicker": "ARCHITECTURE & RELEASE HISTORY",
    "chg.h1": "KAS v2.0.2 Architecture & Release History",
    "chg.lead":
      "How the 100% pure-Python 7-Layer DAG (<= 600 LOC, CC <= 12, 0 mutable sc.* globals) connects 7 AI platforms over MCP 2026-07-28 (54 tools + 4 read-only MCP Apps sidecars ui://kas/* + opt-in OAuth 2.1 + PKCE), clean SQLite schema_v2, Plugin API v2.2 (9 hooks), 2 Official Plugins, and Apache-2.0 Digitizer SSOT v2.0.2 (IR 2.0.0).",

    "chg.archTitle": "7-Layer DAG & 3 Core Pillars Architecture (KAS v2.0.2)",
    "chg.archDesc":
      "Strict acyclic L0 -> L6 layering (zero import cycles, <= 600 LOC, CC <= 12), immutable VaultContext DI, clean SQLite WAL schema_v2, and zero-bypass 3-layer MCP + OAuth 2.1 + ASI06 defense.",

    "chg.timelineKicker": "RELEASE HISTORY",
    "chg.timelineTitle": "Release History — KAS v2.0.2, v2.0.1, v2.0.0, v1.3.0, v1.2.0, v1.1.0 & v1.0.0",
    "chg.timelineLead":
      "Verified on Linux and Windows CI with the RQI Evaluator, 10 deterministic assets, CycloneDX 1.5 SBOM (kas-sbom-v2.0.2.cdx.json), and SHA256SUMS-v2.0.2.txt checksums.",
  },
};
