// KAS v2.8.0 — KAS File Studio:
// Công cụ Đọc & Chỉnh sửa Tệp Toàn diện Đa định dạng (Multi-Tab):
// - Văn bản / Markdown / Mã nguồn (số dòng, xem trước Markdown + [[Wikilinks]], Find & Replace Regex, Diff)
// - Dữ liệu có cấu trúc (JSON / .canvas / YAML / XML / INI / Python AST: kiểm cú pháp & định dạng)
// - Bảng tính (CSV / TSV / XLSX nhiều sheet: lưới ô tương tác, thêm hàng/cột, lọc, lưu trực tiếp)
// - Tài liệu Word (.docx): đọc & chỉnh sửa Markdown có cấu trúc, xuất lại .docx chuẩn OOXML
// - Đọc sách & tài liệu phân trang (PDF + mục lục + xem gốc, EPUB theo chương, PPTX theo slide)
// - Ảnh (zoom/xoay), Audio/Video, duyệt tệp trong ZIP/TAR & Hex Dump nhị phân
// - Lịch sử phiên bản (Snapshots) + Khôi phục 1 chạm + Chuyển đổi định dạng

const esc = (s) =>
  String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

function toast(msg, type = 'info', ttl = 3200) {
  if (typeof globalThis.showToast === 'function') globalThis.showToast(msg, type, ttl);
}

async function api(url, opts) {
  if (typeof globalThis.apiFetch === 'function') return globalThis.apiFetch(url, opts);
  const r = await fetch(url, opts);
  const data = await r.json().catch(() => ({}));
  return { ok: r.ok, status: r.status, data };
}

const fsState = {
  mounted: false,
  sidebarTab: 'files', // 'files' | 'recent' | 'outline'
  curBrowsePath: '',
  treeEntries: [],
  recentFiles: [],
  templates: [],
  tabs: [], // [{ key, path, item_id, name, mode, data, dirty, content, table, rawTableMode, splitPreview, readerFont, pdfNative, imgZoom, imgRot }]
  activeKey: '',
};

function getActiveTab() {
  return fsState.tabs.find((t) => t.key === fsState.activeKey) || null;
}

function renderSimpleMarkdown(rawMd) {
  const lines = String(rawMd || '').replace(/\r\n/g, '\n').split('\n');
  const out = [];
  let inCode = false;
  let codeBuf = [];
  let inList = false;
  let tableBuf = [];

  const flushList = () => {
    if (inList) {
      out.push('</ul>');
      inList = false;
    }
  };
  const flushTable = () => {
    if (!tableBuf.length) return;
    const rows = tableBuf
      .map((l) => l.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map((c) => c.trim()))
      .filter((r, idx) => !(idx === 1 && r.every((c) => /^:?-+:?$/.test(c))));
    if (rows.length) {
      out.push('<div class="table-wrap"><table><thead><tr>' + rows[0].map((c) => `<th>${inlineMd(c)}</th>`).join('') + '</tr></thead><tbody>');
      for (let i = 1; i < rows.length; i++) {
        out.push('<tr>' + rows[i].map((c) => `<td>${inlineMd(c)}</td>`).join('') + '</tr>');
      }
      out.push('</tbody></table></div>');
    }
    tableBuf = [];
  };
  const inlineMd = (s) =>
    esc(s)
      .replace(/`([^`]+)`/g, '<code>$1</code>')
      .replace(/\*\*\*([^*]+)\*\*\*/g, '<strong><em>$1</em></strong>')
      .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
      .replace(/\*([^*]+)\*/g, '<em>$1</em>')
      .replace(/\[\[([^\]|#]+)(?:#[^\]|]+)?(?:\|([^\]]+))?\]\]/g, (_m, tgt, al) => `<span class="fs-wikilink-pill">${esc(al || tgt)}</span>`);

  for (const line of lines) {
    if (line.trim().startsWith('```')) {
      flushList();
      flushTable();
      if (!inCode) {
        inCode = true;
        codeBuf = [];
      } else {
        out.push(`<pre class="fs-md-code"><code>${esc(codeBuf.join('\n'))}</code></pre>`);
        inCode = false;
      }
      continue;
    }
    if (inCode) {
      codeBuf.push(line);
      continue;
    }
    if (/^\s*\|.+\|\s*$/.test(line)) {
      flushList();
      tableBuf.push(line);
      continue;
    }
    flushTable();
    const hm = line.match(/^(#{1,4})\s+(.+)$/);
    if (hm) {
      flushList();
      const lvl = hm[1].length;
      out.push(`<h${lvl + 1} class="fs-md-h fs-md-h${lvl}">${inlineMd(hm[2])}</h${lvl + 1}>`);
      continue;
    }
    const lm = line.match(/^\s*[-*]\s+(.+)$/);
    if (lm) {
      if (!inList) {
        out.push('<ul class="fs-md-list">');
        inList = true;
      }
      out.push(`<li>${inlineMd(lm[1])}</li>`);
      continue;
    }
    flushList();
    if (!line.trim()) {
      continue;
    }
    if (line.trim().startsWith('> ')) {
      out.push(`<blockquote class="fs-md-quote">${inlineMd(line.trim().slice(2))}</blockquote>`);
    } else if (/^---+$/.test(line.trim())) {
      out.push('<hr class="fs-md-hr" />');
    } else {
      out.push(`<p>${inlineMd(line)}</p>`);
    }
  }
  flushList();
  flushTable();
  return out.join('\n') || '<div class="brain-muted-sm">Chưa có nội dung xem trước.</div>';
}

// ============================================================================
// 1. SIDEBAR: DUYỆT KHO, TỆP GẦN ĐÂY & MỤC LỤC (OUTLINE)
// ============================================================================
async function loadBrowseFolder(relPath = '') {
  fsState.curBrowsePath = relPath;
  const { ok, data } = await api('/api/explorer/list?path=' + encodeURIComponent(relPath));
  if (!ok || !data?.entries) return;
  fsState.treeEntries = data.entries;
  renderSidebarTree();
}

