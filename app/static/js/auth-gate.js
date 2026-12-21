/**
 * Google-only account gate, CSRF-aware fetch and SoilScan device linking.
 */
(function () {
  'use strict';

  if (!window.__agrilandRawFetch) window.__agrilandRawFetch = window.fetch.bind(window);
  var rawFetch = window.__agrilandRawFetch;
  window.AgrilandCsrf = window.AgrilandCsrf || { token: null };

  function el(id) { return document.getElementById(id); }

  // ------------------------------------------------------------ CSRF-aware fetch
  async function ensureCsrf(force) {
    if (window.AgrilandCsrf.token && !force) return window.AgrilandCsrf.token;
    try {
      var res = await rawFetch('/api/auth/csrf', { credentials: 'same-origin', cache: 'no-store' });
      var data = await res.json();
      window.AgrilandCsrf.token = (data && data.csrf_token) || null;
    } catch (e) {}
    return window.AgrilandCsrf.token;
  }

  var NO_CSRF = /\/api\/auth\/(google|csrf)(\?|$)/;
  var RESETS_TOKEN = /\/api\/auth\/(google|logout)(\?|$)/;

  window.fetch = async function (url, opts) {
    opts = Object.assign({}, opts || {});
    var u = String(url || '');
    var method = (opts.method || 'GET').toUpperCase();
    var mutating = method !== 'GET' && method !== 'HEAD' && method !== 'OPTIONS';
    var sameOriginApi = u.indexOf('/api/') === 0;
    opts.credentials = opts.credentials || 'same-origin';

    async function send(forceToken) {
      var o = Object.assign({}, opts);
      if (mutating && sameOriginApi && !NO_CSRF.test(u)) {
        var headers = new Headers(o.headers || {});
        var tok = await ensureCsrf(forceToken);
        if (tok) headers.set('X-CSRFToken', tok);
        o.headers = headers;
      }
      return rawFetch(u, o);
    }

    var res = await send(false);
    if (res.status === 400 && mutating && sameOriginApi) {
      try {
        var j = await res.clone().json();
        if (j && j.error === 'csrf_failed') res = await send(true);   // token rotated: retry once
      } catch (e) {}
    }
    if (RESETS_TOKEN.test(u)) window.AgrilandCsrf.token = null;
    if (res.status === 401 && sameOriginApi) {
      try {
        var j2 = await res.clone().json();
        if (j2 && j2.error === 'login_required' && window.AgrilandShowAuth) {
          window.AgrilandShowAuth(j2.message || 'Please log in again.');
        }
      } catch (e) {}
    }
    return res;
  };

  async function checkAuth() {
    try {
      var res = await rawFetch('/api/auth/me', { credentials: 'same-origin', cache: 'no-store' });
      return await res.json();
    } catch (e) {
      return { authenticated: false };
    }
  }

  // ------------------------------------------------------------ show / hide app
  function showApp(user) {
    var auth = el('auth-screen');
    var shell = el('app-shell');
    if (auth) auth.classList.add('hidden');
    if (shell) shell.style.display = '';
    window.AGRILAND_USER = user || null;
    window.AGRILAND_IS_ADMIN = !!(user && user.is_admin);
    document.body.classList.toggle('admin-shell', window.AGRILAND_IS_ADMIN);
    document.querySelectorAll('[data-admin-link]').forEach(function (link) {
      link.style.display = window.AGRILAND_IS_ADMIN ? '' : 'none';
    });
    if (user && window.AgrilandOffline) AgrilandOffline.init(user.id);
    restoreDevice();
    if (window.AgrilandMap && window.AgrilandMap.loadPlotsList) window.AgrilandMap.loadPlotsList();
    // Admins land on the admin dashboard as their main screen; everyone else on Home.
    if (window.AgrilandShowView) window.AgrilandShowView(user && user.is_admin ? 'admin' : 'home');
  }

  function showAuth(msg) {
    var auth = el('auth-screen');
    var shell = el('app-shell');
    if (auth) auth.classList.remove('hidden');
    if (shell) shell.style.display = 'none';
    document.body.classList.remove('admin-shell');
    document.querySelectorAll('[data-admin-link]').forEach(function (link) { link.style.display = 'none'; });
    setError(msg || '');
  }
  window.AgrilandShowAuth = showAuth;

  function setError(msg) {
    var err = el('auth-error');
    if (!err) return;
    err.style.display = msg ? 'block' : 'none';
    err.textContent = msg || '';
  }

  // ------------------------------------------------------------ Google sign-in (the only way in)
  var googleClientId = '';

  async function finishGoogle(credential) {
    setError('');
    try {
      var res = await window.fetch('/api/auth/google', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
        body: JSON.stringify({ credential: credential })
      });
      var data = {};
      try { data = await res.json(); } catch (e) { return setError('Server error (' + res.status + ').'); }
      if (!res.ok || !data.success) {
        setError(data.message || 'Google sign-in failed.');
        return prepareGoogle();            // the nonce is single-use: get a fresh one
      }
      showApp(data.user);
      if (window.AgrilandUpdateStepper) window.AgrilandUpdateStepper();
    } catch (e) {
      setError('Network error. Check your connection and try again.');
      prepareGoogle();
    }
  }

  // Ask the server for a one-time nonce, hand it to Google, and render the button.
  async function prepareGoogle() {
    if (!googleClientId || !window.google || !google.accounts || !google.accounts.id) return;
    var nonce = '';
    try {
      var res = await rawFetch('/api/auth/google/nonce', { credentials: 'same-origin', cache: 'no-store' });
      nonce = (await res.json()).nonce || '';
    } catch (e) {}
    if (!nonce) return setError('Could not start Google sign-in. Check your connection and reload.');
    google.accounts.id.initialize({
      client_id: googleClientId, nonce: nonce, auto_select: false, use_fedcm_for_prompt: true,
      callback: function (resp) { if (resp && resp.credential) finishGoogle(resp.credential); }
    });
    var host = el('google-signin-btn');
    if (host) {
      AgrilandClear(host);
      google.accounts.id.renderButton(host, { theme: 'filled_blue', size: 'large', shape: 'pill', text: 'continue_with', width: 300 });
    }
  }

  function loadGoogleButton(clientId) {
    var hint = el('google-hint');
    googleClientId = clientId || '';
    if (!googleClientId) {
      if (hint) hint.textContent = 'Sign-in is not available: Google Sign-In has not been configured on this server.';
      return;
    }
    if (hint) hint.textContent = 'New here? Your account is created automatically the first time you sign in.';
    if (window.google && google.accounts) return prepareGoogle();
    var s = document.createElement('script');
    s.src = 'https://accounts.google.com/gsi/client';
    s.async = true;
    s.onload = prepareGoogle;
    s.onerror = function () { setError('Could not load Google Sign-In. Check your connection and reload.'); };
    document.head.appendChild(s);
  }

  // ------------------------------------------------------------ SoilScan device linking
  function showDevice(code, calibration) {
    window.AGRILAND_DEVICE_CODE = code || null;
    var label = el('connected-device-label');
    if (label) label.textContent = code ? code + ' (linked)' : 'No device linked';
    var st = el('scan-status');
    if (st && code) st.textContent = 'Linked: ' + code;
    var soilStatus = el('soilscan-status');
    if (soilStatus) soilStatus.textContent = code ? 'Linked device: ' + code : 'No device linked — enter readings by hand';
    var badge = el('soilscan-cal-badge');
    if (badge) {
      badge.textContent = code ? (calibration || 'Not calibrated') : 'No device';
      badge.className = 'badge ' + (code && /^(Calibrated|Expires soon)$/.test(calibration || '') ? 'bg-success' : 'bg-secondary');
    }
  }

  async function restoreDevice() {
    if (window.AgrilandDevices) return window.AgrilandDevices.refresh();
    showDevice(null);
  }

  async function connectCode(code) {
    if (window.AgrilandDevices) return window.AgrilandDevices.register(code);
  }
  window.AgrilandShowDevice = showDevice;

  function loadScript(src) {
    return new Promise(function (resolve, reject) {
      var s = document.createElement('script');
      s.src = src; s.onload = resolve; s.onerror = reject;
      document.head.appendChild(s);
    });
  }

  async function startCameraScan() {
    var box = el('qr-reader');
    var st = el('scan-status');
    if (!box) return;
    function found(value) {
      if (el('scan-device-code')) el('scan-device-code').value = value;
      connectCode(value);
    }
    if ('BarcodeDetector' in window) {
      try {
        var stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' } });
        var video = document.createElement('video');
        video.setAttribute('playsinline', 'true');
        video.srcObject = stream;
        AgrilandClear(box);
        box.appendChild(video);
        await video.play();
        var detector = new BarcodeDetector({ formats: ['qr_code', 'code_128', 'code_39'] });
        var tick = async function () {
          if (!video.srcObject) return;
          try {
            var codes = await detector.detect(video);
            if (codes && codes[0] && codes[0].rawValue) {
              stream.getTracks().forEach(function (t) { t.stop(); });
              video.srcObject = null;
              AgrilandSetText(box, 'Code found');
              return found(codes[0].rawValue);
            }
          } catch (e) {}
          requestAnimationFrame(tick);
        };
        requestAnimationFrame(tick);
        if (st) st.textContent = 'Scanning… hold steady on the SoilScan label';
        return;
      } catch (e) {
        if (st) st.textContent = 'Camera blocked. Type the device code instead.';
        return;
      }
    }
    if (!window.Html5Qrcode) {
      if (st) st.textContent = 'Loading scanner…';
      try { await loadScript('/static/vendor/html5-qrcode/html5-qrcode.min.js'); }
      catch (e) { if (st) st.textContent = 'Scanner unavailable. Type the code instead.'; return; }
    }
    try {
      AgrilandClear(box);
      var qr = new Html5Qrcode('qr-reader');
      await qr.start({ facingMode: 'environment' }, { fps: 8, qrbox: 200 }, function (decoded) {
        qr.stop().catch(function () {});
        found(decoded);
      });
      if (st) st.textContent = 'Scanning QR on SoilScan…';
    } catch (e) {
      if (st) st.textContent = 'Could not open camera. Enter code manually.';
    }
  }

  // ------------------------------------------------------------ wire up
  document.addEventListener('DOMContentLoaded', async function () {
    var data = await checkAuth();
    if (data.authenticated && data.user) {
      await ensureCsrf();
      showApp(data.user);
    } else {
      showAuth();
    }

    if (el('btn-start-scan')) el('btn-start-scan').addEventListener('click', startCameraScan);
    if (el('btn-connect-code')) el('btn-connect-code').addEventListener('click', function () {
      connectCode((el('scan-device-code') || {}).value);
    });
    var tileSpora = el('tile-spora');
    if (tileSpora) tileSpora.addEventListener('click', function (e) {
      e.preventDefault();
      var fab = el('spora-fab');
      if (fab) fab.click();
    });

    try {
      var cfgRes = await rawFetch('/api/config', { cache: 'no-store' });
      var cfg = await cfgRes.json();
      loadGoogleButton(cfg.google_client_id || '');
    } catch (e) {
      loadGoogleButton('');
    }
  });

  window.AgrilandRequireAuth = checkAuth;
})();
