import { openArchiveFilters, openRideSheet } from './ride-stage.mjs';
/** Open a hand-picked commute collection in the HA archive panel. */
import assert from 'node:assert/strict';
import { mkdir } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';
import { serveReplay } from './replay-server.mjs';

export async function checkCommuteComparison(browser, origin, output) {
  const page = await browser.newPage({ viewport: { width: 900, height: 860 }, hasTouch: true,
    timezoneId: 'America/Los_Angeles', locale: 'en-US' });
  const errors = [], unexpectedRequests = [];
  try {
    page.on('pageerror', error => errors.push(error.message));
    await page.route('**/*', async route => {
      const request = route.request();
      const url = new URL(request.url());
      if (url.origin !== origin || request.method() !== 'GET') {
        unexpectedRequests.push(`${request.method()} ${url.href}`);
        return route.abort();
      }
      return route.continue();
    });
    // The inclusive range is Aug 19–Sep 15 in Shanghai, where it is already Sep 15.
    await page.clock.setFixedTime(new Date('2026-09-14T16:30:00Z'));
    const url = origin + '/archive-test?commute&native';
    await page.goto(url);
    await page.getByLabel('Account', { exact: true }).selectOption('account-a');
    await page.waitForFunction(() => fixture.subscriptions.length === 1);
    await openArchiveFilters(page);
    await page.locator('#end-date').fill('2026-09-16');
    await page.locator('#apply').click();
    await page.waitForFunction(() => fixture.subscriptions.length === 2);
    await page.evaluate(() => fixture.baseline());

    const map = page.locator('ha-map');
    const slider = page.getByRole('slider', { name: 'Recorded time' });
    const recordedTime = page.getByRole('button', { name: 'Recorded time' });
    const points = page.locator('.commute-point');
    const overlap = page.getByRole('button', { name: '2 rides at this point' });
    const choices = page.locator('#commute-choices').getByRole('button');
    const comparison = page.locator('#commute-comparison');
    const missing = page.locator('#commute-missing-energy');
    const detailRefs = () => page.evaluate(() => fixture.requests.map(({ message }) => message)
      .filter(({ service }) => service === 'get_trip_detail')
      .map(({ service_data: { device_id, query_month, ride_id } }) => [device_id, query_month, ride_id]));
    await map.waitFor({ state: 'attached' });
    const mapElement = await map.elementHandle();
    await openRideSheet(page, 'library');
    await page.locator('#collection-summary').click();
    const selected = page.locator('#rides').getByRole('checkbox');
    assert.equal(await selected.count(), 6, 'The archive supplies rides on both sides of the commute date window');
    await selected.nth(0).check();
    await selected.nth(1).check();
    await page.evaluate(() => { Math.random = () => 0; });
    const quiz = page.getByRole('dialog', { name: 'Which ride was it?' });
    const beforeQuiz = (await detailRefs()).length;
    await page.getByRole('button', { name: 'Guess by numbers' }).press('Enter');
    await quiz.getByRole('button', { name: 'Reveal ride' }).waitFor();
    assert.equal((await detailRefs()).length, beforeQuiz);
    await page.keyboard.press('Escape');
    await page.getByRole('button', { name: 'Guess by route shape' }).tap();
    await quiz.locator('canvas').waitFor();
    assert.equal((await detailRefs()).length, beforeQuiz + 1);
    assert.ok(await quiz.locator('canvas').evaluate(node =>
      node.getContext('2d').getImageData(0, 0, node.width, node.height).data.some(byte => byte > 0)));
    await quiz.getByRole('button', { name: 'Reveal ride' }).press('Enter');
    await quiz.getByRole('button', { name: 'Show on map' }).press('Enter');
    await quiz.waitFor({ state: 'hidden' });
    assert.equal(await map.evaluate((node, original) => node === original, mapElement), true);
    assert.equal(await page.getByRole('button', {name: 'Play points'}).count(), 0);
    await openRideSheet(page, 'library');
    for (const checkbox of await selected.all()) await checkbox.check();
    await page.locator('#collection-shelf').selectOption('commute');
    await page.locator('#collection-save').click();
    const before = (await detailRefs()).length;
    await page.locator('#collection-open').click();
    await comparison.waitFor();
    assert.equal(await points.count(), 2, 'Three measured rides occupy two chart positions');
    assert.match(await missing.innerText(), /Synthetic A[\s\S]*Sep 9, 2026/);
    assert.equal((await detailRefs()).length, before, 'Opening the plot only needs ride summaries');

    const highlights = comparison.locator('.commute-highlights details');
    assert.match(await highlights.first().textContent(), /Shortest ride · 5 min.*Sep 9, 2026/);
    assert.equal(await highlights.last().locator('button').count(), 2, 'Both rides tied at the lowest Wh/km');
    const tradeoffs = comparison.locator('#commute-tradeoffs');
    await tradeoffs.locator('summary').click();
    assert.match(await tradeoffs.textContent(), /Among 3 of 4 rides/);
    assert.equal(await tradeoffs.getByRole('button').count(), 3);
    const active = page.locator('#active');
    const metrics = page.locator('#metrics td.current');
    await comparison.locator('.commute-point[aria-label*="120 Wh/km"]').tap();
    await page.locator('[data-reading=duration]').filter({ hasText: '6 min' }).waitFor();
    assert.equal(await choices.count(), 0);
    const chooseRide = async (label, date, activation) => {
      await openRideSheet(page, 'library');
      await overlap.press('Enter');
      assert.equal(await choices.count(), 2, 'Only the two boundary rides belong to the overlapping point');
      const choice = choices.filter({ hasText: label });
      assert.match(await choice.innerText(), date);
      await activation(choice);
      await active.filter({ hasText: label }).waitFor();
    };
    const checkSameMap = async () => {
      assert.equal(await map.count(), 1);
      assert.equal(await map.evaluate((node, original) => node === original, mapElement), true);
    };
    await chooseRide('Synthetic A', /Aug 19, 2026/, choice => choice.press('Enter'));
    assert.match(await page.locator('#quality').textContent(), /Start and end only/);
    assert.equal(await page.locator('[data-part=summary]').isVisible(), true);
    assert.equal(await slider.isVisible(), false);
    await checkSameMap();
    assert.deepEqual(await metrics.allTextContents(), ['1.2 km', '10 min', '90 Wh', '75.0 Wh/km', '7.2 km/h']);
    assert.deepEqual(await map.evaluate(node => node.paths.map(path =>
      [path.name, path.points.map(point => point.timestamp.toISOString())])), [
      ['Start', ['2026-08-18T16:00:00.000Z']], ['End', ['2026-08-18T16:10:00.000Z']],
    ]);
    assert.deepEqual(await map.evaluate(node => node.editableLocations), []);

    await chooseRide('Synthetic B', /Sep 15, 2026/, choice => choice.tap());
    await map.waitFor({ state: 'attached' });
    assert.equal(await slider.isVisible(), false);
    assert.ok(await map.evaluate(node => node.paths.some(path => path.points.some(row =>
      Math.abs(row.point[0] - 30.0021) < 1e-8))));
    const currentB = ['2.4 km', '10 min', '180 Wh', '75.0 Wh/km', '14.4 km/h'];
    assert.deepEqual(await metrics.allTextContents(), currentB);
    await checkSameMap();
    assert.ok(await map.evaluate(node => node.paths.some(path => path.points.length > 1)));
    await recordedTime.click();
    await slider.waitFor();
    await slider.press('Home');
    await slider.press('ArrowRight');
    assert.match(await slider.getAttribute('aria-valuetext'), /Synthetic B/);
    assert.equal(await map.evaluate(node => node.editableLocations.find(marker => marker.id === 'ninebot-replay')?.location[0]), 35);
    assert.deepEqual(await metrics.allTextContents(), currentB);
    assert.deepEqual((await detailRefs()).slice(before), [
      ['synthetic-a', '202609', 'short-commute'],
      ['synthetic-a', '202608', 'synthetic-ride'], ['synthetic-b', '202609', 'synthetic-ride'],
    ]);
    assert.equal(page.url(), url);

    await openRideSheet(page, 'library');
    await overlap.press('Enter');
    await choices.first().waitFor();
    if (output) await page.screenshot({ path: join(output, 'commute-comparison.png'), fullPage: true });
    // An unavailable row prevents exporting the collection as if every ride was authorized.
    const journal = page.getByRole('button', { name: 'Download ride journal (HTML)' });
    const downloads = [];
    page.on('download', file => downloads.push(file.suggestedFilename()));
    const beforeSummary = await page.evaluate(() => fixture.requests.length);
    await page.evaluate(() => fixture.hold('synthetic-b', 'ride_summary'));
    await journal.click();
    await page.waitForFunction(n => fixture.requests.slice(n).some(({ message }) =>
      message.type === 'ninebot/history/ride_summary' && message.device_id === 'synthetic-b'), beforeSummary);
    await page.evaluate(() => { fixture.lost.add('synthetic-b'); fixture.release('synthetic-b', 'ride_summary'); });
    await page.locator('#collection-status').filter({ hasText: 'Some saved rides are unavailable' }).waitFor();
    assert.equal(downloads.length, 0);
    await page.evaluate(() => fixture.lost.delete('synthetic-b'));
    await page.locator('#collection-open').click();
    await comparison.waitFor();
    // Start a private round and withdraw one of its vehicles before its detail arrives.
    for (const checkbox of (await selected.all()).slice(2)) await checkbox.uncheck();
    await Promise.all([page.waitForEvent('download'), journal.click()]);
    assert.equal(downloads.length, 1);
    const pending = (await detailRefs()).length;
    await page.evaluate(() => fixture.hold('synthetic-b'));
    await page.getByRole('button', { name: 'Guess by route shape' }).click();
    await page.waitForFunction(n => fixture.requests.filter(r => r.message.service === 'get_trip_detail').length > n, pending);
    await page.evaluate(() => {
      fixture.lost.add('synthetic-b');
      fixture.close('denied');
      fixture.baseline(1);
      fixture.release('synthetic-b');
    });
    await quiz.waitFor({ state: 'hidden' });
    assert.equal(downloads.length, 1);
    assert.equal(await page.locator('#quiz-choices').textContent(), '');
    assert.equal(await page.locator('#quiz-clue').textContent(), '');
    assert.equal(await page.locator('#quiz-result').textContent(), '');
    await comparison.waitFor({ state: 'hidden' });
    assert.equal(await points.count(), 0);
    assert.equal(await choices.count(), 0);
    assert.deepEqual((await missing.allTextContents()).filter(Boolean), []);
    assert.equal(await page.locator('#collection-list').textContent(), '');
    assert.equal(await active.textContent(), '');
    assert.equal(await page.locator('#sample').textContent(), '');
    assert.equal(await page.locator('#timeline').inputValue(), '0');
    assert.equal(await map.count(), 0);
    assert.deepEqual(await mapElement.evaluate(node => [node.paths, node.editableLocations]), [[], []]);
    assert.deepEqual(await metrics.allTextContents(), ['—', '—', '—', '—', '—']);
    assert.equal(await page.evaluate(() => fixture.subscriptions[1].active), false);
    assert.deepEqual(await page.evaluate(() => fixture.requests.map(({ message }) => message).filter(message => {
      if (message.type !== 'call_service') return !['ninebot/history/vehicles', 'ninebot/history/subscribe',
        'ninebot/history/ride_summary', 'ninebot/history/positions'].includes(message.type);
      return message.domain !== 'ninebot' || (message.service !== 'get_recorded_trips' &&
        (message.service !== 'get_trip_detail' || !message.service_data.local_only || !message.service_data.include_track));
    })), []);
    assert.deepEqual(await page.evaluate(() => fixture.requests.filter(({message}) =>
      message.type === 'ninebot/history/positions').map(({message}) => message.device_ids)), [['synthetic-b']]);
    // Decimal ratios with different binary representations still share a winner and one mark.
    const measured = await page.evaluate(async () => {
      const { showCommutes } = await import('/ninebot-static/commute-comparison.js');
      const make = (id, distance_m, energy_wh, warnings = []) => ({
        ride_id: id, vehicle_label: id, start_time: '2026-09-10T08:00:00Z',
        end_time: '2026-09-10T08:10:10Z', duration_s: 610, distance_m, energy_wh, warnings,
      });
      const rides = [make('A', 425, 10.2), make('B', 1275, 30.6), make('C', 1000, 24.001),
        make('D', 1000, 24, ['duration_time_difference'])];
      return ['en', 'zh-Hans'].map(locale => {
        const root = document.createElement('div');
        showCommutes(root, rides, locale, () => {});
        return {
          minima: [...root.querySelectorAll('.commute-highlights details')].map(group =>
            [...group.querySelectorAll('button')].map(button => button.textContent.split(' · ')[1])),
          markers: [...root.querySelectorAll('.commute-point')].map(point => point.textContent),
        };
      });
    });
    for (const result of measured) {
      assert.deepEqual(result.minima, [['A', 'B', 'C'], ['A', 'B', 'D']]);
      assert.deepEqual(result.markers, ['×2', '3']);
    }
    // Withdraw a vehicle after its scalar reads finish and before the file is handed to the browser.
    for (const format of ['journal', 'postcard']) {
      await page.reload();
      await page.getByLabel('Account', { exact: true }).selectOption('account-a');
      await page.waitForFunction(() => fixture.subscriptions.length > 0);
      await page.evaluate(() => fixture.baseline());
      await map.waitFor({ state: 'attached' });
      await openRideSheet(page, 'library');
      await page.locator('#collection-summary').click();
      const first = page.locator('#rides').getByRole('checkbox').first();
      if (!(await first.isChecked())) await first.check();
      await page.waitForFunction(() => document.querySelector('ninebot-archive-panel').shadowRoot
        .querySelector('#journal-create').disabled === false);
      let save = journal;
      if (format === 'postcard') {
        await page.getByRole('button', { name: 'Create postcard' }).click();
        save = page.getByRole('button', { name: 'Download PNG' });
        await save.waitFor();
      }
      await page.evaluate(() => fixture.hold('all', 'export_access'));
      const beforeExport = await page.evaluate(() => fixture.requests.length);
      await save.click();
      await page.waitForFunction(n => fixture.requests.slice(n).some(({ message }) =>
        message.type === 'ninebot/history/vehicles'), beforeExport);
      await page.evaluate(() => {
        fixture.lost.add('synthetic-a'); fixture.lost.add('synthetic-b');
        fixture.release('all', 'export_access');
      });
      await page.waitForFunction(n => fixture.requests.slice(n).filter(({ message }) =>
        message.type === 'ninebot/history/vehicles').length > 1, beforeExport);
      assert.equal(downloads.length, 1);
    }
    // Sep 11 in Shanghai, Sep 10 in the browser. The saved Sep 10 ride belongs to A.
    await page.clock.setFixedTime(new Date('2026-09-10T17:00:00Z'));
    await page.goto(url);
    await page.getByLabel('Account', { exact: true }).selectOption('account-a');
    await page.waitForFunction(() => fixture.subscriptions.length === 1);
    await page.evaluate(() => fixture.baseline());
    await map.waitFor({ state: 'attached' });
    await openRideSheet(page, 'library');
    const yesterday = page.getByRole('button', { name: 'Yesterday', exact: true });
    await yesterday.click();
    const found = page.locator('#rides').getByRole('button', { name: /Synthetic A.*September 10, 2026/ });
    await found.waitFor();
    assert.equal(await page.evaluate(() => fixture.subscriptions.length), 1);
    assert.equal(await page.locator('#rides button').count(), 1);
    const listReads = () => page.evaluate(() => fixture.requests.filter(({ message }) => message.service === 'get_recorded_trips').length);
    const once = await listReads();
    await yesterday.click();
    assert.equal(await listReads(), once);
    await found.click();
    await recordedTime.click();
    await slider.waitFor();
    await slider.focus();
    await slider.press('ArrowRight');
    await slider.press('ArrowRight');
    const position = await slider.inputValue(), firstMap = await map.elementHandle();
    assert.equal(position, '2');
    const firstDetails = await detailRefs();
    await openRideSheet(page, 'library');
    await page.getByRole('button', { name: 'Compare another ride' }).click();
    assert.ok(await page.locator('#start-date').evaluate(node => node.matches(':focus')));
    await page.locator('#start-date').fill('2026-09-09');
    await page.locator('#end-date').fill('2026-09-09'); // The first ride is outside the new window.
    await page.locator('#apply').click();
    const other = page.locator('#rides').getByRole('button', { name: /Synthetic A.*September 9, 2026/ });
    await other.waitFor();
    assert.ok(await other.evaluate(node => node.matches(':focus')));
    assert.deepEqual(await detailRefs(), firstDetails);
    assert.equal(await slider.inputValue(), position);
    assert.equal(await page.evaluate(() => fixture.subscriptions.length), 1);
    await other.click();
    await openRideSheet(page, 'details');
    const totals = await page.locator('#metrics td.selected').allTextContents();
    assert.match(totals[0], /1\.7 km/);
    assert.match(totals[2], /1\/2/);
    assert.ok(await map.evaluate((node, initial) => node === initial, firstMap));

    await openRideSheet(page, 'library');
    await page.getByRole('button', { name: 'Compare another ride' }).click();
    await page.locator('#start-date').fill('2026-09-08');
    await page.evaluate(() => fixture.hold('synthetic-a', 'get_recorded_trips'));
    await page.locator('#apply').click();
    await page.waitForFunction(() => fixture.panel.shadowRoot.querySelector('#rides').getAttribute('aria-busy') === 'true');
    assert.equal(await page.locator('#rides button').count(), 0);
    await page.evaluate(() => {
      fixture.lost.add('synthetic-a');
      fixture.close('denied');
      fixture.release('synthetic-a', 'get_recorded_trips');
    });
    await map.waitFor({ state: 'detached' });
    assert.equal(await page.locator('#rides button').count(), 0);
    assert.equal(await page.locator('#sample').textContent(), '');
    assert.deepEqual(errors, []);
    assert.deepEqual(unexpectedRequests, []);
  } finally {
    await page.close();
  }
  console.log('Commute comparison passed: Shanghai dates, overlapping rides, missing energy, local replay and access withdrawal.');
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const require = createRequire(import.meta.url);
  const { chromium } = require(join(process.env.BROWSER_TEST_DEPS, 'node_modules/playwright'));
  const output = process.env.BROWSER_TEST_OUTPUT;
  if (output) await mkdir(output, { recursive: true });
  const { server, origin } = await serveReplay();
  let browser;
  try {
    browser = await chromium.launch();
    await checkCommuteComparison(browser, origin, output);
  } finally {
    try { await browser?.close(); }
    finally { await new Promise(resolve => server.close(resolve)); }
  }
}