function renderSidebarTree() {
  const bar = document.getElementById('fsTreePathBar');
  const list = document.getElementById('fsTreeList');
  if (!list) return;
  const q = (document.getElementById('fsSidebarSearch')?.value || '').trim().toLowerCase();
  if (bar) {
    const parts = fsState.curBrowsePath ? fsState.curBrowsePath.split('/').filter(Boolean) : [];
    const crumbs = [`<button type="button" class="fs-crumb-btn" data-fs-dir="">Kho gốc</button>`];
    let acc = '';
    for (const p of parts) {
      acc = acc ? `${acc}/${p}` : p;
      crumbs.push(`<span class="fs-crumb-sep">/</span><button type="button" class="fs-crumb-btn" data-fs-dir="${esc(acc)}">${esc(p)}</button>`);
    }
    bar.innerHTML = crumbs.join('');
    bar.querySelectorAll('[data-fs-dir]').forEach((b) => {
      b.addEventListener('click', () => loadBrowseFolder(b.getAttribute('data-fs-dir') || ''));
    });
  }

  const rows = fsState.treeEntries.filter((it) => !q || String(it.name || '').toLowerCase().includes(q));
  if (!rows.length) {
    list.innerHTML = '<div class="brain-muted-sm" style="padding:10px;">Thư mục trống hoặc không có tệp khớp.</div>';
    return;
  }
  const active = getActiveTab();
  list.innerHTML = rows
    .map((it) => {
      const isDir = !!it.is_folder;
      const isCur = !isDir && active && (active.path === it.path || (it.id && active.item_id === it.id));
      const badge = isDir ? 'THƯ MỤC' : esc((it.ext || it.category || 'FILE').replace(/^\./, '').toUpperCase());
      return `
        <button type="button" class="fs-tree-item ${isDir ? 'is-dir' : ''} ${isCur ? 'active' : ''}"
          data-fs-item-dir="${isDir ? '1' : '0'}" data-fs-item-path="${esc(it.path || '')}" data-fs-item-id="${esc(it.id || '')}">
          <span class="fs-tree-badge">${badge}</span>
          <span class="fs-tree-name">${esc(it.name)}</span>
        </button>`;
    })
    .join('');

  list.querySelectorAll('.fs-tree-item').forEach((btn) => {
    btn.addEventListener('click', () => {
      const isDir = btn.getAttribute('data-fs-item-dir') === '1';
      const p = btn.getAttribute('data-fs-item-path') || '';
      const id = btn.getAttribute('data-fs-item-id') || '';
      if (isDir) loadBrowseFolder(p);
      else openFile({ path: p, item_id: id });
    });
  });
}

async function loadRecentFiles() {
  const { ok, data } = await api('/api/files/recent?limit=30');
  if (!ok || !data?.files) return;
  fsState.recentFiles = data.files;
  const host = document.getElementById('fsRecentList');
  if (!host) return;
  if (!fsState.recentFiles.length) {
    host.innerHTML = '<div class="brain-muted-sm" style="padding:10px;">Chưa có tệp nào gần đây.</div>';
    return;
  }
  host.innerHTML = fsState.recentFiles
    .map(
      (f) => `
      <button type="button" class="fs-tree-item" data-fs-rec-path="${esc(f.path)}" data-fs-rec-id="${esc(f.item_id || '')}">
        <span class="fs-tree-badge">${esc((f.ext || 'FILE').replace(/^\./, '').toUpperCase())}</span>
        <span class="fs-tree-name">
          ${esc(f.name)}
          <small class="brain-muted-sm" style="display:block;">${esc(f.path)}${f.revisions_count ? ` · ${f.revisions_count} bản lưu` : ''}</small>
        </span>
      </button>`
    )
    .join('');
  host.querySelectorAll('[data-fs-rec-path]').forEach((b) => {
    b.addEventListener('click', () => openFile({ path: b.getAttribute('data-fs-rec-path') || '', item_id: b.getAttribute('data-fs-rec-id') || '' }));
  });
}

function renderOutline() {
  const host = document.getElementById('fsOutlineList');
  if (!host) return;
  const tab = getActiveTab();
  const outline = tab?.data?.outline || [];
  if (!outline.length) {
    host.innerHTML = '<div class="brain-muted-sm" style="padding:10px;">Tài liệu đang mở chưa có mục lục / tiêu đề.</div>';
    return;
  }
  host.innerHTML = outline
    .map(
      (o) => `
      <button type="button" class="fs-outline-item fs-outline-lvl-${Math.min(4, Math.max(1, Number(o.level || 1)))}"
        data-ol-line="${esc(o.line || '')}" data-ol-page="${esc(o.page || '')}">
        ${esc(o.title)}
      </button>`
    )
    .join('');
  host.querySelectorAll('.fs-outline-item').forEach((btn) => {
    btn.addEventListener('click', () => {
      const pg = Number(btn.getAttribute('data-ol-page') || '0');
      const ln = Number(btn.getAttribute('data-ol-line') || '0');
      if (pg > 0 && tab) {
        loadDocumentPage(tab, pg);
      } else if (ln > 0) {
        jumpToLine(ln);
      }
    });
  });
}

function setSidebarTab(tabName) {
  fsState.sidebarTab = tabName;
  document.getElementById('fsSidebarTabFiles')?.classList.toggle('active', tabName === 'files');
  document.getElementById('fsSidebarTabRecent')?.classList.toggle('active', tabName === 'recent');
  document.getElementById('fsSidebarTabOutline')?.classList.toggle('active', tabName === 'outline');
  document.getElementById('fsTreeWrap')?.classList.toggle('hidden', tabName !== 'files');
  document.getElementById('fsRecentList')?.classList.toggle('hidden', tabName !== 'recent');
  document.getElementById('fsOutlineList')?.classList.toggle('hidden', tabName !== 'outline');
  if (tabName === 'recent') loadRecentFiles();
  if (tabName === 'outline') renderOutline();
}

// ============================================================================
// 2. QUẢN LÝ TAB MỞ NHIỀU TỆP SONG SONG (MULTI-TAB)
// ============================================================================
export async function openFile({ path = '', item_id = '', page = 1, sheet = '', inner_path = '' } = {}) {
  if (!path && !item_id) return;
  if (typeof globalThis.openTab === 'function') {
    const sec = document.getElementById('tab-editor');
    if (sec && !sec.classList.contains('active')) globalThis.openTab('editor');
  }

  const qs = new URLSearchParams();
  if (path) qs.set('path', path);
  if (item_id) qs.set('id', item_id);
  if (page > 1) qs.set('page', String(page));
  if (sheet) qs.set('sheet', sheet);
  if (inner_path) qs.set('inner_path', inner_path);

  const { ok, data } = await api('/api/files/open?' + qs.toString());
  if (!ok || !data?.ok) {
    toast(data?.detail || data?.error || 'Không mở được tệp.', 'err');
    return;
  }

  const key = data.path || data.item_id;
  let existing = fsState.tabs.find((t) => t.key === key);
  if (!existing) {
    existing = {
      key,
      path: data.path,
      item_id: data.item_id,
      name: data.name,
      mode: data.mode,
      data,
      dirty: false,
      content: data.content || '',
      table: data.table ? structuredClone(data.table) : null,
      rawTableMode: false,
      splitPreview: data.mode === 'markdown' || data.mode === 'docx',
      readerFont: 15,
      pdfNative: data.mode === 'pdf' && !!data.raw_url,
      imgZoom: 1,
      imgRot: 0,
    };
    fsState.tabs.push(existing);
  } else {
    existing.data = data;
    existing.mode = data.mode;
    existing.name = data.name;
    existing.path = data.path;
    existing.item_id = data.item_id;
    existing.content = data.content || '';
    existing.table = data.table ? structuredClone(data.table) : null;
    existing.dirty = false;
  }
  fsState.activeKey = key;
  renderTabsBar();
  renderActiveStage();
  renderSidebarTree();
  renderOutline();
}

