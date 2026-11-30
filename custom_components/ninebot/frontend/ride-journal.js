/** A printable record of selected scalar readings, built entirely in the browser. */
import { rideInsights } from './history-selection.js';
import { postcardMetrics } from './ride-collection-postcard.js';
import { businessDates } from './trip-browser.js';

const COPY = {
  en: {
    title: 'Ride journal', entries: 'Selected rides', entry: 'Ride', day: 'Departure date',
    totals: 'Collection totals', metric: 'Measurement', value: 'Total', coverage: 'Rides with data',
    unknown: 'Unknown', dates: 'Departure dates use Asia/Shanghai.',
  },
  'zh-Hans': {
    title: '骑行记录', entries: '所选行程', entry: '行程', day: '出发日期',
    totals: '所选行程合计', metric: '指标', value: '总量', coverage: '有读数的车次',
    unknown: '未知', dates: '出发日期按上海时区显示。',
  },
};

const STYLE = `
:root{color-scheme:light dark;font:100%/1.5 system-ui,sans-serif}
body{margin:0 auto;max-width:52rem;padding:clamp(.8rem,4vw,2.4rem);color:#172b25;background:#fafbf8}
h1{margin:0 0 .35em;font-size:clamp(1.8rem,5vw,2.7rem);letter-spacing:-.035em}
p{margin:0;color:#475d53}
table{width:100%;border-collapse:collapse;margin-block:1.5rem;font-variant-numeric:tabular-nums}
caption{text-align:start;font-size:1.18rem;font-weight:650;margin-bottom:.45rem}
th,td{text-align:start;padding:.55rem .3rem;border-block-end:1px solid #bac8bf;overflow-wrap:anywhere}
thead th{font-weight:600;color:#43594f}tbody th{font-weight:500}
@media(prefers-color-scheme:dark){body{color:#e9f1ec;background:#14201b}p,thead th{color:#b1c7b9}th,td{border-color:#4b6155}}
@media print{:root{color-scheme:light}body{background:white;color:black;padding:0}p,thead th{color:#333}tr{break-inside:avoid}}
`;

function departureDate(time, unknown) {
  if (typeof time !== 'string' || !/T.*(?:Z|[+-]\d{2}:\d{2})$/i.test(time) ||
      !Number.isFinite(Date.parse(time))) return unknown;
  return businessDates(new Date(time))[1];
}

export function makeRideJournal(rides, locale, labels, includeDates) {
  const copy = COPY[locale];
  const doc = document.implementation.createHTMLDocument(copy.title);
  doc.documentElement.lang = locale;
  const make = (tag, text) => {
    const element = doc.createElement(tag);
    if (text !== undefined) element.textContent = text;
    return element;
  };
  const meta = (key, value, content) => {
    const node = make('meta');
    node.setAttribute(key, value);
    if (content) node.content = content;
    return node;
  };
  doc.head.prepend(meta('charset', 'utf-8'),
    meta('http-equiv', 'Content-Security-Policy', "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"),
    meta('name', 'viewport', 'width=device-width, initial-scale=1'));
  doc.head.append(make('style', STYLE));
  const main = make('main');
  doc.body.append(main);
  main.append(make('h1', copy.title));
  if (includeDates) main.append(make('p', copy.dates));

  function table(title, headers) {
    const node = make('table');
    node.createCaption().textContent = title;
    const heading = node.createTHead().insertRow();
    for (const label of headers) {
      const cell = make('th', label);
      cell.scope = 'col';
      heading.append(cell);
    }
    main.append(node);
    return node.createTBody();
  }
  function addRow(body, label, cells) {
    const row = body.insertRow(), name = make('th', label);
    name.scope = 'row';
    row.append(name);
    for (const value of cells) row.insertCell().textContent = value === '—' ? copy.unknown : value;
  }
  const keys = ['distance', 'duration', 'energy'];
  const rows = table(copy.entries, [copy.entry, ...(includeDates ? [copy.day] : []), ...keys.map(k => labels[k])]);
  for (const [index, ride] of rides.entries()) {
    const start = ride.warnings?.includes('conflicting_time_representations') ? null : ride.start_time;
    addRow(rows, String(index + 1), [
      ...(includeDates ? [departureDate(start, copy.unknown)] : []),
      ...postcardMetrics([ride], locale, labels).map(([, value]) => value),
    ]);
  }
  const summary = table(copy.totals, [copy.metric, copy.value, copy.coverage]);
  const stats = rideInsights(rides);
  const totals = postcardMetrics(rides, locale, labels, stats);
  for (const [index, [label, value]] of totals.entries()) {
    addRow(summary, label, [value, `${stats[keys[index]].count}/${rides.length}`]);
  }
  return new Blob(['<!doctype html>\n', doc.documentElement.outerHTML], { type: 'text/html;charset=utf-8' });
}
