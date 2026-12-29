import { addCardRide, openArchiveFilters, openRideSheet } from './ride-stage.mjs';
/** Exercise both authenticated map entry points using endpoint-only synthetic ride data. */
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { join } from 'node:path';
import { serveReplay } from './replay-server.mjs';

async function connectQuestions(isArchive) {
  const { syntheticRide, syntheticDetail } = await import('/replay/synthetic-archive.mjs');
  const device = isArchive ? 'synthetic-c' : 'synthetic-a';
  const base = { ...syntheticRide('synthetic-a'), device_id: device, detail_saved: true };
  const rides = Array.from({ length: 6 }, (_, index) => {
    const day = 26 - index;
    const energy = index === 2 ? null : index ? 120 : 90;
    const distance = index ? 2400 : 1200;
    return { ...base, ride_id: String.fromCharCode(97 + index), detail_id: String(index),
      start_time: `2026-09-${day}T08:00:00Z`, end_time: `2026-09-${day}T08:10:00Z`,
      distance_m: distance, energy_wh: energy, energy_intensity_wh_per_km: energy === null ? null : energy / distance * 1000 };
  });
  Object.assign(rides[1], { start_time: '2026-09-26T07:58:00Z', end_time: rides[0].start_time,
    duration_s: 120, duration_h: 1 / 30 });
  Object.assign(rides[2], { start_time: '2026-09-26T07:55:00Z', end_time: '2026-09-26T08:05:00Z' });
  rides[3].warnings = ['conflicting_time_representations'];
  const overlapQuestion = isArchive ? 'How long did these rides overlap?' : '这几趟时间重叠了多久？';
  const map = isArchive ? fixture.panel : fixtureCard;
  const hass = isArchive ? map._hass : fixtureHass;
  const subscribe = hass.connection.subscribeMessage.bind(hass.connection);
  const state = window.questionsTest = { calls: [], departures: [], reviews: [], watches: [], pending: null, rejectWatch: false, hold: false };
  const contexts = new Map();
  hass.connection.subscribeMessage = async (listener, message, options) => {
    if (message.type !== 'ninebot/assistant_selection_watch') return subscribe(listener, message, options);
    if (state.rejectWatch) throw { code: 'unauthorized' };
    const watch = { listener, message, options, active: true };
    state.watches.push(watch);
    return () => { watch.active = false; };
  };
  map.hass = { ...hass, config: { ...hass.config, time_zone: 'America/New_York' }, async callWS(message) {
    if (message.type === 'ninebot/history/export_selection') {
      state.reviews.push(message);
      if (state.denyReview) throw { code: 'unauthorized' };
      return { rides: message.rides.map(ref => {
        const { distance_m, duration_s, energy_wh } = rides.find(ride => ride.ride_id === ref.ride_id);
        return { distance_m, duration_s, energy_wh };
      }) };
    }
    if (message.type === 'ninebot/history/check_departure') {
      state.departures.push(message);
      if (message.route_mode === 'compare_routes') {
        return { route_mode: message.route_mode, checked_at: rides[0].start_time, ride_position: null,
          reserve_km: 8, target_percent: 80, vehicles: [{ device_id: device, state: 'reported',
            precise_range_km: 10.3, battery_soc_percent: 90, valid_for_s: 60, remaining_to_target_pp: 0, received_at: rides[0].start_time }],
          routes: [
            { ride_position: 1, distance_km: 1.2, duration_s: 300, margin_km: 1.1, state: 'within_reported_range', meets_plan: true },
            { ride_position: 2, distance_km: 2.4, duration_s: 120, margin_km: -0.1, state: 'exceeds_reported_range', meets_plan: false },
            { ride_position: 3, distance_km: null, duration_s: null, margin_km: null, state: 'missing_distance', meets_plan: null },
          ],
        };
      }
      return { checked_at: '2026-09-26T08:11:00Z', route_mode: 'round_trip', ride_position: 2, distance_km: 4.8, reserve_km: 5, target_percent: 80,
        vehicles: [{ device_id: device, precise_range_km: 12, margin_km: 2.2, battery_soc_percent: 90,
          state: 'within_reported_range', valid_for_s: 60, remaining_to_target_pp: 0, received_at: rides[0].start_time, meets_plan: true }] };
    }
    if (message.type === 'ninebot/ask_ride_selection') {
      state.calls.push(message);
      if (message.question === 'unsupported') throw { code: 'invalid_arguments' };
      const timing = message.question === overlapQuestion;
      const selected = message.rides ? message.rides.map(ref => rides.find(ride => ride.ride_id === ref.ride_id)) :
        contexts.get(message.selection_ref).filter((_, index) => timing || index !== 1);
      const ref = timing ? message.selection_ref : `test-selection-${state.calls.length}`;
      contexts.set(ref, selected);
      const known = selected.filter(row => row.energy_wh !== null);
      const energy = known.reduce((sum, row) => sum + row.energy_wh, 0);
      const km = known.reduce((sum, row) => sum + row.distance_m / 1000, 0);
      const totalKm = selected.reduce((sum, row) => sum + row.distance_m, 0) / 1000;
      const all = selected.length === known.length;
      const receipt = { data: { selection_ref: ref, rides: selected,
        map_url: '/ninebot-archive?view=' + 'a'.repeat(32),
        time_energy_tradeoffs: { eligible: known.map(row => selected.indexOf(row) + 1),
          choices: known.filter(row => row.energy_intensity_wh_per_km === Math.min(...known.map(ride => ride.energy_intensity_wh_per_km)))
            .map(row => selected.indexOf(row) + 1) },
        combined: { distance_km: totalKm, energy_wh: all ? energy : null, energy_intensity_wh_per_km: all ? energy / km : null },
        known_subset: { positions: known.map(row => selected.indexOf(row) + 1), distance_km: km,
          energy_wh: energy, energy_intensity_wh_per_km: energy / km } },
      quality: { selected: selected.length, known: { distance_km: selected.length,
        energy_wh: known.length, energy_intensity_wh_per_km: known.length } } };
      if (timing) {
        const pairs = selected.flatMap((left, index) => selected.slice(index + 1).map((right, offset) => {
          const start = Math.max(Date.parse(left.start_time), Date.parse(right.start_time));
          const end = Math.min(Date.parse(left.end_time), Date.parse(right.end_time));
          const comparable = !left.warnings && !right.warnings;
          return { positions: [index + 1, index + offset + 2], overlap_s: comparable ? Math.max(0, (end - start) / 1000) : null,
            starts_at: comparable && end > start ? new Date(start).toISOString() : null,
            ends_at: comparable && end > start ? new Date(end).toISOString() : null };
        }));
        receipt.data.clock_overlap = { basis: 'recorded_start_end', pairs };
      }
      if (state.hold) await new Promise(resolve => { state.pending = resolve; });
      return receipt;
    }
    const data = message.service_data;
    if (data?.device_id === device) {
      if (message.service === 'get_recorded_trips') return { response: {
        rides, source_mode: 'ride_archive', sort: 'desc', coverage: {},
        selection_version: (isArchive ? 'c' : 'a').repeat(32) + ':1',
      } };
      if (message.service === 'get_trip_detail') {
        const ride = rides.find(row => row.ride_id === data.ride_id);
        return { response: syntheticDetail(ride, data, { endpointsOnly: true }) };
      }
    }
    return hass.callWS(message);
  } };
  if (!isArchive) map.setConfig({ ...fixtureConfig, vehicles: [fixtureConfig.vehicles[0]] });
}

