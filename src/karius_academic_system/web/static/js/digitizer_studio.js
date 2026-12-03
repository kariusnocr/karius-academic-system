// KAS v2.9.0 — KAS Digitizer Studio Workbench:
// Giao diện Số hóa Đa phương thức, Đối chiếu Side-by-Side & Hậu kiểm HTR/OCR,
// Dự án Hàng loạt / Sách Cuốn chiếu (Checkpoint/Resume), QA & Từ điển Cá nhân.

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

const dsState = {
  mounted: false,
  mode: 'pipeline', // 'pipeline' | 'review' | 'batch' | 'qa'
  vaultPath: '',
  vaultEntries: [],
  engines: null,
  lastPipelineResult: null,
  lastQa: null,
  reviewPath: '',
  reviewDoc: null,
  reviewQueue: [],
  reviewZoom: 1.0,
  editedBlocks: new Map(), // block_index -> string
  projects: [],
  activeProjectId: '',
  lexicon: null,
};

function setDsMode(mode) {
  dsState.mode = mode;
  const modes = ['pipeline', 'review', 'batch', 'qa'];
  const btnIds = {
    pipeline: 'dsModeBtnPipeline',
    review: 'dsModeBtnReview',
    batch: 'dsModeBtnBatch',
    qa: 'dsModeBtnQa',
  };
  const paneIds = {
    pipeline: 'dsPanePipeline',
    review: 'dsPaneReview',
    batch: 'dsPaneBatch',
    qa: 'dsPaneQa',
  };
  for (const m of modes) {
    document.getElementById(btnIds[m])?.classList.toggle('active', m === mode);
    document.getElementById(paneIds[m])?.classList.toggle('hidden', m !== mode);
  }
  if (mode === 'batch') loadProjects();
  if (mode === 'qa') {
    loadLexicon();
    renderQaPanel();
  }
}

// ============================================================================
// 1. ĐỘNG CƠ, TẢI TỆP KÉO-THẢ & CHỌN TỆP TỪ KHO KAS
// ============================================================================
async function loadEngines() {
  const { ok, data } = await api('/api/studio/engines');
  if (!ok || !data?.engines) return;
  dsState.engines = data.engines;
  const rec = data.engines.recommended || {};
  const badge = document.getElementById('dsEngineSummaryBadge');
  if (badge) {
    badge.textContent = `OCR: ${rec.ocr || 'auto'} · HTR: ${rec.htr || 'auto'} · PDF: ${rec.pdf_builder || 'pure'}`;
  }
  const outInp = document.getElementById('dsOutDirInput');
  if (outInp && !outInp.value && data.default_output_dir) {
    outInp.placeholder = data.default_output_dir;
  }
  const grid = document.getElementById('dsEnginesGrid');
  if (!grid) return;
  const cli = data.engines.cli || {};
  const mods = data.engines.python_modules || {};
  const llm = data.engines.vision_llm || {};
  const chips = [
    ['OCR', rec.ocr, rec.ocr && rec.ocr !== 'pure_fallback'],
    ['HTR', rec.htr, rec.htr && rec.htr !== 'line_segment_only'],
    ['ASR', rec.asr, rec.asr && rec.asr !== 'unavailable'],
    ['PDF Unicode', rec.pdf_builder, rec.pdf_builder === 'pure_pdf_ttf'],
    ['NumPy', mods.numpy ? 'Bật' : 'Pillow', !!mods.numpy],
    ['Tesseract', cli.tesseract ? 'Sẵn sàng' : 'Chưa cài', !!cli.tesseract],
    ['FFmpeg', cli.ffmpeg ? 'Sẵn sàng' : 'Chưa cài', !!cli.ffmpeg],
    ['Gemini/LLM', llm.gemini?.configured || llm.openai?.configured || llm.ollama?.configured ? 'Đã nối' : 'Ngoại tuyến', !!(llm.gemini?.configured || llm.openai?.configured || llm.ollama?.configured)],
  ];
  grid.innerHTML = chips
    .map(
      ([lbl, val, on]) => `
      <div class="ds-eng-chip ${on ? 'is-on' : 'is-off'}">
        <span class="ds-eng-lbl">${esc(lbl)}</span>
        <strong class="ds-eng-val">${esc(val || '—')}</strong>
      </div>`
    )
    .join('');
}

async function loadVaultPicker(relPath = '') {
  dsState.vaultPath = relPath;
  const { ok, data } = await api('/api/explorer/list?path=' + encodeURIComponent(relPath));
  if (!ok || !data?.entries) return;
  dsState.vaultEntries = data.entries;
  renderVaultPicker();
}

