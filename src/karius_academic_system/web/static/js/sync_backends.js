// KAS v2.3.0 — Đồng bộ 2 Chiều (PC ↔ Android LAN Delta & Local ↔ Cloud Bisync),
// Offline Pinning, Giải quyết Xung đột, Quét Camera QR/ISBN, Android SAF/Share-to-KAS & Đa kho WebDAV/S3/rclone.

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

function toastMsg(msg) {
  if (typeof globalThis.showToast === 'function') {
    globalThis.showToast(msg);
  } else {
    console.info('[KAS Sync]', msg);
  }
}

let activeCameraStream = null;

function stopCameraScanner() {
  if (activeCameraStream) {
    try {
      activeCameraStream.getTracks().forEach((t) => t.stop());
    } catch (_) {}
    activeCameraStream = null;
  }
}

function ensureSyncModal() {
  let modal = document.getElementById('kasSyncCenterModal');
  if (modal) return modal;
  modal = document.createElement('div');
  modal.id = 'kasSyncCenterModal';
  modal.style.cssText =
    'display:none;position:fixed;inset:0;z-index:9996;background:rgba(10,14,22,.78);align-items:center;justify-content:center;padding:16px;';
  modal.innerHTML = `
    <div style="background:var(--bg-card,#151922);color:var(--text,#eef2f6);border:1px solid var(--border,#2d3648);border-radius:14px;width:min(920px,96vw);max-height:90vh;display:flex;flex-direction:column;overflow:hidden;box-shadow:0 20px 60px rgba(0,0,0,.5);">
      <div style="display:flex;align-items:center;justify-content:space-between;padding:12px 16px;border-bottom:1px solid var(--border,#2d3648);">
        <strong>🔄 Trung tâm Đồng bộ 2 Chiều, HLC/CRDT (v9) &amp; Đa Kho Đám mây</strong>
        <button id="kasSyncModalClose" class="btn btn-sm">✕ Đóng</button>
      </div>
      <div id="kasSyncTabs" style="display:flex;gap:8px;padding:10px 16px;border-bottom:1px solid var(--border,#2d3648);flex-wrap:wrap;">
        <button class="btn btn-sm" data-synctab="lan">📶 Đồng bộ 2 chiều LAN / Cloud</button>
        <button class="btn btn-sm" data-synctab="oplog">🕒 Nhật ký HLC/CRDT (v9)</button>
        <button class="btn btn-sm" data-synctab="conflicts">⚠️ Xung đột &amp; Ghim ngoại tuyến</button>
        <button class="btn btn-sm" data-synctab="qr">📷 Ghép nối QR &amp; Quét ISBN</button>
        <button class="btn btn-sm" data-synctab="backends">☁️ WebDAV / S3 / R2 / rclone</button>
      </div>
      <div id="kasSyncModalBody" style="padding:14px 16px;overflow:auto;flex:1;"></div>
    </div>
  `;
  document.body.appendChild(modal);
  modal.querySelector('#kasSyncModalClose').addEventListener('click', () => {
    stopCameraScanner();
    modal.style.display = 'none';
  });
  modal.querySelectorAll('[data-synctab]').forEach((btn) => {
    btn.addEventListener('click', () => {
      stopCameraScanner();
      renderSyncTab(btn.getAttribute('data-synctab'));
    });
  });
  return modal;
}

export async function openSyncCenterModal(initialTab = 'lan') {
  const modal = ensureSyncModal();
  modal.style.display = 'flex';
  await renderSyncTab(initialTab);
}

