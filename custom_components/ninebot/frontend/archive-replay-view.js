import { HistorySelection, MAX_SELECTED_ROUTES } from './history-selection.js';
import { LABELS } from './labels.js';
import { LocalTracks, hasEndpoints, trackKey } from './local-tracks.js';
import { ROUTE_COLORS, RouteMap, onRouteTap } from './route-map.js';
import { formatRideInterval, formatSamplePosition, formatTrackAuxiliary } from './trip-format.js';
import { mountArchiveScene } from './archive-replay-scene.js';
import { includeRideDay, rideDate, rideReading } from './ride-stage.js';
import { mountRideCollection } from './ride-collection.js';
import { RideSelectionQuestions } from './ride-selection-questions.js';
import { RecorderTimeline, observedWindow, positionAt } from './recorder-timeline.js';

export const REPLAY_COPY = {
  'zh-Hans': {
    rides: '行程', compare: '对比另一趟', stopComparing: '保留当前行程',
    pickComparison: '选择要对比的行程', fit: '显示全部', timeline: '已保存采样点',
    totals: '整程统计', selected: '所选合计', current: '当前', included: '已选', menu: '打开侧栏',
    archiveId: '共同行程编号', empty: '暂无可用轨迹', noRides: '这段日期没有已保存行程。',
    loadFailed: '无法读取本地档案', mapFailed: '无法加载本地地图', coords: '坐标',
    previous: '上一页', next: '下一页', pages: '页码', morePoints: '读取更多采样点',
    historyTime: '记录时间', historyEmpty: 'Recorder 在这段时间没有位置记录', historyLoading: '正在读取位置历史',
    historyFailed: '暂时无法读取位置历史', historyDense: '这段时间的记录过多', noFix: '无定位观测',
  },
  en: {
    rides: 'Rides', compare: 'Compare another ride', stopComparing: 'Keep current ride',
    pickComparison: 'Choose a ride to compare', fit: 'Fit routes', timeline: 'Saved points',
    totals: 'Whole-ride statistics', selected: 'Selected total', current: 'Current', included: 'Selected', menu: 'Open sidebar',
    archiveId: 'Shared archive ride ID', empty: 'No saved route to display', noRides: 'No saved rides in this date range.',
    loadFailed: 'Could not read the local archive', mapFailed: 'Could not load the local map', coords: 'Coordinates',
    previous: 'Previous', next: 'Next', pages: 'Pages', morePoints: 'Read more saved points',
    historyTime: 'Recorded time', historyEmpty: 'Recorder has no positions in this window', historyLoading: 'Reading position history',
    historyFailed: 'Position history is unavailable', historyDense: 'Too many observations in this window', noFix: 'No position',
  },
};

export function replayLocale(language) {
  return /^zh/i.test(language ?? '') ? 'zh-Hans' : 'en';
}

