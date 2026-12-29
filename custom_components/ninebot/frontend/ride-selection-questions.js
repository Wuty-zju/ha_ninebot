/** Read-only follow-ups scoped to the rides shown on either HA map. */
import { MAX_SELECTED_ROUTES } from './history-selection.js';
import { trackKey } from './local-tracks.js';
import { onRouteTap } from './route-map.js';
import { formatRideDuration, formatRideInterval, rideInstant } from './trip-format.js';

const COPY = {
  zh: {
    title: '所选行程问答', ask: '问这几趟', askAgain: '重新问地图所选行程',
    mapSelection: '地图所选行程', current: '本轮行程 · 追问按以下编号', mapRoute: '地图 {n} 号',
    distance: '总里程', total: '总耗电', average: '平均能耗', unknown: '未知', coverage: '有值 {known}/{total}',
    subtotal: '能耗小计（第 {positions} 趟）', follow: '追问这组行程',
    tradeoffs: '兼顾用时和能耗', positions: '第 {n} 趟', comparable: '{known}/{total} 趟可比较',
    overlap: '行程重叠时长 · 上海时间', overlapPair: '第 {left}、{right} 趟',
    overlapDuration: '重叠 {duration}', overlapUnknown: '未知（缺少可比较的起止时间）',
    example: '这几趟时间重叠了多久？', send: '追问', map: '在地图打开本轮行程',
    busy: '正在读取已保存的行程…', ready: '本轮结果已更新。',
    invalid: '请按本轮编号提问，例如“去掉第二趟呢”。', expired: '问答权限或会话已失效，请重新提问。',
    unavailable: '无法读取所选行程，请重试。',
  },
  en: {
    title: 'Questions about selected rides', ask: 'Ask about these rides', askAgain: 'Ask again about the map selection',
    mapSelection: 'Selected map rides', current: 'Current rides · Use these numbers in follow-up questions', mapRoute: 'Map route {n}',
    distance: 'Total distance', total: 'Total energy', average: 'Average energy per distance', unknown: 'Unknown', coverage: '{known}/{total} known',
    subtotal: 'Energy subtotal (rides {positions})', follow: 'Follow up about these rides',
    tradeoffs: 'Time and energy together', positions: 'Ride positions {n}', comparable: '{known}/{total} rides comparable',
    overlap: 'Ride time overlap · Shanghai time', overlapPair: 'Rides {left} and {right}',
    overlapDuration: '{duration} of overlap', overlapUnknown: 'Unknown (ride timing unavailable)',
    example: 'How long did these rides overlap?', send: 'Send follow-up', map: 'Open these rides on the map',
    busy: 'Reading saved rides…', ready: 'Results updated.',
    invalid: 'Use the current ride numbers, for example “What if we drop the second ride?”',
    expired: 'Access or the question session has expired. Ask again.', unavailable: 'Could not read the selected rides. Try again.',
  },
};

const markup = `
  <style>
    .ride-questions { min-width: 0; margin-block-start: .65rem; padding: .7rem;
      border: 1px solid var(--replay-line, var(--line)); border-radius: .75rem; font-size: .875rem; line-height: 1.45; }
    .ride-questions h3, .ride-questions h4 { margin: 0 0 .35rem; font-size: .95rem; }
    .ride-questions p { margin-block: .35rem; }
    .ride-questions ol, .ride-questions ul { margin-block: .3rem .6rem; padding-inline-start: 1.6rem; }
    .ride-questions li { margin-block: .2rem; overflow-wrap: anywhere; }
    .ride-questions li small { display: block; }
    .ride-questions small, .ride-questions [role="status"] { color: var(--replay-muted, var(--muted)); }
    .ride-questions a { display: inline-block; padding-block: .45rem;
      color: var(--replay-accent, var(--accent)); text-underline-offset: .2em; }
    .ride-questions form { display: flex; flex-wrap: wrap; gap: .4rem; align-items: end; margin-block: .55rem; }
    .ride-questions label { display: grid; gap: .25rem; flex: 1 1 12rem; min-width: 0; }
    .ride-questions input { min-width: 0; min-height: 44px; padding: .45rem .6rem; border-radius: .5rem;
      border: 1px solid var(--replay-line, var(--line)); background: var(--replay-card, var(--surface));
      font: inherit; color: inherit; }
    .ride-questions button { touch-action: manipulation; }
    .ride-questions button[aria-disabled="true"] { opacity: .65; }
  </style>
  <h3 id="ride-question-title"></h3>
  <p data-scope></p>
  <ol></ol>
  <div data-summary hidden></div>
  <form hidden>
    <label><span></span><input type="text" maxlength="240" autocomplete="off" required></label>
    <button type="submit"></button>
  </form>
  <a hidden></a>
  <button data-ask type="button"></button>
  <p role="status"></p>`;

