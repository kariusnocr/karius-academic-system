/**
 * Karius Academic System (KAS v2.8.0) — Homepage Workspace Switcher, 5-Pillar Tabs & OS-Aware Hero CTA
 */

import { registerDict, getLang } from "./i18n.js";
import { PAGE_DICT } from "../data/i18n-home.js";
import { initV6Simulator } from "./v6-simulator.js";

registerDict(PAGE_DICT);

const WORKSPACE_MODES = {
  explorer: {
    vi: {
      heading: "Vault Explorer v2 & KAS File Studio — Đọc-Sửa Đa Định Dạng",
      path: "studio://hoc-thuat/01 - Dai Hoc/Triet Hoc · Multi-Tab Editor",
      rows: [
        { name: "01 - Luan Van Tong Hop.docx", sub: "KAS File Studio · Sửa Markdown→DOCX · Bảo vệ xung đột SHA-256 · Snapshot v4", meta: "DOCX · Diff" },
        { name: "02 - Bang Du Lieu Khao Sat.xlsx", sub: "Trình sửa bảng tính trực quan CSV/TSV/XLSX · Hoàn tác Undo Journal", meta: "XLSX · Grid" },
        { name: "03 - Giao Trinh Triet Hoc.pdf", sub: "Trình xem PDF/EPUB/PPTX phân trang · FTS5 · 342 đoạn chỉ mục", meta: "12.4 MB · PDF" },
      ],
      footerLeft: "Diff, Tìm/Thay thế Regex, Revision Snapshots & Terminal tích hợp",
      footerRight: "SQLite WAL v8 · 4 ms",
    },
    en: {
      heading: "Vault Explorer v2 & KAS File Studio — Multi-Format Reader & Editor",
      path: "studio://academic/01 - University/Philosophy · Multi-Tab Editor",
      rows: [
        { name: "01 - Thesis Synthesis.docx", sub: "KAS File Studio · Markdown→DOCX editor · SHA-256 conflict guard · Snapshot v4", meta: "DOCX · Diff" },
        { name: "02 - Survey Dataset.xlsx", sub: "Visual CSV/TSV/XLSX spreadsheet grid editor · Unified Undo Journal", meta: "XLSX · Grid" },
        { name: "03 - Core Philosophy Textbook.pdf", sub: "Paginated PDF/EPUB/PPTX viewer · FTS5 · 342 indexed chunks", meta: "12.4 MB · PDF" },
      ],
      footerLeft: "Diff, Regex Find/Replace, Revision Snapshots & Embedded Terminal",
      footerRight: "SQLite WAL v8 · 4 ms",
    },
  },
  rag: {
    vi: {
      heading: "Second Brain (Obsidian Graph/Canvas/FSRS) & Hybrid GraphRAG",
      path: "brain://graph-rag?hops=2&canvas=1.0&fsrs=4.5&rrf=60",
      rows: [
        { name: "Force Graph, Backlinks & Spatial JSON Canvas 1.0", sub: "[[Wikilinks]], liên kết ngữ nghĩa, PageRank Hubs, Auto-MOC & đồng bộ Obsidian 2 chiều", meta: "Second Brain" },
        { name: "GraphRAG 2-Hop + KAS Dataview (TABLE / LIST / TASK)", sub: "Hợp nhất FTS5 BM25 + Vector RRF k=60 + lân cận đồ thị tri thức & Kiểm toán lỗ hổng", meta: "RRF + Graph" },
        { name: "FSRS v4.5 Spaced Repetition & Study Studio", sub: "Ôn tập ngắt quãng khoa học, xuất Anki TSV, Ma trận so sánh & Sơ đồ Mermaid", meta: "FSRS v4.5" },
      ],
      footerLeft: "Hỗ trợ Ollama cục bộ, Gemini & OpenAI-compatible SSE",
      footerRight: "100% kiểm soát dữ liệu",
    },
    en: {
      heading: "Second Brain (Obsidian Graph/Canvas/FSRS) & Hybrid GraphRAG",
      path: "brain://graph-rag?hops=2&canvas=1.0&fsrs=4.5&rrf=60",
      rows: [
        { name: "Force Graph, Backlinks & Spatial JSON Canvas 1.0", sub: "[[Wikilinks]], typed semantic links, PageRank hubs, Auto-MOC & 2-way Obsidian sync", meta: "Second Brain" },
        { name: "2-Hop GraphRAG + KAS Dataview (TABLE / LIST / TASK)", sub: "Fuses FTS5 BM25 + Vector RRF k=60 + graph neighbors & Knowledge Gap Auditor", meta: "RRF + Graph" },
        { name: "FSRS v4.5 Spaced Repetition & Study Studio", sub: "Scientific spaced repetition, Anki TSV export, comparison matrices & Mermaid maps", meta: "FSRS v4.5" },
      ],
      footerLeft: "Supports local Ollama, Gemini & OpenAI-compatible SSE",
      footerRight: "100% local ownership",
    },
  },
  android: {
    vi: {
      heading: "Native Android APK v2 — Chaquopy Python 3.11 & LAN Sync",
      path: "android://io.github.kariusnocr.kas · versionCode 20800",
      rows: [
        { name: "Ghép đôi PC ↔ Android qua mã QR / PIN 6 số", sub: "Tự phát hiện qua Wi-Fi LAN UDP · Đồng bộ delta 2 chiều, Second Brain & File Studio", meta: "LAN Delta" },
        { name: "Share-to-KAS & Chọn thư mục SAF", sub: "Chia sẻ PDF/ảnh trực tiếp từ mọi ứng dụng · Quét mã vạch ISBN · Terminal sandbox", meta: "Android 8.0+" },
        { name: "Chữ ký phát hành vĩnh viễn SHA-1 cố định", sub: "Cập nhật đè trực tiếp không mất dữ liệu · JobScheduler chạy nền", meta: "FF:D4:BA…61:BC" },
      ],
      footerLeft: "Hoạt động hoàn toàn ngoại tuyến với Offline Pinning",
      footerRight: "74.8 MB APK",
    },
    en: {
      heading: "Native Android APK v2 — Chaquopy Python 3.11 & LAN Sync",
      path: "android://io.github.kariusnocr.kas · versionCode 20800",
      rows: [
        { name: "PC ↔ Android QR / 6-Digit PIN Pairing", sub: "Wi-Fi LAN UDP discovery · Two-way delta, Second Brain & File Studio sync", meta: "LAN Delta" },
        { name: "Share-to-KAS & SAF Folder Tree", sub: "Receive PDFs/images from any app · ISBN barcode scanner · Sandboxed Terminal", meta: "Android 8.0+" },
        { name: "Permanent Release Keystore SHA-1", sub: "Seamless in-place upgrades without data loss · JobScheduler sync", meta: "FF:D4:BA…61:BC" },
      ],
      footerLeft: "Works completely offline with Offline Pinning",
      footerRight: "74.8 MB APK",
    },
  },
  mcp: {
    vi: {
      heading: "Máy chủ MCP 2026-07-28 — 46 Công cụ & 4 Tài nguyên kas://",
      path: "stdio: kas mcp serve | HTTP: POST http://127.0.0.1:8765/mcp",
      rows: [
        { name: "kas_file_read/write · kas_brain_graphrag · kas_brain_dataview", sub: "12 công cụ Second Brain + 5 công cụ File Studio + 7 Digitizer Studio + 22 lõi", meta: "46 MCP Tools" },
        { name: "kas://active/knowledge-graph · kas://vault/{slug}/note/{note_id}", sub: "5 tài nguyên tĩnh + 4 mẫu URI chuẩn hóa + 5 Prompt học thuật", meta: "4 Templates" },
        { name: "Hệ sinh thái Plugin kas.plugins (5 Hooks)", sub: "Mở rộng công cụ MCP, quy tắc Smart Rules, route Web và lệnh CLI cô lập lỗi", meta: "Fault-Isolated" },
      ],
      footerLeft: "Tương thích giao thức 2026-07-28 / 2025-11-25 / 2024-11-05",
      footerRight: "46 MCP Tools",
    },
    en: {
      heading: "MCP 2026-07-28 Server — 46 Tools & 4 kas:// Resources",
      path: "stdio: kas mcp serve | HTTP: POST http://127.0.0.1:8765/mcp",
      rows: [
        { name: "kas_file_read/write · kas_brain_graphrag · kas_brain_dataview", sub: "12 Second Brain + 5 File Studio + 7 Digitizer Studio + 22 core tools", meta: "46 MCP Tools" },
        { name: "kas://active/knowledge-graph · kas://vault/{slug}/note/{note_id}", sub: "5 static resources + 4 URI templates + 5 academic prompts", meta: "4 Templates" },
        { name: "Plugin Ecosystem kas.plugins (5 Hooks)", sub: "Register custom MCP tools, Smart Rules, Web routes & CLI commands safely", meta: "Fault-Isolated" },
      ],
      footerLeft: "Compatible with 2026-07-28 / 2025-11-25 / 2024-11-05 specs",
      footerRight: "46 MCP Tools",
    },
  },
};

