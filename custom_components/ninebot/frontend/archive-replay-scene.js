import { RideStage, stageCopy, stageIcon, stageStyles } from './ride-stage.js';
import { collectionMarkup, rideDialogs } from './archive-replay-template.js';

/** Adapt the archive's authorized discovery, collection and paging controls to the shared ride surface. */
export function mountArchiveScene(root, locale, synthetic) {
  const copy = stageCopy(locale);
  root.innerHTML = `<main class="archive-atlas">
    <header class="archive-bar"><button id="menu" type="button" hidden></button>
      <h1 id="map-heading" tabindex="-1" data-copy="map_title"></h1>
      <span id="sample-mode"></span><a id="language" href="?lang=zh-Hans"></a></header>
    <div class="archive-frame"></div>${rideDialogs}</main>`;
  const stage = new RideStage(root.querySelector('.archive-frame'), locale), p = stage.parts;
  stageStyles(root);
  const el = id => root.querySelector('#' + id);
  el('sample-mode').textContent = synthetic ? copy.synthetic : '';
  const menu = el('menu');
  menu.innerHTML = '<svg aria-hidden="true" viewBox="0 0 24 24" width="22" height="22"><path d="M3 6h18M3 12h18M3 18h18" fill="none" stroke="currentColor" stroke-width="2"/></svg>';
  for (const [part, id] of Object.entries({ status: 'startup', body: 'workspace', viewport: 'viewport',
    placeholder: 'map-message', play: 'play', transport: 'transport', slider: 'timeline',
    position: 'position', timelineTitle: 'timeline-label' })) p[part].id = id;
  p.timelineTitle.dataset.copy = 'timeline';
  p.body.hidden = true;
  p.tools.innerHTML = `<button id="fit" type="button">${stageIcon('fit')}</button>`;
  p.library.innerHTML = `<details class="archive-filter"><summary>${copy.filters}</summary><div id="archive-controls"></div></details>
    <div class="archive-compare"><button id="compare" type="button" aria-pressed="false"></button>
      <button id="keep-ride" type="button" hidden></button></div>
    ${collectionMarkup}<div id="rides" class="rides" role="group" aria-label="${copy.rides}" tabindex="-1"></div>
    <nav id="pages" hidden><button id="previous" type="button"></button><span id="page"></span><button id="next" type="button"></button></nav>
    `;
  p.details.innerHTML = `<section id="statistics">
    <table><caption class="ride-visually-hidden" data-copy="totals"></caption><thead><tr>
      <th scope="col" data-copy="ride_metric"></th><th scope="col" data-copy="active_route"></th>
      <th scope="col" class="selected" id="selected-heading" data-copy="selected" hidden></th></tr></thead><tbody id="metrics"></tbody></table>
    <p id="archive-id" class="note"></p><p id="quality" class="note"></p><p id="sample" class="note" hidden></p><button id="more-points" type="button" hidden></button></section>`;
  const active = document.createElement('span');
  active.id = 'active';
  active.className = 'ride-visually-hidden';
  active.setAttribute('role', 'status');
  p.viewport.after(active);
  p.slider.setAttribute('aria-labelledby', p.timelineTitle.id);
  p.slider.setAttribute('aria-describedby', 'active');
  for (const dialog of root.querySelectorAll('dialog:not(.stage-sheet)')) dialog.classList.add('stage-feature');
  return stage;
}
