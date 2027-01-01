"use strict";

/* KAS v2.0.0 Read-Only MCP Apps Sidecar Bridge (CSP script-src 'self', zero innerHTML/eval/network). */
(function kasSidecarBridge() {
  const SVG_NS = "http://www.w3.org/2000/svg";

  function byId(id) {
    return document.getElementById(id);
  }

  function el(tag, attrs, text) {
    const node = document.createElement(tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (k) {
        if (k.toLowerCase().indexOf("on") === 0) {
          return;
        }
        const val = attrs[k];
        if (val !== undefined && val !== null) {
          node.setAttribute(k, String(val));
        }
      });
    }
    if (text !== undefined && text !== null) {
      node.textContent = String(text);
    }
    return node;
  }

  function svgEl(tag, attrs, text) {
    const node = document.createElementNS(SVG_NS, tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (k) {
        if (k.toLowerCase().indexOf("on") === 0) {
          return;
        }
        const val = attrs[k];
        if (val !== undefined && val !== null) {
          node.setAttribute(k, String(val));
        }
      });
    }
    if (text !== undefined && text !== null) {
      node.textContent = String(text);
    }
    return node;
  }

  function announce(msg) {
    const live = byId("kas-status-live");
    if (live) {
      live.textContent = String(msg || "");
    }
  }

  function emitHostAction(appId, action, payload) {
    const envelope = {
      jsonrpc: "2.0",
      method: "kas/ui/elicitation",
      params: {
        appId: String(appId || ""),
        action: String(action || ""),
        readOnly: true,
        payload: payload || {},
      },
    };
    if (window.parent && window.parent !== window && typeof window.parent.postMessage === "function") {
      window.parent.postMessage(envelope, "*");
    }
    announce("Sent read-only host request: " + action);
  }

  function readManifest() {
    const tag = byId("kas-app-manifest");
    if (!tag) {
      return { appId: "", sampleData: {} };
    }
    try {
      const parsed = JSON.parse(tag.textContent || "{}");
      return parsed && typeof parsed === "object" ? parsed : { appId: "", sampleData: {} };
    } catch (_err) {
      return { appId: "", sampleData: {} };
    }
  }

  function rebuildSelectOptions(selectEl, defaultLabel, values) {
    if (!selectEl) {
      return;
    }
    const prev = selectEl.value;
    selectEl.replaceChildren();
    selectEl.appendChild(el("option", { value: "" }, defaultLabel));
    values.forEach(function (val) {
      selectEl.appendChild(el("option", { value: val }, val));
    });
    selectEl.value = values.indexOf(prev) !== -1 ? prev : "";
  }

  function renderKgExplorer(state) {
    const data = state.data || {};
    const triples = Array.isArray(data.triples) ? data.triples : [];
    const searchInput = byId("kg-search");
    const relSelect = byId("kg-relation");
    const svg = byId("kg-svg");
    const tbody = byId("kg-triples-body");
    const inspector = byId("kg-inspector-body");
    if (!svg || !tbody || !inspector) {
      return;
    }

    const relations = Array.from(new Set(triples.map(function (t) { return String(t.relation || ""); }).filter(Boolean))).sort();
    rebuildSelectOptions(relSelect, "All relations", relations);

    const query = (searchInput ? searchInput.value : "").trim().toLowerCase();
    const chosenRel = relSelect ? relSelect.value : "";
    const filtered = triples.filter(function (t) {
      const s = String(t.subject || "");
      const r = String(t.relation || "");
      const o = String(t.object || "");
      const relOk = !chosenRel || r === chosenRel;
      const qOk = !query || (s + " " + r + " " + o).toLowerCase().indexOf(query) !== -1;
      return relOk && qOk;
    });

    const nodeMap = {};
    filtered.forEach(function (t) {
      const s = String(t.subject || "");
      const o = String(t.object || "");
      if (s && !nodeMap[s]) {
        nodeMap[s] = { id: s, inDeg: 0, outDeg: 0, triples: [] };
      }
      if (o && !nodeMap[o]) {
        nodeMap[o] = { id: o, inDeg: 0, outDeg: 0, triples: [] };
      }
      if (s) {
        nodeMap[s].outDeg += 1;
        nodeMap[s].triples.push(t);
      }
      if (o) {
        nodeMap[o].inDeg += 1;
        if (o !== s) {
          nodeMap[o].triples.push(t);
        }
      }
    });

    const nodes = Object.keys(nodeMap).sort().map(function (k) { return nodeMap[k]; });
    const cx = 320;
    const cy = 170;
    const radius = Math.max(70, Math.min(130, 45 + nodes.length * 10));
    const coords = {};
    nodes.forEach(function (n, idx) {
      const angle = (2 * Math.PI * idx) / Math.max(1, nodes.length) - Math.PI / 2;
      coords[n.id] = {
        x: Math.round(cx + radius * Math.cos(angle)),
        y: Math.round(cy + radius * Math.sin(angle)),
      };
    });

    svg.replaceChildren();
    filtered.forEach(function (t) {
      const p1 = coords[String(t.subject || "")];
      const p2 = coords[String(t.object || "")];
      if (!p1 || !p2) {
        return;
      }
      svg.appendChild(svgEl("line", { x1: p1.x, y1: p1.y, x2: p2.x, y2: p2.y, class: "kg-edge" }));
      const mx = Math.round((p1.x + p2.x) / 2);
      const my = Math.round((p1.y + p2.y) / 2) - 4;
      svg.appendChild(svgEl("text", { x: mx, y: my, class: "kg-edge-label", "text-anchor": "middle" }, t.relation || ""));
    });

    function showNode(node) {
      state.selectedId = node.id;
      inspector.replaceChildren();
      inspector.appendChild(el("h3", null, node.id));
      inspector.appendChild(el("p", { class: "muted" }, "Outgoing: " + node.outDeg + " | Incoming: " + node.inDeg));
      const list = el("ul", { class: "detail-list" });
      node.triples.forEach(function (t) {
        const conf = t.confidence !== undefined ? " (conf " + Number(t.confidence).toFixed(2) + ")" : "";
        list.appendChild(el("li", null, t.subject + " -> [" + t.relation + "] -> " + t.object + conf));
      });
      inspector.appendChild(list);
      const btn = el("button", { type: "button", class: "action-btn" }, "Request Host Node Context");
      btn.addEventListener("click", function () {
        emitHostAction("kg-explorer", "inspect_node_context", { nodeId: node.id });
      });
      inspector.appendChild(btn);
      announce("Selected graph node: " + node.id);
    }

    nodes.forEach(function (n) {
      const pt = coords[n.id];
      const g = svgEl("g", {
        class: "kg-node" + (state.selectedId === n.id ? " is-selected" : ""),
        tabindex: "0",
        role: "button",
        "aria-label": "Entity " + n.id + ", " + (n.inDeg + n.outDeg) + " edges",
      });
      g.appendChild(svgEl("circle", { cx: pt.x, cy: pt.y, r: 22 }));
      const label = n.id.length > 16 ? n.id.slice(0, 15) + "..." : n.id;
      g.appendChild(svgEl("text", { x: pt.x, y: pt.y + 36, "text-anchor": "middle", class: "kg-node-label" }, label));
      g.addEventListener("click", function () { showNode(n); });
      g.addEventListener("keydown", function (ev) {
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          showNode(n);
        }
      });
      svg.appendChild(g);
    });

    tbody.replaceChildren();
    filtered.forEach(function (t) {
      const tr = el("tr");
      tr.appendChild(el("td", null, t.subject || ""));
      tr.appendChild(el("td", null, t.relation || ""));
      tr.appendChild(el("td", null, t.object || ""));
      tr.appendChild(el("td", null, t.confidence !== undefined ? Number(t.confidence).toFixed(2) : "-"));
      tr.appendChild(el("td", null, t.doc_uid || "-"));
      tbody.appendChild(tr);
    });
    announce("Showing " + filtered.length + " triples across " + nodes.length + " entities.");
  }

  function renderLockedText(container, text) {
    const str = String(text || "");
    const parts = str.split(/(\$\$[^$]+\$\$|\$[^$]+\$)/g);
    parts.forEach(function (part) {
      if (!part) {
        return;
      }
      if ((part.indexOf("$") === 0 && part.lastIndexOf("$") === part.length - 1 && part.length >= 2)) {
        container.appendChild(el("span", { class: "token-lock", title: "Formula locked read-only" }, part));
      } else {
        container.appendChild(document.createTextNode(part));
      }
    });
  }

  function renderBilingualReviewer(state) {
    const data = state.data || {};
    const segments = Array.isArray(data.segments) ? data.segments : [];
    const glossary = Array.isArray(data.glossary) ? data.glossary : [];
    const searchInput = byId("bi-search");
    const statusSelect = byId("bi-status");
    const segBody = byId("bi-segments-body");
    const glBody = byId("bi-glossary-body");
    if (!segBody || !glBody) {
      return;
    }

    const q = (searchInput ? searchInput.value : "").trim().toLowerCase();
    const st = statusSelect ? statusSelect.value : "";
    const filtered = segments.filter(function (seg) {
      const stOk = !st || String(seg.status || "locked_ok") === st;
      const hay = (String(seg.id || "") + " " + String(seg.source || "") + " " + String(seg.target || "")).toLowerCase();
      return stOk && (!q || hay.indexOf(q) !== -1);
    });

    segBody.replaceChildren();
    filtered.forEach(function (seg) {
      const tr = el("tr");
      tr.appendChild(el("td", null, seg.id || "-"));
      const srcTd = el("td");
      renderLockedText(srcTd, seg.source || "");
      tr.appendChild(srcTd);
      const tgtTd = el("td");
      renderLockedText(tgtTd, seg.target || "");
      tr.appendChild(tgtTd);
      const badgeCls = seg.formula_locked === false ? "badge badge-err" : "badge badge-pass";
      const badgeTxt = seg.formula_locked === false ? "Formula drift" : "Locked OK";
      const stTd = el("td");
      stTd.appendChild(el("span", { class: badgeCls }, badgeTxt));
      tr.appendChild(stTd);

      const actTd = el("td");
      const btn = el("button", { type: "button", class: "action-btn" }, "Request Host Edit");
      btn.addEventListener("click", function () {
        emitHostAction("bilingual-reviewer", "request_segment_edit", {
          segmentId: String(seg.id || ""),
          sourceLang: String(data.source_lang || "en"),
          targetLang: String(data.target_lang || "vi"),
        });
      });
      actTd.appendChild(btn);
      tr.appendChild(actTd);
      segBody.appendChild(tr);
    });

    glBody.replaceChildren();
    glossary.forEach(function (g) {
      const tr = el("tr");
      tr.appendChild(el("td", null, g.source || ""));
      tr.appendChild(el("td", null, g.target || ""));
      tr.appendChild(el("td", null, g.locked === false ? "Advisory" : "Locked"));
      glBody.appendChild(tr);
    });
    announce("Showing " + filtered.length + " bilingual segments and " + glossary.length + " locked glossary terms.");
  }

  function renderFormulaQa(state) {
    const data = state.data || {};
    const items = Array.isArray(data.formulas) ? data.formulas : [];
    const searchInput = byId("fq-search");
    const filterSelect = byId("fq-status");
    const tbody = byId("fq-table-body");
    const inspector = byId("fq-inspector-body");
    if (!tbody || !inspector) {
      return;
    }

    const q = (searchInput ? searchInput.value : "").trim().toLowerCase();
    const st = filterSelect ? filterSelect.value : "";
    const filtered = items.filter(function (f) {
      const status = String(f.status || "pass").toLowerCase();
      const hay = (String(f.id || "") + " " + String(f.latex || "") + " " + String(f.si_warning || "")).toLowerCase();
      return (!st || status === st) && (!q || hay.indexOf(q) !== -1);
    });

    function inspectFormula(f) {
      state.selectedId = f.id;
      inspector.replaceChildren();
      inspector.appendChild(el("h3", null, "Formula " + String(f.id || "")));
      inspector.appendChild(el("p", null, "LaTeX: " + String(f.latex || "")));
      inspector.appendChild(el("p", null, "OMML Round-Trip: " + (f.omml_roundtrip ? "PASS" : "CHECK")));
      inspector.appendChild(el("p", null, "NFC Safe: " + (f.nfc_safe !== false ? "YES" : "NO")));
      inspector.appendChild(el("p", null, "SI Units / Notes: " + String(f.si_warning || "No dimensional warnings.")));
      const btn = el("button", { type: "button", class: "action-btn" }, "Request Host Re-Validation");
      btn.addEventListener("click", function () {
        emitHostAction("formula-qa", "revalidate_formula", { formulaId: String(f.id || ""), latex: String(f.latex || "") });
      });
      inspector.appendChild(btn);
      announce("Inspecting formula " + String(f.id || ""));
    }

    tbody.replaceChildren();
    filtered.forEach(function (f) {
      const tr = el("tr", { tabindex: "0", class: "clickable-row" });
      tr.appendChild(el("td", null, f.id || "-"));
      tr.appendChild(el("td", { class: "mono" }, f.latex || ""));
      tr.appendChild(el("td", null, f.omml_roundtrip ? "PASS" : "FAIL"));
      tr.appendChild(el("td", null, f.nfc_safe !== false ? "NFC" : "DRIFT"));
      const stVal = String(f.status || "pass").toLowerCase();
      const cls = stVal === "error" ? "badge badge-err" : (stVal === "warning" ? "badge badge-warn" : "badge badge-pass");
      const tdSt = el("td");
      tdSt.appendChild(el("span", { class: cls }, stVal.toUpperCase()));
      tr.appendChild(tdSt);
      tr.appendChild(el("td", null, f.si_warning || "OK"));
      tr.addEventListener("click", function () { inspectFormula(f); });
      tr.addEventListener("keydown", function (ev) {
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          inspectFormula(f);
        }
      });
      tbody.appendChild(tr);
    });
    announce("Displaying " + filtered.length + " scientific formulas.");
  }

  function renderVaultTable(state) {
    const data = state.data || {};
    const rows = Array.isArray(data.documents) ? data.documents : [];
    const searchInput = byId("vt-search");
    const langSelect = byId("vt-lang");
    const formulaOnly = byId("vt-formulas-only");
    const tbody = byId("vt-table-body");
    const inspector = byId("vt-inspector-body");
    if (!tbody || !inspector) {
      return;
    }

    const langs = Array.from(new Set(rows.map(function (r) { return String(r.lang || ""); }).filter(Boolean))).sort();
    rebuildSelectOptions(langSelect, "All languages", langs);

    const q = (searchInput ? searchInput.value : "").trim().toLowerCase();
    const lg = langSelect ? langSelect.value : "";
    const onlyF = Boolean(formulaOnly && formulaOnly.checked);
    const sortKey = state.sortKey || "name";
    const sortDir = state.sortDir === "desc" ? -1 : 1;

    const filtered = rows.filter(function (r) {
      const tags = Array.isArray(r.tags) ? r.tags.join(" ") : "";
      const hay = (String(r.name || "") + " " + String(r.doc_uid || "") + " " + tags).toLowerCase();
      return (!lg || String(r.lang || "") === lg) && (!onlyF || Boolean(r.has_formulas)) && (!q || hay.indexOf(q) !== -1);
    }).sort(function (a, b) {
      const av = String(a[sortKey] || "").toLowerCase();
      const bv = String(b[sortKey] || "").toLowerCase();
      return av < bv ? -sortDir : (av > bv ? sortDir : 0);
    });

    function inspectDoc(doc) {
      state.selectedId = doc.doc_uid;
      inspector.replaceChildren();
      inspector.appendChild(el("h3", null, String(doc.name || doc.doc_uid || "")));
      inspector.appendChild(el("p", null, "doc_uid: " + String(doc.doc_uid || "-")));
      inspector.appendChild(el("p", null, "RO-Crate Profile: " + String(doc.rocrate_profile || "RO-Crate 1.1")));
      inspector.appendChild(el("p", null, "SHA-256: " + String(doc.sha256 || "unverified")));
      inspector.appendChild(el("p", null, "Tags: " + (Array.isArray(doc.tags) ? doc.tags.join(", ") : "-")));
      const btn = el("button", { type: "button", class: "action-btn" }, "Request Host Document Preview");
      btn.addEventListener("click", function () {
        emitHostAction("vault-table", "read_document_chunks", { doc_uid: String(doc.doc_uid || "") });
      });
      inspector.appendChild(btn);
      announce("Inspecting provenance for " + String(doc.name || doc.doc_uid || ""));
    }

    tbody.replaceChildren();
    filtered.forEach(function (doc) {
      const tr = el("tr", { tabindex: "0", class: "clickable-row" });
      tr.appendChild(el("td", null, doc.name || ""));
      tr.appendChild(el("td", null, doc.lang || "-"));
      tr.appendChild(el("td", null, doc.format || "-"));
      tr.appendChild(el("td", null, doc.has_formulas ? "Yes" : "No"));
      tr.appendChild(el("td", null, Array.isArray(doc.tags) ? doc.tags.join(", ") : ""));
      tr.appendChild(el("td", null, doc.modified || "-"));
      tr.addEventListener("click", function () { inspectDoc(doc); });
      tr.addEventListener("keydown", function (ev) {
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          inspectDoc(doc);
        }
      });
      tbody.appendChild(tr);
    });
    announce("Showing " + filtered.length + " vault documents.");
  }

  document.addEventListener("DOMContentLoaded", function () {
    const manifest = readManifest();
    const state = {
      appId: String(manifest.appId || ""),
      data: manifest.sampleData || {},
      selectedId: "",
      sortKey: "name",
      sortDir: "asc",
    };

    const renderers = {
      "kg-explorer": renderKgExplorer,
      "bilingual-reviewer": renderBilingualReviewer,
      "formula-qa": renderFormulaQa,
      "vault-table": renderVaultTable,
    };

    function render() {
      const fn = renderers[state.appId];
      if (typeof fn === "function") {
        fn(state);
      }
    }

    document.querySelectorAll("[data-kas-filter]").forEach(function (ctrl) {
      const evName = ctrl.tagName === "INPUT" && ctrl.type !== "checkbox" ? "input" : "change";
      ctrl.addEventListener(evName, render);
    });

    document.querySelectorAll("th[data-sort-key]").forEach(function (th) {
      th.addEventListener("click", function () {
        const key = th.getAttribute("data-sort-key") || "name";
        if (state.sortKey === key) {
          state.sortDir = state.sortDir === "asc" ? "desc" : "asc";
        } else {
          state.sortKey = key;
          state.sortDir = "asc";
        }
        document.querySelectorAll("th[data-sort-key]").forEach(function (h) {
          h.setAttribute("aria-sort", h === th ? (state.sortDir === "asc" ? "ascending" : "descending") : "none");
        });
        render();
      });
    });

    document.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape") {
        state.selectedId = "";
        announce("Selection cleared.");
        render();
      }
    });

    window.addEventListener("message", function (event) {
      if (event.source !== window.parent) {
        return;
      }
      const msg = event && event.data;
      if (!msg || typeof msg !== "object") {
        return;
      }
      if (msg.type === "kas:render" && msg.data && typeof msg.data === "object") {
        state.data = msg.data;
        render();
      } else if (msg.params && msg.params.data && typeof msg.params.data === "object") {
        state.data = msg.params.data;
        render();
      } else if (msg._meta && msg._meta.ui && msg._meta.ui.data && typeof msg._meta.ui.data === "object") {
        state.data = msg._meta.ui.data;
        render();
      }
    });

    render();
  });
})();
