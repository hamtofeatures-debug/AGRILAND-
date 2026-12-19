/**
 * AGRILAND offline manager.
 *  - Writes made while offline are queued in IndexedDB and replayed when the server is reachable.
 *  - The database is per user (agriland-offline-<userId>) so a shared phone never mixes accounts.
 *  - clearAll() wipes every queue, cache and linked-device record (called on logout).
 *  - Nothing from /api/ is ever cached by the service worker; only this queue is stored locally.
 */
(function () {
  'use strict';

  var DB_PREFIX = 'agriland-offline-';
  var STORE = 'sync_queue';
  var MAX_ATTEMPTS = 5;
  var db = null;
  var userId = null;
  var online = navigator.onLine;
  var syncing = false;
  var pendingCount = 0;

  function dbName() { return DB_PREFIX + userId; }

  function open() {
    return new Promise(function (resolve, reject) {
      var req = indexedDB.open(dbName(), 1);
      req.onupgradeneeded = function (e) {
        var d = e.target.result;
        if (!d.objectStoreNames.contains(STORE)) d.createObjectStore(STORE, { keyPath: 'id', autoIncrement: true });
      };
      req.onsuccess = function () { resolve(req.result); };
      req.onerror = function () { reject(req.error); };
    });
  }

  function tx(mode, fn) {
    return new Promise(function (resolve, reject) {
      var t = db.transaction(STORE, mode);
      var out = fn(t.objectStore(STORE));
      t.oncomplete = function () { resolve(out && out.result !== undefined ? out.result : undefined); };
      t.onerror = function () { reject(t.error); };
    });
  }

  function all() { return tx('readonly', function (s) { return s.getAll(); }); }
  function put(item) { return tx('readwrite', function (s) { return s.put(item); }); }
  function del(id) { return tx('readwrite', function (s) { return s.delete(id); }); }

  // ---- banner (only shown when there is something to say)
  function banner(text, kind) {
    var b = document.getElementById('offline-banner');
    if (!text) { if (b) b.style.transform = 'translateY(-100%)'; return; }
    if (!b) {
      b = document.createElement('div');
      b.id = 'offline-banner';
      b.style.cssText = 'position:fixed;top:0;left:0;right:0;z-index:9999;padding:8px 16px;text-align:center;' +
        'font-size:.85rem;font-weight:500;color:#fff;transition:transform .25s ease;';
      document.body.prepend(b);
    }
    b.style.background = kind === 'error' ? '#c1121f' : '#2d6a4f';
    b.textContent = text;
    b.style.transform = 'translateY(0)';
  }

  async function refreshBanner() {
    if (!db) return;
    pendingCount = (await all()).length;
    if (!online) banner('Offline – ' + (pendingCount ? pendingCount + ' item(s) saved on this device, ' : '') + 'they upload when you are back online.', 'error');
    else if (pendingCount) banner(pendingCount + ' item(s) waiting to upload…', 'info');
    else banner('');
  }

  async function reachable() {
    try {
      var res = await window.__agrilandRawFetch('/api/config', { cache: 'no-store' });
      return res.ok;
    } catch (e) { return false; }
  }

  async function sync() {
    if (syncing || !db) return;
    syncing = true;
    try {
      online = await reachable();
      if (!online) return;
      var items = await all();
      var uploaded = 0;
      for (var i = 0; i < items.length; i++) {
        var item = items[i];
        try {
          var res = await window.fetch(item.url, {
            method: item.method,
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(item.body)
          });
          if (res.ok) { await del(item.id); uploaded++; continue; }
          if (res.status === 401) break;                 // logged out: keep the queue
          if (res.status >= 500) break;                  // server error: keep retrying later
          item.attempts = (item.attempts || 0) + 1;      // client error (4xx): will never succeed
          if (item.attempts >= MAX_ATTEMPTS) {
            banner('Some offline items could not be uploaded (server rejected them). Please check and re-enter.', 'error');
            await del(item.id);
          } else await put(item);
        } catch (e) { break; }                           // network dropped again
      }
      if (uploaded) document.dispatchEvent(new CustomEvent('agriland:synced', { detail: { uploaded: uploaded } }));
    } finally {
      syncing = false;
      refreshBanner();
    }
  }

  window.AgrilandOffline = {
    async init(uid) {
      if (!window.indexedDB || uid == null) return;
      if (db && userId === uid) return;
      if (db) db.close();
      userId = uid;
      db = await open();
      window.addEventListener('online', function () { online = true; sync(); });
      window.addEventListener('offline', function () { online = false; refreshBanner(); });
      await refreshBanner();
      sync();
    },

    isOnline: function () { return online; },

    /** Store a write to replay later. Only same-origin /api/ paths are accepted. */
    async queueRequest(method, url, body) {
      if (!db || String(url).indexOf('/api/') !== 0) return false;
      await put({ method: method, url: url, body: body, attempts: 0, created_at: new Date().toISOString() });
      await refreshBanner();
      return true;
    },

    sync: sync,

    /** Remove all locally stored data for every account (used on logout). */
    async clearAll() {
      try { if (db) { db.close(); db = null; } } catch (e) {}
      try {
        if (indexedDB.databases) {
          var dbs = await indexedDB.databases();
          await Promise.all(dbs.filter(function (d) { return d.name && d.name.indexOf(DB_PREFIX) === 0; })
            .map(function (d) { return new Promise(function (r) { var q = indexedDB.deleteDatabase(d.name); q.onsuccess = q.onerror = q.onblocked = r; }); }));
        } else if (userId != null) {
          indexedDB.deleteDatabase(dbName());
        }
      } catch (e) {}
      try {
        if (window.caches) { var keys = await caches.keys(); await Promise.all(keys.filter(function (k) { return k.indexOf('agriland') === 0; }).map(function (k) { return caches.delete(k); })); }
      } catch (e) {}
      try {
        Object.keys(localStorage).filter(function (k) { return k.indexOf('agriland') === 0; }).forEach(function (k) { localStorage.removeItem(k); });
      } catch (e) {}
      userId = null;
      banner('');
    }
  };
})();
