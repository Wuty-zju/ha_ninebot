/** Selected archived intervals as RFC 5545 events. All formatting happens on this device. */
import { postcardMetrics } from './ride-collection-postcard.js';
import { durationDiffers, formatRideDuration, rideInstant } from './trip-format.js';

const encoder = new TextEncoder();

function utc(seconds) {
  return new Date(seconds * 1000).toISOString().slice(0, 19).replace(/[-:]/g, '') + 'Z';
}

function textValue(value) {
  return value.replaceAll('\\', '\\\\').replace(/\r\n?|\n/g, '\\n').replace(/[,;]/g, char => '\\' + char);
}

function fold(line) {
  // RFC 5545 counts octets, including the leading space on a continuation line.
  let text = '', length = 0;
  for (const char of line) {
    const size = encoder.encode(char).length;
    if (length + size > 75) {
      text += '\r\n ';
      length = 1;
    }
    text += char;
    length += size;
  }
  return text;
}

/** Keep the original IDs for files from the browser's ride collection. */
export function makeRideCalendar(rides, scope, locale, labels, now = new Date()) {
  return calendarFile(rides, locale, labels, now,
    ride => JSON.stringify([scope, ride.device_id, ride.ride_id]), async key => {
      const input = encoder.encode(JSON.stringify(['ninebot-calendar-v1', location.origin, key]));
      const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', input));
      return Array.from(digest, byte => byte.toString(16).padStart(2, '0')).join('') + '@ninebot.invalid';
    });
}

/** Date exports receive opaque event IDs from the authorized account archive. */
export function makeArchiveCalendar(events, locale, labels, now = new Date()) {
  return calendarFile(events, locale, labels, now, event => {
    if (!/^[0-9a-f]{64}@ninebot\.invalid$/.test(event.calendar_uid)) throw new Error('read_error');
    return event.calendar_uid;
  }, uid => uid);
}

async function calendarFile(rides, locale, labels, now, rideKey, eventUid) {
  const intervals = new Map();
  for (const ride of rides) {
    const key = rideKey(ride);
    if (ride.warnings?.includes('conflicting_time_representations')) {
      intervals.set(key, { conflicting: true });
      continue;
    }
    const from = rideInstant(ride.start_time), to = rideInstant(ride.end_time);
    if (from === null || to === null) continue;
    const start = Math.floor(from / 1000), end = Math.floor(to / 1000);
    if (end <= start) continue;
    const previous = intervals.get(key);
    if (!previous) intervals.set(key, { ride, start, end, conflicting: false });
    else if (start !== previous.start || end !== previous.end) previous.conflicting = true;
  }
  const title = locale === 'zh-Hans' ? '骑行行程' : 'Bike ride';
  const unknown = locale === 'zh-Hans' ? '未知' : 'Unknown';
  const lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Ninebot for Home Assistant//Ride Calendar//EN', 'CALSCALE:GREGORIAN'];
  const stamp = utc(Math.floor(now.getTime() / 1000));
  let count = 0;
  for (const [key, { ride, start, end, conflicting }] of intervals) {
    if (conflicting) continue;
    const uid = await eventUid(key);
    const elapsed = end - start;
    const split = !Number.isFinite(ride.duration_s) || durationDiffers(ride, elapsed);
    const reported = locale === 'zh-Hans' ? '上报骑行时长' : 'Reported ride duration';
    const between = locale === 'zh-Hans' ? '起止间隔' : 'Time between start and end';
    const metrics = postcardMetrics([ride], locale, split ? { ...labels, duration: reported } : labels);
    if (split) metrics.push([between, formatRideDuration(elapsed, null, locale)]);
    const facts = metrics.map(([label, value]) => label + ' ' + (value === '—' ? unknown : value)).join('\n');
    lines.push('BEGIN:VEVENT', 'UID:' + uid, 'DTSTAMP:' + stamp,
      'DTSTART:' + utc(start), 'DTEND:' + utc(end), 'SUMMARY:' + title, 'DESCRIPTION:' + textValue(facts),
      'CLASS:PRIVATE', 'TRANSP:TRANSPARENT', 'END:VEVENT');
    count++;
  }
  lines.push('END:VCALENDAR');
  const file = count ? new Blob([lines.map(fold).join('\r\n') + '\r\n'], { type: 'text/calendar;charset=utf-8' }) : null;
  return { file, count };
}
