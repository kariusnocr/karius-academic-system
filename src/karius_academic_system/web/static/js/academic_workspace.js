// KAS v2.2.0 — Không gian Học thuật:
// 1. Explorer v2 Đọc–Ghi (Tạo thư mục, Đổi tên, Di chuyển, Cách ly, Kéo-thả tải lên, Chọn hàng loạt, Faceted Search)
// 2. Smart Views (Bases: Table / Gallery / Kanban trạng thái đọc)
// 3. Reader Studio Modal (Highlight đa màu, ghi chú lề, lưu vị trí đọc, xuất Obsidian Markdown & [[Wikilinks]] + Backlinks)
// 4. Thẻ phân cấp, Yêu thích & Trích dẫn (DOI / ISBN / arXiv / BibTeX / APA 7) trong khung Xem trước Explorer

const esc = (s) =>
  String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const STATUS_LABELS = {
  unread: 'Chưa đọc',
  reading: 'Đang đọc',
  done: 'Đã đọc',
  reference: 'Tham khảo',
};

let basesMode = 'explorer'; // 'explorer' | 'kanban'

function selectedEntry() {
  const st = globalThis._expState || {};
  if (Array.isArray(st.entries) && st.selectedIdx >= 0 && st.selectedIdx < st.entries.length) {
    return st.entries[st.selectedIdx];
  }
  return null;
}

function downloadFile(filename, content, mime = 'text/markdown;charset=utf-8') {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// -- 1. Explorer v2 Read-Write Toolbar + Drag & Drop Upload + Facets + Bases Kanban --
async function handleMkdir() {
  const name = prompt('Nhập tên thư mục mới:');
  if (!name || !name.trim()) return;
  const parent_path = (globalThis._expState && globalThis._expState.path) || '';
  const { ok, data } = await globalThis.apiFetch('/api/explorer/mkdir', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ parent_path, name: name.trim() }),
  });
  if (!ok || !data?.ok) {
    alert(data?.error || data?.detail || 'Không tạo được thư mục.');
    return;
  }
  if (typeof globalThis.reloadExplorer === 'function') globalThis.reloadExplorer();
}

async function handleRenameSelected() {
  const it = selectedEntry();
  if (!it) {
    alert('Hãy chọn một tệp hoặc thư mục trước khi đổi tên.');
    return;
  }
  const next = prompt('Đổi tên thành:', it.name);
  if (!next || !next.trim() || next.trim() === it.name) return;
  const { ok, data } = await globalThis.apiFetch('/api/explorer/rename', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ id: it.id || '', path: it.path || '', new_name: next.trim() }),
  });
  if (!ok || !data?.ok) {
    alert(data?.error || data?.detail || 'Không thể đổi tên.');
    return;
  }
  if (typeof globalThis.reloadExplorer === 'function') globalThis.reloadExplorer();
}

async function handleMoveSelected() {
  const it = selectedEntry();
  if (!it) {
    alert('Hãy chọn một mục để di chuyển.');
    return;
  }
  const dest = prompt('Nhập đường dẫn thư mục đích (tương đối trong kho, bỏ trống = thư mục gốc):', '');
  if (dest === null) return;
  const { ok, data } = await globalThis.apiFetch('/api/explorer/move', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ items: [it.id || it.path], dest_path: dest.trim() }),
  });
  if (!ok || !data?.ok) {
    alert((data?.errors || []).join('\n') || data?.error || data?.detail || 'Không thể di chuyển.');
    return;
  }
  if (typeof globalThis.reloadExplorer === 'function') globalThis.reloadExplorer();
}

async function handleQuarantineSelected() {
  const it = selectedEntry();
  if (!it) {
    alert('Hãy chọn một mục để chuyển vào vùng cách ly an toàn.');
    return;
  }
  if (!confirm(`Chuyển "${it.name}" vào vùng cách ly an toàn (.kas_quarantine)? Bạn luôn có thể Hoàn tác trong Sổ cái.`)) return;
  const { ok, data } = await globalThis.apiFetch('/api/explorer/quarantine', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ items: [it.id || it.path] }),
  });
  if (!ok || !data?.ok) {
    alert((data?.errors || []).join('\n') || data?.error || data?.detail || 'Không thể cách ly mục đã chọn.');
    return;
  }
  if (typeof globalThis.reloadExplorer === 'function') globalThis.reloadExplorer();
}