async function loadDocumentPage(tab, pageNum) {
  const maxP = Number(tab?.data?.page_count || 1);
  const clamped = Math.max(1, Math.min(maxP, Number(pageNum || 1)));
  await openFile({ path: tab.path, item_id: tab.item_id, page: clamped });
}

function closeFileTab(key) {
  const idx = fsState.tabs.findIndex((t) => t.key === key);
  if (idx < 0) return;
  fsState.tabs.splice(idx, 1);
  if (fsState.activeKey === key) {
    fsState.activeKey = fsState.tabs[Math.max(0, idx - 1)]?.key || '';
  }
  renderTabsBar();
  renderActiveStage();
  renderOutline();
}

function renderTabsBar() {
  const bar = document.getElementById('fsTabsBar');
  if (!bar) return;
  if (!fsState.tabs.length) {
    bar.innerHTML = '<span class="brain-muted-sm" style="padding:4px 8px;">Chưa có tệp nào đang mở — chọn tệp ở cột trái hoặc nhấn "+ Tệp mới".</span>';
    return;
  }
  bar.innerHTML = fsState.tabs
    .map(
      (t) => `
      <div class="fs-open-tab ${t.key === fsState.activeKey ? 'active' : ''}" data-fs-tab-key="${esc(t.key)}" title="${esc(t.path)}">
        <span class="fs-open-tab-name">${t.dirty ? '<span class="fs-dirty-dot">●</span>' : ''}${esc(t.name)}</span>
        <button type="button" class="fs-open-tab-close" data-fs-tab-close="${esc(t.key)}" title="Đóng thẻ">×</button>
      </div>`
    )
    .join('');

  bar.querySelectorAll('[data-fs-tab-key]').forEach((el) => {
    el.addEventListener('click', (ev) => {
      if (ev.target.closest('[data-fs-tab-close]')) return;
      fsState.activeKey = el.getAttribute('data-fs-tab-key') || '';
      renderTabsBar();
      renderActiveStage();
      renderOutline();
    });
  });
  bar.querySelectorAll('[data-fs-tab-close]').forEach((btn) => {
    btn.addEventListener('click', (ev) => {
      ev.stopPropagation();
      closeFileTab(btn.getAttribute('data-fs-tab-close') || '');
    });
  });
}

// ============================================================================
// 3. RENDER GIAO DIỆN ĐỌC & CHỈNH SỬA THÍCH ỨNG THEO ĐỊNH DẠNG
// ============================================================================
function updateCodeGutter() {
  const ta = document.getElementById('fsCodeEditor');
  const gutter = document.getElementById('fsCodeGutter');
  if (!ta || !gutter) return;
  const lines = (ta.value || '').split('\n').length;
  const nums = [];
  for (let i = 1; i <= Math.max(1, lines); i++) nums.push(i);
  gutter.textContent = nums.join('\n');
  gutter.scrollTop = ta.scrollTop;
}

function updateCursorStatus() {
  const ta = document.getElementById('fsCodeEditor');
  const curEl = document.getElementById('fsStatusCursor');
  if (!ta || !curEl) return;
  const pos = ta.selectionStart || 0;
  const before = ta.value.slice(0, pos);
  const line = before.split('\n').length;
  const col = pos - before.lastIndexOf('\n');
  const words = (ta.value.trim().match(/\S+/g) || []).length;
  curEl.textContent = `Dòng ${line}, Cột ${col} · ${words} từ`;
}

function jumpToLine(lineNo) {
  const ta = document.getElementById('fsCodeEditor');
  if (!ta) return;
  const lines = ta.value.split('\n');
  let offset = 0;
  for (let i = 0; i < Math.min(lineNo - 1, lines.length); i++) offset += lines[i].length + 1;
  ta.focus();
  ta.setSelectionRange(offset, offset + (lines[lineNo - 1] || '').length);
  updateCursorStatus();
}

function renderTableGrid(tab) {
  const host = document.getElementById('fsTableHost');
  const sheetSel = document.getElementById('fsSheetSel');
  if (!host || !tab?.table) return;

  if (sheetSel) {
    const sheets = tab.table.sheets || [];
    sheetSel.classList.toggle('hidden', sheets.length <= 1 && tab.data.ext !== '.xlsx');
    sheetSel.innerHTML = sheets.map((s) => `<option value="${esc(s)}" ${s === tab.table.active_sheet ? 'selected' : ''}>${esc(s)}</option>`).join('');
  }

  const filterQ = (document.getElementById('fsTableFilterInput')?.value || '').trim().toLowerCase();
  const headers = tab.table.headers || [];
  const rows = tab.table.rows || [];

  const thead =
    '<thead><tr><th class="fs-tbl-idx">#</th>' +
    headers
      .map(
        (h, ci) =>
          `<th><input type="text" class="fs-tbl-hdr-inp" data-tbl-hdr="${ci}" value="${esc(h)}" aria-label="Tiêu đề cột ${ci + 1}" /></th>`
      )
      .join('') +
    '<th class="fs-tbl-act"></th></tr></thead>';

  const bodyRows = [];
  rows.forEach((r, ri) => {
    if (filterQ && !r.some((c) => String(c || '').toLowerCase().includes(filterQ))) return;
    bodyRows.push(
      `<tr><td class="fs-tbl-idx">${ri + 1}</td>` +
        headers
          .map(
            (_h, ci) =>
              `<td><input type="text" class="fs-tbl-cell-inp" data-tbl-r="${ri}" data-tbl-c="${ci}" value="${esc(r[ci] ?? '')}" /></td>`
          )
          .join('') +
        `<td class="fs-tbl-act"><button type="button" class="fs-tbl-del-btn" data-tbl-del-r="${ri}" title="Xóa hàng">×</button></td></tr>`
    );
  });

  host.innerHTML = `<div class="table-wrap fs-grid-wrap"><table class="fs-grid-table">${thead}<tbody>${bodyRows.join('')}</tbody></table></div>`;

  host.querySelectorAll('[data-tbl-hdr]').forEach((inp) => {
    inp.addEventListener('input', () => {
      const ci = Number(inp.getAttribute('data-tbl-hdr'));
      tab.table.headers[ci] = inp.value;
      tab.dirty = true;
      renderTabsBar();
    });
  });
  host.querySelectorAll('[data-tbl-r]').forEach((inp) => {
    inp.addEventListener('input', () => {
      const ri = Number(inp.getAttribute('data-tbl-r'));
      const ci = Number(inp.getAttribute('data-tbl-c'));
      if (!tab.table.rows[ri]) tab.table.rows[ri] = [];
      tab.table.rows[ri][ci] = inp.value;
      tab.dirty = true;
      renderTabsBar();
    });
  });
  host.querySelectorAll('[data-tbl-del-r]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const ri = Number(btn.getAttribute('data-tbl-del-r'));
      tab.table.rows.splice(ri, 1);
      tab.dirty = true;
      renderTabsBar();
      renderTableGrid(tab);
    });
  });
}

