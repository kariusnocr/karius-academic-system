// KAS v2.7.0 — Second Brain Complete Studio:
// 1. Knowledge Canvas không gian (chuẩn Obsidian JSON Canvas 1.0, kéo-thả thẻ, vẽ mũi tên, xuất/nhập .canvas)
// 2. Ôn tập ngắt quãng FSRS v4.5 (Flashcards tự động từ Ghi chú & Highlight, 4 mức đánh giá kèm dự báo khoảng cách)
// 3. KAS Dataview (TABLE / LIST / TASK tương tác) + Hàng đợi xử lý Inbox + GraphRAG 2-hop & Kiểm toán Lỗ hổng Tri thức

const esc = (s) =>
  String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

function toast(msg, type = 'info') {
  if (typeof globalThis.showToast === 'function') globalThis.showToast(msg, type);
}

async function api(url, opts) {
  if (typeof globalThis.apiFetch === 'function') return globalThis.apiFetch(url, opts);
  const r = await fetch(url, opts);
  const data = await r.json().catch(() => ({}));
  return { ok: r.ok, status: r.status, data };
}

function downloadBlob(filename, content, mime = 'application/json;charset=utf-8') {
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

const proState = {
  mounted: false,
  // Canvas state
  boards: [],
  activeBoard: null,
  canvasCam: { x: 0, y: 0, zoom: 0.9 },
  connectFromNodeId: '',
  selectedCardId: '',
  // FSRS state
  dueCards: [],
  dueIdx: 0,
  cardFlipped: false,
  // Dataview & Inbox
  dvPresets: [],
  inboxMocs: [],
};

const CANVAS_COLORS = {
  '1': '#ef4444',
  '2': '#f97316',
  '3': '#f59e0b',
  '4': '#10b981',
  '5': '#0ea5e9',
  '6': '#14b8a6',
};

// ============================================================================
// 1. SPATIAL KNOWLEDGE CANVAS (JSON CANVAS 1.0)
// ============================================================================
async function refreshCanvasBoards(selectId = '') {
  const { ok, data } = await api('/api/brain/canvases');
  if (!ok || !data?.boards) return;
  proState.boards = data.boards;
  const sel = document.getElementById('brainCanvasSelect');
  if (sel) {
    sel.innerHTML =
      '<option value="">— Chọn bảng Canvas —</option>' +
      proState.boards.map((b) => `<option value="${esc(b.canvas_id)}">${esc(b.title)} (${b.node_count} thẻ)</option>`).join('');
  }
  const targetId = selectId || proState.activeBoard?.canvas_id || proState.boards[0]?.canvas_id || '';
  if (targetId) {
    const found = proState.boards.find((b) => b.canvas_id === targetId);
    if (found) {
      proState.activeBoard = structuredClone(found);
      if (sel) sel.value = found.canvas_id;
      const tInp = document.getElementById('brainCanvasTitle');
      if (tInp) tInp.value = found.title || '';
      renderCanvasBoard();
      return;
    }
  }
  if (!proState.activeBoard) {
    proState.activeBoard = {
      canvas_id: '',
      title: 'Bảng Tư Duy Không Gian',
      nodes: [
        { id: 'cn_welcome', type: 'text', x: -130, y: -60, width: 280, height: 120, color: '5', text: '**Chào mừng tới KAS Knowledge Canvas**\n\nKéo-thả thẻ, nhấn "+ Thẻ" hoặc "Tạo từ Đồ thị" để sắp xếp ý tưởng chuẩn Obsidian `.canvas`!' },
      ],
      edges: [],
      viewport: { x: 0, y: 0, zoom: 0.92 },
    };
  }
  renderCanvasBoard();
}

function renderCanvasBoard() {
  const world = document.getElementById('brainCanvasWorld');
  const svg = document.getElementById('brainCanvasEdges');
  const stage = document.getElementById('brainCanvasStage');
  if (!world || !svg || !stage || !proState.activeBoard) return;

  const rect = stage.getBoundingClientRect();
  const cx = Math.max(240, rect.width || 640) / 2;
  const cy = Math.max(180, rect.height || 420) / 2;
  const cam = proState.canvasCam;
  world.style.transform = `translate(${cx + cam.x}px, ${cy + cam.y}px) scale(${cam.zoom})`;

  const nodes = proState.activeBoard.nodes || [];
  const edges = proState.activeBoard.edges || [];
  const nodeById = new Map(nodes.map((n) => [n.id, n]));

  // Vẽ mũi tên SVG giữa các thẻ
  svg.innerHTML =
    `<defs><marker id="kasCanvasArrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M 0 1 L 10 5 L 0 9 z" fill="var(--accent)"></path></marker></defs>` +
    edges
      .map((e) => {
        const a = nodeById.get(e.fromNode);
        const b = nodeById.get(e.toNode);
        if (!a || !b) return '';
        const x1 = Number(a.x) + Number(a.width || 240) / 2;
        const y1 = Number(a.y) + Number(a.height || 120) / 2;
        const x2 = Number(b.x) + Number(b.width || 240) / 2;
        const y2 = Number(b.y) + Number(b.height || 120) / 2;
        const mx = (x1 + x2) / 2;
        const my = (y1 + y2) / 2;
        const lbl = e.label ? `<text x="${mx}" y="${my - 6}" text-anchor="middle" fill="var(--muted)" font-size="11">${esc(e.label)}</text>` : '';
        return `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="var(--accent)" stroke-width="2" stroke-opacity="0.7" marker-end="url(#kasCanvasArrow)" />${lbl}`;
      })
      .join('');

  // Render các thẻ không gian
  const cardsHost = document.getElementById('brainCanvasCards');
  if (!cardsHost) return;
  cardsHost.innerHTML = nodes
    .map((n) => {
      const accent = CANVAS_COLORS[String(n.color || '5')] || (String(n.color || '').startsWith('#') ? n.color : '#0ea5e9');
      const isGroup = n.type === 'group';
      const isConn = proState.connectFromNodeId === n.id;
      const isSel = proState.selectedCardId === n.id;
      const content = isGroup
        ? `<div class="canvas-group-label">${esc(n.label || 'Nhóm chủ đề')}</div>`
        : n.type === 'file'
          ? `<div class="canvas-card-badge">TÀI LIỆU</div><div class="canvas-card-file">${esc(n.title || n.file || '')}</div><div class="brain-muted-sm">${esc(n.file || '')}</div>`
          : `<textarea class="canvas-card-textarea" data-card-edit="${esc(n.id)}">${esc(n.text || '')}</textarea>`;
      return `
        <div class="canvas-card ${isGroup ? 'is-group' : ''} ${isConn ? 'is-connecting' : ''} ${isSel ? 'is-selected' : ''}"
             data-card-id="${esc(n.id)}"
             style="left:${n.x}px;top:${n.y}px;width:${n.width || 250}px;height:${n.height || 125}px;--card-accent:${esc(accent)};">
          <div class="canvas-card-handle" data-card-drag="${esc(n.id)}">
            <span>${isGroup ? 'Nhóm' : n.type === 'file' ? 'Tệp kho' : 'Thẻ tri thức'}</span>
            <div class="canvas-card-acts">
              <button type="button" data-card-connect="${esc(n.id)}" title="Nối mũi tên sang thẻ khác">↗</button>
              <button type="button" data-card-del="${esc(n.id)}" title="Xóa thẻ">×</button>
            </div>
          </div>
          <div class="canvas-card-body">${content}</div>
        </div>`;
    })
    .join('');

  // Gắn sự kiện kéo-thả thẻ, sửa văn bản, nối cạnh & xóa thẻ
  cardsHost.querySelectorAll('[data-card-drag]').forEach((handle) => {
    handle.addEventListener('mousedown', (ev) => {
      if (ev.target.closest('button')) return;
      ev.stopPropagation();
      const cid = handle.getAttribute('data-card-drag');
      const card = nodeById.get(cid);
      if (!card) return;
      proState.selectedCardId = cid;
      const startX = ev.clientX;
      const startY = ev.clientY;
      const origX = Number(card.x);
      const origY = Number(card.y);
      const onMove = (mv) => {
        card.x = Math.round(origX + (mv.clientX - startX) / proState.canvasCam.zoom);
        card.y = Math.round(origY + (mv.clientY - startY) / proState.canvasCam.zoom);
        renderCanvasBoard();
      };
      const onUp = () => {
        window.removeEventListener('mousemove', onMove);
        window.removeEventListener('mouseup', onUp);
      };
      window.addEventListener('mousemove', onMove);
      window.addEventListener('mouseup', onUp);
    });
  });

  cardsHost.querySelectorAll('[data-card-edit]').forEach((ta) => {
    ta.addEventListener('input', () => {
      const card = nodeById.get(ta.getAttribute('data-card-edit'));
      if (card) card.text = ta.value;
    });
  });

  cardsHost.querySelectorAll('[data-card-connect]').forEach((btn) => {
    btn.addEventListener('click', (ev) => {
      ev.stopPropagation();
      const cid = btn.getAttribute('data-card-connect');
      if (!proState.connectFromNodeId) {
        proState.connectFromNodeId = cid;
        toast('Đã chọn thẻ nguồn — hãy nhấn nút ↗ trên thẻ đích để nối mũi tên!', 'info', 2600);
        renderCanvasBoard();
        return;
      }
      if (proState.connectFromNodeId === cid) {
        proState.connectFromNodeId = '';
        renderCanvasBoard();
        return;
      }
      const rel = document.getElementById('brainCanvasEdgeRel')?.value || 'related';
      proState.activeBoard.edges = proState.activeBoard.edges || [];
      proState.activeBoard.edges.push({
        id: 'ce_' + Date.now(),
        fromNode: proState.connectFromNodeId,
        toNode: cid,
        fromSide: 'right',
        toSide: 'left',
        label: rel,
      });
      proState.connectFromNodeId = '';
      toast(`Đã nối thẻ với quan hệ "${rel}"!`, 'ok');
      renderCanvasBoard();
    });
  });

  cardsHost.querySelectorAll('[data-card-del]').forEach((btn) => {
    btn.addEventListener('click', (ev) => {
      ev.stopPropagation();
      const cid = btn.getAttribute('data-card-del');
      proState.activeBoard.nodes = (proState.activeBoard.nodes || []).filter((n) => n.id !== cid);
      proState.activeBoard.edges = (proState.activeBoard.edges || []).filter((e) => e.fromNode !== cid && e.toNode !== cid);
      renderCanvasBoard();
    });
  });
}

function bindCanvasEvents() {
  const stage = document.getElementById('brainCanvasStage');
  if (stage) {
    stage.addEventListener('mousedown', (ev) => {
      if (ev.target.closest('.canvas-card')) return;
      const sx = ev.clientX;
      const sy = ev.clientY;
      const ox = proState.canvasCam.x;
      const oy = proState.canvasCam.y;
      const onMove = (mv) => {
        proState.canvasCam.x = ox + (mv.clientX - sx);
        proState.canvasCam.y = oy + (mv.clientY - sy);
        renderCanvasBoard();
      };
      const onUp = () => {
        window.removeEventListener('mousemove', onMove);
        window.removeEventListener('mouseup', onUp);
      };
      window.addEventListener('mousemove', onMove);
      window.addEventListener('mouseup', onUp);
    });
    stage.addEventListener(
      'wheel',
      (ev) => {
        ev.preventDefault();
        const factor = ev.deltaY < 0 ? 1.1 : 0.9;
        proState.canvasCam.zoom = Math.max(0.3, Math.min(2.0, proState.canvasCam.zoom * factor));
        renderCanvasBoard();
      },
      { passive: false }
    );
  }

  document.getElementById('brainCanvasSelect')?.addEventListener('change', (ev) => {
    const cid = ev.target.value;
    if (cid) refreshCanvasBoards(cid);
  });

  document.getElementById('brainCanvasAddCardBtn')?.addEventListener('click', () => {
    if (!proState.activeBoard) return;
    const count = (proState.activeBoard.nodes || []).length;
    proState.activeBoard.nodes.push({
      id: 'cn_' + Date.now(),
      type: 'text',
      x: ((count % 4) - 1.5) * 140,
      y: (Math.floor(count / 4) - 0.5) * 90,
      width: 260,
      height: 130,
      color: '5',
      text: 'Ý tưởng mới — hỗ trợ [[Wikilinks]]...',
    });
    renderCanvasBoard();
  });

  document.getElementById('brainCanvasAddGroupBtn')?.addEventListener('click', () => {
    if (!proState.activeBoard) return;
    proState.activeBoard.nodes.unshift({
      id: 'cg_' + Date.now(),
      type: 'group',
      x: -240,
      y: -150,
      width: 480,
      height: 300,
      color: '3',
      label: 'Nhóm Chủ Đề Nghiên Cứu',
    });
    renderCanvasBoard();
  });

  document.getElementById('brainCanvasFromGraphBtn')?.addEventListener('click', async () => {
    const title = (document.getElementById('brainCanvasTitle')?.value || '').trim() || 'Canvas từ Mạng Tri Thức';
    const { ok, data } = await api('/api/brain/canvases/from-graph', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title, max_nodes: 24 }),
    });
    if (ok && data?.board) {
      toast(`Đã dựng Canvas "${data.board.title}" (${data.board.node_count} thẻ · ${data.board.edge_count} cạnh)!`, 'ok');
      await refreshCanvasBoards(data.board.canvas_id);
    }
  });

  document.getElementById('brainCanvasSaveBtn')?.addEventListener('click', async () => {
    if (!proState.activeBoard) return;
    const title = (document.getElementById('brainCanvasTitle')?.value || '').trim() || proState.activeBoard.title || 'Bảng Tư Duy';
    const { ok, data } = await api('/api/brain/canvases', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        canvas_id: proState.activeBoard.canvas_id || '',
        title,
        nodes: proState.activeBoard.nodes || [],
        edges: proState.activeBoard.edges || [],
        viewport: proState.canvasCam,
      }),
    });
    if (ok && data?.board) {
      toast(`Đã lưu Knowledge Canvas "${data.board.title}"`, 'ok');
      await refreshCanvasBoards(data.board.canvas_id);
    }
  });

  document.getElementById('brainCanvasExportBtn')?.addEventListener('click', async () => {
    if (!proState.activeBoard?.canvas_id) {
      toast('Hãy nhấn "Lưu bảng" trước khi xuất tệp .canvas chuẩn Obsidian.', 'warn');
      return;
    }
    const { ok, data } = await api(`/api/brain/canvases/${encodeURIComponent(proState.activeBoard.canvas_id)}/export`);
    if (ok && data?.raw_json) {
      downloadBlob(data.filename || 'kas_board.canvas', data.raw_json);
      toast(`Đã xuất tệp ${data.filename} chuẩn JSON Canvas 1.0!`, 'ok');
    }
  });

  document.getElementById('brainCanvasImportFile')?.addEventListener('change', async (ev) => {
    const file = ev.target.files?.[0];
    ev.target.value = '';
    if (!file) return;
    try {
      const parsed = JSON.parse(await file.text());
      const { ok, data } = await api('/api/brain/canvases/import', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ title: file.name.replace(/\.canvas$/i, ''), json_canvas: parsed }),
      });
      if (ok && data?.board) {
        toast(`Đã nhập Obsidian Canvas "${data.board.title}"!`, 'ok');
        await refreshCanvasBoards(data.board.canvas_id);
      }
    } catch (_e) {
      toast('Tệp .canvas không đúng định dạng JSON Canvas 1.0.', 'err');
    }
  });
}

