/** Offline Apple Safari handoff using only the existing two-vehicle fixture. */
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { mkdtemp, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { basename, dirname, join } from 'node:path';
import { pathToFileURL } from 'node:url';
import { serveReplay } from './replay-server.mjs';
import { portableDocument, portableSelection } from '../../custom_components/ninebot/frontend/portable-rides.js';
import { syntheticDetail, syntheticRide, syntheticVehicles } from '../../examples/ride-replay/synthetic-archive.mjs';

function overlappingReport() {
  const routes = syntheticVehicles.map(({ device_id }, slot) => ({
    ride: { ...syntheticRide(device_id, { august: !!slot, sameId: true, overlap: true, incomplete: !!slot }),
      vehicle_label: 'City' }, slot, key: device_id,
  }));
  const rows = routes.map(({ ride }) => {
    const saved = syntheticDetail(ride, { include_track: true, max_points: 60, point_offset: 0 }, { overlap: true }).ride;
    return { ...ride, geometry: { kind: saved.track_summary.geometry_kind, total: saved.track_summary.total_known,
      points: saved.track.map(p => [p.sequence, p.latitude, p.longitude]) } };
  });
  return portableDocument(portableSelection(routes, routes[1].key, rows, true), 'zh-Hans');
}

export async function checkSafariPortable({ platform, request, js, element, waitFor, click }) {
  const container = platform === 'iOS' ? join(execFileSync('xcrun', ['simctl', 'get_app_container',
    process.env.SIMULATOR_UDID, 'com.apple.mobilesafari', 'data'], { encoding: 'utf8' }).trim(), 'tmp') : tmpdir();
  const folder = await mkdtemp(join(container, 'ninebot-rides-'));
  const file = join(folder, 'two-rides.html'), report = overlappingReport();
  const selector = css => 'document.querySelector(' + JSON.stringify(css) + ')';
  const label = async expression => request('GET', await element(expression) + '/computedlabel');
  let server;
  async function checkLocalFile() {
    const paths = [['host', file]];
    if (platform === 'iOS') paths.push(['device', join('/private/var/mobile/Containers/Data/Application',
      basename(dirname(container)), 'tmp', basename(folder), basename(file))]);
    let opened = false;
    for (const [source, path] of paths) {
      let navigation = 'loaded';
      try { await request('POST', '/url', { url: pathToFileURL(path).href }); }
      catch (error) { navigation = error.message; }
      opened = await js('return location.protocol === "file:" && Boolean(document.querySelector("#ninebot-rides"))');
      console.log(JSON.stringify({ platform, source, directFile: opened, navigation, protocol: await js('return location.protocol') }));
      if (opened) break;
    }
    assert.ok(opened, 'Safari should read the saved HTML before the fixture server starts');
    const headings = await js('return Array.from(document.querySelectorAll("main h2"), n=>n.textContent)');
    assert.deepEqual(headings, ['车辆 1 · 行程 1', '车辆 2 · 行程 2 · 导出时选中']);
    assert.deepEqual(await js('return Array.from(document.querySelectorAll("dl dd:last-child"),n=>n.textContent)'),
      ['1.2 km', '10分钟', '90 Wh', '2.4 km', '15分钟', '未记录']);
    assert.equal(await js('return performance.getEntriesByType("resource").filter(r=>/^https?:/.test(r.name)).length'), 0);
  }
  async function activateDetailsButton(control, expected) {
    // Exercise activation of the named button separately from finger hit testing on the map.
    await js('const b=' + control + ';b.focus();window.rideButtonActivated=false;' +
      'b.addEventListener("click",()=>{window.rideButtonActivated=true},{once:true})');
    await request('POST', await element(control) + '/click', {});
    await request('POST', '/execute/async', { script: 'const done=arguments[0];requestAnimationFrame(()=>requestAnimationFrame(()=>done(null)))', args: [] });
    if (await js('return window.rideButtonActivated || (' + expected + ')')) return 'Safari element click';
    // Some SafariDriver taps land outside the requested control after scrolling. Activate
    // that focused control using the browser's keyboard and report which input succeeded.
    await js(control + '.focus()');
    await request('POST', '/actions', { actions: [{ type: 'key', id: 'keyboard', actions: [
      { type: 'keyDown', value: '\uE007' }, { type: 'keyUp', value: '\uE007' },
    ] }] });
    await request('DELETE', '/actions');
    return 'Safari keyboard Enter';
  }
  try {
    await writeFile(file, report);
    await checkLocalFile();
    const replay = await serveReplay();
    server = replay.server;
    await request('POST', '/url', { url: replay.origin + '/replay/?lang=zh-Hans' });
    const mapRoot = 'document.querySelector(".route-map")?.shadowRoot';
    await waitFor(mapRoot + '?.querySelector(".leaflet-container .leaflet-marker-pane") && document.querySelector("#active")?.textContent');
    server.closeAllConnections();
    await new Promise(resolve => server.close(resolve));

    // SafariDriver file upload support differs across Apple platforms. Report exactly which handoff ran.
    const input = selector('#ride-file');
    let importMethod = 'WebDriver local file';
    try {
      await request('POST', await element(input) + '/value', { text: file, value: [file] });
    } catch (error) {
      if (!/unsupported|not supported|not interactable|invalid argument/i.test(error.message)) throw error;
      importMethod = 'File API from fixture bytes';
      await js('const d=new DataTransfer(); d.items.add(new File([arguments[0]],"two-rides.html",{type:"text/html"}));' +
        'const input=document.querySelector("#ride-file");input.files=d.files;input.dispatchEvent(new Event("change",{bubbles:true}));', report);
    }
    await waitFor('document.querySelector("#active").textContent.includes("车辆 2 · 行程 2")');
    assert.equal(await js('return document.querySelector("td.current").textContent'), '2.4 km');
    assert.equal(await js('return document.querySelectorAll("td.current")[2].textContent'), '—');
    console.log(JSON.stringify({ platform, importMethod, initialRide: 2 }));
    // Use the top pin: both trajectories really pass through the same midpoint.
    await waitFor(mapRoot + '.querySelectorAll(".ninebot-route-pin").length === 2');
    await click('Array.from(' + mapRoot + '.querySelectorAll(".ninebot-route-pin")).at(-1)');
    await waitFor('document.querySelector("#picker").open');
    const choices = selector('#choices');
    assert.deepEqual(await js('return Array.from(' + choices + '.children,b=>b.getAttribute("aria-pressed"))'), ['false', 'true']);
    const names = [await label(choices + '.firstElementChild'), await label(choices + '.lastElementChild')];
    assert.deepEqual(names, ['车辆 1 · 行程 1', '车辆 2 · 行程 2']);
    await click(choices + '.firstElementChild');
    const pick = selector('[data-part="pick"]'), summary = selector('[data-part="summary"]'), sheet = selector('[data-part="sheet"]');
    await waitFor('document.activeElement === ' + pick);
    assert.match(await label(pick), /车辆 1 · 行程 1/);
    assert.equal(await js('return document.querySelectorAll("td.current")[2].textContent'), '90 Wh');
    await js('window.originalDetails=' + summary);
    const openMethod = await activateDetailsButton(summary, sheet + '.open');
    await waitFor(sheet + '.open');
    assert.equal(await label(sheet), '行程详情 · 车辆 1 · 行程 1');
    const closeMethod = await activateDetailsButton(selector('[data-part="close"]'), '!' + sheet + '.open');
    await waitFor('document.activeElement === window.originalDetails && !' + sheet + '.open');
    assert.equal(await label('document.activeElement'), '行程详情 · 车辆 1 · 行程 1');
    assert.equal(await js('return window.originalDetails.getAttribute("aria-expanded")'), 'false');
    console.log(JSON.stringify({ platform, importMethod, openMethod, closeMethod, offline: !server.listening, names, returnedFocus: await label(summary) }));

  } finally {
    if (server?.listening) { server.closeAllConnections(); await new Promise(resolve => server.close(resolve)); }
    await rm(folder, { recursive: true, force: true });
  }
}
