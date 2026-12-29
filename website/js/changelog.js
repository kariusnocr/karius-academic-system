/**
 * Karius Academic System (KAS v1.0.0) — Genesis Release Timeline & Live Newer-Release Enhancement
 */

import { registerDict, getLang } from "./i18n.js";
import { PAGE_DICT } from "../data/i18n-changelog.js";

registerDict(PAGE_DICT);

const CACHE_KEY = "kas_latest_release_v1";
const GITHUB_RELEASES_URL =
  "https://api.github.com/repos/kariusnocr/karius-academic-system/releases/latest";

const STATIC_RELEASES = [
  {
    tag: "v1.0.0",
    date: "2026-12-29",
    badge_vi: "Phát hành Genesis · Hiện tại",
    badge_en: "Genesis Release · Current",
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
        "Bản phát hành mới hơn đã có trên GitHub Releases kèm tệp kiểm chứng SHA256SUMS.txt.",
      ],
      bullets_en: [
        "A newer release is available on GitHub Releases with verified SHA256SUMS.txt checksums.",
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