function renderMediaStage(tab) {
  const tb = document.getElementById('fsMediaToolbar');
  const host = document.getElementById('fsMediaHost');
  if (!tb || !host || !tab) return;
  const d = tab.data;

  if (tab.mode === 'image') {
    tb.innerHTML = `
      <button type="button" class="btn secondary sm" id="fsImgZoomOutBtn">Thu nhỏ (-)</button>
      <button type="button" class="btn secondary sm" id="fsImgZoomResetBtn">${Math.round(tab.imgZoom * 100)}%</button>
      <button type="button" class="btn secondary sm" id="fsImgZoomInBtn">Phóng to (+)</button>
      <button type="button" class="btn secondary sm" id="fsImgRotateBtn">Xoay 90°</button>
      ${d.ext === '.svg' ? '<button type="button" class="btn sm" id="fsSvgEditSrcBtn">Sửa mã nguồn SVG</button>' : ''}`;
    host.innerHTML = d.raw_url
      ? `<div class="fs-img-stage"><img src="${esc(d.raw_url)}" alt="${esc(d.name)}" style="transform:scale(${tab.imgZoom}) rotate(${tab.imgRot}deg);" /></div>`
      : `<div class="brain-empty">Không có URL ảnh cục bộ để hiển thị trực tiếp.</div>`;
    tb.querySelector('#fsImgZoomOutBtn')?.addEventListener('click', () => { tab.imgZoom = Math.max(0.25, tab.imgZoom - 0.2); renderMediaStage(tab); });
    tb.querySelector('#fsImgZoomInBtn')?.addEventListener('click', () => { tab.imgZoom = Math.min(4.0, tab.imgZoom + 0.2); renderMediaStage(tab); });
    tb.querySelector('#fsImgZoomResetBtn')?.addEventListener('click', () => { tab.imgZoom = 1; tab.imgRot = 0; renderMediaStage(tab); });
    tb.querySelector('#fsImgRotateBtn')?.addEventListener('click', () => { tab.imgRot = (tab.imgRot + 90) % 360; renderMediaStage(tab); });
    tb.querySelector('#fsSvgEditSrcBtn')?.addEventListener('click', () => { tab.mode = 'code'; renderActiveStage(); });
    return;
  }

  if (tab.mode === 'audio' || tab.mode === 'video') {
    tb.innerHTML = `<span class="pill info">${tab.mode === 'audio' ? 'ÂM THANH' : 'VIDEO'} · ${esc(d.size_human)}</span>`;
    host.innerHTML = d.raw_url
      ? tab.mode === 'audio'
        ? `<div class="fs-media-center"><audio controls src="${esc(d.raw_url)}" style="width:min(560px,100%);"></audio></div>`
        : `<div class="fs-media-center"><video controls src="${esc(d.raw_url)}" style="max-width:100%;max-height:66vh;border-radius:10px;"></video></div>`
      : `<div class="brain-empty">Chưa hỗ trợ phát trực tuyến cho tệp đám mây chưa tải về.</div>`;
    return;
  }

  if (tab.mode === 'archive') {
    const ar = d.archive || { entries: [] };
    tb.innerHTML = `<span class="pill info">KHO LƯU TRỮ · ${ar.total_entries || 0} mục</span>${ar.inner_path ? `<span class="brain-muted-sm">Đang xem: <code>${esc(ar.inner_path)}</code></span>` : ''}`;
    const listHtml = (ar.entries || [])
      .slice(0, 200)
      .map(
        (e) =>
          `<button type="button" class="fs-tree-item" data-ar-inner="${esc(e.name)}" ${e.is_dir ? 'disabled' : ''}>
            <span class="fs-tree-badge">${e.is_dir ? 'DIR' : 'FILE'}</span>
            <span class="fs-tree-name">${esc(e.name)}</span>
            <span class="brain-muted-sm">${e.size} B</span>
          </button>`
      )
      .join('');
    host.innerHTML = `
      <div class="fs-archive-split">
        <div class="fs-archive-list">${listHtml || '<div class="brain-muted-sm">Kho lưu trữ rỗng.</div>'}</div>
        <pre class="fs-archive-viewer">${esc(ar.inner_content || 'Chọn một tệp văn bản bên trái để xem nội dung bên trong gói nén.')}</pre>
      </div>`;
    host.querySelectorAll('[data-ar-inner]').forEach((b) => {
      b.addEventListener('click', () => openFile({ path: tab.path, item_id: tab.item_id, inner_path: b.getAttribute('data-ar-inner') || '' }));
    });
    return;
  }

  // Binary Hex Dump
  tb.innerHTML = `<span class="pill warn">TỆP NHỊ PHÂN · SHA-256: ${esc((d.sha256 || '').slice(0, 16))}…</span>`;
  host.innerHTML = `<pre class="fs-hex-dump">${esc(d.hex_dump || '(Không có dữ liệu xem trước)')}</pre>`;
}

