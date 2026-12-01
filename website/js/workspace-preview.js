/**
 * Karius Academic System (KAS v2.4.0) — Homepage Workspace Switcher, 5-Pillar Tabs & OS-Aware Hero CTA
 */

import { registerDict, getLang } from "./i18n.js";
import { PAGE_DICT } from "../data/i18n-home.js";
import { initV6Simulator } from "./v6-simulator.js";

registerDict(PAGE_DICT);

const WORKSPACE_MODES = {
  explorer: {
    vi: {
      heading: "Vault Explorer v2 — Đọc-Ghi & Tìm kiếm FTS5",
      path: "vault://hoc-thuat/01 - Dai Hoc/Triet Hoc",
      rows: [
        { name: "01 - Giao Trinh Triet Hoc Mac-Lenin.pdf", sub: "FTS5 · 342 đoạn chỉ mục · Đã gắn thẻ #triet-hoc", meta: "12.4 MB · PDF/A" },
        { name: "02 - Tom Tat Chuong 1-3.md", sub: "Reader Studio · 6 [[Wikilinks]] · Đồng bộ Obsidian", meta: "48 KB · Markdown" },
        { name: "03 - Trich Dan APA7 & BibTeX.bib", sub: "DOI 10.1007/s11229 · Đã xác minh ISBN", meta: "14 mục · BibTeX" },
      ],
      footerLeft: "Hoàn tác an toàn qua .kas_quarantine/ · Cuộn ảo 10.000+ tệp",
      footerRight: "SQLite WAL v5 · 4 ms",
    },
    en: {
      heading: "Vault Explorer v2 — Read-Write & FTS5 Search",
      path: "vault://academic/01 - University/Philosophy",
      rows: [
        { name: "01 - Philosophy Core Textbook.pdf", sub: "FTS5 · 342 indexed chunks · Tagged #philosophy", meta: "12.4 MB · PDF/A" },
        { name: "02 - Chapters 1-3 Notes.md", sub: "Reader Studio · 6 [[Wikilinks]] · Obsidian export", meta: "48 KB · Markdown" },
        { name: "03 - APA7 & BibTeX References.bib", sub: "DOI 10.1007/s11229 · Verified ISBN metadata", meta: "14 entries · BibTeX" },
      ],
      footerLeft: "Safe undo via .kas_quarantine/ · Virtual scroll 10,000+ files",
      footerRight: "SQLite WAL v5 · 4 ms",
    },
  },
  rag: {
    vi: {
      heading: "Hybrid RAG Cục bộ & Study Studio (BM25 + Vector RRF)",
      path: "rag://hybrid-rrf?k=60&citations=true",
      rows: [
        { name: "Tóm tắt có trích dẫn nguồn [doc_uid:a84f · tr. 42]", sub: "Kết hợp FTS5 BM25 + Embedding cục bộ với Reciprocal Rank Fusion", meta: "RRF k=60" },
        { name: "Ma trận so sánh 4 bài báo nghiên cứu", sub: "Xuất bảng đối chiếu phương pháp, tập dữ liệu và giới hạn nghiên cứu", meta: "Study Studio" },
        { name: "Bộ 24 Flashcards Anki & Sơ đồ Mermaid Mindmap", sub: "Sinh tự động từ ghi chú và đánh dấu trang trong Reader Studio", meta: ".apkg / .mmd" },
      ],
      footerLeft: "Hỗ trợ Ollama cục bộ, Gemini & OpenAI-compatible SSE",
      footerRight: "100% kiểm soát dữ liệu",
    },
    en: {
      heading: "Local Hybrid RAG & Study Studio (BM25 + Vector RRF)",
      path: "rag://hybrid-rrf?k=60&citations=true",
      rows: [
        { name: "Grounded Summary with Citations [doc_uid:a84f · p. 42]", sub: "Combines FTS5 BM25 + local vectors via Reciprocal Rank Fusion", meta: "RRF k=60" },
        { name: "4-Paper Comparison Matrix", sub: "Structured comparison of methods, datasets, and limitations", meta: "Study Studio" },
        { name: "24 Anki Flashcards & Mermaid Mindmap", sub: "Generated directly from Reader Studio highlights and notes", meta: ".apkg / .mmd" },
      ],
      footerLeft: "Supports local Ollama, Gemini & OpenAI-compatible SSE",
      footerRight: "100% local ownership",
    },
  },
  android: {
    vi: {
      heading: "Native Android APK v2 — Chaquopy Python 3.11 & LAN Sync",
      path: "android://io.github.kariusnocr.kas · versionCode 20400",
      rows: [
        { name: "Ghép đôi PC ↔ Android qua mã QR / PIN 6 số", sub: "Tự phát hiện qua Wi-Fi LAN UDP · Đồng bộ delta 2 chiều & ghi chú", meta: "LAN Delta" },
        { name: "Share-to-KAS & Chọn thư mục SAF", sub: "Chia sẻ PDF/ảnh trực tiếp từ mọi ứng dụng · Quét mã vạch ISBN", meta: "Android 8.0+" },
        { name: "Chữ ký phát hành vĩnh viễn SHA-1 cố định", sub: "Cập nhật đè trực tiếp không mất dữ liệu · JobScheduler chạy nền", meta: "FF:D4:BA…61:BC" },
      ],
      footerLeft: "Hoạt động hoàn toàn ngoại tuyến với Offline Pinning",
      footerRight: "34.3 MB APK",
    },
    en: {
      heading: "Native Android APK v2 — Chaquopy Python 3.11 & LAN Sync",
      path: "android://io.github.kariusnocr.kas · versionCode 20400",
      rows: [
        { name: "PC ↔ Android QR / 6-Digit PIN Pairing", sub: "Wi-Fi LAN UDP discovery · Two-way delta & academic metadata merge", meta: "LAN Delta" },
        { name: "Share-to-KAS & SAF Folder Tree", sub: "Receive PDFs/images from any app · Built-in ISBN barcode scanner", meta: "Android 8.0+" },
        { name: "Permanent Release Keystore SHA-1", sub: "Seamless in-place upgrades without data loss · JobScheduler sync", meta: "FF:D4:BA…61:BC" },
      ],
      footerLeft: "Works completely offline with Offline Pinning",
      footerRight: "34.3 MB APK",
    },
  },
  mcp: {
    vi: {
      heading: "Máy chủ MCP 2026-07-28 — 19 Công cụ & 3 Tài nguyên kas://",
      path: "stdio: kas mcp serve | HTTP: POST http://127.0.0.1:8765/mcp",
      rows: [
        { name: "kas_search_content · kas_rag_query · kas_study_flashcards", sub: "Cho phép Claude Desktop, Cursor & Antigravity truy vấn kho có trích dẫn", meta: "JSON-RPC 2.0" },
        { name: "kas://vault/{slug}/stats · kas://doc/{doc_uid}/content", sub: "3 mẫu URI tài nguyên chuẩn hóa truy cập an toàn theo kho", meta: "3 Templates" },
        { name: "Hệ sinh thái Plugin kas.plugins (5 Hooks)", sub: "Mở rộng công cụ MCP, quy tắc Smart Rules, route Web và lệnh CLI", meta: "Fault-Isolated" },
      ],
      footerLeft: "Tương thích giao thức 2026-07-28 / 2025-11-25 / 2024-11-05",
      footerRight: "19 MCP Tools",
    },
    en: {
      heading: "MCP 2026-07-28 Server — 19 Tools & 3 kas:// Resources",
      path: "stdio: kas mcp serve | HTTP: POST http://127.0.0.1:8765/mcp",
      rows: [
        { name: "kas_search_content · kas_rag_query · kas_study_flashcards", sub: "Connect Claude Desktop, Cursor & Antigravity to your cited vault", meta: "JSON-RPC 2.0" },
        { name: "kas://vault/{slug}/stats · kas://doc/{doc_uid}/content", sub: "3 standardized resource URI templates for safe vault inspection", meta: "3 Templates" },
        { name: "Plugin Ecosystem kas.plugins (5 Hooks)", sub: "Register custom MCP tools, Smart Rules, Web routes & CLI commands", meta: "Fault-Isolated" },
      ],
      footerLeft: "Compatible with 2026-07-28 / 2025-11-25 / 2024-11-05 specs",
      footerRight: "19 MCP Tools",
    },
  },
};

