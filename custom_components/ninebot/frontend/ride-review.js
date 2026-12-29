/** Compare a saved reference with the other selected rides. No saved plans or geometry. */
import { compareRideTotals, readSelectedRides } from './history-selection.js';
import { stageCopy } from './ride-stage.js';
import { formatRideDuration } from './trip-format.js';

const copy = {
  en: { title: 'After the ride', map: 'Map', reference: 'Reference', actual: 'Ridden', delta: 'Change',
    reading: 'Checking saved rides…', known: 'recorded', denied: 'Access changed. Select the rides again.',
    failed: 'Could not read these rides. Reopen to retry.', note: 'The highlighted ride is the reference. The other rides are added together, excluding time between them.' },
  zh: { title: '骑后核对', map: '地图', reference: '参考', actual: '实际', delta: '相差',
    reading: '正在核对本地行程…', known: '有记录', denied: '权限已变化，请重新选择。',
    failed: '暂时无法读取行程，重新展开可重试。', note: '高亮行程作参考，其余合计为实际。时长不含两趟之间的间隔。' },
};

function element(tag, text) {
  const el = document.createElement(tag);
  el.textContent = text;
  return el;
}

function measurement(locale, key, value, signed = false) {
  if (value == null) return '—';
  const digits = key === 'duration' ? 0 : 3;
  const unit = key === 'distance' ? 1000 : 1;
  const amount = Math.round(Math.abs(value) / unit * 10 ** digits) / 10 ** digits;
  const sign = signed && amount ? (value < 0 ? '−' : '+') : '';
  if (key === 'duration') return sign + formatRideDuration(amount, null, locale);
  return sign + amount.toLocaleString(locale, { maximumFractionDigits: digits }) +
    (key === 'distance' ? '\u00a0km' : '\u00a0Wh');
}

export class RideReview {
  constructor() {
    this.element = document.createElement('details');
    this.element.hidden = true;
    this.element.className = 'ride-review';
    this.title = document.createElement('summary');
    this.status = document.createElement('div');
    this.status.setAttribute('role', 'status');
    this.status.setAttribute('aria-atomic', 'true');
    this.element.append(this.title, this.status);
    this.element.addEventListener('toggle', () => {
      this.reset();
      if (this.element.open && !this.element.hidden) void this.load();
    });
  }

  reset() {
    this.token = null;
    this.status.replaceChildren();
  }

  close() {
    this.reset();
    this.element.open = false;
  }

  clear() {
    this.close();
    this.element.hidden = true;
    this.hass = this.key = this.routes = null;
  }

  update(routes, primary, hass, locale) {
    if (routes.length < 2 || !hass?.user?.id || !hass.callWS || document.hidden ||
        hass.connected === false || hass.connection?.connected === false) {
      if (this.hass) this.clear();
      return;
    }
    const ordered = [...routes].sort((a, b) => a.slot - b.slot);
    const index = ordered.findIndex(row => row.key === primary);
    if (index < 0) return this.clear();
    const key = JSON.stringify([hass.user.id, locale, primary,
      ordered.map(({ slot, key, ride }) => [slot, key, ride.duration_s, ride.distance_m, ride.energy_wh])]);
    if (key === this.key && hass.connection === this.hass?.connection) {
      this.hass = hass;
      return;
    }
    this.clear();
    this.key = key;
    this.routes = ordered.map(({ slot, ride }) => ({ slot, ride }));
    this.hass = hass;
    this.index = index;
    this.locale = locale;
    this.copy = copy[locale.startsWith('zh') ? 'zh' : 'en'];
    this.title.textContent = this.copy.title;
    this.element.hidden = false;
  }

  async load() {
    const token = this.token = {}, { hass, routes, copy: c } = this;
    const current = () => this.token === token && this.element.isConnected && this.element.open &&
      !document.hidden && this.hass?.connection === hass.connection && this.hass.connected !== false &&
      this.hass.connection?.connected !== false;
    this.status.textContent = c.reading;
    try {
      const rows = await readSelectedRides(hass, routes, false);
      if (!current()) return;
      this.render(rows);
    } catch (error) {
      if (current()) this.status.textContent = error?.code === 'unauthorized' ? c.denied : c.failed;
    }
  }

  render(rows) {
    const { copy: c, locale, routes, index } = this;
    const caption = stageCopy(locale);
    const table = document.createElement('table');
    const slots = routes.map(r => r.slot + 1);
    const plan = c.reference + ' · ' + c.map + ' ' + slots[index];
    const others = slots.filter((_, i) => i !== index);
    const actual = c.actual + ' · ' + c.map + ' ' + others.join(' + ');
    table.createCaption().textContent = plan + ' / ' + actual;
    const head = table.createTHead().insertRow();
    for (const label of ['', c.reference, c.actual, c.delta]) head.append(element('th', label));
    const body = table.createTBody();
    for (const { key, before, after, partial, count, delta } of compareRideTotals(rows, index)) {
      const row = body.insertRow();
      const th = element('th', caption[key]);
      th.scope = 'row';
      row.append(th);
      row.insertCell().textContent = measurement(locale, key, before);
      const ridden = row.insertCell();
      ridden.textContent = measurement(locale, key, after);
      if (count < others.length) {
        const coverage = count + '/' + others.length + ' ' + c.known;
        ridden.append(element('small', partial == null ? coverage :
          coverage + ' · ' + measurement(locale, key, partial)));
      }
      row.insertCell().textContent = measurement(locale, key, delta, true);
    }
    this.status.replaceChildren(table, element('small', c.note));
  }
}