function renderVaultPicker() {
  const bar = document.getElementById('dsVaultPathBar');
  const list = document.getElementById('dsVaultFileList');
  if (!list) return;
  const q = (document.getElementById('dsVaultSearchInput')?.value || '').trim().toLowerCase();
  if (bar) {
    const parts = dsState.vaultPath ? dsState.vaultPath.split('/').filter(Boolean) : [];
    const crumbs = [`<button type="button" class="fs-crumb-btn" data-ds-dir="">Kho gốc</button>`];
    let acc = '';
    for (const p of parts) {
      acc = acc ? `${acc}/${p}` : p;
      crumbs.push(`<span class="fs-crumb-sep">/</span><button type="button" class="fs-crumb-btn" data-ds-dir="${esc(acc)}">${esc(p)}</button>`);
    }
    bar.innerHTML = crumbs.join('');
    bar.querySelectorAll('[data-ds-dir]').forEach((b) => {
      b.addEventListener('click', () => loadVaultPicker(b.getAttribute('data-ds-dir') || ''));
    });
  }
  const rows = dsState.vaultEntries.filter((it) => !q || String(it.name || '').toLowerCase().includes(q));
  if (!rows.length) {
    list.innerHTML = '<div class="brain-muted-sm" style="padding:8px;">Không có tệp phù hợp trong thư mục.</div>';
    return;
  }
  list.innerHTML = rows
    .slice(0, 120)
    .map((it) => {
      const isDir = !!it.is_folder;
      const badge = isDir ? 'DIR' : esc((it.ext || 'FILE').replace(/^\./, '').toUpperCase());
      return `
        <button type="button" class="fs-tree-item ${isDir ? 'is-dir' : ''}" data-ds-pick-dir="${isDir ? '1' : '0'}" data-ds-pick-path="${esc(it.path || '')}">
          <span class="fs-tree-badge">${badge}</span>
          <span class="fs-tree-name">${esc(it.name)}</span>
        </button>`;
    })
    .join('');
  list.querySelectorAll('[data-ds-pick-path]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const isDir = btn.getAttribute('data-ds-pick-dir') === '1';
      const rel = btn.getAttribute('data-ds-pick-path') || '';
      if (isDir) {
        loadVaultPicker(rel);
      } else {
        const inp = document.getElementById('dsSourcePathInput');
        if (inp) inp.value = rel;
        inspectCurrentSource();
        toast(`Đã chọn nguồn: ${rel}`, 'info', 2000);
      }
    });
  });
}

async function uploadSelectedFiles(fileList) {
  const files = Array.from(fileList || []);
  if (!files.length) return;
  const st = document.getElementById('dsUploadStatus');
  if (st) st.textContent = `Đang tải lên ${files.length} tệp...`;

  const uploadedPaths = [];
  for (const file of files) {
    const b64 = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result || ''));
      reader.onerror = () => reject(new Error('Không đọc được tệp'));
      reader.readAsDataURL(file);
    });
    const { ok, data } = await api('/api/studio/upload', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ filename: file.name, content_base64: b64 }),
    });
    if (ok && data?.path) {
      uploadedPaths.push(data.path);
    } else {
      toast(data?.error || `Lỗi tải lên ${file.name}`, 'error');
    }
  }
  if (uploadedPaths.length) {
    const inp = document.getElementById('dsSourcePathInput');
    if (inp) inp.value = uploadedPaths[0];
    const batchBox = document.getElementById('dsBatchSourcesInput');
    if (batchBox && uploadedPaths.length > 1) {
      batchBox.value = (batchBox.value ? batchBox.value.trim() + '\n' : '') + uploadedPaths.join('\n');
    }
    if (st) st.textContent = `Đã tải lên ${uploadedPaths.length} tệp sẵn sàng số hóa.`;
    inspectCurrentSource();
    toast(`Đã tải lên ${uploadedPaths.length} tệp vào Xưởng Số Hóa.`, 'ok');
  }
}

async function inspectCurrentSource() {
  const src = (document.getElementById('dsSourcePathInput')?.value || '').trim();
  const badge = document.getElementById('dsDetectedKindBadge');
  if (!src) {
    if (badge) badge.textContent = 'Chưa chọn nguồn';
    return;
  }
  const { ok, data } = await api('/api/studio/inspect', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ source_path: src }),
  });
  if (ok && data?.detected_kind) {
    if (badge) badge.textContent = `Loại: ${data.detected_kind} · ${Math.max(1, Math.round((data.size_bytes || 0) / 1024))} KB`;
  } else if (badge) {
    badge.textContent = data?.error || 'Không tìm thấy nguồn';
  }
}

