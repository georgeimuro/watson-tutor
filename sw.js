// Watson Tutor Service Worker — caches app shell, network-first for API calls
const CACHE_NAME = 'watson-tutor-v3';
const APP_SHELL = [
  './',
  './index.html',
  './manifest.json',
  './icon-180.png',
  './icon-192.png',
  './icon-512.png',
  './bookworm.jpg',
  './reader.jpg',
  './sherlock.svg',
  './kuroshiro-worker.js',
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then(cache => cache.addAll(APP_SHELL))
  );
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then(keys =>
      Promise.all(keys.filter(k => k !== CACHE_NAME).map(k => caches.delete(k)))
    )
  );
  clients.claim();
});

self.addEventListener('fetch', (event) => {
  const url = new URL(event.request.url);

  // API calls: always network (voice, Gemini)
  if (url.hostname !== location.hostname) {
    event.respondWith(fetch(event.request));
    return;
  }

  // App shell: network first, fall back to cache
  event.respondWith(
    fetch(event.request)
      .then(response => {
        // Only cache successful GETs. Caching a 404/5xx (or a non-GET) would poison the
        // offline cache — that stale error page would then be served when the user is offline.
        if (event.request.method === 'GET' && response.ok) {
          const clone = response.clone();
          caches.open(CACHE_NAME).then(cache => cache.put(event.request, clone));
        }
        return response;
      })
      .catch(() => caches.match(event.request))
  );
});
