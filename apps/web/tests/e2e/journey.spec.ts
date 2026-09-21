import { expect, test, type Page } from '@playwright/test';

/**
 * T044 — a first-time user goes Describe → Review → Generate → Refine → Export on mocks without
 * opening any settings or parameter panel.
 */

async function expectNoPanelsOpen(page: Page) {
  await expect(page.locator('[data-surface] [aria-expanded="true"]')).toHaveCount(0);
  await expect(page.getByRole('dialog')).toHaveCount(0);
}

test('first-time user completes the journey without touching settings', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: 'New project' }).click();

  // 1 Describe
  await expect(page).toHaveURL(/\/project\/[^/]+\/describe$/);
  await expect(page.getByRole('heading', { name: 'Describe the place you want' })).toBeVisible();
  const read = page.getByRole('button', { name: 'Read my brief' });
  await expect(read).toHaveAttribute('aria-disabled', 'true');
  await page
    .getByRole('textbox', { name: 'Your brief' })
    .fill('A medieval European town with a modern twist that supports car traffic');
  await expect(read).toHaveAttribute('aria-disabled', 'true');
  await page.getByTestId('site-file-input').setInputFiles({
    name: 'site-boundary.dxf',
    mimeType: 'application/dxf',
    buffer: Buffer.from('0\nSECTION\n2\nENTITIES\n0\nENDSEC\n0\nEOF\n'),
  });
  await expect(page.getByRole('group', { name: 'Your site' })).toBeVisible();
  await expect(read).not.toHaveAttribute('aria-disabled', 'true');
  await expectNoPanelsOpen(page);
  await read.click();

  // 2 Review
  await expect(page).toHaveURL(/\/review$/);
  await expect(page.getByRole('heading', { name: "Here's how we read your brief" })).toBeVisible();
  await expect(page.getByText(/% match/).first()).toBeVisible();
  await expectNoPanelsOpen(page);
  await page.getByRole('button', { name: 'Generate' }).click();

  // 3 Generate — plain-language progress, then auto-advance
  await expect(page).toHaveURL(/\/generate$/);
  await expect(page.getByText(/^\d of 8$/)).toBeVisible();
  await expect(page.getByRole('progressbar', { name: 'Generation progress' })).toBeVisible();
  await expect(page.locator('[data-primary="true"]')).toHaveCount(0);

  // 4 Refine
  await expect(page).toHaveURL(/\/refine$/, { timeout: 20_000 });
  await expect(page.getByRole('textbox', { name: 'Tell me what to change' })).toBeVisible();
  await expect(page.getByText('Built intensity')).toBeVisible();
  await expectNoPanelsOpen(page);
  await page.getByRole('button', { name: 'Export' }).click();

  // 5 Export
  await expect(page).toHaveURL(/\/export$/);
  await expect(page.getByRole('radio', { name: /For Rhino/ })).toBeChecked();
  const download = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Download' }).click();
  expect((await download).suggestedFilename()).toBe('model.3dm');
  await expect(page.getByText('Your files are ready.')).toBeVisible();
  await expectNoPanelsOpen(page);
});

test('an unsupported site file explains what happened and what to do', async ({ page }) => {
  await page.goto('/project/fresh/describe');
  await page.getByTestId('site-file-input').setInputFiles({
    name: 'site.pdf',
    mimeType: 'application/pdf',
    buffer: Buffer.from('%PDF'),
  });
  await expect(page.getByRole('alert')).toContainText(
    "We can't read .pdf files. Upload a DXF, DWG, 3DM, KML or GeoJSON boundary.",
  );
});

test('a failed generation keeps the brief and offers a retry', async ({ page }) => {
  await page.goto('/project/failing/generate?mock=fail-generation');
  await expect(page.getByRole('alert')).toContainText("Generation didn't finish.", {
    timeout: 15_000,
  });
  await expect(page.getByRole('button', { name: 'Try again' })).toBeVisible();
});

