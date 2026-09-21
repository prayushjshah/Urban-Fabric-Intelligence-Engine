import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { CHROME_BUDGET, countControls, MAX_CONTROLS_PER_SCREEN } from '../support/routes';

/**
 * RFC-0006: a design that breaks rules says so with one quiet control, and one click shows the
 * broken rules grouped by clause (with the designer's own limits apart). Rule ids and numbers are
 * one more click away. `?mock=violations` makes the mock design break three rules: two from one
 * DCPR clause (not yet verified by a planner) and one of the designer's own limits.
 */

const CLAUSE = 'Reg. 41(2)(i)(a), Table A, columns 3 and 5 (light & ventilation)';

/** Default-state controls of a route; returns the total (chrome + surface). */
async function controls(page: Page, label: string) {
  const chrome = await countControls(page, '[data-chrome]');
  const surface = await countControls(page, '[data-surface]');
  test.info().annotations.push({
    type: 'controls',
    description: `${label}: chrome ${chrome.count}; surface ${surface.count} [${surface.labels.join(' | ')}]`,
  });
  expect(chrome.count).toBeLessThanOrEqual(CHROME_BUDGET);
  const total = chrome.count + surface.count;
  expect(total, surface.labels.join(', ')).toBeLessThanOrEqual(MAX_CONTROLS_PER_SCREEN);
  return total;
}

async function expectBlockingA11yFree(page: Page, label: string) {
  const results = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
    .analyze();
  const blocking = results.violations
    .filter((v) => v.impact === 'serious' || v.impact === 'critical')
    .map((v) => `${label}: ${v.id} — ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`);
  expect(blocking).toEqual([]);
}

async function expectGroupedRules(page: Page) {
  const drawer = page.getByRole('dialog', { name: 'Rules this design breaks' });
  await expect(drawer).toBeVisible();

  const clause = drawer.getByRole('region', { name: CLAUSE });
  await expect(clause.getByRole('heading', { name: CLAUSE })).toBeVisible();
  await expect(clause.getByText('Mumbai DCPR 2034')).toBeVisible();
  await expect(clause.getByRole('listitem')).toHaveCount(2);
  await expect(clause.getByText('Affects 2 buildings')).toBeVisible();
  await expect(clause.getByText('Not yet verified by a planner')).toHaveCount(2);

  const yours = drawer.getByRole('region', { name: 'Your limits' });
  await expect(yours.getByText(/above your limit of 2\.0/)).toBeVisible();
  await expect(yours.getByText('Not yet verified by a planner')).toHaveCount(0);

  // Advanced: rule ids and numbers only after one more click.
  await expect(drawer.getByText('dcpr.41.2.table_a.side_open_space')).toHaveCount(0);
  await drawer.getByRole('button', { name: 'Rule details' }).click();
  await expect(drawer.getByText('dcpr.41.2.table_a.side_open_space')).toBeVisible();
  await expect(drawer.getByText('Design 2.4 m, at least 3.6 m')).toBeVisible();
  return drawer;
}

test('Refine: "Breaks 3 rules" opens the broken rules grouped by clause in one click', async ({
  page,
}) => {
  await page.goto('/project/demo/refine?mock=violations');
  await expect(page.locator('[aria-roledescription="3D model"]')).toBeVisible();
  const chip = page.getByRole('button', { name: 'Breaks 3 rules' });
  await expect(chip).toBeVisible();
  // ui-disclosure.md: Refine 7 + chrome, never above the screen maximum of 9.
  expect(await controls(page, 'refine, breaks rules')).toBeLessThanOrEqual(7 + CHROME_BUDGET);
  await expect(page.locator('[data-surface] [aria-expanded="true"]')).toHaveCount(0);

  await chip.click();
  const drawer = await expectGroupedRules(page);
  await expectBlockingA11yFree(page, 'refine rules drawer');

  await page.keyboard.press('Escape');
  await expect(drawer).toHaveCount(0);
});

test('Refine: a compliant design shows no rules control', async ({ page }) => {
  await page.goto('/project/demo/refine');
  await expect(page.locator('[aria-roledescription="3D model"]')).toBeVisible();
  await expect(page.getByRole('button', { name: /^Breaks \d+ rules?$/ })).toHaveCount(0);
});

test('RFC-0015: rules that could not be checked are said quietly, never as broken', async ({
  page,
}) => {
  await page.goto('/project/demo/refine?mock=unchecked');
  await expect(page.locator('[aria-roledescription="3D model"]')).toBeVisible();
  const strip = page
    .getByRole('list', { name: 'Design summary' })
    .or(page.locator('dl[aria-label="Design summary"]'));
  await expect(strip).toContainText('5 rules not checked');
  await expect(page.getByRole('button', { name: /^Breaks \d+ rules?$/ })).toHaveCount(0);
  expect(await controls(page, 'refine, rules not checked')).toBeLessThanOrEqual(7 + CHROME_BUDGET);

  await page.goto('/project/demo/export?mock=unchecked');
  await expect(page.locator('[data-surface] [data-primary="true"]')).toBeEnabled();
  await expect(page.getByTestId('rules-not-checked')).toContainText(
    "5 rules not checked: they need the site's zone",
  );
  await expect(page.getByText(/This design breaks/)).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Back to refine', exact: true })).toBeVisible();
  await expectBlockingA11yFree(page, 'export, rules not checked');
});

test('Export: the broken rules are one click away, and lead back to Refine', async ({ page }) => {
  await page.goto('/project/demo/export?mock=violations');
  await expect(page.locator('[data-surface] [data-primary="true"]')).toBeVisible();
  await expect(page.getByText('This design breaks 3 local rules.')).toBeVisible();
  // "See which rules" takes the quiet "Back to refine" slot: Export stays at 4 + chrome.
  await expect(page.getByRole('button', { name: 'Back to refine', exact: true })).toHaveCount(0);
  expect(await controls(page, 'export, breaks rules')).toBeLessThanOrEqual(4 + CHROME_BUDGET);

  await page.getByRole('button', { name: 'See which rules' }).click();
  const drawer = await expectGroupedRules(page);
  await drawer.getByRole('button', { name: 'Back to refine to fix it' }).click();
  await expect(page).toHaveURL(/\/project\/demo\/refine/);
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Breaks 3 rules' })).toBeVisible();
});

test('Export: a compliant design keeps "Back to refine" and has no rules control', async ({
  page,
}) => {
  await page.goto('/project/demo/export');
  await expect(page.locator('[data-surface] [data-primary="true"]')).toBeVisible();
  expect(await controls(page, 'export, compliant')).toBeLessThanOrEqual(4 + CHROME_BUDGET);
  await expect(page.getByRole('button', { name: 'Back to refine', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Share link' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'See which rules' })).toHaveCount(0);
});

for (const scheme of ['light', 'dark'] as const) {
  test(`breaking rules has no serious accessibility violations (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await page.goto('/project/demo/refine?mock=violations');
    await expect(page.getByRole('button', { name: 'Breaks 3 rules' })).toBeVisible();
    await expectBlockingA11yFree(page, `refine (${scheme})`);
    await page.goto('/project/demo/export?mock=violations');
    await expect(page.getByRole('button', { name: 'See which rules' })).toBeVisible();
    await expectBlockingA11yFree(page, `export (${scheme})`);
  });
}

test('RFC-0007: a tower on its parking podium is described in the model summary', async ({
  page,
}) => {
  await page.goto('/project/demo/refine?mock=podium');
  await expect(page.locator('[aria-roledescription="3D model"]')).toBeVisible();
  await expect(page.getByText(/some on 1 parking podium/)).toBeAttached();
});
