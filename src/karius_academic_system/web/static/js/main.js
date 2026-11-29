// KAS v2.2.0 — Điểm vào của các mô-đun ES (nạp sau app.js cổ điển; không cần bundler).
import { initAcademicWorkspaceUi } from './academic_workspace.js';
import { connectEvents, onJobUpdate } from './events.js';
import { initRagStudioUi, refreshConversations, refreshRagStatus } from './rag_studio.js';
import { initSearchUi } from './search.js';
import { chunkedSlice, computeWindow, mountVirtualTable } from './virtual-list.js';

globalThis.KASVirtual = { mountVirtualTable, computeWindow, chunkedSlice };
globalThis.KASEvents = { connectEvents, onJobUpdate };
globalThis.KASRagStudio = { refreshRagStatus, refreshConversations };

function boot() {
  initSearchUi();
  initRagStudioUi();
  initAcademicWorkspaceUi();
  connectEvents();
  onJobUpdate((job) => {
    const badge = document.getElementById('consoleStatusBadge');
    if (badge && job.status === 'running') badge.textContent = `${job.title || job.kind}: ${Math.round(job.progress)}%`;
  });
}

if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
else boot();
