/**
 * Karius Academic System (KAS v1.2.0) — Architecture & Changelog Bilingual Dictionary (VI / EN)
 */

export const PAGE_DICT = {
  vi: {
    "meta.changelog.title": "Kiến trúc 7-Layer DAG & 3 Trụ cột — KAS v1.2.0",
    "meta.changelog.description":
      "Sơ đồ kiến trúc 7-Layer DAG, 3 Trụ cột cốt lõi, Kho Kinh nghiệm Zero-Leak, 2 Plugin chính thức và lịch sử phát hành KAS v1.2.0.",

    "chg.kicker": "KIẾN TRÚC & LỊCH SỬ PHÁT HÀNH",
    "chg.h1": "Kiến trúc KAS v1.2.0 & Lịch sử Phát hành",
    "chg.lead":
      "Tổng quan kiến trúc 100% Python trên 7-Layer DAG một chiều (<= 700 LOC, CC <= 15, 0 biến toàn cục sc.*) nối 7 nền tảng AI qua MCP 2026-07-28 (54 công cụ), 3 Trụ cột cốt lõi, Kho Kinh nghiệm Zero-Leak, 2 Plugin chính thức và Digitizer SSOT v1.2.0 (Apache-2.0).",

    "chg.archTitle": "Sơ đồ Kiến trúc 7-Layer DAG & 3 Trụ cột (KAS v1.2.0)",
    "chg.archDesc":
      "Phụ thuộc một chiều nghiêm ngặt L0 -> L6 (0 vòng lặp), VaultContext bất biến, SQLite WAL hợp nhất và phòng thủ MCP 3 lớp không đường tắt.",

    "chg.timelineKicker": "LỊCH SỬ PHÁT HÀNH",
    "chg.timelineTitle": "Lịch sử phiên bản — KAS v1.2.0, v1.1.0 & v1.0.0",
    "chg.timelineLead":
      "Mỗi bản phát hành được kiểm chứng đầy đủ trên Linux và Windows CI với RQI Evaluator, 10 tài nguyên chuẩn hóa, CycloneDX 1.5 SBOM (kas-sbom-v1.2.0.cdx.json) và SHA256SUMS-v1.2.0.txt.",
    "chg.v120Title": "KAS v1.2.0 — OMML v2, 16 Định dạng Xuất bản, Bộ nhớ Dịch thuật, Khớp Slide, Đồ thị OpenAlex & Duyệt Web W2",
    "chg.v120Summary":
      "Hoàn thiện WP-2.1..WP-2.8 & ADR-008: OMML v2 (<m:eqArr>, bảng đánh số 1x3, kiểm định SI), Granite-Docling-258M/UniMERNet nạp lười + bộ định tuyến PDF cấp trang, SQLite translation_memory, khớp Slide-Transcript + phụ đề kép .srt/.vtt + SenseVoice, đồ thị OpenAlex 50-DOI (citation_edges) + Literature Matrix + 7 sơ đồ/10 biểu đồ Okabe-Ito, 16+ định dạng xuất bản + ODT + JATS/TEI + ZIP chống Zip-Bomb + 16/16 QA, Tier W2 Playwright JS + snapshot MHTML/HTML, KAS-VN-DocBench Real + 100k int8 RAG, SSOT v1.2.0/IR 1.1.0 và siết CC <= 15.",
    "chg.v110Title": "KAS v1.1.0 — Gia cố kiến trúc, Zotero 7, Âm thanh 99+ ngôn ngữ, Pre-Flight & Nghiên cứu Web phân tầng",
    "chg.v110Summary":
      "Hoàn thiện WP-1.1..WP-1.8: 0 biến sc.* khả biến, trần <= 700 LOC, cầu nối Zotero 7 EAV, âm thanh 99+ ngôn ngữ/6 thể loại, 8 thể loại nội dung + 4 QA, Adaptive Pre-Flight + MCP Sampling/Elicitation/Progressive, bộ tối ưu Token 8 tầng + nghiên cứu Web W0/W1 (kas_web_research, 54 công cụ MCP), Experience Drafts, db-snapshot/restore, >= 2.000 fuzz cases và đóng gói xác định 10 tài nguyên.",
  },

  en: {
    "meta.changelog.title": "7-Layer DAG & 3 Core Pillars Architecture — KAS v1.2.0",
    "meta.changelog.description":
      "7-Layer DAG pure-Python architecture, 3 Core Pillars, Zero-Leak Experience Vault, 2 Official Plugins, and KAS v1.2.0 release notes.",

    "chg.kicker": "ARCHITECTURE & RELEASE HISTORY",
    "chg.h1": "KAS v1.2.0 Architecture & Release History",
    "chg.lead":
      "How the 100% pure-Python 7-Layer DAG (<= 700 LOC, CC <= 15, 0 mutable sc.* globals) connects 7 AI platforms over MCP 2026-07-28 (54 tools), 3 Core Pillars, Zero-Leak Experience Vault, 2 Official Plugins, and Apache-2.0 Digitizer SSOT v1.2.0.",

    "chg.archTitle": "7-Layer DAG & 3 Core Pillars Architecture (KAS v1.2.0)",
    "chg.archDesc":
      "Strict acyclic L0 -> L6 layering (zero import cycles), immutable VaultContext DI, unified SQLite WAL, and zero-bypass 3-layer MCP defense.",

    "chg.timelineKicker": "RELEASE HISTORY",
    "chg.timelineTitle": "Release History — KAS v1.2.0, v1.1.0 & v1.0.0",
    "chg.timelineLead":
      "Verified on Linux and Windows CI with the RQI Evaluator, 10 deterministic assets, CycloneDX 1.5 SBOM (kas-sbom-v1.2.0.cdx.json), and SHA256SUMS-v1.2.0.txt checksums.",
    "chg.v120Title": "KAS v1.2.0 — OMML v2, 16 Output Formats, Translation Memory, Slide-Align, OpenAlex Graph & Tier W2 Web",
    "chg.v120Summary":
      "Delivers WP-2.1..WP-2.8 & ADR-008: OMML v2 (<m:eqArr>, 1x3 equation numbering, SI checks), lazy MIT/Apache Granite-Docling-258M/UniMERNet + page-level PDF router, SQLite translation_memory, slide-to-transcript alignment + dual .srt/.vtt + SenseVoice, OpenAlex 50-DOI citation_edges + Literature Matrix + 7 diagrams/10 Okabe-Ito charts, 16+ canonical outputs + ODT publisher + JATS/TEI + anti-zip-bomb ZIP + 16/16 QA verifiers, Tier W2 Playwright JS + MHTML/HTML snapshots, KAS-VN-DocBench Real + 100k int8 RAG, SSOT v1.2.0/IR 1.1.0, and CC <= 15 ratchet.",
    "chg.v110Title": "KAS v1.1.0 — Hardening, Zotero 7 Bridge, 99+ Multilingual Audio, Pre-Flight & Tiered Web Research",
    "chg.v110Summary":
      "Delivers WP-1.1..WP-1.8: zero mutable sc.* globals, <= 700 LOC ceiling, Zotero 7 EAV bridge, 99+ multilingual audio & 6 genres, 8 content genres + 4 QA verifiers, Adaptive Pre-Flight + MCP Sampling/Elicitation/Progressive, 8-Layer Token Optimizer + W0/W1 tiered web research (kas_web_research, 54 MCP tools), Experience Drafts, db-snapshot/restore, >= 2,000 fuzz cases, and 10-asset deterministic packaging.",
  },
};
