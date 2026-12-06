/**
 * Karius Academic System (KAS v3.0.0) — Release Timeline & Live Newer-Release Enhancement
 */

import { registerDict, getLang } from "./i18n.js";
import { PAGE_DICT } from "../data/i18n-changelog.js";

registerDict(PAGE_DICT);

const CACHE_KEY = "kas_latest_release_v1";
const GITHUB_RELEASES_URL =
  "https://api.github.com/repos/kariusnocr/karius-academic-system/releases/latest";

const STATIC_RELEASES = [
  {
    tag: "v3.0.0",
    date: "2026-12-06",
    badge_vi: "Kiến trúc Lõi v3 · Mới nhất",
    badge_en: "Core Architecture v3 · Latest",
    summary_vi:
      "KAS v3.0.0 — Chuẩn hóa kiến trúc lõi (100% mypy trên 149 module, 261 tuyến HTTP FastAPI ↔ stdlib-http, Studio IR v2), SQLite WAL Schema v9 với HLC/CRDT Oplog, Truy hồi NFC tiếng Việt + Edge-Typed PPR, Phòng thủ 3 lớp MCP (ADR-02), Free Claude Code (FCC) và tích hợp 1 chạm Antigravity MCP 2026-07-28.",
    summary_en:
      "KAS v3.0.0 — Architectural hardening (100% mypy across all 149 source modules, 261-route FastAPI ↔ stdlib-http parity, Studio IR v2 consolidation), SQLite WAL Schema v9 with HLC/CRDT Oplog, Vietnamese NFC RAG + Edge-Typed PPR, 3-Layer MCP Defense Gateway (ADR-02), Free Claude Code (FCC), and 1-click Antigravity MCP 2026-07-28 integration.",
    bullets_vi: [
      "Chuẩn hóa kiến trúc & 261/261 tuyến HTTP Parity: tách web/app.py thành auth_middleware, static_assets, routes_v1_compat & v1_handlers_{ops,admin}; quy tụ digitizer/ & media/ về Studio IR v2; đạt 100% mypy src (149/149 tệp, 0 bỏ qua) và mở rộng SSOT sync_version.py cho website/ & docs/.",
      "SQLite WAL Schema v9, HLC/CRDT & Truy hồi Tiếng Việt: vá lỗi nhập vòng tròn store↔core & đồng bộ không mất dữ liệu (annotations + 16 cột notes), thêm sync_oplog/entity_tombstones (HLC + CRDT hội tụ), chuẩn hóa thanh điệu NFC cho FTS5 BM25 + Lightweight Vector Scan và đồ thị Edge-Typed PPR.",
      "Bảo mật 3 lớp MCP (ADR-02), FCC & Antigravity 1 chạm: áp dụng mặc định read_only, Progressive Tool Discovery (-91,4% token), cô lập nội dung chống IPI + nhật ký bất biến mcp_audit_log; tích hợp Free Claude Code (fcc-agy) và kết nối tự động 1 lệnh kas mcp install/status/doctor/uninstall vào Antigravity/Cursor/Claude.",
    ],
    bullets_en: [
      "Architectural hardening & 261/261 HTTP Parity: modularized web/app.py into auth_middleware, static_assets, routes_v1_compat & v1_handlers_{ops,admin}; consolidated digitizer/ & media/ onto Studio IR v2; achieved 100% mypy src coverage (149/149 modules, 0 ignored) and extended SSOT sync_version.py to website/ & docs/.",
      "SQLite WAL Schema v9, HLC/CRDT & Vietnamese NFC Retrieval: fixed circular store↔core imports & lossless sync roundtrips (annotations + 16-col notes), added sync_oplog/entity_tombstones (convergent HLC/CRDT), Vietnamese NFC diacritic-preserving FTS5 + Lightweight Vector Scan, and Edge-Typed PPR graph retrieval.",
      "3-Layer MCP Defense (ADR-02), FCC & 1-Click Antigravity MCP: default read_only capability policy, Progressive Tool Discovery (-91.4% token overhead), IPI fencing + immutable mcp_audit_log; native Free Claude Code (fcc-agy) proxy integration and 1-click kas mcp install/status/doctor/uninstall for Antigravity, Cursor & Claude.",
    ],
    url: "https://github.com/kariusnocr/karius-academic-system/releases/tag/v3.0.0",
  },
  {
    tag: "v2.9.0",
    date: "2026-12-03",
    badge_vi: "Digitizer Studio Complete",
    badge_en: "Digitizer Studio Complete",
    summary_vi:
      "KAS Digitizer Studio Complete — Tích hợp Workbench UI 4 khung trực tiếp vào kho lõi KAS: Vision/Audio Core v2 (Auto-Deskew, tách hình/bảng/công thức, Hybrid VLM, HTR Review + Personal Lexicon, VAD Audio Chunking), Batch/Rolling Book Checkpoint, EPUB 3.3, LaTeX tiếng Việt & Second Brain Exporter.",
    summary_en:
      "KAS Digitizer Studio Complete — 4-pane Workbench UI built directly into core KAS: Vision/Audio Core v2 (Auto-Deskew, figure/table/equation extraction, Hybrid VLM, HTR Review + Personal Lexicon, VAD Audio Chunking), Batch/Rolling Book Checkpoints, pure-Python EPUB 3.3, Vietnamese LaTeX & Second Brain Exporter.",
    bullets_vi: [
      "Digitizer Studio Workbench 4 khung với kéo-thả nguồn, theo dõi SSE JobQueue (studio-pipeline, studio-batch), đối chiếu Side-by-Side ảnh gốc ↔ khối văn bản và hậu kiểm HTR tự học Personal Lexicon.",
      "Document Builders v2: sửa lỗi PDF không có TTF font + thêm watermark/header/footer/citations, trình dựng thuần Python EPUB 3.3, LaTeX học thuật (.tex + .bib) và xuất thẳng Second Brain (MOC + [[Wikilinks]] + FSRS + JSON Canvas 1.0).",
      "19 tuyến Studio (tổng 251 HTTP routes đồng nhất 100% FastAPI ↔ stdlib-http), cầu nối kế thừa digitizer/studio_bridge.py, CLI batch/book/review/lexicon/to-brain và 4 công cụ MCP mới (tổng 50 công cụ MCP 2026-07-28).",
    ],
    bullets_en: [
      "4-pane Digitizer Studio Workbench with drag-and-drop upload, live SSE JobQueue progress (studio-pipeline, studio-batch), side-by-side image ↔ block review, and HTR Review Queue with Personal Lexicon auto-learning.",
      "Document Builders v2: fixed non-TTF PDF Unicode fallback + dynamic header/footer/watermark/citations, pure-Python EPUB 3.3, Vietnamese LaTeX (.tex + .bib), and 1-click Second Brain Exporter (MOC + [[Wikilinks]] + FSRS + JSON Canvas 1.0).",
      "19 Studio routes (251 total 100% FastAPI ↔ stdlib-http parity routes), legacy digitizer/studio_bridge.py, batch/book/review/lexicon/to-brain CLI, and 4 new Studio MCP tools (50 total MCP 2026-07-28 tools).",
    ],
    url: "https://github.com/kariusnocr/karius-academic-system/releases/tag/v2.9.0",
  },
  {
    tag: "v2.8.0",
    date: "2026-12-03",
    badge_vi: "KAS File Studio",
    badge_en: "KAS File Studio",
    summary_vi:
      "KAS File Studio — Trình đọc & chỉnh sửa tệp đa định dạng đa tab (Markdown/Code/JSON/YAML/CSV/XLSX/DOCX, xem phân trang PDF/EPUB/PPTX, ZIP/Hex), bảo vệ xung đột SHA-256, Revision Snapshots + Restore và SQLite WAL Schema v8.",
    summary_en:
      "KAS File Studio — Multi-tab universal file reader & editor (Markdown/Code/JSON/YAML/CSV/XLSX/DOCX, paginated PDF/EPUB/PPTX, ZIP/Hex), SHA-256 conflict protection, Revision Snapshots + Restore, and SQLite WAL Schema v8.",
    bullets_vi: [
      "Hỗ trợ chỉnh sửa trực tiếp văn bản, mã nguồn, JSON/YAML/XML, bảng tính CSV/TSV/XLSX và tài liệu Word (.docx) từ Markdown có cấu trúc kèm Diff & Tìm/Thay thế Regex.",
      "SQLite WAL Schema v8 bổ sung bảng lịch sử File Revisions tự động chụp trước khi ghi, khôi phục 1 chạm và tích hợp Unified Undo Journal (file_edit / file_create).",
      "12 API thống nhất (241 HTTP routes FastAPI ↔ stdlib-http), lệnh CLI kas file / kas tep và 5 công cụ MCP mới (tổng 46 công cụ MCP 2026-07-28).",
    ],
    bullets_en: [
      "Direct multi-tab editing for Markdown, code, JSON/YAML/XML, CSV/TSV/XLSX grids, and Word (.docx) from structured Markdown with visual Diff and Regex Find/Replace.",
      "SQLite WAL Schema v8 adds automatic pre-write File Revision Snapshots, 1-click Restore, and Unified Undo Journal integration (file_edit / file_create).",
      "12 unified File Studio APIs (241 FastAPI ↔ stdlib-http routes), kas file / kas tep CLI, and 5 new MCP tools (46 total MCP 2026-07-28 tools).",
    ],
    url: "https://github.com/kariusnocr/karius-academic-system/releases/tag/v2.8.0",
  },
  {
    tag: "v2.7.0",
    date: "2026-12-02",
    badge_vi: "Second Brain Hoàn chỉnh",
    badge_en: "Second Brain Complete",
    summary_vi:
      "Nâng cấp toàn diện Second Brain với Spatial JSON Canvas 1.0, thẻ ghi nhớ lặp lại ngắt quãng FSRS v4.5 (+ Anki TSV), KAS Dataview (TABLE/LIST/TASK), Live Transclusion, Inbox Triage, GraphRAG 2-hop và SQLite Schema v7.",
    summary_en:
      "Second Brain Complete introducing Spatial JSON Canvas 1.0, FSRS v4.5 Spaced Repetition Flashcards (+ Anki TSV), KAS Dataview (TABLE/LIST/TASK), Live Transclusion, Inbox Triage, 2-hop GraphRAG, and SQLite Schema v7.",
    bullets_vi: [
      "Spatial JSON Canvas 1.0 tương thích Obsidian Canvas với tự động dựng sơ đồ từ cụm Knowledge Graph.",
      "Thuật toán FSRS v4.5 trích xuất thẻ Q::A & Cloze từ ghi chú Markdown, lên lịch ôn tập và xuất Anki TSV.",
      "GraphRAG 2-hop, Auto-Synthesize Literature Note, Knowledge Gap Auditor và bổ sung 5 công cụ MCP Second Brain nâng cao.",
    ],
    bullets_en: [
      "Obsidian-compatible Spatial JSON Canvas 1.0 with automatic board generation from Knowledge Graph clusters.",
      "FSRS v4.5 spaced-repetition scheduler extracting Q::A & Cloze flashcards from Markdown notes with Anki TSV export.",
      "2-hop GraphRAG, Auto-Synthesize Literature Notes, Knowledge Gap Auditor, and 5 advanced Second Brain MCP tools.",
    ],
    url: "https://github.com/kariusnocr/karius-academic-system/releases/tag/v2.7.0",
  },
  {
    tag: "v2.6.0",
    date: "2026-12-02",
    badge_vi: "Second Brain Graph",
    badge_en: "Second Brain Graph",
    summary_vi:
      "Xây dựng mạng lưới tri thức kiểu Obsidian (Knowledge Graph): [[Wikilinks]], liên kết ngữ nghĩa có kiểu, Force Graph, Backlinks, Unlinked Mentions, PageRank Hubs, Daily Notes, Auto-MOC, đồng bộ Obsidian 2 chiều và SQLite Schema v6.",
    summary_en:
      "Obsidian-style Knowledge Graph Second Brain: [[Wikilinks]], typed semantic links, interactive Force Graph, Backlinks, Unlinked Mentions, PageRank hubs, Daily Notes, Auto-MOC, 2-way Obsidian sync, and SQLite Schema v6.",
    bullets_vi: [
      "Tự động phân tích YAML frontmatter, #tags, [[Wikilinks]] và xây dựng đồ thị tri thức xuyên tài liệu trong SQLite WAL Schema v6.",
      "Phân tích mạng lưới tri thức: PageRank Hubs, cụm cộng đồng (Communities), nút cô lập (Orphans) và tìm đường đi ngắn nhất giữa hai khái niệm.",
      "Bổ sung nhóm lệnh CLI kas brain / kas mang-tri-thuc, tài nguyên MCP kas://active/knowledge-graph và kas://vault/{slug}/note/{note_id}.",
    ],
    bullets_en: [
      "Automatic YAML frontmatter, #tags, and [[Wikilinks]] parsing into a cross-document Knowledge Graph on SQLite WAL Schema v6.",
      "Graph analytics: PageRank hubs, community detection, orphan discovery, and shortest conceptual path finder.",
      "Added kas brain / kas mang-tri-thuc CLI, plus kas://active/knowledge-graph and kas://vault/{slug}/note/{note_id} MCP resources.",
    ],
    url: "https://github.com/kariusnocr/karius-academic-system/pull/42",
  },
  {
    tag: "v2.5.0",
    date: "2026-12-01",
    badge_vi: "Terminal & Studio",
    badge_en: "Terminal & Studio",
    summary_vi:
      "Trình giả lập Terminal & Interactive Virtual Vault Shell tích hợp (ANSI renderer, đa phiên tab, bảo vệ sandbox Android), mở rộng KAS Digitizer Studio (OCR/HTR/Whisper) và AI Naming V8 Pipeline.",
    summary_en:
      "Embedded KAS Terminal Emulator & Interactive Virtual Vault Shell (ANSI renderer, multi-session tabs, Android sandbox guard), expanded KAS Digitizer Studio (OCR/HTR/Whisper), and AI Naming V8 Pipeline.",
    bullets_vi: [
      "Chạy lệnh dòng lệnh KAS & Virtual Vault Shell (kas shell / kas sh) trực tiếp trong Desktop/Web Workspace với bảng màu ANSI.",
      "Bổ sung 7 công cụ MCP cho KAS Digitizer Studio (OCR, HTR viết tay, Whisper, Media, Document Builder) và 3 công cụ AI Naming / Taxonomy.",
    ],
    bullets_en: [
      "Run KAS commands and Virtual Vault Shell (kas shell / kas sh) directly inside Desktop/Web Workspace with ANSI rendering.",
      "Added 7 KAS Digitizer Studio MCP tools (OCR, HTR handwriting, Whisper, Media, Document Builder) and 3 AI Naming / Taxonomy tools.",
    ],
    url: "https://github.com/kariusnocr/karius-academic-system/releases",
  },
  {
    tag: "v2.4.0",
    date: "2026-11-29",
    badge_vi: "Giai đoạn 5",
    badge_en: "Phase 5",
    summary_vi:
      "Hệ sinh thái Plugin kas.plugins, 100% Route-Parity FastAPI ↔ stdlib-http, kiểm thử Playwright E2E, SSOT sync_version.py và CI/CD cho Windows & Android.",
    summary_en:
      "kas.plugins ecosystem, 100% FastAPI ↔ stdlib-http route parity, Playwright E2E suite, SSOT sync_version.py, and Windows & Android CI/CD.",
    bullets_vi: [
      "Plugin SDK (kas.plugins entry_points & ~/.config/kas/plugins/*.py) với 5 hooks cô lập lỗi.",
      "Đạt 0 lỗi mypy src trên toàn bộ mã nguồn và 100% đối chiếu 160 HTTP routes.",
      "Tự động xuất bản gói phát hành Windows (SAC-Safe ZIP / .exe), Android APK v2, Python wheel/sdist & SHA256SUMS.txt.",
    ],
    bullets_en: [
      "Plugin SDK (kas.plugins entry_points & ~/.config/kas/plugins/*.py) with 5 fault-isolated hooks.",
      "Zero mypy src issues across source files and 100% parity across 160 HTTP routes.",
      "Automated Windows (SAC-Safe ZIP / .exe), Android APK v2, Python wheel/sdist, and SHA256SUMS.txt releases.",
    ],
    url: "https://github.com/kariusnocr/karius-academic-system/releases/tag/v2.4.0",
  },
  {
    tag: "v2.3.0",
    date: "2026-11-29",
    badge_vi: "Giai đoạn 4",
    badge_en: "Phase 4",
    summary_vi:
      "Native Android APK v2 (SAF, Share-to-KAS, QR/ISBN, JobScheduler), đồng bộ 2 chiều LAN/Cloud (3-way hash bisync) và mở rộng WebDAV / S3 / Cloudflare R2 / rclone.",
    summary_en:
      "Native Android APK v2 (SAF, Share-to-KAS, QR/ISBN, JobScheduler), two-way LAN/Cloud bisync, and WebDAV / S3 / Cloudflare R2 / rclone storage backends.",
    bullets_vi: [
      "SQLite Schema v5 với 3-way hash bisync, Offline Pinning và hợp nhất siêu dữ liệu học thuật 2 chiều.",
      "Bổ sung 19 route đồng bộ (web/routes_sync.py) và lệnh kas sync / kas dong-bo.",
      "Chứng chỉ ký phát hành Android cố định SHA-1, ABI splits và R8 tối ưu.",
    ],
    bullets_en: [
      "SQLite Schema v5 with 3-way hash bisync, Offline Pinning, and two-way academic metadata merge.",
      "19 unified sync routes (web/routes_sync.py) and kas sync / kas dong-bo CLI.",
      "Permanent Android release signing SHA-1, ABI splits, and safe R8 optimization.",
    ],
    url: "https://github.com/kariusnocr/karius-academic-system/pull/30",
  },
  {
    tag: "v2.2.0",
    date: "2026-11-29",
    badge_vi: "Giai đoạn 3",
    badge_en: "Phase 3",
    summary_vi:
      "Không gian Học thuật: Vault Explorer v2 đọc-ghi + .kas_quarantine/ & Undo, Reader Studio (Obsidian [[Wikilinks]]), Trích dẫn DOI/ISBN/arXiv/BibTeX/APA7 và Smart Rules.",
    summary_en:
      "Academic Workspace: read-write Explorer v2 + .kas_quarantine/ Undo, Reader Studio (Obsidian [[Wikilinks]]), DOI/ISBN/arXiv/BibTeX/APA7 citations, and Smart Rules.",
    bullets_vi: [
      "SQLite Schema v4 (AcademicStore) cùng 29 endpoint học thuật thống nhất.",
      "Trích xuất ảnh thu nhỏ, Drive LRU cache, tìm kiếm phân diện (faceted search) và Bases/Kanban.",
    ],
    bullets_en: [
      "SQLite Schema v4 (AcademicStore) with 29 unified academic endpoints.",
      "Thumbnails, Drive LRU cache, faceted search, and Bases/Kanban views.",
    ],
    url: "https://github.com/kariusnocr/karius-academic-system/pull/29",
  },
  {
    tag: "v2.1.0",
    date: "2026-11-29",
    badge_vi: "Giai đoạn 2",
    badge_en: "Phase 2",
    summary_vi:
      "Local Hybrid RAG (BM25 + Vector RRF k=60), Study Studio (tóm tắt có nguồn, ma trận so sánh, Mermaid, Anki), Chatbot AI v2 SSE, MCP 2026-07-28 và OCRmyPDF/Whisper.",
    summary_en:
      "Local Hybrid RAG (BM25 + Vector RRF k=60), Study Studio (cited summaries, comparison matrix, Mermaid, Anki), AI Chatbot v2 SSE, MCP 2026-07-28, and OCRmyPDF/Whisper.",
    bullets_vi: [
      "SQLite Schema v3 lưu vector nhúng cục bộ kết hợp FTS5 BM25.",
      "19 công cụ MCP chuẩn 2026-07-28 hỗ trợ stdio và Streamable HTTP.",
    ],
    bullets_en: [
      "SQLite Schema v3 storing local embeddings fused with FTS5 BM25.",
      "19 MCP 2026-07-28 tools over stdio and Streamable HTTP.",
    ],
    url: "https://github.com/kariusnocr/karius-academic-system/pull/28",
  },
  {
    tag: "v2.0.0",
    date: "2026-11-29",
    badge_vi: "Giai đoạn 1",
    badge_en: "Phase 1",
    summary_vi:
      "Kiến trúc lõi v2: SQLite v2 doc_uid + FTS5 full-text chunks, VaultContext, routes_v2 đồng nhất, JobQueue + SSE + streaming multipart và cuộn ảo KASVirtual.",
    summary_en:
      "Core Architecture v2: SQLite v2 doc_uid + FTS5 full-text chunks, VaultContext, unified routes_v2, JobQueue + SSE + streaming multipart, and KASVirtual scrolling.",
    bullets_vi: [
      "Tách biệt hoàn toàn ngữ cảnh đa kho (VaultContext) và hàng đợi tác vụ nền bền vững (JobQueue).",
      "Hỗ trợ tải lên tệp lớn theo luồng (streaming multipart) và cuộn ảo mượt mà cho kho hàng chục nghìn tệp.",
    ],
    bullets_en: [
      "Isolated multi-vault VaultContext and persistent background JobQueue with SSE.",
      "Streaming multipart uploads and virtual scrolling for 10,000+ document vaults.",
    ],
    url: "https://github.com/kariusnocr/karius-academic-system/pull/27",
  },
  {
    tag: "v1.9.1",
    date: "2026-11-29",
    badge_vi: "Giai đoạn 0 · Bảo mật P0",
    badge_en: "Phase 0 · P0 Security",
    summary_vi:
      "Vá lỗi bảo mật P0: ghép đôi LAN PIN 6 số/QR, App Lock PBKDF2 200k vòng, giới hạn tốc độ, kiểm tra CSRF/Origin và phiên SQLite an toàn.",
    summary_en:
      "P0 Security Hardening: LAN 6-digit PIN/QR pairing, PBKDF2 200k-round App Lock, rate limiting, CSRF/Origin guards, and SQLite session fixes.",
    bullets_vi: [
      "Loại bỏ mọi lỗ hổng xác thực cục bộ và khóa chặt truy cập LAN qua ghép đôi chủ động.",
    ],
    bullets_en: [
      "Hardened local authentication and enforced explicit LAN device pairing.",
    ],
    url: "https://github.com/kariusnocr/karius-academic-system/pull/25",
  },
  {
    tag: "v1.9.0",
    date: "2026-08-15",
    badge_vi: "Nền tảng v1.x",
    badge_en: "v1.x Baseline",
    summary_vi:
      "Native Android APK đầu tiên (Chaquopy), Desktop Workspace Shell UI, Windows 11 SAC-Safe ZIP, nhật ký crash bền vững và hệ thống tự động cập nhật SHA-256.",
    summary_en:
      "First Native Android APK (Chaquopy), Desktop Workspace Shell UI, Windows 11 SAC-Safe ZIP, persistent crash journal, and SHA-256 auto-updater.",
    bullets_vi: [
      "Thiết lập nền tảng Windows & Android, Chuẩn V6 / Danh mục V7 và bộ công cụ số hóa tài liệu.",
    ],
    bullets_en: [
      "Established Windows & Android foundation, Chuẩn V6 / V7 standards, and document digitizer.",
    ],
    url: "https://github.com/kariusnocr/karius-academic-system/releases",
  },
];

