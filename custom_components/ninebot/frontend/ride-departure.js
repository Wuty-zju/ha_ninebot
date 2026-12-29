/** Check the active HA map selection. The server resolves distances and vehicle status. */
import { formatRideDuration } from './trip-format.js';

const labels = {
  zh: {
    title: '出发检查', mode: '怎么骑', continuous: '连续骑行', round_trip: '往返', same_route: '同路线比较',
    assign_vehicles: '两人分车', pendingPairs: '部分组合缺少读数', origin: '原车', assignHelp: '每条路线分一辆车，各留相同里程。', twoVehicles: '选 2–5 辆车',
    assign: '查看分车建议', matched: '建议分配', no_match: '没有同时满足条件的两辆车',
    incomplete: '读数或里程不全，暂不能确定', best: '在已确认的组合中，优先提高两车中较低的余量', ties: '组并列，按列表顺序显示一组',
    shared: '同一辆车按列表中的首个账号计算', distinct: '请选择至少两辆不同的车',
    compare_routes: '选一条骑', separate: '选一辆车，每趟按完整里程分别核算。', previous: '上次用时',
    show: '在地图查看', missing_distance: '缺少有效里程', oneVehicle: '选择一辆车', fits: '符合',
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
    assign_vehicles: 'Two riders', pendingPairs: 'Some pairs lack readings', origin: 'From map', assignHelp: 'One vehicle per route, with the same reserve for each.', twoVehicles: 'Choose 2–5 vehicles',
    assign: 'Suggest vehicles', matched: 'Suggested pair', no_match: 'No two vehicles meet these conditions',
    incomplete: 'Missing readings or distances. No confirmed pair.', best: 'Largest minimum margin among confirmed pairs',
    ties: 'tied pairs. Showing the first in list order.', shared: 'Shared vehicles use the first listed account',
    distinct: 'Choose at least two different vehicles',
    compare_routes: 'Pick a route', separate: 'Check each full ride separately on one vehicle.', previous: 'Past duration',
    show: 'Show on map', missing_distance: 'Missing distance', oneVehicle: 'Choose one vehicle', fits: 'Meet plan',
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
    <div class="departure-routes"></div>
  </form>`;

export class RideDeparture {
  constructor(showRoute) {
    this.showRoute = showRoute;
    this.expirations = [];
    this.element = document.createElement('details');
    this.element.className = 'ride-departure';
    this.element.hidden = true;
    this.element.innerHTML = template;
    this.form = this.element.querySelector('form');
    this.reference = this.form.querySelector('select');
    this.submit = this.form.querySelector('button');
    this.output = this.form.querySelector('[role=status]');
    this.choices = this.form.querySelector('.departure-routes');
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
    this.choices.replaceChildren();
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
    this.locale = locale;
    this.number = new Intl.NumberFormat(locale, { maximumFractionDigits: 6 });
    this.clock = new Intl.DateTimeFormat(locale, { timeZone, month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
    this.element.querySelector('summary').textContent = c.title;
    const single = ordered.length === 1;
    const modes = this.form.querySelector('.departure-modes');
    modes.replaceChildren(text('legend', c.mode));
    const available = single ? ['same_route', 'round_trip'] :
      ['continuous', 'round_trip', 'same_route', 'compare_routes'];
    if (ordered.length === 2 && targets.size >= 2) available.push('assign_vehicles');
    for (const mode of available) {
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
      const tag = slots.length ? c.origin + ' ' + slots.join(', ') : '#' + index;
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
    const separate = mode === 'compare_routes';
    const boxes = this.form.querySelectorAll('[name=vehicle]');
    const type = separate ? 'radio' : 'checkbox';
    if (boxes[0]?.type !== type) {
      const selected = [...boxes].filter(box => box.checked);
      for (const box of boxes) {
        box.type = type;
        box.checked = selected.includes(box) && (!separate || selected.length === 1);
      }
    }
    const assigning = mode === 'assign_vehicles';
    this.form.querySelector('.departure-vehicles legend').textContent = assigning ? c.twoVehicles :
      separate ? c.oneVehicle : c.vehicles;
    const help = { continuous: c.sum, round_trip: c.double, compare_routes: c.separate,
      same_route: this.routes.length === 1 ? c.estimate : c.once, assign_vehicles: c.assignHelp };
    this.form.querySelector('small').textContent = help[mode] ?? c.intro;
    const vehicles = this.form.querySelectorAll('input[name=vehicle]:checked');
    const enough = vehicles.length >= (assigning ? 2 : 1);
    this.submit.disabled = !mode || (needsRide && !position) || !enough || vehicles.length > 5;
    this.submit.textContent = assigning ? c.assign : enough ? c.check : c.pick;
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
      ...(['same_route', 'round_trip'].includes(mode.value) ? { ride_position: Number(this.reference.value) } : {}),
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
        error?.code === 'shared_vehicle' ? c.distinct : error?.code === 'missing_distance' ? c.missing : c.error;
    } finally {
      if (this.pending === token) {
        this.pending = null;
        this.submit.disabled = false;
        this.submit.textContent = mode.value === 'assign_vehicles' ? c.assign : c.check;
      }
    }
  }

  present(request, result, started) {
    const c = this.copy;
    if (result?.route_mode !== request.route_mode || result.ride_position !== (request.ride_position ?? null) ||
        result.reserve_km !== request.reserve_km || result.target_percent !== request.target_percent ||
        !Array.isArray(result.vehicles)) throw new Error('invalid_response');
    if (request.route_mode === 'assign_vehicles') {
      this.presentAssignment(request, result, started);
      return;
    }
    if (result.vehicles.length !== request.device_ids.length ||
        result.vehicles.some((row, i) => row.device_id !== request.device_ids[i])) throw new Error('invalid_response');
    if (request.route_mode === 'compare_routes') {
      this.presentRoutes(result, started);
      return;
    }
    if (!Number.isFinite(result.distance_km) || result.distance_km <= 0) throw new Error('invalid_response');
    const plan = [c.distance + ' ' + this.km(result.distance_km), c.extra + ' ' + this.km(result.reserve_km)];
    if (result.target_percent) plan.push(c.soc + ' ≥ ' + result.target_percent + '%');
    const fragment = document.createDocumentFragment();
    const checked = Date.parse(result.checked_at);
    if (Number.isFinite(checked)) plan.unshift(c.checked + ' ' + this.clock.format(checked));
    fragment.append(text('strong', plan.join(' · ')));
    for (const row of result.vehicles) {
      const { state, margin_km: margin, battery_soc_percent: soc } = row;
      const verdict = this.verdict(row, row, result.target_percent);
      const reading = Number.isFinite(margin) ?
        [c.range + ' ' + this.km(row.precise_range_km), (margin < 0 ? c.short : c.left) + ' ' + this.km(Math.abs(margin))] :
        [c[state] ?? c.unavailable];
      if (result.target_percent) reading.push(Number.isFinite(soc) ? c.soc + ' ' + soc + '%' : c.batteryMissing);
      const item = document.createElement('div');
      item.append(text('b', this.targets.get(row.device_id)), text('b', verdict), text('span', reading.join(' · ')));
      if (row.received_at) item.append(text('small', c.observed + ' ' + this.clock.format(new Date(row.received_at))));
      this.expire(row, started, () => item.replaceChildren(text('b', this.targets.get(row.device_id)), text('span', c.expired)));
      fragment.append(item);
    }
    fragment.append(text('small', c.estimate));
    this.output.replaceChildren(fragment);
  }

  expire(row, started, clear) {
    if (row.state === 'stale' || row.state === 'unavailable') return;
    // Count down from request start so a slow network cannot extend a receipt's lifetime.
    const ttl = row.valid_for_s * 1000 - (performance.now() - started);
    if (Number.isFinite(ttl) && ttl > 0) this.expirations.push(setTimeout(clear, ttl));
    else clear();
  }

  outcome(route, target) {
    if (route.state === 'missing_distance') return null;
    if (target) return route.meets_plan;
    if (route.state === 'within_reported_range') return true;
    return route.state === 'exceeds_reported_range' ? false : null;
  }

  verdict(route, reading, target) {
    const c = this.copy, { state, margin_km: margin } = route;
    if (state === 'missing_distance') return c.missing_distance;
    const match = this.outcome(route, target);
    if (match !== false) return match ? c.yes : c.unknown;
    return reading.remaining_to_target_pp > 0 ? (margin < 0 ? c.bothLow : c.batteryLow) : c.rangeLow;
  }

  presentRoutes(result, started) {
    const { routes, target_percent: target, vehicles: [reading] } = result, c = this.copy;
    if (routes?.length !== this.routes.length ||
        routes.some((route, i) => route.ride_position !== i + 1)) throw new Error('invalid_response');
    const info = [...this.statusLabels(reading, target), c.extra + ' ' + this.km(result.reserve_km)];
    const previous = Date.parse(reading.received_at);
    const times = [];
    if (Number.isFinite(previous)) times.push(c.observed + ' ' + this.clock.format(previous));
    const choices = document.createDocumentFragment();
    let count = 0, unknown = 0;
    for (const [i, route] of routes.entries()) {
      const match = this.outcome(route, target);
      if (match == null) unknown++;
      if (match) count++;
      choices.append(this.routeLink(i, route, this.verdict(route, reading, target), match));
    }
    const checked = Date.parse(result.checked_at);
    if (Number.isFinite(checked)) times.push(c.checked + ' ' + this.clock.format(checked));
    const tally = [c.fits + ' ' + count + '/' + routes.length];
    if (unknown) tally.push(c.unknown + ' ' + unknown);
    const receipt = document.createElement('div');
    receipt.append(text('b', this.targets.get(reading.device_id)), text('b', tally.join(' · ')),
      text('span', info.join(' · ')), text('small', times.join(' · ')));
    this.output.replaceChildren(receipt);
    this.choices.replaceChildren(choices, text('small', c.estimate));
    this.expireGroup([reading], started);
  }

  routeLink(i, route, title, matches) {
    const c = this.copy, { key, slot } = this.routes[i];
    const link = document.createElement('button');
    link.type = 'button';
    const label = c.route + ' ' + (slot + 1);
    const metrics = Number.isFinite(route.distance_km) ? [this.km(route.distance_km)] : [];
    if (Number.isFinite(route.duration_s)) metrics.push(c.previous + ' ' + formatRideDuration(route.duration_s, null, this.locale));
    if (Number.isFinite(route.margin_km)) metrics.push((route.margin_km < 0 ? c.short : c.left) + ' ' + this.km(Math.abs(route.margin_km)));
    link.classList.toggle('meets-plan', Boolean(matches));
    link.append(text('b', label), text('b', title));
    if (metrics.length) link.append(text('span', metrics.join(' · ')));
    link.setAttribute('aria-label', [label, title, ...metrics, c.show].join(', '));
    link.addEventListener('click', () => this.showRoute(key));
    return link;
  }

  statusLabels(row, target) {
    const c = this.copy;
    const labels = [Number.isFinite(row.precise_range_km) ?
      c.range + ' ' + this.km(row.precise_range_km) : c[row.state] ?? c.unavailable];
    if (target) labels.push(Number.isFinite(row.battery_soc_percent) ?
      c.soc + ' ' + row.battery_soc_percent + '%' : c.batteryMissing);
    return labels;
  }

  expireGroup(readings, started) {
    const active = readings.filter(row => row.state !== 'stale' && row.state !== 'unavailable');
    if (!active.length) return;
    this.expire({ valid_for_s: Math.min(...active.map(row => row.valid_for_s)) }, started, () => {
      this.choices.replaceChildren();
      this.output.textContent = this.copy.expired;
    });
  }

  presentAssignment(request, result, started) {
    const c = this.copy, { assignment, vehicles, target_percent: target } = result;
    const { state, choices, distance_km: distances } = assignment;
    const ids = new Set(vehicles.map(row => row.device_id));
    const matched = state === 'matched';
    if (ids.size !== vehicles.length || ids.size < 2 ||
        vehicles.some(row => !request.device_ids.includes(row.device_id)) ||
        !['matched', 'no_match', 'incomplete'].includes(state) || distances.length !== 2 ||
        choices.length !== (matched ? 2 : 0) || new Set(choices.map(row => row.device_id)).size !== choices.length ||
        choices.some((row, i) => row.ride_position !== i + 1 || !ids.has(row.device_id) || row.meets_plan !== true ||
          !Number.isFinite(row.margin_km) || row.margin_km < 0)) throw new Error('invalid_response');

    const summary = document.createDocumentFragment();
    summary.append(text('strong', c[state]));
    const plan = distances.map((km, i) => c.route + ' ' + (this.routes[i].slot + 1) + ' · ' +
      (Number.isFinite(km) ? this.km(km) : c.missing_distance));
    const checks = [c.extra + ' ' + this.km(result.reserve_km)];
    if (target) checks.push(c.soc + ' ≥ ' + target + '%');
    const checked = Date.parse(result.checked_at);
    if (Number.isFinite(checked)) checks.push(c.checked + ' ' + this.clock.format(checked));
    const planNote = document.createElement('div');
    if (!matched) planNote.append(text('span', plan.join(' / ')));
    planNote.append(text('small', checks.join(' · ')));
    summary.append(planNote);
    const links = choices.map((choice, index) => this.routeLink(index, choice, this.targets.get(choice.device_id), true));
    const notes = [];
    if (matched) notes.push(c.best);
    if (matched && assignment.has_unconfirmed) notes.push(c.pendingPairs);
    if (assignment.tied_count > 1) notes.push(assignment.tied_count + ' ' + c.ties);
    if (ids.size < request.device_ids.length) notes.push(c.shared);
    for (const row of vehicles) {
      const time = Date.parse(row.received_at);
      const info = [this.targets.get(row.device_id), ...this.statusLabels(row, target)];
      if (Number.isFinite(time)) info.push(c.observed + ' ' + this.clock.format(time));
      notes.push(info.join(' · '));
    }
    this.output.replaceChildren(summary);
    this.choices.replaceChildren(...links, ...notes.map(line => text('small', line)));
    this.expireGroup(vehicles, started);
  }
}
