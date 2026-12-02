/** Local, date-filtered exports for one vehicle. */
import { makeArchiveCalendar } from './ride-calendar.js';
import { durationDiffers, rideInstant } from './trip-format.js';

const pageSize = 100;
const maxRows = 500;
const day = /^\d{4}-\d\d-\d\d$/;
const dayFormat = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' });
const columns = ['business_date', 'start_time', 'end_time', 'distance_km', 'reported_duration_s',
  'elapsed_s', 'energy_wh', 'average_wh_per_km', 'time_quality'];

function dateValue(value) {
  if (typeof value !== 'string' || !day.test(value)) return NaN;
  const ms = Date.parse(value + 'T00:00:00Z');
  return Number.isFinite(ms) && new Date(ms).toISOString().slice(0, 10) === value ? ms : NaN;
}

export function ledgerRange(start, end) {
  const days = (dateValue(end) - dateValue(start)) / 86400000 + 1;
  return days >= 1 && days <= 31;
}

function scalar(value) {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0 ? value : '';
}

function rideInterval(ride, start, end) {
  const from = rideInstant(ride.start_time), to = rideInstant(ride.end_time);
  if (from === null || to === null || to < from) throw new Error('read_error');
  const date = dayFormat.format(to);
  if (date < start || date > end) throw new Error('read_error');
  return { date, elapsed: (to - from) / 1000 };
}

function csvRow(ride, { date, elapsed }) {
  const distance = scalar(ride.distance_m), duration = scalar(ride.duration_s);
  const differs = durationDiffers(ride, elapsed);
  // Only validated ISO times, numbers and fixed words enter the file.
  return [date, ride.start_time, ride.end_time, distance === '' ? '' : distance / 1000, duration,
    elapsed, scalar(ride.energy_wh), scalar(ride.energy_intensity_wh_per_km),
    duration === '' ? 'duration_unreported' : differs ? 'duration_differs' : 'consistent'].join(',');
}

function completeCalendarPage(page, end, firstPage) {
  if (!page.coverage?.all_observed_lists_complete || page.coverage.skipped_conflicting_times_this_page > 0)
    return false;
  if (firstPage && page.coverage.has_unplaced_endings !== false) return false;
  const months = page.coverage.requested_months;
  if (!Array.isArray(months) || !months.length || !Array.isArray(page.months)) return false;
  return months.every(month => {
    if (typeof month !== 'string' || !/^20\d\d(0[1-9]|1[0-2])$/.test(month)) return false;
    const receipt = page.months.find(row => row.month === month);
    const observed = rideInstant(receipt?.received_at);
    if (observed === null || receipt.observed_list_complete !== true) return false;
    const monthEnd = new Date(Date.UTC(Number(month.slice(0, 4)), Number(month.slice(4)), 0))
      .toISOString().slice(0, 10);
    return dayFormat.format(observed) > (monthEnd < end ? monthEnd : end);
  });
}

/** Each page rechecks scalar access on the server and carries the same vehicle catalog version. */
export async function readRideLedger({ device, start, end, read, current, format = 'csv', locale = 'en', labels = {} }) {
  if (!device || !ledgerRange(start, end)) throw new Error('ledger_scope');
  if (format !== 'csv' && format !== 'ics') throw new Error('ledger_scope');
  const calendar = format === 'ics';
  const args = { device_id: device, start_date: start, end_date: end, date_basis: 'end', sort: 'desc', limit: pageSize };
  if (calendar) args.projection = 'calendar_events';
  const rows = [], ids = new Set(), cursors = new Set();
  let version, cursor, partial = false;
  async function load(query) {
    if (!current()) throw new Error('denied');
    const page = await read(query);
    if (!current()) throw new Error('denied');
    if (page?.source_mode !== 'ride_archive' || page.sort !== 'desc' || page.date_basis !== 'end' ||
        page.range?.time_zone !== 'Asia/Shanghai' || page.range.start_date !== start || page.range.end_date !== end ||
        typeof page.selection_version !== 'string' || !/^[a-f0-9]{32}:\d{1,20}$/.test(page.selection_version) ||
        (version !== undefined && version !== page.selection_version)) throw new Error('read_error');
    version = page.selection_version;
    return page;
  }
  do {
    const page = await load(cursor ? { ...args, cursor } : args);
    const batch = calendar ? page.events : page.rides;
    if (!Array.isArray(batch) || batch.length > pageSize) throw new Error('read_error');
    if (calendar && !completeCalendarPage(page, end, !cursor)) partial = true;
    for (const ride of batch) {
      const id = calendar ? ride?.calendar_uid : ride?.ride_id;
      if (typeof id !== 'string' || !id || ids.has(id)) throw new Error('read_error');
      ids.add(id);
      const interval = rideInterval(ride, start, end);
      if (calendar) {
        // Legacy archives keep the number but may omit its scale. A maximum
        // display precision preserves the reading without adding trailing zeros.
        rows.push({ ...ride, precision: { mileages: 6, ec: 6, ...ride.precision } });
      } else {
        rows.push(csvRow(ride, interval));
      }
    }
    cursor = page.next_cursor;
    if (cursor != null) {
      if (typeof cursor !== 'string' || !cursor || cursors.has(cursor)) throw new Error('read_error');
      cursors.add(cursor);
      if (rows.length >= maxRows || cursors.size >= maxRows / pageSize) throw new Error('ledger_limit');
    }
    if (rows.length > maxRows) throw new Error('ledger_limit');
  } while (cursor);
  if (calendar) {
    const result = await makeArchiveCalendar(rows, locale, labels);
    // Recheck the user's current permission and catalog revision before handing off a portable file.
    if (result.file) {
      const final = await load({ ...args, limit: 1 });
      if (!completeCalendarPage(final, end, true)) partial = true;
    }
    return { ...result, partial: partial || result.count < rows.length };
  }
  return { count: rows.length, file: new Blob(['\uFEFF', [columns.join(','), ...rows].join('\r\n'), '\r\n'],
    { type: 'text/csv;charset=utf-8' }) };
}
