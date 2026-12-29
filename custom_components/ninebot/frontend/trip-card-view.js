/** Map-first ride library. The card controller owns all reads and playback. */
import { formatEntityLabel, formatRideInterval } from './trip-format.js';
import { digits, yesterdayDates } from './trip-browser.js';
import { hasEndpoints, trackKey } from './local-tracks.js';
import { ROUTE_COLORS, onRouteTap } from './route-map.js';
import { MAX_SELECTED_ROUTES, rideInsights } from './history-selection.js';
import { RideStage, includeRideDay, rideDate, rideReading, stageCopy, stageStyles, yesterdayLabel } from './ride-stage.js';
import { RideSelectionQuestions } from './ride-selection-questions.js';
import { RideReview } from './ride-review.js';
import { RideDeparture } from './ride-departure.js';
import { observedWindow, recordedButton, recordedRoutes, recordedTimeText, renderRecordedRail } from './recorder-timeline.js';
import { readRideLedger, ledgerRange } from './ride-ledger.js';
import { downloadFile } from './download-file.js';
import { TrackCsvDownload } from './track-csv.js';
import { RideSelectionExport } from './ride-selection-export.js';
import { SharedFootprints } from './shared-footprints.js';

function element(tag, className = '', text = '') {
  const node = document.createElement(tag);
  node.className = className;
  node.textContent = text;
  return node;
}

function button(text, action, control, className = '') {
  const node = element('button', className, text);
  node.type = 'button';
  node.dataset.control = control;
  node.addEventListener('click', action);
  return node;
}

function nameControl(node, name) {
  node.title = name;
  node.setAttribute('aria-label', name);
}

function iconButton(icon, glyph, action, control, className) {
  const node = button('', action, control, className);
  const symbol = element('ha-icon', '', glyph);
  symbol.setAttribute('icon', icon);
  symbol.setAttribute('aria-hidden', 'true');
  node.append(symbol);
  return node;
}

const BASE_METRICS = ['distance', 'duration', 'energy'];

function metricsTable() {
  const node = element('table', 'ride-statistics');
  const caption = element('caption', 'ride-visually-hidden');
  const head = node.createTHead().insertRow();
  const metricColumn = element('th'), current = element('th'), selection = element('th', 'selection-column');
  metricColumn.scope = current.scope = selection.scope = 'col';
  head.append(metricColumn, current, selection);
  const body = node.createTBody();
  const rows = [...BASE_METRICS, 'energy_intensity', 'average_speed'].map(key => {
    const row = body.insertRow(), label = element('th', 'metric-label');
    label.scope = 'row';
    row.append(label);
    const current = row.insertCell(), selected = row.insertCell();
    current.className = 'current-value';
    selected.className = 'selected-value selection-column';
    return { key, label, current, selected };
  });
  node.prepend(caption);
  return { node, caption, metricColumn, current, selection, rows };
}

