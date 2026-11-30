import { commuteTradeoffs, compareRates, rideEnergyRate, rideInsights } from './history-selection.js';
import { onRouteTap } from './route-map.js';
import { businessDates, recentDates } from './trip-browser.js';
import { formatRideDuration, formatRideInterval } from './trip-format.js';

const COPY = {
  en: {
    title: 'Your last four weeks', coverage: '{known} of {total} rides plotted',
    duration: 'Duration (min)', energy: 'Average consumption (Wh/km)',
    hint: 'Shorter rides are on the left. Lower energy use per kilometre is at the bottom.',
    choices: 'Choose a ride at this point', all: 'Rides on the chart',
    shortest: 'Shortest ride', lowest: 'Lowest Wh/km',
    tradeoffs: 'Time and energy together', tradeoffHint: 'Among {known} of {total} rides with usable measurements, these have no alternative that improves one measure and matches or improves the other.',
    missing: 'Energy not recorded', other: 'Missing reliable duration or usable distance',
    undated: 'Saved rides without a start date: {n}', overlap: '{n} rides at this point',
  },
  'zh-Hans': {
    title: '最近四周的通勤', coverage: '期间共 {total} 趟，{known} 趟可对比',
    duration: '行程时长（分钟）', energy: '平均能耗（Wh/km）',
    hint: '越靠左，用时越短。越靠下，每公里越省电。',
    choices: '选择此处的行程', all: '图中行程',
    shortest: '用时最短', lowest: '平均能耗最低',
    tradeoffs: '兼顾用时和能耗', tradeoffHint: '共 {total} 趟，其中 {known} 趟可比较。对每一条入选行程，其他车次若想更快或更省电，都要在另一项上作出取舍。',
    missing: '缺少耗电量的行程', other: '缺少可靠时长或有效里程的行程',
    undated: '另有 {n} 趟收藏缺少出发日期', overlap: '此处有 {n} 趟行程',
  },
};

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (className) element.className = className;
  return element;
}

function chartButton(text, activate, className) {
  const button = node('button', text, className);
  button.type = 'button';
  button.addEventListener('click', activate);
  onRouteTap(button, activate);
  return button;
}

// A half-scale tick and a readable upper bound, including when every ride used zero Wh.
function axisMax(values) {
  const max = Math.max(...values);
  if (!max) return 1;
  const magnitude = 10 ** Math.floor(Math.log10(max));
  return [1, 2, 5, 10].find(step => step * magnitude >= max) * magnitude;
}