let liveNewerRelease = null;

function readCachedLive() {
  try {
    const raw = window.sessionStorage.getItem(CACHE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    return parsed?.data || null;
  } catch {
    return null;
  }
}

async function fetchNewerIfAny() {
  const cached = readCachedLive();
  if (cached && cached.tag_name && !STATIC_RELEASES.some((r) => r.tag === cached.tag_name)) {
    return cached;
  }
  try {
    const resp = await fetch(GITHUB_RELEASES_URL, {
      headers: { Accept: "application/vnd.github+json" },
    });
    if (resp.ok) {
      const live = await resp.json();
      if (live && live.tag_name) {
        try {
          window.sessionStorage.setItem(
            CACHE_KEY,
            JSON.stringify({ cachedAt: Date.now(), data: live })
          );
        } catch {
          // Ignore storage error.
        }
        if (!STATIC_RELEASES.some((r) => r.tag === live.tag_name)) {
          return live;
        }
      }
    }
  } catch {
    // Offline fallback is already complete.
  }
  return null;
}

function renderTimeline() {
  const container = document.getElementById("releaseTimeline");
  if (!container) return;

  const lang = getLang();
  const entries = [...STATIC_RELEASES];

  if (liveNewerRelease && liveNewerRelease.tag_name) {
    entries.unshift({
      tag: liveNewerRelease.tag_name,
      date: (liveNewerRelease.published_at || "").slice(0, 10) || "Latest",
      badge_vi: "Phát hành mới từ GitHub",
      badge_en: "New GitHub Release",
      summary_vi:
        liveNewerRelease.body?.split("\n")[0] ||
        `Bản phát hành ${liveNewerRelease.tag_name} mới nhất trên GitHub Releases.`,
      summary_en:
        liveNewerRelease.body?.split("\n")[0] ||
        `Latest ${liveNewerRelease.tag_name} release published on GitHub Releases.`,
      bullets_vi: [],
      bullets_en: [],
      url:
        liveNewerRelease.html_url ||
        `https://github.com/kariusnocr/karius-academic-system/releases/tag/${liveNewerRelease.tag_name}`,
    });
  }

  container.replaceChildren();
  entries.forEach((rel, idx) => {
    const art = document.createElement("article");
    art.className = `timeline-item${idx === 0 ? " is-latest" : ""}`;

    const head = document.createElement("div");
    head.className = "timeline-head";

    const left = document.createElement("div");
    left.style.display = "flex";
    left.style.alignItems = "center";
    left.style.gap = "0.6rem";
    left.style.flexWrap = "wrap";

    const ver = document.createElement("span");
    ver.className = "timeline-ver";
    ver.textContent = rel.tag;

    const badge = document.createElement("span");
    badge.className = idx === 0 ? "badge badge-accent" : "badge badge-teal";
    badge.textContent = lang === "en" ? rel.badge_en : rel.badge_vi;
    left.append(ver, badge);

    const right = document.createElement("div");
    right.style.display = "flex";
    right.style.alignItems = "center";
    right.style.gap = "0.75rem";

    const date = document.createElement("span");
    date.className = "timeline-date";
    date.textContent = rel.date;

    const link = document.createElement("a");
    link.className = "btn btn-ghost btn-sm";
    link.href = rel.url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = lang === "en" ? "View on GitHub" : "Xem trên GitHub";
    right.append(date, link);

    head.append(left, right);

    const summary = document.createElement("p");
    summary.className = "timeline-summary";
    summary.textContent = lang === "en" ? rel.summary_en : rel.summary_vi;

    art.append(head, summary);

    const bullets = lang === "en" ? rel.bullets_en : rel.bullets_vi;
    if (bullets && bullets.length > 0) {
      const ul = document.createElement("ul");
      ul.className = "timeline-bullets";
      for (const b of bullets) {
        const li = document.createElement("li");
        li.textContent = b;
        ul.appendChild(li);
      }
      art.appendChild(ul);
    }

    container.appendChild(art);
  });
}

async function boot() {
  renderTimeline();
  liveNewerRelease = await fetchNewerIfAny();
  if (liveNewerRelease) {
    renderTimeline();
  }
  document.addEventListener("kas:langchange", renderTimeline);
  document.addEventListener("kas:i18nready", renderTimeline);
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", () => void boot(), { once: true });
} else {
  void boot();
}
