/* ==========================================================================
   Karius Academic System (KAS) v1.9.0 — Desktop & Android Material 3 Engine
   Modular Vanilla JS · Zero External Dependencies · Offline, Mobile & SAC Safe
   ========================================================================== */

const fmt = (n) => Number(n || 0).toLocaleString('vi-VN');
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({
  '&': '&amp;',
  '<': '&lt;',
  '>': '&gt;',
  '"': '&quot;',
  "'": '&#39;',
}[c]));

let _vaultsCache = [];
let _rulesPayload = null;
let _aiPayload = null;
let _chatHistory = [];
let _cmdHistory = [];
let _cmdHistIdx = -1;
let _latestUpdateInfo = null;
let _lastDownloadedApk = null;
let _logFilterTimer = null;
let _clientErrSent = 0;

function reportClientLog(level, category, message, detail = '', tb = '') {
  if (_clientErrSent >= 20) return;
  _clientErrSent += 1;
  try {
    fetch('/api/logs/client', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        level: level || 'ERROR',
        category: category || 'frontend',
        source: window.KASAndroid ? 'android-webview' : 'web-ui',
        message: String(message || 'Lỗi giao diện không xác định').slice(0, 600),
        detail: String(detail || '').slice(0, 800),
        traceback: String(tb || '').slice(0, 3000),
      }),
    }).catch(() => {});
  } catch (_e) {
    // ignore logger transport failures
  }
}

function installClientErrorLogger() {
  if (window._kasErrLoggerInstalled) return;
  window._kasErrLoggerInstalled = true;
  window.addEventListener('error', (ev) => {
    const msg = ev && ev.message ? ev.message : 'Uncaught window error';
    const src = ev && ev.filename ? `${ev.filename}:${ev.lineno || 0}:${ev.colno || 0}` : '';
    const stack = ev && ev.error && ev.error.stack ? String(ev.error.stack) : '';
    reportClientLog('ERROR', 'frontend_error', msg, src, stack);
  });
  window.addEventListener('unhandledrejection', (ev) => {
    const reason = ev && ev.reason;
    const msg = reason instanceof Error ? reason.message : String(reason || 'Unhandled Promise rejection');
    const stack = reason instanceof Error && reason.stack ? String(reason.stack) : '';
    reportClientLog('ERROR', 'frontend_promise', msg, 'unhandledrejection', stack);
  });
}

/* ==================== NAVIGATION METADATA ==================== */

const NAV_META = {
  overview: { group: 'Kho Tri Thức', label: 'Tổng quan', desc: 'Chỉ số kho, phân bố dung lượng & tác vụ nhanh' },
  explorer: { group: 'Kho Tri Thức', label: 'Duyệt Kho', desc: 'Di chuyển giữa các thư mục/tệp & xem trước trực tiếp' },
  editor:   { group: 'Kho Tri Thức', label: 'Đọc & Sửa Tệp', desc: 'KAS File Studio: đọc phân trang & chỉnh sửa tệp đa định dạng kèm Diff & Lịch sử' },
  studio:   { group: 'Kho Tri Thức', label: 'Xưởng Số Hóa', desc: 'KAS Digitizer Studio: OCR 2 cột, HTR hậu kiểm, ASR, Batch/Cuốn chiếu & xuất DOCX/PDF/EPUB/LaTeX/Second Brain' },
  brain:    { group: 'Kho Tri Thức', label: 'Mạng Tri Thức', desc: 'Second Brain kiểu Obsidian, Đồ thị Tri thức, [[Wikilinks]] & Backlinks' },
  vaults:   { group: 'Kho Tri Thức', label: 'Kho Dữ Liệu', desc: 'Kết nối đa kho Local FS & Google Drive' },
  search:   { group: 'Kho Tri Thức', label: 'Tìm kiếm FTS5', desc: 'Tra cứu toàn văn SQLite FTS5 có dấu & không dấu' },
  catalog:  { group: 'Quản trị & Chuẩn hóa', label: 'Danh Mục V7', desc: 'Chuẩn hóa & tinh gọn bảng danh mục thông minh' },
  rules:    { group: 'Quản trị & Chuẩn hóa', label: 'Quy Tắc Đặt Tên', desc: 'Tùy chỉnh preset, regex & bộ thử thời gian thực' },
  audit:    { group: 'Quản trị & Chuẩn hóa', label: 'Kiểm toán', desc: 'Phát hiện sai chuẩn tên, rác hệ thống & cấu trúc' },
  undo:     { group: 'Quản trị & Chuẩn hóa', label: 'Hoàn tác', desc: 'Nhật kí Unified Undo Journal theo từng kho' },
  ai:       { group: 'Trợ Lý & Công cụ', label: 'Trợ Lý AI & Agent', desc: 'Chatbot nội bộ, LLM API & máy chủ MCP' },
  console:  { group: 'Trợ Lý & Công cụ', label: 'Dòng Lệnh (Console)', desc: 'Chạy mọi lệnh kas trực tiếp không cần PowerShell' },
  account:  { group: 'Hệ thống', label: 'Tài Khoản & Kết Nối', desc: 'Khóa ứng dụng, Google Drive OAuth, GitHub & Webhook' },
  doctor:   { group: 'Hệ thống', label: 'Chẩn đoán & Tự cài', desc: 'Kiểm tra môi trường, tự cài CLI & OCR Tiếng Việt' },
  settings: { group: 'Hệ thống', label: 'Cài Đặt & Cập Nhật', desc: 'Giao diện, Auto-Update SHA-256 & Gỡ cài đặt an toàn' },
};

/* ==================== CORE FETCH & AUTH GUARD ==================== */

async function apiFetch(url, opts) {
  const reqOpts = Object.assign({}, opts || {});
  const hdrs = Object.assign({ 'X-KAS-Requested-With': 'fetch' }, reqOpts.headers || {});
  reqOpts.headers = hdrs;
  const r = await fetch(url, reqOpts);
  const data = await r.json().catch(() => ({}));
  if (r.status === 401 && data.lan_pairing_required) {
    const lanOv = document.getElementById('lanPairOverlay');
    if (lanOv) lanOv.classList.add('open');
  } else if (r.status === 401 && data.locked) {
    const ov = document.getElementById('lockOverlay');
    if (ov) ov.classList.add('open');
  }
  return { ok: r.ok, status: r.status, data };
}

/* ==================== TOAST NOTIFICATIONS ==================== */

function showToast(message, type = 'info', ttl = 3800) {
  const stack = document.getElementById('toastStack');
  if (!stack) return;
  const el = document.createElement('div');
  el.className = `toast ${type}`;
  el.setAttribute('role', 'status');
  el.innerHTML = `<span>${esc(message)}</span><button class="toast-close" aria-label="Đóng">&times;</button>`;
  const close = () => {
    el.style.opacity = '0';
    el.style.transform = 'translateY(6px)';
    el.style.transition = 'opacity 140ms, transform 140ms';
    setTimeout(() => el.remove(), 150);
  };
  el.querySelector('.toast-close').addEventListener('click', close);
  stack.appendChild(el);
  if (ttl > 0) setTimeout(close, ttl);
}

/* ==================== CUSTOM CONFIRM / PROMPT MODAL ==================== */

let _confirmResolve = null;

function closeConfirmModal(result) {
  const ov = document.getElementById('confirmOverlay');
  if (ov) ov.classList.remove('open');
  const fn = _confirmResolve;
  _confirmResolve = null;
  if (typeof fn === 'function') fn(result);
}

function showConfirmModal({
  title = 'Xác nhận thao tác',
  message = '',
  confirmText = 'Xác nhận',
  cancelText = 'Hủy bỏ',
  danger = false,
  requireTyped = '',
  placeholder = '',
} = {}) {
  return new Promise((resolve) => {
    const ov = document.getElementById('confirmOverlay');
    const titleEl = document.getElementById('confirmTitle');
    const msgEl = document.getElementById('confirmMessage');
    const typedWrap = document.getElementById('confirmTypedWrap');
    const typedLbl = document.getElementById('confirmTypedLabel');
    const typedInp = document.getElementById('confirmTypedInput');
    const cancelBtn = document.getElementById('confirmCancelBtn');
    const okBtn = document.getElementById('confirmOkBtn');

    if (!ov) {
      resolve(false);
      return;
    }
    _confirmResolve = resolve;
    titleEl.textContent = title;
    msgEl.textContent = message;
    cancelBtn.textContent = cancelText;
    okBtn.textContent = confirmText;
    okBtn.className = danger ? 'btn danger' : 'btn';

    const expected = String(requireTyped || '').trim().toUpperCase();
    if (expected) {
      typedWrap.style.display = 'block';
      typedLbl.innerHTML = `Nhập chính xác <code>${esc(expected)}</code> để tiếp tục:`;
      typedInp.value = '';
      typedInp.placeholder = placeholder || expected;
      okBtn.disabled = true;
      typedInp.oninput = () => {
        okBtn.disabled = typedInp.value.trim().toUpperCase() !== expected;
      };
      typedInp.onkeydown = (e) => {
        if (e.key === 'Enter' && !okBtn.disabled) closeConfirmModal(true);
      };
    } else {
      typedWrap.style.display = 'none';
      typedInp.value = '';
      typedInp.oninput = null;
      typedInp.onkeydown = null;
      okBtn.disabled = false;
    }

    cancelBtn.onclick = () => closeConfirmModal(false);
    okBtn.onclick = () => closeConfirmModal(true);
    ov.classList.add('open');
    setTimeout(() => {
      if (expected) typedInp.focus();
      else okBtn.focus();
    }, 30);
  });
}

/* ==================== SIDEBAR, NAVIGATION & THEME ==================== */

function restoreSidebarState() {
  const shell = document.getElementById('appShell');
  if (!shell) return;
  try {
    if (localStorage.getItem('kas_sidebar_collapsed') === '1') {
      shell.classList.add('sidebar-collapsed');
    }
  } catch (_e) {
    // ignore storage errors
  }
}

function toggleSidebar() {
  const shell = document.getElementById('appShell');
  if (!shell) return;
  const collapsed = shell.classList.toggle('sidebar-collapsed');
  try {
    localStorage.setItem('kas_sidebar_collapsed', collapsed ? '1' : '0');
  } catch (_e) {
    // ignore storage errors
  }
}

function toggleMobileNav() {
  const shell = document.getElementById('appShell');
  if (!shell) return;
  const open = shell.classList.toggle('mobile-nav-open');
  if (open) closeExplorerMobileSheets();
  triggerAndroidHaptic();
}

function closeMobileNav() {
  const shell = document.getElementById('appShell');
  if (shell) shell.classList.remove('mobile-nav-open');
}

function updateThemeButton(theme) {
  syncAndroidSystemChrome(theme);
  const btn = document.getElementById('themeToggleBtn');
  if (!btn) return;
  const isLight = theme === 'light';
  btn.title = isLight ? 'Chuyển sang giao diện Tối (Obsidian Ink)' : 'Chuyển sang giao diện Sáng (Archival Paper)';
  btn.setAttribute('aria-label', btn.title);
  btn.innerHTML = isLight
    ? '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>'
    : '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="5"/><line x1="12" y1="1" x2="12" y2="3"/><line x1="12" y1="21" x2="12" y2="23"/><line x1="4.22" y1="4.22" x2="5.64" y2="5.64"/><line x1="18.36" y1="18.36" x2="19.78" y2="19.78"/><line x1="1" y1="12" x2="3" y2="12"/><line x1="21" y1="12" x2="23" y2="12"/><line x1="4.22" y1="19.78" x2="5.64" y2="18.36"/><line x1="18.36" y1="5.64" x2="19.78" y2="4.22"/></svg>';
}

async function toggleTheme() {
  const h = document.documentElement;
  const next = h.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
  h.setAttribute('data-theme', next);
  updateThemeButton(next);
  triggerAndroidHaptic();
  const sTheme = document.getElementById('sTheme');
  if (sTheme) sTheme.value = next;
  await apiFetch('/api/settings', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ theme: next }),
  });
  showToast(next === 'light' ? 'Đã chuyển sang giao diện Sáng (Archival Paper)' : 'Đã chuyển sang giao diện Tối (Obsidian Ink)', 'info', 2200);
}

function openTab(tabName) {
  const meta = NAV_META[tabName] || NAV_META.overview;
  document.querySelectorAll('.tab-btn').forEach((b) => b.classList.toggle('active', b.dataset.tab === tabName));
  document.querySelectorAll('.mobile-nav-item').forEach((b) => b.classList.toggle('active', b.dataset.mobileTab === tabName));
  document.querySelectorAll('.section').forEach((s) => s.classList.remove('active'));
  const el = document.getElementById('tab-' + tabName);
  if (el) el.classList.add('active');

  const cg = document.getElementById('crumbGroup');
  const ct = document.getElementById('crumbTitle');
  if (cg) cg.textContent = meta.group;
  if (ct) ct.textContent = meta.label;
  closeMobileNav();
  closeExplorerMobileSheets();
  if (window._kasInitialized) triggerAndroidHaptic();

  if (tabName === 'vaults') loadVaults();
  if (tabName === 'overview') loadOverview();
  if (tabName === 'explorer' && !_expState._suppressAutoLoad) loadExplorer(_expState.path, { pushHistory: false });
  if (tabName === 'editor' && window.KASFileStudio && typeof window.KASFileStudio.onOpen === 'function') window.KASFileStudio.onOpen();
  if (tabName === 'studio' && window.KASDigitizerStudio && typeof window.KASDigitizerStudio.onOpen === 'function') window.KASDigitizerStudio.onOpen();
  if (tabName === 'brain' && window.KASBrain && typeof window.KASBrain.onOpen === 'function') window.KASBrain.onOpen();
  if (tabName === 'search') setTimeout(() => { const i = document.getElementById('searchInput'); if (i) i.focus(); }, 40);
  if (tabName === 'console') loadConsole();
  if (tabName === 'rules') loadNamingRules();
  if (tabName === 'ai') loadAiPanel();
  if (tabName === 'account') loadAccountAndIntegrations();
  if (tabName === 'settings') loadAppSettings();
  if (tabName === 'catalog') loadCatalogPlan();
  if (tabName === 'audit') loadAudit();
  if (tabName === 'undo') loadUndo();
  if (tabName === 'doctor') loadDoctor();
}

function openConsolePrompt(prefill = '') {
  openTab('console');
  setTimeout(() => {
    const inp = document.getElementById('consoleInput');
    if (!inp) return;
    if (prefill) inp.value = prefill;
    inp.focus();
  }, 50);
}

/* ==================== GLOBAL COMMAND PALETTE (CTRL+K) ==================== */

let _paletteItems = [];
let _paletteSelIdx = 0;
let _paletteSearchTimer = null;
let _paletteLiveFiles = [];
let _paletteLastQuery = '';

function openCommandPalette() {
  const ov = document.getElementById('paletteOverlay');
  const inp = document.getElementById('paletteInput');
  if (!ov || !inp) return;
  ov.classList.add('open');
  inp.value = '';
  _paletteLiveFiles = [];
  _paletteLastQuery = '';
  _paletteSelIdx = 0;
  renderPaletteList('');
  setTimeout(() => inp.focus(), 20);
}

function closeCommandPalette() {
  const ov = document.getElementById('paletteOverlay');
  if (ov) ov.classList.remove('open');
}

function _buildStaticPaletteEntries() {
  const entries = [];
  Object.entries(NAV_META).forEach(([tabId, m]) => {
    entries.push({
      group: 'Điều hướng nhanh',
      title: m.label,
      sub: m.desc,
      keywords: `${m.label} ${m.group} ${m.desc} ${tabId}`.toLowerCase(),
      run: () => openTab(tabId),
    });
  });

  entries.push(
    {
      group: 'Đọc & Chỉnh sửa Tệp (File Studio)',
      title: 'Tạo tệp mới trong KAS File Studio (.md, .docx, .csv, .xlsx, .json...)',
      sub: 'Khởi tạo từ mẫu học thuật, lưu an toàn với Snapshot & Undo Journal',
      keywords: 'file studio tao tep moi new file editor docx xlsx csv markdown json',
      run: () => {
        if (window.KASFileStudio && typeof window.KASFileStudio.openCreateModal === 'function') {
          window.KASFileStudio.openCreateModal();
        } else {
          openTab('editor');
        }
      },
    },
    {
      group: 'Xưởng Số Hóa (KAS Digitizer Studio)',
      title: 'Mở Xưởng Số Hóa Đa phương thức (OCR, HTR, ASR, Batch, EPUB 3, LaTeX)',
      sub: 'Số hóa tài liệu, hậu kiểm Side-by-Side, chạy dự án cuốn chiếu & xuất đa định dạng',
      keywords: 'digitizer studio xuong so hoa ocr htr asr epub latex batch cuon chieu hau kiem',
      run: () => openTab('studio'),
    },
    {
      group: 'Second Brain (Obsidian)',
      title: 'Mở Mạng lưới Tri thức & Đồ thị (Knowledge Graph)',
      sub: 'Khám phá liên kết 2 chiều, Backlinks, Cụm cộng đồng & Gợi ý AI',
      keywords: 'second brain graph mang tri thuc obsidian wikilink backlink moc',
      run: () => openTab('brain'),
    },
    {
      group: 'Second Brain (Obsidian)',
      title: 'Mở Nhật ký Học thuật Hôm nay (Daily Note)',
      sub: 'Tạo hoặc mở Daily Note hôm nay tự động liên kết hôm qua ↔ ngày mai',
      keywords: 'daily note nhat ky hom nay second brain',
      run: () => {
        if (window.KASBrain && typeof window.KASBrain.openTodayDailyNote === 'function') {
          window.KASBrain.openTodayDailyNote();
        } else {
          openTab('brain');
        }
      },
    },
    {
      group: 'Tác vụ tức thì',
      title: 'Quét chỉ mục kho hiện tại (kas quet)',
      sub: 'Lập chỉ mục SQLite FTS5 & đồng bộ cấu trúc',
      keywords: 'quet scan index chi muc kho',
      run: () => {
        openTab('overview');
        runBackgroundTask('quet', [], 'overviewConsole');
      },
    },
    {
      group: 'Tác vụ tức thì',
      title: 'Kiểm tra bản cập nhật KAS mới nhất',
      sub: 'Kết nối GitHub Releases & xác thực SHA-256',
      keywords: 'update cap nhat release version',
      run: () => {
        openTab('settings');
        checkUpdates(true);
      },
    },
    {
      group: 'Tác vụ tức thì',
      title: 'Tự động cài công cụ & thư viện thiếu (kas setup)',
      sub: 'Python, gh, git, 7z, ffmpeg, tesseract + vie.traineddata',
      keywords: 'setup doctor cai dat ocr tesseract gh',
      run: () => {
        openTab('doctor');
        runAutoSetup('all');
      },
    },
    {
      group: 'Tác vụ tức thì',
      title: 'Chuyển đổi giao diện Sáng / Tối',
      sub: 'Obsidian Ink (Dark) ↔ Archival Paper (Light)',
      keywords: 'theme sang toi dark light giao dien',
      run: () => toggleTheme(),
    },
    {
      group: 'Tác vụ tức thì',
      title: 'Thu gọn / Mở rộng thanh điều hướng (Ctrl+B)',
      sub: 'Chuyển chế độ Sidebar đầy đủ và thanh biểu tượng',
      keywords: 'sidebar menu thu gon rail',
      run: () => toggleSidebar(),
    },
    {
      group: 'Tác vụ tức thì',
      title: 'Làm mới toàn bộ dữ liệu',
      sub: 'Đồng bộ lại kho, cài đặt và chỉ số tổng quan',
      keywords: 'refresh reload lam moi',
      run: () => refreshAll(),
    }
  );

  (_vaultsCache || []).forEach((v) => {
    entries.push({
      group: 'Chuyển Kho Dữ Liệu',
      title: `Chuyển kho: ${v.name}`,
      sub: `${v.source_kind === 'local' ? 'Cục bộ' : 'Google Drive'} · ${v.slug}`,
      keywords: `vault kho ${v.name} ${v.slug} ${v.root}`.toLowerCase(),
      run: () => switchVault(v.slug),
    });
  });

  return entries;
}

function renderPaletteList(rawQuery) {
  const listEl = document.getElementById('paletteList');
  if (!listEl) return;
  const q = String(rawQuery || '').trim();
  const qLow = q.toLowerCase();
  const all = _buildStaticPaletteEntries();
  let matched = qLow ? all.filter((it) => it.keywords.includes(qLow) || it.title.toLowerCase().includes(qLow)) : all.slice(0, 14);

  const combined = [];
  if (q && _paletteLiveFiles.length) {
    _paletteLiveFiles.forEach((f) => {
      combined.push({
        group: `Tệp tin FTS5 (${_paletteLiveFiles.length})`,
        title: f.name,
        sub: `${f.parent_path || ''} · ${f.size_human || ''}`,
        run: () => openExplorerAt(f.parent_path || '', f.id || ''),
      });
    });
  }

  matched.slice(0, 14).forEach((m) => combined.push(m));

  if (q) {
    combined.push({
      group: 'Dòng Lệnh KAS',
      title: `Chạy trong Console: kas ${q.replace(/^kas\s+/i, '')}`,
      sub: 'Thực thi trực tiếp trong KAS Command Console',
      run: () => {
        openConsolePrompt(q.replace(/^kas\s+/i, ''));
        setTimeout(() => runConsoleCmd(), 90);
      },
    });
  }

  _paletteItems = combined;
  if (_paletteSelIdx >= _paletteItems.length) _paletteSelIdx = 0;

  if (!_paletteItems.length) {
    listEl.innerHTML = '<div style="padding:18px; text-align:center; color:var(--muted); font-size:13px;">Không tìm thấy kết quả phù hợp.</div>';
    return;
  }

  let lastGroup = '';
  let html = '';
  _paletteItems.forEach((it, idx) => {
    if (it.group !== lastGroup) {
      html += `<div class="palette-group">${esc(it.group)}</div>`;
      lastGroup = it.group;
    }
    html += `
      <button type="button" class="palette-item ${idx === _paletteSelIdx ? 'selected' : ''}" data-pidx="${idx}">
        <span>${esc(it.title)}</span>
        <span class="palette-item-sub">${esc(it.sub || '')}</span>
      </button>`;
  });
  listEl.innerHTML = html;
  listEl.querySelectorAll('.palette-item').forEach((btn) => {
    btn.addEventListener('click', () => {
      const idx = Number(btn.dataset.pidx);
      executePaletteIndex(idx);
    });
  });
}

function executePaletteIndex(idx) {
  const it = _paletteItems[idx];
  closeCommandPalette();
  if (it && typeof it.run === 'function') it.run();
}

function onPaletteInput(val) {
  const q = String(val || '').trim();
  _paletteSelIdx = 0;
  _paletteLastQuery = q;
  if (q.length < 2) {
    _paletteLiveFiles = [];
    renderPaletteList(q);
    return;
  }
  renderPaletteList(q);
  clearTimeout(_paletteSearchTimer);
  _paletteSearchTimer = setTimeout(async () => {
    const { ok, data } = await apiFetch('/api/search?q=' + encodeURIComponent(q) + '&limit=6');
    if (!ok || _paletteLastQuery !== q) return;
    _paletteLiveFiles = data.results || [];
    renderPaletteList(q);
  }, 180);
}

function onPaletteKey(e) {
  if (e.key === 'Escape') {
    e.preventDefault();
    closeCommandPalette();
  } else if (e.key === 'ArrowDown') {
    e.preventDefault();
    if (_paletteItems.length) {
      _paletteSelIdx = (_paletteSelIdx + 1) % _paletteItems.length;
      renderPaletteList(document.getElementById('paletteInput').value);
    }
  } else if (e.key === 'ArrowUp') {
    e.preventDefault();
    if (_paletteItems.length) {
      _paletteSelIdx = (_paletteSelIdx - 1 + _paletteItems.length) % _paletteItems.length;
      renderPaletteList(document.getElementById('paletteInput').value);
    }
  } else if (e.key === 'Enter') {
    e.preventDefault();
    executePaletteIndex(_paletteSelIdx);
  }
}

/* ==================== KHÓA / ĐĂNG NHẬP KAS ==================== */

async function tryAutoPairFromQuery() {
  try {
    const params = new URLSearchParams(window.location.search || '');
    const pin = (params.get('pair_pin') || '').replace(/\D+/g, '');
    if (pin.length !== 6) return false;
    params.delete('pair_pin');
    const cleanUrl = window.location.pathname + (params.toString() ? '?' + params.toString() : '') + (window.location.hash || '');
    window.history.replaceState({}, '', cleanUrl);
    const { ok, data } = await apiFetch('/api/android/lan-pair', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ pin, device_name: navigator.userAgent.includes('Android') ? 'Android (Quét QR)' : 'Thiết bị (Quét QR)' }),
    });
    if (ok) {
      showToast(data.message || 'Đã ghép nối thiết bị Wi-Fi LAN qua mã QR.', 'ok');
      return true;
    }
    showToast(data.detail || 'Mã QR/PIN ghép nối đã hết hạn hoặc không hợp lệ.', 'warn', 5000);
  } catch (_) {}
  return false;
}

async function checkAccountGate() {
  await tryAutoPairFromQuery();
  const { data: st } = await apiFetch('/api/account/status');
  const btn = document.getElementById('headerAccountBtn');
  if (btn) {
    if (st.has_account && st.account) {
      btn.textContent = st.authenticated ? st.account.display_name : `Đã khóa · ${st.account.username}`;
    } else {
      btn.textContent = 'Đăng nhập / Kết nối';
    }
  }
  const ov = document.getElementById('lockOverlay');
  const lanOv = document.getElementById('lanPairOverlay');
  if (st.lan_pairing_required) {
    if (ov) ov.classList.remove('open');
    if (lanOv) lanOv.classList.add('open');
    return true;
  }
  if (lanOv) lanOv.classList.remove('open');
  if (st.locked) {
    const lu = document.getElementById('lockUser');
    if (lu) lu.value = (st.account && st.account.username) || '';
    if (ov) ov.classList.add('open');
    return true;
  }
  if (ov) ov.classList.remove('open');
  return false;
}

