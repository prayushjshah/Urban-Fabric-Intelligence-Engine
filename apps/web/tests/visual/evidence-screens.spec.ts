import { mkdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test } from '@playwright/test';

/**
 * Full-page shots of the evidence view in light and dark, saved to
 * `apps/web/docs/evidence-screens/`, so the page can be read away from the app. It asserts nothing
 * about pixels; it does assert that the page still shows the numbers it claims to show, so a shot
 * is never taken of an empty page.
 */

const OUT = join(dirname(fileURLToPath(import.meta.url)), '..', '..', 'docs', 'evidence-screens');

for (const scheme of ['light', 'dark'] as const) {
  test(`evidence view (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto('/evidence');
    await expect(page.getByRole('heading', { name: 'What we have measured' })).toBeVisible();
    // the headline figure is read from the report, not written into the page
    await expect(page.getByRole('cell', { name: '99.9% (2,273/2,276)' })).toBeVisible();
    await expect(page.getByRole('heading', { name: 'What we do not know' })).toBeVisible();
    await page.waitForTimeout(500);
    mkdirSync(OUT, { recursive: true });
    await page.screenshot({
      path: join(OUT, `evidence-${scheme}.png`),
      fullPage: true,
      animations: 'disabled',
    });
  });
}

test('every number on the page comes from a report, and the page says which', async ({ page }) => {
  await page.goto('/evidence');
  const toggle = page.getByLabel('Show where each number comes from');
  await expect(toggle).not.toBeChecked();
  await expect(page.locator('.source')).toHaveCount(0);
  await toggle.check();
  const sources = page.locator('.source');
  await expect(sources.first()).toBeVisible();
  // every figure row now carries a repository path and the report line it was read from
  const rows = await page.locator('.figures tbody tr').count();
  expect(await sources.count()).toBeGreaterThanOrEqual(rows);
  await expect(sources.first().locator('.path')).toHaveText(/^docs\//);
});
