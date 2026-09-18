import { fileURLToPath } from 'node:url';
import { expect, test } from '@playwright/test';

/**
 * US4 on the real engines: from the first design, make 10 options with the own-kernel optimiser,
 * compare two side by side and use one as the working design.
 */

const SAMPLE_SITE = fileURLToPath(
  new URL('../../../../samples/mumbai-demo-site.geojson', import.meta.url),
);

test('make 10 options on the Mumbai sample, compare two, use one', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: 'New project' }).click();
  await page
    .getByRole('textbox', { name: 'Your brief' })
    .fill('A medieval European city with a modern twist that supports car traffic');
  await page.getByTestId('site-file-input').setInputFiles(SAMPLE_SITE);
  const site = page.getByRole('group', { name: 'Your site' });
  await expect(site).toContainText(/1[01]\.\d ha/, { timeout: 60_000 });
  const looksRight = site.getByRole('button', { name: 'Looks right' });
  if (await looksRight.isVisible()) await looksRight.click();
  await expect(site.getByRole('button', { name: /Mumbai DCPR 2034/ })).toBeVisible();
  await page.getByRole('button', { name: 'Read my brief' }).click();
  await expect(page).toHaveURL(/\/review$/, { timeout: 60_000 });
  await page.getByRole('button', { name: 'Generate' }).click();
  await page.waitForURL(/\/refine$/, { timeout: 180_000 });
  await expect(page.locator('[aria-roledescription="3D model"]')).toBeVisible();

  await page.getByRole('button', { name: /^Options/ }).click();
  const drawer = page.getByRole('dialog', { name: 'Design options' });
  await drawer.getByRole('radio', { name: '10' }).click();
  await drawer.getByRole('button', { name: 'Make 10 options' }).click();
  const list = drawer.getByRole('listbox', { name: 'Design options, best first' });
  await expect(list.getByRole('option').first()).toBeVisible({ timeout: 30_000 });
  await expect(drawer.getByRole('status')).toContainText('10 options, best first', {
    timeout: 120_000,
  });
  await expect(list.getByRole('option')).toHaveCount(3);
  // Scores and plain facts on every card; the permissible FSI shows when the code gives one.
  await expect(list.getByRole('option').first()).toHaveAttribute(
    'aria-label',
    /overall \d+, yield \d+, walkability \d+, character \d+, FSI \d/,
  );

  const options = list.getByRole('option');
  await options.nth(0).click();
  await options.nth(1).click();
  const second = (await options.nth(1).getAttribute('aria-label'))?.split(',')[0] ?? '';
  await drawer.getByRole('button', { name: 'Compare 2' }).click();
  const compare = page.getByRole('dialog', { name: 'Compare 2 options' });
  await expect(compare.getByRole('img', { name: /^3D model of / })).toHaveCount(2, {
    timeout: 30_000,
  });
  await expect(compare.getByRole('region', { name: 'What’s different' })).toBeVisible();

  await compare.getByRole('button', { name: `Use this: ${second}` }).click();
  await expect(compare).toBeHidden({ timeout: 30_000 });
  await expect(
    page.getByRole('status').filter({ hasText: `Now working on ${second}.` }),
  ).toBeVisible();
  await expect(page.getByRole('button', { name: 'Undo' })).toBeEnabled();
});
