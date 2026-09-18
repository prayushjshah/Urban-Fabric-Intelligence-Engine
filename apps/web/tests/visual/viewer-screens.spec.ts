import { mkdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test, type Locator, type Page } from '@playwright/test';

/**
 * Visual check of the 3D viewer (regression-ish): the model renders a non-blank, detailed image
 * in light and dark on Refine and in Compare. With `VIEWER_SCREENS=<tag>` (e.g. `before`, `after`)
 * the shots are also saved to `docs/viewer-screens/` for the owner to review.
 */

const OUT = join(dirname(fileURLToPath(import.meta.url)), '..', '..', 'docs', 'viewer-screens');
const TAG = process.env.VIEWER_SCREENS;

/** A blank or flat canvas compresses to almost nothing; a lit, shaded model does not. */
const MIN_BYTES = 12_000;

async function settle(page: Page, view: Locator) {
  await expect(view.locator('canvas')).toBeVisible({ timeout: 20_000 });
  // Software WebGL (SwiftShader) needs a moment for shadow maps and the first frames.
  await page.waitForTimeout(2_500);
}

async function shoot(view: Locator, name: string) {
  const png = await view.screenshot({ animations: 'disabled' });
  expect(png.byteLength, `${name} looks blank`).toBeGreaterThan(MIN_BYTES);
  if (TAG) {
    mkdirSync(OUT, { recursive: true });
    await view.screenshot({ path: join(OUT, `${name}-${TAG}.png`), animations: 'disabled' });
  }
}

test.describe('viewer screens', () => {
  test.use({ viewport: { width: 1100, height: 700 } });

  for (const scheme of ['light', 'dark'] as const) {
    test(`refine model renders (${scheme})`, async ({ page }) => {
      await page.emulateMedia({ colorScheme: scheme });
      await page.goto('/project/demo/refine');
      const view = page.locator('[aria-roledescription="3D model"]');
      await expect(view).toBeVisible();
      await settle(page, view);
      await shoot(view, `refine-${scheme}`);
    });
  }

  test('compare views render side by side', async ({ page }) => {
    await page.goto('/project/demo/refine');
    await expect(page.locator('[aria-roledescription="3D model"]')).toBeVisible();
    await page.getByRole('button', { name: /^Options/ }).click();
    const drawer = page.getByRole('dialog', { name: 'Design options' });
    await drawer.getByRole('radio', { name: '10' }).click();
    await drawer.getByRole('button', { name: 'Make 10 options' }).click();
    await expect(drawer.getByRole('status')).toContainText('10 options, best first', {
      timeout: 20_000,
    });
    const options = drawer.getByRole('listbox').getByRole('option');
    await options.nth(0).click();
    await options.nth(1).click();
    await drawer.getByRole('button', { name: 'Compare 2' }).click();
    const compare = page.getByRole('dialog', { name: 'Compare 2 options' });
    const views = compare.getByRole('img', { name: /^3D model of / });
    await expect(views).toHaveCount(2);
    await settle(page, views.first());
    await shoot(views.first(), 'compare-light');
  });
});