async function uploadFilesToCurrentFolder(fileList) {
  if (!fileList || !fileList.length) return;
  const curPath = (globalThis._expState && globalThis._expState.path) || '';
  const fd = new FormData();
  for (const f of fileList) fd.append('file', f, f.name);
  const resp = await fetch('/api/explorer/upload-to?path=' + encodeURIComponent(curPath), { method: 'POST', body: fd });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok || !data?.ok) {
    alert(data?.detail || 'Lỗi tải tệp lên.');
    return;
  }
  if (typeof globalThis.reloadExplorer === 'function') globalThis.reloadExplorer();
}

async function renderBasesKanban() {
  const box = document.getElementById('explorerEntries');
  if (!box) return;
  const { ok, data } = await globalThis.apiFetch('/api/bases/view?mode=kanban&limit=200');
  if (!ok || !data?.columns) return;
  const cols = data.columns;
  const statuses = ['unread', 'reading', 'done', 'reference'];
  box.innerHTML =
    `<div class="kas-kanban" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px;padding:10px;">` +
    statuses
      .map((st) => {
        const items = cols[st] || [];
        const cards = items
          .slice(0, 40)
          .map(
            (it) => `
          <div class="card" style="padding:10px;margin-bottom:8px;cursor:pointer;" data-kb-path="${esc(it.parent_path)}" data-kb-id="${esc(it.item_id)}">
            <div style="font-size:12.5px;font-weight:600;word-break:break-word;">${it.is_starred ? '★ ' : ''}${esc(it.name)}</div>
            <div style="font-size:11px;color:var(--muted);margin-top:4px;">${esc(it.parent_path || '/')}</div>
            ${it.tags?.length ? `<div style="margin-top:5px;display:flex;gap:4px;flex-wrap:wrap;">${it.tags.slice(0, 3).map((t) => `<span class="pill" style="font-size:10px;">#${esc(t)}</span>`).join('')}</div>` : ''}
          </div>`
          )
          .join('');
        return `<div style="background:var(--surface-2,rgba(255,255,255,0.03));border:1px solid var(--border);border-radius:10px;padding:10px;">
          <div style="font-size:12px;font-weight:700;margin-bottom:8px;display:flex;justify-content:space-between;">
            <span>${esc(STATUS_LABELS[st] || st)}</span><span class="pill">${items.length}</span>
          </div>${cards || '<div style="font-size:11.5px;color:var(--muted);">Trống</div>'}</div>`;
      })
      .join('') +
    `</div>`;
  box.querySelectorAll('[data-kb-id]').forEach((el) => {
    el.addEventListener('click', () => {
      basesMode = 'explorer';
      if (typeof globalThis.openExplorerAt === 'function') {
        globalThis.openExplorerAt(el.getAttribute('data-kb-path') || '', el.getAttribute('data-kb-id') || '');
      }
    });
  });
}

