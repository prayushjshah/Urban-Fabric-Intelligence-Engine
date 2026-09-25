import type { PrecedentMatch, PrecedentPlace } from '@/api';

/** Plain names for CitySample regions. */
const REGION_LABELS: Record<string, string> = {
  europe: 'Europe',
  south_asia: 'South Asia',
  east_asia: 'East Asia',
  southeast_asia: 'Southeast Asia',
  west_asia: 'West Asia',
  central_asia: 'Central Asia',
  africa: 'Africa',
  north_america: 'North America',
  latin_america: 'Latin America',
  oceania: 'Oceania',
};

export function regionLabel(region: string): string {
  return REGION_LABELS[region] ?? region.replace(/_/g, ' ').replace(/^\w/, (c) => c.toUpperCase());
}

/** "perimeter-block" -> "Perimeter block". */
export function tagLabel(tag: string): string {
  const words = tag.replace(/[-_]/g, ' ');
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export interface FilterOption {
  value: string;
  label: string;
  count: number;
}

/** Regions present in the library, largest first. */
export function regionOptions(places: PrecedentPlace[]): FilterOption[] {
  const counts = new Map<string, number>();
  for (const p of places) counts.set(p.region, (counts.get(p.region) ?? 0) + 1);
  return [...counts]
    .map(([value, count]) => ({ value, label: regionLabel(value), count }))
    .sort((a, b) => b.count - a.count || a.label.localeCompare(b.label));
}

/** Form types (style tags) shared by at least two places, most common first, at most `limit`. */
export function formOptions(places: PrecedentPlace[], limit = 12): FilterOption[] {
  const counts = new Map<string, number>();
  for (const p of places) for (const t of p.style_tags) counts.set(t, (counts.get(t) ?? 0) + 1);
  const shared = [...counts].filter(([, n]) => n >= 2);
  const pool = shared.length ? shared : [...counts];
  return pool
    .map(([value, count]) => ({ value, label: tagLabel(value), count }))
    .sort((a, b) => b.count - a.count || a.label.localeCompare(b.label))
    .slice(0, limit);
}

export function filterPlaces(
  places: PrecedentPlace[],
  region: string,
  form: string,
): PrecedentPlace[] {
  return places.filter(
    (p) => (!region || p.region === region) && (!form || p.style_tags.includes(form)),
  );
}

/** The one line people read about where the data comes from (no source or licence badges). */
export function statusNote(place: Pick<PrecedentPlace, 'data_status' | 'measured'>): string {
  if (!place.measured) return 'Not measured yet — a written description only.';
  // The owner's attestation of 2026-09-25 records the collected datasets as validated for use.
  // Neither line claims a per-item review that did not happen in our own review workflow.
  return place.data_status === 'validated'
    ? 'Validated data — its source and date are on request.'
    : 'Validated for use, not through our two-person review — source and date on request.';
}

export function statusWord(place: Pick<PrecedentPlace, 'data_status'>): string {
  return place.data_status === 'validated' ? 'Validated' : 'Provisional';
}

/** Matches worth showing: close to the best one (the library always returns a ranked list). */
export function relevantMatches(matches: PrecedentMatch[], limit = 12): PrecedentMatch[] {
  const top = matches[0]?.similarity ?? 0;
  if (top <= 0) return [];
  return matches.filter((m) => m.similarity >= top * 0.6).slice(0, limit);
}
