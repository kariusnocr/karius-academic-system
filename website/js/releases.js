/**
 * Karius Academic System (KAS v2.0.2) — Connect Hub, Live GitHub Releases & Unified SHA-256 Asset Table
 */

import { registerDict, getLang } from "./i18n.js";
import { PAGE_DICT } from "../data/i18n-download.js";

registerDict(PAGE_DICT);

const CACHE_KEY = "kas_latest_release_v1";
const CACHE_TTL_MS = 15 * 60 * 1000;
const GITHUB_LATEST_URL =
  "https://api.github.com/repos/kariusnocr/karius-academic-system/releases/latest";

let fallbackData = null;
let activeRelease = null;

function formatBytes(bytes) {
  const n = Number(bytes) || 0;
  if (n >= 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)} MB`;
  if (n >= 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${n} B`;
}

function detectOS() {
  const params = new URLSearchParams(window.location.search);
  const forced = (params.get("os") || "").toLowerCase();
  if (["windows", "linux", "android", "macos"].includes(forced)) return forced;
  const ua = (navigator.userAgent || "").toLowerCase();
  if (ua.includes("android")) return "android";
  if (ua.includes("windows")) return "windows";
  if (ua.includes("macintosh") || ua.includes("mac os") || ua.includes("darwin")) return "macos";
  if (ua.includes("linux")) return "linux";
  return "windows";
}

