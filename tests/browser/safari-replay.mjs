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
    + 'busy:c?.busy,events:window.userEvents,picker:c?.view?.ui.picker.open,sliderEvents:window.replayInputs,focused:document.activeElement?.dataset.part,sheet:document.querySelector("[data-part=sheet]")?.open,touch:window.rideTouchLog}');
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
    + 'matches:e===hit||e.contains(hit),button:e.matches("button"),width:innerWidth,height:innerHeight}');
  assert.equal(target.matches, true, expression + ' ' + JSON.stringify(target));
  // Let Safari locate its buttons after scrolling or moving the mobile toolbar.
  const centered = modal || target.button;
  const origin = centered ? await js('return ' + expression) : 'viewport';
  await request('POST', '/actions', { actions: [{ type: 'pointer', id: 'finger',
    parameters: { pointerType: 'touch' }, actions: [
      { type: 'pointerMove', x: centered ? 0 : target.x, y: centered ? 0 : target.y, duration: 0, origin },
      { type: 'pointerDown', button: 0 }, { type: 'pause', duration: 100 }, { type: 'pointerUp', button: 0 },
    ] }] });
  await request('DELETE', '/actions');
}

let server;
try {
  const startSession = () => request('POST', '/session', { capabilities: { alwaysMatch: capabilities } });
  const opened = await startSession().catch(async error => {
    if (platform !== 'iOS' || !/session not created.*timed out/i.test(error.message)) throw error;
    console.log('Simulator browser still starting; reconnecting once.');
    return startSession();
  });
  session = '/session/' + opened.sessionId;
  console.log('Safari session:', opened.capabilities.browserVersion, opened.capabilities.platformName,
    opened.capabilities['safari:platformVersion']);
  if (process.argv[3] === 'portable') {
    const { checkSafariPortable } = await import('./safari-portable.mjs');
    await checkSafariPortable({ platform, request, js, element, waitFor, click });
  } else {
    const replay = await serveReplay();
    server = replay.server;
    await checkMap(replay.origin);
  }
} finally {
  try { if (session) await request('DELETE', ''); }
  finally { if (server?.listening) await new Promise(resolve => server.close(resolve)); }
}

async function checkMap(origin) {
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
  const readsBeforePicking = await js('return fixtureRequests.length');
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
  assert.equal(await js('return fixtureRequests.length'), readsBeforePicking);
  await click(ui + 'source');
  await waitFor("fixtureCard.observed.state === 'ready'");
  const readCount = await js('return fixtureRequests.length');
  const slider = await element(ui + 'slider');
  const role = await request('GET', slider + '/computedrole');
  const label = await request('GET', slider + '/computedlabel');
  assert.equal(role, 'slider');
  assert.match(label, /1 · Synthetic A/);
  const announcement = await js('return ' + ui + 'activeRoute.textContent');
  assert.match(announcement, /Current ride · 1 · Synthetic A/);
  const range = await js('const s=' + ui + 'slider; window.replayInputs=[];'
    + 'for (const name of ["pointerdown","pointerup","pointercancel","input","change"]) '
    + 's.addEventListener(name,e=>replayInputs.push([e.type,e.isTrusted,e.pointerType]),true);'
    + 'return s');
  const move = (x, duration) => ({ type: 'pointerMove', x: Math.round(x), y: 0, duration, origin: range });
  const gesture = async actions => {
    await request('POST', '/actions', { actions: [{ type: 'pointer', id: 'reader',
      parameters: { pointerType: platform === 'iOS' ? 'touch' : 'mouse' }, actions }] });
    await request('DELETE', '/actions');
  };
  const [width, start, max] = await js('const s=' + ui + 'slider; replayInputs.length=0;'
    + 'return [s.getBoundingClientRect().width,s.valueAsNumber,Number(s.max)]');
  const target = 0.16;
  const offset = fraction => (fraction - .5) * (width - 20);
  await gesture([move(offset(start / max), 0), { type: 'pointerDown', button: 0 },
    { type: 'pause', duration: 220 }, move(offset(target), 300), { type: 'pointerUp', button: 0 }]);
  await waitFor('replayInputs.some(([name,trusted])=>name==="input"&&trusted) && fixtureCard.view.ui.slider.valueAsNumber !== ' + start);
  const state = await js('const c=fixtureCard,u=c.view.ui, point=c.routeMap.point;'
    + 'return {offset:u.slider.valueAsNumber,time:c.observed.time-c.observed.window.start,'
    + 'cursor:point && [point.latitude,point.longitude],position:c.view.stage.parts.position.textContent,'
    + 'value:u.slider.getAttribute("aria-valuetext"),requests:fixtureRequests.length,'
    + 'stableMap:initialMap===c.routeMap.renderer.map,announcement:u.activeRoute.textContent,inputs:replayInputs}');
  assert.ok(state.inputs.some(([name, trusted]) => name === 'input' && trusted), JSON.stringify(state));
  assert.ok(state.offset > 40 && state.offset < 300, JSON.stringify(state));
  assert.equal(state.offset, state.time);
  assert.deepEqual(state.cursor, [30.02, 120.2]);
  assert.match(state.value, /Synthetic A.*Synthetic B/);
  assert.match(state.position, /2\/2/);
  assert.equal(state.stableMap, true);
  assert.equal(state.announcement, announcement);
  assert.equal(state.requests, readCount);
  assert.deepEqual(await metrics(), active);
  console.log(JSON.stringify({ platform, role, label, options, metrics: active, ...state }));
}
