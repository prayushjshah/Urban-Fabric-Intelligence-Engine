import AxeBuilder from '@axe-core/playwright';
import { expect, test } from '@playwright/test';
import { openRoute, ROUTES } from '../support/routes';

const review = ROUTES.find((r) => r.name === 'review')!;

/**
 * RFC-0004: a precedent card's headline facts (<= 4 precomputed values) and the "feel estimated"
 * note sit one click away inside the card menu — never in the default view, and no new controls.
 */
test('precedent card shows headline facts one click away', async ({ page }) => {
  await openRoute(page, review);
  const cards = page.getByRole('toolbar', { name: 'Closest real places' });
  await expect(cards).toBeVisible();
  await expect(page.getByText('Typical block 2,400 m²')).toHaveCount(0);

  await cards.getByRole('button', { name: /Siena/ }).click();
  const menu = page.getByRole('menu');
  await expect(menu.getByText('Typical block 2,400 m²')).toBeVisible();
  await expect(menu.getByText(/Feel is estimated/)).toBeVisible();
  // The menu's controls are unchanged: three weights and "Remove from the blend".
  await expect(menu.getByRole('menuitemradio')).toHaveCount(3);
  await expect(menu.getByRole('menuitem', { name: 'Remove from the blend' })).toBeVisible();
  const axe = await new AxeBuilder({ page })
    .include('[role="menu"]')
    .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
    .analyze();
  expect(axe.violations.map((v) => v.id)).toEqual([]);

  await page.keyboard.press('Escape');
  await expect(page.getByText('Typical block 2,400 m²')).toHaveCount(0);
});
