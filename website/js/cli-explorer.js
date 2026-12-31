/**
 * Karius Academic System (KAS v1.1.0) — Searchable & Filterable CLI Command Explorer
 */

import { registerDict, getLang } from "./i18n.js";
import { PAGE_DICT } from "../data/i18n-docs.js";

registerDict(PAGE_DICT);

let catalog = null;
let activeCategory = "all";

function matchesQuery(cmd, q) {
  if (!q) return true;
  const needle = q.trim().toLowerCase();
  if (!needle) return true;
  const hay = [
    `kas ${cmd.cmd}`,
    cmd.cmd,
    ...(cmd.aliases || []).map((a) => `kas ${a}`),
    cmd.syntax || "",
    cmd.example || "",
    cmd.desc_vi || "",
    cmd.desc_en || "",
    cmd.category || "",
  ]
    .join(" ")
    .toLowerCase();
  return hay.includes(needle);
}

function renderCategories() {
  const filterWrap = document.getElementById("cliCategoryFilter");
  if (!filterWrap || !catalog) return;
  const lang = getLang();

  filterWrap.replaceChildren();
  const allBtn = document.createElement("button");
  allBtn.type = "button";
  allBtn.className = `cli-filter-btn${activeCategory === "all" ? " is-active" : ""}`;
  allBtn.setAttribute("aria-pressed", activeCategory === "all" ? "true" : "false");
  allBtn.dataset.category = "all";
  allBtn.textContent = lang === "en" ? "All commands" : "Tất cả lệnh";
  allBtn.addEventListener("click", () => {
    activeCategory = "all";
    renderCategories();
    renderCommands();
  });
  filterWrap.appendChild(allBtn);

  for (const cat of catalog.categories || []) {
    const btn = document.createElement("button");
    btn.type = "button";
    const isActive = activeCategory === cat.id;
    btn.className = `cli-filter-btn${isActive ? " is-active" : ""}`;
    btn.setAttribute("aria-pressed", isActive ? "true" : "false");
    btn.dataset.category = cat.id;
    btn.textContent = lang === "en" ? cat.label_en : cat.label_vi;
    btn.addEventListener("click", () => {
      activeCategory = cat.id;
      renderCategories();
      renderCommands();
    });
    filterWrap.appendChild(btn);
  }
}

function renderCommands() {
  const listEl = document.getElementById("cliCommandList");
  const countEl = document.getElementById("cliMatchCount");
  const searchEl = document.getElementById("cliSearchInput");
  if (!listEl || !catalog) return;

  const lang = getLang();
  const query = searchEl ? searchEl.value : "";
  const commands = (catalog.commands || []).filter((c) => {
    if (activeCategory !== "all" && c.category !== activeCategory) return false;
    return matchesQuery(c, query);
  });

  if (countEl) {
    countEl.textContent =
      lang === "en"
        ? `${commands.length} / ${(catalog.commands || []).length} commands`
        : `${commands.length} / ${(catalog.commands || []).length} lệnh`;
  }

  listEl.replaceChildren();

  if (commands.length === 0) {
    const empty = document.createElement("div");
    empty.className = "cli-empty";
    empty.textContent =
      lang === "en"
        ? `No CLI command matched "${query}". Try "vault", "file", "brain", "studio", "experience", or "mcp".`
        : `Không tìm thấy lệnh CLI nào khớp với "${query}". Hãy thử "vault", "file", "brain", "studio", "experience" hoặc "mcp".`;
    listEl.appendChild(empty);
    return;
  }

  for (const item of commands) {
    const card = document.createElement("article");
    card.className = "cli-card";

    const head = document.createElement("div");
    head.className = "cli-card-head";

    const left = document.createElement("div");
    const name = document.createElement("span");
    name.className = "cli-cmd-name";
    name.textContent = `kas ${item.cmd}`;
    left.appendChild(name);

    if (Array.isArray(item.aliases) && item.aliases.length > 0) {
      const al = document.createElement("span");
      al.className = "cli-aliases";
      al.textContent = `(${item.aliases.map((a) => `kas ${a}`).join(", ")})`;
      left.appendChild(al);
    }

    const badge = document.createElement("span");
    badge.className = item.read_only ? "badge badge-teal" : "badge badge-accent";
    badge.textContent = item.read_only
      ? lang === "en"
        ? "Read-only"
        : "Chỉ đọc"
      : lang === "en"
      ? "Action"
      : "Thao tác";
    head.append(left, badge);

    const desc = document.createElement("p");
    desc.className = "cli-desc";
    desc.textContent = lang === "en" ? item.desc_en : item.desc_vi;

    const syntax = document.createElement("div");
    syntax.className = "cli-syntax";
    syntax.textContent = item.syntax;

    const exRow = document.createElement("div");
    exRow.className = "cli-example-row";
    const exCode = document.createElement("code");
    exCode.textContent = item.example;
    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    copyBtn.className = "copy-btn";
    copyBtn.setAttribute("data-copy", item.example);
    copyBtn.textContent = lang === "en" ? "Copy" : "Sao chép";
    exRow.append(exCode, copyBtn);

    card.append(head, desc, syntax, exRow);
    listEl.appendChild(card);
  }
}

async function boot() {
  const listEl = document.getElementById("cliCommandList");
  if (!listEl) return;

  try {
    const resp = await fetch("data/cli-commands.json", { cache: "no-cache" });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    catalog = await resp.json();
  } catch (err) {
    console.error("[KAS CLI Explorer] failed to load cli-commands.json:", err);
    return;
  }

  const searchEl = document.getElementById("cliSearchInput");
  if (searchEl) {
    searchEl.addEventListener("input", renderCommands);
  }

  renderCategories();
  renderCommands();

  const onLang = () => {
    renderCategories();
    renderCommands();
  };
  document.addEventListener("kas:langchange", onLang);
  document.addEventListener("kas:i18nready", onLang);
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", () => void boot(), { once: true });
} else {
  void boot();
}
