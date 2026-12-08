const cacheName = 'tripsplit-shell-v1';
const offline = '/static/offline.html';
const shell = [
  offline, '/static/site.css', '/static/workspace.css', '/static/home.css',
  '/static/assets/app-icon-192.png', '/static/assets/app-icon-512.png',
  '/static/assets/dm-sans.ttf', '/static/assets/instrument-serif.ttf',
];

self.addEventListener('install', event => {
  event.waitUntil(caches.open(cacheName).then(cache => cache.addAll(shell)));
});

self.addEventListener('activate', event => {
  event.waitUntil(caches.keys().then(keys => Promise.all(keys
    .filter(key => key.startsWith('tripsplit-shell-') && key !== cacheName)
    .map(key => caches.delete(key)))));
});

self.addEventListener('fetch', event => {
  const {request} = event;
  if (request.method !== 'GET' || new URL(request.url).origin !== self.location.origin) return;
  if (request.mode === 'navigate') {
    event.respondWith(fetch(request).catch(async () => (await caches.match(offline)) || Response.error()));
  } else if (shell.includes(new URL(request.url).pathname)) {
    event.respondWith(fetch(request).catch(async () => (await caches.match(request)) || Response.error()));
  }
});
