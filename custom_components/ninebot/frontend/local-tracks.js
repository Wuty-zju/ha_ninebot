/** Explicit bounded local archive reads; no cloud, storage or CRS inference. */
import { safeRide } from './trip-browser.js';

const CHUNK = 512;
const MAX_TRACKS = 5;
const MAX_POINTS = 4096;
const KINDS = new Set(['unknown', 'empty', 'invalid', 'single_point',
  'server_simplified', 'sampled_unverified']);

export function trackKey(device, ride) {
  return JSON.stringify([device, ride.ride_id, ride.query_month]);
}

function checkedChunk(response, ride, offset, limit) {
  const value = response?.ride, summary = value?.track_summary, context = response?.detail_context;
  if (response?.source_mode !== 'ride_archive' || context?.source_mode !== 'ride_archive' ||
      response.query_month !== ride.query_month || value?.ride_id !== ride.ride_id ||
      !Array.isArray(value.track) || value.track.length > limit ||
      summary?.offset !== offset || summary?.limit !== limit ||
      !KINDS.has(summary?.geometry_kind) ||
      !Number.isInteger(context?.archive_revision) || context.archive_revision < 1 ||
      !Number.isInteger(context?.scalar_revision) || context.scalar_revision < 1) {
    throw new Error('invalid_track_response');
  }
  if (context.geometry_version !== undefined && context.geometry_version !== null &&
      (typeof context.geometry_version !== 'string' || !/^[a-f0-9]{64}$/.test(context.geometry_version))) {
    throw new Error('invalid_track_response');
  }
  const total = summary.total_known, next = summary.next_offset;
  if ((total !== null && (!Number.isInteger(total) || total < 0 || total > 1048576)) ||
      (next !== null && (next !== offset + limit || total === null || next >= total)) ||
      (total !== null && ((offset + limit < total) !== (next !== null)))) {
    throw new Error('invalid_track_response');
  }
  let previous = offset - 1;
  const points = value.track.map(point => {
    if (!Number.isInteger(point.sequence) || point.sequence <= previous ||
        point.sequence < offset || point.sequence >= offset + limit ||
        (total !== null && point.sequence >= total) ||
        !Number.isFinite(point.latitude) || Math.abs(point.latitude) > 90 ||
        !Number.isFinite(point.longitude) || Math.abs(point.longitude) > 180) {
      throw new Error('invalid_track_response');
    }
    previous = point.sequence;
    return { sequence: point.sequence, latitude: point.latitude, longitude: point.longitude,
      speed_raw: Number.isFinite(point.speed_raw) ? point.speed_raw : null,
      distance_delta_raw: Number.isFinite(point.distance_delta_raw) ? point.distance_delta_raw : null };
  });
  const days = summary.server_window_days;
  return { points, next, total, kind: summary.geometry_kind,
    coverage: { scanned: summary.scan_complete === true, returned: summary.returned,
      valid: summary.valid_points, invalid: summary.invalid_points },
    windowDays: Number.isInteger(days) && days > 0 && days <= 36500 ? days : null,
    partial: context.local_integrity?.partial === true,
    fingerprint: JSON.stringify([context.geometry_version ?? [context.archive_revision, context.scalar_revision,
      context.geometry_received_at], total, summary.geometry_kind,
      context.local_integrity?.geometry_evidence_source ?? 'selected_geometry',
      context.local_integrity?.latest_payload_available ?? true,
      context.local_integrity?.selected_geometry_available ?? true]) };
}

export async function readLocalTrackChunk(invoke, device, ride, offset, limit, current) {
  if (!current()) throw new Error('denied');
  const response = await invoke('get_trip_detail', { device_id: device,
    ride_id: ride.ride_id, query_month: ride.query_month, local_only: true,
    include_track: true, point_offset: offset, max_points: limit }, current);
  if (!current()) throw new Error('denied');
  return { response, chunk: checkedChunk(response, ride, offset, limit) };
}

export function hasEndpoints(track) {
  return track?.kind === 'server_simplified' && track.complete &&
    track.total === 2 && track.points.length === 2;
}

/** Gaps remain separate: never draw a road across rejected/missing source rows. */
export function trackSegments(points, kind) {
  if (kind !== 'sampled_unverified' && kind !== 'recorder_observations') return points.map(point => [point]);
  const segments = [];
  for (const point of points) {
    const segment = segments.at(-1);
    const last = segment?.at(-1);
    const continuous = last && (point.segment !== undefined && last.segment !== undefined ?
      point.segment === last.segment : point.sequence === last.sequence + 1);
    if (!continuous) segments.push([point]);
    else segment.push(point);
  }
  return segments;
}

const speedLayers = new WeakMap();
const MAX_SPEED_PATHS = 48;

