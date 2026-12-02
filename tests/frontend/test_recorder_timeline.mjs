import assert from 'node:assert/strict';
import { test } from 'node:test';
import { RecorderTimeline, positionAt } from '../../custom_components/ninebot/frontend/recorder-timeline.js';

const fix = (at, until = at) => [at, until, 30, 120];
const noFix = at => [at, at, null, null];

function windowFor(devices, { start = 0, end = 900 } = {}) {
  return { start, end, vehicles: new Map(devices.map((device_id, slot) =>
    [device_id, { key: device_id, slot, ride: { device_id, vehicle_label: 'Same name' } }])) };
}

async function timelineFor(vehicles, settings) {
  const window = windowFor(Object.keys(vehicles), settings);
  const reads = [];
  const timeline = new RecorderTimeline(async request => {
    reads.push(request);
    return { source: 'recorder', gap_seconds: 300, vehicles };
  }, () => {}, () => assert.fail('unexpected loss of permission'));
  timeline.select(window);
  timeline.toggle();
  await timeline.pending;
  return { timeline, reads };
}

test('jumps to distinct later windows using each same-name vehicle’s own observation', async () => {
  const { timeline, reads } = await timelineFor({
    a: [fix(0), fix(12, 14), noFix(35), fix(70.5, 72), noFix(100), fix(380), fix(550, 552)],
    b: [fix(10), noFix(42), fix(60), noFix(180), fix(650)],
  });
  assert.equal(timeline.time, 0);
  assert.equal(timeline.nextCommonTime, 10);
  assert.equal(timeline.jumpToNextCommonWindow(), true);
  assert.deepEqual(timeline.tracks.map(track => positionAt(track, timeline.time)?.at), [0, 10]);
  timeline.seek(20);
  assert.equal(timeline.nextCommonTime, 70.5);
  assert.equal(timeline.jumpToNextCommonWindow(), true);
  assert.equal(timeline.time, 70.5);
  assert.deepEqual(timeline.tracks.map(track => positionAt(track, timeline.time)?.at), [70.5, 60]);
  assert.equal(timeline.jumpToNextCommonWindow(), true);
  assert.equal(timeline.time, 650);
  assert.equal(timeline.nextCommonTime, null);
  assert.equal(timeline.jumpToNextCommonWindow(), false);
  timeline.toggle();
  timeline.toggle();
  timeline.seek(0);
  assert.equal(timeline.nextCommonTime, 10);
  assert.equal(reads.length, 1);
  timeline.clear();
  assert.equal(timeline.nextCommonTime, null);
  assert.equal(timeline.jumpToNextCommonWindow(), false);
});

test('keeps the exact freshness boundary and gives the latest state at a tie precedence', async () => {
  const { timeline } = await timelineFor({ a: [fix(0, 1)], b: [noFix(301), fix(301)] }, { end: 301 });
  assert.equal(timeline.nextCommonTime, 301);
  assert.equal(timeline.jumpToNextCommonWindow(), true);
  assert.ok(timeline.tracks.every(track => positionAt(track, 301)));
  assert.equal(timeline.nextCommonTime, null);

  const { timeline: overridden } = await timelineFor({
    a: [fix(0), fix(300), noFix(300)],
    b: [fix(300)],
  });
  assert.equal(overridden.nextCommonTime, null);
  assert.equal(positionAt(overridden.tracks[0], 300), null);

  const { timeline: expired } = await timelineFor({ a: [fix(0)], b: [fix(300.001)] });
  assert.equal(expired.nextCommonTime, null);
});

test('requires multiple vehicles and evidence for all of them in the current window', async () => {
  for (const vehicles of [{ a: [fix(0), noFix(10), fix(30)] }, {
    a: [fix(0), noFix(10), fix(30)], b: [fix(15), noFix(20), fix(40)], c: [],
  }]) {
    const { timeline } = await timelineFor(vehicles);
    assert.equal(timeline.nextCommonTime, null);
  }
  const { timeline, reads } = await timelineFor({ a: [fix(0)], b: [fix(10)] });
  assert.equal(timeline.nextCommonTime, 10);
  timeline.select(windowFor(['a', 'b'], { start: 400, end: 500 }));
  assert.equal(timeline.nextCommonTime, null);
  assert.equal(timeline.jumpToNextCommonWindow(), false);
  await timeline.pending;
  assert.equal(timeline.state, 'unavailable');
  assert.equal(timeline.nextCommonTime, null);
  assert.equal(reads.length, 2);
});

test('indexes dense coverage once and finds the next overlap across all five vehicles', async () => {
  const vehicles = Object.fromEntries(Array.from({ length: 5 }, (_, slot) => [String(slot),
    Array.from({ length: 3200 }, (_, index) => {
      const at = index + slot * .125;
      return index % 2 ? noFix(at) : fix(at);
    })]));
  const { timeline, reads } = await timelineFor(vehicles, { end: 3200 });
  const index = timeline.commonWindows;
  assert.equal(index.length, 1600);
  for (let i = 0; i < 3200; i++) {
    timeline.seek(i);
    assert.equal(timeline.nextCommonTime, i + (i % 2 ? 1.5 : .5) < 3200 ?
      i + (i % 2 ? 1.5 : .5) : null);
  }
  assert.equal(timeline.commonWindows, index);
  assert.equal(reads.length, 1);
});
