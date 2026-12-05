/** Presentation only: keep archived seconds and numeric HA units unchanged. */
export function formatRideDuration(seconds, hours = null, locale = 'en') {
  const valid = value => typeof value === 'number' && Number.isFinite(value) && value >= 0;
  const total = valid(seconds) ? Math.round(seconds) : valid(hours) ? Math.round(hours * 3600) : null;
  if (total === null || !Number.isSafeInteger(total)) return '—';
  const parts = [['hour', Math.floor(total / 3600)], ['minute', Math.floor(total % 3600 / 60)], ['second', total % 60]];
  const selected = total === 0 ? [['second', 0]] : parts.filter(([, value]) => value > 0);
  return selected.map(([unit, value]) => new Intl.NumberFormat(locale, {
    style: 'unit', unit, unitDisplay: 'short', maximumFractionDigits: 0,
  }).format(value)).join(' ');
}

export function formatRideInterval(start, end, locale = 'en', timeZone = 'Asia/Shanghai') {
  const parsed = value => typeof value === 'string' && Number.isFinite(Date.parse(value)) ? new Date(value) : null;
  const first = parsed(start), last = parsed(end);
  if (!first && !last || first && last && last < first) return '—';
  const full = new Intl.DateTimeFormat(locale, { timeZone, dateStyle: 'medium', timeStyle: 'medium' });
  const day = new Intl.DateTimeFormat('en-CA', { timeZone, year: 'numeric', month: '2-digit', day: '2-digit' });
  const sameDay = first && last && day.format(first) === day.format(last);
  const finish = sameDay ? new Intl.DateTimeFormat(locale, { timeZone, timeStyle: 'medium' }) : full;
  return `${first ? full.format(first) : '—'} – ${last ? finish.format(last) : '—'}`;
}


/** The focused slider already identifies the current ride. Each additional sample belongs to a comparison ride. */
export function formatSamplePosition({ index, count, point }, peers, labels) {
  if (!point) return '';
  const position = labels.sample_position.replace('{n}', index + 1).replace('{total}', count);
  const parts = [position, `${labels.point_sequence} ${point.sequence}`];
  for (const peer of peers) {
    parts.push(labels.comparison_ride.replace('{n}', peer.slot + 1), `${labels.point_sequence} ${peer.point.sequence}`);
  }
  return parts.join(' · ');
}

/** Use native registry context on recent HA; preserve the legacy display name. */
export function formatEntityLabel(hass, state, fallback = '') {
  if (!state) return fallback;
  if (typeof hass?.formatEntityName === 'function') {
    const name = hass.formatEntityName(state, [{ type: 'device' }, { type: 'entity' }]);
    if (typeof name === 'string' && name) return name;
  }
  return state.attributes?.friendly_name ?? state.entity_id ?? fallback;
}

/** Fourth cloud trail column; its physical meaning and unit are unverified. */
export function formatTrackAuxiliary(point, labels) {
  const value = point?.distance_delta_raw;
  return Number.isFinite(value) ? `${labels.track_auxiliary} ${value}` : '';
}

export function rideInstant(value) {
  // Offsets belong to the ride. A browser-local interpretation would change the business day.
  const parts = typeof value === 'string' &&
    /^(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)$/.exec(value);
  if (!parts) return null;
  const [, year, month, day, hour, minute, second] = parts.map(Number);
  const parsed = Date.parse(value);
  if (!Number.isFinite(parsed) || month < 1 || month > 12 || day < 1 ||
      day > new Date(Date.UTC(year, month, 0)).getUTCDate() || hour > 23 || minute > 59 || second > 59) return null;
  return parsed;
}

export function durationDiffers(ride, elapsed) {
  return ride.warnings?.includes('duration_time_difference') === true ||
    (Number.isFinite(ride.duration_s) && Math.abs(ride.duration_s - elapsed) > 1);
}