export class TripCardView {
  constructor(card) {
    this.card = card;
    this.chips = new Map();
    const shell = element('ha-card');
    card.shadowRoot.append(shell);
    this.stage = new RideStage(shell, this.language);
    this.stage.onSpeedChange = () => this.renderMap(card.labels());
    stageStyles(card.shadowRoot);
    const p = this.stage.parts;
    const title = element('h2', 'stage-custom-title');
    shell.prepend(title);
    const activeRoute = element('span', 'ride-visually-hidden');
    activeRoute.setAttribute('role', 'status');
    activeRoute.setAttribute('aria-atomic', 'true');
    p.status.after(activeRoute);

    const fit = iconButton('mdi:fit-to-screen-outline', '⌖', () => card.fitRoutes(), 'fit', 'map-tool');
    const follow = iconButton('mdi:crosshairs-gps', '◎', () => card.toggleFollow(), 'follow', 'map-tool');
    p.tools.append(fit, follow);
    card.routeMap.element.className = 'map-surface';
    p.viewport.prepend(card.routeMap.element);
    this.footprints = new SharedFootprints(this.stage, card.routeMap, (keys, origin) => this.chooseRoute(keys, origin));
    const source = button('', () => card.observed.toggle(), 'recorded-time', 'stage-source');
    p.extra.append(source);
    p.slider.dataset.control = 'scrub';
    p.slider.addEventListener('input', () => card.seek(p.slider.valueAsNumber));
    p.slider.addEventListener('change', () => card.seek(p.slider.valueAsNumber));

    const picker = element('dialog', 'stage-feature route-picker'), pickerTitle = element('h3');
    pickerTitle.id = 'route-picker-title';
    picker.setAttribute('aria-labelledby', pickerTitle.id);
    const choices = element('div', 'pin-choices'), cancel = button('', () => picker.close(), 'dismiss-picker');
    picker.append(pickerTitle, choices, cancel);
    shell.append(picker);
    picker.addEventListener('close', () => {
      if (picker.open) return;
      choices.replaceChildren();
      if (this.returnToChoice) {
        const target = this.returnToChoice.isConnected ? this.returnToChoice : p.pick;
        target.focus({ preventScroll: true });
      }
      this.returnToChoice = null;
    });

    const filters = element('details', 'filters'), range = element('summary');
    const filterText = element('strong'), dates = element('small'), toolbar = element('div', 'stage-filter-fields');
    range.append(filterText, dates);
    filters.append(range, toolbar);
    const coverage = element('p', 'note'), items = element('div', 'items'), pager = element('nav', 'pager');
    const yesterday = button('', () => void card.browser.readRange(...yesterdayDates()), 'yesterday');
    const compareToggle = button('', () => {
      this.comparing = !this.comparing;
      this.renderLibrary(card.labels());
    }, 'compare-mode');
    onRouteTap(compareToggle, () => compareToggle.click());
    const actions = element('div', 'quick');
    actions.append(yesterday, compareToggle);
    p.library.append(actions, filters, coverage, items, pager);
    this.stage.onDismiss = () => {
      this.review.close();
      if (this.comparing) {
        this.comparing = false;
        this.renderLibrary(card.labels());
      }
    };

    const selection = element('div', 'selection-tools'), selectionLabel = element('span', 'note');
    const keep = button('', () => { card.keepCurrentRide(); p.close.focus({ preventScroll: true }); }, 'keep-current');
    selection.append(selectionLabel, keep);
    const compare = element('div', 'compare-list');
    const interval = element('p', 'note interval'), metrics = metricsTable();
    const quality = element('p', 'note route-note'), more = element('div');
    this.questions = new RideSelectionQuestions();
    this.departure = new RideDeparture(key => {
      if (card.busy || !card.selection.selected.has(key)) return;
      card.activate(key);
      this.stage.close();
    });
    this.review = new RideReview();
    this.portable = new RideSelectionExport(() => ({ hass: card.browser.active && !card.pageHidden &&
      !card.suspended ? card.browser.hass : null, epoch: card.browser.epoch }));
    this.trackExport = new TrackCsvDownload(card.tracks.invoke, ride => this.trackExportScope(ride),
      () => card.labels());
    p.details.append(interval, selection, compare, metrics.node, quality, more,
      this.departure.element, this.review.element, this.portable.element, this.trackExport.element, this.questions.element);

    this.ui = { title, messages: p.status, activeRoute, picker, pickerTitle, choices, cancel, placeholder: p.placeholder,
      mapTools: p.tools, fit, follow, interval, compare, compareToggle, metrics, selection, selectionLabel, keep,
      source, slider: p.slider, quality,
      more, coverage, yesterday, range, filterText, dates, toolbar, items, pager };
  }

  get language() {
    return this.card.browser.hass?.locale?.language ?? this.card.browser.hass?.language ?? 'en';
  }

  get timeZone() {
    return this.card.browser.hass?.config?.time_zone ?? 'Asia/Shanghai';
  }

  number(value, precision, unit = '') {
    if (!Number.isFinite(value)) return '—';
    const places = value === 0 ? 0 : digits(precision);
    const number = new Intl.NumberFormat(this.language, {
      minimumFractionDigits: places, maximumFractionDigits: places,
    }).format(value);
    return unit ? `${number} ${unit}` : number;
  }

  timestamp(value) {
    if (!value || !Number.isFinite(Date.parse(value))) return '';
    return new Intl.DateTimeFormat(this.language, {
      timeZone: this.timeZone, dateStyle: 'medium', timeStyle: 'short',
    }).format(new Date(value));
  }

  reading(key, metric) {
    return rideReading(key, metric, this.language);
  }

