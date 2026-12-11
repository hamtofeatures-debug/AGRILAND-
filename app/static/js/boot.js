/**
 * Start-up (no inline scripts: the page is served with a strict CSP).
 * - exposes the server-rendered config to the other scripts
 * - registers the service worker
 */
(function () {
  'use strict';
  var cfg = { lat: 2.7746, lng: 32.299, zoom: 12, region: '' };
  try {
    var node = document.getElementById('agriland-config');
    if (node) cfg = Object.assign(cfg, JSON.parse(node.textContent));
  } catch (e) {}
  window.AGRILAND_CONFIG = cfg;

  if ('serviceWorker' in navigator) {
    window.addEventListener('load', function () {
      navigator.serviceWorker.register('/sw.js').catch(function () {});
    });
  }
})();
