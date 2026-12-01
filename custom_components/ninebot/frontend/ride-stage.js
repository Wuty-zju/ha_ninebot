/** Shared presentation for the dashboard, HA archive and standalone ride viewer. */
import { formatRideDuration } from './trip-format.js';
import { LABELS } from './labels.js';
import { digits } from './trip-browser.js';
import { onRouteTap, SPEED_COLORS } from './route-map.js';
import { relativeSpeedPaths } from './local-tracks.js';

const COPY = {
  en: { rides: 'Choose a ride', details: 'Ride details', close: 'Close', noRide: 'Choose a ride',
    date: 'Date unavailable', compared: 'rides on the map', compare: 'Compare rides',
    noTiles: 'No basemap', distance: 'Distance', duration: 'Duration', energy: 'Energy',
    filters: 'Dates and vehicles', synthetic: 'Sample rides', shortDetails: 'Details', play: 'Play', pause: 'Pause' },
  zh: { rides: '选择行程', details: '行程详情', close: '关闭', noRide: '选择行程', date: '日期待补',
    compared: '趟同图', compare: '比较行程', noTiles: '无底图',
    distance: '里程', duration: '时长', energy: '耗电', filters: '日期与车辆', synthetic: '示例行程',
    shortDetails: '详情', play: '播放', pause: '暂停' },
};

const phrases = {
  'zh-Hant': ['選擇行程', '行程詳情', '關閉', '日期待補', '趟同圖', '無底圖'],
  de: ['Fahrt wählen', 'Fahrtdetails', 'Schließen', 'Datum unbekannt', 'Fahrten auf der Karte', 'Ohne Grundkarte'],
  fr: ['Choisir un trajet', 'Détails du trajet', 'Fermer', 'Date inconnue', 'trajets sur la carte', 'Sans fond de carte'],
  es: ['Elegir trayecto', 'Detalles del trayecto', 'Cerrar', 'Fecha desconocida', 'trayectos en el mapa', 'Sin mapa base'],
  it: ['Scegli un viaggio', 'Dettagli del viaggio', 'Chiudi', 'Data sconosciuta', 'viaggi sulla mappa', 'Senza mappa di base'],
  pt: ['Escolher percurso', 'Detalhes do percurso', 'Fechar', 'Data desconhecida', 'percursos no mapa', 'Sem mapa de base'],
  ru: ['Выбрать поездку', 'Подробности поездки', 'Закрыть', 'Дата неизвестна', 'поездок на карте', 'Без подложки'],
  ja: ['走行を選択', '走行の詳細', '閉じる', '日付不明', '件を地図に表示', 'ベースマップなし'],
  ko: ['주행 선택', '주행 상세', '닫기', '날짜 미상', '개 주행 표시', '기본 지도 없음'],
  nl: ['Rit kiezen', 'Ritgegevens', 'Sluiten', 'Datum onbekend', 'ritten op de kaart', 'Geen basiskaart'],
  pl: ['Wybierz przejazd', 'Szczegóły przejazdu', 'Zamknij', 'Nieznana data', 'przejazdy na mapie', 'Bez mapy bazowej'],
  uk: ['Вибрати поїздку', 'Подробиці поїздки', 'Закрити', 'Дата невідома', 'поїздок на мапі', 'Без базової мапи'],
  tr: ['Sürüş seç', 'Sürüş ayrıntıları', 'Kapat', 'Tarih bilinmiyor', 'sürüş haritada', 'Altlık harita yok'],
  hi: ['यात्रा चुनें', 'यात्रा का विवरण', 'बंद करें', 'तारीख अज्ञात', 'यात्राएँ मानचित्र पर', 'आधार मानचित्र उपलब्ध नहीं'],
  id: ['Pilih perjalanan', 'Detail perjalanan', 'Tutup', 'Tanggal tidak diketahui', 'perjalanan di peta', 'Tanpa peta dasar'],
  th: ['เลือกการเดินทาง', 'รายละเอียดการเดินทาง', 'ปิด', 'ไม่ทราบวันที่', 'เที่ยวบนแผนที่', 'ไม่มีแผนที่ฐาน'],
  vi: ['Chọn chuyến đi', 'Chi tiết chuyến đi', 'Đóng', 'Chưa rõ ngày', 'chuyến trên bản đồ', 'Không có bản đồ nền'],
  ar: ['اختر رحلة', 'تفاصيل الرحلة', 'إغلاق', 'التاريخ غير معروف', 'رحلات على الخريطة', 'بلا خريطة أساس'],
};
const localized = new Map();
export function stageCopy(locale) {
  const language = String(locale).split('-')[0];
  const key = /^(zh-(Hant|TW|HK|MO))/i.test(locale) ? 'zh-Hant' : language;
  if (COPY[key]) return COPY[key];
  if (!phrases[key]) return COPY.en;
  const localeKey = LABELS[locale] ? locale : key;
  if (!localized.has(localeKey)) {
    const labels = LABELS[localeKey];
    const [rides, details, close, date, compared, noTiles] = phrases[key];
    localized.set(localeKey, { rides, details, close, date, compared, noTiles, noRide: rides, shortDetails: details,
      compare: labels.compare, distance: labels.distance, duration: labels.duration, energy: labels.energy,
      filters: labels.filters, play: labels.play_points, pause: labels.pause_points });
  }
  return localized.get(localeKey);
}