function renderActiveStage() {
  const tab = getActiveTab();
  const empty = document.getElementById('fsEmptyState');
  const codeWrap = document.getElementById('fsCodeWrap');
  const tblWrap = document.getElementById('fsTableWrap');
  const rdrWrap = document.getElementById('fsReaderWrap');
  const medWrap = document.getElementById('fsMediaWrap');
  const metaEl = document.getElementById('fsActiveFileMeta');

  [empty, codeWrap, tblWrap, rdrWrap, medWrap].forEach((el) => el?.classList.add('hidden'));
  if (!tab) {
    empty?.classList.remove('hidden');
    if (metaEl) metaEl.textContent = 'Chưa chọn tệp';
    return;
  }

  const d = tab.data;
  if (metaEl) {
    metaEl.innerHTML = `<strong>${esc(d.path)}</strong> <span class="pill info">${esc(tab.mode.toUpperCase())}</span> <span class="brain-muted-sm">${esc(d.size_human)} · ${esc(d.encoding || 'utf-8')}</span>`;
  }

  // Nút điều khiển ngữ cảnh trên thanh công cụ
  const editable = !!d.editable;
  document.getElementById('fsSaveBtn')?.toggleAttribute('disabled', !editable);
  document.getElementById('fsDiffBtn')?.toggleAttribute('disabled', !editable);
  document.getElementById('fsFormatBtn')?.toggleAttribute('disabled', !editable || tab.mode === 'docx' || (tab.mode === 'table' && d.ext === '.xlsx'));
  document.getElementById('fsSplitToggleBtn')?.classList.toggle('hidden', !(tab.mode === 'markdown' || tab.mode === 'docx'));
  document.getElementById('fsDocxPresetSel')?.classList.toggle('hidden', tab.mode !== 'docx');
  document.getElementById('fsLineEndingSel')?.classList.toggle('hidden', !(tab.mode === 'markdown' || tab.mode === 'code' || tab.mode === 'structured'));
  const leSel = document.getElementById('fsLineEndingSel');
  if (leSel && d.line_ending) leSel.value = d.line_ending;
  const revBtn = document.getElementById('fsRevisionsBtn');
  if (revBtn) revBtn.textContent = `Lịch sử (${d.revisions_count || 0})`;

  const encEl = document.getElementById('fsStatusEncoding');
  if (encEl) encEl.textContent = `${(d.encoding || 'utf-8').toUpperCase()} · ${d.line_ending || 'LF'} · SHA ${String(d.sha256 || '').slice(0, 8)}`;
  const valEl = document.getElementById('fsStatusValidation');
  if (valEl) {
    if (d.validation) {
      valEl.textContent = d.validation.valid ? `✓ ${d.validation.message}` : `✕ ${d.validation.error}`;
      valEl.className = d.validation.valid ? 'fs-status-ok' : 'fs-status-err';
    } else {
      valEl.textContent = editable ? 'Sẵn sàng chỉnh sửa' : 'Chế độ Đọc nâng cao';
      valEl.className = '';
    }
  }

  // 1. Text / Markdown / Code / Structured / DOCX (hoặc CSV ở chế độ raw)
  if (tab.mode === 'markdown' || tab.mode === 'code' || tab.mode === 'structured' || tab.mode === 'docx' || (tab.mode === 'table' && tab.rawTableMode)) {
    codeWrap?.classList.remove('hidden');
    const ta = document.getElementById('fsCodeEditor');
    const pv = document.getElementById('fsPreviewPane');
    const mdBar = document.getElementById('fsMdBar');
    if (ta) {
      ta.value = tab.content;
      ta.readOnly = !editable;
    }
    const showMdTools = tab.mode === 'markdown' || tab.mode === 'docx';
    mdBar?.classList.toggle('hidden', !showMdTools);
    pv?.classList.toggle('hidden', !(showMdTools && tab.splitPreview));
    if (pv && showMdTools && tab.splitPreview) {
      pv.innerHTML = renderSimpleMarkdown(tab.content);
    }
    updateCodeGutter();
    updateCursorStatus();
    return;
  }

  // 2. Bảng tính tương tác (CSV / TSV / XLSX)
  if (tab.mode === 'table') {
    tblWrap?.classList.remove('hidden');
    document.getElementById('fsTableToggleRawBtn')?.classList.toggle('hidden', d.ext === '.xlsx');
    renderTableGrid(tab);
    return;
  }

  // 3. Đọc sách & tài liệu phân trang (PDF / EPUB / PPTX)
  if (tab.mode === 'pdf' || tab.mode === 'ebook' || tab.mode === 'pptx') {
    rdrWrap?.classList.remove('hidden');
    const pgInfo = document.getElementById('fsReaderPageInfo');
    if (pgInfo) pgInfo.textContent = `${d.page_title || `Trang ${d.page || 1}`} (${d.page || 1}/${d.page_count || 1})`;
    const pdfBtn = document.getElementById('fsReaderPdfModeBtn');
    if (pdfBtn) {
      pdfBtn.classList.toggle('hidden', tab.mode !== 'pdf' || !d.raw_url);
      pdfBtn.textContent = tab.pdfNative ? 'Xem văn bản trích xuất' : 'Xem PDF gốc';
    }
    const body = document.getElementById('fsReaderBody');
    if (body) {
      if (tab.mode === 'pdf' && tab.pdfNative && d.raw_url) {
        body.innerHTML = `<iframe class="fs-pdf-iframe" src="${esc(d.raw_url)}#page=${Number(d.page || 1)}" title="${esc(d.name)}"></iframe>`;
      } else {
        const paras = String(d.content || '(Trang này không chứa lớp văn bản — hãy dùng Xem PDF gốc hoặc chạy OCR.)')
          .split(/\n{2,}/)
          .map((p) => `<p>${esc(p).replace(/\n/g, '<br />')}</p>`)
          .join('');
        body.innerHTML = `<article class="fs-book-article" style="font-size:${tab.readerFont}px;"><h3>${esc(d.page_title || d.name)}</h3>${paras}</article>`;
      }
    }
    return;
  }

  // 4. Ảnh / Audio / Video / Archive / Nhị phân
  medWrap?.classList.remove('hidden');
  renderMediaStage(tab);
}

// ============================================================================
// 4. HÀNH ĐỘNG: LƯU, DIFF, TÌM/THAY THẾ, ĐỊNH DẠNG, LỊCH SỬ & CHUYỂN ĐỔI
// ============================================================================
async function saveActiveTab(force = false) {
  const tab = getActiveTab();
  if (!tab || !tab.data?.editable) return;

  const payload = {
    item_id: tab.item_id,
    path: tab.path,
    expected_sha256: tab.data.sha256 || '',
    force,
    line_ending: document.getElementById('fsLineEndingSel')?.value || 'preserve',
  };

  if (tab.mode === 'table' && !tab.rawTableMode && tab.table) {
    payload.headers = tab.table.headers;
    payload.rows = tab.table.rows;
    payload.sheet_name = tab.table.active_sheet || '';
  } else {
    payload.content = tab.content;
    if (tab.mode === 'docx') {
      payload.docx_preset = document.getElementById('fsDocxPresetSel')?.value || 'academic_vn';
    }
  }

  const { ok, status, data } = await api('/api/files/save', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });

  if (status === 409 && data?.conflict) {
    toast('Xung đột phiên bản: tệp đã thay đổi trên đĩa! Hãy kiểm tra Diff hoặc nhấn Lưu ghi đè.', 'warn', 5000);
    openDrawer(
      'Xung đột phiên bản (SHA-256)',
      `<div class="brain-empty">Tệp đã bị sửa bên ngoài kể từ khi mở.<br /><button type="button" class="btn danger sm" id="fsForceSaveBtn" style="margin-top:10px;">Lưu ghi đè (Force)</button></div>`
    );
    document.getElementById('fsForceSaveBtn')?.addEventListener('click', () => saveActiveTab(true));
    return;
  }

  if (!ok || !data?.ok) {
    toast(data?.detail || data?.error || 'Không thể lưu tệp.', 'err');
    return;
  }

  tab.dirty = false;
  tab.data.sha256 = data.sha256;
  if (data.size_human) tab.data.size_human = data.size_human;
  if (data.revision) tab.data.revisions_count = (tab.data.revisions_count || 0) + 1;
  renderTabsBar();
  renderActiveStage();
  toast(data.unchanged ? 'Nội dung chưa có thay đổi.' : `Đã lưu "${tab.name}" (tạo bản sao lưu & ghi Undo Journal)!`, 'ok');
}

