import { describe, expect, it } from 'vitest';
import type { PrecedentMatch, PrecedentPlace } from '@/api';
import { mockLibrary } from '@/api/mockLibrary';
import { referencesStore } from '@/journey/references';
import { pathData } from './plan';
import {
  filterPlaces,
  formOptions,
  regionLabel,
  regionOptions,
  relevantMatches,
  statusNote,
  tagLabel,
} from './places';

const places: PrecedentPlace[] = mockLibrary.places();

describe('Explore cities helpers', () => {
  it('names regions and form types in plain words', () => {
    expect(regionLabel('south_asia')).toBe('South Asia');
    expect(regionLabel('arctic_rim')).toBe('Arctic rim');
    expect(tagLabel('perimeter-block')).toBe('Perimeter block');
  });

  it('offers only regions and shared form types that exist, largest first', () => {
    const regions = regionOptions(places);
    expect(regions[0]).toEqual({ value: 'europe', label: 'Europe', count: 3 });
    expect(regions.reduce((n, r) => n + r.count, 0)).toBe(places.length);
    const forms = formOptions(places);
    expect(forms[0]?.value).toBe('grid');
    expect(forms.every((f) => f.count >= 2)).toBe(true);
    expect(forms.length).toBeLessThanOrEqual(12);
  });

  it('filters by region and form together', () => {
    const grid = filterPlaces(places, 'europe', 'grid');
    expect(grid.map((p) => p.key)).toEqual(['barcelona-eixample']);
    expect(filterPlaces(places, '', '')).toHaveLength(places.length);
  });

  it('says where the data stands without claiming a review that did not happen', () => {
    expect(statusNote({ data_status: 'provisional', measured: true })).toBe(
      'Validated for use, not through our two-person review — source and date on request.',
    );
    expect(statusNote({ data_status: 'validated', measured: true })).toBe(
      'Validated data — its source and date are on request.',
    );
    for (const status of ['validated', 'provisional'] as const) {
      expect(statusNote({ data_status: status, measured: true })).not.toMatch(/professional/);
    }
    expect(statusNote({ data_status: 'provisional', measured: false })).toMatch(/Not measured/);
  });

  it('keeps only matches close to the best one', () => {
    const m = (id: string, similarity: number) => ({ sample_id: id, similarity }) as PrecedentMatch;
    expect(
      relevantMatches([m('a', 0.9), m('b', 0.6), m('c', 0.35)]).map((x) => x.sample_id),
    ).toEqual(['a', 'b']);
    expect(relevantMatches([m('a', 0)])).toEqual([]);
    expect(relevantMatches([])).toEqual([]);
  });

  it('draws plan paths north up', () => {
    expect(
      pathData(
        [
          [
            [0, 0],
            [10, 0],
          ],
        ],
        100,
        false,
      ),
    ).toBe('M0 100L10 100');
    expect(pathData([[[0, 0]]], 100, true)).toBe('');
  });
});

describe('mock precedent library', () => {
  it('ranks text matches first and honours filters', () => {
    const hits = mockLibrary.search('kyoto', 20);
    expect(hits[0]?.name).toBe('Kyoto — Machiya district');
    expect(hits[0]?.components?.text).toBe(1);
    expect(
      mockLibrary.search('', 20, { filters: { style: 'courtyard' } }).map((m) => m.key),
    ).toEqual(['marrakech-medina', 'ahmedabad-kalupur-pols']);
    const withMetrics = mockLibrary.search('grid', 2, { include: ['metrics'] });
    expect(withMetrics.every((m) => m.metrics && m.metrics.length > 0)).toBe(true);
  });

  it('labels provisional places in match names but not in the display name', () => {
    const siena = places.find((p) => p.key === 'siena');
    expect(siena?.name).toBe('Siena — Terzo di Città (provisional data)');
    expect(siena?.display_name).toBe('Siena — Terzo di Città');
  });

  it('returns a detail with metrics and a plan preview', () => {
    const detail = mockLibrary.detail(places[0]!.sample_id);
    expect(detail?.match.metrics?.length).toBeGreaterThan(0);
    expect(detail?.preview?.buildings.length).toBeGreaterThan(0);
    expect(mockLibrary.detail('nope')).toBeUndefined();
  });
});

describe('brief references', () => {
  it('adds each place once per project and removes it', () => {
    const { add, remove } = referencesStore.getState();
    add('p1', { sample_id: 's1', name: 'One' });
    add('p1', { sample_id: 's1', name: 'One' });
    add('p2', { sample_id: 's2', name: 'Two' });
    expect(referencesStore.getState().byProject.p1).toEqual([{ sample_id: 's1', name: 'One' }]);
    remove('p1', 's1');
    expect(referencesStore.getState().byProject.p1).toEqual([]);
    expect(referencesStore.getState().byProject.p2).toHaveLength(1);
  });
});
