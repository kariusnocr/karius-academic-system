// KAS v2.7.0 — Điểm vào của các mô-đun ES (nạp sau app.js cổ điển; không cần bundler).
import { initAcademicWorkspaceUi } from './academic_workspace.js';
import { initDigitizerStudioUi } from './digitizer_studio.js';
import { connectEvents, onJobUpdate } from './events.js';
import { initFileStudioUi } from './file_studio.js';
import { initKnowledgeGraphUi } from './knowledge_graph.js';
import { initMcpSecurityUi, refreshMcpSecurityAudit } from './mcp_security.js';
import { initRagStudioUi, refreshConversations, refreshRagStatus } from './rag_studio.js';
import { initSearchUi } from './search.js';
import { initSecondBrainProUi } from './second_brain_pro.js';
import { initSyncBackendsUi, openSyncCenterModal } from './sync_backends.js';
import { chunkedSlice, computeWindow, mountVirtualTable } from './virtual-list.js';

globalThis.KASVirtual = { mountVirtualTable, computeWindow, chunkedSlice };
globalThis.KASEvents = { connectEvents, onJobUpdate };
globalThis.KASRagStudio = { refreshRagStatus, refreshConversations };
globalThis.KASSyncCenter = { openSyncCenterModal };
globalThis.KASMcpSecurity = { refreshMcpSecurityAudit };

function boot() {
  initSearchUi();
  initRagStudioUi();
  initAcademicWorkspaceUi();
  initSyncBackendsUi();
  initKnowledgeGraphUi();
  initSecondBrainProUi();
  initFileStudioUi();
  initDigitizerStudioUi();
  initMcpSecurityUi();
  connectEvents();
  onJobUpdate((job) => {
    const badge = document.getElementById('consoleStatusBadge');
    if (badge && job.status === 'running') badge.textContent = `${job.title || job.kind}: ${Math.round(job.progress)}%`;
  });
}

if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
else boot();
