/* Karius Academic System (KAS) v3.0.0 — Android & Desktop PWA Service Worker */
const CACHE_NAME = 'kas-pwa-v3.0.0';
const SHELL_ASSETS = [
  '/',
  '/static/styles.css?v=3.0.0',
  '/static/app.js?v=3.0.0',
  '/static/js/main.js?v=3.0.0',
  '/static/js/academic_workspace.js',
  '/static/js/digitizer_studio.js',
  '/static/js/events.js',
  '/static/js/file_studio.js',
  '/static/js/knowledge_graph.js',
  '/static/js/mcp_security.js',
  '/static/js/rag_studio.js',
  '/static/js/search.js',
  '/static/js/second_brain_pro.js',
  '/static/js/sync_backends.js',
  '/static/js/virtual-list.js',
  '/static/icon.svg',
  '/manifest.webmanifest',
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(SHELL_ASSETS)).catch(() => {})
  );
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.pathname.startsWith('/api/')) return;
  event.respondWith(
    fetch(req)
      .then((res) => {
        if (res && res.status === 200 && url.origin === self.location.origin) {
          const copy = res.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(req, copy)).catch(() => {});
        }
        return res;
      })
      .catch(() => caches.match(req))
  );
});
