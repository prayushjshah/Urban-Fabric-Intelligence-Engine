/**
 * Design tokens — single source for colour, type, spacing, radii and motion.
 *
 * The CSS custom properties in `tokens.css` mirror these values (a unit test keeps them in sync).
 * Light is the default palette; dark applies under `prefers-color-scheme: dark` unless the user
 * chose light, and under `[data-theme="dark"]` always.
 */

export const color = {
  light: {
    bg: '#F6F5F2',
    surface: '#FFFFFF',
    surfaceSunken: '#EFEDE8',
    border: '#DEDBD4',
    borderStrong: '#B9B5AC',
    text: '#1E2124',
    textMuted: '#5B6066',
    accent: '#2F5D50',
    accentHover: '#244A40',
    accentText: '#FFFFFF',
    accentSoft: '#E3ECE8',
    focus: '#1F6FEB',
    danger: '#A3342B',
    dangerSoft: '#F7E7E5',
    warning: '#8A5A00',
    warningSoft: '#FBF1DC',
    success: '#2F6B3A',
    scene: '#ECEAE5',
    massing: '#FBFAF7',
    road: '#D4D0C8',
    openSpace: '#CFDCCB',
  },
  dark: {
    bg: '#15171A',
    surface: '#1D2024',
    surfaceSunken: '#111315',
    border: '#30343A',
    borderStrong: '#4A4F57',
    text: '#ECEBE8',
    textMuted: '#A3A8AE',
    accent: '#8CC7B3',
    accentHover: '#A6D6C5',
    accentText: '#0F1F1A',
    accentSoft: '#23332E',
    focus: '#79B0FF',
    danger: '#F0968C',
    dangerSoft: '#3A2220',
    warning: '#E8BF6A',
    warningSoft: '#342B18',
    success: '#8FD19A',
    scene: '#24272B',
    massing: '#D9D6CF',
    road: '#3A3E44',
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
