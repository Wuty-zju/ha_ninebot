/** One map surface, with a native basemap where HA supplies the tile service. */
import { hasEndpoints, relativeSpeedPaths, trackSegments } from './local-tracks.js';
import { createRouteRenderer } from './route-renderer.js';

export const ROUTE_COLORS = ['#168af9', '#e67723', '#9968df', '#1a9b7b', '#de567a'];
export const SPEED_COLORS = ['#3669b0', '#15948a', '#dd8124'];

const location = point => [point.latitude, point.longitude];

/** Mobile Safari sometimes finishes a tap without generating a click. Keep map pans native. */
export function onRouteTap(element, activate) {
  let start;
  const moved = touch => !touch || touch.identifier !== start.id ||
    Math.hypot(touch.clientX - start.x, touch.clientY - start.y) > 10;
  element.addEventListener('touchstart', event => {
    const touch = event.touches[0];
    start = event.touches.length === 1 ? { id: touch.identifier, x: touch.clientX, y: touch.clientY } : null;
  }, { passive: true });
  element.addEventListener('touchmove', event => {
    if (start && moved(event.touches[0])) start = null;
  }, { passive: true });
  element.addEventListener('touchcancel', () => { start = null; });
  element.addEventListener('touchend', event => {
    const tap = start && !event.touches.length && !moved(event.changedTouches[0]);
    start = null;
    if (!tap || !event.cancelable) return;
    event.preventDefault();
    activate();
  }, { passive: false });
}

function routePin(track) {
  // A saved sample keeps the pin on the route even when the endpoints coincide.
  const point = track.points[Math.floor((track.points.length - 1) / 2)];
  const element = document.createElement('span');
  element.style.cssText = 'width:44px;height:44px;display:grid;place-items:center;cursor:pointer';
  const badge = document.createElement('span');
  badge.setAttribute('aria-hidden', 'true');
  badge.textContent = String(track.slot + 1);
  badge.style.cssText = 'width:26px;height:26px;box-sizing:border-box;display:grid;place-items:center;border-radius:50%;border:3px solid;background:#18202a;color:#fff;font:600 13px system-ui;box-shadow:0 0 0 1px white,0 1px 4px #0006';
  badge.style.borderColor = track.color;
  element.append(badge);
  return { id: `route-${track.slot + 1}`, key: track.key, element, location: location(point),
    title: track.title, elementSize: [44, 44], locationEditable: false, activatable: true, fit: false };
}

function footprintPin({ id, location, n, title }) {
  const element = document.createElement('span');
  element.className = 'ninebot-footprint-marker';
  element.style.cssText = 'width:44px;height:44px;display:grid;place-items:center;cursor:pointer';
  const badge = document.createElement('span');
  badge.setAttribute('aria-hidden', 'true');
  badge.textContent = n;
  badge.style.cssText = 'min-width:26px;height:26px;display:grid;place-items:center;padding:0 4px;border-radius:4px;border:2px solid white;background:#105b5d;color:white;font:600 12px system-ui;box-shadow:0 0 0 1px #133638,0 1px 4px #0006';
  element.append(badge);
  return { id, location, element, title, elementSize: [44, 44], locationEditable: false,
    activatable: true, fit: false };
}

function pinChoices(pins, hit) {
  const rect = hit.element.getBoundingClientRect();
  return pins.filter(pin => {
    if (pin.location[0] === hit.location[0] && pin.location[1] === hit.location[1]) return true;
    const other = pin.element.getBoundingClientRect();
    return rect.width > 0 && other.width > 0 && rect.left < other.right && other.left < rect.right &&
      rect.top < other.bottom && other.top < rect.bottom;
  }).map(pin => pin.key);
}

export function routePaths(track) {
  return trackSegments(track.points, track.kind).map(segment => segment.map(location));
}

function spaced(items, limit) {
  if (items.length <= limit) return items;
  return Array.from({ length: limit }, (_, index) =>
    items[Math.round(index * (items.length - 1) / (limit - 1))]);
}

