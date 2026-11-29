// KAS v2.1.0 — Chatbot AI v2 (SSE streaming + SQLite history + scope + clickable citations),
// Study Studio 1 chạm (Summary / Matrix CSV / Mind Map Mermaid / Flashcards Anki TSV),
// và "Tài liệu liên quan" (See Also) ngay trong Explorer Preview.

const esc = (s) =>
  String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

let activeConvId = '';
let lastStudyResult = null;

function currentScope() {
  const mode = document.getElementById('aiScopeSelect')?.value || 'vault';
  const exp = globalThis._expState || {};
  if (mode === 'folder' && exp.path) return { mode: 'folder', branch: exp.path };
  if (mode === 'file' && exp.selectedId) return { mode: 'files', item_ids: [exp.selectedId] };
  return { mode: 'vault' };
}

function renderCitationBar(citations) {
  if (!Array.isArray(citations) || !citations.length) return '';
  const chips = citations
    .slice(0, 8)
    .map(
      (c, i) =>
        `<button type="button" class="chip kas-cite-btn" data-path="${esc(c.parent_path || '')}" data-id="${esc(c.item_id || '')}" title="${esc(c.snippet || '')}">[${esc(c.index || i + 1)}] ${esc(c.label || c.name || 'Nguồn')}</button>`
    )
    .join('');
  return `<div class="kas-citations" style="display:flex;flex-wrap:wrap;gap:6px;margin-top:8px;">${chips}</div>`;
}

function bindCitationClicks(rootEl) {
  if (!rootEl || rootEl.dataset.citeBound) return;
  rootEl.dataset.citeBound = '1';
  rootEl.addEventListener('click', (ev) => {
    const btn = ev.target.closest('.kas-cite-btn');
    if (!btn) return;
    const p = btn.getAttribute('data-path') || '';
    const id = btn.getAttribute('data-id') || '';
    if (typeof globalThis.openExplorerAt === 'function') globalThis.openExplorerAt(p, id);
  });
}

