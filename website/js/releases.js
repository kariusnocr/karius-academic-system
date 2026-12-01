/**
 * Karius Academic System (KAS v2.4.0) — OS Detector, Live GitHub Releases API + Fallback & SHA-256 Verifier
 */

import { registerDict, getLang } from "./i18n.js";
import { copyText } from "./nav.js";
import { PAGE_DICT } from "../data/i18n-download.js";

registerDict(PAGE_DICT);

const CACHE_KEY = "kas_latest_release_v1";
const CACHE_TTL_MS = 15 * 60 * 1000;
const GITHUB_LATEST_URL =
  "https://api.github.com/repos/kariusnocr/storage-management-suite/releases/latest";

let fallbackData = null;
let activeRelease = null;
let selectedAssetName = "kas-windows-sac-safe.zip";

function formatBytes(bytes) {
  const n = Number(bytes) || 0;
  if (n >= 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)} MB`;
  if (n >= 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${n} B`;
}

function detectOS() {
  const params = new URLSearchParams(window.location.search);
  const forced = (params.get("os") || "").toLowerCase();
  if (["windows", "linux", "android", "macos"].includes(forced)) {
    return forced;
  }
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
    if (!parsed || !parsed.data || !parsed.cachedAt) return null;
    if (Date.now() - Number(parsed.cachedAt) > CACHE_TTL_MS) return null;
    return parsed.data;
  } catch {
    return null;
  }
}

function writeCachedRelease(data) {
  try {
    window.sessionStorage.setItem(
      CACHE_KEY,
      JSON.stringify({ cachedAt: Date.now(), data })
    );
  } catch {
    // Ignore storage errors.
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
    docker_image:
      live.tag_name && live.tag_name.startsWith("v")
        ? `ghcr.io/kariusnocr/storage-management-suite:${live.tag_name.slice(1)}`
        : fb.docker_image,
    android_cert: fb.android_cert,
    assets: mergedAssets,
    isLive: true,
  };
}

