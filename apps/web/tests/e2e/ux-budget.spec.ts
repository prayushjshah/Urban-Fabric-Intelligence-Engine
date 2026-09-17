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