test('refine: a building explains itself with its sources', async ({ page }) => {
  await page.goto('/project/demo/refine');
  const model = page.locator('[aria-roledescription="3D model"]');
  await expect(model).toBeVisible();
  await model.focus();
  await page.keyboard.press('ArrowRight');
  await page.keyboard.press('Enter');
  const menu = page.getByRole('menu');
  await expect(menu.getByRole('menuitem')).toHaveCount(2);
  await menu.getByRole('menuitem', { name: 'Why?' }).click();
  const drawer = page.getByRole('dialog', { name: 'Why it looks like this' });
  await expect(drawer.getByText('Based on')).toBeVisible();
  await expect(drawer).toContainText(/Siena|code/);
});

test('refine: a chat edit updates the model and can be undone', async ({ page }) => {
  await page.goto('/project/demo/refine');
  const chat = page.getByRole('textbox', { name: 'Tell me what to change' });
  await chat.fill('make the buildings taller');
  await chat.press('Enter');
  await expect(page.getByRole('button', { name: /High-rise/ })).toBeVisible({ timeout: 15_000 });
  const undo = page.getByRole('button', { name: 'Undo' });
  await expect(undo).toBeEnabled({ timeout: 15_000 });
  await undo.click();
  await expect(page.getByRole('button', { name: /Mid-rise/ })).toBeVisible();
});

test('disclosure choices are remembered across visits', async ({ page }) => {
  await page.goto('/project/demo/review');
  await page.getByRole('button', { name: 'Show all parameters' }).click();
  await expect(page.getByRole('button', { name: 'Streets' })).toBeVisible();
  await page.goto('/');
  await page.goto('/project/demo/review');
  await expect(page.getByRole('button', { name: 'Hide parameters' })).toHaveAttribute(
    'aria-expanded',
    'true',
  );
});

test('building rules: suggested as a chip, details one click away, advisories only in Review', async ({
  page,
}) => {
  await page.goto('/project/rules/describe');
  await page.getByRole('textbox', { name: 'Your brief' }).fill('Homes around a small square');
  await page.getByTestId('site-file-input').setInputFiles({
    name: 'site.geojson',
    mimeType: 'application/geo+json',
    buffer: Buffer.from(JSON.stringify({ type: 'Feature', properties: { road_width_m: 18 } })),
  });
  const site = page.getByRole('group', { name: 'Your site' });
  await expect(site).toContainText('18 m road');
  await site.getByRole('button', { name: 'Looks right' }).click();

  // Default: a quiet chip, no form and no advisories.
  await expect(site.getByRole('button', { name: /Mumbai DCPR 2034 · Suburbs/ })).toBeVisible();
  await expect(page.getByText('Machine-read, verify with a planner')).toHaveCount(0);
  await expect(page.getByRole('combobox')).toHaveCount(0);

  // W2a: the zone comes from the land use mapped around the site, quietly in the chip.
  await expect(
    site.getByRole('button', { name: /Mumbai DCPR 2034 · Suburbs · Residential/ }),
  ).toBeVisible();

  // One click: at most three plain questions, the rest behind "More details" (not the zone).
  await site.getByRole('button', { name: /Site details/ }).click();
  const questions = site.locator('.site-rules__details > .ds-disclosure__panel > .field-row');
  await expect(questions.locator('select, input')).toHaveCount(3);
  await expect(site.getByRole('combobox', { name: 'Land-use zone' })).toHaveCount(0);
  await expect(site.getByRole('button', { name: 'More details' })).toBeVisible();

  // One click on the chip: the zone, where it came from, and the way to change it.
  await site.getByRole('button', { name: /Mumbai DCPR 2034/ }).click();
  await expect(site.getByRole('combobox', { name: 'Land-use zone' })).toHaveValue('residential');
  await expect(site).toContainText('land use mapped within 300 m');

  await page.getByRole('button', { name: 'Read my brief' }).click();
  await expect(page).toHaveURL(/\/review$/);
  await page.getByRole('button', { name: 'Rules that apply' }).click();
  const drawer = page.getByRole('dialog', { name: 'Rules that apply' });
  await expect(drawer).toContainText('Mumbai DCPR 2034 · Suburbs · residential');
  await expect(drawer).toContainText('Reg. 27(1)(b)');
  await expect(drawer.getByText('Machine-read, verify with a planner')).toHaveCount(1);
});
