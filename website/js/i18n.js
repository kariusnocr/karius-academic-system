/**
 * Karius Academic System (KAS v2.4.0) — Bilingual VI / EN Runtime Engine
 * Default language: "vi" (Vietnamese). Supports "vi" and "en" with modular dictionaries.
 */

import { COMMON_DICT } from "../data/i18n-common.js";

export const LANG_STORAGE_KEY = "kas_site_lang";

const VALID_LANGS = new Set(["vi", "en"]);
const dicts = {
  vi: {},
  en: {},
};
const listeners = new Set();

let currentLang = "vi";
let initialized = false;
let readyDispatched = false;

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
    // Ignore private browsing or quota errors.
  }
}

function normalizeLang(lang) {
  if (typeof lang !== "string") return "vi";
  const lower = lang.trim().toLowerCase();
  return VALID_LANGS.has(lower) ? lower : "vi";
}

function hasKey(lang, key) {
  return Object.prototype.hasOwnProperty.call(dicts[lang], key);
}

export function getLang() {
  return currentLang;
}

export function t(key, fallback) {
  if (!key || typeof key !== "string") {
    return fallback !== undefined ? fallback : "";
  }
  if (hasKey(currentLang, key)) {
    return dicts[currentLang][key];
  }
  if (hasKey("vi", key)) {
    return dicts.vi[key];
  }
  if (hasKey("en", key)) {
    return dicts.en[key];
  }
  return fallback !== undefined ? fallback : key;
}

function resolveOptional(key) {
  if (!key || typeof key !== "string") return null;
  if (hasKey(currentLang, key)) return dicts[currentLang][key];
  if (hasKey("vi", key)) return dicts.vi[key];
  if (hasKey("en", key)) return dicts.en[key];
  return null;
}

function updateDocumentMeta() {
  if (typeof document === "undefined") return;

  document.documentElement.lang = currentLang;

  const pageMeta = document.querySelector('meta[name="kas-page"]');
  const pageName = pageMeta ? pageMeta.getAttribute("content")?.trim() : "";

  const titleEl = document.querySelector("title");
  const titleKey =
    document.documentElement.getAttribute("data-i18n-title") ||
    titleEl?.getAttribute("data-i18n-title") ||
    (pageName ? `meta.${pageName}.title` : "");

  if (titleKey) {
    const translatedTitle = resolveOptional(titleKey);
    if (translatedTitle !== null) {
      document.title = translatedTitle;
    }
  }

  const descMeta = document.querySelector('meta[name="description"]');
  const descKey =
    document.documentElement.getAttribute("data-i18n-desc") ||
    descMeta?.getAttribute("data-i18n-desc") ||
    (pageName ? `meta.${pageName}.description` : "");

  if (descMeta && descKey) {
    const translatedDesc = resolveOptional(descKey);
    if (translatedDesc !== null) {
      descMeta.setAttribute("content", translatedDesc);
    }
  }
}

function syncLangButton() {
  if (typeof document === "undefined") return;
  const btn = document.getElementById("langToggleBtn");
  if (!btn) return;

  btn.setAttribute("data-lang", currentLang);
  btn.setAttribute("aria-label", t("a11y.toggleLang", "Switch language"));

  const codeSlot = btn.querySelector("[data-lang-code]");
  if (codeSlot) {
    codeSlot.textContent = currentLang.toUpperCase();
  } else {
    btn.textContent = currentLang.toUpperCase();
  }
}

export function applyTranslations(root = typeof document !== "undefined" ? document : null) {
  if (typeof document === "undefined" || !root) return;

  if (root === document) {
    updateDocumentMeta();
  }

  const textNodes = root.querySelectorAll("[data-i18n]");
  for (const el of textNodes) {
    const key = el.getAttribute("data-i18n")?.trim();
    if (!key) continue;
    const translated = resolveOptional(key);
    if (translated !== null) {
      el.textContent = translated;
    }
  }

  const attrNodes = root.querySelectorAll("[data-i18n-attr]");
  for (const el of attrNodes) {
    const spec = el.getAttribute("data-i18n-attr");
    if (!spec) continue;
    const pairs = spec.split(/[|,]/);
    for (const rawPair of pairs) {
      const pair = rawPair.trim();
      if (!pair) continue;
      const sepIdx = pair.indexOf(":");
      if (sepIdx <= 0) continue;
      const attrName = pair.slice(0, sepIdx).trim();
      const key = pair.slice(sepIdx + 1).trim();
      if (!attrName || !key) continue;
      const translated = resolveOptional(key);
      if (translated !== null) {
        el.setAttribute(attrName, translated);
      }
    }
  }

  if (root === document) {
    syncLangButton();
  }
}

export function registerDict(dict) {
  if (!dict || typeof dict !== "object") return;
  if (dict.vi && typeof dict.vi === "object") {
    Object.assign(dicts.vi, dict.vi);
  }
  if (dict.en && typeof dict.en === "object") {
    Object.assign(dicts.en, dict.en);
  }
  if (typeof document !== "undefined" && document.readyState !== "loading") {
    applyTranslations(document);
  }
}

export function onChange(callback) {
  if (typeof callback !== "function") {
    return () => {};
  }
  listeners.add(callback);
  return () => {
    listeners.delete(callback);
  };
}

export function setLang(lang, options = {}) {
  const { persist = true, silent = false, force = false } = options;
  const previousLang = currentLang;
  const normalized = normalizeLang(lang);
  currentLang = normalized;

  if (persist && typeof window !== "undefined") {
    safeWriteStorage(LANG_STORAGE_KEY, normalized);
  }

  if (typeof document !== "undefined") {
    applyTranslations(document);
  }

  if (!silent && (normalized !== previousLang || force === true)) {
    for (const cb of listeners) {
      try {
        cb(normalized);
      } catch (err) {
        console.error("[KAS i18n] onChange listener error:", err);
      }
    }

    if (typeof document !== "undefined") {
      document.dispatchEvent(
        new CustomEvent("kas:langchange", {
          bubbles: true,
          detail: { lang: normalized },
        })
      );
    }
  }

  return normalized;
}

export function toggleLang() {
  return setLang(currentLang === "vi" ? "en" : "vi", { persist: true });
}

function bindControls() {
  if (typeof document === "undefined") return;
  const btn = document.getElementById("langToggleBtn");
  if (btn && btn.dataset.kasLangBound !== "1") {
    btn.dataset.kasLangBound = "1";
    btn.addEventListener("click", () => {
      toggleLang();
    });
  }
  applyTranslations(document);
  if (!readyDispatched) {
    readyDispatched = true;
    document.dispatchEvent(
      new CustomEvent("kas:i18nready", {
        bubbles: true,
        detail: { lang: currentLang },
      })
    );
  }
}

export function initI18n() {
  if (typeof window === "undefined" || typeof document === "undefined") {
    return currentLang;
  }

  if (!initialized) {
    initialized = true;
    const saved = safeReadStorage(LANG_STORAGE_KEY);
    currentLang = normalizeLang(saved);
    document.documentElement.lang = currentLang;
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bindControls, { once: true });
  } else {
    bindControls();
  }

  return currentLang;
}

// Auto-register shared dictionary immediately on module load.
registerDict(COMMON_DICT);

const KASI18nAPI = {
  LANG_STORAGE_KEY,
  getLang,
  setLang,
  toggleLang,
  t,
  registerDict,
  applyTranslations,
  onChange,
  initI18n,
};

if (typeof window !== "undefined") {
  window.KASI18n = KASI18nAPI;
  initI18n();
}
