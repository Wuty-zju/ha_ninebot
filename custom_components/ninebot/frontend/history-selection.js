/** One bounded, in-memory selection and sample cursor for saved rides. */
import { safeRide } from './trip-browser.js';
import { trackKey } from './local-tracks.js';

export const MAX_SELECTED_ROUTES = 5;

// The response follows request order. Geometry is requested only by explicit export.
export async function readSelectedRides(hass, routes, includeTrack) {
  const result = await hass.callWS({
    type: 'ninebot/history/export_selection', include_track: includeTrack,
    rides: routes.map(({ ride: { device_id, ride_id, query_month } }) => ({ device_id, ride_id, query_month })),
  });
  if (!Array.isArray(result?.rides) || result.rides.length !== routes.length) throw new Error('invalid_selection');
  return result.rides;
}

const finiteAmount = value => Number.isFinite(value) && value >= 0 ? value : null;

function total(values) {
  return finiteAmount(values.reduce((sum, value) => sum + value, 0));
}

/** Compare complete recorded scalars, independent of geometry and playback state. */
export function rideInsights(rides) {
  const rows = rides.map(ride => ({
    distance: finiteAmount(ride.distance_m),
    duration: finiteAmount(ride.duration_s ?? (Number.isFinite(ride.duration_h) ? ride.duration_h * 3600 : null)),
    energy: finiteAmount(ride.energy_wh),
    durationConflict: ride.warnings?.includes('duration_time_difference'),
  }));

  function sum(key, precision = 0) {
    const values = rows.map(row => row[key]).filter(value => value !== null);
    return { value: values.length && values.length === rows.length ? total(values) : null,
      count: values.length, precision };
  }

  function ratio(numerator, denominator, usable, scale) {
    const paired = rows.filter(usable);
    let value = null;
    if (paired.length && paired.length === rows.length) {
      const top = total(paired.map(row => row[numerator]));
      const bottom = total(paired.map(row => row[denominator]));
      if (top !== null && bottom > 0) value = finiteAmount(top / bottom * scale);
    }
    return { value, count: paired.length, precision: 1 };
  }

  return {
    distance: sum('distance', Math.max(0, ...rides.map(ride => ride.precision?.mileages ?? 0))),
    duration: sum('duration'),
    energy: sum('energy', Math.max(0, ...rides.map(ride => ride.precision?.ec ?? 0))),
    energy_intensity: ratio('energy', 'distance', row => row.energy !== null && row.distance > 0, 1000),
    average_speed: ratio('distance', 'duration',
      row => row.distance !== null && row.duration > 0 && !row.durationConflict, 3.6),
  };
}

/** Compare one reference with the other legs, retaining only supported differences. */
export function compareRideTotals(rows, reference) {
  const plan = rideInsights([rows[reference]]);
  const others = rows.filter((_, index) => index !== reference);
  const actual = rideInsights(others);
  const reported = others.map(ride => finiteAmount(ride.energy_wh)).filter(value => value !== null);
  const partialWh = reported.length && reported.length < others.length ? total(reported) : null;
  return ['distance', 'duration', 'energy'].map(key => {
    const before = plan[key].value, after = actual[key].value;
    return { key, before, after, partial: key === 'energy' ? partialWh : null, count: actual[key].count,
      delta: before == null || after == null ? null : after - before };
  });
}

// Keep decimal readings as fractions while comparing. Equivalent Wh/km can round
// to adjacent binary floats even when one ride is exactly three times as long.
function decimalFraction(value) {
  const [mantissa, exponent = '0'] = String(value).split('e');
  const [whole, decimal = ''] = mantissa.split('.');
  const digits = BigInt(whole + decimal), power = Number(exponent) - decimal.length;
  return power >= 0 ? [digits * 10n ** BigInt(power), 1n] : [digits, 10n ** BigInt(-power)];
}

export function compareRates(a, b) {
  const difference = a.energy * b.distance - b.energy * a.distance;
  return difference === 0n ? 0 : difference < 0n ? -1 : 1;
}

/** Canonical Wh per metre from the reported decimal measurements. */
export function rideEnergyRate(ride) {
  const distance = finiteAmount(ride.distance_m), energy = finiteAmount(ride.energy_wh);
  if (!(distance > 0) || energy === null) return null;
  const [wh, whScale] = decimalFraction(energy);
  let [metres, metreScale] = decimalFraction(distance);
  const digits = ride.precision?.mileages;
  if (Number.isInteger(digits) && digits >= 0 && digits <= 12) {
    const km = Number((distance / 1000).toFixed(digits));
    if (Math.abs(km * 1000 - distance) <= distance * 1e-15) {
      [metres, metreScale] = decimalFraction(km);
      metres *= 1000n;
    }
  }
  const numerator = wh * metreScale, denominator = metres * whScale;
  let a = numerator, b = denominator;
  while (b) [a, b] = [b, a % b];
  return { energy: numerator / a, distance: denominator / a };
}