/** Shared full-page replay. Every private projection is owned by one mounted view. */
export function mountReplay(root, locale, { detail, readPositions, synthetic = false, onTrackError = () => {},
  readCollectionRide, confirmCollectionExport, getMapHass = () => null, getQuestionsHass, chooseComparisonDates }) {
  const copy = REPLAY_COPY[locale], labels = LABELS[locale];
  const stage = mountArchiveScene(root, locale, synthetic);
  const el = id => root.querySelector('#' + id);
  root.querySelector('main').lang = locale;
  for (const node of root.querySelectorAll('[data-copy]')) {
    const key = node.dataset.copy;
    node.textContent = copy[key] ?? labels[key];
  }
  el('fit').title = copy.fit;
  el('fit').setAttribute('aria-label', copy.fit);
  el('menu').setAttribute('aria-label', copy.menu);
  el('language').hidden = !synthetic;
  el('pages').setAttribute('aria-label', copy.pages);
  for (const [id, key] of [['previous', 'previous'], ['next', 'next'], ['more-points', 'morePoints']]) {
    el(id).textContent = copy[key];
  }

  const selection = new HistorySelection();
  const questions = getQuestionsHass && new RideSelectionQuestions();
  if (questions) el('statistics').append(questions.element);
  const archive = new LocalTracks(detail, () => render(false));
  const map = new RouteMap(() => showMap(false, copy.mapFailed), () => 0, chooseOnMap);
  stage.onSpeedChange = () => render(false);
  const observed = new RecorderTimeline(readPositions, () => render(true), () => {
    clear();
    onTrackError('unauthorized');
  });
  const source = document.createElement('button');
  source.type = 'button';
  source.className = 'stage-source';
  source.dataset.control = 'recorded-time';
  source.textContent = copy.historyTime;
  source.hidden = true;
  source.addEventListener('click', () => { pause(); observed.toggle(); });
  stage.parts.extra.append(source);
  const scrubbing = el('timeline'), picker = el('picker');
  const rideButtons = new Map(), rideChecks = new Map();
  const collection = mountRideCollection(el, locale, labels, { readRide: readCollectionRide, confirmExport: confirmCollectionExport, detail,
    changed: syncCollectionRows, replay: playCommute, onReadError: error => {
      clear();
      onTrackError(error?.translation_key ?? error?.code ?? error?.message);
    } });
  const number = new Intl.NumberFormat(locale);
  let clockFormat, clockZone;
  const metricRows = new Map();
  let rides = [], timer = null, comparingNext = false, epoch = 0, resetting = false;
  let overlay = null, linked = false, pendingRead = null;

  function makeRideButton(ride, activate) {
    const button = el('ride-template').content.firstElementChild.cloneNode(true);
    button.querySelector('strong').textContent = ride.vehicle_label;
    button.querySelector('.ride-time').textContent = formatRideInterval(ride.start_time, ride.end_time, locale);
    button.addEventListener('click', activate);
    onRouteTap(button, activate);
    return button;
  }

  function syncCollectionRows() {
    for (const { label, input, ride } of rideChecks.values()) {
      label.hidden = !collection.available() || !collection.selectable(ride);
      input.disabled = collection.working();
      input.checked = collection.selected(ride);
    }
  }

  function makeRideRow(ride, button) {
    const row = document.createElement('div');
    row.className = 'ride-row';
    const label = document.createElement('label');
    label.className = 'ride-check';
    const input = document.createElement('input');
    input.type = 'checkbox';
    input.setAttribute('aria-label', collection.label(ride));
    input.addEventListener('change', () => collection.select(ride, input.checked));
    label.append(input);
    rideChecks.set(trackKey(ride.device_id, ride), { label, input, ride });
    row.append(label, button);
    return row;
  }

  function setRideState(button, route, current) {
    const marker = button.querySelector('.marker');
    const status = button.querySelector('.ride-status');
    marker.textContent = route ? String(route.slot + 1) : '';
    marker.style.setProperty('--route-color', route ? ROUTE_COLORS[route.slot] : '');
    status.textContent = current ? copy.current : route ? copy.included : '';
    button.setAttribute('aria-pressed', String(current));
  }

  function routeTitle(route) {
    return `${route.slot + 1} · ${route.ride.vehicle_label} · ${formatRideInterval(
      route.ride.start_time, route.ride.end_time, locale)}`;
  }

  function closeRoutePicker() {
    picker.close();
    stage.parts.pick.focus({ preventScroll: true });
  }

  function chooseOnMap(keys) {
    if (picker.open || archive.busy) return;
    const { routes } = selection.snapshot(archive.tracks);
    const matches = routes.filter(route => keys.includes(route.key));
    const activate = route => {
      comparingNext = false;
      changeRide(route.ride);
      closeRoutePicker();
    };
    if (matches.length === 1) activate(matches[0]);
    else if (matches.length > 1) {
      const choices = matches.map(route => {
        const button = makeRideButton(route.ride, () => activate(route));
        setRideState(button, route, route.key === selection.primary);
        button.autofocus = route.key === selection.primary;
        return button;
      });
      el('choices').replaceChildren(...choices);
      picker.showModal();
    }
  }

  async function readTrack(ride, index = null, current = () => true) {
    const activeEpoch = epoch;
    pendingRead = archive.read(ride.device_id, ride, { current });
    await pendingRead;
    if (activeEpoch !== epoch || !current()) return;
    if (archive.error) {
      const error = archive.error;
      if (!synthetic) clear();
      onTrackError(error);
      return;
    }
    const key = trackKey(ride.device_id, ride);
    const item = archive.tracks.get(key);
    // Linked statistics come from the same canonical archive row as the Assistant or receipt.
    if (item && !linked) selection.update(item.summary);
    if (index !== null && key === selection.primary) selection.seek(index, archive.tracks);
    render(true);
  }

  async function playCommute(ride, current) {
    const key = trackKey(ride.device_id, ride);
    pause();
    await pendingRead;
    if (!current()) return;
    // Keep the existing map mounted until the selected ride's local geometry is ready.
    if (ride.detail_saved && !archive.tracks.has(key)) await readTrack(ride, null, current);
    if (!current()) return;
    if (!ride.detail_saved) archive.remove(key);
    comparingNext = false;
    selection.select(ride);
    selection.retainPrimary();
    selection.seek(0, archive.tracks);
    render(true);
    stage.close();
    el('map-heading').focus();
    if (selection.position(archive.tracks).count > 1) togglePlayback();
  }

  function changeRide(ride, index = null) {
    if (archive.busy) return;
    const key = trackKey(ride.device_id, ride);
    if (selection.primary === key) return;
    pause();
    const wasSelected = selection.selected.has(key);
    const saved = archive.tracks.get(key);
    if (wasSelected) selection.activate(key, archive.tracks);
    else if (!selection.select(saved?.summary ?? ride, comparingNext)) return;
    comparingNext = false;
    render(!wasSelected);
    if (!synthetic && ride.detail_saved === true && !saved) void readTrack(ride, index);
  }

  function comparisonCandidate() {
    return rides.find(ride => ride.ride_id && !selection.selected.has(trackKey(ride.device_id, ride)));
  }

  function toggleComparison() {
    if (el('compare').disabled) return;
    comparingNext = !comparingNext;
    pause();
    render(false);
    if (comparingNext && !linked && !comparisonCandidate()) chooseComparisonDates?.();
  }

  function keepCurrentRide() {
    if (archive.busy) return;
    comparingNext = false;
    selection.retainPrimary();
    render(true);
    el('compare').focus({ preventScroll: true });
  }

  function updateQuestions(routes = selection.snapshot().routes) {
    const hass = getQuestionsHass?.();
    questions?.update(routes, hass, locale, hass?.config?.time_zone);
  }

  function showMap(visible, message = '') {
    map.element.hidden = el('fit').disabled = !visible;
    el('map-message').hidden = visible;
    el('map-message').textContent = message;
  }

  function render(fit) {
    if (resetting) return;
    const { routes, primaryKey, replay, statistics } = selection.snapshot(archive.tracks);
    const active = routes.find(route => route.key === primaryKey);
    observed.select(!linked && readPositions ? observedWindow(active, routes) : null);
    source.hidden = !observed.window;
    source.setAttribute('aria-pressed', String(observed.active));
    const { track } = active ?? {};
    const mapped = routes.filter(route => route.track?.points.length);
    const comparing = routes.length > 1;
    const canAdd = (!linked && chooseComparisonDates) || comparisonCandidate();
    for (const [key, button] of rideButtons) {
      setRideState(button, routes.find(route => route.key === key), key === primaryKey);
      button.disabled = archive.busy;
    }
    el('compare').disabled = archive.busy || !active || (!comparingNext && (routes.length >= MAX_SELECTED_ROUTES || !canAdd));
    el('compare').textContent = comparingNext ? copy.pickComparison : copy.compare;
    el('compare').setAttribute('aria-pressed', String(comparingNext));
    stage.present(active?.ride, statistics.current, routes.length);
    el('keep-ride').hidden = !comparing;
    el('keep-ride').disabled = archive.busy;
    updateQuestions(routes);
    const activeText = active ? `${labels.active_route} · ${routeTitle(active)}` : '';
    if (el('active').textContent !== activeText) el('active').textContent = activeText;
    el('selected-heading').hidden = !comparing;
    for (const [key, [current, selected]] of metricRows) {
      current.textContent = rideReading(key, statistics.current[key], locale);
      selected.hidden = !comparing;
      if (!comparing) {
        selected.replaceChildren();
        continue;
      }
      const metric = statistics.selected[key];
      selected.textContent = rideReading(key, metric, locale);
      if (metric.value === null) {
        const coverage = document.createElement('small');
        coverage.textContent = labels.metric_coverage.replace('{known}', number.format(metric.count))
          .replace('{total}', number.format(routes.length));
        selected.append(coverage);
      }
    }

    const notes = [];
    if (hasEndpoints(track)) notes.push(labels.endpoints_only);
    else if (track?.kind === 'server_simplified' || track?.kind === 'single_point') notes.push(labels.simplified);
    else if (track && !track.points.length) notes.push(labels.saved_without_points);
    if (replay.count && !observed.active) notes.push(labels.playback_note);
    if (mapped.length) notes.push(labels.coordinate_note);
    el('quality').textContent = notes.join(' · ');
    el('more-points').hidden = observed.active || synthetic || !track || track.complete;
    el('more-points').disabled = archive.busy;

    const selected = observed.active ? observed.tracks.filter(track => track.points.length) : mapped;
    const speedTrack = stage.speedLayer(observed.active ? null : track, labels);
    const message = observed.active ? ({ loading: copy.historyLoading, empty: copy.historyEmpty,
      unavailable: copy.historyFailed, dense: copy.historyDense }[observed.state] ?? copy.historyEmpty)
      : archive.busy ? labels.loading : rides.length ? copy.empty : copy.noRides;
    showMap(selected.length > 0 || overlay !== null, message);
    if (selected.length || overlay) {
      const tracks = observed.active ? [...selected] : mapped.map(route => route.track);
      const slots = selected.map(route => route.slot);
      const titles = observed.active ? selected.map(t => t.title) : mapped.map(routeTitle);
      if (overlay) {
        tracks.push(overlay.track);
        slots.push(ROUTE_COLORS.length - 1);
        titles.push(overlay.title);
      }
      void map.update(tracks, getMapHass(), labels, slots, titles, speedTrack).then(() => {
        stage.parts.basemap.hidden = !map.renderer || !map.renderer.container;
      });
      if (fit) map.fit();
    } else {
      map.clear();
      stage.parts.basemap.hidden = true;
    }
    renderPlayback(replay, active?.slot);
  }

  function renderPlayback(replay, slot = selection.slots.get(selection.primary)) {
    if (observed.active) {
      const ready = observed.state === 'ready';
      stage.playback(false, false, '');
      el('sample').textContent = '';
      el('sample').hidden = true;
      el('transport').hidden = !ready;
      if (!ready) {
        scrubbing.value = '0';
        el('position').textContent = '';
        scrubbing.removeAttribute('aria-valuetext');
        return;
      }
      const { start, end } = observed.window;
      const zone = getMapHass()?.config?.time_zone ?? 'Asia/Shanghai';
      if (zone !== clockZone) {
        clockFormat = new Intl.DateTimeFormat(locale, { hour: '2-digit', minute: '2-digit', second: '2-digit', timeZone: zone });
        clockZone = zone;
      }
      const clock = clockFormat.format(new Date(observed.time * 1000));
      scrubbing.max = String(Math.ceil(end - start));
      scrubbing.value = String(Math.round(observed.time - start));
      el('timeline-label').textContent = copy.historyTime;
      const [first, ...others] = observed.tracks.map(track => ({ slot: track.slot,
        name: track.title, point: positionAt(track, observed.time) }));
      const available = [first, ...others].map(item => item.point ? item.name : item.name + ' · ' + copy.noFix);
      const reporting = Number(Boolean(first.point)) + others.filter(item => item.point).length;
      el('position').textContent = !reporting ? clock + ' · ' + copy.noFix :
        others.length ? clock + ' · ' + reporting + '/' + observed.tracks.length : clock;
      scrubbing.setAttribute('aria-valuetext', [clock, ...available].join(' · '));
      map.highlight(first.point, ROUTE_COLORS[first.slot], false, others.filter(item => item.point));
      return;
    }
    el('timeline-label').textContent = copy.timeline;
    const { index, count, point } = replay;
    el('transport').hidden = el('sample').hidden = !point;
    const playLabel = timer !== null ? labels.pause_points : labels.play_points;
    stage.playback(Boolean(point), timer !== null, playLabel);
    scrubbing.max = String(Math.max(0, count - 1));
    scrubbing.value = String(index);
    const auxiliary = formatTrackAuxiliary(point, labels);
    const sample = auxiliary ? ` · ${auxiliary}` : '';
    el('position').textContent = point ? `${index + 1} / ${count}` : '';
    const sequence = point ? `${labels.point_sequence} ${point.sequence}` : '';
    const peers = selection.replayPeers?.(archive.tracks) ?? [];
    const peerSamples = peers.map(({ slot, point }) => ` · ${'①②③④⑤'[slot]} #${point.sequence}`);
    scrubbing.setAttribute('aria-valuetext', formatSamplePosition(replay, peers, labels));
    el('sample').textContent = point ?
      `${sequence} · ${copy.coords} ${point.latitude.toFixed(5)}, ${point.longitude.toFixed(5)}${sample}${peerSamples.join('')}` : '';
    map.highlight(point, ROUTE_COLORS[slot], false, peers);
  }

  function pause() {
    if (timer === null) return;
    clearInterval(timer);
    timer = null;
    stage.playback(Boolean(selection.position(archive.tracks).count), false, labels.play_points);
  }

  function seek(index) {
    if (observed.active) {
      if (observed.state === 'ready') {
        observed.time = Math.min(observed.window.end, observed.window.start + Math.max(0, index));
        renderPlayback();
      }
      return;
    }
    renderPlayback(selection.seek(index, archive.tracks));
  }

  function togglePlayback() {
    if (observed.active) return;
    if (timer !== null) {
      pause();
      return;
    }
    const { index, count } = selection.position(archive.tracks);
    if (!count) return;
    timer = setInterval(() => {
      const current = selection.position(archive.tracks);
      if (current.index >= current.count - 2) pause();
      seek(current.index + 1);
    }, 450);
    if (index === count - 1) seek(0);
    else stage.playback(true, true, labels.pause_points);
  }

  function clear() {
    epoch++;
    pendingRead = null;
    linked = false;
    resetting = true;
    observed.clear();
    questions?.clear();
    pause();
    picker.close();
    stage.close();
    el('choices').replaceChildren();
    selection.clear();
    archive.clear();
    collection.clear();
    overlay = null;
    map.clear();
    rides = [];
    rideButtons.clear();
    rideChecks.clear();
    el('rides').replaceChildren();
    el('archive-id').replaceChildren();
    el('pages').hidden = true;
    el('page').replaceChildren();
    el('workspace').hidden = true;
    comparingNext = false;
    resetting = false;
    render(false);
  }

  function setPage(pageRides, { number: page = 1, previous = false, next = false, note = '', busy = false,
    restore = null, collectionScope = null } = {}) {
    el('rides').setAttribute('aria-busy', String(busy));
    if (rides !== pageRides) {
      rides = pageRides;
      rideButtons.clear();
      rideChecks.clear();
      const rows = [];
      let lastDay;
      for (const ride of rides) {
        const key = trackKey(ride.device_id, ride);
        if (!ride.ride_id || rideButtons.has(key)) continue;
        const button = makeRideButton(ride, () => {
          if (!rides.includes(ride) || archive.busy) return;
          changeRide(ride);
          stage.close();
        });
        const day = rideDate(ride.start_time, locale, 'Asia/Shanghai', 'day');
        if (day && lastDay !== day) {
          const heading = document.createElement('h3');
          heading.className = 'stage-day';
          heading.textContent = day;
          rows.push(heading);
        }
        lastDay = day;
        const timeLabel = button.querySelector('.ride-time');
        timeLabel.textContent = [
          rideDate(ride.start_time, locale, 'Asia/Shanghai', 'time'),
          rideReading('distance', { value: ride.distance_m, precision: ride.precision?.mileages ?? 0 }, locale),
        ].join(' · ');
        includeRideDay(timeLabel, day);
        rideButtons.set(key, button);
        rows.push(readCollectionRide && collectionScope ? makeRideRow(ride, button) : button);
      }
      el('rides').replaceChildren(...rows);
      if (!rows.length) {
        const empty = document.createElement('p');
        empty.className = 'note';
        empty.textContent = busy ? labels.loading : copy.noRides;
        el('rides').append(empty);
      }
      syncCollectionRows();
    }
    collection.setScope(collectionScope);
    el('workspace').hidden = false;
    el('startup').hidden = true;
    el('archive-id').textContent = note;
    el('pages').hidden = !(previous || next || page > 1);
    el('previous').disabled = busy || !previous;
    el('next').disabled = busy || !next;
    el('page').textContent = number.format(page);
    const first = rides.find(ride => ride.ride_id);
    const restored = restore && rides.find(ride => trackKey(ride.device_id, ride) === restore.key);
    if (!selection.primary && first) changeRide(restored || first, restored ? restore.index : null);
    else render(false);
    if (comparingNext && !busy && root.activeElement === el('rides')) {
      const candidate = comparisonCandidate();
      if (candidate) rideButtons.get(trackKey(candidate.device_id, candidate))?.focus();
    }
  }

  function setLinkedRides(ordered) {
    clear();
    linked = true;
    for (const ride of ordered) selection.select(ride, true);
    if (ordered.length) selection.activate(trackKey(ordered[0].device_id, ordered[0]));
    setPage(ordered);
  }

  function setOverlay(track, title) {
    if (!synthetic) return;
    overlay = track?.points.length ? { track, title } : null;
    render(true);
  }

  function bookmark() {
    return selection.primary && { key: selection.primary, index: selection.position(archive.tracks).index };
  }

  stage.onDismiss = () => {
    if (comparingNext) { comparingNext = false; render(false); }
  };
  el('compare').addEventListener('click', toggleComparison);
  onRouteTap(el('compare'), toggleComparison);
  el('keep-ride').addEventListener('click', keepCurrentRide);
  onRouteTap(el('keep-ride'), keepCurrentRide);
  el('fit').addEventListener('click', () => map.fit());
  onRouteTap(el('fit'), () => map.fit());
  el('play').addEventListener('click', togglePlayback);
  onRouteTap(el('play'), togglePlayback);
  el('cancel').addEventListener('click', closeRoutePicker);
  onRouteTap(el('cancel'), closeRoutePicker);
  picker.addEventListener('cancel', event => {
    event.preventDefault();
    closeRoutePicker();
  });
  el('more-points').addEventListener('click', () => {
    if (!archive.busy && selection.primary) {
      pause();
      void readTrack(selection.selected.get(selection.primary));
    }
  });
  picker.addEventListener('close', () => { if (!picker.open) el('choices').replaceChildren(); });
  scrubbing.addEventListener('pointerdown', pause);
  scrubbing.addEventListener('input', () => {
    pause();
    seek(scrubbing.valueAsNumber);
  });
  for (const key of ['distance', 'duration', 'energy', 'energy_intensity', 'average_speed']) {
    const row = el('metrics').insertRow();
    const label = document.createElement('th');
    label.scope = 'row';
    label.textContent = labels[key];
    row.append(label);
    const current = row.insertCell();
    current.className = 'current';
    const selected = row.insertCell();
    selected.className = 'selected';
    metricRows.set(key, [current, selected]);
  }
  map.element.className = 'route-map';
  el('viewport').append(map.element);
  const status = message => {
    el('startup').hidden = !message;
    el('startup').textContent = message;
  };
  function openFilters() {
    el('archive-controls').closest('details').open = true;
    stage.open('library');
  }
  return { el, openLibrary: () => stage.open('library'), openFilters, isComparing: () => comparingNext && !linked,
    clear, setPage, setLinkedRides, setOverlay,
    pause, readTrack, status, bookmark, updateQuestions };
}
