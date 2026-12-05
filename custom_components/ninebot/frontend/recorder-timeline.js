/** HA Recorder locations share a wall clock. Cloud route samples only have an order. */
const connectionReads = new WeakMap();

export function readRecordedPositions(hass, data, allowed) {
  const connection = hass?.connection, user = hass?.user?.id;
  if (!connection || !user || !allowed()) return Promise.reject(new Error('unauthorized'));
  let queue = connectionReads.get(connection);
  if (!queue) {
    queue = { tail: Promise.resolve(), windows: new Map() };
    connectionReads.set(connection, queue);
  }
  const devices = [...data.device_ids].sort();
  const key = JSON.stringify([user, devices, data.start_time, data.end_time]);
  let shared = queue.windows.get(key);
  if (shared && ![...shared.guards].some(check => check())) {
    // A restored view must establish fresh permissions after the retired read settles.
    return shared.read.catch(() => {}).then(() => readRecordedPositions(hass, data, allowed));
  }
  if (!shared) {
    const guards = new Set();
    const read = queue.tail.then(() => {
      if (![...guards].some(check => check())) throw new Error('unauthorized');
      return hass.callWS({ type: 'ninebot/history/positions', ...data, device_ids: devices });
    }).finally(() => {
      queue.windows.delete(key);
      if (!queue.windows.size) connectionReads.delete(connection);
    });
    queue.tail = read.then(() => {}, () => {});
    shared = { guards, read };
    queue.windows.set(key, shared);
  }
  shared.guards.add(allowed);
  return shared.read.then(result => {
    if (!allowed()) throw new Error('unauthorized');
    return result;
  }).finally(() => shared.guards.delete(allowed));
}

const CLOCK_TEXT = {
  en: { historyTime: 'Recorded time', historyEmpty: 'Recorder has no positions in this window',
    historyLoading: 'Reading position history', historyFailed: 'Position history is unavailable',
    historyDense: 'This window has too many observations', noFix: 'No position recorded',
    observed: 'Observed at this time', between: 'Between matching readings',
    justBefore: 'Less than 1 s earlier', earlier: seconds => `${seconds} s earlier`,
    nextPositions: 'Next time with all positions',
    nextPositionsHelp: 'Shows each vehicle’s own Recorder position and observation status.' },
  zh: { historyTime: '记录时间', historyEmpty: 'Recorder 在这段时间没有位置记录',
    historyLoading: '正在读取位置历史', historyFailed: '暂时无法读取位置历史',
    historyDense: '这段时间的记录过多', noFix: '无定位观测',
    observed: '此刻有观测', between: '同点两次上报之间',
    justBefore: '不到 1 秒前', earlier: seconds => `${seconds} 秒前`,
    nextPositions: '下一段各车均有定位',
    nextPositionsHelp: '显示每辆车各自的 Recorder 位置与观测状态。' },
};

export function recordedTimeText(locale) {
  return CLOCK_TEXT[String(locale).startsWith('zh') ? 'zh' : 'en'];
}

export function recordedRoutes(routes, timeline) {
  const observed = timeline.active ? timeline.tracks : [];
  return routes.flatMap(route => {
    const recorded = observed.find(track => track.key === route.key && track.points.length);
    const track = recorded ?? route.track;
    return track?.points.length ? [{ ...route, track }] : [];
  });
}

export function recordedButton(button, timeline, copy) {
  const message = timeline.active && ({ loading: copy.historyLoading, empty: copy.historyEmpty,
    unavailable: copy.historyFailed, dense: copy.historyDense }[timeline.state] ?? '');
  button.hidden = !timeline.window;
  button.setAttribute('aria-pressed', String(timeline.active));
  button.textContent = message || copy.historyTime;
  button.setAttribute('aria-label', message ? copy.historyTime + ' · ' + message : copy.historyTime);
  return message;
}

export function renderRecordedRail(stage, timeline, map, locale, zone, colors, follow = false) {
  const { slider, transport, position, timelineTitle, railEnd, nextPositions } = stage.parts;
  const ready = timeline.active && timeline.state === 'ready';
  transport.hidden = !ready;
  railEnd.hidden = !ready || timeline.nextCommonTime === null;
  nextPositions.onclick = null;
  if (!ready) {
    slider.value = '0';
    position.textContent = '';
    slider.removeAttribute('aria-valuetext');
    map.highlight(null);
    return;
  }
  const copy = recordedTimeText(locale);
  if (!railEnd.hidden) {
    nextPositions.textContent = copy.nextPositions;
    nextPositions.title = copy.nextPositionsHelp;
    nextPositions.onclick = () => {
      if (!timeline.jumpToNextCommonWindow()) return;
      renderRecordedRail(stage, timeline, map, locale, zone, colors, follow);
      slider.focus({ preventScroll: true });
    };
  }
  const { start, end } = timeline.window;
  const clock = timeline.clock(locale, zone);
  slider.max = String(Math.ceil(end - start));
  slider.value = String(Math.round(timeline.time - start));
  timelineTitle.textContent = copy.historyTime;
  const locations = timeline.tracks.map(track => {
    const span = spanAt(track, timeline.time);
    let status = copy.noFix;
    if (span?.point) {
      const elapsed = timeline.time - span.until;
      if (elapsed > 0) status = elapsed < 1 ? copy.justBefore : copy.earlier(Math.floor(elapsed));
      else status = timeline.time === span.at || elapsed === 0 ? copy.observed : copy.between;
    }
    return { slot: track.slot, name: track.title, point: span?.point ?? null, status };
  });
  const groups = new Map();
  for (const item of locations) {
    if (!groups.has(item.status)) groups.set(item.status, []);
    groups.get(item.status).push('①②③④⑤'[item.slot]);
  }
  const indicators = [];
  for (const [status, slots] of groups) {
    if (status !== copy.observed) {
      indicators.push(groups.size === 1 ? status : `${slots.join('')} ${status}`);
    }
  }
  if (!indicators.length && locations.length > 1) indicators.push(`${locations.length}/${locations.length}`);
  position.textContent = [clock, ...indicators].join(' · ');
  slider.setAttribute('aria-valuetext', [clock, ...locations.map(item =>
    `${item.slot + 1}. ${item.name} · ${item.status}`)].join(' · '));
  const [first, ...others] = locations;
  map.highlight(first.point, colors[first.slot], follow, others.filter(item => item.point));
}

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

