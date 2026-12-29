/** Compare only the saved samples already held by the selected rides. */
import { hasEndpoints } from './local-tracks.js';

const GRID_WIDTH = 2 ** 16;
const MAX_MERCATOR_LATITUDE = 85.0511287798;
const PAGE_SIZE = 8;

function cellAt({ latitude, longitude }) {
  if (!Number.isFinite(latitude) || !Number.isFinite(longitude) ||
      Math.abs(latitude) > MAX_MERCATOR_LATITUDE || Math.abs(longitude) > 180) return null;
  // The fixed Web Mercator tile grid is independent of the live map's zoom.
  const sine = Math.sin(latitude * Math.PI / 180);
  const column = Math.min(GRID_WIDTH - 1, Math.floor((longitude + 180) / 360 * GRID_WIDTH));
  const row = Math.max(0, Math.min(GRID_WIDTH - 1,
    Math.floor((0.5 - Math.log((1 + sine) / (1 - sine)) / (4 * Math.PI)) * GRID_WIDTH)));
  return row * GRID_WIDTH + column;
}

function observedCells(points) {
  const cells = new Map();
  let usable = 0;
  for (const point of points) {
    const cell = cellAt(point);
    if (cell === null) continue;
    usable++;
    if (!cells.has(cell)) cells.set(cell, point);
  }
  if (usable < 2) cells.clear();
  return { cells, usable };
}

function visitSamples(routes, visit) {
  const coverage = { sampled: 0, endpoints: 0, incomplete: 0, unavailable: 0, gaps: 0 };
  for (const route of routes) {
    const { track } = route;
    if (track?.kind === 'recorder_observations') continue;
    if (track && (track.stale || !track.complete || track.capped || track.partial)) {
      coverage.incomplete++;
    } else if (hasEndpoints(track) || track?.points.length === 1) {
      coverage.endpoints++;
    } else if (track?.kind === 'server_simplified') {
      coverage.incomplete++;
    } else if (track?.kind === 'sampled_unverified' && track.points.length && Number.isInteger(track.total)) {
      const { cells, usable } = observedCells(track.points);
      if (cells.size) {
        visit(route, cells);
        coverage.sampled++;
        if (track.valid_read < track.total || usable < track.points.length) coverage.gaps++;
      } else coverage.unavailable++;
    } else {
      coverage.unavailable++;
    }
  }
  return coverage;
}

export function sharedSampleAreas(routes) {
  const cells = new Map();
  const coverage = visitSamples(routes, ({ key }, observed) => {
    for (const [cell, point] of observed) {
      if (!cells.has(cell)) {
        cells.set(cell, { cell, location: [point.latitude, point.longitude], keys: new Set() });
      }
      cells.get(cell).keys.add(key);
    }
  });
  const areas = [...cells.values()].filter(area => area.keys.size > 1)
    .sort((a, b) => b.keys.size - a.keys.size || a.cell - b.cell)
    .map(({ cell, location, keys }) => ({ cell, location, keys: [...keys] }));
  return { areas, coverage };
}

// Compare observed points only. Never rasterize lines through unsampled cells.
export function newSampleAreas(routes, primary, gpx = null) {
  const target = routes.filter(route => route.key === primary);
  const peers = gpx ? [] : routes.filter(route => route.key !== primary);
  let selected = new Map();
  const current = visitSamples(target, (_, cells) => { selected = cells; });
  const referenceSlots = [];
  const comparison = new Set();
  const baseline = visitSamples(peers, ({ slot }, cells) => {
    referenceSlots.push(slot + 1);
    for (const cell of cells.keys()) comparison.add(cell);
  });
  if (gpx?.overlay && gpx.kind === 'sampled_unverified') {
    for (const cell of observedCells(gpx.points).cells.keys()) comparison.add(cell);
  }
  const ready = selected.size > 0 && comparison.size > 0;
  const areas = [];
  if (ready) {
    for (const [cell, point] of selected) {
      if (comparison.has(cell)) continue;
      areas.push({ cell, location: [point.latitude, point.longitude], keys: [primary] });
    }
  }
  return {
    areas, ready, total: selected.size,
    referenceSlots: referenceSlots.sort((a, b) => a - b),
    excluded: peers.length - baseline.sampled,
    gaps: current.gaps + baseline.gaps,
  };
}

