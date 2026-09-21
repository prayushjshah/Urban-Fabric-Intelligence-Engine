import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { countControls } from '../support/routes';

/**
 * Follow-up options for ambiguous chat edits, in mock mode: "make it less dense" has several
 * valid meanings, so Pingala offers them as a transient choice list above the chat box (arrow
 * keys, Enter, Escape; "Something else…" to answer in your own words). Picking applies the
 * option; Undo of an edit the language model read asks "Not what you meant? Tell me more".
 * The choice list is one tab stop and the default view is unchanged when nothing is pending.
 */

const chatBox = (page: Page) => page.getByRole('textbox', { name: 'Tell me what to change' });
const statusLine = (page: Page) => page.locator('.chat__status[role="status"]');
const choices = (page: Page) => page.getByRole('group', { name: 'Less dense in which way?' });

async function send(page: Page, text: string) {
  await chatBox(page).fill(text);
  await chatBox(page).press('Enter');
}

async function surfaceControls(page: Page) {
  return (await countControls(page, '[data-surface]')).labels;
}

async function axe(page: Page) {
  const results = await new AxeBuilder({ page })
    .include('.refine__bottom')
    .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
    .analyze();
  return results.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical');
}

test('refine: "less dense" offers three strategies; the keyboard picks one', async ({ page }) => {
  await page.goto('/project/demo/refine');
  await expect(chatBox(page)).toBeVisible();
  await expect(page.locator('[aria-roledescription="3D model"]')).toBeVisible();
  const before = await surfaceControls(page);

  await send(page, 'make it less dense');
  await expect(statusLine(page)).toHaveText('Less dense in which way?', { timeout: 15_000 });
  const list = choices(page);
  await expect(list.getByRole('button')).toHaveText([
    /Fewer, taller buildings/,
    /Lower and spread out/,
    /Simply less built/,
    /Something else…/,
  ]);
  // focus lands on the first option; the list is one tab stop
  await expect(list.getByRole('button', { name: /Fewer, taller/ })).toBeFocused();
  const asking = await surfaceControls(page);
  expect(asking.length, `${before.join(' | ')} → ${asking.join(' | ')}`).toBe(before.length + 1);

  for (const scheme of ['light', 'dark'] as const) {
    await page.emulateMedia({ colorScheme: scheme });
    expect(await axe(page), scheme).toEqual([]);
  }

  await page.keyboard.press('ArrowDown');
  await page.keyboard.press('ArrowDown');
  await expect(list.getByRole('button', { name: /Simply less built/ })).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(statusLine(page)).toHaveText(/^Understood: Simply less built:/, {
    timeout: 20_000,
  });
  await expect(list).toHaveCount(0);
  // nothing pending: the default view is back to its budget
  const after = await surfaceControls(page);
  expect(after.length, after.join(' | ')).toBe(before.length + 1); // + Undo, now enabled
  expect(after).toContain('Undo');
});

test('refine: Escape sets the options aside; "Something else…" answers in your own words', async ({
  page,
}) => {
  await page.goto('/project/demo/refine');
  await send(page, 'make it less dense');
  await expect(choices(page)).toBeVisible({ timeout: 15_000 });
  await page.keyboard.press('Escape');
  await expect(choices(page)).toHaveCount(0);
  await expect(chatBox(page)).toBeFocused();
  await expect(chatBox(page)).toHaveAttribute('placeholder', 'Tell me what to change');

  await send(page, 'make it less dense');
  await expect(choices(page)).toBeVisible({ timeout: 15_000 });
  await choices(page).getByRole('button', { name: 'Something else…' }).click();
  await expect(chatBox(page)).toBeFocused();
  await expect(chatBox(page)).toHaveAttribute('placeholder', 'Your answer');
  await chatBox(page).fill('taller instead');
  await chatBox(page).press('Enter');
  await expect(statusLine(page)).toHaveText('Understood: Raised building heights.', {
    timeout: 20_000,
  });
  await expect(choices(page)).toHaveCount(0);
});

test('refine: undoing a model-read edit asks "Not what you meant? Tell me more"', async ({
  page,
}) => {
  await page.goto('/project/demo/refine');
  await send(page, 'taller');
  await expect(statusLine(page)).toHaveText('Understood: Raised building heights.', {
    timeout: 20_000,
  });
  await page.getByRole('button', { name: 'Undo' }).click();
  await expect(statusLine(page)).toHaveText('Undone. Not what you meant? Tell me more');
  const more = statusLine(page).getByRole('button', { name: 'Tell me more' });
  await more.click();
  await expect(chatBox(page)).toBeFocused();
  await expect(chatBox(page)).toHaveAttribute('placeholder', 'Tell me more');
  expect(await axe(page)).toEqual([]);

  await send(page, 'I meant wider streets');
  await expect(statusLine(page)).toHaveText(/^Understood: /, { timeout: 20_000 });
  await expect(more).toHaveCount(0);
});
