import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { CHROME_BUDGET, countControls, MAX_CONTROLS_PER_SCREEN } from '../support/routes';

/**
 * Review shows the values it read (FSI, tallest, blocks, open space, car access) as one roving
 * list; a value is edited in place (Enter applies, Escape cancels) and sent as a replace on the
 * parameter's value. Mock mode: patches and generation starts are recorded on globalThis.
 */

interface MockEdit {
  intent_id: string;
  patch: { op: string; path: string; value: unknown }[];
  child_id: string | null;
}

const list = (page: Page) => page.getByRole('list', { name: 'The essentials' });
const row = (page: Page, label: string | RegExp) => list(page).getByRole('button', { name: label });
const status = (page: Page) => page.locator('#edit-status');

const edits = (page: Page) =>
  page.evaluate(() => (globalThis as { __pingalaMockEdits?: MockEdit[] }).__pingalaMockEdits ?? []);

async function openReview(page: Page) {
  await page.goto('/project/demo/review');
  await expect(list(page)).toBeVisible();
}

test('Review shows the read values; FSI edited in place is sent as a value patch', async ({
  page,
}) => {
  await openReview(page);
  await expect(row(page, /^Built intensity \(FSI\): 2\.3, from /)).toBeVisible();
  await expect(row(page, /^Tallest buildings: 24 m \(about 8 floors\)/)).toBeVisible();
  await expect(row(page, /^Blocks: chosen per block \(auto\)/)).toBeVisible();
  await expect(row(page, /^Open space: 15%/)).toBeVisible();
  await expect(row(page, /^Car access: limited/)).toBeVisible();
  // older intents without uses: no uses row
  await expect(row(page, /^Uses:/)).toHaveCount(0);

  await row(page, /^Built intensity/).click();
  const input = page.getByRole('textbox', { name: 'Built intensity (FSI)' });
  await expect(input).toBeFocused();
  await input.fill('7');
  await input.press('Enter');

  await expect(row(page, 'Built intensity (FSI): 7.0, set by you')).toBeVisible();
  await expect(row(page, /^Built intensity/)).toBeFocused();
  await expect(status(page)).toHaveText(/FSI\) set to 7/, { timeout: 15_000 });
  await expect(row(page, 'Built intensity (FSI): 7.0, set by you')).toBeVisible();

  const sent = await edits(page);
  expect(sent).toHaveLength(1);
  expect(sent[0]?.patch).toEqual([{ op: 'replace', path: '/massing/fsi_target/value', value: 7 }]);
});

test('Review edits tallest and block type in place', async ({ page }) => {
  await openReview(page);
  await row(page, /^Tallest buildings/).click();
  const tallest = page.getByRole('textbox', { name: /^Tallest buildings/ });
  await tallest.fill('200');
  await tallest.press('Enter');
  await expect(
    row(page, /^Tallest buildings: 200 m \(about 63 floors\), set by you$/),
  ).toBeVisible();
  await expect(status(page)).toHaveText(/tallest buildings set to 200/i, { timeout: 15_000 });

  await row(page, /^Blocks/).click();
  const type = page.getByRole('combobox', { name: 'Block type' });
  await expect(type).toBeFocused();
  await expect(type).toHaveValue('auto');
  await type.selectOption('closed_perimeter_block');
  await type.press('Enter');
  await expect(
    row(page, /^Blocks: closed perimeter blocks · 900–4,800 m², set by you$/),
  ).toBeVisible();
  await expect(status(page)).toHaveText(/block type set to closed perimeter block/i, {
    timeout: 15_000,
  });

  const sent = await edits(page);
  expect(sent.map((e) => e.patch)).toEqual([
    [{ op: 'replace', path: '/massing/height_max/value', value: 200 }],
    [{ op: 'replace', path: '/blocks/typology/value', value: 'closed_perimeter_block' }],
  ]);
  // each edit builds on the one before
  expect(sent[1]?.intent_id).toBe(sent[0]?.child_id);
});