function displayedPaths(track, labels) {
  const paths = routePaths(track);
  const started = track.summary.start_time;
  if (!hasEndpoints(track)) {
    return paths.map(points => ({ points, name: labels.archive_sample_time, time: started }));
  }
  const [start, end] = paths;
  const startLabel = labels.track_start, endLabel = labels.end;
  if (start[0][0] === end[0][0] && start[0][1] === end[0][1]) {
    return [{ points: start, name: `${startLabel} / ${endLabel}`, time: started }];
  }
  return [
    { points: start, name: startLabel, time: started },
    { points: end, name: endLabel, time: track.summary.end_time },
  ];
}

function nativePaths(track, labels) {
  if (track.kind === 'recorder_observations') {
    const paths = spaced(trackSegments(track.points, track.kind), 24);
    return paths.map(path => ({ name: track.title, color: track.color, fullDatetime: true,
      points: spaced(path, Math.max(2, Math.floor(720 / paths.length))).map(point => ({
        point: location(point), timestamp: new Date(point.at * 1000),
      })) }));
  }
  // HA formats a required Date for every path marker. Name the ride-level time explicitly.
  const paths = spaced(displayedPaths(track, labels), 24);
  const sharedEndpoint = paths.length === 1 && hasEndpoints(track);
  const pointsPerPath = Math.max(2, Math.floor(720 / Math.max(1, paths.length)));
  return paths.flatMap(path => {
    const time = new Date(path.time ?? NaN);
    if (!Number.isFinite(time.getTime())) return [];
    const name = sharedEndpoint ? `${path.name} · ${labels.ride_start_time}` : path.name;
    return [{ name, color: track.color, fullDatetime: true,
      points: spaced(path.points, pointsPerPath).map(point => ({ point, timestamp: time })) }];
  });
}

function loadDashboardModule(host) {
  // The archive can be the first panel opened, before HA loads the card helpers.
  for (let node = host; node; node = node.assignedSlot ?? node.parentElement ?? node.getRootNode().host) {
    if (node.localName !== 'partial-panel-resolver') continue;
    const dashboard = Object.values(node.routerOptions?.routes ?? {}).find(
      route => route.tag === 'ha-panel-lovelace' && typeof route.load === 'function',
    );
    return dashboard?.load();
  }
}

async function loadNativeMap(hass, host) {
  if (!hass?.config?.components?.includes('map_tiles')) return null;
  if (!customElements.get('ha-map')) {
    if (typeof window.loadCardHelpers !== 'function') await loadDashboardModule(host);
    if (typeof window.loadCardHelpers !== 'function') return null;
    const helpers = await window.loadCardHelpers();
    // Loads the normal Map card module without connecting another map to the page.
    await helpers.createCardElement({ type: 'map', entities: [] });
    if (!customElements.get('ha-map')) await customElements.whenDefined('ha-map');
  }
  if (!customElements.get('ha-map')) return null;
  const map = document.createElement('ha-map');
  return 'paths' in map && 'editableLocations' in map && typeof map.getView === 'function' &&
    typeof map.fitBounds === 'function' ? map : null;
}