const icons = {
  calendar: '<rect x="3.5" y="5.5" width="17" height="15" rx="3"/><path d="M7.5 3v5M16.5 3v5M4 10.5h16"/>',
  down: '<path d="m6.5 9.5 5.5 5.5 5.5-5.5"/>',
  details: '<circle cx="5" cy="12" r="1" fill="currentColor"/><circle cx="12" cy="12" r="1" fill="currentColor"/><circle cx="19" cy="12" r="1" fill="currentColor"/>',
  close: '<path d="m6 6 12 12M18 6 6 18"/>',
  play: '<path d="M7.5 4.8v14.4L19 12Z" fill="currentColor" stroke-linejoin="round"/>',
  pause: '<path d="M8.5 5.5v13M15.5 5.5v13" stroke-width="4" stroke-linecap="round"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8v.1"/>',
  fit: '<path d="M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5"/>',
};
export const stageIcon = name => `<svg aria-hidden="true" focusable="false" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${icons[name]}</svg>`;

const units = { distance: 'km', energy: 'Wh', energy_intensity: 'Wh/km', average_speed: 'km/h' };
export function rideReading(key, { value, precision }, locale) {
  if (value === null || !Number.isFinite(value)) return '—';
  if (key === 'duration') return formatRideDuration(value, null, locale);
  const places = value === 0 ? 0 : digits(precision);
  const number = new Intl.NumberFormat(locale, { minimumFractionDigits: places, maximumFractionDigits: places });
  return `${number.format(key === 'distance' ? value / 1000 : value)} ${units[key]}`;
}

export function rideDate(value, locale, timeZone = 'Asia/Shanghai', style = 'heading') {
  const date = new Date(value ?? NaN);
  if (!Number.isFinite(date.getTime())) return '';
  const options = style === 'day' ? { year: 'numeric', month: 'long', day: 'numeric', weekday: 'short' } :
    style === 'time' ? { hour: '2-digit', minute: '2-digit' } : { weekday: 'short', month: 'short', day: 'numeric' };
  return new Intl.DateTimeFormat(locale, { timeZone, ...options }).format(date);
}

export function yesterdayLabel(locale) {
  const label = new Intl.RelativeTimeFormat(locale, { numeric: 'auto' }).format(-1, 'day');
  return label.charAt(0).toLocaleUpperCase(locale) + label.slice(1);
}

/** A button visited outside its day group still identifies the calendar date. */
export function includeRideDay(timeLabel, day) {
  if (!day) return;
  const date = document.createElement('span');
  date.className = 'ride-visually-hidden';
  date.textContent = day + ' · ';
  timeLabel.prepend(date);
}

