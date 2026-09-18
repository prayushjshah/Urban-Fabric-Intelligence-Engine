import { expect, test } from '@playwright/test';
import { openRoute, ROUTES } from '../support/routes';

/**
 * T041 — exactly one primary action per screen (none on Generate while it runs, none on Explore
 * cities until a place is picked).
 */
for (const route of ROUTES) {
  const title =
    route.primaries === 1 ? 'has exactly one primary action' : 'has no primary action on arrival';
  test(`${route.name} ${title}`, async ({ page }) => {
    await openRoute(page, route);
    const primaries = page.locator('[data-primary="true"]:visible');
    await expect(primaries).toHaveCount(route.primaries);

    if (route.primaries === 1) {
      // Consistent placement: bottom-right of the step surface.
      const surface = await page.locator('[data-surface]').boundingBox();
      const button = await primaries.first().boundingBox();
      expect(surface).not.toBeNull();
      expect(button).not.toBeNull();
      if (surface && button) {
        const viewport = page.viewportSize();
        const bottom = Math.min(surface.y + surface.height, viewport?.height ?? Infinity);
        expect(button.x + button.width).toBeGreaterThan(surface.x + surface.width * 0.75);
        expect(button.y + button.height).toBeGreaterThan(bottom - 120);
      }
    }
  });
}
