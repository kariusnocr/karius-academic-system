/**
 * Karius Academic System (KAS v2.0.0) — Architecture & Changelog Bilingual Dictionary (VI / EN)
 */

export const PAGE_DICT = {
  vi: {
    "meta.changelog.title": "Kiến trúc 7-Layer DAG & 3 Trụ cột — KAS v2.0.0",
    "meta.changelog.description":
      "Sơ đồ kiến trúc 7-Layer DAG (<= 600 LOC, CC <= 12), 4 MCP Apps Sidecars chỉ-đọc, Plugin API v2.2, Opt-In OAuth 2.1 + PKCE Team Gateway, SQLite schema_v2 tinh gọn, SSOT v2.0.0 (IR 2.0.0) và lịch sử phát hành KAS v2.0.0.",

    "chg.kicker": "KIẾN TRÚC & LỊCH SỬ PHÁT HÀNH",
    "chg.h1": "Kiến trúc KAS v2.0.0 & Lịch sử Phát hành",
    "chg.lead":
      "Tổng quan kiến trúc 100% Python trên 7-Layer DAG một chiều (<= 600 LOC, CC <= 12, 0 biến toàn cục sc.*) nối 7 nền tảng AI qua MCP 2026-07-28 (54 công cụ + 4 MCP Apps Sidecars ui://kas/* + Opt-In OAuth 2.1 + PKCE), SQLite schema_v2, Plugin API v2.2 (9 hooks), 2 Plugin chính thức và Digitizer SSOT v2.0.0 (IR 2.0.0, Apache-2.0).",

    "chg.archTitle": "Sơ đồ Kiến trúc 7-Layer DAG & 3 Trụ cột (KAS v2.0.0)",
    "chg.archDesc":
      "Phụ thuộc một chiều nghiêm ngặt L0 -> L6 (0 vòng lặp, <= 600 LOC, CC <= 12), VaultContext bất biến, SQLite WAL schema_v2 tinh gọn và phòng thủ MCP 3 lớp + OAuth 2.1 + ASI06 không đường tắt.",

    "chg.timelineKicker": "LỊCH SỬ PHÁT HÀNH",
    "chg.timelineTitle": "Lịch sử phiên bản — KAS v2.0.0, v1.3.0, v1.2.0, v1.1.0 & v1.0.0",
    "chg.timelineLead":
      "Mỗi bản phát hành được kiểm chứng đầy đủ trên Linux và Windows CI với RQI Evaluator, 10 tài nguyên chuẩn hóa, CycloneDX 1.5 SBOM (kas-sbom-v2.0.0.cdx.json) và SHA256SUMS-v2.0.0.txt.",
    "chg.v200Title": "KAS v2.0.0 — 4 MCP Apps Sidecars, Plugin API v2.2, Opt-In OAuth 2.1 + PKCE, SQLite schema_v2, SSOT v2.0.0 & LOC <= 600 / CC <= 12",
    "chg.v200Summary":
      "Hoàn thiện WP-4.1..WP-4.4 & ADR-010: 4 giao diện MCP Apps Sidecars chỉ-đọc (ui://kas/{kg-explorer,bilingual-reviewer,formula-qa,vault-table}.html) đạt CSP/XSS & WCAG 2.2 AA, Plugin API v2.2 (9 hooks với register_mcp_apps) & Danh mục Plugin Cộng đồng, Opt-In OAuth 2.1 + PKCE S256 (RFC 9728/8707) Team Gateway, lược đồ SQLite schema_v2.py tinh gọn (bỏ 9 bảng di sản trên kho mới + nâng cấp không mất dữ liệu v1.x -> v2.0), Digitizer SSOT v2.0.0 (IR 2.0.0) và siết trần CI <= 600 LOC & CC <= 12.",
    "chg.v130Title": "KAS v1.3.0 — HippoRAG 2, Late-Interaction Reranker, HLC + Merkle-DAG & ASI06, Evo-Memory, Obsidian Bases/Canvas, RO-Crate 1.1 & LOC <= 650",
    "chg.v130Summary":
      "Hoàn thiện WP-3.1..WP-3.5 & ADR-009: đồ thị bộ ba HippoRAG 2 đơn tệp SQLite (kg_triples, kg_entity_synonyms, Recognition Memory + 2-Tier PPR), bộ tái xếp hạng Late-Interaction MaxSim cho công thức/song ngữ, đồng bộ đa thiết bị HLC + Merkle-DAG (merkle_nodes) với cổng cách ly nhiễm độc OWASP ASI06, tài nguyên MCP động tối ưu Prompt-Cache kas://experience/context + Evo-Memory Bench, đồng bộ 2 chiều Obsidian .base/.canvas, xuất gói lưu trữ FAIR RO-Crate 1.1 + manifest-sha256.txt, Digitizer SSOT v1.3.0 (IR 1.2.0) và khóa trần kích thước tệp CI <= 650 LOC.",
    "chg.v120Title": "KAS v1.2.0 — OMML v2, 16 Định dạng Xuất bản, Bộ nhớ Dịch thuật, Khớp Slide, Đồ thị OpenAlex & Duyệt Web W2",
    "chg.v120Summary":
      "Hoàn thiện WP-2.1..WP-2.8 & ADR-008: OMML v2 (<m:eqArr>, bảng đánh số 1x3, kiểm định SI), Granite-Docling-258M/UniMERNet nạp lười + bộ định tuyến PDF cấp trang, SQLite translation_memory, khớp Slide-Transcript + phụ đề kép .srt/.vtt + SenseVoice, đồ thị OpenAlex 50-DOI (citation_edges) + Literature Matrix + 7 sơ đồ/10 biểu đồ Okabe-Ito, 16+ định dạng xuất bản + ODT + JATS/TEI + ZIP chống Zip-Bomb + 16/16 QA, Tier W2 Playwright JS + snapshot MHTML/HTML, KAS-VN-DocBench Real + 100k int8 RAG, SSOT v1.2.0/IR 1.1.0 và siết CC <= 15.",
    "chg.v110Title": "KAS v1.1.0 — Gia cố kiến trúc, Zotero 7, Âm thanh 99+ ngôn ngữ, Pre-Flight & Nghiên cứu Web phân tầng",
    "chg.v110Summary":
      "Hoàn thiện WP-1.1..WP-1.8: 0 biến sc.* khả biến, trần <= 700 LOC, cầu nối Zotero 7 EAV, âm thanh 99+ ngôn ngữ/6 thể loại, 8 thể loại nội dung + 4 QA, Adaptive Pre-Flight + MCP Sampling/Elicitation/Progressive, bộ tối ưu Token 8 tầng + nghiên cứu Web W0/W1 (kas_web_research, 54 công cụ MCP), Experience Drafts, db-snapshot/restore, >= 2.000 fuzz cases và đóng gói xác định 10 tài nguyên.",
  },

  en: {
    "meta.changelog.title": "7-Layer DAG & 3 Core Pillars Architecture — KAS v2.0.0",
    "meta.changelog.description":
      "7-Layer DAG pure-Python architecture (<= 600 LOC, CC <= 12), 4 Read-Only MCP Apps Sidecars, Plugin API v2.2, Opt-In OAuth 2.1 + PKCE Team Gateway, clean SQLite schema_v2, SSOT v2.0.0 (IR 2.0.0), and KAS v2.0.0 release notes.",

    "chg.kicker": "ARCHITECTURE & RELEASE HISTORY",
    "chg.h1": "KAS v2.0.0 Architecture & Release History",
    "chg.lead":
      "How the 100% pure-Python 7-Layer DAG (<= 600 LOC, CC <= 12, 0 mutable sc.* globals) connects 7 AI platforms over MCP 2026-07-28 (54 tools + 4 read-only MCP Apps sidecars ui://kas/* + opt-in OAuth 2.1 + PKCE), clean SQLite schema_v2, Plugin API v2.2 (9 hooks), 2 Official Plugins, and Apache-2.0 Digitizer SSOT v2.0.0 (IR 2.0.0).",

    "chg.archTitle": "7-Layer DAG & 3 Core Pillars Architecture (KAS v2.0.0)",
    "chg.archDesc":
      "Strict acyclic L0 -> L6 layering (zero import cycles, <= 600 LOC, CC <= 12), immutable VaultContext DI, clean SQLite WAL schema_v2, and zero-bypass 3-layer MCP + OAuth 2.1 + ASI06 defense.",

    "chg.timelineKicker": "RELEASE HISTORY",
    "chg.timelineTitle": "Release History — KAS v2.0.0, v1.3.0, v1.2.0, v1.1.0 & v1.0.0",
    "chg.timelineLead":
      "Verified on Linux and Windows CI with the RQI Evaluator, 10 deterministic assets, CycloneDX 1.5 SBOM (kas-sbom-v2.0.0.cdx.json), and SHA256SUMS-v2.0.0.txt checksums.",
    "chg.v200Title": "KAS v2.0.0 — 4 MCP Apps Sidecars, Plugin API v2.2, Opt-In OAuth 2.1 + PKCE, SQLite schema_v2, SSOT v2.0.0 & LOC <= 600 / CC <= 12",
    "chg.v200Summary":
      "Delivers WP-4.1..WP-4.4 & ADR-010: 4 read-only MCP Apps sidecars (ui://kas/{kg-explorer,bilingual-reviewer,formula-qa,vault-table}.html) audited for strict CSP/XSS & WCAG 2.2 AA, Plugin API v2.2 (9 hooks with register_mcp_apps) & Community Plugin Catalog criteria, opt-in OAuth 2.1 + PKCE S256 (RFC 9728/8707) Team Gateway, clean SQLite schema_v2.py (dropping 9 retired legacy tables on new vaults with lossless v1.x -> v2.0 auto-upgrade), Digitizer SSOT v2.0.0 (IR 2.0.0), and one-way <= 600 LOC & CC <= 12 CI ratchet.",
    "chg.v130Title": "KAS v1.3.0 — HippoRAG 2, Late-Interaction Reranker, HLC + Merkle-DAG & ASI06, Evo-Memory, Obsidian Bases/Canvas, RO-Crate 1.1 & LOC <= 650",
    "chg.v130Summary":
      "Delivers WP-3.1..WP-3.5 & ADR-009: single-file SQLite HippoRAG 2 associative GraphRAG (kg_triples, kg_entity_synonyms, Recognition Memory + 2-Tier PPR), pure-Python Late-Interaction MaxSim formula/bilingual reranker, multi-device HLC + Merkle-DAG sync (merkle_nodes) with OWASP ASI06 poisoning quarantine, prompt-cache-optimized MCP resource template kas://experience/context + Evo-Memory Bench, bidirectional Obsidian .base/.canvas sync, FAIR Data RO-Crate 1.1 archival exit + manifest-sha256.txt, Digitizer SSOT v1.3.0 (IR 1.2.0), and one-way <= 650 LOC ceiling.",
    "chg.v120Title": "KAS v1.2.0 — OMML v2, 16 Output Formats, Translation Memory, Slide-Align, OpenAlex Graph & Tier W2 Web",
    "chg.v120Summary":
      "Delivers WP-2.1..WP-2.8 & ADR-008: OMML v2 (<m:eqArr>, 1x3 equation numbering, SI checks), lazy MIT/Apache Granite-Docling-258M/UniMERNet + page-level PDF router, SQLite translation_memory, slide-to-transcript alignment + dual .srt/.vtt + SenseVoice, OpenAlex 50-DOI citation_edges + Literature Matrix + 7 diagrams/10 Okabe-Ito charts, 16+ canonical outputs + ODT publisher + JATS/TEI + anti-zip-bomb ZIP + 16/16 QA verifiers, Tier W2 Playwright JS + MHTML/HTML snapshots, KAS-VN-DocBench Real + 100k int8 RAG, SSOT v1.2.0/IR 1.1.0, and CC <= 15 ratchet.",
    "chg.v110Title": "KAS v1.1.0 — Hardening, Zotero 7 Bridge, 99+ Multilingual Audio, Pre-Flight & Tiered Web Research",
    "chg.v110Summary":
      "Delivers WP-1.1..WP-1.8: zero mutable sc.* globals, <= 700 LOC ceiling, Zotero 7 EAV bridge, 99+ multilingual audio & 6 genres, 8 content genres + 4 QA verifiers, Adaptive Pre-Flight + MCP Sampling/Elicitation/Progressive, 8-Layer Token Optimizer + W0/W1 tiered web research (kas_web_research, 54 MCP tools), Experience Drafts, db-snapshot/restore, >= 2,000 fuzz cases, and 10-asset deterministic packaging.",
  },
};