async function runFacetedFilter() {
  const cat = document.getElementById('expFacetCat')?.value || '';
  const st = document.getElementById('expFacetStatus')?.value || '';
  const tag = (document.getElementById('expFacetTag')?.value || '').trim();
  const starred = document.getElementById('expFacetStar')?.checked ? 'true' : '';
  if (!cat && !st && !tag && !starred) {
    if (typeof globalThis.reloadExplorer === 'function') globalThis.reloadExplorer();
    return;
  }
  const qs = new URLSearchParams();
  if (cat) qs.set('category', cat);
  if (st) qs.set('reading_status', st);
  if (tag) qs.set('tag', tag);
  if (starred) qs.set('starred', 'true');
  const { ok, data } = await globalThis.apiFetch('/api/explorer/facets?' + qs.toString());
  if (!ok || !data?.items) return;
  const box = document.getElementById('explorerEntries');
  if (!box) return;
  box.innerHTML =
    `<div style="padding:10px;font-size:12px;color:var(--muted);">Bộ lọc đa chiều: tìm thấy <strong>${data.total}</strong> tài liệu khớp</div>` +
    `<div style="padding:0 10px 10px;display:flex;flex-direction:column;gap:6px;">` +
    data.items
      .slice(0, 120)
      .map(
        (it) => `
      <button type="button" class="btn secondary sm" data-fc-path="${esc(it.parent_path)}" data-fc-id="${esc(it.item_id)}" style="display:flex;justify-content:space-between;align-items:center;text-align:left;width:100%;">
        <span>${it.is_starred ? '★ ' : ''}<strong>${esc(it.name)}</strong> <span style="color:var(--muted);font-size:11px;">· ${esc(STATUS_LABELS[it.reading_status] || it.reading_status)}</span></span>
        <span class="pill" style="font-size:10.5px;">${esc(it.size_human || '')}</span>
      </button>`
      )
      .join('') +
    `</div>`;
  box.querySelectorAll('[data-fc-id]').forEach((el) => {
    el.addEventListener('click', () => {
      if (typeof globalThis.openExplorerAt === 'function') {
        globalThis.openExplorerAt(el.getAttribute('data-fc-path') || '', el.getAttribute('data-fc-id') || '');
      }
    });
  });
}

function mountExplorerV2Toolbar() {
  const entriesBox = document.getElementById('explorerEntries');
  if (!entriesBox || document.getElementById('expV2Toolbar')) return;

  const bar = document.createElement('div');
  bar.id = 'expV2Toolbar';
  bar.style.cssText = 'display:flex;gap:6px;align-items:center;flex-wrap:wrap;padding:8px 10px;border-bottom:1px solid var(--border);font-size:12px;';
  bar.innerHTML = `
    <button type="button" class="btn sm" id="expBtnNewFile">+ Tệp mới</button>
    <button type="button" class="btn secondary sm" id="expBtnMkdir">+ Thư mục</button>
    <button type="button" class="btn secondary sm" id="expBtnRename">Đổi tên</button>
    <button type="button" class="btn secondary sm" id="expBtnMove">Di chuyển</button>
    <button type="button" class="btn secondary sm" id="expBtnQuarantine">Cách ly</button>
    <label class="btn secondary sm" style="cursor:pointer;margin:0;">Tải tệp lên<input type="file" id="expFileUploadInp" multiple style="display:none;" /></label>
    <button type="button" class="btn secondary sm" id="expBtnKanban">Kanban Đọc</button>
    <span style="flex:1;"></span>
    <select id="expFacetCat" style="font-size:11.5px;padding:3px 6px;">
      <option value="">Mọi loại</option>
      <option value="pdf">PDF</option>
      <option value="ebook">EPUB/Ebook</option>
      <option value="office">Office</option>
      <option value="image">Ảnh</option>
      <option value="audio">Âm thanh</option>
      <option value="video">Video</option>
    </select>
    <select id="expFacetStatus" style="font-size:11.5px;padding:3px 6px;">
      <option value="">Mọi trạng thái</option>
      <option value="unread">Chưa đọc</option>
      <option value="reading">Đang đọc</option>
      <option value="done">Đã đọc</option>
      <option value="reference">Tham khảo</option>
    </select>
    <input type="text" id="expFacetTag" placeholder="Lọc #thẻ..." style="width:105px;font-size:11.5px;padding:3px 6px;" />
    <label style="display:inline-flex;gap:4px;align-items:center;font-size:11.5px;"><input type="checkbox" id="expFacetStar" /> ★</label>`;
  entriesBox.insertAdjacentElement('beforebegin', bar);

  document.getElementById('expBtnNewFile')?.addEventListener('click', () => {
    const curDir = (globalThis._expState && globalThis._expState.path) || '';
    if (globalThis.KASFileStudio && typeof globalThis.KASFileStudio.openCreateModal === 'function') {
      globalThis.KASFileStudio.openCreateModal(curDir);
    }
  });
  document.getElementById('expBtnMkdir')?.addEventListener('click', handleMkdir);
  document.getElementById('expBtnRename')?.addEventListener('click', handleRenameSelected);
  document.getElementById('expBtnMove')?.addEventListener('click', handleMoveSelected);
  document.getElementById('expBtnQuarantine')?.addEventListener('click', handleQuarantineSelected);
  document.getElementById('expFileUploadInp')?.addEventListener('change', (ev) => {
    uploadFilesToCurrentFolder(ev.target.files);
    ev.target.value = '';
  });
  document.getElementById('expBtnKanban')?.addEventListener('click', () => {
    basesMode = basesMode === 'kanban' ? 'explorer' : 'kanban';
    if (basesMode === 'kanban') renderBasesKanban();
    else if (typeof globalThis.reloadExplorer === 'function') globalThis.reloadExplorer();
  });
  for (const id of ['expFacetCat', 'expFacetStatus', 'expFacetStar']) {
    document.getElementById(id)?.addEventListener('change', runFacetedFilter);
  }
  document.getElementById('expFacetTag')?.addEventListener('keydown', (ev) => {
    if (ev.key === 'Enter') runFacetedFilter();
  });

  // Hỗ trợ Drag & Drop tệp trực tiếp vào khung danh sách Explorer
  entriesBox.addEventListener('dragover', (ev) => {
    ev.preventDefault();
    entriesBox.style.outline = '2px dashed var(--accent, #6366f1)';
  });
  entriesBox.addEventListener('dragleave', () => {
    entriesBox.style.outline = '';
  });
  entriesBox.addEventListener('drop', (ev) => {
    ev.preventDefault();
    entriesBox.style.outline = '';
    if (ev.dataTransfer?.files?.length) uploadFilesToCurrentFolder(ev.dataTransfer.files);
  });
}