const PILLARS = {
  "pillar-1": {
    vi: {
      title: "Đa kho Lưu trữ (5 Backends) & Vault Explorer v2",
      desc: "Quản lý đồng thời nhiều kho độc lập từ thư mục cục bộ, Google Drive, WebDAV (Nextcloud/ownCloud), S3/Cloudflare R2/MinIO đến rclone trên một chỉ mục SQLite WAL v5 thống nhất.",
      bullets: [
        "Tìm kiếm toàn văn FTS5 xuyên kho trong vài mili-giây theo nội dung PDF, DOCX, Markdown và tên tệp.",
        "Vault Explorer v2 đọc-ghi với cuộn ảo (Virtual Scrolling), xem trước đa định dạng, ảnh thu nhỏ & LRU cache.",
        "Mọi thao tác đổi tên/di chuyển/xóa đi qua .kas_quarantine/ kèm nhật ký hoàn tác SQLite (Undo Journal).",
      ],
      specs: [
        ["Backends hỗ trợ", "5 (Local, Drive, WebDAV, S3/R2, rclone)"],
        ["Động cơ chỉ mục", "SQLite WAL + FTS5 + doc_uid"],
        ["HTTP Parity", "160 routes (FastAPI ↔ stdlib)"],
        ["An toàn thao tác", ".kas_quarantine/ + Undo"],
      ],
    },
    en: {
      title: "Multi-Vault (5 Backends) & Vault Explorer v2",
      desc: "Manage unlimited vaults across Local folders, Google Drive, WebDAV (Nextcloud/ownCloud), S3/Cloudflare R2/MinIO, and rclone under one unified SQLite WAL v5 index.",
      bullets: [
        "Cross-vault FTS5 full-text search in milliseconds across PDF, DOCX, Markdown content, and metadata.",
        "Read-write Vault Explorer v2 with Virtual Scrolling, multi-format preview, thumbnails, and Drive LRU cache.",
        "Every destructive move/delete routes through .kas_quarantine/ with a SQLite Undo Journal.",
      ],
      specs: [
        ["Storage Backends", "5 (Local, Drive, WebDAV, S3/R2, rclone)"],
        ["Index Engine", "SQLite WAL + FTS5 + doc_uid"],
        ["HTTP Parity", "160 routes (FastAPI ↔ stdlib)"],
        ["Undo Safety", ".kas_quarantine/ + Undo Journal"],
      ],
    },
  },
  "pillar-2": {
    vi: {
      title: "Không gian Học thuật & Số hóa Tài liệu (OCR / Whisper)",
      desc: "Biến kho lưu trữ tĩnh thành bàn làm việc nghiên cứu với Reader Studio, quản lý trích dẫn học thuật và dây chuyền số hóa tài liệu tự động.",
      bullets: [
        "Tra cứu siêu dữ liệu tự động qua DOI, ISBN, arXiv; xuất BibTeX, RIS, CSL-JSON, APA 7, IEEE và Chicago.",
        "Reader Studio ghi chú gắn trang, liên kết hai chiều [[Wikilinks]]/backlinks, xuất Obsidian và dạng bảng Bases/Kanban.",
        "Số hóa PDF/EPUB/DJVU sang Word (.docx), tạo PDF/A tìm kiếm được bằng OCRmyPDF và phiên âm giảng bài với faster-whisper.",
      ],
      specs: [
        ["Chuẩn trích dẫn", "BibTeX · RIS · APA 7 · IEEE · Chicago"],
        ["Định dạng số hóa", "PDF/EPUB/DJVU → DOCX · PDF/A"],
        ["Phiên âm âm thanh", "faster-whisper + FFmpeg"],
        ["Tự động hóa", "Smart Rules + Chuẩn V6/V7"],
      ],
    },
    en: {
      title: "Academic Workspace & Document Digitizer (OCR / Whisper)",
      desc: "Turn static archives into an active research desk with Reader Studio, citation management, and automated digitization pipelines.",
      bullets: [
        "Resolve metadata by DOI, ISBN, and arXiv; export BibTeX, RIS, CSL-JSON, APA 7, IEEE, and Chicago.",
        "Reader Studio page-anchored annotations, [[Wikilinks]]/backlinks, Obsidian export, and Bases/Kanban views.",
        "Digitize PDF/EPUB/DJVU to Word (.docx), build searchable PDF/A with OCRmyPDF, and transcribe lectures via faster-whisper.",
      ],
      specs: [
        ["Citation Formats", "BibTeX · RIS · APA 7 · IEEE · Chicago"],
        ["Digitizer Output", "PDF/EPUB/DJVU → DOCX · PDF/A"],
        ["Audio Pipeline", "faster-whisper + FFmpeg"],
        ["Automation", "Smart Rules + V6/V7 Audits"],
      ],
    },
  },
  "pillar-3": {
    vi: {
      title: "Hybrid RAG Cục bộ & Study Studio",
      desc: "Kết hợp truy hồi từ khóa BM25 (SQLite FTS5) với ngữ nghĩa Vector qua thuật toán Reciprocal Rank Fusion (RRF k=60) ngay trên máy cá nhân.",
      bullets: [
        "Trả lời câu hỏi học thuật kèm trích dẫn chính xác tên tài liệu, đoạn văn và số trang.",
        "Study Studio tự tạo bản tóm tắt có nguồn, ma trận so sánh tài liệu, sơ đồ tư duy Mermaid và bộ thẻ nhớ Flashcards Anki.",
        "Linh hoạt chạy hoàn toàn cục bộ với Ollama hoặc kết nối Gemini / OpenAI-compatible API.",
      ],
      specs: [
        ["Thuật toán truy hồi", "BM25 (FTS5) + Vector RRF (k=60)"],
        ["Đầu ra Study Studio", "Summary · Matrix · Mermaid · Anki"],
        ["LLM hỗ trợ", "Ollama (local) · Gemini · OpenAI"],
        ["Quyền riêng tư", "100% chỉ mục lưu cục bộ"],
      ],
    },
    en: {
      title: "Local Hybrid RAG & Study Studio",
      desc: "Combine BM25 keyword retrieval (SQLite FTS5) with vector semantics via Reciprocal Rank Fusion (RRF k=60) directly on your own machine.",
      bullets: [
        "Grounded academic Q&A with exact document, chunk, and page citations.",
        "Study Studio generates cited summaries, comparison matrices, Mermaid mindmaps, and Anki flashcards.",
        "Run fully offline with local Ollama or connect Gemini / OpenAI-compatible endpoints.",
      ],
      specs: [
        ["Retrieval Engine", "BM25 (FTS5) + Vector RRF (k=60)"],
        ["Study Outputs", "Summary · Matrix · Mermaid · Anki"],
        ["LLM Providers", "Ollama (local) · Gemini · OpenAI"],
        ["Privacy Model", "100% local index storage"],
      ],
    },
  },
  "pillar-4": {
    vi: {
      title: "Chatbot AI v2 (SSE) & Máy chủ MCP 2026-07-28",
      desc: "Kết nối trực tiếp kho tri thức KAS vào Claude Desktop, Cursor, Antigravity hoặc bất kỳ tác nhân AI nào hỗ trợ Model Context Protocol.",
      bullets: [
        "19 công cụ MCP chuyên sâu: tìm kiếm nội dung, kiểm toán V7, trích dẫn, RAG, số hóa, đồng bộ và tạo flashcards.",
        "3 mẫu tài nguyên kas:// (stats, content, tree) và hỗ trợ cả stdio (kas mcp serve) lẫn Streamable HTTP (/mcp).",
        "Hệ sinh thái Plugin kas.plugins (entry_points & drop-in) cho phép bổ sung thêm công cụ MCP và quy tắc riêng có cô lập lỗi.",
      ],
      specs: [
        ["Chuẩn giao thức", "MCP 2026-07-28 (tương thích ngược)"],
        ["Công cụ tích hợp", "19 Tools + 3 kas:// Templates"],
        ["Giao vận", "stdio + Streamable HTTP /mcp"],
        ["Mở rộng", "kas.plugins (5 hooks cô lập lỗi)"],
      ],
    },
    en: {
      title: "AI Chatbot v2 (SSE) & MCP 2026-07-28 Server",
      desc: "Connect your KAS knowledge base directly to Claude Desktop, Cursor, Antigravity, or any Model Context Protocol agent.",
      bullets: [
        "19 dedicated MCP tools covering search, V7 audit, citations, Hybrid RAG, digitization, sync, and study generation.",
        "3 kas:// resource URI templates with both stdio (kas mcp serve) and Streamable HTTP (/mcp) transports.",
        "Fault-isolated kas.plugins ecosystem (entry_points & drop-in) to add custom MCP tools, routes, and Smart Rules.",
      ],
      specs: [
        ["Protocol Spec", "MCP 2026-07-28 (back-compatible)"],
        ["Built-in Tools", "19 Tools + 3 kas:// Templates"],
        ["Transports", "stdio + Streamable HTTP /mcp"],
        ["Extensibility", "kas.plugins (5 isolated hooks)"],
      ],
    },
  },
  "pillar-5": {
    vi: {
      title: "Native Android APK v2 & Đồng bộ 2 Chiều LAN / Cloud",
      desc: "Mang toàn bộ kho tài liệu lên điện thoại Android 8.0+ với ứng dụng gốc nhúng Python 3.11 và động cơ đồng bộ 3 chiều dựa trên mã băm.",
      bullets: [
        "Ghép đôi PC ↔ Android qua mã QR hoặc PIN 6 số trên Wi-Fi LAN, tự hợp nhất thay đổi tệp và ghi chú học thuật.",
        "Hỗ trợ SAF chọn thư mục thiết bị, Share-to-KAS từ ứng dụng khác, quét mã vạch ISBN và đồng bộ nền JobScheduler.",
        "APK được ký bằng chứng chỉ phát hành vĩnh viễn SHA-1 cố định giúp tự động cập nhật mượt mà không mất dữ liệu.",
      ],
      specs: [
        ["Gói Android", "io.github.kariusnocr.kas (API 26+)"],
        ["Động cơ đồng bộ", "3-Way Hash Bisync + LAN Delta"],
        ["Chứng chỉ ký", "Permanent SHA-1 (FF:D4:BA…61:BC)"],
        ["Cài đặt phụ", "Hỗ trợ thêm Termux & Mobile PWA"],
      ],
    },
    en: {
      title: "Native Android APK v2 & Two-Way LAN / Cloud Sync",
      desc: "Carry your entire academic vault on Android 8.0+ with a native Python 3.11 app and a 3-way hash-based bisync engine.",
      bullets: [
        "Pair PC ↔ Android via QR code or 6-digit PIN over Wi-Fi LAN with two-way file delta and academic metadata merge.",
        "SAF folder picker, Share-to-KAS intents, camera ISBN barcode scanner, and JobScheduler background sync.",
        "Signed with a permanent SHA-1 release keystore for seamless in-place APK upgrades.",
      ],
      specs: [
        ["Android Package", "io.github.kariusnocr.kas (API 26+)"],
        ["Sync Engine", "3-Way Hash Bisync + LAN Delta"],
        ["Release Signing", "Permanent SHA-1 (FF:D4:BA…61:BC)"],
        ["Alternatives", "Termux & Mobile PWA supported"],
      ],
    },
  },
};