function openDrawer(title, htmlContent) {
  const dr = document.getElementById('fsDrawer');
  const tl = document.getElementById('fsDrawerTitle');
  const bd = document.getElementById('fsDrawerBody');
  if (!dr || !tl || !bd) return;
  tl.textContent = title;
  bd.innerHTML = htmlContent;
  dr.classList.remove('hidden');
}

function renderDiffHtml(diffText) {
  if (!diffText || !diffText.trim()) return '<div class="brain-empty">Không có khác biệt so với bản đang lưu trên đĩa.</div>';
  return (
    '<pre class="fs-diff-pre">' +
    diffText
      .split('\n')
      .map((ln) => {
        const cls = ln.startsWith('+') && !ln.startsWith('+++') ? 'add' : ln.startsWith('-') && !ln.startsWith('---') ? 'del' : ln.startsWith('@@') ? 'hunk' : '';
        return `<span class="fs-diff-ln ${cls}">${esc(ln)}</span>`;
      })
      .join('\n') +
    '</pre>'
  );
}

async function showActiveDiff() {
  const tab = getActiveTab();
  if (!tab) return;
  const { ok, data } = await api('/api/files/diff', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ item_id: tab.item_id, path: tab.path, content: tab.content }),
  });
  if (!ok || !data?.ok) return;
  openDrawer(`Diff (+${data.added_lines} / -${data.removed_lines})`, renderDiffHtml(data.diff));
}

async function runFormatValidate() {
  const tab = getActiveTab();
  if (!tab || !tab.data?.editable) return;
  const { ok, data } = await api('/api/files/format', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ content: tab.content, ext: tab.data.ext, action: 'format' }),
  });
  if (!ok || !data?.ok) return;
  const valEl = document.getElementById('fsStatusValidation');
  if (data.valid) {
    if (typeof data.formatted === 'string' && data.formatted !== tab.content) {
      tab.content = data.formatted;
      tab.dirty = true;
      renderTabsBar();
      renderActiveStage();
    }
    if (valEl) {
      valEl.textContent = `✓ ${data.message}`;
      valEl.className = 'fs-status-ok';
    }
    toast(data.message || 'Cú pháp hợp lệ & đã định dạng sạch!', 'ok');
  } else {
    if (valEl) {
      valEl.textContent = `✕ ${data.error}`;
      valEl.className = 'fs-status-err';
    }
    toast(data.error || 'Phát hiện lỗi cú pháp!', 'err', 4500);
  }
}

async function openRevisionsDrawer() {
  const tab = getActiveTab();
  if (!tab) return;
  const { ok, data } = await api(`/api/files/revisions?path=${encodeURIComponent(tab.path)}&limit=40`);
  if (!ok || !data?.ok) return;
  const revs = data.revisions || [];
  if (!revs.length) {
    openDrawer('Lịch sử phiên bản', '<div class="brain-empty">Chưa có bản sao lưu nào. Khi bạn lưu chỉnh sửa, KAS tự động chụp snapshot trước khi ghi đè.</div>');
    return;
  }
  const html = revs
    .map(
      (r) => `
      <div class="fs-rev-card">
        <div class="brain-backlink-head">
          <strong>${esc(r.rev_id)}</strong>
          <span class="pill info">${esc(r.size_human)}</span>
        </div>
        <div class="brain-muted-sm">${esc(r.created_at)} · ${esc(r.summary || 'Bản sao lưu')}</div>
        <div class="row-actions" style="margin-top:6px;">
          <button type="button" class="btn secondary sm" data-rev-view="${esc(r.rev_id)}">Xem Diff</button>
          <button type="button" class="btn sm" data-rev-restore="${esc(r.rev_id)}">Khôi phục</button>
        </div>
      </div>`
    )
    .join('');
  openDrawer(`Lịch sử phiên bản (${revs.length})`, html);

  const body = document.getElementById('fsDrawerBody');
  body?.querySelectorAll('[data-rev-view]').forEach((b) => {
    b.addEventListener('click', async () => {
      const rid = b.getAttribute('data-rev-view');
      const { ok: gOk, data: gData } = await api(`/api/files/revisions/${encodeURIComponent(rid)}`);
      if (gOk && gData?.revision) {
        openDrawer(`Chi tiết ${rid}`, renderDiffHtml(gData.revision.diff_preview || gData.revision.content_preview));
      }
    });
  });
  body?.querySelectorAll('[data-rev-restore]').forEach((b) => {
    b.addEventListener('click', async () => {
      const rid = b.getAttribute('data-rev-restore');
      const { ok: rOk, data: rData } = await api(`/api/files/revisions/${encodeURIComponent(rid)}/restore`, { method: 'POST' });
      if (rOk && rData?.ok) {
        toast(`Đã khôi phục "${tab.name}" về phiên bản ${rid}!`, 'ok');
        await openFile({ path: tab.path, item_id: tab.item_id });
        openRevisionsDrawer();
      }
    });
  });
}

async function runFindInActiveFile() {
  const tab = getActiveTab();
  const q = (document.getElementById('fsFindInput')?.value || '').trim();
  const out = document.getElementById('fsFindResults');
  if (!tab || !q || !out) return;
  const regex = !!document.getElementById('fsFindRegexChk')?.checked;
  const case_sensitive = !!document.getElementById('fsFindCaseChk')?.checked;
  const { ok, data } = await api('/api/files/search', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ item_id: tab.item_id, path: tab.path, query: q, regex, case_sensitive }),
  });
  if (!ok || !data?.ok) {
    out.innerHTML = `<span class="fs-status-err">${esc(data?.error || data?.detail || 'Lỗi tìm kiếm')}</span>`;
    return;
  }
  const matches = data.matches || [];
  out.innerHTML = `<span class="brain-muted-sm">Khớp <strong>${matches.length}</strong> vị trí:</span> ` +
    matches
      .slice(0, 12)
      .map(
        (m) =>
          `<button type="button" class="brain-pill-btn" data-fm-line="${esc(m.line || '')}" data-fm-page="${esc(m.page || '')}">${esc(m.locator)}</button>`
      )
      .join('');
  out.querySelectorAll('[data-fm-line]').forEach((b) => {
    b.addEventListener('click', () => {
      const pg = Number(b.getAttribute('data-fm-page') || '0');
      const ln = Number(b.getAttribute('data-fm-line') || '0');
      if (pg > 0) loadDocumentPage(tab, pg);
      else if (ln > 0) jumpToLine(ln);
    });
  });
}

