/** Ride selection and local sample replay on a single persistent map surface. */
import { LABELS } from './labels.js';
import { invokeHistory, watchHistory } from './history-network.js';
import { FleetBrowser } from './fleet-browser.js';
import { LocalTracks, trackKey } from './local-tracks.js';
import { RouteMap } from './route-map.js';
import { HistorySelection, MAX_SELECTED_ROUTES } from './history-selection.js';
import { TripCardView } from './trip-card-view.js';
import './trip-card-editor.js';

export { TripBrowser, safeRide, businessDates, digits, samplePolyline, samplePaths } from './trip-browser.js';

export class NinebotTripCard extends (globalThis.HTMLElement ?? class {}) {
  constructor() {
    super();
    this.attachShadow({ mode: 'open' });
    this.selection = new HistorySelection(() => this.render());
    this.routeMap = new RouteMap(() => {
      this.mapError = true;
      this.render();
    }, () => 0, keys => {
      if (this.busy) return;
      if (keys.length === 1) this.activate(keys[0]);
      else if (keys.length) this.view.chooseRoute(keys);
    });
    this.locations = new Map();
    this.tracks = new LocalTracks((service, data, current) =>
      invokeHistory(this.browser.hass, service, data, current), () => this.render());
    this.browser = new FleetBrowser(() => this.historyChanged(), () => this.clearPrivate(), () => {
      if (!this.feedReady || this.busy) return false;
      this.stopPlayback();
      for (const key of this.tracks.tracks.keys()) {
        if (!this.selection.selected.has(key)) this.tracks.tracks.delete(key);
      }
      return true;
    });
    this.visibility = () => {
      const hidden = document.hidden || this.pageHidden;
      if (hidden && !this.suspended) {
        this.suspended = true;
        this.resumeKeys = { primary: this.selection.primary, selected: [...this.selection.selected.keys()] };
        this.browser.disconnect();
      } else if (!hidden && this.suspended) {
        this.suspended = false;
        this.browser.connect();
      }
    };
    this.pagehide = () => { this.pageHidden = true; this.visibility(); };
    this.pageshow = () => { this.pageHidden = false; this.visibility(); };
  }

  clearPrivate() {
    this.stopWatch();
    this.feedStatus = null;
    this.clearRoutes();
  }

  clearRoutes() {
    this.pendingUpdates = false;
    this.resetting = true;
    for (const scope of this.locations.values()) { scope.finish?.(null); scope.stop?.(); }
    this.locations.clear();
    this.routeQueue = null;
    this.view?.dismissRouteChoices();
    this.view?.questions.clear();
    this.follow = false;
    this.stopPlayback();
    this.mapError = false;
    this.selection.clear();
    this.tracks.clear();
    this.routeMap.clear();
    this.resetting = false;
  }

  historyChanged() {
    const { browser } = this;
    if (!browser) return;
    const first = browser.page?.rides[0];
    if (!browser.busy && first && !this.selection.primary) {
      const restore = this.resumeKeys;
      this.resumeKeys = null;
      const rows = restore && browser.page.rides.filter(ride =>
        restore.selected.includes(trackKey(ride.device_id, ride)));
      if (rows?.length) {
        for (const ride of rows) this.selection.select(ride, true);
        this.selection.activate(restore.primary, this.tracks.tracks);
        for (const ride of rows) if (ride.detail_saved) void this.readRoute(ride);
      } else this.choose(first);
    }
    if (!browser.busy && browser.page) this.ensureWatch();
    this.render();
  }

  stopWatch() {
    this.feedReady = false;
    this.awaitingBaseline = false;
    this.watchToken = null;
    this.unwatch?.();
    this.unwatch = null;
    this.watchSignature = null;
  }

  bindConnection() {
    const connection = this.browser.hass?.connection;
    if (this.boundConnection === connection) return;
    this.unbindConnection();
    if (!connection?.addEventListener) return;
    this.boundConnection = connection;
    this.connectionLost = () => this.browser.setHass({ ...this.browser.hass, connected: false });
    this.connectionReady = () => this.browser.setHass({ ...this.browser.hass, connected: true });
    connection.addEventListener('disconnected', this.connectionLost);
    connection.addEventListener('ready', this.connectionReady);
  }

  unbindConnection() {
    this.boundConnection?.removeEventListener('disconnected', this.connectionLost);
    this.boundConnection?.removeEventListener('ready', this.connectionReady);
    this.boundConnection = null;
  }

  ensureWatch() {
    const devices = [...this.browser.resolved.values()].sort();
    if (!devices.length || !this.isConnected) return;
    const signature = JSON.stringify([this.browser.hass.user.id, devices]);
    if (signature === this.watchSignature) return;
    this.stopWatch();
    this.watchSignature = signature;
    const token = this.watchToken = {};
    const stop = watchHistory(this.browser.hass, devices, event => {
      if (token === this.watchToken && this.browser.active) this.historyUpdate(event);
    });
    if (token === this.watchToken) this.unwatch = stop;
    else stop();
  }