// ============================================================================
// 2. CHẠY QUY TRÌNH SỐ HÓA & XUẤT ĐA ĐỊNH DẠNG (SYNC / SSE BACKGROUND)
// ============================================================================
function collectPipelinePayload() {
  const fmtGrid = document.getElementById('dsFmtGrid');
  const formats = [];
  if (fmtGrid) {
    fmtGrid.querySelectorAll('input[type="checkbox"][data-ds-fmt]:checked').forEach((chk) => {
      formats.push(chk.getAttribute('data-ds-fmt'));
    });
  }
  return {
    source_path: (document.getElementById('dsSourcePathInput')?.value || '').trim(),
    output_dir: (document.getElementById('dsOutDirInput')?.value || '').trim(),
    title: (document.getElementById('dsTitleInput')?.value || '').trim(),
    mode: document.getElementById('dsModeSel')?.value || 'auto',
    engine: document.getElementById('dsEngineSel')?.value || 'auto',
    preset: document.getElementById('dsDocxPresetSel')?.value || 'academic_vn',
    theme: document.getElementById('dsPptxThemeSel')?.value || 'academic_navy',
    latex_template: document.getElementById('dsLatexTplSel')?.value || 'article_vn',
    watermark: (document.getElementById('dsWatermarkInput')?.value || '').trim(),
    header_text: (document.getElementById('dsHeaderInput')?.value || '').trim(),
    footer_text: (document.getElementById('dsFooterInput')?.value || '').trim(),
    auto_deskew: !!document.getElementById('dsOptDeskewChk')?.checked,
    hybrid_verify: !!document.getElementById('dsOptHybridChk')?.checked,
    extract_figures: !!document.getElementById('dsOptFiguresChk')?.checked,
    formats: formats.length ? formats : ['docx', 'pdf', 'md'],
  };
}

function setProgressUi(pct, msg) {
  const bar = document.getElementById('dsJobProgressBar');
  const fill = document.getElementById('dsJobProgressFill');
  const txt = document.getElementById('dsJobProgressText');
  if (bar) bar.classList.remove('hidden');
  if (fill) fill.style.width = `${Math.max(0, Math.min(100, Number(pct || 0)))}%`;
  if (txt) txt.textContent = msg || `${Math.round(pct)}%`;
}

function renderPipelineResult(res) {
  dsState.lastPipelineResult = res;
  if (res?.qa_report) dsState.lastQa = res.qa_report;
  const host = document.getElementById('dsPipelineResultHost');
  if (!host) return;
  if (!res) {
    host.innerHTML = '<div class="brain-muted-sm">Chưa có kết quả chạy quy trình.</div>';
    return;
  }
  const qa = res.qa_report || {};
  const outputs = res.outputs || {};
  const outRows = Object.entries(outputs)
    .map(
      ([fmt, path]) => `
      <div class="ds-out-row">
        <span class="ds-fmt-badge">${esc(fmt.toUpperCase())}</span>
        <span class="ds-out-path" title="${esc(path)}">${esc(path)}</span>
        <button type="button" class="btn secondary sm" data-ds-open-fs="${esc(path)}">Mở File Studio</button>
      </div>`
    )
    .join('');

  host.innerHTML = `
    <div class="ds-res-card">
      <div class="ds-res-head">
        <div>
          <strong>${esc(res.title || 'Tài liệu đã số hóa')}</strong>
          <div class="brain-muted-sm">Loại: ${esc(res.detected_kind || 'auto')} · ${esc(qa.word_count || 0)} từ · Điểm QA: <strong>${esc(qa.score ?? 100)}/100</strong></div>
        </div>
        <div class="row-actions">
          ${res.ir_json_path ? `<button type="button" class="btn secondary sm" data-ds-review-ir="${esc(res.ir_json_path)}">Hậu kiểm Side-by-Side</button>` : ''}
          ${res.ir_json_path ? `<button type="button" class="btn sm" data-ds-brain-ir="${esc(res.ir_json_path)}">Đẩy sang Second Brain</button>` : ''}
        </div>
      </div>
      <div class="ds-out-list">${outRows || '<div class="brain-muted-sm">Không có tệp đầu ra.</div>'}</div>
    </div>`;

  host.querySelectorAll('[data-ds-review-ir]').forEach((b) => {
    b.addEventListener('click', () => loadDocumentForReview(b.getAttribute('data-ds-review-ir') || ''));
  });
  host.querySelectorAll('[data-ds-brain-ir]').forEach((b) => {
    b.addEventListener('click', () => exportPathToSecondBrain(b.getAttribute('data-ds-brain-ir') || ''));
  });
  host.querySelectorAll('[data-ds-open-fs]').forEach((b) => {
    b.addEventListener('click', () => {
      const p = b.getAttribute('data-ds-open-fs') || '';
      if (globalThis.KASFileStudio && typeof globalThis.KASFileStudio.openFile === 'function') {
        globalThis.KASFileStudio.openFile({ path: p });
      } else {
        toast(`Đường dẫn đầu ra: ${p}`, 'info', 4000);
      }
    });
  });
}

async function runPipelineNow() {
  const payload = collectPipelinePayload();
  if (!payload.source_path) {
    toast('Vui lòng chọn tệp từ Kho KAS, kéo-thả tệp hoặc nhập đường dẫn nguồn.', 'warn');
    return;
  }
  setProgressUi(25, `Đang chạy quy trình số hóa cho ${payload.source_path}...`);
  const { ok, data } = await api('/api/studio/pipeline', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!ok || !data?.result) {
    setProgressUi(0, data?.error || 'Lỗi chạy quy trình.');
    toast(data?.error || 'Không thể chạy quy trình số hóa.', 'error');
    return;
  }
  setProgressUi(100, `Hoàn tất xuất ${Object.keys(data.result.outputs || {}).length} định dạng!`);
  renderPipelineResult(data.result);
  toast('Số hóa & xuất tài liệu thành công!', 'ok');
}