async function runReplaceInActiveFile(dryRun) {
  const tab = getActiveTab();
  const find = document.getElementById('fsFindInput')?.value || '';
  const replace = document.getElementById('fsReplaceInput')?.value || '';
  if (!tab || !find) return;
  const regex = !!document.getElementById('fsFindRegexChk')?.checked;
  const case_sensitive = !!document.getElementById('fsFindCaseChk')?.checked;
  const { ok, data } = await api('/api/files/replace', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      item_id: tab.item_id,
      path: tab.path,
      find,
      replace,
      regex,
      case_sensitive,
      expected_sha256: tab.data.sha256 || '',
      dry_run: dryRun,
    }),
  });
  if (!ok || !data?.ok) {
    toast(data?.error || data?.detail || 'Không thể thay thế.', 'err');
    return;
  }
  if (dryRun) {
    openDrawer(`Xem trước Thay thế (${data.replacements} vị trí)`, renderDiffHtml(data.diff));
  } else {
    toast(`Đã thay thế ${data.replacements} vị trí & lưu snapshot!`, 'ok');
    await openFile({ path: tab.path, item_id: tab.item_id });
  }
}

async function runConvertActiveFile() {
  const tab = getActiveTab();
  const fmt = document.getElementById('fsConvertSel')?.value || 'md';
  if (!tab) return;
  const { ok, data } = await api('/api/files/convert', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ item_id: tab.item_id, path: tab.path, target_format: fmt }),
  });
  if (!ok || !data?.ok) {
    toast(data?.error || data?.detail || 'Chuyển đổi thất bại.', 'err');
    return;
  }
  toast(`Đã xuất tệp mới "${data.path}"!`, 'ok');
  loadBrowseFolder(fsState.curBrowsePath);
  await openFile({ path: data.path, item_id: data.item_id });
}

// ============================================================================
// 5. MODAL TẠO TỆP MỚI (KHÔNG DÙNG prompt())
// ============================================================================
async function loadTemplatesIfNeeded() {
  if (fsState.templates.length) return;
  const { ok, data } = await api('/api/files/templates');
  if (ok && data?.templates) {
    fsState.templates = data.templates;
    const sel = document.getElementById('fsNewTemplateSel');
    if (sel) {
      sel.innerHTML = fsState.templates.map((t) => `<option value="${esc(t.id)}">${esc(t.name)}</option>`).join('');
    }
  }
}

export async function openCreateModal(defaultDir = '') {
  if (typeof globalThis.openTab === 'function') {
    const sec = document.getElementById('tab-editor');
    if (sec && !sec.classList.contains('active')) globalThis.openTab('editor');
  }
  await loadTemplatesIfNeeded();
  const modal = document.getElementById('fsNewModal');
  const inp = document.getElementById('fsNewPathInput');
  const sel = document.getElementById('fsNewTemplateSel');
  const baseDir = defaultDir || fsState.curBrowsePath || '';
  const tpl = fsState.templates.find((t) => t.id === (sel?.value || 'markdown')) || fsState.templates[0];
  if (inp) {
    const nm = tpl?.default_name || 'Tai_Lieu_Moi.md';
    inp.value = baseDir ? `${baseDir}/${nm}` : nm;
  }
  modal?.classList.remove('hidden');
  setTimeout(() => inp?.focus(), 40);
}

async function confirmCreateNewFile() {
  const pathVal = (document.getElementById('fsNewPathInput')?.value || '').trim();
  const tplVal = document.getElementById('fsNewTemplateSel')?.value || 'markdown';
  if (!pathVal) {
    toast('Nhập đường dẫn & tên tệp mới.', 'warn');
    return;
  }
  const { ok, data } = await api('/api/files/create', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ path: pathVal, template: tplVal }),
  });
  if (!ok || !data?.ok) {
    toast(data?.detail || data?.error || 'Không tạo được tệp mới.', 'err');
    return;
  }
  document.getElementById('fsNewModal')?.classList.add('hidden');
  toast(`Đã tạo tệp "${data.path}"!`, 'ok');
  await loadBrowseFolder(fsState.curBrowsePath);
  await openFile({ path: data.path, item_id: data.item_id });
}

// ============================================================================
// 6. GẮN SỰ KIỆN & KHỞI TẠO MODULE
// ============================================================================
function insertMdSnippet(before, after = '') {
  const ta = document.getElementById('fsCodeEditor');
  const tab = getActiveTab();
  if (!ta || !tab || !tab.data?.editable) return;
  const s = ta.selectionStart || 0;
  const e = ta.selectionEnd || 0;
  const sel = ta.value.slice(s, e);
  const next = ta.value.slice(0, s) + before + sel + after + ta.value.slice(e);
  ta.value = next;
  tab.content = next;
  tab.dirty = true;
  renderTabsBar();
  updateCodeGutter();
  const pv = document.getElementById('fsPreviewPane');
  if (pv && !pv.classList.contains('hidden')) pv.innerHTML = renderSimpleMarkdown(next);
  ta.focus();
  ta.setSelectionRange(s + before.length, s + before.length + sel.length);
}