function readCachedRelease() {
  try {
    const raw = window.sessionStorage.getItem(CACHE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (!parsed?.data || !parsed?.cachedAt) return null;
    if (Date.now() - Number(parsed.cachedAt) > CACHE_TTL_MS) return null;
    return parsed.data;
  } catch {
    return null;
  }
}

function writeCachedRelease(data) {
  try {
    window.sessionStorage.setItem(CACHE_KEY, JSON.stringify({ cachedAt: Date.now(), data }));
  } catch {
    // Ignore sessionStorage errors.
  }
}

async function loadFallback() {
  if (fallbackData) return fallbackData;
  const resp = await fetch("data/release-fallback.json", { cache: "no-cache" });
  if (!resp.ok) throw new Error(`Fallback HTTP ${resp.status}`);
  fallbackData = await resp.json();
  return fallbackData;
}

function mergeReleaseWithFallback(live, fb) {
  const fbMap = new Map((fb.assets || []).map((a) => [a.name, a]));
  const liveAssets = Array.isArray(live.assets) ? live.assets : [];
  const mergedAssets =
    liveAssets.length > 0
      ? liveAssets.map((a) => {
          const match = fbMap.get(a.name);
          const digest =
            (a.digest && String(a.digest).replace(/^sha256:/i, "")) ||
            a.sha256 ||
            (match && live.tag_name === fb.tag_name ? match.sha256 : "");
          return {
            name: a.name,
            size: a.size ?? (match ? match.size : 0),
            sha256: digest || "",
            browser_download_url: a.browser_download_url || (match ? match.browser_download_url : ""),
          };
        })
      : fb.assets;

  return {
    tag_name: live.tag_name || fb.tag_name,
    name: live.name || live.tag_name || fb.name,
    published_at: live.published_at || fb.published_at,
    html_url: live.html_url || fb.html_url,
    assets: mergedAssets,
    isLive: true,
  };
}

async function loadReleaseData() {
  const fb = await loadFallback();
  const cached = readCachedRelease();
  if (cached) return mergeReleaseWithFallback(cached, fb);

  try {
    const resp = await fetch(GITHUB_LATEST_URL, {
      headers: { Accept: "application/vnd.github+json" },
    });
    if (resp.ok) {
      const live = await resp.json();
      if (live?.tag_name && String(live.tag_name).startsWith("v")) {
        writeCachedRelease(live);
        return mergeReleaseWithFallback(live, fb);
      }
    }
  } catch {
    // Graceful offline / rate-limit fallback.
  }

  return { ...fb, isLive: false };
}

function renderOsBanner(os, release) {
  const banner = document.getElementById("osDetectBanner");
  if (!banner) return;
  const lang = getLang();
  const tag = release?.tag_name || "v2.0.2";

  const osLabel = {
    windows: "Windows (PowerShell · Python 3.11+)",
    macos: "macOS (Terminal · Python 3.11+)",
    linux: "Linux (Bash · Python 3.11+)",
    android: lang === "en" ? "Mobile / Chat AI (Gems · ChatGPT · Claude)" : "Di động / Chat AI (Gems · ChatGPT · Claude)",
  }[os] || "Python 3.11+";

  const title =
    lang === "en"
      ? `Ready on ${osLabel} — Connect KAS ${tag}`
      : `Sẵn sàng trên ${osLabel} — Kết nối KAS ${tag}`;
  const sub =
    os === "android"
      ? lang === "en"
        ? "Use the Apache-2.0 Digitizer SSOT v2.0.2 Compact pack inside mobile Chat AI."
        : "Dùng gói Digitizer SSOT v2.0.2 Compact (Apache-2.0) ngay trên ứng dụng Chat AI."
      : lang === "en"
      ? "100% Pure Python 3.11+ · 4 Read-Only MCP Apps · Plugin API v2.2 · MCP 2026-07-28 · 1-command connect for 7 AI platforms."
      : "100% Python 3.11+ · 4 MCP Apps chỉ-đọc · Plugin API v2.2 · MCP 2026-07-28 · Kết nối 1 lệnh cho 7 nền tảng AI.";

  banner.replaceChildren();
  const textCol = document.createElement("div");
  const titleEl = document.createElement("div");
  titleEl.className = "os-banner-title";
  titleEl.textContent = title;
  const subEl = document.createElement("div");
  subEl.className = "os-banner-sub";
  subEl.textContent = sub;
  textCol.append(titleEl, subEl);

  const ctaEl = document.createElement("a");
  ctaEl.className = "btn btn-primary btn-sm";
  ctaEl.href = os === "android" ? "#panel-ssot" : "#panel-mcp";
  ctaEl.textContent =
    os === "android"
      ? lang === "en"
        ? "Open SSOT Packs"
        : "Mở gói SSOT"
      : lang === "en"
      ? "1-Command Setup"
      : "Lệnh cài 1 dòng";
  banner.append(textCol, ctaEl);
}

function selectPlatformTab(os) {
  const target = os === "android" ? "ssot" : "mcp";
  const tab = document.querySelector(`#downloadPlatformTabs [data-platform="${target}"]`);
  if (tab && typeof tab.click === "function") tab.click();
}

const ASSET_KIND_PATTERNS = {
  "ssot-compact": /^kas-digitizer-compact-v.+\.zip$/i,
  "ssot-advanced": /^kas-digitizer-advanced-v.+\.zip$/i,
  "agent-starter": /^kas-agent-starter-v.+\.zip$/i,
  sha256sums: /^SHA256SUMS-v.+\.txt$/i,
  sbom: /^kas-sbom-v.+\.cdx\.json$/i,
  "release-manifest": /^kas-release-manifest-v.+\.json$/i,
  "core-wheel": /^karius_academic_system-.+\.whl$/i,
  "core-sdist": /^karius_academic_system-.+\.tar\.gz$/i,
};

const VERSION_TAG_SUFFIX_RE = /-v\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?/;

export function resolveReleaseAsset(release, assetLinkName, assetKind = "") {
  const assets = Array.isArray(release?.assets) ? release.assets : [];
  if (assets.length === 0) return null;

  const assetMap = new Map(assets.map((a) => [a.name, a]));
  const attr = String(assetLinkName || "").trim();
  if (attr && assetMap.has(attr)) {
    return assetMap.get(attr);
  }

  const rawTag = String(release?.tag_name || "").trim();
  if (attr && rawTag) {
    const normalizedTag = rawTag.startsWith("v") ? rawTag : `v${rawTag}`;
    const rewritten = attr.replace(VERSION_TAG_SUFFIX_RE, `-${normalizedTag}`);
    if (rewritten !== attr && assetMap.has(rewritten)) {
      return assetMap.get(rewritten);
    }
  }

  const kindKey = String(assetKind || "").trim().toLowerCase();
  const kindPattern = ASSET_KIND_PATTERNS[kindKey];
  if (kindPattern) {
    const matched = assets.find((a) => kindPattern.test(String(a?.name || "")));
    if (matched) return matched;
  }

  return null;
}

function renderReleaseBindings(release) {
  const badge = document.getElementById("releaseVersionBadge");
  if (badge) {
    const lang = getLang();
    const dateStr = release.published_at ? release.published_at.slice(0, 10) : "2027-01-02";
    badge.textContent = `${release.tag_name} · ${dateStr} · ${
      release.isLive
        ? lang === "en"
          ? "Live GitHub Release"
          : "GitHub Release mới nhất"
        : lang === "en"
        ? "Verified Fallback"
        : "Dữ liệu chuẩn xác minh"
    }`;
  }

  document.querySelectorAll("[data-asset-link], [data-asset-kind]").forEach((el) => {
    const requestedName = el.getAttribute("data-asset-link") || "";
    const assetKind = el.getAttribute("data-asset-kind") || "";
    const asset = resolveReleaseAsset(release, requestedName, assetKind);
    if (asset?.browser_download_url) {
      el.setAttribute("href", asset.browser_download_url);
      if (
        asset.name &&
        (el.textContent?.trim() === requestedName || VERSION_TAG_SUFFIX_RE.test(el.textContent || ""))
      ) {
        el.textContent = asset.name;
      }
    }
  });

  const shaCmd = document.getElementById("shaVerifyCmd");
  if (shaCmd) {
    const shaAsset = resolveReleaseAsset(release, `SHA256SUMS-${release.tag_name}.txt`, "sha256sums");
    const shaName = shaAsset?.name || `SHA256SUMS-${release.tag_name}.txt`;
    shaCmd.textContent = `sha256sum -c ${shaName} --ignore-missing`;
  }

  const tbody = document.getElementById("allAssetsTbody");
  if (!tbody) return;
  const lang = getLang();
  tbody.replaceChildren();

  for (const a of release.assets || []) {
    const tr = document.createElement("tr");

    const tdName = document.createElement("td");
    tdName.className = "mono";
    tdName.textContent = a.name;

    const tdSize = document.createElement("td");
    tdSize.className = "mono";
    tdSize.textContent = formatBytes(a.size);

    const tdSha = document.createElement("td");
    if (a.sha256) {
      const code = document.createElement("code");
      code.textContent = `${a.sha256.slice(0, 14)}…`;
      const copyBtn = document.createElement("button");
      copyBtn.type = "button";
      copyBtn.className = "btn btn-ghost btn-sm";
      copyBtn.style.marginLeft = "0.4rem";
      copyBtn.setAttribute("data-copy", a.sha256);
      copyBtn.setAttribute("title", a.sha256);
      copyBtn.textContent = lang === "en" ? "Copy" : "Sao chép";
      tdSha.append(code, copyBtn);
    } else {
      tdSha.className = "mono";
      tdSha.textContent = `SHA256SUMS-${release.tag_name}.txt`;
    }

    const tdAct = document.createElement("td");
    const link = document.createElement("a");
    link.className = "btn btn-secondary btn-sm";
    link.href = a.browser_download_url || release.html_url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = lang === "en" ? "Download" : "Tải về";
    tdAct.appendChild(link);

    tr.append(tdName, tdSize, tdSha, tdAct);
    tbody.appendChild(tr);
  }
}

async function boot() {
  const os = detectOS();
  activeRelease = await loadReleaseData();

  renderOsBanner(os, activeRelease);
  selectPlatformTab(os);
  renderReleaseBindings(activeRelease);

  const rerenderOnLang = () => {
    if (!activeRelease) return;
    renderOsBanner(os, activeRelease);
    renderReleaseBindings(activeRelease);
  };
  document.addEventListener("kas:langchange", rerenderOnLang);
  document.addEventListener("kas:i18nready", rerenderOnLang);
}

if (typeof document !== "undefined") {
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => void boot(), { once: true });
  } else {
    void boot();
  }
}