class NativeRouteMap {
  constructor(map, host, select) {
    this.map = map;
    this.pins = [];
    this.footprints = [];
    this.cursors = [];
    this.selectPin = event => {
      const pin = this.pins.find(item => item.id === event.detail?.id);
      if (pin) select(pinChoices(this.pins, pin));
      else this.footprints.find(item => item.id === event.detail?.id)?.activate();
    };
    map.addEventListener('editable-location-clicked', this.selectPin);
    this.canFollow = typeof map.setView === 'function' && typeof map.containsLocation === 'function';
    this.peerCursors = new Map();
    this.cursor = document.createElement('div');
    this.cursor.style.cssText = 'width:18px;height:18px;border:3px solid white;border-radius:100%;background:#168af9;box-shadow:0 1px 6px #0008';
    map.style.cssText = 'display:block;width:100%;height:100%';
    map.autoFit = false;
    if ('scaleRuler' in map) map.scaleRuler = true;
    host.append(map);
  }
  setRoutes(tracks, labels) {
    this.pins = tracks.length > 1 ? tracks.map(routePin) : [];
    this.paths = tracks.flatMap(track => nativePaths(track, labels));
    this.bounds = tracks.flatMap(trackBounds);
    this.simplified = this.paths.reduce((total, path) => total + path.points.length, 0) <
      tracks.reduce((total, track) => total + track.points.length, 0);
  }
  setSpeedLayer(speedTrack, labels) {
    const paths = [...this.paths];
    const layers = relativeSpeedPaths(speedTrack);
    const time = new Date(speedTrack?.summary?.start_time ?? NaN);
    if (layers.length && Number.isFinite(time.getTime())) {
      const limit = Math.max(2, Math.floor(480 / layers.length));
      for (const { band, points } of layers) {
        paths.push({ name: labels.archive_sample_time, color: SPEED_COLORS[band], fullDatetime: true,
          points: spaced(points, limit).map(p => ({ point: location(p), timestamp: time })) });
      }
    }
    this.map.paths = paths;
  }
  followPoint(point, center) {
    const coords = location(point);
    if (!center && (!this.canFollow || this.map.containsLocation(coords))) return;
    const zoom = this.map.getView()?.zoom;
    if (typeof this.map.setView === 'function') this.map.setView(coords, zoom);
    else this.map.fitBounds([coords], { zoom: zoom ?? 16 });
  }
  highlight(point, color, peers = []) {
    if (color) this.cursor.style.backgroundColor = color;
    const markers = peers.map(({ slot, point: peer }) => {
      let element = this.peerCursors.get(slot);
      if (!element) {
        element = document.createElement('span');
        element.style.cssText = 'width:13px;height:13px;border-radius:50%;box-sizing:border-box;background:white;box-shadow:0 0 2px #0008;border:3px solid';
        element.style.borderColor = ROUTE_COLORS[slot];
        this.peerCursors.set(slot, element);
      }
      return { id: `ninebot-peer-${slot}`, location: location(peer), element,
        elementSize: [13, 13], locationEditable: false, fit: false };
    });
    this.cursors = [...(point ? [{ id: 'ninebot-replay', location: location(point),
      element: this.cursor, elementSize: [18, 18], locationEditable: false, fit: false }] : []), ...markers];
    this.drawPins();
  }
  setFootprints(areas) {
    this.footprints = areas.map(area => ({ ...footprintPin(area), activate: area.activate }));
    this.drawPins();
  }
  drawPins() {
    this.map.editableLocations = [...this.cursors, ...this.pins, ...this.footprints];
  }
  fit(bottomInset) {
    if (this.bounds?.length) this.map.fitBounds(this.bounds, {
      zoom: 16, pad: 0.16, padding: bottomInset ? { bottom: bottomInset } : undefined,
    });
  }
  destroy() {
    this.map.removeEventListener('editable-location-clicked', this.selectPin);
    this.pins = [];
    this.footprints = [];
    this.paths = [];
    this.map.paths = [];
    this.map.editableLocations = [];
    this.map.remove();
  }
}

function trackBounds(track) {
  if (track.bounds) {
    const [south, west, north, east] = track.bounds;
    return [[south, west], [north, east]];
  }
  return track.points.map(location);
}