// ============================================================================
// 2. ÔN TẬP NGẮT QUÃNG FSRS v4.5 (SPACED REPETITION STUDIO)
// ============================================================================
async function refreshFsrsStudio() {
  const deck = document.getElementById('brainFsrsDeckSel')?.value || '';
  const [stRes, dueRes] = await Promise.all([
    api('/api/brain/cards/stats'),
    api(`/api/brain/cards/due?deck=${encodeURIComponent(deck)}&limit=30`),
  ]);
  if (stRes.ok && stRes.data?.ok) {
    const s = stRes.data;
    const kpi = document.getElementById('brainFsrsKpis');
    if (kpi) {
      kpi.innerHTML = `
        <div class="brain-fsrs-kpi"><strong>${s.due_now}</strong><span>Đến hạn</span></div>
        <div class="brain-fsrs-kpi"><strong>${s.total_cards}</strong><span>Tổng thẻ</span></div>
        <div class="brain-fsrs-kpi"><strong>${s.retention_rate}%</strong><span>Độ bền nhớ</span></div>
        <div class="brain-fsrs-kpi"><strong>${s.streak_days} ngày</strong><span>Chuỗi ôn</span></div>
        <div class="brain-fsrs-kpi"><strong>${s.mastered}</strong><span>Thành thạo</span></div>`;
    }
    const sel = document.getElementById('brainFsrsDeckSel');
    if (sel) {
      const prev = sel.value;
      sel.innerHTML =
        '<option value="">Tất cả bộ thẻ</option>' +
        (s.decks || []).map((d) => `<option value="${esc(d.deck)}">${esc(d.deck)} (${d.count})</option>`).join('');
      sel.value = prev;
    }
  }
  if (dueRes.ok && dueRes.data?.cards) {
    proState.dueCards = dueRes.data.cards;
    proState.dueIdx = 0;
    proState.cardFlipped = false;
    renderCurrentFsrsCard();
  }
}

