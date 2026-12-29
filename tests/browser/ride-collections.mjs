import { closeRideSheet, openArchiveFilters, openRideSheet } from './ride-stage.mjs';
/** Download through the synthetic standalone UI with fresh, isolated browser storage. */
import assert from 'node:assert/strict';
import { mkdir, mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { createRequire } from 'node:module';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';
import { serveReplay } from './replay-server.mjs';

const PNG = Buffer.from('89504e470d0a1a0a', 'hex');
const gpxValid = `<gpx xmlns="http://www.topografix.com/GPX/1/1"><trk>
  <trkseg><trkpt lat="30.002" lon="120.001"><time>2026-08-01T08:00:00+08:00</time></trkpt>
    <trkpt lat="30.003" lon="120.002"><time>2026-08-01T00:01:00Z</time></trkpt></trkseg>
  <trkseg><trkpt lat="30.004" lon="120.005"><time>2026-08-01T00:20:00Z</time></trkpt>
    <trkpt lat="30.005" lon="120.006"><time>2026-08-01T00:21:00Z</time></trkpt></trkseg>
  </trk></gpx>`;

async function pngDownload(page, height, mobile) {
  const image = page.locator('#postcard-image');
  await page.waitForFunction(() => document.getElementById('postcard-image').naturalWidth > 0);
  assert.equal(await image.evaluate(node => node.naturalHeight), height);
  const link = page.getByRole('button', { name: 'Download PNG' });
  const [download] = await Promise.all([page.waitForEvent('download'), mobile ? link.tap() : link.click()]);
  assert.equal(download.suggestedFilename(), 'ninebot-postcard-2026-08.png');
  const stream = await download.createReadStream();
  const bytes = Buffer.concat(await Array.fromAsync(stream));
  assert.deepEqual(bytes.subarray(0, 8), PNG);
  assert.equal(bytes.readUint32BE(16), 960);
  assert.equal(bytes.readUint32BE(20), height);
  for (let at = 8; at + 12 <= bytes.length; at += bytes.readUInt32BE(at) + 12) {
    const type = bytes.toString('ascii', at + 4, at + 8);
    assert.ok(['IHDR', 'PLTE', 'IDAT', 'IEND'].includes(type), `Unexpected PNG chunk ${type}`);
  }
}

async function checkJournal(page, withDates) {
  const make = page.getByRole('button', { name: 'Download ride journal (HTML)' });
  const dates = page.getByLabel('Include departure dates');
  if (withDates) await dates.check();
  else assert.equal(await dates.isChecked(), false);
  const [download] = await Promise.all([page.waitForEvent('download'), make.click()]);
  assert.match(download.suggestedFilename(), /^ninebot-ride-journal-.*Z\.html$/);
  const dir = await mkdtemp(join(tmpdir(), 'ninebot-journal-'));
  const isolated = await page.context().browser().newContext({ javaScriptEnabled: false });
  const remoteRequests = [];
  // WebKit blocks even file:// in its offline mode. Leave local files readable and block HTTP.
  await isolated.route(/^https?:/, route => {
    remoteRequests.push(route.request().url());
    return route.abort();
  });
  try {
    const saved = join(dir, 'journal.html');
    await download.saveAs(saved);
    const file = await isolated.newPage();
    await file.goto(pathToFileURL(saved).href);
    assert.equal(await file.getByRole('heading', { name: 'Ride journal' }).count(), 1);
    const rides = file.getByRole('table', { name: 'Selected rides' });
    assert.equal(await rides.locator('tbody tr').count(), 2);
    assert.equal(await rides.getByRole('columnheader', { name: 'Departure date' }).count(), withDates ? 1 : 0);
    assert.match(await rides.locator('tbody tr').first().innerText(), /120 Wh/);
    assert.match(await rides.locator('tbody tr').last().innerText(), /38 Wh/);
    const totals = file.getByRole('table', { name: 'Collection totals' });
    assert.match(await totals.innerText(), /158 Wh/);
    assert.equal(await totals.getByRole('cell', { name: '2/2' }).count(), 3);
    assert.equal(await file.locator('script, img, iframe, a, link').count(), 0);
    const source = await file.content();
    assert.doesNotMatch(source, /synthetic-[ab]|synthetic-ride|08:00:00|latitude|longitude/i);
    assert.equal(/2026-08-\d{2}/.test(source), withDates);
    await file.setViewportSize({ width: 320, height: 640 });
    await file.emulateMedia({ colorScheme: 'dark' });
    assert.equal(await file.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    await file.emulateMedia({ media: 'print' });
    assert.equal(await totals.isVisible(), true);
    assert.deepEqual(remoteRequests, []);
  } finally {
    await isolated.close();
    await rm(dir, { recursive: true, force: true });
  }
}

async function checkCalendar(page) {
  const format = page.getByLabel('Export format');
  await format.selectOption('ics');
  assert.equal(await page.getByLabel('Include departure dates').isVisible(), false);
  const make = page.getByRole('button', { name: 'Download calendar (ICS)' });
  const [download] = await Promise.all([page.waitForEvent('download'), make.click()]);
  assert.match(download.suggestedFilename(), /^ninebot-ride-calendar-.*Z\.ics$/);
  const stream = await download.createReadStream();
  const body = Buffer.concat(await Array.fromAsync(stream)).toString();
  const unfolded = body.replaceAll('\r\n ', '');
  assert.equal([...unfolded.matchAll(/BEGIN:VEVENT/g)].length, 2);
  assert.match(unfolded, /DTSTART:20260801T080000Z\r\nDTEND:20260801T080500Z/);
  assert.equal(new Set(unfolded.match(/^UID:.+$/gm)).size, 2);
  assert.doesNotMatch(unfolded, /synthetic|LOCATION:|GEO:|URL:|VALARM|ATTENDEE|ORGANIZER/i);
  assert.ok(body.split('\r\n').every(line => Buffer.byteLength(line) <= 75));
  assert.equal(await page.locator('#collection-status').textContent(), 'Calendar exported · 2 events from 2 selected.');

  const results = await page.evaluate(async () => {
    const { makeRideCalendar } = await import('/ninebot-static/ride-calendar.js');
    const labels = { distance: '距离', duration: '时长', energy: '耗电' };
    const sample = { device_id: 'vehicle-one', ride_id: 'private-id', start_time: '2026-10-01T00:03:00+08:00',
      end_time: '2026-10-01T00:04:00+08:00', energy_wh: 0, duration_s: 60 };
    const render = async (rides, owner) => {
      const { file, count } = await makeRideCalendar(rides, owner, 'zh-Hans', labels);
      const text = file ? (await file.text()).replaceAll('\r\n ', '') : '';
      return { count, uid: /^UID:(.*)$/m.exec(text)?.[1], text };
    };
    const a = await render([sample, { ...sample, query_month: '202609' }], 'account-a');
    const corrected = await render([{ ...sample, end_time: '2026-10-01T00:05:00+08:00' }], 'account-a');
    const other = await render([sample], 'account-b');
    const rejected = await render([
      sample, { ...sample, end_time: '2026-10-01T00:08:00+08:00' },
      { ...sample, ride_id: 'naive', start_time: '2026-09-30T16:03:00' },
      { ...sample, ride_id: 'false-date', start_time: '2026-02-30T00:00:00Z' },
      { ...sample, ride_id: 'reversed', end_time: sample.start_time },
      { ...sample, ride_id: 'archive-conflict', warnings: ['conflicting_time_representations'] },
      { ...sample, ride_id: 'archive-conflict' },
    ], 'account-a');
    return { a, corrected, other, rejected };
  });
  assert.equal(results.a.count, 1);
  assert.match(results.a.text, /DTSTART:20260930T160300Z/);
  assert.match(results.a.text, /距离 未知\\n时长 1分钟\\n耗电 0 Wh|距离 未知\\n时长 1分(?:钟)?\\n耗电 0 Wh/);
  assert.equal(results.a.uid, results.corrected.uid);
  assert.notEqual(results.a.uid, results.other.uid);
  assert.deepEqual([results.rejected.count, results.rejected.text], [0, '']);
  await format.selectOption('html');
  assert.equal(await page.locator('a[download$=".ics"]').count(), 0);
}

export async function checkRideCollections(browser, origin, mobile = false, output) {
  const page = await browser.newPage({ acceptDownloads: true, hasTouch: mobile, isMobile: mobile,
    viewport: mobile ? { width: 320, height: 720 } : { width: 1180, height: 880 } });
  const errors = [], external = [];
  page.on('pageerror', error => errors.push(error.message));
  page.on('request', request => {
    const url = new URL(request.url());
    if (url.origin !== origin) external.push(url.href);
  });
  await page.addInitScript(() => {
    window.postcardCanvas = { strings: [], lines: 0 };
    const painter = CanvasRenderingContext2D.prototype;
    const fillText = painter.fillText, lineTo = painter.lineTo;
    painter.fillText = function (text, ...position) {
      if (this.canvas.width === 960) window.postcardCanvas.strings.push(text);
      return fillText.call(this, text, ...position);
    };
    painter.lineTo = function (...position) {
      if (this.canvas.width === 960) window.postcardCanvas.lines++;
      return lineTo.call(this, ...position);
    };
  });
  const url = origin + '/replay/?lang=en&scenario=endpoints';
  const checks = page.locator('#rides input[type=checkbox]');
  const openControls = async () => {
    await openRideSheet(page, 'library');
    if (!await page.locator('#collection-controls').evaluate(node => node.open)) {
      await page.locator('#collection-summary').click();
    }
  };
  const expectCount = value => page.waitForFunction(expected =>
    document.getElementById('collection-total').textContent === `${expected} selected`, value);
  const mapChoice = page.locator('#postcard-map');
  try {
    await page.goto(url);
    await openControls();
    await checks.last().waitFor();
    if (mobile) await checks.last().tap();
    else await checks.last().check();
    await expectCount(1);
    await page.getByRole('button', { name: 'Next' }).click();
    if (mobile) await checks.first().tap();
    else await checks.first().check();
    await expectCount(2);
    await openControls();
    await page.evaluate(() => { Math.random = () => 0; });
    const quiz = page.getByRole('dialog', { name: 'Which ride was it?' });
    await page.getByRole('button', { name: 'Guess by numbers' }).click();
    await quiz.getByRole('button', { name: /^1 ·/ }).waitFor();
    assert.equal(await quiz.locator('#quiz-sketch').isVisible(), false);
    assert.match(await quiz.locator('#quiz-clue').textContent(), /120 Wh/);
    await quiz.getByRole('button', { name: /^1 ·/ }).click();
    await quiz.getByRole('button', { name: 'Show on map' }).waitFor();
    assert.match(await quiz.locator('#quiz-result').textContent(), /You picked the ride.*Synthetic B/);
    await quiz.getByRole('button', { name: 'Close', exact: true }).click();
    await page.getByRole('button', { name: 'Guess by route shape' }).click();
    await quiz.getByRole('button', { name: 'Reveal ride' }).waitFor();
    assert.match(await quiz.locator('#quiz-clue').textContent(), /no usable route section/);
    assert.equal(await quiz.locator('#quiz-sketch').isVisible(), false);
    await quiz.getByRole('button', { name: 'Close', exact: true }).click();
    await page.getByRole('button', { name: 'Save selection to collection' }).click();
    assert.equal(await page.locator('#collection-status').textContent(), 'Selection saved.');
    const storage = await page.evaluate(() => Object.entries(localStorage)
      .filter(([key]) => key.startsWith('ninebot.ride-collections.v1:')));
    assert.equal(storage.length, 2);
    assert.deepEqual(storage.map(([, value]) => JSON.parse(value)), Array(2).fill([
      ['synthetic-b', 'synthetic-ride', '202608'], ['synthetic-a', 'synthetic-august-list', '202608'],
    ]));
    assert.equal(await mapChoice.isChecked(), false);
    if (!mobile) {
      const text = await page.evaluate(async () => {
        const { makeRideJournal } = await import('/ninebot-static/ride-journal.js');
        const zero = { distance_m: 0, energy_wh: 0, duration_s: 0, start_time: '2026-09-30T16:05:00Z' };
        const absent = { start_time: '2026-09-30T16:05:00', vehicle_label: 'Private label', ride_id: 'private-ref' };
        const blob = makeRideJournal([zero, absent], 'zh-Hans', { distance: '里程', duration: '时长', energy: '耗电' }, true);
        const doc = new DOMParser().parseFromString(await blob.text(), 'text/html');
        return [...doc.querySelectorAll('tbody tr')].map(row => [...row.cells].map(cell => cell.textContent));
      });
      assert.deepEqual(text[0].slice(0, 3), ['1', '2026-10-01', '0 km']);
      assert.equal(text[0].at(-1), '0 Wh');
      assert.deepEqual(text[1], ['2', '未知', '未知', '未知', '未知']);
      assert.deepEqual(text.at(-1), ['耗电', '未知', '1/2']);
    }
    await checkJournal(page, mobile);
    if (!mobile) await checkCalendar(page);
    await page.getByRole('button', { name: 'Create postcard' }).click();
    await pngDownload(page, 610, mobile);
    if (output) await page.screenshot({ path: join(output, `postcard-${mobile ? 'phone' : 'desktop'}.png`) });
    assert.deepEqual(await page.evaluate(() => window.postcardCanvas), {
      strings: ['August 2026', 'Monthly ride postcard', 'Distance', '3.1 km', 'Duration', '20 min', 'Energy used', '158 Wh'], lines: 0,
    });
    await page.locator('#postcard-close').click();
    await page.waitForFunction(() => !document.getElementById('postcard-image').hasAttribute('src'));
    await mapChoice.check();
    await page.getByRole('button', { name: 'Create postcard' }).click();
    await pngDownload(page, 984, mobile);
    assert.equal(await page.evaluate(() => window.postcardCanvas.strings.at(-1)), 'Saved route sketches');
    assert.equal(await page.evaluate(() => window.postcardCanvas.lines), 0, 'Saved endpoints must remain separate dots');
    await page.locator('#postcard-close').click();

    await page.reload();
    await expectCount(2);
    await openControls();
    assert.equal(await mapChoice.isChecked(), false);
    await page.getByRole('button', { name: 'Clear selection' }).click();
    await page.locator('#collection-shelf').selectOption('commute');
    await page.getByRole('button', { name: 'Open collection' }).click();
    assert.equal(await page.locator('#collection-status').textContent(), 'This collection has no rides yet.');
    await checks.first().check();
    await page.getByRole('button', { name: 'Save selection to collection' }).click();
    await page.locator('#collection-shelf').selectOption('weekend');
    await page.getByRole('button', { name: 'Open collection' }).click();
    await expectCount(2);

    await openArchiveFilters(page);
    await page.getByLabel('Demo account').selectOption('b');
    await openRideSheet(page, 'library');
    await page.locator('#rides button').getByText('Synthetic C').waitFor();
    await expectCount(0);
    await openControls();
    await page.getByRole('button', { name: 'Open collection' }).click();
    assert.equal(await page.locator('#collection-status').textContent(), 'This collection has no rides yet.');
    assert.equal(await page.locator('#collection-list').textContent(), '');
    await openArchiveFilters(page);
    await page.getByLabel('Demo account').selectOption('a');
    await expectCount(2);
    await page.goto(origin + '/replay/?lang=en&scenario=unavailable');
    await expectCount(1);
    await openControls();
    assert.equal(await page.locator('#collection-status').textContent(), 'Some saved rides are unavailable.');

    const current = () => page.locator('td.current').allTextContents();
    const stats = await current();
    await openArchiveFilters(page);
    await page.locator('#gpx-file').setInputFiles({ name: 'demo.gpx', mimeType: 'application/gpx+xml', buffer: Buffer.from(gpxValid) });
    const summary = 'Local GPX · 4 points · 294 m · 2 min';
    await page.waitForFunction(text => document.getElementById('gpx-status').textContent === text, summary);
    assert.deepEqual(await current(), stats);
    await closeRideSheet(page);
    await page.getByRole('button', { name: 'Compared with GPX' }).click({ timeout: 3500 });
    const areas = page.locator('.stage-footprints [role=status]');
    assert.match(await areas.textContent(), /New sampled cells · .*Compared with GPX/);
    assert.deepEqual(await current(), stats);
    await openArchiveFilters(page);
    const incomplete = await page.evaluate(async xml => {
      const { readGpx } = await import('/replay/gpx.mjs');
      const variants = [xml.replace('T00:01:00Z', 'T00:01:00'),
        xml.replace('T00:20:00Z', 'T00:00:30Z'), xml.replace('T00:21:00Z', 'T00:19:00Z')];
      return Promise.all(variants.map(async text => (await readGpx(new File([text], 'demo.gpx'))).reference));
    }, gpxValid);
    for (const result of incomplete) {
      assert.equal(result.duration_s, null);
      assert.equal(Math.round(result.distance_m), 294);
    }
    await page.locator('#gpx-file').setInputFiles({ name: 'invalid.gpx', mimeType: 'application/gpx+xml',
      buffer: Buffer.from('<!DOCTYPE gpx SYSTEM "https://example.invalid/secret"><gpx/>') });
    await page.waitForFunction(text => document.getElementById('gpx-status').textContent === text,
      'Could not read a GPX track. ' + summary);
    await page.getByRole('button', { name: 'Remove GPX' }).click();
    assert.equal(await page.locator('#gpx-status').textContent(), '');
    assert.equal(await areas.textContent(), '');
    assert.deepEqual(await current(), stats);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
  } finally {
    await page.close();
  }
  console.log(`Ride collections passed (${mobile ? 'phone' : 'desktop'}): scoped favorites, two-page draft, PNG, GPX and unavailable rides.`);
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const require = createRequire(import.meta.url);
  const playwright = require(join(process.env.BROWSER_TEST_DEPS, 'node_modules/playwright'));
  const output = process.env.BROWSER_TEST_OUTPUT;
  if (output) await mkdir(output, { recursive: true });
  const { server, origin } = await serveReplay();
  let browser;
  try {
    browser = await playwright[process.env.BROWSER_TEST_ENGINE ?? 'chromium'].launch();
    await checkRideCollections(browser, origin, false, output);
    await checkRideCollections(browser, origin, true, output);
  } finally {
    try { await browser?.close(); }
    finally { await new Promise(resolve => server.close(resolve)); }
  }
}
