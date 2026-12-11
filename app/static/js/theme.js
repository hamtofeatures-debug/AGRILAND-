/* Applies the saved Light / Dark theme before the page paints, so there is no flash. */
(function () {
  'use strict';
  var KEY = 'agriland.theme';
  function apply(theme) {
    var t = theme === 'dark' ? 'dark' : 'light';
    var root = document.documentElement;
    root.setAttribute('data-theme', t);
    root.setAttribute('data-bs-theme', t);
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute('content', t === 'dark' ? '#0b1410' : '#0f4a22');
    return t;
  }
  var saved = 'light';
  try { saved = localStorage.getItem(KEY) || 'light'; } catch (e) {}
  apply(saved);
  window.AgrilandTheme = {
    apply: apply,
    current: function () { return document.documentElement.getAttribute('data-theme') || 'light'; },
    save: function (t) { try { localStorage.setItem(KEY, t); } catch (e) {} return apply(t); }
  };
})();
