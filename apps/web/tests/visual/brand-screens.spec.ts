import { mkdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test, type Page } from '@playwright/test';
import { openRoute, ROUTES } from '../support/routes';

/**
 * Brand and theme review shots: every main screen in light and dark, saved to
 * `docs/brand-screens/<screen>-<scheme>-<tag>.png` for the owner. Runs only with
 * `BRAND_SCREENS=<tag>` (e.g. `before`, `after`); it asserts nothing about pixels.
 */

const OUT = join(dirname(fileURLToPath(import.meta.url)), '..', '..', 'docs', 'brand-screens');
const TAG = process.env.BRAND_SCREENS;

const route = (name: string) => {
  const found = ROUTES.find((r) => r.name === name);
  if (!found) throw new Error(`no route ${name}`);
  return found;
};

async function save(page: Page, name: string, scheme: string) {
  mkdirSync(OUT, { recursive: true });
  // Let fades and the software-rendered 3D view settle.
  await page.waitForTimeout(1_200);
  await page.screenshot({
    path: join(OUT, `${name}-${scheme}-${TAG}.png`),
    animations: 'disabled',
  });
}

const SCREENS: { name: string; open: (page: Page) => Promise<void> }[] = [
  {
    name: 'loading',
    open: async (page) => {
      // Hold the app bundle so the first-load splash in index.html stays on screen.
      await page.route('**/assets/*.js', () => new Promise(() => {}));
      await page.goto('/', { waitUntil: 'commit' });
      await page.waitForSelector('#root', { state: 'attached' });
    },
  },
  { name: 'projects-home', open: (page) => openRoute(page, route('projects home')) },
  { name: 'describe', open: (page) => openRoute(page, route('describe')) },
  {
    name: 'site-map',
    open: async (page) => {
      await page.goto('/project/brand-site/describe');
      await page.getByRole('button', { name: 'or draw on map' }).click();
      const picker = page.getByRole('dialog', { name: 'Find and draw your site' });
      await expect(picker.locator('.site-map[data-ready], .site-map__fallback')).toBeVisible({
        timeout: 20_000,
      });
    },
  },
  { name: 'review', open: (page) => openRoute(page, route('review')) },
  { name: 'generate', open: (page) => openRoute(page, route('generate')) },
  { name: 'refine', open: (page) => openRoute(page, route('refine')) },
  {
    name: 'refine-preview',
    open: async (page) => {
      await openRoute(page, route('refine'));
      const radios = page.getByRole('radiogroup', { name: 'Massing preview' }).getByRole('radio');
      await radios.nth(1).click();
      await expect(radios.nth(1)).toHaveAttribute('aria-checked', 'true');
    },
  },
  {
    name: 'refine-why',
    open: async (page) => {
      await openRoute(page, route('refine'));
      const model = page.locator('[aria-roledescription="3D model"]');
      await model.focus();
      await page.keyboard.press('ArrowRight');
      await page.keyboard.press('Enter');
      await page.getByRole('menu').getByRole('menuitem', { name: 'Why?' }).click();
      await expect(page.getByRole('dialog', { name: 'Why it looks like this' })).toBeVisible();
    },
  },
  {
    name: 'refine-options',
    open: async (page) => {
      await openRoute(page, route('refine'));
      await page.getByRole('button', { name: /^Options/ }).click();
      const drawer = page.getByRole('dialog', { name: 'Design options' });
      await drawer.getByRole('button', { name: /^Make \d+ options$/ }).click();
      await expect(drawer.getByRole('status')).toContainText('options, best first', {
        timeout: 20_000,
      });
      const options = drawer.getByRole('listbox').getByRole('option');
      await options.nth(0).click();
    },
  },
  { name: 'export', open: (page) => openRoute(page, route('export')) },
  { name: 'explore', open: (page) => openRoute(page, route('explore cities')) },
  {
    name: 'account-menu',
    open: async (page) => {
      await openRoute(page, route('projects home'));
      await page.getByRole('button', { name: /Account menu/ }).click();
      await expect(page.getByRole('menu')).toBeVisible();
    },
  },
];

test.describe('brand screens', () => {
  test.skip(!TAG, 'set BRAND_SCREENS=<tag> to save the brand review screenshots');

  for (const screen of SCREENS) {
    for (const scheme of ['light', 'dark'] as const) {
      test(`${screen.name} (${scheme})`, async ({ page }) => {
        await page.emulateMedia({ colorScheme: scheme });
        await screen.open(page);
        await save(page, screen.name, scheme);
      });
    }
  }
});