async function runPipelineBackground() {
  const payload = collectPipelinePayload();
  if (!payload.source_path) {
    toast('Vui lòng chọn tệp nguồn trước khi chạy nền.', 'warn');
    return;
  }
  setProgressUi(5, 'Đang đưa tác vụ vào hàng đợi nền SSE...');
  const { ok, data } = await api('/api/jobs/run', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ kind: 'studio-pipeline', title: `Studio: ${payload.title || payload.source_path}`, params: payload }),
  });
  if (!ok) {
    toast(data?.error || 'Không gửi được tác vụ nền.', 'error');
    return;
  }
  toast('Đã đẩy tác vụ số hóa vào nền — theo dõi tiến độ thời gian thực qua SSE!', 'ok');
}

async function exportPathToSecondBrain(sourcePath) {
  const src = sourcePath || (document.getElementById('dsSourcePathInput')?.value || '').trim();
  if (!src) {
    toast('Chưa có tệp nguồn để xuất sang Second Brain.', 'warn');
    return;
  }
  const { ok, data } = await api('/api/studio/export-brain', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ source_path: src, create_canvas: true, create_flashcards: true, register_in_db: true }),
  });
  if (!ok || !data?.ok) {
    toast(data?.error || 'Xuất sang Second Brain thất bại.', 'error');
    return;
  }
  const synced = data.db_sync?.registered ? ` (${data.db_sync.notes_upserted} ghi chú, ${data.db_sync.cards_upserted} thẻ FSRS)` : '';
  toast(`Đã xuất gói Second Brain & JSON Canvas${synced}!`, 'ok', 4200);
}

// ============================================================================
// 3. ĐỐI CHIẾU SIDE-BY-SIDE & VÒNG LẶP HẬU KIỂM HTR/OCR
// ============================================================================
async function loadDocumentForReview(pathStr) {
  const target = (pathStr || document.getElementById('dsReviewIrInput')?.value || '').trim();
  if (!target) {
    toast('Nhập đường dẫn tệp `.kasdoc.json` hoặc tài liệu cần hậu kiểm.', 'warn');
    return;
  }
  const inp = document.getElementById('dsReviewIrInput');
  if (inp) inp.value = target;
  setDsMode('review');

  const { ok, data } = await api('/api/studio/document?path=' + encodeURIComponent(target));
  if (!ok || !data?.doc) {
    toast(data?.error || 'Không tải được tài liệu hậu kiểm.', 'error');
    return;
  }
  dsState.reviewPath = data.path || target;
  dsState.reviewDoc = data.doc;
  dsState.reviewQueue = data.review_queue || [];
  dsState.lastQa = data.qa || null;
  dsState.editedBlocks.clear();

  const imgEl = document.getElementById('dsReviewSourceImg');
  const emptyEl = document.getElementById('dsReviewSourceEmpty');
  if (data.source_is_image && data.source_image_path) {
    const prev = await api('/api/studio/preview-image?path=' + encodeURIComponent(data.source_image_path));
    if (prev.ok && prev.data?.data_uri && imgEl && emptyEl) {
      imgEl.src = prev.data.data_uri;
      imgEl.style.transform = `scale(${dsState.reviewZoom})`;
      imgEl.classList.remove('hidden');
      emptyEl.classList.add('hidden');
    }
  } else if (imgEl && emptyEl) {
    imgEl.classList.add('hidden');
    emptyEl.classList.remove('hidden');
    emptyEl.textContent = `Nguồn: ${data.doc.metadata?.source_path || target} (không phải tệp ảnh đơn).`;
  }
  renderReviewBlocks();
}