function renderCurrentFsrsCard() {
  const stage = document.getElementById('brainFsrsCardStage');
  if (!stage) return;
  if (!proState.dueCards.length || proState.dueIdx >= proState.dueCards.length) {
    stage.innerHTML = `
      <div class="brain-empty">
        <strong>Bạn đã hoàn thành toàn bộ thẻ ôn tập đến hạn hôm nay!</strong><br />
        Viết thêm <code>Câu hỏi :: Câu trả lời</code> hoặc <code>==từ khóa==</code> trong ghi chú, rồi nhấn <strong>Đồng bộ từ Ghi chú</strong>.
      </div>`;
    return;
  }
  const c = proState.dueCards[proState.dueIdx];
  const prevs = c.interval_previews || { '1': '15 phút', '2': '12 giờ', '3': '1 ngày', '4': '4 ngày' };
  const frontHtml = esc(c.front_md).replace(/\[\.\.\.([^\]]*)\]/g, '<span class="fsrs-cloze-blank">[...$1]</span>').replace(/\n/g, '<br />');
  const backHtml = esc(c.back_md).replace(/\n/g, '<br />');

  stage.innerHTML = `
    <div class="fsrs-card-meta">
      <span class="pill info">${esc(c.deck)} · ${esc(c.card_type.toUpperCase())}</span>
      <span class="brain-muted-sm">Thẻ ${proState.dueIdx + 1}/${proState.dueCards.length} · Trạng thái: ${esc(c.state)} · Độ ổn định S=${c.stability}</span>
    </div>
    <div class="fsrs-card-front">${frontHtml}</div>
    ${
      proState.cardFlipped
        ? `<div class="fsrs-card-back">${backHtml}</div>
           <div class="fsrs-rating-bar">
             <button type="button" class="btn danger sm" data-fsrs-rate="1">1 · Quên <span>${esc(prevs['1'])}</span></button>
             <button type="button" class="btn secondary sm" data-fsrs-rate="2">2 · Khó <span>${esc(prevs['2'])}</span></button>
             <button type="button" class="btn sm" data-fsrs-rate="3">3 · Tốt <span>${esc(prevs['3'])}</span></button>
             <button type="button" class="btn secondary sm" data-fsrs-rate="4">4 · Dễ <span>${esc(prevs['4'])}</span></button>
           </div>`
        : `<div class="fsrs-flip-wrap"><button type="button" class="btn" id="brainFsrsRevealBtn">Hiện đáp án</button></div>`
    }`;

  stage.querySelector('#brainFsrsRevealBtn')?.addEventListener('click', () => {
    proState.cardFlipped = true;
    renderCurrentFsrsCard();
  });
  stage.querySelectorAll('[data-fsrs-rate]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const rating = Number(btn.getAttribute('data-fsrs-rate'));
      const { ok, data } = await api(`/api/brain/cards/${encodeURIComponent(c.card_id)}/review`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ rating }),
      });
      if (ok && data?.ok) {
        toast(`FSRS: ${data.rating_label} — ôn lại sau ${data.card.scheduled_days} ngày`, 'ok', 2200);
        proState.dueIdx += 1;
        proState.cardFlipped = false;
        if (proState.dueIdx >= proState.dueCards.length) await refreshFsrsStudio();
        else renderCurrentFsrsCard();
      }
    });
  });
}