async function submitLanPinPair() {
  const pinEl = document.getElementById('lanPairPinInput');
  const nameEl = document.getElementById('lanPairDeviceName');
  const errEl = document.getElementById('lanPairErr');
  const pin = ((pinEl && pinEl.value) || '').replace(/\D+/g, '');
  const deviceName = ((nameEl && nameEl.value) || '').trim();
  if (errEl) errEl.textContent = '';
  if (pin.length !== 6) {
    if (errEl) errEl.textContent = 'Vui lòng nhập đủ 6 chữ số mã PIN hiển thị trên máy tính KAS.';
    return;
  }
  const { ok, data } = await apiFetch('/api/android/lan-pair', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ pin, device_name: deviceName }),
  });
  if (!ok) {
    if (errEl) errEl.textContent = data.detail || 'Ghép nối thất bại.';
    return;
  }
  if (pinEl) pinEl.value = '';
  const lanOv = document.getElementById('lanPairOverlay');
  if (lanOv) lanOv.classList.remove('open');
  showToast(data.message || 'Đã ghép nối thiết bị Wi-Fi LAN thành công.', 'ok');
  await refreshAll();
}

async function loadLanPairingPin(rotate = false) {
  const panel = document.getElementById('androidLanPinPanel');
  const codeEl = document.getElementById('androidLanPinCode');
  const qrEl = document.getElementById('androidLanQrBox');
  const listEl = document.getElementById('androidLanDevicesList');
  const { ok, data } = await apiFetch('/api/android/lan-pin', rotate ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' } : undefined);
  if (!ok || !data || !data.pin) return null;
  if (panel) panel.style.display = 'block';
  if (codeEl) codeEl.textContent = String(data.pin);
  if (qrEl && data.qr_svg) qrEl.innerHTML = data.qr_svg;
  if (listEl) {
    const devs = data.paired_devices || [];
    if (!devs.length) {
      listEl.innerHTML = '<span style="color:var(--muted);">Chưa có thiết bị LAN nào ghép nối.</span>';
    } else {
      const items = devs.map((d) =>
        `<span style="display:inline-flex; align-items:center; gap:6px; margin:2px 6px 2px 0; padding:2px 7px; border-radius:6px; background:var(--surface-2); border:1px solid var(--border);">${esc(d.device_name || d.client_ip || d.device_id)} <button type="button" class="btn secondary sm" style="padding:1px 6px; font-size:10.5px;" onclick="revokeLanDevice('${esc(d.device_id)}', false)">Thu hồi</button></span>`
      ).join('');
      listEl.innerHTML = `<div style="margin-bottom:4px;">Thiết bị LAN đã ghép nối (${devs.length}):</div><div>${items} <button type="button" class="btn danger sm" style="padding:1px 7px; font-size:10.5px;" onclick="revokeLanDevice('', true)">Thu hồi tất cả</button></div>`;
    }
  }
  if (rotate) showToast(`Đã tạo mã PIN LAN mới: ${data.pin}`, 'ok');
  return data;
}

async function revokeLanDevice(deviceId, revokeAll = false) {
  const { ok } = await apiFetch('/api/android/lan-devices/revoke', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(revokeAll ? { all: true } : { device_id: deviceId }),
  });
  if (ok) {
    showToast(revokeAll ? 'Đã thu hồi toàn bộ thiết bị LAN.' : 'Đã thu hồi quyền truy cập thiết bị LAN.', 'ok');
    await loadLanPairingPin(false);
  }
}

async function submitLockLogin() {
  const username = document.getElementById('lockUser').value.trim();
  const password = document.getElementById('lockPass').value;
  const errEl = document.getElementById('lockErr');
  errEl.textContent = '';
  const { ok, data } = await apiFetch('/api/account/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password }),
  });
  if (!ok) {
    errEl.textContent = data.detail || 'Đăng nhập thất bại.';
    return;
  }
  document.getElementById('lockPass').value = '';
  document.getElementById('lockOverlay').classList.remove('open');
  showToast('Đã mở khóa phiên làm việc KAS.', 'ok');
  await refreshAll();
}

/* ==================== KAS TERMINAL EMULATOR & INTERACTIVE SHELL (v2.5.0) ==================== */

const _ANSI_BASE_COLORS = [
  '#1e293b', '#ef4444', '#22c55e', '#eab308', '#3b82f6', '#c084fc', '#06b6d4', '#e2e8f0',
  '#64748b', '#f87171', '#4ade80', '#facc15', '#60a5fa', '#e879f9', '#22d3ee', '#f8fafc',
];

function _ansi256ToHex(n) {
  const idx = Math.max(0, Math.min(255, Number(n) || 0));
  if (idx < 16) return _ANSI_BASE_COLORS[idx];
  if (idx >= 232) {
    const v = 8 + (idx - 232) * 10;
    return `rgb(${v},${v},${v})`;
  }
  const c = idx - 16;
  const r = Math.floor(c / 36);
  const g = Math.floor((c % 36) / 6);
  const b = c % 6;
  const steps = [0, 95, 135, 175, 215, 255];
  return `rgb(${steps[r]},${steps[g]},${steps[b]})`;
}

function renderAnsiToHtml(rawText) {
  const src = String(rawText || '');
  const re = /\x1b\[([0-9;?]*)([A-Za-z])/g;
  let out = '';
  let lastIdx = 0;
  let state = { bold: false, dim: false, italic: false, underline: false, fg: '', bg: '' };

  const styleCss = () => {
    const parts = [];
    if (state.fg) parts.push(`color:${state.fg}`);
    if (state.bg) parts.push(`background:${state.bg}`);
    if (state.bold) parts.push('font-weight:700');
    if (state.dim) parts.push('opacity:0.68');
    if (state.italic) parts.push('font-style:italic');
    if (state.underline) parts.push('text-decoration:underline');
    return parts.join(';');
  };

  const pushText = (chunk) => {
    if (!chunk) return;
    const safe = esc(chunk);
    const css = styleCss();
    out += css ? `<span style="${css}">${safe}</span>` : safe;
  };

  let m;
  while ((m = re.exec(src)) !== null) {
    pushText(src.slice(lastIdx, m.index));
    lastIdx = re.lastIndex;
    const codeStr = m[1];
    const cmd = m[2];
    if (cmd !== 'm') continue;
    const codes = codeStr === '' ? [0] : codeStr.split(';').map((x) => parseInt(x, 10) || 0);
    for (let i = 0; i < codes.length; i += 1) {
      const c = codes[i];
      if (c === 0) {
        state = { bold: false, dim: false, italic: false, underline: false, fg: '', bg: '' };
      } else if (c === 1) {
        state.bold = true;
      } else if (c === 2) {
        state.dim = true;
      } else if (c === 3) {
        state.italic = true;
      } else if (c === 4) {
        state.underline = true;
      } else if (c === 22) {
        state.bold = false;
        state.dim = false;
      } else if (c === 23) {
        state.italic = false;
      } else if (c === 24) {
        state.underline = false;
      } else if (c >= 30 && c <= 37) {
        state.fg = _ANSI_BASE_COLORS[c - 30];
      } else if (c === 39) {
        state.fg = '';
      } else if (c >= 90 && c <= 97) {
        state.fg = _ANSI_BASE_COLORS[8 + (c - 90)];
      } else if (c >= 40 && c <= 47) {
        state.bg = _ANSI_BASE_COLORS[c - 40];
      } else if (c === 49) {
        state.bg = '';
      } else if (c >= 100 && c <= 107) {
        state.bg = _ANSI_BASE_COLORS[8 + (c - 100)];
      } else if (c === 38 && codes[i + 1] === 5 && i + 2 < codes.length) {
        state.fg = _ansi256ToHex(codes[i + 2]);
        i += 2;
      } else if (c === 48 && codes[i + 1] === 5 && i + 2 < codes.length) {
        state.bg = _ansi256ToHex(codes[i + 2]);
        i += 2;
      } else if (c === 38 && codes[i + 1] === 2 && i + 4 < codes.length) {
        state.fg = `rgb(${codes[i + 2]},${codes[i + 3]},${codes[i + 4]})`;
        i += 4;
      } else if (c === 48 && codes[i + 1] === 2 && i + 4 < codes.length) {
        state.bg = `rgb(${codes[i + 2]},${codes[i + 3]},${codes[i + 4]})`;
        i += 4;
      }
    }
  }
  pushText(src.slice(lastIdx));
  return out;
}

const _termState = {
  sessions: [],
  activeId: '',
  buffers: {},
  seqs: {},
  pollTimer: null,
  pollInFlight: false,
  hostShellInfo: { available: false, label: 'Host Shell' },
  fontSize: 13,
};

function _renderTerminalBuffer() {
  const outEl = document.getElementById('consoleOutput');
  if (!outEl) return;
  const raw = _termState.buffers[_termState.activeId] || '';
  outEl.innerHTML = renderAnsiToHtml(raw);
  outEl.scrollTop = outEl.scrollHeight;
}

function _appendTerminalChunk(sid, chunk) {
  if (!chunk) return;
  const clearToken = '\x1b[2J\x1b[H';
  const lastClear = chunk.lastIndexOf(clearToken);
  if (lastClear !== -1) {
    _termState.buffers[sid] = chunk.slice(lastClear + clearToken.length);
  } else {
    const combined = (_termState.buffers[sid] || '') + chunk;
    _termState.buffers[sid] = combined.length > 80000 ? combined.slice(-60000) : combined;
  }
  if (sid === _termState.activeId) {
    _renderTerminalBuffer();
  }
}

function _renderTerminalChrome(sess) {
  const tabsEl = document.getElementById('termTabsBar');
  if (tabsEl) {
    tabsEl.innerHTML = (_termState.sessions || []).map((s) => {
      const isAct = s.id === _termState.activeId;
      const closeHtml = _termState.sessions.length > 1
        ? `<span class="term-tab-close" onclick="event.stopPropagation(); closeTerminalTab('${esc(s.id)}')" title="Đóng tab">×</span>`
        : '';
      return `<button type="button" class="term-tab${isAct ? ' active' : ''}" onclick="selectTerminalTab('${esc(s.id)}')">` +
        `<span class="term-tab-dot${s.running ? ' running' : ''}"></span>` +
        `<span>${esc(s.title || s.id)}</span>${closeHtml}</button>`;
    }).join('');
  }
  if (!sess) return;
  const prefEl = document.getElementById('termPromptPrefix');
  if (prefEl) prefEl.textContent = sess.prompt || 'kas[/] ❯';

  const modeKas = document.getElementById('termModeKas');
  const modeHost = document.getElementById('termModeHost');
  if (modeKas) modeKas.classList.toggle('active', sess.mode !== 'host');
  if (modeHost) {
    modeHost.classList.toggle('active', sess.mode === 'host');
    const hostInfo = sess.host_shell || _termState.hostShellInfo || {};
    modeHost.disabled = !hostInfo.available;
    modeHost.title = hostInfo.available ? hostInfo.label : (hostInfo.label || 'Không khả dụng trên Android APK');
    modeHost.textContent = hostInfo.available && hostInfo.kind === 'powershell' ? 'PowerShell' : 'Host Shell';
  }

  const badge = document.getElementById('consoleStatusBadge');
  const runBtn = document.getElementById('consoleRunBtn');
  const intBtn = document.getElementById('termInterruptBtn');
  if (badge) {
    if (sess.running) {
      badge.className = 'pill warn';
      badge.textContent = `Đang chạy: ${sess.current_command || '...'}`;
    } else if (sess.last_returncode === 0) {
      badge.className = 'pill ok';
      badge.textContent = sess.last_elapsed_ms ? `Sẵn sàng (${sess.last_elapsed_ms} ms)` : 'Sẵn sàng';
    } else {
      badge.className = 'pill err';
      badge.textContent = `Mã thoát ${sess.last_returncode}`;
    }
  }
  if (runBtn) runBtn.disabled = Boolean(sess.running);
  if (intBtn) intBtn.disabled = !sess.running;
}

function _hideTerminalSuggestions() {
  const box = document.getElementById('termSuggestBar');
  if (box) {
    box.style.display = 'none';
    box.innerHTML = '';
  }
}

function _startTerminalPoll() {
  if (_termState.pollTimer) return;
  _termState.pollTimer = setInterval(async () => {
    if (_termState.pollInFlight || !_termState.activeId) return;
    const activeTab = document.getElementById('tab-console');
    if (activeTab && !activeTab.classList.contains('active')) return;
    _termState.pollInFlight = true;
    try {
      const sid = _termState.activeId;
      const since = _termState.seqs[sid] || 0;
      const { ok, data } = await apiFetch(`/api/terminal/sessions/${encodeURIComponent(sid)}?since=${since}`);
      if (!ok || !data || !data.session) return;
      const sess = data.session;
      const prevSess = _termState.sessions.find((s) => s.id === sid);
      const wasRunning = Boolean(prevSess && prevSess.running);
      _termState.seqs[sid] = sess.seq || since;
      if (sess.output) _appendTerminalChunk(sid, sess.output);
      _termState.sessions = _termState.sessions.map((s) => (s.id === sid ? { ...s, ...sess, output: '' } : s));
      _renderTerminalChrome(sess);
      if (wasRunning && !sess.running) {
        _stopTerminalPoll();
        await _loadConsoleHistoryOnly();
        if (typeof loadVaults === 'function') loadVaults().catch(() => {});
        if (typeof loadOverview === 'function') loadOverview().catch(() => {});
      }
    } finally {
      _termState.pollInFlight = false;
    }
  }, 350);
}

function _stopTerminalPoll() {
  if (_termState.pollTimer) {
    clearInterval(_termState.pollTimer);
    _termState.pollTimer = null;
  }
}

async function _loadConsoleHistoryOnly() {
  const { ok, data } = await apiFetch('/api/console/history');
  if (!ok || !data) return;
  _cmdHistory = (data.history || []).map((h) => h.command);
  const chipsEl = document.getElementById('consoleQuickChips');
  if (chipsEl) {
    chipsEl.innerHTML = (data.quick_commands || []).map((q) =>
      `<button type="button" class="chip" onclick="runQuickConsoleCmd('${esc(q.cmd)}')"><strong>${esc(q.label)}</strong> · <code>${esc(q.cmd)}</code></button>`
    ).join('');
  }
  const bodyEl = document.getElementById('consoleHistoryBody');
  if (bodyEl) {
    bodyEl.innerHTML = (data.history || []).slice(0, 25).map((h) => {
      const cls = h.returncode === 0 ? 'ok' : 'err';
      const cleanCmd = String(h.command || '').replace(/^kas\s+/, '');
      return `<tr>
        <td class="mono">${esc(h.command)}</td>
        <td><span class="pill ${cls}">${esc(h.returncode)}</span></td>
        <td>${fmt(h.elapsed_ms)} ms</td>
        <td style="color:var(--muted)">${esc(h.finished_utc)}</td>
        <td><button type="button" class="btn secondary sm" onclick="runQuickConsoleCmd('${esc(cleanCmd)}')">Chạy lại</button></td>
      </tr>`;
    }).join('') || '<tr><td colspan="5" style="color:var(--muted);">Chưa có lệnh nào được thực thi.</td></tr>';
  }
}

async function loadConsole() {
  await _loadConsoleHistoryOnly();
  const { ok, data } = await apiFetch('/api/terminal/sessions?ensure=1');
  if (!ok || !data) return;
  _termState.hostShellInfo = (data.capabilities && data.capabilities.host_shell) || _termState.hostShellInfo;
  _termState.sessions = data.sessions || [];
  if (!_termState.activeId || !_termState.sessions.some((s) => s.id === _termState.activeId)) {
    _termState.activeId = _termState.sessions.length ? _termState.sessions[0].id : '';
  }
  if (_termState.activeId) {
    await selectTerminalTab(_termState.activeId);
  }
}

async function createTerminalTab(mode) {
  const { ok, data } = await apiFetch('/api/terminal/sessions', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ mode: mode || 'kas' }),
  });
  if (!ok || !data || !data.session) {
    showToast((data && data.detail) || 'Không tạo được phiên Terminal mới.', 'err');
    return;
  }
  _termState.sessions = data.sessions || _termState.sessions;
  const sess = data.session;
  _termState.activeId = sess.id;
  _termState.buffers[sess.id] = sess.output || '';
  _termState.seqs[sess.id] = sess.seq || 0;
  _renderTerminalChrome(sess);
  _renderTerminalBuffer();
  focusTerminalInput();
}

async function selectTerminalTab(sid) {
  _termState.activeId = sid;
  _hideTerminalSuggestions();
  const since = _termState.seqs[sid] || 0;
  const { ok, data } = await apiFetch(`/api/terminal/sessions/${encodeURIComponent(sid)}?since=${since}`);
  if (!ok || !data || !data.session) return;
  const sess = data.session;
  _termState.seqs[sid] = sess.seq || since;
  if (sess.output) _appendTerminalChunk(sid, sess.output);
  else _renderTerminalBuffer();
  _termState.sessions = _termState.sessions.map((s) => (s.id === sid ? { ...s, ...sess, output: '' } : s));
  _renderTerminalChrome(sess);
  if (sess.running) _startTerminalPoll();
  else _stopTerminalPoll();
  focusTerminalInput();
}

async function closeTerminalTab(sid) {
  const { ok, data } = await apiFetch(`/api/terminal/sessions/${encodeURIComponent(sid)}`, { method: 'DELETE' });
  if (!ok) return;
  delete _termState.buffers[sid];
  delete _termState.seqs[sid];
  _termState.sessions = (data && data.sessions) || [];
  if (!_termState.sessions.length) {
    await createTerminalTab('kas');
  } else if (_termState.activeId === sid) {
    await selectTerminalTab(_termState.sessions[0].id);
  } else {
    const cur = _termState.sessions.find((s) => s.id === _termState.activeId);
    _renderTerminalChrome(cur);
  }
}

async function switchTerminalMode(mode) {
  if (!_termState.activeId) return;
  const sid = _termState.activeId;
  const { ok, data } = await apiFetch(`/api/terminal/sessions/${encodeURIComponent(sid)}/mode`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ mode }),
  });
  if (!ok) {
    showToast((data && data.detail) || 'Không chuyển được chế độ shell.', 'warn');
  }
  await selectTerminalTab(sid);
}

async function clearTerminalScreen() {
  if (!_termState.activeId) return;
  const sid = _termState.activeId;
  await apiFetch(`/api/terminal/sessions/${encodeURIComponent(sid)}/mode`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ clear: true }),
  });
  _termState.buffers[sid] = '';
  _renderTerminalBuffer();
  focusTerminalInput();
}

async function interruptTerminal() {
  const inp = document.getElementById('consoleInput');
  const cur = _termState.sessions.find((s) => s.id === _termState.activeId);
  if (!cur || !cur.running) {
    if (inp && inp.value) {
      inp.value = '';
      _hideTerminalSuggestions();
    }
    return;
  }
  await apiFetch(`/api/terminal/sessions/${encodeURIComponent(_termState.activeId)}/interrupt`, { method: 'POST' });
  _startTerminalPoll();
}

async function triggerTerminalAutocomplete() {
  const inp = document.getElementById('consoleInput');
  if (!inp || !_termState.activeId) return;
  const { ok, data } = await apiFetch(`/api/terminal/sessions/${encodeURIComponent(_termState.activeId)}/complete`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ line: inp.value }),
  });
  if (!ok || !data) return;
  if (data.replaced_line && data.replaced_line !== inp.value) {
    inp.value = data.replaced_line;
  }
  const matches = data.matches || [];
  const box = document.getElementById('termSuggestBar');
  if (!box) return;
  if (matches.length <= 1) {
    _hideTerminalSuggestions();
    return;
  }
  box.style.display = 'flex';
  box.innerHTML = matches.slice(0, 14).map((m) =>
    `<button type="button" class="term-suggest-chip" onclick="applyTerminalSuggestion('${esc(m)}')">${esc(m)}</button>`
  ).join('');
}

function applyTerminalSuggestion(token) {
  const inp = document.getElementById('consoleInput');
  if (!inp) return;
  const val = inp.value;
  if (!val || val.endsWith(' ')) {
    inp.value = val + token + ' ';
  } else {
    const idx = val.lastIndexOf(' ');
    inp.value = (idx >= 0 ? val.slice(0, idx + 1) : '') + token + ' ';
  }
  _hideTerminalSuggestions();
  inp.focus();
}

function stepTerminalHistory(dir) {
  const inp = document.getElementById('consoleInput');
  if (!inp || !_cmdHistory.length) return;
  if (dir > 0) {
    _cmdHistIdx = Math.min(_cmdHistory.length - 1, _cmdHistIdx + 1);
    inp.value = _cmdHistory[_cmdHistIdx];
  } else if (_cmdHistIdx > 0) {
    _cmdHistIdx -= 1;
    inp.value = _cmdHistory[_cmdHistIdx];
  } else {
    _cmdHistIdx = -1;
    inp.value = '';
  }
  inp.focus();
}

function insertTerminalSnippet(text) {
  const inp = document.getElementById('consoleInput');
  if (!inp) return;
  inp.value += text;
  inp.focus();
}

function focusTerminalInput(ev) {
  if (ev && window.getSelection && String(window.getSelection()).length > 0) return;
  const inp = document.getElementById('consoleInput');
  if (inp) inp.focus();
}

function copyTerminalOutput() {
  const outEl = document.getElementById('consoleOutput');
  const txt = outEl ? (outEl.innerText || outEl.textContent || '') : '';
  if (!txt) return;
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(txt).then(() => showToast('Đã sao chép nội dung Terminal.', 'ok')).catch(() => {});
  }
}

function adjustTerminalFont(delta) {
  _termState.fontSize = Math.max(10, Math.min(20, _termState.fontSize + delta));
  const win = document.getElementById('termWindow');
  if (win) win.style.setProperty('--term-font-size', `${_termState.fontSize}px`);
}

function toggleTerminalFullscreen() {
  const win = document.getElementById('termWindow');
  if (!win) return;
  win.classList.toggle('fullscreen');
  focusTerminalInput();
}

function onConsoleKey(e) {
  if (e.key === 'Enter') {
    e.preventDefault();
    _hideTerminalSuggestions();
    runConsoleCmd();
  } else if (e.key === 'Tab') {
    e.preventDefault();
    triggerTerminalAutocomplete();
  } else if (e.key === 'ArrowUp') {
    e.preventDefault();
    stepTerminalHistory(1);
  } else if (e.key === 'ArrowDown') {
    e.preventDefault();
    stepTerminalHistory(-1);
  } else if (e.ctrlKey && e.key.toLowerCase() === 'l') {
    e.preventDefault();
    clearTerminalScreen();
  } else if (e.ctrlKey && e.key.toLowerCase() === 'c') {
    e.preventDefault();
    interruptTerminal();
  } else if (e.key === 'Escape') {
    _hideTerminalSuggestions();
  }
}

function runQuickConsoleCmd(cmd) {
  const inp = document.getElementById('consoleInput');
  if (inp) inp.value = cmd;
  runConsoleCmd();
}

async function runConsoleCmd() {
  const inp = document.getElementById('consoleInput');
  const cmd = (inp ? inp.value : '').trim();
  if (!cmd) return;
  if (!_termState.activeId) {
    await loadConsole();
  }
  const sid = _termState.activeId;
  if (!sid) return;
  _cmdHistIdx = -1;
  _hideTerminalSuggestions();
  if (inp) inp.value = '';

  const { ok, data } = await apiFetch(`/api/terminal/sessions/${encodeURIComponent(sid)}/exec`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ command: cmd }),
  });
  if (!ok) {
    showToast((data && data.detail) || 'Không thể chạy lệnh', 'err');
    return;
  }
  if (data && data.session) {
    const sess = data.session;
    if (sess.seq > (_termState.seqs[sid] || 0)) {
      _termState.seqs[sid] = sess.seq;
      if (sess.output) _appendTerminalChunk(sid, sess.output);
    }
    _termState.sessions = _termState.sessions.map((s) => (s.id === sid ? { ...s, ...sess, output: '' } : s));
    _renderTerminalChrome(sess);
  }
  _startTerminalPoll();
}

async function clearConsoleHistory(ev) {
  if (ev && typeof ev.stopPropagation === 'function') ev.stopPropagation();
  await apiFetch('/api/console/history/clear', { method: 'POST' });
  showToast('Đã xóa lịch sử dòng lệnh.', 'info');
  await _loadConsoleHistoryOnly();
}

/* ==================== TÀI KHOẢN & KẾT NỐI BÊN THỨ 3 ==================== */