function renderReviewBlocks() {
  const host = document.getElementById('dsReviewBlocksList');
  const statsBadge = document.getElementById('dsReviewStatsBadge');
  if (!host || !dsState.reviewDoc) return;
  const filterMode = document.getElementById('dsReviewFilterSel')?.value || 'all';
  const blocks = dsState.reviewDoc.blocks || [];
  const needSet = new Set((dsState.reviewQueue || []).map((q) => Number(q.block_index)));

  if (statsBadge) {
    statsBadge.textContent = `${blocks.length} khối · ${needSet.size} mục cần hậu kiểm`;
  }

  const rows = [];
  blocks.forEach((blk, idx) => {
    const isNeed = needSet.has(idx) || !!blk.needs_review;
    if (filterMode === 'needs_review' && !isNeed) return;
    const curVal = dsState.editedBlocks.has(idx) ? dsState.editedBlocks.get(idx) : blk.text || '';
    const conf = Math.round(Number(blk.confidence_avg ?? 100));
    const confCls = conf >= 85 ? 'is-high' : conf >= 65 ? 'is-mid' : 'is-low';
    rows.push(`
      <div class="ds-rev-item ${isNeed ? 'needs-review' : ''}">
        <div class="ds-rev-meta">
          <span class="ds-fmt-badge">#${idx + 1} · ${esc(blk.block_type || 'paragraph')}</span>
          <span class="ds-conf-pill ${confCls}">Độ tin cậy ${conf}%</span>
          ${blk.review_reason ? `<span class="brain-muted-sm">${esc(blk.review_reason)}</span>` : ''}
        </div>
        <textarea class="ds-rev-ta" rows="2" data-ds-blk-idx="${idx}">${esc(curVal)}</textarea>
      </div>`);
  });

  host.innerHTML = rows.length
    ? rows.join('')
    : '<div class="brain-muted-sm" style="padding:12px;">Không có khối nào cần rà soát theo bộ lọc hiện tại.</div>';

  host.querySelectorAll('.ds-rev-ta').forEach((ta) => {
    ta.addEventListener('input', () => {
      const idx = Number(ta.getAttribute('data-ds-blk-idx'));
      dsState.editedBlocks.set(idx, ta.value);
    });
  });
}

async function applyReviewEdits() {
  if (!dsState.reviewPath) {
    toast('Chưa mở tài liệu nào để lưu hậu kiểm.', 'warn');
    return;
  }
  const corrections = [];
  dsState.editedBlocks.forEach((txt, idx) => {
    corrections.push({ block_index: idx, text: txt, resolved: true });
  });
  if (!corrections.length) {
    toast('Bạn chưa sửa khối nội dung nào.', 'info');
    return;
  }
  const reFmt = document.getElementById('dsReviewReexportSel')?.value || '';
  const { ok, data } = await api('/api/studio/review/apply', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      ir_path: dsState.reviewPath,
      corrections,
      learn_lexicon: !!document.getElementById('dsReviewLearnChk')?.checked,
      reexport_formats: reFmt ? [reFmt] : [],
    }),
  });
  const st = document.getElementById('dsReviewApplyStatus');
  if (!ok || !data?.ok) {
    toast(data?.error || 'Không thể lưu chỉnh sửa hậu kiểm.', 'error');
    return;
  }
  dsState.lastQa = data.qa || dsState.lastQa;
  if (st) {
    st.textContent = `Đã sửa ${data.review?.applied || 0} khối · Học ${data.review?.lexicon_learned || 0} quy tắc mới · Còn ${data.review?.remaining_review_items || 0} mục rà soát.`;
  }
  toast('Đã lưu chỉnh sửa hậu kiểm & cập nhật Từ điển cá nhân!', 'ok');
  await loadDocumentForReview(data.ir_json_path || dsState.reviewPath);
}

// ============================================================================
// 4. QUẢN LÝ DỰ ÁN HÀNG LOẠT & SÁCH CUỐN CHIẾU (CHECKPOINT / RESUME)
// ============================================================================
async function loadProjects() {
  const { ok, data } = await api('/api/studio/projects');
  if (!ok) return;
  dsState.projects = data.projects || [];
  renderProjectsList();
}

function renderProjectsList() {
  const host = document.getElementById('dsBatchProjectsList');
  if (!host) return;
  if (!dsState.projects.length) {
    host.innerHTML = '<div class="brain-muted-sm" style="padding:10px;">Chưa có dự án số hóa hàng loạt hoặc cuốn chiếu nào.</div>';
    return;
  }
  host.innerHTML = dsState.projects
    .map((p) => {
      const prog = p.progress || {};
      const active = p.project_id === dsState.activeProjectId;
      return `
        <div class="ds-proj-card ${active ? 'active' : ''}" data-ds-proj-select="${esc(p.project_id)}">
          <div class="ds-proj-head">
            <strong>${esc(p.name)}</strong>
            <span class="ds-fmt-badge">${esc(p.project_type === 'rolling_book' ? 'CUỐN CHIẾU' : 'HÀNG LOẠT')}</span>
          </div>
          <div class="brain-muted-sm">${esc(prog.completed || 0)}/${esc(prog.total || 0)} mục (${esc(prog.percent || 0)}%) · Trạng thái: ${esc(p.status)}</div>
          <div class="ds-mini-bar"><div class="ds-mini-bar-fill" style="width:${Number(prog.percent || 0)}%"></div></div>
          <div class="row-actions" style="margin-top:6px;">
            <button type="button" class="btn sm" data-ds-proj-run="${esc(p.project_id)}">Chạy / Tiếp tục</button>
            <button type="button" class="btn secondary sm" data-ds-proj-merge="${esc(p.project_id)}">Hợp nhất</button>
            <button type="button" class="btn secondary sm" data-ds-proj-del="${esc(p.project_id)}">Xóa</button>
          </div>
        </div>`;
    })
    .join('');

  host.querySelectorAll('[data-ds-proj-select]').forEach((el) => {
    el.addEventListener('click', (ev) => {
      if (ev.target.closest('button')) return;
      dsState.activeProjectId = el.getAttribute('data-ds-proj-select') || '';
      renderProjectsList();
      renderActiveProjectDetail();
    });
  });
  host.querySelectorAll('[data-ds-proj-run]').forEach((b) => {
    b.addEventListener('click', () => runProjectAction(b.getAttribute('data-ds-proj-run') || ''));
  });
  host.querySelectorAll('[data-ds-proj-merge]').forEach((b) => {
    b.addEventListener('click', () => mergeProjectAction(b.getAttribute('data-ds-proj-merge') || ''));
  });
  host.querySelectorAll('[data-ds-proj-del]').forEach((b) => {
    b.addEventListener('click', () => deleteProjectAction(b.getAttribute('data-ds-proj-del') || ''));
  });
  renderActiveProjectDetail();
}

