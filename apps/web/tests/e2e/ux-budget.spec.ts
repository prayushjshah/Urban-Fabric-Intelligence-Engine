import { expect, test } from '@playwright/test';
import {
  CHROME_BUDGET,
  countControls,
  MAX_CONTROLS_PER_SCREEN,
  openRoute,
  ROUTES,
} from '../support/routes';

/** T040 — default-state control budgets per route (ui-disclosure.md, Constitution I). */
for (const route of ROUTES) {
  test(`${route.name} stays within its control budget`, async ({ page }, testInfo) => {
    await openRoute(page, route);

    const chrome = await countControls(page, '[data-chrome]');
    const surface = await countControls(page, '[data-surface]');
    const total = chrome.count + surface.count;
    testInfo.annotations.push({
      type: 'controls',
      description: `chrome ${chrome.count} [${chrome.labels.join(' | ')}]; surface ${surface.count} [${surface.labels.join(' | ')}]`,
    });

    expect(chrome.count, `chrome: ${chrome.labels.join(', ')}`).toBeLessThanOrEqual(CHROME_BUDGET);
    // "Budget N + chrome": the surface may use chrome slots the chrome leaves unused.
    expect(total, `surface: ${surface.labels.join(', ')}`).toBeLessThanOrEqual(
      route.budget + CHROME_BUDGET,
    );
    expect(total).toBeLessThanOrEqual(MAX_CONTROLS_PER_SCREEN);
  });
}

test('no parameter panel, metric table or settings are open on arrival', async ({ page }) => {
  for (const route of ROUTES) {
    await openRoute(page, route);
    await expect(page.locator('[data-surface] [aria-expanded="true"]'), route.name).toHaveCount(0);
    await expect(page.getByRole('dialog'), route.name).toHaveCount(0);
  }
});

test('describe with a known site keeps building rules quiet and within the screen maximum', async ({
  page,
}, testInfo) => {
  await page.goto('/project/budget-site/describe');
  await page.getByRole('textbox', { name: 'Your brief' }).fill('A calm waterfront district');
  await page.getByTestId('site-file-input').setInputFiles({
    name: 'site.geojson',
    mimeType: 'application/geo+json',
    buffer: Buffer.from(
      JSON.stringify({
        type: 'Feature',
        properties: { adjacent_road_width_m: 18 },
        geometry: { type: 'Polygon', coordinates: [] },
      }),
    ),
  });
  const site = page.getByRole('group', { name: 'Your site' });
  await site.getByRole('button', { name: 'Looks right' }).click();
  await expect(site.getByRole('button', { name: /Mumbai DCPR 2034 · Suburbs/ })).toBeVisible();
  await expect(site.getByRole('button', { name: /Site details/ })).toBeVisible();

  const chrome = await countControls(page, '[data-chrome]');
  const surface = await countControls(page, '[data-surface]');
  testInfo.annotations.push({
    type: 'controls',
    description: `chrome ${chrome.count}; surface ${surface.count} [${surface.labels.join(' | ')}]`,
  });
  // ui-disclosure.md budgets Describe at 4 + chrome on arrival; once a site is known the screen
  // may use the site's own controls but never more than the constitutional maximum.
  expect(chrome.count + surface.count).toBeLessThanOrEqual(MAX_CONTROLS_PER_SCREEN);
  await expect(page.locator('[data-surface] [aria-expanded="true"]')).toHaveCount(0);
});
