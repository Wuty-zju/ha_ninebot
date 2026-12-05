import { rideInstant } from '/ninebot-static/trip-format.js';

const MAX_BYTES = 1024 * 1024;
const MAX_POINTS = 5000;
const NAMESPACES = new Set([null, 'http://www.topografix.com/GPX/1/0', 'http://www.topografix.com/GPX/1/1']);
const DECIMAL = /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$/;

function coordinate(node, name, limit) {
  const raw = node.getAttribute(name)?.trim();
  const value = raw && DECIMAL.test(raw) ? Number(raw) : NaN;
  if (!Number.isFinite(value) || Math.abs(value) > limit) throw new Error('invalid');
  return value;
}

export async function readGpx(file) {
  if (file.size > MAX_BYTES) throw new Error('limit');
  const text = await file.text();
  if (/<!DOCTYPE|<!ENTITY/i.test(text)) throw new Error('invalid');
  const root = new DOMParser().parseFromString(text, 'application/xml').documentElement;
  if (root.localName !== 'gpx' || !NAMESPACES.has(root.namespaceURI) || root.getElementsByTagName('parsererror').length) {
    throw new Error('invalid');
  }
  const children = (parent, name) => [...parent.children].filter(node => node.localName === name && node.namespaceURI === root.namespaceURI);
  const { latLng } = await import('/ninebot-static/vendor/leaflet/leaflet-src.esm.js');
  const points = [];
  const windows = [];
  let segment = 0;
  let pairs = 0, distanceM = 0, timed = true;
  for (const track of children(root, 'trk')) {
    for (const part of children(track, 'trkseg')) {
      let previous = null, firstTime = null, segmentPoints = 0;
      for (const point of children(part, 'trkpt')) {
        if (points.length >= MAX_POINTS) throw new Error('limit');
        const location = latLng(coordinate(point, 'lat', 90), coordinate(point, 'lon', 180));
        const times = children(point, 'time');
        const at = times.length === 1 ? rideInstant(times[0].textContent.trim()) : null;
        if (previous) {
          const metres = previous.location.distanceTo(location);
          pairs++;
          distanceM += metres;
          if (at === null || previous.at === null || at < previous.at ||
              (at === previous.at && metres > 0)) timed = false;
        } else firstTime = at;
        points.push({ sequence: points.length, segment,
          latitude: location.lat, longitude: location.lng });
        previous = { location, at };
        segmentPoints++;
      }
      if (segmentPoints >= 2 && firstTime !== null && previous.at !== null) windows.push([firstTime, previous.at]);
      segment++;
    }
  }
  if (!points.length) throw new Error('invalid');
  // Separate recordings may arrive in any order. Overlapping clocks have no
  // unambiguous total elapsed time across those routes.
  windows.sort((first, second) => first[0] - second[0]);
  let elapsedMs = 0;
  for (const [index, [start, end]] of windows.entries()) {
    if (index > 0 && start < windows[index - 1][1]) timed = false;
    elapsedMs += end - start;
  }
  const reference = { distance_m: pairs ? distanceM : null, duration_s: pairs && timed ? elapsedMs / 1000 : null };
  return { key: 'standalone-gpx', kind: 'sampled_unverified', points, summary: {}, overlay: true, reference };
}
