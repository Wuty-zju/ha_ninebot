import { downloadFile } from './download-file.js';
import { portableDocument, portableSelection } from './portable-rides.js';

const copy = {
  en: { title: 'Offline copy', precise: 'Include precise tracks', save: 'Export selected rides',
    waiting: 'Reading the local archive…', ready: 'Open the downloaded HTML in a browser.',
    denied: 'Access changed. Select the rides again.', error: 'Could not export this selection.',
    limit: 'A track exceeds 5,000 samples. Export the measurements or select fewer rides with tracks.' },
  zh: { title: '离线副本', precise: '附带精确轨迹', save: '导出所选行程',
    waiting: '正在读取本地档案…', ready: '用浏览器打开下载的 HTML 文件。',
    denied: '权限已变更，请重新选择行程。', error: '无法导出所选行程。',
    limit: '有行程超过 5,000 个采样。可只导出统计值，或另选行程导出轨迹。' },
};

export class RideSelectionExport {
  constructor(scope) {
    this.scope = scope;
    this.element = document.createElement('details');
    this.title = document.createElement('summary');
    this.precise = document.createElement('input');
    this.precise.type = 'checkbox';
    this.label = document.createElement('label');
    this.caption = document.createTextNode('');
    this.label.append(this.precise, this.caption);
    this.save = document.createElement('button');
    this.save.type = 'button';
    this.save.dataset.control = 'export-rides';
    this.save.addEventListener('click', () => void this.download());
    this.status = document.createElement('p');
    this.status.setAttribute('role', 'status');
    this.element.append(this.title, this.label, this.save, this.status);
  }

  update(routes, primary, locale) {
    const { hass, epoch } = this.scope();
    const id = JSON.stringify([epoch, hass?.user?.id, primary, routes.map(({ key, slot }) => [key, slot])]);
    const hidden = !routes.length || !hass?.user?.id || !hass.callWS || hass.connected === false;
    if (hidden || this.id !== id || this.connection !== hass?.connection) {
      this.token = {};
      this.busy = false;
      this.precise.checked = false;
      this.status.textContent = '';
    }
    this.id = id;
    this.connection = hass?.connection;
    this.routes = routes;
    this.primary = primary;
    this.locale = locale;
    this.text = copy[locale.startsWith('zh') ? 'zh' : 'en'];
    this.title.textContent = this.text.title;
    this.caption.textContent = this.text.precise;
    this.save.textContent = this.text.save;
    this.element.hidden = hidden;
    this.save.disabled = this.precise.disabled = this.busy || hidden;
  }

  async download() {
    if (this.save.disabled || document.hidden) return;
    const { hass, epoch } = this.scope(), token = this.token;
    if (!hass) return;
    const current = () => {
      const state = this.scope();
      return this.token === token && this.element.isConnected && !document.hidden && state.epoch === epoch &&
        !!state.hass && state.hass.connected !== false && state.hass.connection === hass.connection &&
        state.hass.user?.id === hass.user.id;
    };
    if (!current()) return;
    const precise = this.precise.checked, routes = this.routes, primary = this.primary;
    // A precise copy requires consent for this export only, even after a failed download.
    this.precise.checked = false;
    this.busy = this.save.disabled = this.precise.disabled = true;
    this.status.textContent = this.text.waiting;
    try {
      const result = await hass.callWS({ type: 'ninebot/history/export_selection', include_track: precise,
        rides: routes.map(({ ride: { device_id, ride_id, query_month } }) => ({ device_id, ride_id, query_month })) });
      if (!current()) return;
      const file = portableSelection(routes, primary, result.rides, precise);
      const doc = portableDocument(file, this.locale);
      downloadFile(new Blob([doc], { type: 'text/html;charset=utf-8' }),
        'ninebot-rides_' + new Date().toISOString().replaceAll(':', '-') + '.html');
      this.status.textContent = this.text.ready;
    } catch (error) {
      if (current()) this.status.textContent = error?.code === 'unauthorized' ? this.text.denied :
        error?.code === 'track_too_large' ? this.text.limit : this.text.error;
    } finally {
      if (this.token === token) this.busy = this.save.disabled = this.precise.disabled = false;
    }
  }
}
