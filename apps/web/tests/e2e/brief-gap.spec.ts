import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { CHROME_BUDGET, countControls, MAX_CONTROLS_PER_SCREEN } from '../support/routes';

/**
 * Showcase honesty (Constitution V, I): after generating, Refine says calmly where the design falls
 * short of the brief and which rule holds it back — one quiet line, the full list one click away.
 * On Review, a brief read without the language model says so in plain words, with "Read again"
 * when trying again can help. `?mock=gap` gives the tower district of the demo; `?mock=basic-reading`
 * a busy model (reading again works); `?mock=quota-reading` today's limit.
 */

const HEADLINE =
  /^You asked for 40-storey towers\. Here the rules allow about \d+ floors: DCPR Reg\. 19\(2\), Table No 6 asks for an 18 m access street for that height, and the car-free lanes are 6\.6 m wide\. So towers stop at [\d.]+ m\.$/;

async function controls(page: Page, label: string, budget: number) {
  const chrome = await countControls(page, '[data-chrome]');
  const surface = await countControls(page, '[data-surface]');
  test.info().annotations.push({
    type: 'controls',
    description: `${label}: chrome ${chrome.count}; surface ${surface.count} [${surface.labels.join(' | ')}]`,
  });
  expect(chrome.count).toBeLessThanOrEqual(CHROME_BUDGET);
  const total = chrome.count + surface.count;
  expect(total, surface.labels.join(', ')).toBeLessThanOrEqual(budget + CHROME_BUDGET);
  expect(total).toBeLessThanOrEqual(MAX_CONTROLS_PER_SCREEN);
  return total;
}

async function expectA11y(page: Page, label: string) {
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
  await page.emulateMedia({ colorScheme: 'light' });
}

test('Refine names the gap between the brief and the rules in one quiet line', async ({ page }) => {
  await page.goto('/project/demo/refine?mock=gap');
  await expect(page.locator('[aria-roledescription="3D model"]')).toBeVisible();
  const line = page.getByRole('note', { name: 'What the brief asked for' });
  await expect(line.getByText(HEADLINE)).toBeVisible();
  await expect(line).not.toContainText(/\b(429|500|road_width_min|dcpr\.)/);
  expect(await controls(page, 'refine with gap', 7)).toBeLessThanOrEqual(MAX_CONTROLS_PER_SCREEN);
  await expect(page.locator('[data-surface] [aria-expanded="true"]')).toHaveCount(0);
  await expectA11y(page, 'refine gap line');

  await line.getByRole('button', { name: 'What you asked for' }).click();
  const drawer = page.getByRole('dialog', { name: 'What you asked for' });
  await expect(drawer).toBeVisible();
  const items = drawer.getByRole('listitem');
  await expect(items).toHaveCount(3);
  await expect(items.nth(0)).toContainText('Held back');
  await expect(items.nth(0)).toContainText('Mumbai DCPR 2034 · Reg. 19(2), Table No 6');
  await expect(items.nth(1)).toContainText(
    /No cars: the streets inside are car-free\. DCPR Reg\. 44\(2\), Table No 21, Sr\. 1\(i\) still requires parking for the homes, so [\d,]+ spaces sit underground and in podiums, none on the streets\./,
  );
  await expect(items.nth(2)).toContainText('A big central park');
  await expect(drawer.getByText('Not yet verified by a planner')).toHaveCount(2);
  await expectA11y(page, 'what you asked for drawer');
  await page.keyboard.press('Escape');
  await expect(drawer).toHaveCount(0);
});

test('with broken rules, the gap is read in the rules drawer and the screen stays in budget', async ({
  page,
}) => {
  await page.goto('/project/demo/refine?mock=gap&mock=violations');
  await expect(page.locator('[aria-roledescription="3D model"]')).toBeVisible();
  const line = page.getByRole('note', { name: 'What the brief asked for' });
  await expect(line.getByText(HEADLINE)).toBeVisible();
  await expect(line.getByRole('button')).toHaveCount(0);
  await controls(page, 'refine with gap and broken rules', 7);

  await page.getByRole('button', { name: 'Breaks 3 rules' }).click();
  const drawer = page.getByRole('dialog', { name: 'Rules this design breaks' });
  const asked = drawer.getByRole('region', { name: 'What you asked for' });
  await expect(asked.getByText(HEADLINE)).toBeVisible();
});

test('a design that gives what the brief asked shows no gap line', async ({ page }) => {
  await page.goto('/project/demo/refine');
  await expect(page.locator('[aria-roledescription="3D model"]')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Export' })).toBeVisible();
  await expect(page.getByRole('note', { name: 'What the brief asked for' })).toHaveCount(0);
});

test('Review says quietly when the language model was busy, and reads again in one click', async ({
  page,
}) => {
  await page.goto('/project/demo/review?mock=basic-reading');
  await expect(page.getByRole('toolbar', { name: 'Headline settings' })).toBeVisible();
  const notice = page.getByRole('note').filter({ hasText: 'Read with basic understanding' });
  await expect(notice).toContainText(
    'Read with basic understanding — the language model is busy right now. Read it again for a fuller reading.',
  );
  await expect(notice.getByRole('button', { name: 'Read again' })).toBeVisible();
  await expect(notice).not.toContainText(/\b(429|503|error|quota)\b/i);
  // "Read again" stands in for "Show all parameters", keeping the screen within its maximum.
  await expect(page.getByRole('button', { name: 'Show all parameters' })).toHaveCount(0);
  await controls(page, 'review with basic reading', 6);
  await expectA11y(page, 'review basic reading');

  await notice.getByRole('button', { name: 'Read again' }).click();
  await expect(page.getByText('Read again with full understanding.')).toBeVisible();
  await expect(page.getByText('Read with basic understanding', { exact: false })).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Show all parameters' })).toBeVisible();
});

test("Review explains today's limit without a button", async ({ page }) => {
  await page.goto('/project/demo/review?mock=quota-reading');
  await expect(page.getByRole('toolbar', { name: 'Headline settings' })).toBeVisible();
  const notice = page.getByRole('note').filter({ hasText: 'Read with basic understanding' });
  await expect(notice).toContainText("the language model has reached today's limit");
  await expect(notice.getByRole('button')).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Show all parameters' })).toBeVisible();
  await controls(page, 'review at quota', 6);
});

test('a brief read by the language model shows no reading notice', async ({ page }) => {
  await page.goto('/project/demo/review');
  await expect(page.getByRole('toolbar', { name: 'Headline settings' })).toBeVisible();
  await expect(page.getByText('Read with basic understanding', { exact: false })).toHaveCount(0);
});
