// Ksenia's service worker: allows adding Ksenia to the home screen as an app.
// Always asks the server (Ksenia needs the computer anyway); when there is no server,
// shows the saved page with icons so the screen is not blank.
const CACHE = 'ksenia-v9';
// the dog's layer pictures are part of the page: without them she would vanish offline
const DOG = [
  '/dog-rig.js', '/dog-rig.json', '/dog-shadow.webp', '/dog-tail.webp', '/dog-body.webp',
  '/dog-paw-left.webp', '/dog-paw-right.webp', '/dog-collar-pink.webp', '/dog-collar-blue.webp',
  '/dog-collar-green.webp', '/dog-tag.webp', '/dog-ear-left.webp', '/dog-ear-right.webp', '/dog-head.webp',
  '/dog-eyes-open.webp', '/dog-eyes-closed.webp', '/dog-eyes-happy.webp', '/dog-eyes-wide.webp',
  '/dog-eyes-sad.webp', '/dog-mouth-closed.webp', '/dog-mouth-open1.webp', '/dog-mouth-open2.webp',
  '/dog-mouth-open3.webp', '/dog-mouth-smile.webp', '/dog-mouth-sad.webp', '/dog-pupils.webp',
  '/dog-tongue.webp', '/dog-lids.webp', '/dog-brows-neutral.webp', '/dog-brows-raised.webp',
  '/dog-brows-worried.webp', '/dog-brows-relaxed.webp', '/dog-blush.webp'
];
const SHELL = ['/', '/ksenia.css', '/ksenia.js', '/icon-192.png', '/manifest.webmanifest', ...DOG];

self.addEventListener('install', e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(k => Promise.all(k.filter(n => n !== CACHE).map(n => caches.delete(n))))
    .then(() => self.clients.claim()));
});

self.addEventListener('fetch', e => {
  const u = new URL(e.request.url);
  if (e.request.method !== 'GET' || u.origin !== location.origin || u.pathname.startsWith('/api/')) return;
  e.respondWith(
    fetch(e.request).then(r => {
      if (r.ok && SHELL.includes(u.pathname)) { const copy = r.clone(); caches.open(CACHE).then(c => c.put(e.request, copy)); }
      return r;
    }).catch(() => caches.match(e.request, { ignoreSearch: true }).then(r => r || caches.match('/')))
  );
});