async function check(browser, origin, isArchive) {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 }, timezoneId: 'America/New_York' });
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  try {
    await page.goto(origin + (isArchive ? '/archive-test' : '/'));
    await page.evaluate(connectQuestions, isArchive);
    const form = page.locator('.ride-questions');
    const rows = form.locator('ol li');
    const ask = form.getByRole('button', { name: isArchive ? 'Ask about these rides' : '问这几趟', exact: true });
    const input = form.getByRole('textbox');
    const status = form.getByRole('status');
    const overlap = form.locator('[data-clock-overlap]');
    const waitHidden = () => form.waitFor({ state: 'hidden' });
    if (isArchive) {
      await openArchiveFilters(page);
      await page.getByLabel('Account', { exact: true }).selectOption('account-b');
      await page.waitForFunction(() => fixture.subscriptions.length);
      await page.evaluate(() => fixture.baseline());
      await page.locator('#rides .ride').first().waitFor({ state: 'attached' });
    }
    await waitHidden();

    async function compare(index) {
      if (isArchive) {
        await openRideSheet(page, 'library');
        await page.locator('#compare').click();
        await page.locator('#rides .ride').nth(index).click();
      } else await addCardRide(page, page.locator('.ride .overlay').nth(index));
    }

    await compare(1);
    await compare(2);
    if (!isArchive) {
      // Reuse the second map slot after the third one was already assigned.
      await openRideSheet(page, 'details');
      await page.locator('.route-chip .remove-track').nth(1).click();
      await compare(3);
    }
    await openRideSheet(page, 'details');
    assert.equal(await rows.count(), 3);
    const initialIds = isArchive ? ['a', 'b', 'c'] : ['a', 'd', 'c'];
    const device = isArchive ? 'synthetic-c' : 'synthetic-a';
    const departure = page.locator('.ride-departure');
    await departure.locator('summary').click();
    const checkPlan = departure.locator('button[type=submit]');
    assert.ok(await checkPlan.isDisabled());
    await departure.locator('[value="round_trip"]').check();
    assert.ok(await checkPlan.isDisabled());
    await departure.locator('select').selectOption('2');
    await departure.locator('[name=reserve]').fill('5');
    await departure.locator('[name=target]').fill('80');
    await page.clock.install();
    await checkPlan.click();
    await departure.getByRole('status').getByText(/4\.8/).waitFor();
    assert.deepEqual(await page.evaluate(() => questionsTest.departures), [{
      type: 'ninebot/history/check_departure', route_mode: 'round_trip', ride_position: 2,
      rides: initialIds.map(id => ({ device_id: device, query_month: '202609', ride_id: id })),
      device_ids: [device], reserve_km: 5, target_percent: 80,
    }]);
    const verdict = departure.getByRole('status');
    assert.match(await verdict.innerText(), isArchive ? /Last checked.*4.8/ : /上次检查.*4.8/);
    assert.match(await verdict.innerText(), isArchive ? /Meets plan/ : /符合/);
    await page.clock.fastForward(61000);
    assert.match(await verdict.innerText(), isArchive ? /Stale reading/ : /读数已过期/);
    assert.doesNotMatch(await verdict.innerText(), /Meets plan|符合|2\.2/);
    assert.equal(await page.evaluate(() => questionsTest.departures.length), 1);
    await departure.locator('[name=reserve]').fill('8');
    assert.equal(await departure.locator('[role=status]').textContent(), '');
    await departure.locator('[value="compare_routes"]').check();
    await checkPlan.click();
    const choices = departure.locator('.departure-routes button');
    await choices.first().waitFor();
    const compared = await page.evaluate(() => questionsTest.departures.at(-1));
    assert.equal(compared.ride_position, undefined);
    assert.deepEqual(compared.rides.map(r => r.ride_id), initialIds);
    assert.equal(await choices.count(), 3);
    assert.match(await verdict.innerText(), /1\/3/);
    assert.match(await choices.nth(1).innerText(), /0\.1/);
    assert.match(await choices.nth(2).innerText(), /Missing distance|缺少有效里程/);
    assert.ok(await choices.evaluateAll(items => items.every(b => b.scrollWidth <= b.clientWidth + 1 && b.clientHeight >= 44)));
    await page.clock.fastForward(61000);
    assert.equal(await choices.count(), 0);
    await checkPlan.click();
    await choices.nth(1).click();
    if (isArchive) assert.equal(await page.locator('#rides .ride').nth(1).getAttribute('aria-pressed'), 'true');
    else assert.equal(await page.evaluate(() => fixtureCard.activeRide.ride_id), initialIds[1]);
    await openRideSheet(page, 'details');
    await departure.locator('summary').click();
    const review = page.locator('.ride-review'), reviewToggle = review.locator('summary');
    assert.equal(await page.evaluate(() => questionsTest.reviews.length), 0);
    await reviewToggle.click();
    const result = review.locator('tbody tr');
    await result.first().waitFor();
    assert.match(await review.locator('caption').innerText(), /2.*1 \+ 3/);
    assert.match(await result.first().innerText(), /2\.4.*3\.6.*\+1\.2/);
    assert.match(await result.last().innerText(), /120[\s\S]*1\/2[\s\S]*90[\s\S]*—/);
    const request = await page.evaluate(() => questionsTest.reviews[0]);
    assert.equal(request.include_track, false);
    assert.deepEqual(request.rides.map(r => r.ride_id), initialIds);
    assert.ok(await review.evaluate(node => node.scrollWidth <= node.clientWidth + 1));
    await reviewToggle.click();
    await page.evaluate(() => { questionsTest.denyReview = true; });
    await reviewToggle.click();
    await review.getByText(/Access changed|权限已变化/).waitFor();
    assert.equal(await result.count(), 0);
    await reviewToggle.click();
    await ask.press('Enter');
    await input.waitFor();
    assert.deepEqual(await page.evaluate(() => questionsTest.calls), [{
      type: 'ninebot/ask_ride_selection',
      rides: initialIds.map(id => ({ vehicle_ref: device, query_month: '202609', ride_id: id })),
    }]);
    const readSummary = async () => (await form.locator('[data-summary]').innerText()).replaceAll('\u00a0', ' ');
    const summary = await readSummary();
    assert.match(summary, isArchive ? /Total distance · 6 km · 3\/3 known/ : /总里程 · 6 km · 有值 3\/3/);
    assert.match(summary, isArchive ? /Total energy · Unknown · 2\/3 known/ : /总耗电 · 未知 · 有值 2\/3/);
    assert.match(summary, isArchive ? /Average energy per distance · Unknown · 2\/3 known/ : /平均能耗 · 未知 · 有值 2\/3/);
    assert.match(summary, /3\.6 km · 210 Wh · 58\.3 Wh\/km/);
    assert.match(summary, isArchive ? /Time and energy together · Ride positions 2 · 2\/3 rides comparable/ :
      /兼顾用时和能耗 · 第 2 趟 · 2\/3 趟可比较/);
    assert.equal(await input.evaluate(node => node.getRootNode().activeElement === node), true);
    await input.fill('unsupported');
    await input.press('Enter');
    await page.waitForFunction(isArchive => {
      const root = (isArchive ? fixture.panel : fixtureCard).shadowRoot;
      return /Use the current ride numbers|请按本轮编号/.test(root.querySelector('.ride-questions [role=status]').textContent);
    }, isArchive);
    assert.equal(await input.inputValue(), 'unsupported');
    assert.equal(await rows.count(), 3);

    const overlapQuestion = isArchive ? 'How long did these rides overlap?' : '这几趟时间重叠了多久？';
    const askOverlap = async () => {
      await input.fill(overlapQuestion);
      await input.press('Enter');
      await overlap.waitFor();
    };
    await askOverlap();
    assert.deepEqual(await page.evaluate(() => questionsTest.calls.at(-1)), {
      type: 'ninebot/ask_ride_selection', selection_ref: 'test-selection-1', question: overlapQuestion,
    });
    assert.match(await form.locator('h4').innerText(), isArchive ? /Shanghai time/ : /上海时间/);
    assert.match(await overlap.innerText(), isArchive ? /Rides 1 and 3 · 300 seconds of overlap/ : /第 1、3 趟 · 重叠 300\s*秒/);
    assert.match(await overlap.locator('small').first().innerText(),
      isArchive ? /4:00:00\s*PM.*4:05:00\s*PM/ : /16:00:00.*16:05:00/);
    assert.match(await overlap.innerText(), isArchive ? /Rides 1 and 2 · 0 seconds of overlap/ : /第 1、2 趟 · 未知/);

    const question = isArchive ? 'What if we drop the second ride?' : '去掉第二趟呢';
    await input.fill(question);
    if (!isArchive) await page.evaluate(() => fixtureCard.render());
    assert.equal(await input.evaluate(node => node.getRootNode().activeElement === node), true);
    await input.press('Enter');
    await page.waitForFunction(() => questionsTest.watches.length === 3);
    assert.deepEqual(await page.evaluate(() => questionsTest.calls.at(-1)), {
      type: 'ninebot/ask_ride_selection', selection_ref: 'test-selection-1', question,
    });
    assert.equal(await overlap.count(), 0);
    assert.match(await rows.nth(1).innerText(), isArchive ? /Map route 3/ : /地图 3 号/);
    const narrowed = await readSummary();
    assert.match(narrowed, isArchive ? /Total distance · 3\.6 km · 2\/2 known/ : /总里程 · 3\.6 km · 有值 2\/2/);
    assert.match(narrowed, /1\.2 km · 90 Wh · 75 Wh\/km/);
    assert.match(narrowed, isArchive ? /1\/2 known/ : /有值 1\/2/);
    assert.equal(await form.getByRole('link').getAttribute('href'), '/ninebot-archive?view=' + 'a'.repeat(32));
    assert.deepEqual(await page.evaluate(() => questionsTest.watches.map(watch => [watch.active, watch.options])),
      [[false, { resubscribe: false }], [false, { resubscribe: false }], [true, { resubscribe: false }]]);

    await askOverlap();
    assert.equal(await page.evaluate(() => questionsTest.calls.at(-1).selection_ref), 'test-selection-4');
    assert.match(await overlap.innerText(), isArchive ? /Rides 1 and 2 · 300 seconds of overlap/ : /第 1、2 趟 · 重叠 300\s*秒/);

    // A retired watcher and replay rerenders cannot alter the active answer.
    await page.evaluate(() => questionsTest.watches.at(-2).listener({ valid: false }));
    assert.equal(await input.isVisible(), true);
    await page.evaluate(() => questionsTest.watches.at(-1).listener({ valid: false }));
    await input.waitFor({ state: 'hidden' });
    assert.equal(await overlap.count(), 0);
    assert.match(await status.innerText(), isArchive ? /expired/ : /已失效/);
    assert.equal(await form.locator('[data-summary]').textContent(), '');
    assert.equal(await form.locator('a').getAttribute('href'), null);

    await page.evaluate(() => { questionsTest.rejectWatch = true; });
    await ask.click();
    await page.waitForFunction(() => questionsTest.calls.length === 6);
    assert.equal(await input.isVisible(), false);
    await page.evaluate(() => { questionsTest.rejectWatch = false; questionsTest.hold = true; });
    await ask.click();
    await page.waitForFunction(() => questionsTest.pending);
    if (isArchive) {
      await compare(3);
      await compare(4);
      assert.equal(await rows.count(), 5);
      assert.equal(await page.locator('#compare').isDisabled(), true);
      await openArchiveFilters(page);
      await page.getByLabel('Account', { exact: true }).selectOption('account-a');
    } else {
      await page.evaluate(() => window.dispatchEvent(new Event('pagehide')));
    }
    await waitHidden();
    await page.evaluate(() => questionsTest.pending());
    assert.equal(await input.isVisible(), false);
    assert.equal(await overlap.count(), 0);
    assert.equal(await page.evaluate(() => questionsTest.watches.length), 4);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
}

