import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { countControls, MAX_CONTROLS_PER_SCREEN } from '../support/routes';

/**
 * T128 — US4 options gallery and compare (mock mode): make options, see them arrive, best few
 * first with the rest one click away, compare 2–3 side by side, and use one as the design.
 */

const openRefine = async (page: Page, path = '/project/demo/refine') => {
  await page.goto(path);
  await expect(page.locator('[aria-roledescription="3D model"]')).toBeVisible();
};

const scan = async (page: Page, label: string) => {
  const results = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
    .analyze();
  const blocking = results.violations
    .filter((v) => v.impact === 'serious' || v.impact === 'critical')
    .map((v) => `${label}: ${v.id} — ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`);
  expect(blocking).toEqual([]);
};

const withinBudget = async (page: Page, label: string) => {
  const dialog = await countControls(page, '[role="dialog"]');
  expect(dialog.count, `${label}: ${dialog.labels.join(', ')}`).toBeLessThanOrEqual(
    MAX_CONTROLS_PER_SCREEN,
  );
};

const overallOf = (name: string | null) => Number(/overall (\d+)/.exec(name ?? '')?.[1] ?? NaN);

async function makeOptions(page: Page, count: '10' | '20' | '50' = '10') {
  await page.getByRole('button', { name: /^Options/ }).click();
  const drawer = page.getByRole('dialog', { name: 'Design options' });
  await expect(drawer.getByText('You have one design so far.', { exact: false })).toBeVisible();
  await withinBudget(page, 'options (empty)');
  await drawer.getByRole('radio', { name: count }).click();
  await drawer.getByRole('button', { name: `Make ${count} options` }).click();
  return drawer;
}

test('options arrive progressively, best first, with the rest one click away', async ({ page }) => {
  await openRefine(page);
  const drawer = await makeOptions(page);
  const list = drawer.getByRole('listbox', { name: 'Design options, best first' });

  // Progressive: the first options show while the rest are still being made.
  await expect(drawer.getByRole('status')).toContainText('Making options…');
  await expect(list.getByRole('option').first()).toBeVisible();
  await expect(drawer.getByRole('status')).toContainText('10 options, best first', {
    timeout: 20_000,
  });

  // Best few first; the rest behind "Show all".
  await expect(list.getByRole('option')).toHaveCount(3);
  await withinBudget(page, 'options (ready)');
  await drawer.getByRole('button', { name: 'Show all 10' }).click();
  await expect(list.getByRole('option')).toHaveCount(10);
  await withinBudget(page, 'options (all)');

  const names = await list
    .getByRole('option')
    .evaluateAll((els) => els.map((el) => el.getAttribute('aria-label')));
  const overall = names.map(overallOf);
  expect(overall.every((n) => Number.isFinite(n))).toBe(true);
  expect(overall).toEqual([...overall].sort((a, b) => b - a));
  expect(names.filter((n) => n?.startsWith('As briefed'))).toHaveLength(1);
  for (const name of names) expect(name).toMatch(/yield \d+, walkability \d+, character \d+/);

  await scan(page, 'options gallery');
  await page.emulateMedia({ colorScheme: 'dark' });
  await scan(page, 'options gallery (dark)');
  await drawer.getByRole('button', { name: 'Show the best 3' }).click();
  await expect(list.getByRole('option')).toHaveCount(3);
});

test('compare two options side by side, then use one as the working design', async ({ page }) => {
  await openRefine(page);
  const drawer = await makeOptions(page);
  await expect(drawer.getByRole('status')).toContainText('10 options, best first', {
    timeout: 20_000,
  });
  const options = drawer.getByRole('listbox').getByRole('option');
  await expect(drawer.getByRole('button', { name: 'Compare', exact: true })).toBeDisabled();
  await options.nth(0).click();
  await options.nth(1).click();
  await expect(options.nth(0)).toHaveAttribute('aria-selected', 'true');
  const second = (await options.nth(1).getAttribute('aria-label'))?.split(',')[0] ?? '';
  await drawer.getByRole('button', { name: 'Compare 2' }).click();

  const compare = page.getByRole('dialog', { name: 'Compare 2 options' });
  await expect(compare).toBeVisible();
  await expect(compare.getByRole('article')).toHaveCount(2);
  await expect(compare.getByRole('img', { name: /^3D model of / })).toHaveCount(2);
  await expect(
    compare.getByRole('region', { name: 'What’s different' }).getByRole('listitem').first(),
  ).toBeVisible();
  await expect(compare.getByText('Built intensity').first()).toBeVisible();
  await withinBudget(page, 'compare');
  await scan(page, 'compare');
  await page.emulateMedia({ colorScheme: 'dark' });
  await scan(page, 'compare (dark)');

  // Closing compare returns to the gallery with the selection kept.
  await compare.getByRole('button', { name: 'Close' }).click();
  await expect(drawer).toBeVisible();
  await expect(options.nth(1)).toHaveAttribute('aria-selected', 'true');
  await drawer.getByRole('button', { name: 'Compare 2' }).click();

  await compare.getByRole('button', { name: `Use this: ${second}` }).click();
  await expect(compare).toBeHidden();
  await expect(
    page.getByRole('status').filter({ hasText: `Now working on ${second}.` }),
  ).toBeVisible();
  await expect(page.getByRole('button', { name: 'Undo' })).toBeEnabled();
  // Refine with Undo and Options both live still fits the screen maximum (Constitution I).
  const chrome = await countControls(page, '[data-chrome]');
  const surface = await countControls(page, '[data-surface]');
  expect(chrome.count + surface.count, surface.labels.join(', ')).toBeLessThanOrEqual(
    MAX_CONTROLS_PER_SCREEN,
  );

  // The chosen option is now marked as the current design.
  await page.getByRole('button', { name: /^Options, 10 ready/ }).click();
  await drawer.getByRole('button', { name: 'Show all 10' }).click();
  await expect(
    drawer.getByRole('option', { name: new RegExp(`^${second}, current design`) }),
  ).toBeVisible();
});

test('an option that breaks a rule says so and ranks after every compliant one', async ({
  page,
}) => {
  await openRefine(page, '/project/demo-rule/refine?mock=option-violation');
  const drawer = await makeOptions(page);
  await expect(drawer.getByRole('status')).toContainText('10 options, best first', {
    timeout: 20_000,
  });
  await drawer.getByRole('button', { name: 'Show all 10' }).click();
  const options = drawer.getByRole('listbox').getByRole('option');
  await expect(options.last()).toHaveAttribute('aria-label', /breaks 1 rule$/);
  await expect(drawer.getByText('Breaks 1 rule')).toBeVisible();
  await expect(options.filter({ hasText: 'Breaks 1 rule' })).toHaveCount(1);

  await options.last().click();
  await options.first().click();
  await drawer.getByRole('button', { name: 'Compare 2' }).click();
  const compare = page.getByRole('dialog', { name: 'Compare 2 options' });
  await expect(compare.getByText(/breaks a local rule/)).toBeVisible();
  await drawer.page().keyboard.press('Escape');
});
