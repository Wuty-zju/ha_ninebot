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

export function sharedSampleAreas(routes) {
  const cells = new Map();
  const coverage = { sampled: 0, endpoints: 0, incomplete: 0, unavailable: 0, gaps: 0 };
  for (const { key, track } of routes) {
    if (track?.kind === 'recorder_observations') continue;
    if (track && (track.stale || !track.complete || track.capped || track.partial)) {
      coverage.incomplete++;
    } else if (hasEndpoints(track) || (track?.points.length === 1 &&
        (track.kind === 'single_point' || track.kind === 'server_simplified'))) {
      coverage.endpoints++;
    } else if (track?.kind === 'server_simplified') {
      coverage.incomplete++;
    } else if (track?.kind === 'sampled_unverified' && track.points.length && Number.isInteger(track.total)) {
      let usable = 0;
      for (const point of track.points) {
        const cell = cellAt(point);
        if (cell === null) continue;
        usable++;
        if (!cells.has(cell)) {
          cells.set(cell, { cell, location: [point.latitude, point.longitude], keys: new Set() });
        }
        cells.get(cell).keys.add(key);
      }
      if (usable) {
        coverage.sampled++;
        if (track.valid_read < track.total || usable < track.points.length) coverage.gaps++;
      } else coverage.unavailable++;
    } else {
      coverage.unavailable++;
    }
  }
  const areas = [...cells.values()].filter(area => area.keys.size > 1)
    .sort((a, b) => b.keys.size - a.keys.size || a.cell - b.cell)
    .map(({ cell, location, keys }) => ({ cell, location, keys: [...keys] }));
  return { areas, coverage };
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
    this.panel.append(this.summary, this.help, this.list, this.nav);
    this.element = document.createElement('div');
    this.element.className = 'stage-footprints';
    this.element.hidden = true;
    this.element.append(this.toggle, this.panel);
    stage.parts.body.append(this.element);
    this.toggle.addEventListener('click', () => {
      if (this.panel.hidden && this.routes.length > 1) {
        this.panel.hidden = false;
        this.toggle.setAttribute('aria-expanded', 'true');
        this.update(this.routes, this.labels, this.locale);
      } else this.close();
    });
  }

  update(routes, labels, locale) {
    const translated = labels !== this.labels || locale !== this.locale;
    this.routes = routes;
    this.labels = labels;
    this.locale = locale;
    this.toggle.textContent = labels.shared_footprints;
    this.element.hidden = routes.length < 2;
    if (this.element.hidden) { this.close(); return; }
    if (this.panel.hidden) return;
    // A track may be marked stale in place as archive revisions arrive.
    const input = routes.map(({ key, track }) => ({ key, track, stale: track?.stale }));
    const changed = input.length !== this.input?.length || input.some(({ key, track, stale }, i) =>
      key !== this.input[i].key || track !== this.input[i].track || stale !== this.input[i].stale);
    if (changed) {
      this.input = input;
      this.result = sharedSampleAreas(input);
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
    const { areas, coverage } = result;
    const number = new Intl.NumberFormat(this.locale);
    const count = value => number.format(value);
    const status = coverage.sampled < 2 ? labels.footprint_need_samples :
      areas.length ? labels.footprint_count.replace('{count}', count(areas.length)) : labels.footprint_empty;
    const evidence = Object.entries(coverage).filter(([, value]) => value).map(([kind, value]) =>
      labels[`footprint_${kind}`].replace('{count}', count(value)));
    this.summary.textContent = [status, ...evidence].join(' · ');
    this.help.textContent = labels.footprint_help;
    this.help.hidden = !areas.length;
    const start = page * PAGE_SIZE;
    const buttons = [];
    const markers = areas.slice(start, start + PAGE_SIZE).map(({ cell, location, keys }, index) => {
      const n = count(start + index + 1);
      const title = labels.footprint_area.replace('{n}', n).replace('{count}', count(keys.length));
      const area = button();
      area.dataset.control = `footprint:${cell}`;
      area.textContent = title;
      const activate = () => {
        if (area.isConnected && this.result === result && this.page === page) this.choose(keys, area);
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
    this.toggle.setAttribute('aria-expanded', 'false');
    this.input = this.result = null;
    this.summary.textContent = '';
    this.list.replaceChildren();
    this.map.setFootprints([]);
  }

  clear() {
    this.close();
    this.routes = [];
    this.element.hidden = true;
  }
}
