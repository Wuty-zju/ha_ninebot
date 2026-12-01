import assert from 'node:assert/strict';
import test from 'node:test';
import { ledgerRange, readRideLedger } from '../../custom_components/ninebot/frontend/ride-ledger.js';

const version = 'a'.repeat(32) + ':8';
const start = '2026-10-01', end = '2026-10-31', device = 'synthetic';
function ride(id, wh, from = '2026-09-30T15:58:00Z', to = '2026-09-30T16:28:00Z') {
  return { ride_id: id, start_time: from, end_time: to, distance_m: 2000, duration_s: 600,
    energy_wh: wh, energy_intensity_wh_per_km: wh === null ? null : wh / 2,
    warnings: ['duration_time_difference'], trail: [[120, 30]], vehicle: '=PRIVATE()' };
}
function page(rows, cursor = null) {
  return { sort: 'desc', date_basis: 'end', range: { start_date: start, end_date: end,
    time_zone: 'Asia/Shanghai' }, source_mode: 'ride_archive', selection_version: version,
    rides: rows, next_cursor: cursor };
}
const run = (read, current = () => true) => readRideLedger({ device, start, end, read, current });

test('CSV assigns a midnight ride once by Shanghai end date and keeps zero, missing and elapsed time distinct', async () => {
  const pages = [page([ride('private-1', null)], 'cursor'), page([ride('private-2', 0)])];
  const queries = [];
  const result = await run(async args => { queries.push(args); return pages.shift(); });
  assert.equal(result.count, 2);
  assert.equal(queries.length, 2);
  assert.deepEqual(queries[0], { device_id: device, start_date: start, end_date: end,
    date_basis: 'end', sort: 'desc', limit: 100 });
  assert.deepEqual(queries[1], { ...queries[0], cursor: 'cursor' });
  const text = await result.file.text(), rows = text.trimEnd().split('\r\n');
  assert.equal(rows.length, 3);
  assert.equal(rows[1], '2026-10-01,2026-09-30T15:58:00Z,2026-09-30T16:28:00Z,2,600,1800,,,duration_differs');
  assert.ok(rows[2].endsWith(',0,0,duration_differs'));
  assert.doesNotMatch(text, /private|PRIVATE|trail|120,30|synthetic/);
  assert.equal(ledgerRange(start, end), true);
  assert.equal(ledgerRange('2026-09-30', end), false);
  assert.equal(ledgerRange('2026-02-30', '2026-03-02'), false);
});

test('CSV discards partially collected rows after revocation, revision change, duplicate pages or budget', async () => {
  let current = true, n = 0;
  await assert.rejects(run(async () => {
    if (++n === 1) return page([ride('one', 14)], 'first');
    current = false; return page([ride('two', 15)]);
  }, () => current), /denied/);
  assert.equal(n, 2);
  for (const second of [{ ...page([]), selection_version: 'b'.repeat(32) + ':9' },
    page([ride('one', 14)]), page([], 'first')]) {
    const rows = [page([ride('one', 14)], 'first'), second];
    await assert.rejects(run(async () => rows.shift()), /read_error/);
  }
  let count = 0;
  await assert.rejects(run(async () => page([ride(String(++count), null)], 'p' + count)), /ledger_limit/);
  assert.equal(count, 5);
});

test('calendar keeps a reliable interval and labels the separately reported ride duration', async () => {
  const { makeRideCalendar } = await import('../../custom_components/ninebot/frontend/ride-calendar.js');
  const saved = Object.getOwnPropertyDescriptor(globalThis, 'location');
  Object.defineProperty(globalThis, 'location', { configurable: true, value: new URL('http://example.invalid') });
  try {
    const sample = { ...ride('example', 0), device_id: device };
    const { file, count } = await makeRideCalendar([sample], 'account', 'en',
      { distance: 'Distance', duration: 'Duration', energy: 'Energy' }, new Date('2026-11-01T12:00:00Z'));
    const text = (await file.text()).replaceAll('\r\n ', '');
    assert.equal(count, 1);
    assert.match(text, /DTSTART:20260930T155800Z\r\nDTEND:20260930T162800Z/);
    assert.match(text, /Reported ride duration 10 min/);
    assert.match(text, /Time between start and end 30 min/);
    assert.doesNotMatch(text, /private|synthetic/);
  } finally {
    if (saved) Object.defineProperty(globalThis, 'location', saved);
    else delete globalThis.location;
  }
});


test('a catalog notification before the last CSV page arrives retires only that export', async () => {
  const { NinebotTripCard } = await import('../../custom_components/ninebot/frontend/ninebot-trip-card.js');
  const { TripCardView } = await import('../../custom_components/ninebot/frontend/trip-card-view.js');
  const { FleetBrowser } = await import('../../custom_components/ninebot/frontend/fleet-browser.js');
  const old = Object.getOwnPropertyDescriptor(globalThis, 'document');
  let finish, download = 0;
  Object.defineProperty(globalThis, 'document', { configurable: true, value: {
    hidden: false, body: { append() {} },
    createElement: () => ({ click() { download++; }, remove() {} }),
  } });
  try {
    const browser = { start, end, epoch: 3, current: epoch => epoch === browser.epoch,
      hass: { user: { id: 'tester' }, connection: {}, connected: true },
      selected: new Set([0]), resolved: new Map([[0, device]]), streams: [{device, revision: version}],
      page: {}, pages: new Map(), busy: false, forgetPages: FleetBrowser.prototype.forgetPages,
      invoke: () => new Promise(resolve => { finish = resolve; }) };
    const card = { browser, labels: () => ({}), render() {}, tracks: { tracks: new Map() } };
    const view = Object.create(TripCardView.prototype);
    view.card = card; card.view = view;
    const delivery = view.exportLedger(device);
    NinebotTripCard.prototype.historyUpdate.call(card, { type: 'changed',
      vehicles: [{ device_id: device, selection_version: version + '1' }] });
    assert.equal(browser.epoch, 3);
    assert.equal(view.ledger.current(), false);
    finish(page([ride('retired', 0)]));
    await delivery;
    assert.equal(download, 0);
  } finally {
    if (old) Object.defineProperty(globalThis, 'document', old);
    else delete globalThis.document;
  }
});
