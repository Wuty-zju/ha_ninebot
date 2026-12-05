export const collectionMarkup = `
<details id="collection-controls" hidden>
  <summary id="collection-summary">
    <span data-collection-copy="collection"></span>
    <span id="collection-total"></span>
  </summary>
  <div class="collection-body">
    <div class="collection-actions">
      <label class="collection-field"><span data-collection-copy="shelf"></span><select id="collection-shelf"></select></label>
      <button id="collection-open" data-collection-copy="open" type="button"></button>
      <button id="collection-save" data-collection-copy="save" type="button"></button>
    </div>
    <section id="commute-comparison" hidden></section>
    <div class="collection-actions" id="quiz-start" hidden>
      <button id="quiz-numbers" type="button" data-collection-copy="quizNumbers"></button>
      <button id="quiz-shape" type="button" data-collection-copy="quizShape"></button>
    </div>
    <ul id="collection-list" hidden></ul>
    <div class="collection-actions">
      <button id="collection-clear" data-collection-copy="clear" type="button"></button>
    </div>
    <div class="collection-actions">
      <label class="collection-field"><span data-collection-copy="exportFormat"></span><select id="journal-format"></select></label>
      <button id="journal-create" type="button" data-collection-copy="journal"></button>
      <label id="journal-dates-field" class="postcard-map-choice"><input id="journal-dates" type="checkbox"> <span data-collection-copy="journalDates"></span></label>
    </div>
    <div class="collection-actions postcard-actions">
      <label class="collection-field"><span data-collection-copy="month"></span><select id="postcard-month"></select></label>
      <button id="postcard-make" data-collection-copy="make" type="button"></button>
    </div>
    <label class="postcard-map-choice">
      <input id="postcard-map" type="checkbox" aria-describedby="postcard-privacy">
      <span data-collection-copy="map"></span>
    </label>
    <p id="postcard-privacy" class="collection-note" data-collection-copy="mapNote"></p>
    <p id="collection-status" class="collection-note" role="status"></p>
  </div>
</details>`;

export const rideDialogs = `
<dialog id="picker" aria-labelledby="picker-title">
  <h2 id="picker-title" data-copy="choose_route">Choose a ride at this spot</h2>
  <div id="choices"></div>
  <button id="cancel" type="button" data-copy="cancel">Cancel</button>
</dialog>
<dialog id="postcard-preview" aria-labelledby="postcard-title">
  <h2 id="postcard-title" data-collection-copy="title"></h2>
  <img id="postcard-image" alt="">
  <p id="postcard-note" class="note"></p>
  <div class="collection-actions postcard-actions">
    <button id="postcard-download" type="button" data-collection-copy="download"></button>
    <button id="postcard-close" data-collection-copy="close" type="button"></button>
  </div>
</dialog>
<dialog id="ride-quiz" aria-labelledby="quiz-title">
  <h2 id="quiz-title" tabindex="-1"></h2>
  <canvas id="quiz-sketch" width="600" height="260" role="img" hidden></canvas>
  <p id="quiz-clue"></p>
  <p id="quiz-result" role="status"></p>
  <div id="quiz-choices"></div>
  <div class="collection-actions">
    <button id="quiz-reveal" type="button" hidden></button>
    <button id="quiz-replay" type="button" hidden></button>
    <button id="quiz-close" type="button"></button>
  </div>
</dialog>
<template id="ride-template">
  <button class="ride" type="button" aria-pressed="false">
    <span class="marker" aria-hidden="true"></span>
    <span class="ride-body">
      <strong></strong>
      <span class="ride-time"></span>
    </span>
    <span class="ride-status" aria-hidden="true"></span>
  </button>
</template>`;
