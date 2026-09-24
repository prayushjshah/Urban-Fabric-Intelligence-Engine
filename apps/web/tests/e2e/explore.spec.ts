import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { countControls, MAX_CONTROLS_PER_SCREEN, openRoute, ROUTES } from '../support/routes';

const explore = ROUTES.find((r) => r.name === 'explore cities')!;
const AXE_TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];

async function blockingViolations(page: Page, include?: string): Promise<string[]> {
  let builder = new AxeBuilder({ page }).withTags(AXE_TAGS);
  if (include) builder = builder.include(include);
  const results = await builder.analyze();
  return results.violations
    .filter((v) => v.impact === 'serious' || v.impact === 'critical')
    .map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`);
}

async function pickFromList(page: Page, name: string) {
  await page.getByRole('button', { name: 'Show as list' }).click();
  await page.getByRole('list', { name: 'Places' }).getByRole('button', { name }).click();
}

const card = (page: Page) => page.getByTestId('place-card');

/** US5 — Explore cities: a calm world map of the precedent library (ui-disclosure.md). */
test('default view is calm: map, search, two filters and a list toggle', async ({
  page,
}, testInfo) => {
  await openRoute(page, explore);
  await expect(page.getByRole('heading', { name: 'Explore cities' })).toBeVisible();
  await expect(page.getByRole('searchbox', { name: 'Find fabric like…' })).toBeVisible();
  await expect(page.getByRole('combobox')).toHaveCount(2);
  await expect(
    page.getByRole('status').filter({ hasText: '9 places · 7 provisional' }),
  ).toBeVisible();
  await expect(card(page)).toHaveCount(0);

  const chrome = await countControls(page, '[data-chrome]');
  const surface = await countControls(page, '[data-surface]');
  testInfo.annotations.push({
    type: 'controls',
    description: `chrome ${chrome.count}; surface ${surface.count} [${surface.labels.join(' | ')}]`,
  });
  expect(surface.count).toBeLessThanOrEqual(5);
  expect(chrome.count + surface.count).toBeLessThanOrEqual(MAX_CONTROLS_PER_SCREEN);

  // Owner decision: only the validated / provisional status, never data-source or licence badges.
  await expect(page.locator('body')).not.toContainText(/licen[cs]e|ODbL|OpenStreetMap|Overture/i);
});

test('filters narrow the map to a region and a form type', async ({ page }) => {
  await openRoute(page, explore);
  await page.getByRole('combobox', { name: 'Region' }).selectOption('europe');
  await expect(page.getByRole('status').filter({ hasText: '3 places' })).toBeVisible();
  await page.getByRole('combobox', { name: 'Form' }).selectOption('grid');
  await expect(page.getByRole('status').filter({ hasText: /^1 place$/ })).toBeVisible();
  await page.getByRole('button', { name: 'Show as list' }).click();
  const list = page.getByRole('list', { name: 'Places' });
  await expect(list.getByRole('button')).toHaveCount(1);
  await expect(list.getByRole('button', { name: /Barcelona — Eixample/ })).toBeVisible();
});

test('"Find fabric like…" finds a place and a click on its dot opens the card', async ({
  page,
}) => {
  await openRoute(page, explore);
  const search = page.getByRole('searchbox', { name: 'Find fabric like…' });
  await search.fill('Kyoto machiya');
  await search.press('Enter');
  await expect(
    page.getByRole('status').filter({ hasText: /1 place like “Kyoto machiya”/ }),
  ).toBeVisible();

  if (await page.locator('.explore-map__fallback').isVisible()) {
    await pickFromList(page, 'Kyoto — Machiya district');
  } else {
    // The single match is centred on the map (reduced motion: no animation).
    const map = page.locator('.explore-map canvas');
    const box = (await map.boundingBox())!;
    await expect(async () => {
      await map.click({ position: { x: box.width / 2, y: box.height / 2 } });
      await expect(card(page)).toBeVisible({ timeout: 1_000 });
    }).toPass({ timeout: 10_000 });
  }

  const place = card(page);
  await expect(place.getByRole('heading', { name: 'Kyoto — Machiya district' })).toBeVisible();
  await expect(place.getByTestId('place-status')).toHaveText(
    'Validated data — checked by a professional validator.',
  );
  await expect(
    place.getByRole('list', { name: 'Headline facts' }).getByRole('listitem'),
  ).toHaveCount(4);
  await expect(place.getByRole('img', { name: /Plan of streets and buildings/ })).toBeVisible();
  await expect(page.locator('[data-primary="true"]:visible')).toHaveCount(1);
  await expect(place.getByRole('button', { name: 'Use in a brief' })).toBeVisible();
});

test('"Use in a brief" starts a project with the place as a reference', async ({ page }) => {
  await openRoute(page, explore);
  await pickFromList(page, 'Amsterdam — Jordaan');
  await expect(card(page).getByTestId('place-status')).toHaveText(
    'Validated for use, not through our two-person review — source and date on request.',
  );
  await expect(card(page)).toContainText('Starts a new project with this place as a reference.');
  await card(page).getByRole('button', { name: 'Use in a brief' }).click();

  await expect(page).toHaveURL(/\/project\/[^/]+\/describe$/);
  await expect(page.getByTestId('brief-references')).toHaveText('Reference: Amsterdam — Jordaan');
  await page.getByRole('button', { name: 'Add limits or references' }).click();
  await expect(page.getByRole('button', { name: 'Amsterdam — Jordaan' })).toHaveAttribute(
    'aria-pressed',
    'true',
  );
});

test('from inside a project, Explore cities adds the place to that project', async ({ page }) => {
  await page.goto('/project/demo/describe');
  await page.getByRole('button', { name: /Account menu/ }).click();
  await page.getByRole('menuitem', { name: 'Explore cities' }).click();
  await expect(page).toHaveURL(/\/explore\?project=demo$/);
  await expect(page.locator('.explore-map[data-ready], .explore-map__fallback')).toBeVisible({
    timeout: 20_000,
  });
  await pickFromList(page, 'Ahmedabad — Kalupur pols');
  await expect(card(page)).toContainText('Adds this place to your brief as a reference.');
  await card(page).getByRole('button', { name: 'Use in a brief' }).click();
  await expect(page).toHaveURL(/\/project\/demo\/describe$/);
  await expect(page.getByTestId('brief-references')).toHaveText(
    'Reference: Ahmedabad — Kalupur pols',
  );
});

test('projects home reaches Explore cities in one click', async ({ page }) => {
  await page.goto('/');
  await expect(page.locator('.project-card').first()).toBeVisible();
  await page.getByRole('link', { name: 'Explore cities' }).click();
  await expect(page).toHaveURL(/\/explore$/);
  await expect(page.getByRole('heading', { name: 'Explore cities' })).toBeVisible();
});

for (const scheme of ['light', 'dark'] as const) {
  test(`place card (${scheme}) has no serious accessibility violations`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await openRoute(page, explore);
    await pickFromList(page, 'Siena — Terzo di Città');
    await expect(card(page).getByRole('img', { name: /Plan of streets/ })).toBeVisible();
    expect(await blockingViolations(page)).toEqual([]);
  });
}
