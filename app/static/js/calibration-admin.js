/**
 * Admin: SoilScan calibration wizard.
 *   1 measure standards (raw)  ->  2 compute + store the correction in the device  ->
 *   3 check with fresh standards  ->  4 certificate (pass / fail, valid N days)
 * The SoilScan can be connected over USB or Bluetooth (Chrome/Edge, HTTPS or localhost) to read values
 * and store the correction automatically. Without a connection, type the values and paste the
 * device's CALGET reply.
 */
(function () {
  'use strict';
  var API = '/api/admin/calibration';
  var SL = window.SoilScanLink;
  var info = null, devices = [], cal = null, session = null, msg = { text: '', kind: '' }, busy = false, typed = {};
  var GROUPS = [['ph'], ['ec_ds_m'], ['moisture_pct'], ['nitrate_n_ppm', 'phosphorus_ppm', 'potassium_ppm']];
  var STATE_CLASS = { 'Calibrated': 'bg-success', 'Expires soon': 'bg-warning text-dark', 'Expired': 'bg-danger', 'Not calibrated': 'bg-secondary' };

  function root() { return document.getElementById('cal-wizard'); }
  function h(tag, attrs, kids) {
    var n = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) {
      if (k === 'text') n.textContent = attrs[k];
      else if (k === 'class') n.className = attrs[k];
      else if (k === 'on') Object.keys(attrs.on).forEach(function (ev) { n.addEventListener(ev, attrs.on[ev]); });
      else if (k === 'value') n.value = attrs[k];
      else if (k === 'disabled') { if (attrs[k]) n.disabled = true; }
      else n.setAttribute(k, attrs[k]);
    });
    (kids || []).forEach(function (c) { if (c) n.appendChild(typeof c === 'string' ? document.createTextNode(c) : c); });
    return n;
  }
  async function api(path, body, method) {
    try {
      var res = await fetch(API + path, body === undefined ? {} : {
        method: method || 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
      var j = await res.json();
      if (!res.ok || j.success === false) return { ok: false, message: j.message || 'Request failed.' };
      return Object.assign({ ok: true }, j);
    } catch (e) { return { ok: false, message: 'Network error.' }; }
  }
  function say(text, kind) { msg = { text: text || '', kind: kind || 'error' }; render(); }

  async function load() {
    if (!info) { var p = await api('/params'); if (p.ok) info = p; }
    var d = await api('/devices');
    devices = d.ok ? d.devices : [];
    if (cal) { var c = await api('/' + cal.id); if (c.ok) cal = c.calibration; }
    if (shared()) shared().recheck();          // a new calibration changes the token the device reports
    render();
  }

  // ------------------------------------------------------------ rendering
  function banner() {
    return msg.text ? h('div', { class: 'alert py-2 small alert-' + (msg.kind === 'success' ? 'success' : (msg.kind === 'warning' ? 'warning' : 'danger')), text: msg.text }) : null;
  }

  function deviceList() {
    var box = h('div', {});
    if (!devices.length) box.appendChild(h('div', { class: 'text-muted small', text: 'No devices registered yet. Farmers register their SoilScan on the Scan tab.' }));
    devices.forEach(function (d) {
      var row = h('div', { class: 'card card-custom p-3 mb-2' }, [
        h('div', { class: 'd-flex align-items-center gap-2' }, [
          h('div', { class: 'flex-grow-1' }, [
            h('div', { class: 'fw-semibold', text: d.device_code }),
            h('div', { class: 'small text-muted', text: (d.owner_email || 'no owner') + (d.valid_until ? ' · valid until ' + d.valid_until.slice(0, 10) : '') })
          ]),
          h('span', { class: 'badge ' + (STATE_CLASS[d.state] || 'bg-secondary'), text: d.state }),
          h('button', { type: 'button', class: 'btn btn-sm btn-outline-success', text: d.in_progress ? 'Resume' : 'Calibrate',
            on: { click: function () { d.in_progress ? resume(d.in_progress) : startForm(d); } } })
        ])]);
      box.appendChild(row);
    });
    return box;
  }

  var starting = null;
  function startForm(d) { starting = d; msg = { text: '', kind: '' }; render(); }

  function startCard() {
    var d = starting;
    var checks = [['ph', 'pH'], ['ec_ds_m', 'EC'], ['moisture_pct', 'Moisture'], ['npk', 'NPK (N, P, K)']];
    var boxes = checks.map(function (c) {
      var cb = h('input', { type: 'checkbox', class: 'form-check-input', id: 'cal-c-' + c[0], value: c[0] });
      if (c[0] === 'ph') cb.checked = true;
      return h('div', { class: 'form-check' }, [cb, h('label', { class: 'form-check-label', for: 'cal-c-' + c[0], text: c[1] })]);
    });
    var days = h('input', { type: 'number', class: 'form-control', id: 'cal-days', min: 1, max: 365, value: info ? info.default_valid_days : 30 });
    return h('div', { class: 'card card-custom p-3' }, [
      h('div', { class: 'fw-semibold mb-2', text: 'Calibrate ' + d.device_code }),
      h('div', { class: 'small text-muted mb-2', text: 'Choose what this SoilScan measures. You need fresh standard solutions or reference samples with known values.' }),
      h('div', { class: 'mb-2' }, boxes),
      h('label', { class: 'form-label small text-muted', text: 'Certificate valid for (days)' }), days,
      h('div', { class: 'd-flex gap-2 mt-3' }, [
        h('button', { type: 'button', class: 'btn btn-custom-green flex-fill', text: 'Start calibration', on: { click: async function () {
          var choices = checks.map(function (c) { return c[0]; }).filter(function (k) { return document.getElementById('cal-c-' + k).checked; });
          var r = await api('/start', { device_id: d.id, choices: choices, valid_days: parseInt(days.value, 10) || 30 });
          if (!r.ok) return say(r.message);
          starting = null; cal = r.calibration; typed = {}; say('', ''); load();
        } } }),
        h('button', { type: 'button', class: 'btn btn-outline-secondary', text: 'Back', on: { click: function () { starting = null; render(); } } })
      ])
    ]);
  }

  // The wizard uses the app's one shared SoilScan connection (Settings > SoilScan), so a device that is
  // already connected there is used as it is.
  function shared() { return window.AgrilandSoilScan || null; }
  function adoptShared() {
    var S = shared();
    var live = S && S.session();
    if (!live || session === live) return;
    var info = S.state();
    var dev = (devices.filter(function (d) { return d.id === cal.device_id; })[0] || {}).device_code;
    if (dev && String(info.serial).toUpperCase() !== dev.toUpperCase()) return;       // another device is connected
    live.deviceName = info.serial;
    session = live;
  }

  function connectionCard() {
    var sup = SL ? SL.support() : { bluetooth: false, usb: false, secure: false };
    var kids = [];
    adoptShared();
    if (session) {
      kids.push(h('div', { class: 'small' }, [h('b', { text: session.deviceName || 'SoilScan' }), ' connected over ' + session.kind + ' ',
        h('button', { type: 'button', class: 'btn btn-sm btn-link', text: 'Disconnect', on: { click: function () {
          var s = session; session = null; render();
          if (shared() && shared().session() === s) shared().disconnect(); else s.close();
        } } })]));
    } else {
      kids.push(h('div', { class: 'small text-muted mb-2', text: sup.secure ? 'Optional: connect the SoilScan to read values and store the correction automatically.' : 'Direct connection needs HTTPS or localhost. You can still type the values below.' }));
      kids.push(h('div', { class: 'd-flex gap-2' }, [
        h('button', { type: 'button', class: 'btn btn-sm btn-outline-success', text: 'USB', disabled: !sup.usb || !sup.secure, on: { click: function () { connect(SL.openUsb, 'USB'); } } }),
        h('button', { type: 'button', class: 'btn btn-sm btn-outline-success', text: 'Bluetooth', disabled: !sup.bluetooth || !sup.secure, on: { click: function () { connect(SL.openBluetooth, 'Bluetooth'); } } })
      ]));
    }
    return h('div', { class: 'card card-custom p-3 mb-2' }, kids);
  }

  async function connect(opener, kind) {
    try {
      var S = shared();
      if (!S) throw new Error('The SoilScan connection is not available.');
      await S.connect(kind === 'USB' ? 'usb' : 'bluetooth');         // the same connection Settings and the Soil screen use
      var live = S.session();
      var info = S.state();
      var dev = (devices.filter(function (d) { return d.id === cal.device_id; })[0] || {}).device_code;
      if (dev && String(info.serial).toUpperCase() !== dev.toUpperCase()) {
        await S.disconnect();
        return say('This is ' + info.serial + ', but this calibration is for ' + dev + '.');
      }
      live.deviceName = info.serial; session = live; say('', ''); render();
    } catch (e) { say(e && e.message ? e.message : SL.describeError(e)); }
  }

  function groupsOf(c) { return GROUPS.map(function (g) { return g.filter(function (k) { return c.params.indexOf(k) >= 0; }); }).filter(function (g) { return g.length; }); }

  function section(g, stage) {
    var title = g.map(function (k) { return info.params[k].label; }).join(' / ');
    var pts = cal.points.filter(function (p) { return g.indexOf(p.parameter) >= 0 && p.stage === stage; });
    var need = info.params[g[0]].min_points;
    var inputs = {}, raws = {};
    var card = h('div', { class: 'card card-custom p-3 mb-2' }, [
      h('div', { class: 'fw-semibold', text: title + (stage === 'calibration' ? ' – standards' : ' – check points') }),
      h('div', { class: 'small text-muted mb-2', text: info.params[g[0]].hint })
    ]);
    g.forEach(function (k) {
      var P = info.params[k], tk = stage + '|' + k;
      var ref = h('input', { type: 'number', step: 'any', class: 'form-control', placeholder: 'Known ' + P.label + (P.unit ? ' (' + P.unit + ')' : ''), value: typed['r' + tk] || '' });
      ref.addEventListener('input', function () { typed['r' + tk] = ref.value; });
      var raw = h('input', { type: 'number', step: 'any', class: 'form-control', placeholder: (stage === 'calibration' ? 'Raw reading' : 'Corrected reading'), value: typed['m' + tk] || '' });
      raw.addEventListener('input', function () { typed['m' + tk] = raw.value; });
      inputs[k] = ref; raws[k] = raw;
      var chips = h('div', { class: 'd-flex flex-wrap gap-1 mb-1' }, (P.presets || []).map(function (v) {
        return h('button', { type: 'button', class: 'btn btn-sm btn-outline-secondary py-0', text: String(v), on: { click: function () { ref.value = v; typed['r' + tk] = String(v); } } });
      }));
      card.appendChild(h('div', { class: 'mb-2' }, [chips, h('div', { class: 'row g-2' }, [h('div', { class: 'col-6' }, [ref]), h('div', { class: 'col-6' }, [raw])])]));
    });
    var add = function (values) {
      return (async function () {
        for (var i = 0; i < g.length; i++) {
          var k = g[i], r = parseFloat(inputs[k].value), m = values ? values[k] : parseFloat(raws[k].value);
          if (!isFinite(r) || !isFinite(m)) return say('Enter the known value and the reading for ' + info.params[k].label + '.');
          var res = await api('/' + cal.id + '/points', { stage: stage, parameter: k, reference_value: r, measured_value: m,
            standard_label: info.params[k].label + ' ' + r });
          if (!res.ok) return say(res.message);
          cal = res.calibration;
        }
        g.forEach(function (k) { typed['r' + stage + '|' + k] = ''; typed['m' + stage + '|' + k] = ''; });
        say('Saved.', 'success');
      })();
    };
    var row = h('div', { class: 'd-flex gap-2' }, [
      h('button', { type: 'button', class: 'btn btn-sm btn-outline-success flex-fill', text: 'Add typed values', on: { click: function () { add(null); } } })
    ]);
    if (session) {
      row.appendChild(h('button', { type: 'button', class: 'btn btn-sm btn-success flex-fill', text: 'Read from SoilScan', disabled: busy, on: { click: async function () {
        for (var i = 0; i < g.length; i++) if (!isFinite(parseFloat(inputs[g[i]].value))) return say('Enter the known value of the standard first.');
        busy = true; say('Reading… keep the probe still.', 'warning');
        try {
          var cmd = stage === 'calibration' ? info.params[g[0]].raw : info.params[g[0]].cmd;
          var spread = {}; g.forEach(function (k) { spread[k] = (cal.tolerances[k] || 0.1) / 2; });
          var v = await session.readStable(cmd, 3, 600, spread);
          var vals = {};
          g.forEach(function (k) { if (v[k] === undefined) throw new Error('The SoilScan returned no ' + info.params[k].label + ' value.'); vals[k] = v[k]; });
          busy = false; await add(vals);
        } catch (e) { busy = false; say(SL.describeError(e)); }
      } } }));
    }
    card.appendChild(row);
    card.appendChild(h('div', { class: 'small text-muted mt-2', text: pts.length ? pts.map(function (p) { return info.params[p.parameter].label + ' ' + p.reference_value + ' → ' + p.measured_value; }).join('  ·  ') : 'No points yet.' }));
    if (stage === 'calibration') card.appendChild(h('div', { class: 'small ' + (pts.length >= need ? 'text-success' : 'text-muted'), text: pts.length + ' of at least ' + need + ' standards' }));
    return card;
  }

  function applyCard() {
    var kids = [h('div', { class: 'fw-semibold mb-1', text: 'Correction computed' })];
    Object.keys(cal.coefficients).forEach(function (k) {
      var c = cal.coefficients[k];
      kids.push(h('div', { class: 'small', text: info.params[k].label + ': corrected = ' + c.gain + ' × reading ' + (c.offset >= 0 ? '+ ' : '− ') + Math.abs(c.offset) + ' (fit error ±' + c.max_residual + ')' }));
    });
    if (session) {
      kids.push(h('button', { type: 'button', class: 'btn btn-custom-green w-100 mt-2', text: 'Store correction in the SoilScan', disabled: busy, on: { click: async function () {
        busy = true; say('Sending to the SoilScan…', 'warning');
        try {
          var must = async function (line) { var m = await session.ask(line, 8000); if (!m.ok) throw new Error('The SoilScan refused ' + line.split(' ')[0] + ': ' + (m.error || 'error')); return m; };
          await must('CALCLEAR');
          var echo = null;
          for (var i = 0; i < cal.commands.length; i++) { var m = await must(cal.commands[i]); if (cal.commands[i] === 'CALGET') echo = m; }
          busy = false;
          var r = await api('/' + cal.id + '/applied', { echo: echo });
          if (!r.ok) return say(r.message);
          cal = r.calibration; say('Stored. Now check it with fresh standards.', 'success');
        } catch (e) { busy = false; say(SL.describeError(e)); }
      } } }));
    } else {
      kids.push(h('div', { class: 'small text-muted mt-2 mb-1', text: 'Send these lines to the SoilScan (serial monitor), then paste its reply to CALGET:' }));
      kids.push(h('pre', { class: 'small bg-light p-2 rounded', text: cal.commands.join('\n') }));
      var ta = h('textarea', { class: 'form-control mb-2', rows: 3, placeholder: '{"cmd":"CALGET","ok":true,"token":"…","ph":[1.1,-0.2]}' });
      kids.push(ta);
      kids.push(h('button', { type: 'button', class: 'btn btn-custom-green w-100', text: 'Confirm it is stored', on: { click: async function () {
        var echo; try { echo = JSON.parse(ta.value); } catch (e) { return say('That is not valid JSON. Paste the full CALGET reply.'); }
        var r = await api('/' + cal.id + '/applied', { echo: echo });
        if (!r.ok) return say(r.message);
        cal = r.calibration; say('Stored. Now check it with fresh standards.', 'success');
      } } }));
    }
    return h('div', { class: 'card card-custom p-3 mb-2' }, kids);
  }

  function resultCard() {
    var r = cal.results || { params: {} };
    var ok = cal.status === 'Passed';
    var kids = [h('div', { class: 'fw-semibold ' + (ok ? 'text-success' : 'text-danger'), text: ok ? 'Calibration passed' : 'Calibration failed' })];
    if (ok) kids.push(h('div', { class: 'small', text: 'Valid until ' + (cal.valid_until || '').slice(0, 10) + '. The SoilScan may now upload readings.' }));
    Object.keys(r.params || {}).forEach(function (k) {
      var p = r.params[k];
      kids.push(h('div', { class: 'small', text: info.params[k].label + ': max error ' + (p.max_error == null ? '—' : p.max_error) + ' (allowed ±' + p.tolerance + ')' + (p.passed ? ' ✓' : ' ✗ ' + (p.note || '')) }));
    });
    kids.push(h('button', { type: 'button', class: 'btn btn-outline-secondary w-100 mt-2', text: 'Done', on: { click: function () { cal = null; say('', ''); load(); } } }));
    return h('div', { class: 'card card-custom p-3' }, kids);
  }

  function activeView() {
    var dev = devices.filter(function (d) { return d.id === cal.device_id; })[0];
    var out = [h('div', { class: 'd-flex align-items-center mb-2' }, [
      h('div', { class: 'fw-semibold flex-grow-1', text: 'Calibrating ' + (dev ? dev.device_code : '#' + cal.device_id) + ' · ' + cal.status }),
      cal.status === 'Calibrating' || cal.status === 'Verifying' ? h('button', { type: 'button', class: 'btn btn-sm btn-outline-danger', text: 'Cancel', on: { click: async function () {
        if (!confirm('Cancel this calibration?')) return; var r = await api('/' + cal.id + '/cancel', {}); if (!r.ok) return say(r.message); cal = null; session = null; say('', ''); load(); } } }) : null
    ])];
    if (cal.status === 'Passed' || cal.status === 'Failed') return out.concat([resultCard()]);
    out.push(connectionCard());
    if (cal.status === 'Calibrating') {
      out.push(h('div', { class: 'small text-muted mb-2', text: 'Step 1: measure each standard and enter its known value.' }));
      groupsOf(cal).forEach(function (g) { out.push(section(g, 'calibration')); });
      if (cal.coefficients && Object.keys(cal.coefficients).length) out.push(applyCard());
      out.push(h('button', { type: 'button', class: 'btn btn-custom-green w-100 mb-2', text: cal.coefficients && Object.keys(cal.coefficients).length ? 'Recompute correction' : 'Compute correction', on: { click: async function () {
        var r = await api('/' + cal.id + '/compute', {}); if (!r.ok) return say(r.message); cal = r.calibration; say('Correction computed. Store it in the SoilScan below.', 'success'); } } }));
    } else if (cal.status === 'Verifying') {
      out.push(h('div', { class: 'small text-muted mb-2', text: 'Step 2: measure FRESH standards (not the ones used before) and enter what the SoilScan reports now.' }));
      groupsOf(cal).forEach(function (g) { out.push(section(g, 'verification')); });
      out.push(h('button', { type: 'button', class: 'btn btn-custom-green w-100', text: 'Finish and issue result', on: { click: async function () {
        var r = await api('/' + cal.id + '/finish', {}); if (!r.ok) return say(r.message); cal = r.calibration; say('', ''); load(); } } }));
    }
    return out;
  }

  function render() {
    var node = root();
    if (!node) return;
    node.textContent = '';
    var b = banner();
    if (b) node.appendChild(b);
    if (!info) { node.appendChild(h('div', { class: 'text-muted small', text: 'Loading…' })); return; }
    if (starting) return node.appendChild(startCard());
    if (cal) return activeView().forEach(function (n) { node.appendChild(n); });
    node.appendChild(deviceList());
  }

  async function resume(id) {
    var r = await api('/' + id);
    if (!r.ok) return say(r.message);
    cal = r.calibration; typed = {}; render();
  }

  window.AgrilandCalibration = { load: load };
  if (window.AgrilandSoilScan) {
    window.AgrilandSoilScan.onChange(function (state) {
      if (session && state.status !== 'connected') { session = null; if (typeof render === 'function') render(); }
    });
  }
})();
