import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

/**
 * Validation window (feature 002: T038, T045). Mock personas: `?as=validator-a` (validator and
 * data admin), `?as=validator-b` (validator), default designer (no capabilities). Mock review
 * state lives in sessionStorage, so switching persona keeps the area's reviews.
 */

const NASHIK = '/validate/areas/nashik-gangapur-v1';

async function mockCalls(page: Page): Promise<string[]> {
  return page.evaluate(
    () => (globalThis as { __pingalaMockCalls?: string[] }).__pingalaMockCalls ?? [],
  );
}

async function openAvatarMenu(page: Page) {
  await page.getByRole('button', { name: /Account menu/ }).click();
  return page.getByRole('menu');
}

async function openFlags(page: Page): Promise<number> {
  const text = (await page.locator('.layer-summary').textContent()) ?? '';
  const match = /(\d+) flags? to decide/.exec(text);
  return match ? Number(match[1]) : -1;
}

/** Decide on every open flag in the current layer with the keyboard (A accepts). */
async function acceptFlagsWithKeyboard(page: Page) {
  await expect(page.locator('.layer-summary')).toContainText('to decide');
  let open = await openFlags(page);
  while (open > 0) {
    // Wait until the previous decision has been saved.
    await expect(page.getByRole('button', { name: 'Accept', exact: true })).not.toHaveAttribute(
      'aria-disabled',
      'true',
    );
    await page.locator('.review-area__title').click();
    await page.keyboard.press('a');
    await expect(page.locator('.layer-summary')).toContainText(
      `${open - 1} flag${open - 1 === 1 ? '' : 's'} to decide`,
    );
    open -= 1;
  }
}

test.describe('access', () => {
  test('designers get a calm not-found page and nothing about the queue is fetched', async ({
    page,
  }) => {
    await page.goto('/validate');
    await expect(page.getByText("This page doesn't exist")).toBeVisible();
    await page.goto(NASHIK);
    await expect(page.getByText("This page doesn't exist")).toBeVisible();
    await expect(page.getByText('Nashik')).toHaveCount(0);
    const calls = await mockCalls(page);
    expect(calls.filter((c) => c !== 'getCapabilities')).toEqual([]);

    const menu = await openAvatarMenu(page);
    await expect(menu.getByRole('menuitem', { name: 'Projects' })).toBeVisible();
    await expect(menu.getByRole('menuitem', { name: 'Validation' })).toHaveCount(0);
    await expect(menu.getByRole('menuitem', { name: 'Data settings' })).toHaveCount(0);
  });

  test('validators reach the queue from the avatar menu', async ({ page }) => {
    await page.goto('/?as=validator-b');
    const menu = await openAvatarMenu(page);
    await expect(menu.getByRole('menuitem', { name: 'Data settings' })).toHaveCount(0);
    await menu.getByRole('menuitem', { name: 'Validation' }).click();
    await expect(page).toHaveURL(/\/validate$/);
    await expect(page.getByRole('heading', { name: 'Areas to review' })).toBeVisible();
  });
});

test('queue: most urgent first, filter chip, details and history one click away', async ({
  page,
}) => {
  await page.goto('/validate?as=validator-a');
  const rows = page.locator('.queue-row');
  await expect(rows).toHaveCount(4);
  await expect(rows.first()).toContainText('Nashik, Gangapur Road');
  await expect(rows.first()).toContainText('9 flags');
  await expect(rows.first()).toContainText('2 projects waiting');
  await expect(rows.first()).toContainText('Reviews 0 of 2');
  await expect(page.getByText('Next: Nashik, Gangapur Road')).toBeVisible();

  await page.getByRole('radio', { name: 'Needs second review' }).click();
  await expect(rows).toHaveCount(2);
  await expect(rows.filter({ hasText: 'Review panel is full' })).toHaveCount(1);
  await page.getByRole('radio', { name: 'Mine' }).click();
  await expect(page.getByText('No areas match this filter.')).toBeVisible();
  await page.getByRole('radio', { name: 'All' }).click();

  await rows.first().click();
  const details = page.getByRole('dialog', { name: 'Nashik, Gangapur Road' });
  await expect(details).toContainText('Buildings');
  await details.getByRole('button', { name: 'History' }).click();
  await expect(page.getByRole('dialog', { name: 'Area history' })).toContainText(
    'Collected streets, buildings and land use',
  );
});

