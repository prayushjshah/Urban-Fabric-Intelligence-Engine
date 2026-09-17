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

test('building rules on Describe and the Review rules drawer have no serious violations', async ({
  page,
}) => {
  const scan = async (label: string) => {
    const results = await new AxeBuilder({ page })
      .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
      .analyze();
    const blocking = results.violations
      .filter((v) => v.impact === 'serious' || v.impact === 'critical')
      .map((v) => `${label}: ${v.id} — ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`);
    expect(blocking).toEqual([]);
  };
  await page.goto('/project/a11y-rules/describe');
  await page.getByRole('textbox', { name: 'Your brief' }).fill('Homes around a square');
  await page.getByTestId('site-file-input').setInputFiles({
    name: 'site.geojson',
    mimeType: 'application/geo+json',
    buffer: Buffer.from('{"type":"Feature","properties":{"road_width_m":18}}'),
  });
  const site = page.getByRole('group', { name: 'Your site' });
  await site.getByRole('button', { name: 'Looks right' }).click();
  await site.getByRole('button', { name: /Mumbai DCPR 2034/ }).click();
  await expect(site.getByRole('combobox', { name: 'Building rules' })).toBeVisible();
  await site.getByRole('button', { name: /Site details/ }).click();
  await site.getByRole('button', { name: 'More details' }).click();
  await scan('describe site rules');

  await page.getByRole('button', { name: 'Read my brief' }).click();
  await page.getByRole('button', { name: 'Rules that apply' }).click();
  await expect(page.getByRole('dialog', { name: 'Rules that apply' })).toContainText('Reg.');
  await scan('rules drawer');
});