async function loadAccountAndIntegrations() {
  const { data: accSt } = await apiFetch('/api/account/status');
  const accBadge = document.getElementById('accBadge');
  if (accSt.has_account && accSt.account) {
    accBadge.className = 'pill ok';
    accBadge.textContent = accSt.require_login ? 'Đã tạo · Khóa BẬT' : 'Đã tạo · Khóa TẮT';
    document.getElementById('accRegisterBox').style.display = 'none';
    document.getElementById('accProfileBox').style.display = 'block';
    document.getElementById('profUser').value = accSt.account.username;
    document.getElementById('profName').value = accSt.account.display_name || '';
    document.getElementById('profEmail').value = accSt.account.email || '';
    document.getElementById('profReqLogin').checked = !!accSt.account.require_login;
  } else {
    accBadge.className = 'pill warn';
    accBadge.textContent = 'Chưa tạo tài khoản';
    document.getElementById('accRegisterBox').style.display = 'block';
    document.getElementById('accProfileBox').style.display = 'none';
  }

  const { ok, data: ig } = await apiFetch('/api/integrations');
  if (!ok) return;
  const gd = (ig.google_drive && ig.google_drive.auth) || {};
  const gdBadge = document.getElementById('gdBadge');
  gdBadge.className = gd.authenticated ? 'pill ok' : 'pill warn';
  gdBadge.textContent = gd.authenticated ? 'Đã đăng nhập OAuth 2.0' : 'Chưa đăng nhập';
  const gdKindLabel = gd.client_kind === 'desktop'
    ? 'Desktop app (Loopback 127.0.0.1)'
    : (gd.client_kind === 'android_native'
      ? 'Android (Custom URI Scheme + PKCE — cần bật Enable custom URI scheme)'
      : (gd.client_kind === 'web' ? 'Web (khuyên đổi sang Desktop app)' : 'Chưa xác định'));
  document.getElementById('gdMeta').innerHTML =
    `Thư viện API: <strong>${gd.libs_installed ? 'Sẵn sàng' : 'Chưa cài'}</strong> · ` +
    `credentials.json: <strong>${gd.credentials_exists ? 'Đã có' : 'Chưa có'}</strong> · ` +
    `token.json: <strong>${gd.token_exists ? 'Đã có' : 'Chưa có'}</strong><br>` +
    (gd.credentials_exists ? `Loại OAuth Client: <strong>${esc(gdKindLabel)}</strong><br>` : '') +
    (gd.error ? `<span style="color:var(--danger, #f85149);">Lỗi nạp token: ${esc(gd.error)}</span><br>` : '') +
    `<span class="mono">${esc(gd.credentials_path || '')}</span>`;

  const gh = ig.github || {};
  const ghBadge = document.getElementById('ghBadge');
  ghBadge.className = gh.connected ? 'pill ok' : 'pill warn';
  ghBadge.textContent = gh.connected ? `Đã kết nối (${gh.login || gh.method})` : 'Chưa kết nối';
  document.getElementById('ghMeta').textContent = gh.connected
    ? `Tài khoản: @${gh.login || '—'} · Phương thức: ${gh.method} · Token: ${gh.token_masked || 'gh CLI'}`
    : 'Nhập GitHub Personal Access Token (PAT) để đồng bộ kho riêng tư & kiểm tra cập nhật không giới hạn.';

  const ai = ig.ai_provider || {};
  document.getElementById('aiSummaryLine').innerHTML =
    `AI hiện tại: <span class="pill info">${esc(ai.provider || 'builtin_offline')}</span> · Model: <code>${esc(ai.model || '')}</code> · API Key: <strong>${ai.has_api_key ? esc(ai.api_key_masked) : 'Không cần / Chưa đặt'}</strong>`;

  document.getElementById('connectorsBody').innerHTML = (ig.connectors || []).map((c) => `
    <tr>
      <td><strong>${esc(c.name)}</strong></td>
      <td><span class="pill info">${esc(c.kind)}</span></td>
      <td class="mono">${esc(c.endpoint_url)}</td>
      <td>${c.has_api_key ? esc(c.api_key_masked) : '—'}</td>
      <td><button class="btn secondary sm" onclick="removeConnector('${esc(c.name)}')">Xóa</button></td>
    </tr>
  `).join('') || '<tr><td colspan="5" style="color:var(--muted);">Chưa có kết nối tùy chỉnh nào.</td></tr>';
}

async function registerAccount() {
  const payload = {
    username: document.getElementById('regUser').value.trim(),
    display_name: document.getElementById('regName').value.trim(),
    email: document.getElementById('regEmail').value.trim(),
    password: document.getElementById('regPass').value,
    require_login: document.getElementById('regReqLogin').checked,
  };
  const { ok, data } = await apiFetch('/api/account/register', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  const txt = ok ? `Đã tạo tài khoản "${data.account.username}" thành công!` : (`Lỗi: ${data.detail}`);
  document.getElementById('accMsg').textContent = txt;
  showToast(txt, ok ? 'ok' : 'err');
  await checkAccountGate();
  await loadAccountAndIntegrations();
}

async function updateAccountProfile() {
  const payload = {
    display_name: document.getElementById('profName').value.trim(),
    email: document.getElementById('profEmail').value.trim(),
    require_login: document.getElementById('profReqLogin').checked,
  };
  const { ok, data } = await apiFetch('/api/account/update', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  const txt = ok ? 'Đã cập nhật hồ sơ & trạng thái khóa bảo vệ.' : (`Lỗi: ${data.detail}`);
  document.getElementById('accMsg').textContent = txt;
  showToast(txt, ok ? 'ok' : 'err');
  await checkAccountGate();
  await loadAccountAndIntegrations();
}

async function changePassword() {
  const { ok, data } = await apiFetch('/api/account/password', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      old_password: document.getElementById('oldPass').value,
      new_password: document.getElementById('newPass').value,
    }),
  });
  document.getElementById('oldPass').value = '';
  document.getElementById('newPass').value = '';
  const txt = ok ? data.message : (`Lỗi: ${data.detail}`);
  document.getElementById('accMsg').textContent = txt;
  showToast(txt, ok ? 'ok' : 'err');
}

async function logoutAccount() {
  await apiFetch('/api/account/logout', { method: 'POST' });
  showToast('Đã đăng xuất phiên làm việc.', 'info');
  await checkAccountGate();
  await loadAccountAndIntegrations();
}

function readCredsFile(evt) {
  const f = evt.target.files && evt.target.files[0];
  if (!f) return;
  const reader = new FileReader();
  reader.onload = () => { document.getElementById('gdCredsJson').value = String(reader.result || ''); };
  reader.readAsText(f);
}

async function saveGoogleCreds() {
  const raw = document.getElementById('gdCredsJson').value.trim();
  const msg = document.getElementById('gdMsg');
  const { ok, data } = await apiFetch('/api/integrations/google/credentials', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ credentials_json: raw }),
  });
  const txt = ok
    ? (`Đã lưu credentials.json (${data.client_id_masked}). ` + (data.note ? data.note : 'Bấm Bước 2 để đăng nhập Google!'))
    : (`Lỗi: ${data.detail}`);
  msg.textContent = txt;
  showToast(ok ? 'Đã lưu Google credentials.json' : txt, ok ? 'ok' : 'err');
  if (ok) document.getElementById('gdCredsJson').value = '';
  await loadAccountAndIntegrations();
}

let _gdOAuthPollTimer = null;
let _gdOAuthVisibilityHandler = null;
let _gdOAuthCheckFn = null;
let _gdCurrentAuthUrl = '';

window.onKasAndroidOAuthCallback = function () {
  if (typeof _gdOAuthCheckFn === 'function') {
    _gdOAuthCheckFn();
  } else {
    loadAccountAndIntegrations().catch(() => {});
  }
};

function openGoogleAuthUrlInBrowser(url) {
  const target = (url || _gdCurrentAuthUrl || '').trim();
  if (!target) return;
  if (window.KASAndroid && typeof window.KASAndroid.openExternalUrl === 'function') {
    window.KASAndroid.openExternalUrl(target);
  } else {
    window.open(target, '_blank', 'noopener');
  }
}

async function copyGoogleAuthUrl() {
  if (!_gdCurrentAuthUrl) return;
  try {
    await navigator.clipboard.writeText(_gdCurrentAuthUrl);
    showToast('Đã sao chép liên kết đăng nhập Google OAuth.', 'ok');
  } catch (_) {
    try {
      const ta = document.createElement('textarea');
      ta.value = _gdCurrentAuthUrl;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      ta.remove();
      showToast('Đã sao chép liên kết đăng nhập Google OAuth.', 'ok');
    } catch (_e) {
      showToast('Hãy mở trình duyệt đăng nhập Google trực tiếp bằng nút bên cạnh.', 'info');
    }
  }
}

function _renderGoogleAuthLinkBox(authUrl) {
  const wrap = document.getElementById('gdAuthLinkWrap');
  if (!wrap) return;
  if (!authUrl) {
    wrap.style.display = 'none';
    wrap.innerHTML = '';
    return;
  }
  _gdCurrentAuthUrl = authUrl;
  wrap.style.display = 'block';
  wrap.innerHTML =
    '<div class="row-actions">' +
    '<button type="button" class="btn sm" onclick="openGoogleAuthUrlInBrowser()">Mở trình duyệt đăng nhập Google</button>' +
    '<button type="button" class="btn secondary sm" onclick="copyGoogleAuthUrl()">Sao chép liên kết</button>' +
    '</div>' +
    '<div style="font-size:11.5px; color:var(--muted); margin-top:4px;">Sau khi xác thực trên trình duyệt ngoài (Chrome), hãy quay lại ứng dụng KAS — trạng thái sẽ tự cập nhật.</div>';
}

function _stopGoogleOAuthPolling() {
  if (_gdOAuthPollTimer) {
    clearInterval(_gdOAuthPollTimer);
    _gdOAuthPollTimer = null;
  }
  if (_gdOAuthVisibilityHandler) {
    document.removeEventListener('visibilitychange', _gdOAuthVisibilityHandler);
    _gdOAuthVisibilityHandler = null;
  }
  _gdOAuthCheckFn = null;
}

async function startGoogleLogin() {
  const msg = document.getElementById('gdMsg');
  const btn = document.getElementById('gdLoginBtn');
  const isAndroidWebView = Boolean(window.KASAndroid && typeof window.KASAndroid.openExternalUrl === 'function');

  _stopGoogleOAuthPolling();
  _renderGoogleAuthLinkBox('');
  btn.disabled = true;
  msg.textContent = isAndroidWebView
    ? 'Đang tạo liên kết & mở trình duyệt ngoài trên Android để đăng nhập Google...'
    : 'Đang mở trình duyệt đăng nhập Google OAuth 2.0...';

  const { ok, data } = await apiFetch('/api/integrations/google/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ open_browser: !isAndroidWebView }),
  });
  if (!ok || data.ok === false) {
    const errTxt = 'Lỗi: ' + (data.detail || data.message || 'Không thể bắt đầu OAuth');
    msg.textContent = errTxt;
    showToast(errTxt, 'err');
    btn.disabled = false;
    return;
  }

  let openedAuthUrl = Boolean(data.browser_opened);
  const maybeOpenAuthUrl = (stObj) => {
    const url = (stObj && stObj.auth_url) || '';
    if (!url) return;
    _renderGoogleAuthLinkBox(url);
    if (!openedAuthUrl) {
      openedAuthUrl = true;
      openGoogleAuthUrlInBrowser(url);
    }
  };

  if (data.status === 'done') {
    msg.textContent = data.message || 'Đăng nhập Google Drive OAuth 2.0 thành công!';
    btn.disabled = false;
    showToast(msg.textContent, 'ok');
    await loadAccountAndIntegrations();
    return;
  }
  if (data.status === 'error') {
    msg.textContent = data.message || 'Lỗi đăng nhập Google Drive.';
    btn.disabled = false;
    showToast(msg.textContent, 'err');
    return;
  }

  msg.textContent = data.message || 'Vui lòng hoàn tất đăng nhập trên trình duyệt vừa mở...';
  maybeOpenAuthUrl(data);

  const checkStatus = async () => {
    const { ok: sok, data: st } = await apiFetch('/api/integrations/google/login-status');
    if (!sok || !st) return;
    msg.textContent = st.message || st.status;
    if (st.status === 'running') {
      maybeOpenAuthUrl(st);
      return;
    }
    _stopGoogleOAuthPolling();
    _renderGoogleAuthLinkBox('');
    btn.disabled = false;
    showToast(st.message || 'Hoàn tất phiên OAuth Google Drive.', st.status === 'done' ? 'ok' : 'warn');
    await loadAccountAndIntegrations();
    if (st.status === 'done' && typeof loadOverview === 'function') {
      loadOverview().catch(() => {});
    }
  };

  _gdOAuthCheckFn = checkStatus;
  _gdOAuthPollTimer = setInterval(checkStatus, 1200);
  _gdOAuthVisibilityHandler = () => {
    if (document.visibilityState === 'visible') {
      checkStatus();
    }
  };
  document.addEventListener('visibilitychange', _gdOAuthVisibilityHandler);
}

async function logoutGoogleDrive() {
  const yes = await showConfirmModal({
    title: 'Đăng xuất Google Drive',
    message: 'Đăng xuất khỏi phiên Google Drive OAuth 2.0 trên máy tính này? Bạn có thể đăng nhập lại bất cứ lúc nào.',
    confirmText: 'Đăng xuất',
    danger: true,
  });
  if (!yes) return;
  await apiFetch('/api/integrations/google/logout', { method: 'POST' });
  _stopGoogleOAuthPolling();
  _renderGoogleAuthLinkBox('');
  document.getElementById('gdMsg').textContent = 'Đã đăng xuất Google Drive.';
  showToast('Đã đăng xuất Google Drive OAuth 2.0.', 'info');
  await loadAccountAndIntegrations();
}

async function connectGithub() {
  const tok = document.getElementById('ghTokenInput').value.trim();
  const { ok, data } = await apiFetch('/api/integrations/github/connect', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ token: tok, verify: true }),
  });
  const txt = ok ? `Đã kết nối @${data.github.login}!` : (`Lỗi: ${data.detail}`);
  document.getElementById('ghMsg').textContent = txt;
  showToast(txt, ok ? 'ok' : 'err');
  if (ok) document.getElementById('ghTokenInput').value = '';
  await loadAccountAndIntegrations();
}

async function disconnectGithub() {
  await apiFetch('/api/integrations/github/disconnect', { method: 'POST' });
  document.getElementById('ghMsg').textContent = 'Đã ngắt kết nối GitHub.';
  showToast('Đã ngắt kết nối GitHub PAT.', 'info');
  await loadAccountAndIntegrations();
}

async function addConnector() {
  const { ok, data } = await apiFetch('/api/integrations/connectors/add', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      name: document.getElementById('connName').value.trim(),
      kind: document.getElementById('connKind').value,
      endpoint_url: document.getElementById('connUrl').value.trim(),
      api_key: document.getElementById('connKey').value.trim(),
    }),
  });
  if (!ok) {
    showToast('Lỗi: ' + (data.detail || 'Không thêm được kết nối'), 'err');
    return;
  }
  document.getElementById('connName').value = '';
  document.getElementById('connUrl').value = '';
  document.getElementById('connKey').value = '';
  showToast('Đã thêm kết nối dịch vụ bên thứ 3.', 'ok');
  await loadAccountAndIntegrations();
}

async function removeConnector(name) {
  await apiFetch('/api/integrations/connectors/remove', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name }),
  });
  showToast(`Đã gỡ kết nối "${name}".`, 'info');
  await loadAccountAndIntegrations();
}

/* ==================== CÀI ĐẶT, AUTO-UPDATE & GỠ CÀI ĐẶT ==================== */

async function loadAppSettings() {
  const { ok, data } = await apiFetch('/api/settings');
  if (!ok) return;
  const s = data.settings || {};
  const theme = s.theme || 'dark';
  document.documentElement.setAttribute('data-theme', theme);
  updateThemeButton(theme);
  document.getElementById('sTheme').value = theme;
  document.getElementById('sLang').value = s.language || 'vi';
  document.getElementById('sDefaultTab').value = s.default_tab || 'vaults';
  document.getElementById('sUiPort').value = s.ui_port || 8765;
  document.getElementById('sOpenBrowser').checked = !!s.open_browser_on_start;
  document.getElementById('sAutoUpdate').checked = !!s.auto_check_updates;
  document.getElementById('sAutoInstallUpdate').checked = !!s.auto_install_updates;
  document.getElementById('sUpdateChannel').value = s.update_channel || 'stable';
  document.getElementById('sUpdateInterval').value = s.update_check_interval_hours || 6;
  document.getElementById('sBackend').value = s.drive_backend || 'auto';
  document.getElementById('sWorkers').value = s.scan_workers || 32;
  document.getElementById('sCatMode').value = s.catalog_default_mode || 'smart';
  document.getElementById('sGhRepo').value = s.github_repo || 'kariusnocr/karius-academic-system';
  document.getElementById('sDataDir').value = s.data_dir_override || '';
  document.getElementById('sIncScan').checked = !!s.scan_incremental_default;
  document.getElementById('settingsPathsBox').textContent = JSON.stringify(data.paths || {}, null, 2);
  loadUninstallPlan();
  return s;
}

async function saveAppSettings() {
  const payload = {
    theme: document.getElementById('sTheme').value,
    language: document.getElementById('sLang').value,
    default_tab: document.getElementById('sDefaultTab').value,
    ui_port: Number(document.getElementById('sUiPort').value || 8765),
    open_browser_on_start: document.getElementById('sOpenBrowser').checked,
    auto_check_updates: document.getElementById('sAutoUpdate').checked,
    auto_install_updates: document.getElementById('sAutoInstallUpdate').checked,
    update_channel: document.getElementById('sUpdateChannel').value,
    update_check_interval_hours: Number(document.getElementById('sUpdateInterval').value || 6),
    drive_backend: document.getElementById('sBackend').value,
    scan_workers: Number(document.getElementById('sWorkers').value || 32),
    catalog_default_mode: document.getElementById('sCatMode').value,
    github_repo: document.getElementById('sGhRepo').value.trim(),
    data_dir_override: document.getElementById('sDataDir').value.trim(),
    scan_incremental_default: document.getElementById('sIncScan').checked,
  };
  const { ok, data } = await apiFetch('/api/settings', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  const txt = ok ? `Đã lưu cài đặt tại ${data.saved_path}` : (`Lỗi: ${data.detail}`);
  document.getElementById('settingsMsg').textContent = txt;
  showToast(ok ? 'Đã lưu toàn bộ cài đặt KAS.' : txt, ok ? 'ok' : 'err');
  await loadAppSettings();
  await loadOverview();
}

async function resetAppSettings() {
  const yes = await showConfirmModal({
    title: 'Khôi phục cài đặt mặc định',
    message: 'Đặt lại toàn bộ cài đặt phần mềm về giá trị mặc định ban đầu?',
    confirmText: 'Khôi phục',
  });
  if (!yes) return;
  await apiFetch('/api/settings/reset', { method: 'POST' });
  document.getElementById('settingsMsg').textContent = 'Đã khôi phục cài đặt mặc định.';
  showToast('Đã khôi phục cài đặt mặc định.', 'info');
  await loadAppSettings();
}

function renderUpdateState(u) {
  _latestUpdateInfo = u;
  const box = document.getElementById('updateBox');
  const pill = document.getElementById('updateStatusPill');
  const banner = document.getElementById('updateBanner');
  const bannerTxt = document.getElementById('updateBannerText');
  const notesWrap = document.getElementById('updateNotesWrap');
  const notesBox = document.getElementById('updateNotesBox');
  const rbBtn = document.getElementById('btnRollbackUpdate');
  const histBody = document.getElementById('updateHistoryBody');

  if (!u || !u.ok) {
    if (pill) { pill.className = 'pill err'; pill.textContent = 'Lỗi kết nối'; }
    if (box) box.innerHTML = `<span class="pill err">Lỗi</span> ${esc((u && u.error) || 'Không thể kiểm tra cập nhật')}`;
    return;
  }

  if (u.update_available) {
    if (pill) { pill.className = 'pill warn'; pill.textContent = `Có bản mới v${u.latest_version}`; }
    if (box) {
      box.innerHTML = `<span class="pill warn">Có bản mới v${esc(u.latest_version)}!</span> Bản hiện tại: <code>v${esc(u.current_version)}</code> · <a href="${esc(u.release_url)}" target="_blank">${esc(u.release_name)}</a>${u.last_checked_utc ? ` · Kiểm tra lúc ${esc(u.last_checked_utc)}` : ''}`;
    }
    if (banner && !u.is_skipped) {
      banner.style.display = 'flex';
      bannerTxt.innerHTML = `Đã có <strong>Karius Academic System v${esc(u.latest_version)}</strong> (hiện tại: <code>v${esc(u.current_version)}</code>) — sẵn sàng tải &amp; xác thực SHA-256 tự động.`;
    } else if (banner) {
      banner.style.display = 'none';
    }
  } else {
    if (pill) { pill.className = 'pill ok'; pill.textContent = `Mới nhất (v${u.current_version})`; }
    if (box) {
      box.innerHTML = `<span class="pill ok">Bạn đang dùng bản mới nhất (v${esc(u.current_version)})</span> · <a href="${esc(u.release_url)}" target="_blank">${esc(u.release_name)}</a>${u.last_checked_utc ? ` · Kiểm tra lúc ${esc(u.last_checked_utc)}` : ''}`;
    }
    if (banner) banner.style.display = 'none';
  }

  if (u.release_notes && notesWrap && notesBox) {
    notesWrap.style.display = 'block';
    notesBox.textContent = u.release_notes;
  }
  if (rbBtn) {
    rbBtn.style.display = u.rollback_target ? 'inline-flex' : 'none';
    if (u.rollback_target) rbBtn.textContent = `Quay về v${u.rollback_target} (Rollback)`;
  }
  if (histBody) {
    histBody.innerHTML = (u.history || []).map((h) =>
      `<tr><td style="font-size:12px;">${esc(h.timestamp_utc)}</td><td><code>v${esc(h.from_version)} → v${esc(h.to_version)}</code></td><td>${esc(h.kind)}</td><td>${h.sha256_verified ? '<span class="pill ok">SHA-256 ✓</span>' : '<span class="pill info">HTTPS</span>'}</td></tr>`
    ).join('') || '<tr><td colspan="4" style="color:var(--muted);">Chưa có lịch sử cập nhật tự động nào.</td></tr>';
  }
}

async function checkUpdates(force = true) {
  const box = document.getElementById('updateBox');
  if (force && box) box.textContent = 'Đang kiểm tra bản phát hành mới nhất từ GitHub Releases...';
  const url = force ? '/api/update/check?force=true' : '/api/update/status';
  const { ok, data: u } = await apiFetch(url);
  if (ok) {
    renderUpdateState(u);
    if (force) {
      showToast(u.update_available ? `Đã tìm thấy bản mới v${u.latest_version}!` : `Bạn đang dùng bản mới nhất v${u.current_version}.`, u.update_available ? 'warn' : 'ok');
    }
  }
}

async function skipLatestUpdate() {
  if (!_latestUpdateInfo || !_latestUpdateInfo.latest_version) return;
  await apiFetch('/api/update/skip', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ version: _latestUpdateInfo.latest_version }),
  });
  document.getElementById('updateBanner').style.display = 'none';
  showToast(`Đã ẩn nhắc nhở cho phiên bản v${_latestUpdateInfo.latest_version}.`, 'info');
}

function showLifecycleOverlay(title, message, sub = '', showSpinner = true) {
  const ov = document.getElementById('lifecycleOverlay');
  if (!ov) return;
  const sp = document.getElementById('lifecycleSpinner');
  const t = document.getElementById('lifecycleTitle');
  const m = document.getElementById('lifecycleMessage');
  const s = document.getElementById('lifecycleSub');
  if (sp) sp.style.display = showSpinner ? 'block' : 'none';
  if (t) t.textContent = title;
  if (m) m.textContent = message;
  if (s) s.textContent = sub;
  ov.classList.add('open');
}

function attemptCloseAppWindow(doneTitle, doneMessage) {
  setTimeout(() => {
    try { window.open('', '_self'); } catch (_e) { /* ignore */ }
    try { window.close(); } catch (_e) { /* ignore */ }
    setTimeout(() => {
      showLifecycleOverlay(
        doneTitle,
        doneMessage,
        'Nếu cửa sổ trình duyệt không tự đóng do chính sách tab thường, bạn có thể đóng cửa sổ/tab này ngay bây giờ.',
        false
      );
    }, 900);
  }, 1100);
}

function waitForServerReload(expectedVersion, oldBootId = '', oldPid = 0) {
  const out = document.getElementById('updateLogOut');
  const verLabel = expectedVersion ? `v${expectedVersion}` : 'phiên bản mới';
  showLifecycleOverlay(
    `Đang khởi động lại KAS sang ${verLabel}...`,
    'Máy chủ cũ đang dừng để nạp bản mới. Giao diện sẽ tự động tải lại ngay khi sẵn sàng.',
    'Đang chờ máy chủ mới phản hồi...'
  );
  let attempts = 0;
  const timer = setInterval(async () => {
    attempts += 1;
    const sub = document.getElementById('lifecycleSub');
    if (sub) sub.textContent = `Đang kết nối lại máy chủ mới (lần thử ${attempts}/60)...`;
    try {
      const r = await fetch('/api/health?_t=' + Date.now(), { cache: 'no-store' });
      if (r.ok) {
        const h = await r.json();
        const isNewBoot = !!(oldBootId && h.boot_id && h.boot_id !== oldBootId);
        const isNewPid = !!(oldPid && h.pid && Number(h.pid) !== Number(oldPid));
        const isExpectedVer = !!(expectedVersion && h.version === expectedVersion);
        if (isNewBoot || isNewPid || isExpectedVer || (!oldBootId && !expectedVersion && attempts >= 4)) {
          clearInterval(timer);
          showLifecycleOverlay(
            `Đã khởi động lại KAS v${h.version || expectedVersion || ''}!`,
            'Đang nạp giao diện phiên bản mới...',
            '',
            true
          );
          const nextUrl = '/?_kas_v=' + encodeURIComponent(h.version || String(Date.now()));
          window.location.replace(nextUrl);
        }
      }
    } catch (_e) {
      if (out) out.textContent += '.';
    }
    if (attempts >= 60) {
      clearInterval(timer);
      showLifecycleOverlay(
        'Máy chủ đang hoàn tất khởi động lại',
        'Vui lòng nhấn F5 (hoặc mở lại biểu tượng KAS trên Desktop) nếu trang chưa tự tải lại.',
        '',
        false
      );
      if (out) out.textContent += '\nMáy chủ đã khởi động xong — vui lòng tải lại cửa sổ (F5).';
    }
  }, 900);
}

function installDownloadedAndroidApk() {
  if (!_lastDownloadedApk) {
    showToast('Chưa có tệp APK cập nhật nào được tải xuống. Hãy bấm "Tải & Cập nhật tự động ngay".', 'warn');
    return;
  }
  const { path, url } = _lastDownloadedApk;
  if (window.KASAndroid && typeof window.KASAndroid.installApkUpdate === 'function') {
    window.KASAndroid.installApkUpdate(path || '', url || '');
    showToast('Đang mở trình cài đặt gói APK của Android...', 'info', 3600);
    return;
  }
  if (url) {
    window.open(url, '_blank', 'noopener');
  }
}