async function renderSyncTab(tab) {
  const body = document.getElementById('kasSyncModalBody');
  if (!body) return;
  body.innerHTML = '<div style="opacity:.7;">Đang tải trạng thái đồng bộ...</div>';

  if (tab === 'lan') {
    const [overview, opSt] = await Promise.all([
      apiJson('/api/sync/status').catch(() => ({ peers: [], pinned: [], open_conflicts: [], recent_runs: [] })),
      apiJson('/api/sync/oplog/status').catch(() => ({ total_ops: 0, tombstone_ops: 0 })),
    ]);
    const isApk = Boolean(globalThis.KASAndroid);
    body.innerHTML = `
      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:14px;">
        <div style="border:1px solid var(--border,#2d3648);border-radius:10px;padding:12px;">
          <h4 style="margin:0 0 8px;">PC ↔ Android LAN Delta Sync</h4>
          <input id="kasLanSyncUrl" placeholder="http://192.168.1.10:8765" style="width:100%;margin-bottom:6px;padding:6px 8px;border-radius:6px;border:1px solid var(--border,#2d3648);background:var(--bg,#0c0e12);color:inherit;" />
          <input id="kasLanSyncToken" placeholder="X-KAS-LAN-Token (nếu ghép nối ngoài loopback)" style="width:100%;margin-bottom:6px;padding:6px 8px;border-radius:6px;border:1px solid var(--border,#2d3648);background:var(--bg,#0c0e12);color:inherit;" />
          <label style="display:flex;gap:6px;align-items:center;font-size:12px;margin-bottom:8px;">
            <input type="checkbox" id="kasLanPinnedOnly" /> Chỉ kéo tệp đã ghim ngoại tuyến (Offline Pinning)
          </label>
          <div style="display:flex;gap:6px;flex-wrap:wrap;">
            <button id="btnLanSyncDry" class="btn btn-sm">🔍 Chạy thử (Delta)</button>
            <button id="btnLanSyncExec" class="btn btn-sm btn-primary">⚡ Đồng bộ 2 chiều ngay</button>
            ${isApk ? '<button id="btnLanScheduleBg" class="btn btn-sm">🕒 Bật đồng bộ nền Wi-Fi (30p)</button>' : ''}
          </div>
        </div>
        <div style="border:1px solid var(--border,#2d3648);border-radius:10px;padding:12px;">
          <h4 style="margin:0 0 8px;">Local ↔ Đám mây Bisync (3-Way Merge)</h4>
          <select id="kasBisyncKind" style="width:100%;margin-bottom:6px;padding:6px;border-radius:6px;border:1px solid var(--border,#2d3648);background:var(--bg,#0c0e12);color:inherit;">
            <option value="gdrive">Google Drive (Changes API)</option>
            <option value="webdav">WebDAV / Nextcloud / OwnCloud</option>
            <option value="s3">S3 / Cloudflare R2 / MinIO</option>
            <option value="rclone">rclone (OneDrive / Dropbox / MEGA / SFTP)</option>
          </select>
          <input id="kasBisyncRoot" placeholder="Folder ID Drive / webdav://... / s3://bucket / rclone:remote:dir" style="width:100%;margin-bottom:8px;padding:6px 8px;border-radius:6px;border:1px solid var(--border,#2d3648);background:var(--bg,#0c0e12);color:inherit;" />
          <div style="display:flex;gap:6px;flex-wrap:wrap;">
            <button id="btnBisyncDry" class="btn btn-sm">🔍 Xem kế hoạch 3-way</button>
            <button id="btnBisyncExec" class="btn btn-sm btn-primary">☁️ Thực thi Bisync</button>
          </div>
        </div>
      </div>
      <div id="kasSyncResultBox" style="margin-top:12px;font-family:monospace;font-size:12px;white-space:pre-wrap;background:rgba(0,0,0,.22);padding:10px;border-radius:8px;max-height:240px;overflow:auto;">Tệp ghim ngoại tuyến: ${(overview.pinned || []).length} | Xung đột đang mở: ${(overview.open_conflicts || []).length} | HLC Oplog: ${opSt.total_ops || 0} ops (${opSt.tombstone_ops || 0} bia mộ) | Lần đồng bộ gần nhất: ${(overview.recent_runs || []).length}</div>
    `;
    const outBox = body.querySelector('#kasSyncResultBox');
    const runLan = async (execute) => {
      const url = body.querySelector('#kasLanSyncUrl').value.trim();
      const token = body.querySelector('#kasLanSyncToken').value.trim();
      const pinnedOnly = body.querySelector('#kasLanPinnedOnly').checked;
      outBox.textContent = 'Đang chạy đồng bộ LAN Delta Sync...';
      try {
        const res = await apiJson('/api/sync/lan/run', {
          method: 'POST',
          body: JSON.stringify({ remote_url: url, lan_token: token, execute, pinned_only: pinnedOnly, sync_metadata: true }),
        });
        outBox.textContent = JSON.stringify(res, null, 2);
      } catch (err) {
        outBox.textContent = `Lỗi: ${err.message}`;
      }
    };
    body.querySelector('#btnLanSyncDry').onclick = () => runLan(false);
    body.querySelector('#btnLanSyncExec').onclick = () => runLan(true);
    const bgBtn = body.querySelector('#btnLanScheduleBg');
    if (bgBtn && globalThis.KASAndroid && typeof globalThis.KASAndroid.scheduleBackgroundLanSync === 'function') {
      bgBtn.onclick = () => {
        const url = body.querySelector('#kasLanSyncUrl').value.trim();
        const token = body.querySelector('#kasLanSyncToken').value.trim();
        const ok = globalThis.KASAndroid.scheduleBackgroundLanSync(30, url, token, true);
        toastMsg(ok ? 'Đã bật đồng bộ nền Wi-Fi định kỳ mỗi 30 phút!' : 'Không thể lên lịch JobScheduler.');
      };
    }
    const runBi = async (execute) => {
      const kind = body.querySelector('#kasBisyncKind').value;
      const root = body.querySelector('#kasBisyncRoot').value.trim();
      outBox.textContent = 'Đang chạy Bisync 3 chiều...';
      try {
        const res = await apiJson('/api/sync/bisync', {
          method: 'POST',
          body: JSON.stringify({ remote_kind: kind, remote_root: root, execute }),
        });
        outBox.textContent = JSON.stringify(res, null, 2);
      } catch (err) {
        outBox.textContent = `Lỗi: ${err.message}`;
      }
    };
    body.querySelector('#btnBisyncDry').onclick = () => runBi(false);
    body.querySelector('#btnBisyncExec').onclick = () => runBi(true);
    return;
  }

  if (tab === 'oplog') {
    const st = await apiJson('/api/sync/oplog/status').catch(() => ({
      ok: false,
      schema_version: 9,
      device_id: 'kas-local',
      clock: { wall_ms: 0, logical: 0, device_id: 'kas-local' },
      total_ops: 0,
      tombstone_ops: 0,
      by_entity_type: {},
      watermarks: [],
    }));
    const clk = st.clock || {};
    const typeEntries = Object.entries(st.by_entity_type || {});
    const wms = Array.isArray(st.watermarks) ? st.watermarks : [];
    let lastDeltaJson = '';

    body.innerHTML = `
      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px;margin-bottom:12px;">
        <div style="border:1px solid var(--border,#2d3648);border-radius:8px;padding:10px;">
          <div style="font-size:11px;opacity:.75;">Lược đồ SQLite WAL</div>
          <div style="font-size:15px;font-weight:600;margin-top:2px;">Schema v${escHtml(st.schema_version || 9)}</div>
        </div>
        <div style="border:1px solid var(--border,#2d3648);border-radius:8px;padding:10px;">
          <div style="font-size:11px;opacity:.75;">Đồng hồ HLC cục bộ</div>
          <div style="font-size:12px;font-family:monospace;margin-top:2px;">(${escHtml(clk.wall_ms || 0)}, ${escHtml(clk.logical || 0)}) · ${escHtml(clk.device_id || st.device_id || 'kas-local')}</div>
        </div>
        <div style="border:1px solid var(--border,#2d3648);border-radius:8px;padding:10px;">
          <div style="font-size:11px;opacity:.75;">Tổng thao tác / Bia mộ</div>
          <div style="font-size:15px;font-weight:600;margin-top:2px;">${escHtml(st.total_ops || 0)} ops · ${escHtml(st.tombstone_ops || 0)} tombstones</div>
        </div>
      </div>

      <div style="font-size:12px;margin-bottom:10px;display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
        <span style="opacity:.75;">Phân bố thực thể:</span>
        ${
          typeEntries.length === 0
            ? '<span style="opacity:.65;">Chưa có thao tác nào trong sync_oplog.</span>'
            : typeEntries
                .map(
                  ([k, v]) =>
                    `<span style="border:1px solid var(--border,#2d3648);border-radius:999px;padding:2px 8px;font-size:11px;">${escHtml(k)}: <strong>${escHtml(v)}</strong></span>`
                )
                .join('')
        }
      </div>

      <div style="border:1px solid var(--border,#2d3648);border-radius:10px;padding:10px;margin-bottom:12px;">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;flex-wrap:wrap;gap:6px;">
          <strong>📍 Mốc đồng bộ ngang hàng (Peer Watermarks · ${wms.length})</strong>
          <button id="btnOplogRefresh" class="btn btn-sm">🔄 Làm mới</button>
        </div>
        ${
          wms.length === 0
            ? '<div style="font-size:12px;opacity:.7;">Chưa ghi nhận peer ngang hàng nào.</div>'
            : `<table style="width:100%;border-collapse:collapse;font-size:12px;">
                <thead>
                  <tr style="text-align:left;border-bottom:1px solid var(--border,#2d3648);opacity:.75;">
                    <th style="padding:4px 6px;">Peer ID</th>
                    <th style="padding:4px 6px;">Mốc HLC cuối</th>
                    <th style="padding:4px 6px;">Cập nhật lúc</th>
                  </tr>
                </thead>
                <tbody>
                  ${wms
                    .map(
                      (w) => `
                    <tr style="border-bottom:1px solid rgba(255,255,255,.06);">
                      <td style="padding:4px 6px;"><strong>${escHtml(w.peer_id)}</strong></td>
                      <td style="padding:4px 6px;font-family:monospace;">(${escHtml(w.last_hlc_wall_ms)}, ${escHtml(w.last_hlc_logical)}, ${escHtml(w.last_device_id)})</td>
                      <td style="padding:4px 6px;opacity:.8;">${escHtml(w.updated_at || '')}</td>
                    </tr>`
                    )
                    .join('')}
                </tbody>
              </table>`
        }
      </div>

      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:12px;">
        <div style="border:1px solid var(--border,#2d3648);border-radius:10px;padding:12px;">
          <h4 style="margin:0 0 8px;">📤 Xuất Delta &amp; Nén nhật ký an toàn</h4>
          <input id="kasOplogPeerInput" placeholder="Mã peer đích (vd: android-pixel; để trống = xuất tất cả)" style="width:100%;margin-bottom:8px;padding:6px 8px;border-radius:6px;border:1px solid var(--border,#2d3648);background:var(--bg,#0c0e12);color:inherit;" />
          <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:10px;">
            <button id="btnOplogExport" class="btn btn-sm btn-primary">📤 Xuất Delta JSON</button>
            <button id="btnOplogDownload" class="btn btn-sm" disabled>💾 Tải tệp JSON</button>
          </div>
          <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
            <label style="font-size:12px;">Giữ bia mộ (ngày):</label>
            <input id="kasOplogKeepDays" type="number" min="1" value="90" style="width:76px;padding:4px 6px;border-radius:6px;border:1px solid var(--border,#2d3648);background:var(--bg,#0c0e12);color:inherit;" />
            <button id="btnOplogCompact" class="btn btn-sm">🗜️ Nén nhật ký</button>
          </div>
        </div>

        <div style="border:1px solid var(--border,#2d3648);border-radius:10px;padding:12px;">
          <h4 style="margin:0 0 8px;">📥 Áp dụng Delta từ Thiết bị khác (Hội tụ SEC)</h4>
          <textarea id="kasOplogApplyInput" rows="4" placeholder='Dán gói JSON delta {"ops": [...], "peer_id": "..."}' style="width:100%;margin-bottom:8px;padding:6px 8px;border-radius:6px;border:1px solid var(--border,#2d3648);background:var(--bg,#0c0e12);color:inherit;font-family:monospace;font-size:11.5px;"></textarea>
          <button id="btnOplogApply" class="btn btn-sm btn-primary">📥 Áp dụng Delta (Lũy đẳng)</button>
        </div>
      </div>

      <pre id="kasOplogOutput" style="margin-top:12px;font-family:monospace;font-size:12px;white-space:pre-wrap;background:rgba(0,0,0,.22);padding:10px;border-radius:8px;max-height:200px;overflow:auto;">Sẵn sàng thao tác trên nhật ký HLC/CRDT Schema v9.</pre>
    `;

    const out = body.querySelector('#kasOplogOutput');
    const dlBtn = body.querySelector('#btnOplogDownload');

    body.querySelector('#btnOplogRefresh').onclick = () => renderSyncTab('oplog');

    body.querySelector('#btnOplogExport').onclick = async () => {
      const peer = body.querySelector('#kasOplogPeerInput').value.trim();
      const qs = new URLSearchParams();
      if (peer) qs.set('peer_id', peer);
      out.textContent = 'Đang xuất lô delta HLC/CRDT...';
      try {
        const delta = await apiJson(`/api/sync/oplog/delta${qs.toString() ? `?${qs.toString()}` : ''}`);
        lastDeltaJson = JSON.stringify(delta, null, 2);
        out.textContent = lastDeltaJson;
        if (dlBtn) dlBtn.disabled = false;
        toastMsg(`Đã xuất ${delta.count || 0} thao tác HLC/CRDT!`);
      } catch (err) {
        out.textContent = `Lỗi xuất delta: ${err.message}`;
      }
    };

    if (dlBtn) {
      dlBtn.onclick = () => {
        if (!lastDeltaJson) return;
        const peer = (body.querySelector('#kasOplogPeerInput').value.trim() || 'all').replace(/[^a-zA-Z0-9_-]/g, '_');
        const blob = new Blob([lastDeltaJson], { type: 'application/json;charset=utf-8' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `kas_oplog_delta_${peer}.json`;
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      };
    }

    body.querySelector('#btnOplogCompact').onclick = async () => {
      const days = Math.max(1, Number(body.querySelector('#kasOplogKeepDays').value || 90));
      out.textContent = 'Đang nén các bản ghi LWW cũ...';
      try {
        const res = await apiJson('/api/sync/oplog/compact', {
          method: 'POST',
          body: JSON.stringify({ keep_tombstone_days: days }),
        });
        out.textContent = JSON.stringify(res, null, 2);
        toastMsg(`Đã nén xong: xóa ${res.removed_superseded || 0} op cũ.`);
        setTimeout(() => renderSyncTab('oplog'), 450);
      } catch (err) {
        out.textContent = `Lỗi nén nhật ký: ${err.message}`;
      }
    };

    body.querySelector('#btnOplogApply').onclick = async () => {
      const raw = body.querySelector('#kasOplogApplyInput').value.trim();
      if (!raw) {
        out.textContent = 'Vui lòng dán gói delta JSON hợp lệ trước khi áp dụng.';
        return;
      }
      let parsed;
      try {
        parsed = JSON.parse(raw);
      } catch (err) {
        out.textContent = `JSON không hợp lệ: ${err.message}`;
        return;
      }
      out.textContent = 'Đang áp dụng delta HLC/CRDT...';
      try {
        const res = await apiJson('/api/sync/oplog/apply', {
          method: 'POST',
          body: JSON.stringify(parsed),
        });
        out.textContent = JSON.stringify(res, null, 2);
        toastMsg(`Đã áp dụng ${res.inserted_ops || 0} op mới (trùng: ${res.duplicate_ops || 0}).`);
        setTimeout(() => renderSyncTab('oplog'), 450);
      } catch (err) {
        out.textContent = `Lỗi áp dụng delta: ${err.message}`;
      }
    };
    return;
  }

  if (tab === 'conflicts') {
    const [cData, pData] = await Promise.all([
      apiJson('/api/sync/conflicts?status=open').catch(() => ({ conflicts: [] })),
      apiJson('/api/sync/pins').catch(() => ({ pins: [] })),
    ]);
    const confs = cData.conflicts || [];
    const pins = pData.pins || [];
    body.innerHTML = `
      <h4 style="margin:0 0 8px;">⚠️ Xung đột Đồng bộ đang mở (${confs.length})</h4>
      ${
        confs.length === 0
          ? '<p style="opacity:.75;">Không có xung đột nào cần giải quyết.</p>'
          : confs
              .map(
                (c) => `
          <div style="border:1px solid var(--border,#2d3648);border-radius:8px;padding:10px;margin-bottom:8px;">
            <div><strong>${escHtml(c.rel_path)}</strong> <small style="opacity:.7;">(${escHtml(c.reason)} · peer: ${escHtml(c.peer_id)})</small></div>
            <div style="font-size:12px;opacity:.8;margin:4px 0;">Local: ${escHtml((c.local_sha256 || '').slice(0, 12))} | Remote: ${escHtml((c.remote_sha256 || '').slice(0, 12))}</div>
            <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:6px;">
              <button class="btn btn-sm" data-resolve="${escHtml(c.conflict_id)}" data-strat="keep_local">Giữ bản Cục bộ</button>
              <button class="btn btn-sm" data-resolve="${escHtml(c.conflict_id)}" data-strat="keep_remote">Giữ bản Từ xa (sao lưu cũ)</button>
              <button class="btn btn-sm btn-primary" data-resolve="${escHtml(c.conflict_id)}" data-strat="keep_both">Giữ cả hai bản</button>
            </div>
          </div>`
              )
              .join('')
      }
      <hr style="border-color:var(--border,#2d3648);margin:14px 0;" />
      <h4 style="margin:0 0 8px;">📌 Tệp / Thư mục đã ghim ngoại tuyến (${pins.length})</h4>
      <div style="display:flex;gap:6px;margin-bottom:8px;">
        <input id="kasPinPathInput" placeholder="Đường dẫn tương đối cần ghim (vd: [01] HỌC THUẬT/GiaoTrinh.pdf)" style="flex:1;padding:6px 8px;border-radius:6px;border:1px solid var(--border,#2d3648);background:var(--bg,#0c0e12);color:inherit;" />
        <button id="kasPinAddBtn" class="btn btn-sm btn-primary">📌 Ghim ngoại tuyến</button>
      </div>
      <div>
        ${pins
          .map(
            (p) =>
              `<div style="display:flex;justify-content:space-between;align-items:center;padding:6px 8px;border-bottom:1px solid rgba(255,255,255,.06);">
                <span>📌 ${escHtml(p.rel_path)}</span>
                <button class="btn btn-sm" data-unpin="${escHtml(p.rel_path)}" data-peer="${escHtml(p.peer_id)}">Bỏ ghim</button>
              </div>`
          )
          .join('')}
      </div>
    `;
    body.querySelectorAll('[data-resolve]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        try {
          await apiJson('/api/sync/conflicts/resolve', {
            method: 'POST',
            body: JSON.stringify({
              conflict_id: btn.getAttribute('data-resolve'),
              strategy: btn.getAttribute('data-strat'),
            }),
          });
          toastMsg('Đã giải quyết xung đột an toàn!');
          renderSyncTab('conflicts');
        } catch (err) {
          toastMsg(`Lỗi: ${err.message}`);
        }
      });
    });
    body.querySelector('#kasPinAddBtn').onclick = async () => {
      const p = body.querySelector('#kasPinPathInput').value.trim();
      if (!p) return;
      await apiJson('/api/sync/pin', { method: 'POST', body: JSON.stringify({ path: p, pinned: true }) });
      renderSyncTab('conflicts');
    };
    body.querySelectorAll('[data-unpin]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        await apiJson('/api/sync/pin', {
          method: 'POST',
          body: JSON.stringify({ path: btn.getAttribute('data-unpin'), peer_id: btn.getAttribute('data-peer'), pinned: false }),
        });
        renderSyncTab('conflicts');
      });
    });
    return;
  }

  if (tab === 'qr') {
    const qrData = await apiJson('/api/android/pairing-qr').catch(() => ({ ok: false }));
    body.innerHTML = `
      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:14px;">
        <div style="border:1px solid var(--border,#2d3648);border-radius:10px;padding:12px;text-align:center;">
          <h4 style="margin:0 0 8px;">Mã QR Ghép nối PC ↔ Android</h4>
          <div style="display:inline-block;padding:8px;background:#fff;border-radius:10px;">${qrData.qr_svg || '<em>Không tạo được QR</em>'}</div>
          <div style="margin-top:8px;font-size:13px;">Mã PIN 6 số: <strong>${escHtml(qrData.pin || '------')}</strong></div>
          <div style="font-size:11px;opacity:.75;word-break:break-all;">${escHtml(qrData.pair_uri || '')}</div>
          <button id="btnRotateQrPin" class="btn btn-sm" style="margin-top:8px;">🔄 Đổi mã QR &amp; PIN mới</button>
        </div>
        <div style="border:1px solid var(--border,#2d3648);border-radius:10px;padding:12px;">
          <h4 style="margin:0 0 8px;">📷 Quét QR Ghép nối hoặc Mã vạch ISBN Sách</h4>
          <video id="kasScannerVideo" playsinline muted style="width:100%;max-height:190px;background:#000;border-radius:8px;display:none;"></video>
          <div style="display:flex;gap:6px;flex-wrap:wrap;margin:8px 0;">
            <button id="btnStartCamScan" class="btn btn-sm btn-primary">📷 Mở Camera quét QR / ISBN</button>
            <button id="btnStopCamScan" class="btn btn-sm">⏹ Tắt Camera</button>
          </div>
          <input id="kasManualScanInput" placeholder="Hoặc dán kas://pair?... hoặc mã ISBN-13 (978...)" style="width:100%;margin-bottom:6px;padding:6px 8px;border-radius:6px;border:1px solid var(--border,#2d3648);background:var(--bg,#0c0e12);color:inherit;" />
          <button id="btnApplyScanPayload" class="btn btn-sm">✅ Xử lý mã đã quét / nhập</button>
          <pre id="kasScanOutput" style="margin-top:8px;font-size:12px;white-space:pre-wrap;max-height:140px;overflow:auto;"></pre>
        </div>
      </div>
    `;
    body.querySelector('#btnRotateQrPin').onclick = async () => {
      await apiJson('/api/android/pairing-qr?rotate=1').catch(() => {});
      renderSyncTab('qr');
    };
    const out = body.querySelector('#kasScanOutput');
    const handleScanned = async (val) => {
      const code = String(val || '').trim();
      if (!code) return;
      out.textContent = `Đã nhận mã: ${code}`;
      if (code.startsWith('kas://pair')) {
        if (globalThis.KASAndroid && typeof globalThis.KASAndroid.connectWithQrPayload === 'function') {
          globalThis.KASAndroid.connectWithQrPayload(code);
        } else {
          out.textContent = `Chuỗi ghép nối PC hợp lệ: ${code}`;
        }
        return;
      }
      // Tra cứu ISBN sách giấy tự động qua động cơ Citations v2.2
      try {
        const res = await apiJson('/api/citations/lookup', {
          method: 'POST',
          body: JSON.stringify({ isbn: code, text: code }),
        });
        out.textContent = JSON.stringify(res, null, 2);
      } catch (err) {
        out.textContent = `Lỗi tra cứu ISBN: ${err.message}`;
      }
    };
    body.querySelector('#btnApplyScanPayload').onclick = () =>
      handleScanned(body.querySelector('#kasManualScanInput').value);
    body.querySelector('#btnStopCamScan').onclick = () => {
      stopCameraScanner();
      body.querySelector('#kasScannerVideo').style.display = 'none';
    };
    body.querySelector('#btnStartCamScan').onclick = async () => {
      const video = body.querySelector('#kasScannerVideo');
      if (globalThis.KASAndroid && typeof globalThis.KASAndroid.requestCameraPermission === 'function') {
        globalThis.KASAndroid.requestCameraPermission();
      }
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        out.textContent = 'Trình duyệt không hỗ trợ Camera API; hãy nhập mã QR hoặc ISBN thủ công ở ô bên dưới.';
        return;
      }
      try {
        activeCameraStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' } });
        video.srcObject = activeCameraStream;
        video.style.display = 'block';
        await video.play();
        if ('BarcodeDetector' in globalThis) {
          const detector = new globalThis.BarcodeDetector({ formats: ['qr_code', 'ean_13', 'ean_8', 'code_128'] });
          out.textContent = 'Đang quét QR / mã vạch ISBN...';
          const tick = async () => {
            if (!activeCameraStream) return;
            try {
              const codes = await detector.detect(video);
              if (codes && codes.length > 0) {
                stopCameraScanner();
                video.style.display = 'none';
                body.querySelector('#kasManualScanInput').value = codes[0].rawValue;
                await handleScanned(codes[0].rawValue);
                return;
              }
            } catch (_) {}
            requestAnimationFrame(tick);
          };
          requestAnimationFrame(tick);
        } else {
          out.textContent = 'Camera đã bật nhưng trình duyệt chưa có BarcodeDetector; nhập mã vào ô dưới.';
        }
      } catch (err) {
        out.textContent = `Không mở được camera: ${err.message}`;
      }
    };
    return;
  }

  if (tab === 'backends') {
    const st = await apiJson('/api/backends/status').catch(() => ({ backends: {} }));
    const b = st.backends || {};
    body.innerHTML = `
      <div style="font-size:12.5px;margin-bottom:10px;opacity:.85;">
        Đang sẵn sàng: <strong>LocalFS</strong> · <strong>Google Drive</strong> · <strong>WebDAV/Nextcloud</strong> · <strong>S3/R2/MinIO</strong> · <strong>rclone</strong> (${b.rclone && b.rclone.available ? `có ${(b.rclone.remotes || []).length} remote` : 'chưa cài CLI'})
      </div>
      <div style="display:grid;gap:8px;">
        <select id="kasBeKind" style="padding:6px;border-radius:6px;border:1px solid var(--border,#2d3648);background:var(--bg,#0c0e12);color:inherit;">
          <option value="webdav">WebDAV / Nextcloud / OwnCloud</option>
          <option value="s3">S3 / Cloudflare R2 / MinIO</option>
          <option value="rclone">rclone (OneDrive / Dropbox / MEGA / SFTP)</option>
        </select>
        <input id="kasBeRoot" placeholder="webdavs://cloud.example.com/remote.php/dav/files/user/ | s3://bucket/prefix | rclone:onedrive:TaiLieu" style="padding:6px 8px;border-radius:6px;border:1px solid var(--border,#2d3648);background:var(--bg,#0c0e12);color:inherit;" />
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
          <input id="kasBeUser" placeholder="Username / Access Key / Endpoint URL (nếu S3/R2)" style="padding:6px 8px;border-radius:6px;border:1px solid var(--border,#2d3648);background:var(--bg,#0c0e12);color:inherit;" />
          <input id="kasBePass" type="password" placeholder="Password / Secret Key / Bearer Token" style="padding:6px 8px;border-radius:6px;border:1px solid var(--border,#2d3648);background:var(--bg,#0c0e12);color:inherit;" />
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button id="btnBeTest" class="btn btn-sm">🧪 Kiểm tra kết nối</button>
          <button id="btnBeAddVault" class="btn btn-sm btn-primary">➕ Thêm làm Kho KAS mới</button>
        </div>
        <pre id="kasBeOut" style="font-size:12px;white-space:pre-wrap;background:rgba(0,0,0,.22);padding:10px;border-radius:8px;max-height:200px;overflow:auto;"></pre>
      </div>
    `;
    const out = body.querySelector('#kasBeOut');
    body.querySelector('#btnBeTest').onclick = async () => {
      const kind = body.querySelector('#kasBeKind').value;
      const root = body.querySelector('#kasBeRoot').value.trim();
      const u = body.querySelector('#kasBeUser').value.trim();
      const p = body.querySelector('#kasBePass').value;
      const payload = { kind, root };
      if (kind === 'webdav') {
        if (u) payload.username = u;
        if (p) payload.password = p;
      } else if (kind === 's3') {
        if (u.startsWith('http')) payload.endpoint_url = u;
        else if (u) payload.access_key = u;
        if (p) payload.secret_key = p;
      }
      out.textContent = 'Đang kiểm tra kết nối đám mây...';
      try {
        const res = await apiJson('/api/backends/test', { method: 'POST', body: JSON.stringify(payload) });
        out.textContent = JSON.stringify(res, null, 2);
      } catch (err) {
        out.textContent = `Lỗi: ${err.message}`;
      }
    };
    body.querySelector('#btnBeAddVault').onclick = async () => {
      const kind = body.querySelector('#kasBeKind').value;
      const root = body.querySelector('#kasBeRoot').value.trim();
      if (!root) return;
      try {
        const res = await apiJson('/api/vaults/add', {
          method: 'POST',
          body: JSON.stringify({ source: root, backend: kind, activate: true }),
        });
        out.textContent = JSON.stringify(res, null, 2);
        toastMsg('Đã kết nối kho đám mây mới thành công!');
      } catch (err) {
        out.textContent = `Lỗi: ${err.message}`;
      }
    };
  }
}