function detectOsShort() {
  const ua = (navigator.userAgent || "").toLowerCase();
  if (ua.includes("android")) return "android";
  if (ua.includes("windows")) return "windows";
  if (ua.includes("linux")) return "linux";
  if (ua.includes("macintosh") || ua.includes("mac os")) return "macos";
  return "unknown";
}

function updateHeroCta() {
  const cta = document.getElementById("heroPrimaryCta");
  if (!cta) return;
  const os = detectOsShort();
  const lang = getLang();
  const labels = {
    windows: lang === "en" ? "Download for Windows (v2.4.0)" : "Tải cho Windows (v2.4.0)",
    linux: lang === "en" ? "Download for Linux (v2.4.0)" : "Tải cho Linux (v2.4.0)",
    android: lang === "en" ? "Download Android APK (v2.4.0)" : "Tải APK Android (v2.4.0)",
    macos: lang === "en" ? "View Downloads (v2.4.0)" : "Xem tùy chọn tải (v2.4.0)",
    unknown: lang === "en" ? "Download KAS v2.4.0" : "Tải KAS v2.4.0",
  };
  cta.textContent = labels[os] || labels.unknown;
  cta.setAttribute(
    "href",
    os === "windows" || os === "linux" || os === "android"
      ? `download.html?os=${os}`
      : "download.html"
  );
}

