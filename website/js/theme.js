/**
 * Karius Academic System (KAS v2.4.0) — Dual-Theme Controller
 * Default: Archival Paper ("light"). Alternate: Obsidian Ink ("dark").
 * Strictly defaults to "light" on first visit (never auto-switches from prefers-color-scheme).
 */

export const THEME_STORAGE_KEY = "kas_site_theme";

const VALID_THEMES = new Set(["light", "dark"]);
const THEME_COLORS = {
  light: "#f6f5f1",
  dark: "#0c0e12",
};

let currentTheme = "light";
let initialized = false;
let langListenerAttached = false;

function safeReadStorage(key) {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function safeWriteStorage(key, value) {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    // Ignore quota or private-mode storage errors.
  }
}

function normalizeTheme(value) {
  return VALID_THEMES.has(value) ? value : "light";
}

function translate(key, fallback) {
  if (typeof window !== "undefined" && window.KASI18n && typeof window.KASI18n.t === "function") {
    return window.KASI18n.t(key, fallback);
  }
  return fallback;
}

function syncThemeButton(theme) {
  if (typeof document === "undefined") return;
  const btn = document.getElementById("themeToggleBtn");
  if (!btn) return;

  const isDark = theme === "dark";
  btn.setAttribute("aria-pressed", isDark ? "true" : "false");
  btn.dataset.themeState = theme;

  const labelKey = isDark ? "a11y.themeToLight" : "a11y.themeToDark";
  const label = isDark
    ? translate(labelKey, "Switch to light theme (Archival Paper)")
    : translate(labelKey, "Switch to dark theme (Obsidian Ink)");
  btn.setAttribute("data-i18n-attr", `aria-label:${labelKey}|title:${labelKey}`);
  btn.setAttribute("aria-label", label);
  btn.setAttribute("title", label);

  const textSlot = btn.querySelector("[data-theme-label]");
  if (textSlot) {
    const textKey = isDark ? "theme.dark" : "theme.light";
    textSlot.setAttribute("data-i18n", textKey);
    textSlot.textContent = isDark
      ? translate(textKey, "Dark")
      : translate(textKey, "Light");
  }
}

function syncThemeColorMeta(theme) {
  if (typeof document === "undefined") return;
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) {
    meta.setAttribute("content", THEME_COLORS[theme] || THEME_COLORS.light);
  }
}

export function getTheme() {
  return currentTheme;
}

export function setTheme(theme, options = {}) {
  const { persist = true, silent = false } = options;
  const normalized = normalizeTheme(theme);
  currentTheme = normalized;

  if (typeof document !== "undefined") {
    document.documentElement.dataset.theme = normalized;
    syncThemeColorMeta(normalized);
    syncThemeButton(normalized);
  }

  if (persist && typeof window !== "undefined") {
    safeWriteStorage(THEME_STORAGE_KEY, normalized);
  }

  if (!silent && typeof document !== "undefined") {
    document.dispatchEvent(
      new CustomEvent("kas:themechange", {
        bubbles: true,
        detail: { theme: normalized },
      })
    );
  }

  return normalized;
}

export function toggleTheme() {
  return setTheme(currentTheme === "dark" ? "light" : "dark", { persist: true });
}

function bindControls() {
  if (typeof document === "undefined") return;

  const btn = document.getElementById("themeToggleBtn");
  if (btn && btn.dataset.kasThemeBound !== "1") {
    btn.dataset.kasThemeBound = "1";
    btn.addEventListener("click", () => {
      toggleTheme();
    });
  }

  syncThemeButton(currentTheme);

  if (!langListenerAttached) {
    langListenerAttached = true;
    const onLangSync = () => {
      syncThemeButton(currentTheme);
    };
    document.addEventListener("kas:langchange", onLangSync);
    document.addEventListener("kas:i18nready", onLangSync);
  }
}

export function initTheme() {
  if (typeof window === "undefined" || typeof document === "undefined") {
    return currentTheme;
  }

  if (!initialized) {
    initialized = true;
    const saved = safeReadStorage(THEME_STORAGE_KEY);
    const initial = normalizeTheme(saved);
    setTheme(initial, { persist: false, silent: true });
  } else {
    syncThemeButton(currentTheme);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bindControls, { once: true });
  } else {
    bindControls();
  }

  return currentTheme;
}

const KASThemeAPI = {
  THEME_STORAGE_KEY,
  getTheme,
  setTheme,
  toggleTheme,
  initTheme,
};

if (typeof window !== "undefined") {
  window.KASTheme = KASThemeAPI;
  initTheme();
}