function injectSyncToolbarButtons() {
  const host = document.getElementById('kasAcademicToolbar') || document.querySelector('#explorerPanel .toolbar');
  if (!host || document.getElementById('btnOpenSyncCenter')) return;
  const btnSync = document.createElement('button');
  btnSync.id = 'btnOpenSyncCenter';
  btnSync.className = 'btn btn-sm';
  btnSync.textContent = '🔄 Đồng bộ & Đám mây';
  btnSync.onclick = () => openSyncCenterModal('lan');
  host.appendChild(btnSync);

  const btnQr = document.createElement('button');
  btnQr.id = 'btnOpenQrScanner';
  btnQr.className = 'btn btn-sm';
  btnQr.textContent = '📷 QR / ISBN';
  btnQr.onclick = () => openSyncCenterModal('qr');
  host.appendChild(btnQr);

  if (globalThis.KASAndroid && typeof globalThis.KASAndroid.openSafFolderPicker === 'function') {
    const btnSaf = document.createElement('button');
    btnSaf.id = 'btnAndroidSafPicker';
    btnSaf.className = 'btn btn-sm';
    btnSaf.textContent = '📂 Chọn thư mục SAF';
    btnSaf.onclick = () => globalThis.KASAndroid.openSafFolderPicker();
    host.appendChild(btnSaf);
  }
}

function wireAndroidNativeCallbacks() {
  globalThis.kasOnSafFolderSelected = (uri, label) => {
    toastMsg(`Đã cấp quyền thư mục SAF: ${label || uri}`);
  };
  globalThis.kasOnSharedFilesReceived = (items) => {
    if (Array.isArray(items) && items.length > 0) {
      toastMsg(`Share-to-KAS: đã nhận ${items.length} mục vào Inbox!`);
    }
  };
  if (globalThis.KASAndroid && typeof globalThis.KASAndroid.consumeSharedInboxQueue === 'function') {
    try {
      const queued = JSON.parse(globalThis.KASAndroid.consumeSharedInboxQueue() || '[]');
      if (Array.isArray(queued) && queued.length > 0) {
        globalThis.kasOnSharedFilesReceived(queued);
      }
    } catch (_) {}
  }
}

export function initSyncBackendsUi() {
  globalThis.KASSync = { openSyncCenterModal };
  wireAndroidNativeCallbacks();
  setTimeout(injectSyncToolbarButtons, 400);
}