function bindFsrsEvents() {
  document.getElementById('brainFsrsDeckSel')?.addEventListener('change', refreshFsrsStudio);
  document.getElementById('brainFsrsSyncBtn')?.addEventListener('click', async () => {
    const { ok, data } = await api('/api/brain/cards/sync', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ include_annotations: true }),
    });
    if (ok && data?.ok) {
      toast(`Đã đồng bộ ${data.total_synced} thẻ FSRS (${data.synced_from_notes} từ ghi chú, ${data.synced_from_annotations} từ highlight)!`, 'ok');
      await refreshFsrsStudio();
    }
  });
  document.getElementById('brainFsrsExportBtn')?.addEventListener('click', async () => {
    const deck = document.getElementById('brainFsrsDeckSel')?.value || '';
    const { ok, data } = await api(`/api/brain/cards/export-tsv?deck=${encodeURIComponent(deck)}`);
    if (ok && data?.tsv !== undefined) {
      downloadBlob(data.filename || 'kas_flashcards_anki.tsv', data.tsv, 'text/tab-separated-values;charset=utf-8');
      toast('Đã xuất bộ thẻ Anki TSV!', 'ok');
    }
  });
  document.getElementById('brainFsrsAddBtn')?.addEventListener('click', async () => {
    const f = (document.getElementById('brainFsrsFront')?.value || '').trim();
    const b = (document.getElementById('brainFsrsBack')?.value || '').trim();
    const deck = (document.getElementById('brainFsrsDeckInput')?.value || '').trim() || 'Second Brain';
    if (!f || !b) {
      toast('Nhập cả mặt trước và mặt sau cho thẻ FSRS.', 'warn');
      return;
    }
    const { ok } = await api('/api/brain/cards', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ front_md: f, back_md: b, deck }),
    });
    if (ok) {
      document.getElementById('brainFsrsFront').value = '';
      document.getElementById('brainFsrsBack').value = '';
      toast('Đã thêm thẻ ghi nhớ FSRS!', 'ok');
      await refreshFsrsStudio();
    }
  });
}