async function triggerAutoUpdate(isRollback = false) {
  const isNativeApk = Boolean(window.KASAndroid);
  const yes = await showConfirmModal({
    title: isRollback ? 'Quay về phiên bản trước (Rollback)' : 'Cập nhật tự động KAS (SHA-256 Verified)',
    message: isRollback
      ? 'Xác nhận quay về phiên bản trước đó? Máy chủ cục bộ KAS sẽ tự khởi động lại.'
      : (isNativeApk
        ? 'Tự động tải gói kas-android.apk mới nhất từ GitHub Releases, kiểm chứng toàn vẹn mật mã SHA-256 và mở trình cài đặt Android?'
        : 'Tự động tải gói phát hành từ GitHub Releases, kiểm chứng toàn vẹn mật mã SHA-256, cài đặt và tự khởi động lại KAS?'),
    confirmText: isRollback ? 'Thực hiện Rollback' : 'Cập nhật ngay',
  });
  if (!yes) return;
  openTab('settings');
  const wrap = document.getElementById('updateLogWrap');
  const out = document.getElementById('updateLogOut');
  const btn = document.getElementById('btnApplyUpdate');
  const apkBtn = document.getElementById('btnInstallDownloadedApk');
  const pill = document.getElementById('updateStatusPill');
  wrap.style.display = 'block';
  out.textContent = 'Đang khởi chạy tiến trình tự động cập nhật...';
  if (btn) btn.disabled = true;
  if (apkBtn) apkBtn.style.display = 'none';
  if (pill) { pill.className = 'pill warn'; pill.textContent = 'Đang cập nhật...'; }

  let oldBootId = '';
  let oldPid = 0;
  try {
    const { ok: hok, data: h } = await apiFetch('/api/health');
    if (hok && h) {
      oldBootId = h.boot_id || '';
      oldPid = Number(h.pid || 0);
    }
  } catch (_e) {
    // ignore
  }

  const { ok, data: job } = await apiFetch('/api/update/apply', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ rollback: !!isRollback, auto_restart: !isNativeApk }),
  });
  if (!ok || !job.id) {
    out.textContent = 'Lỗi: ' + (job.detail || 'Không thể khởi chạy cập nhật');
    showToast(job.detail || 'Không thể khởi chạy cập nhật', 'err');
    if (btn) btn.disabled = false;
    return;
  }

  let expectedVer = '';
  const poll = async () => {
    try {
      const { ok: pok, data: cur } = await apiFetch('/api/update/jobs/' + encodeURIComponent(job.id));
      if (!pok) {
        if (!isNativeApk) waitForServerReload(expectedVer, oldBootId, oldPid);
        return;
      }
      if (cur.to_version) expectedVer = cur.to_version;
      out.textContent = (cur.logs || []).join('\n') || 'Đang xử lý...';
      out.scrollTop = out.scrollHeight;
      if (cur.status === 'running') {
        setTimeout(poll, 550);
        return;
      }
      if (btn) btn.disabled = false;
      if (cur.requires_apk_install) {
        _lastDownloadedApk = {
          path: cur.apk_path || '',
          url: cur.apk_url || '',
          version: cur.to_version || expectedVer,
        };
        if (apkBtn) apkBtn.style.display = 'inline-flex';
        if (pill) {
          pill.className = 'pill ok';
          pill.textContent = `APK v${cur.to_version || expectedVer} sẵn sàng cài đặt`;
        }
        showToast(
          `Đã tải & xác thực SHA-256 cho kas-android.apk v${cur.to_version || expectedVer}. Đang mở trình cài đặt Android...`,
          'ok',
          5200
        );
        if (window.KASAndroid && typeof window.KASAndroid.installApkUpdate === 'function') {
          window.KASAndroid.installApkUpdate(cur.apk_path || '', cur.apk_url || '');
        }
        return;
      }
      if (cur.restarting) {
        if (pill) { pill.className = 'pill ok'; pill.textContent = `Đang khởi động lại → v${cur.to_version}...`; }
        showToast(`Đang khởi động lại sang KAS v${cur.to_version}...`, 'ok');
        waitForServerReload(cur.to_version || expectedVer, oldBootId, oldPid);
        return;
      }
      if (cur.ok) {
        if (pill) { pill.className = 'pill ok'; pill.textContent = cur.updated ? `Đã cập nhật v${cur.to_version}` : 'Đã ở bản mới nhất'; }
        await checkUpdates(false);
      } else {
        if (pill) { pill.className = 'pill err'; pill.textContent = 'Cập nhật thất bại'; }
        showToast('Cập nhật gặp lỗi — kiểm tra nhật kí bên dưới hoặc mục Nhật kí & Báo lỗi.', 'err', 5000);
      }
    } catch (_err) {
      if (!isNativeApk) {
        waitForServerReload(expectedVer, oldBootId, oldPid);
      } else if (btn) {
        btn.disabled = false;
      }
    }
  };
  setTimeout(poll, 400);
}

async function exportSettings() {
  const { data } = await apiFetch('/api/settings/export');
  const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = `kas-backup-${new Date().toISOString().slice(0, 10)}.json`;
  a.click();
  showToast('Đã xuất tệp sao lưu cấu hình JSON.', 'ok');
}

async function shutdownServer() {
  const yes = await showConfirmModal({
    title: 'Tắt máy chủ nền KAS',
    message: 'Máy chủ nền và cửa sổ Karius Academic System sẽ tự động đóng ngay bây giờ.',
    confirmText: 'Tắt & Đóng ứng dụng',
    danger: true,
  });
  if (!yes) return;
  showLifecycleOverlay(
    'Đang tắt Karius Academic System...',
    'Đang dừng máy chủ cục bộ và đóng cửa sổ ứng dụng.',
    '',
    true
  );
  await apiFetch('/api/shutdown', { method: 'POST' }).catch(() => {});
  document.getElementById('settingsMsg').textContent = 'Đã gửi lệnh tắt máy chủ nền KAS.';
  attemptCloseAppWindow('Đã tắt Karius Academic System', 'Máy chủ cục bộ KAS đã dừng an toàn.');
}

async function loadUninstallPlan() {
  const rmCfg = !!(document.getElementById('unRmConfig') && document.getElementById('unRmConfig').checked);
  const rmData = !!(document.getElementById('unRmData') && document.getElementById('unRmData').checked);
  const { ok, data: p } = await apiFetch(`/api/uninstall/plan?remove_config=${rmCfg}&remove_data=${rmData}`);
  if (!ok) return;
  const body = document.getElementById('uninstallPlanBody');
  if (!body) return;
  body.innerHTML = (p.items || []).map((it) => {
    const pill = it.selected
      ? '<span class="pill err">Sẽ xóa</span>'
      : (it.exists ? '<span class="pill ok">Giữ lại</span>' : '<span class="pill">Không có</span>');
    const sz = it.size_human && it.size_human !== '—' && it.exists ? ` (${esc(it.size_human)})` : '';
    return `<tr><td>${pill}</td><td style="font-size:12px;">${esc(it.label)}${sz}</td><td style="font-size:11px; color:var(--muted);"><code>${esc(it.path)}</code></td></tr>`;
  }).join('');
  if (p.windows_powershell_cmd && document.getElementById('uninstallPsCmd')) {
    document.getElementById('uninstallPsCmd').textContent = p.windows_powershell_cmd;
  }
}

async function executeUninstallFromUi() {
  const rmCfg = !!document.getElementById('unRmConfig').checked;
  const rmData = !!document.getElementById('unRmData').checked;
  const extraTxt = (rmCfg || rmData)
    ? 'Bạn đã chọn xóa thêm cấu hình/dữ liệu chỉ mục của KAS. Thư mục tài liệu cá nhân và Google Drive vẫn được giữ nguyên tuyệt đối.'
    : 'Cấu hình (~/.config/kas) và dữ liệu chỉ mục (~/.local/share/kas) sẽ được giữ lại an toàn.';
  const confirmed = await showConfirmModal({
    title: 'Gỡ cài đặt Karius Academic System (KAS)',
    message: extraTxt,
    confirmText: 'Gỡ cài đặt & Đóng ứng dụng',
    danger: true,
    requireTyped: 'GO-CAI-DAT',
    placeholder: 'GO-CAI-DAT',
  });
  if (!confirmed) {
    document.getElementById('uninstallMsg').textContent = 'Đã hủy thao tác gỡ cài đặt.';
    return;
  }
  showLifecycleOverlay(
    'Đang gỡ cài đặt Karius Academic System...',
    'Đang dừng máy chủ nền, đóng ứng dụng và dọn sạch các thành phần đã chọn.',
    'Tài liệu cá nhân và Google Drive của bạn được bảo toàn 100%.',
    true
  );
  const { ok, data } = await apiFetch('/api/uninstall/run', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ remove_config: rmCfg, remove_data: rmData, confirm: true, dry_run: false }),
  });
  if (!ok) {
    const ov = document.getElementById('lifecycleOverlay');
    if (ov) ov.classList.remove('open');
    const errTxt = 'Lỗi: ' + (data.detail || 'Không thể gỡ cài đặt');
    document.getElementById('uninstallMsg').textContent = errTxt;
    showToast(errTxt, 'err', 6000);
    return;
  }
  const txt = data.message || 'Đang gỡ cài đặt KAS — ứng dụng sẽ tự đóng ngay bây giờ.';
  document.getElementById('uninstallMsg').textContent = txt;
  attemptCloseAppWindow(
    'Đã bắt đầu gỡ cài đặt KAS',
    'Máy chủ đã dừng và trình gỡ cài đặt nền đang hoàn tất dọn sạch. Tài liệu cá nhân & Google Drive của bạn được giữ nguyên 100%.'
  );
}

/* ==================== KHO DỮ LIỆU (MULTI-VAULT) ==================== */

async function loadVaults() {
  const { ok, data: res } = await apiFetch('/api/vaults');
  if (!ok) return {};
  _vaultsCache = res.vaults || [];
  document.getElementById('vaultCount').textContent = _vaultsCache.length;
  document.getElementById('noVaultBanner').style.display = _vaultsCache.length ? 'none' : 'block';

  const dot = document.getElementById('vaultDot');
  if (dot) dot.style.background = _vaultsCache.length ? 'var(--ok)' : 'var(--warn)';

  const sel = document.getElementById('vaultSelect');
  if (!_vaultsCache.length) {
    sel.innerHTML = '<option value="">(Chưa kết nối kho nào)</option>';
  } else {
    sel.innerHTML = _vaultsCache.map((v) =>
      `<option value="${esc(v.slug)}" ${v.slug === res.active_slug ? 'selected' : ''}>${esc(v.name)} (${v.source_kind === 'local' ? 'Cục bộ' : 'Drive'})</option>`
    ).join('');
  }

  document.getElementById('vaultCards').innerHTML = _vaultsCache.map((v) => {
    const isAct = v.slug === res.active_slug;
    const kindBadge = v.source_kind === 'local'
      ? '<span class="pill ok">Local FS</span>'
      : '<span class="pill info">Google Drive</span>';
    const modeLabel = v.effective_mode === 'academic_v7' ? 'Chuẩn KAS V7' : 'Kho thường';
    return `
      <div class="card interactive ${isAct ? 'vault-active' : ''}">
        <div class="card-head">
          <strong style="font-size:15px;">${esc(v.name)}</strong>
          <div class="row-actions">${kindBadge}<span class="pill warn">${modeLabel}</span></div>
        </div>
        <div class="mono" style="color:var(--muted); margin-bottom:8px;">${esc(v.root)}</div>
        <div style="font-size:12px; color:var(--muted); margin-bottom:14px;">
          Mã kho: <code>${esc(v.slug)}</code> · Quét cuối: ${esc(v.last_scan_utc || 'chưa quét')}
        </div>
        <div class="row-actions">
          ${isAct
            ? '<span class="pill ok">Đang hoạt động</span>'
            : `<button class="btn sm" onclick="switchVault('${esc(v.slug)}')">Chọn kho</button>`}
          <button class="btn secondary sm" onclick="scanVault('${esc(v.slug)}')">Quét chỉ mục</button>
          <button class="btn secondary sm" onclick="removeVault('${esc(v.slug)}')">Gỡ</button>
        </div>
      </div>`;
  }).join('') || '<div class="card" style="color:var(--muted);">Chưa có kho nào được đăng ký. Hãy dán đường dẫn thư mục máy hoặc URL Google Drive vào khung phía trên.</div>';
  return res;
}

async function addVault() {
  const source = document.getElementById('vSource').value.trim();
  const name = document.getElementById('vName').value.trim();
  const mode = document.getElementById('vMode').value;
  const msg = document.getElementById('vaultFormMsg');
  if (!source) {
    msg.textContent = 'Vui lòng nhập đường dẫn hoặc URL Google Drive.';
    showToast('Vui lòng nhập đường dẫn thư mục hoặc URL Google Drive.', 'warn');
    return;
  }
  msg.textContent = 'Đang kết nối kho...';
  const { ok, data } = await apiFetch('/api/vaults/add', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ source, name: name || null, mode, activate: true }),
  });
  if (!ok) {
    const errTxt = 'Lỗi: ' + (data.detail || 'Không thể kết nối');
    msg.textContent = errTxt;
    showToast(errTxt, 'err');
    return;
  }
  document.getElementById('vSource').value = '';
  document.getElementById('vName').value = '';
  msg.textContent = `Đã kết nối kho "${data.vault.name}" (${data.vault.slug}).`;
  showToast(`Đã kết nối & kích hoạt kho "${data.vault.name}".`, 'ok');
  await refreshAll();
}

async function switchVault(slug) {
  if (!slug) return;
  const { ok } = await apiFetch('/api/vaults/activate', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ slug, persist: true }),
  });
  resetExplorerState();
  if (ok) showToast(`Đã chuyển sang kho "${slug}".`, 'info', 2200);
  await refreshAll();
  const expSec = document.getElementById('tab-explorer');
  if (expSec && expSec.classList.contains('active')) {
    await loadExplorer('', { pushHistory: false });
  }
}

async function removeVault(slug) {
  const yes = await showConfirmModal({
    title: `Gỡ kho "${slug}"`,
    message: 'Gỡ kho này khỏi danh sách quản lý KAS? Không xóa bất kỳ tệp tin hay thư mục gốc nào của bạn.',
    confirmText: 'Gỡ khỏi danh sách',
    danger: true,
  });
  if (!yes) return;
  await apiFetch('/api/vaults/remove', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ slug }),
  });
  showToast(`Đã gỡ kho "${slug}" khỏi danh sách quản lý.`, 'info');
  await refreshAll();
}

async function scanVault(slug) {
  await switchVault(slug);
  document.getElementById('vaultTaskBox').style.display = 'block';
  await runBackgroundTask('quet', [], 'vaultTaskOut');
}

const _activeTaskPolls = {};

async function runBackgroundTask(command, args, outId) {
  const outEl = document.getElementById(outId);
  if (_activeTaskPolls[outId]) {
    clearInterval(_activeTaskPolls[outId]);
    delete _activeTaskPolls[outId];
  }
  outEl.style.display = 'block';
  outEl.textContent = `Đang khởi chạy lệnh: kas ${command} ${args.join(' ')} ...`;
  const { ok, data: task } = await apiFetch('/api/tasks/run', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ command, args }),
  });
  if (!ok || !task || !task.id) {
    outEl.textContent = 'Lỗi: ' + ((task && task.detail) || 'Không chạy được tác vụ');
    showToast((task && task.detail) || 'Không chạy được tác vụ', 'err');
    return;
  }
  showToast(`Đang thực thi tác vụ "kas ${command}"...`, 'info', 2400);
  const startedAt = Date.now();
  let inFlight = false;
  const poll = setInterval(async () => {
    if (inFlight) return;
    inFlight = true;
    try {
      const { ok: sok, data: st } = await apiFetch('/api/tasks/' + encodeURIComponent(task.id));
      if (!sok || !st) return;
      const elapsedSec = Math.max(1, Math.round((Date.now() - startedAt) / 1000));
      if (st.output) {
        outEl.textContent = st.status === 'running'
          ? `${st.output}\n[Đang chạy... ${elapsedSec}s]`
          : st.output;
      } else {
        outEl.textContent = st.status === 'running'
          ? `Đang chạy kas ${command}... (${elapsedSec}s)`
          : `Trạng thái: ${st.status}`;
      }
      outEl.scrollTop = outEl.scrollHeight;
      if (st.status !== 'running') {
        clearInterval(poll);
        if (_activeTaskPolls[outId] === poll) delete _activeTaskPolls[outId];
        showToast(st.status === 'done' ? `Hoàn tất "kas ${command}".` : `Tác vụ "kas ${command}" kết thúc với cảnh báo.`, st.status === 'done' ? 'ok' : 'warn');
        await loadVaults();
        await loadOverview();
      }
    } finally {
      inFlight = false;
    }
  }, 800);
  _activeTaskPolls[outId] = poll;
}

async function initVaultStructure() {
  const yes = await showConfirmModal({
    title: 'Khởi tạo khung thư mục Chuẩn KAS V7',
    message: 'Tạo tự động khung thư mục chuẩn ([00] TỔNG QUAN, [01] DANH SÁCH, [02] NHẬT KÍ, [07] KIỂM TRA) cho kho đang chọn?',
    confirmText: 'Khởi tạo khung V7',
  });
  if (!yes) return;
  const { ok, data: res } = await apiFetch('/api/vaults/init-structure', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ confirm: true }),
  });
  showToast(ok ? `Đã khởi tạo khung Chuẩn KAS cho "${res.root_name}".` : `Lỗi: ${res.detail}`, ok ? 'ok' : 'err');
  await refreshAll();
}

/* ==================== QUY TẮC ĐẶT TÊN ==================== */

function fillRulesForm(r) {
  document.getElementById('rFolderIndexStyle').value = r.folder_index_style || 'bracket_2';
  document.getElementById('rFolderCase').value = r.folder_case || 'upper';
  document.getElementById('rFileCase').value = r.file_case || 'title';
  document.getElementById('rFileSep').value = r.file_separator ?? ' - ';
  document.getElementById('rMaxLen').value = r.max_name_length ?? 180;
  document.getElementById('rForbiddenChars').value = r.forbidden_chars || '';
  if (document.getElementById('rDateFormat')) document.getElementById('rDateFormat').value = r.date_format || 'none';
  if (document.getElementById('rVersionStyle')) document.getElementById('rVersionStyle').value = r.version_style || 'none';
  if (document.getElementById('rCatalogProfile')) document.getElementById('rCatalogProfile').value = r.catalog_profile || 'academic_v7';
  if (document.getElementById('rFileTemplate')) document.getElementById('rFileTemplate').value = r.file_template || '';
  document.getElementById('rFolderReqIdx').checked = !!r.folder_require_index_prefix;
  document.getElementById('rFolderNoUnder').checked = !!r.folder_forbid_underscore;
  document.getElementById('rFileNoIdx').checked = !!r.file_forbid_index_prefix;
  document.getElementById('rFileNoDate').checked = !!r.file_forbid_date_prefix;
  document.getElementById('rFileReqExtra').checked = !!r.file_require_extra_info;
  document.getElementById('rFileNoUnder').checked = !!r.file_forbid_underscore;
  document.getElementById('rLowerExt').checked = !!r.lowercase_extension;
  document.getElementById('rUnicodeNfc').checked = !!r.unicode_nfc;
  document.getElementById('rStripAccents').checked = !!r.strip_accents;
  if (document.getElementById('rNormDates')) document.getElementById('rNormDates').checked = !!r.normalize_dates_to_iso;
  if (document.getElementById('rNormVer')) document.getElementById('rNormVer').checked = !!r.normalize_version_tags;
  if (document.getElementById('rPosixOnly')) document.getElementById('rPosixOnly').checked = !!r.posix_portable_only;
  document.getElementById('rAcronyms').value = Object.values(r.acronyms_upper || {}).join(', ');
  document.getElementById('rIgnored').value = (r.ignored_folders || []).join(', ');
  document.getElementById('rReplacements').value = Object.entries(r.custom_replacements || {})
    .map(([k, v]) => `${k} => ${v}`).join('\n');
  document.getElementById('rRegexBlacklist').value = (r.custom_regex_blacklist || []).join('\n');
}

function collectRulesForm(presetOverride) {
  const acMap = {};
  document.getElementById('rAcronyms').value.split(',').map((x) => x.trim()).filter(Boolean).forEach((x) => {
    acMap[x.toLowerCase()] = x;
  });
  const repMap = {};
  document.getElementById('rReplacements').value.split('\n').map((x) => x.trim()).filter(Boolean).forEach((line) => {
    const idx = line.indexOf('=>');
    if (idx > 0) repMap[line.slice(0, idx).trim()] = line.slice(idx + 2).trim();
  });
  return {
    preset: presetOverride || 'custom',
    folder_index_style: document.getElementById('rFolderIndexStyle').value,
    folder_case: document.getElementById('rFolderCase').value,
    file_case: document.getElementById('rFileCase').value,
    file_separator: document.getElementById('rFileSep').value,
    max_name_length: Number(document.getElementById('rMaxLen').value || 0),
    forbidden_chars: document.getElementById('rForbiddenChars').value,
    date_format: document.getElementById('rDateFormat')?.value || 'none',
    version_style: document.getElementById('rVersionStyle')?.value || 'none',
    catalog_profile: document.getElementById('rCatalogProfile')?.value || 'academic_v7',
    file_template: document.getElementById('rFileTemplate')?.value || '',
    folder_require_index_prefix: document.getElementById('rFolderReqIdx').checked,
    folder_forbid_underscore: document.getElementById('rFolderNoUnder').checked,
    file_forbid_index_prefix: document.getElementById('rFileNoIdx').checked,
    file_forbid_date_prefix: document.getElementById('rFileNoDate').checked,
    file_require_extra_info: document.getElementById('rFileReqExtra').checked,
    file_forbid_underscore: document.getElementById('rFileNoUnder').checked,
    lowercase_extension: document.getElementById('rLowerExt').checked,
    unicode_nfc: document.getElementById('rUnicodeNfc').checked,
    strip_accents: document.getElementById('rStripAccents').checked,
    normalize_dates_to_iso: !!document.getElementById('rNormDates')?.checked,
    normalize_version_tags: !!document.getElementById('rNormVer')?.checked,
    posix_portable_only: !!document.getElementById('rPosixOnly')?.checked,
    acronyms_upper: acMap,
    ignored_folders: document.getElementById('rIgnored').value.split(',').map((x) => x.trim()).filter(Boolean),
    custom_replacements: repMap,
    custom_regex_blacklist: document.getElementById('rRegexBlacklist').value.split('\n').map((x) => x.trim()).filter(Boolean),
  };
}

async function loadNamingRules() {
  const { ok, data: d } = await apiFetch('/api/rules');
  if (!ok) return;
  _rulesPayload = d;
  document.getElementById('rulesSourceMeta').textContent = `Preset hiện hành: ${d.rules.preset} · Hồ sơ Danh mục: ${d.rules.catalog_profile || 'academic_v7'} · Nguồn: ${d.source}`;
  document.getElementById('presetCards').innerHTML = Object.entries(d.presets || {}).map(([key, meta]) => `
    <div class="card interactive ${d.rules.preset === key ? 'preset-active' : ''}" style="cursor:pointer;" onclick="selectPreset('${esc(key)}')">
      <div class="card-head" style="margin-bottom:6px;">
        <strong>${esc(meta.name)}</strong>
        <span class="pill ${d.rules.preset === key ? 'ok' : 'info'}">${esc(key)}</span>
      </div>
      <div style="font-size:12px; color:var(--muted);">${esc(meta.description)}</div>
    </div>
  `).join('');
  fillRulesForm(d.rules);
  await livePreviewRule();
}

async function selectPreset(presetKey) {
  if (!_rulesPayload || !_rulesPayload.presets[presetKey]) return;
  fillRulesForm(_rulesPayload.presets[presetKey].rules);
  document.getElementById('rulesSaveMsg').textContent = `Đã nạp mẫu "${presetKey}" — bấm "Lưu cho Kho hiện tại" hoặc "Lưu mặc định Toàn cục" để áp dụng.`;
  await livePreviewRule(presetKey);
}

async function saveNamingRules(scope) {
  const rules = collectRulesForm();
  const { ok, data: r } = await apiFetch('/api/rules', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ scope, rules }),
  });
  const txt = ok
    ? `Đã lưu quy tắc đặt tên (${scope === 'global' ? 'Toàn cục' : 'Kho hiện tại'}) tại: ${r.saved_path}`
    : `Lỗi: ${r.detail}`;
  document.getElementById('rulesSaveMsg').textContent = txt;
  showToast(ok ? 'Đã lưu quy tắc đặt tên.' : txt, ok ? 'ok' : 'err');
  await loadNamingRules();
}

async function resetNamingRules(scope) {
  await apiFetch('/api/rules/reset', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ scope }),
  });
  document.getElementById('rulesSaveMsg').textContent = 'Đã khôi phục quy tắc đặt tên về mặc định của kho.';
  showToast('Đã khôi phục quy tắc đặt tên mặc định.', 'info');
  await loadNamingRules();
}

async function livePreviewRule(presetOverride) {
  const sample = document.getElementById('ruleTestInput').value;
  const isFolder = document.getElementById('ruleTestIsFolder').checked;
  const box = document.getElementById('rulePreviewBox');
  if (!sample) { box.innerHTML = ''; return; }
  const rules = collectRulesForm(presetOverride);
  const { ok, data: res } = await apiFetch('/api/rules/preview', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name: sample, is_folder: isFolder, rules }),
  });
  if (!ok) return;
  const item = (res.results || [])[0];
  if (!item) return;
  const badge = item.compliant
    ? '<span class="pill ok">ĐẠT CHUẨN 100%</span>'
    : `<span class="pill warn">${item.issues.length} PHÁT HIỆN</span>`;
  const issuesHtml = item.issues.map((i) => {
    const cls = i.severity === 'LỖI' ? 'err' : (i.severity === 'CẢNH BÁO' ? 'warn' : 'info');
    return `<div style="margin-top:6px;"><span class="pill ${cls}">${esc(i.severity)}</span> <code>${esc(i.code)}</code> — ${esc(i.description)}</div>`;
  }).join('');
  box.innerHTML = `
    <div class="row-actions" style="margin-bottom:8px;">${badge} <span>Gốc: <code>${esc(item.original)}</code></span> → <span>Đề xuất: <strong style="color:var(--ok);">${esc(item.suggested)}</strong></span> <span class="pill info">${esc(String(item.utf8_bytes || 0))}B UTF-8</span></div>
    ${issuesHtml}
  `;
}