const usable = hass => !document.hidden && hass?.connected !== false && hass?.connection?.connected !== false &&
  hass?.user?.id && typeof hass.callWS === 'function' && typeof hass.connection?.subscribeMessage === 'function';
const stopWatch = stop => { try { Promise.resolve(stop?.()).catch(() => {}); } catch {} };
const mapUrl = value => typeof value === 'string' &&
  /^\/ninebot-archive\?view=[a-f0-9]{32}$/.test(value) ? value : null;

function orderedOverlap(overlap, count) {
  if (overlap?.basis !== 'recorded_start_end' || count < 2 || !Array.isArray(overlap.pairs) ||
      overlap.pairs.length !== count * (count - 1) / 2) return null;
  let index = 0;
  for (let left = 1; left < count; left++) {
    for (let right = left + 1; right <= count; right++) {
      const pair = overlap.pairs[index++];
      if (!Array.isArray(pair?.positions) || pair.positions.length !== 2 ||
          pair.positions[0] !== left || pair.positions[1] !== right) return null;
      const { overlap_s: seconds, starts_at: startsAt, ends_at: endsAt } = pair;
      if (seconds === null || seconds === 0) {
        if (startsAt !== null || endsAt !== null) return null;
      } else {
        const start = rideInstant(startsAt), end = rideInstant(endsAt);
        // The archive can include microseconds, while browser dates retain milliseconds.
        if (!Number.isFinite(seconds) || seconds < 0 || start === null || end === null || end < start ||
            Math.abs(end - start - seconds * 1000) > 1) return null;
      }
    }
  }
  return overlap.pairs;
}

function orderedResult(receipt, expected, exact) {
  const { data, quality } = receipt ?? {};
  if (typeof data?.selection_ref !== 'string' || !data.selection_ref ||
      !Array.isArray(data.rides) || !data.rides.length || data.rides.length > expected.length ||
      (exact && data.rides.length !== expected.length) || quality?.selected !== data.rides.length) return null;
  let position = -1;
  const routes = [];
  for (const ride of data.rides) {
    if (typeof ride?.device_id !== 'string' || typeof ride.ride_id !== 'string') return null;
    const key = trackKey(ride.device_id, ride);
    position = expected.findIndex((route, index) => index > position && route.key === key);
    if (position < 0) return null;
    const original = expected[position];
    routes.push({ ...original, ride: { ...ride, vehicle_label: ride.vehicle_label || original.ride.vehicle_label } });
  }
  const overlap = orderedOverlap(data.clock_overlap, routes.length);
  if (data.clock_overlap !== undefined && !overlap) return null;
  return { routes, ref: data.selection_ref, combined: data.combined, known: quality.known,
    overlap, subtotal: data.known_subset, tradeoffs: data.time_energy_tradeoffs, map: mapUrl(data.map_url) };
}

export class RideSelectionQuestions {
  constructor() {
    const node = this.element = document.createElement('section');
    node.className = 'ride-questions';
    node.setAttribute('aria-labelledby', 'ride-question-title');
    node.hidden = true;
    node.innerHTML = markup;
    this.title = node.querySelector('h3');
    this.scope = node.querySelector('[data-scope]');
    this.rides = node.querySelector('ol');
    this.summary = node.querySelector('[data-summary]');
    this.form = node.querySelector('form');
    this.followLabel = node.querySelector('label span');
    this.input = node.querySelector('input');
    this.send = node.querySelector('button[type="submit"]');
    this.link = node.querySelector('a');
    this.ask = node.querySelector('[data-ask]');
    this.status = node.querySelector('[role="status"]');
    this.routes = [];
    this.locale = 'en';
    this.timeZone = 'Asia/Shanghai';
    this.ask.addEventListener('click', () => void this.submit());
    onRouteTap(this.ask, () => void this.submit());
    this.form.addEventListener('submit', event => {
      event.preventDefault();
      const question = this.input.value.trim();
      if (question) void this.submit(question);
    });
    onRouteTap(this.send, () => this.form.requestSubmit(this.send));
  }

