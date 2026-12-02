/** Export source samples directly from the local archive, away from the map's display cache. */
import { downloadFile } from './download-file.js';
import { hasEndpoints, readLocalTrackChunk, trackKey } from './local-tracks.js';

const PAGE_SIZE = 2000;
const MAX_SOURCE_SAMPLES = 5000;
const COLUMNS = [
  'sequence', 'latitude_raw', 'longitude_raw', 'sample_time_utc', 'speed_raw', 'distance_delta_raw',
  'raw_sample_units', 'coordinate_system', 'source_mode', 'geometry_kind', 'sample_role',
  'missing_before', 'missing_after_last', 'source_samples', 'valid_samples', 'invalid_samples',
];

export function trackCsvName(when = new Date()) {
  return `ninebot-track_${when.toISOString().replaceAll(':', '-')}.csv`;
}

export async function readTrackCsv(ride, invoke, current) {
  const device = ride?.device_id;
  if (ride?.detail_saved !== true || typeof device !== 'string' || !device ||
      typeof ride.ride_id !== 'string' || !ride.ride_id || !/^20\d{2}(0[1-9]|1[0-2])$/.test(ride.query_month)) {
    throw new Error('track_export_empty');
  }
  const points = [];
  let first, offset = 0;

  async function load(start, size) {
    const { chunk } = await readLocalTrackChunk(invoke, device, ride, start, size, current);
    const { total, partial, coverage } = chunk;
    if (total > MAX_SOURCE_SAMPLES) throw new Error('track_export_limit');
    if (!first && !total && !chunk.points.length && chunk.next === null) throw new Error('track_export_empty');
    const { scanned, valid, invalid, returned } = coverage;
    if (partial || !scanned || !Number.isInteger(total) || !Number.isInteger(valid) ||
        !Number.isInteger(invalid) || valid < 0 || invalid < 0 || valid + invalid !== total ||
        returned !== chunk.points.length) throw new Error('track_export_incomplete');
    if (first && (first.fingerprint !== chunk.fingerprint || first.coverage.valid !== valid ||
        first.coverage.invalid !== invalid)) throw new Error('track_revision_changed');
    return chunk;
  }

  do {
    const chunk = await load(offset, PAGE_SIZE);
    first ??= chunk;
    points.push(...chunk.points);
    offset = chunk.next;
  } while (offset !== null);

  const { valid, invalid } = first.coverage;
  if (points.length !== valid) throw new Error('track_export_incomplete');
  if (!points.length) throw new Error('track_export_empty');
  // The differently sized check reads the selected geometry again, including
  // the backend's current location permission check, just before delivery.
  await load(0, 1);
  if (!current()) throw new Error('denied');

  const endpoints = hasEndpoints({ ...first, complete: true, points });
  let previous = -1;
  const rows = points.map((point, index) => {
    const missing = point.sequence - previous - 1;
    previous = point.sequence;
    const role = endpoints ? (index === 0 ? 'start_endpoint' : 'end_endpoint') : 'sample';
    // The saved trail protocol carries an order, but no per-sample clock.
    return [point.sequence, point.latitude, point.longitude, '', point.speed_raw ?? '',
      point.distance_delta_raw ?? '', 'unverified', 'unverified', 'ride_archive', first.kind, role,
      missing, index === points.length - 1 ? first.total - point.sequence - 1 : '',
      first.total, valid, invalid].join(',');
  });
  return { count: valid, invalid, endpoints, file: new Blob(
    ['\uFEFF', [COLUMNS.join(','), ...rows].join('\r\n'), '\r\n'], { type: 'text/csv;charset=utf-8' }) };
}

/** One explicit download for the visible ride. A different selection retires the operation. */
export class TrackCsvDownload {
  constructor(invoke, scope, labels) {
    this.invoke = invoke;
    this.scope = scope;
    this.labels = labels;
    this.element = document.createElement('div');
    this.button = document.createElement('button');
    this.button.type = 'button';
    this.button.dataset.control = 'track-export';
    this.button.addEventListener('click', () => void this.download());
    this.status = document.createElement('div');
    this.status.className = 'note';
    this.status.setAttribute('role', 'status');
    this.element.append(this.button, this.status);
  }

  update(ride, disabled) {
    const key = ride?.detail_saved === true ? trackKey(ride.device_id, ride) : null;
    if (this.key !== key) {
      this.key = key;
      this.job = null;
      this.message = '';
    }
    this.ride = key ? ride : null;
    this.disabled = disabled;
    this.render();
  }

  render() {
    const labels = this.labels();
    this.element.hidden = !this.ride;
    this.button.textContent = labels.track_export;
    this.button.disabled = !this.ride || this.disabled;
    this.button.setAttribute('aria-disabled', String(this.button.disabled || !!this.job));
    this.status.textContent = this.job ? labels.loading : this.message ?? '';
  }

  async download() {
    if (!this.ride || this.disabled || this.job) return;
    const ride = this.ride, allowed = this.scope(ride);
    if (!allowed()) return;
    const job = this.job = {};
    this.message = '';
    const current = () => this.job === job && allowed();
    this.render();
    try {
      const { file, count, invalid, endpoints } = await readTrackCsv(ride, this.invoke, current);
      if (!current()) return;
      downloadFile(file, trackCsvName());
      const copy = this.labels();
      this.message = copy.track_export_saved.replace('{count}', count);
      if (invalid) this.message += ' ' + copy.track_export_gaps.replace('{count}', invalid);
      if (endpoints) this.message += ' ' + copy.endpoints_only;
    } catch (error) {
      if (!current()) return;
      const copy = this.labels();
      const code = error?.translation_key ?? error?.code ?? error?.message;
      const message = code === 'unauthorized' ? 'denied' :
        code === 'query_detail_not_recorded' ? 'track_export_empty' : code;
      this.message = Object.hasOwn(copy, message) ? copy[message] : copy.track_export_incomplete;
    } finally {
      if (this.job === job) {
        this.job = null;
        this.render();
      }
    }
  }
}
