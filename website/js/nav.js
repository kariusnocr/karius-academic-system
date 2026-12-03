/**
 * Karius Academic System (KAS v2.9.0) — Navigation, Copy-to-Clipboard & Accessible UI Utilities
 */

let navInitialized = false;
let copyDelegationAttached = false;

function translate(key, fallback) {
  if (typeof window !== "undefined" && window.KASI18n && typeof window.KASI18n.t === "function") {
    return window.KASI18n.t(key, fallback);
  }
  return fallback;
}

/* --------------------------------------------------------------------------
   1. Accessible Live-Region Toast Manager
   -------------------------------------------------------------------------- */
function getOrCreateToastRegion() {
  if (typeof document === "undefined") return null;
  let region = document.querySelector(".toast-region");
  if (!region) {
    region = document.createElement("div");
    region.className = "toast-region toast-stack";
    region.setAttribute("role", "status");
    region.setAttribute("aria-live", "polite");
    region.setAttribute("aria-atomic", "true");
    document.body.appendChild(region);
  }
  return region;
}

export function showToast(message, type = "info", durationMs = 2600) {
  const region = getOrCreateToastRegion();
  if (!region) return null;

  const toast = document.createElement("div");
  const safeType = ["info", "ok", "warn", "err"].includes(type) ? type : "info";
  toast.className = safeType === "info" ? "toast" : `toast toast-${safeType}`;
  toast.textContent = String(message ?? "");
  region.appendChild(toast);

  const dismissDelay = Math.max(800, Number(durationMs) || 2600);
  window.setTimeout(() => {
    toast.classList.add("is-leaving");
    window.setTimeout(() => {
      toast.remove();
    }, 240);
  }, dismissDelay);

  return toast;
}

/* --------------------------------------------------------------------------
   2. 1-Click Copy-to-Clipboard with Legacy Fallback
   -------------------------------------------------------------------------- */
function fallbackCopyWithTextarea(text) {
  const prevActive = document.activeElement;
  const ta = document.createElement("textarea");
  ta.value = text;
  ta.setAttribute("readonly", "");
  ta.style.position = "fixed";
  ta.style.top = "-9999px";
  ta.style.left = "-9999px";
  ta.style.opacity = "0";
  document.body.appendChild(ta);

  const selection = document.getSelection();
  const prevRange = selection && selection.rangeCount > 0 ? selection.getRangeAt(0) : null;

  let copied = false;
  try {
    ta.focus({ preventScroll: true });
    ta.select();
    copied = document.execCommand("copy");
  } catch {
    copied = false;
  } finally {
    if (ta.parentNode) {
      ta.parentNode.removeChild(ta);
    }
    if (prevRange && selection) {
      selection.removeAllRanges();
      selection.addRange(prevRange);
    }
    if (prevActive && typeof prevActive.focus === "function") {
      try {
        prevActive.focus({ preventScroll: true });
      } catch {
        // Ignore if the previously focused element is no longer focusable.
      }
    }
  }

  return copied;
}

function flashCopyButtonState(triggerBtn) {
  if (!triggerBtn) return;

  const labelSlot = triggerBtn.querySelector("[data-copy-label]");
  const labelTarget = labelSlot || (triggerBtn.childElementCount === 0 ? triggerBtn : null);

  if (!triggerBtn.classList.contains("is-copied")) {
    const rawOriginal = labelTarget ? (labelTarget.textContent || "").trim() : "";
    if (rawOriginal) {
      triggerBtn.dataset.kasCopyOriginalLabel = rawOriginal;
    }
  }

  const customI18nKey = (
    labelSlot?.getAttribute("data-i18n") ||
    triggerBtn.getAttribute("data-i18n") ||
    ""
  ).trim();

  const existingTimer = Number(triggerBtn.dataset.kasCopyTimer || "0");
  if (existingTimer) {
    window.clearTimeout(existingTimer);
  }

  triggerBtn.classList.add("is-copied");
  const copiedLabel = translate("action.copied", "Copied");

  if (labelTarget) {
    labelTarget.textContent = copiedLabel;
  }

  const timerId = window.setTimeout(() => {
    triggerBtn.classList.remove("is-copied");
    const fallbackLabel =
      triggerBtn.dataset.kasCopyOriginalLabel || translate("action.copy", "Copy");
    const restoredLabel = customI18nKey
      ? translate(customI18nKey, fallbackLabel)
      : fallbackLabel;
    if (labelTarget) {
      labelTarget.textContent = restoredLabel;
    }
    delete triggerBtn.dataset.kasCopyTimer;
  }, 1800);

  triggerBtn.dataset.kasCopyTimer = String(timerId);
}

