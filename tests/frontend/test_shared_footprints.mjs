import assert from 'node:assert/strict';
import { test } from 'node:test';
import { syntheticDetail, syntheticRide } from '../../examples/ride-replay/synthetic-archive.mjs';
import { LocalTracks, trackKey } from '../../custom_components/ninebot/frontend/local-tracks.js';
import { newSampleAreas, sharedSampleAreas } from '../../custom_components/ninebot/frontend/shared-footprints.js';

async function archivedRoutes() {
  const rides = [
    syntheticRide('synthetic-a'),
    syntheticRide('synthetic-b', { august: true, sameId: true, overlap: true }),
    syntheticRide('synthetic-a', { august: true }),
  ];
  const archive = new LocalTracks(async (_, data) => {
    const ride = rides.find(row => row.ride_id === data.ride_id && row.device_id === data.device_id &&
      row.query_month === data.query_month);
    return syntheticDetail(ride, data, { endpointsOnly: ride === rides[2], overlap: true });
  });
  const routes = [];
  for (const ride of rides) {
    const key = trackKey(ride.device_id, ride);
    await archive.read(ride.device_id, ride);
    routes.push({ key, track: archive.tracks.get(key) });
  }
  return routes;
}

test('shares cells between distinct archived rides, regardless of repeated samples', async () => {
  const [first, second, endpoints] = await archivedRoutes();
  assert.equal(first.track.ride_id, second.track.ride_id);
  assert.notEqual(first.key, second.key);
  const result = sharedSampleAreas([first, second, endpoints]);
  assert.equal(result.areas.length, 2);
  assert.ok(result.areas.every(area => area.keys.length === 2 &&
    area.keys.includes(first.key) && area.keys.includes(second.key)));
  assert.deepEqual(result.coverage, { sampled: 2, endpoints: 1, incomplete: 0, unavailable: 0, gaps: 2 });
  const duplicated = [first, second].map(({ key, track }) =>
    ({ key, track: { ...track, points: [...track.points, ...track.points] } }));
  assert.deepEqual(sharedSampleAreas([...duplicated, endpoints]), result);
  assert.equal(sharedSampleAreas([first, endpoints]).areas.length, 0);
  assert.equal(sharedSampleAreas([first, first]).areas.length, 0);
  assert.equal(sharedSampleAreas([]).areas.length, 0);
});

test('requires complete archived samples and keeps each coverage limitation visible', async () => {
  const [first, second, endpoints] = await archivedRoutes();
  for (const limit of [{ complete: false }, { capped: true }, { partial: true }, { stale: true },
    { kind: 'server_simplified' }]) {
    const result = sharedSampleAreas([first, { ...second, track: { ...second.track, ...limit } }, endpoints]);
    assert.equal(result.areas.length, 0);
    assert.deepEqual(result.coverage, { sampled: 1, endpoints: 1, incomplete: 1, unavailable: 0, gaps: 1 });
  }
  const recorder = { key: second.key, track: { kind: 'recorder_observations', points: second.track.points } };
  const result = sharedSampleAreas([first, recorder, { key: 'missing', track: null }, endpoints]);
  assert.deepEqual(result.coverage, { sampled: 1, endpoints: 1, incomplete: 0, unavailable: 1, gaps: 1 });
  assert.deepEqual(result.areas, []);
});

test('does not fill cells along the line between distant samples', () => {
  const track = points => ({ kind: 'sampled_unverified', complete: true, points,
    total: points.length, valid_read: points.length });
  const point = longitude => ({ latitude: 0, longitude });
  const result = sharedSampleAreas([
    { key: 'first', track: track([point(20), point(21)]) },
    { key: 'second', track: track([point(20.5), point(20.6)]) },
  ]);
  assert.equal(result.coverage.sampled, 2);
  assert.deepEqual(result.areas, []);
});

test('new cells require usable samples on both sides and follow the highlighted ride', async () => {
  const [first, second, endpoints] = (await archivedRoutes()).map((route, slot) => ({ ...route, slot }));
  const rides = [first, second, endpoints];
  const added = newSampleAreas(rides, second.key);
  assert.equal(added.ready, true);
  assert.deepEqual(added.referenceSlots, [1]);
  assert.deepEqual([added.total, added.areas.length, added.excluded, added.gaps], [3, 1, 1, 2]);
  const reverse = newSampleAreas(rides, first.key);
  assert.deepEqual([reverse.ready, reverse.total, reverse.areas.length], [true, 2, 0]);
  assert.equal(newSampleAreas(rides, endpoints.key).ready, false);
  for (const change of [{ complete: false }, { capped: true }, { partial: true },
    { stale: true }, { kind: 'recorder_observations' }]) {
    const stale = { ...first, track: { ...first.track, ...change } };
    assert.equal(newSampleAreas([second, endpoints, stale], second.key).ready, false);
    assert.equal(newSampleAreas([second, endpoints, stale], first.key).ready, false);
  }
  const gpx = { overlay: true, kind: 'sampled_unverified', points: first.track.points };
  assert.equal(newSampleAreas([second], second.key, gpx).areas.length, 1);
  const point = first.track.points[0];
  for (const points of [[point], [point, { latitude: 88, longitude: 120 }]]) {
    assert.equal(newSampleAreas(rides, second.key, { ...gpx, points }).ready, false);
    const single = { ...first, track: { ...first.track, points } };
    assert.equal(newSampleAreas([second, single], second.key).ready, false);
  }
  assert.equal(newSampleAreas([second], second.key).ready, false);
});