/** Relative levels within this saved route. Missing source rows break the overlay. */
export function relativeSpeedPaths(track) {
  if (track?.kind !== 'sampled_unverified' || track.points.length < 3) return [];
  if (speedLayers.has(track)) return speedLayers.get(track);
  const runs = [];
  let previous, run, low = Infinity, high = -Infinity, edges = 0;
  for (const point of track.points) {
    if (previous && point.sequence === previous.sequence + 1 && point.segment === previous.segment &&
        Number.isFinite(previous.speed_raw) && previous.speed_raw >= 0 &&
        Number.isFinite(point.speed_raw) && point.speed_raw >= 0 &&
        (point.latitude !== previous.latitude || point.longitude !== previous.longitude)) {
      if (!run) { run = [previous]; runs.push(run); }
      run.push(point);
      edges++;
      low = Math.min(low, previous.speed_raw, point.speed_raw);
      high = Math.max(high, previous.speed_raw, point.speed_raw);
    } else run = null;
    previous = point;
  }
  const paths = [];
  if (high > low && edges > 1) {
    const step = Math.ceil(edges / MAX_SPEED_PATHS);
    for (const run of runs) {
      let last;
      for (let start = 0; start < run.length - 1; start += step) {
        const points = run.slice(start, start + step + 1);
        const mean = points.reduce((sum, p) => sum + (p.speed_raw - low) / (high - low), 0) / points.length;
        const band = Math.min(2, Math.floor(mean * 3));
        if (last?.band === band) last.points.push(...points.slice(1));
        else { last = { band, points }; paths.push(last); }
      }
    }
  }
  // Highly fragmented rides keep their complete base route and the longest measured sections.
  if (paths.length > MAX_SPEED_PATHS) {
    paths.sort((a, b) => b.points.length - a.points.length);
    paths.length = MAX_SPEED_PATHS;
  }
  const result = new Set(paths.map(path => path.band)).size > 1 ? paths : [];
  speedLayers.set(track, result);
  return result;
}

export class LocalTracks {
  constructor(invoke, changed = () => {}) {
    this.invoke = invoke; this.changed = changed; this.epoch = 0; this.tracks = new Map();
    this.busy = false; this.error = null;
  }
  clear() {
    this.epoch++; this.readingDevice = null; this.busy = false; this.error = null; this.tracks.clear(); this.changed();
  }
  forgetDevice(device) {
    if (this.readingDevice === device) {
      this.epoch++; this.readingDevice = null; this.busy = false;
    }
    for (const [key, track] of this.tracks) if (track.summary.device_id === device) this.tracks.delete(key);
    this.error = null;
    this.changed();
  }
  remove(key) {
    if (!this.busy) { this.tracks.delete(key); this.changed(); }
  }
  async read(device, ride, { refresh = false, firstChunkOnly = false, current = () => true } = {}) {
    if (this.busy || typeof device !== 'string' || !device || !ride?.ride_id ||
        !/^20\d{4}$/.test(ride.query_month)) return;
    const key = trackKey(device, ride), prior = this.tracks.get(key);
    if (prior?.complete && !refresh) return;
    const epoch = this.epoch;
    let item = prior && !refresh ? { ...prior, points: [...prior.points] } :
      { points: [], next: 0, fingerprint: null, complete: false, capped: false, bounds: null, valid_read: 0 };
    this.busy = true; this.readingDevice = device; this.error = null; this.changed();
    try {
      // One explicit interaction, at most four sequential service calls.
      // Invalid-only chunks advance by source offset rather than valid count.
      for (let count = 0; count < 4; count++) {
        const { response, chunk } = await readLocalTrackChunk(this.invoke, device, ride, item.next, CHUNK,
          () => this.epoch === epoch && current());
        if (this.epoch !== epoch || !current()) return;
        if (item.fingerprint !== null && item.fingerprint !== chunk.fingerprint) {
          throw new Error('track_revision_changed');
        }
        let last = item.points.at(-1), bounds = item.bounds;
        const annotated = chunk.points.map(point => {
          const gap = last && point.sequence !== last.sequence + 1;
          const result = { ...point, segment: (last?.segment ?? 0) + (gap ? 1 : 0),
            speed_segment: (last?.speed_segment ?? 0) + (gap || point.speed_raw === null ? 1 : 0),
            distance_segment: (last?.distance_segment ?? 0) + (gap || point.distance_delta_raw === null ? 1 : 0) };
          bounds = bounds ? [Math.min(bounds[0], point.latitude), Math.min(bounds[1], point.longitude),
            Math.max(bounds[2], point.latitude), Math.max(bounds[3], point.longitude)] :
            [point.latitude, point.longitude, point.latitude, point.longitude];
          last = result; return result;
        });
        const points = [...item.points, ...annotated];
        const step = Math.max(1, Math.ceil(points.length / (MAX_POINTS - 2)));
        const summary = safeRide(response.ride);
        item = { ...item, fingerprint: chunk.fingerprint, total: chunk.total, kind: chunk.kind,
          windowDays: chunk.windowDays,
          points: step === 1 ? points : points.filter((_, i) => i === 0 || i === points.length - 1 || i % step === 0),
          next: chunk.next, complete: chunk.next === null, bounds,
          partial: item.partial || chunk.partial, stale: false,
          summary: { ...summary, received_at: response.received_at,
            start_time: summary.start_time ?? ride.start_time,
            end_time: summary.end_time ?? ride.end_time,
            device_id: device, vehicle_label: ride.vehicle_label ?? device },
          valid_read: item.valid_read + chunk.points.length, capped: item.capped || step > 1 };
        if (item.complete || firstChunkOnly) break;
      }
      this.tracks.delete(key);
      while (this.tracks.size >= MAX_TRACKS) this.tracks.delete(this.tracks.keys().next().value);
      this.tracks.set(key, { ...item, key, label: String(ride.vehicle_label ?? device).slice(0, 128), ride_id: ride.ride_id });
    } catch (error) {
      if (this.epoch === epoch && current()) {
        // A failed Action does not establish which vehicle permissions are still valid.
        this.tracks.clear();
        this.error = error?.translation_key ?? error?.code ?? error?.message ?? 'track_read_failed';
      }
    } finally {
      if (this.epoch === epoch) { this.readingDevice = null; this.busy = false; this.changed(); }
    }
  }
}
