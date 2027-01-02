/**
 * Karius Academic System (KAS v2.0.2) — Release Timeline & Live Newer-Release Enhancement
 */

import { registerDict, getLang } from "./i18n.js";
import { PAGE_DICT } from "../data/i18n-changelog.js";

registerDict(PAGE_DICT);

const CACHE_KEY = "kas_latest_release_v1";
const GITHUB_RELEASES_URL =
  "https://api.github.com/repos/kariusnocr/karius-academic-system/releases/latest";

const STATIC_RELEASES = [
  {
    tag: "v2.0.2",
    date: "2027-01-02",
    badge_vi: "Phát hành Hiện tại",
    badge_en: "Current Release",
    summary_vi:
      "Bản vá gia cố vòng 2 KAS v2.0.2 khắc phục 36 phát hiện kiểm toán chuyên sâu (8 CRITICAL, 14 HIGH, 10 MEDIUM, 4 LOW) trên bảo mật MCP/IPI 10 ngôn ngữ/CSP Level 3/Anti-DoS/Workflows, toàn vẹn dữ liệu SQLite/HippoRAG 2/MaxSim/Readers/OMML v2/Builders, đối xứng 100% danh mục CLI & RQI và khả năng thích ứng Website (giữ nguyên Canonical IR 2.0.0).",
    summary_en:
      "KAS v2.0.2 Round-2 deep-audit hardening patch resolves 36 findings (8 CRITICAL, 14 HIGH, 10 MEDIUM, 4 LOW) across 10-language IPI/CSP Level 3/Anti-DoS/GitHub Workflows security, SQLite/HippoRAG 2/MaxSim/Readers/OMML v2/Builders integrity, 100% CLI catalog & RQI parity, and Website resilience (keeping Canonical IR 2.0.0 unchanged).",
    bullets_vi: [
      "Bảo mật, Giao thức & Workflows (Wave 1A): quét IPI đầy đủ 8 ngôn ngữ ngoài Việt–Anh + lọc ký tự vô hình U+2060..U+2069 + tự hạ cấp HTTP bảo vệ trước tràn phiên; lọc tham số nội bộ gạch dưới, chặn private-host/ghi web_cache dưới read_only và cắt token trước khi bọc <untrusted_vault_data>; giam kas_publishers_verify & rclone URI; nâng cấp kiểm định MCP Apps lên CSP Level 3 + chặn <script /> và data: nguy hiểm; chống bom nén gzip/deflate & khung stdio âm/quá cỡ; loại bỏ nội suy ${{ }} trong run: và mở rộng cổng AST <= 600 LOC.",
      "Toàn vẹn Dữ liệu, HippoRAG 2, Readers & Builders (Wave 1B): gia cố schema_v2/_sqlite_ops/items_repo/search_repo/kg_triples_repo (snapshot/undo & dọn FTS5/vector); tinh chỉnh bộ lọc phạm vi, HippoRAG 2/MaxSim/KG và Zotero 7 EAV; lọc ký tự điều khiển XML bất hợp lệ xuyên suốt bộ đọc, OMML v2 và các trình xuất bản (DOCX/XLSX/ODT/EPUB/PPTX/PDF), đồng thời trung hòa thoát khối verbatim/lstlisting trên LaTeX.",
      "CLI Catalog, RQI, SSOT & Website (Wave 1C): tách export_website_catalog.py <= 480 LOC và khớp 100% lệnh/lệnh con/ví dụ cli-commands.json với argparse thực; sửa trần nạp lạnh & chấm điểm hiệu năng p95 trong evaluate_release.py; xác minh hợp đồng schema v1.0.0 của kas_project_bootstrap.py; bổ sung khớp tài nguyên bất biến phiên bản resolveReleaseAsset/data-asset-kind, thống nhất điều hướng 820px + .nav-backdrop và bảo toàn tiêu điểm bàn phím MCP tabs.",
      "Đồng bộ Phiên bản & Kiểm chứng (Wave 2): đồng bộ Core, 2 plugin chính thức và Digitizer SSOT v2.0.2 (Canonical IR 2.0.0 không đổi), SBOM CycloneDX 1.5, danh mục Website và GitHub Workflows đối chiếu baseline v2.0.1.",
    ],
    bullets_en: [
      "Security, Protocol & Workflows (Wave 1A): completes 8 non-EN/VI IPI languages + U+2060..U+2069 invisible-control stripping + flood-resilient HTTP read_only downgrade; strips MCP underscore internals, blocks private hosts and read_only web_cache writes, and applies token budgets before <untrusted_vault_data> fencing; jails kas_publishers_verify & rclone URIs; enforces CSP Level 3, self-closing <script />, and dangerous data: MIME blocks; caps gzip/deflate bombs & stdio framing; eliminates ${{ }} in workflow run: blocks and expands the AST <= 600 LOC gate.",
      "Data Integrity, HippoRAG 2, Readers & Builders (Wave 1B): hardens schema_v2/_sqlite_ops/items_repo/search_repo/kg_triples_repo snapshot, undo, and FTS5/vector cleanup; improves filter scope, HippoRAG 2/MaxSim/KG, and Zotero 7 EAV reliability; strips illegal XML control chars across readers, OMML v2, and DOCX/XLSX/ODT/EPUB/PPTX/PDF builders; neutralizes LaTeX verbatim/lstlisting breakouts.",
      "CLI Catalog, RQI, SSOT & Website (Wave 1C): splits export_website_catalog.py (<= 480 LOC) and aligns 100% of cli-commands.json commands, subcommands, and examples with real argparse parsers; fixes cold-import delta cap and zero-p95 scoring in evaluate_release.py; verifies kas_project_bootstrap.py v1.0.0 schemas; adds version-agnostic resolveReleaseAsset/data-asset-kind matching, unified 820px nav + .nav-backdrop, and roving-tabIndex MCP tab focus preservation.",
      "Version Parity & Verification (Wave 2): aligns Core, 2 official plugins, and Digitizer SSOT v2.0.2 (keeping Canonical IR 2.0.0 unchanged), CycloneDX 1.5 SBOM, website catalogs, and GitHub Workflows against the v2.0.1 baseline.",
    ],
    url: "https://github.com/kariusnocr/karius-academic-system/releases/tag/v2.0.2",
  },
  {
    tag: "v2.0.1",
    date: "2027-01-01",
    badge_vi: "Bản vá Gia cố",
    badge_en: "Patch Release",
    summary_vi:
      "Bản vá gia cố toàn diện KAS v2.0.1 khắc phục 47 phát hiện kiểm toán chuyên sâu (9 CRITICAL, 17 HIGH, 16 MEDIUM, 5 LOW) trên bảo mật MCP/OAuth 2.1/SSRF/Merkle/RO-Crate, toàn vẹn dữ liệu SQLite/HippoRAG 2/OMML v2/Dịch IR, CLI, đóng gói PEP 440 và đồng bộ Website/SSOT (giữ nguyên Canonical IR 2.0.0).",
    summary_en:
      "KAS v2.0.1 comprehensive hardening patch resolves 47 deep-audit findings (9 CRITICAL, 17 HIGH, 16 MEDIUM, 5 LOW) across MCP/OAuth 2.1/SSRF/Merkle/RO-Crate security, SQLite/HippoRAG 2/OMML v2/IR translation integrity, CLI, PEP 440 packaging, and website/SSOT parity (keeping Canonical IR 2.0.0 unchanged).",
    bullets_vi: [
      "Bảo mật & Giao thức (Wave 1A): siết readOnlyHint=false và chặn ghi trái phép dưới chính sách read_only trên kas_web_research/kas_vault_browse; giam đường dẫn Zotero & Experience Vault; chặn DNS-rebinding/CGNAT SSRF (ghim IP kết nối & route Playwright); chặn NUL-byte/symlink Merkle và giữ trạng thái cách ly ASI06 bền vững; chống rò rỉ dữ liệu thô trong RO-Crate; gia cố kiểm định HTML MCP Apps và OAuth 2.1/HTTP Origin.",
      "Toàn vẹn Dữ liệu, HippoRAG 2 & Khoa học (Wave 1B): sửa vòng lặp nạp lạnh ops/graph_ppr.py; kích hoạt two_tier_hipporag_ppr trên hybrid_search(multi_hop_triples=True) có lọc phạm vi; truyền đủ use_schema_v2 trong StorageDB; gia cố chống Zip-Bomb (header giả/tỷ lệ lồng nhau); chống nhiễm độc Translation Memory & CSV/XLSX formula injection; đánh số phương trình DOCX + thoát ngoặc OMML và thứ tự toán tử SI.",
      "CLI, Đóng gói & Website (Wave 1C): bổ sung đầy đủ cờ Translation Memory (--use-tm/--verify-tm/--tm-db) trên kas-studio; sửa gọi kas connect trong wheel; phơi bày xuất bản ODT trên studio.builders; sửa lệnh kas db snapshot/restore; chuẩn hóa tên wheel PEP 440 cho pre-release; xóa băm giả trên release-fallback.json và đồng bộ 100% lệnh CLI/MCP trên Website.",
      "Đồng bộ Phiên bản & Kiểm chứng (Wave 2): đồng bộ Core, 2 plugin chính thức và Digitizer SSOT v2.0.1 (Canonical IR 2.0.0 không đổi), đạt 0 lỗi ruff/mypy, 100% pytest/DocBench/Evo-Memory/SBOM và RQI 100.0/100 (Grade S) không hồi quy so với baseline v2.0.0.",
    ],
    bullets_en: [
      "Security & Protocol Hardening (Wave 1A): enforces readOnlyHint=false and read_only write blocks on kas_web_research/kas_vault_browse; jails Zotero & Experience Vault paths; pins resolved IPs and Playwright context routes against DNS-rebinding/CGNAT SSRF; blocks NUL-byte/symlink Merkle escapes and persists ASI06 quarantine; prevents plaintext experience leaks in RO-Crate; hardens MCP Apps HTML auditing and OAuth 2.1/HTTP origin checks.",
      "Data Integrity, HippoRAG 2 & Scientific Fidelity (Wave 1B): fixes ops/graph_ppr.py cold-import cycle; wires two_tier_hipporag_ppr with filter enforcement into hybrid_search(multi_hop_triples=True); forwards use_schema_v2 in StorageDB; hardens Zip-Bomb header/ratio caps; guards Translation Memory and CSV/XLSX formula injection; fixes DOCX equation bookmarks, OMML brace escaping, and SI operator precedence.",
      "CLI, Packaging & Website Parity (Wave 1C): wires --use-tm/--verify-tm/--tm-db on standalone kas-studio; fixes kas connect wheel resolution; exposes ODT in studio.builders; wires kas db snapshot/restore; normalizes PEP 440 pre-release asset names; removes synthetic hashes from release-fallback.json and syncs all website CLI/MCP catalogs.",
      "Version Parity & Verification (Wave 2): aligns Core, 2 official plugins, and Digitizer SSOT v2.0.1 (keeping Canonical IR 2.0.0 unchanged), achieving 0 ruff/mypy errors, 100% pytest/DocBench/Evo-Memory/SBOM pass, and RQI 100.0/100 (Grade S) with zero delta regressions against v2.0.0 baseline.",
    ],
    url: "https://github.com/kariusnocr/karius-academic-system/releases/tag/v2.0.1",
  },
  {
    tag: "v2.0.0",
    date: "2027-01-01",
    badge_vi: "Phát hành Lớn v2.0",
    badge_en: "v2.0 Major Release",
    summary_vi:
      "Bản phát hành lớn KAS v2.0.0 hoàn thiện WP-4.1..WP-4.4 & ADR-010: 4 giao diện MCP Apps Sidecars chỉ-đọc (ui://kas/{kg-explorer,bilingual-reviewer,formula-qa,vault-table}.html) đạt kiểm định CSP/XSS & WCAG 2.2 AA, Plugin API v2.2 (9 hooks gồm register_mcp_apps) & Danh mục Plugin Cộng đồng, Opt-In OAuth 2.1 + PKCE S256 (RFC 9728/8707) Team Gateway, lược đồ SQLite schema_v2.py tinh gọn (bỏ 9 bảng di sản trên kho mới + nâng cấp không mất dữ liệu v1.x -> v2.0), Digitizer SSOT v2.0.0 (IR 2.0.0) và khóa một chiều CI <= 600 LOC & CC <= 12.",
    summary_en:
      "KAS v2.0.0 major release delivers WP-4.1..WP-4.4 & ADR-010: 4 read-only MCP Apps sidecars (ui://kas/{kg-explorer,bilingual-reviewer,formula-qa,vault-table}.html) passing strict CSP/XSS & WCAG 2.2 AA audits, Plugin API v2.2 (9 hooks including register_mcp_apps) & Community Plugin Catalog criteria, opt-in OAuth 2.1 + PKCE S256 (RFC 9728/8707) Team Gateway, clean SQLite schema_v2.py (dropping 9 retired legacy tables on new vaults with lossless v1.x -> v2.0 auto-upgrade), Digitizer SSOT v2.0.0 (IR 2.0.0), and one-way <= 600 LOC & CC <= 12 CI ratchet.",
    bullets_vi: [
      "WP-4.1 — 4 MCP Apps Sidecars chỉ-đọc (ui://kas/*): kg-explorer.html, bilingual-reviewer.html, formula-qa.html, vault-table.html kèm sidecar_bridge.js đóng gói sẵn trong wheel, chuẩn text/html+mcp, kiểm định CSP nghiêm ngặt (default-src 'none', connect-src 'none', script-src 'self') và WCAG 2.2 AA.",
      "WP-4.2 — Plugin API v2.2 (9 Hooks) & Danh mục Plugin Cộng đồng: bổ sung hook thứ 9 register_mcp_apps() và PluginRegistry.collect_mcp_apps() cô lập lỗi, đồng bộ 2 plugin chính thức lên v2.0.0 và công bố tiêu chuẩn kiểm duyệt Plugin Cộng đồng.",
      "WP-4.3 — Opt-In OAuth 2.1 + PKCE (S256) Team Gateway: giữ mặc định 127.0.0.1 read_only; khi bật tường minh hỗ trợ Authorization Code + PKCE S256, RFC 9728 Protected Resource Metadata (/.well-known/oauth-protected-resource), RFC 8707 Resource Indicators và xác thực hằng thời gian.",
      "WP-4.4, SSOT v2.0.0 & Ratchet <= 600 LOC / CC <= 12: lược đồ SQLite schema_v2.py tinh gọn bỏ 9 bảng di sản trên kho mới, nâng cấp không mất dữ liệu từ mọi kho v1.x, Digitizer SSOT v2.0.0 (Canonical IR 2.0.0) và khóa trần CI <= 600 LOC & CC <= 12.",
    ],
    bullets_en: [
      "WP-4.1 — 4 Read-Only MCP Apps Sidecars (ui://kas/*): kg-explorer.html, bilingual-reviewer.html, formula-qa.html, vault-table.html plus sidecar_bridge.js bundled in the wheel, served as text/html+mcp with strict CSP (default-src 'none', connect-src 'none', script-src 'self') and WCAG 2.2 AA audits.",
      "WP-4.2 — Plugin API v2.2 (9 Hooks) & Community Plugin Catalog: adds 9th hook register_mcp_apps() and fault-isolated PluginRegistry.collect_mcp_apps(), syncs both official plugins to v2.0.0, and publishes verified Community Plugin Catalog criteria.",
      "WP-4.3 — Opt-In OAuth 2.1 + PKCE (S256) Team Gateway: preserves loopback 127.0.0.1 read_only by default; explicit opt-in enables Authorization Code + PKCE S256, RFC 9728 Protected Resource Metadata (/.well-known/oauth-protected-resource), RFC 8707 Resource Indicators, and constant-time validation.",
      "WP-4.4, SSOT v2.0.0 & <= 600 LOC / CC <= 12 Ratchet: clean SQLite schema_v2.py dropping 9 retired legacy tables on new vaults with lossless v1.x -> v2.0 auto-upgrade, Digitizer SSOT v2.0.0 (Canonical IR 2.0.0), and permanent <= 600 LOC & CC <= 12 CI ceilings.",
    ],
    url: "https://github.com/kariusnocr/karius-academic-system/releases/tag/v2.0.0",
  },
  {
    tag: "v1.3.0",
    date: "2027-01-01",
    badge_vi: "Phát hành Đồ thị & Merkle",
    badge_en: "Graph & Merkle Release",
    summary_vi:
      "Bản nâng cấp KAS v1.3.0 hoàn thiện WP-3.1..WP-3.5 & ADR-009: đồ thị bộ ba HippoRAG 2 đơn tệp SQLite (kg_triples, kg_entity_synonyms, Recognition Memory + 2-Tier PPR), Late-Interaction MaxSim reranker cho công thức/song ngữ, đồng bộ đa thiết bị HLC + Merkle-DAG (merkle_nodes) + cổng cách ly OWASP ASI06, tài nguyên MCP động tối ưu Prompt-Cache kas://experience/context + Evo-Memory Bench, đồng bộ 2 chiều Obsidian .base/.canvas, xuất lưu trữ FAIR RO-Crate 1.1 + manifest-sha256.txt, SSOT v1.3.0 (IR 1.2.0) và siết trần CI <= 650 LOC.",
    summary_en:
      "KAS v1.3.0 delivers WP-3.1..WP-3.5 & ADR-009: single-file SQLite HippoRAG 2 associative GraphRAG (kg_triples, kg_entity_synonyms, Recognition Memory + 2-Tier PPR), pure-Python Late-Interaction MaxSim formula/bilingual reranker, multi-device HLC + Merkle-DAG sync (merkle_nodes) with OWASP ASI06 poisoning quarantine, prompt-cache-optimized kas://experience/context + Evo-Memory Bench, bidirectional Obsidian .base/.canvas sync, FAIR Data RO-Crate 1.1 archival exit + manifest-sha256.txt, SSOT v1.3.0 (IR 1.2.0), and one-way <= 650 LOC ratchet.",
    bullets_vi: [
      "WP-3.1 & WP-3.2 — HippoRAG 2 & Late-Interaction MaxSim Reranker: bảng cộng thêm kg_triples + kg_entity_synonyms, bộ lọc Recognition Memory + 2-Tier Personalized PageRank (alpha=0.15) và MaxSim reranker bảo toàn công thức NFC/LaTeX/SI & thuật ngữ song ngữ.",
      "WP-3.3 — HLC + Merkle-DAG Sync & OWASP ASI06 Quarantine: bảng merkle_nodes đồng bộ cây Merkle < 200 ms / 10k bản ghi, sinh tệp .conflict-<host>.md không phá hủy và cách ly bản ghi nhiễm độc (is_poisoned_flag=1).",
      "WP-3.4 — Prompt-Cache Resource Template & Evo-Memory Bench: tài nguyên MCP động kas://experience/context?topic={topic}&limit={limit} thứ tự tiền tố ổn định + kiểm chuẩn Evo-Memory (Regret Reduction >= 35%, Poisoning Resilience = 100%).",
      "WP-3.5, RO-Crate 1.1, SSOT v1.3.0 & LOC <= 650: đồng bộ 2 chiều Obsidian .base/.canvas (`kas brain sync-obsidian`), xuất lưu trữ FAIR RO-Crate 1.1 (`kas vault export-archive --format ro-crate`), Digitizer SSOT v1.3.0 (Canonical IR 1.2.0) và khóa trần <= 650 LOC.",
    ],
    bullets_en: [
      "WP-3.1 & WP-3.2 — HippoRAG 2 & Late-Interaction MaxSim Reranker: additive kg_triples + kg_entity_synonyms tables, Recognition Memory seed filter + 2-Tier Personalized PageRank (alpha=0.15), and pure-Python MaxSim reranker preserving NFC/LaTeX/SI tokens and bilingual terms.",
      "WP-3.3 — HLC + Merkle-DAG Sync & OWASP ASI06 Quarantine: merkle_nodes table with < 200 ms / 10k diffing, non-destructive .conflict-<host>.md conflict files, and OWASP ASI06 memory poisoning quarantine (is_poisoned_flag=1).",
      "WP-3.4 — Prompt-Cache Resource Template & Evo-Memory Bench: dynamic kas://experience/context?topic={topic}&limit={limit} template with stable prefix ordering and Evo-Memory Bench (Regret Reduction >= 35%, Poisoning Resilience = 100%).",
      "WP-3.5, RO-Crate 1.1, SSOT v1.3.0 & LOC <= 650: bidirectional Obsidian .base/.canvas sync (`kas brain sync-obsidian`), FAIR RO-Crate 1.1 archival exit (`kas vault export-archive --format ro-crate`), Digitizer SSOT v1.3.0 (Canonical IR 1.2.0), and one-way <= 650 LOC ceiling.",
    ],
    url: "https://github.com/kariusnocr/karius-academic-system/releases/tag/v1.3.0",
  },
  {
    tag: "v1.2.0",
    date: "2027-01-01",
    badge_vi: "Phát hành Xuất bản",
    badge_en: "Publication Release",
    summary_vi:
      "Bản nâng cấp KAS v1.2.0 hoàn thiện WP-2.1..WP-2.8 & ADR-008: OMML v2 (<m:eqArr>, bảng đánh số 1x3, kiểm định SI), Granite-Docling-258M/UniMERNet nạp lười + bộ định tuyến PDF cấp trang, SQLite translation_memory, khớp Slide-Transcript + phụ đề kép .srt/.vtt + SenseVoice, đồ thị OpenAlex 50-DOI (citation_edges) + Literature Matrix + 7 sơ đồ/10 biểu đồ Okabe-Ito, 16+ định dạng xuất bản + ODT + JATS/TEI + ZIP chống Zip-Bomb + 16/16 QA, Tier W2 Playwright JS + snapshot MHTML/HTML, KAS-VN-DocBench Real + 100k int8 RAG, SSOT v1.2.0/IR 1.1.0 và siết CC <= 15.",
    summary_en:
      "KAS v1.2.0 delivers WP-2.1..WP-2.8 & ADR-008: OMML v2 (<m:eqArr>, 1x3 equation numbering, SI checks), lazy MIT/Apache Granite-Docling-258M/UniMERNet + page-level PDF hybrid router, SQLite translation_memory, slide-to-transcript alignment + dual .srt/.vtt + optional SenseVoice, OpenAlex 50-DOI citation_edges + Literature Matrix + 7 diagrams/10 Okabe-Ito charts, 16+ canonical outputs + ODT publisher + JATS/TEI + anti-zip-bomb ZIP + 16/16 QA verifiers, Tier W2 Playwright JS + MHTML/HTML snapshots, KAS-VN-DocBench Real + 100k int8 RAG, SSOT v1.2.0/IR 1.1.0, and one-way CC <= 15 ratchet.",
    bullets_vi: [
      "WP-2.1 & WP-2.2 — OMML v2 & OCR/VLM MIT/Apache: hỗ trợ <m:eqArr>, đánh số phương trình bảng 1x3 kèm <w:bookmarkStart>, Dirac/tensor, kiểm định thứ nguyên SI, adapter nạp lười Granite-Docling-258M/UniMERNet và định tuyến PDF cấp trang.",
      "WP-2.3 & WP-2.4 — Bộ nhớ Dịch thuật & Âm thanh Khớp Slide: bảng SQLite translation_memory tra cứu O(1) kèm cửa sổ ngữ cảnh liên đoạn, khớp Slide PDF/PPTX vào mốc [HH:MM:SS], phụ đề song ngữ .srt/.vtt và tùy chọn SenseVoice/FunASR.",
      "WP-2.5 & WP-2.7 — Đồ thị Trích dẫn OpenAlex, Trực quan+ & 16 Định dạng Xuất bản: truy vấn lô 50 DOI OpenAlex vào citation_edges, Literature Matrix, 7 sơ đồ + 10 biểu đồ bảng màu Okabe-Ito (WCAG 2.2 AA), đủ 16+ định dạng (+ODT, JATS/TEI XML, ZIP chống Zip-Bomb, 16/16 bộ verify_*).",
      "WP-2.6 & WP-2.8 — Duyệt Web W2 Playwright, DocBench Real, 100k int8 RAG & CC <= 15: tầng W2 Playwright JS (tự phát hiện SPA, snapshot MHTML/HTML + SHA-256), KAS-VN-DocBench Real, benchmark 100k int8 RAG, Digitizer SSOT v1.2.0 (IR 1.1.0) và khóa trần CC <= 15.",
    ],
    bullets_en: [
      "WP-2.1 & WP-2.2 — OMML v2 & Lazy MIT/Apache OCR/VLM: <m:eqArr> multi-line equations, 1x3 equation numbering tables with <w:bookmarkStart>, Dirac/tensor notation, SI dimensional checks, lazy Granite-Docling-258M/UniMERNet adapters, and page-level PDF hybrid routing.",
      "WP-2.3 & WP-2.4 — Translation Memory & Slide-Aligned Audio: SQLite translation_memory with O(1) lookup and cross-paragraph context window, PDF/PPTX slide-to-transcript alignment, dual .srt/.vtt subtitles, and optional SenseVoice/FunASR.",
      "WP-2.5 & WP-2.7 — OpenAlex Citation Graph, Visuals+ & 16 Output Formats: 50-DOI OpenAlex batching into citation_edges, Literature Review Matrix, 7 diagrams + 10 Okabe-Ito charts (WCAG 2.2 AA), 16+ canonical outputs (+ODT publisher, JATS/TEI XML, sandboxed anti-zip-bomb ZIP, 16/16 QA verifiers).",
      "WP-2.6 & WP-2.8 — Tier W2 Playwright Browser, DocBench Real, 100k int8 RAG & CC <= 15: optional Playwright JS tier (SPA detection, MHTML/HTML archival snapshots + SHA-256), KAS-VN-DocBench Real, 100k int8 RAG benchmark, Digitizer SSOT v1.2.0 (IR 1.1.0), and one-way CC <= 15 ratchet.",
    ],
    url: "https://github.com/kariusnocr/karius-academic-system/releases/tag/v1.2.0",
  },
  {
    tag: "v1.1.0",
    date: "2026-12-31",
    badge_vi: "Phát hành Gia cố",
    badge_en: "Hardening Release",
    summary_vi:
      "Bản nâng cấp KAS v1.1.0 hoàn thiện WP-1.1..WP-1.8: 0 biến toàn cục sc.* khả biến, trần <= 700 LOC, cầu nối Zotero 7 EAV, âm thanh 99+ ngôn ngữ & 6 thể loại, 8 thể loại nội dung + 4 QA verifiers, Adaptive Pre-Flight + MCP Sampling/Elicitation/Progressive, bộ tối ưu Token 8 tầng + nghiên cứu Web W0/W1 (kas_web_research, 54 công cụ MCP), Experience Drafts, db-snapshot/restore, >= 2.000 fuzz cases và đóng gói xác định 10 tài nguyên.",
    summary_en:
      "KAS v1.1.0 delivers WP-1.1..WP-1.8: zero mutable sc.* globals, <= 700 LOC file ceiling, Zotero 7 EAV bridge, 99+ multilingual audio & 6 genre profiles, 8 content genres + 4 QA verifiers, Adaptive Pre-Flight + MCP Sampling/Elicitation/Progressive, 8-Layer Token Optimizer + W0/W1 tiered web research (kas_web_research, 54 MCP tools), Experience Drafts, db-snapshot/restore, >= 2,000 fuzz cases, and 10-asset deterministic release packaging.",
    bullets_vi: [
      "WP-1.1 & WP-1.2 — Thuần khiết Kiến trúc & Zotero 7 EAV: 0 biến sc.* khả biến, trần CI <= 700 LOC, cùng cầu nối Zotero 7 SQLite read-only (`kas vault import-zotero` và `kas_vault_browse` dry_run=True mặc định).",
      "WP-1.3 & WP-1.4 — Âm thanh 99+ ngôn ngữ & Bộ đọc Đa thể loại: 6 hồ sơ thể loại âm thanh + cột cộng thêm `media_segments`, 8 thể loại nội dung (Video/ODT/ODS/ODP/IPYNB/TeX/Bib/Ebook/TIFF) và 4 trình kiểm định QA.",
      "WP-1.5 & WP-1.6 — Pre-Flight Thích ứng, Token 8 tầng & Nghiên cứu Web W0/W1: MCP Sampling/Elicitation/Progressive, 8-Layer Token Optimizer, nghiên cứu Web phân tầng (W0 stdlib / W1 Playwright opt-in), chặn Redirect-SSRF & Hidden-DOM IPI, `web_cache` SQLite và công cụ MCP thứ 54 `kas_web_research`.",
      "WP-1.7 & WP-1.8 — Tin cậy Kho & Đóng gói 10 Tài nguyên: Experience Drafts, `kas db snapshot`/`restore`, >= 2.000 Hypothesis fuzz cases, RQI Evaluator, đóng gói xác định 10 tài nguyên kèm `SHA256SUMS-v1.1.0.txt` và PyPI OIDC Trusted Publishing.",
    ],
    bullets_en: [
      "WP-1.1 & WP-1.2 — Architectural Purity & Zotero 7 EAV Bridge: zero mutable sc.* globals, <= 700 LOC CI ceiling, and read-only Zotero 7 SQLite bridge (`kas vault import-zotero` and `kas_vault_browse` with dry_run=True default).",
      "WP-1.3 & WP-1.4 — 99+ Multilingual Audio & Multimodal Readers: 6 audio genre profiles with additive `media_segments` columns, 8 content genres (Video/ODT/ODS/ODP/IPYNB/TeX/Bib/Ebook/TIFF), and 4 QA verifiers.",
      "WP-1.5 & WP-1.6 — Adaptive Pre-Flight, 8-Layer Token Optimizer & Tiered Web Research: MCP Sampling/Elicitation/Progressive, 8-Layer Token Optimizer, W0/W1 tiered web research (optional `[web-js]` Playwright), Redirect-SSRF & Hidden-DOM IPI defenses, SQLite `web_cache`, and the 54th core MCP tool `kas_web_research`.",
      "WP-1.7 & WP-1.8 — Vault Reliability & 10-Asset Deterministic Packaging: Experience Drafts, atomic `kas db snapshot`/`restore`, >= 2,000 Hypothesis fuzz cases, RQI Evaluator, 10 standardized release assets with `SHA256SUMS-v1.1.0.txt`, and PyPI OIDC Trusted Publishing.",
    ],
    url: "https://github.com/kariusnocr/karius-academic-system/releases/tag/v1.1.0",
  },
  {
    tag: "v1.0.0",
    date: "2026-12-29",
    badge_vi: "Phát hành Genesis",
    badge_en: "Genesis Release",
    summary_vi:
      "Phiên bản Genesis 100% Pure-Python AI-Platform-First (ADR-001..ADR-006) trên kiến trúc 7-Layer DAG một chiều, 3 Trụ cột cốt lõi, Kho Kinh nghiệm Tích lũy (Zero-Leak), MCP 2026-07-28, Digitizer SSOT v1.0.0 (IR 1.0.0, Apache-2.0) và 2 Plugin chính thức.",
    summary_en:
      "Clean-slate 100% Pure-Python AI-Platform-First Genesis release (ADR-001..ADR-006) built on a strict 7-Layer acyclic DAG, 3 Core Pillars, Accumulated Experience Vault (Zero-Leak), MCP 2026-07-28, Digitizer SSOT v1.0.0 (IR 1.0.0, Apache-2.0), and 2 Official Plugins.",
    bullets_vi: [
      "Trụ cột 1 — Thiết lập Kho & SQLite Explorer v2: khởi tạo kho chuẩn hóa (kas vault init), SQLite WAL hợp nhất (schema_v1.py + auto_upgrade_legacy_db), cập nhật gia tăng O(1), tìm kiếm phân diện thuần SQL, Đa kho (Local FS + Google Drive API v3) và File Studio chống ghi đè SHA-256.",
      "Trụ cột 2 — Số hóa, Âm thanh bài giảng, Công thức OMML, Dịch IR & Trực quan học thuật: đọc đa định dạng, Faster-Whisper Silero VAD, bảo toàn hai chiều OMML/MathML/LaTeX/mhchem/SI chuẩn NFC-Safe + FormulaQA + FTS5 kép, dịch IR 16 hệ chữ (AcademicGlossary, 3 chế độ song ngữ) và trực quan học thuật (bảng APA 7th, sơ đồ SVG/Mermaid, 5 biểu đồ Unicode).",
      "Trụ cột 3 — Mạng Tri thức & Hệ thống hóa 2 tầng: tự động liên kết tài liệu, chú thích, trích dẫn và bộ sưu tập; Unified GraphRAG v2 (BM25 + chunk_vectors_v2 + SQLite PPR); kiểm toán hệ thống hóa 2 tầng và xuất đồ thị tri thức SVG/Mermaid.",
      "Kho Kinh nghiệm Tích lũy (Local / Cloud, Zero-Leak): 5 nhóm bài học Markdown+YAML, bộ đệm FTS cục bộ tách khỏi đám mây, đồng bộ an toàn (.conflict-<host>.md), cổng lọc ExperienceSanitizer Zero-Leak và tài nguyên MCP kas://experience/lessons.",
      "MCP 2026-07-28 & Hệ sinh thái mở rộng: phòng thủ 3 lớp không đường tắt (read_only mặc định, VaultRootJail, chống IPI 10 ngôn ngữ + BiDi Trojan), kết nối 1 lệnh cho 7 nền tảng AI, Plugin API v2.1 (8 hooks) với đúng 2 plugin chính thức (kas-plugin-cloud-backends, kas-plugin-publishers), Digitizer SSOT v1.0.0 (Apache-2.0) và SBOM CycloneDX 1.5 (0 AGPL/GPL).",
    ],
    bullets_en: [
      "Pillar 1 — Vault Setup & SQLite Explorer v2: standardized bootstrap (kas vault init), unified SQLite WAL (schema_v1.py + non-destructive auto_upgrade_legacy_db), O(1) incremental deltas, pure-SQL faceted search, Multi-Vault (Local FS + Google Drive API v3), and SHA-256 guarded File Studio.",
      "Pillar 2 — Digitization, Lecture Audio, OMML Formulas, Multilingual IR Translation & Academic Visuals: unified readers, Faster-Whisper Silero VAD, NFC-safe bidirectional OMML/MathML/LaTeX/mhchem/SI fidelity with FormulaQA and dual FTS5, 16-script IR translation (AcademicGlossary, 3 bilingual modes), and APA 7th tables, SVG/Mermaid diagrams, and 5 Unicode charts.",
      "Pillar 3 — Knowledge Network & 2-Tier Systematization: 5-gap auto-linking across documents, annotations, citations, and collections; Unified GraphRAG v2 (BM25 + chunk_vectors_v2 + SQLite PPR); 2-tier taxonomy and semantic MOC audit with KG SVG/Mermaid export.",
      "Accumulated Experience Vault (Local / Cloud, Zero-Leak): 5 Markdown+YAML categories, device-local SQLite FTS cache outside cloud sync folders, safe conflict handling (.conflict-<host>.md), ExperienceSanitizer Zero-Leak redaction gate, and MCP resource kas://experience/lessons.",
      "MCP 2026-07-28 & Ecosystem: zero-bypass 3-layer defense (read_only default, VaultRootJail, 10-language + BiDi IPI auto-downgrade), 1-command onboarding for 7 AI platforms, Plugin API v2.1 (8 hooks) with 2 official plugins (kas-plugin-cloud-backends, kas-plugin-publishers), Apache-2.0 Digitizer SSOT v1.0.0, and CycloneDX 1.5 SBOM (zero AGPL/GPL).",
    ],
    url: "https://github.com/kariusnocr/karius-academic-system/releases/tag/v1.0.0",
  },
];