  renderMetrics(labels, { current, selected }, rideCount) {
    const { metrics } = this.ui;
    const comparing = rideCount > 1;
    metrics.caption.textContent = labels.ride_statistics;
    metrics.metricColumn.textContent = labels.ride_metric;
    metrics.current.textContent = labels.active_route;
    metrics.selection.hidden = !comparing;
    metrics.selection.textContent = labels.selected_rides;
    for (const row of metrics.rows) {
      const { key } = row;
      row.label.textContent = labels[key];
      row.current.textContent = this.reading(key, current[key]);
      row.selected.hidden = !comparing;
      if (!comparing) {
        row.selected.replaceChildren();
        continue;
      }
      const metric = selected[key];
      row.selected.textContent = this.reading(key, metric);
      if (metric.value === null) {
        const coverage = labels.metric_coverage
          .replace('{known}', this.number(metric.count, 0))
          .replace('{total}', this.number(rideCount, 0));
        row.selected.append(element('small', 'metric-coverage', coverage));
      }
    }
  }

  updatePlayback(labels = this.card.labels()) {
    const { card, ui } = this;
    if (card.resetting) return;
    const ready = card.observed.active && card.observed.state === 'ready';
    ui.follow.hidden = !ready || card.routeMap.renderer?.canFollow === false;
    nameControl(ui.follow, labels.follow_playback);
    ui.follow.setAttribute('aria-pressed', String(Boolean(ready && card.follow)));
    renderRecordedRail(this.stage, card.observed, card.routeMap, this.language, this.timeZone, ROUTE_COLORS, card.follow);
  }

  renderFilters(labels) {
    const { ui, card } = this, { browser, busy } = card;
    if (ui.yesterday.lang !== this.language) {
      ui.yesterday.lang = this.language;
      ui.yesterday.textContent = yesterdayLabel(this.language);
    }
    ui.yesterday.disabled = busy || !browser.selected.size;
    ui.filterText.textContent = labels.filters;
    ui.dates.textContent = `${browser.start} – ${browser.end}`;
    const fragment = document.createDocumentFragment();
    if (browser.targets.length > 1) {
      const vehicles = element('div', 'vehicle-filters');
      browser.targets.forEach((target, index) => {
        const label = element('label', 'vehicle-filter', target.name ?? formatEntityLabel(browser.hass,
          browser.hass?.states?.[target.entity], target.entity ?? target.device_id));
        const input = element('input');
        input.type = 'checkbox';
        input.checked = browser.selected.has(index);
        input.disabled = busy;
        input.dataset.control = `vehicle:${index}`;
        input.addEventListener('change', () => {
          browser.select(index, input.checked);
          // Changing the vehicle clears private data; keep the picker at the control the user chose.
          this.stage.open('library');
          const selected = ui.toolbar.querySelector(`[data-control="vehicle:${index}"]`);
          (selected && !selected.disabled ? selected : ui.range).focus({ preventScroll: true });
        });
        label.prepend(input);
        vehicles.append(label);
      });
      fragment.append(vehicles);
    }
    const dates = element('div', 'date-fields');
    for (const [key, title] of [['start', labels.start_date], ['end', labels.end_date]]) {
      const label = element('label', '', title), input = element('input');
      input.type = 'date';
      input.value = browser[key];
      input.required = true;
      input.disabled = busy;
      input.dataset.control = key;
      input.addEventListener('change', () => {
        if (input.value) browser.dates(key === 'start' ? input.value : browser.start,
          key === 'end' ? input.value : browser.end);
      });
      label.append(input);
      dates.append(label);
    }
    const quick = element('div', 'quick');
    for (const kind of ['last_7', 'last_30', 'previous_month', 'next_month', 'recent']) {
      const control = button(labels[kind], () => browser.range(kind), kind);
      control.disabled = busy;
      quick.append(control);
    }
    const refresh = button(labels.refresh, () => void card.refreshLocal(), 'refresh', 'apply');
    refresh.disabled = busy || browser.start > browser.end || !browser.selected.size;
    const device = browser.selected.size === 1 ? browser.resolved.get([...browser.selected][0]) : null;
    const ledger = button(labels.ledger_export, () => void this.exportLedger(device), 'ledger');
    const calendar = button(labels.ledger_calendar, () => void this.exportLedger(device, 'ics'), 'calendar-export');
    const valid = device && ledgerRange(browser.start, browser.end);
    const result = this.ledger?.current() ? this.ledger : null;
    ledger.disabled = calendar.disabled = !valid || busy || result?.pending === true;
    const note = element('small', 'note', !valid ? labels.ledger_scope :
      result?.pending ? labels.loading : result?.message ?? '');
    note.setAttribute('role', 'status');
    ui.toolbar.replaceChildren(fragment, dates, quick, refresh, ledger, calendar, note);
  }

