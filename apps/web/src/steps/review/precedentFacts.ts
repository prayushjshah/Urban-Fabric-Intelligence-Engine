import { queryOptions } from '@tanstack/react-query';
import { api, type HeadlineMetric, type PrecedentMatch } from '@/api';

/**
 * Headline facts for the chosen precedents (UPS 1.3.0 `PrecedentMatch.headline`, RFC-0004).
 * The library precomputes at most four values per place, so a single search returns them; the
 * cards show them one click away (inside the card menu), never in the default view.
 */

/** Search the library for the chosen places by name and keep the matches by sample id. */
export const precedentFactsQuery = (precedents: { sample_id: string; name?: string }[]) => {
  const names = precedents.map((p) => p.name ?? '').filter(Boolean);
  const ids = precedents.map((p) => p.sample_id);
  return queryOptions({
    queryKey: ['precedents', 'facts', ...ids],
    queryFn: async () => byId(await api.searchPrecedents(names.join(' · '), 20)),
    enabled: names.length > 0,
    staleTime: Infinity,
    retry: false,
  });
};

export function byId(matches: PrecedentMatch[]): Record<string, PrecedentMatch> {
  return Object.fromEntries(matches.map((m) => [m.sample_id, m]));
}

const whole = new Intl.NumberFormat('en', { maximumFractionDigits: 0 });
const oneDecimal = new Intl.NumberFormat('en', { maximumFractionDigits: 1 });

/** One headline value in plain words, e.g. "Typical block 2,400 m²" or "Open space ≈ 8%". */
export function formatFact(metric: HeadlineMetric): string {
  const approx = metric.estimated ? '≈ ' : '';
  let value: string;
  if (metric.unit === 'share') value = `${whole.format(metric.value * 100)}%`;
  else if (metric.unit === 'm²' || metric.unit === 'per km²')
    value = `${whole.format(metric.value)} ${metric.unit}`;
  else if (metric.unit) value = `${oneDecimal.format(metric.value)} ${metric.unit}`;
  else value = oneDecimal.format(metric.value);
  return `${metric.label} ${approx}${value}`;
}

/** The facts to show for one place (empty when the library has no measured values for it). */
export function headlineFacts(match: PrecedentMatch | undefined): string[] {
  return (match?.headline.metrics ?? []).map(formatFact);
}

/** True when the place's feel scores are placeholders (derived from tags, not perceived). */
export function feelEstimated(match: PrecedentMatch | undefined): boolean {
  return match?.vector_origins?.feel === 'synthetic-seed';
}

/** Suffix the library adds to the name of a place built from data no professional has checked. */
export const PROVISIONAL_SUFFIX = ' (provisional data)';

/**
 * A place name for display: the provisional suffix comes off the name and becomes a quiet label
 * on the card (data status never goes into prose).
 */
export function placeName(name: string | undefined): { name: string; provisional: boolean } {
  const raw = name ?? 'Unnamed place';
  return raw.endsWith(PROVISIONAL_SUFFIX)
    ? { name: raw.slice(0, -PROVISIONAL_SUFFIX.length), provisional: true }
    : { name: raw, provisional: false };
}
