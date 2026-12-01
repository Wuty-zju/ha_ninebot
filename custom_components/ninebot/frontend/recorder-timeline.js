/** HA Recorder locations share a wall clock. Cloud route samples only have an order. */
export function observedWindow(active, routes) {
  const start = Date.parse(active?.ride.start_time), end = Date.parse(active?.ride.end_time);
  if (!(end > start && end - start <= 6 * 3600 * 1000)) return null;
  const vehicles = new Map();
  for (const route of [active, ...routes]) {
    if (!vehicles.has(route.ride.device_id)) vehicles.set(route.ride.device_id, route);
  }
  return { start: start / 1000, end: end / 1000, vehicles };
}

export function observedTracks(window, reply) {
  if (reply?.source !== 'recorder' || !(reply.gap_seconds > 0) || !reply.vehicles ||
      Object.keys(reply.vehicles).length !== window.vehicles.size) throw new Error('invalid_positions');
  return [...window.vehicles].map(([device, route]) => {
    const rows = reply.vehicles[device];
    if (!Array.isArray(rows) || rows.length > 16000) throw new Error('invalid_positions');
    let segment = 0, previous = -Infinity;
    const points = [], spans = [];
    for (const row of rows) {
      if (!Array.isArray(row) || row.length !== 4) throw new Error('invalid_positions');
      const [at, until, lat, lon] = row;
      if (!Number.isFinite(at) || !Number.isFinite(until) || at < window.start ||
          at < previous || until < at || until > window.end) throw new Error('invalid_positions');
      if (at - previous > reply.gap_seconds) segment++;
      previous = until;
      let point = null;
      if (lat === null && lon === null) segment++;
      else {
        if (!Number.isFinite(lat) || Math.abs(lat) > 90 || !Number.isFinite(lon) ||
            Math.abs(lon) > 180) throw new Error('invalid_positions');
        point = { latitude: lat, longitude: lon, at, segment };
        points.push(point);
      }
      spans.push({ at, until, point });
    }
    return { key: route.key, slot: route.slot, title: route.ride.vehicle_label,
      summary: route.ride, kind: 'recorder_observations', points, spans, gap: reply.gap_seconds };
  });
}

export function positionAt(track, time) {
  let low = 0, high = track.spans.length;
  while (low < high) {
    const middle = (low + high) >>> 1;
    if (track.spans[middle].at <= time) low = middle + 1;
    else high = middle;
  }
  const span = track.spans[low - 1];
  return span && time - span.until <= track.gap ? span.point : null;
}

export class RecorderTimeline {
  constructor(read, changed, denied) {
    this.read = read;
    this.changed = changed;
    this.denied = denied;
    this.clear();
  }
  clear() {
    this.request = null;
    // A previously sent Recorder read still occupies the HA connection until it settles.
    this.window = this.key = null;
    this.active = false;
    this.byDevice = new Map();
    this.tracks = [];
    this.state = 'idle';
    this.time = 0;
  }
  select(window) {
    const key = window && JSON.stringify([window.start, window.end,
      [...window.vehicles.keys()].sort()]);
    if (this.key === key) {
      this.window = window;
      if (window && this.byDevice.size && [...window.vehicles.values()].some((route, index) => {
        const previous = this.tracks[index];
        return previous.key !== route.key || previous.slot !== route.slot || previous.title !== route.ride.vehicle_label;
      })) this.present();
      return;
    }
    const resume = this.active;
    this.clear();
    this.window = window;
    this.key = key;
    if (resume && window) this.start();
  }
  present() {
    this.tracks = [...this.window.vehicles].map(([device, route]) =>
      ({ ...this.byDevice.get(device), key: route.key, slot: route.slot,
        title: route.ride.vehicle_label, summary: route.ride }));
  }
  start() {
    const window = this.window;
    if (!window || this.active) return;
    this.active = true;
    if (this.state === 'loading' || this.state === 'ready' || this.state === 'empty') return;
    this.state = 'loading';
    this.time = window.start;
    const request = this.request = {};
    this.pending = (this.pending ?? Promise.resolve()).then(() => {
      if (request === this.request) return this.read({
        device_ids: [...window.vehicles.keys()], start_time: new Date(window.start * 1000).toISOString(),
        end_time: new Date(window.end * 1000).toISOString(),
      });
    }).then(reply => {
      if (request !== this.request) return;
      const tracks = observedTracks(window, reply);
      this.byDevice = new Map([...window.vehicles.keys()].map((device, index) => [device, tracks[index]]));
      this.present();
      this.state = this.tracks.some(track => track.points.length) ? 'ready' : 'empty';
      // The first available observation can follow the trip's recorded start.
      if (this.state === 'ready') this.time = Math.min(...this.tracks.filter(t => t.points.length).map(t => t.points[0].at));
      this.changed();
    }).catch(error => {
      if (request !== this.request) return;
      this.tracks = [];
      this.state = error?.code === 'window_full' ? 'dense' : 'unavailable';
      if (['unauthorized', 'query_coordinates', 'query_device'].includes(error?.code ?? error?.message)) this.denied();
      else this.changed();
    });
  }
  toggle() {
    if (this.active) {
      this.active = false;
    } else this.start();
    this.changed();
  }
}