// ============================================================================
// 3. KAS DATAVIEW + INBOX TRIAGE + GRAPHRAG + KNOWLEDGE GAPS + TRANSCLUSION
// ============================================================================
async function loadDataviewPresets() {
  const { ok, data } = await api('/api/brain/dataview', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query: '' }),
  });
  if (!ok || !data?.presets) return;
  proState.dvPresets = data.presets;
  const bar = document.getElementById('brainDvPresets');
  if (!bar) return;
  bar.innerHTML = proState.dvPresets
    .map((p) => `<button type="button" class="brain-pill-btn" data-dv-preset="${esc(p.id)}">${esc(p.name)}</button>`)
    .join('');
  bar.querySelectorAll('[data-dv-preset]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const p = proState.dvPresets.find((x) => x.id === btn.getAttribute('data-dv-preset'));
      const ta = document.getElementById('brainDvInput');
      if (p && ta) {
        ta.value = p.query;
        runDataview();
      }
    });
  });
}

async function runDataview() {
  const ta = document.getElementById('brainDvInput');
  const out = document.getElementById('brainDvResults');
  if (!ta || !out) return;
  const { ok, data } = await api('/api/brain/dataview', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query: ta.value }),
  });
  if (!ok || !data?.ok) {
    out.innerHTML = `<div class="brain-empty">${esc(data?.error || data?.detail || 'Lỗi cú pháp truy vấn Dataview.')}</div>`;
    return;
  }
  const rows = data.rows || [];
  if (!rows.length) {
    out.innerHTML = '<div class="brain-empty">Không có kết quả nào khớp truy vấn Dataview.</div>';
    return;
  }
  if (data.mode === 'TASK') {
    out.innerHTML =
      `<div class="brain-muted-sm" style="margin-bottom:6px;">Tìm thấy <strong>${data.total}</strong> đầu việc (nhấn trực tiếp checkbox để đánh dấu ngay trong ghi chú):</div>` +
      rows
        .map(
          (r) => `
        <label class="dv-task-row ${r.done ? 'done' : ''}">
          <input type="checkbox" ${r.done ? 'checked' : ''} data-task-note="${esc(r.note_id)}" data-task-line="${r.line_no}" />
          <span>${esc(r.text)}</span>
          <em class="brain-muted-sm">[[${esc(r.title)}]] :${r.line_no}</em>
        </label>`
        )
        .join('');
    out.querySelectorAll('[data-task-note]').forEach((chk) => {
      chk.addEventListener('change', async () => {
        await api('/api/brain/tasks/toggle', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            note_id: chk.getAttribute('data-task-note'),
            line_no: Number(chk.getAttribute('data-task-line')),
          }),
        });
        toast('Đã cập nhật trạng thái đầu việc trong ghi chú!', 'ok', 1800);
        runDataview();
      });
    });
    return;
  }

  const cols = data.columns || [];
  out.innerHTML = `
    <div class="brain-muted-sm" style="margin-bottom:6px;">Chế độ <code>${esc(data.mode)}</code> · <strong>${data.total}</strong> bản ghi khớp:</div>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Tiêu đề</th>${data.mode === 'TABLE' ? cols.map((c) => `<th>${esc(c)}</th>`).join('') : ''}</tr></thead>
        <tbody>
          ${rows
            .map(
              (r) => `
            <tr data-dv-open-kind="${esc(r.kind)}" data-dv-open-id="${esc(r.id)}" style="cursor:pointer;">
              <td><strong>${esc(r.title)}</strong></td>
              ${
                data.mode === 'TABLE'
                  ? cols
                      .map((c) => {
                        const v = r.fields?.[c];
                        const txt = Array.isArray(v) ? v.map((x) => `#${x}`).join(' ') : String(v ?? '');
                        return `<td>${esc(txt)}</td>`;
                      })
                      .join('')
                  : ''
              }
            </tr>`
            )
            .join('')}
        </tbody>
      </table>
    </div>`;
  out.querySelectorAll('[data-dv-open-id]').forEach((tr) => {
    tr.addEventListener('click', () => {
      if (globalThis.KASBrain?.openEntity) {
        globalThis.KASBrain.openEntity(tr.getAttribute('data-dv-open-kind'), tr.getAttribute('data-dv-open-id'));
      }
    });
  });
}