class OfflineRouteMap {
  constructor(L, host, select) {
    this.library = L;
    this.select = select;
    this.container = document.createElement('div');
    this.container.style.cssText = 'width:100%;height:100%;background:var(--replay-surface)';
    host.append(this.container);
    this.renderer = createRouteRenderer(L);
    this.map = L.map(this.container, { renderer: this.renderer, preferCanvas: true, minZoom: 1,
      scrollWheelZoom: false, zoomAnimation: false }).setView([0, 0], 1);
    this.map.attributionControl.setPrefix('Leaflet 1.9.4');
    L.control.scale({ imperial: false }).addTo(this.map);
    this.routes = L.layerGroup().addTo(this.map);
    this.speed = L.layerGroup().addTo(this.map);
    this.peers = new Map();
    this.resize = new ResizeObserver(() => this.map.invalidateSize({ pan: false, debounceMoveend: true }));
    this.resize.observe(this.container);
  }
  setRoutes(tracks, labels) {
    this.routes.clearLayers();
    const selectable = tracks.filter(track => !track.overlay);
    const pins = selectable.length > 1 ? selectable.map(routePin) : [];
    this.bounds = tracks.flatMap(trackBounds);
    for (const track of tracks) {
      for (const { points, name } of displayedPaths(track, labels)) {
        const layer = points.length > 1 ?
          this.library.polyline(points, { color: track.color, weight: 4, interactive: false,
            dashArray: track.overlay ? '7 5' : undefined }) :
          this.library.circleMarker(points[0], { color: track.color, radius: 4, fillOpacity: 0.85,
            interactive: false });
        if (hasEndpoints(track)) {
          const title = document.createElement('span');
          title.textContent = name;
          layer.bindTooltip(title, { permanent: true, direction: 'top' });
        }
        layer.addTo(this.routes);
      }
      const pin = pins.find(candidate => candidate.key === track.key);
      if (pin) this.addPin(pin, this.routes, 'ninebot-route-pin',
        () => this.select(pinChoices(pins, pin)), () => this.select([track.key]));
    }
  }
  addPin(pin, layer, className, activate, keyboard = activate) {
    const icon = this.library.divIcon({ html: pin.element, iconSize: pin.elementSize, className });
    const marker = this.library.marker(pin.location, { icon, title: pin.title, alt: pin.title,
      keyboard: true, autoPanOnFocus: false });
    marker.on('click', activate);
    onRouteTap(pin.element, activate);
    marker.on('keydown', ({ originalEvent: event }) => {
      if (event.key !== 'Enter' && event.key !== ' ') return;
      event.preventDefault();
      event.stopPropagation();
      if (!event.repeat) keyboard();
    });
    marker.addTo(layer);
    marker.getElement().setAttribute('aria-label', pin.title);
    return marker;
  }
  setFootprints(areas) {
    this.footprints?.clearLayers();
    if (!areas.length) return;
    this.footprints ??= this.library.layerGroup().addTo(this.map);
    for (const area of areas) {
      this.addPin(footprintPin(area), this.footprints, 'ninebot-footprint-pin', area.activate).setZIndexOffset(44);
    }
  }
  setSpeedLayer(speedTrack) {
    this.speed.clearLayers();
    for (const { band, points } of relativeSpeedPaths(speedTrack)) {
      this.library.polyline(points.map(location), { color: SPEED_COLORS[band], weight: 5,
        interactive: false }).addTo(this.speed);
    }
    this.focus?.bringToFront();
  }
  followPoint(point, center) {
    const coords = location(point);
    if (center || !this.map.getBounds().contains(coords)) this.map.panTo(coords, { animate: false });
  }
  highlight(point, color = ROUTE_COLORS[0], peers = []) {
    for (const [slot, marker] of this.peers) {
      if (!peers.some(peer => peer.slot === slot)) {
        marker.remove();
        this.peers.delete(slot);
      }
    }
    for (const peer of peers) {
      const marker = this.peers.get(peer.slot);
      if (marker) marker.setLatLng(location(peer.point));
      else this.peers.set(peer.slot, this.library.circleMarker(location(peer.point), {
        color: ROUTE_COLORS[peer.slot], fillColor: '#fff', radius: 5, weight: 3,
        fillOpacity: 1, interactive: false,
      }).addTo(this.map));
    }
    if (!point) {
      this.focus?.remove();
      this.focus = null;
    } else if (this.focus) {
      this.focus.setLatLng(location(point));
      if (this.focus.options.fillColor !== color) this.focus.setStyle({ fillColor: color });
    } else {
      this.focus = this.library.circleMarker(location(point), { color: '#ffffff',
        fillColor: color, radius: 8, weight: 3, fillOpacity: 1, interactive: false }).addTo(this.map);
    }
  }
  fit(bottomInset) {
    if (this.bounds?.length) this.map.fitBounds(this.bounds, {
      paddingTopLeft: [22, 22], paddingBottomRight: [22, Math.max(22, bottomInset)],
      maxZoom: 16, animate: false,
    });
  }
  destroy() {
    this.resize.disconnect();
    this.highlight(null);
    this.routes.clearLayers();
    this.speed.clearLayers();
    this.footprints?.clearLayers();
    // Remove vectors before draining Canvas work owned by the renderer.
    this.renderer.remove();
    this.map.remove();
    this.container.remove();
  }
}

