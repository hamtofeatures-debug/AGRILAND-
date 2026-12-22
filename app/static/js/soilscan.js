/**
 * SoilScan connection for the whole app.
 *
 *   Settings > SoilScan   connect by Bluetooth or USB, test it, register / list devices, firmware settings
 *   Soil screen           reads pH, EC, NPK and moisture from the connected device and saves them
 *   Header gear           green dot = connected and calibrated, red dot = needs attention
 *
 * There is ONE live connection (AgrilandSoilScan). It stays open while the farmer moves between screens;
 * a reload or logout drops it. All wording follows the Master Package. Trust is decided by the server:
 * it checks the device serial, the calibration token, value ranges and the distance to the point.
 */
(function () {
  'use strict';

  var SL = window.SoilScanLink;
  var PREF = { method: 'agriland.ss.method', mode: 'agriland.ss.mode', auto: 'agriland.ss.autosave' };
  var MAX_DISTANCE_M = 50;

  // pH, EC, NPK, Moisture: same order and icons as the Master Package's read grid
  var PARAMS = [
    { key: 'ph', cmd: 'PH', label: 'pH', ic: 'ic-ph', icon: 'fa-droplet', fields: { ph: 'ph' } },
    { key: 'ec', cmd: 'EC', label: 'EC', ic: 'ic-ec', icon: 'fa-bolt', fields: { ec_ds_m: 'ec_ds_m' } },
    { key: 'npk', cmd: 'NPK', label: 'NPK', ic: 'ic-npk', icon: 'fa-flask',
      fields: { nitrate_n_ppm: 'nitrogen', phosphorus_ppm: 'phosphorus', potassium_ppm: 'potassium' } },
    { key: 'moisture', cmd: 'MOISTURE', label: 'Moisture', ic: 'ic-moist', icon: 'fa-water', fields: { moisture_pct: 'moisture' } }
  ];
  // a value is accepted only when it is steady: largest allowed (max - min) over three reads
  var SPREAD = { ph: 0.15, ec_ds_m: 0.1, moisture_pct: 2, nitrate_n_ppm: 6, phosphorus_ppm: 6, potassium_ppm: 12, temperature_c: 1 };
  var CAL_BADGE = { 'Calibrated': 'bg-success', 'Expires soon': 'bg-warning text-dark', 'Expired': 'bg-danger', 'Not calibrated': 'bg-secondary' };

  var session = null;
  var gps = null;
  var gpsFix = null;
  var gpsError = '';
  var lastKind = null;
  var currentView = 'home';
  var devices = [];
  var serverUrl = '';
  var requireCal = true;
  var newKey = null;               // { serial, key } shown once after register / new key
  var points = [];
  var busy = {};                   // per parameter: reading now
  var live = { values: {}, status: {}, cal: '' };
  var st = { status: 'disconnected', kind: '', serial: '', fw: '', caps: [], token: '', registered: false, yours: false,
             calibration: { ok: false, reason: '' }, device: null, error: '', lastRead: null, relay: true };

  function el(id) { return document.getElementById(id); }
  function pget(k, d) { try { var v = localStorage.getItem(k); return v == null ? d : v; } catch (e) { return d; } }
  function pset(k, v) { try { localStorage.setItem(k, v); } catch (e) {} }
  function h(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = String(text);
    return n;
  }
  function icon(cls) { var i = document.createElement('i'); i.className = cls; return i; }
  function clear(n) { while (n && n.firstChild) n.removeChild(n.firstChild); }
  function show(id, on) { var n = el(id); if (n) n.style.display = on ? '' : 'none'; }
  function say(id, msg, kind) {
    var n = el(id);
    if (!n) return;
    n.textContent = msg || '';
    n.className = 'small mt-2 ' + (kind === 'error' ? 'text-danger' : (kind === 'ok' ? 'text-success' : (kind === 'warn' ? 'text-warning' : 'text-muted')));
  }
  function isIphone() { return /iPhone|iPad|iPod/i.test(navigator.userAgent || ''); }
  function support() { return SL ? SL.support() : { secure: window.isSecureContext, bluetooth: false, usb: false, gps: !!navigator.geolocation }; }
  function fmtDate(iso) {
    if (!iso) return '';
    return new Date(iso).toLocaleDateString('en-US', { month: 'short', day: '2-digit', year: 'numeric' });
  }
  function fmtStamp(iso) {
    if (!iso) return 'never';
    var d = new Date(iso);
    var p = function (n) { return String(n).padStart(2, '0'); };
    return d.getUTCFullYear() + '-' + p(d.getUTCMonth() + 1) + '-' + p(d.getUTCDate()) + ' ' + p(d.getUTCHours()) + ':' + p(d.getUTCMinutes()) + ' UTC';
  }
  async function api(url, opts) {
    try {
      var res = await fetch(url, opts);
      var data = await res.json();
      return { ok: res.ok, status: res.status, data: data };
    } catch (e) {
      return { ok: false, status: 0, data: { message: 'Network problem. Try again.' } };
    }
  }

  // ---------------------------------------------------------------- shared state
  function snapshot() {
    return JSON.parse(JSON.stringify({ status: st.status, kind: st.kind, serial: st.serial, fw: st.fw, calibrationOk: st.calibration.ok,
      calibrationReason: st.calibration.reason, error: st.error, lastRead: st.lastRead }));
  }

  function emit() {
    updateDot();
    renderSettings();
    renderSoil();
    document.dispatchEvent(new CustomEvent('agriland:soilscan', { detail: snapshot() }));
  }

  function updateDot() {
    var dot = el('ss-dot');
    var tone = null;
    if (st.status === 'connected') tone = st.calibration.ok ? 'ok' : 'bad';
    else if (st.status === 'lost') tone = 'bad';
    if (dot) {
      dot.style.display = tone ? '' : 'none';
      dot.className = 'ss-dot ' + (tone || '');
      dot.title = tone === 'ok' ? 'SoilScan connected' : 'SoilScan needs attention';
    }
    var sub = el('set-soilscan-sub');
    if (sub) {
      sub.textContent = st.status === 'connected' ? st.serial + ' · ' + st.kind + (st.calibration.ok ? '' : ' · not calibrated')
        : (st.status === 'lost' ? 'Needs attention: reconnect' : 'Connect your device');
    }
  }

  // ---------------------------------------------------------------- connection
  function refusal(kind) {
    var sup = support();
    if (!sup.secure) return 'This page is not secure (HTTPS). Phones and browsers only allow Bluetooth, USB and GPS on HTTPS pages (or localhost). Open AGRILAND through an HTTPS address.';
    if (isIphone()) return 'Not supported on iPhone: use Wi-Fi mode.';
    if (kind === 'bluetooth' && !sup.bluetooth) return 'Bluetooth needs Chrome or Edge (not iPhone Safari).';
    if (kind === 'usb' && !sup.usb) return 'USB needs Chrome or Edge on a computer.';
    return '';
  }

  async function checkLink() {
    var r = await api('/api/devices/link-check', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ device_code: st.serial, token: st.token }) });
    if (!r.ok || !r.data.success) throw new Error(r.data.message || 'Could not check the SoilScan with the server.');
    var d = r.data;
    st.registered = !!d.registered;
    st.yours = !!d.yours;
    st.device = d.device || null;
    st.relay = d.relay_verification !== false;
    st.calibration = d.calibration ? { ok: !!d.calibration.ok, reason: d.calibration.reason || '', valid_until: d.calibration.valid_until }
      : { ok: false, reason: '' };
    return d;
  }

  async function connect(kind) {
    var why = refusal(kind);
    if (why) throw new Error(why);
    if (session) await disconnect(true);
    st.status = 'connecting';
    st.error = '';
    lastKind = kind;
    emit();
    var s = null;
    try {
      var transport = kind === 'usb' ? await SL.openUsb() : await SL.openBluetooth();
      s = SL.createSession(transport);
      s.onReading(onPushReading);
      s.onClose(function () { dropped(s); });
      var hello = await s.hello(kind === 'usb' ? 8 : 2, 1000);
      session = s;
      st.kind = kind === 'usb' ? 'USB' : 'Bluetooth';
      st.serial = String(hello.device || '').toUpperCase();
      st.fw = hello.fw || '';
      st.caps = (hello.caps || []).map(function (c) { return String(c).toUpperCase(); });
      st.token = hello.cal || '';
      var d = await checkLink();
      if (!d.registered || !d.yours) {
        var msg = d.message || (st.serial + ' is not registered to your account.');
        await disconnect(true);
        throw new Error(msg + ' Disconnected.');
      }
      st.status = 'connected';
      live = { values: {}, status: {}, cal: '' };
      reconnectAttempts = 0;
      startGps();
      say('ss-live-status', 'Waiting for probe…');
      if (currentView === 'soil') requestWakeLock();
      emit();
    } catch (err) {
      if (s && s !== session) { try { await s.close(); } catch (e) {} }
      st.status = 'disconnected';
      st.error = SL ? SL.describeError(err) : String(err.message || err);
      emit();
      throw new Error(st.error);
    }
  }

  async function disconnect(quiet) {
    var s = session;
    session = null;
    st.status = 'disconnected';
    st.error = '';
    st.registered = false;
    st.calibration = { ok: false, reason: '' };
    if (gps) gps.stop();
    releaseWakeLock();
    if (reconnectTimer) { clearTimeout(reconnectTimer); reconnectTimer = null; }
    reconnectAttempts = 0;
    if (s) { try { await s.close(); } catch (e) {} }
    if (!quiet) emit();
  }

  function dropped(s) {
    if (session !== s) return;                // closed on purpose
    session = null;
    st.status = 'lost';
    st.error = 'The SoilScan disconnected. The values already read are kept.';
    releaseWakeLock();
    emit();
    scheduleReconnect();
  }

  // ---------------------------------------------------------------- screen wake lock
  // Keep the phone awake while the Soil screen is open with a connected probe, so a mid-scan lock
  // cannot drop the active Bluetooth/USB view. iOS does not support the API; the call is optional.
  var wakeLock = null;
  async function requestWakeLock() {
    if (wakeLock || !('wakeLock' in navigator)) return;
    try { wakeLock = await navigator.wakeLock.request('screen'); } catch (e) { wakeLock = null; }
  }
  function releaseWakeLock() {
    if (!wakeLock) return;
    try { wakeLock.release(); } catch (e) {}
    wakeLock = null;
  }
  document.addEventListener('visibilitychange', function () {
    // The system releases wake locks when the page is hidden; take one again when it becomes visible.
    if (document.visibilityState === 'visible' && currentView === 'soil' && st.status === 'connected') requestWakeLock();
  });

  // ---------------------------------------------------------------- quiet auto-reconnect
  // Bluetooth drops in tall crops or when the farmer steps away. Retry quietly with backoff a few
  // times; a manual disconnect always cancels this.
  var reconnectTimer = null, reconnectAttempts = 0;
  function scheduleReconnect() {
    if (!lastKind || reconnectTimer || reconnectAttempts >= 5) return;
    reconnectAttempts++;
    var wait = Math.min(1000 * Math.pow(2, reconnectAttempts - 1), 15000);
    reconnectTimer = setTimeout(function () {
      reconnectTimer = null;
      if (session || st.status === 'connecting') return;
      say('ss-live-status', 'Reconnecting to the SoilScan…');
      connect(lastKind).then(function () { reconnectAttempts = 0; })
        .catch(function () {
          st.status = 'lost';
          st.error = 'The SoilScan disconnected. Reconnect will be attempted again shortly.';
          emit();
          scheduleReconnect();
        });
    }, wait);
  }

  async function recheck() {
    if (!session) return;
    try {
      var hello = await session.hello(1);
      st.token = hello.cal || '';
      st.fw = hello.fw || st.fw;
      await checkLink();
      emit();
    } catch (e) { /* the close handler reports a lost device */ }
  }

  // ---------------------------------------------------------------- reading
  function ready() { return st.status === 'connected' && st.calibration.ok; }

  function formatValue(p) {
    var v = live.values;
    if (p.key === 'ph') return v.ph == null ? null : v.ph.toFixed(2);
    if (p.key === 'ec') return v.ec_ds_m == null ? null : v.ec_ds_m.toFixed(2) + ' dS/m';
    if (p.key === 'moisture') return v.moisture == null ? null : v.moisture.toFixed(1) + ' %';
    if (v.nitrogen == null && v.phosphorus == null && v.potassium == null) return null;
    return ['nitrogen', 'phosphorus', 'potassium'].map(function (k, i) { return 'NPK'[i] + ' ' + (v[k] == null ? '–' : Math.round(v[k])); }).join(' · ');
  }

  async function readParam(p) {
    if (!session) throw new Error('The SoilScan is not connected.');
    if (!ready()) throw new Error(st.calibration.reason || 'This SoilScan is not calibrated, so its readings are not accepted.');
    if (st.caps.length && st.caps.indexOf(p.cmd) < 0) throw new Error(p.label + ' is not available on this SoilScan.');
    busy[p.key] = true;
    renderSoil();
    try {
      var out = await session.readStable(p.cmd, 3, 400, SPREAD, function (i, n) {
        say('ss-live-status', 'Reading ' + p.label + '… (' + i + ' of ' + n + ')');
      });
      vibrate(30);          // soft tick when the reading is steady
      Object.keys(p.fields).forEach(function (f) { if (out[f] != null) live.values[p.fields[f]] = out[f]; });
      if (out.temperature_c != null) live.values.temperature_c = out.temperature_c;
      if (out.cal) live.cal = out.cal;
      live.status[p.key] = 'ok';
      st.lastRead = new Date().toISOString();
    } catch (err) {
      live.status[p.key] = err && err.unstable ? 'unstable' : 'error';
      vibrate([150, 100, 150]);
      throw err;
    } finally {
      busy[p.key] = false;
      emit();
    }
  }

  async function readOne(p) {
    say('ss-live-status', 'Reading ' + p.label + '…');
    try {
      await readParam(p);
      say('ss-live-status', p.label + ' read.', 'ok');
    } catch (err) {
      say('ss-live-status', (SL ? SL.describeError(err) : err.message), 'error');
    }
  }

  async function readAll() {
    var failures = [];
    for (var i = 0; i < PARAMS.length; i++) {
      if (st.status !== 'connected') break;
      say('ss-live-status', 'Reading ' + PARAMS[i].label + '… (' + (i + 1) + ' of ' + PARAMS.length + ')');
      try { await readParam(PARAMS[i]); }
      catch (err) { failures.push(PARAMS[i].label + ': ' + (SL ? SL.describeError(err) : err.message)); }
    }
    if (failures.length) say('ss-live-status', 'Not everything was read. ' + failures.join(' | '), 'error');
    else say('ss-live-status', 'All four read.', 'ok');
    // Auto-save is on by default: whatever was read is uploaded, even a partial scan.
    if (pget(PREF.auto, 'on') === 'on' && hasLiveValues()) await saveReading();
    return failures.length === 0;
  }

  async function testConnection() {
    say('ss-test-result', 'Checking the SoilScan…');
    try {
      if (!session) throw new Error('Connect the SoilScan first (Connect by Bluetooth or Connect by USB).');
      var hello = await session.hello(1);
      st.token = hello.cal || '';
      var d = await checkLink();
      emit();
      var line = st.serial + ' answered' + (st.fw ? ' (firmware ' + st.fw + ')' : '') + '. ';
      if (!d.calibration || !d.calibration.ok) {
        say('ss-test-result', line + 'Not usable yet: ' + ((d.calibration && d.calibration.reason) || 'it is not calibrated.'), 'error');
        return;
      }
      var p = PARAMS.filter(function (x) { return !st.caps.length || st.caps.indexOf(x.cmd) >= 0; })[0];
      var vals = await session.read(p.cmd);
      var shown = Object.keys(p.fields).filter(function (f) { return vals[f] != null; })
        .map(function (f) { return f.replace(/_/g, ' ') + ' ' + Number(vals[f]).toFixed(2); }).join(', ');
      say('ss-test-result', line + 'Calibration OK. Sample read (' + p.label + '): ' + (shown || 'no value') + '. Nothing was saved.', 'ok');
    } catch (err) {
      say('ss-test-result', SL ? SL.describeError(err) : err.message, 'error');
    }
  }

  // ---------------------------------------------------------------- GPS
  function startGps() {
    if (!SL) return;
    if (!gps) {
      gps = SL.createGps(function (fix) { gpsFix = fix; gpsError = ''; renderGps(); },
        function (msg) { gpsError = msg; renderGps(); });
    }
    gps.start();
  }

  function selectedPoint() {
    var sel = el('soil-point');
    var id = sel ? sel.value : '';
    return points.filter(function (p) { return String(p.id) === String(id); })[0] || null;
  }

  function renderGps() {
    var line = el('ss-gps-point'), pill = el('ss-gps-check');
    if (!line) return;
    if (gpsError && !gpsFix) { line.textContent = gpsError; return; }
    if (!gpsFix) { line.textContent = 'Waiting for GPS...'; return; }
    var txt = gpsFix.lat.toFixed(5) + ', ' + gpsFix.lng.toFixed(5) + ' (±' + Math.round(gpsFix.accuracy) + ' m)';
    var pt = selectedPoint();
    var near = null;
    if (pt && SL) {
      var d = SL.haversine(gpsFix.lat, gpsFix.lng, pt.lat, pt.lng);
      near = d <= MAX_DISTANCE_M;
      txt += ' · ' + Math.round(d) + ' m from ' + pt.point_code;
    }
    line.textContent = txt;
    if (pill) { pill.style.background = near === true ? '#d9f2d0' : (near === false ? '#fde8e6' : ''); pill.style.color = near === false ? '#c0392b' : ''; }
  }

  // ---------------------------------------------------------------- saving a reading
  function hasLiveValues() {
    var v = live.values;
    return Object.keys(v).some(function (k) { return k !== 'temperature_c' && v[k] != null; });
  }

  // Shared after-save refresh: the map, the stepper and the next-point prompt must stay in sync
  // whether the reading was saved by the phone or already uploaded by the probe over Wi-Fi.
  function afterReadingSaved() {
    stopSoilPoll();
    if (window.AgrilandMap) { window.AgrilandMap.loadSoilReadings(); window.AgrilandMap.loadSamplingPoints(); }
    if (window.AgrilandUpdateStepper) window.AgrilandUpdateStepper();
    refreshPoints().then(advanceToNextPoint);
  }

  async function saveReading() {
    var plotId = window.AGRILAND_CURRENT_PLOT_ID;
    if (!plotId) { say('ss-live-status', 'Choose or map a parcel first.', 'error'); return false; }
    if (!session && st.status !== 'connected') { say('ss-live-status', 'Connect the SoilScan first.', 'error'); return false; }
    if (!hasLiveValues()) { say('ss-live-status', 'Read at least one value first.', 'error'); return false; }
    var v = live.values;
    var pt = selectedPoint();
    var fix = gps ? await gps.getFix(15000) : null;
    var rd = function (x, dp) { return x == null ? null : Math.round(x * Math.pow(10, dp)) / Math.pow(10, dp); };
    var body = {
      ph: rd(v.ph, 2), ec_ds_m: rd(v.ec_ds_m, 3), moisture: rd(v.moisture, 1), nitrogen: rd(v.nitrogen, 1),
      phosphorus: rd(v.phosphorus, 1), potassium: rd(v.potassium, 1), temperature_c: rd(v.temperature_c, 1),
      measurement_mode: pget(PREF.mode, 'Direct Probe'), connection_source: st.kind === 'USB' ? 'USB' : 'Bluetooth',
      device_id: st.serial, calibration_token: live.cal || st.token,
      point_id: pt ? pt.id : null,
      gps_lat: fix ? fix.lat : null, gps_lng: fix ? fix.lng : null, gps_accuracy_m: fix ? fix.accuracy : null
    };
    var btn = el('btn-ss-save');
    btn.disabled = true;
    say('ss-live-status', 'Saving…');
    var url = '/api/plots/' + plotId + '/soil';
    try {
      var r = await api(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
      if (!r.ok && r.status === 0 && window.AgrilandOffline && window.AgrilandOffline.queueRequest) {
        // No network: keep the reading (timestamp, GPS and calibration token included) and retry automatically.
        body.client_recorded_at = new Date().toISOString();
        if (await window.AgrilandOffline.queueRequest('POST', url, body)) {
          say('ss-live-status', 'No network. Reading queued on this phone and will upload automatically when you are back online.', 'warn');
          live = { values: {}, status: {}, cal: '' };
          emit();
          return { queued: true };
        }
      }
      if (!r.ok || !r.data.success) { say('ss-live-status', r.data.message || 'The reading was not saved.', 'error'); return false; }
      var d = r.data;
      var tone = d.verified ? 'ok' : 'warn';
      say('ss-live-status', (d.verified ? 'Verified. ' : 'Not verified. ') + (d.notes || ''), tone);
      live = { values: {}, status: {}, cal: '' };
      emit();
      afterReadingSaved();
      return d;
    } finally {
      btn.disabled = false;
    }
  }

  // ---------------------------------------------------------------- screenless push readings
  // A button-press scan on the probe pushes {"cmd":"READING",...} over BLE/USB without any command
  // from the phone. The link layer delivers it to onReading; here it fills the live grid and saves.
  var DEVICE_TO_LIVE = { ph: 'ph', ec_ds_m: 'ec_ds_m', moisture_pct: 'moisture', nitrate_n_ppm: 'nitrogen',
    phosphorus_ppm: 'phosphorus', potassium_ppm: 'potassium', temperature_c: 'temperature_c' };

  function applyDeviceValues(vals) {
    Object.keys(DEVICE_TO_LIVE).forEach(function (f) {
      if (vals[f] != null) live.values[DEVICE_TO_LIVE[f]] = vals[f];
    });
    if (vals.cal) live.cal = vals.cal;
    live.status = { ph: 'ok', ec: 'ok', npk: 'ok', moisture: 'ok' };
    st.lastRead = new Date().toISOString();
    emit();
  }

  function vibrate(pattern) {
    if (navigator.vibrate) { try { navigator.vibrate(pattern); } catch (e) {} }
  }

  async function onPushReading(msg) {
    if (!msg.ok) {
      say('ss-live-status', msg.error || 'The SoilScan reported a failed reading.', 'error');
      vibrate([200, 100, 200]);
      return;
    }
    say('ss-live-status', 'Reading… (button press)');
    applyDeviceValues(SL.readingValues(msg));
    if (msg.uploaded) {
      // The probe already uploaded this scan over Wi-Fi: show the values, refresh the map and the
      // next-point prompt, but do not save a second copy.
      say('ss-live-status', 'Reading received · already saved via Wi-Fi.', 'ok');
      afterReadingSaved();
      vibrate(40);
      return;
    }
    try {
      var result = await saveReading();       // shows Saving… then Verified / Not verified
      vibrate(result ? 40 : [200, 100, 200]);
    } catch (e) {
      say('ss-live-status', 'The reading could not be saved.', 'error');
      vibrate([200, 100, 200]);
    }
  }

  // ---------------------------------------------------------------- Wi-Fi readings while armed
  // With Wi-Fi mode the probe uploads by itself after a button press. While a sampling point is
  // armed, the Soil screen watches for the new reading and shows it here as soon as it arrives.
  var soilPoll = { timer: null, plotId: null, pointId: null, lastId: 0, deadline: 0 };

  function stopSoilPoll() {
    if (soilPoll.timer) { clearInterval(soilPoll.timer); soilPoll.timer = null; }
  }

  function applyServerReading(r) {
    live.values = {};
    ['ph', 'ec_ds_m', 'moisture', 'nitrogen', 'phosphorus', 'potassium', 'temperature_c'].forEach(function (k) {
      if (r[k] != null) live.values[k] = r[k];
    });
    live.status = { ph: 'ok', ec: 'ok', npk: 'ok', moisture: 'ok' };
    st.lastRead = r.recorded_at || new Date().toISOString();
    renderSoil();
  }

  async function pollSoilReading() {
    if (!soilPoll.timer) return;
    if (Date.now() > soilPoll.deadline) {
      stopSoilPoll();
      say('ss-live-status', 'Waiting for the probe timed out. Arm the point again.', 'warn');
      return;
    }
    try {
      var r = await api('/api/plots/' + soilPoll.plotId + '/soil');
      if (!r.ok) return;
      var fresh = (r.data.readings || []).filter(function (x) {
        return x.point_id === soilPoll.pointId && x.id > soilPoll.lastId;
      })[0];
      if (!fresh) return;
      stopSoilPoll();
      applyServerReading(fresh);
      var verified = fresh.quality_status === 'Validated';
      say('ss-live-status', 'Reading received · ' + fresh.quality_status + '. ' + (fresh.verification_notes || ''),
        verified ? 'ok' : 'warn');
      vibrate(verified ? 40 : [150, 100, 150]);
    } catch (e) { /* keep polling */ }
  }

  async function startSoilPoll() {
    stopSoilPoll();
    var plotId = window.AGRILAND_CURRENT_PLOT_ID;
    var pt = selectedPoint();
    if (!plotId || !pt) return;
    var r = await api('/api/devices');
    var armed = r.ok && (r.data.devices || []).some(function (d) { return d.armed_point === pt.point_code; });
    if (!armed) return;
    var soil = await api('/api/plots/' + plotId + '/soil');
    var rows = soil.ok && soil.data.readings ? soil.data.readings : [];
    soilPoll.plotId = plotId;
    soilPoll.pointId = pt.id;
    soilPoll.lastId = rows.reduce(function (m, x) { return x.point_id === pt.id ? Math.max(m, x.id) : m; }, 0);
    soilPoll.deadline = Date.now() + 15 * 60000;      // an armed point expires after 15 minutes
    say('ss-live-status', 'Waiting for probe…');
    soilPoll.timer = setInterval(pollSoilReading, 4000);
  }

  async function refreshPoints() {
    var id = window.AGRILAND_CURRENT_PLOT_ID;
    if (!id) { points = []; return; }
    var r = await api('/api/plots/' + id + '/sampling-points');
    points = r.ok && r.data.points ? r.data.points : [];
  }

  // After a save, move the farmer to the next point that has no readings yet and show the way there.
  function advanceToNextPoint() {
    if (!points.length) return;
    var current = selectedPoint();
    var idx = current ? points.indexOf(current) : -1;
    var ordered = points.slice(idx + 1).concat(points.slice(0, idx + 1));
    var next = ordered.filter(function (p) { return !p.readings; })[0];
    if (!next || (current && next.id === current.id)) return;
    var sel = el('soil-point');
    if (sel) sel.value = String(next.id);
    renderGps(); renderSoil();
    var help = el('ss-live-help');
    if (!help) return;
    if (gpsFix && SL) {
      var d = Math.round(SL.haversine(gpsFix.lat, gpsFix.lng, next.lat, next.lng));
      var dir = SL.bearingText(gpsFix.lat, gpsFix.lng, next.lat, next.lng);
      help.textContent = 'Next: ' + next.point_code + ' · ' + d + ' m ' + dir + '. Walk there, then Read all.';
    } else {
      help.textContent = 'Next: ' + next.point_code + '. Walk there, then Read all.';
    }
  }

  // ---------------------------------------------------------------- Soil screen
  function renderSoil() {
    var chip = el('ss-chip');
    if (!chip) return;
    var tone = 'bg-secondary', text = 'SoilScan not connected';
    if (st.status === 'connected') { tone = st.calibration.ok ? 'bg-success' : 'bg-danger'; text = st.serial + ' · ' + st.kind + ' · ' + (st.calibration.ok ? 'Calibrated' : 'Not calibrated'); }
    else if (st.status === 'connecting') text = 'Connecting…';
    else if (st.status === 'lost') { tone = 'bg-danger'; text = 'SoilScan disconnected'; }
    chip.className = 'badge rounded-pill ' + tone;
    chip.textContent = text;
    show('btn-ss-reconnect', st.status === 'lost' && !!lastKind);
    show('ss-chip-link', st.status !== 'connected');

    var banner = el('ss-live-banner');
    banner.style.display = st.status === 'lost' ? '' : 'none';
    banner.textContent = st.status === 'lost' ? st.error : '';

    var sup = support();
    show('ss-secure-warn-soil', !sup.secure);
    var on = st.status === 'connected';
    show('ss-dev-card', on);
    show('ss-notconnected', !on);
    if (on) {
      el('ss-dev-name').textContent = st.serial;
      el('ss-dev-meta').textContent = ' · ' + st.kind + (st.fw ? ' · ' + st.fw : '');
      var badge = el('ss-cal-badge');
      badge.style.display = '';
      badge.className = 'badge ' + (st.calibration.ok ? 'bg-success' : 'bg-danger');
      badge.textContent = st.calibration.ok ? 'Calibrated' : 'Not calibrated';
    }
    var warn = el('ss-cal-warn');
    if (on && !st.calibration.ok) { warn.style.display = ''; warn.className = 'alert alert-danger mt-2 mb-0 small'; warn.textContent = st.calibration.reason + ' Its readings are not accepted.'; }
    else warn.style.display = 'none';

    var pill = el('ss-cal-pill');
    if (on && st.calibration.ok) { pill.className = 'cal-pill ok'; pill.textContent = 'Calibration OK' + (st.calibration.valid_until ? ' · valid until ' + fmtDate(st.calibration.valid_until) : ''); }
    else if (on) { pill.className = 'cal-pill'; pill.textContent = 'Not calibrated'; }
    else { pill.className = 'cal-pill'; pill.textContent = 'Connect a SoilScan to check its calibration'; }

    var rows = el('ss-live-rows');
    clear(rows);
    PARAMS.forEach(function (p) {
      var b = h('button', 'read-btn');
      b.type = 'button';
      b.disabled = !(on && st.calibration.ok) || !!busy[p.key];
      var ic = h('span', 'ic ' + p.ic);
      ic.appendChild(icon('fa-solid ' + (busy[p.key] ? 'fa-spinner fa-spin' : p.icon)));
      var val = formatValue(p);
      var stat = live.status[p.key];
      b.appendChild(ic);
      b.appendChild(h('span', 'lbl', p.label));
      var v = h('span', 'val', val || (stat === 'unstable' ? 'unsteady' : (stat === 'error' ? 'failed' : '–')));
      if (stat === 'unstable' || stat === 'error') v.style.color = '#c0392b';
      b.appendChild(v);
      b.addEventListener('click', function () { readOne(p); });
      rows.appendChild(b);
    });
    el('btn-ss-readall').disabled = !(on && st.calibration.ok) || Object.keys(busy).some(function (k) { return busy[k]; });
    var auto = el('ss-autosave');
    if (auto) auto.checked = pget(PREF.auto, 'on') === 'on';
    var pt = selectedPoint();
    el('ss-live-help').textContent = 'Put the probe in the soil, tap a row to read it, then save. Each reading is stored against ' +
      (pt ? pt.point_code : 'the sampling point you choose below') + '.';
    renderGps();
  }

  // ---------------------------------------------------------------- Settings > SoilScan
  var FIRMWARE_TEMPLATE = '';

  function firmwareText() {
    var t = FIRMWARE_TEMPLATE;
    var wanted = (window.AgrilandDevices && window.AgrilandDevices.selected()) || (st.status === 'connected' ? st.serial : '');
    var pick = devices.filter(function (d) { return d.device_code === wanted; })[0] || devices[0];
    if (pick) {
      t = t.replace(/(DEVICE_SERIAL = ")[^"]*(")/, '$1' + pick.device_code + '$2');
      if (pick.firmware_version) t = t.replace(/(FIRMWARE_VER  = ")[^"]*(")/, '$1' + pick.firmware_version + '$2');
    }
    if (serverUrl) t = t.replace(/(SERVER_URL    = ")[^"]*(")/, '$1' + serverUrl + '$2');
    if (newKey) t = t.replace(/(DEVICE_KEY    = ")[^"]*(")/, '$1' + newKey.key + '$2');
    return t;
  }

  function calBox(d) {
    var state = d.calibration_state || 'Not calibrated';
    var ok = !!d.calibration_ok;
    var cls = ok ? 'cal-ok' : (state === 'Expired' ? 'cal-ok bad' : 'cal-ok none');
    var box = h('div', cls);
    var big = h('span', 'big');
    big.appendChild(icon('fa-solid ' + (ok ? 'fa-check' : (state === 'Expired' ? 'fa-xmark' : 'fa-minus'))));
    box.appendChild(big);
    box.appendChild(h('h4', '', state === 'Calibrated' ? 'Calibration OK' : (state === 'Expires soon' ? 'Calibration OK, expires soon' :
      (state === 'Expired' ? 'Calibration expired' : 'Not calibrated'))));
    if (ok) box.appendChild(h('div', 'small text-muted', 'Valid until: ' + fmtDate(d.valid_until) + ' (' + d.days_left + ' days)'));
    else if (state === 'Expired') box.appendChild(h('div', 'small text-muted', 'It expired on ' + fmtDate(d.valid_until) + '. Ask an admin to recalibrate it.'));
    else box.appendChild(h('div', 'small text-muted', 'An administrator must calibrate this SoilScan before it can be used.'));
    return box;
  }

  function deviceCard(d) {
    var card = h('div', 'card card-custom p-3 mb-3');
    var top = h('div', 'd-flex justify-content-between align-items-start gap-2 flex-wrap');
    var left = h('div', 'd-flex align-items-center gap-2');
    var ic = h('span', 'ok-ic');
    ic.appendChild(icon('fa-solid fa-flask'));
    left.appendChild(ic);
    var names = h('div');
    names.appendChild(h('div', 'fw-bold fs-5 lh-1', d.label || d.device_code));
    var sub = h('div', 'text-muted small');
    sub.appendChild(h('code', '', d.device_code));
    sub.appendChild(document.createTextNode(' · firmware ' + (d.firmware_version || '—')));
    names.appendChild(sub);
    left.appendChild(names);
    top.appendChild(left);
    var right = h('div', 'text-end');
    var state = d.calibration_state || 'Not calibrated';
    var cb = h('span', 'badge ' + (CAL_BADGE[state] || 'bg-secondary') + ' mb-1');
    cb.appendChild(icon('fa-solid fa-sliders me-1'));
    cb.appendChild(document.createTextNode(state));
    right.appendChild(cb);
    right.appendChild(document.createElement('br'));
    if (d.status !== 'Active') right.appendChild(h('span', 'badge bg-danger', 'Disabled by admin'));
    else if (d.online) { var on = h('span', 'badge bg-success'); on.appendChild(icon('fa-solid fa-signal me-1')); on.appendChild(document.createTextNode('Online')); right.appendChild(on); }
    else right.appendChild(h('span', 'badge bg-secondary', 'Offline'));
    top.appendChild(right);
    card.appendChild(top);
    card.appendChild(calBox(d));
    var info = h('div', 'text-muted small mt-3');
    info.appendChild(document.createTextNode('Key: '));
    info.appendChild(h('code', '', (d.key_prefix || '----') + '…'));
    info.appendChild(document.createTextNode(' · last seen ' + fmtStamp(d.last_seen) + (d.armed_point ? ' · waiting for a reading at ' + d.armed_point : '')));
    card.appendChild(info);
    var row = h('div', 'd-flex gap-2 flex-wrap mt-2');
    var nk = h('button', 'btn btn-sm btn-outline-dark');
    nk.type = 'button';
    nk.appendChild(icon('fa-solid fa-rotate me-1'));
    nk.appendChild(document.createTextNode('New key'));
    nk.addEventListener('click', function () { rotateKey(d); });
    row.appendChild(nk);
    var def = window.AgrilandDevices && window.AgrilandDevices.selected() === d.device_code;
    var db = h('button', 'btn btn-sm ' + (def ? 'btn-success' : 'btn-outline-success'), def ? 'Default device' : 'Use as default');
    db.type = 'button';
    db.addEventListener('click', function () { if (window.AgrilandDevices) { window.AgrilandDevices.select(d.device_code); } renderDevices(); });
    row.appendChild(db);
    card.appendChild(row);
    return card;
  }

  function renderDevices() {
    var box = el('ss-device-list');
    if (!box) return;
    clear(box);
    if (!devices.length) { box.appendChild(h('div', 'text-muted small', 'No devices yet. Register your SoilScan above.')); }
    devices.forEach(function (d) { box.appendChild(deviceCard(d)); });
    document.querySelectorAll('.ss-server-url').forEach(function (n) { n.textContent = serverUrl || location.origin; });
    el('ss-firmware').textContent = firmwareText();
    var note = el('ss-calreq-note');
    note.textContent = requireCal
      ? 'The server will reject readings from uncalibrated or expired devices (unless REQUIRE_CALIBRATION=0 is set for development).'
      : 'Development mode: calibration is NOT being checked on this server (REQUIRE_CALIBRATION=0).';
    note.className = 'small mt-2 ' + (requireCal ? 'text-muted' : 'text-warning');
  }

  async function loadDevices() {
    var r = await api('/api/devices');
    if (r.ok && r.data.success) {
      devices = r.data.devices || [];
      serverUrl = r.data.server_url || '';
      requireCal = r.data.require_calibration !== false;
    }
    renderDevices();
  }

  function showKey(serial, key) {
    newKey = { serial: serial, key: key };
    el('ss-key-serial').textContent = serial;
    el('ss-key-value').value = key;
    show('ss-key-box', true);
    renderDevices();
    el('ss-key-box').scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  async function registerDevice() {
    var serial = el('ss-reg-serial').value.trim().toUpperCase();
    if (!serial) return say('ss-reg-msg', 'Enter the serial number printed on your SoilScan.', 'error');
    var r = await api('/api/devices', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ device_code: serial, label: el('ss-reg-name').value.trim() || undefined }) });
    if (!r.ok || !r.data.success) return say('ss-reg-msg', r.data.message || 'Could not register the device.', 'error');
    el('ss-reg-serial').value = '';
    el('ss-reg-name').value = '';
    if (r.data.already_yours) say('ss-reg-msg', serial + ' is already registered to you.', 'ok');
    else { say('ss-reg-msg', serial + ' registered.', 'ok'); }
    await loadDevices();
    if (r.data.device && r.data.device.api_key) showKey(serial, r.data.device.api_key);
    if (window.AgrilandDevices) window.AgrilandDevices.refresh();
  }

  async function rotateKey(d) {
    if (!window.confirm('Generate a new key? The old key will stop working.')) return;
    var r = await api('/api/devices/' + d.id + '/rotate-key', { method: 'POST' });
    if (!r.ok || !r.data.success) return say('ss-reg-msg', r.data.message || 'Could not make a new key.', 'error');
    await loadDevices();
    var key = (r.data.device && r.data.device.api_key) || r.data.api_key;
    if (key) showKey(d.device_code, key);
  }

  function renderSettings() {
    var statusEl = el('ss-s-state');
    if (!statusEl) return;
    var sup = support();
    show('ss-secure-warn', !sup.secure);
    var on = st.status === 'connected';
    var ic = el('ss-s-ic');
    ic.className = 'ok-ic';
    clear(ic);
    ic.appendChild(icon('fa-solid ' + (on ? (st.calibration.ok ? 'fa-check' : 'fa-xmark') : 'fa-minus')));
    var cal = el('ss-s-cal');
    if (on) {
      statusEl.textContent = 'Device Connected';
      el('ss-s-meta').textContent = '(' + st.serial + ' · ' + st.kind + (st.fw ? ' · ' + st.fw : '') + ')';
      cal.className = 'badge ' + (st.calibration.ok ? 'bg-success' : 'bg-danger');
      cal.textContent = st.calibration.ok ? 'Calibrated' : 'Not calibrated';
      say('ss-s-note', st.calibration.ok ? (st.calibration.valid_until ? 'Calibration OK, valid until ' + fmtDate(st.calibration.valid_until) + '.' : 'Calibration OK.') : st.calibration.reason + ' Its readings are not accepted.', st.calibration.ok ? 'ok' : 'error');
    } else {
      statusEl.textContent = st.status === 'connecting' ? 'Connecting…' : (st.status === 'lost' ? 'SoilScan disconnected' : 'No device connected');
      el('ss-s-meta').textContent = st.status === 'lost' ? '(Reconnect to continue)' : '(Connect a SoilScan below)';
      cal.className = 'badge ' + (st.status === 'lost' ? 'bg-danger' : 'bg-secondary');
      cal.textContent = st.status === 'lost' ? 'Disconnected' : 'Not connected';
      say('ss-s-note', st.error, st.error ? 'error' : '');
    }
    el('ss-s-last').textContent = st.lastRead ? new Date(st.lastRead).toLocaleTimeString() : 'none yet';
    show('btn-ss-disc', on);
    show('ss-connect-row', !on);

    var notes = [];
    if (isIphone()) notes.push('Not supported on iPhone: use Wi-Fi mode.');
    else {
      if (!sup.bluetooth) notes.push('Bluetooth needs Chrome or Edge (not iPhone Safari).');
      if (!sup.usb) notes.push('USB needs Chrome or Edge on a computer.');
    }
    el('ss-support-note').textContent = notes.join(' ');
    el('btn-ss-bt').disabled = isIphone() || st.status === 'connecting';
    el('btn-ss-usb').disabled = isIphone() || st.status === 'connecting';
    show('ss-admin-block', !!window.AGRILAND_IS_ADMIN);
  }

  async function connectClick(kind) {
    var msgBox = el('ss-link-error');
    msgBox.style.display = 'none';
    try { await connect(kind); }
    catch (err) {
      if (/No device was selected|cancelled|canceled/i.test(err.message)) return;      // the farmer closed the picker
      msgBox.textContent = err.message;
      msgBox.style.display = '';
    }
  }

  async function renderTrouble() {
    var ul = el('ss-trouble-list');
    clear(ul);
    var sup = support();
    function item(ok, text) {
      var li = h('li', 'mb-1');
      var i = icon('fa-solid ' + (ok === true ? 'fa-circle-check text-success' : (ok === false ? 'fa-circle-xmark text-danger' : 'fa-circle-info text-muted')) + ' me-2');
      li.appendChild(i);
      li.appendChild(document.createTextNode(text));
      ul.appendChild(li);
    }
    item(sup.secure, sup.secure ? 'Secure page (HTTPS): yes' : 'Secure page (HTTPS): no. Bluetooth, USB and GPS need HTTPS or localhost.');
    item(sup.bluetooth, 'Bluetooth in this browser: ' + (sup.bluetooth ? 'available' : 'not available (needs Chrome or Edge, not iPhone Safari)'));
    if (!sup.bluetooth) {
      try {
        if (navigator.brave && navigator.brave.isBrave && await navigator.brave.isBrave()) {
          item(false, 'Brave browser detected: Web Bluetooth is off by default. Open brave://flags#brave-web-bluetooth-api, enable it, and reload.');
        }
      } catch (e) {}
    }
    item(sup.usb, 'USB in this browser: ' + (sup.usb ? 'available' : 'not available (needs Chrome or Edge on a computer)'));
    var gpsState = 'unknown';
    try { if (navigator.permissions) gpsState = (await navigator.permissions.query({ name: 'geolocation' })).state; } catch (e) {}
    item(gpsState === 'granted' ? true : (gpsState === 'denied' ? false : null), 'GPS permission: ' + gpsState + (gpsError ? ' (' + gpsError + ')' : ''));
    var remembered = 0;
    try { if (navigator.bluetooth && navigator.bluetooth.getDevices) remembered += (await navigator.bluetooth.getDevices()).length; } catch (e) {}
    try { if (navigator.serial && navigator.serial.getPorts) remembered += (await navigator.serial.getPorts()).length; } catch (e) {}
    item(null, 'Devices this browser remembers: ' + remembered);
    if (st.error) item(false, 'Last problem: ' + st.error);
  }

  async function forgetDevices() {
    var n = 0;
    try {
      if (navigator.bluetooth && navigator.bluetooth.getDevices) {
        var list = await navigator.bluetooth.getDevices();
        for (var i = 0; i < list.length; i++) { if (list[i].forget) { await list[i].forget(); n++; } }
      }
    } catch (e) {}
    try {
      if (navigator.serial && navigator.serial.getPorts) {
        var ports = await navigator.serial.getPorts();
        for (var j = 0; j < ports.length; j++) { if (ports[j].forget) { await ports[j].forget(); n++; } }
      }
    } catch (e) {}
    say('ss-forget-msg', n ? 'Forgot ' + n + ' device' + (n > 1 ? 's' : '') + '. Your registration is unchanged.' : 'Nothing to forget in this browser.', n ? 'ok' : '');
    renderTrouble();
  }

  // ---------------------------------------------------------------- wiring
  // The preferred way of reading comes first on the Soil screen.
  function applyMethodOrder() {
    var liveCard = el('ss-live-card'), wifi = el('soilscan-device-card'), chip = el('ss-chip-row');
    if (!liveCard || !wifi || !chip || !chip.parentNode) return;
    if (pget(PREF.method, 'wifi') === 'wifi') chip.parentNode.insertBefore(wifi, chip);
    else liveCard.parentNode.insertBefore(wifi, liveCard.nextSibling);
  }

  document.addEventListener('DOMContentLoaded', function () {
    if (!el('view-setsoilscan')) return;
    FIRMWARE_TEMPLATE = el('ss-firmware').textContent;
    el('ss-pref-method').value = pget(PREF.method, 'wifi');
    el('ss-pref-mode').value = pget(PREF.mode, 'Direct Probe');
    el('ss-pref-autosave').checked = pget(PREF.auto, 'on') === 'on';

    el('btn-ss-bt').addEventListener('click', function () { connectClick('bluetooth'); });
    el('btn-ss-usb').addEventListener('click', function () { connectClick('usb'); });
    el('btn-ss-disc').addEventListener('click', function () { disconnect(false); });
    el('btn-ss-test').addEventListener('click', testConnection);
    el('btn-ss-register').addEventListener('click', registerDevice);
    el('btn-ss-copykey').addEventListener('click', function () {
      try { navigator.clipboard.writeText(el('ss-key-value').value); } catch (e) { el('ss-key-value').select(); }
    });
    el('btn-ss-copyfw').addEventListener('click', function () {
      try { navigator.clipboard.writeText(firmwareText()); say('ss-forget-msg', '', ''); } catch (e) {}
    });
    el('ss-pref-method').addEventListener('change', function () { pset(PREF.method, el('ss-pref-method').value); applyMethodOrder(); });
    el('ss-pref-mode').addEventListener('change', function () { pset(PREF.mode, el('ss-pref-mode').value); });
    el('ss-pref-autosave').addEventListener('change', function () { pset(PREF.auto, el('ss-pref-autosave').checked ? 'on' : 'off'); renderSoil(); });
    el('ss-autosave').addEventListener('change', function () { pset(PREF.auto, el('ss-autosave').checked ? 'on' : 'off'); el('ss-pref-autosave').checked = el('ss-autosave').checked; });
    el('btn-ss-forget').addEventListener('click', forgetDevices);
    el('btn-ss-calibrate').addEventListener('click', function () { if (window.AgrilandShowView) window.AgrilandShowView('admin'); });
    el('btn-ss-readall').addEventListener('click', readAll);
    el('btn-ss-save').addEventListener('click', saveReading);
    el('btn-ss-reconnect').addEventListener('click', function () { if (lastKind) connectClick(lastKind).then(function () { renderSoil(); }); });
    if (el('soil-point')) el('soil-point').addEventListener('change', function () { renderGps(); renderSoil(); startSoilPoll(); });

    var orig = window.AgrilandShowView;
    window.AgrilandShowView = function (name) {
      if (typeof orig === 'function') orig(name);
      currentView = name;
      if (name === 'setsoilscan') { loadDevices(); renderSettings(); renderTrouble(); }
      if (name === 'soil') { applyMethodOrder(); refreshPoints().then(function () { renderSoil(); startSoilPoll(); }); if (st.status === 'connected') { startGps(); requestWakeLock(); } }
      else { stopSoilPoll(); releaseWakeLock(); }
    };
    window.addEventListener('beforeunload', function () { if (gps) gps.stop(); });

    updateDot();
    renderSettings();
    renderSoil();
  });

  window.AgrilandSoilScan = {
    state: snapshot,
    session: function () { return session; },
    connect: connect,
    disconnect: function () { return disconnect(false); },
    recheck: recheck,
    onChange: function (fn) { document.addEventListener('agriland:soilscan', function (e) { fn(e.detail); }); },
    lastKind: function () { return lastKind; }
  };
})();
