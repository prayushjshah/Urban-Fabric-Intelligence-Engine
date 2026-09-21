import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { CHROME_BUDGET, countControls, MAX_CONTROLS_PER_SCREEN } from '../support/routes';

/**
 * Massing preview (RFC-0019), in mock mode: when the design carries previews, one quiet radio
 * group over the model shows the same built-up area "As designed", at "Max height" or at
 * "Max footprint", with one line of floors and coverage. It is a view toggle (one tab stop, arrow
 * keys), the summary's FSI and built area stay, and a new design starts "As designed" again.
 */

const group = (page: Page) => page.getByRole('radiogroup', { name: 'Massing preview' });
const caption = (page: Page) => page.locator('.refine__preview-note');
const chatBox = (page: Page) => page.getByRole('textbox', { name: 'Tell me what to change' });

async function summary(page: Page) {
  const strip = page.getByRole('definition');
  return {
    fsi: await strip.nth(0).innerText(),
    built: await strip.nth(1).innerText(),
  };
}

/** The model's text alternative ("… buildings from 2 to 6 floors …"). */
async function modelSummary(page: Page) {
  const model = page.locator('[aria-roledescription="3D model"]');
  const id = await model.getAttribute('aria-describedby');
  return page.locator(`[id="${id}"]`).innerText();
}

test('refine: the keyboard switches the massing preview; FSI and built area stay', async ({
  page,
}) => {
  await page.goto('/project/demo/refine');
  await expect(page.locator('[aria-roledescription="3D model"]')).toBeVisible();
  const radios = group(page).getByRole('radio');
  await expect(radios).toHaveText(['As designed', 'Max height', 'Max footprint']);
  const asDesigned = radios.nth(0);
  const maxHeight = radios.nth(1);
  await expect(asDesigned).toHaveAttribute('aria-checked', 'true');
  await expect(caption(page)).toHaveText(/^\d+(–\d+)? floors? · \d+% coverage$/);

  const before = await summary(page);
  const captionBefore = await caption(page).innerText();
  const modelBefore = await modelSummary(page);

  // one tab stop: only the checked option is tabbable
  await expect(asDesigned).toHaveAttribute('tabindex', '0');
  await expect(maxHeight).toHaveAttribute('tabindex', '-1');

  let apiCalls = 0;
  page.on('request', (r) => {
    if (/\/api\//.test(new URL(r.url()).pathname)) apiCalls++;
  });

  await asDesigned.focus();
  await page.keyboard.press('ArrowRight');
  await expect(maxHeight).toBeFocused();
  await expect(maxHeight).toHaveAttribute('aria-checked', 'true');
  await expect(asDesigned).toHaveAttribute('aria-checked', 'false');

  // same built-up area, taller and slimmer: the caption and the model's description change
  expect(await summary(page)).toEqual(before);
  await expect(caption(page)).not.toHaveText(captionBefore);
  await expect(caption(page)).toHaveText(/^\d+(–\d+)? floors? · \d+% coverage/);
  expect(await modelSummary(page)).not.toEqual(modelBefore);

  await page.keyboard.press('ArrowRight');
  await expect(radios.nth(2)).toHaveAttribute('aria-checked', 'true');
  expect(await summary(page)).toEqual(before);

  // Tab leaves the group (one control), and a view toggle sends nothing
  await page.keyboard.press('Tab');
  await expect(group(page).locator(':focus')).toHaveCount(0);
  expect(apiCalls).toBe(0);

  // still within the screen maximum with the control shown
  const chrome = await countControls(page, '[data-chrome]');
  const surface = await countControls(page, '[data-surface]');
  expect(chrome.count).toBeLessThanOrEqual(CHROME_BUDGET);
  expect(chrome.count + surface.count, surface.labels.join(', ')).toBeLessThanOrEqual(
    MAX_CONTROLS_PER_SCREEN,
  );

  for (const scheme of ['light', 'dark'] as const) {
    await page.emulateMedia({ colorScheme: scheme });
    const results = await new AxeBuilder({ page })
      .include('.refine__preview')
      .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
      .analyze();
    expect(
      results.violations
        .filter((v) => v.impact === 'serious' || v.impact === 'critical')
        .map((v) => `${scheme}: ${v.id}`),
    ).toEqual([]);
  }
});

test('refine: a new design starts "As designed" again', async ({ page }) => {
  await page.goto('/project/demo/refine');
  await group(page).getByRole('radio', { name: 'Max footprint' }).click();
  await expect(group(page).getByRole('radio', { name: 'Max footprint' })).toHaveAttribute(
    'aria-checked',
    'true',
  );

  await chatBox(page).fill('taller');
  await chatBox(page).press('Enter');
  await expect(page.getByRole('button', { name: /High-rise/ })).toBeVisible({ timeout: 20_000 });
  await expect(group(page).getByRole('radio', { name: 'As designed' })).toHaveAttribute(
    'aria-checked',
    'true',
  );
});

test('refine: a design without previews shows no massing preview', async ({ page }) => {
  await page.goto('/project/demo/refine?mock=no-previews');
  await expect(page.locator('[aria-roledescription="3D model"]')).toBeVisible();
  await expect(page.locator('[data-surface] [data-primary="true"]')).toBeVisible();
  await expect(group(page)).toHaveCount(0);
  await expect(caption(page)).toHaveCount(0);
});
