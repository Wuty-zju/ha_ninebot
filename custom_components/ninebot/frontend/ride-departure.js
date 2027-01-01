/** Check the active HA map selection. The server resolves distances and vehicle status. */
const labels = {
  zh: {
    title: '出发检查', mode: '怎么骑', continuous: '连续骑行', round_trip: '往返', same_route: '同路线比较',
    single: '单程', reference: '参考行程', choose: '请选择一趟', vehicles: '准备骑哪辆车', route: '地图',
    intro: '选择行程的用法', sum: '把所选各段各骑一次', double: '按参考行程的两倍里程计算',
    once: '同一路线只计参考行程一次', reserve: '预留里程 (km)', target: '最低电量 (%)', optional: '可选',
    check: '检查续航', checking: '正在核对…', yes: '符合', unknown: '待确认',
    rangeLow: '续航不足', batteryLow: '电量不足', bothLow: '两项均不足',
    distance: '全程', extra: '预留', left: '余量', short: '还差', observed: 'HA 接收', checked: '上次检查', expired: '读数已过期，请重新检查', soc: '电量', range: '续航',
    stale: '读数已过期', unavailable: '暂无车况', not_reported: '未上报精准续航', batteryMissing: '电量未知',
    denied: '权限已变化，请重新选择。', missing: '所用行程缺少有效里程，请更换参考行程。',
    error: '暂时无法核对本地数据。', estimate: '按上报精准续航估算', pick: '选择要检查的车辆',
  },
  en: {
    title: 'Departure check', mode: 'Trip type', continuous: 'All legs', round_trip: 'Round trip', same_route: 'Same route',
    single: 'One way', reference: 'Reference ride', choose: 'Choose one ride', vehicles: 'Vehicles to check', route: 'Map',
    intro: 'Choose how to use these rides', sum: 'Count each selected leg once', double: 'Double the reference distance',
    once: 'Use just one ride as the reference', reserve: 'Reserve (km)', target: 'Min. battery (%)', optional: 'Optional',
    check: 'Check range', checking: 'Checking…', yes: 'Meets plan', unknown: 'Unconfirmed',
    rangeLow: 'Short on range', batteryLow: 'Below charge target', bothLow: 'Below both targets',
    distance: 'Trip', extra: 'Reserve', left: 'Margin', short: 'Short by', observed: 'Received by HA', checked: 'Last checked', expired: 'Stale reading. Check again.', soc: 'Battery', range: 'Range',
    stale: 'Stale reading', unavailable: 'Status unavailable', not_reported: 'Range not reported', batteryMissing: 'Battery unknown',
    denied: 'Access changed. Select the rides again.', missing: 'Missing or zero route distance. Choose another ride.',
    error: 'Could not check local data.', estimate: 'Based on reported range', pick: 'Select a vehicle to check',
  },
};

function text(tag, value) {
  const node = document.createElement(tag);
  node.textContent = value;
  return node;
}

const template = `
  <summary></summary>
  <form>
    <fieldset class="departure-modes"><legend></legend></fieldset>
    <label hidden><span></span><select required disabled></select></label>
    <small></small>
    <fieldset class="departure-vehicles"><legend></legend></fieldset>
    <div class="departure-thresholds">
      <label><span></span><input name="reserve" type="number" min="0" max="5000" step="any" inputmode="decimal" placeholder="0"></label>
      <label><span></span><input name="target" type="number" min="1" max="100" step="1" inputmode="numeric"></label>
    </div>
    <button type="submit"></button>
    <div role="status" aria-atomic="true"></div>
  </form>`;

export class RideDeparture {
  constructor() {
    this.expirations = [];
    this.element = document.createElement('details');
    this.element.className = 'ride-departure';
    this.element.hidden = true;
    this.element.innerHTML = template;
    this.form = this.element.querySelector('form');
    this.reference = this.form.querySelector('select');
    this.submit = this.form.querySelector('button');
    this.output = this.form.querySelector('[role=status]');
    this.form.addEventListener('input', () => this.configure());
    this.form.addEventListener('submit', event => {
      event.preventDefault();
      if (!this.submit.disabled) void this.check();
    });
    this.element.addEventListener('toggle', () => {
      if (!this.element.open && this.hass) this.configure();
    });
  }

  clearResult() {
    for (const timer of this.expirations) clearTimeout(timer);
    this.expirations.length = 0;
    this.output.replaceChildren();
  }

