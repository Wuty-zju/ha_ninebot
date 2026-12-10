import { mountReplay, replayLocale, REPLAY_COPY } from '/ninebot-static/archive-replay-view.js';
import { trackKey } from '/ninebot-static/local-tracks.js';
import { formatRideDuration } from '/ninebot-static/trip-format.js';
import { readPortableFile } from '/ninebot-static/portable-rides.js';
import { readGpx } from './gpx.mjs';
import { syntheticDetail, syntheticRide, syntheticVehicles } from './synthetic-archive.mjs';

const parameters = new URL(location.href).searchParams;
const locale = replayLocale(parameters.get('lang') ?? navigator.language);
const zh = locale === 'zh-Hans';
const copy = REPLAY_COPY[locale];
const rides = syntheticVehicles.map(({ device_id }, index) => syntheticRide(device_id, {
  august: index === 1, sameId: true, overlap: true,
  incomplete: parameters.get('scenario') === 'incomplete', zero: parameters.get('scenario') === 'zero',
}));
const shorterRide = { ...rides[0], ride_id: 'synthetic-august-list', query_month: '202608',
  start_time: '2026-08-01T08:00:00Z', end_time: '2026-08-01T08:05:00Z',
  distance_m: 700, duration_s: 300, duration_h: 1 / 12, energy_wh: 38,
  source: 'trip_list', detail_id: null, detail_saved: false };
const accountRides = {
  a: [rides, [shorterRide]],
  b: [[{ ...rides[0], ride_id: 'synthetic-other-account', vehicle_label: 'Synthetic C', energy_wh: 0 }]],
};
let account = 'a', page = 0, failed = false, epoch = 0;
const getRide = data => accountRides[account].flat().find(ride =>
  trackKey(ride.device_id, ride) === trackKey(data.device_id, data));
const view = mountReplay(document.getElementById('replay'), locale, {
  synthetic: true,
  onTrackError: () => { failed = true; view.status(copy.loadFailed); },
  readCollectionRide: async ref => {
    const ride = getRide(ref);
    if (!ride || (ride === shorterRide && parameters.get('scenario') === 'unavailable')) return null;
    return { ...ride, detail_saved: ride.detail_saved !== false };
  },
  detail: async (service, data) => {
    const ride = getRide(data);
    if (!ride || service !== 'get_trip_detail' || data.local_only !== true || ride.detail_saved === false) {
      throw new Error('Unknown local detail');
    }
    return syntheticDetail(ride, data, {
      overlap: true, endpointsOnly: ride === rides[1] && parameters.get('scenario') === 'endpoints',
    });
  },
});

document.documentElement.lang = locale;
document.title = 'Ninebot · ' + view.el('map-heading').textContent;
const alternate = new URL(location.href);
alternate.searchParams.set('lang', zh ? 'en' : 'zh-Hans');
const language = view.el('language');
language.href = alternate.href;
language.lang = zh ? 'en' : 'zh-Hans';
language.textContent = zh ? 'English' : '简体中文';

view.el('archive-controls').innerHTML = `
  <form>
    <label><span id="preview-account-label"></span><select id="preview-account"></select></label>
    <label><span id="gpx-label"></span><input id="gpx-file" type="file" accept=".gpx,application/gpx+xml"></label>
    <button id="gpx-clear" type="button" disabled></button>
  </form>
  <output id="gpx-status" aria-live="polite"></output>`;
const fileTools = document.createElement('section');
fileTools.className = 'portable-file-tools';
fileTools.innerHTML = '<label><span id="ride-file-label"></span> <input id="ride-file" type="file" accept=".html,text/html"></label> <button type="button" id="close-file" hidden></button> <output id="ride-file-status" aria-live="polite"></output>';
view.el('map-heading').closest('header').after(fileTools);
const sampleCaption = view.el('sample-mode').textContent;
const closeFile = view.el('close-file');
closeFile.textContent = zh ? '返回示例' : 'Back to samples';
const accounts = view.el('preview-account'), gpx = view.el('gpx-file'), gpxClear = view.el('gpx-clear');
const imported = zh ? '导入的 GPX' : 'Imported GPX';
view.el('ride-file-label').textContent = zh ? '打开导出的行程' : 'Open exported rides';
view.el('preview-account-label').textContent = zh ? '档案' : 'Archive';
view.el('gpx-label').textContent = zh ? '叠加本机 GPX' : 'Overlay a local GPX file';
gpxClear.textContent = zh ? '移除 GPX' : 'Remove GPX';
for (const id of Object.keys(accountRides)) {
  const choice = document.createElement('option');
  choice.value = id;
  choice.textContent = zh ? `示例账号 ${id.toUpperCase()}` : `Demo account ${id.toUpperCase()}`;
  accounts.append(choice);
}

