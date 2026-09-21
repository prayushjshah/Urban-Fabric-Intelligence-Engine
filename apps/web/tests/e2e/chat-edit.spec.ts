import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

/**
 * Refine chat edits read by the language model (constitution 2.1.1), in mock mode: a quiet
 * "Understood: …" line after each edit, "Can't do yet: …" when part of it isn't possible, a
 * clarifying question answered in the same box, and Undo. No new controls in the default view.
 */

const chatBox = (page: Page) => page.getByRole('textbox', { name: 'Tell me what to change' });
const statusLine = (page: Page) => page.locator('.chat__status[role="status"]');

async function send(page: Page, text: string) {
  await chatBox(page).fill(text);
  await chatBox(page).press('Enter');
}

test('refine: an ambiguous edit asks first, the answer applies, Undo restores', async ({
  page,
}) => {
  await page.goto('/project/demo/refine');
  await expect(chatBox(page)).toBeVisible();

  await send(page, 'make it better');
  await expect(statusLine(page)).toHaveText(/greener, lower buildings or quieter streets\?/, {
    timeout: 15_000,
  });
  await expect(chatBox(page)).toHaveValue('');
  await expect(chatBox(page)).toHaveAttribute('placeholder', 'Your answer');
  // nothing changed yet: the design is still mid-rise and Undo has nothing new to undo
  await expect(page.getByRole('button', { name: /Mid-rise/ })).toBeVisible();

  await send(page, 'taller');
  await expect(statusLine(page)).toHaveText('Understood: Raised building heights.', {
    timeout: 20_000,
  });
  await expect(page.getByRole('button', { name: /High-rise/ })).toBeVisible();
  await expect(chatBox(page)).toHaveAttribute('placeholder', 'Tell me what to change');

  const undo = page.getByRole('button', { name: 'Undo' });
  await expect(undo).toBeEnabled();
  await undo.click();
  await expect(page.getByRole('button', { name: /Mid-rise/ })).toBeVisible();
  // the undone edit was read by the model: one quiet follow-up joins the status line
  await expect(statusLine(page)).toHaveText(/^Undone\./);
});

test("refine: what can't be done yet is said on its own quiet line", async ({ page }) => {
  await page.goto('/project/demo/refine');
  await send(page, 'taller, and move the park to the north corner');
  await expect(statusLine(page)).toHaveText('Understood: Raised building heights.', {
    timeout: 20_000,
  });
  const note = page.locator('.chat__status--note');
  await expect(note).toHaveText(/^Can't do yet: One particular place can't be moved yet/);

  const results = await new AxeBuilder({ page })
    .include('.refine__bottom')
    .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
    .analyze();
  expect(
    results.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical'),
  ).toEqual([]);

  // only what can't be done: nothing changes, the reason stays quiet
  await send(page, 'move the park to the north corner');
  await expect(note).toHaveText(/^Can't do yet: /, { timeout: 15_000 });
  await expect(page.getByRole('button', { name: /High-rise/ })).toBeVisible();
});

test('refine: a pending question is announced and described on the chat box', async ({ page }) => {
  await page.goto('/project/demo/refine');
  await send(page, 'make it nicer');
  await expect(statusLine(page)).toHaveText(/\?$/, { timeout: 15_000 });
  const describedBy = await chatBox(page).getAttribute('aria-describedby');
  expect(describedBy).toBeTruthy();
  await expect(page.locator(`[id="${describedBy}"]`)).toHaveText(/\?$/);
  // Escape sets the question aside: the next message is a fresh request
  await chatBox(page).press('Escape');
  await expect(chatBox(page)).toHaveAttribute('placeholder', 'Tell me what to change');
  const results = await new AxeBuilder({ page })
    .include('.refine__bottom')
    .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
    .analyze();
  expect(
    results.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical'),
  ).toEqual([]);
});