const PILLARS = {
  "pillar-1": {
    vi: {
      title: "Đa kho Lưu trữ (5 Backends), Explorer v2 & KAS File Studio",
      desc: "Quản lý đa kho (Local, Google Drive, WebDAV, S3/R2, rclone) trên lõi SQLite WAL v8 và đọc/chỉnh sửa trực tiếp mọi định dạng tệp trong KAS File Studio đa tab.",
      bullets: [
        "KAS File Studio đa tab: sửa Markdown/Code/JSON/YAML/XML, bảng tính CSV/TSV/XLSX, tài liệu Word (.docx) và xem phân trang PDF/EPUB/PPTX, ảnh, ZIP, Hex.",
        "Bảo vệ xung đột SHA-256, Diff trực quan, Tìm/Thay thế Regex, tự động chụp Revision Snapshots để khôi phục 1 chạm & ghi Undo Journal.",
        "Vault Explorer v2 cuộn ảo 10.000+ tệp, .kas_quarantine/ an toàn và Terminal Emulator tích hợp (kas shell) chạy thẳng trong giao diện.",
      ],
      specs: [
        ["Backends hỗ trợ", "5 (Local, Drive, WebDAV, S3/R2, rclone)"],
        ["KAS File Studio", "MD · Code · CSV/XLSX · DOCX · PDF/EPUB"],
        ["Lõi dữ liệu", "SQLite WAL v8 + FTS5 + File Revisions"],
        ["HTTP Parity", "241 routes (FastAPI ↔ stdlib-http)"],
      ],
    },
    en: {
      title: "Multi-Vault (5 Backends), Explorer v2 & KAS File Studio",
      desc: "Manage unlimited vaults across Local, Google Drive, WebDAV, S3/R2, and rclone on SQLite WAL v8, and read/edit any format directly inside the multi-tab KAS File Studio.",
      bullets: [
        "Multi-tab KAS File Studio: edit Markdown/Code/JSON/YAML/XML, CSV/TSV/XLSX grids, Word (.docx), and inspect paginated PDF/EPUB/PPTX, media, ZIP, and Hex.",
        "SHA-256 conflict guards, visual unified Diff, Regex Find/Replace, automatic Revision Snapshots with 1-click Restore, and Unified Undo Journal.",
        "Vault Explorer v2 virtual scrolling (10,000+ files), .kas_quarantine/ safety, and embedded Terminal Emulator (kas shell).",
      ],
      specs: [
        ["Storage Backends", "5 (Local, Drive, WebDAV, S3/R2, rclone)"],
        ["KAS File Studio", "MD · Code · CSV/XLSX · DOCX · PDF/EPUB"],
        ["Data Plane", "SQLite WAL v8 + FTS5 + File Revisions"],
        ["HTTP Parity", "241 routes (FastAPI ↔ stdlib-http)"],
      ],
    },
  },
  "pillar-2": {
    vi: {
      title: "Second Brain Hoàn chỉnh (Obsidian) & KAS Digitizer Studio",
      desc: "Kết nối tri thức theo mạng lưới Second Brain chuyên sâu kết hợp dây chuyền số hóa tài liệu học thuật OCR, HTR viết tay, Whisper và trích dẫn tự động.",
      bullets: [
        "Second Brain v2.7: [[Wikilinks]], liên kết ngữ nghĩa có kiểu, Force Graph, Backlinks, Unlinked Mentions, PageRank Hubs, Daily Notes, Auto-MOC và đồng bộ Obsidian 2 chiều.",
        "Spatial JSON Canvas 1.0, FSRS v4.5 Spaced Repetition Flashcards (+ Anki TSV), KAS Dataview (TABLE/LIST/TASK), Live Transclusion và Inbox Triage.",
        "KAS Digitizer Studio & Citations: OCRmyPDF, nhận dạng chữ viết tay HTR, phiên âm faster-whisper, chuyển PDF/EPUB/DJVU → DOCX và trích dẫn DOI/ISBN/arXiv (BibTeX, APA 7, IEEE).",
      ],
      specs: [
        ["Second Brain", "Graph · Canvas 1.0 · FSRS v4.5 · Dataview"],
        ["Obsidian Sync", "2 chiều Markdown + YAML + [[Wikilinks]]"],
        ["Digitizer Studio", "OCRmyPDF · HTR · faster-whisper · DOCX"],
        ["Chuẩn trích dẫn", "DOI/ISBN/arXiv → BibTeX · APA 7 · IEEE"],
      ],
    },
    en: {
      title: "Complete Second Brain (Obsidian) & KAS Digitizer Studio",
      desc: "Build a networked Obsidian-style Second Brain paired with an end-to-end academic digitization studio covering OCR, handwriting HTR, Whisper STT, and citations.",
      bullets: [
        "Second Brain v2.7: [[Wikilinks]], typed semantic edges, Force Graph, Backlinks, Unlinked Mentions, PageRank hubs, Daily Notes, Auto-MOC, and 2-way Obsidian Vault sync.",
        "Spatial JSON Canvas 1.0, FSRS v4.5 Spaced Repetition Flashcards (+ Anki TSV), KAS Dataview (TABLE/LIST/TASK), Live Transclusion, and Inbox Triage.",
        "KAS Digitizer Studio & Citations: OCRmyPDF, handwriting HTR, faster-whisper audio/video transcription, PDF/EPUB/DJVU → DOCX, and DOI/ISBN/arXiv (BibTeX, APA 7, IEEE).",
      ],
      specs: [
        ["Second Brain", "Graph · Canvas 1.0 · FSRS v4.5 · Dataview"],
        ["Obsidian Sync", "2-way Markdown + YAML + [[Wikilinks]]"],
        ["Digitizer Studio", "OCRmyPDF · HTR · faster-whisper · DOCX"],
        ["Citation Formats", "DOI/ISBN/arXiv → BibTeX · APA 7 · IEEE"],
      ],
    },
  },
  "pillar-3": {
    vi: {
      title: "Hybrid RAG Cục bộ, GraphRAG 2-Hop & Study Studio",
      desc: "Kết hợp truy hồi BM25 (SQLite FTS5), ngữ nghĩa Vector (RRF k=60) và suy luận mạng lưới tri thức GraphRAG 2-hop ngay trên máy cá nhân.",
      bullets: [
        "GraphRAG 2-hop mở rộng truy vấn qua các ghi chú và tài liệu liên kết, trả lời kèm trích dẫn chính xác tên tệp, đoạn văn và số trang.",
        "Auto-Synthesize Literature Note tự tổng hợp ghi chú nghiên cứu; Knowledge Gap Auditor phát hiện nút cô lập, chủ đề yếu và cầu nối còn thiếu.",
        "Study Studio 1 chạm sinh Tóm tắt có nguồn, Ma trận so sánh CSV, Sơ đồ tư duy Mermaid và bộ Flashcards FSRS / Anki; chạy offline với Ollama hoặc Gemini/OpenAI.",
      ],
      specs: [
        ["Thuật toán truy hồi", "BM25 + Vector RRF (k=60) + GraphRAG 2-hop"],
        ["Đầu ra Study Studio", "Summary · Matrix · Mermaid · FSRS/Anki"],
        ["LLM hỗ trợ", "Ollama (local) · Gemini · OpenAI"],
        ["Quyền riêng tư", "100% chỉ mục & đồ thị lưu cục bộ"],
      ],
    },
    en: {
      title: "Local Hybrid RAG, 2-Hop GraphRAG & Study Studio",
      desc: "Combine SQLite FTS5 BM25, local vector semantics (RRF k=60), and 2-hop Knowledge Graph reasoning (GraphRAG) right on your own machine.",
      bullets: [
        "2-hop GraphRAG expands retrieval across linked notes and documents with exact file, chunk, and page citations.",
        "Auto-Synthesize Literature Notes from sources, and run the Knowledge Gap Auditor to spot orphan notes and missing conceptual bridges.",
        "1-click Study Studio builds cited summaries, CSV comparison matrices, Mermaid mindmaps, and FSRS/Anki flashcards; runs offline with Ollama or Gemini/OpenAI.",
      ],
      specs: [
        ["Retrieval Engine", "BM25 + Vector RRF (k=60) + 2-Hop GraphRAG"],
        ["Study Outputs", "Summary · Matrix · Mermaid · FSRS/Anki"],
        ["LLM Providers", "Ollama (local) · Gemini · OpenAI"],
        ["Privacy Model", "100% local index & graph storage"],
      ],
    },
  },
  "pillar-4": {
    vi: {
      title: "Chatbot AI v2 (SSE) & Máy chủ MCP 2026-07-28 (46 Công cụ)",
      desc: "Kết nối trực tiếp toàn bộ kho tài liệu, Second Brain và KAS File Studio vào Claude Desktop, Cursor, Antigravity qua chuẩn Model Context Protocol.",
      bullets: [
        "46 công cụ MCP chuyên sâu: 19 lõi (tìm kiếm, V7, RAG, Study Studio), 7 Digitizer Studio, 3 AI Naming V8, 12 Second Brain và 5 File Studio.",
        "5 tài nguyên tĩnh + 4 mẫu URI kas:// (gồm kas://active/knowledge-graph & kas://vault/{slug}/note/{note_id}) qua stdio và Streamable HTTP (/mcp).",
        "Hệ sinh thái Plugin kas.plugins (5 hooks cô lập lỗi) cho phép bổ sung công cụ MCP, quy tắc Smart Rules, route Web và backend lưu trữ tùy biến.",
      ],
      specs: [
        ["Chuẩn giao thức", "MCP 2026-07-28 (tương thích ngược)"],
        ["Công cụ tích hợp", "46 Tools + 4 kas:// Templates + 5 Prompts"],
        ["Giao vận", "stdio + Streamable HTTP /mcp"],
        ["Mở rộng", "kas.plugins (5 hooks cô lập lỗi)"],
      ],
    },
    en: {
      title: "AI Chatbot v2 (SSE) & MCP 2026-07-28 Server (46 Tools)",
      desc: "Connect your vaults, Second Brain knowledge graph, and KAS File Studio directly to Claude Desktop, Cursor, and Antigravity via Model Context Protocol.",
      bullets: [
        "46 dedicated MCP tools: 19 core (search, V7 audit, RAG, Study Studio), 7 Digitizer Studio, 3 AI Naming V8, 12 Second Brain, and 5 File Studio.",
        "5 static resources + 4 kas:// URI templates (including kas://active/knowledge-graph & kas://vault/{slug}/note/{note_id}) over stdio and Streamable HTTP (/mcp).",
        "Fault-isolated kas.plugins ecosystem (5 hooks) to register custom MCP tools, Smart Rules, Web routes, and storage backends.",
      ],
      specs: [
        ["Protocol Spec", "MCP 2026-07-28 (back-compatible)"],
        ["Built-in Tools", "46 Tools + 4 kas:// Templates + 5 Prompts"],
        ["Transports", "stdio + Streamable HTTP /mcp"],
        ["Extensibility", "kas.plugins (5 isolated hooks)"],
      ],
    },
  },
  "pillar-5": {
    vi: {
      title: "Native Android APK v2 & Đồng bộ 2 Chiều LAN / Cloud",
      desc: "Mang trọn bộ kho tài liệu, Second Brain & File Studio lên điện thoại Android 8.0+ với ứng dụng gốc nhúng Python 3.11 và động cơ đồng bộ 3 chiều.",
      bullets: [
        "Ghép đôi PC ↔ Android qua mã QR hoặc PIN 6 số trên Wi-Fi LAN, tự hợp nhất thay đổi tệp, đồ thị tri thức và ghi chú học thuật.",
        "Hỗ trợ SAF chọn thư mục thiết bị, Share-to-KAS từ ứng dụng khác, quét mã vạch ISBN, bảo vệ sandbox Terminal và đồng bộ nền JobScheduler.",
        "APK v2.8.0 (versionCode 20800) ký bằng chứng chỉ phát hành vĩnh viễn SHA-1 cố định giúp cập nhật đè an toàn không mất dữ liệu.",
      ],
      specs: [
        ["Gói Android", "io.github.kariusnocr.kas (API 26+ · v20800)"],
        ["Động cơ đồng bộ", "3-Way SHA-256 Bisync + LAN Delta"],
        ["Chứng chỉ ký", "Permanent SHA-1 (FF:D4:BA…61:BC)"],
        ["Cài đặt phụ", "Hỗ trợ thêm Termux & Mobile PWA"],
      ],
    },
    en: {
      title: "Native Android APK v2 & Two-Way LAN / Cloud Sync",
      desc: "Carry your entire academic vault, Second Brain, and File Studio on Android 8.0+ with a native Python 3.11 app and 3-way hash bisync engine.",
      bullets: [
        "Pair PC ↔ Android via QR code or 6-digit PIN over Wi-Fi LAN with two-way file delta, knowledge graph, and academic metadata merge.",
        "SAF folder picker, Share-to-KAS intents, camera ISBN barcode scanner, sandboxed Terminal guard, and JobScheduler background sync.",
        "APK v2.8.0 (versionCode 20800) signed with permanent SHA-1 release keystore for seamless in-place upgrades.",
      ],
      specs: [
        ["Android Package", "io.github.kariusnocr.kas (API 26+ · v20800)"],
        ["Sync Engine", "3-Way SHA-256 Bisync + LAN Delta"],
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
    windows: lang === "en" ? "Download for Windows (v2.8.0)" : "Tải cho Windows (v2.8.0)",
    android: lang === "en" ? "Download Android APK (v2.8.0)" : "Tải APK Android (v2.8.0)",
    linux: lang === "en" ? "View Downloads (v2.8.0)" : "Xem tùy chọn tải (v2.8.0)",
    macos: lang === "en" ? "View Downloads (v2.8.0)" : "Xem tùy chọn tải (v2.8.0)",
    unknown: lang === "en" ? "Download KAS v2.8.0" : "Tải KAS v2.8.0",
  };
  cta.textContent = labels[os] || labels.unknown;
  cta.setAttribute(
    "href",
    os === "windows" || os === "android"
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
