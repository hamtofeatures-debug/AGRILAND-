/*
 * AGRILAND SoilScan link: talks to a SoilScan Mini from the browser over Bluetooth (BLE) or USB (serial),
 * and tracks the phone's GPS.
 *
 * Protocol (same over Bluetooth and USB). One command per line, one JSON reply per line:
 *   PING      -> {"cmd":"PING","ok":true,"device":"SOILSCAN-MINI-0042","fw":"v1.2.0","caps":["PH","EC","MOISTURE","NPK"]}
 *   PH        -> {"cmd":"PH","ok":true,"ph":6.42}
 *   EC        -> {"cmd":"EC","ok":true,"ec_ds_m":0.45}
 *   MOISTURE  -> {"cmd":"MOISTURE","ok":true,"moisture_pct":23.5}
 *   NPK       -> {"cmd":"NPK","ok":true,"nitrate_n_ppm":14,"phosphorus_ppm":9,"potassium_ppm":120}
 *   on failure-> {"cmd":"NPK","ok":false,"error":"NPK module not fitted"}
 * Reply keys are the same names as the reading form fields.
 * The device may also push a reading without any command from the phone (a scan finished after a
 * button press on the probe): {"cmd":"READING","ok":true,"ph":6.42,...,"cal":".."} — these are
 * delivered to the session's onReading listeners instead of being dropped.
 *
 * Web Bluetooth / Web Serial / Geolocation only work on HTTPS (or http://localhost) in Chrome or Edge.
 */