function initWorkspaceSwitcher() {
  const container = document.getElementById("workspaceSwitcher");
  const stage = document.getElementById("workspaceStage");
  if (!container || !stage) return;

  let activeMode = "explorer";
  const tabs = Array.from(container.querySelectorAll('[role="tab"][data-mode]'));

  const renderStage = () => {
    const lang = getLang();
    const spec = (WORKSPACE_MODES[activeMode] || WORKSPACE_MODES.explorer)[lang] || WORKSPACE_MODES.explorer.vi;
    stage.replaceChildren();

    const header = document.createElement("div");
    header.className = "stage-header";
    const h = document.createElement("div");
    h.className = "stage-heading";
    h.textContent = spec.heading;
    const p = document.createElement("div");
    p.className = "stage-path";
    p.textContent = spec.path;
    header.append(h, p);

    const rowsWrap = document.createElement("div");
    rowsWrap.className = "stage-rows";
    for (const item of spec.rows) {
      const row = document.createElement("div");
      row.className = "stage-row";
      const left = document.createElement("div");
      const name = document.createElement("div");
      name.className = "stage-row-name";
      name.textContent = item.name;
      const sub = document.createElement("div");
      sub.className = "stage-row-sub";
      sub.textContent = item.sub;
      left.append(name, sub);

      const meta = document.createElement("div");
      meta.className = "stage-row-meta";
      meta.textContent = item.meta;
      row.append(left, meta);
      rowsWrap.appendChild(row);
    }

    const footer = document.createElement("div");
    footer.className = "stage-footer-note";
    const fl = document.createElement("span");
    fl.textContent = spec.footerLeft;
    const fr = document.createElement("span");
    fr.className = "mono";
    fr.textContent = spec.footerRight;
    footer.append(fl, fr);

    stage.append(header, rowsWrap, footer);
  };

  for (const tab of tabs) {
    tab.addEventListener("click", () => {
      activeMode = tab.getAttribute("data-mode") || "explorer";
      for (const t of tabs) {
        const sel = t === tab;
        t.setAttribute("aria-selected", sel ? "true" : "false");
        t.classList.toggle("is-active", sel);
      }
      renderStage();
    });
  }

  document.addEventListener("kas:langchange", renderStage);
  document.addEventListener("kas:i18nready", renderStage);
  renderStage();
}