async function runAiNamingSimulator() {
  const sample = document.getElementById('ruleTestInput').value;
  const isFolder = document.getElementById('ruleTestIsFolder').checked;
  const box = document.getElementById('aiNamingSimBox');
  if (!sample || !box) return;
  box.innerHTML = '<div style="color:var(--muted);">Đang chạy Pipeline 6 tầng + AI đặt tên chuẩn quốc tế...</div>';
  const rules = collectRulesForm();
  const { ok, data } = await apiFetch('/api/v2/naming/ai-suggest', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      name: sample,
      is_folder: isFolder,
      rules,
      catalog_profile: rules.catalog_profile,
      use_ai: true,
    }),
  });
  if (!ok || !data?.result) {
    box.innerHTML = `<div class="pill err">Lỗi Pipeline AI: ${esc(data?.detail || 'Không xác định')}</div>`;
    return;
  }
  const r = data.result;
  const pct = Math.round((r.confidence || 0) * 100);
  const stages = (r.stages_applied || []).map((s) => `<code>${esc(s)}</code>`).join(' → ');
  box.innerHTML = `
    <div class="card" style="padding:12px; background:var(--panel-2, rgba(255,255,255,0.03));">
      <div class="row-actions" style="margin-bottom:8px;">
        <span class="pill ${r.needs_review ? 'warn' : 'ok'}">AI Tin cậy ${pct}%</span>
        <span class="pill info">${esc(r.provider)} · ${esc(r.model)}</span>
        <span class="pill info">DDC ${esc(r.ddc)} · ${esc(r.category_code)} · JD ${esc(r.johnny_decimal)}</span>
      </div>
      <div><strong>Tên đề xuất (AI + Guardrail):</strong> <code style="color:var(--ok); font-weight:700;">${esc(r.suggested_name)}</code></div>
      <div style="margin-top:4px;"><strong>Danh mục V8 (${esc(r.catalog_profile)}):</strong> <code>${esc(r.catalog_title || '—')}</code></div>
      <div style="margin-top:4px;"><strong>Phân loại &amp; Siêu dữ liệu:</strong> ${esc(r.category_name)} · Ngày: <code>${esc(r.date_iso || r.year || '—')}</code> · Phiên bản: <code>${esc(r.version || '—')}</code></div>
      <div style="margin-top:4px;"><strong>Các tầng xử lý:</strong> ${stages}</div>
      <div style="margin-top:4px; color:var(--muted);">${esc(r.reasoning || '')}</div>
    </div>
  `;
}

/* ==================== TRỢ LÝ AI & AGENT (MCP) ==================== */

async function loadAiPanel() {
  const { ok, data: d } = await apiFetch('/api/ai/config');
  if (!ok) return;
  _aiPayload = d;
  const c = d.config || {};
  document.getElementById('aiProvider').value = c.provider || 'builtin_offline';
  document.getElementById('aiModel').value = c.model || '';
  document.getElementById('aiBaseUrl').value = c.base_url || '';
  document.getElementById('aiApiKey').value = '';
  document.getElementById('aiKeyStatus').textContent = c.has_api_key ? `(Đã lưu: ${c.api_key_masked})` : '(Chưa đặt)';
  document.getElementById('aiActiveBadge').textContent = `Provider: ${c.provider} · Model: ${c.model}`;
  const fccBadge = document.getElementById('fccStatusBadge');
  if (fccBadge && c.provider === 'free_claude_code') {
    fccBadge.className = 'pill ok';
    fccBadge.textContent = 'KAS đang dùng FCC';
  }
  renderMcpSnippet();
  if (_chatHistory.length === 0 && !document.getElementById('chatBox').children.length) {
    appendChat('bot', 'Xin chào! Tôi là Trợ Lý AI & Agent của Karius Academic System (KAS). Hãy bấm một gợi ý phía trên hoặc nhập câu hỏi bất kỳ để thao tác trên kho dữ liệu của bạn.');
  }
}

function onAiProviderChange() {
  if (!_aiPayload) return;
  const p = document.getElementById('aiProvider').value;
  const meta = _aiPayload.providers[p];
  if (meta) {
    document.getElementById('aiModel').value = meta.default_model || '';
    document.getElementById('aiBaseUrl').value = meta.default_base_url || '';
  }
}

async function saveAiConfig(clearKey) {
  const payload = {
    provider: document.getElementById('aiProvider').value,
    model: document.getElementById('aiModel').value.trim(),
    base_url: document.getElementById('aiBaseUrl').value.trim(),
    clear_api_key: !!clearKey,
  };
  const k = document.getElementById('aiApiKey').value.trim();
  if (k && !clearKey) payload.api_key = k;
  const { ok, data: r } = await apiFetch('/api/ai/config', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  document.getElementById('aiCfgMsg').textContent = ok ? 'Đã lưu!' : ('Lỗi: ' + r.detail);
  showToast(ok ? 'Đã lưu cấu hình AI Provider.' : ('Lỗi: ' + r.detail), ok ? 'ok' : 'err');
  await loadAiPanel();
}

function _mcpSelectionTarget(key) {
  if (key === 'antigravity_stdio') return { client: 'antigravity', transport: 'stdio', statusKey: 'antigravity', label: 'Antigravity (stdio)' };
  if (key === 'antigravity_http') return { client: 'antigravity', transport: 'http', statusKey: 'antigravity', label: 'Antigravity (HTTP)' };
  if (key === 'antigravity_fcc') return { client: 'antigravity', transport: 'stdio', statusKey: 'antigravity', label: 'Antigravity + FCC' };
  if (key === 'claude_desktop') return { client: 'claude', transport: 'stdio', statusKey: 'claude', label: 'Claude Desktop' };
  if (key === 'cursor_antigravity') return { client: 'cursor', transport: 'stdio', statusKey: 'cursor', label: 'Cursor / Windsurf' };
  return { client: 'antigravity', transport: 'http', statusKey: 'antigravity', label: 'Antigravity (HTTP)' };
}

function renderMcpClientStatus(statusObj) {
  const st = statusObj || (_aiPayload && _aiPayload.mcp && _aiPayload.mcp.client_status);
  if (!st) return;
  const sel = document.getElementById('mcpClientSel');
  const key = sel ? sel.value : 'antigravity_stdio';
  const target = _mcpSelectionTarget(key);
  const badge = document.getElementById('mcpAntigravityBadge');
  const metaEl = document.getElementById('mcpMetaSummary');
  const pathEl = document.getElementById('mcpConfigPathLine');
  const btnInst = document.getElementById('btnMcpInstall');
  const btnUninst = document.getElementById('btnMcpUninstall');

  const toolsCnt = st.tools_count || (_aiPayload && _aiPayload.mcp && _aiPayload.mcp.tools_count) || 50;
  if (metaEl) {
    metaEl.innerHTML = `Tự động ghi <code>mcp_config.json</code> (sao lưu <code>.bak</code>) để AI Agent dùng <strong>${esc(String(toolsCnt))} công cụ MCP ${esc(st.protocol_version || '2026-07-28')}</strong> &amp; <strong>Resource Templates</strong>.`;
  }

  const clientInfo = (st.clients && st.clients[target.statusKey]) || null;
  const isAg = target.statusKey === 'antigravity';
  const connected = isAg ? !!st.antigravity_connected : !!(clientInfo && clientInfo.installed);
  const activeTr = isAg ? (st.antigravity_transport || 'none') : (clientInfo ? clientInfo.transport : 'none');

  if (badge) {
    badge.className = 'pill ' + (connected ? 'ok' : 'warn');
    badge.textContent = connected
      ? `${isAg ? 'Antigravity' : target.label}: Đã kết nối (${activeTr})`
      : `${isAg ? 'Antigravity' : target.label}: Chưa kết nối`;
  }
  if (pathEl && clientInfo) {
    pathEl.innerHTML = `Tệp cấu hình đích: <code>${esc(clientInfo.path || '')}</code>`;
  }
  if (btnInst) {
    btnInst.textContent = connected
      ? `Cập nhật cấu hình ${target.label}`
      : `Kết nối tự động vào ${target.label}`;
  }
  if (btnUninst) {
    btnUninst.style.display = connected ? '' : 'none';
  }
}

function _renderFccProbeResult(fcc) {
  const badge = document.getElementById('fccStatusBadge');
  const msg = document.getElementById('fccProbeMsg');
  const picker = document.getElementById('fccModelPicker');
  if (!fcc) return;
  if (badge) {
    if (fcc.ok) {
      badge.className = 'pill ok';
      badge.textContent = `FCC Online · ${fcc.models_count || 0} model (${fcc.latency_ms || 0}ms)`;
    } else if (fcc.auth_required) {
      badge.className = 'pill warn';
      badge.textContent = 'Cần FCC Token';
    } else {
      badge.className = 'pill err';
      badge.textContent = 'FCC chưa chạy';
    }
  }
  if (picker && Array.isArray(fcc.models) && fcc.models.length) {
    picker.innerHTML = fcc.models
      .map((m) => `<option value="${esc(m.id)}">${esc(m.display_name || m.id)} (${esc(m.provider || 'fcc')})</option>`)
      .join('');
    if (fcc.recommended_model) {
      picker.value = fcc.recommended_model;
    }
  }
  if (msg) {
    if (fcc.ok) {
      msg.style.color = 'var(--ok)';
      msg.textContent = `Đã kết nối ${fcc.root_url} · Model hoạt động: ${fcc.active_model || fcc.recommended_model || '—'}`;
    } else {
      msg.style.color = 'var(--warn)';
      msg.textContent = fcc.error || `Không kết nối được FCC tại ${fcc.root_url || 'http://127.0.0.1:8082'}.`;
    }
  }
}

async function probeFccServer() {
  const baseUrl = (document.getElementById('aiBaseUrl')?.value || '').trim();
  const apiKey = (document.getElementById('aiApiKey')?.value || '').trim();
  const prov = document.getElementById('aiProvider')?.value;
  const params = new URLSearchParams();
  if (prov === 'free_claude_code' && baseUrl) params.set('base_url', baseUrl);
  if (apiKey) params.set('api_key', apiKey);
  const q = params.toString() ? `?${params.toString()}` : '';
  const { ok, data } = await apiFetch(`/api/ai/fcc/status${q}`);
  if (!ok) {
    showToast('Không kiểm tra được máy chủ FCC.', 'err');
    return;
  }
  const fcc = data.fcc || {};
  _renderFccProbeResult(fcc);
  if (fcc.ok && fcc.recommended_model) {
    document.getElementById('aiProvider').value = 'free_claude_code';
    document.getElementById('aiBaseUrl').value = fcc.openai_base_url || 'http://127.0.0.1:8082/v1';
    if (!document.getElementById('aiModel').value.trim() || prov !== 'free_claude_code') {
      document.getElementById('aiModel').value = fcc.recommended_model;
    }
    showToast(`Đã tìm thấy ${fcc.models_count || 0} model trên Free Claude Code!`, 'ok');
  } else {
    showToast(fcc.error || 'Máy chủ FCC chưa khởi động.', 'warn');
  }
}

function selectFccModel() {
  const picker = document.getElementById('fccModelPicker');
  if (!picker || !picker.value) return;
  document.getElementById('aiProvider').value = 'free_claude_code';
  if (!document.getElementById('aiBaseUrl').value.trim()) {
    document.getElementById('aiBaseUrl').value = 'http://127.0.0.1:8082/v1';
  }
  document.getElementById('aiModel').value = picker.value;
}

async function connectFccQuick() {
  const prov = document.getElementById('aiProvider')?.value;
  const rawBase = (document.getElementById('aiBaseUrl')?.value || '').trim();
  const model = (document.getElementById('fccModelPicker')?.value || (prov === 'free_claude_code' ? document.getElementById('aiModel')?.value : '') || '').trim();
  const apiKey = (document.getElementById('aiApiKey')?.value || '').trim();
  const payload = {
    base_url: prov === 'free_claude_code' && rawBase ? rawBase : 'http://127.0.0.1:8082',
    model,
    auto_detect_model: true,
  };
  if (apiKey) payload.api_key = apiKey;
  const { ok, data } = await apiFetch('/api/ai/fcc/connect', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!ok) {
    showToast('Kết nối FCC thất bại: ' + (data.detail || 'Lỗi không xác định'), 'err');
    return;
  }
  _renderFccProbeResult(data.probe);
  showToast(`Đã kết nối KAS với Free Claude Code (${data.config?.model || ''})!`, 'ok');
  await loadAiPanel();
  const mcpSel = document.getElementById('mcpClientSel');
  if (mcpSel) {
    mcpSel.value = 'antigravity_fcc';
    renderMcpSnippet();
  }
}

function renderMcpSnippet() {
  if (!_aiPayload || !_aiPayload.mcp) return;
  const key = document.getElementById('mcpClientSel').value;
  const cfgObj = _aiPayload.mcp[key] || _aiPayload.mcp.antigravity_stdio || _aiPayload.mcp.claude_desktop;
  document.getElementById('mcpJsonBox').textContent = JSON.stringify(cfgObj, null, 2);
  renderMcpClientStatus();
}

async function installMcpForSelected() {
  const key = document.getElementById('mcpClientSel').value;
  const target = _mcpSelectionTarget(key);
  const msgEl = document.getElementById('mcpActionMsg');
  if (msgEl) msgEl.textContent = `Đang ghi cấu hình ${target.label}...`;
  const { ok, data: r } = await apiFetch('/api/mcp/install', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      client: target.client,
      transport: target.transport,
      sync_legacy: true,
      backup: true,
    }),
  });
  if (!ok || !r || !r.ok) {
    const err = (r && r.detail) || 'Không thể ghi cấu hình MCP.';
    if (msgEl) msgEl.innerHTML = `<span style="color:var(--err);">Lỗi: ${esc(err)}</span>`;
    showToast('Lỗi kết nối MCP: ' + err, 'err');
    return;
  }
  if (_aiPayload && _aiPayload.mcp && r.status) {
    _aiPayload.mcp.client_status = r.status;
    renderMcpClientStatus(r.status);
  }
  const pathsTxt = (r.written_paths || []).map((p) => `<code>${esc(p)}</code>`).join(', ');
  if (msgEl) {
    msgEl.innerHTML = `<span style="color:var(--ok);">Đã kết nối ${esc(target.label)}!</span> Đã ghi: ${pathsTxt}. ${esc(r.restart_hint || '')}`;
  }
  showToast(`Đã ghi cấu hình KAS MCP vào ${target.label}.`, 'ok', 3500);
}

async function uninstallMcpForSelected() {
  const key = document.getElementById('mcpClientSel').value;
  const target = _mcpSelectionTarget(key);
  const msgEl = document.getElementById('mcpActionMsg');
  const { ok, data: r } = await apiFetch('/api/mcp/uninstall', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ client: target.client, include_legacy: true, backup: true }),
  });
  if (!ok || !r || !r.ok) {
    const err = (r && r.detail) || 'Không thể gỡ cấu hình MCP.';
    if (msgEl) msgEl.innerHTML = `<span style="color:var(--err);">Lỗi: ${esc(err)}</span>`;
    showToast('Lỗi gỡ MCP: ' + err, 'err');
    return;
  }
  if (_aiPayload && _aiPayload.mcp && r.status) {
    _aiPayload.mcp.client_status = r.status;
    renderMcpClientStatus(r.status);
  }
  if (msgEl) {
    msgEl.innerHTML = `<span style="color:var(--muted);">Đã gỡ mục <code>karius-academic-system</code> khỏi ${esc(target.label)} (các MCP server khác vẫn được giữ nguyên).</span>`;
  }
  showToast(`Đã ngắt kết nối KAS khỏi ${target.label}.`, 'ok', 2800);
}

async function verifyMcpNow() {
  const key = document.getElementById('mcpClientSel').value;
  const target = _mcpSelectionTarget(key);
  const msgEl = document.getElementById('mcpActionMsg');
  if (msgEl) msgEl.textContent = 'Đang kiểm chứng bắt tay MCP 2026-07-28...';
  const { ok, data: r } = await apiFetch('/api/mcp/verify', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ transport: target.transport === 'http' ? 'both' : 'stdio' }),
  });
  if (!ok || !r) {
    if (msgEl) msgEl.innerHTML = '<span style="color:var(--err);">Không thể gọi /api/mcp/verify.</span>';
    return;
  }
  const stChk = r.checks && r.checks.stdio;
  const httpChk = r.checks && r.checks.http;
  const parts = [];
  if (stChk) {
    parts.push(stChk.ok
      ? `stdio ĐẠT (${stChk.protocol_version}, ${stChk.tools_count} công cụ, ${stChk.latency_ms} ms)`
      : `stdio LỖI (${stChk.error || 'thất bại'})`);
  }
  if (httpChk) {
    parts.push(httpChk.ok
      ? `HTTP ĐẠT (${httpChk.endpoint}, ${httpChk.latency_ms} ms)`
      : `HTTP LỖI (${httpChk.error || 'thất bại'})`);
  }
  if (msgEl) {
    msgEl.innerHTML = `<span style="color:${r.ok ? 'var(--ok)' : 'var(--err)'};">${esc(parts.join(' · '))}</span>`;
  }
  showToast(r.ok ? 'Kiểm chứng MCP 2026-07-28 thành công!' : 'Kiểm chứng MCP phát hiện lỗi.', r.ok ? 'ok' : 'err', 3200);
}

async function copyMcpJson() {
  const txt = document.getElementById('mcpJsonBox').textContent;
  try {
    await navigator.clipboard.writeText(txt);
    document.getElementById('mcpCopyMsg').textContent = 'Đã sao chép!';
    showToast('Đã sao chép cấu hình MCP JSON vào bộ nhớ tạm.', 'ok', 2200);
    setTimeout(() => { document.getElementById('mcpCopyMsg').textContent = ''; }, 2500);
  } catch (_e) {
    document.getElementById('mcpCopyMsg').textContent = 'Hãy bôi đen & Ctrl+C';
  }
}

function appendChat(role, text, toolCalls) {
  const box = document.getElementById('chatBox');
  const div = document.createElement('div');
  div.className = 'chat-msg ' + (role === 'user' ? 'user' : 'bot');
  let html = '';
  if (toolCalls && toolCalls.length) {
    html += '<div class="chat-tools">' + toolCalls.map((t) => `<span class="pill info">MCP · ${esc(t.tool)}</span>`).join('') + '</div>';
  }
  html += esc(text);
  div.innerHTML = html;
  box.appendChild(div);
  box.scrollTop = box.scrollHeight;
}

function clearChat() {
  _chatHistory = [];
  document.getElementById('chatBox').innerHTML = '';
  appendChat('bot', 'Đã làm mới cuộc hội thoại. Bạn muốn tra cứu hoặc kiểm toán gì trên kho hiện tại?');
}

function quickAsk(text) {
  document.getElementById('chatInput').value = text;
  sendChat();
}

async function sendChat() {
  const inp = document.getElementById('chatInput');
  const btn = document.getElementById('chatSendBtn');
  const msg = inp.value.trim();
  if (!msg) return;
  inp.value = '';
  appendChat('user', msg);
  btn.disabled = true;
  btn.textContent = 'Đang xử lý...';
  try {
    const { ok, data } = await apiFetch('/api/ai/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message: msg, history: _chatHistory.slice(-10) }),
    });
    if (!ok) {
      appendChat('bot', 'Lỗi AI Provider: ' + (data.detail || 'Không phản hồi'));
    } else {
      appendChat('bot', data.reply || '', data.tool_calls || []);
      _chatHistory.push({ role: 'user', content: msg });
      _chatHistory.push({ role: 'assistant', content: data.reply || '' });
    }
  } catch (err) {
    appendChat('bot', 'Không thể kết nối máy chủ cục bộ: ' + err);
  } finally {
    btn.disabled = false;
    btn.textContent = 'Gửi';
  }
}

/* ==================== TỔNG QUAN / TÌM KIẾM / V7 / KIỂM TOÁN / UNDO / DOCTOR ==================== */

async function loadOverview() {
  const { ok, data: d } = await apiFetch('/api/overview');
  if (!ok) return;
  const verEl = document.getElementById('verTag');
  if (verEl) verEl.textContent = 'v' + d.version;
  document.title = `Karius Academic System (KAS) v${d.version}`;
  const modeText = d.vault_mode === 'academic_v7' ? 'Chuẩn KAS V7' : 'Kho thường';
  const subEl = document.getElementById('rootSubtitle');
  if (subEl) {
    subEl.textContent = d.has_vault
      ? `Kho đang chọn: ${d.root_name} · ${modeText} · backend=${d.drive_backend.selected}`
      : 'Chưa chọn kho — vào mục "Kho Dữ Liệu" để kết nối thư mục máy tính hoặc Google Drive';
  }

  const cv7 = d.catalog_v7 || {};
  const targetCat = Number(cv7.target_eligible_catalogs || 0);
  const renameCnt = Number(cv7.renames_count || 0);
  const v7Pct = targetCat > 0 ? Math.max(8, Math.min(100, Math.round(((targetCat - renameCnt) / targetCat) * 100))) : 100;
  const junkCnt = Number(d.system_junk_count || 0);

  const kpis = [
    { t: 'Tổng thư mục', v: fmt(d.stats.folders), s: `Cập nhật: ${d.stats.last_import_utc || 'chưa quét'}`, bar: null },
    { t: 'Tổng tệp tin', v: fmt(d.stats.files), s: `SQLite FTS5: ${d.stats.db_size_human}`, bar: null },
    { t: 'Tổng dung lượng', v: d.stats.size_human, s: `Chế độ: ${modeText}`, bar: null },
    {
      t: 'Danh mục V7',
      v: `${fmt(cv7.existing_sheets || 0)} → ${fmt(targetCat)}`,
      s: `Đổi tên: ${fmt(renameCnt)} · Tinh gọn: ${fmt(cv7.prunes_count || 0)}`,
      bar: { pct: v7Pct, cls: renameCnt === 0 ? 'ok' : '' },
    },
    {
      t: 'Rác hệ thống',
      v: fmt(junkCnt),
      s: junkCnt === 0 ? 'Kho sạch sẽ (.DS_Store / Thumbs.db)' : 'MACOSX / .DS_Store / Thumbs.db',
      bar: { pct: junkCnt === 0 ? 100 : Math.min(100, junkCnt * 12), cls: junkCnt === 0 ? 'ok' : 'warn' },
    },
  ];
  document.getElementById('kpiGrid').innerHTML = kpis.map((k) => `
    <div class="card">
      <div class="card-title">${esc(k.t)}</div>
      <div class="card-val">${esc(k.v)}</div>
      <div class="card-sub">${esc(k.s)}</div>
      ${k.bar ? `<div class="kpi-bar ${k.bar.cls}"><span style="width:${k.bar.pct}%"></span></div>` : ''}
    </div>
  `).join('');

  const branches = d.branches || [];
  const totalBytes = Math.max(1, branches.reduce((acc, b) => acc + Number(b.bytes || 0), 0));
  const maxBytes = Math.max(1, ...branches.map((b) => Number(b.bytes || 0)));

  const branchTbody = document.getElementById('branchTable');
  branchTbody.innerHTML = branches.map((b) => {
    const bytes = Number(b.bytes || 0);
    const relPct = Math.max(bytes > 0 ? 4 : 0, Math.round((bytes / maxBytes) * 100));
    const sharePct = Math.round((bytes / totalBytes) * 100);
    return `
      <tr class="explorer-row" data-branch="${esc(b.name)}" title="Bấm để mở thư mục này trong Duyệt Kho">
        <td><strong>${esc(b.name)}</strong></td>
        <td>${fmt(b.folders)}</td>
        <td>${fmt(b.files)}</td>
        <td>
          <div style="display:flex; align-items:center; gap:8px;">
            <span style="min-width:66px; font-weight:600;">${esc(b.size_human)}</span>
            <span style="font-size:11px; color:var(--muted); min-width:34px;">${sharePct}%</span>
          </div>
        </td>
        <td class="bar-cell">
          <div class="storage-bar-track" title="${esc(b.name)}: ${esc(b.size_human)} (${sharePct}%)">
            <div class="storage-bar-fill" style="width:${relPct}%"></div>
          </div>
        </td>
      </tr>`;
  }).join('') || '<tr><td colspan="5" style="color:var(--muted);">Chưa có chỉ mục — bấm "Quét chỉ mục kho" ở góc trên để lập chỉ mục ngay.</td></tr>';
  branchTbody.querySelectorAll('tr[data-branch]').forEach((tr) => {
    tr.addEventListener('click', () => openExplorerAt(tr.dataset.branch || ''));
  });
}

async function runSearch() {
  const q = document.getElementById('searchInput').value.trim();
  if (!q) return;
  const { ok, data: d } = await apiFetch('/api/search?q=' + encodeURIComponent(q));
  if (!ok) return;
  document.getElementById('searchMeta').textContent = `Tìm thấy ${fmt(d.count)} kết quả trong ${d.elapsed_ms} ms`;
  const tbody = document.getElementById('searchBody');
  const results = d.results || [];
  tbody.innerHTML = results.map((r, idx) => `
    <tr>
      <td><strong>${esc(r.name)}</strong></td>
      <td style="color:var(--muted)">${esc(r.parent_path)}</td>
      <td>${esc(r.size_human)}</td>
      <td>
        <div class="row-actions">
          <button type="button" class="btn secondary sm" data-sidx="${idx}">Duyệt vị trí</button>
          ${r.url ? `<a class="btn secondary sm" href="${esc(r.url)}" target="_blank">Mở Drive</a>` : ''}
        </div>
      </td>
    </tr>`
  ).join('') || '<tr><td colspan="4" style="color:var(--muted);">Không có kết quả phù hợp.</td></tr>';
  tbody.querySelectorAll('button[data-sidx]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const hit = results[Number(btn.dataset.sidx)];
      if (hit) openExplorerAt(hit.parent_path || '', hit.id || '');
    });
  });
}