  updateLedgerScope(event) {
    const state = this.ledger;
    if (!state?.pending) return;
    const row = event.vehicles?.find(item => item.device_id === state.device);
    const changed = event.type === 'changed' && (row || !event.vehicles?.length);
    const replaced = event.type === 'baseline' && (!row || row.selection_version !== state.revision);
    if (changed || replaced || ['denied', 'unavailable', 'retrying'].includes(event.type)) {
      state.retired = true;
    }
  }

  async exportLedger(device, format = 'csv') {
    const browser = this.card.browser, { start, end, epoch, hass } = browser;
    const index = [...browser.selected][0], actor = hass?.user?.id, connection = hass?.connection;
    const state = { device, revision: browser.streams.find(row => row.device === device)?.revision,
      pending: true, retired: false, message: '' };
    const current = () => !state.retired && browser.current(epoch) && !document.hidden && !this.card.suspended &&
      browser.hass?.connected !== false && !!actor && browser.hass?.user?.id === actor &&
      browser.hass?.connection === connection && browser.start === start && browser.end === end &&
      browser.selected.size === 1 && browser.selected.has(index) && browser.resolved.get(index) === device;
    if (!current() || !device || (this.ledger?.pending && this.ledger.current())) return;
    state.current = current;
    this.ledger = state;
    this.card.render();
    try {
      const copy = this.card.labels();
      const { count, file, partial } = await readRideLedger({ device, start, end, current,
        format, locale: this.language, labels: copy,
        read: data => browser.invoke('get_recorded_trips', data) });
      if (!current()) return;
      if (file) {
        const stamp = new Date().toISOString().slice(0, 19).replaceAll(':', '-');
        downloadFile(file, `ninebot-rides_${start}_${end}_${stamp}Z.${format}`);
      }
      state.message = file ? copy.ledger_saved.replace('{count}', String(count)) : copy.empty;
      if (partial) state.message += ' ' + copy.ledger_partial;
    } catch (error) {
      const copy = this.card.labels();
      state.message = error?.message === 'ledger_limit' ? copy.ledger_limit : copy.read_error;
    } finally {
      state.pending = false;
      if (this.ledger === state && current()) this.card.render();
    }
  }

  trackExportScope(ride) {
    const { card } = this, { browser, locations } = card;
    const { epoch, hass } = browser;
    const device = ride.device_id, key = trackKey(device, ride);
    const scope = locations.get(device), grant = scope?.grant, version = scope?.version;
    return () => !!grant && !!version && !!hass?.user?.id && browser.current(epoch) &&
      !document.hidden && !card.pageHidden && !card.suspended && card.selection.primary === key &&
      browser.hass?.user?.id === hass.user.id && browser.hass?.connection === hass.connection &&
      locations.get(device) === scope && scope.grant === grant && scope.version === version;
  }

  renderMessages(labels) {
    const { card, ui } = this;
    const states = [];
    const error = card.browser.error || card.tracks.error;
    if (error) states.push(element('p', 'error', labels[error] ?? labels.track_error));
    const locationProblem = card.locations.get(card.activeRide?.device_id)?.problem;
    if (locationProblem && card.tracks.tracks.size) states.push(element('p', 'note', labels[locationProblem]));
    if (card.busy) states.push(element('p', 'note', labels.loading));
    if (card.pendingUpdates) {
      const refresh = button(labels.history_updated, () => void card.refreshLocal(), 'latest', 'apply');
      refresh.disabled = card.busy;
      states.push(refresh);
    }
    if (card.feedStatus) states.push(element('p', 'note', labels[card.feedStatus]));
    ui.messages.replaceChildren(...states);
  }

