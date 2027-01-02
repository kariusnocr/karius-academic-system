/**
 * Karius Academic System (KAS v2.0.2) — MCP 2026-07-28 JSON/TOML Config Generator & Tools Viewer
 */

import { getLang } from "./i18n.js";

let mcpData = null;
let activeClient = "antigravity";

function syncClientTabSelection(tabsWrap, { focusActive = false } = {}) {
  const buttons = Array.from(tabsWrap.querySelectorAll('[role="tab"]'));
  for (const btn of buttons) {
    const isSelected = btn.dataset.mcpClient === activeClient;
    btn.classList.toggle("is-active", isSelected);
    btn.setAttribute("aria-selected", isSelected ? "true" : "false");
    btn.tabIndex = isSelected ? 0 : -1;
    if (isSelected && focusActive) {
      btn.focus();
    }
  }
}

function activateClientTab(tabsWrap, nextKey, { focusActive = true } = {}) {
  activeClient = nextKey;
  syncClientTabSelection(tabsWrap, { focusActive });
  renderClientConfig();
}

function renderClientTabs({ focusActive = false } = {}) {
  const tabsWrap = document.getElementById("mcpClientTabs");
  if (!tabsWrap || !mcpData) return;

  const configs = mcpData.client_configs || {};
  const keys = Object.keys(configs);
  if (keys.length === 0) return;
  if (!configs[activeClient]) activeClient = keys[0];

  const hadFocus =
    focusActive ||
    (typeof document !== "undefined" &&
      document.activeElement instanceof Node &&
      tabsWrap.contains(document.activeElement));

  const existingKeys = Array.from(tabsWrap.querySelectorAll('[role="tab"]')).map(
    (b) => b.dataset.mcpClient || ""
  );
  if (existingKeys.length === keys.length && existingKeys.every((k, i) => k === keys[i])) {
    syncClientTabSelection(tabsWrap, { focusActive: hadFocus });
    return;
  }

  tabsWrap.replaceChildren();
  for (const key of keys) {
    const cfg = configs[key];
    const btn = document.createElement("button");
    btn.type = "button";
    const isSelected = key === activeClient;
    btn.className = `tab-btn${isSelected ? " is-active" : ""}`;
    btn.setAttribute("role", "tab");
    btn.setAttribute("aria-selected", isSelected ? "true" : "false");
    btn.setAttribute("aria-controls", "mcpConfigCode");
    btn.tabIndex = isSelected ? 0 : -1;
    btn.dataset.mcpClient = key;
    btn.textContent = cfg.label || key;
    btn.addEventListener("click", () => {
      activateClientTab(tabsWrap, key, { focusActive: true });
    });
    btn.addEventListener("keydown", (event) => {
      const idx = keys.indexOf(key);
      if (idx === -1) return;
      let nextIdx = -1;
      if (event.key === "ArrowRight") nextIdx = (idx + 1) % keys.length;
      else if (event.key === "ArrowLeft") nextIdx = (idx - 1 + keys.length) % keys.length;
      else if (event.key === "Home") nextIdx = 0;
      else if (event.key === "End") nextIdx = keys.length - 1;
      if (nextIdx !== -1) {
        event.preventDefault();
        activateClientTab(tabsWrap, keys[nextIdx], { focusActive: true });
      }
    });
    tabsWrap.appendChild(btn);
  }

  if (hadFocus) {
    syncClientTabSelection(tabsWrap, { focusActive: true });
  }
}

function renderClientConfig() {
  const codeEl = document.getElementById("mcpConfigCode");
  if (!codeEl || !mcpData) return;
  const entry = mcpData.client_configs?.[activeClient];
  if (!entry) return;
  const langEl = document.getElementById("mcpConfigLang");
  if (langEl) {
    langEl.textContent =
      entry.lang || (entry.raw ? "MCP 2026-07-28 · TOML" : "MCP 2026-07-28 · JSON");
  }
  codeEl.textContent =
    typeof entry.raw === "string"
      ? entry.raw
      : JSON.stringify(entry.config, null, 2);
}

function renderToolsAccordion() {
  const accWrap = document.getElementById("mcpToolsAccordion");
  if (!accWrap || !mcpData) return;

  const lang = getLang();
  accWrap.replaceChildren();

  for (const tool of mcpData.tools || []) {
    const details = document.createElement("details");
    details.className = "accordion-item";

    const summary = document.createElement("summary");
    const left = document.createElement("span");
    const nameCode = document.createElement("code");
    nameCode.textContent = tool.name;
    left.appendChild(nameCode);

    const isReadOnly =
      typeof tool.read_only === "boolean"
        ? tool.read_only
        : Boolean(tool.annotations?.readOnlyHint);
    const tag = document.createElement("span");
    tag.className = "mcp-tool-meta";
    tag.textContent = isReadOnly
      ? lang === "en"
        ? "[read-only]"
        : "[chỉ đọc]"
      : lang === "en"
      ? "[action]"
      : "[thao tác]";
    left.appendChild(tag);
    summary.appendChild(left);

    const body = document.createElement("div");
    body.className = "accordion-body";
    const p = document.createElement("p");
    p.style.margin = "0 0 0.5rem";
    p.style.color = "var(--ink-secondary)";
    p.textContent =
      lang === "en"
        ? tool.desc_en || tool.description
        : tool.desc_vi || tool.description;
    body.appendChild(p);

    if (tool.inputSchema || tool.params) {
      const pre = document.createElement("pre");
      pre.style.margin = "0";
      pre.style.padding = "0.65rem 0.85rem";
      pre.style.borderRadius = "var(--radius-sm)";
      pre.style.background = "var(--code-bg)";
      pre.style.color = "var(--code-ink)";
      pre.style.fontSize = "0.78rem";
      pre.style.overflowX = "auto";
      const code = document.createElement("code");
      code.textContent = JSON.stringify(tool.inputSchema || tool.params, null, 2);
      pre.appendChild(code);
      body.appendChild(pre);
    }

    details.append(summary, body);
    accWrap.appendChild(details);
  }

  const resWrap = document.getElementById("mcpResourcesList");
  if (resWrap) {
    resWrap.replaceChildren();
    const templates = [...(mcpData.resources || []), ...(mcpData.resource_templates || [])];
    for (const tpl of templates) {
      const box = document.createElement("div");
      box.className = "mcp-resource-item";
      const uri = document.createElement("div");
      uri.className = "mcp-resource-uri";
      uri.textContent = tpl.uriTemplate || tpl.uri || "";
      const desc = document.createElement("div");
      desc.className = "mcp-resource-desc";
      desc.textContent =
        lang === "en"
          ? tpl.desc_en || tpl.description || ""
          : tpl.desc_vi || tpl.description || "";
      box.append(uri, desc);
      resWrap.appendChild(box);
    }
  }
}

async function boot() {
  const tabsWrap = document.getElementById("mcpClientTabs");
  if (!tabsWrap) return;

  try {
    const resp = await fetch("data/mcp-tools.json", { cache: "no-cache" });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    mcpData = await resp.json();
  } catch (err) {
    console.error("[KAS MCP] failed to load mcp-tools.json:", err);
    return;
  }

  renderClientTabs();
  renderClientConfig();
  renderToolsAccordion();

  const onLang = () => {
    renderToolsAccordion();
  };
  document.addEventListener("kas:langchange", onLang);
  document.addEventListener("kas:i18nready", onLang);
}

if (typeof document !== "undefined") {
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => void boot(), { once: true });
  } else {
    void boot();
  }
}
