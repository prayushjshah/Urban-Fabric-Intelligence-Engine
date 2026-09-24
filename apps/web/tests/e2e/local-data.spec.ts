import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { CHROME_BUDGET, countControls, MAX_CONTROLS_PER_SCREEN } from '../support/routes';

/**
 * Designers' local data status and notices (feature 002: T027, T028, T049,
 * contracts/ui-validation.md §A). A site file named like `nashik-plot.geojson` is outside the
 * mock's collected area; `?mock=provisional` and `?mock=notice` seed those states on deep links.
 */

async function seriousViolations(page: Page) {
  const results = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
    .analyze();
  return results.violations
    .filter((v) => v.impact === 'serious' || v.impact === 'critical')
    .map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`);
}

test('a new site collects local data, then says it is provisional; details are one click away', async ({
  page,
}) => {
  await page.goto('/project/nashik-site/describe');
  await page.getByRole('textbox', { name: 'Your brief' }).fill('Homes around a small square');
  await page.getByTestId('site-file-input').setInputFiles({
    name: 'nashik-plot.geojson',
    mimeType: 'application/geo+json',
    buffer: Buffer.from('{"type":"Feature","properties":{}}'),
  });
  const site = page.getByRole('group', { name: 'Your site' });
  await expect(site.getByRole('button', { name: 'Getting local data…' })).toBeVisible();
  await expect(site.getByRole('progressbar', { name: 'Getting local data' })).toBeVisible();

  const provisional = site.getByRole('button', { name: 'Local data validated for use' });
  await expect(provisional).toBeVisible({ timeout: 15_000 });
  await expect(site.getByRole('progressbar')).toHaveCount(0);

  // Default: one quiet chip, no panel open, still within the screen maximum.
  await expect(provisional).toHaveAttribute('aria-expanded', 'false');
  const chrome = await countControls(page, '[data-chrome]');
  const surface = await countControls(page, '[data-surface]');
  expect(chrome.count).toBeLessThanOrEqual(CHROME_BUDGET);
  expect(chrome.count + surface.count, surface.labels.join(', ')).toBeLessThanOrEqual(
    MAX_CONTROLS_PER_SCREEN,
  );

  await provisional.click();
  await expect(site).toContainText('not through our two-person review');
  await expect(site).toContainText('Streets');
  await expect(site).toContainText('Validated for use; designs say where it came from');
  await expect(site).toContainText('Building heights');
  await expect(site).toContainText('Not available here yet');
  expect(await seriousViolations(page)).toEqual([]);
});

test('a site in the collected area shows verified local data', async ({ page }) => {
  await page.goto('/project/pune-site/describe');
  await page.getByTestId('site-file-input').setInputFiles({
    name: 'site.dxf',
    mimeType: 'application/dxf',
    buffer: Buffer.from('0\nEOF\n'),
  });
  const chip = page.getByRole('button', { name: 'Verified local data' });
  await expect(chip).toBeVisible();
  await chip.click();
  await expect(page.getByText('Checked by a professional').first()).toBeVisible();
});

test('review, refine and export say when local data is provisional', async ({ page }) => {
  await page.goto('/project/prov-review/review?mock=provisional');
  await expect(page.locator('.rules-banner')).toContainText('Based on provisional local data.');

  await page.goto('/project/prov-refine/refine?mock=provisional');
  await expect(page.locator('.summary-strip')).toContainText('Local dataProvisional');

  await page.goto('/project/prov-export/export?mock=provisional');
  await expect(page.getByText('Includes a provisional-data notice')).toBeVisible();
  await expect(page.locator('[data-primary="true"]:visible')).toHaveCount(1);
});

test('verified designs carry no provisional label', async ({ page }) => {
  await page.goto('/project/demo/export');
  await expect(page.getByRole('radio', { name: /For Rhino/ })).toBeVisible();
  await expect(page.getByText('Includes a provisional-data notice')).toHaveCount(0);
  await page.goto('/project/demo/review');
  await expect(page.getByRole('list', { name: 'The essentials' })).toBeVisible();
  await expect(page.getByText('Based on provisional local data.')).toHaveCount(0);
});

test('a one-time notice: refresh with verified data, what changed one click away', async ({
  page,
}) => {
  await page.goto('/project/notice/refine?mock=notice');
  const notice = page.getByRole('dialog', { name: 'Local data for your site was verified' });
  await expect(notice).toBeVisible();
  await expect(notice.locator('[data-primary="true"]')).toHaveCount(1);
  await expect(notice.getByRole('button', { name: 'Refresh with verified data' })).toBeVisible();
  await expect(notice.getByRole('button', { name: 'Later' })).toBeVisible();
  await expect(notice).not.toContainText('Road width along the site');
  expect(await seriousViolations(page)).toEqual([]);

  await notice.getByRole('button', { name: 'What changed' }).click();
  await expect(notice).toContainText('Road width along the site');
  await expect(notice).toContainText('9 m → 12 m');
  await expect(notice).toContainText('Permissible FSI rises from 1.1 to 1.5');

  await notice.getByRole('button', { name: 'Refresh with verified data' }).click();
  await expect(notice.getByRole('status')).toContainText('The permissible FSI is now 1.5');
  await notice.getByRole('button', { name: 'Done' }).click();
  await expect(notice).toHaveCount(0);

  // Told once: it does not come back.
  await page.reload();
  await expect(page.locator('[aria-roledescription="3D model"]')).toBeVisible();
  await expect(page.getByRole('dialog')).toHaveCount(0);
});

test('"Later" dismisses the notice for good', async ({ page }) => {
  await page.goto('/project/notice-later/export?mock=notice');
  const notice = page.getByRole('dialog', { name: 'Local data for your site was verified' });
  await notice.getByRole('button', { name: 'Later' }).click();
  await expect(notice).toHaveCount(0);
  await page.reload();
  await expect(page.getByRole('radio', { name: /For Rhino/ })).toBeVisible();
  await expect(page.getByRole('dialog')).toHaveCount(0);
});
