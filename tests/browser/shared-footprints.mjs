/** Exercise the same two archived rides in the offline card and HA map adapter. */
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { join } from 'node:path';
import { serveReplay } from './replay-server.mjs';
import { addCardRide, closeRideSheet, openArchiveFilters, openRideSheet } from './ride-stage.mjs';

const require = createRequire(import.meta.url);
const playwright = require(join(process.env.BROWSER_TEST_DEPS, 'node_modules/playwright'));
const engine = process.env.BROWSER_TEST_ENGINE ?? 'chromium';
const { server, origin } = await serveReplay();
let browser;

async function withPage(options, check) {
  const page = await browser.newPage(options);
  const errors = [], external = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/*', route => {
    const url = new URL(route.request().url());
    if (url.origin === origin) return route.continue();
    external.push(url.href);
    return route.abort();
  });
  try {
    await check(page);
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
  } finally { await page.close(); }
}

async function checkCard(page) {
  await page.goto(origin + '/?overlap');
  await page.waitForFunction(() => !fixtureCard.busy && fixtureCard.activeTrack && fixtureCard.routeMap.renderer);
  const toggle = page.getByRole('button', { name: '共同采样区域', exact: true });
  await toggle.waitFor({ state: 'hidden' });
  await addCardRide(page, page.getByRole('button', { name: /加入比较 · Synthetic B/ }));
  await page.waitForFunction(() => !fixtureCard.busy && fixtureCard.tracks.tracks.size === 2);
  await page.evaluate(async () => {
    const { syntheticDetail, syntheticRide } = await import('/replay/synthetic-archive.mjs');
    const endpointRide = { ...syntheticRide('synthetic-a', { august: true }), detail_saved: true };
    const respond = fixtureHass.callWS;
    fixtureHass.callWS = request => {
      if (request.service === 'get_trip_detail' && request.service_data.ride_id === endpointRide.ride_id) {
        fixtureRequests.push(request);
        return Promise.resolve({ response: syntheticDetail(endpointRide, request.service_data, { endpointsOnly: true }) });
      }
      return respond(request);
    };
    fixtureCard.choose(endpointRide, true);
  });
  await page.waitForFunction(() => !fixtureCard.busy && fixtureCard.activeTrack?.kind === 'server_simplified');
  const markers = page.locator('.ninebot-footprint-pin');
  const status = page.locator('.stage-footprints [role=status]');
  assert.equal(await markers.count(), 0);
  assert.equal(await toggle.getAttribute('aria-expanded'), 'false');
  const before = await page.evaluate(() => fixtureRequests.length);
  const explore = page.getByRole('button', { name: '本趟新增区域' });
  await explore.click();
  assert.match(await status.textContent(), /请高亮一趟/);
  assert.equal(await markers.count(), 0);
  await toggle.press('Enter');
  assert.equal(await toggle.getAttribute('aria-expanded'), 'true');
  assert.match(await status.textContent(), /共同区域 · 2.*参与统计的行程 · 2.*仅有端点或单点的行程 · 1/);
  assert.match(await status.textContent(), /采样缺段的行程 · 2/);
  assert.equal(await markers.count(), 2);
  const area = page.locator('#shared-footprint-areas').getByRole('button', { name: '区域 1 · 2 趟' });
  const picker = page.getByRole('dialog', { name: '选择在此区域有采样的行程' });
  await area.press('Space');
  await picker.waitFor();
  assert.equal(await picker.locator('.pin-choices button').count(), 2);
  await picker.getByRole('button', { name: /Synthetic A/ }).click();
  assert.equal(await page.evaluate(() => fixtureCard.activeRide.query_month), '202609');
  await page.waitForFunction(() => fixtureCard.shadowRoot.activeElement?.dataset.control?.startsWith('footprint:'));
  await markers.first().click();
  await picker.waitFor();
  await page.keyboard.press('Escape');
  await picker.waitFor({ state: 'hidden' });
  assert.equal(await page.evaluate(() => fixtureRequests.length), before);
  assert.equal(await page.locator('.leaflet-container').count(), 1);
  const bounds = await area.boundingBox();
  assert.ok(bounds.height >= 44 && bounds.x + bounds.width <= 320);

  await explore.click();
  assert.match(await status.textContent(), /新增采样格 · 0\/2.*未计入的行程 · 1/);
  assert.equal(await markers.count(), 0);
  await toggle.click();
  await page.locator('[data-control="recorded-time"]').click();
  await page.waitForFunction(() => fixtureCard.routeMap.tracks.some(track => track.kind === 'recorder_observations'));
  assert.match(await status.textContent(), /共同区域 · 2/);
  await toggle.click();
  assert.equal(await markers.count(), 0);
  await toggle.click();
  await area.press('Enter');
  await picker.waitFor();
  await page.evaluate(() => {
    fixtureTrackDenied.add('synthetic-b');
    fixtureTrackFeeds.get('synthetic-b')({ type: 'closed', reason: 'denied' });
  });
  await picker.waitFor({ state: 'hidden' });
  assert.equal(await page.locator('.pin-choices button').count(), 0);
  assert.equal(await markers.count(), 0);
  assert.match(await status.textContent(), /至少需要两趟.*仅有端点或单点的行程 · 1/);
}

async function checkArchive(page) {
  await page.goto(origin + '/archive-test?native');
  await openArchiveFilters(page);
  await page.getByLabel('Account', { exact: true }).selectOption('account-a');
  await page.waitForFunction(() => fixture.subscriptions.length === 1);
  await openArchiveFilters(page);
  await page.getByLabel('Start date', { exact: true }).fill('2026-08-01');
  await page.getByLabel('End date', { exact: true }).fill('2026-09-30');
  await page.getByRole('button', { name: 'Show rides' }).click();
  await page.waitForFunction(() => fixture.subscriptions.length === 2);
  await page.evaluate(() => fixture.baseline());
  await openRideSheet(page, 'library');
  await page.getByRole('button', { name: 'Compare another ride' }).click();
  await page.locator('#rides .ride').filter({ hasText: 'Synthetic B' }).click();
  await closeRideSheet(page);
  const map = page.locator('ha-map');
  await map.waitFor();
  await page.waitForFunction(() => fixture.requests.filter(({ message }) => message.service === 'get_trip_detail').length === 2,
    null, { timeout: 5000 });
  const before = await page.evaluate(() => fixture.requests.length);
  await page.evaluate(() => Object.defineProperty(navigator, 'clipboard', { configurable: true,
    value: { writeText: async text => { window.copiedCounts = text; } } }));
  await page.getByRole('button', { name: 'New sampled areas' }).click();
  const firstCell = page.getByRole('button', { name: 'New cell 1' });
  await firstCell.click({ timeout: 4000 });
  assert.equal(await firstCell.getAttribute('aria-pressed'), 'true');
  const cell = await map.evaluate(node => {
    const pins = node.editableLocations.filter(m => m.id.startsWith('ninebot-footprint-'));
    return { bounds: node.bounds, markers: pins.map(pin => pin.location) };
  });
  assert.equal(cell.markers.length, 1);
  assert.deepEqual(cell.bounds, cell.markers, 'The basic HA map must pan to the selected sample');
  const view = await map.evaluate(node => {
    node.setView = (point, zoom) => { node.centered = { point, zoom }; };
    const pin = node.editableLocations.find(m => m.id.startsWith('ninebot-footprint-'));
    node.dispatchEvent(new CustomEvent('editable-location-clicked', { detail: { id: pin.id } }));
    return node.centered;
  });
  assert.deepEqual(view, { point: cell.markers[0], zoom: 14 });
  await page.getByRole('button', { name: 'Copy counts' }).click();
  assert.equal(await page.evaluate(() => window.copiedCounts), 'New sampled cells · 1 of 3');
  assert.equal(await page.evaluate(() => fixture.requests.length), before);
  await page.getByRole('button', { name: 'Shared sampled areas' }).click();
  assert.match(await page.locator('.stage-footprints [role=status]').textContent(), /Shared areas · 2/);
  assert.equal(await map.count(), 1);
  await map.evaluate(node => {
    const marks = node.editableLocations.filter(marker => marker.id.startsWith('ninebot-footprint-'));
    if (marks.length !== 2 || marks.some(marker => !marker.activatable || marker.locationEditable || marker.fit ||
      marker.elementSize.join() !== '44,44')) throw new Error('Unexpected map marker settings');
    node.dispatchEvent(new CustomEvent('editable-location-clicked', { detail: { id: marks[0].id } }));
  });
  const picker = page.getByRole('dialog', { name: 'Choose a ride sampled in this area' });
  const choices = picker.locator('#choices .ride');
  assert.equal(await choices.count(), 2);
  await choices.filter({ hasText: 'Synthetic A' }).click();
  assert.equal(await page.evaluate(() => fixture.requests.length), before);
  assert.match(await page.locator('#active').textContent(), /Synthetic A/);
  await page.evaluate(() => fixture.close('denied'));
  assert.equal(await map.count(), 0);
  assert.equal(await page.getByRole('button', { name: 'Shared sampled areas' }).count(), 0);
  assert.equal(await page.getByRole('button', { name: 'New sampled areas' }).count(), 0);
}

try {
  browser = await playwright[engine].launch({ headless: true,
    executablePath: process.env.BROWSER_TEST_EXECUTABLE || undefined });
  await withPage({ viewport: { width: 320, height: 720 }, colorScheme: 'light' }, checkCard);
  await withPage({ viewport: { width: 1080, height: 900 }, colorScheme: 'dark' }, checkArchive);
  console.log(`${engine}: shared cells, endpoint coverage, same-map selection, Recorder exclusion and withdrawal passed`);
} finally {
  await browser?.close();
  server.close();
}
