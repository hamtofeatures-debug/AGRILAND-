/**
 * "My SoilScan devices": register, show status, key display (once), use for typed readings.
 */
(function () {
  'use strict';

  function el(id) { return document.getElementById(id); }
  function h(tag, attrs, kids) {
    var n = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) {
      if (k === 'text') n.textContent = attrs[k];
      else if (k === 'class') n.className = attrs[k];
      else n.setAttribute(k, attrs[k]);
    });
    (kids || []).forEach(function (c) { if (c) n.appendChild(typeof c === 'string' ? document.createTextNode(c) : c); });
    return n;
  }
  function userKey() { return 'agriland_device:' + ((window.AGRILAND_USER && window.AGRILAND_USER.id) || 'anon'); }
  function selected() { try { return localStorage.getItem(userKey()); } catch (e) { return null; } }
  function select(code) { try { if (code) localStorage.setItem(userKey(), code); else localStorage.removeItem(userKey()); } catch (e) {} }

  var CAL_CLASS = { 'Calibrated': 'bg-success', 'Expires soon': 'bg-warning text-dark', 'Expired': 'bg-danger', 'Not calibrated': 'bg-secondary' };
  var devices = [];

  function showKey(key, serverUrl) {
    var box = el('device-key-box');
    if (!box) return;
    el('device-key-value').textContent = key;
    el('device-server-url').textContent = serverUrl || location.origin;
    box.style.display = '';
    box.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  function ago(iso) {
    if (!iso) return 'never';
    var s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
    if (s < 90) return 'just now';
    if (s < 5400) return Math.round(s / 60) + ' min ago';
    if (s < 129600) return Math.round(s / 3600) + ' h ago';
    return Math.round(s / 86400) + ' days ago';
  }

  function card(d, isSel) {
    var cal = d.calibration_state || 'Not calibrated';
    var calText = cal + (d.calibration_ok && d.days_left != null ? ' · ' + d.days_left + ' d left' : '');
    var row = h('div', { class: 'card card-custom p-3 mb-2' }, [
      h('div', { class: 'd-flex align-items-center gap-2 mb-1' }, [
        h('div', { class: 'fw-semibold flex-grow-1', text: (d.label || 'SoilScan') + ' · ' + d.device_code }),
        h('span', { class: 'badge ' + (CAL_CLASS[cal] || 'bg-secondary'), text: calText })
      ]),
      h('div', { class: 'small text-muted mb-2', text:
        (d.online ? 'Online' : 'Last seen ' + ago(d.last_seen)) +
        (d.firmware_version ? ' · firmware ' + d.firmware_version : '') +
        (d.key_prefix ? ' · key ' + d.key_prefix + '…' : ' · no key') +
        (d.armed_point ? ' · waiting for a reading at ' + d.armed_point : '') }),
      h('div', { class: 'd-flex gap-2 flex-wrap' })
    ]);
    var btns = row.lastChild;
    var use = h('button', { type: 'button', class: 'btn btn-sm ' + (isSel ? 'btn-success' : 'btn-outline-success'),
      text: isSel ? 'Used for typed readings' : 'Use for typed readings' });
    use.addEventListener('click', function () { select(d.device_code); refresh(); });
    var rot = h('button', { type: 'button', class: 'btn btn-sm btn-outline-secondary', text: d.has_key ? 'New key' : 'Create key' });
    rot.addEventListener('click', async function () {
      if (d.has_key && !confirm('Create a new key? The old key stops working and the SoilScan must be updated.')) return;
      var res = await fetch('/api/devices/' + parseInt(d.id, 10) + '/rotate-key', { method: 'POST' });
      var j = await res.json();
      if (j.success && j.device && j.device.api_key) { showKey(j.device.api_key); refresh(); }
      else alert(j.message || 'Could not create a key.');
    });
    btns.appendChild(use);
    btns.appendChild(rot);
    if (cal !== 'Calibrated' && cal !== 'Expires soon') {
      btns.parentNode.appendChild(h('div', { class: 'small text-danger mt-2',
        text: 'Not calibrated: readings sent by this SoilScan are refused until an administrator calibrates it.' }));
    }
    return row;
  }

  async function refresh() {
    var list = el('device-list');
    try {
      var res = await fetch('/api/devices');
      var data = await res.json();
      devices = data.devices || [];
      window.AGRILAND_DEVICES = devices;
      window.AGRILAND_SERVER_URL = data.server_url;
    } catch (e) { devices = []; }
    var sel = selected();
    if (!devices.some(function (d) { return d.device_code === sel; })) { sel = devices.length ? devices[0].device_code : null; select(sel); }
    if (list) {
      list.textContent = '';
      if (!devices.length) list.appendChild(h('div', { class: 'text-muted small', text: 'No device registered yet. Add your SoilScan below.' }));
      devices.forEach(function (d) { list.appendChild(card(d, d.device_code === sel)); });
    }
    var chosen = devices.filter(function (d) { return d.device_code === sel; })[0];
    if (window.AgrilandShowDevice) window.AgrilandShowDevice(chosen ? chosen.device_code : null, chosen ? chosen.calibration_state : null);
    document.dispatchEvent(new CustomEvent('agriland:devices', { detail: { devices: devices } }));
    return devices;
  }

  async function register(code) {
    var st = el('scan-status');
    code = (code || '').trim().toUpperCase();
    if (!code) { if (st) st.textContent = 'Enter or scan the device serial first.'; return; }
    try {
      var res = await fetch('/api/devices', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ device_code: code, label: 'SoilScan Mini' }) });
      var j = await res.json();
      if (!res.ok || !j.success) { if (st) st.textContent = j.message || 'Could not register this device.'; return; }
      select(code);
      if (j.device && j.device.api_key) {
        showKey(j.device.api_key, j.server_url);
        if (st) st.textContent = 'Registered ' + code + '. Copy the key now: it is shown only once.';
      } else if (st) st.textContent = code + ' is already registered to you.';
      await refresh();
    } catch (e) { if (st) st.textContent = 'Network error. Try again.'; }
  }

  document.addEventListener('DOMContentLoaded', function () {
    var copy = el('btn-copy-key');
    if (copy) copy.addEventListener('click', async function () {
      var key = el('device-key-value').textContent;
      try { await navigator.clipboard.writeText(key); copy.textContent = 'Copied'; }
      catch (e) { copy.textContent = 'Select and copy the key above'; }
    });
  });

  window.AgrilandDevices = { refresh: refresh, register: register, selected: selected, select: select, list: function () { return devices; } };
})();