function initPillarTabs() {
  const container = document.getElementById("pillarTabs");
  const panel = document.getElementById("pillarPanelContent");
  if (!container || !panel) return;

  let activePillar = "pillar-1";
  const tabs = Array.from(container.querySelectorAll('[role="tab"][data-pillar]'));

  const renderPillar = () => {
    const lang = getLang();
    const spec = (PILLARS[activePillar] || PILLARS["pillar-1"])[lang] || PILLARS["pillar-1"].vi;
    panel.replaceChildren();

    const layout = document.createElement("div");
    layout.className = "pillar-layout";

    const mainCard = document.createElement("div");
    mainCard.className = "pillar-panel-card";
    const h3 = document.createElement("h3");
    h3.className = "card-title";
    h3.textContent = spec.title;
    const p = document.createElement("p");
    p.style.marginTop = "0.6rem";
    p.style.color = "var(--ink-secondary)";
    p.textContent = spec.desc;

    const ul = document.createElement("ul");
    ul.className = "pillar-list";
    for (const b of spec.bullets) {
      const li = document.createElement("li");
      li.textContent = b;
      ul.appendChild(li);
    }
    mainCard.append(h3, p, ul);

    const specBox = document.createElement("div");
    specBox.className = "pillar-spec-box";
    const specTitle = document.createElement("div");
    specTitle.className = "section-kicker";
    specTitle.textContent = lang === "en" ? "TECHNICAL SPECIFICATIONS" : "THÔNG SỐ KỸ THUẬT";
    const specList = document.createElement("div");
    specList.className = "pillar-spec-list";
    for (const [k, v] of spec.specs) {
      const row = document.createElement("div");
      row.className = "pillar-spec-row";
      const ks = document.createElement("span");
      ks.className = "pillar-spec-key";
      ks.textContent = k;
      const vs = document.createElement("span");
      vs.className = "pillar-spec-val";
      vs.textContent = v;
      row.append(ks, vs);
      specList.appendChild(row);
    }
    specBox.append(specTitle, specList);

    layout.append(mainCard, specBox);
    panel.appendChild(layout);
  };

  for (const tab of tabs) {
    tab.addEventListener("click", () => {
      activePillar = tab.getAttribute("data-pillar") || "pillar-1";
      for (const t of tabs) {
        const sel = t === tab;
        t.setAttribute("aria-selected", sel ? "true" : "false");
        t.classList.toggle("is-active", sel);
      }
      renderPillar();
    });
  }

  document.addEventListener("kas:langchange", renderPillar);
  document.addEventListener("kas:i18nready", renderPillar);
  renderPillar();
}

function boot() {
  updateHeroCta();
  initWorkspaceSwitcher();
  initPillarTabs();
  initV6Simulator();
  document.addEventListener("kas:langchange", updateHeroCta);
  document.addEventListener("kas:i18nready", updateHeroCta);
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", boot, { once: true });
} else {
  boot();
}