async function loadCatalogPlan() {
  const mode = document.getElementById('catMode').value;
  const { ok, data: d } = await apiFetch('/api/catalog-v7/plan?mode=' + encodeURIComponent(mode));
  if (!ok) return;
  const s = d.summary || {};
  const cards = [
    ['Bảng hiện có', fmt(s.existing_sheets)],
    ['Mục tiêu tinh gọn V7', fmt(s.target_eligible_catalogs)],
    ['Đổi tên chuẩn V7', fmt(s.renames_count)],
    ['Tinh gọn / Rác kỹ thuật', `${fmt(s.prunes_count)} (${fmt(s.prunes_junk_count)} rác)`],
  ];
  document.getElementById('catKpis').innerHTML = cards.map(([t, v]) =>
    `<div class="card"><div class="card-title">${esc(t)}</div><div class="card-val">${esc(v)}</div></div>`
  ).join('');
  document.getElementById('catRenamesBody').innerHTML = (d.renames || []).slice(0, 50).map((r) =>
    `<tr><td>${esc(r.old_name)}</td><td><span class="pill ok">${esc(r.new_name)}</span></td><td style="color:var(--muted)">${esc(r.source_path)}</td></tr>`
  ).join('') || '<tr><td colspan="3" style="color:var(--muted);">Không có bảng danh mục nào cần đổi tên.</td></tr>';
}

async function executeCatalogV7() {
  const mode = document.getElementById('catMode').value;
  const yes = await showConfirmModal({
    title: 'Thực thi Chuẩn Danh Mục V7',
    message: 'Xác nhận áp dụng chuẩn hóa Danh Mục V7 lên kho đang chọn? Mọi thao tác đều lưu trong Unified Undo Journal và có thể hoàn tác 1 bước.',
    confirmText: 'Thực thi V7',
  });
  if (!yes) return;
  const { data: r } = await apiFetch('/api/catalog-v7/execute', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ mode, apply_prunes: true, confirm: true }),
  });
  showToast(`Hoàn tất V7: đổi tên ${r.renamed || 0}, tinh gọn ${r.pruned || 0}, lỗi ${(r.errors || []).length}. Mã lô: ${r.batch_id || '—'}`, (r.errors || []).length ? 'warn' : 'ok', 5000);
  await refreshAll();
}

async function loadAudit() {
  const { ok, data: d } = await apiFetch('/api/audit?limit=100');
  if (!ok) return;
  document.getElementById('auditTitle').textContent = `Kiểm toán kho (chế độ: ${d.vault_mode === 'academic_v7' ? 'Chuẩn KAS V7' : 'Kho thường'})`;
  document.getElementById('auditSummary').innerHTML = (d.by_code || []).slice(0, 12).map((x) => {
    const cls = x.severity === 'LỖI' ? 'err' : (x.severity === 'CẢNH BÁO' ? 'warn' : 'ok');
    return `<span class="pill ${cls}">${esc(x.code)}: ${fmt(x.count)}</span>`;
  }).join('') || '<span class="pill ok">Không phát hiện vấn đề nào</span>';
  document.getElementById('auditBody').innerHTML = (d.items || []).map((it) => {
    const cls = it.severity === 'LỖI' ? 'err' : (it.severity === 'CẢNH BÁO' ? 'warn' : 'ok');
    return `<tr><td><span class="pill ${cls}">${esc(it.severity)}</span></td><td><code>${esc(it.code)}</code></td><td>${esc(it.name)}</td><td>${esc(it.description)}</td><td>${esc(it.suggestion)}</td></tr>`;
  }).join('') || '<tr><td colspan="5" style="color:var(--muted);">Không có vi phạm.</td></tr>';
}

async function loadUndo() {
  const { ok, data: d } = await apiFetch('/api/undo/batches');
  if (!ok) return;
  document.getElementById('undoBody').innerHTML = (d.batches || []).map((b) =>
    `<tr><td><code>${esc(b.batch_id)}</code></td><td>${esc(b.kind)}</td><td>${fmt(b.action_count)}</td><td>${esc(b.description)}</td><td>${b.undone_at ? '<span class="pill ok">Đã hoàn tác</span>' : '<span class="pill warn">Có thể hoàn tác</span>'}</td><td>${b.undone_at ? '' : `<button class="btn secondary sm" onclick="runUndo('${esc(b.batch_id)}')">Hoàn tác</button>`}</td></tr>`
  ).join('') || '<tr><td colspan="6" style="color:var(--muted);">Chưa có lô thao tác nào trong kho này.</td></tr>';
}

async function runUndo(bid) {
  const yes = await showConfirmModal({
    title: `Hoàn tác lô ${bid}`,
    message: 'Khôi phục tên và vị trí các tệp/thư mục về trạng thái trước khi chạy lô này?',
    confirmText: 'Hoàn tác ngay',
  });
  if (!yes) return;
  const { data: r } = await apiFetch(`/api/undo/${encodeURIComponent(bid)}?execute=true`, { method: 'POST' });
  showToast(`Kết quả hoàn tác: ${r.reverted || 0}/${r.total || 0} (lỗi: ${(r.errors || []).length})`, (r.errors || []).length ? 'warn' : 'ok');
  loadUndo();
}

async function loadDoctor() {
  const { ok, data: d } = await apiFetch('/api/doctor');
  if (!ok) return;
  document.getElementById('doctorOut').textContent = JSON.stringify(d, null, 2);

  const drv = d.drive || {};
  const apiOk = drv.api && drv.api.authenticated;
  const gh = d.github || {};
  const ocr = d.ocr || {};
  const plan = d.setup_plan || {};
  const isAndroidApk = Boolean(d.is_android_apk || d.runtime_flavor === 'chaquopy_apk' || plan.is_android_apk);

  const allPy = d.python_packages || [];
  const applicablePy = isAndroidApk ? allPy.filter((p) => !p.not_applicable) : allPy;
  const pyOkCnt = applicablePy.filter((p) => p.ok).length;
  const pyTotCnt = applicablePy.length;
  const cliOkCnt = (d.cli_tools || []).filter((t) => t.ok).length;
  const cliTotCnt = (d.cli_tools || []).length;

  const bannerEl = document.getElementById('doctorAndroidBanner');
  if (bannerEl) {
    if (isAndroidApk) {
      bannerEl.style.display = 'block';
      bannerEl.innerHTML =
        '<strong>Chế độ Android APK gốc (Chaquopy Python 3.11)</strong><br>' +
        '• <strong>Thư viện Python</strong>: Các gói cốt lõi (<code>openpyxl</code>, Google Drive OAuth, <code>Pillow</code>, <code>numpy</code>) được đóng gói sẵn trong APK mới nhất hoặc nạp tự động từ wheel thuần Python (không cần <code>pip</code>).<br>' +
        '• <strong>Công cụ CLI máy tính</strong> (<code>gh</code>, <code>git</code>, <code>7z</code>, <code>ffmpeg</code>, <code>tesseract</code>, <code>poppler</code>): Bị giới hạn bởi hộp cát bảo mật Android (SELinux/W^X) — hãy dùng <strong>GitHub PAT</strong> trong Cài đặt, ghép nối <strong>PC qua Wi-Fi LAN</strong>, AI Vision, hoặc bản <strong>Android Termux</strong>.';
    } else {
      bannerEl.style.display = 'none';
      bannerEl.innerHTML = '';
    }
  }
  const btnPy = document.getElementById('btnSetupPython');
  const btnTools = document.getElementById('btnSetupTools');
  if (btnPy) {
    btnPy.textContent = isAndroidApk ? 'Nạp thư viện thuần Python (Android)' : 'Chỉ cài thư viện Python';
  }
  if (btnTools) {
    btnTools.textContent = isAndroidApk
      ? 'Hướng dẫn công cụ CLI trên Android'
      : 'Chỉ cài công cụ CLI (gh, git, 7z, ffmpeg, tesseract, poppler)';
  }

  const pyMissingCnt = (plan.missing_python || []).length;
  const pyNativeNeedApkCnt = (plan.apk_native_update_python || []).length;
  const pySub = pyMissingCnt
    ? `Thiếu ${pyMissingCnt} thư viện có thể tự cài`
    : (pyNativeNeedApkCnt
      ? `Cập nhật APK mới để có sẵn ${pyNativeNeedApkCnt} thư viện native`
      : 'Đã đủ thư viện');

  const kpis = [
    ['Trình điều khiển kho', drv.selected || 'local', apiOk ? 'Google Drive OAuth: Đã đăng nhập' : (drv.cli && drv.cli.available ? 'Cloud gdrive CLI sẵn sàng' : 'Local FS sẵn sàng')],
    [
      'GitHub (gh / PAT)',
      gh.authenticated ? 'Đã kết nối' : (gh.available ? 'Có gh CLI' : 'Chưa kết nối'),
      gh.pat_connected ? ('PAT: @' + (gh.pat_login || '')) : (gh.path || (isAndroidApk ? 'Dùng GitHub PAT (Cài đặt)' : 'Chạy tự động cài')),
    ],
    [
      'OCR Tiếng Việt',
      ocr.vietnamese_ready ? 'vie+eng Sẵn sàng' : (ocr.vie_traineddata_downloaded ? 'Đã tải vie.traineddata' : 'Chưa cài'),
      ocr.lang ? ('Đang dùng: ' + ocr.lang) : (isAndroidApk ? 'Dùng Wi-Fi LAN PC / Termux / AI Vision' : 'Cần tesseract + vie.traineddata'),
    ],
    ['Thư viện Python', `${pyOkCnt} / ${pyTotCnt}`, pySub],
    [
      'Công cụ hệ thống',
      isAndroidApk && cliOkCnt === 0 ? 'Sandbox Android' : `${cliOkCnt} / ${cliTotCnt}`,
      isAndroidApk && cliOkCnt === 0
        ? 'Dùng GitHub PAT / Wi-Fi LAN PC / Termux'
        : ((plan.missing_tools || []).length ? `Thiếu ${plan.missing_tools.length} nhóm công cụ` : 'Đã cài đầy đủ'),
    ],
  ];
  document.getElementById('doctorKpis').innerHTML = kpis.map(([t, v, s]) =>
    `<div class="card"><div class="card-title">${esc(t)}</div><div class="card-val" style="font-size:18px;">${esc(v)}</div><div class="card-sub">${esc(s)}</div></div>`
  ).join('');

  document.getElementById('docPyBody').innerHTML = allPy.map((p) => {
    const badge = p.ok
      ? '<span class="pill ok">✓ Đã cài</span>'
      : (p.blocked_by_sac
        ? '<span class="pill warn">⚠ Bị SAC chặn</span>'
        : (p.not_applicable
          ? '<span class="pill info">— Không cần</span>'
          : (p.required ? '<span class="pill err">✗ Thiếu</span>' : '<span class="pill warn">○ Chưa cài</span>')));
    const info = p.ok
      ? esc(p.version)
      : (p.note
        ? esc(p.note)
        : (p.blocked_by_sac
          ? 'KAS tự dự phòng thuần Python'
          : (p.name === 'pywebview' ? 'Tùy chọn (Windows SAC dùng Edge App)' : (p.required ? 'Bắt buộc' : 'Tùy chọn'))));
    return `<tr><td><code>${esc(p.name)}</code></td><td>${badge}</td><td style="font-size:12px; color:var(--muted);">${info}</td></tr>`;
  }).join('');

  document.getElementById('docCliBody').innerHTML = (d.cli_tools || []).map((t) => {
    const badge = t.ok
      ? '<span class="pill ok">✓ Đã cài</span>'
      : (t.not_applicable ? '<span class="pill info">Sandbox Android</span>' : '<span class="pill warn">○ Chưa cài</span>');
    const detail = t.path ? `<code>${esc(t.path)}</code>` : (t.note ? esc(t.note) : '');
    return `<tr><td><code>${esc(t.name)}</code></td><td style="font-size:12px;">${esc(t.purpose)}</td><td style="font-size:12px; color:var(--muted);">${badge} ${detail}</td></tr>`;
  }).join('');

  loadSystemLogs().catch(() => {});
}

/* ==================== NHẬT KÍ HỆ THỐNG & BÁO LỖI (v1.9.0) ==================== */

function openLogsPanel() {
  openTab('doctor');
  setTimeout(() => {
    const card = document.getElementById('systemLogsCard');
    if (card && typeof card.scrollIntoView === 'function') {
      card.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
    loadSystemLogs().catch(() => {});
  }, 80);
}

function onLogFilterInput() {
  clearTimeout(_logFilterTimer);
  _logFilterTimer = setTimeout(() => {
    loadSystemLogs().catch(() => {});
  }, 220);
}

async function loadSystemLogs() {
  const level = document.getElementById('logLevelFilter')?.value || '';
  const q = (document.getElementById('logSearchInput')?.value || '').trim();
  const qs = new URLSearchParams({ limit: '200' });
  if (level) qs.set('level', level);
  if (q) qs.set('q', q);

  const { ok, data } = await apiFetch('/api/logs?' + qs.toString());
  if (!ok || !data) return;

  const summary = document.getElementById('logStatsSummary');
  const meta = document.getElementById('logDirMeta');
  const body = document.getElementById('systemLogsBody');
  const c = data.counts || {};

  if (summary) {
    summary.innerHTML = [
      `<span class="pill info">Tổng: ${fmt(c.total || 0)}</span>`,
      `<span class="pill ${c.errors ? 'err' : 'ok'}">Lỗi: ${fmt(c.errors || 0)}</span>`,
      `<span class="pill ${c.warnings ? 'warn' : 'info'}">Cảnh báo: ${fmt(c.warnings || 0)}</span>`,
    ].join('');
  }
  if (meta) {
    const fileList = (data.files || []).map((f) => f.name).join(', ');
    meta.textContent = `Thư mục lưu nhật kí: ${data.log_dir || '—'} · Hiển thị ${fmt(data.filtered_count || 0)}/${fmt(c.total || 0)} dòng${fileList ? ' · Tệp: ' + fileList : ''}`;
  }
  if (body) {
    const entries = data.entries || [];
    body.innerHTML = entries.map((e) => {
      const lv = String(e.level || 'INFO').toUpperCase();
      const cls = (lv === 'ERROR' || lv === 'CRITICAL') ? 'err' : (lv === 'WARNING' ? 'warn' : 'info');
      const det = e.detail ? `<div style="font-size:11.5px; color:var(--muted); margin-top:2px; word-break:break-word;">${esc(e.detail)}</div>` : '';
      const tb = e.traceback
        ? `<details style="margin-top:4px;"><summary style="cursor:pointer; font-size:11px; color:var(--err);">Xem chi tiết stack trace</summary><pre class="console" style="margin-top:4px; max-height:180px; font-size:11px;">${esc(e.traceback)}</pre></details>`
        : '';
      return `
        <tr>
          <td style="font-size:11.5px; white-space:nowrap; color:var(--muted);">${esc(String(e.ts || '').replace('T', ' ').replace('Z', ''))}</td>
          <td><span class="pill ${cls}">${esc(lv)}</span></td>
          <td style="font-size:11.5px; white-space:nowrap;"><code>${esc(e.source || 'kas')}/${esc(e.category || 'system')}</code></td>
          <td style="font-size:12px;"><div>${esc(e.message || '')}</div>${det}${tb}</td>
        </tr>`;
    }).join('') || '<tr><td colspan="4" style="color:var(--muted); text-align:center; padding:16px;">Chưa có bản ghi nhật kí nào khớp bộ lọc.</td></tr>';
  }
}

async function exportSystemLogs(fmtType = 'txt') {
  const format = fmtType === 'json' ? 'json' : 'txt';
  const level = document.getElementById('logLevelFilter')?.value || '';
  const qs = new URLSearchParams({ format, limit: '1000' });
  if (level) qs.set('level', level);

  try {
    const r = await fetch('/api/logs/export?' + qs.toString(), { cache: 'no-store' });
    if (r.status === 401) {
      const ov = document.getElementById('lockOverlay');
      if (ov) ov.classList.add('open');
      showToast('Vui lòng đăng nhập tài khoản KAS trước khi xuất nhật kí.', 'warn');
      return;
    }
    if (!r.ok) {
      showToast('Không thể xuất tệp nhật kí hệ thống.', 'err');
      return;
    }
    const text = await r.text();
    const cd = r.headers.get('Content-Disposition') || '';
    const m = /filename="([^"]+)"/.exec(cd);
    const fname = (m && m[1]) || `kas-logs-${new Date().toISOString().slice(0, 10)}.${format}`;

    if (window.KASAndroid && typeof window.KASAndroid.shareExportedLog === 'function') {
      window.KASAndroid.shareExportedLog(fname, text);
      showToast(`Đã tạo tệp nhật kí ${fname} — đang mở bảng chia sẻ Android.`, 'ok', 3500);
      return;
    }

    const blob = new Blob([text], {
      type: format === 'json' ? 'application/json;charset=utf-8' : 'text/plain;charset=utf-8',
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = fname;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    showToast(`Đã xuất tệp nhật kí: ${fname}`, 'ok', 3200);
  } catch (err) {
    showToast('Lỗi khi xuất tệp nhật kí: ' + err, 'err');
  }
}

async function clearSystemLogs() {
  const yes = await showConfirmModal({
    title: 'Xóa nhật kí hệ thống cũ',
    message: 'Xóa sạch toàn bộ bản ghi nhật kí và tệp xoay vòng cũ? Nhật kí hoàn tác (Undo Journal) và dữ liệu kho không bị ảnh hưởng.',
    confirmText: 'Xóa nhật kí',
    danger: true,
  });
  if (!yes) return;
  const { ok, data } = await apiFetch('/api/logs/clear', { method: 'POST' });
  if (!ok) {
    showToast((data && data.detail) || 'Không thể xóa nhật kí.', 'err');
    return;
  }
  showToast('Đã dọn sạch nhật kí hệ thống và khởi tạo phiên ghi mới.', 'ok');
  await loadSystemLogs();
}

async function runAutoSetup(scope) {
  const btn = document.getElementById('btnSetupAll');
  const wrap = document.getElementById('setupLogWrap');
  const out = document.getElementById('setupLogOut');
  const pill = document.getElementById('setupStatusPill');
  wrap.style.display = 'block';
  pill.style.display = 'inline-flex';
  pill.className = 'pill warn';
  pill.textContent = 'Đang tự động cài đặt...';
  out.textContent = 'Đang khởi chạy trình tự động cài đặt KAS...';
  if (btn) btn.disabled = true;

  const { ok, data: job } = await apiFetch('/api/setup/run', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ scope }),
  });
  if (!ok || !job.id) {
    pill.className = 'pill err';
    pill.textContent = 'Lỗi khởi chạy';
    out.textContent = job.detail || 'Không thể khởi chạy tác vụ cài đặt.';
    showToast(job.detail || 'Không thể khởi chạy tự cài đặt', 'err');
    if (btn) btn.disabled = false;
    return;
  }

  const poll = async () => {
    const { ok: pok, data: cur } = await apiFetch('/api/setup/jobs/' + encodeURIComponent(job.id));
    if (!pok) return;
    out.textContent = (cur.logs || []).join('\n') || 'Đang xử lý...';
    out.scrollTop = out.scrollHeight;
    if (cur.status === 'running') {
      setTimeout(poll, 700);
      return;
    }
    if (btn) btn.disabled = false;
    if (cur.status === 'done') {
      pill.className = 'pill ok';
      pill.textContent = 'Hoàn tất ✓';
      showToast('Đã tự động cài đặt công cụ & thư viện thành công!', 'ok');
    } else {
      pill.className = 'pill warn';
      pill.textContent = 'Hoàn tất (có cảnh báo)';
      showToast('Hoàn tất cài đặt với một số cảnh báo.', 'warn');
    }
    await loadDoctor();
  };
  setTimeout(poll, 400);
}

/* ==================== VAULT EXPLORER & PREVIEWER (v1.6.0) ==================== */

const _expState = {
  path: '',
  parentPath: null,
  currentId: '',
  currentUrl: '',
  canOpenOs: false,
  sourceKind: '',
  rootName: '',
  entries: [],
  treeBranches: [],
  treeChildren: {},
  treeExpanded: new Set(),
  selectedIdx: -1,
  selectedId: '',
  history: [],
  historyIdx: -1,
  viewMode: localStorage.getItem('kas_explorer_view') || 'list',
  filterTimer: null,
  loadSeq: 0,
  previewSeq: 0,
  lastPreviewText: '',
  vctrl: null,
  gridShown: 600,
  _suppressAutoLoad: false,
};

function _destroyExplorerVirtual() {
  if (_expState.vctrl) {
    try { _expState.vctrl.destroy(); } catch (_) {}
    _expState.vctrl = null;
  }
}

function resetExplorerState() {
  _destroyExplorerVirtual();
  _expState.path = '';
  _expState.parentPath = null;
  _expState.currentId = '';
  _expState.currentUrl = '';
  _expState.canOpenOs = false;
  _expState.sourceKind = '';
  _expState.rootName = '';
  _expState.entries = [];
  _expState.treeBranches = [];
  _expState.treeChildren = {};
  _expState.treeExpanded = new Set();
  _expState.selectedIdx = -1;
  _expState.selectedId = '';
  _expState.history = [];
  _expState.historyIdx = -1;
  _expState.lastPreviewText = '';
  _expState.gridShown = 600;
  const flt = document.getElementById('explorerFilter');
  if (flt) flt.value = '';
}

function explorerCategoryLabel(cat, ext) {
  const labels = {
    folder: 'Thư mục',
    pdf: 'PDF',
    image: 'Hình ảnh',
    audio: 'Âm thanh',
    video: 'Video',
    text: 'Văn bản',
    code: 'Mã nguồn',
    office: 'Tài liệu',
    gdoc: 'Google Doc',
    ebook: 'Ebook',
    archive: 'Tệp nén',
    other: 'Tệp tin',
  };
  if (cat === 'folder') return labels.folder;
  if (ext) return String(ext).toUpperCase();
  return labels[cat] || 'Tệp tin';
}

function explorerCategoryIcon(cat) {
  const icons = {
    folder: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/></svg>',
    pdf: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="9" y1="15" x2="15" y2="15"/></svg>',
    image: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="18" height="18" rx="2" ry="2"/><circle cx="8.5" cy="8.5" r="1.5"/><polyline points="21 15 16 10 5 21"/></svg>',
    audio: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round"><path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/></svg>',
    video: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="4" width="20" height="16" rx="2"/><polygon points="10 9 15 12 10 15 10 9"/></svg>',
    code: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round"><polyline points="16 18 22 12 16 6"/><polyline points="8 6 2 12 8 18"/></svg>',
    text: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="8" y1="13" x2="16" y2="13"/><line x1="8" y1="17" x2="13" y2="17"/></svg>',
    office: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/></svg>',
    gdoc: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="8" y1="13" x2="16" y2="13"/></svg>',
    ebook: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round"><path d="M2 3h6a4 4 0 0 1 4 4v14a3 3 0 0 0-3-3H2z"/><path d="M22 3h-6a4 4 0 0 0-4 4v14a3 3 0 0 1 3-3h7z"/></svg>',
    archive: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round"><polyline points="21 8 21 21 3 21 3 8"/><rect x="1" y="3" width="22" height="5"/><line x1="10" y1="12" x2="14" y2="12"/></svg>',
    other: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round"><path d="M13 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><polyline points="13 2 13 9 20 9"/></svg>',
  };
  return icons[cat] || icons.other;
}