export async function copyText(text, triggerBtn = null) {
  const payload = String(text ?? "");
  let succeeded = false;

  if (
    typeof navigator !== "undefined" &&
    navigator.clipboard &&
    typeof navigator.clipboard.writeText === "function"
  ) {
    try {
      await navigator.clipboard.writeText(payload);
      succeeded = true;
    } catch {
      succeeded = fallbackCopyWithTextarea(payload);
    }
  } else if (typeof document !== "undefined") {
    succeeded = fallbackCopyWithTextarea(payload);
  }

  if (succeeded) {
    flashCopyButtonState(triggerBtn);
    showToast(translate("toast.copied", "Copied to clipboard."), "ok");
  } else {
    showToast(
      translate(
        "toast.copyFailed",
        "Unable to copy automatically. Please select and copy manually."
      ),
      "err"
    );
  }

  return succeeded;
}

function resolveCopyPayload(trigger) {
  if (trigger.hasAttribute("data-copy")) {
    return trigger.getAttribute("data-copy") ?? "";
  }

  const targetSelector = trigger.getAttribute("data-copy-target")?.trim();
  if (!targetSelector) return null;

  let targetEl = null;
  try {
    targetEl = document.querySelector(targetSelector);
  } catch {
    targetEl = null;
  }

  if (!targetEl) {
    const normalizedId = targetSelector.startsWith("#")
      ? targetSelector.slice(1)
      : targetSelector;
    targetEl = document.getElementById(normalizedId);
  }

  if (!targetEl) return null;

  if (
    targetEl instanceof HTMLInputElement ||
    targetEl instanceof HTMLTextAreaElement
  ) {
    return targetEl.value;
  }
  return (targetEl.textContent || "").trim();
}

export function initCopyButtons() {
  if (typeof document === "undefined" || copyDelegationAttached) return;
  copyDelegationAttached = true;

  document.addEventListener("click", (event) => {
    const target = event.target;
    if (!(target instanceof Element)) return;
    const trigger = target.closest("[data-copy], [data-copy-target]");
    if (!trigger) return;

    const payload = resolveCopyPayload(trigger);
    if (payload === null) return;

    event.preventDefault();
    void copyText(payload, trigger);
  });
}

/* --------------------------------------------------------------------------
   3. Generic Accessible Tabs Helper ([data-tabs])
   -------------------------------------------------------------------------- */