function renderActiveProjectDetail() {
  const host = document.getElementById('dsBatchDetailHost');
  if (!host) return;
  const proj = dsState.projects.find((p) => p.project_id === dsState.activeProjectId) || dsState.projects[0];
  if (!proj) {
    host.innerHTML = '<div class="brain-muted-sm">Chọn một dự án để xem chi tiết từng đơn vị checkpoint.</div>';
    return;
  }
  const rows = (proj.items || [])
    .map(
      (it) => `
      <tr>
        <td>${esc(it.item_id)}</td>
        <td>${esc(it.title)}</td>
        <td>${esc(it.page_to ? `tr.${it.page_from}–${it.page_to}` : it.kind)}</td>
        <td><span class="ds-fmt-badge">${esc(it.status)}</span></td>
        <td>${esc(it.word_count || 0)} từ · QA ${esc(it.qa_score || 0)}</td>
        <td>${it.ir_json_path ? `<button type="button" class="btn secondary sm" data-ds-item-rev="${esc(it.ir_json_path)}">Hậu kiểm</button>` : '—'}</td>
      </tr>`
    )
    .join('');
  host.innerHTML = `
    <div class="ds-res-card">
      <strong>Chi tiết dự án: ${esc(proj.name)}</strong>
      <div class="brain-muted-sm" style="margin-bottom:8px;">ID: <code>${esc(proj.project_id)}</code> · Định dạng: ${esc((proj.formats || []).join(', '))}</div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Đơn vị</th><th>Tiêu đề</th><th>Phạm vi</th><th>Trạng thái</th><th>Kết quả</th><th>Hành động</th></tr></thead>
          <tbody>${rows}</tbody>
        </table>
      </div>
    </div>`;
  host.querySelectorAll('[data-ds-item-rev]').forEach((b) => {
    b.addEventListener('click', () => loadDocumentForReview(b.getAttribute('data-ds-item-rev') || ''));
  });
}

async function createBatchOrBookProject() {
  const kind = document.getElementById('dsBatchTypeSel')?.value || 'batch';
  const name = (document.getElementById('dsBatchNameInput')?.value || '').trim() || 'Dự án Số hóa KAS';
  const rawSources = (document.getElementById('dsBatchSourcesInput')?.value || '').trim();
  const formats = (document.getElementById('dsBatchFormatsInput')?.value || 'docx,pdf,epub,md').trim();
  const maxPages = Number(document.getElementById('dsBatchMaxPagesInput')?.value || '50');
  if (!rawSources) {
    toast('Nhập ít nhất một đường dẫn tệp hoặc thư mục nguồn.', 'warn');
    return;
  }
  const body =
    kind === 'rolling_book'
      ? { action: 'create_book', name, source_path: rawSources.split('\n')[0].trim(), max_pages_per_unit: maxPages, formats }
      : { action: 'create_batch', name, sources: rawSources, formats };
  const { ok, data } = await api('/api/studio/projects', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!ok || !data?.project) {
    toast(data?.error || 'Không tạo được dự án.', 'error');
    return;
  }
  dsState.activeProjectId = data.project.project_id;
  toast(`Đã tạo dự án "${data.project.name}" (${(data.project.items || []).length} đơn vị)!`, 'ok');
  await loadProjects();
}

async function runProjectAction(projectId) {
  const { ok, data } = await api('/api/studio/projects/run', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ project_id: projectId, resume: true, background: true }),
  });
  if (!ok) {
    toast(data?.error || 'Lỗi chạy dự án.', 'error');
    return;
  }
  toast('Đã khởi chạy dự án từ checkpoint qua hàng đợi SSE!', 'ok');
  setTimeout(loadProjects, 1200);
}

async function mergeProjectAction(projectId) {
  const { ok, data } = await api('/api/studio/projects', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ action: 'merge_outputs', project_id: projectId }),
  });
  if (!ok) {
    toast(data?.error || 'Hợp nhất dự án thất bại.', 'error');
    return;
  }
  toast(`Đã hợp nhất ${data.merged?.merged_units || 0} đơn vị thành bản hoàn chỉnh!`, 'ok');
  await loadProjects();
}