function downloadTextFile(filename, content, mime = 'text/plain;charset=utf-8') {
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

export async function refreshRagStatus() {
  const pill = document.getElementById('ragStatusPill');
  if (!pill || typeof globalThis.apiFetch !== 'function') return;
  const { ok, data } = await globalThis.apiFetch('/api/rag/status');
  if (!ok || !data?.stats) return;
  const st = data.stats;
  pill.textContent = `RAG: ${st.documents || 0} TL · ${st.embedded_chunks || 0}/${st.chunks || 0} vector`;
}

export async function refreshConversations() {
  const sel = document.getElementById('aiConvSelect');
  if (!sel || typeof globalThis.apiFetch !== 'function') return;
  const { ok, data } = await globalThis.apiFetch('/api/ai/conversations?limit=30');
  if (!ok) return;
  const list = data.conversations || [];
  sel.innerHTML =
    `<option value="">+ Hội thoại mới</option>` +
    list
      .map(
        (c) =>
          `<option value="${esc(c.conv_id)}" ${c.conv_id === activeConvId ? 'selected' : ''}>${esc(c.title || c.conv_id)} (${c.message_count || 0})</option>`
      )
      .join('');
}

async function loadConversation(convId) {
  activeConvId = convId || '';
  const box = document.getElementById('chatBox');
  if (!box) return;
  if (!activeConvId) {
    box.innerHTML = '';
    return;
  }
  const { ok, data } = await globalThis.apiFetch(`/api/ai/conversations/${encodeURIComponent(activeConvId)}`);
  if (!ok || !data?.conversation) return;
  const msgs = data.conversation.messages || [];
  box.innerHTML = msgs
    .map((m) => {
      const cls = m.role === 'user' ? 'chat-msg user' : 'chat-msg assistant';
      const body = typeof globalThis.renderMiniMarkdown === 'function' ? globalThis.renderMiniMarkdown(m.content || '') : esc(m.content || '');
      const cites = m.role === 'assistant' ? renderCitationBar(m.citations || []) : '';
      return `<div class="${cls}"><div class="chat-bubble">${body}${cites}</div></div>`;
    })
    .join('');
  box.scrollTop = box.scrollHeight;
}

export async function sendChatStreaming() {
  const inp = document.getElementById('chatInput');
  const box = document.getElementById('chatBox');
  const btn = document.getElementById('chatSendBtn');
  if (!inp || !box) return;
  const msg = inp.value.trim();
  if (!msg) return;
  inp.value = '';
  if (btn) btn.disabled = true;

  const userDiv = document.createElement('div');
  userDiv.className = 'chat-msg user';
  userDiv.innerHTML = `<div class="chat-bubble">${esc(msg)}</div>`;
  box.appendChild(userDiv);

  const botDiv = document.createElement('div');
  botDiv.className = 'chat-msg assistant';
  const bubble = document.createElement('div');
  bubble.className = 'chat-bubble';
  bubble.textContent = 'Đang suy nghĩ...';
  botDiv.appendChild(bubble);
  box.appendChild(botDiv);
  box.scrollTop = box.scrollHeight;

  let accText = '';
  let citations = [];
  let tools = [];

  try {
    const resp = await fetch('/api/ai/chat/stream', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        message: msg,
        conversation_id: activeConvId || undefined,
        scope: currentScope(),
        persist: true,
        use_rag: true,
      }),
    });
    if (!resp.ok || !resp.body) {
      throw new Error(`HTTP ${resp.status}`);
    }
    const reader = resp.body.getReader();
    const decoder = new TextDecoder('utf-8');
    let buffer = '';
    let curEvent = 'message';

    const handleFrame = (evName, rawData) => {
      if (!rawData) return;
      let parsed = {};
      try {
        parsed = JSON.parse(rawData);
      } catch (_) {
        return;
      }
      if (evName === 'meta') {
        if (parsed.conversation_id) activeConvId = parsed.conversation_id;
        if (Array.isArray(parsed.citations)) citations = parsed.citations;
      } else if (evName === 'tool') {
        tools.push(parsed.tool || '');
      } else if (evName === 'token') {
        accText += parsed.text || '';
        bubble.innerHTML =
          (typeof globalThis.renderMiniMarkdown === 'function' ? globalThis.renderMiniMarkdown(accText) : esc(accText)) +
          renderCitationBar(citations);
        box.scrollTop = box.scrollHeight;
      } else if (evName === 'done') {
        if (parsed.conversation_id) activeConvId = parsed.conversation_id;
        if (Array.isArray(parsed.citations)) citations = parsed.citations;
        if (!accText && parsed.reply) accText = parsed.reply;
        const toolBadge = tools.length
          ? `<div style="font-size:11px;color:var(--muted);margin-bottom:6px;">Công cụ: ${esc(tools.join(', '))}</div>`
          : '';
        bubble.innerHTML =
          toolBadge +
          (typeof globalThis.renderMiniMarkdown === 'function' ? globalThis.renderMiniMarkdown(accText) : esc(accText)) +
          renderCitationBar(citations);
      } else if (evName === 'error') {
        bubble.innerHTML = `<span style="color:var(--err);">Lỗi AI: ${esc(parsed.detail || 'Không xác định')}</span>`;
      }
    };

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const blocks = buffer.split('\n\n');
      buffer = blocks.pop() || '';
      for (const blk of blocks) {
        curEvent = 'message';
        let dataLine = '';
        for (const line of blk.split('\n')) {
          if (line.startsWith('event:')) curEvent = line.slice(6).trim();
          else if (line.startsWith('data:')) dataLine += line.slice(5).trim();
        }
        handleFrame(curEvent, dataLine);
      }
    }
    refreshConversations().catch(() => {});
  } catch (err) {
    bubble.innerHTML = `<span style="color:var(--err);">Không thể phát luồng AI: ${esc(err?.message || err)}</span>`;
  } finally {
    if (btn) btn.disabled = false;
    box.scrollTop = box.scrollHeight;
  }
}

