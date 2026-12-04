// Service worker Kseni: pozwala dodać Ksenię do ekranu głównego jako aplikację.
// Zawsze pyta serwer (Ksenia i tak potrzebuje komputera); gdy serwera nie ma,
// pokazuje zapisaną stronę z ikonkami, żeby nie było pustego ekranu.
const CACHE = 'ksenia-v2';
const SHELL = ['/', '/ikona-192.png', '/manifest.webmanifest'];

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
      if (r.ok && SHELL.includes(u.pathname)) { const kopia = r.clone(); caches.open(CACHE).then(c => c.put(e.request, kopia)); }
      return r;
    }).catch(() => caches.match(e.request, { ignoreSearch: true }).then(r => r || caches.match('/')))
  );
});
