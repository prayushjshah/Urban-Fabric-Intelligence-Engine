/**
 * Design tokens — single source for colour, type, spacing, radii and motion.
 *
 * The CSS custom properties in `tokens.css` mirror these values (a unit test keeps them in sync).
 * Light is the default palette; dark applies under `prefers-color-scheme: dark` unless the user
 * chose light, and under `[data-theme="dark"]` always.
 */

/**
 * UrbanLM brand palette (owner-provided). Semantic tokens below derive from these; see BRAND.md
 * for the usage rules and measured contrast ratios.
 */
export const brand = {
  citrusZest: '#FFA62B',
  seaBreeze: '#86C5FF',
  amalfiTile: '#2E5AA7',
  creamGelato: '#F8E6A0',
} as const;

export const color = {
  light: {
    bg: '#F8F6F0',
    surface: '#FFFFFF',
    surfaceSunken: '#EFEDE6',
    border: '#DEDAD0',
    borderStrong: '#B8B3A7',
    text: '#1B2330',
    textMuted: '#545D6B',
    // Primary: Amalfi Tile (white text 6.7:1).
    accent: brand.amalfiTile,
    accentHover: '#254B8F',
    accentPressed: '#1D3D76',
    accentText: '#FFFFFF',
    // Sea Breeze tint for selected/secondary fills.
    accentSoft: '#E4EEFB',
    focus: brand.amalfiTile,
    // Citrus Zest: accent fill only, always with dark text; never text on white, never status.
    highlight: brand.citrusZest,
    highlightText: '#1B2330',
    highlightSoft: brand.creamGelato,
    danger: '#B42318',
    dangerSoft: '#FCE9E7',
    warning: '#8A5A00',
    warningSoft: '#FBF1DC',
    success: '#2F6B3A',
    scene: '#ECEAE5',
    massing: '#FBFAF7',
    road: '#D4D0C8',
    openSpace: '#CFDCCB',
  },
  dark: {
    bg: '#12161D',
    surface: '#1A1F28',
    surfaceSunken: '#0E1117',
    border: '#2C3340',
    borderStrong: '#4A515E',
    text: '#ECEBE6',
    textMuted: '#A4ACB9',
    // Primary on dark: Sea Breeze with navy text (9.5:1).
    accent: brand.seaBreeze,
    accentHover: '#A6D5FF',
    accentPressed: '#6BB3F5',
    accentText: '#0B1A30',
    accentSoft: '#1C2A40',
    // Citrus focus ring reads clearly on the dark surfaces (8.5:1+).
    focus: brand.citrusZest,
    highlight: brand.citrusZest,
    highlightText: '#1B2330',
    highlightSoft: '#4A3A12',
    danger: '#FF8B8B',
    dangerSoft: '#3B1F22',
    warning: '#E8BF6A',
    warningSoft: '#342B18',
    success: '#8FD19A',
    scene: '#22262E',
    massing: '#D9D6CF',
    road: '#3A404A',
    openSpace: '#3E4D3F',
  },
} as const;

export type ColorToken = keyof typeof color.light;

export const font = {
  sans: 'system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif',
  mono: 'ui-monospace, "SF Mono", "Cascadia Mono", Consolas, monospace',
} as const;

/** Restrained type scale (rem). */
export const text = {
  xs: '0.75rem',
  sm: '0.875rem',
  md: '1rem',
  lg: '1.125rem',
  xl: '1.375rem',
  xxl: '1.75rem',
  display: '2.25rem',
} as const;

export const weight = { regular: '400', medium: '500', semibold: '600' } as const;

/** 4 px base spacing scale. */
export const space = {
  1: '0.25rem',
  2: '0.5rem',
  3: '0.75rem',
  4: '1rem',
  5: '1.5rem',
  6: '2rem',
  7: '3rem',
  8: '4rem',
} as const;

export const radius = { sm: '6px', md: '10px', lg: '16px', pill: '999px' } as const;

/** Motion never exceeds 200 ms (ui-disclosure.md). Reduced motion collapses all to 0 ms. */
export const motion = {
  fast: '120ms',
  base: '180ms',
  max: '200ms',
  easing: 'cubic-bezier(0.2, 0, 0, 1)',
} as const;

export const MAX_MOTION_MS = 200;

export const shadow = {
  sm: '0 1px 2px rgba(20, 22, 24, 0.06)',
  md: '0 4px 16px rgba(20, 22, 24, 0.08)',
  lg: '0 12px 40px rgba(20, 22, 24, 0.14)',
} as const;

const kebab = (s: string) => s.replace(/[A-Z]/g, (m) => `-${m.toLowerCase()}`);

/** Flattened CSS variable map for one theme, e.g. `{ '--color-bg': '#F6F5F2', ... }`. */
export function cssVariables(theme: 'light' | 'dark' = 'light'): Record<string, string> {
  const vars: Record<string, string> = {};
  for (const [k, v] of Object.entries(color[theme])) vars[`--color-${kebab(k)}`] = v;
  if (theme === 'dark') return vars;
  vars['--font-sans'] = font.sans;
  vars['--font-mono'] = font.mono;
  for (const [k, v] of Object.entries(text)) vars[`--text-${k}`] = v;
  for (const [k, v] of Object.entries(weight)) vars[`--weight-${k}`] = v;
  for (const [k, v] of Object.entries(space)) vars[`--space-${k}`] = v;
  for (const [k, v] of Object.entries(radius)) vars[`--radius-${k}`] = v;
  for (const [k, v] of Object.entries(shadow)) vars[`--shadow-${k}`] = v;
  vars['--motion-fast'] = motion.fast;
  vars['--motion-base'] = motion.base;
  vars['--motion-easing'] = motion.easing;
  return vars;
}

/** Read a resolved colour for non-CSS consumers (the 3D viewer). */
export function resolvedTheme(): 'light' | 'dark' {
  if (typeof document === 'undefined') return 'light';
  const explicit = document.documentElement.dataset.theme;
  if (explicit === 'light' || explicit === 'dark') return explicit;
  return typeof window !== 'undefined' &&
    window.matchMedia?.('(prefers-color-scheme: dark)').matches
    ? 'dark'
    : 'light';
}
