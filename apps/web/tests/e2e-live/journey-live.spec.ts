import { fileURLToPath } from 'node:url';
import { expect, test } from '@playwright/test';

/**
 * The product owner's journey on the real engines (site processor with Mumbai DCPR 2034, rule-based
 * brief reader with real precedents, own-kernel generator) through the preview gateway.
 */

const SAMPLE_SITE = fileURLToPath(
  new URL('../../../../samples/mumbai-demo-site.geojson', import.meta.url),
);
const PRD_BRIEF = 'A medieval European city with a modern twist that supports car traffic';

test('brief + Mumbai sample site → review → generate → refine → export GeoJSON', async ({
  page,
}) => {
  await page.goto('/');
  await page.getByRole('button', { name: 'New project' }).click();

  // 1 Describe
  await expect(page).toHaveURL(/\/project\/[^/]+\/describe$/);
  await page.getByRole('textbox', { name: 'Your brief' }).fill(PRD_BRIEF);
  await page.getByTestId('site-file-input').setInputFiles(SAMPLE_SITE);
  const site = page.getByRole('group', { name: 'Your site' });
  await expect(site).toContainText(/1[01]\.\d ha/);
  await expect(site).toContainText('18 m road');
  const looksRight = site.getByRole('button', { name: 'Looks right' });
  if (await looksRight.isVisible()) await looksRight.click();
  // Building rules are suggested from the location, quietly.
  await expect(site.getByRole('button', { name: /Mumbai DCPR 2034 · Suburbs/ })).toBeVisible();
  await expect(page.locator('[data-surface] [aria-expanded="true"]')).toHaveCount(0);
  await page.getByRole('button', { name: 'Read my brief' }).click();

  // 2 Review
  await expect(page).toHaveURL(/\/review$/, { timeout: 60_000 });
  await expect(page.getByRole('heading', { name: "Here's how we read your brief" })).toBeVisible();
  await expect(page.getByText(/% match/).first()).toBeVisible();
  await page.getByRole('button', { name: 'Rules that apply' }).click();
  const rules = page.getByRole('dialog', { name: 'Rules that apply' });
  await expect(rules).toContainText('Mumbai DCPR 2034');
  await expect(rules.getByText('Machine-read, verify with a planner').first()).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(rules).toHaveCount(0);
  await page.getByRole('button', { name: 'Generate' }).click();

  // 3 Generate → 4 Refine. A rare kernel failure offers "Try again" with a fresh seed.
  await expect(page).toHaveURL(/\/(generate|refine)$/);
  const tryAgain = page.getByRole('button', { name: 'Try again' });
  const refined = page.waitForURL(/\/refine$/, { timeout: 180_000 });
  for (let attempt = 0; attempt < 3; attempt++) {
    const outcome = await Promise.race([
      refined.then(() => 'refine' as const),
      tryAgain.waitFor({ timeout: 180_000 }).then(() => 'failed' as const),
    ]);
    if (outcome === 'refine') break;
    await tryAgain.click();
  }
  await refined;
  await expect(page.locator('[aria-roledescription="3D model"]')).toBeVisible();
  const summary = page.getByRole('definition').filter({ hasText: /^FSI \d/ });
  await expect(summary).toBeVisible();
  await page.getByRole('button', { name: 'Export' }).click();

  // 5 Export: the GIS preset downloads real GeoJSON.
  await expect(page).toHaveURL(/\/export$/);
  await page.getByRole('radio', { name: /For GIS/ }).click();
  const download = page.waitForEvent('download', { timeout: 60_000 });
  await page.getByRole('button', { name: 'Download' }).click();
  const file = await download;
  expect(file.suggestedFilename()).toBe('model.geojson');
  const path = await file.path();
  const { readFile } = await import('node:fs/promises');
  const geojson = JSON.parse(await readFile(path, 'utf-8')) as {
    type: string;
    features: unknown[];
  };
  expect(geojson.type).toBe('FeatureCollection');
  expect(geojson.features.length).toBeGreaterThan(0);
  await expect(page.getByText('Your files are ready.')).toBeVisible();
});
