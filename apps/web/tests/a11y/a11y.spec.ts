import AxeBuilder from '@axe-core/playwright';
import { expect, test } from '@playwright/test';
import { openRoute, ROUTES } from '../support/routes';

/** T042 — zero serious or critical axe violations on every route (WCAG 2.2 AA). */
for (const route of ROUTES) {
  for (const scheme of ['light', 'dark'] as const) {
    test(`${route.name} (${scheme}) has no serious or critical accessibility violations`, async ({
      page,
    }) => {
      await page.emulateMedia({ colorScheme: scheme });
      await openRoute(page, route);
      const results = await new AxeBuilder({ page })
        .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
        .analyze();
      const blocking = results.violations
        .filter((v) => v.impact === 'serious' || v.impact === 'critical')
        .map(
          (v) =>
            `${v.id} (${v.impact}): ${v.help} — ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`,
        );
      expect(blocking).toEqual([]);
    });
  }
}

test('"/" focuses the brief box from anywhere on the page', async ({ page }) => {
  await page.goto('/project/demo/describe');
  await expect(page.getByRole('textbox', { name: 'Your brief' })).toBeVisible();
  await page.keyboard.press('/');
  await expect(page.getByRole('textbox', { name: 'Your brief' })).toBeFocused();
});
