/** A short guessing round over two to five expressly selected, local rides. */
import { LocalTracks, trackKey, trackSegments } from './local-tracks.js';
import { drawRouteSketch, postcardMetrics } from './ride-collection-postcard.js';
import { onRouteTap } from './route-map.js';

const COPY = {
  en: {
    title: 'Which ride was it?', numbers: 'Ride clues', sketch: 'An unlabeled section of the saved route',
    noSketch: 'This ride has no usable route section. Use its measurements.',
    reading: 'Checking the selected rides…', unavailable: 'The selection is no longer available.',
    noClue: 'This ride has no saved measurements for a clue.',
    reveal: 'Reveal ride', replay: 'Replay this ride', close: 'Close',
    answer: 'The ride was', guessed: 'You picked', right: 'You picked the ride.',
  },
  'zh-Hans': {
    title: '猜猜是哪趟行程', numbers: '行程线索', sketch: '已存路线中的一段无标注轮廓',
    noSketch: '这趟行程没有可用的连续路线片段，可以根据读数辨认。',
    reading: '正在核对所选行程…', unavailable: '所选行程当前无法读取。',
    noClue: '这趟行程缺少可以用作线索的读数。',
    reveal: '揭晓行程', replay: '回放这趟行程', close: '关闭',
    answer: '出题行程', guessed: '你的选择', right: '选中了这趟行程。',
  },
};

const key = ride => trackKey(ride.device_id, ride);

export function clueSegment(track) {
  if (track?.kind !== 'sampled_unverified') return [];
  const segments = trackSegments(track.points, track.kind);
  const longest = segments.reduce((chosen, part) => part.length > chosen.length ? part : chosen, []);
  if (longest.length < 4) return [];
  const count = Math.min(64, Math.max(4, Math.ceil(longest.length / 2)));
  const start = Math.floor((longest.length - count) / 2);
  const points = longest.slice(start, start + count);
  // Repeated samples at one location cannot yield a usable shape.
  return points.some(p => p.latitude !== points[0].latitude || p.longitude !== points[0].longitude) ? points : [];
}

export function mountRideQuiz(el, locale, labels, { readRide, detail, replay, labelRide, onReadError }) {
  const copy = COPY[locale], dialog = el('ride-quiz'), canvas = el('quiz-sketch');
  const choices = el('quiz-choices'), clue = el('quiz-clue'), result = el('quiz-result');
  const reveal = el('quiz-reveal'), play = el('quiz-replay');
  let generation = 0, round = null, pending = false;
  el('quiz-title').textContent = copy.title;
  el('quiz-close').textContent = copy.close;
  reveal.textContent = copy.reveal;
  play.textContent = copy.replay;
  canvas.setAttribute('aria-label', copy.sketch);

  function wipe() {
    choices.replaceChildren();
    clue.textContent = result.textContent = '';
    canvas.hidden = play.hidden = reveal.hidden = true;
    // Reset the bitmap when closing, revalidating, or changing accounts.
    canvas.width = 600;
  }
  function clear() {
    generation++;
    round = null;
    pending = false;
    wipe();
    if (dialog.open) dialog.close();
  }
  async function checked(refs) {
    const rows = await Promise.all(refs.map(readRide));
    if (!rows.every((row, i) => row && key(row) === key(refs[i]))) throw new Error('unavailable');
    return rows;
  }
  function unavailable(token, error) {
    if (generation !== token) return;
    round = null;
    pending = false;
    wipe();
    result.textContent = copy.unavailable;
    onReadError(error);
  }
  function activate(node, action) {
    node.addEventListener('click', action);
    onRouteTap(node, action);
  }
  async function answer(guess) {
    if (pending || !round) return;
    const token = generation, { refs, index } = round;
    pending = true;
    wipe();
    result.textContent = copy.reading;
    try {
      const rows = await checked(refs);
      if (generation !== token) return;
      pending = false;
      const name = at => `${at + 1} · ${labelRide(rows[at])}`;
      result.textContent = [guess === index ? copy.right : guess === null ? '' : `${copy.guessed} · ${name(guess)}.`,
        `${copy.answer} · ${name(index)}`].filter(Boolean).join(' ');
      play.hidden = false;
      play.focus();
    } catch (error) { unavailable(token, error); }
  }
  async function open(refs, useShape) {
    if (pending || refs.length < 2 || refs.length > 5) return;
    clear();
    const token = generation;
    pending = true;
    result.textContent = copy.reading;
    dialog.showModal();
    el('quiz-title').focus();
    try {
      let rows = await checked(refs);
      if (generation !== token) return;
      const index = Math.floor(Math.random() * rows.length), ride = rows[index];
      let points = [];
      if (useShape && ride.detail_saved === true) {
        const store = new LocalTracks(detail);
        await store.read(ride.device_id, ride, { firstChunkOnly: true });
        if (generation !== token) return;
        if (store.error && store.error !== 'query_detail_not_recorded') throw new Error(store.error);
        points = clueSegment(store.tracks.get(key(ride)));
        rows = await checked(refs);
        if (generation !== token) return;
      }
      const ctx = points.length ? canvas.getContext('2d') : null;
      if (ctx) {
        canvas.hidden = false;
        drawRouteSketch(ctx, [{ points, color: getComputedStyle(canvas).color }],
          { x: 300, y: 130, width: 552, height: 212, lineWidth: 5 });
      }
      const metrics = postcardMetrics([rows[index]], locale, labels).filter(([, value]) => value !== '—');
      clue.textContent = [useShape && !ctx ? copy.noSketch : '',
        metrics.length ? `${copy.numbers} · ${metrics.map(pair => pair.join(' ')).join(' · ')}` : copy.noClue].filter(Boolean).join(' ');
      for (const [at, candidate] of rows.entries()) {
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = `${at + 1} · ${labelRide(candidate)}`;
        activate(button, () => { if (token === generation) void answer(at); });
        choices.append(button);
      }
      round = { refs, index };
      result.textContent = '';
      pending = false;
      reveal.hidden = false;
    } catch (error) { unavailable(token, error); }
  }
  activate(reveal, () => void answer(null));
  activate(el('quiz-close'), clear);
  activate(play, async () => {
    if (pending || !round) return;
    const token = generation, ref = round.refs[round.index];
    pending = true;
    wipe();
    result.textContent = copy.reading;
    try {
      const [ride] = await checked([ref]);
      if (generation !== token) return;
      clear();
      const handoff = generation;
      try { await replay(ride, () => handoff === generation); }
      catch (error) { if (handoff === generation) onReadError(error); }
    } catch (error) { unavailable(token, error); }
  });
  dialog.addEventListener('cancel', clear);
  dialog.addEventListener('close', () => { if (!dialog.open && (round || pending)) clear(); });
  return { open, clear };
}
