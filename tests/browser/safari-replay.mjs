/** Run on Apple Safari using safaridriver; all ride data comes from the local fixture. */
import assert from 'node:assert/strict';
import { setTimeout as delay } from 'node:timers/promises';
import { serveReplay } from './replay-server.mjs';

const platform = process.argv[2] || 'macOS';
assert.ok(['macOS', 'iOS'].includes(platform));
const capabilities = { browserName: 'Safari', platformName: platform };
if (platform === 'iOS') {
  capabilities['safari:useSimulator'] = true;
  capabilities['safari:deviceUDID'] = process.env.SIMULATOR_UDID;
}
const endpoint = 'http://127.0.0.1:4444';
let session = '';
async function request(method, path, data) {
  const res = await fetch(endpoint + session + path, { method,
    headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data),
    signal: AbortSignal.timeout(90000) });
  const { value } = await res.json();
  if (!res.ok) throw new Error(method + ' ' + path + ': ' + JSON.stringify(value));
  return value;
}
const js = (script, ...args) => request('POST', '/execute/sync', { script, args });
const elementKey = 'element-6066-11e4-a52e-4f735466cecf';
async function element(expression) {
  const result = await js('return ' + expression);
  assert.ok(result?.[elementKey], expression);
  return '/element/' + result[elementKey];
}
async function waitFor(expression) {
  for (let i = 0; i < 80; i++) {
    if (await js('return Boolean(' + expression + ')')) return;
    await delay(150);
  }
  const snapshot = await js('const c=window.fixtureCard;return {ride:c?.activeRide?.vehicle_label,'
    + 'busy:c?.busy,events:window.userEvents,picker:c?.view?.ui.picker.open,sliderEvents:window.replayInputs}');
  throw new Error('Timed out: ' + expression + ' ' + JSON.stringify(snapshot));
}
const dom = 'fixtureCard.shadowRoot';
const ui = 'fixtureCard.view.ui.';
async function click(expression) {
  // On iPhone the library and map occupy different screens. Finish scrolling before the tap.
  const modal = await js('return Boolean(' + expression + '.closest("dialog[open]"))');
  await js(expression + '.scrollIntoView({block:arguments[0],inline:"nearest",behavior:"instant"})', modal ? 'nearest' : 'center');
  await request('POST', '/execute/async', { script:
    'const done=arguments[0];requestAnimationFrame(()=>requestAnimationFrame(()=>done(null)))', args: [] });
  if (platform !== 'iOS') {
    await request('POST', await element(expression) + '/click', {});
    return;
  }
  await delay(400);
  const target = await js('const e=' + expression + ',r=e.getBoundingClientRect();'
    + 'const x=Math.round(r.left+r.width/2), y=Math.round(r.top+r.height/2);'
    + 'const hit=e.getRootNode().elementFromPoint(x,y); return {x,y,hit:hit?.tagName,'
    + 'matches:e===hit||e.contains(hit),width:innerWidth,height:innerHeight}');
  assert.equal(target.matches, true, expression + ' ' + JSON.stringify(target));
  // Top-layer controls have their own coordinate space when mobile Safari moves its toolbar.
  const origin = modal ? await js('return ' + expression) : 'viewport';
  await request('POST', '/actions', { actions: [{ type: 'pointer', id: 'finger',
    parameters: { pointerType: 'touch' }, actions: [
      { type: 'pointerMove', x: modal ? 0 : target.x, y: modal ? 0 : target.y, duration: 0, origin },
      { type: 'pointerDown', button: 0 }, { type: 'pause', duration: 100 }, { type: 'pointerUp', button: 0 },
    ] }] });
  await request('DELETE', '/actions');
}