export function initTabs(root = typeof document !== "undefined" ? document : null) {
  if (typeof document === "undefined" || !root) return;

  const containers = root.querySelectorAll("[data-tabs]");
  for (const container of containers) {
    if (container.dataset.kasTabsBound === "1") continue;
    container.dataset.kasTabsBound = "1";

    const tabs = Array.from(container.querySelectorAll('[role="tab"]'));
    if (tabs.length === 0) continue;

    const activateTab = (nextTab, focusTab = false) => {
      const targetPanelId = nextTab.getAttribute("aria-controls");
      for (const tab of tabs) {
        const isSelected = tab === nextTab;
        tab.setAttribute("aria-selected", isSelected ? "true" : "false");
        tab.tabIndex = isSelected ? 0 : -1;
        tab.classList.toggle("is-active", isSelected);

        const panelId = tab.getAttribute("aria-controls");
        const panel = panelId ? document.getElementById(panelId) : null;
        if (panel) {
          panel.hidden = !isSelected;
        }
      }

      if (focusTab) {
        nextTab.focus();
      }

      container.dispatchEvent(
        new CustomEvent("kas:tabchange", {
          bubbles: true,
          detail: { tabId: nextTab.id || null, panelId: targetPanelId || null },
        })
      );
    };

    for (const tab of tabs) {
      tab.addEventListener("click", () => activateTab(tab, false));
      tab.addEventListener("keydown", (event) => {
        const idx = tabs.indexOf(tab);
        if (idx === -1) return;
        let nextIdx = -1;
        if (event.key === "ArrowRight") nextIdx = (idx + 1) % tabs.length;
        else if (event.key === "ArrowLeft")
          nextIdx = (idx - 1 + tabs.length) % tabs.length;
        else if (event.key === "Home") nextIdx = 0;
        else if (event.key === "End") nextIdx = tabs.length - 1;

        if (nextIdx !== -1) {
          event.preventDefault();
          activateTab(tabs[nextIdx], true);
        }
      });
    }
  }
}

/* --------------------------------------------------------------------------
   4. Active Navigation Link Highlighting & Sticky Header Scroll State
   -------------------------------------------------------------------------- */
function extractStemFromHref(href) {
  const noQuery = (href || "").split("?")[0].split("#")[0];
  if (!noQuery || noQuery.endsWith("/")) {
    return "index";
  }
  const segments = noQuery.split("/").filter(Boolean);
  const last = segments.length > 0 ? segments[segments.length - 1].toLowerCase() : "";
  if (!last || last === "." || last === ".." || last === "index" || last === "index.html") {
    return "index";
  }
  if (last.endsWith(".html")) {
    return last.slice(0, -5);
  }
  return last;
}

function normalizePageKey(pathLike, knownStems = null) {
  const clean = (pathLike || "/").split("?")[0].split("#")[0].replace(/\/+$/, "");
  const segments = clean.split("/").filter(Boolean);
  const last = segments.length > 0 ? segments[segments.length - 1].toLowerCase() : "";
  if (!last || last === "." || last === ".." || last === "index" || last === "index.html") {
    return "index.html";
  }
  if (last.endsWith(".html")) {
    return last;
  }
  if (knownStems && knownStems.has(last)) {
    return `${last}.html`;
  }
  return "index.html";
}

function highlightActiveNav() {
  const nav = document.getElementById("primaryNav");
  if (!nav) return;

  const links = Array.from(nav.querySelectorAll("a.nav-link[href]"));
  const knownStems = new Set(["index"]);

  for (const link of links) {
    const rawHref = (link.getAttribute("href") || "").trim();
    if (
      !rawHref ||
      rawHref.startsWith("#") ||
      rawHref.startsWith("http://") ||
      rawHref.startsWith("https://") ||
      rawHref.startsWith("mailto:")
    ) {
      continue;
    }
    knownStems.add(extractStemFromHref(rawHref));
  }

  const currentPage = normalizePageKey(window.location.pathname, knownStems);

  for (const link of links) {
    const rawHref = (link.getAttribute("href") || "").trim();
    if (
      !rawHref ||
      rawHref.startsWith("#") ||
      rawHref.startsWith("http://") ||
      rawHref.startsWith("https://") ||
      rawHref.startsWith("mailto:")
    ) {
      continue;
    }

    const linkPage = normalizePageKey(rawHref, knownStems);
    const isMatch = linkPage === currentPage;

    if (isMatch) {
      link.setAttribute("aria-current", "page");
      link.classList.add("is-active");
    } else {
      link.removeAttribute("aria-current");
      link.classList.remove("is-active");
    }
  }
}