async function runStudy(kind) {
  const outEl = document.getElementById('studyOutputBox');
  const exportBar = document.getElementById('studyExportBar');
  const topic = (document.getElementById('studyTopicInput')?.value || '').trim();
  if (!outEl) return;
  outEl.innerHTML = '<div style="color:var(--muted);font-size:12.5px;">Đang tổng hợp bằng Study Studio...</div>';
  if (exportBar) exportBar.innerHTML = '';

  const sc = currentScope();
  const payload = { kind, topic };
  if (sc.branch) payload.branch = sc.branch;
  if (sc.item_ids) payload.item_ids = sc.item_ids;

  const { ok, data } = await globalThis.apiFetch('/api/study/generate', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!ok || !data?.ok) {
    outEl.innerHTML = `<div style="color:var(--warn);font-size:12.5px;">${esc(data?.error || data?.detail || 'Chưa có nội dung để tổng hợp.')}</div>`;
    return;
  }
  lastStudyResult = data;
  const mdHtml =
    typeof globalThis.renderMiniMarkdown === 'function'
      ? globalThis.renderMiniMarkdown(data.markdown || '')
      : `<pre style="white-space:pre-wrap;">${esc(data.markdown || '')}</pre>`;
  outEl.innerHTML = mdHtml + renderCitationBar(data.citations || []);
  bindCitationClicks(outEl);

  if (exportBar) {
    const btns = [];
    if (data.csv) btns.push('<button type="button" class="btn secondary sm" data-exp="csv">Tải CSV</button>');
    if (data.anki_tsv) btns.push('<button type="button" class="btn secondary sm" data-exp="tsv">Xuất Anki (.tsv)</button>');
    if (data.mermaid) btns.push('<button type="button" class="btn secondary sm" data-exp="mermaid">Sao chép Mermaid</button>');
    btns.push('<button type="button" class="btn secondary sm" data-exp="md">Tải Markdown</button>');
    exportBar.innerHTML = btns.join('');
    exportBar.onclick = (ev) => {
      const b = ev.target.closest('button[data-exp]');
      if (!b || !lastStudyResult) return;
      const mode = b.getAttribute('data-exp');
      if (mode === 'csv') downloadTextFile('kas_ma_tran_so_sanh.csv', lastStudyResult.csv, 'text/csv;charset=utf-8');
      else if (mode === 'tsv') downloadTextFile('kas_flashcards_anki.tsv', lastStudyResult.anki_tsv, 'text/tab-separated-values;charset=utf-8');
      else if (mode === 'mermaid') navigator.clipboard?.writeText(lastStudyResult.mermaid || '');
      else downloadTextFile(`kas_study_${lastStudyResult.kind}.md`, lastStudyResult.markdown || '', 'text/markdown;charset=utf-8');
    };
  }
}