async function deleteProjectAction(projectId) {
  const { ok } = await api('/api/studio/projects', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ action: 'delete', project_id: projectId }),
  });
  if (ok) {
    toast('Đã xóa dự án khỏi danh sách.', 'info');
    await loadProjects();
  }
}

// ============================================================================
// 5. KIỂM ĐỊNH QA & TỪ ĐIỂN SỬA LỖI CÁ NHÂN (PERSONAL LEXICON)
// ============================================================================
function renderQaPanel() {
  const ring = document.getElementById('dsQaScoreRing');
  const sum = document.getElementById('dsQaSummaryHost');
  const warns = document.getElementById('dsQaWarningsList');
  const qa = dsState.lastQa;
  if (!qa) {
    if (ring) ring.textContent = '—';
    if (sum) sum.innerHTML = '<div class="brain-muted-sm">Chạy một quy trình số hóa hoặc mở tài liệu hậu kiểm để xem bảng điểm QA.</div>';
    if (warns) warns.innerHTML = '';
    return;
  }
  if (ring) ring.textContent = `${Math.round(Number(qa.score || 0))}/100`;
  if (sum) {
    sum.innerHTML = `
      <div class="ds-qa-metrics">
        <div><span>Trạng thái</span><strong>${qa.passed ? 'ĐẠT CHUẨN' : 'CẦN RÀ SOÁT'}</strong></div>
        <div><span>Số từ</span><strong>${esc(qa.word_count || 0)}</strong></div>
        <div><span>Tỷ lệ dấu TV</span><strong>${Math.round(Number(qa.vietnamese_diacritic_ratio || 0) * 100)}%</strong></div>
        <div><span>Cần hậu kiểm</span><strong>${esc(qa.needs_review_count || 0)}</strong></div>
        <div><span>Sửa chính tả</span><strong>${esc(qa.orthographic_fixes || 0)}</strong></div>
      </div>`;
  }
  if (warns) {
    const wList = qa.warnings || [];
    warns.innerHTML = wList.length
      ? wList.map((w) => `<div class="ds-warn-item">${esc(w)}</div>`).join('')
      : '<div class="brain-muted-sm">Không có cảnh báo chất lượng nào.</div>';
  }
}

async function loadLexicon() {
  const { ok, data } = await api('/api/studio/lexicon');
  if (!ok || !data?.lexicon) return;
  dsState.lexicon = data.lexicon;
  renderLexicon();
}

function renderLexicon() {
  const host = document.getElementById('dsLexList');
  if (!host || !dsState.lexicon) return;
  const rules = Object.entries(dsState.lexicon.rules || {});
  const rxRules = dsState.lexicon.regex_rules || [];
  const rows = [];
  for (const [wrong, right] of rules) {
    rows.push(`
      <div class="ds-lex-row">
        <code>${esc(wrong)}</code><span>→</span><strong>${esc(right)}</strong>
        <button type="button" class="btn secondary sm" data-ds-lex-del="${esc(wrong)}" data-ds-lex-rx="0">Xóa</button>
      </div>`);
  }
  for (const r of rxRules) {
    rows.push(`
      <div class="ds-lex-row">
        <code>/${esc(r.pattern)}/</code><span>→</span><strong>${esc(r.replacement)}</strong>
        <button type="button" class="btn secondary sm" data-ds-lex-del="${esc(r.pattern)}" data-ds-lex-rx="1">Xóa</button>
      </div>`);
  }
  host.innerHTML = rows.length
    ? rows.join('')
    : '<div class="brain-muted-sm" style="padding:8px;">Từ điển cá nhân đang trống. Hệ thống sẽ tự động học khi bạn sửa hậu kiểm HTR/OCR!</div>';

  host.querySelectorAll('[data-ds-lex-del]').forEach((b) => {
    b.addEventListener('click', async () => {
      await api('/api/studio/lexicon', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          action: 'remove',
          wrong: b.getAttribute('data-ds-lex-del') || '',
          is_regex: b.getAttribute('data-ds-lex-rx') === '1',
        }),
      });
      await loadLexicon();
    });
  });
}

async function addLexiconRule() {
  const wrong = (document.getElementById('dsLexWrongInput')?.value || '').trim();
  const right = (document.getElementById('dsLexRightInput')?.value || '').trim();
  const isRx = !!document.getElementById('dsLexRegexChk')?.checked;
  if (!wrong || !right) {
    toast('Nhập đầy đủ từ sai và từ chuẩn hóa.', 'warn');
    return;
  }
  const { ok, data } = await api('/api/studio/lexicon', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ action: 'add', wrong, right, is_regex: isRx }),
  });
  if (!ok) {
    toast(data?.error || 'Không thêm được quy tắc.', 'error');
    return;
  }
  document.getElementById('dsLexWrongInput').value = '';
  document.getElementById('dsLexRightInput').value = '';
  toast('Đã thêm quy tắc vào Từ điển cá nhân!', 'ok');
  await loadLexicon();
}

