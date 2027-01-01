import assert from 'node:assert/strict';
import { mkdtemp, readFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';
import { openArchiveFilters, openRideSheet } from './ride-stage.mjs';

export async function checkPortableRides(browser, origin) {
  const context = await browser.newContext({ locale: 'en-US' });
  const page = await context.newPage(), external = [], errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await context.route(/^https?:/, route => {
    if (new URL(route.request().url()).origin === origin) return route.continue();
    external.push(route.request().url());
    return route.abort();
  });
  const dir = await mkdtemp(join(tmpdir(), 'ninebot-selected-rides-'));
  try {
    await page.goto(origin + '/archive-test?native&same-name&partial&endpoints');
    await openArchiveFilters(page);
    await page.locator('#account').selectOption('account-a');
    await page.waitForFunction(() => fixture.subscriptions.length === 1);
    await openArchiveFilters(page);
    await page.locator('#start-date').fill('2026-08-01');
    await page.locator('#end-date').fill('2026-09-30');
    await page.locator('#apply').click();
    await page.waitForFunction(() => fixture.subscriptions.length === 2);
    await page.evaluate(() => fixture.baseline());
    await page.locator('ha-map').waitFor({ state: 'attached' });
    await openRideSheet(page, 'library');
    await page.locator('#compare').click();
    await page.locator('#rides .ride').nth(1).click();
    await openRideSheet(page, 'details');
    await page.getByText('Offline copy', { exact: true }).click();
    const opt = page.getByLabel('Include precise tracks');
    assert.equal(await opt.isChecked(), false);
    const downloaded = async name => {
      const [file] = await Promise.all([page.waitForEvent('download'),
        page.getByRole('button', { name: 'Export selected rides' }).click()]);
      const path = join(dir, name + '.html');
      await file.saveAs(path);
      return path;
    };
    const scalar = await downloaded('scalar');
    const inspection = await context.newPage();
    await inspection.goto(pathToFileURL(scalar).href);
    const getFile = () => inspection.locator('#ninebot-rides').evaluate(el => JSON.parse(el.textContent));
    const a = await getFile();
    assert.deepEqual(a.rides.map(r => [r.slot, r.vehicle, r.distance_m, r.duration_s, r.energy_wh]),
      [[1, 1, 1200, 600, 90], [2, 2, 2400, 900, null]]);
    assert.equal(a.active, 2);
    assert.ok(a.rides.every(r => !('geometry' in r)));
    const summaries = inspection.locator('main section');
    assert.match(await summaries.first().innerText(), /90 Wh/);
    assert.match(await summaries.last().innerText(), /Vehicle 2 · Ride 2 · Selected at export[\s\S]+Not recorded/);
    assert.doesNotMatch(await readFile(scalar, 'utf8'), /synthetic-|202609|202608|longitude|latitude/);
    await opt.check();
    const precise = await downloaded('precise');
    assert.equal(await opt.isChecked(), false);
    await inspection.goto(pathToFileURL(precise).href);
    const b = await getFile();
    assert.equal(b.active, a.active);
    assert.deepEqual(b.rides.map(({ geometry, ...rest }) => rest), a.rides);
    assert.deepEqual(b.rides.map(r => [r.geometry.kind, r.geometry.total, r.geometry.points.length]),
      [['sampled_unverified', 60, 58], ['server_simplified', 2, 2]]);
    assert.equal(await inspection.locator('details').first().locator('polyline').count(), 2);
    assert.equal(await inspection.locator('details[open] circle').count(), 2);
    assert.equal(await inspection.locator('details[open] polyline').count(), 0);
    const sent = await page.evaluate(() => fixture.requests.map(r => r.message)
      .filter(m => m.type === 'ninebot/history/export_selection'));
    assert.deepEqual(sent.map(m => m.include_track), [false, true]);
    assert.deepEqual(sent[0].rides.map(r => [r.device_id, r.ride_id, r.query_month]), [
      ['synthetic-a', 'synthetic-ride', '202609'], ['synthetic-b', 'synthetic-ride', '202608']]);
    await page.goto(origin + '/replay/?lang=en');
    const upload = page.locator('#ride-file');
    await upload.setInputFiles(precise);
    await page.waitForFunction(() => document.querySelector('#active').textContent.includes('Vehicle 2 · Ride 2'));
    assert.match(await page.locator('#quality').textContent(), /endpoints|start and end/i);
    assert.equal(await page.locator('td.current').nth(2).textContent(), '—');
    await upload.setInputFiles(scalar);
    await page.waitForFunction(() => !document.querySelector('.leaflet-container') &&
      document.querySelector('#active').textContent.includes('Vehicle 2 · Ride 2'));
    await upload.setInputFiles({ name: 'broken.html', mimeType: 'text/html', buffer: Buffer.from('<h1>Broken</h1>') });
    await page.getByText('Choose a ride file exported from the Ninebot map.').waitFor();
    assert.equal(await page.locator('#active').textContent(), '');
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
  } finally {
    await context.close();
    await rm(dir, { recursive: true, force: true });
  }
}