  historyUpdate(event) {
    this.feedReady = event.type === 'baseline' || event.type === 'changed';
    if (event.type === 'denied') {
      this.browser.reset();
      this.browser.error = 'denied';
      this.render();
      return;
    }
    if (['retrying', 'unavailable'].includes(event.type) && event.reason !== 'temporary') {
      // Retire in-flight pages while the same watcher waits for a fresh baseline.
      this.browser.clearPage();
      this.browser.awaitApply = true;
      this.awaitingBaseline = true;
      this.clearRoutes();
    }
    if (['retrying', 'unavailable', 'unsupported'].includes(event.type)) {
      this.feedStatus = `feed_${event.type}`;
      this.render();
      return;
    }
    this.feedStatus = null;
    if (!this.browser.page) {
      if (this.browser.awaitApply && !this.awaitingBaseline) {
        if (event.type === 'changed') {
          this.pendingUpdates = true;
          for (const track of this.tracks.tracks.values()) track.stale = true;
        }
        this.render();
        return;
      }
      this.awaitingBaseline = false;
      this.browser.error = null;
      void this.browser.read();
      return;
    }
    const changed = event.vehicles.some(row =>
      this.browser.streams.find(stream => stream.device === row.device_id)?.revision !== row.selection_version);
    if (event.type === 'changed' || changed) {
      this.pendingUpdates = true;
      for (const track of this.tracks.tracks.values()) track.stale = true;
      this.browser.forgetPages(true);
    }
    this.render();
  }

  async refreshLocal() {
    for (const [device, scope] of this.locations) {
      if (!scope.problem || scope.problem === 'feed_retrying') continue;
      scope.stop?.();
      this.locations.delete(device);
    }
    if (this.browser.awaitApply && !this.pendingUpdates && !this.awaitingBaseline) {
      await this.browser.read();
      return;
    }
    this.stopPlayback();
    this.stopWatch();
    this.pendingUpdates = false;
    for (const track of this.tracks.tracks.values()) track.stale = true;
    const epoch = this.browser.epoch;
    await this.browser.read();
    if (!this.browser.current(epoch) || this.browser.error) return;
    for (const ride of this.browser.page?.rides ?? []) this.selection.update(ride);
    const ride = this.activeRide;
    if (ride && ride.detail_saved !== false) await this.readRoute(ride);
    this.render();
  }

  setConfig(config) {
    this.resumeKeys = null;
    this.browser.configure(config);
  }
  set hass(hass) {
    const oldLanguage = this.browser.hass?.language;
    if (this.browser.hass?.user?.id !== hass.user?.id || this.browser.hass?.connection !== hass.connection) this.resumeKeys = null;
    this.browser.setHass(hass);
    if (this.isConnected) this.bindConnection();
    if (oldLanguage !== hass.language) this.render();
    else this.view?.updateQuestions();
  }
  connectedCallback() {
    document.addEventListener('visibilitychange', this.visibility);
    window.addEventListener('pagehide', this.pagehide);
    window.addEventListener('pageshow', this.pageshow);
    this.bindConnection();
    if (document.hidden) this.visibility();
    else this.browser.connect();
    this.render();
  }
  disconnectedCallback() {
    document.removeEventListener('visibilitychange', this.visibility);
    window.removeEventListener('pagehide', this.pagehide);
    window.removeEventListener('pageshow', this.pageshow);
    this.pageHidden = false;
    this.suspended = false;
    this.resumeKeys = null;
    this.unbindConnection();
    this.browser.disconnect();
    this.shadowRoot.replaceChildren();
    this.view = null;
  }
  getCardSize() { return 10; }
  getGridOptions() { return { columns: 12, min_columns: 6 }; }
  static getConfigElement() { return document.createElement('ninebot-trip-card-editor'); }
  static getStubConfig(hass) {
    const entity = Object.keys(hass.states).find(id =>
      id.startsWith('calendar.') && hass.states[id].attributes.source === 'ride_archive');
    return entity ? { entity } : { device_id: 'REPLACE_WITH_VEHICLE_DEVICE_ID' };
  }

  labels() {
    const locale = this.browser.hass?.language ?? 'en';
    return LABELS[locale] ?? (locale.startsWith('zh') ? LABELS['zh-Hans'] : LABELS[locale.split('-')[0]]) ?? LABELS.en;
  }
  get busy() { return this.browser.busy || this.tracks.busy; }
  get activeRide() { return this.selection.selected.get(this.selection.primary); }
  get activeTrack() { return this.tracks.tracks.get(this.selection.primary); }
  get replayPosition() { return this.selection.position(this.tracks.tracks); }
  get index() { return this.replayPosition.index; }

  choose(ride, compare = false) {
    if (this.busy || !ride?.ride_id || !this.browser.active) return;
    const key = trackKey(ride.device_id, ride);
    if (this.selection.selected.has(key)) {
      this.activate(key);
      return;
    }
    if (compare && this.selection.selected.size >= MAX_SELECTED_ROUTES) return;
    this.stopPlayback();
    this.mapError = false;
    if (!this.selection.select(ride, compare)) return;
    // The only automatic detail read is through the authenticated local archive.
    if (ride.detail_saved === true && !this.activeTrack?.complete) void this.readRoute(ride);
    else if (this.activeTrack?.stale) void this.readRoute(ride);
    else if (this.activeTrack) this.routeMap.fit();
  }