/** Only summaries already read under the current account enter this projection. */
export function showCommutes(root, rides, locale, replay) {
  const copy = COPY[locale], [start, end] = recentDates(28);
  const number = new Intl.NumberFormat(locale, { maximumFractionDigits: 1 });
  const rows = [], points = [], missing = [], other = [];
  let undated = 0;
  for (const ride of rides) {
    const time = typeof ride.start_time === 'string' ? Date.parse(ride.start_time) : NaN;
    if (!Number.isFinite(time)) { undated++; continue; }
    const day = businessDates(new Date(time))[1];
    if (day >= start && day <= end) rows.push({ ride, time });
  }
  rows.sort((a, b) => b.time - a.time);
  const choices = node('div');
  choices.id = 'commute-choices';
  function select(row) {
    choices.hidden = true;
    choices.replaceChildren();
    replay(row.ride);
  }
  function rideButton(row) {
    return chartButton(row.label, () => select(row), 'commute-ride');
  }
  rows.forEach((row, i) => {
    const { ride } = row;
    const stats = rideInsights([ride]);
    row.n = i + 1;
    const duration = ride.warnings?.includes('duration_time_difference') ? null : stats.duration.value;
    row.minutes = duration === null ? null : duration / 60;
    row.rate = rideEnergyRate(ride);
    row.intensity = stats.energy_intensity.value;
    row.label = [`#${row.n} · ${ride.vehicle_label}`, formatRideInterval(ride.start_time, ride.end_time, locale),
      formatRideDuration(duration, null, locale),
      row.intensity === null ? null : `${number.format(row.intensity)} Wh/km`].filter(Boolean).join(' · ');
    if (stats.energy.value === null) missing.push(row);
    else if (row.minutes === null || row.intensity === null) other.push(row);
    else points.push(row);
  });

  const title = node('h3', copy.title), coverage = node('p',
    copy.coverage.replace('{known}', points.length).replace('{total}', rows.length), 'commute-coverage');
  const range = node('p', `${start} – ${end}`, 'collection-note');
  root.replaceChildren(title, range, coverage);
  root.hidden = false;
  const highlights = node('div', undefined, 'commute-highlights');
  for (const [key, label] of [['minutes', copy.shortest], ['intensity', copy.lowest]]) {
    const known = rows.filter(row => row[key] !== null);
    if (!known.length) continue;
    const compare = key === 'minutes' ? (a, b) => a.minutes - b.minutes : (a, b) => compareRates(a.rate, b.rate);
    const best = known.reduce((a, b) => compare(a, b) <= 0 ? a : b);
    const display = key === 'minutes' ? formatRideDuration(best.minutes * 60, null, locale) : `${number.format(best.intensity)} Wh/km`;
    const detail = node('details', undefined, 'commute-list');
    detail.append(node('summary', label + ' · ' + display), ...known.filter(row => compare(row, best) === 0).map(rideButton));
    highlights.append(detail);
  }
  if (highlights.childElementCount) root.append(highlights);
  const tradeoffs = commuteTradeoffs(rows.map(row => row.ride));
  if (tradeoffs.choices.length) {
    const detail = node('details', undefined, 'commute-list');
    detail.id = 'commute-tradeoffs';
    detail.append(node('summary', `${copy.tradeoffs} (${tradeoffs.choices.length})`),
      node('p', copy.tradeoffHint.replace('{known}', tradeoffs.eligible.length).replace('{total}', rows.length), 'collection-note'),
      ...tradeoffs.choices.map(position => rideButton(rows[position - 1])));
    root.append(detail);
  }
  if (points.length) {
    const maxX = axisMax(points.map(row => row.minutes)), maxY = axisMax(points.map(row => row.intensity));
    const plane = node('div', undefined, 'commute-plane');
    const xTicks = node('div', undefined, 'commute-x-ticks'), yTicks = node('div', undefined, 'commute-y-ticks');
    for (const ratio of [0, .5, 1]) {
      xTicks.append(node('span', number.format(maxX * ratio)));
      yTicks.prepend(node('span', number.format(maxY * ratio)));
    }
    const plot = node('div', undefined, 'commute-plot');
    plot.append(yTicks, plane, xTicks);
    root.append(node('p', copy.energy, 'commute-axis'), plot, node('p', copy.duration, 'commute-axis commute-x'),
      node('p', copy.hint, 'collection-note'));
    choices.hidden = true;
    root.append(choices);
    const groups = new Map();
    for (const row of points) {
      const position = `${row.minutes}/${row.rate.energy}/${row.rate.distance}`;
      if (!groups.has(position)) groups.set(position, []);
      groups.get(position).push(row);
    }
    const markers = [];
    for (const group of groups.values()) {
      const [first] = group;
      const label = group.length > 1 ? copy.overlap.replace('{n}', group.length) : first.label;
      const marker = chartButton(group.length > 1 ? `×${group.length}` : String(first.n), () => {
        // Hit targets can also overlap after a narrow viewport scales distinct points.
        const rect = marker.getBoundingClientRect();
        const nearby = markers.filter(({ button }) => {
          const other = button.getBoundingClientRect();
          return other.left < rect.right && other.right > rect.left && other.top < rect.bottom && other.bottom > rect.top;
        }).flatMap(item => item.group).sort((a, b) => a.n - b.n);
        if (nearby.length === 1) { select(first); return; }
        choices.hidden = false;
        choices.replaceChildren(node('h4', copy.choices), ...nearby.map(rideButton));
        choices.querySelector('button')?.focus();
      }, 'commute-point');
      marker.title = label;
      marker.setAttribute('aria-label', label);
      marker.style.left = `${first.minutes / maxX * 100}%`;
      marker.style.bottom = `${first.intensity / maxY * 100}%`;
      markers.push({ button: marker, group });
      plane.append(marker);
    }
    const list = node('details', undefined, 'commute-list'), summary = node('summary', `${copy.all} (${points.length})`);
    list.append(summary, ...points.map(rideButton));
    root.append(list);
  }
  for (const [group, id, label] of [[missing, 'commute-missing-energy', copy.missing],
    [other, 'commute-missing-metrics', copy.other]]) {
    if (!group.length) continue;
    const section = node('div', undefined, 'commute-list');
    section.id = id;
    section.append(node('h4', `${label} (${group.length})`), ...group.map(rideButton));
    root.append(section);
  }
  if (undated) root.append(node('p', copy.undated.replace('{n}', undated), 'collection-note'));
}