function fmtShortTime(isoStr) {
  if (!isoStr) return '—';
  const d = new Date(isoStr);
  if (Number.isNaN(d.getTime())) return String(isoStr).slice(0, 16);
  const pad = (n) => String(n).padStart(2, '0');
  return `${pad(d.getDate())}/${pad(d.getMonth() + 1)}/${d.getFullYear()} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function updateExplorerNavButtons() {
  const bBtn = document.getElementById('expBackBtn');
  const fBtn = document.getElementById('expFwdBtn');
  const uBtn = document.getElementById('expUpBtn');
  const vBtn = document.getElementById('explorerViewBtn');
  if (bBtn) bBtn.disabled = _expState.historyIdx <= 0;
  if (fBtn) fBtn.disabled = _expState.historyIdx < 0 || _expState.historyIdx >= _expState.history.length - 1;
  if (uBtn) uBtn.disabled = _expState.parentPath === null || _expState.parentPath === undefined;
  if (vBtn) vBtn.textContent = _expState.viewMode === 'grid' ? 'Danh sách' : 'Lưới thẻ';
}

async function openExplorerAt(path = '', selectId = '') {
  _expState._suppressAutoLoad = true;
  try {
    openTab('explorer');
  } finally {
    _expState._suppressAutoLoad = false;
  }
  const flt = document.getElementById('explorerFilter');
  if (flt && flt.value) flt.value = '';
  await loadExplorer(path, { pushHistory: true, selectId });
}

async function ensureTreeAncestorsExpanded(relPath) {
  if (!relPath) return;
  const parts = relPath.split('/').filter(Boolean);
  let acc = '';
  for (let i = 0; i < parts.length; i++) {
    acc = acc ? `${acc}/${parts[i]}` : parts[i];
    _expState.treeExpanded.add(acc);
    if (!_expState.treeChildren[acc]) {
      const { ok, data } = await apiFetch('/api/explorer/tree?path=' + encodeURIComponent(acc));
      if (ok && Array.isArray(data.children)) {
        _expState.treeChildren[acc] = data.children;
      }
    }
  }
}

async function loadExplorer(path = '', { pushHistory = true, selectId = '' } = {}) {
  const seq = ++_expState.loadSeq;
  const sortRaw = (document.getElementById('explorerSort')?.value || 'name:asc').split(':');
  const sortBy = sortRaw[0] || 'name';
  const order = sortRaw[1] || 'asc';
  const filterQ = (document.getElementById('explorerFilter')?.value || '').trim();

  const qs = new URLSearchParams({
    path: path || '',
    sort: sortBy,
    order,
    q: filterQ,
  });

  const entriesBox = document.getElementById('explorerEntries');
  if (entriesBox && !_expState.entries.length) {
    entriesBox.innerHTML = '<div style="padding:28px; text-align:center; color:var(--muted); font-size:13px;">Đang tải danh sách thư mục...</div>';
  }

  const { ok, data } = await apiFetch('/api/explorer/list?' + qs.toString());
  if (seq !== _expState.loadSeq) return;

  const pill = document.getElementById('explorerSourcePill');
  const sub = document.getElementById('explorerSubtitle');
  const openBtn = document.getElementById('explorerOpenFolderBtn');

  if (!ok) {
    if (pill) {
      pill.className = 'pill err';
      pill.textContent = 'Lỗi truy cập';
    }
    if (entriesBox) {
      entriesBox.innerHTML = `<div style="padding:28px; text-align:center; color:var(--err); font-size:13px;">${esc(data.detail || 'Không thể đọc thư mục này.')}</div>`;
    }
    showToast(data.detail || 'Không thể duyệt thư mục', 'err');
    return;
  }

  if (!data.has_vault) {
    if (pill) {
      pill.className = 'pill warn';
      pill.textContent = 'Chưa có kho';
    }
    if (openBtn) openBtn.style.display = 'none';
    if (entriesBox) {
      entriesBox.innerHTML = `
        <div style="padding:36px 20px; text-align:center;">
          <div style="font-size:14px; font-weight:600; margin-bottom:8px;">Chưa có Kho Dữ Liệu nào được kết nối</div>
          <div style="font-size:13px; color:var(--muted); margin-bottom:14px;">Hãy kết nối một thư mục cục bộ trên máy tính hoặc thư mục Google Drive để bắt đầu duyệt xem.</div>
          <button class="btn sm" data-action="go-vaults">Mở Kho Dữ Liệu</button>
        </div>`;
      const btn = entriesBox.querySelector('[data-action="go-vaults"]');
      if (btn) btn.addEventListener('click', () => openTab('vaults'));
    }
    document.getElementById('explorerTree').innerHTML = '';
    document.getElementById('explorerCrumbs').innerHTML = '';
    document.getElementById('explorerFootStats').textContent = '0 thư mục · 0 tệp';
    renderDefaultExplorerPreview(null);
    return;
  }

  if (data.needs_scan) {
    if (pill) {
      pill.className = 'pill warn';
      pill.textContent = 'Chưa quét chỉ mục';
    }
    if (openBtn) openBtn.style.display = 'none';
    if (entriesBox) {
      entriesBox.innerHTML = `
        <div style="padding:36px 20px; text-align:center;">
          <div style="font-size:14px; font-weight:600; margin-bottom:8px;">Kho Google Drive chưa có chỉ mục cục bộ</div>
          <div style="font-size:13px; color:var(--muted); margin-bottom:14px;">Hãy chạy quét chỉ mục 1 lần để KAS duyệt toàn bộ thư mục &amp; tệp tức thì (&lt;15 ms).</div>
          <button class="btn sm" data-action="scan-now">Quét chỉ mục kho ngay</button>
        </div>`;
      const btn = entriesBox.querySelector('[data-action="scan-now"]');
      if (btn) {
        btn.addEventListener('click', () => {
          openTab('overview');
          runBackgroundTask('quet', [], 'overviewConsole');
        });
      }
    }
    document.getElementById('explorerTree').innerHTML = '';
    document.getElementById('explorerCrumbs').innerHTML = '';
    document.getElementById('explorerFootStats').textContent = '0 thư mục · 0 tệp';
    renderDefaultExplorerPreview(null);
    return;
  }

  const curPath = data.current_path || '';
  _expState.path = curPath;
  _expState.parentPath = data.parent_path;
  _expState.currentId = data.current_id || '';
  _expState.currentUrl = data.current_url || '';
  _expState.canOpenOs = Boolean(data.can_open_os);
  _expState.sourceKind = data.source_kind || '';
  _expState.rootName = data.root_name || 'Kho gốc';
  _expState.entries = Array.isArray(data.entries) ? data.entries : [];
  _expState.treeBranches = Array.isArray(data.tree_branches) ? data.tree_branches : [];

  if (pushHistory) {
    if (_expState.historyIdx < 0 || _expState.history[_expState.historyIdx] !== curPath) {
      _expState.history = _expState.history.slice(0, _expState.historyIdx + 1);
      _expState.history.push(curPath);
      _expState.historyIdx = _expState.history.length - 1;
    }
  } else if (_expState.history.length === 0) {
    _expState.history = [curPath];
    _expState.historyIdx = 0;
  }

  if (pill) {
    if (data.data_source === 'local_live') {
      pill.className = 'pill ok';
      pill.textContent = 'Cục bộ · Thời gian thực';
    } else {
      pill.className = 'pill info';
      pill.textContent = 'Google Drive · Chỉ mục SQLite';
    }
  }
  if (sub) {
    sub.textContent = data.current_fs_path
      ? `Thư mục máy tính: ${data.current_fs_path}`
      : `Kho đang duyệt: ${_expState.rootName}${curPath ? ' / ' + curPath : ''}`;
  }
  if (openBtn) {
    if (_expState.canOpenOs) {
      openBtn.style.display = 'inline-flex';
      openBtn.textContent = 'Mở trong File Explorer';
    } else if (_expState.currentUrl) {
      openBtn.style.display = 'inline-flex';
      openBtn.textContent = 'Mở trên Google Drive';
    } else {
      openBtn.style.display = 'none';
    }
  }

  updateExplorerNavButtons();
  renderExplorerCrumbs(data.breadcrumbs || []);
  renderExplorerEntries(data.stats || {});
  renderExplorerTree();

  // Tự mở rộng các nhánh cha của đường dẫn hiện tại (không chặn hiển thị danh sách)
  if (curPath) {
    ensureTreeAncestorsExpanded(curPath).then(() => {
      if (seq === _expState.loadSeq) renderExplorerTree();
    }).catch(() => {});
  }

  // Khôi phục hoặc chọn mục được chỉ định (từ Tìm kiếm FTS5 / Ctrl+K)
  let targetIdx = -1;
  if (selectId) {
    targetIdx = _expState.entries.findIndex((it) => it.id === selectId);
  }
  if (targetIdx >= 0) {
    selectExplorerIndex(targetIdx, { scrollIntoView: true });
  } else {
    _expState.selectedIdx = -1;
    _expState.selectedId = '';
    renderDefaultExplorerPreview(data);
  }
}

function reloadExplorer() {
  loadExplorer(_expState.path, { pushHistory: false, selectId: _expState.selectedId });
}

function explorerGoBack() {
  if (_expState.historyIdx <= 0) return;
  _expState.historyIdx -= 1;
  const target = _expState.history[_expState.historyIdx] || '';
  loadExplorer(target, { pushHistory: false });
}

function explorerGoForward() {
  if (_expState.historyIdx < 0 || _expState.historyIdx >= _expState.history.length - 1) return;
  _expState.historyIdx += 1;
  const target = _expState.history[_expState.historyIdx] || '';
  loadExplorer(target, { pushHistory: false });
}

function explorerGoUp() {
  if (_expState.parentPath === null || _expState.parentPath === undefined) return;
  loadExplorer(_expState.parentPath, { pushHistory: true });
}

function onExplorerFilterInput() {
  clearTimeout(_expState.filterTimer);
  _expState.filterTimer = setTimeout(() => {
    loadExplorer(_expState.path, { pushHistory: false });
  }, 200);
}

function toggleExplorerView() {
  _expState.viewMode = _expState.viewMode === 'grid' ? 'list' : 'grid';
  localStorage.setItem('kas_explorer_view', _expState.viewMode);
  updateExplorerNavButtons();
  renderExplorerEntries();
}

async function openCurrentFolderExternal() {
  if (_expState.canOpenOs) {
    await openItemExternal(_expState.currentId, _expState.path, false);
  } else if (_expState.currentUrl) {
    window.open(_expState.currentUrl, '_blank', 'noopener');
  }
}

function renderExplorerCrumbs(crumbs) {
  const el = document.getElementById('explorerCrumbs');
  if (!el) return;
  if (!crumbs.length) {
    el.innerHTML = '<span style="color:var(--muted);">/</span>';
    return;
  }
  el.innerHTML = crumbs.map((c, idx) => {
    const isLast = idx === crumbs.length - 1;
    const sep = idx > 0 ? '<span class="crumb-sep">/</span>' : '';
    return `${sep}<button type="button" class="crumb-btn ${isLast ? 'current' : ''}" data-crumb-path="${esc(c.path)}">${esc(c.name)}</button>`;
  }).join('');
  el.querySelectorAll('[data-crumb-path]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const p = btn.getAttribute('data-crumb-path') || '';
      if (p !== _expState.path) loadExplorer(p, { pushHistory: true });
    });
  });
}

function _renderTreeNodesHtml(nodes, depth = 0) {
  if (!nodes || !nodes.length || depth > 8) return '';
  return nodes.map((n) => {
    const expanded = _expState.treeExpanded.has(n.path);
    const active = _expState.path === n.path;
    const hasKids = Boolean(n.has_children);
    const caret = hasKids ? (expanded ? '▾' : '▸') : '·';
    const children = expanded ? (_expState.treeChildren[n.path] || []) : [];
    const cnt = Number(n.child_folders || 0) + Number(n.child_files || 0);
    return `
      <div class="tree-node">
        <div class="tree-row ${active ? 'active' : ''}" data-tree-path="${esc(n.path)}" title="${esc(n.name)}">
          <button type="button" class="tree-caret" data-tree-toggle="${esc(n.path)}" aria-label="Mở rộng ${esc(n.name)}">${caret}</button>
          <span class="tree-label">${esc(n.name)}</span>
          ${cnt > 0 ? `<span class="tree-count">${fmt(cnt)}</span>` : ''}
        </div>
        ${expanded && children.length ? `<div class="tree-children">${_renderTreeNodesHtml(children, depth + 1)}</div>` : ''}
      </div>`;
  }).join('');
}

function renderExplorerTree() {
  const box = document.getElementById('explorerTree');
  if (!box) return;
  const rootActive = _expState.path === '';
  const rootHtml = `
    <div class="tree-row ${rootActive ? 'active' : ''}" data-tree-path="">
      <span class="tree-caret">⌂</span>
      <span class="tree-label">${esc(_expState.rootName || 'Kho gốc')}</span>
      <span class="tree-count">${fmt(_expState.treeBranches.length)}</span>
    </div>
    <div class="tree-children">${_renderTreeNodesHtml(_expState.treeBranches, 0)}</div>`;
  box.innerHTML = rootHtml;

  box.querySelectorAll('[data-tree-toggle]').forEach((btn) => {
    btn.addEventListener('click', (ev) => {
      ev.stopPropagation();
      toggleTreeNode(btn.getAttribute('data-tree-toggle') || '');
    });
  });
  box.querySelectorAll('[data-tree-path]').forEach((row) => {
    row.addEventListener('click', () => {
      closeExplorerMobileSheets();
      triggerAndroidHaptic();
      loadExplorer(row.getAttribute('data-tree-path') || '', { pushHistory: true });
    });
  });
}

async function toggleTreeNode(relPath) {
  if (!relPath) return;
  if (_expState.treeExpanded.has(relPath)) {
    _expState.treeExpanded.delete(relPath);
    renderExplorerTree();
    return;
  }
  _expState.treeExpanded.add(relPath);
  if (!_expState.treeChildren[relPath]) {
    const { ok, data } = await apiFetch('/api/explorer/tree?path=' + encodeURIComponent(relPath));
    if (ok && Array.isArray(data.children)) {
      _expState.treeChildren[relPath] = data.children;
    } else {
      _expState.treeChildren[relPath] = [];
    }
  }
  renderExplorerTree();
}

function _bindExplorerDelegation(box) {
  if (!box || box.dataset.expDelegated) return;
  box.dataset.expDelegated = '1';

  const getTouchUi = () => Boolean(window.KASAndroid)
    || (window.matchMedia && window.matchMedia('(pointer: coarse)').matches)
    || ('ontouchstart' in window && window.innerWidth <= 920);

  box.addEventListener('click', (ev) => {
    const loadMoreBtn = ev.target.closest('[data-action="load-more-grid"]');
    if (loadMoreBtn) {
      const next = Number(loadMoreBtn.getAttribute('data-next-shown')) || (_expState.gridShown + 600);
      _expState.gridShown = next;
      renderExplorerEntries();
      return;
    }
    const node = ev.target.closest('[data-entry-idx]');
    if (!node || !box.contains(node)) return;
    const idx = Number(node.getAttribute('data-entry-idx'));
    if (!Number.isFinite(idx)) return;
    const entry = _expState.entries[idx];
    if (getTouchUi() && entry && entry.is_folder) {
      triggerAndroidHaptic();
      activateExplorerEntry(idx);
      return;
    }
    selectExplorerIndex(idx);
    if (window.innerWidth <= 860 && entry) {
      openExplorerPreviewSheet();
    }
  });

  box.addEventListener('dblclick', (ev) => {
    const node = ev.target.closest('[data-entry-idx]');
    if (!node || !box.contains(node)) return;
    const idx = Number(node.getAttribute('data-entry-idx'));
    if (Number.isFinite(idx)) activateExplorerEntry(idx);
  });
}

function renderExplorerEntries(statsObj) {
  const box = document.getElementById('explorerEntries');
  const foot = document.getElementById('explorerFootStats');
  if (!box) return;

  _destroyExplorerVirtual();
  _bindExplorerDelegation(box);

  const entries = _expState.entries;
  if (statsObj) _expState.gridShown = 600;
  if (foot && statsObj) {
    const flt = (document.getElementById('explorerFilter')?.value || '').trim();
    const baseTxt = `${fmt(statsObj.folders || 0)} thư mục · ${fmt(statsObj.files || 0)} tệp · ${statsObj.size_human || '0 B'}`;
    foot.textContent = flt ? `Đang lọc: ${fmt(entries.length)} / ${fmt(statsObj.total_items || 0)} mục (${baseTxt})` : baseTxt;
  }

  if (!entries.length) {
    const flt = (document.getElementById('explorerFilter')?.value || '').trim();
    box.innerHTML = `
      <div style="padding:36px 20px; text-align:center; color:var(--muted); font-size:13px;">
        <div style="margin-bottom:10px;">${flt ? `Không có mục nào khớp với "${esc(flt)}" trong thư mục này.` : 'Thư mục này hiện đang trống.'}</div>
        <div class="row-actions" style="justify-content:center;">
          ${flt ? '<button type="button" class="btn secondary sm" data-action="clear-filter">Xóa bộ lọc</button>' : ''}
          ${_expState.parentPath !== null ? '<button type="button" class="btn secondary sm" data-action="go-up">Lên thư mục cha</button>' : ''}
        </div>
      </div>`;
    const clr = box.querySelector('[data-action="clear-filter"]');
    if (clr) {
      clr.addEventListener('click', () => {
        const f = document.getElementById('explorerFilter');
        if (f) f.value = '';
        reloadExplorer();
      });
    }
    const up = box.querySelector('[data-action="go-up"]');
    if (up) up.addEventListener('click', () => explorerGoUp());
    return;
  }

  if (_expState.viewMode === 'grid') {
    const slice = (window.KASVirtual && typeof window.KASVirtual.chunkedSlice === 'function')
      ? window.KASVirtual.chunkedSlice(entries, _expState.gridShown, 600)
      : { visible: entries, end: entries.length, remaining: 0, nextShown: entries.length };
    const tilesHtml = slice.visible.map((it, idx) => {
      const sel = idx === _expState.selectedIdx ? 'selected' : '';
      const subMeta = it.is_folder
        ? `${fmt(it.child_folders || 0)} TM · ${fmt(it.child_files || 0)} tệp`
        : `${esc(explorerCategoryLabel(it.category, it.ext))} · ${esc(it.size_human || '0 B')}`;
      return `
        <div class="explorer-tile ${sel}" data-entry-idx="${idx}" title="${esc(it.name)}">
          <div style="display:flex; align-items:center; justify-content:space-between; gap:8px;">
            <span class="entry-icon cat-${esc(it.category || 'other')}">${explorerCategoryIcon(it.category)}</span>
            <span class="pill" style="font-size:10.5px;">${esc(explorerCategoryLabel(it.category, it.ext))}</span>
          </div>
          <div class="explorer-tile-name">${esc(it.name)}</div>
          <div class="explorer-tile-meta">${subMeta}</div>
        </div>`;
    }).join('');
    const moreHtml = slice.remaining > 0
      ? `<div style="padding:14px; text-align:center;">
          <button type="button" class="btn secondary sm" data-action="load-more-grid" data-next-shown="${slice.nextShown}">
            Hiển thị thêm (còn ${fmt(slice.remaining)} mục)
          </button>
        </div>`
      : '';
    box.innerHTML = `<div class="explorer-grid">${tilesHtml}</div>${moreHtml}`;
  } else {
    const renderRow = (it, idx) => {
      const sel = idx === _expState.selectedIdx ? 'selected' : '';
      const catLabel = explorerCategoryLabel(it.category, it.ext);
      const subInfo = it.is_folder
        ? `${fmt(it.child_folders || 0)} thư mục, ${fmt(it.child_files || 0)} tệp`
        : esc(it.size_human || '0 B');
      const mobileSub = it.is_folder
        ? `${fmt(it.child_folders || 0)} thư mục · ${fmt(it.child_files || 0)} tệp`
        : `${catLabel} · ${it.size_human || '0 B'}${it.modified_time ? ' · ' + fmtShortTime(it.modified_time).slice(0, 10) : ''}`;
      const chevron = it.is_folder
        ? '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="9 18 15 12 9 6"/></svg>'
        : '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg>';
      return `
        <tr class="explorer-row ${sel}" data-entry-idx="${idx}">
          <td>
            <div class="entry-name-cell">
              <span class="entry-icon cat-${esc(it.category || 'other')}">${explorerCategoryIcon(it.category)}</span>
              <div style="min-width:0; flex:1;">
                <strong style="display:block; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; max-width:340px;" title="${esc(it.name)}">${esc(it.name)}</strong>
                <div class="explorer-mobile-sub">${esc(mobileSub)}</div>
              </div>
              <span class="explorer-row-chevron" aria-hidden="true">${chevron}</span>
            </div>
          </td>
          <td style="font-size:12px; color:var(--muted); white-space:nowrap;">${esc(catLabel)}</td>
          <td style="font-size:12px; color:var(--text-2); white-space:nowrap;">${subInfo}</td>
          <td style="font-size:11.5px; color:var(--muted); white-space:nowrap;">${esc(fmtShortTime(it.modified_time))}</td>
        </tr>`;
    };
    box.innerHTML = `
      <div class="explorer-list-wrap">
        <table class="explorer-table">
          <thead><tr><th>Tên mục</th><th>Loại</th><th>Dung lượng / Mục con</th><th>Cập nhật</th></tr></thead>
          <tbody></tbody>
        </table>
      </div>`;
    const wrap = box.querySelector('.explorer-list-wrap');
    const tbody = box.querySelector('tbody');
    if (window.KASVirtual && typeof window.KASVirtual.mountVirtualTable === 'function' && wrap && tbody) {
      _expState.vctrl = window.KASVirtual.mountVirtualTable({
        wrap,
        tbody,
        items: entries,
        renderRow,
        colSpan: 4,
        overscan: 8,
      });
    } else if (tbody) {
      tbody.innerHTML = entries.map(renderRow).join('');
    }
  }
}

function selectExplorerIndex(idx, { scrollIntoView = false } = {}) {
  if (idx < 0 || idx >= _expState.entries.length) return;
  _expState.selectedIdx = idx;
  const entry = _expState.entries[idx];
  _expState.selectedId = entry.id || '';

  if (_expState.viewMode === 'grid' && idx >= _expState.gridShown) {
    _expState.gridShown = Math.ceil((idx + 1) / 600) * 600;
    renderExplorerEntries();
  } else if (scrollIntoView && _expState.vctrl) {
    _expState.vctrl.scrollToIndex(idx);
  }

  const box = document.getElementById('explorerEntries');
  if (box) {
    box.querySelectorAll('[data-entry-idx]').forEach((el) => {
      const match = Number(el.getAttribute('data-entry-idx')) === idx;
      el.classList.toggle('selected', match);
      if (match && scrollIntoView && !_expState.vctrl) {
        el.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
      }
    });
  }
  loadExplorerPreview(entry, { fetchDrive: false });
}

function activateExplorerEntry(idx) {
  if (idx < 0 || idx >= _expState.entries.length) return;
  const entry = _expState.entries[idx];
  if (entry.is_folder) {
    loadExplorer(entry.path || '', { pushHistory: true });
    return;
  }
  if (entry.can_open_os) {
    openItemExternal(entry.id || '', entry.path || '', false);
  } else if (entry.url) {
    window.open(entry.url, '_blank', 'noopener');
  } else {
    selectExplorerIndex(idx);
  }
}

function renderDefaultExplorerPreview(folderData) {
  const pane = document.getElementById('explorerPreviewPane');
  if (!pane) return;
  if (!folderData) {
    pane.innerHTML = `
      <div style="color:var(--muted); font-size:13px; padding:18px 4px; text-align:center;">
        Chọn một thư mục hoặc tệp tin để xem chi tiết &amp; xem trước trực tiếp.
      </div>`;
    return;
  }
  const st = folderData.stats || {};
  pane.innerHTML = `
    <div style="display:flex; align-items:center; gap:10px; margin-bottom:10px;">
      <span class="entry-icon cat-folder">${explorerCategoryIcon('folder')}</span>
      <div style="min-width:0;">
        <div style="font-size:14px; font-weight:650; word-break:break-word;">${esc(folderData.current_path ? folderData.current_path.split('/').pop() : folderData.root_name)}</div>
        <div style="font-size:11.5px; color:var(--muted);">Thư mục đang mở</div>
      </div>
    </div>
    <dl class="preview-meta-list">
      <dt>Đường dẫn</dt><dd><code>${esc(folderData.current_path || '/')}</code></dd>
      <dt>Thư mục con</dt><dd>${fmt(st.folders || 0)}</dd>
      <dt>Tệp tin</dt><dd>${fmt(st.files || 0)}</dd>
      <dt>Dung lượng</dt><dd>${esc(st.size_human || '0 B')}</dd>
    </dl>
    <p style="font-size:12px; color:var(--muted); margin-top:12px; line-height:1.5;">
      Bấm 1 lần vào bất kỳ mục nào để xem trước ngay tại đây; bấm đúp hoặc nhấn <code>Enter</code> để đi vào thư mục / mở tệp.
    </p>`;
}

async function loadExplorerPreview(entry, { fetchDrive = false } = {}) {
  const pane = document.getElementById('explorerPreviewPane');
  if (!pane || !entry) return;
  const seq = ++_expState.previewSeq;
  _expState.lastPreviewText = '';

  pane.innerHTML = `
    <div style="display:flex; align-items:center; gap:10px; margin-bottom:12px;">
      <span class="entry-icon cat-${esc(entry.category || 'other')}">${explorerCategoryIcon(entry.category)}</span>
      <div style="min-width:0;">
        <div style="font-size:14px; font-weight:650; word-break:break-word;">${esc(entry.name)}</div>
        <div style="font-size:11.5px; color:var(--muted);">${fetchDrive ? 'Đang tải nội dung từ Google Drive...' : 'Đang chuẩn bị bản xem trước...'}</div>
      </div>
    </div>`;

  const qs = new URLSearchParams();
  if (entry.id) qs.set('id', entry.id);
  if (entry.path) qs.set('path', entry.path);
  if (fetchDrive) qs.set('fetch_drive', 'true');

  const { ok, data } = await apiFetch('/api/explorer/preview?' + qs.toString());
  if (seq !== _expState.previewSeq) return;

  if (!ok) {
    pane.innerHTML = `
      <div style="font-size:14px; font-weight:650; margin-bottom:8px;">${esc(entry.name)}</div>
      <div class="pill err" style="margin-bottom:8px;">Không thể xem trước</div>
      <div style="font-size:12.5px; color:var(--muted);">${esc(data.detail || 'Đã xảy ra lỗi khi đọc tệp.')}</div>`;
    return;
  }

  _expState.lastPreviewText = data.text_preview || '';
  const mode = data.preview_mode || 'binary';
  const cat = data.category || entry.category || 'other';

  // Thanh nút thao tác ngữ cảnh
  let actionsHtml = '';
  if (data.is_folder) {
    actionsHtml += '<button type="button" class="btn sm" data-pv-action="enter-folder">Mở thư mục</button>';
  }
  if (data.can_open_os) {
    actionsHtml += '<button type="button" class="btn secondary sm" data-pv-action="open-os">Mở ứng dụng ngoài</button>';
    if (!data.is_folder) {
      actionsHtml += '<button type="button" class="btn secondary sm" data-pv-action="reveal-os">Hiện trong thư mục</button>';
    }
  }
  if (data.raw_url && !data.is_folder) {
    actionsHtml += `<a class="btn secondary sm" href="${esc(data.raw_url)}" target="_blank" rel="noopener">Mở tab mới</a>`;
  }
  if (data.url) {
    actionsHtml += `<a class="btn secondary sm" href="${esc(data.url)}" target="_blank" rel="noopener">Mở trên Drive</a>`;
  }
  if (data.source_kind === 'gdrive' && !data.is_folder && !fetchDrive && !data.text_preview) {
    actionsHtml += '<button type="button" class="btn sm" data-pv-action="fetch-drive">Tải &amp; xem nội dung</button>';
  }
  if (data.text_preview) {
    actionsHtml += '<button type="button" class="btn secondary sm" data-pv-action="copy-text">Sao chép văn bản</button>';
  }

  // Khung hiển thị nội dung xem trước theo loại tệp
  let stageHtml = '';
  if (mode === 'image' && data.raw_url) {
    stageHtml = `<div class="preview-stage"><img src="${esc(data.raw_url)}" alt="${esc(data.name)}" loading="lazy" /></div>`;
  } else if (mode === 'pdf' && data.raw_url) {
    stageHtml = `<div class="preview-stage"><iframe class="preview-pdf" src="${esc(data.raw_url)}" title="${esc(data.name)}"></iframe></div>`;
  } else if (mode === 'audio' && data.raw_url) {
    stageHtml = `<div class="preview-stage"><audio controls preload="metadata" src="${esc(data.raw_url)}"></audio></div>`;
  } else if (mode === 'video' && data.raw_url) {
    stageHtml = `<div class="preview-stage"><video controls preload="metadata" src="${esc(data.raw_url)}"></video></div>`;
  } else if (mode === 'drive_card') {
    stageHtml = `
      <div style="margin:12px 0; padding:12px; border:1px dashed var(--border-strong); border-radius:9px; font-size:12.5px; color:var(--text-2); line-height:1.5;">
        Tệp đang lưu trên <strong>Google Drive</strong>. Bấm <strong>Tải &amp; xem nội dung</strong> để trích xuất văn bản/mục lục trực tiếp (giới hạn 15 MB) hoặc bấm <strong>Mở trên Drive</strong>.
      </div>`;
  }

  // Mục lục (Outline) cho PDF / DOCX / EPUB
  let outlineHtml = '';
  if (Array.isArray(data.outline) && data.outline.length) {
    outlineHtml = `
      <div style="margin-top:10px;">
        <div class="card-title" style="margin-bottom:6px;">Mục lục (${fmt(data.outline.length)})</div>
        <ul style="margin:0; padding-left:16px; font-size:12px; color:var(--text-2); max-height:120px; overflow:auto; line-height:1.55;">
          ${data.outline.slice(0, 20).map((o) => `<li>${esc(typeof o === 'string' ? o : (o.title || JSON.stringify(o)))}</li>`).join('')}
        </ul>
      </div>`;
  }

  // Đoạn trích văn bản / mã nguồn
  let textHtml = '';
  if (data.text_preview) {
    const badge = data.truncated
      ? '<span class="pill warn" style="margin-left:6px;">Rút gọn xem nhanh</span>'
      : (data.from_cache ? '<span class="pill ok" style="margin-left:6px;">Từ bộ đệm</span>' : '');
    textHtml = `
      <div style="margin-top:10px;">
        <div class="card-title" style="display:flex; align-items:center;">Nội dung trích xuất ${badge}</div>
        <pre class="preview-text">${esc(data.text_preview)}</pre>
      </div>`;
  }

  if (data.error) {
    textHtml += `<div style="margin-top:8px; font-size:12px; color:var(--warn);">Lưu ý: ${esc(data.error)}</div>`;
  }

  // Bảng siêu dữ liệu chi tiết
  const metaRows = [];
  metaRows.push(['Loại', explorerCategoryLabel(cat, data.ext)]);
  if (data.is_folder) {
    metaRows.push(['Thư mục con', fmt(data.child_folders || 0)]);
    metaRows.push(['Tệp trực tiếp', fmt(data.child_files || 0)]);
    metaRows.push(['Dung lượng', data.size_human || '0 B']);
  } else {
    metaRows.push(['Dung lượng', data.size_human || '0 B']);
    if (data.mime_type) metaRows.push(['MIME', data.mime_type]);
  }
  metaRows.push(['Cập nhật', fmtShortTime(data.modified_time)]);
  metaRows.push(['Vị trí', data.path || '/']);

  const extraMeta = data.metadata || {};
  Object.keys(extraMeta).slice(0, 8).forEach((k) => {
    const v = extraMeta[k];
    if (v !== null && v !== undefined && String(v).trim() !== '') {
      metaRows.push([k, typeof v === 'object' ? JSON.stringify(v) : String(v)]);
    }
  });
  const st = data.stats || {};
  if (st.words) metaRows.push(['Số từ', fmt(st.words)]);
  if (st.pages) metaRows.push(['Số trang', fmt(st.pages)]);

  pane.innerHTML = `
    <div style="display:flex; align-items:flex-start; gap:10px; margin-bottom:12px;">
      <span class="entry-icon cat-${esc(cat)}">${explorerCategoryIcon(cat)}</span>
      <div style="min-width:0; flex:1;">
        <div style="font-size:14px; font-weight:650; word-break:break-word; line-height:1.35;">${esc(data.name || entry.name)}</div>
        <div style="font-size:11.5px; color:var(--muted); margin-top:2px;">${esc(explorerCategoryLabel(cat, data.ext))}${data.is_folder ? '' : ' · ' + esc(data.size_human || '0 B')}</div>
      </div>
    </div>
    <div class="row-actions" style="margin-bottom:8px;">${actionsHtml}</div>
    ${stageHtml}
    ${outlineHtml}
    ${textHtml}
    <dl class="preview-meta-list">
      ${metaRows.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join('')}
    </dl>`;

  const bind = (act, fn) => {
    const b = pane.querySelector(`[data-pv-action="${act}"]`);
    if (b) b.addEventListener('click', fn);
  };
  bind('enter-folder', () => {
    closeExplorerPreviewSheet();
    loadExplorer(data.path || entry.path || '', { pushHistory: true });
  });
  bind('open-os', () => openItemExternal(data.id || entry.id || '', data.path || entry.path || '', false));
  bind('reveal-os', () => openItemExternal(data.id || entry.id || '', data.path || entry.path || '', true));
  bind('fetch-drive', () => loadExplorerPreview(entry, { fetchDrive: true }));
  bind('copy-text', () => copyPreviewText());
}

async function openItemExternal(id, path, reveal = false) {
  const { ok, data } = await apiFetch('/api/explorer/open-os', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ id: id || '', path: path || '', reveal: Boolean(reveal) }),
  });
  if (!ok) {
    showToast(data.detail || 'Không thể mở bằng ứng dụng hệ thống', 'err');
    return;
  }
  showToast(reveal ? 'Đã mở vị trí tệp trong trình quản lý hệ thống.' : 'Đã mở bằng ứng dụng mặc định của hệ thống.', 'ok');
}

async function copyPreviewText() {
  if (!_expState.lastPreviewText) return;
  try {
    await navigator.clipboard.writeText(_expState.lastPreviewText);
    showToast('Đã sao chép văn bản trích xuất vào bộ nhớ tạm.', 'ok');
  } catch (_) {
    showToast('Trình duyệt từ chối sao chép tự động — hãy bôi đen và nhấn Ctrl+C.', 'warn');
  }
}

/* ==================== ANDROID MATERIAL 3 SHEETS, GESTURES & NATIVE BRIDGE (v1.8.0) ==================== */

let _androidInfoCache = null;

function syncAndroidSystemChrome(theme) {
  const isLight = theme === 'light';
  const meta = document.getElementById('themeColorMeta');
  if (meta) {
    meta.setAttribute('content', isLight ? '#f6f5f1' : '#0c0e12');
  }
  try {
    if (window.KASAndroid && typeof window.KASAndroid.syncSystemTheme === 'function') {
      window.KASAndroid.syncSystemTheme(isLight ? 'light' : 'dark');
    }
  } catch (_) {}
}

function triggerAndroidHaptic() {
  try {
    if (window.KASAndroid && typeof window.KASAndroid.hapticTick === 'function') {
      window.KASAndroid.hapticTick();
    }
  } catch (_) {}
}

function openExplorerPreviewSheet() {
  if (window.innerWidth > 860) return;
  const sheet = document.getElementById('explorerPreviewSheet');
  const tree = document.getElementById('explorerTreePanel');
  const bd = document.getElementById('explorerSheetBackdrop');
  if (tree) tree.classList.remove('drawer-open');
  if (sheet) sheet.classList.add('sheet-open');
  if (bd) bd.classList.add('open');
}

function closeExplorerPreviewSheet() {
  const sheet = document.getElementById('explorerPreviewSheet');
  const tree = document.getElementById('explorerTreePanel');
  const bd = document.getElementById('explorerSheetBackdrop');
  if (sheet) sheet.classList.remove('sheet-open');
  if (bd && (!tree || !tree.classList.contains('drawer-open'))) {
    bd.classList.remove('open');
  }
}

function toggleExplorerTreeDrawer(forceState) {
  const tree = document.getElementById('explorerTreePanel');
  const sheet = document.getElementById('explorerPreviewSheet');
  const bd = document.getElementById('explorerSheetBackdrop');
  if (!tree) return;
  const next = typeof forceState === 'boolean' ? forceState : !tree.classList.contains('drawer-open');
  if (next && sheet) sheet.classList.remove('sheet-open');
  tree.classList.toggle('drawer-open', next);
  if (bd) {
    const anyOpen = next || (sheet && sheet.classList.contains('sheet-open'));
    bd.classList.toggle('open', Boolean(anyOpen));
  }
  triggerAndroidHaptic();
}

function closeExplorerMobileSheets() {
  const tree = document.getElementById('explorerTreePanel');
  const sheet = document.getElementById('explorerPreviewSheet');
  const bd = document.getElementById('explorerSheetBackdrop');
  if (tree) tree.classList.remove('drawer-open');
  if (sheet) sheet.classList.remove('sheet-open');
  if (bd) bd.classList.remove('open');
}

function initMobileTouchGestures() {
  // 1. Vuốt xuống trên thanh kéo (drag handle) để đóng Preview Bottom Sheet
  const handle = document.getElementById('explorerPreviewHandle');
  if (handle) {
    let startY = 0;
    let tracking = false;
    handle.addEventListener('touchstart', (e) => {
      if (!e.touches || !e.touches.length) return;
      startY = e.touches[0].clientY;
      tracking = true;
    }, { passive: true });
    handle.addEventListener('touchend', (e) => {
      if (!tracking || !e.changedTouches || !e.changedTouches.length) return;
      tracking = false;
      const deltaY = e.changedTouches[0].clientY - startY;
      if (deltaY > 65) {
        closeExplorerPreviewSheet();
        triggerAndroidHaptic();
      }
    }, { passive: true });
  }

  // 2. Vuốt sang trái trên thanh bên di động (Mobile Drawer) để đóng ngăn kéo
  const sidebar = document.querySelector('.sidebar');
  if (sidebar) {
    let startX = 0;
    let startY = 0;
    sidebar.addEventListener('touchstart', (e) => {
      if (!e.touches || !e.touches.length) return;
      startX = e.touches[0].clientX;
      startY = e.touches[0].clientY;
    }, { passive: true });
    sidebar.addEventListener('touchend', (e) => {
      if (!e.changedTouches || !e.changedTouches.length) return;
      const dx = e.changedTouches[0].clientX - startX;
      const dy = Math.abs(e.changedTouches[0].clientY - startY);
      if (dx < -55 && dy < 70) {
        const shell = document.getElementById('appShell');
        if (shell && shell.classList.contains('mobile-nav-open')) {
          closeMobileNav();
          triggerAndroidHaptic();
        }
      }
    }, { passive: true });
  }
}

async function loadAndroidEcosystemInfo() {
  const badge = document.getElementById('androidRuntimeBadge');
  const lanEl = document.getElementById('androidLanUrlText');
  const termuxEl = document.getElementById('androidTermuxCmdText');
  const nativeCtrl = document.getElementById('androidNativeControls');
  const drawerQuick = document.getElementById('androidDrawerQuickBar');
  const topbarModeBtn = document.getElementById('androidTopbarModeBtn');
  const topbarModeLbl = document.getElementById('androidTopbarModeLabel');
  const sha1El = document.getElementById('androidSha1Text');
  const lanPill = document.getElementById('androidLanModePill');
  const lanToggleBtn = document.getElementById('androidLanToggleBtn');
  const lanHintEl = document.getElementById('androidLanHintText');

  let nativeDeviceLabel = '';
  let liveSha1 = '';
  if (window.KASAndroid) {
    if (nativeCtrl) nativeCtrl.style.display = 'flex';
    if (drawerQuick) drawerQuick.style.display = 'flex';
    if (topbarModeBtn) {
      topbarModeBtn.style.display = 'inline-flex';
      try {
        const mode = typeof window.KASAndroid.getServerMode === 'function'
          ? String(window.KASAndroid.getServerMode() || 'local')
          : 'local';
        const isRemote = mode === 'remote';
        topbarModeBtn.classList.toggle('is-remote', isRemote);
        if (topbarModeLbl) topbarModeLbl.textContent = isRemote ? 'PC Wi-Fi' : 'Nội bộ';
      } catch (_) {}
    }
    try {
      if (typeof window.KASAndroid.getDeviceInfo === 'function') {
        const rawDev = window.KASAndroid.getDeviceInfo();
        const dev = typeof rawDev === 'string' ? JSON.parse(rawDev) : rawDev;
        if (dev && dev.model) {
          const osStr = dev.release ? `Android ${dev.release}` : 'Android';
          nativeDeviceLabel = `${dev.model} (${osStr})`;
        }
      }
    } catch (_) {}
    try {
      if (typeof window.KASAndroid.getSigningInfo === 'function') {
        const rawSig = window.KASAndroid.getSigningInfo();
        const sig = typeof rawSig === 'string' ? JSON.parse(rawSig) : rawSig;
        if (sig && sig.sha1) {
          liveSha1 = String(sig.sha1).trim();
        }
      }
    } catch (_) {}
  }

  const { ok, data } = await apiFetch('/api/android/info');
  if (!ok || !data) return null;
  _androidInfoCache = data;

  const isNative = Boolean(window.KASAndroid) || data.runtime_flavor === 'chaquopy_apk';
  if (badge) {
    if (isNative) {
      badge.className = 'pill ok';
      badge.textContent = nativeDeviceLabel
        ? `Android Gốc · ${nativeDeviceLabel}`
        : 'Ứng dụng Android Gốc · Đang chạy';
    } else if (data.runtime_flavor === 'termux') {
      badge.className = 'pill ok';
      badge.textContent = 'Android Termux · Đang chạy';
    } else {
      badge.className = 'pill info';
      badge.textContent = 'Máy chủ Máy tính · Sẵn sàng ghép nối';
    }
  }
  if (sha1El) {
    const fp = liveSha1 || (data.signing && data.signing.sha1) || '';
    if (fp) sha1El.textContent = fp;
  }
  if (lanEl && data.primary_lan_url) {
    lanEl.textContent = data.primary_lan_url;
  }
  if (termuxEl && data.downloads && data.downloads.termux_one_liner) {
    termuxEl.textContent = data.downloads.termux_one_liner;
  }

  const lanEnabled = Boolean(data.lan_enabled);
  const effPort = Number(data.active_port || 8765);
  if (lanPill) {
    if (lanEnabled) {
      lanPill.className = 'pill ok';
      lanPill.textContent = `Đang mở Wi-Fi LAN (0.0.0.0:${effPort})`;
    } else {
      lanPill.className = 'pill warn';
      lanPill.textContent = `Chỉ cục bộ (${data.listening_host || '127.0.0.1'})`;
    }
  }
  if (lanToggleBtn) {
    if (isNative) {
      lanToggleBtn.style.display = 'none';
    } else {
      lanToggleBtn.style.display = 'inline-flex';
      lanToggleBtn.className = lanEnabled ? 'btn secondary sm' : 'btn sm';
      lanToggleBtn.textContent = lanEnabled ? 'Tắt Chia Sẻ Wi-Fi LAN' : 'Bật Chia Sẻ Wi-Fi LAN';
    }
  }
  if (lanHintEl) {
    if (isNative) {
      lanHintEl.textContent = 'Trên điện thoại: bấm "Đổi Máy Chủ (Nội bộ / PC Wi-Fi)" ở bên trái → chọn "Tự tìm PC cùng Wi-Fi" để kết nối tự động.';
    } else if (lanEnabled) {
      const discStatus = data.lan_discovery_active
        ? `Bộ tự khám phá UDP :${data.discovery_port || 8766} đang bật.`
        : 'Hãy đảm bảo điện thoại và PC dùng chung mạng Wi-Fi.';
      lanHintEl.textContent = `PC đang sẵn sàng nhận kết nối từ Android. ${discStatus} Nếu điện thoại không vào được, hãy bật mạng Private trên Windows Firewall cho cổng TCP ${effPort}.`;
    } else {
      lanHintEl.textContent = 'Hiện PC chỉ lắng nghe nội bộ (127.0.0.1) nên điện thoại chưa truy cập được. Bấm "Bật Chia Sẻ Wi-Fi LAN" để mở ghép nối với Android.';
    }
  }
  const pinPanel = document.getElementById('androidLanPinPanel');
  if (!isNative && lanEnabled) {
    loadLanPairingPin(false).catch(() => {});
  } else if (pinPanel) {
    pinPanel.style.display = 'none';
  }
  return data;
}

async function copyAndroidSha1() {
  const txt = (document.getElementById('androidSha1Text')?.textContent || '').trim();
  if (!txt) return;
  try {
    await navigator.clipboard.writeText(txt);
    showToast(`Đã sao chép SHA-1: ${txt}`, 'ok', 3200);
  } catch (_) {
    showToast(`SHA-1: ${txt}`, 'info', 4000);
  }
}

async function togglePcLanSharing() {
  const curEnabled = Boolean(_androidInfoCache && _androidInfoCache.lan_enabled);
  const nextEnabled = !curEnabled;
  const yes = await showConfirmModal({
    title: nextEnabled ? 'Bật chia sẻ máy chủ PC qua Wi-Fi LAN' : 'Tắt chia sẻ Wi-Fi LAN (về chỉ cục bộ)',
    message: nextEnabled
      ? 'KAS sẽ lưu cấu hình lắng nghe mạng Wi-Fi nội bộ (0.0.0.0), bật bộ tự tìm PC (UDP 8766), mở quy tắc Windows Firewall (nếu có quyền) và tự khởi động lại máy chủ trong vài giây.'
      : 'KAS sẽ thu hồi quyền truy cập từ mạng Wi-Fi nội bộ và chỉ lắng nghe trên máy này (127.0.0.1). Máy chủ sẽ tự khởi động lại trong vài giây.',
    confirmText: nextEnabled ? 'Bật Wi-Fi LAN ngay' : 'Tắt Wi-Fi LAN',
  });
  if (!yes) return;

  let oldBootId = '';
  let oldPid = 0;
  try {
    const { ok: hok, data: h } = await apiFetch('/api/health');
    if (hok && h) {
      oldBootId = h.boot_id || '';
      oldPid = Number(h.pid || 0);
    }
  } catch (_e) {
    // ignore
  }

  const { ok, data } = await apiFetch('/api/android/lan-mode', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ enabled: nextEnabled, restart: true }),
  });
  if (!ok) {
    showToast((data && data.detail) || 'Không thể đổi chế độ chia sẻ Wi-Fi LAN.', 'err');
    return;
  }
  if (data && data.restarting) {
    showToast(
      nextEnabled
        ? 'Đang mở Wi-Fi LAN và khởi động lại máy chủ KAS...'
        : 'Đang chuyển về chế độ cục bộ và khởi động lại máy chủ KAS...',
      'ok',
      3500
    );
    waitForServerReload('', oldBootId, oldPid);
    return;
  }
  showToast(
    nextEnabled ? 'Đã bật chia sẻ máy chủ PC qua Wi-Fi LAN.' : 'Đã tắt chia sẻ Wi-Fi LAN.',
    'ok'
  );
  await loadAndroidEcosystemInfo();
}

function downloadAndroidApk() {
  const url = (_androidInfoCache && _androidInfoCache.downloads && _androidInfoCache.downloads.apk_latest_url)
    || 'https://github.com/kariusnocr/karius-academic-system/releases/latest/download/kas-android.apk';
  if (window.KASAndroid && typeof window.KASAndroid.openExternalUrl === 'function') {
    window.KASAndroid.openExternalUrl(url);
    return;
  }
  window.open(url, '_blank', 'noopener');
}

async function initAndroidLocalVault() {
  const { ok, data } = await apiFetch('/api/android/init-vault', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name: 'Kho Tài Liệu Android', create_starter_files: true }),
  });
  if (!ok) {
    showToast((data && data.detail) || 'Không thể khởi tạo Kho Tài Liệu Android', 'err');
    return;
  }
  showToast(`Đã khởi tạo & kích hoạt Kho Tài Liệu Android tại: ${data.vault_path || ''}`, 'ok');
  await loadVaults();
  await loadOverview();
  await openExplorerAt('');
}

async function copyAndroidLanUrl() {
  const txt = document.getElementById('androidLanUrlText')?.textContent || window.location.origin;
  try {
    await navigator.clipboard.writeText(txt);
    showToast(`Đã sao chép địa chỉ ghép nối LAN: ${txt}`, 'ok');
  } catch (_) {
    showToast(`Địa chỉ LAN: ${txt}`, 'info');
  }
}

async function copyAndroidTermuxCmd() {
  const txt = document.getElementById('androidTermuxCmdText')?.textContent || '';
  if (!txt) return;
  try {
    await navigator.clipboard.writeText(txt);
    showToast('Đã sao chép lệnh cài đặt KAS 1 dòng cho Android Termux.', 'ok');
  } catch (_) {
    showToast('Hãy bôi đen dòng lệnh Termux và sao chép.', 'warn');
  }
}

function openAndroidServerSwitcher() {
  triggerAndroidHaptic();
  if (window.KASAndroid && typeof window.KASAndroid.showServerSwitcher === 'function') {
    window.KASAndroid.showServerSwitcher();
  } else {
    showToast('Chức năng này dành cho ứng dụng Android gốc (kas-android.apk).', 'info');
  }
}

function requestAndroidStoragePermission() {
  triggerAndroidHaptic();
  if (window.KASAndroid && typeof window.KASAndroid.requestStorageAccess === 'function') {
    window.KASAndroid.requestStorageAccess();
  } else {
    showToast('Chức năng cấp quyền bộ nhớ hệ thống dành cho ứng dụng Android gốc.', 'info');
  }
}

// Hàm được gọi từ nút Back vật lý / cử chỉ vuốt cạnh trên Android (MainActivity.onBackPressed)
window.kasHandleAndroidBack = function () {
  const cOv = document.getElementById('confirmOverlay');
  if (cOv && cOv.classList.contains('open')) {
    closeConfirmModal(false);
    return true;
  }
  const pOv = document.getElementById('paletteOverlay');
  if (pOv && pOv.classList.contains('open')) {
    closeCommandPalette();
    return true;
  }
  const pvSheet = document.getElementById('explorerPreviewSheet');
  if (pvSheet && pvSheet.classList.contains('sheet-open')) {
    closeExplorerPreviewSheet();
    return true;
  }
  const treePanel = document.getElementById('explorerTreePanel');
  if (treePanel && treePanel.classList.contains('drawer-open')) {
    toggleExplorerTreeDrawer(false);
    return true;
  }
  const shell = document.getElementById('appShell');
  if (shell && shell.classList.contains('mobile-nav-open')) {
    closeMobileNav();
    return true;
  }
  const expSec = document.getElementById('tab-explorer');
  if (expSec && expSec.classList.contains('active')) {
    if (_expState.historyIdx > 0) {
      explorerGoBack();
      return true;
    }
    if (_expState.parentPath !== null && _expState.parentPath !== undefined) {
      explorerGoUp();
      return true;
    }
  }
  return false;
};

/* ==================== BOOTSTRAP & KEYBOARD SHORTCUTS ==================== */

async function refreshAll() {
  const locked = await checkAccountGate();
  if (locked) return;
  const s = await loadAppSettings();
  const v = await loadVaults();
  await loadOverview();
  loadAndroidEcosystemInfo().catch(() => {});
  if (s && s.auto_check_updates) {
    checkUpdates(false).catch(() => {});
  }
  if (!window._kasInitialized) {
    const targetTab = (s && s.default_tab && s.default_tab !== 'vaults')
      ? s.default_tab
      : ((v.vaults && v.vaults.length > 0) ? 'overview' : 'vaults');
    openTab(targetTab);
    window._kasInitialized = true;
  }
}

document.addEventListener('DOMContentLoaded', () => {
  installClientErrorLogger();
  restoreSidebarState();
  updateThemeButton(document.documentElement.getAttribute('data-theme') || 'dark');
  initMobileTouchGestures();

  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('/sw.js').catch(() => {});
  }

  document.querySelectorAll('.tab-btn').forEach((btn) => {
    btn.addEventListener('click', () => openTab(btn.dataset.tab));
  });

  const paletteOv = document.getElementById('paletteOverlay');
  if (paletteOv) {
    paletteOv.addEventListener('click', (e) => {
      if (e.target === paletteOv) closeCommandPalette();
    });
  }

  const confirmOv = document.getElementById('confirmOverlay');
  if (confirmOv) {
    confirmOv.addEventListener('click', (e) => {
      if (e.target === confirmOv) closeConfirmModal(false);
    });
  }

  document.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
      e.preventDefault();
      const ov = document.getElementById('paletteOverlay');
      if (ov && ov.classList.contains('open')) closeCommandPalette();
      else openCommandPalette();
      return;
    }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'b') {
      e.preventDefault();
      toggleSidebar();
      return;
    }
    if (e.key === 'Escape') {
      const cOv = document.getElementById('confirmOverlay');
      if (cOv && cOv.classList.contains('open')) {
        closeConfirmModal(false);
        return;
      }
      const pOv = document.getElementById('paletteOverlay');
      if (pOv && pOv.classList.contains('open')) {
        closeCommandPalette();
        return;
      }
      const pvSheet = document.getElementById('explorerPreviewSheet');
      const treePanel = document.getElementById('explorerTreePanel');
      if ((pvSheet && pvSheet.classList.contains('sheet-open'))
          || (treePanel && treePanel.classList.contains('drawer-open'))) {
        closeExplorerMobileSheets();
      }
      return;
    }

    // Điều hướng bàn phím cho tab Duyệt Kho (#tab-explorer)
    const expSec = document.getElementById('tab-explorer');
    if (!expSec || !expSec.classList.contains('active')) return;
    if (document.querySelector('.modal-overlay.open, .lock-overlay.open')) return;
    const tag = (document.activeElement && document.activeElement.tagName || '').toUpperCase();
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || (document.activeElement && document.activeElement.isContentEditable)) {
      return;
    }

    if (e.altKey && e.key === 'ArrowLeft') {
      e.preventDefault();
      explorerGoBack();
    } else if (e.altKey && e.key === 'ArrowRight') {
      e.preventDefault();
      explorerGoForward();
    } else if ((e.altKey && e.key === 'ArrowUp') || e.key === 'Backspace') {
      e.preventDefault();
      explorerGoUp();
    } else if (e.key === 'ArrowDown') {
      if (!_expState.entries.length) return;
      e.preventDefault();
      const next = _expState.selectedIdx < 0 ? 0 : Math.min(_expState.entries.length - 1, _expState.selectedIdx + 1);
      selectExplorerIndex(next, { scrollIntoView: true });
    } else if (e.key === 'ArrowUp') {
      if (!_expState.entries.length) return;
      e.preventDefault();
      const prev = _expState.selectedIdx <= 0 ? 0 : _expState.selectedIdx - 1;
      selectExplorerIndex(prev, { scrollIntoView: true });
    } else if (e.key === 'Enter' && _expState.selectedIdx >= 0) {
      e.preventDefault();
      activateExplorerEntry(_expState.selectedIdx);
    }
  });

  refreshAll();
});


