import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { countControls, MAX_CONTROLS_PER_SCREEN } from '../support/routes';

/**
 * Map site picker (Describe → "or draw on map") and statutory coverage by location, on mocks.
 * No external requests: the OpenFreeMap style is answered with a blank local style, place search
 * is the mock API, and anything else leaving localhost fails the test.
 */

const BLANK_STYLE = {
  version: 8,
  sources: {},
  layers: [{ id: 'background', type: 'background', paint: { 'background-color': '#e9e6df' } }],
};
const AXE_TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];

async function isolate(page: Page): Promise<string[]> {
  const external: string[] = [];
  await page.route('https://tiles.openfreemap.org/**', (route) =>
    route.fulfill({ contentType: 'application/json', body: JSON.stringify(BLANK_STYLE) }),
  );
  await page.route(/^https?:\/\/(?!localhost|127\.0\.0\.1)/, (route) => {
    // Routes registered later run first: hand the basemap style to the stub above.
    const url = route.request().url();
    if (url.startsWith('https://tiles.openfreemap.org/')) return route.fallback();
    external.push(url);
    return route.abort();
  });
  return external;
}

async function openPicker(page: Page, project: string) {
  await page.goto(`/project/${project}/describe`);
  await page.getByRole('textbox', { name: 'Your brief' }).fill('Homes around a shaded square');
  await page.getByRole('button', { name: 'or draw on map' }).click();
  const picker = page.getByRole('dialog', { name: 'Find and draw your site' });
  await expect(picker).toBeVisible();
  await expect(picker.locator('.site-map[data-ready]')).toBeVisible({ timeout: 20_000 });
  return picker;
}

async function search(page: Page, text: string) {
  const box = page.getByRole('searchbox', { name: 'Find a place or address' });
  await box.fill(text);
  await box.press('Enter');
}

/** Draw a ~120 x 90 px rectangle around the map centre and close it on the first corner. */
async function drawRectangle(page: Page) {
  await page.getByRole('button', { name: 'Draw boundary' }).click();
  const canvas = page.locator('.site-map canvas');
  const box = (await canvas.boundingBox())!;
  const cx = box.width / 2;
  const cy = box.height / 2;
  const corners = [
    { x: cx - 60, y: cy - 45 },
    { x: cx + 60, y: cy - 45 },
    { x: cx + 60, y: cy + 45 },
    { x: cx - 60, y: cy + 45 },
  ];
  for (const position of corners) await canvas.click({ position });
  await canvas.click({ position: corners[0]! }); // close on the first corner
}

test('the picker opens calm: map, search, my location, draw, use — within budget', async ({
  page,
}, testInfo) => {
  const external = await isolate(page);
  const picker = await openPicker(page, 'picker-budget');
  await expect(picker.getByRole('button', { name: 'Draw boundary' })).toBeEnabled();
  await expect(picker.getByRole('button', { name: 'Use my location' })).toBeVisible();
  await expect(picker.getByRole('button', { name: 'Use this site' })).toHaveAttribute(
    'aria-disabled',
    'true',
  );
  // The provider's required attribution is map chrome (legally required), not a surface control.
  const controls = await page.evaluate(() => {
    const root = document.querySelector('[data-testid="site-picker"]')!;
    const all = Array.from(
      root.querySelectorAll<HTMLElement>('a[href], button, input, select, textarea, [tabindex]'),
    ).filter(
      (el) =>
        !(el as HTMLButtonElement).disabled &&
        el.tabIndex >= 0 &&
        !el.closest('.maplibregl-ctrl-attrib') &&
        el.getBoundingClientRect().width > 0,
    );
    return all.map((el) => el.getAttribute('aria-label') ?? el.textContent?.trim() ?? el.tagName);
  });
  testInfo.annotations.push({ type: 'controls', description: controls.join(' | ') });
  expect(controls.length).toBeLessThanOrEqual(MAX_CONTROLS_PER_SCREEN);
  expect(controls.length).toBeLessThanOrEqual(6);
  expect(external).toEqual([]);
});

