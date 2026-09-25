import { expect, type Page } from '@playwright/test';

/**
 * Every route in its default state, with the control budgets from
 * specs/001-urban-fabric-engine/contracts/ui-disclosure.md.
 */
export interface RouteCase {
  name: string;
  path: string;
  /** Default-state control budget of the surface ("budget N + chrome"). */
  budget: number;
  /** Primary actions expected (Generate has none while running). */
  primaries: 0 | 1;
  ready: (page: Page) => Promise<void>;
}

export const CHROME_BUDGET = 3;
/** Constitution I / FR-003: no default view may exceed 9 interactive controls. */
export const MAX_CONTROLS_PER_SCREEN = 9;

const primaryReady = async (page: Page) => {
  await expect(page.locator('[data-surface] [data-primary="true"]')).toBeVisible();
};

export const ROUTES: RouteCase[] = [
  {
    name: 'projects home',
    path: '/',
    budget: 2,
    primaries: 1,
    ready: async (page) => {
      await expect(page.locator('.project-card').first()).toBeVisible();
      await primaryReady(page);
    },
  },
  {
    name: 'describe',
    path: '/project/demo/describe',
    budget: 4,
    primaries: 1,
    ready: primaryReady,
  },
  {
    name: 'review',
    path: '/project/demo/review',
    budget: 6,
    primaries: 1,
    ready: async (page) => {
      await expect(page.getByRole('list', { name: 'The essentials' })).toBeVisible();
      await primaryReady(page);
    },
  },
  {
    name: 'generate',
    path: '/project/demo/generate',
    // ui-disclosure.md gives Generate no explicit number; its default lists 2 controls.
    budget: 4,
    primaries: 0,
    ready: async (page) => {
      await expect(page.getByText(/^\d of 8$/)).toBeVisible();
    },
  },
  {
    name: 'refine',
    path: '/project/demo/refine',
    budget: 7,
    primaries: 1,
    ready: async (page) => {
      await expect(page.locator('[aria-roledescription="3D model"]')).toBeVisible();
      await primaryReady(page);
    },
  },
  { name: 'export', path: '/project/demo/export', budget: 4, primaries: 1, ready: primaryReady },
  {
    // ui-disclosure.md "Precedent explorer": default budget 5 (search, 2 filters, list, map).
    // No primary until a place is picked (its card holds "Use in a brief").
    name: 'explore cities',
    path: '/explore',
    budget: 5,
    primaries: 0,
    ready: async (page) => {
      await expect(page.getByRole('status').filter({ hasText: /\d+ places/ })).toBeVisible();
      await expect(page.locator('.explore-map[data-ready], .explore-map__fallback')).toBeVisible({
        timeout: 20_000,
      });
    },
  },
  {
    // ui-disclosure.md "Evidence": a reading page. Budget 6 — one "Show where each number comes
    // from" and one "What holds it back" per before/after case. No primary action: nothing to do
    // here but read.
    name: 'evidence',
    path: '/evidence',
    budget: 6,
    primaries: 0,
    ready: async (page) => {
      await expect(page.getByRole('heading', { name: 'What we have measured' })).toBeVisible();
      await expect(page.getByRole('table').first()).toBeVisible();
    },
  },
  {
    // contracts/ui-validation.md §B: queue budget 5 + chrome.
    name: 'validation queue',
    path: '/validate?as=validator-a',
    budget: 5,
    primaries: 1,
    ready: async (page) => {
      await expect(page.locator('.queue-row').first()).toBeVisible();
      await primaryReady(page);
    },
  },
  {
    // contracts/ui-validation.md §B: area review budget 9 including map controls and chrome.
    name: 'area review',
    path: '/validate/areas/nashik-gangapur-v1?as=validator-a',
    budget: 6,
    primaries: 1,
    ready: async (page) => {
      await expect(page.getByRole('listbox', { name: /Streets items/ })).toBeVisible();
      await expect(page.getByRole('button', { name: 'Accept all unflagged' })).toBeVisible();
      await expect(page.locator('.review-map[data-ready], .review-map__fallback')).toBeVisible({
        timeout: 20_000,
      });
      await primaryReady(page);
    },
  },
];

/**
 * Count visible, keyboard-reachable controls inside a region. Composite widgets with a roving
 * tabindex (radio groups, toolbars, card groups) count once: only one member is tabbable.
 */
export async function countControls(
  page: Page,
  selector: string,
): Promise<{ count: number; labels: string[] }> {
  return page.evaluate((regionSelector) => {
    const FOCUSABLE =
      'a[href], button, input:not([type="hidden"]), select, textarea, [tabindex], [contenteditable="true"], summary';
    const labels: string[] = [];
    const radioNames = new Set<string>();
    for (const region of Array.from(document.querySelectorAll(regionSelector))) {
      for (const el of Array.from(region.querySelectorAll<HTMLElement>(FOCUSABLE))) {
        if ((el as HTMLButtonElement).disabled) continue;
        if (el.tabIndex < 0) continue;
        if (el.closest('[hidden], [inert], [aria-hidden="true"]')) continue;
        const rect = el.getBoundingClientRect();
        const style = getComputedStyle(el);
        if (rect.width === 0 || rect.height === 0) continue;
        if (style.visibility === 'hidden' || style.display === 'none') continue;
        if (el instanceof HTMLInputElement && el.type === 'radio' && el.name) {
          if (radioNames.has(el.name)) continue;
          radioNames.add(el.name);
        }
        const label =
          el.getAttribute('aria-label') ?? el.textContent ?? el.getAttribute('placeholder') ?? '';
        labels.push(label.trim().slice(0, 40) || el.tagName);
      }
    }
    return { count: labels.length, labels };
  }, selector);
}

export async function openRoute(page: Page, route: RouteCase) {
  await page.goto(route.path);
  await route.ready(page);
}