async function refreshInboxQueue() {
  const box = document.getElementById('brainInboxList');
  if (!box) return;
  const { ok, data } = await api('/api/brain/inbox');
  if (!ok || !data?.ok) return;
  proState.inboxMocs = data.available_mocs || [];
  const items = data.items || [];
  if (!items.length) {
    box.innerHTML = '<div class="brain-empty">Inbox sạch sẽ! Không có ghi chú nhanh hay nút cô lập nào chờ xử lý.</div>';
    return;
  }
  const mocOpts =
    '<option value="">(Không nối MOC)</option>' +
    proState.inboxMocs.map((m) => `<option value="${esc(m.title)}">${esc(m.title)}</option>`).join('');
  box.innerHTML = items
    .map(
      (it) => `
    <div class="inbox-triage-card">
      <div class="brain-backlink-head">
        <strong>${esc(it.title)}</strong>
        <span class="pill warn">${esc(it.reason)}</span>
      </div>
      <div class="brain-backlink-snip">${esc(it.excerpt)}</div>
      <div class="row-actions" style="margin-top:8px;">
        <select class="inbox-moc-sel" data-inbox-moc="${esc(it.note_id)}" style="flex:1;">${mocOpts}</select>
        <button type="button" class="btn sm" data-inbox-promote="${esc(it.note_id)}">Chuyển thành Vĩnh viễn</button>
      </div>
    </div>`
    )
    .join('');

  box.querySelectorAll('[data-inbox-promote]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const nid = btn.getAttribute('data-inbox-promote');
      const mocSel = box.querySelector(`[data-inbox-moc="${CSS.escape(nid)}"]`);
      const mocTitle = mocSel ? mocSel.value : '';
      const { ok: pOk } = await api('/api/brain/inbox/promote', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ note_id: nid, target_type: 'permanent', moc_title: mocTitle }),
      });
      if (pOk) {
        toast('Đã chuyển hóa thành Ghi chú Vĩnh viễn & nối vào Mạng Tri Thức!', 'ok');
        await Promise.all([refreshInboxQueue(), globalThis.KASBrain?.refreshGraph?.(), globalThis.KASBrain?.refreshAnalytics?.()]);
      }
    });
  });
}

