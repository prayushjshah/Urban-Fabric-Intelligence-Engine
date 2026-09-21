import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createMockApi } from '@/api/mock';
import type { PrecedentMatch } from '@/api';
import { byId, feelEstimated, formatFact, headlineFacts, placeName } from './precedentFacts';

describe('precedent headline facts (UPS 1.3.0 PrecedentMatch.headline)', () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it('formats values in plain words, marking estimates', () => {
    const base = { analysis_id: 'form.block.mean_area', label: 'Typical block', estimated: false };
    expect(formatFact({ ...base, value: 2400, unit: 'm²' })).toBe('Typical block 2,400 m²');
    expect(formatFact({ ...base, label: 'Open space', value: 0.0812, unit: 'share' })).toBe(
      'Open space 8%',
    );
    expect(formatFact({ ...base, label: 'Built intensity (FSI)', value: 2.14, unit: '' })).toBe(
      'Built intensity (FSI) 2.1',
    );
    expect(
      formatFact({ ...base, label: 'Average height', value: 14, unit: 'm', estimated: true }),
    ).toBe('Average height ≈ 14 m');
  });

  it('reads the compact headline and the feel origin from mock search results', async () => {
    const api = createMockApi();
    const search = api.searchPrecedents('siena', 5);
    await vi.runAllTimersAsync();
    const matches: PrecedentMatch[] = await search;
    const siena = byId(matches)['5ADP5KHJM2XEDG2V7TFSBVKH5D'];
    expect(siena).toBeDefined();
    expect(siena?.headline.metrics.length).toBeLessThanOrEqual(4);
    for (const m of siena?.headline.metrics ?? []) {
      expect(siena?.headline.analysis_versions[m.analysis_id]).toMatch(/^\d+\.\d+\.\d+$/);
    }
    expect(headlineFacts(siena)).toContain('Typical block 2,400 m²');
    expect(feelEstimated(siena)).toBe(true);
    expect(headlineFacts(undefined)).toEqual([]);
    expect(feelEstimated(undefined)).toBe(false);
  });

  it('moves the provisional suffix off the name into a quiet label', () => {
    expect(placeName('New York — Upper West Side grid (provisional data)')).toEqual({
      name: 'New York — Upper West Side grid',
      provisional: true,
    });
    expect(placeName('Pune — Kasba Peth')).toEqual({
      name: 'Pune — Kasba Peth',
      provisional: false,
    });
    expect(placeName(undefined)).toEqual({ name: 'Unnamed place', provisional: false });
  });
});