let liveRelease = null;

function renderTimeline() {
  const container = document.getElementById("releaseTimeline");
  if (!container) return;

  const lang = getLang();
  const items = [...STATIC_RELEASES];

  if (
    liveRelease?.tag_name &&
    !items.some((r) => r.tag === liveRelease.tag_name)
  ) {
    items.unshift({
      tag: liveRelease.tag_name,
      date: (liveRelease.published_at || "").slice(0, 10) || "2026",
      badge_vi: "Phát hành mới trên GitHub",
      badge_en: "New GitHub Release",
      summary_vi: liveRelease.name || liveRelease.tag_name,
      summary_en: liveRelease.name || liveRelease.tag_name,
      bullets_vi: [
        "Bản phát hành mới hơn đã có trên GitHub Releases kèm tệp kiểm chứng SHA256SUMS.",
      ],
      bullets_en: [
        "A newer release is available on GitHub Releases with verified SHA256SUMS checksums.",
      ],
      url: liveRelease.html_url || "https://github.com/kariusnocr/karius-academic-system/releases",
    });
  }

  container.replaceChildren();
  for (const rel of items) {
    const article = document.createElement("article");
    article.className = "timeline-item";

    const head = document.createElement("div");
    head.className = "timeline-head";
    const tag = document.createElement("a");
    tag.className = "timeline-tag";
    tag.href = rel.url;
    tag.target = "_blank";
    tag.rel = "noopener noreferrer";
    tag.textContent = rel.tag;

    const badge = document.createElement("span");
    badge.className = "badge badge-accent";
    badge.textContent = lang === "en" ? rel.badge_en : rel.badge_vi;

    const date = document.createElement("span");
    date.className = "timeline-date";
    date.textContent = rel.date;

    head.append(tag, badge, date);

    const summary = document.createElement("p");
    summary.className = "timeline-summary";
    summary.textContent = lang === "en" ? rel.summary_en : rel.summary_vi;

    const ul = document.createElement("ul");
    ul.className = "timeline-bullets";
    for (const b of lang === "en" ? rel.bullets_en : rel.bullets_vi) {
      const li = document.createElement("li");
      li.textContent = b;
      ul.appendChild(li);
    }

    article.append(head, summary, ul);
    container.appendChild(article);
  }
}

async function fetchLatestRelease() {
  try {
    const cached = window.sessionStorage.getItem(CACHE_KEY);
    if (cached) {
      const parsed = JSON.parse(cached);
      if (parsed?.data && Date.now() - Number(parsed.cachedAt) < 15 * 60 * 1000) {
        liveRelease = parsed.data;
        renderTimeline();
        return;
      }
    }
  } catch {
    // Ignore sessionStorage errors.
  }

  try {
    const resp = await fetch(GITHUB_RELEASES_URL, {
      headers: { Accept: "application/vnd.github+json" },
    });
    if (resp.ok) {
      liveRelease = await resp.json();
      try {
        window.sessionStorage.setItem(
          CACHE_KEY,
          JSON.stringify({ cachedAt: Date.now(), data: liveRelease })
        );
      } catch {
        // Ignore storage errors.
      }
      renderTimeline();
    }
  } catch {
    // Offline or rate-limited; static timeline already rendered.
  }
}

function boot() {
  renderTimeline();
  void fetchLatestRelease();
  document.addEventListener("kas:langchange", renderTimeline);
  document.addEventListener("kas:i18nready", renderTimeline);
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", boot, { once: true });
} else {
  boot();
}