async function runGraphRag() {
  const inp = document.getElementById('brainGraphRagInput');
  const out = document.getElementById('brainGraphRagOut');
  const q = (inp?.value || '').trim();
  if (!q || !out) return;
  out.innerHTML = '<div class="brain-muted-sm">Đang truy xuất Hybrid RAG + mở rộng 2-hop Knowledge Graph...</div>';
  const { ok, data } = await api('/api/brain/graphrag', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query: q, limit: 6, hops: 2 }),
  });
  if (!ok || !data?.ok) {
    out.innerHTML = `<div class="brain-empty">${esc(data?.detail || 'Không thể chạy GraphRAG.')}</div>`;
    return;
  }
  const cits = data.citations || [];
  const edges = data.reasoning_edges || [];
  const contras = data.contradictions || [];
  out.innerHTML = `
    <div class="brain-muted-sm" style="margin-bottom:6px;">Tìm thấy <strong>${data.note_hits?.length || 0}</strong> ghi chú · <strong>${data.doc_hits?.length || 0}</strong> đoạn tài liệu · <strong>${edges.length}</strong> cạnh mở rộng 2-hop</div>
    ${contras.length ? `<div class="brain-callout callout-important"><strong>Phát hiện ${contras.length} quan điểm đối lập (contradicts):</strong> ${contras.map((c) => `${esc(c.source_label)} ↔ ${esc(c.target_label)}`).join('; ')}</div>` : ''}
    <div class="brain-insp-list">
      ${cits.slice(0, 6).map((c) => `<div class="brain-backlink-card"><strong>[${c.index}] ${esc(c.label)}</strong><div class="brain-backlink-snip">${esc(c.snippet)}</div></div>`).join('')}
    </div>
    ${edges.length ? `<div class="brain-muted-sm" style="margin-top:8px;"><strong>Chuỗi suy luận đồ thị:</strong><br />${edges.slice(0, 8).map((e) => `${esc(e.source_label)} —<code>${esc(e.relation)}</code>→ ${esc(e.target_label)}`).join('<br />')}</div>` : ''}`;
}

