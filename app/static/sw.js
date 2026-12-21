/**
 * AGRILAND service worker.
 * - App shell (HTML, own CSS/JS, vendored libraries) is cached so the app opens offline.
 * - /api/ is NEVER intercepted or cached: private data must not be stored by the worker,
 *   and offline writes are queued by offline.js instead.
 * - __BUILD__ is replaced by the server with a hash of the shell assets, so a deploy
 *   creates a new cache and old ones are deleted.
 */
const BUILD = '__BUILD__';
const SHELL_CACHE = 'agriland-shell-' + BUILD;
const TILE_CACHE = 'agriland-tiles-v1';
const TILE_LIMIT = 400;
const TILE_HOSTS = ['tile.openstreetmap.org', 'server.arcgisonline.com'];

const SHELL_URLS = [
    '/',
    '/static/manifest.json',
    '/static/icons/icon-192.png',
    '/static/icons/icon-512.png',
    '/static/img/logo.svg',
    '/static/img/spora-icon.svg',
    '/static/img/spora-logo.svg',
    '/static/css/agriland.css',
    '/static/css/spora-overlay.css',
    '/static/css/settings.css',
    '/static/js/theme.js',
    '/static/js/boot.js',
    '/static/js/safe-dom.js',
    '/static/js/offline.js',
    '/static/js/auth-gate.js',
    '/static/js/map.js',
    '/static/js/spora.js',
    '/static/js/nav.js',
    '/static/js/admin.js',
    '/static/js/extras.js',
    '/static/js/flow.js',
    '/static/js/settings.js',
    '/static/js/devices.js',
    '/static/js/soilscan_link.js',
    '/static/js/soilscan.js',
    '/static/js/calibration-admin.js',
    '/static/vendor/bootstrap/bootstrap.min.css',
    '/static/vendor/bootstrap/bootstrap.bundle.min.js',
    '/static/vendor/leaflet/leaflet.css',
    '/static/vendor/leaflet/leaflet.js',
    '/static/vendor/qrcode/qrcode.js',
    '/static/vendor/chartjs/chart.umd.min.js',
    '/static/vendor/fontawesome/css/all.min.css',
    '/static/vendor/fontawesome/webfonts/fa-solid-900.woff2',
    '/static/vendor/fontawesome/webfonts/fa-regular-400.woff2',
    '/static/vendor/fontawesome/webfonts/fa-brands-400.woff2',
];

self.addEventListener('install', (event) => {
    event.waitUntil(
        caches.open(SHELL_CACHE)
            .then((cache) => Promise.all(SHELL_URLS.map((u) => cache.add(u).catch(() => null))))
            .then(() => self.skipWaiting())
    );
});

self.addEventListener('activate', (event) => {
    event.waitUntil(
        caches.keys()
            .then((keys) => Promise.all(keys
                .filter((k) => k.startsWith('agriland') && k !== SHELL_CACHE && k !== TILE_CACHE)
                .map((k) => caches.delete(k))))
            .then(() => self.clients.claim())
    );
});

self.addEventListener('fetch', (event) => {
    const req = event.request;
    if (req.method !== 'GET') return;
    const url = new URL(req.url);

    if (url.origin === self.location.origin && url.pathname.startsWith('/api/')) return;   // never touch the API
    if (url.pathname === '/sw.js') return;
    if (url.pathname.startsWith('/media/')) return;   // private uploads (photos / videos): never cached here

    if (TILE_HOSTS.some((h) => url.hostname.endsWith(h))) {
        event.respondWith(tileStrategy(req));
        return;
    }
    if (url.origin !== self.location.origin) return;

    if (req.mode === 'navigate') {
        event.respondWith(networkFirstPage(req));
        return;
    }
    event.respondWith(cacheFirst(req));
});

async function networkFirstPage(req) {
    const cache = await caches.open(SHELL_CACHE);
    try {
        const res = await fetch(req);
        if (res && res.ok) cache.put('/', res.clone());
        return res;
    } catch (err) {
        return (await cache.match('/')) || new Response('Offline', { status: 503 });
    }
}

async function cacheFirst(req) {
    const cache = await caches.open(SHELL_CACHE);
    const hit = await cache.match(req, { ignoreSearch: false });
    if (hit) return hit;
    try {
        const res = await fetch(req);
        if (res && res.ok && new URL(req.url).pathname.startsWith('/static/')) cache.put(req, res.clone());
        return res;
    } catch (err) {
        return new Response('Offline', { status: 503, statusText: 'Offline' });
    }
}

async function tileStrategy(req) {
    const cache = await caches.open(TILE_CACHE);
    const hit = await cache.match(req);
    if (hit) return hit;
    try {
        const res = await fetch(req);
        // Only readable (CORS) responses are stored; opaque ones would waste storage quota.
        if (res && res.ok && res.type !== 'opaque') {
            cache.put(req, res.clone());
            trimCache(cache, TILE_LIMIT);
        }
        return res;
    } catch (err) {
        return new Response('', { status: 504 });
    }
}

async function trimCache(cache, limit) {
    const keys = await cache.keys();
    for (let i = 0; i < keys.length - limit; i++) await cache.delete(keys[i]);
}