const { server, origin } = await serveReplay();
try {
  const opened = await request('POST', '/session', { capabilities: { alwaysMatch: capabilities } });
  session = '/session/' + opened.sessionId;
  console.log('Safari session:', opened.capabilities.browserVersion, opened.capabilities.platformName,
    opened.capabilities['safari:platformVersion']);
  await request('POST', '/url', { url: origin + '/?overlap&english&dashboard' });
  await waitFor('window.fixtureCard?.routeMap.renderer && !fixtureCard.busy');
  await js('window.userEvents=[]; for(const type of ["pointerdown","pointerup","pointercancel","touchstart","touchend","click","change"])' +
    'document.addEventListener(type,e=>{const n=e.composedPath()[0];userEvents.push([type,n.dataset?.control||n.tagName,n.className,e.clientX,e.clientY]);' +
    'if(userEvents.length>12)userEvents.shift()},true)');
  await click(dom + '.querySelector("[data-part=pick]")');
  await waitFor('fixtureCard.view.stage.parts.sheet.open');
  const rideRow = await element(dom + '.querySelector(".choose[aria-pressed=true]")');
  assert.match(await request('GET', rideRow + '/computedlabel'), /Synthetic A.*2026/);
  await click(dom + '.querySelector("[data-control=compare-mode]")');
  await waitFor(ui + 'compareToggle.getAttribute("aria-pressed") === "true"');
  await click(dom + '.querySelectorAll(".overlay")[1]');
  await waitFor('fixtureCard.activeTrack?.label === "Synthetic B" && !fixtureCard.busy');
  await click(dom + '.querySelector("[data-part=close]")');
  await waitFor('!fixtureCard.view.stage.parts.sheet.open');
  const readCount = await js('return fixtureRequests.length');
  const metrics = () => js('return Array.from(' + dom + '.querySelectorAll(".ride-statistics .current-value"), n => n.textContent)');
  const initial = await metrics();
  assert.equal(initial[0], '2.4 km');
  assert.deepEqual(initial.slice(2), ['120 Wh', '50.0 Wh/km', '9.6 km/h']);
  await js('window.initialMap = fixtureCard.routeMap.renderer.map; window.initialChip = ' +
    dom + '.querySelector("[data-part=pick]")');
  await click('fixtureCard.routeMap.root.querySelectorAll(".ninebot-route-pin")[1]');
  await waitFor(ui + 'picker.open');
  const dialog = await element(ui + 'picker');
  assert.equal(await request('GET', dialog + '/computedrole'), 'dialog');
  assert.equal(await request('GET', dialog + '/computedlabel'), 'Choose a ride at this spot');
  const options = await js('return Array.from(' + ui + 'choices.children, b => b.textContent)');
  assert.equal(options.length, 2);
  assert.match(options[0], /1 · Synthetic A/);
  assert.match(options[1], /2 · Synthetic B/);
  await click(ui + 'choices.firstElementChild');
  await waitFor(dom + '.activeElement === initialChip && fixtureCard.activeTrack?.label === "Synthetic A"');
  assert.match(await request('GET', await element('initialChip') + '/computedlabel'), /Synthetic A/);
  assert.equal(await js('return initialChip.getAttribute("aria-expanded")'), 'false');
  const active = await metrics();
  assert.equal(active[0], '1.2 km');
  assert.notEqual(active[1], initial[1]);
  assert.deepEqual(active.slice(2), ['90 Wh', '75.0 Wh/km', '7.2 km/h']);
  const compared = await js('return Array.from(' + dom + '.querySelectorAll("td.selected-value"), n => n.textContent)');
  assert.deepEqual(compared, ['3.6 km', '25 min', '210 Wh', '58.3 Wh/km', '8.6 km/h']);
  const slider = await element(ui + 'slider');
  const role = await request('GET', slider + '/computedrole');
  const label = await request('GET', slider + '/computedlabel');
  assert.equal(role, 'slider');
  assert.match(label, /1 · Synthetic A/);
  const announcement = await js('return ' + ui + 'activeRoute.textContent');
  assert.match(announcement, /Current ride · 1 · Synthetic A/);
  const range = await js('const s=' + ui + 'slider; window.replayInputs=[];'
    + 'for (const name of ["pointerdown","pointerup","pointercancel","input","change"]) '
    + 's.addEventListener(name,e=>replayInputs.push([e.type,e.isTrusted,e.pointerType,!!fixtureCard.playback]),true);'
    + 'return s');
  const move = (x, duration) => ({ type: 'pointerMove', x: Math.round(x), y: 0, duration, origin: range });
  const gesture = async actions => {
    await request('POST', '/actions', { actions: [{ type: 'pointer', id: 'reader',
      parameters: { pointerType: platform === 'iOS' ? 'touch' : 'mouse' }, actions }] });
    await request('DELETE', '/actions');
  };
  await click(ui + 'play');
  await waitFor('fixtureCard.index > 0 && fixtureCard.playback');
  await gesture([move(0, 0), { type: 'pointerDown', button: 0 }, { type: 'pointerUp', button: 0 }]);
  await waitFor('!fixtureCard.playback && replayInputs.some(([name,trusted,,playing])=>name==="pointerdown"&&trusted&&playing)');
  // Measure a stationary thumb. While playing it advances every 100 ms between WebDriver calls.
  const [width, start, max] = await js('const s=' + ui + 'slider; replayInputs.length=0;'
    + 'return [s.getBoundingClientRect().width,s.valueAsNumber,Number(s.max)]');
  const target = start / max > .55 ? .35 : .75;
  const offset = fraction => (fraction - .5) * (width - 20);
  await gesture([move(offset(start / max), 0), { type: 'pointerDown', button: 0 },
    { type: 'pause', duration: 220 }, move(offset(target), 300), { type: 'pointerUp', button: 0 }]);
  await waitFor('replayInputs.some(([name,trusted])=>name==="input"&&trusted) && fixtureCard.index !== ' + start);
  const state = await js('const c=fixtureCard,u=c.view.ui,i=c.index,p=c.activeTrack.points[i],'
    + 'xy=c.routeMap.renderer.focus.getLatLng();return {index:i,count:c.activeTrack.points.length,'
    + 'sequence:p.sequence,cursor:[xy.lat,xy.lng],point:[p.latitude,p.longitude],position:u.position.textContent,'
    + 'value:u.slider.getAttribute("aria-valuetext"),playing:!!c.playback,requests:fixtureRequests.length,'
    + 'stableMap:initialMap===c.routeMap.renderer.map,announcement:u.activeRoute.textContent,inputs:replayInputs}');
  assert.ok(state.inputs.some(([name, trusted]) => name === 'input' && trusted), JSON.stringify(state));
  assert.ok(state.index > 16 && state.index < state.count - 1, JSON.stringify(state));
  assert.equal(Math.sign(state.index - start), Math.sign(target * max - start));
  assert.equal(state.playing, false);
  assert.deepEqual(state.cursor, state.point);
  assert.equal(state.position, (state.index + 1) + ' / ' + state.count);
  assert.equal(state.value, 'Point ' + (state.index + 1) + ' of ' + state.count +
    ' · Source point sequence ' + state.sequence + ' · Compared ride 2 · Source point sequence ' + state.sequence);
  assert.equal(state.stableMap, true);
  assert.equal(state.announcement, announcement);
  assert.equal(state.requests, readCount);
  assert.deepEqual(await metrics(), active);
  console.log(JSON.stringify({ platform, role, label, options, metrics: active, ...state }));
} finally {
  try { if (session) await request('DELETE', ''); }
  finally { await new Promise(resolve => server.close(resolve)); }
}