/** The last row wins when Recorder returns multiple states at the same time. */
function firstAfter(entries, time) {
  let low = 0, high = entries.length;
  while (low < high) {
    const middle = (low + high) >>> 1;
    if (entries[middle].at <= time) low = middle + 1;
    else high = middle;
  }
  return low;
}

function spanAt(track, time) {
  const span = track.spans[firstAfter(track.spans, time) - 1];
  return span && time - span.until <= track.gap ? span : null;
}

export function positionAt(track, time) {
  return spanAt(track, time)?.point ?? null;
}

function positionWindows(track, end) {
  const windows = [];
  const gap = Number(track.gap);
  for (let i = 0; i < track.spans.length; i++) {
    const { at, until, point } = track.spans[i];
    if (!point) continue;
    const next = track.spans[i + 1]?.at ?? Infinity;
    // A later row takes effect at its timestamp. Freshness includes the exact gap limit.
    const boundary = Math.min(next, until + gap, end);
    const inclusive = boundary < next;
    if (at === boundary && !inclusive) continue;
    const last = windows.at(-1);
    if (last && at <= last.until) {
      last.until = boundary;
      last.inclusive = inclusive;
    } else windows.push({ at, until: boundary, inclusive });
  }
  return windows;
}

function intersectPositionWindows(left, right) {
  const windows = [];
  let i = 0, j = 0;
  while (i < left.length && j < right.length) {
    const a = left[i], b = right[j];
    const at = Math.max(a.at, b.at), until = Math.min(a.until, b.until);
    const inclusive = (a.until !== until || a.inclusive) && (b.until !== until || b.inclusive);
    if (at < until || (at === until && inclusive)) windows.push({ at, until, inclusive });
    if (a.until <= b.until) i++;
    if (b.until <= a.until) j++;
  }
  return windows;
}

function commonPositionWindows(tracks, end) {
  if (tracks.length < 2 || tracks.some(track => !track.points.length)) return [];
  // Intersect in pairs so each level only walks the remaining ranges once.
  let groups = tracks.map(track => positionWindows(track, end));
  while (groups.length > 1) {
    const next = [];
    for (let i = 0; i + 1 < groups.length; i += 2) {
      next.push(intersectPositionWindows(groups[i], groups[i + 1]));
    }
    if (groups.length % 2) next.push(groups.at(-1));
    groups = next;
  }
  return groups[0];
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
    this.commonWindows = [];
    this.state = 'idle';
    this.time = 0;
  }
  clock(locale, zone) {
    if (locale !== this.locale || zone !== this.zone || !this.format) {
      this.format = new Intl.DateTimeFormat(locale, { hour: '2-digit', minute: '2-digit', second: '2-digit', timeZone: zone });
      this.locale = locale;
      this.zone = zone;
    }
    return this.format.format(new Date(this.time * 1000));
  }
  seek(offset) {
    if (this.active && this.state === 'ready' && Number.isFinite(offset)) {
      this.time = Math.min(this.window.end, Math.max(this.window.start, this.window.start + offset));
    }
  }
  get nextCommonTime() {
    if (!this.active || this.state !== 'ready') return null;
    return this.commonWindows[firstAfter(this.commonWindows, this.time)]?.at ?? null;
  }
  jumpToNextCommonWindow() {
    const next = this.nextCommonTime;
    if (next === null) return false;
    this.time = next;
    return true;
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
      }, () => request === this.request);
    }).then(reply => {
      if (request !== this.request) return;
      const tracks = observedTracks(window, reply);
      this.byDevice = new Map([...window.vehicles.keys()].map((device, index) => [device, tracks[index]]));
      this.present();
      this.commonWindows = commonPositionWindows(tracks, window.end);
      this.state = this.tracks.some(track => track.points.length) ? 'ready' : 'empty';
      // The first available observation can follow the trip's recorded start.
      if (this.state === 'ready') this.time = Math.min(...this.tracks.filter(t => t.points.length).map(t => t.points[0].at));
      this.changed();
    }).catch(error => {
      if (request !== this.request) return;
      this.tracks = [];
      this.commonWindows = [];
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
