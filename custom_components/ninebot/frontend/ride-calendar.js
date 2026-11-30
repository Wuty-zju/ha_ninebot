/** Selected archived intervals as RFC 5545 events. All formatting happens on this device. */
import { postcardMetrics } from './ride-collection-postcard.js';

const encoder = new TextEncoder();

function instant(value) {
  // Archive timestamps carry an offset. Calendar clients must never apply the browser timezone here.
  const parts = typeof value === 'string' &&
    /^(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)$/.exec(value);
  if (!parts) return null;
  const [, year, month, day, hour, minute, second] = parts.map(Number);
  const parsed = Date.parse(value);
  if (!Number.isFinite(parsed) || month < 1 || month > 12 || day < 1 ||
      day > new Date(Date.UTC(year, month, 0)).getUTCDate() || hour > 23 || minute > 59 || second > 59) return null;
  return Math.floor(parsed / 1000);
}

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

export async function makeRideCalendar(rides, scope, locale, labels, now = new Date()) {
  const intervals = new Map();
  for (const ride of rides) {
    const key = JSON.stringify([scope, ride.device_id, ride.ride_id]);
    if (ride.warnings?.includes('conflicting_time_representations')) {
      intervals.set(key, { conflicting: true });
      continue;
    }
    const start = instant(ride.start_time), end = instant(ride.end_time);
    if (start === null || end === null || end <= start) continue;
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
    // A month, timestamp or label may be corrected. The same authorized ride keeps its opaque UID.
    const input = encoder.encode(JSON.stringify(['ninebot-calendar-v1', location.origin, key]));
    const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', input));
    const uid = Array.from(digest, byte => byte.toString(16).padStart(2, '0')).join('');
    const facts = postcardMetrics([ride], locale, labels)
      .map(([label, value]) => label + ' ' + (value === '—' ? unknown : value)).join('\n');
    lines.push('BEGIN:VEVENT', 'UID:' + uid + '@ninebot.invalid', 'DTSTAMP:' + stamp,
      'DTSTART:' + utc(start), 'DTEND:' + utc(end), 'SUMMARY:' + title, 'DESCRIPTION:' + textValue(facts),
      'CLASS:PRIVATE', 'TRANSP:TRANSPARENT', 'END:VEVENT');
    count++;
  }
  lines.push('END:VCALENDAR');
  const file = count ? new Blob([lines.map(fold).join('\r\n') + '\r\n'], { type: 'text/calendar;charset=utf-8' }) : null;
  return { file, count };
}