function bindFileStudioEvents() {
  document.getElementById('fsSidebarTabFiles')?.addEventListener('click', () => setSidebarTab('files'));
  document.getElementById('fsSidebarTabRecent')?.addEventListener('click', () => setSidebarTab('recent'));
  document.getElementById('fsSidebarTabOutline')?.addEventListener('click', () => setSidebarTab('outline'));
  document.getElementById('fsSidebarSearch')?.addEventListener('input', renderSidebarTree);
  document.getElementById('fsRefreshTreeBtn')?.addEventListener('click', () => {
    loadBrowseFolder(fsState.curBrowsePath);
    loadRecentFiles();
  });

  document.getElementById('fsNewFileBtn')?.addEventListener('click', () => openCreateModal());
  document.getElementById('fsEmptyCreateBtn')?.addEventListener('click', () => openCreateModal());
  document.getElementById('fsNewModalCloseBtn')?.addEventListener('click', () => document.getElementById('fsNewModal')?.classList.add('hidden'));
  document.getElementById('fsNewModalCancelBtn')?.addEventListener('click', () => document.getElementById('fsNewModal')?.classList.add('hidden'));
  document.getElementById('fsNewCreateConfirmBtn')?.addEventListener('click', confirmCreateNewFile);
  document.getElementById('fsNewTemplateSel')?.addEventListener('change', (ev) => {
    const tpl = fsState.templates.find((t) => t.id === ev.target.value);
    const inp = document.getElementById('fsNewPathInput');
    if (tpl && inp) {
      const dir = inp.value.includes('/') ? inp.value.slice(0, inp.value.lastIndexOf('/')) : fsState.curBrowsePath;
      inp.value = dir ? `${dir}/${tpl.default_name}` : tpl.default_name;
    }
  });

  document.getElementById('fsSaveBtn')?.addEventListener('click', () => saveActiveTab(false));
  document.getElementById('fsDiffBtn')?.addEventListener('click', showActiveDiff);
  document.getElementById('fsFormatBtn')?.addEventListener('click', runFormatValidate);
  document.getElementById('fsRevisionsBtn')?.addEventListener('click', openRevisionsDrawer);
  document.getElementById('fsConvertBtn')?.addEventListener('click', runConvertActiveFile);
  document.getElementById('fsDrawerCloseBtn')?.addEventListener('click', () => document.getElementById('fsDrawer')?.classList.add('hidden'));

  document.getElementById('fsSplitToggleBtn')?.addEventListener('click', () => {
    const tab = getActiveTab();
    if (!tab) return;
    tab.splitPreview = !tab.splitPreview;
    renderActiveStage();
  });

  document.getElementById('fsFindToggleBtn')?.addEventListener('click', () => {
    const bar = document.getElementById('fsFindBar');
    if (!bar) return;
    bar.classList.toggle('hidden');
    if (!bar.classList.contains('hidden')) document.getElementById('fsFindInput')?.focus();
  });
  document.getElementById('fsFindCloseBtn')?.addEventListener('click', () => document.getElementById('fsFindBar')?.classList.add('hidden'));
  document.getElementById('fsFindRunBtn')?.addEventListener('click', runFindInActiveFile);
  document.getElementById('fsFindInput')?.addEventListener('keydown', (ev) => {
    if (ev.key === 'Enter') runFindInActiveFile();
  });
  document.getElementById('fsReplacePreviewBtn')?.addEventListener('click', () => runReplaceInActiveFile(true));
  document.getElementById('fsReplaceApplyBtn')?.addEventListener('click', () => runReplaceInActiveFile(false));

  // Code / Markdown editor sync
  const ta = document.getElementById('fsCodeEditor');
  if (ta) {
    ta.addEventListener('input', () => {
      const tab = getActiveTab();
      if (!tab) return;
      tab.content = ta.value;
      tab.dirty = true;
      renderTabsBar();
      updateCodeGutter();
      updateCursorStatus();
      const pv = document.getElementById('fsPreviewPane');
      if (pv && !pv.classList.contains('hidden')) pv.innerHTML = renderSimpleMarkdown(ta.value);
    });
    ta.addEventListener('scroll', () => {
      const g = document.getElementById('fsCodeGutter');
      if (g) g.scrollTop = ta.scrollTop;
    });
    ta.addEventListener('keyup', updateCursorStatus);
    ta.addEventListener('click', updateCursorStatus);
    ta.addEventListener('keydown', (ev) => {
      if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 's') {
        ev.preventDefault();
        saveActiveTab(false);
      } else if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'f') {
        ev.preventDefault();
        document.getElementById('fsFindBar')?.classList.remove('hidden');
        document.getElementById('fsFindInput')?.focus();
      }
    });
  }

  // Markdown formatting bar buttons
  document.querySelectorAll('[data-fs-md]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const act = btn.getAttribute('data-fs-md');
      if (act === 'h1') insertMdSnippet('# ');
      else if (act === 'h2') insertMdSnippet('## ');
      else if (act === 'bold') insertMdSnippet('**', '**');
      else if (act === 'italic') insertMdSnippet('*', '*');
      else if (act === 'list') insertMdSnippet('- ');
      else if (act === 'code') insertMdSnippet('\n```\n', '\n```\n');
      else if (act === 'link') insertMdSnippet('[[', ']]');
      else if (act === 'table') insertMdSnippet('\n| Cột 1 | Cột 2 |\n| --- | --- |\n| Dữ liệu | Giá trị |\n');
    });
  });

  // Table Grid actions
  document.getElementById('fsSheetSel')?.addEventListener('change', (ev) => {
    const tab = getActiveTab();
    if (tab) openFile({ path: tab.path, item_id: tab.item_id, sheet: ev.target.value });
  });
  document.getElementById('fsTableFilterInput')?.addEventListener('input', () => {
    const tab = getActiveTab();
    if (tab) renderTableGrid(tab);
  });
  document.getElementById('fsTableAddRowBtn')?.addEventListener('click', () => {
    const tab = getActiveTab();
    if (!tab?.table) return;
    tab.table.rows.push(new Array(Math.max(1, tab.table.headers.length)).fill(''));
    tab.dirty = true;
    renderTabsBar();
    renderTableGrid(tab);
  });
  document.getElementById('fsTableAddColBtn')?.addEventListener('click', () => {
    const tab = getActiveTab();
    if (!tab?.table) return;
    tab.table.headers.push(`Cột ${tab.table.headers.length + 1}`);
    tab.table.rows.forEach((r) => r.push(''));
    tab.dirty = true;
    renderTabsBar();
    renderTableGrid(tab);
  });
  document.getElementById('fsTableToggleRawBtn')?.addEventListener('click', () => {
    const tab = getActiveTab();
    if (!tab) return;
    tab.rawTableMode = !tab.rawTableMode;
    renderActiveStage();
  });

  // Paginated Book / PDF / PPTX Reader controls
  document.getElementById('fsReaderPrevBtn')?.addEventListener('click', () => {
    const tab = getActiveTab();
    if (tab) loadDocumentPage(tab, Number(tab.data.page || 1) - 1);
  });
  document.getElementById('fsReaderNextBtn')?.addEventListener('click', () => {
    const tab = getActiveTab();
    if (tab) loadDocumentPage(tab, Number(tab.data.page || 1) + 1);
  });
  document.getElementById('fsReaderFontDownBtn')?.addEventListener('click', () => {
    const tab = getActiveTab();
    if (!tab) return;
    tab.readerFont = Math.max(12, tab.readerFont - 1);
    renderActiveStage();
  });
  document.getElementById('fsReaderFontUpBtn')?.addEventListener('click', () => {
    const tab = getActiveTab();
    if (!tab) return;
    tab.readerFont = Math.min(24, tab.readerFont + 1);
    renderActiveStage();
  });
  document.getElementById('fsReaderPdfModeBtn')?.addEventListener('click', () => {
    const tab = getActiveTab();
    if (!tab) return;
    tab.pdfNative = !tab.pdfNative;
    renderActiveStage();
  });
}

export function onOpenFileStudio() {
  loadBrowseFolder(fsState.curBrowsePath);
  loadTemplatesIfNeeded();
  renderTabsBar();
  renderActiveStage();
}

export function initFileStudioUi() {
  if (fsState.mounted) return;
  fsState.mounted = true;
  bindFileStudioEvents();
  globalThis.KASFileStudio = {
    onOpen: onOpenFileStudio,
    openFile,
    openCreateModal,
    saveActiveTab,
  };
}
