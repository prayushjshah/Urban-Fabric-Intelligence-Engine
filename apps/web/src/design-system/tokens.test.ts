import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { brand, color, cssVariables, MAX_MOTION_MS, motion, type ColorToken } from './tokens';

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
    for (const theme of [color.light, color.dark]) {
      expect(ratio(theme.text, theme.bg)).toBeGreaterThanOrEqual(4.5);
      expect(ratio(theme.textMuted, theme.bg)).toBeGreaterThanOrEqual(4.5);
      expect(ratio(theme.textMuted, theme.surfaceSunken)).toBeGreaterThanOrEqual(4.5);
      expect(ratio(theme.accentText, theme.accent)).toBeGreaterThanOrEqual(4.5);
    }
  });

  // The pairs documented in BRAND.md. Text pairs need 4.5:1; focus rings need 3:1 (WCAG 1.4.11).
  const TEXT_PAIRS: [ColorToken, ColorToken][] = [
    ['text', 'surface'],
    ['textMuted', 'surface'],
    ['accentText', 'accentHover'],
    ['accentText', 'accentPressed'],
    ['accent', 'bg'],
    ['accent', 'surface'],
    ['accent', 'accentSoft'],
    // Selected segment / option card label on the Sea Breeze tint.
    ['text', 'accentSoft'],
    ['highlightText', 'highlight'],
    ['text', 'highlightSoft'],
    ['danger', 'surface'],
    ['danger', 'dangerSoft'],
    ['warning', 'surface'],
    ['warning', 'warningSoft'],
    ['success', 'surface'],
  ];

  it.each(['light', 'dark'] as const)('%s theme meets AA for every brand pairing', (name) => {
    const theme = color[name];
    for (const [fg, bg] of TEXT_PAIRS) {
      expect(ratio(theme[fg], theme[bg]), `${fg} on ${bg}`).toBeGreaterThanOrEqual(4.5);
    }
    for (const bg of ['bg', 'surface', 'surfaceSunken'] as const) {
      expect(ratio(theme.focus, theme[bg]), `focus on ${bg}`).toBeGreaterThanOrEqual(3);
    }
  });

  // Selected-state indicators are non-text UI: 3:1 against what surrounds them (WCAG 1.4.11).
  // The primary hairline of a selected segment sits on the sunken track or a surface; the tick
  // of a selected option card is accentText on the primary fill.
  const SELECTION_PAIRS: [ColorToken, ColorToken][] = [
    ['accent', 'surfaceSunken'],
    ['accent', 'surface'],
    ['accent', 'accentSoft'],
    ['accentText', 'accent'],
  ];

  it.each(['light', 'dark'] as const)('%s theme selection indicators reach 3:1', (name) => {
    const theme = color[name];
    for (const [fg, bg] of SELECTION_PAIRS) {
      expect(ratio(theme[fg], theme[bg]), `${fg} on ${bg}`).toBeGreaterThanOrEqual(3);
    }
  });

  it('draws on the always-light basemap with the light primary in both themes', () => {
    // A typical light basemap land tone; the site outline must read on it even in dark mode.
    const basemapLand = '#F2EFE9';
    expect(ratio(color.light.accent, basemapLand)).toBeGreaterThanOrEqual(3);
    expect(ratio(color.dark.accent, basemapLand)).toBeLessThan(3);
  });

  it('uses the owner palette for primary, accent and warm tint', () => {
    expect(color.light.accent).toBe(brand.amalfiTile);
    expect(color.dark.accent).toBe(brand.seaBreeze);
    expect(color.light.highlight).toBe(brand.citrusZest);
    expect(color.light.highlightSoft).toBe(brand.creamGelato);
    // Citrus is never legible as text on white, nor white on citrus — the tokens must not pair them.
    expect(ratio(brand.citrusZest, '#FFFFFF')).toBeLessThan(3);
  });

  it('keeps danger clearly distinct from the citrus accent', () => {
    for (const theme of [color.light, color.dark]) {
      expect(theme.danger).not.toBe(theme.highlight);
      // Hue gap of at least 25° so "breaks N rules" never reads as brand orange.
      expect(Math.abs(hue(theme.danger) - hue(theme.highlight))).toBeGreaterThanOrEqual(25);
    }
  });
});

function channel(hex: string, i: number) {
  return parseInt(hex.slice(1 + i * 2, 3 + i * 2), 16) / 255;
}

function lum(hex: string) {
  const [r, g, b] = [0, 1, 2].map((i) => {
    const c = channel(hex, i);
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  }) as [number, number, number];
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function ratio(a: string, b: string) {
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x) as [number, number];
  return (hi + 0.05) / (lo + 0.05);
}

function hue(hex: string) {
  const [r, g, b] = [0, 1, 2].map((i) => channel(hex, i)) as [number, number, number];
  const max = Math.max(r, g, b);
  const d = max - Math.min(r, g, b);
  if (d === 0) return 0;
  const h = max === r ? ((g - b) / d) % 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return (h * 60 + 360) % 360;
}