export class RouteMap {
  constructor(error = () => {}, playbackInset = () => 0, select = () => {}) {
    this.playbackInset = playbackInset;
    this.error = error;
    this.select = select;
    this.element = document.createElement('div');
    this.root = this.element.attachShadow({ mode: 'open' });
    this.serial = 0;
    this.footprints = [];
  }
  async create(hass, serial) {
    let timer;
    try {
      const map = await Promise.race([loadNativeMap(hass, this.element),
        new Promise(resolve => { timer = setTimeout(() => resolve(null), 3500); })]);
      if (serial !== this.serial) return null;
      if (map) return new NativeRouteMap(map, this.root, this.select);
    } catch {
      if (serial !== this.serial) return null;
    } finally {
      clearTimeout(timer);
    }
    const [L] = await Promise.all([import('./vendor/leaflet/leaflet-src.esm.js'), this.loadOfflineStyles()]);
    if (serial !== this.serial) return null;
    return new OfflineRouteMap(L, this.root, this.select);
  }
  loadOfflineStyles() {
    if (this.stylesReady) return this.stylesReady;
    const css = document.createElement('link');
    css.rel = 'stylesheet';
    css.href = new URL('./vendor/leaflet/leaflet.css', import.meta.url).href;
    this.stylesReady = new Promise((resolve, reject) => {
      css.onload = () => resolve();
      css.onerror = () => {
        css.remove();
        this.offlineStyle = this.stylesReady = null;
        reject(new Error('Offline map stylesheet unavailable'));
      };
    });
    this.offlineStyle = css;
    this.root.append(css);
    return this.stylesReady;
  }
  clear() {
    this.serial++;
    this.renderer?.destroy();
    this.renderer = null;
    this.pending = null;
    // Keep the public stylesheet mounted so opening another local file works offline.
    for (const node of [...this.root.children]) if (node !== this.offlineStyle) node.remove();
    this.tracks = null;
    this.speedTrack = null;
    this.slots = [];
    this.titles = [];
    this.labels = null;
    this.point = null;
    this.peers = [];
    this.footprints = [];
    this.fitting = false;
  }
  async update(tracks, hass, labels, slots = [], titles = [], speedTrack = null) {
    if (this.labels === labels && this.tracks?.length === tracks.length &&
        this.titles?.length === titles.length && titles.every((title, index) => this.titles[index] === title) &&
        this.slots?.length === slots.length && slots.every((slot, index) => this.slots[index] === slot) &&
        tracks.every((track, index) => this.tracks[index] === track)) {
      if (this.speedTrack !== speedTrack) {
        this.speedTrack = speedTrack;
        this.renderer?.setSpeedLayer(speedTrack, labels);
      }
      return this.pending;
    }
    this.tracks = tracks;
    this.speedTrack = speedTrack;
    this.slots = slots;
    this.titles = titles;
    this.labels = labels;
    if (this.renderer) this.draw();
    else if (tracks.length) {
      this.pending ??= this.initialize(hass, this.serial);
      return this.pending;
    }
  }
  async initialize(hass, serial) {
    try {
      const renderer = await this.create(hass, serial);
      if (serial !== this.serial || !renderer) return;
      this.renderer = renderer;
      this.pending = null;
      this.fitting = true;
      this.draw();
      if (this.footprints.length) renderer.setFootprints(this.footprints);
    } catch {
      if (serial === this.serial) {
        this.clear();
        this.error();
      }
    }
  }
  draw() {
    this.renderer.setRoutes(this.tracks.map((track, index) => ({
      ...track, slot: this.slots[index] ?? index, title: this.titles[index],
      color: ROUTE_COLORS[this.slots[index] ?? index],
    })), this.labels);
    this.renderer.setSpeedLayer(this.speedTrack, this.labels);
    this.renderer.highlight(this.point, this.pointColor, this.peers);
    if (this.fitting) this.fit();
  }
  setFootprints(areas) {
    this.footprints = areas;
    this.renderer?.setFootprints(areas);
  }
  highlight(point, color, follow = false, peers = []) {
    if (this.point === point && this.pointColor === color && this.peers?.length === peers.length &&
        peers.every((peer, i) => peer.slot === this.peers[i].slot && peer.point === this.peers[i].point)) return;
    this.point = point;
    this.pointColor = color;
    this.peers = peers;
    this.renderer?.highlight(point, color, peers);
    if (follow) this.followPoint(false);
  }
  centerSample([latitude, longitude]) {
    this.renderer?.followPoint({ latitude, longitude }, true);
  }
  followPoint(center) {
    if (this.point) this.renderer?.followPoint(this.point, center);
  }
  fit() {
    this.fitting = !this.renderer;
    this.renderer?.fit(this.playbackInset());
  }
}
