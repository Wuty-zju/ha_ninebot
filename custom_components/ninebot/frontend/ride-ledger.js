/** Bounded, date-filtered ride receipts for a spreadsheet; one vehicle per file. */
const pageSize = 100;
const maxRows = 500;
const day = /^\d{4}-\d\d-\d\d$/;
const instant = /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)$/;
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

function csvRow(ride, start, end) {
  if (!instant.test(ride.start_time) || !instant.test(ride.end_time)) throw new Error('read_error');
  const from = Date.parse(ride.start_time), to = Date.parse(ride.end_time);
  if (!Number.isFinite(from) || !Number.isFinite(to) || to < from) throw new Error('read_error');
  const date = dayFormat.format(to);
  if (date < start || date > end) throw new Error('read_error');
  const distance = scalar(ride.distance_m), duration = scalar(ride.duration_s);
  const elapsed = (to - from) / 1000;
  const differs = ride.warnings?.includes('duration_time_difference') ||
    (duration !== '' && Math.abs(duration - elapsed) > 1);
  // Only validated ISO times, numbers and fixed words enter the file.
  return [date, ride.start_time, ride.end_time, distance === '' ? '' : distance / 1000, duration,
    elapsed, scalar(ride.energy_wh), scalar(ride.energy_intensity_wh_per_km),
    duration === '' ? 'duration_unreported' : differs ? 'duration_differs' : 'consistent'].join(',');
}

/** Each page rechecks scalar access on the server and carries the same vehicle catalog version. */
export async function readRideLedger({ device, start, end, read, current }) {
  if (!device || !ledgerRange(start, end)) throw new Error('ledger_scope');
  const args = { device_id: device, start_date: start, end_date: end, date_basis: 'end', sort: 'desc', limit: pageSize };
  const lines = [], rides = new Set(), cursors = new Set();
  let version, cursor;
  do {
    if (!current()) throw new Error('denied');
    const page = await read(cursor ? { ...args, cursor } : args);
    if (!current()) throw new Error('denied');
    if (page?.source_mode !== 'ride_archive' || page.sort !== 'desc' || page.date_basis !== 'end' ||
        page.range?.time_zone !== 'Asia/Shanghai' || page.range.start_date !== start || page.range.end_date !== end ||
        typeof page.selection_version !== 'string' || !/^[a-f0-9]{32}:\d{1,20}$/.test(page.selection_version) ||
        (version !== undefined && version !== page.selection_version) ||
        !Array.isArray(page.rides) || page.rides.length > pageSize) throw new Error('read_error');
    version = page.selection_version;
    for (const ride of page.rides) {
      if (typeof ride?.ride_id !== 'string' || !ride.ride_id || rides.has(ride.ride_id)) throw new Error('read_error');
      rides.add(ride.ride_id);
      lines.push(csvRow(ride, start, end));
    }
    cursor = page.next_cursor;
    if (cursor != null) {
      if (typeof cursor !== 'string' || !cursor || cursors.has(cursor)) throw new Error('read_error');
      cursors.add(cursor);
      if (lines.length >= maxRows || cursors.size >= maxRows / pageSize) throw new Error('ledger_limit');
    }
    if (lines.length > maxRows) throw new Error('ledger_limit');
  } while (cursor);
  return { count: lines.length, file: new Blob(['\uFEFF', [columns.join(','), ...lines].join('\r\n'), '\r\n'],
    { type: 'text/csv;charset=utf-8' }) };
}
