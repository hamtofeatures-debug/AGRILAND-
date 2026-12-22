'use strict';
// Unit tests for the SoilScan link session, run with: node tests/js/soilscan_link.test.js
const assert = require('assert');
const link = require('../../app/static/js/soilscan_link.js');

// Commands are queued asynchronously; let the waiter register before the device replies.
const tick = () => new Promise((resolve) => setImmediate(resolve));

function fakeTransport() {
  const t = {
    kind: 'Bluetooth', name: 'TEST',
    written: [], dataCb: null, closeCb: null,
    write(str) { t.written.push(str); return Promise.resolve(); },
    close() { return Promise.resolve(); },
    onData(cb) { t.dataCb = cb; },
    onClose(cb) { t.closeCb = cb; },
    receive(line) { t.dataCb(line + '\n'); }
  };
  return t;
}

async function main() {
  // readingValues maps the device fields and keeps the calibration id
  const vals = link.readingValues({ cmd: 'READING', ok: true, ph: 6.42, ec_ds_m: 0.45, moisture_pct: 23.5,
    nitrate_n_ppm: 14, phosphorus_ppm: 9, potassium_ppm: 120, cal: 'a1b2c3d4' });
  assert.strictEqual(vals.ph, 6.42);
  assert.strictEqual(vals.ec_ds_m, 0.45);
  assert.strictEqual(vals.moisture_pct, 23.5);
  assert.strictEqual(vals.nitrate_n_ppm, 14);
  assert.strictEqual(vals.cal, 'a1b2c3d4');

  const t = fakeTransport();
  const session = link.createSession(t);
  const pushes = [];
  session.onReading((msg) => pushes.push(msg));

  // An unsolicited button-press reading with no matching waiter reaches the listener.
  t.receive('{"cmd":"READING","ok":true,"ph":6.42,"ec_ds_m":0.45,"moisture_pct":23.5,"nitrate_n_ppm":14,"phosphorus_ppm":9,"potassium_ppm":120,"cal":"a1b2c3d4"}');
  assert.strictEqual(pushes.length, 1);
  assert.strictEqual(pushes[0].ph, 6.42);
  assert.strictEqual(pushes[0].cal, 'a1b2c3d4');

  // A reply that matches an outgoing command still resolves the waiter, not the push listeners.
  const pending = session.ask('PH');
  await tick();
  t.receive('{"cmd":"PH","ok":true,"ph":6.4}');
  const msg = await pending;
  assert.strictEqual(msg.ph, 6.4);
  assert.strictEqual(pushes.length, 1);

  // A READING line that does match a waiter is consumed by the waiter.
  const pendingReading = session.ask('READING');
  await tick();
  t.receive('{"cmd":"READING","ok":true,"ph":6.1}');
  const readingMsg = await pendingReading;
  assert.strictEqual(readingMsg.ph, 6.1);
  assert.strictEqual(pushes.length, 1);

  // Boot noise and malformed lines are still ignored.
  t.receive('SOILSCAN-MINI boot');
  t.receive('not json');
  assert.strictEqual(pushes.length, 1);

  // read() keeps working and returns only reading fields.
  const pendingRead = session.read('PH');
  await tick();
  t.receive('{"cmd":"PH","ok":true,"ph":6.4,"cal":"tok"}');
  const values = await pendingRead;
  assert.deepStrictEqual(values, { ph: 6.4, cal: 'tok' });

  // readStable reports progress after each of the n reads (1/3 -> 2/3 -> 3/3).
  const t2 = fakeTransport();
  const session2 = link.createSession(t2);
  const progress = [];
  const stablePromise = session2.readStable('PH', 3, 10, 1, (i, n) => progress.push([i, n]));
  for (let k = 0; k < 3; k++) {
    await new Promise((resolve) => setTimeout(resolve, 30));
    t2.receive('{"cmd":"PH","ok":true,"ph":6.4}');
  }
  const stable = await stablePromise;
  assert.deepStrictEqual(progress, [[1, 3], [2, 3], [3, 3]]);
  assert.ok(Math.abs(stable.ph - 6.4) < 1e-9);

  console.log('soilscan_link session tests passed');
}

main().catch((err) => { console.error(err); process.exit(1); });
