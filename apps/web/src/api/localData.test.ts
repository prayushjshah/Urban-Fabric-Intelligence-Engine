import { describe, expect, it } from 'vitest';
import { isOutsideFixtureArea, mockDataStatus, type DesignerAreaStatus } from './localData';

const base = {
  projectId: 'p1',
  now: 10_000,
  collectMs: 3_000,
  seen: new Set<string>(),
  forceNotice: false,
  area: (): DesignerAreaStatus => ({ status: 'provisional', corrections: [] }),
};

describe('mock local data status', () => {
  it('says nothing before a site exists and "verified" inside the fixture area', () => {
    expect(mockDataStatus({ ...base, record: undefined }).status).toBe('none');
    const verified = mockDataStatus({
      ...base,
      record: { siteId: 's', origin: 'fixture', collectionStartedAt: 0 },
    });
    expect(verified.status).toBe('verified');
    expect(verified.layers.every((l) => l.status === 'verified')).toBe(true);
    expect(verified.notices).toEqual([]);
  });

  it('collects on demand with plain progress, then becomes provisional with a missing layer', () => {
    const record = { siteId: 's', origin: 'on_demand' as const, collectionStartedAt: 9_000 };
    const collecting = mockDataStatus({ ...base, record });
    expect(collecting.status).toBe('collecting');
    expect(collecting.collection?.label).toMatch(/^Getting /);
    expect(collecting.collection?.progress).toBeGreaterThan(0);

    const provisional = mockDataStatus({ ...base, record, now: 13_000 });
    expect(provisional.status).toBe('provisional');
    expect(provisional.layers.find((l) => l.layer === 'heights')?.status).toBe('missing');
    expect(provisional.notices).toEqual([]);
    expect(isOutsideFixtureArea('nashik-plot.geojson')).toBe(true);
    expect(isOutsideFixtureArea('site.dxf')).toBe(false);
  });

  it('notifies once when validators verify the area, listing corrections', () => {
    const record = { siteId: 's', origin: 'on_demand' as const, collectionStartedAt: 0 };
    const area = (): DesignerAreaStatus => ({
      status: 'verified',
      corrections: [{ label: 'Width of Lane 3', before: '6 m', after: '12 m' }],
    });
    const status = mockDataStatus({ ...base, record, area });
    expect(status.status).toBe('verified');
    expect(status.notices).toHaveLength(1);
    expect(status.notices[0]).toMatchObject({
      kind: 'verified_with_changes',
      changes: [{ what: 'Width of Lane 3', old: '6 m', new: '12 m' }],
    });
    const seen = new Set([status.notices[0]!.id]);
    expect(mockDataStatus({ ...base, record, area, seen }).notices).toEqual([]);

    const returned = mockDataStatus({
      ...base,
      record,
      area: () => ({ status: 'returned_to_review', corrections: [] }),
    });
    expect(returned.status).toBe('returned_to_review');
    expect(returned.notices[0]?.kind).toBe('returned_to_review');
  });
});