// ============================================================================
// 6. KHỞI TẠO SỰ KIỆN & KẾT NỐI SSE REALTIME
// ============================================================================
function bindEvents() {
  document.getElementById('dsRefreshAllBtn')?.addEventListener('click', () => {
    loadEngines();
    loadVaultPicker(dsState.vaultPath);
    loadProjects();
    loadLexicon();
  });
  document.getElementById('dsModeBtnPipeline')?.addEventListener('click', () => setDsMode('pipeline'));
  document.getElementById('dsModeBtnReview')?.addEventListener('click', () => setDsMode('review'));
  document.getElementById('dsModeBtnBatch')?.addEventListener('click', () => setDsMode('batch'));
  document.getElementById('dsModeBtnQa')?.addEventListener('click', () => setDsMode('qa'));

  document.getElementById('dsInspectBtn')?.addEventListener('click', inspectCurrentSource);
  document.getElementById('dsVaultRefreshBtn')?.addEventListener('click', () => loadVaultPicker(dsState.vaultPath));
  document.getElementById('dsVaultSearchInput')?.addEventListener('input', renderVaultPicker);

  const dropZone = document.getElementById('dsDropZone');
  const fileInp = document.getElementById('dsFileInput');
  if (dropZone && fileInp) {
    dropZone.addEventListener('click', () => fileInp.click());
    fileInp.addEventListener('change', () => uploadSelectedFiles(fileInp.files));
    dropZone.addEventListener('dragover', (e) => {
      e.preventDefault();
      dropZone.classList.add('is-dragover');
    });
    dropZone.addEventListener('dragleave', () => dropZone.classList.remove('is-dragover'));
    dropZone.addEventListener('drop', (e) => {
      e.preventDefault();
      dropZone.classList.remove('is-dragover');
      if (e.dataTransfer?.files?.length) uploadSelectedFiles(e.dataTransfer.files);
    });
  }

  document.getElementById('dsRunPipelineBtn')?.addEventListener('click', runPipelineNow);
  document.getElementById('dsRunBackgroundBtn')?.addEventListener('click', runPipelineBackground);
  document.getElementById('dsExportBrainBtn')?.addEventListener('click', () => exportPathToSecondBrain(''));

  document.getElementById('dsReviewLoadBtn')?.addEventListener('click', () => loadDocumentForReview(''));
  document.getElementById('dsReviewFilterSel')?.addEventListener('change', renderReviewBlocks);
  document.getElementById('dsReviewApplyBtn')?.addEventListener('click', applyReviewEdits);
  document.getElementById('dsReviewZoomInBtn')?.addEventListener('click', () => {
    dsState.reviewZoom = Math.min(2.5, +(dsState.reviewZoom + 0.2).toFixed(2));
    const img = document.getElementById('dsReviewSourceImg');
    if (img) img.style.transform = `scale(${dsState.reviewZoom})`;
  });
  document.getElementById('dsReviewZoomOutBtn')?.addEventListener('click', () => {
    dsState.reviewZoom = Math.max(0.5, +(dsState.reviewZoom - 0.2).toFixed(2));
    const img = document.getElementById('dsReviewSourceImg');
    if (img) img.style.transform = `scale(${dsState.reviewZoom})`;
  });

  document.getElementById('dsBatchCreateBtn')?.addEventListener('click', createBatchOrBookProject);
  document.getElementById('dsLexAddBtn')?.addEventListener('click', addLexiconRule);

  // Theo dõi SSE JobQueue thời gian thực cho studio-pipeline và studio-batch
  if (globalThis.KASEvents && typeof globalThis.KASEvents.onJobUpdate === 'function') {
    globalThis.KASEvents.onJobUpdate((job) => {
      if (!job || (job.kind !== 'studio-pipeline' && job.kind !== 'studio-batch')) return;
      setProgressUi(job.progress || 0, `${job.title || job.kind}: ${job.message || job.status} (${Math.round(job.progress || 0)}%)`);
      if (job.status === 'done') {
        if (job.kind === 'studio-pipeline' && job.result) renderPipelineResult(job.result);
        if (job.kind === 'studio-batch') loadProjects();
      }
    });
  }
}

export function initDigitizerStudioUi() {
  if (dsState.mounted) return;
  if (!document.getElementById('tab-studio')) return;
  dsState.mounted = true;
  bindEvents();
  globalThis.KASDigitizerStudio = {
    onOpen: () => {
      loadEngines();
      loadVaultPicker(dsState.vaultPath);
      if (dsState.mode === 'batch') loadProjects();
      if (dsState.mode === 'qa') loadLexicon();
    },
    loadDocumentForReview,
    refreshProjects: loadProjects,
  };
}
