// KAS v2.0.0 — Tìm kiếm: phạm vi Tên / Nội dung / Tất cả + xuyên mọi kho, kết quả dùng cuộn ảo.
import { mountVirtualTable } from './virtual-list.js';

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fmt = (n) => Number(n || 0).toLocaleString('vi-VN');

let controller = null;
let hits = [];

function rowHtml(r, idx) {
  const badge = r.match === 'content' ? '<span class="pill info" title="Khớp trong nội dung">nội dung</span>' : '<span class="pill" title="Khớp tên tệp">tên</span>';
  const vault = r.vault_name ? `<span class="pill" style="margin-left:4px">${esc(r.vault_name)}</span>` : '';
  const page = r.page_no ? ` · tr.${r.page_no}` : '';
  const snippet = r.snippet ? `<div style="font-size:12px;color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:520px" title="${esc(r.snippet)}">${esc(r.snippet)}</div>` : '';
  return `<tr class="search-row" data-sidx="${idx}" style="height:${snippet ? 56 : 46}px">
    <td><strong style="display:block;max-width:420px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${esc(r.name)}">${esc(r.name)}</strong>${badge}${vault}<span style="font-size:11px;color:var(--muted)">${esc(page)}</span>${snippet}</td>
    <td style="color:var(--muted);max-width:260px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(r.parent_path)}</td>
    <td>${esc(r.size_human || '')}</td>
    <td><div class="row-actions">
      <button type="button" class="btn secondary sm" data-open="${idx}">Duyệt vị trí</button>
      ${r.url ? `<a class="btn secondary sm" href="${esc(r.url)}" target="_blank" rel="noopener">Mở Drive</a>` : ''}
    </div></td></tr>`;
}

export function searchOptions() {
  const scope = document.getElementById('searchScope')?.value || 'name';
  const allVaults = Boolean(document.getElementById('searchAllVaults')?.checked);
  return { scope, allVaults };
}

export async function runSearchV2() {
  const q = (document.getElementById('searchInput')?.value || '').trim();
  if (!q) return;
  const { scope, allVaults } = searchOptions();
  const url = `/api/search?q=${encodeURIComponent(q)}&scope=${scope}&limit=200${allVaults ? '&all_vaults=true' : ''}`;
  const { ok, data: d } = await globalThis.apiFetch(url);
  if (!ok) return;
  hits = d.results || [];
  const where = d.vaults_searched ? ` · ${d.vaults_searched.length} kho` : '';
  document.getElementById('searchMeta').textContent = `Tìm thấy ${fmt(d.count)} kết quả trong ${d.elapsed_ms} ms${where}`;

  const tbody = document.getElementById('searchBody');
  const wrap = tbody.closest('.table-wrap');
  if (controller) { controller.destroy(); controller = null; }
  if (!hits.length) {
    tbody.innerHTML = '<tr><td colspan="4" style="color:var(--muted);">Không có kết quả phù hợp.</td></tr>';
    return;
  }
  wrap.style.maxHeight = 'calc(100vh - 300px)';
  wrap.style.overflowY = 'auto';
  controller = mountVirtualTable({ wrap, tbody, items: hits, renderRow: rowHtml, colSpan: 4, overscan: 6 });
  if (!tbody.dataset.bound) {
    tbody.dataset.bound = '1';
    tbody.addEventListener('click', (ev) => {
      const btn = ev.target.closest('button[data-open]');
      if (!btn) return;
      const hit = hits[Number(btn.dataset.open)];
      if (hit) globalThis.openExplorerAt(hit.parent_path || '', hit.id || '');
    });
  }
}

export function initSearchUi() {
  const bar = document.querySelector('#tab-search .search-bar');
  if (!bar || document.getElementById('searchScope')) return;
  const box = document.createElement('div');
  box.style.cssText = 'display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin:-4px 0 10px;font-size:12.5px;color:var(--muted)';
  box.innerHTML = `
    <label>Phạm vi:
      <select id="searchScope" style="margin-left:4px">
        <option value="name">Tên tệp</option>
        <option value="content">Nội dung tài liệu</option>
        <option value="all">Tên + nội dung</option>
      </select>
    </label>
    <label style="display:inline-flex;gap:5px;align-items:center"><input type="checkbox" id="searchAllVaults" /> Tất cả kho</label>`;
  bar.insertAdjacentElement('afterend', box);
  globalThis.runSearch = runSearchV2;
}