async function refreshKnowledgeGaps() {
  const out = document.getElementById('brainGapsOut');
  if (!out) return;
  const { ok, data } = await api('/api/brain/gaps');
  if (!ok || !data?.ok) return;
  const sm = data.summary || {};
  const bridges = (data.missing_bridges || [])
    .slice(0, 5)
    .map(
      (b) => `
    <div class="brain-backlink-card">
      <div class="brain-backlink-head">
        <span><strong>${esc(b.source_label)}</strong> ↔ <strong>${esc(b.target_label)}</strong></span>
        <span class="pill ok">${b.similarity_percent}%</span>
      </div>
    </div>`
    )
    .join('');
  out.innerHTML = `
    <div class="row-actions" style="margin-bottom:8px;">
      <span class="pill info">Sức khỏe: ${data.health_score}/100</span>
      <span class="pill ${sm.contradictions ? 'err' : 'ok'}">Mâu thuẫn: ${sm.contradictions || 0}</span>
      <span class="pill warn">Cầu nối thiếu: ${sm.missing_bridges || 0}</span>
      <span class="pill warn">Inbox: ${sm.inbox_backlog || 0}</span>
      <span class="pill info">FSRS đến hạn: ${sm.due_flashcards || 0}</span>
    </div>
    ${bridges || '<div class="brain-muted-sm">Chưa phát hiện cầu nối ngữ nghĩa nào bị bỏ sót.</div>'}`;
}

// Bơm Live Real Transclusion vào khung xem trước Markdown của knowledge_graph.js!
let _transcludeTimer = null;
function hookLiveTransclusionPreview() {
  const ta = document.getElementById('brainNoteBody');
  if (!ta || ta._kasTranscludeBound) return;
  ta._kasTranscludeBound = true;
  const run = () => {
    const val = ta.value || '';
    if (!val.includes('![[')) return;
    clearTimeout(_transcludeTimer);
    _transcludeTimer = setTimeout(async () => {
      const { ok, data } = await api('/api/brain/transclude', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ body_md: val }),
      });
      if (!ok || !data?.embeds?.length) return;
      const pv = document.getElementById('brainNotePreview');
      if (!pv) return;
      const byTarget = new Map(data.embeds.map((e) => [String(e.target).toLowerCase(), e]));
      pv.querySelectorAll('.brain-embed-card').forEach((card) => {
        const key = String(card.getAttribute('data-wiki-target') || '').toLowerCase();
        const emb = byTarget.get(key);
        if (!emb) return;
        card.innerHTML = `
          <div class="brain-embed-head"><span class="brain-embed-label">NHÚNG TRỰC TIẾP · ${esc(emb.kind.toUpperCase())}</span><strong>${esc(emb.title)}</strong></div>
          <div class="brain-embed-body">${esc(emb.excerpt).replace(/\n/g, '<br />')}</div>`;
      });
    }, 260);
  };
  ta.addEventListener('input', run);
  document.getElementById('brainNotesList')?.addEventListener('click', () => setTimeout(run, 320));
}

function bindProModes() {
  document.querySelectorAll('[data-brain-mode]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const m = btn.getAttribute('data-brain-mode');
      if (m === 'canvas') refreshCanvasBoards();
      if (m === 'fsrs') refreshFsrsStudio();
      if (m === 'pro') {
        loadDataviewPresets();
        runDataview();
        refreshInboxQueue();
        refreshKnowledgeGaps();
      }
    });
  });

  document.getElementById('brainDvRunBtn')?.addEventListener('click', runDataview);
  document.getElementById('brainGraphRagBtn')?.addEventListener('click', runGraphRag);
  document.getElementById('brainGraphRagInput')?.addEventListener('keydown', (ev) => {
    if (ev.key === 'Enter') runGraphRag();
  });
  document.getElementById('brainRefreshGapsBtn')?.addEventListener('click', refreshKnowledgeGaps);
}

export function initSecondBrainProUi() {
  if (proState.mounted) return;
  proState.mounted = true;
  bindCanvasEvents();
  bindFsrsEvents();
  bindProModes();
  hookLiveTransclusionPreview();
  globalThis.KASBrainPro = {
    refreshCanvasBoards,
    refreshFsrsStudio,
    runDataview,
    refreshInboxQueue,
    runGraphRag,
    refreshKnowledgeGaps,
  };
}
