/**
 * Settings (gear in the top bar): theme, language, notifications, location, privacy, about.
 * Preferences are kept on this phone (localStorage); nothing here is sent to the server except the
 * explicit "delete my SPORA chats" action.
 */
(function () {
  'use strict';

  var KEYS = { alerts: 'agriland.alerts', sync: 'agriland.syncnote', country: 'agriland.country', region: 'agriland.region' };
  var lastView = 'home';

  function el(id) { return document.getElementById(id); }
  function get(key, fallback) {
    try { var v = localStorage.getItem(key); return v == null ? fallback : v; } catch (e) { return fallback; }
  }
  function put(key, value) { try { localStorage.setItem(key, value); } catch (e) {} }

  function say(id, msg, kind) {
    var n = el(id);
    if (!n) return;
    n.textContent = msg || '';
    n.className = 'small mt-2 ' + (kind === 'error' ? 'text-danger' : (kind === 'ok' ? 'text-success' : 'text-muted'));
  }

  // ---------------------------------------------------------------- theme
  function showTheme() {
    var t = window.AgrilandTheme ? window.AgrilandTheme.current() : 'light';
    el('theme-light').classList.toggle('on', t !== 'dark');
    el('theme-dark').classList.toggle('on', t === 'dark');
    el('set-theme-sub').textContent = t === 'dark' ? 'Dark mode' : 'Light mode';
  }

  function chooseTheme(t) {
    if (window.AgrilandTheme) window.AgrilandTheme.save(t);
    showTheme();
  }

  // ---------------------------------------------------------------- location (pre-fills the map form)
  function savedPlace() {
    return { country: get(KEYS.country, ''), region: get(KEYS.region, '') };
  }

  function applyLocationDefaults() {
    var p = savedPlace();
    var country = el('country'), region = el('region');
    if (country && !country.value && p.country) country.value = p.country;
    if (region && !region.value && p.region) region.value = p.region;
    var sub = el('set-location-sub');
    if (sub && (p.region || p.country)) sub.textContent = [p.region, p.country].filter(Boolean).join(', ');
    if (el('set-country')) el('set-country').value = p.country;
    if (el('set-region')) el('set-region').value = p.region;
  }

  function saveLocation() {
    var country = el('set-country').value.trim().slice(0, 100);
    var region = el('set-region').value.trim().slice(0, 100);
    put(KEYS.country, country);
    put(KEYS.region, region);
    // new defaults apply to the next parcel: replace what the map form holds now
    if (el('country')) el('country').value = country;
    if (el('region')) el('region').value = region;
    applyLocationDefaults();
    say('set-location-status', country || region ? 'Saved. New parcels start with this location.' : 'Cleared.', 'ok');
  }

  // ---------------------------------------------------------------- notifications
  function applyAlertsPref() {
    var block = el('profile-alerts-block');
    if (block) block.style.display = get(KEYS.alerts, 'on') === 'off' ? 'none' : '';
  }

  function showNotifyState() {
    el('set-alerts').checked = get(KEYS.alerts, 'on') !== 'off';
    el('set-syncnote').checked = get(KEYS.sync, 'off') === 'on' && typeof Notification !== 'undefined' && Notification.permission === 'granted';
  }

  async function toggleSync() {
    var box = el('set-syncnote');
    if (!box.checked) {
      put(KEYS.sync, 'off');
      say('set-notify-status', 'Sync notices are off.', 'ok');
      return;
    }
    if (typeof Notification === 'undefined') {
      box.checked = false;
      say('set-notify-status', 'This browser cannot show notifications.', 'error');
      return;
    }
    var permission = Notification.permission;
    if (permission === 'default') {
      try { permission = await Notification.requestPermission(); } catch (e) { permission = 'denied'; }
    }
    if (permission === 'granted') {
      put(KEYS.sync, 'on');
      say('set-notify-status', 'You will be told when saves made offline are synced.', 'ok');
    } else {
      box.checked = false;
      put(KEYS.sync, 'off');
      say('set-notify-status', 'Notifications are blocked for this site. Allow them in your browser settings, then try again.', 'error');
    }
  }

  function onSynced() {
    if (get(KEYS.sync, 'off') !== 'on') return;
    if (typeof Notification === 'undefined' || Notification.permission !== 'granted') return;
    try { new Notification('AGRILAND', { body: 'Your offline saves are synced.', icon: '/static/icons/icon-192.png' }); } catch (e) {}
  }

  // ---------------------------------------------------------------- privacy
  async function showPrivacy() {
    var n = el('set-privacy-ai');
    say('set-privacy-status', '');
    try {
      var r = await fetch('/api/spora/status');
      var d = await r.json();
      var note = d && d.ai && d.ai.note;
      n.textContent = note || 'SPORA answers from its built-in farm knowledge. Nothing you type is sent to an outside AI service.';
    } catch (e) {
      n.textContent = 'Could not check how SPORA answers right now.';
    }
  }

  async function deleteChats() {
    if (!window.confirm('Delete ALL your SPORA chats, with their photos and videos? This cannot be undone.')) return;
    try {
      var res = await fetch('/api/spora/chats', { method: 'DELETE' });
      var data = await res.json();
      if (!res.ok || !data.success) return say('set-privacy-status', data.message || 'Could not delete the chats.', 'error');
      say('set-privacy-status', data.deleted ? 'Deleted ' + data.deleted + ' chat' + (data.deleted > 1 ? 's' : '') + '.' : 'You have no saved chats.', 'ok');
    } catch (e) {
      say('set-privacy-status', 'Network problem. Nothing was deleted.', 'error');
    }
  }

  // ---------------------------------------------------------------- navigation
  function visibleViewName() {
    var views = document.querySelectorAll('.app-view');
    for (var i = 0; i < views.length; i++) {
      if (views[i].style.display !== 'none' && views[i].id) return views[i].id.replace('view-', '');
    }
    return 'home';
  }

  document.addEventListener('DOMContentLoaded', function () {
    var orig = window.AgrilandShowView;
    window.AgrilandShowView = function (name) {
      var current = visibleViewName();
      if (name === 'settings' && current.indexOf('set') !== 0) lastView = current;   // the back arrow returns here
      if (typeof orig === 'function') orig(name);
      if (name === 'settings') showTheme();
      if (name === 'setnotify') showNotifyState();
      if (name === 'setlocation') applyLocationDefaults();
      if (name === 'setprivacy') showPrivacy();
      if (name === 'profile') applyAlertsPref();
    };

    el('theme-light').addEventListener('click', function () { chooseTheme('light'); });
    el('theme-dark').addEventListener('click', function () { chooseTheme('dark'); });
    el('btn-settings-back').addEventListener('click', function () { window.AgrilandShowView(lastView || 'home'); });
    el('set-alerts').addEventListener('change', function () {
      put(KEYS.alerts, el('set-alerts').checked ? 'on' : 'off');
      applyAlertsPref();
      say('set-notify-status', el('set-alerts').checked ? 'Reminders are shown on your Profile.' : 'Reminders are hidden.', 'ok');
    });
    el('set-syncnote').addEventListener('change', toggleSync);
    el('btn-save-location').addEventListener('click', saveLocation);
    el('btn-delete-chats').addEventListener('click', deleteChats);
    document.addEventListener('agriland:synced', onSynced);

    showTheme();
    applyAlertsPref();
    applyLocationDefaults();
  });
})();