  update(routes, hass, locale = 'en', timeZone = 'Asia/Shanghai') {
    const active = usable(hass) && routes.length >= 2 && routes.length <= MAX_SELECTED_ROUTES;
    const ordered = active ? [...routes].sort((left, right) => left.slot - right.slot) : [];
    const signature = active ? JSON.stringify([hass.user.id, ordered.map(({ key, slot }) => [key, slot])]) : null;
    const connection = active ? hass.connection : null;
    const changed = signature !== this.signature || connection !== this.connection;
    const languageChanged = locale !== this.locale || timeZone !== this.timeZone;
    this.hass = active ? hass : null;
    this.connection = connection;
    this.signature = signature;
    this.locale = locale;
    this.timeZone = timeZone;
    this.routes = ordered;
    if (changed) this.reset();
    else if (languageChanged) this.render();
  }

  clear() { this.update([], null, this.locale, this.timeZone); }

  reset(message = '') {
    this.request = this.pendingWatch = null;
    const previous = this.watch;
    this.watch = this.result = null;
    this.input.value = '';
    this.message = message;
    this.render();
    stopWatch(previous?.stop);
  }

  async submit(question = '') {
    if (!usable(this.hass) || this.request || (question && !this.result)) return;
    const token = this.request = {};
    const current = () => this.request === token && usable(this.hass);
    const previous = this.result;
    const expected = question ? previous.routes : this.routes;
    this.notify('busy');
    let result;
    try {
      const args = question ? { selection_ref: previous.ref, question } : { rides: expected.map(({ ride }) =>
        ({ vehicle_ref: ride.device_id, query_month: ride.query_month, ride_id: ride.ride_id })) };
      const receipt = await this.hass.callWS({ type: 'ninebot/ask_ride_selection', ...args });
      if (!current()) return;
      result = orderedResult(receipt, expected, !question);
      if (!result) throw new Error('invalid_response');
    } catch (error) {
      if (!current()) return;
      this.request = null;
      if (error?.code === 'unauthorized') this.reset('expired');
      else this.notify(error?.code === 'invalid_arguments' && question ? 'invalid' : 'unavailable');
      return;
    }

    const watch = this.pendingWatch = {};
    try {
      const stop = await this.connection.subscribeMessage(event => {
        if (event?.valid === false && (this.watch === watch || this.pendingWatch === watch)) this.reset('expired');
      }, { type: 'ninebot/assistant_selection_watch', selection_ref: result.ref }, { resubscribe: false });
      if (!current()) {
        stopWatch(stop);
        return;
      }
      if (typeof stop !== 'function') throw new Error('invalid_subscription');
      watch.stop = stop;
    } catch {
      if (current()) this.reset('expired');
      return;
    }
    const retired = this.watch;
    this.watch = watch;
    this.request = this.pendingWatch = null;
    this.result = result;
    this.input.value = '';
    this.message = 'ready';
    this.render();
    if (!previous && this.element.getRootNode().activeElement === this.ask) this.input.focus({ preventScroll: true });
    stopWatch(retired?.stop);
  }

  get copy() { return COPY[/^zh/i.test(this.locale) ? 'zh' : 'en']; }

  notify(message) {
    this.message = message;
    this.status.textContent = this.copy[message] ?? '';
    for (const button of [this.ask, this.send]) button.setAttribute('aria-disabled', String(Boolean(this.request)));
  }