async function loadReleaseData() {
  const fb = await loadFallback();
  const cached = readCachedRelease();
  if (cached) {
    return mergeReleaseWithFallback(cached, fb);
  }

  try {
    const resp = await fetch(GITHUB_LATEST_URL, {
      headers: { Accept: "application/vnd.github+json" },
    });
    if (resp.ok) {
      const live = await resp.json();
      if (live && live.tag_name) {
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
  const tag = release?.tag_name || "v2.4.0";

  banner.classList.toggle("is-warn", os === "macos");

  const assetByName = new Map((release?.assets || []).map((a) => [a.name, a]));
  const map = {
    windows: {
      title:
        lang === "en"
          ? `Detected Windows 10/11 — Recommended: SAC-Safe ZIP (${tag})`
          : `Phát hiện Windows 10/11 — Khuyên dùng: Gói SAC-Safe ZIP (${tag})`,
      sub:
        lang === "en"
          ? "Runs cleanly under Windows 11 Smart App Control without unsigned binary warnings."
          : "Tương thích hoàn toàn Windows 11 Smart App Control, không cần quyền quản trị.",
      ctaText: lang === "en" ? "Download SAC-Safe ZIP" : "Tải SAC-Safe ZIP",
      href: assetByName.get("kas-windows-sac-safe.zip")?.browser_download_url || "#panel-windows",
    },
    linux: {
      title:
        lang === "en"
          ? `Detected Linux (x86_64) — Recommended: kas-linux-x64 or pip (${tag})`
          : `Phát hiện Linux (x86_64) — Khuyên dùng: kas-linux-x64 hoặc pip (${tag})`,
      sub:
        lang === "en"
          ? "Standalone x86_64 binary, Python wheel, or official GHCR Docker container."
          : "Nhị phân độc lập x86_64, gói wheel Python hoặc ảnh Docker GHCR chính thức.",
      ctaText: lang === "en" ? "Download kas-linux-x64" : "Tải kas-linux-x64",
      href: assetByName.get("kas-linux-x64")?.browser_download_url || "#panel-linux",
    },
    android: {
      title:
        lang === "en"
          ? `Detected Android — Recommended: Native kas-android.apk (${tag})`
          : `Phát hiện Android — Khuyên dùng: Native kas-android.apk (${tag})`,
      sub:
        lang === "en"
          ? "Signed with permanent SHA-1 release certificate; supports Android 8.0+ (API 26+)."
          : "Ký bằng chứng chỉ phát hành SHA-1 cố định; hỗ trợ Android 8.0+ (API 26+).",
      ctaText: lang === "en" ? "Download kas-android.apk" : "Tải kas-android.apk",
      href: assetByName.get("kas-android.apk")?.browser_download_url || "#panel-android",
    },
    macos: {
      title:
        lang === "en"
          ? "macOS detected — Native macOS builds are not officially supported"
          : "Phát hiện macOS — KAS hiện không phát hành bản cài gốc cho macOS",
      sub:
        lang === "en"
          ? "KAS officially targets Windows 10/11, Linux, and Android 8.0+. On macOS, you can run the official GHCR Docker image or install from Python source."
          : "KAS hỗ trợ chính thức Windows 10/11, Linux và Android 8.0+. Trên macOS, bạn có thể chạy ảnh Docker GHCR hoặc cài từ mã nguồn Python.",
      ctaText: lang === "en" ? "View Docker / Source Guide" : "Xem hướng dẫn Docker / Mã nguồn",
      href: "#panel-linux",
    },
  };

  const info = map[os] || map.windows;
  banner.replaceChildren();

  const textCol = document.createElement("div");
  const titleEl = document.createElement("div");
  titleEl.className = "os-banner-title";
  titleEl.textContent = info.title;
  const subEl = document.createElement("div");
  subEl.className = "os-banner-sub";
  subEl.textContent = info.sub;
  textCol.append(titleEl, subEl);

  const ctaEl = document.createElement("a");
  ctaEl.className = os === "macos" ? "btn btn-secondary" : "btn btn-primary";
  ctaEl.href = info.href;
  ctaEl.textContent = info.ctaText;
  if (info.href.startsWith("http")) {
    ctaEl.target = "_blank";
    ctaEl.rel = "noopener noreferrer";
  }
  banner.append(textCol, ctaEl);
}

function selectPlatformTab(os) {
  const targetPlatform = os === "android" ? "android" : os === "linux" || os === "macos" ? "linux" : "windows";
  const tab = document.querySelector(`#downloadPlatformTabs [data-platform="${targetPlatform}"]`);
  if (tab && typeof tab.click === "function") {
    tab.click();
  }
}

function renderReleaseBindings(release) {
  const badge = document.getElementById("releaseVersionBadge");
  if (badge) {
    const lang = getLang();
    const dateStr = release.published_at ? release.published_at.slice(0, 10) : "2026-11-29";
    badge.textContent = `${release.tag_name} · ${dateStr} · ${
      release.isLive
        ? lang === "en"
          ? "Live GitHub Release"
          : "GitHub Release mới nhất"
        : lang === "en"
        ? "Verified Fallback"
        : "Dữ liệu xác minh"
    }`;
  }

  const assetMap = new Map((release.assets || []).map((a) => [a.name, a]));

  document.querySelectorAll("[data-asset-link]").forEach((el) => {
    const name = el.getAttribute("data-asset-link");
    const asset = assetMap.get(name);
    if (asset && asset.browser_download_url) {
      el.setAttribute("href", asset.browser_download_url);
    }
  });

  document.querySelectorAll("[data-asset-size]").forEach((el) => {
    const name = el.getAttribute("data-asset-size");
    const asset = assetMap.get(name);
    if (asset) {
      el.textContent = formatBytes(asset.size);
    }
  });

  const dockerCode = document.getElementById("dockerPullCode");
  if (dockerCode && release.docker_image) {
    dockerCode.textContent = `docker pull ${release.docker_image}\ndocker run -p 8765:8765 -v "$HOME/kas-data:/data" ${release.docker_image}`;
  }

  // Android cert box
  const certBox = document.getElementById("androidCertBox");
  if (certBox && release.android_cert) {
    const c = release.android_cert;
    const pkgEl = certBox.querySelector("[data-cert-package]");
    const sha1El = certBox.querySelector("[data-cert-sha1]");
    const sha256El = certBox.querySelector("[data-cert-sha256]");
    if (pkgEl) pkgEl.textContent = `${c.package} (Android ${c.android_min_version}+ · versionCode ${c.version_code})`;
    if (sha1El) sha1El.textContent = c.sha1;
    if (sha256El) sha256El.textContent = c.sha256;
  }

  // Asset table
  const tbody = document.getElementById("allAssetsTbody");
  if (tbody) {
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
      tdSha.className = "mono";
      tdSha.textContent = a.sha256 ? `${a.sha256.slice(0, 16)}…` : "—";

      const tdAct = document.createElement("td");
      const link = document.createElement("a");
      link.className = "btn btn-ghost btn-sm";
      link.href = a.browser_download_url || release.html_url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = lang === "en" ? "Download" : "Tải về";
      tdAct.appendChild(link);

      tr.append(tdName, tdSize, tdSha, tdAct);
      tbody.appendChild(tr);
    }
  }
}

function renderShaVerifier(release) {
  const selectEl = document.getElementById("shaAssetSelect");
  const hashEl = document.getElementById("shaExpectedHash");
  const cmdEl = document.getElementById("shaCommandBox");
  if (!selectEl || !hashEl || !cmdEl) return;

  const assets = (release.assets || []).filter((a) => a.name !== "SHA256SUMS.txt");
  const prevValue = selectEl.value || selectedAssetName;

  if (selectEl.options.length !== assets.length) {
    selectEl.replaceChildren();
    for (const asset of assets) {
      const opt = document.createElement("option");
      opt.value = asset.name;
      opt.textContent = `${asset.name} (${formatBytes(asset.size)})`;
      selectEl.appendChild(opt);
    }
  }

  const matched = assets.find((a) => a.name === prevValue) || assets[0];
  if (matched) {
    selectedAssetName = matched.name;
    selectEl.value = matched.name;
    const sha = matched.sha256 || "";
    hashEl.textContent =
      sha ||
      (getLang() === "en"
        ? "See SHA256SUMS.txt in the GitHub Release for this newer version."
        : "Xem tệp SHA256SUMS.txt trong GitHub Release cho phiên bản mới này.");

    const psCmd = `# Windows PowerShell\n(Get-FileHash .\\${matched.name} -Algorithm SHA256).Hash.ToLower() -eq "${sha}"`;
    const shCmd = `# Linux / Termux\necho "${sha}  ${matched.name}" | sha256sum -c -`;
    cmdEl.textContent = `${psCmd}\n\n${shCmd}`;
  }
}

async function boot() {
  const os = detectOS();
  activeRelease = await loadReleaseData();

  if (os === "android") selectedAssetName = "kas-android.apk";
  else if (os === "linux") selectedAssetName = "kas-linux-x64";
  else selectedAssetName = "kas-windows-sac-safe.zip";

  renderOsBanner(os, activeRelease);
  selectPlatformTab(os);
  renderReleaseBindings(activeRelease);
  renderShaVerifier(activeRelease);

  const selectEl = document.getElementById("shaAssetSelect");
  if (selectEl) {
    selectEl.addEventListener("change", () => {
      selectedAssetName = selectEl.value;
      renderShaVerifier(activeRelease);
    });
  }

  const copyBtn = document.getElementById("copyShaCmdBtn");
  const cmdEl = document.getElementById("shaCommandBox");
  if (copyBtn && cmdEl) {
    copyBtn.addEventListener("click", () => {
      void copyText(cmdEl.textContent || "", copyBtn);
    });
  }

  const rerenderOnLang = () => {
    if (!activeRelease) return;
    renderOsBanner(os, activeRelease);
    renderReleaseBindings(activeRelease);
    renderShaVerifier(activeRelease);
  };
  document.addEventListener("kas:langchange", rerenderOnLang);
  document.addEventListener("kas:i18nready", rerenderOnLang);
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", () => void boot(), { once: true });
} else {
  void boot();
}
