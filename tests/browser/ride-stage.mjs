/** Drive the shared ride picker and details sheet through their visible controls. */
export async function closeRideSheet(page) {
  const sheet = page.locator('.stage-sheet[open]');
  if (await sheet.count()) await sheet.locator('[data-part="close"]').click();
}

export async function openRideSheet(page, pane) {
  if (await page.locator('.stage-sheet[open] [data-part="'+pane+'"]:visible').count()) return;
  await closeRideSheet(page);
  await page.locator(pane === 'library' ? '[data-part="pick"]' : '[data-part="info"]').click();
}

export async function addCardRide(page, row) {
  await openRideSheet(page, 'library');
  const compare = page.locator('[data-control="compare-mode"]');
  if (await compare.getAttribute('aria-pressed') !== 'true') await compare.click();
  await row.click();
  await closeRideSheet(page);
}

export async function openArchiveFilters(page) {
  await openRideSheet(page, 'library');
  const filter = page.locator('.archive-filter');
  if (!await filter.evaluate(node => node.open)) await filter.locator('summary').click();
}