test('find a place, draw a site outside DCPR, see the no-rules message and the dummy request', async ({
  page,
}) => {
  const external = await isolate(page);
  const apiCalls: string[] = [];
  page.on('request', (r) => {
    if (/guideline/i.test(r.url())) apiCalls.push(r.url());
  });
  const picker = await openPicker(page, 'picker-pune');

  await search(page, 'Kasba Peth');
  await expect(picker.getByRole('status').filter({ hasText: /Showing Kasba Peth/ })).toBeVisible();

  await drawRectangle(page);
  await expect(picker.locator('#site-picker-status')).toContainText(/ha · .* around/);
  await expect(picker.locator('#site-picker-status')).toContainText('Drag a corner to adjust');
  const use = picker.getByRole('button', { name: 'Use this site' });
  await expect(use).not.toHaveAttribute('aria-disabled', 'true');

  // Undo reopens the ring; clicking the first corner closes it again.
  await picker.getByRole('button', { name: 'Undo last point' }).click();
  await expect(use).toHaveAttribute('aria-disabled', 'true');
  await page.locator('.site-map canvas').focus();
  await page.keyboard.press('Enter');
  await expect(use).not.toHaveAttribute('aria-disabled', 'true');
  await use.click();

  await expect(picker).toHaveCount(0);
  const site = page.getByRole('group', { name: 'Your site' });
  await expect(site).toBeVisible();
  const noRules = site.getByTestId('no-statutory-rules');
  await expect(noRules).toContainText(
    "Statutory guidelines for this location aren't in Pingala yet, so designs aren't checked against local rules.",
  );
  await expect(site.getByText(/DCPR/)).toHaveCount(0);

  await noRules.getByRole('button', { name: 'Request guidelines for this area' }).click();
  await expect(noRules.getByRole('status')).toHaveText(
    "Thanks — noted. We'll let you know when rules for this area are added.",
  );
  await expect(noRules.getByRole('button')).toHaveCount(0);
  expect(apiCalls).toEqual([]);

  // Review says the same thing; nothing claims a code check.
  await page.getByRole('button', { name: 'Read my brief' }).click();
  await expect(page).toHaveURL(/\/review$/);
  const banner = page.getByTestId('rules-banner');
  await expect(banner).toContainText("aren't in Pingala yet");
  await expect(page.getByText(/Checked against/)).toHaveCount(0);
  await expect(page.locator('body')).not.toContainText(/DCPR/);
  expect(external).toEqual([]);
});

test('a site drawn in Mumbai keeps the DCPR suggestion', async ({ page }) => {
  await isolate(page);
  const picker = await openPicker(page, 'picker-mumbai');
  await search(page, 'Andheri');
  await expect(picker.getByRole('status').filter({ hasText: /Showing Andheri/ })).toBeVisible();
  await drawRectangle(page);
  await picker.getByRole('button', { name: 'Use this site' }).click();
  const site = page.getByRole('group', { name: 'Your site' });
  await expect(site.getByRole('button', { name: /Mumbai DCPR 2034 · Suburbs/ })).toBeVisible();
  await expect(site.getByTestId('no-statutory-rules')).toHaveCount(0);
});

test('a crossing boundary is refused with a plain message', async ({ page }) => {
  await isolate(page);
  const picker = await openPicker(page, 'picker-bowtie');
  await search(page, 'London');
  await expect(picker.getByRole('status').filter({ hasText: /Showing King/ })).toBeVisible();
  await picker.getByRole('button', { name: 'Draw boundary' }).click();
  const canvas = page.locator('.site-map canvas');
  const box = (await canvas.boundingBox())!;
  const cx = box.width / 2;
  const cy = box.height / 2;
  for (const position of [
    { x: cx - 60, y: cy - 45 },
    { x: cx + 60, y: cy + 45 },
    { x: cx + 60, y: cy - 45 },
    { x: cx - 60, y: cy + 45 },
  ]) {
    await canvas.click({ position });
  }
  await page.keyboard.press('Enter');
  await expect(picker.locator('#site-picker-status')).toContainText('crosses itself');
  await expect(picker.getByRole('button', { name: 'Use this site' })).toHaveAttribute(
    'aria-disabled',
    'true',
  );
  await picker.getByRole('button', { name: 'Clear' }).click();
  await expect(picker.getByRole('button', { name: 'Draw boundary' })).toBeVisible();
});

for (const scheme of ['light', 'dark'] as const) {
  test(`the picker and the no-rules message have no serious axe violations (${scheme})`, async ({
    page,
  }) => {
    await isolate(page);
    await page.emulateMedia({ colorScheme: scheme });
    const picker = await openPicker(page, `picker-axe-${scheme}`);
    await search(page, 'Ahmedabad');
    await expect(
      picker.getByRole('status').filter({ hasText: /Showing Navrangpura/ }),
    ).toBeVisible();
    await drawRectangle(page);
    const scan = async (label: string) => {
      const results = await new AxeBuilder({ page }).withTags(AXE_TAGS).analyze();
      return results.violations
        .filter((v) => v.impact === 'serious' || v.impact === 'critical')
        .map((v) => `${label}: ${v.id} — ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`);
    };
    expect(await scan('picker')).toEqual([]);
    await picker.getByRole('button', { name: 'Use this site' }).click();
    await expect(page.getByTestId('no-statutory-rules')).toBeVisible();
    expect(await scan('describe no rules')).toEqual([]);
    const chrome = await countControls(page, '[data-chrome]');
    const surface = await countControls(page, '[data-surface]');
    expect(chrome.count + surface.count).toBeLessThanOrEqual(MAX_CONTROLS_PER_SCREEN);
  });
}

test('the map canvas is not a keyboard trap', async ({ page }) => {
  await isolate(page);
  const picker = await openPicker(page, 'picker-keys');
  const canvas = page.locator('.site-map canvas');
  await canvas.focus();
  await page.keyboard.press('Tab');
  await expect(canvas).not.toBeFocused();
  await expect(picker).toBeVisible();
  // Escape closes the picker and returns to the drop zone.
  await page.keyboard.press('Escape');
  await expect(picker).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'or draw on map' })).toBeVisible();
});
