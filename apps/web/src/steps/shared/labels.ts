import type { DesignIntent, DesignVariant } from '@pingala/schema';
import type { SegmentOption } from '@/design-system/components';
import type { Units } from '@/state/preferences';
import { PREVIEW_KEYS, previewMetrics, type PreviewKey } from '@/viewer/previews';

export type Density = 'low' | 'medium' | 'high';
export type Height = 'low' | 'mid' | 'high';
export type StreetCharacter = 'intimate' | 'balanced' | 'generous';

export const DENSITY_OPTIONS: readonly SegmentOption<Density>[] = [
  { value: 'low', label: 'Low' },
  { value: 'medium', label: 'Medium' },
  { value: 'high', label: 'High' },
];

export const HEIGHT_OPTIONS: readonly SegmentOption<Height>[] = [
  { value: 'low', label: 'Low-rise' },
  { value: 'mid', label: 'Mid-rise' },
  { value: 'high', label: 'High-rise' },
];

export const STREET_OPTIONS: readonly SegmentOption<StreetCharacter>[] = [
  { value: 'intimate', label: 'Intimate' },
  { value: 'balanced', label: 'Balanced' },
  { value: 'generous', label: 'Generous' },
];

export function headlineOf(intent: DesignIntent) {
  return {
    density: (intent.headline.density.value ?? 'medium') as Density,
    height: (intent.headline.height.value ?? 'mid') as Height,
    street: (intent.headline.street_character.value ?? 'balanced') as StreetCharacter,
  };
}

const labelFor = <T extends string>(options: readonly SegmentOption<T>[], value: T) =>
  options.find((o) => o.value === value)?.label ?? value;

/** "Medium density · Mid-rise · Intimate streets" */
export function headlineSentence(intent: DesignIntent): string {
  const h = headlineOf(intent);
  return `${labelFor(DENSITY_OPTIONS, h.density)} density · ${labelFor(HEIGHT_OPTIONS, h.height)} · ${labelFor(
    STREET_OPTIONS,
    h.street,
  )} streets`;
}

const nf1 = new Intl.NumberFormat('en', { maximumFractionDigits: 1 });
const nf0 = new Intl.NumberFormat('en', { maximumFractionDigits: 0 });

export function formatArea(m2: number, units: Units): string {
  if (units === 'imperial') {
    const sqft = m2 * 10.7639;
    return sqft >= 1_000_000
      ? `${nf1.format(sqft / 1_000_000)}M sq ft`
      : `${nf0.format(sqft)} sq ft`;
  }
  return m2 >= 100_000
    ? `${nf1.format(m2 / 10_000)} ha`
    : `${nf0.format(Math.round(m2 / 100) * 100)} m²`;
}

export function formatSiteArea(ha: number, units: Units): string {
  return units === 'imperial' ? `${nf1.format(ha * 2.47105)} acres` : `${nf1.format(ha)} ha`;
}

export function summaryNumbers(variant: DesignVariant, units: Units) {
  return [
    { label: 'Built intensity', value: `FSI ${nf1.format(variant.metrics.fsi_achieved)}` },
    { label: 'Built area', value: formatArea(variant.metrics.built_area_m2, units) },
    { label: 'Open space', value: `${nf0.format(variant.metrics.open_space_ratio * 100)}%` },
  ];
}

export const PREVIEW_OPTIONS: readonly SegmentOption<PreviewKey>[] = [
  { value: 'as_designed', label: 'As designed' },
  { value: 'max_height', label: 'Max height' },
  { value: 'max_footprint', label: 'Max footprint' },
];

/** Built areas within this share of each other read as the same (rounding in the kernel). */
const SAME_AREA = 0.005;

/**
 * One quiet line under the massing preview (RFC-0019): heights and coverage of the chosen
 * preview, e.g. "3–12 floors · 26% coverage", with "· 41,400 m² not placed (height caps)" when a
 * height cap keeps part of the goal off the site. When all three previews have the same built area
 * and the same floors, every plot is already at its cap: one line says so instead.
 */
export function previewCaption(variant: DesignVariant, key: PreviewKey, units: Units): string {
  const m = previewMetrics(variant, key);
  if (!m) return '';
  const all = PREVIEW_KEYS.map((k) => previewMetrics(variant, k));
  const same = all.every(
    (o) =>
      o !== undefined &&
      Math.abs(o.built_area_m2 - m.built_area_m2) <= SAME_AREA * Math.max(1, m.built_area_m2) &&
      o.floors_min === m.floors_min &&
      o.floors_max === m.floors_max,
  );
  if (same) return 'Same in all three: every plot is at its height cap';
  const parts: string[] = [];
  if (m.floors_min !== undefined && m.floors_max !== undefined) {
    parts.push(
      m.floors_min === m.floors_max
        ? `${m.floors_max} floor${m.floors_max === 1 ? '' : 's'}`
        : `${m.floors_min}–${m.floors_max} floors`,
    );
  }
  parts.push(`${nf0.format(m.coverage * 100)}% coverage`);
  if (m.shortfall_m2 > 0) {
    parts.push(`${formatArea(m.shortfall_m2, units)} not placed (height caps)`);
  }
  return parts.join(' · ');
}

export const CODE_PACK_NAMES: Record<string, string> = {
  dcpr: 'Mumbai code (DCPR 2034)',
  udcpr: 'Maharashtra code (UDCPR)',
  gdcr: 'Gujarat code (GDCR)',
  generic: 'No local code applied',
};