async function checkSingleMap(browser, origin) {
  const page = await browser.newPage();
  try {
    const view = 'a'.repeat(32);
    await page.goto(origin + '/archive-test?single-view&endpoints&view=' + view);
    await page.waitForFunction(() => window.fixture?.subscriptions.length);
    assert.equal(await page.locator('#workspace').isVisible(), false);
    await page.evaluate(() => fixture.baseline());
    await page.locator('.leaflet-container').waitFor();
    await page.waitForFunction(() => fixture.requests.some(({ message }) => message.validate_only));
    assert.deepEqual(await page.locator('#rides .ride strong').allTextContents(), ['Synthetic B']);
    assert.equal(await page.locator('td.current').nth(2).innerText(), '120 Wh');
    await page.evaluate(() => fixture.close('denied'));
    assert.equal(await page.locator('#workspace').isVisible(), false);
  } finally {
    await page.close();
  }
}

const require = createRequire(import.meta.url);
const { chromium } = require(join(process.env.BROWSER_TEST_DEPS, 'node_modules/playwright'));
const { server, origin } = await serveReplay();
let browser;
try {
  browser = await chromium.launch();
  await check(browser, origin, false);
  await check(browser, origin, true);
  await checkSingleMap(browser, origin);
  const offline = await browser.newPage();
  await offline.goto(origin + '/replay/');
  await offline.locator('#rides .ride').first().waitFor({ state: 'attached' });
  assert.equal(await offline.locator('.ride-questions').count(), 0);
  assert.equal(await offline.locator('.ride-departure').count(), 0);
  console.log('Ride questions passed on both maps, including clock overlap, follow-ups, and single-ride links.');
} finally {
  try { await browser?.close(); }
  finally { await new Promise(resolve => server.close(resolve)); }
}
