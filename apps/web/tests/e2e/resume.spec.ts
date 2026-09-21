import { expect, test, type Page } from '@playwright/test';

/**
 * T043 — a project reopens exactly where the designer left it. The server (here the mock server,
 * whose records live in IndexedDB like a database) is the source of truth; the browser's own
 * storage is only a cache and may be cleared.
 */

const BRIEF = 'A medieval European town with a modern twist that supports car traffic';

/** Wait until the mock server has recorded the design and written it to its database. */
async function serverSaved(page: Page) {
  await expect
    .poll(() =>
      page.evaluate(() => {
        const g = globalThis as { __pingalaMockCalls?: string[]; __pingalaMockSaving?: number };
        return (g.__pingalaMockCalls ?? []).includes('saveProjectState') && !g.__pingalaMockSaving;
      }),
    )
    .toBe(true);
  // the last write is scheduled after the call that triggered it
  await page.waitForTimeout(200);
  await expect
    .poll(() =>
      page.evaluate(
        () => (globalThis as { __pingalaMockSaving?: number }).__pingalaMockSaving ?? 0,
      ),
    )
    .toBe(0);
}

async function designFacts(page: Page) {
  return page
    .getByText(/^FSI \d/)
    .first()
    .innerText();
}

test('a reloaded project reopens on Refine with the same design, and from the projects home', async ({
  page,
}) => {
  await page.goto('/');
  await page.getByRole('button', { name: 'New project' }).click();
  await expect(page).toHaveURL(/\/project\/[^/]+\/describe$/);
  const projectUrl = page.url().replace(/\/describe$/, '');

  await page.getByRole('textbox', { name: 'Your brief' }).fill(BRIEF);
  await page.getByTestId('site-file-input').setInputFiles({
    name: 'site-boundary.dxf',
    mimeType: 'application/dxf',
    buffer: Buffer.from('0\nSECTION\n2\nENTITIES\n0\nENDSEC\n0\nEOF\n'),
  });
  await page.getByRole('button', { name: 'Read my brief' }).click();
  await expect(page).toHaveURL(/\/review$/);
  await page.getByRole('button', { name: 'Generate' }).click();
  await expect(page).toHaveURL(/\/refine$/, { timeout: 20_000 });

  // make the design the designer's own, so a fresh one could not pass for it
  const chat = page.getByRole('textbox', { name: 'Tell me what to change' });
  await chat.fill('make the buildings taller');
  await chat.press('Enter');
  await expect(page.getByRole('button', { name: /High-rise/ })).toBeVisible({ timeout: 15_000 });
  await expect(page.getByRole('button', { name: 'Undo' })).toBeEnabled({ timeout: 15_000 });
  const facts = await designFacts(page);
  await serverSaved(page);

  // Reload with the browser's storage cleared: only the server remembers.
  await page.evaluate(() => {
    localStorage.clear();
    sessionStorage.clear();
  });
  await page.reload();
  await expect(page).toHaveURL(/\/refine$/);
  await expect(page.getByRole('textbox', { name: 'Tell me what to change' })).toBeVisible();
  await expect(page.getByRole('button', { name: /High-rise/ })).toBeVisible();
  expect(await designFacts(page)).toBe(facts);

  // From the projects home: the project took its name from the brief and opens where it was.
  await page.goto('/');
  const card = page.locator('.project-card', { hasText: 'Medieval European town' });
  await expect(card).toContainText('Refining the design');
  await card.click();
  await expect(page).toHaveURL(`${projectUrl}/refine`);
  await expect(page.getByRole('button', { name: /High-rise/ })).toBeVisible();
  expect(await designFacts(page)).toBe(facts);
});

test('a project read but not generated reopens on Review', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: 'New project' }).click();
  await expect(page).toHaveURL(/\/describe$/);
  await page.getByRole('textbox', { name: 'Your brief' }).fill('Homes around a small square');
  await page.getByTestId('site-file-input').setInputFiles({
    name: 'site-boundary.dxf',
    mimeType: 'application/dxf',
    buffer: Buffer.from('0\nSECTION\n2\nENTITIES\n0\nENDSEC\n0\nEOF\n'),
  });
  await page.getByRole('button', { name: 'Read my brief' }).click();
  await expect(page.getByRole('heading', { name: "Here's how we read your brief" })).toBeVisible();
  await serverSaved(page);

  const url = page.url().replace(/\/review$/, '');
  await page.evaluate(() => {
    localStorage.clear();
    sessionStorage.clear();
  });
  await page.goto(url);
  await expect(page).toHaveURL(/\/review$/);
  await expect(page.getByRole('heading', { name: "Here's how we read your brief" })).toBeVisible();
});