function button() {
  const node = document.createElement('button');
  node.type = 'button';
  node.className = 'stage-source';
  return node;
}

export class SharedFootprints {
  constructor(stage, map, choose) {
    this.map = map;
    this.choose = choose;
    this.toggle = button();
    this.toggle.dataset.control = 'shared-footprints';
    this.toggle.setAttribute('aria-expanded', 'false');
    this.toggle.setAttribute('aria-controls', 'shared-footprint-areas');
    this.explore = button();
    this.explore.dataset.control = 'new-footprints';
    this.explore.setAttribute('aria-expanded', 'false');
    this.explore.setAttribute('aria-controls', 'shared-footprint-areas');
    this.panel = document.createElement('div');
    this.panel.id = 'shared-footprint-areas';
    this.panel.hidden = true;
    this.summary = document.createElement('p');
    this.summary.setAttribute('role', 'status');
    this.help = document.createElement('p');
    this.list = document.createElement('div');
    this.list.className = 'stage-footprint-actions';
    this.nav = document.createElement('div');
    this.nav.className = 'stage-footprint-actions';
    this.previous = button();
    this.next = button();
    this.previous.addEventListener('click', () => this.movePage(-1));
    this.next.addEventListener('click', () => this.movePage(1));
    this.nav.append(this.previous, this.next);
    this.copy = button();
    this.copy.addEventListener('click', async () => {
      const active = this.result;
      if (!active?.ready || this.copy.hidden) return;
      try {
        await navigator.clipboard.writeText(this.counts);
        if (this.result === active) this.copy.textContent = this.labels.explore_copied;
      } catch {
        if (this.result === active) this.copy.textContent = this.labels.explore_copy_failed;
      }
    });
    this.panel.append(this.summary, this.help, this.list, this.nav, this.copy);
    this.element = document.createElement('div');
    this.element.className = 'stage-footprints';
    this.element.hidden = true;
    this.element.append(this.toggle, this.explore, this.panel);
    stage.parts.body.append(this.element);
    for (const control of [this.toggle, this.explore]) {
      control.addEventListener('click', () => {
        if (control.hidden) return;
        if (!this.panel.hidden && control === this.mode) { this.close(); return; }
        this.close();
        this.mode = control;
        this.panel.hidden = false;
        control.setAttribute('aria-expanded', 'true');
        this.update(this.routes, this.labels, this.locale, this.primary, this.gpx);
      });
    }
  }

  update(routes, labels, locale, primary, gpx = null) {
    const translated = labels !== this.labels || locale !== this.locale;
    // A different file or removal changes the question. Let the user opt back in.
    if (this.mode === this.explore && this.gpx !== gpx) this.close();
    const changedReference = primary !== this.primary;
    this.routes = routes;
    this.primary = primary;
    this.gpx = gpx;
    this.labels = labels;
    this.locale = locale;
    this.toggle.textContent = labels.shared_footprints;
    this.explore.textContent = gpx ? labels.explore_gpx : labels.explore;
    this.toggle.hidden = routes.length < 2;
    this.explore.hidden = !routes.some(route => route.key === primary) || (this.toggle.hidden && !gpx);
    this.element.hidden = this.toggle.hidden && this.explore.hidden;
    if (this.element.hidden || this.mode?.hidden) { this.close(); return; }
    if (this.panel.hidden) return;
    const exploring = this.mode === this.explore;
    // A track can go stale in place. Moving the replay cursor does not change the input.
    const input = routes.map(({ key, slot, track }) => ({ key, slot, track, stale: track?.stale }));
    const changed = (exploring && changedReference) || input.length !== this.input?.length ||
      input.some(({ key, slot, track, stale }, i) => key !== this.input[i].key ||
        slot !== this.input[i].slot || track !== this.input[i].track || stale !== this.input[i].stale);
    if (changed) {
      this.input = input;
      this.result = exploring ? newSampleAreas(input, primary, gpx) : sharedSampleAreas(input);
      this.page = 0;
    }
    if (changed || translated) this.render();
  }

