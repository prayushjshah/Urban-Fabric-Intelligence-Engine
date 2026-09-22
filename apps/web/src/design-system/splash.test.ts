import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { color } from './tokens';

// Vitest runs from apps/web.
const html = readFileSync(resolve(process.cwd(), 'index.html'), 'utf8').toLowerCase();
const monogram = readFileSync(
  resolve(process.cwd(), 'src/assets/brand/ulm-monogram-solid.svg'),
  'utf8',
).toLowerCase();

describe('first-load splash (index.html)', () => {
  it('falls back to the token colours before the stylesheet loads, in light and dark', () => {
    for (const theme of ['light', 'dark'] as const) {
      expect(html).toContain(`var(--color-bg, ${color[theme].bg.toLowerCase()})`);
      expect(html).toContain(`var(--color-text, ${color[theme].text.toLowerCase()})`);
    }
  });

  it('shows the traced ULM monogram in the text colour, and "Pingala" as the product', () => {
    const d = /\sd="([^"]+)"/.exec(monogram)?.[1];
    expect(d).toBeTruthy();
    expect(html).toContain(`d="${d}"`);
    expect(html).toContain('fill: currentcolor');
    expect(html).toContain('<p class="boot__name" aria-hidden="true">pingala</p>');
    expect(html).not.toContain('>urbanlm<');
  });
});