test('Review values: one tab stop, arrows move, Escape cancels', async ({ page }) => {
  await openReview(page);
  const buttons = list(page).getByRole('button');
  await expect(buttons).toHaveCount(5);
  const tabbable = await buttons.evaluateAll((els) => els.filter((el) => el.tabIndex === 0).length);
  expect(tabbable).toBe(1);

  await buttons.first().focus();
  await page.keyboard.press('ArrowDown');
  await expect(row(page, /^Tallest buildings/)).toBeFocused();
  await page.keyboard.press('End');
  await expect(row(page, /^Car access/)).toBeFocused();
  await page.keyboard.press('Home');
  await expect(row(page, /^Built intensity/)).toBeFocused();
  await page.keyboard.press('ArrowUp');
  await expect(row(page, /^Car access/)).toBeFocused();

  // Enter edits; Escape cancels and returns to the row, nothing sent
  await page.keyboard.press('Enter');
  const car = page.getByRole('combobox', { name: 'Car access' });
  await expect(car).toBeFocused();
  await car.selectOption('full');
  await page.keyboard.press('Escape');
  await expect(car).toHaveCount(0);
  await expect(row(page, /^Car access: limited/)).toBeFocused();

  // F2 edits too; only one row edits at a time
  await page.keyboard.press('ArrowUp');
  await page.keyboard.press('F2');
  const open = page.getByRole('textbox', { name: /^Open space/ });
  await expect(open).toBeFocused();
  await expect(page.locator('.read-row__editor')).toHaveCount(1);
  await page.keyboard.press('Escape');
  await expect(row(page, /^Open space: 15%/)).toBeFocused();
  expect(await edits(page)).toHaveLength(0);
});

test('Review stays within its control budget and passes axe in light and dark', async ({
  page,
}) => {
  await openReview(page);
  const chrome = await countControls(page, '[data-chrome]');
  const surface = await countControls(page, '[data-surface]');
  test.info().annotations.push({
    type: 'controls',
    description: `chrome ${chrome.count}; surface ${surface.count} [${surface.labels.join(' | ')}]`,
  });
  expect(
    surface.labels.filter((l) =>
      /^Built intensity|^Tallest|^Blocks|^Open space|^Car access/.test(l),
    ),
  ).toHaveLength(1);
  expect(chrome.count + surface.count).toBeLessThanOrEqual(6 + CHROME_BUDGET);
  expect(chrome.count + surface.count).toBeLessThanOrEqual(MAX_CONTROLS_PER_SCREEN);

  const scan = async (label: string) => {
    for (const scheme of ['light', 'dark'] as const) {
      await page.emulateMedia({ colorScheme: scheme });
      const results = await new AxeBuilder({ page })
        .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
        .analyze();
      const blocking = results.violations
        .filter((v) => v.impact === 'serious' || v.impact === 'critical')
        .map(
          (v) =>
            `${label} (${scheme}): ${v.id} — ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`,
        );
      expect(blocking).toEqual([]);
    }
  };
  await scan('review values');
  await row(page, /^Blocks/).click();
  await expect(page.getByRole('combobox', { name: 'Block type' })).toBeFocused();
  await scan('review blocks editor');
});

test('Generate after an edit generates from the edited intent', async ({ page }) => {
  await openReview(page);
  await row(page, /^Built intensity/).click();
  const input = page.getByRole('textbox', { name: 'Built intensity (FSI)' });
  await input.fill('7');
  await input.press('Enter');
  await expect(status(page)).toHaveText(/FSI\) set to 7/, { timeout: 15_000 });

  await page.getByRole('button', { name: 'Generate' }).click();
  await expect(page).toHaveURL(/\/generate$/);
  const sent = await edits(page);
  const childId = sent[0]?.child_id;
  expect(childId).toBeTruthy();
  await expect
    .poll(() =>
      page.evaluate(
        () =>
          (globalThis as { __pingalaMockGenerations?: string[] }).__pingalaMockGenerations ?? [],
      ),
    )
    .toContain(childId);
});