  clear() {
    this.hass = this.key = this.pending = null;
    this.element.open = false;
    this.element.hidden = true;
    this.form.reset();
    this.routes = [];
    this.targets = new Map();
    this.reference.replaceChildren();
    this.form.querySelector('.departure-vehicles').replaceChildren();
    this.clearResult();
  }

  update(routes, hass, streams, locale, timeZone) {
    if (!routes.length || document.hidden || !hass?.user?.id || !hass.callWS ||
        hass.connected === false || hass.connection?.connected === false) {
      if (this.hass) this.clear();
      return;
    }
    const ordered = [...routes].sort((a, b) => a.slot - b.slot);
    const targets = new Map(ordered.map(({ ride }) => [ride.device_id, ride.vehicle_label]));
    for (const { device, name } of streams ?? []) if (!targets.has(device)) targets.set(device, name);
    const key = JSON.stringify([hass.user.id, locale, timeZone, [...targets],
      ordered.map(({ key, slot, ride }) => [key, slot, ride.distance_m, ride.start_time])]);
    if (this.key === key && this.hass?.connection === hass.connection) {
      this.hass = hass;
      return;
    }
    this.clear();
    this.key = key;
    this.routes = ordered;
    this.targets = new Map();
    this.hass = hass;
    this.element.hidden = false;
    const c = this.copy = labels[locale.startsWith('zh') ? 'zh' : 'en'];
    this.number = new Intl.NumberFormat(locale, { maximumFractionDigits: 6 });
    this.clock = new Intl.DateTimeFormat(locale, { timeZone, month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
    this.element.querySelector('summary').textContent = c.title;
    const single = ordered.length === 1;
    const modes = this.form.querySelector('.departure-modes');
    modes.replaceChildren(text('legend', c.mode));
    for (const mode of single ? ['same_route', 'round_trip'] : ['continuous', 'round_trip', 'same_route']) {
      const label = document.createElement('label'), radio = document.createElement('input');
      radio.type = 'radio';
      radio.name = 'mode';
      radio.required = true;
      radio.value = mode;
      radio.checked = single && mode === 'same_route';
      label.append(radio, text('span', radio.checked ? c.single : c[mode]));
      modes.append(label);
    }
    this.reference.previousElementSibling.textContent = c.reference;
    this.reference.add(new Option(c.choose, ''));
    for (const [index, { ride, slot }] of ordered.entries()) {
      const when = Date.parse(ride.start_time);
      const stamp = Number.isFinite(when) ? this.clock.format(when) : ride.query_month;
      const km = Number.isFinite(ride.distance_m) ? this.km(ride.distance_m / 1000) : '—';
      this.reference.add(new Option(`${c.route} ${slot + 1} · ${km} · ${ride.vehicle_label} · ${stamp}`, index + 1));
    }
    this.reference.selectedIndex = single ? 1 : 0;
    const vehicles = this.form.querySelector('.departure-vehicles');
    vehicles.replaceChildren(text('legend', c.vehicles));
    let index = 0;
    for (const [id, name] of targets) {
      index++;
      const box = document.createElement('input');
      box.name = 'vehicle';
      box.value = id;
      box.type = 'checkbox';
      box.checked = targets.size === 1;
      const slots = ordered.filter(({ ride }) => ride.device_id === id).map(r => r.slot + 1);
      const label = document.createElement('label');
      const tag = slots.length ? c.route + ' ' + slots.join(', ') : '#' + index;
      label.append(box, text('span', name), text('small', tag));
      this.targets.set(id, name + ' · ' + tag);
      vehicles.append(label);
    }
    const { target, reserve } = this.form.elements;
    reserve.previousElementSibling.textContent = c.reserve;
    target.previousElementSibling.textContent = c.target;
    target.placeholder = c.optional;
    this.configure();
  }

  km(distance) { return this.number.format(distance) + '\u00a0km'; }

  configure() {
    const c = this.copy, mode = this.form.elements.mode.value;
    this.pending = null;
    this.clearResult();
    const needsRide = mode === 'same_route' || mode === 'round_trip';
    this.reference.parentElement.hidden = this.reference.disabled = !needsRide || this.routes.length === 1;
    const position = needsRide ? Number(this.reference.value) : null;
    this.form.querySelector('small').textContent = !mode ? c.intro : mode === 'continuous' ? c.sum :
      mode === 'round_trip' ? c.double : this.routes.length === 1 ? c.estimate : c.once;
    const vehicles = this.form.querySelectorAll('input[name=vehicle]:checked');
    this.submit.disabled = !mode || (needsRide && !position) || !vehicles.length || vehicles.length > 5;
    this.submit.textContent = vehicles.length ? c.check : c.pick;
  }

  async check() {
    const { hass, form, copy: c } = this;
    if (!hass || document.hidden || !this.element.open || this.pending) return;
    const { mode, reserve, target } = form.elements;
    const request = {
      type: 'ninebot/history/check_departure',
      rides: this.routes.map(({ ride: { device_id, ride_id, query_month } }) => ({ device_id, ride_id, query_month })),
      route_mode: mode.value, device_ids: [...form.querySelectorAll('input[name=vehicle]:checked')].map(box => box.value),
      reserve_km: reserve.value ? reserve.valueAsNumber : 0,
      ...(mode.value === 'continuous' ? {} : { ride_position: Number(this.reference.value) }),
      ...(target.value ? { target_percent: target.valueAsNumber } : {}),
    };
    const token = this.pending = {};
    const started = performance.now();
    const current = () => this.pending === token && this.element.isConnected && this.element.open && !document.hidden;
    this.submit.disabled = true;
    this.submit.textContent = c.checking;
    this.clearResult();
    try {
      const result = await hass.callWS(request);
      if (current()) this.present(request, result, started);
    } catch (error) {
      if (current()) this.output.textContent = error?.code === 'unauthorized' ? c.denied :
        error?.code === 'missing_distance' ? c.missing : c.error;
    } finally {
      if (this.pending === token) {
        this.pending = null;
        this.submit.disabled = false;
        this.submit.textContent = c.check;
      }
    }
  }

  present(request, result, started) {
    const c = this.copy;
    if (result?.route_mode !== request.route_mode || result.ride_position !== (request.ride_position ?? null) ||
        result.reserve_km !== request.reserve_km || result.target_percent !== request.target_percent ||
        !Number.isFinite(result.distance_km) || result.distance_km <= 0 ||
        result.vehicles?.length !== request.device_ids.length ||
        result.vehicles.some((row, i) => row.device_id !== request.device_ids[i])) throw new Error('invalid_response');
    const plan = [c.distance + ' ' + this.km(result.distance_km), c.extra + ' ' + this.km(result.reserve_km)];
    if (result.target_percent) plan.push(c.soc + ' ≥ ' + result.target_percent + '%');
    const fragment = document.createDocumentFragment();
    const checked = Date.parse(result.checked_at);
    if (Number.isFinite(checked)) plan.unshift(c.checked + ' ' + this.clock.format(checked));
    fragment.append(text('strong', plan.join(' · ')));
    for (const row of result.vehicles) {
      const { state, margin_km: margin, battery_soc_percent: soc } = row;
      const match = result.target_percent ? row.meets_plan :
        state === 'within_reported_range' ? true : state === 'exceeds_reported_range' ? false : null;
      const lowCharge = row.remaining_to_target_pp > 0;
      const verdict = match === true ? c.yes : match !== false ? c.unknown :
        lowCharge ? (margin < 0 ? c.bothLow : c.batteryLow) : c.rangeLow;
      const reading = Number.isFinite(margin) ?
        [c.range + ' ' + this.km(row.precise_range_km), (margin < 0 ? c.short : c.left) + ' ' + this.km(Math.abs(margin))] :
        [c[state] ?? c.unavailable];
      if (result.target_percent) reading.push(Number.isFinite(soc) ? c.soc + ' ' + soc + '%' : c.batteryMissing);
      const item = document.createElement('div');
      item.append(text('b', this.targets.get(row.device_id)), text('b', verdict), text('span', reading.join(' · ')));
      if (row.received_at) item.append(text('small', c.observed + ' ' + this.clock.format(new Date(row.received_at))));
      if (state !== 'stale' && state !== 'unavailable') {
        // Anchor the server's remaining lifetime to request start, independent of phone clock skew.
        const ttl = row.valid_for_s * 1000 - (performance.now() - started);
        const expire = () => item.replaceChildren(text('b', this.targets.get(row.device_id)), text('span', c.expired));
        if (Number.isFinite(ttl) && ttl > 0) this.expirations.push(setTimeout(expire, ttl));
        else expire();
      }
      fragment.append(item);
    }
    fragment.append(text('small', c.estimate));
    this.output.replaceChildren(fragment);
  }
}
