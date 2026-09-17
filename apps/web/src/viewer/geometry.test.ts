import { describe, expect, it } from 'vitest';
import { fixtures } from '@/api/fixtures';
import { describeVariant, originOf, ribbon, signedArea, toLocalRing } from './geometry';

describe('viewer geometry', () => {
  const variant = fixtures.variants()[0]!;
  const site = fixtures.site.confirmed();

  it('centres the local frame on the site boundary', () => {
    const origin = originOf(variant, site.boundary);
    expect(origin).toEqual({ x: 373200, y: 2046150 });
  });

  it('translates rings to local metres and drops the closing vertex', () => {
    const ring = toLocalRing(
      [
        [373000, 2046000],
        [373010, 2046000],
        [373010, 2046010],
        [373000, 2046000],
      ],
      { x: 373000, y: 2046000 },
    );
    expect(ring).toEqual([
      [0, 0],
      [10, 0],
      [10, 10],
    ]);
    expect(signedArea(ring)).toBe(50);
  });

  it('builds a ribbon of the requested width', () => {
    const tris = ribbon(
      [
        [0, 0],
        [100, 0],
      ],
      10,
      { x: 0, y: 0 },
    );
    expect(tris).toHaveLength(12);
    const ys = tris.filter((_, i) => i % 2 === 1);
    expect(Math.max(...ys) - Math.min(...ys)).toBe(10);
  });

  it('describes the model in plain language', () => {
    expect(describeVariant(variant)).toMatch(/^12 blocks with 44 buildings from \d+ to \d+ floors/);
  });
});