function setupStickyHeaderState() {
  const header = document.querySelector(".site-header");
  if (!header) return;

  const syncScroll = () => {
    header.classList.toggle("is-scrolled", window.scrollY > 8);
  };

  syncScroll();
  window.addEventListener("scroll", syncScroll, { passive: true });
}

/* --------------------------------------------------------------------------
   5. Responsive Mobile Drawer (#mobileNavToggle <-> #primaryNav)
   -------------------------------------------------------------------------- */
function setupMobileDrawer() {
  const toggleBtn = document.getElementById("mobileNavToggle");
  const nav = document.getElementById("primaryNav");
  if (!toggleBtn || !nav) return;

  let backdrop = document.querySelector(".nav-backdrop");
  if (!backdrop) {
    backdrop = document.createElement("div");
    backdrop.className = "nav-backdrop";
    backdrop.setAttribute("aria-hidden", "true");
    document.body.appendChild(backdrop);
  }

  const syncToggleLabel = (isOpen) => {
    toggleBtn.setAttribute("aria-expanded", isOpen ? "true" : "false");
    const labelKey = isOpen ? "a11y.closeMenu" : "a11y.openMenu";
    toggleBtn.setAttribute("data-i18n-attr", `aria-label:${labelKey}`);
    toggleBtn.setAttribute(
      "aria-label",
      isOpen
        ? translate(labelKey, "Close navigation menu")
        : translate(labelKey, "Open navigation menu")
    );
  };

  const setOpen = (nextOpen, { restoreFocus = false } = {}) => {
    const open = Boolean(nextOpen);
    nav.classList.toggle("is-open", open);
    nav.dataset.open = open ? "true" : "false";
    backdrop.classList.toggle("is-open", open);
    syncToggleLabel(open);

    if (!open && restoreFocus) {
      toggleBtn.focus();
    }
  };

  setOpen(false);

  toggleBtn.addEventListener("click", (event) => {
    event.stopPropagation();
    const currentlyOpen = nav.dataset.open === "true" || nav.classList.contains("is-open");
    setOpen(!currentlyOpen);
  });

  backdrop.addEventListener("click", () => {
    if (nav.dataset.open === "true") {
      setOpen(false);
    }
  });

  nav.addEventListener("click", (event) => {
    const target = event.target;
    if (target instanceof Element && target.closest(".nav-link")) {
      setOpen(false);
    }
  });

  document.addEventListener("click", (event) => {
    if (nav.dataset.open !== "true") return;
    const target = event.target;
    if (!(target instanceof Node)) return;
    if (!nav.contains(target) && !toggleBtn.contains(target)) {
      setOpen(false);
    }
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && nav.dataset.open === "true") {
      event.preventDefault();
      setOpen(false, { restoreFocus: true });
    }
  });

  const onLangSync = () => {
    syncToggleLabel(nav.dataset.open === "true");
  };
  document.addEventListener("kas:langchange", onLangSync);
  document.addEventListener("kas:i18nready", onLangSync);

  window.addEventListener("resize", () => {
    if (window.innerWidth > 860 && nav.dataset.open === "true") {
      setOpen(false);
    }
  });
}

/* --------------------------------------------------------------------------
   6. Module Initialization & Exports
   -------------------------------------------------------------------------- */
function runInit() {
  if (navInitialized) return;
  navInitialized = true;

  highlightActiveNav();
  setupStickyHeaderState();
  setupMobileDrawer();
  initCopyButtons();
  initTabs(document);
}

export function initNav() {
  if (typeof window === "undefined" || typeof document === "undefined") return;

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", runInit, { once: true });
  } else {
    runInit();
  }
}

const KASNavAPI = {
  initNav,
  copyText,
  showToast,
  initCopyButtons,
  initTabs,
};

if (typeof window !== "undefined") {
  window.KASNav = KASNavAPI;
  initNav();
}