  renderLibrary(labels) {
    const { card, ui } = this;
    const { page, pageNumber } = card.browser;
    const copy = stageCopy(this.language);
    ui.compareToggle.textContent = copy.compare;
    ui.compareToggle.hidden = !card.selection.primary;
    ui.compareToggle.setAttribute('aria-pressed', String(Boolean(this.comparing)));
    ui.coverage.textContent = page ? [
      [labels.enumerated, page.coverage.enumerated_months],
      [labels.partial, page.coverage.partial_months],
      [labels.missing, page.coverage.missing_months],
      [labels.unknown, page.coverage.unknown_months],
    ].filter(([, rows]) => rows?.length).map(([label, rows]) => `${label} ${rows.length}`).join(' · ') : '';
    const rows = page?.rides ?? [];
    const scroll = ui.items.scrollTop;
    const visibleRows = [];
    let lastDay;
    rows.forEach((ride, index) => {
      const key = trackKey(ride.device_id, ride), row = element('article', 'ride stage-row');
      const selected = card.selection.selected.has(key);
      const choose = button('', () => {
        if (card.busy) return;
        if (this.comparing && selected) { card.activate(key); }
        else card.choose(ride, Boolean(this.comparing));
        this.stage.close();
      }, `ride:${key}`, 'choose stage-ride');
      onRouteTap(choose, () => choose.click());
      const time = this.timestamp(ride.start_time);
      const metrics = rideInsights([ride]);
      const day = rideDate(ride.start_time, this.language, this.timeZone, 'day');
      if (day && day !== lastDay) visibleRows.push(element('h4', 'stage-day', day));
      lastDay = day;
      const identity = element('span');
      const clock = element('small', '', rideDate(ride.start_time, this.language, this.timeZone, 'time'));
      includeRideDay(clock, day);
      identity.append(element('strong', '', ride.vehicle_label), clock);
      choose.append(identity, element('span', '', this.reading('distance', metrics.distance)));
      // Disabled actions stay focusable when the current archive read rerenders the library.
      choose.setAttribute('aria-disabled', String(card.busy));
      choose.setAttribute('aria-pressed', String(key === card.selection.primary));
      choose.addEventListener('keydown', event => {
        const next = index + (event.key === 'ArrowDown' ? 1 : event.key === 'ArrowUp' ? -1 : 0);
        if (next === index || !rows[next]) return;
        event.preventDefault();
        ui.items.querySelectorAll('.choose')[next]?.focus();
      });
      const overlay = button(selected ? '−' : '+',
        () => selected ? card.removeRide(key) : card.choose(ride, true), `overlay:${key}`, 'overlay');
      onRouteTap(overlay, () => overlay.click());
      nameControl(overlay, [selected ? labels.remove_track : labels.compare, ride.vehicle_label, time]
        .filter(Boolean).join(' · '));
      overlay.setAttribute('aria-pressed', String(selected));
      if (selected) overlay.style.setProperty('--route-color', this.routeColor(key));
      const selectionFull = card.selection.selected.size >= MAX_SELECTED_ROUTES;
      overlay.setAttribute('aria-disabled', String(card.busy || (!selected && selectionFull)));
      overlay.hidden = !this.comparing;
      row.append(choose, overlay);
      visibleRows.push(row);
    });
    ui.items.replaceChildren(...visibleRows);
    if (page && !rows.length) ui.items.append(element('p', 'note empty', labels.empty));
    ui.items.scrollTop = scroll;
    const previous = button(labels.previous_page, () => card.browser.showPage(pageNumber - 1), 'previous');
    previous.disabled = card.busy || !card.browser.pages.has(pageNumber - 1);
    const next = button(labels.next, () => void card.browser.read(page.next_cursor), 'next');
    next.disabled = card.busy || !page?.next_cursor;
    ui.pager.replaceChildren(...(page && (page.next_cursor || pageNumber > 1) ?
      [previous, element('span', 'note', `${labels.page} ${pageNumber}`), next] : []));
  }

  routeColor(key) {
    return ROUTE_COLORS[this.card.selection.slots.get(key)];
  }

  routeTitle(key) {
    const { selection } = this.card;
    const ride = selection.selected.get(key);
    return [selection.slots.get(key) + 1, ride.vehicle_label, this.timestamp(ride.start_time)]
      .filter(Boolean).join(' · ');
  }