  activate(key) {
    if (!this.selection.selected.has(key) || key === this.selection.primary || this.busy) return;
    this.stopPlayback();
    this.selection.activate(key, this.tracks.tracks);
    if (this.activeTrack?.stale) void this.readRoute(this.activeRide);
  }

  keepCurrentRide() {
    if (!this.busy) this.selection.retainPrimary();
  }

  removeRide(key) {
    if (this.busy) return;
    if (key === this.selection.primary) this.stopPlayback();
    this.selection.remove(key);
  }

  locationPermit(device) {
    if (!this.browser.hass?.connection?.subscribeMessage || !this.browser.hass.user?.id) return null;
    let scope = this.locations.get(device);
    if (scope) return scope.grant ?? scope.initial;
    scope = {};
    scope.initial = new Promise(resolve => { scope.finish = resolve; });
    this.locations.set(device, scope);
    scope.stop = watchHistory(this.browser.hass, [device], event => {
      if (this.locations.get(device) !== scope) return;
      if (event.type === 'baseline' || event.type === 'changed') {
        if (scope.grant) return;
        scope.problem = null;
        scope.grant = {};
        if (scope.finish) scope.finish(scope.grant);
        else for (const ride of this.selection.selected.values()) {
          if (ride.device_id === device && ride.detail_saved) void this.readRoute(ride);
        }
      } else {
        scope.grant = null;
        scope.problem = event.type === 'denied' ? 'denied' : 'feed_' + event.type;
        scope.finish?.(null);
        scope.initial = null;
        this.tracks.forgetDevice(device);
      }
      scope.finish = null;
    }, { includeTrack: true });
    return scope.grant ?? scope.initial;
  }

  async readRoute(ride = this.activeRide, continuation = false) {
    if (!ride || !this.browser.active || ride.detail_saved === false) return;
    const key = trackKey(ride.device_id, ride);
    if (!this.selection.selected.has(key)) return;
    const epoch = this.browser.epoch;
    const grant = await this.locationPermit(ride.device_id);
    const current = () => this.browser.current(epoch) && this.selection.selected.has(key) &&
      Boolean(grant) && this.locations.get(ride.device_id)?.grant === grant;
    if (!current()) return;
    const next = (this.routeQueue ?? Promise.resolve()).then(async () => {
      if (current()) await this.readPermittedRoute(ride, key, continuation, current);
    });
    this.routeQueue = next.catch(() => {});
    await next;
  }

  async readPermittedRoute(ride, key, continuation, current) {
    const previous = this.tracks.tracks.get(key);
    if (!continuation) this.selection.seek(0, this.tracks.tracks);
    this.stopPlayback();
    this.mapError = false;
    if (!previous && this.tracks.tracks.size >= MAX_SELECTED_ROUTES) {
      const inactive = [...this.tracks.tracks.keys()].find(cached => !this.selection.selected.has(cached));
      if (inactive) this.tracks.remove(inactive);
    }
    await this.tracks.read(ride.device_id, ride, { refresh: previous?.stale === true, current });
    if (current() && !previous && this.activeTrack?.key === key) this.routeMap.fit();
  }

  stopPlayback() {
    if (this.playback) clearInterval(this.playback);
    this.playback = null;
    this.view?.updatePlayback();
  }

  toggleFollow() {
    this.follow = !this.follow;
    this.view.updatePlayback();
    if (this.follow) this.routeMap.followPoint(true);
  }

  fitRoutes() {
    this.follow = false;
    this.view.updatePlayback();
    this.routeMap.fit();
  }

  seek(index) {
    if (this.busy) return;
    this.selection.seek(index, this.tracks.tracks);
    this.stopPlayback();
  }

  playOrPause() {
    const { count, index } = this.replayPosition;
    if (!count) return;
    if (this.playback) {
      this.stopPlayback();
      return;
    }
    const last = count - 1;
    if (index === last) this.selection.seek(0, this.tracks.tracks);
    const step = Math.max(1, Math.ceil(last / 250));
    this.playback = setInterval(() => {
      const position = this.selection.seek(this.index + step, this.tracks.tracks);
      if (position.index >= position.count - 1) this.stopPlayback();
      else this.view?.updatePlayback();
    }, 100);
    this.view?.updatePlayback();
  }

  render() {
    if (this.resetting || !this.browser?.config || !this.isConnected) return;
    this.view ??= new TripCardView(this);
    this.view.render(this.labels());
  }
}

if (globalThis.customElements && !customElements.get('ninebot-trip-card')) {
  customElements.define('ninebot-trip-card', NinebotTripCard);
  globalThis.customCards ??= [];
  globalThis.customCards.push({ type: 'ninebot-trip-card', name: 'Ninebot Ride History',
    description: 'Replay a saved ride, choose trips by date and compare up to five routes on one map', preview: true });
}
