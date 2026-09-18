import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

/**
 * "Restricted client brief" (RFC-0003): one quiet per-project setting, one click away in the
 * avatar menu. Never on the default Describe view (ui-disclosure.md, Principle I).
 */

async function openAvatarMenu(page: Page) {
  await page.getByRole('button', { name: /Account menu/ }).click();
  return page.getByRole('menu');
}

test('the setting is not on the default view and lives one click away', async ({ page }) => {
  await page.goto('/project/demo/describe');
  await expect(page.getByRole('textbox', { name: 'Your brief' })).toBeVisible();
  await expect(page.getByText(/restricted/i)).toHaveCount(0);

  let menu = await openAvatarMenu(page);
  const setting = menu.getByRole('menuitemcheckbox', { name: 'Restricted client brief' });
  await expect(setting).toBeVisible();
  await expect(setting).toHaveAttribute('aria-checked', 'false');
  await expect(menu.getByText('never uses it for training')).toBeVisible();

  const results = await new AxeBuilder({ page })
    .include('[role="menu"]')
    .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
    .analyze();
  const blocking = results.violations
    .filter((v) => v.impact === 'serious' || v.impact === 'critical')
    .map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`);
  expect(blocking).toEqual([]);

  await setting.click();
  await expect(page.getByRole('menu')).toHaveCount(0);
  menu = await openAvatarMenu(page);
  await expect(
    menu.getByRole('menuitemcheckbox', { name: 'Restricted client brief' }),
  ).toHaveAttribute('aria-checked', 'true');

  // switching it back off works the same way
  await menu.getByRole('menuitemcheckbox', { name: 'Restricted client brief' }).click();
  menu = await openAvatarMenu(page);
  await expect(
    menu.getByRole('menuitemcheckbox', { name: 'Restricted client brief' }),
  ).toHaveAttribute('aria-checked', 'false');
});

test('outside a project the avatar menu has no project setting', async ({ page }) => {
  await page.goto('/');
  await expect(page.locator('.project-card').first()).toBeVisible();
  const menu = await openAvatarMenu(page);
  await expect(menu.getByRole('menuitem', { name: 'Projects' })).toBeVisible();
  await expect(menu.getByRole('menuitemcheckbox')).toHaveCount(0);
  await expect(menu.getByText('This project')).toHaveCount(0);
});