let gpxEpoch = 0;
let overlaySummary = '';
function clearGpx() {
  gpxEpoch++;
  overlaySummary = '';
  gpx.value = '';
  gpxClear.disabled = true;
  view.el('gpx-status').replaceChildren();
  view.setOverlay(null);
}

gpx.addEventListener('change', async () => {
  const [file] = gpx.files;
  if (!file) return;
  const active = ++gpxEpoch;
  gpx.value = '';
  try {
    const overlay = await readGpx(file);
    if (active !== gpxEpoch) return;
    view.setOverlay(overlay, imported);
    gpxClear.disabled = false;
    const { distance_m, duration_s } = overlay.reference;
    const fields = [zh ? `本机 GPX · ${overlay.points.length} 个点` : `Local GPX · ${overlay.points.length} points`];
    if (distance_m !== null) {
      const kilometres = distance_m >= 1000;
      fields.push(new Intl.NumberFormat(locale, { style: 'unit', unit: kilometres ? 'kilometer' : 'meter',
        maximumFractionDigits: kilometres ? 2 : 0 }).format(kilometres ? distance_m / 1000 : distance_m));
      fields.push(duration_s === null ? (zh ? '计时不全' : 'timing unavailable') : formatRideDuration(duration_s, null, locale));
    }
    overlaySummary = fields.join(' · ');
    view.el('gpx-status').textContent = overlaySummary;
  } catch (error) {
    if (active !== gpxEpoch) return;
    const message = error.message === 'limit' ?
      zh ? '请选择不超过 1 MiB 且最多含 5,000 个轨迹点的 GPX。' : 'Choose a GPX file up to 1 MiB and 5,000 track points.' :
      zh ? '无法读取 GPX 轨迹。' : 'Could not read a GPX track.';
    view.el('gpx-status').textContent = [message, overlaySummary].filter(Boolean).join(' ');
  }
});
gpxClear.addEventListener('click', clearGpx);

async function openPage(number) {
  if (account === 'file') return;
  const active = ++epoch;
  const pages = accountRides[account];
  const rows = pages[number];
  if (!rows) return;
  page = number;
  failed = false;
  for (const ride of rows) {
    if (ride.detail_saved !== false) await view.readTrack(ride);
    if (failed || active !== epoch) return;
  }
  view.setPage(rows, { number: number + 1, previous: number > 0, next: number + 1 < pages.length,
    note: account === 'a' && !number ? `${copy.archiveId} · ${rides[0].ride_id}` : '',
    collectionScope: JSON.stringify(['synthetic-user', account]) });
}

const fileOption = document.createElement('option');
fileOption.value = 'file';
fileOption.textContent = zh ? '本地文件' : 'Local file';
const fileInput = view.el('ride-file'), fileStatus = view.el('ride-file-status');
fileInput.addEventListener('change', async () => {
  const [file] = fileInput.files;
  fileInput.value = '';
  if (!file) return;
  const active = ++epoch;
  account = 'file';
  closeFile.hidden = false;
  view.el('sample-mode').textContent = fileOption.textContent;
  accounts.append(fileOption);
  accounts.value = 'file';
  clearGpx();
  view.clear();
  fileStatus.textContent = '';
  try {
    const selection = await readPortableFile(file);
    if (epoch === active) view.setPortableFile(selection);
  } catch (error) {
    if (epoch !== active) return;
    fileStatus.textContent = error.message === 'file_too_large'
      ? (zh ? '文件超过 4 MiB。' : 'The file exceeds 4 MiB.')
      : error.name === 'NotReadableError' ? (zh ? '请确认文件已下载到此设备，然后重新选择。' : 'Download the file to this device, then select it again.')
      : error.message === 'unsupported_version' ? (zh ? '此文件需要其他版本的回放页。' : 'This file needs a different version of the replay page.')
      : (zh ? '无法读取此文件。请使用从 Ninebot 地图导出的行程副本。' : 'Choose a ride file exported from the Ninebot map.');
  }
});

closeFile.addEventListener('click', () => {
  accounts.value = 'a';
  accounts.dispatchEvent(new Event('change'));
});
accounts.addEventListener('change', () => {
  closeFile.hidden = true;
  view.el('sample-mode').textContent = sampleCaption;
  fileOption.remove();
  fileStatus.textContent = '';
  account = accounts.value;
  clearGpx();
  view.clear();
  void openPage(0);
});
view.el('previous').addEventListener('click', () => void openPage(page - 1));
view.el('next').addEventListener('click', () => void openPage(page + 1));
window.addEventListener('pagehide', () => {
  epoch++; clearGpx(); view.clear(); fileStatus.textContent = '';
  if (account === 'file') {
    fileOption.remove(); accounts.value = account = 'a'; page = 0;
    closeFile.hidden = true; view.el('sample-mode').textContent = sampleCaption;
  }
});
window.addEventListener('pageshow', event => { if (event.persisted) void openPage(page); });
await openPage(0);