const metrics = ['distance', 'duration', 'energy'];
const markup = `
  <header class="stage-head">
    <div data-part="leading"></div>
    <button type="button" class="stage-pick" data-part="pick" aria-haspopup="dialog">
      <span class="stage-caption" data-part="vehicle"></span>
      <span class="stage-date"><strong data-part="date"></strong>${stageIcon('down')}</span>
    </button>
    <div class="stage-head-end" data-part="extra"></div>
    <button type="button" class="stage-circle" data-part="info" aria-haspopup="dialog">${stageIcon('details')}</button>
  </header>
  <div class="stage-status" data-part="status" role="status"></div>
  <section data-part="body">
    <div class="stage-map" data-part="viewport">
      <div class="stage-message" data-part="placeholder"></div>
      <div class="stage-map-tools" data-part="tools"></div>
      <span class="stage-map-note" data-part="basemap" hidden></span>
      <button type="button" class="stage-speed" data-part="speed" aria-pressed="true" hidden>
        <span aria-hidden="true"></span><span></span>
      </button>
    </div>
    <div class="stage-strip">
      <dl class="stage-readings">${metrics.map(k => `<div><dt data-label="${k}"></dt><dd data-reading="${k}">—</dd></div>`).join('')}</dl>
      <button type="button" class="stage-action" data-part="play"><span data-play-icon>${stageIcon('play')}</span><span data-pause-icon>${stageIcon('pause')}</span><span class="stage-action-label"></span></button>
      <button type="button" class="stage-action" data-part="summary" aria-haspopup="dialog" hidden>${stageIcon('info')}<span class="stage-action-label"></span></button>
    </div>
    <div class="stage-rail" data-part="transport">
      <label class="stage-sr" data-part="sliderLabel"><span data-part="timelineTitle"></span><input data-part="slider" type="range" min="0" max="0" step="1" value="0"></label>
      <span data-part="position" class="stage-position"></span>
      <div data-part="railEnd"></div>
    </div>
  </section>
  <dialog class="stage-sheet" data-part="sheet" aria-label="">
    <header class="stage-sheet-head"><h2 data-part="sheetTitle"></h2><button type="button" class="stage-circle" data-part="close">${stageIcon('close')}</button></header>
    <section data-part="library" class="stage-sheet-body" hidden></section>
    <section data-part="details" class="stage-sheet-body" hidden></section>
  </dialog>`;

/** The host owns permission, selection and fetching. This view only handles presentation and focus. */
export class RideStage {
  constructor(host, locale = 'en') {
    this.element = document.createElement('div');
    this.element.className = 'ride-stage';
    this.element.innerHTML = markup;
    host.append(this.element);
    this.parts = Object.fromEntries([...this.element.querySelectorAll('[data-part]')].map(n => [n.dataset.part, n]));
    this.readings = Object.fromEntries([...this.element.querySelectorAll('[data-reading]')].map(n => [n.dataset.reading, n]));
    const { pick, info, summary, close, sheet } = this.parts;
    this.speedEnabled = true;
    const speed = this.parts.speed;
    speed.firstElementChild.style.backgroundImage = `linear-gradient(to right, ${SPEED_COLORS.join(', ')})`;
    speed.addEventListener('click', () => {
      this.speedEnabled = !this.speedEnabled;
      speed.setAttribute('aria-pressed', String(this.speedEnabled));
      this.onSpeedChange?.();
    });
    pick.addEventListener('click', () => this.open('library', pick));
    info.addEventListener('click', () => this.open('details', info));
    summary.addEventListener('click', () => this.open('details', summary));
    const dismiss = () => this.close();
    close.addEventListener('click', dismiss);
    onRouteTap(close, dismiss);
    sheet.addEventListener('close', () => this.finishClose());
    sheet.addEventListener('cancel', event => {
      event.preventDefault();
      this.close();
    });
    sheet.addEventListener('click', event => {
      if (event.target !== sheet) return;
      const box = sheet.getBoundingClientRect();
      if (event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom) this.close();
    });
    this.setLocale(locale);
  }

