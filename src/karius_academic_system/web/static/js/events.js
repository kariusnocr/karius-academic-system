// KAS v2.0.0 — Máy khách SSE (`/api/events`): tiến độ tác vụ nền thời gian thực, tự kết nối lại (Last-Event-ID do trình duyệt tự gửi).

const listeners = new Set();
const jobs = new Map();
let source = null;
let backoff = 1000;

export function onJobUpdate(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

export function currentJobs() {
  return Array.from(jobs.values());
}

function emit(job) {
  jobs.set(job.job_id, job);
  listeners.forEach((fn) => { try { fn(job, currentJobs()); } catch (_) { /* bỏ qua lỗi của listener */ } });
}

export function connectEvents() {
  if (source || typeof EventSource === 'undefined') return;
  source = new EventSource('/api/events');
  source.addEventListener('job', (ev) => {
    try { emit(JSON.parse(ev.data)); backoff = 1000; } catch (_) { /* dữ liệu không hợp lệ */ }
  });
  source.onerror = () => {
    // 401 (khoá ứng dụng/chưa ghép nối LAN) cũng rơi vào đây → đóng và thử lại với độ trễ tăng dần.
    if (source) source.close();
    source = null;
    setTimeout(connectEvents, backoff);
    backoff = Math.min(30000, backoff * 2);
  };
}

export function disconnectEvents() {
  if (source) source.close();
  source = null;
}

/** Chạy tác vụ nền theo loại và theo dõi qua SSE. */
export async function runJob(kind, params = {}) {
  const r = await fetch('/api/jobs/run', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-KAS-Requested-With': 'fetch' },
    body: JSON.stringify({ kind, params }),
  });
  const data = await r.json().catch(() => ({}));
  if (r.ok) emit(data);
  return { ok: r.ok, data };
}

export async function cancelJob(jobId) {
  const r = await fetch(`/api/jobs/${encodeURIComponent(jobId)}/cancel`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-KAS-Requested-With': 'fetch' },
    body: '{}',
  });
  return r.ok;
}
