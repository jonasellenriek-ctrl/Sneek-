// Erst das Netz fragen, damit die Zahlen aktuell sind. Ohne Empfang den letzten Stand zeigen.
const SPEICHER = 'uebungsdepot-1';
self.addEventListener('install', e => e.waitUntil(caches.open(SPEICHER)
  .then(c => c.addAll(['./', 'daten.json', 'manifest.webmanifest', 'icon-180.png'])).then(() => self.skipWaiting())));
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));
self.addEventListener('fetch', e => {
  if (e.request.method !== 'GET' || new URL(e.request.url).origin !== location.origin) return;
  e.respondWith(fetch(e.request).then(r => {
    if (r.ok) { const k = r.clone(); e.waitUntil(caches.open(SPEICHER).then(c => c.put(e.request, k))); }
    return r;
  }).catch(() => caches.match(e.request, { ignoreSearch: true }).then(r => r || Response.error())));
});
