// Versioned, file-local ride identities. No HA identifiers, dates, raw objects or URLs.
import { MAX_SELECTED_ROUTES } from './history-selection.js';
import { trackKey, trackSegments } from './local-tracks.js';
import { formatRideDuration } from './trip-format.js';

const marker = '<script id="ninebot-rides" type="application/json">';
const limit = 4 * 1024 * 1024;
const kinds = new Set(['unknown', 'empty', 'invalid', 'single_point', 'server_simplified', 'sampled_unverified']);
const own = (value, key) => Object.hasOwn(value, key);
const bounded = (value, lo, hi) => Number.isInteger(value) && value >= lo && value <= hi;
const keys = (object, names) => object && typeof object === 'object' && !Array.isArray(object) &&
  Object.keys(object).length === names.length && names.every(key => own(object, key));

export function checkPortable(file) {
  function require(condition) { if (!condition) throw new Error('invalid_file'); }
  if (file?.format === 'ninebot.rides' && file.version !== 1) throw new Error('unsupported_version');
  require(keys(file, ['format', 'version', 'active', 'rides']) && file.format === 'ninebot.rides' &&
    file.version === 1 && Array.isArray(file.rides) && bounded(file.rides.length, 1, MAX_SELECTED_ROUTES));
  const slots = new Set();
  const precise = own(file.rides[0] ?? {}, 'geometry');
  for (const ride of file.rides) {
    const fields = ['slot', 'vehicle', 'distance_m', 'duration_s', 'energy_wh'];
    if (precise) fields.push('geometry');
    require(keys(ride, fields) && bounded(ride.slot, 1, MAX_SELECTED_ROUTES) && !slots.has(ride.slot) &&
      bounded(ride.vehicle, 1, file.rides.length));
    slots.add(ride.slot);
    for (const field of ['distance_m', 'duration_s', 'energy_wh']) {
      require(ride[field] === null || (Number.isFinite(ride[field]) && ride[field] >= 0));
    }
    const g = ride.geometry;
    if (g == null) continue;
    require(keys(g, ['kind', 'total', 'points']) && kinds.has(g.kind) && bounded(g.total, 0, 5000) &&
      Array.isArray(g.points) && g.points.length <= g.total);
    let previous = -1;
    for (const point of g.points) {
      require(Array.isArray(point) && point.length === 3 && bounded(point[0], previous + 1, g.total - 1) &&
        Number.isFinite(point[1]) && Math.abs(point[1]) <= 90 &&
        Number.isFinite(point[2]) && Math.abs(point[2]) <= 180);
      previous = point[0];
    }
    require(g.kind === 'single_point' ? g.points.length === 1 :
      (g.kind === 'sampled_unverified' || g.kind === 'server_simplified') ? g.points.length > 0 : !g.points.length);
  }
  require(slots.has(file.active));
  return file;
}

export function portableSelection(routes, primaryKey, rows, precise) {
  if (rows?.length !== routes.length) throw new Error('invalid_file');
  const vehicles = new Map();
  const rides = routes.map(({ ride, slot }, i) => {
    if (!vehicles.has(ride.device_id)) vehicles.set(ride.device_id, vehicles.size + 1);
    const { distance_m, duration_s, energy_wh, geometry } = rows[i];
    const saved = { slot: slot + 1, vehicle: vehicles.get(ride.device_id), distance_m, duration_s, energy_wh };
    if (precise) {
      if (!own(rows[i], 'geometry')) throw new Error('invalid_file');
      saved.geometry = geometry;
    }
    return saved;
  });
  return checkPortable({ format: 'ninebot.rides', version: 1,
    active: (routes.find(route => route.key === primaryKey)?.slot ?? -1) + 1, rides });
}

export async function readPortableFile(file) {
  if (!file || file.size > limit) throw new Error('file_too_large');
  // Extract the inert data only. Never insert or execute the imported document.
  const text = await file.text();
  const start = text.indexOf(marker), end = text.indexOf('</script>', start + marker.length);
  if (start < 0 || end < 0 || text.indexOf(marker, start + marker.length) >= 0) throw new Error('invalid_file');
  return checkPortable(JSON.parse(text.slice(start + marker.length, end)));
}

