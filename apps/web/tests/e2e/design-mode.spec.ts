import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { CHROME_BUDGET, countControls, MAX_CONTROLS_PER_SCREEN } from '../support/routes';

/**
 * RFC-0018 — Explore mode / Comply mode (mock mode). New projects start in Explore mode: the
 * building rules are reported against, not applied. The mode shows as a static badge beside the
 * project name (never a control); the switch lives in the building-rules chip's panel on Describe
 * (one click). Each design keeps the mode it was made in, so switching never relabels it.
 * `?mock=explore` seeds a project in Explore mode whose brief asks for more than DCPR 2034 allows.
 */

const EXPLORE_REFINE = '/project/towers/refine?mock=explore';

async function blockingA11y(page: Page, label: string) {
  const results = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
    .analyze();
  return results.violations
    .filter((v) => v.impact === 'serious' || v.impact === 'critical')
    .map((v) => `${label}: ${v.id} — ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`);
}

/** Client-side navigation inside the journey (the URL step drives GO_TO). */
async function goToStep(page: Page, step: string) {
  await page.evaluate((next) => {
    const url = window.location.pathname.replace(/\/[a-z]+$/, `/${next}`);
    window.history.pushState({}, '', `${url}${window.location.search}`);
    window.dispatchEvent(new PopStateEvent('popstate'));
  }, step);
  await expect(page).toHaveURL(new RegExp(`/${step}(\\?|$)`));
}

async function addMumbaiSite(page: Page) {
  await page.getByTestId('site-file-input').setInputFiles({
    name: 'site.geojson',
    mimeType: 'application/geo+json',
    buffer: Buffer.from(
      JSON.stringify({
        type: 'Feature',
        properties: { adjacent_road_width_m: 18 },
        geometry: { type: 'Polygon', coordinates: [] },
      }),
    ),
  });
  const site = page.getByRole('group', { name: 'Your site' });
  await site.getByRole('button', { name: 'Looks right' }).click();
  return site;
}

test('a new project shows "Explore mode" as a static badge, switched in the rules chip panel', async ({
  page,
}) => {
  await page.goto('/');
  await page.getByRole('button', { name: 'New project' }).click();
  await expect(page).toHaveURL(/\/project\/[^/]+\/describe$/);

  const badge = page.getByTestId('design-mode');
  await expect(badge).toHaveText(/^Explore mode/);
  await expect(badge).toHaveAttribute('title', /Change it in the building rules on Describe/);
  // Not a control: not focusable, and the chrome stays within its budget of 3.
  expect(await badge.evaluate((el) => el.tagName)).toBe('SPAN');
  await expect(badge).not.toHaveAttribute('tabindex');
  await badge.evaluate((el) => (el as HTMLElement).focus());
  expect(await badge.evaluate((el) => el === document.activeElement)).toBe(false);
  const chrome = await countControls(page, '[data-chrome]');
  expect(chrome.count, chrome.labels.join(', ')).toBeLessThanOrEqual(CHROME_BUDGET);
  expect(chrome.labels.join(' ')).not.toContain('Explore mode');

  // The switch is hidden until the building-rules chip is clicked (no default-view control).
  await page.getByRole('textbox', { name: 'Your brief' }).fill('Dense towers around a square');
  const site = await addMumbaiSite(page);
  const chip = site.getByRole('button', { name: /Mumbai DCPR 2034 · Suburbs/ });
  await expect(chip).toContainText('Explore mode');
  const how = site.getByRole('combobox', { name: 'How the rules apply' });
  await expect(how).toHaveCount(0);
  const all = await countControls(page, '[data-chrome], [data-surface]');
  expect(all.count, all.labels.join(', ')).toBeLessThanOrEqual(MAX_CONTROLS_PER_SCREEN);

  await chip.click();
  await expect(how).toHaveValue('explore');
  await expect(site).toContainText('Designs already made keep their own mode.');
  expect(await blockingA11y(page, 'rules panel')).toEqual([]);

  await how.selectOption('comply');
  await expect(badge).toHaveText(/^Comply mode/);
  await expect(chip).toContainText('Comply mode');

  // The setting is the project's (saved on the server), not the page's.
  await page.goto('/');
  await expect(page.locator('.project-card').first()).toBeVisible();
  await page.goBack();
  await expect(page.getByTestId('design-mode')).toHaveText(/^Comply mode/);
});