  chooseRoute(keys, origin = this.stage.parts.pick) {
    const { card, ui } = this;
    if (ui.picker.open || card.busy) return;
    const options = keys.filter(key => card.selection.selected.has(key)).map(key => {
      const option = button(this.routeTitle(key), () => {
        ui.picker.close();
        card.activate(key);
      }, `pick:${key}`);
      onRouteTap(option, () => option.click());
      option.setAttribute('aria-pressed', String(key === card.selection.primary));
      return option;
    });
    if (!options.length) return;
    this.returnToChoice = origin;
    ui.pickerTitle.textContent = origin === this.stage.parts.pick ? card.labels().choose_route : card.labels().footprint_choose;
    (options.find(node => node.getAttribute('aria-pressed') === 'true') ?? options[0]).autofocus = true;
    ui.choices.replaceChildren(...options);
    ui.picker.showModal();
  }

  dismissRouteChoices() {
    this.returnToChoice = null;
    this.footprints.clear();
    this.comparing = false;
    this.stage.close();
    if (this.ui.picker.open) this.ui.picker.close();
    this.ui.choices.replaceChildren();
  }

  removeFromComparison(key) {
    const { card, ui } = this;
    card.removeRide(key);
    if (card.selection.selected.has(key)) return;
    if (card.selection.selected.size < 2) { this.stage.parts.close.focus({ preventScroll: true }); return; }
    const next = this.chips.get(card.selection.primary)?.focus ??
      [...ui.items.querySelectorAll('.choose')].find(row => row.dataset.control === `ride:${key}`) ??
      ui.range;
    next.focus({ preventScroll: true });
  }

  renderRouteChips(labels, routes, primaryKey) {
    const { card, ui } = this;
    ui.selection.hidden = routes.length < 2;
    ui.selectionLabel.textContent = labels.selection_count
      .replace('{count}', this.number(routes.length, 0))
      .replace('{limit}', this.number(MAX_SELECTED_ROUTES, 0));
    ui.keep.textContent = labels.keep_current_ride;
    ui.keep.disabled = card.busy;
    for (const [key, chip] of this.chips) {
      if (!card.selection.selected.has(key)) {
        chip.node.remove();
        this.chips.delete(key);
      }
    }
    for (const { key, ride, slot } of routes) {
      let chip = this.chips.get(key);
      if (!chip) {
        const node = element('div', 'route-chip');
        const focus = button('', () => card.activate(key), `focus:${key}`, 'focus-track');
        const badge = element('span', 'swatch');
        const text = element('span', 'chip-text');
        focus.append(badge, text);
        const remove = button('×', () => this.removeFromComparison(key), `remove:${key}`, 'remove-track');
        node.append(focus, remove);
        chip = { node, focus, badge, text, remove };
        this.chips.set(key, chip);
        ui.compare.append(node);
      }
      const title = this.routeTitle(key);
      if (chip.focus.title !== title) {
        chip.node.style.setProperty('--route-color', ROUTE_COLORS[slot]);
        chip.badge.textContent = String(slot + 1);
        chip.text.textContent = ride.vehicle_label;
        const time = this.timestamp(ride.start_time);
        if (time) chip.text.append(element('small', '', time));
        nameControl(chip.focus, title);
      }
      nameControl(chip.remove, `${labels.remove_track} · ${title}`);
      chip.focus.setAttribute('aria-pressed', String(key === primaryKey));
      chip.focus.disabled = chip.remove.disabled = card.busy;
    }
  }

  updateQuestions(routes = this.card.selection.snapshot().routes) {
    const { card } = this;
    const hass = card.browser.active && !card.pageHidden && !card.suspended ? card.browser.hass : null;
    this.review.update(routes, card.selection.primary, hass, this.language);
    this.departure.update(routes, hass, card.browser.streams, this.language, this.timeZone);
    this.questions.update(routes, hass, this.language, this.timeZone);
  }

