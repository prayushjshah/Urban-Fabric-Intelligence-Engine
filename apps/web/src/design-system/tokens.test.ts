import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { color, cssVariables, MAX_MOTION_MS, motion } from './tokens';

// Vitest runs from apps/web.
// Compared case- and quote-insensitively (Prettier normalises hex case and quotes).
const normalise = (v: string) => v.toLowerCase().replace(/'/g, '"');
const css = normalise(readFileSync(resolve(process.cwd(), 'src/design-system/tokens.css'), 'utf8'));

const block = (selector: string) => {
  const start = css.indexOf(selector);
  const open = css.indexOf('{', start);
  return css.slice(open, css.indexOf('}', open));
};

describe('design tokens', () => {
  it('tokens.css mirrors every light token', () => {
    const root = block(':root {');
    for (const [name, value] of Object.entries(cssVariables('light'))) {
      expect(root, name).toContain(normalise(`${name}: ${value};`));
    }
  });

  it('tokens.css mirrors every dark colour for both the media query and data-theme', () => {
    const media = block(':root:not([data-theme="light"])');
    const explicit = block(':root[data-theme="dark"]');
    for (const [name, value] of Object.entries(cssVariables('dark'))) {
      expect(media, name).toContain(normalise(`${name}: ${value};`));
      expect(explicit, name).toContain(normalise(`${name}: ${value};`));
    }
  });

  it('light and dark palettes define the same tokens', () => {
    expect(Object.keys(color.dark).sort()).toEqual(Object.keys(color.light).sort());
  });

  it('keeps motion within 200 ms and honours reduced motion', () => {
    for (const d of [motion.fast, motion.base, motion.max]) {
      expect(parseInt(d, 10)).toBeLessThanOrEqual(MAX_MOTION_MS);
    }
    expect(css).toContain('@media (prefers-reduced-motion: reduce)');
  });

  it('meets AA contrast for body text and the primary button', () => {
    const lum = (hex: string) => {
      const [r, g, b] = [1, 3, 5].map((i) => {
        const c = parseInt(hex.slice(i, i + 2), 16) / 255;
        return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
      }) as [number, number, number];
      return 0.2126 * r + 0.7152 * g + 0.0722 * b;
    };
    const ratio = (a: string, b: string) => {
      const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x) as [number, number];
      return (hi + 0.05) / (lo + 0.05);
    };
    for (const theme of [color.light, color.dark]) {
      expect(ratio(theme.text, theme.bg)).toBeGreaterThanOrEqual(4.5);
      expect(ratio(theme.textMuted, theme.bg)).toBeGreaterThanOrEqual(4.5);
      expect(ratio(theme.textMuted, theme.surfaceSunken)).toBeGreaterThanOrEqual(4.5);
      expect(ratio(theme.accentText, theme.accent)).toBeGreaterThanOrEqual(4.5);
    }
  });
});
