import assert from 'node:assert/strict';
import test from 'node:test';
import { readTrackCsv, trackCsvName } from '../../custom_components/ninebot/frontend/track-csv.js';

const RIDE = { device_id: 'synthetic-device', ride_id: 'synthetic-ride', query_month: '202612',
  vehicle_label: 'Synthetic private name', detail_saved: true, start_time: '2026-12-01T16:00:00Z' };
const allowed = () => true;
const point = (sequence, speed = 0, delta = -1) =>
  ({ sequence, latitude: 30.123456, longitude: 120.654321, speed_raw: speed, distance_delta_raw: delta });

function fixture(total, points, kind = 'sampled_unverified', change = () => {}) {
  const calls = [];
  const invoke = async (service, data) => {
    assert.equal(service, 'get_trip_detail');
    const { point_offset: offset, max_points: limit } = data;
    assert.deepEqual(data, { device_id: RIDE.device_id, ride_id: RIDE.ride_id,
      query_month: RIDE.query_month, include_track: true, local_only: true, point_offset: offset, max_points: limit });
    calls.push([offset, limit]);
    const track = points.filter(row => offset <= row.sequence && row.sequence < offset + limit);
    const response = { source_mode: 'ride_archive', query_month: RIDE.query_month,
      detail_context: { source_mode: 'ride_archive', archive_revision: 1, scalar_revision: 1,
        geometry_version: 'a'.repeat(64), account: 'synthetic private account' },
      ride: { ...RIDE, track, track_summary: {
        geometry_kind: kind, offset, limit, total_known: total, returned: track.length, scan_complete: true,
        valid_points: points.length, invalid_points: total - points.length,
        next_offset: offset + limit < total ? offset + limit : null,
      } },
    };
    await change(response, data);
    return response;
  };
  return { calls, invoke };
}

async function records(file) {
  assert.equal(file.type, 'text/csv;charset=utf-8');
  const text = await file.text();
  const [header, ...lines] = text.trimEnd().split('\r\n');
  assert.doesNotMatch(text, /Synthetic private|synthetic-device|synthetic-ride|2026-12-01/);
  const keys = header.split(',');
  return lines.map(line => Object.fromEntries(line.split(',').map((value, index) => [keys[index], value])));
}

test('keeps repeated coordinates, original sequence, blank readings and explicit source gaps', async () => {
  const { calls, invoke } = fixture(2002, [point(1), point(2, null, null), point(2000)]);
  const { file, count, invalid } = await readTrackCsv(RIDE, invoke, allowed);
  const rows = await records(file);
  assert.equal(count, 3);
  assert.equal(invalid, 1999);
  assert.deepEqual(calls, [[0, 2000], [2000, 2000], [0, 1]]);
  assert.deepEqual(rows.map(row => [
    row.sequence, row.missing_before, row.missing_after_last, row.speed_raw, row.distance_delta_raw,
    row.sample_time_utc,
  ]), [['1', '1', '', '0', '-1', ''], ['2', '0', '', '', '', ''], ['2000', '1997', '1', '0', '-1', '']]);
  assert.ok(rows.every(row => row.latitude_raw === '30.123456' && row.longitude_raw === '120.654321' &&
    row.coordinate_system === 'unverified' && row.raw_sample_units === 'unverified' &&
    row.source_mode === 'ride_archive' &&
    row.source_samples === '2002' && row.valid_samples === '3' && row.invalid_samples === '1999'));
});

test('covers an all-invalid page without losing the source offset', async () => {
  const { calls, invoke } = fixture(2001, [point(2000)]);
  const { file, count, invalid } = await readTrackCsv(RIDE, invoke, allowed);
  assert.deepEqual(calls, [[0, 2000], [2000, 2000], [0, 1]]);
  assert.equal(count, 1);
  assert.equal(invalid, 2000);
  const [row] = await records(file);
  assert.equal(row.sequence, '2000');
  assert.equal(row.missing_before, '2000');
});

test('labels saved endpoints without using the ride start or end as a sample time', async () => {
  const { invoke } = fixture(2, [point(0), point(1)], 'server_simplified');
  const { file, endpoints } = await readTrackCsv(RIDE, invoke, allowed);
  assert.equal(endpoints, true);
  assert.deepEqual((await records(file)).map(row => [row.geometry_kind, row.sample_role, row.sample_time_utc]),
    [['server_simplified', 'start_endpoint', ''], ['server_simplified', 'end_endpoint', '']]);
  assert.equal(trackCsvName(new Date('2026-12-02T00:30:00.123+08:00')),
    'ninebot-track_2026-12-01T16-30-00.123Z.csv');
});

test('accepts exactly 5,000 source samples and refuses a larger source immediately', async () => {
  const points = Array.from({ length: 5000 }, (_, i) => point(i));
  const capped = fixture(5000, points);
  const { file, count } = await readTrackCsv(RIDE, capped.invoke, allowed);
  assert.equal(count, 5000);
  assert.equal((await records(file)).at(-1).sequence, '4999');
  assert.deepEqual(capped.calls, [[0, 2000], [2000, 2000], [4000, 2000], [0, 1]]);
  const tooLarge = fixture(5001, points);
  await assert.rejects(readTrackCsv(RIDE, tooLarge.invoke, allowed), { message: 'track_export_limit' });
  assert.deepEqual(tooLarge.calls, [[0, 2000]]);
});

test('rejects empty, overlapping and incompletely read archives', async () => {
  await assert.rejects(readTrackCsv(RIDE, fixture(0, [], 'empty').invoke, allowed),
    { message: 'track_export_empty' });
  await assert.rejects(readTrackCsv(RIDE, fixture(2001, [point(10), point(2000)], undefined, (result, data) => {
    if (data.point_offset) result.ride.track = [point(10)];
  }).invoke, allowed), { message: 'invalid_track_response' });
  await assert.rejects(readTrackCsv(RIDE, fixture(2001, [point(10), point(2000)], undefined, (result, data) => {
    if (data.point_offset) {
      result.ride.track = [];
      result.ride.track_summary.returned = 0;
    }
  }).invoke, allowed), { message: 'track_export_incomplete' });
  await assert.rejects(readTrackCsv(RIDE, fixture(2, [point(0), point(1)], undefined, result => {
    result.detail_context.local_integrity = { partial: true };
  }).invoke, allowed), { message: 'track_export_incomplete' });
});

test('rechecks the same geometry and active permission before creating a file', async () => {
  const changed = fixture(2, [point(0), point(1)], undefined, (result, data) => {
    if (data.max_points === 1) result.detail_context.geometry_version = 'b'.repeat(64);
  });
  await assert.rejects(readTrackCsv(RIDE, changed.invoke, allowed), { message: 'track_revision_changed' });

  let current = true, start, release;
  const reachedFinalCheck = new Promise(resolve => { start = resolve; });
  const held = new Promise(resolve => { release = resolve; });
  const delayed = fixture(2, [point(0), point(1)], undefined, async (_result, data) => {
    if (data.max_points !== 1) return;
    start();
    await held;
  });
  const pending = readTrackCsv(RIDE, delayed.invoke, () => current);
  await reachedFinalCheck;
  current = false;
  release();
  await assert.rejects(pending, { message: 'denied' });
});