  render() {
    this.element.hidden = !this.hass;
    const { copy, result, locale, timeZone } = this;
    const number = new Intl.NumberFormat(locale, { maximumFractionDigits: 3 });
    const average = new Intl.NumberFormat(locale, { maximumFractionDigits: 1 });
    const date = new Intl.DateTimeFormat(locale, { timeZone, dateStyle: 'medium', timeStyle: 'medium' });
    const metric = (value, unit, missing = '—') => Number.isFinite(value) ?
      `${(unit === 'Wh/km' ? average : number).format(value)}\u00a0${unit}` : missing;
    this.title.textContent = copy.title;
    this.scope.textContent = result ? copy.current : copy.mapSelection;
    this.rides.replaceChildren(...(result?.routes ?? this.routes).map(({ ride, slot }) => {
      const row = document.createElement('li');
      const start = Date.parse(ride.start_time);
      const timestamp = Number.isFinite(start) ? date.format(start) : ride.query_month;
      row.textContent = `${ride.vehicle_label} · ${timestamp} · ${copy.mapRoute.replace('{n}', number.format(slot + 1))}`;
      if (result) {
        const values = document.createElement('small');
        const distance = Number.isFinite(ride.distance_m) ? ride.distance_m / 1000 : null;
        values.textContent = [formatRideDuration(ride.duration_s, null, this.locale), metric(distance, 'km'), metric(ride.energy_wh, 'Wh'),
          metric(ride.energy_intensity_wh_per_km, 'Wh/km')].join(' · ');
        row.append(values);
      }
      return row;
    }));
    this.summary.replaceChildren();
    this.summary.hidden = this.form.hidden = !result;
    if (result) {
      if (result.overlap) {
        const heading = document.createElement('h4');
        heading.textContent = copy.overlap;
        const pairs = document.createElement('ul');
        pairs.setAttribute('data-clock-overlap', '');
        const duration = new Intl.NumberFormat(locale, {
          style: 'unit', unit: 'second', unitDisplay: 'long', maximumFractionDigits: 6,
        });
        for (const { positions: [left, right], overlap_s: seconds, starts_at: start, ends_at: end } of result.overlap) {
          const row = document.createElement('li');
          const label = copy.overlapPair.replace('{left}', number.format(left)).replace('{right}', number.format(right));
          const detail = seconds === null ? copy.overlapUnknown :
            copy.overlapDuration.replace('{duration}', duration.format(seconds));
          row.textContent = `${label} · ${detail}`;
          if (seconds > 0) {
            const interval = document.createElement('small');
            interval.textContent = formatRideInterval(start, end, locale, 'Asia/Shanghai');
            row.append(interval);
          }
          pairs.append(row);
        }
        this.summary.append(heading, pairs);
      }
      const add = text => {
        const row = document.createElement('p');
        row.textContent = text;
        this.summary.append(row);
      };
      for (const [key, label, unit] of [['distance_km', copy.distance, 'km'],
        ['energy_wh', copy.total, 'Wh'], ['energy_intensity_wh_per_km', copy.average, 'Wh/km']]) {
        const known = result.known?.[key];
        const coverage = copy.coverage.replace('{known}', Number.isInteger(known) ? number.format(known) : '—')
          .replace('{total}', number.format(result.routes.length));
        add(`${label} · ${metric(result.combined?.[key], unit, copy.unknown)} · ${coverage}`);
      }
      const subtotal = result.subtotal;
      if (subtotal?.positions?.length && subtotal.positions.length < result.routes.length) {
        const label = copy.subtotal.replace('{positions}', subtotal.positions.map(value => number.format(value)).join(', '));
        add([label, metric(subtotal.distance_km, 'km'), metric(subtotal.energy_wh, 'Wh'),
          metric(subtotal.energy_intensity_wh_per_km, 'Wh/km')].join(' · '));
      }
      const { eligible, choices } = result.tradeoffs ?? {};
      if (Array.isArray(eligible) && Array.isArray(choices) &&
          eligible.every(p => Number.isInteger(p) && p >= 1 && p <= result.routes.length) &&
          choices.every(p => eligible.includes(p))) {
        const positions = choices.length ? copy.positions.replace('{n}', choices.map(p => number.format(p)).join(', ')) : copy.unknown;
        const coverage = copy.comparable.replace('{known}', eligible.length).replace('{total}', result.routes.length);
        add([copy.tradeoffs, positions, coverage].join(' · '));
      }
    }
    this.followLabel.textContent = copy.follow;
    this.input.placeholder = copy.example;
    this.send.textContent = copy.send;
    if (result?.map) this.link.href = result.map;
    else this.link.removeAttribute('href');
    this.link.hidden = !result?.map;
    this.link.textContent = copy.map;
    this.ask.textContent = result ? copy.askAgain : copy.ask;
    this.notify(this.message);
  }
}