(function (root) {
  'use strict';

  var NUS = {   // Nordic UART Service, a standard "serial over Bluetooth LE" profile
    service: '6e400001-b5a3-f393-e0a9-e50e24dcca9e',
    rx: '6e400002-b5a3-f393-e0a9-e50e24dcca9e',   // browser writes commands here
    tx: '6e400003-b5a3-f393-e0a9-e50e24dcca9e'    // device notifies replies here
  };
  var READING_FIELDS = ['ph', 'ec_ds_m', 'moisture_pct', 'temperature_c', 'nitrate_n_ppm', 'phosphorus_ppm', 'potassium_ppm'];

  // ---------------------------------------------------------------- session over any transport
  // transport = { kind, name, write(str)->Promise, close()->Promise, onData(cb), onClose(cb) }
  function readingValues(msg) {
    var values = {};
    READING_FIELDS.forEach(function (f) {
      if (msg[f] !== undefined && msg[f] !== null && isFinite(msg[f])) values[f] = Number(msg[f]);
    });
    if (typeof msg.cal === 'string') values.cal = msg.cal;     // id of the calibration the device used
    return values;
  }

  function createSession(transport) {
    var buf = '', waiters = [], queue = Promise.resolve(), closed = false, closeCbs = [], readingCbs = [];

    transport.onData(function (chunk) {
      buf += chunk;
      var i;
      while ((i = buf.indexOf('\n')) >= 0) {
        var line = buf.slice(0, i).trim();
        buf = buf.slice(i + 1);
        if (line) handleLine(line);
      }
    });
    transport.onClose(function () {
      closed = true;
      waiters.splice(0).forEach(function (w) { clearTimeout(w.timer); w.reject(new Error('The SoilScan disconnected.')); });
      closeCbs.forEach(function (cb) { cb(); });
    });

    function handleLine(line) {
      var msg;
      try { msg = JSON.parse(line); } catch (e) { return; }       // ignore boot noise / debug text
      if (!msg || typeof msg.cmd !== 'string') return;
      for (var i = 0; i < waiters.length; i++) {
        if (waiters[i].cmd === msg.cmd.toUpperCase()) {
          var w = waiters.splice(i, 1)[0];
          clearTimeout(w.timer);
          w.resolve(msg);
          return;
        }
      }
      // An unsolicited push from the hardware (for example a scan finished after a button press):
      // no command is waiting for it, so hand it to the listeners instead of dropping it.
      if (msg.cmd.toUpperCase() === 'READING') {
        readingCbs.forEach(function (cb) { cb(msg); });
      }
    }

    // `line` may carry arguments ("RAW PH", "CALSET PH 1.01 -0.03"); the reply echoes the first word.
    function askOnce(line, timeoutMs) {
      var key = line.split(/\s+/)[0];
      return new Promise(function (resolve, reject) {
        if (closed) { reject(new Error('The SoilScan is not connected.')); return; }
        var w = { cmd: key, resolve: resolve, reject: reject };
        w.timer = setTimeout(function () {
          var k = waiters.indexOf(w); if (k >= 0) waiters.splice(k, 1);
          reject(new Error('No answer from the SoilScan for ' + key + '. Check the probe and try again.'));
        }, timeoutMs || 12000);
        waiters.push(w);
        transport.write(line + '\n').catch(function (err) {
          clearTimeout(w.timer);
          var k = waiters.indexOf(w); if (k >= 0) waiters.splice(k, 1);
          reject(err);
        });
      });
    }

    // One command at a time, so replies can never be mixed up.
    function ask(cmd, timeoutMs) {
      var run = function () { return askOnce(cmd.toUpperCase(), timeoutMs); };
      var p = queue.then(run, run);
      queue = p.catch(function () {});
      return p;
    }

    // Reads one parameter. Resolves with only the reading fields that came back.
    function read(cmd) {
      return ask(cmd).then(function (msg) {
        if (!msg.ok) throw new Error(msg.error || (cmd + ' failed'));
        return readingValues(msg);
      });
    }

    // Reads `cmd` n times and averages each field. `maxSpread` = largest allowed (max - min) per field;
    // a reading that is still drifting is refused so unstable values never become calibration points.
    // onProgress(done, total) is called after each individual read.
    function readStable(cmd, n, gapMs, maxSpread, onProgress) {
      n = n || 3; gapMs = gapMs || 400;
      var runs = [], i = 0;
      function step() {
        return read(cmd).then(function (v) {
          runs.push(v);
          if (onProgress) onProgress(i + 1, n);
          if (++i >= n) return;
          return new Promise(function (r) { setTimeout(r, gapMs); }).then(step);
        });
      }
      return step().then(function () {
        var out = { cal: runs[runs.length - 1].cal }, spreads = {};
        READING_FIELDS.forEach(function (f) {
          var vals = runs.map(function (r) { return r[f]; }).filter(function (x) { return x !== undefined; });
          if (!vals.length) return;
          out[f] = vals.reduce(function (a, b) { return a + b; }, 0) / vals.length;
          spreads[f] = Math.max.apply(null, vals) - Math.min.apply(null, vals);
          var limit = (typeof maxSpread === 'object' && maxSpread) ? maxSpread[f] : maxSpread;
          if (limit !== undefined && spreads[f] > limit) {
            var err = new Error('The reading is still changing (varied by ' + spreads[f].toFixed(3) + '). Wait a little longer and try again.');
            err.unstable = true; throw err;
          }
        });
        out.spreads = spreads;
        return out;
      });
    }

    // Handshake. USB boards often restart when the port opens, so retry for a few seconds.
    function hello(tries, gapMs) {
      tries = tries || 1; gapMs = gapMs || 1000;
      var n = 0;
      function attempt() {
        n++;
        return ask('PING', 2500).catch(function (err) {
          if (n >= tries || closed) throw err;
          return new Promise(function (r) { setTimeout(r, gapMs); }).then(attempt);
        });
      }
      return attempt().then(function (msg) {
        return { device: msg.device || transport.name || 'SoilScan', fw: msg.fw || '', caps: msg.caps || [], cal: msg.cal || '' };
      });
    }

    return {
      kind: transport.kind,
      name: transport.name,
      ask: ask, read: read, readStable: readStable, hello: hello,
      onReading: function (cb) { readingCbs.push(cb); },
      onClose: function (cb) { closeCbs.push(cb); },
      close: function () { return transport.close(); },
      isOpen: function () { return !closed; }
    };
  }

  // ---------------------------------------------------------------- browser transports
  function support() {
    var secure = (typeof window !== 'undefined') ? window.isSecureContext : true;
    return {
      secure: secure,
      bluetooth: typeof navigator !== 'undefined' && !!navigator.bluetooth,
      usb: typeof navigator !== 'undefined' && 'serial' in navigator,
      gps: typeof navigator !== 'undefined' && !!navigator.geolocation
    };
  }

  function openBluetooth() {
    if (!navigator.bluetooth) return Promise.reject(new Error('Bluetooth is not available in this browser. Use Chrome or Edge (not iPhone Safari).'));
    var dev, tx, rx, dataCb = function () {}, closeCb = function () {};
    var dec = new TextDecoder(), enc = new TextEncoder();
    return navigator.bluetooth.requestDevice({
      filters: [{ services: [NUS.service] }, { namePrefix: 'SOILSCAN' }],
      optionalServices: [NUS.service]
    }).then(function (d) {
      dev = d;
      dev.addEventListener('gattserverdisconnected', function () { closeCb(); });
      return dev.gatt.connect();
    }).then(function (server) { return server.getPrimaryService(NUS.service); })
      .then(function (svc) {
        return Promise.all([svc.getCharacteristic(NUS.rx), svc.getCharacteristic(NUS.tx)]);
      }).then(function (chars) {
        rx = chars[0]; tx = chars[1];
        tx.addEventListener('characteristicvaluechanged', function (e) { dataCb(dec.decode(e.target.value)); });
        return tx.startNotifications();
      }).then(function () {
        return {
          kind: 'Bluetooth', name: dev.name || 'SoilScan',
          write: function (str) { return (rx.writeValueWithoutResponse || rx.writeValue).call(rx, enc.encode(str)); },
          close: function () { if (dev.gatt.connected) dev.gatt.disconnect(); return Promise.resolve(); },
          onData: function (cb) { dataCb = cb; },
          onClose: function (cb) { closeCb = cb; }
        };
      });
  }

  function openUsb() {
    if (!('serial' in navigator)) return Promise.reject(new Error('USB connection is not available in this browser. Use Chrome or Edge on a computer, or use Bluetooth.'));
    var port, reader, writer, loopDone, dataCb = function () {}, closeCb = function () {};
    var dec = new TextDecoder(), enc = new TextEncoder();
    return navigator.serial.requestPort().then(function (p) {
      port = p;
      return port.open({ baudRate: 115200 });
    }).then(function () {
      // Keep the ESP32-S3 out of its bootloader: DTR high, RTS low.
      return port.setSignals({ dataTerminalReady: true, requestToSend: false }).catch(function () {});
    }).then(function () {
      reader = port.readable.getReader();
      writer = port.writable.getWriter();
      loopDone = (function loop() {
        return reader.read().then(function (r) {
          if (r.done) { closeCb(); return; }
          dataCb(dec.decode(r.value, { stream: true }));
          return loop();
        }).catch(function () { closeCb(); });
      })();
      return {
        kind: 'USB', name: 'SoilScan (USB)',
        write: function (str) { return writer.write(enc.encode(str)); },
        close: function () {
          return reader.cancel().catch(function () {}).then(function () { return loopDone; }).then(function () {
            try { reader.releaseLock(); writer.releaseLock(); } catch (e) {}
            return port.close();
          }).catch(function () {});
        },
        onData: function (cb) { dataCb = cb; },
        onClose: function (cb) { closeCb = cb; }
      };
    });
  }

  // Friendly text for the errors the browsers throw
  function describeError(err) {
    var n = err && err.name, m = (err && err.message) || String(err);
    if (n === 'NotFoundError' && /chosen|selected|cancel/i.test(m)) return 'No device was selected.';
    if (n === 'NotFoundError') return 'No SoilScan found. Switch it on, keep it close, and try again.';
    if (n === 'SecurityError' || n === 'NotAllowedError') return 'The browser blocked this. Allow the permission and make sure the page is opened over HTTPS.';
    if (n === 'NetworkError') return 'The connection was lost. Try again.';
    if (n === 'InvalidStateError') return 'That USB port is already in use by another program (close the Arduino Serial Monitor).';
    return m;
  }

  // ---------------------------------------------------------------- GPS
  function haversine(lat1, lng1, lat2, lng2) {
    var R = 6371000, rad = Math.PI / 180;
    var dp = (lat2 - lat1) * rad, dl = (lng2 - lng1) * rad;
    var a = Math.sin(dp / 2) * Math.sin(dp / 2) + Math.cos(lat1 * rad) * Math.cos(lat2 * rad) * Math.sin(dl / 2) * Math.sin(dl / 2);
    return 2 * R * Math.asin(Math.sqrt(a));
  }
  function bearingText(lat1, lng1, lat2, lng2) {   // compass direction from point 1 towards point 2
    var rad = Math.PI / 180, y = Math.sin((lng2 - lng1) * rad) * Math.cos(lat2 * rad);
    var x = Math.cos(lat1 * rad) * Math.sin(lat2 * rad) - Math.sin(lat1 * rad) * Math.cos(lat2 * rad) * Math.cos((lng2 - lng1) * rad);
    var deg = (Math.atan2(y, x) / rad + 360) % 360;
    return ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW'][Math.round(deg / 45) % 8];
  }

  function createGps(onUpdate, onError) {
    var last = null, watchId = null;
    function store(pos) {
      last = { lat: pos.coords.latitude, lng: pos.coords.longitude, accuracy: pos.coords.accuracy, time: Date.now() };
      if (onUpdate) onUpdate(last);
    }
    function fail(err) {
      if (!onError) return;
      onError(err && err.code === 1 ? 'Location permission was denied. Allow location for this site.' :
              err && err.code === 3 ? 'GPS timed out. Move to open sky.' : (err && err.message) || 'GPS unavailable.');
    }
    return {
      start: function () {
        if (!navigator.geolocation) { fail({ message: 'GPS is not available on this device.' }); return; }
        if (watchId !== null) return;
        watchId = navigator.geolocation.watchPosition(store, fail, { enableHighAccuracy: true, maximumAge: 3000, timeout: 25000 });
      },
      stop: function () { if (watchId !== null) { navigator.geolocation.clearWatch(watchId); watchId = null; } },
      last: function () { return last; },
      // A recent fix, or ask for a fresh one (resolves null if none can be had)
      getFix: function (maxAgeMs) {
        if (last && Date.now() - last.time <= (maxAgeMs || 15000)) return Promise.resolve(last);
        if (!navigator.geolocation) return Promise.resolve(null);
        return new Promise(function (resolve) {
          navigator.geolocation.getCurrentPosition(function (p) { store(p); resolve(last); }, function () { resolve(last); },
            { enableHighAccuracy: true, maximumAge: 0, timeout: 10000 });
        });
      }
    };
  }

  var api = {
    NUS: NUS, READING_FIELDS: READING_FIELDS, readingValues: readingValues,
    createSession: createSession, openBluetooth: openBluetooth, openUsb: openUsb,
    support: support, describeError: describeError,
    createGps: createGps, haversine: haversine, bearingText: bearingText
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.SoilScanLink = api;
})(typeof window !== 'undefined' ? window : globalThis);