// -- 2. Reader Studio Modal (Highlight + Ghi chú Obsidian [[Wikilinks]] + Vị trí đọc) --
async function openReaderStudio(entry) {
  if (!entry || !entry.id) return;
  let modal = document.getElementById('kasReaderModal');
  if (!modal) {
    modal = document.createElement('div');
    modal.id = 'kasReaderModal';
    modal.style.cssText = 'position:fixed;inset:0;z-index:9999;background:rgba(8,10,16,0.82);display:flex;align-items:center;justify-content:center;padding:16px;';
    document.body.appendChild(modal);
  }
  modal.style.display = 'flex';
  modal.innerHTML = `
    <div style="background:var(--bg,#0c0e12);border:1px solid var(--border);border-radius:14px;width:min(1100px,96vw);height:min(86vh,820px);display:flex;flex-direction:column;overflow:hidden;">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;padding:12px 16px;border-bottom:1px solid var(--border);">
        <strong style="font-size:14px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">Reader Studio · ${esc(entry.name)}</strong>
        <div style="display:flex;gap:8px;align-items:center;">
          <select id="rdStatusSel" style="font-size:12px;padding:4px 8px;">
            <option value="unread">Chưa đọc</option>
            <option value="reading">Đang đọc</option>
            <option value="done">Đã đọc</option>
            <option value="reference">Tham khảo</option>
          </select>
          <button type="button" class="btn secondary sm" id="rdExportObsidianBtn">Xuất Obsidian (.md)</button>
          <button type="button" class="btn secondary sm" id="rdCloseBtn">Đóng</button>
        </div>
      </div>
      <div style="flex:1;display:grid;grid-template-columns:1.35fr 1fr;min-height:0;">
        <div id="rdContentPane" style="overflow:auto;padding:14px;border-right:1px solid var(--border);"></div>
        <div style="overflow:auto;padding:14px;display:flex;flex-direction:column;gap:12px;">
          <div>
            <div style="font-size:12.5px;font-weight:650;margin-bottom:6px;">Highlight &amp; Ghi chú lề</div>
            <div style="display:flex;gap:6px;margin-bottom:6px;">
              <input type="text" id="rdAnnLocator" placeholder="Vị trí (vd: page:3)" style="width:120px;font-size:12px;padding:4px 6px;" />
              <select id="rdAnnColor" style="font-size:12px;padding:4px 6px;">
                <option value="yellow">Vàng</option><option value="green">Xanh lá</option><option value="blue">Xanh dương</option><option value="red">Đỏ</option><option value="purple">Tím</option>
              </select>
            </div>
            <textarea id="rdAnnQuote" rows="2" placeholder="Đoạn trích dẫn (highlight)..." style="width:100%;font-size:12px;margin-bottom:6px;"></textarea>
            <textarea id="rdAnnNote" rows="2" placeholder="Ghi chú lề Markdown (hỗ trợ [[Wikilinks]])..." style="width:100%;font-size:12px;margin-bottom:6px;"></textarea>
            <button type="button" class="btn sm" id="rdAddAnnBtn">Lưu Highlight</button>
            <div id="rdAnnList" style="margin-top:8px;display:flex;flex-direction:column;gap:6px;"></div>
          </div>
          <div style="border-top:1px solid var(--border);padding-top:10px;">
            <div style="font-size:12.5px;font-weight:650;margin-bottom:6px;">Ghi chú Markdown (<code>[[Wikilinks]]</code> + Backlinks)</div>
            <input type="text" id="rdNoteTitle" placeholder="Tiêu đề ghi chú..." style="width:100%;font-size:12px;margin-bottom:6px;padding:4px 6px;" />
            <textarea id="rdNoteBody" rows="3" placeholder="Viết ghi chú... Liên kết bằng [[Tên Ghi Chú Khác]]" style="width:100%;font-size:12px;margin-bottom:6px;"></textarea>
            <button type="button" class="btn secondary sm" id="rdSaveNoteBtn">Lưu Ghi chú</button>
            <div id="rdNotesList" style="margin-top:8px;display:flex;flex-direction:column;gap:6px;"></div>
          </div>
        </div>
      </div>
    </div>`;

  document.getElementById('rdCloseBtn')?.addEventListener('click', () => { modal.style.display = 'none'; });

  // Nạp nội dung xem trực tiếp (PDF iframe hoặc văn bản)
  const cPane = document.getElementById('rdContentPane');
  if (entry.category === 'pdf' && entry.path) {
    cPane.innerHTML = `<iframe src="/api/explorer/raw?path=${encodeURIComponent(entry.path)}" style="width:100%;height:100%;border:0;border-radius:8px;background:#fff;"></iframe>`;
  } else {
    const pv = (globalThis._expState && globalThis._expState.lastPreviewText) || 'Nhấn xem trước hoặc trích xuất nội dung để đọc toàn văn.';
    cPane.innerHTML = `<pre style="white-space:pre-wrap;font-family:inherit;line-height:1.65;font-size:13px;">${esc(pv)}</pre>`;
  }

  async function refreshAnnsAndNotes() {
    const [aRes, nRes] = await Promise.all([
      globalThis.apiFetch(`/api/annotations?item_id=${encodeURIComponent(entry.id)}`),
      globalThis.apiFetch(`/api/notes?item_id=${encodeURIComponent(entry.id)}`),
    ]);
    const aList = document.getElementById('rdAnnList');
    if (aList && aRes.ok) {
      aList.innerHTML = (aRes.data.annotations || [])
        .map(
          (a) => `<div style="border-left:3px solid ${esc(a.color || 'yellow')};padding:6px 8px;background:rgba(255,255,255,0.03);border-radius:6px;font-size:12px;">
            <div style="color:var(--muted);font-size:11px;">${esc(a.locator || 'chunk:0')}</div>
            ${a.quote_text ? `<div style="font-style:italic;">"${esc(a.quote_text)}"</div>` : ''}
            ${a.note_md ? `<div style="margin-top:3px;">${esc(a.note_md)}</div>` : ''}
          </div>`
        )
        .join('') || '<div style="font-size:11.5px;color:var(--muted);">Chưa có highlight.</div>';
    }
    const nList = document.getElementById('rdNotesList');
    if (nList && nRes.ok) {
      nList.innerHTML = (nRes.data.notes || [])
        .map(
          (n) => `<div style="padding:6px 8px;border:1px solid var(--border);border-radius:6px;font-size:12px;cursor:pointer;" data-rd-open-note="${esc(n.note_id)}">
            <strong>[[${esc(n.title)}]]</strong>
            <div style="color:var(--muted);font-size:11px;margin-top:2px;">Liên kết: ${esc((n.links || []).join(', ') || 'không')}</div>
          </div>`
        )
        .join('') || '<div style="font-size:11.5px;color:var(--muted);">Chưa có ghi chú liên kết.</div>';
      nList.querySelectorAll('[data-rd-open-note]').forEach((el) => {
        el.addEventListener('click', () => {
          modal.style.display = 'none';
          if (typeof globalThis.openTab === 'function') globalThis.openTab('brain');
          if (globalThis.KASBrain && typeof globalThis.KASBrain.openNoteById === 'function') {
            globalThis.KASBrain.openNoteById(el.getAttribute('data-rd-open-note'));
          }
        });
      });
    }
  }

  document.getElementById('rdStatusSel')?.addEventListener('change', async (ev) => {
    await globalThis.apiFetch('/api/reader/state', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ item_id: entry.id, reading_status: ev.target.value }),
    });
  });

  document.getElementById('rdAddAnnBtn')?.addEventListener('click', async () => {
    const quote_text = document.getElementById('rdAnnQuote')?.value.trim() || '';
    const note_md = document.getElementById('rdAnnNote')?.value.trim() || '';
    const locator = document.getElementById('rdAnnLocator')?.value.trim() || 'page:1';
    const color = document.getElementById('rdAnnColor')?.value || 'yellow';
    if (!quote_text && !note_md) return;
    await globalThis.apiFetch('/api/annotations', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ item_id: entry.id, locator, quote_text, note_md, color }),
    });
    document.getElementById('rdAnnQuote').value = '';
    document.getElementById('rdAnnNote').value = '';
    refreshAnnsAndNotes();
  });

  document.getElementById('rdSaveNoteBtn')?.addEventListener('click', async () => {
    const title = document.getElementById('rdNoteTitle')?.value.trim() || '';
    const body_md = document.getElementById('rdNoteBody')?.value.trim() || '';
    if (!title) return;
    await globalThis.apiFetch('/api/notes', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ item_id: entry.id, title, body_md }),
    });
    document.getElementById('rdNoteTitle').value = '';
    document.getElementById('rdNoteBody').value = '';
    refreshAnnsAndNotes();
  });

  document.getElementById('rdExportObsidianBtn')?.addEventListener('click', async () => {
    const { ok, data } = await globalThis.apiFetch(`/api/reader/export-md?item_id=${encodeURIComponent(entry.id)}`);
    if (ok && data?.markdown) downloadFile(data.filename || 'kas_notes.md', data.markdown);
  });

  refreshAnnsAndNotes();
}