test('an Explore design beyond DCPR 2034 says so everywhere, and switching never relabels it', async ({
  page,
}) => {
  await page.goto(EXPLORE_REFINE);
  await expect(page.locator('[aria-roledescription="3D model"]')).toBeVisible();
  await expect(page.getByTestId('design-mode')).toHaveText(/^Explore mode/);

  // Refine: the code is named, with how far the design goes beyond it (never "keeps").
  const strip = page.locator('[aria-label="Design summary"]');
  await expect(strip).toContainText('DCPR 2034');
  const beyond = page.getByRole('button', { name: /^DCPR 2034: Beyond it on \d+ rules?$/ });
  await expect(beyond).toBeVisible();
  await expect(page.getByText('Keeps every rule')).toHaveCount(0);
  await expect(page.getByRole('button', { name: /^Breaks \d+ rules?$/ })).toHaveCount(0);
  const refine = await countControls(page, '[data-chrome], [data-surface]');
  expect(refine.count, refine.labels.join(', ')).toBeLessThanOrEqual(MAX_CONTROLS_PER_SCREEN);

  await beyond.click();
  const drawer = page.getByRole('dialog', { name: 'Where this design goes beyond DCPR 2034' });
  await expect(drawer).toContainText('Explore mode: DCPR 2034 is not applied.');
  await expect(drawer.getByTestId('baseline-delta').first()).toHaveText(/^\+\d+% beyond it$/);
  expect(await blockingA11y(page, 'baseline drawer')).toEqual([]);
  await page.keyboard.press('Escape');
  await expect(drawer).toHaveCount(0);

  // Options made in Explore mode say what they go beyond.
  await page.getByRole('button', { name: /^Options/ }).click();
  const options = page.getByRole('dialog', { name: 'Design options' });
  await options.getByRole('radio', { name: '10' }).click();
  await options.getByRole('button', { name: 'Make 10 options' }).click();
  await expect(options.getByRole('status')).toContainText('10 options, best first', {
    timeout: 20_000,
  });
  const first = options.getByRole('option').first();
  await expect(first).toContainText(/Beyond DCPR 2034 · \d+ rules?/);
  await expect(first).toContainText(/DCPR 2034 allows 2\.5 · \+\d+%/);
  await expect(first).not.toContainText('allowed');
  await page.keyboard.press('Escape');

  // Switch the project to Comply mode in the rules chip panel (Describe).
  await goToStep(page, 'describe');
  const chip = page.getByRole('button', { name: /^Building rules: Mumbai DCPR 2034/ });
  await chip.click();
  await page.getByRole('combobox', { name: 'How the rules apply' }).selectOption('comply');
  await expect(page.getByTestId('design-mode')).toHaveText(/^Comply mode/);
  await expect(chip).toContainText('Comply mode');

  // The design already made keeps its Explore mode label.
  await goToStep(page, 'refine');
  await expect(page.locator('[aria-roledescription="3D model"]')).toBeVisible();
  await expect(
    page.getByRole('button', { name: /^DCPR 2034: Beyond it on \d+ rules?$/ }),
  ).toBeVisible();
  await expect(page.getByText('Keeps every rule')).toHaveCount(0);

  // Export: a calm notice, never a compliance claim; the design passed its own limits, so it
  // downloads without a violation override.
  await page.getByRole('button', { name: 'Export' }).click();
  await expect(page).toHaveURL(/\/export(\?|$)/);
  const notice = page.getByTestId('explore-baseline');
  await expect(notice).toHaveText(
    /^Explore mode: not held to DCPR 2034; this design goes beyond it on \d+ rules?\. The files say so\.$/,
  );
  const download = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Download' }).click();
  await download;
  await expect(page.getByText('Your files are ready.')).toBeVisible();
  expect(await blockingA11y(page, 'export, explore')).toEqual([]);
});

test('Review says the code is reported, not applied, and asks density questions quietly', async ({
  page,
}) => {
  await page.goto('/project/towers-review/review?mock=explore');
  await expect(page.getByRole('heading', { name: "Here's how we read your brief" })).toBeVisible();
  const banner = page.locator('.rules-banner');
  await expect(banner).toContainText(
    'Explore mode: reported against Mumbai DCPR 2034, not applied.',
  );
  await expect(banner).not.toContainText('already handled');
  await expect(banner).not.toContainText('Checked against');
  // the density questions are not in the default view
  await expect(page.getByText('Would sharpen the density')).toHaveCount(0);

  await page.getByRole('button', { name: 'Rules that apply' }).click();
  const drawer = page.getByRole('dialog', { name: 'Rules that apply' });
  await expect(drawer).toContainText('Where your brief goes beyond Mumbai DCPR 2034');
  await expect(drawer).toContainText('Reported, not applied (Explore mode).');
  await expect(drawer).not.toContainText('The local rule wins.');
  await expect(drawer).toContainText('Would sharpen the density');
  await expect(drawer).toContainText('how many homes');
  expect(await blockingA11y(page, 'review rules drawer, explore')).toEqual([]);
});