  setLocale(locale) {
    if (this.locale === locale) return;
    this.locale = locale;
    const copy = stageCopy(locale);
    this.parts.date.textContent = copy.noRide;
    for (const label of this.element.querySelectorAll('[data-label]')) label.textContent = copy[label.dataset.label];
    for (const [key, text] of [['info', copy.details], ['summary', copy.details], ['close', copy.close]]) {
      this.parts[key].setAttribute('aria-label', text);
      this.parts[key].title = text;
    }
    this.parts.summary.lastElementChild.textContent = copy.shortDetails;
    this.parts.basemap.textContent = copy.noTiles;
  }

  speedLayer(track, labels) {
    const control = this.parts.speed;
    control.hidden = !relativeSpeedPaths(track).length;
    control.lastElementChild.textContent = labels.relative_speed;
    return control.hidden || !this.speedEnabled ? null : track;
  }

  open(page, trigger = this.parts.pick) {
    const { sheet, library, details, sheetTitle, pick, info } = this.parts;
    this.trigger = trigger;
    library.hidden = page !== 'library';
    details.hidden = !library.hidden;
    const label = stageCopy(this.locale)[library.hidden ? 'details' : 'rides'];
    sheetTitle.textContent = label;
    sheet.setAttribute('aria-label', label);
    pick.setAttribute('aria-expanded', String(!library.hidden));
    info.setAttribute('aria-expanded', String(library.hidden));
    sheetTitle.parentElement.after(this.parts.status);
    if (!sheet.open) sheet.showModal();
    if (page === 'library') {
      const current = library.querySelector('button.choose[aria-pressed="true"], button.ride[aria-pressed="true"]');
      current?.focus();
    }
  }

  close() {
    if (!this.parts.sheet.open) return;
    this.parts.sheet.close();
    this.finishClose();
  }

  finishClose() {
    const trigger = this.trigger;
    if (this.parts.sheet.open || !trigger) return;
    this.trigger = null;
    this.parts.pick.setAttribute('aria-expanded', 'false');
    this.parts.info.setAttribute('aria-expanded', 'false');
    this.parts.body.before(this.parts.status);
    this.onDismiss?.();
    // Return focus now, before the user's next interaction with the map or slider.
    const target = trigger.isConnected && !trigger.hidden && !trigger.disabled ? trigger : this.parts.pick;
    if (target.isConnected) target.focus({ preventScroll: true });
  }

  present(ride, readings, count = 0, timeZone = 'Asia/Shanghai') {
    const p = this.parts, copy = stageCopy(this.locale);
    p.date.textContent = ride ? rideDate(ride.start_time, this.locale, timeZone) || copy.date : copy.noRide;
    const caption = ride ? [ride.vehicle_label, rideDate(ride.start_time, this.locale, timeZone, 'time')].filter(Boolean) : [];
    if (count > 1) caption.push(`${count} ${copy.compared}`);
    p.vehicle.textContent = caption.join(' · ');
    p.vehicle.hidden = !caption.length;
    p.pick.setAttribute('aria-label', [copy.rides, ...caption, ride && p.date.textContent].filter(Boolean).join(' · '));
    for (const key of metrics) this.readings[key].textContent = ride ? rideReading(key, readings[key], this.locale) : '—';
    p.info.disabled = !ride;
    p.summary.disabled = !ride;
  }

  playback(available, playing, label) {
    const p = this.parts;
    p.play.hidden = p.transport.hidden = !available;
    p.summary.hidden = available;
    p.play.dataset.playing = String(playing);
    p.play.setAttribute('aria-label', label);
    p.play.title = label;
    p.play.lastElementChild.textContent = stageCopy(this.locale)[playing ? 'pause' : 'play'];
  }
}

export function stageStyles(root) {
  const css = document.createElement('link');
  css.rel = 'stylesheet';
  css.href = new URL('./ride-stage.css', import.meta.url).href;
  root.prepend(css);
}