test('review: flagged first, evidence, correction, imagery, keyboard and history', async ({
  page,
}) => {
  await page.goto(`${NASHIK}?as=validator-a`);
  const list = page.getByRole('listbox', { name: /Streets items/ });
  await expect(list.getByRole('option').first()).toContainText('Lane 3');
  await expect(page.locator('.item-card')).toContainText(
    'Width tag 6 m conflicts with sidewalks 14 m apart.',
  );
  await expect(page.getByRole('button', { name: 'Accept all unflagged' })).toBeVisible();

  // Evidence is one click away.
  await page.getByRole('button', { name: 'Evidence' }).click();
  await expect(page.locator('.evidence')).toContainText('Conflicting values');
  await expect(page.locator('.evidence')).toContainText('Distance between mapped sidewalks');

  // J/K move between flagged items.
  await page.locator('.review-area__title').click();
  await page.keyboard.press('j');
  await expect(list.getByRole('option', { selected: true })).toContainText('Market lane');
  await page.keyboard.press('k');
  await expect(list.getByRole('option', { selected: true })).toContainText('Lane 3');

  // C opens an inline correction.
  await page.keyboard.press('c');
  const width = page.getByRole('spinbutton', { name: /Correct width/ });
  await expect(width).toBeFocused();
  await width.fill('12');
  await page.getByRole('textbox', { name: /Reason/ }).fill('Measured between sidewalks');
  await page.getByRole('button', { name: 'Save correction' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Corrected Lane 3.' })).toBeVisible();
  await expect(list.getByRole('option', { name: /Lane 3/ })).toContainText('12 m');

  // Imagery switch and history live under "More".
  await page.getByRole('button', { name: 'More' }).click();
  await page.getByRole('menuitemradio', { name: 'Satellite 10 m' }).click();
  await expect(page.locator('.review-map__caption')).toContainText('Satellite 10 m');
  await page.getByRole('button', { name: 'More' }).click();
  await page.getByRole('menuitem', { name: 'Area history' }).click();
  const history = page.getByRole('dialog', { name: 'Area history' });
  await expect(history).toContainText('Corrected width');
  await expect(history).toContainText('6 m → 12 m');
  await expect(history).toContainText('Measured between sidewalks');
});

test('journey: validator A approves, validator B confirms, the area is verified and the designer is told', async ({
  page,
}) => {
  test.setTimeout(120_000);

  // Validator A: first review, layer by layer.
  await page.goto('/validate?as=validator-a');
  await page.getByRole('button', { name: 'Start review' }).click();
  await expect(page).toHaveURL(new RegExp(`${NASHIK}$`));
  await expect(page.locator('.reviews-indicator')).toContainText('Reviews 0 of 2');
  await expect(page.locator('.reviews-indicator')).toContainText('First review');

  // Streets: correct the conflicting width, accept the rest by keyboard.
  await expect(page.getByRole('button', { name: 'Accept all unflagged' })).toBeVisible();
  await page.locator('.review-area__title').click();
  await page.keyboard.press('c');
  await page.getByRole('spinbutton', { name: /Correct width/ }).fill('12');
  await page.getByRole('button', { name: 'Save correction' }).click();
  await expect(page.locator('.layer-summary')).toContainText('2 flags to decide');

  const layers = ['Streets', 'Buildings', 'Land use & plan', 'Code & area type'];
  for (const [index, layer] of layers.entries()) {
    await expect(page.getByRole('button', { name: new RegExp(layer) })).toHaveAttribute(
      'aria-current',
      'step',
    );
    // The layer is open for changes once its lease is taken.
    const acceptAll = page.getByRole('button', { name: 'Accept all unflagged' });
    await expect(acceptAll).toBeVisible();
    await acceptFlagsWithKeyboard(page);
    await acceptAll.click();
    await expect(acceptAll).toHaveCount(0);
    if (index < layers.length - 1) {
      await page.getByRole('button', { name: 'Mark layer reviewed' }).click();
    }
  }
  await page.getByRole('button', { name: 'Approve area' }).click();
  await expect(page.locator('.review-status')).toContainText(
    'Approved. It now needs a review by a different validator (1 of 2 reviews).',
  );

  // A cannot give the second review.
  await page.goto(`${NASHIK}`);
  await expect(page.getByRole('heading', { name: "You've reviewed this area" })).toBeVisible();

  // Validator B: second review.
  await page.goto('/validate?as=validator-b');
  await page.getByRole('radio', { name: 'Needs second review' }).click();
  const nashik = page.locator('.queue-row', { hasText: 'Nashik, Gangapur Road' });
  await expect(nashik).toContainText('Reviews 1 of 2');
  await page.getByRole('button', { name: 'Start review' }).click();
  await expect(page.locator('.reviews-indicator')).toContainText('Second review');
  await page.getByRole('button', { name: /Code & area type/ }).click();
  await expect(page.getByRole('button', { name: 'Flag a problem' })).toBeVisible();
  await page.getByRole('button', { name: 'Confirm' }).click();
  await expect(page.locator('.review-status')).toContainText(
    'Verified. The area is now part of the main library.',
  );
  await page.getByRole('button', { name: 'Back to queue' }).click();
  await expect(page.locator('.queue-row', { hasText: 'Nashik' })).toHaveCount(0);

  // The designer with a site in Nashik gets a one-time notice listing the correction.
  await page.goto('/project/nashik-journey/describe?as=designer');
  await page.getByTestId('site-file-input').setInputFiles({
    name: 'nashik-plot.geojson',
    mimeType: 'application/geo+json',
    buffer: Buffer.from('{"type":"Feature","properties":{}}'),
  });
  const notice = page.getByRole('dialog', { name: 'Local data for your site was verified' });
  await expect(notice).toBeVisible({ timeout: 15_000 });
  await notice.getByRole('button', { name: 'What changed' }).click();
  await expect(notice).toContainText('Width of Lane 3');
  await expect(notice).toContainText('6 m → 12 m');
  await notice.getByRole('button', { name: 'Later' }).click();
  await expect(notice).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Verified local data' })).toBeVisible();
});

test('flagging a problem returns the area to review', async ({ page }) => {
  await page.goto('/validate/areas/pune-kasba-12-v1?as=validator-b');
  await expect(page.locator('.reviews-indicator')).toContainText('Reviews 1 of 2');
  await page.getByRole('button', { name: /Code & area type/ }).click();
  await page.getByRole('button', { name: 'Flag a problem' }).click();
  await page.getByRole('textbox', { name: /What's wrong/ }).fill('Garden reservation is misplaced');
  await page.getByRole('button', { name: 'Send flag' }).click();
  await expect(page.locator('.review-status')).toContainText('went back to review');
  await page.getByRole('button', { name: 'Back to queue' }).click();
  await expect(page.locator('.queue-row', { hasText: 'Kasba' })).toContainText(
    'Returned to review',
  );
});

test('a sixth reviewer sees that the review panel is full', async ({ page }) => {
  await page.goto('/validate/areas/mumbai-dadar-4-v3?as=validator-b');
  await expect(page.getByRole('heading', { name: 'The review panel is full' })).toBeVisible();
  await expect(page.locator('[data-primary="true"]:visible')).toHaveCount(1);
  await expect(page.getByRole('button', { name: 'Back to queue' })).toBeVisible();
});

test('a layer held by another validator is read-only and says who holds it', async ({ page }) => {
  await page.goto('/validate/areas/ahmedabad-khadia-v1?as=validator-a');
  await page.getByRole('button', { name: 'Buildings', exact: true }).click();
  await expect(page.locator('.lease-note')).toContainText(
    'Anil Joshi is reviewing Buildings until',
  );
  await expect(page.getByRole('button', { name: 'Accept all unflagged' })).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Accept', exact: true })).toHaveAttribute(
    'aria-disabled',
    'true',
  );
});

test('data admins set required reviews one click from the avatar menu', async ({ page }) => {
  await page.goto('/validate?as=validator-a');
  const menu = await openAvatarMenu(page);
  await menu.getByRole('menuitem', { name: 'Data settings' }).click();
  const drawer = page.getByRole('dialog', { name: 'Data settings' });
  await drawer.getByRole('combobox', { name: 'Required reviews per area' }).selectOption('3');
  await drawer.getByRole('button', { name: 'Save settings' }).click();
  await expect(drawer).toContainText('Areas not yet verified now need 3 reviews.');
  const scan = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
    .analyze();
  expect(
    scan.violations
      .filter((v) => v.impact === 'serious' || v.impact === 'critical')
      .map((v) => v.id),
  ).toEqual([]);
  await page.keyboard.press('Escape');
  await expect(page.locator('.queue-row').first()).toContainText('Reviews 0 of 3');
});
