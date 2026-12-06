// KAS v3.0+ (Pha 4 / ADR-02) — Bảng điều khiển Phòng thủ 3 Lớp MCP & Nhật ký Kiểm toán Bất biến (`mcp_audit_log`).

async function apiJson(url, opts = {}) {
  const res = await fetch(url, {
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', ...(opts.headers || {}) },
    ...opts,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || data.error || `HTTP ${res.status}`);
  return data;
}

function escHtml(s) {
  return String(s ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function decisionPill(decision, ipiFlagged) {
  if (ipiFlagged || decision === 'flagged_ipi') {
    return '<span class="pill" style="background:rgba(220,38,38,.18);color:#f87171;border:1px solid rgba(220,38,38,.4);">IPI Cảnh báo</span>';
  }
  if (decision === 'denied') {
    return '<span class="pill warn">Bị chặn (denied)</span>';
  }
  return '<span class="pill" style="background:rgba(16,185,129,.16);color:#34d399;border:1px solid rgba(16,185,129,.35);">Cho phép</span>';
}

export async function refreshMcpSecurityAudit() {
  const badge = document.getElementById('mcpSecurityBadge');
  const grid = document.getElementById('mcpSecurityGrid');
  const wrap = document.getElementById('mcpAuditTableWrap');
  if (!grid || !wrap) return;

  const decSel = document.getElementById('mcpAuditDecisionSel');
  const ipiChk = document.getElementById('mcpAuditIpiOnly');
  const limSel = document.getElementById('mcpAuditLimitSel');

  const decision = decSel ? String(decSel.value || '').trim() : '';
  const ipiOnly = Boolean(ipiChk && ipiChk.checked);
  const limit = limSel ? Number(limSel.value || 25) : 25;

  const qs = new URLSearchParams({ limit: String(limit) });
  if (decision) qs.set('decision', decision);
  if (ipiOnly) qs.set('ipi_only', 'true');

  try {
    const [sec, aud] = await Promise.all([
      apiJson('/api/mcp/security'),
      apiJson(`/api/mcp/audit?${qs.toString()}`),
    ]);

    if (badge) {
      const pol = String(sec.active_http_policy || 'read_only');
      badge.textContent = `Policy: ${pol}`;
      badge.className = pol === 'read_only' ? 'pill' : 'pill warn';
    }

    const aSum = sec.audit || {};
    grid.innerHTML = `
      <div style="border:1px solid var(--border);border-radius:8px;padding:8px 10px;">
        <div style="font-size:11px;color:var(--muted);">Chính sách HTTP MCP</div>
        <div style="font-size:13px;font-weight:600;margin-top:2px;"><code>${escHtml(sec.active_http_policy || 'read_only')}</code></div>
      </div>
      <div style="border:1px solid var(--border);border-radius:8px;padding:8px 10px;">
        <div style="font-size:11px;color:var(--muted);">Progressive Discovery</div>
        <div style="font-size:13px;font-weight:600;margin-top:2px;">${escHtml(sec.bootstrap_tool_count)}/${escHtml(sec.full_tool_count)} tools (−${escHtml(sec.progressive_token_reduction_pct)}%)</div>
      </div>
      <div style="border:1px solid var(--border);border-radius:8px;padding:8px 10px;">
        <div style="font-size:11px;color:var(--muted);">Fencing &amp; Quét IPI</div>
        <div style="font-size:13px;font-weight:600;margin-top:2px;">${sec.content_fencing_enabled && sec.ipi_scanner_enabled ? 'Bật (Nonce + VI/EN)' : 'Tắt'}</div>
      </div>
      <div style="border:1px solid var(--border);border-radius:8px;padding:8px 10px;">
        <div style="font-size:11px;color:var(--muted);">Kiểm toán / Chặn / IPI</div>
        <div style="font-size:13px;font-weight:600;margin-top:2px;">${escHtml(aSum.total ?? aud.total ?? 0)} · <span style="color:#f59e0b;">${escHtml(aSum.denied_count ?? aud.denied_count ?? 0)}</span> · <span style="color:#f87171;">${escHtml(aSum.ipi_flagged_count ?? aud.ipi_flagged_count ?? 0)}</span></div>
      </div>
    `;

    const rows = Array.isArray(aud.entries) ? aud.entries : [];
    if (rows.length === 0) {
      wrap.innerHTML = '<div style="font-size:12px;color:var(--muted);padding:8px 0;">Chưa có bản ghi kiểm toán MCP khớp bộ lọc hiện tại.</div>';
      return;
    }

    wrap.innerHTML = `
      <table style="width:100%;border-collapse:collapse;font-size:12px;">
        <thead>
          <tr style="text-align:left;border-bottom:1px solid var(--border);color:var(--muted);">
            <th style="padding:6px 6px;">#</th>
            <th style="padding:6px 6px;">Thời điểm (UTC)</th>
            <th style="padding:6px 6px;">Phương thức</th>
            <th style="padding:6px 6px;">Mục tiêu</th>
            <th style="padding:6px 6px;">Quyết định</th>
          </tr>
        </thead>
        <tbody>
          ${rows
            .map(
              (r) => `
            <tr style="border-bottom:1px solid var(--border);">
              <td style="padding:6px 6px;color:var(--muted);">${escHtml(r.audit_id)}</td>
              <td style="padding:6px 6px;white-space:nowrap;font-family:monospace;font-size:11px;">${escHtml((r.ts_utc || '').replace('T', ' ').slice(0, 19))}</td>
              <td style="padding:6px 6px;"><code>${escHtml(r.method)}</code></td>
              <td style="padding:6px 6px;word-break:break-all;">${escHtml(r.target)}${r.detail ? `<div style="font-size:11px;color:var(--muted);margin-top:2px;">${escHtml(String(r.detail).slice(0, 120))}</div>` : ''}</td>
              <td style="padding:6px 6px;white-space:nowrap;">${decisionPill(r.decision, Boolean(r.ipi_flagged))}</td>
            </tr>`
            )
            .join('')}
        </tbody>
      </table>
    `;
  } catch (err) {
    if (badge) badge.textContent = 'Không tải được';
    wrap.innerHTML = `<div style="font-size:12px;color:var(--muted);padding:6px 0;">Chưa thể đọc kiểm toán MCP: ${escHtml(err.message)}</div>`;
  }
}

export function initMcpSecurityUi() {
  globalThis.KASMcpSecurity = { refreshMcpSecurityAudit };

  const btn = document.getElementById('btnMcpAuditRefresh');
  const decSel = document.getElementById('mcpAuditDecisionSel');
  const ipiChk = document.getElementById('mcpAuditIpiOnly');
  const limSel = document.getElementById('mcpAuditLimitSel');

  if (btn) btn.addEventListener('click', () => refreshMcpSecurityAudit());
  if (decSel) decSel.addEventListener('change', () => refreshMcpSecurityAudit());
  if (ipiChk) ipiChk.addEventListener('change', () => refreshMcpSecurityAudit());
  if (limSel) limSel.addEventListener('change', () => refreshMcpSecurityAudit());

  // Tự động nạp khi người dùng mở tab Trợ Lý AI & MCP
  const tabAi = document.getElementById('tab-ai');
  if (tabAi && typeof MutationObserver !== 'undefined') {
    let loadedOnce = false;
    const obs = new MutationObserver(() => {
      if (tabAi.classList.contains('active') && !loadedOnce) {
        loadedOnce = true;
        refreshMcpSecurityAudit();
      }
    });
    obs.observe(tabAi, { attributes: true, attributeFilter: ['class'] });
  }
  setTimeout(() => {
    if (document.getElementById('mcpSecurityGrid')) refreshMcpSecurityAudit();
  }, 600);
}