export function portableReplay(file, language) {
  const zh = language.startsWith('zh');
  const decimalPlaces = value => value == null ? 0 : Number(value.toFixed(6)).toString().split('.')[1]?.length ?? 0;
  return checkPortable(file).rides.map(saved => {
    const { slot, vehicle, distance_m, duration_s, energy_wh, geometry } = saved;
    const ride = { device_id: 'file-vehicle-' + vehicle, ride_id: 'file-ride-' + slot, query_month: 'offline',
      vehicle_label: zh ? `车辆 ${vehicle} · 行程 ${slot}` : `Vehicle ${vehicle} · Ride ${slot}`,
      distance_m, duration_s, energy_wh, detail_saved: false, precision: { mileages: decimalPlaces(distance_m / 1000), ec: decimalPlaces(energy_wh) } };
    const key = trackKey(ride.device_id, ride);
    const track = geometry && { key, summary: ride, kind: geometry.kind, total: geometry.total,
      points: geometry.points.map(([sequence, latitude, longitude]) => ({ sequence, latitude, longitude })),
      complete: true, valid_read: geometry.points.length, next: null };
    return { key, ride, slot: slot - 1, track };
  });
}

// Small, script-free document with a visible overview even without an installed reader.
function sketch(track, label) {
  if (!track?.points.length) return '';
  const pts = track.points, lats = pts.map(p => p.latitude), lons = pts.map(p => p.longitude);
  const north = Math.max(...lats), south = Math.min(...lats), west = Math.min(...lons), east = Math.max(...lons);
  const lonScale = Math.max(0.001, Math.cos((north + south) * Math.PI / 360));
  const fit = Math.min(580 / Math.max((east - west) * lonScale, 1e-10), 180 / Math.max(north - south, 1e-10));
  const x = p => (300 + (p.longitude - (west + east) / 2) * lonScale * fit).toFixed(2);
  const y = p => (100 + ((south + north) / 2 - p.latitude) * fit).toFixed(2);
  const shapes = trackSegments(pts, track.kind).map(segment => segment.length === 1 ?
    `<circle cx="${x(segment[0])}" cy="${y(segment[0])}" r="4"/>` :
    `<polyline points="${segment.map(p => x(p) + ',' + y(p)).join(' ')}"/>`);
  return `<svg viewBox="0 0 600 200" role="img" aria-label="${label}">${shapes.join('')}</svg>`;
}

export function portableDocument(file, locale) {
  const zh = locale.startsWith('zh');
  const title = zh ? '所选行程' : 'Selected rides', active = zh ? '导出时选中' : 'Selected at export';
  const missing = zh ? '未记录' : 'Not recorded';
  const n = new Intl.NumberFormat(locale, { maximumFractionDigits: 6 });
  const items = portableReplay(file, locale).map(({ ride, slot, track }, i) => {
    const label = ride.vehicle_label;
    const quality = !own(file.rides[i], 'geometry') ? (zh ? '未附带轨迹' : 'Track not included') :
      !track?.points.length ? (zh ? '无可用轨迹点' : 'No saved points') :
      track.kind === 'server_simplified' && track.total === 2 && track.points.length === 2 ?
        (zh ? '仅起点和终点' : 'Start and end only') :
        (zh ? `${track.points.length} 个轨迹点` : `${track.points.length} saved points`);
    const current = slot + 1 === file.active;
    const cells = [[zh ? '里程' : 'Distance', ride.distance_m === null ? missing : n.format(ride.distance_m / 1000) + ' km'],
      [zh ? '时长' : 'Duration', ride.duration_s === null ? missing : formatRideDuration(ride.duration_s, null, locale)],
      [zh ? '耗电' : 'Energy', ride.energy_wh === null ? missing : n.format(ride.energy_wh) + ' Wh']];
    const heading = current ? label + ' · ' + active : label;
    const drawing = sketch(track, quality);
    const trackLabel = zh ? '行程轨迹' : 'Ride track';
    const route = drawing
      ? `<details${current ? ' open' : ''}><summary aria-label="${trackLabel} · ${label} · ${quality}">${trackLabel} · ${quality}</summary>${drawing}</details>`
      : `<p>${quality}</p>`;
    // Document previews may display HTML without supporting disclosure controls.
    return `<section><h2>${heading}</h2><dl>` +
      cells.map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join('') +
      `</dl>${route}</section>`;
  });
  const css = ':root{color-scheme:light dark;font:16px/1.5 system-ui;color:CanvasText;background:Canvas}main{max-width:46rem;margin:4vh auto;padding:0 1rem}section{border-top:1px solid GrayText;padding-block:1rem}h2{font-size:1.15rem;margin:0}summary{cursor:pointer;padding-block:.7rem}dl{display:flex;flex-wrap:wrap;gap:.5rem 2rem}dt,p{font-size:.9em}dd{margin:0;font-size:1.2em;font-variant-numeric:tabular-nums}svg{width:100%;max-height:14rem;color:CanvasText}polyline{fill:none;stroke:currentColor;stroke-width:2}circle{fill:currentColor}';
  return `<!doctype html><html lang="${zh ? 'zh-Hans' : 'en'}"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"><title>${title} · Ninebot</title><style>${css}</style><main><h1>${title}</h1>${items.join('')}</main>${marker}${JSON.stringify(file)}</script></html>`;
}