// -- 3. Gắn thanh Reader Studio + Mạng Liên Kết + Thẻ + Sao + Trích dẫn vào Explorer Preview --
function hookExplorerAcademicPanel() {
  const origPreview = globalThis.loadExplorerPreview;
  if (typeof origPreview !== 'function' || origPreview._kasAcademicWrapped) return;
  const wrapped = async function (entry, opts) {
    const res = await origPreview(entry, opts);
    if (!entry || entry.is_folder || !entry.id) return res;
    const pane = document.getElementById('explorerPreviewPane');
    if (!pane) return res;
    const oldBox = pane.querySelector('#explorerAcademicBox');
    if (oldBox) oldBox.remove();

    const box = document.createElement('div');
    box.id = 'explorerAcademicBox';
    box.style.cssText = 'margin-top:12px;padding-top:12px;border-top:1px solid var(--border);display:flex;flex-direction:column;gap:8px;';
    box.innerHTML = `
      <div class="row-actions">
        <button type="button" class="btn sm" id="pvOpenFileStudioBtn">Đọc &amp; Sửa Tệp (File Studio)</button>
        <button type="button" class="btn secondary sm" id="pvOpenReaderBtn">Reader &amp; Ghi chú</button>
        <button type="button" class="btn secondary sm" id="pvOpenGraphBtn">Mạng liên kết (Graph)</button>
        <button type="button" class="btn secondary sm" id="pvSynthLitBtn">Tổng hợp Lit-Note</button>
        <button type="button" class="btn secondary sm" id="pvStarBtn">★ Yêu thích</button>
        <button type="button" class="btn secondary sm" id="pvTagBtn">+ Gắn thẻ</button>
        <button type="button" class="btn secondary sm" id="pvCiteBtn">Tra DOI/ISBN</button>
      </div>
      <div id="pvAcademicMeta" style="font-size:11.5px;color:var(--muted);"></div>`;
    pane.appendChild(box);

    box.querySelector('#pvOpenFileStudioBtn')?.addEventListener('click', () => {
      if (globalThis.KASFileStudio && typeof globalThis.KASFileStudio.openFile === 'function') {
        globalThis.KASFileStudio.openFile({ path: entry.path || '', item_id: entry.id || '' });
      }
    });
    box.querySelector('#pvOpenReaderBtn')?.addEventListener('click', () => openReaderStudio(entry));
    box.querySelector('#pvOpenGraphBtn')?.addEventListener('click', () => {
      if (globalThis.KASBrain && typeof globalThis.KASBrain.openLocalGraphForDoc === 'function') {
        globalThis.KASBrain.openLocalGraphForDoc(entry);
      } else if (typeof globalThis.openTab === 'function') {
        globalThis.openTab('brain');
      }
    });
    box.querySelector('#pvSynthLitBtn')?.addEventListener('click', async () => {
      const { ok, data } = await globalThis.apiFetch('/api/brain/synthesize-doc', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ item_id: entry.id, save: true }),
      });
      if (ok && data?.note) {
        box.querySelector('#pvAcademicMeta').textContent = `Đã tổng hợp: [[${data.note.title}]] (${data.annotation_count || 0} highlight)`;
        if (typeof globalThis.showToast === 'function') globalThis.showToast(`Đã tạo Literature Note "${data.note.title}"!`, 'ok');
      }
    });
    box.querySelector('#pvStarBtn')?.addEventListener('click', async () => {
      await globalThis.apiFetch('/api/documents/star', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ item_id: entry.id, starred: true }),
      });
      box.querySelector('#pvAcademicMeta').textContent = 'Đã đánh dấu Yêu thích ★';
    });
    box.querySelector('#pvTagBtn')?.addEventListener('click', async () => {
      const raw = prompt('Nhập thẻ phân cấp (cách nhau bằng dấu phẩy, vd: hoc-thuat/triet-hoc, kant):');
      if (!raw || !raw.trim()) return;
      const tags = raw.split(',').map((t) => t.trim()).filter(Boolean);
      const { ok, data } = await globalThis.apiFetch('/api/documents/tags', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ item_id: entry.id, tags }),
      });
      if (ok && data?.tags) {
        box.querySelector('#pvAcademicMeta').textContent = 'Thẻ: ' + data.tags.map((t) => `#${t.name}`).join(' ');
      }
    });
    box.querySelector('#pvCiteBtn')?.addEventListener('click', async () => {
      const idStr = prompt('Nhập DOI (10.xxxx/...), ISBN-13 hoặc arXiv ID:');
      if (!idStr || !idStr.trim()) return;
      const val = idStr.trim();
      const payload = val.startsWith('10.') ? { doi: val, save_for: entry.id } : { text: val, save_for: entry.id };
      const { ok, data } = await globalThis.apiFetch('/api/citations/lookup', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      box.querySelector('#pvAcademicMeta').textContent = ok && data?.citation
        ? `Trích dẫn [${data.citation.cite_key}]: ${data.citation.title} (${data.citation.year || 'n.d.'})`
        : (data?.error || 'Không tra cứu được mã định danh.');
    });
    return res;
  };
  wrapped._kasAcademicWrapped = true;
  globalThis.loadExplorerPreview = wrapped;
}

export function initAcademicWorkspaceUi() {
  mountExplorerV2Toolbar();
  hookExplorerAcademicPanel();
}