  movePage(delta) {
    const { areas } = this.result;
    const page = this.page + delta;
    if (page < 0 || page * PAGE_SIZE >= areas.length) return;
    this.page = page;
    this.render();
    const nextControl = delta > 0 ? this.next : this.previous;
    if (nextControl.disabled) this.list.firstElementChild?.focus({ preventScroll: true });
  }

  render() {
    const { labels, result, page } = this;
    const { areas } = result;
    const number = new Intl.NumberFormat(this.locale);
    const count = value => number.format(value);
    const exploring = this.mode === this.explore;
    this.copy.hidden = !exploring || !result.ready || !navigator.clipboard?.writeText;
    this.copy.textContent = labels.explore_copy;
    if (exploring) {
      const current = this.routes.find(route => route.key === this.primary);
      const source = labels.explore_route.replace('{n}', count(current.slot + 1));
      const details = [];
      if (this.gpx) details.push(labels.explore_gpx);
      else {
        if (result.referenceSlots.length) details.push(labels.explore_reference.replace('{n}', result.referenceSlots.map(count).join(', ')));
        if (result.excluded) details.push(labels.explore_excluded.replace('{count}', count(result.excluded)));
      }
      if (result.gaps) details.push(labels.footprint_gaps.replace('{count}', count(result.gaps)));
      this.counts = result.ready ? labels.explore_count.replace('{count}', count(areas.length)).replace('{total}', count(result.total)) : '';
      const status = this.counts || (result.total ? labels.explore_no_reference : labels.explore_no_target);
      this.summary.textContent = [source, status, ...details].join(' · ');
      this.help.textContent = labels.explore_help;
      this.help.hidden = !result.ready;
    } else {
      const { coverage } = result;
      const status = coverage.sampled < 2 ? labels.footprint_need_samples :
        areas.length ? labels.footprint_count.replace('{count}', count(areas.length)) : labels.footprint_empty;
      const evidence = Object.entries(coverage).filter(([, value]) => value).map(([kind, value]) =>
        labels[`footprint_${kind}`].replace('{count}', count(value)));
      this.summary.textContent = [status, ...evidence].join(' · ');
      this.help.textContent = labels.footprint_help;
      this.help.hidden = !areas.length;
    }
    const start = page * PAGE_SIZE;
    const buttons = [];
    const markers = areas.slice(start, start + PAGE_SIZE).map(({ cell, location, keys }, index) => {
      const n = count(start + index + 1);
      const title = (exploring ? labels.explore_area : labels.footprint_area).replace('{n}', n).replace('{count}', count(keys.length));
      const area = button();
      area.dataset.control = `footprint:${cell}`;
      area.textContent = title;
      if (exploring) area.setAttribute('aria-pressed', 'false');
      const activate = () => {
        if (!area.isConnected || this.result !== result || this.page !== page) return;
        if (!exploring) { this.choose(keys, area); return; }
        this.map.centerSample(location);
        for (const control of this.list.children) control.setAttribute('aria-pressed', String(control === area));
      };
      area.addEventListener('click', activate);
      buttons.push(area);
      return { id: `ninebot-footprint-${cell}`, location, n, title, activate };
    });
    this.list.replaceChildren(...buttons);
    this.previous.textContent = labels.previous_page;
    this.next.textContent = labels.next;
    this.previous.disabled = !page;
    this.next.disabled = start + PAGE_SIZE >= areas.length;
    this.nav.hidden = areas.length <= PAGE_SIZE;
    this.map.setFootprints(markers);
  }

  close() {
    if (this.panel.hidden) return;
    this.panel.hidden = true;
    this.mode?.setAttribute('aria-expanded', 'false');
    this.mode = this.input = this.result = null;
    this.counts = '';
    this.help.textContent = '';
    this.summary.textContent = '';
    this.list.replaceChildren();
    this.map.setFootprints([]);
  }

  clear() {
    this.close();
    this.routes = [];
    this.primary = this.gpx = null;
    this.element.hidden = true;
  }
}