function mountAiV2Controls() {
  const chatBox = document.getElementById('chatBox');
  if (!chatBox || document.getElementById('aiV2Toolbar')) return;
  bindCitationClicks(chatBox);

  const bar = document.createElement('div');
  bar.id = 'aiV2Toolbar';
  bar.style.cssText = 'display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:10px;font-size:12px;';
  bar.innerHTML = `
    <select id="aiConvSelect" style="max-width:210px;font-size:12px;padding:4px 8px;" title="Lịch sử hội thoại SQLite">
      <option value="">+ Hội thoại mới</option>
    </select>
    <select id="aiScopeSelect" style="font-size:12px;padding:4px 8px;" title="Phạm vi nguồn Hybrid RAG">
      <option value="vault">Nguồn: Toàn kho</option>
      <option value="folder">Nguồn: Thư mục đang duyệt</option>
      <option value="file">Nguồn: Tệp đang chọn</option>
    </select>
    <button type="button" class="btn secondary sm" id="ragIndexBtn" title="Tạo/cập nhật vector embeddings trong SQLite">Lập chỉ mục RAG</button>
    <span class="pill" id="ragStatusPill" style="font-size:11px;">RAG: ...</span>`;
  chatBox.insertAdjacentElement('beforebegin', bar);

  document.getElementById('aiConvSelect')?.addEventListener('change', (ev) => {
    loadConversation(ev.target.value);
  });
  document.getElementById('ragIndexBtn')?.addEventListener('click', async () => {
    const btn = document.getElementById('ragIndexBtn');
    if (btn) btn.disabled = true;
    try {
      await globalThis.apiFetch('/api/rag/index', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({}),
      });
      await refreshRagStatus();
    } finally {
      if (btn) btn.disabled = false;
    }
  });

  // Gắn Study Studio vào cột trái ngay dưới hộp chat
  const leftCard = chatBox.closest('.card');
  if (leftCard && !document.getElementById('studyStudioCard')) {
    const studio = document.createElement('div');
    studio.id = 'studyStudioCard';
    studio.style.cssText = 'margin-top:14px;padding-top:14px;border-top:1px solid var(--border);';
    studio.innerHTML = `
      <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:8px;">
        <strong style="font-size:13px;">Study Studio Cục Bộ (NotebookLM)</strong>
        <input type="text" id="studyTopicInput" placeholder="Chủ đề tập trung (tuỳ chọn)..." style="max-width:240px;font-size:12px;padding:5px 8px;" />
      </div>
      <div class="row-actions" style="margin-bottom:8px;">
        <button type="button" class="chip" data-study="summary">Tóm tắt có trích dẫn</button>
        <button type="button" class="chip" data-study="matrix">Ma trận so sánh</button>
        <button type="button" class="chip" data-study="mindmap">Mind Map (Mermaid)</button>
        <button type="button" class="chip" data-study="flashcards">Flashcards / Anki</button>
      </div>
      <div id="studyExportBar" class="row-actions" style="margin-bottom:8px;"></div>
      <div id="studyOutputBox" style="max-height:260px;overflow-y:auto;font-size:12.5px;line-height:1.55;"></div>`;
    leftCard.appendChild(studio);
    studio.addEventListener('click', (ev) => {
      const btn = ev.target.closest('button[data-study]');
      if (btn) runStudy(btn.getAttribute('data-study'));
    });
  }

  globalThis.sendChat = sendChatStreaming;
  const origClear = globalThis.clearChat;
  globalThis.clearChat = () => {
    activeConvId = '';
    const sel = document.getElementById('aiConvSelect');
    if (sel) sel.value = '';
    if (typeof origClear === 'function') origClear();
  };

  refreshRagStatus().catch(() => {});
  refreshConversations().catch(() => {});
}

function hookExplorerSeeAlso() {
  const origPreview = globalThis.loadExplorerPreview;
  if (typeof origPreview !== 'function' || origPreview._kasSeeAlsoWrapped) return;
  const wrapped = async function (entry, opts) {
    const res = await origPreview(entry, opts);
    if (!entry || entry.is_folder || !entry.id) return res;
    const pane = document.getElementById('explorerPreviewPane');
    if (!pane) return res;
    try {
      const { ok, data } = await globalThis.apiFetch(`/api/rag/related?item_id=${encodeURIComponent(entry.id)}&limit=5`);
      if (!ok || !data?.related?.length) return res;
      const oldBox = pane.querySelector('#explorerSeeAlsoBox');
      if (oldBox) oldBox.remove();
      const box = document.createElement('div');
      box.id = 'explorerSeeAlsoBox';
      box.style.cssText = 'margin-top:14px;padding-top:12px;border-top:1px solid var(--border);';
      box.innerHTML =
        `<div style="font-size:12px;font-weight:650;margin-bottom:8px;color:var(--text-2);">Tài liệu liên quan (See Also)</div>` +
        data.related
          .map(
            (r) =>
              `<button type="button" class="btn secondary sm kas-cite-btn" data-path="${esc(r.parent_path || '')}" data-id="${esc(r.item_id || '')}" style="display:block;width:100%;text-align:left;margin-bottom:6px;white-space:normal;">` +
              `<strong>${esc(r.name)}</strong> <span style="color:var(--muted);font-size:11px;">(${Math.round((r.similarity || 0) * 100)}% · ${esc(r.reason || '')})</span></button>`
          )
          .join('');
      bindCitationClicks(box);
      pane.appendChild(box);
    } catch (_) {
      // Bỏ qua lỗi mạng nhẹ để không ảnh hưởng trình xem trước
    }
    return res;
  };
  wrapped._kasSeeAlsoWrapped = true;
  globalThis.loadExplorerPreview = wrapped;
}

export function initRagStudioUi() {
  mountAiV2Controls();
  hookExplorerSeeAlso();
}
