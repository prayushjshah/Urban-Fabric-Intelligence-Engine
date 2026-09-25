import { readFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { expect, test } from '@playwright/test';

/**
 * One smoke test on the real engine: a brief and the Mumbai sample site through to a downloaded
 * file, with the wall-clock time of each step recorded, and a check that the design was built in
 * an isolated kernel worker rather than inside the API process.
 *
 * It is deliberately one test. It answers two questions and no more: does the journey work end to
 * end on the real engine, and is the crash isolation actually carrying the work?
 */

const API = 'http://127.0.0.1:8000';
const SAMPLE_SITE = fileURLToPath(
  new URL('../../../../samples/mumbai-demo-site.geojson', import.meta.url),
);
const BRIEF = 'A medieval European city with a modern twist that supports car traffic';

interface Health {
  status: string;
  pid: number;
  uptime_s: number;
  generation: {
    isolation: string;
    runs?: number;
    workers_started?: number;
    worker_crashes?: number;
    retries_after_crash?: number;
    last_crash?: string | null;
  };
}

test('the journey works on the real engine, and the kernel runs outside the API process', async ({
  page,
  request,
}, testInfo) => {
  const timings: [string, number][] = [];
  const time = async <T>(step: string, run: () => Promise<T>): Promise<T> => {
    const started = Date.now();
    const value = await run();
    timings.push([step, Date.now() - started]);
    return value;
  };

  const health = async (): Promise<Health> =>
    (await (await request.get(`${API}/healthz`)).json()) as Health;

  const before = await health();
  expect(before.status).toBe('ok');
  // The whole point: generation does not run in this process.
  expect(before.generation.isolation).toBe('subprocess');

  await time('open the app', async () => {
    await page.goto('/');
    await page.getByRole('button', { name: 'New project' }).click();
    await expect(page).toHaveURL(/\/project\/[^/]+\/describe$/);
  });

  await time('brief and site', async () => {
    await page.getByRole('textbox', { name: 'Your brief' }).fill(BRIEF);
    await page.getByTestId('site-file-input').setInputFiles(SAMPLE_SITE);
    const site = page.getByRole('group', { name: 'Your site' });
    await expect(site).toContainText(/1[01]\.\d ha/);
    const looksRight = site.getByRole('button', { name: 'Looks right' });
    if (await looksRight.isVisible()) await looksRight.click();
    await expect(site.getByRole('button', { name: /Mumbai DCPR 2034 · Suburbs/ })).toBeVisible();
  });

  await time('read the brief', async () => {
    await page.getByRole('button', { name: 'Read my brief' }).click();
    await expect(page).toHaveURL(/\/review$/, { timeout: 120_000 });
    await expect(
      page.getByRole('heading', { name: "Here's how we read your brief" }),
    ).toBeVisible();
  });

  await time('generate the design', async () => {
    await page.getByRole('button', { name: 'Generate' }).click();
    await expect(page).toHaveURL(/\/(generate|refine)$/);
    // A design that stops twice on the same seed says so and offers Try again; the smoke test
    // takes that offer once rather than failing on a machine fault.
    const tryAgain = page.getByRole('button', { name: 'Try again' });
    const refined = page.waitForURL(/\/refine$/, { timeout: 300_000 });
    for (let attempt = 0; attempt < 2; attempt++) {
      const outcome = await Promise.race([
        refined.then(() => 'refine' as const),
        tryAgain.waitFor({ timeout: 300_000 }).then(() => 'stopped' as const),
      ]);
      if (outcome === 'refine') break;
      await tryAgain.click();
    }
    await refined;
    await expect(page.locator('[aria-roledescription="3D model"]')).toBeVisible();
  });

  await time('export a file', async () => {
    await page.getByRole('button', { name: 'Export' }).click();
    await expect(page).toHaveURL(/\/export$/);
    await page.getByRole('radio', { name: /For GIS/ }).click();
    const download = page.waitForEvent('download', { timeout: 120_000 });
    await page.getByRole('button', { name: 'Download' }).click();
    const file = await download;
    expect(file.suggestedFilename()).toBe('model.geojson');
    const geojson = JSON.parse(await readFile(await file.path(), 'utf-8')) as {
      type: string;
      features: unknown[];
    };
    expect(geojson.type).toBe('FeatureCollection');
    expect(geojson.features.length).toBeGreaterThan(0);
  });

  await time('open the evidence view', async () => {
    await page.goto('/evidence');
    await expect(page.getByRole('heading', { name: 'What we have measured' })).toBeVisible();
    await expect(page.getByRole('cell', { name: '99.9% (2,273/2,276)' })).toBeVisible();
  });

  const after = await health();
  // The server is the one we started with: no restart was needed during the run.
  expect(after.pid).toBe(before.pid);
  // The design really was built in a child process.
  expect(after.generation.runs ?? 0).toBeGreaterThan(before.generation.runs ?? 0);
  expect(after.generation.workers_started ?? 0).toBeGreaterThanOrEqual(1);

  const report = [
    ...timings.map(([step, ms]) => `${step}: ${(ms / 1000).toFixed(1)}s`),
    `total: ${(timings.reduce((sum, [, ms]) => sum + ms, 0) / 1000).toFixed(1)}s`,
    `kernel runs: ${after.generation.runs}, workers started: ${after.generation.workers_started}, ` +
      `crashes recovered: ${after.generation.worker_crashes} ` +
      `(last: ${after.generation.last_crash ?? 'none'})`,
  ].join('\n');
  testInfo.annotations.push({ type: 'timings', description: report });
  // the point of the run: the owner reads these in the terminal
  console.warn(`\n--- live smoke timings ---\n${report}\n`);
});