  renderMap(labels) {
    const { card, ui } = this;
    const { primaryKey, routes, statistics } = card.selection.snapshot(card.tracks.tracks);
    const active = routes.find(route => route.key === primaryKey);
    const { ride, track } = active ?? {};
    const permitted = routes.filter(route => card.locations.get(route.ride.device_id)?.grant);
    this.footprints.update(permitted, labels, this.language, primaryKey);
    if (ui.picker.open && this.returnToChoice && !this.returnToChoice.isConnected) {
      ui.picker.close();
      ui.choices.replaceChildren();
    }
    card.observed.select(permitted.includes(active) ? observedWindow(active, permitted) : null);
    const clock = recordedTimeText(this.language);
    const observationMessage = recordedButton(ui.source, card.observed, clock);
    const mapped = recordedRoutes(routes, card.observed);
    const visible = mapped.length > 0 && !card.mapError;
    const locationProblem = card.locations.get(ride?.device_id)?.problem;
    card.routeMap.element.hidden = !visible;
    ui.mapTools.hidden = !visible;
    ui.placeholder.hidden = visible;
    ui.placeholder.textContent = card.mapError ? labels.map_error : locationProblem ? labels[locationProblem] : observationMessage ? observationMessage : track && !track.points.length ?
      labels.saved_without_points : ride?.detail_saved === false ? labels.detail_missing :
        card.busy ? labels.loading : labels.map_placeholder;
    nameControl(ui.fit, labels.fit_routes);
    const title = ride ? this.routeTitle(primaryKey) : '';
    this.stage.present(ride, statistics.current, routes.length, title, this.timeZone);
    ui.metrics.node.hidden = !ride;
    ui.interval.textContent = ride ?
      formatRideInterval(ride.start_time, ride.end_time, this.language, this.timeZone) : '';
    this.renderMetrics(labels, statistics, routes.length);
    ui.compare.hidden = routes.length < 2;
    const announcement = title ? `${labels.active_route} · ${title}` : '';
    if (ui.activeRoute.textContent !== announcement) ui.activeRoute.textContent = announcement;
    ui.slider.setAttribute('aria-label', [clock.historyTime, title].filter(Boolean).join(' · '));
    ui.cancel.textContent = labels.cancel;
    ui.compare.setAttribute('role', 'group');
    ui.compare.setAttribute('aria-label', labels.map);
    this.renderRouteChips(labels, routes, primaryKey);
    this.updateQuestions(routes);
    this.portable.update(routes, primaryKey, this.language);
    const notes = [];
    if (track) {
      notes.push(`${labels.track_points} ${track.valid_read}/${track.total ?? '—'}`);
      if (hasEndpoints(track)) notes.push(labels.endpoints_only);
      else if (track.kind === 'server_simplified' || track.kind === 'single_point') notes.push(labels.simplified);
      if (track.kind === 'server_simplified' && track.windowDays) {
        notes.push(labels.detail_window.replace('{days}', this.number(track.windowDays, 0)));
      }
      if (track.partial) notes.push(labels.partial_archive);
      if (track.capped) notes.push(labels.display_limit);
    }
    if (visible) notes.push(labels.coordinate_note);
    ui.quality.textContent = notes.join(' · ');
    this.trackExport.update(card.locations.get(ride?.device_id)?.grant ? ride : null, card.busy);
    if (ride && ride.detail_saved !== false && (!track?.complete || track.stale || card.mapError)) {
      const more = button(track && !track.complete && !track.stale ? labels.more_track : labels.show_track,
        () => void card.readRoute(ride), 'route');
      more.disabled = card.busy;
      ui.more.replaceChildren(more);
    } else {
      ui.more.replaceChildren();
    }
    const rendered = visible ? mapped : [];
    const slots = rendered.map(route => route.slot);
    const notesText = ui.quality.textContent;
    const speedTrack = this.stage.speedLayer(visible && rendered.some(route => route.track === track) ? track : null, labels);
    void card.routeMap.update(rendered.map(route => route.track), card.browser.hass, labels, slots,
      rendered.map(route => this.routeTitle(route.key)), speedTrack).then(() => {
      this.stage.parts.basemap.hidden = !card.routeMap.renderer?.container || !card.selection.primary;
      this.updatePlayback();
      if (visible && card.routeMap.renderer?.simplified && ui.quality.textContent === notesText && !track?.capped) {
        ui.quality.textContent = `${notesText} · ${labels.display_limit}`;
      }
    });
    this.updatePlayback(labels);
  }

  render(labels) {
    const { card, ui } = this;
    const active = card.shadowRoot.activeElement?.dataset.control;
    this.stage.setLocale(this.language);
    ui.title.textContent = card.browser.config.title ?? '';
    ui.title.hidden = !ui.title.textContent;
    this.renderFilters(labels);
    this.renderMessages(labels);
    this.renderLibrary(labels);
    this.renderMap(labels);
    if (active && card.shadowRoot.activeElement?.dataset.control !== active) {
      [...card.shadowRoot.querySelectorAll('[data-control]')].find(node =>
        node.dataset.control === active)?.focus({ preventScroll: true });
    }
  }
}
