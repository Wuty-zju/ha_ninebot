/** Actual downloads from both authenticated views, using only synthetic Home Assistant data. */
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { join } from 'node:path';
import { closeRideSheet, openArchiveFilters, openRideSheet } from './ride-stage.mjs';
import { serveReplay } from './replay-server.mjs';

const require = createRequire(import.meta.url);
const playwright = require(join(process.env.BROWSER_TEST_DEPS, 'node_modules/playwright'));
const engine = process.env.BROWSER_TEST_ENGINE ?? 'chromium';
const { server, origin } = await serveReplay();
let browser;

async function withPage(options, check) {
  const page = await browser.newPage({ ...options, acceptDownloads: true });
  const errors = [], external = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/*', route => {
    const requested = new URL(route.request().url());
    if (requested.origin === origin) return route.continue();
    external.push(requested.href);
    return route.abort();
  });
  try {
    await check(page);
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
  } finally { await page.close(); }
}

function addExportEvidence(inPanel) {
  const hass = inPanel ? fixture.panel._hass : fixtureHass;
  const realCall = hass.callWS;
  window.csvClicks = 0;
  window.csvReads = [];
  window.holdCsv = () => {
    let release;
    const promise = new Promise(resolve => { release = resolve; });
    window.csvGate = { promise, release, started: false, finished: false };
  };
  const click = HTMLAnchorElement.prototype.click;
  HTMLAnchorElement.prototype.click = function () {
    if (this.download.endsWith('.csv')) window.csvClicks++;
    return click.call(this);
  };
  hass.callWS = async message => {
    const result = await realCall(message);
    if (message.service !== 'get_trip_detail') return result;
    const args = message.service_data, ride = result.response.ride;
    const summary = ride.track_summary;
    const invalid = summary.total_known > 2 ? 2 : 0;
    Object.assign(summary, { scan_complete: true, invalid_points: invalid,
      valid_points: summary.total_known - invalid, returned: ride.track.length });
    if (args.max_points === 1) summary.next_offset = 1;
    if (args.max_points === 1 || args.max_points === 2000) window.csvReads.push(args);
    const gate = window.csvGate;
    if (gate && args.max_points === 1) {
      gate.started = true;
      await gate.promise;
      gate.finished = true;
    }
    return result;
  };
}

async function verifyDownload(page, button) {
  const downloaded = page.waitForEvent('download');
  await button.click();
  const file = await downloaded;
  assert.match(file.suggestedFilename(), /^ninebot-track_\d{4}-\d\d-\d\dT\d\d-\d\d-\d\d\.\d{3}Z\.csv$/);
  const text = (await readFile(await file.path(), 'utf8')).trim();
  assert.doesNotMatch(text, /synthetic-ride|Synthetic A|Synthetic B|synthetic-a|ha-original|2026-09-03T08:00/);
  const [header, ...lines] = text.split('\r\n');
  const fields = header.split(',');
  const rows = lines.map(line => Object.fromEntries(line.split(',').map((value, index) => [fields[index], value])));
  assert.equal(rows.length, 58);
  assert.equal(rows[0].latitude_raw, '30');
  assert.equal(rows.find(row => row.sequence === '17').missing_before, '2');
  assert.ok(rows.every(row => row.sample_time_utc === '' && row.coordinate_system === 'unverified' &&
    row.source_mode === 'ride_archive'));
  const reads = await page.evaluate(() => window.csvReads);
  assert.deepEqual(reads.map(row => [row.device_id, row.point_offset, row.max_points]),
    [['synthetic-a', 0, 2000], ['synthetic-a', 0, 1]]);
  assert.ok(reads.every(row => row.local_only && row.include_track));
}

async function checkCard(page) {
  await page.goto(origin + '/?overlap');
  await page.waitForFunction(() => !fixtureCard.busy && fixtureCard.activeTrack?.points.length === 58);
  await page.evaluate(addExportEvidence, false);
  await openRideSheet(page, 'library');
  await page.locator('.ride .choose').filter({ hasText: 'Synthetic A' }).click();
  await openRideSheet(page, 'details');
  const button = page.getByRole('button', { name: '下载归档轨迹采样（CSV）', exact: true });
  await verifyDownload(page, button);
  const bounds = await button.boundingBox();
  assert.ok(bounds.height >= 44 && bounds.x + bounds.width <= 390);

  await page.evaluate(() => holdCsv());
  await button.click();
  await page.waitForFunction(() => csvGate.started);
  for (const label of ['Synthetic B', 'Synthetic A']) {
    await openRideSheet(page, 'library');
    await page.locator('.ride .choose').filter({ hasText: label }).click();
    await page.waitForFunction(name => !fixtureCard.busy && fixtureCard.activeRide?.vehicle_label === name, label);
  }
  await page.evaluate(() => csvGate.release());
  await page.waitForFunction(() => csvGate.finished);
  assert.equal(await page.evaluate(() => csvClicks), 1);

  await openRideSheet(page, 'details');
  await page.evaluate(() => holdCsv());
  await button.click();
  await page.waitForFunction(() => csvGate.started);
  await page.evaluate(() => {
    fixtureTrackDenied.add('synthetic-a');
    fixtureTrackFeeds.get('synthetic-a')({ type: 'closed', reason: 'denied' });
    csvGate.release();
  });
  await button.waitFor({ state: 'hidden' });
  await page.waitForFunction(() => csvGate.finished);
  assert.equal(await page.evaluate(() => csvClicks), 1);
  assert.equal(await page.evaluate(() => fixtureCard.activeTrack), undefined);
}

async function checkArchive(page) {
  await page.goto(origin + '/archive-test');
  await openArchiveFilters(page);
  await page.getByLabel('Account', { exact: true }).selectOption('account-a');
  await page.waitForFunction(() => fixture.subscriptions.length === 1);
  await openArchiveFilters(page);
  await page.getByLabel('Start date', { exact: true }).fill('2026-08-01');
  await page.getByLabel('End date', { exact: true }).fill('2026-09-30');
  await page.getByRole('button', { name: 'Show rides' }).click();
  await page.waitForFunction(() => fixture.subscriptions.length === 2);
  await page.evaluate(() => fixture.baseline());
  await page.waitForFunction(() => fixture.panel.shadowRoot.querySelector('#quality').textContent.includes('coordinates'));
  await page.evaluate(addExportEvidence, true);
  await openRideSheet(page, 'library');
  await page.locator('#rides .ride').filter({ hasText: 'Synthetic A' }).click();
  await openRideSheet(page, 'details');
  const button = page.getByRole('button', { name: 'Download archived track samples (CSV)', exact: true });
  await verifyDownload(page, button);
  await closeRideSheet(page);
}

try {
  browser = await playwright[engine].launch({ headless: true,
    executablePath: process.env.BROWSER_TEST_EXECUTABLE || undefined });
  await withPage({ viewport: { width: 390, height: 844 }, colorScheme: 'light' }, checkCard);
  await withPage({ viewport: { width: 1080, height: 900 }, colorScheme: 'dark' }, checkArchive);
  console.log(`${engine}: authorized card and archive files, raw sample gaps, ride switch and late revocation passed`);
} finally {
  await browser?.close();
  server.close();
}