/** Keep the original positions of rides unbeaten on both duration and Wh per metre. */
export function commuteTradeoffs(rides) {
  const measured = [];
  for (const [index, ride] of rides.entries()) {
    const duration = finiteAmount(ride.duration_s ?? (Number.isFinite(ride.duration_h) ? ride.duration_h * 3600 : null));
    const rate = rideEnergyRate(ride);
    if (duration === null || !rate || ride.warnings?.includes('duration_time_difference')) continue;
    measured.push({ position: index + 1, duration, ...rate });
  }
  const eligible = measured.map(row => row.position);
  measured.sort((a, b) => a.duration - b.duration || compareRates(a, b));
  const choices = new Set();
  let bestAtShorterTime = null;
  for (let begin = 0; begin < measured.length;) {
    const first = measured[begin];
    const improves = !bestAtShorterTime || compareRates(first, bestAtShorterTime) < 0;
    let end = begin;
    while (end < measured.length && measured[end].duration === first.duration) {
      if (improves && compareRates(measured[end], first) === 0) choices.add(measured[end].position);
      end++;
    }
    if (improves) bestAtShorterTime = first;
    begin = end;
  }
  return { eligible, choices: eligible.filter(position => choices.has(position)) };
}

export class HistorySelection {
  #index = 0;

  constructor(changed = () => {}, allowOfflineFile = false) {
    this.allowOfflineFile = allowOfflineFile;
    this.changed = changed;
    this.selected = new Map();
    this.slots = new Map();
    this.primary = null;
  }
  clear() {
    this.selected.clear();
    this.slots.clear();
    this.#focus(null);
    this.changed();
  }
  select(ride, compare = false) {
    const offline = this.allowOfflineFile && ride?.query_month === 'offline' &&
      /^file-vehicle-[1-5]$/.test(ride.device_id) && /^file-ride-[1-5]$/.test(ride.ride_id);
    if (typeof ride?.ride_id !== 'string' || !ride.ride_id || (!offline && !/^20\d{4}$/.test(ride.query_month)) ||
        typeof ride.device_id !== 'string' || !ride.device_id.trim()) return false;
    const key = trackKey(ride.device_id, ride);
    if (!this.selected.has(key)) {
      if (compare && this.selected.size >= MAX_SELECTED_ROUTES) return false;
      if (!compare) {
        this.selected.clear();
        this.slots.clear();
      }
      const occupied = new Set(this.slots.values());
      const slot = offline ? Number(ride.ride_id.at(-1)) - 1 : Array.from({ length: MAX_SELECTED_ROUTES }, (_, index) => index)
        .find(index => !occupied.has(index));
      this.slots.set(key, slot);
      this.selected.set(key, null);
    }
    this.update(ride);
    this.#focus(key);
    this.changed();
    return true;
  }
  update(ride) {
    const key = trackKey(ride.device_id, ride);
    if (!this.selected.has(key)) return;
    this.selected.set(key, { ...safeRide(ride), device_id: ride.device_id,
      vehicle_label: String(ride.vehicle_label ?? ride.device_id).slice(0, 128) });
  }
  activate(key, tracks) {
    if (this.selected.has(key) && this.primary !== key) {
      const ordinal = tracks ? this.position(tracks).index : 0;
      this.#focus(key);
      if (tracks) this.#index = this.#position(tracks, ordinal).index;
      this.changed();
    }
  }
  retainPrimary() {
    if (this.selected.size < 2) return;
    for (const key of this.selected.keys()) {
      if (key !== this.primary) {
        this.selected.delete(key);
        this.slots.delete(key);
      }
    }
    this.changed();
  }
  remove(key) {
    if (!this.selected.delete(key)) return;
    this.slots.delete(key);
    if (this.primary === key) this.#focus(this.selected.keys().next().value ?? null);
    this.changed();
  }

  #focus(key) {
    if (this.primary !== key) this.#index = 0;
    this.primary = key;
  }

  #position(tracks, index) {
    const track = tracks?.get(this.primary);
    const count = track?.kind === 'sampled_unverified' && track.points.length > 1 ? track.points.length : 0;
    const bounded = Math.max(0, Math.min(index, count - 1));
    return { index: bounded, count, point: count ? track.points[bounded] : null };
  }

  /** tracks is the authorized geometry cache keyed by trackKey(). Read point.sequence for the source index. */
  position(tracks) {
    return this.#position(tracks, this.#index);
  }

  /** Compare the Nth saved sample. A short or endpoint-only ride has no peer at that position. */
  replayPeers(tracks) {
    const { index, count } = this.position(tracks);
    if (!count) return [];
    const peers = [];
    for (const [key, slot] of this.slots) {
      const track = tracks.get(key);
      if (key !== this.primary && track?.kind === 'sampled_unverified' &&
          track.points.length > 1 && index < track.points.length) {
        peers.push({ slot, point: track.points[index] });
      }
    }
    return peers;
  }

  /** Move to a zero-based saved-point index and return the clamped replay position. */
  seek(index, tracks) {
    const position = this.#position(tracks, Number.isFinite(index) ? Math.trunc(index) : this.#index);
    this.#index = position.index;
    return position;
  }

  /** Read-only projection for views. The owner must clear the selection and tracks when the scope expires. */
  snapshot(tracks) {
    const routes = [...this.selected].map(([key, ride]) =>
      ({ key, slot: this.slots.get(key), ride, track: tracks?.get(key) ?? null }));
    const current = this.selected.get(this.primary);
    return {
      primaryKey: this.primary,
      routes,
      replay: this.position(tracks),
      statistics: {
        current: rideInsights(current ? [current] : []),
        selected: rideInsights(routes.map(({ ride }) => ride)),
      },
    };
  }
}
