import { describe, expect, it } from 'vitest';
import { fixtures } from '@/api/fixtures';
import {
  describeVariant,
  originOf,
  ribbon,
  signedArea,
  toLocalRing,
  verticalExtent,
} from './geometry';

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

  describe('towers on parking podiums (RFC-0007)', () => {
    const podiumVariant = fixtures.podiumVariant();
    const podium = podiumVariant.buildings.find((b) => b.structure === 'podium')!;
    const tower = podiumVariant.buildings.find((b) => (b.base_m ?? 0) > 0)!;

    it('extrudes a tower from the top of its podium to its height above ground', () => {
      expect(tower.base_m).toBe(podium.height_m);
      expect(verticalExtent(tower)).toEqual({
        bottom: tower.base_m,
        top: tower.height_m,
        depth: tower.height_m - tower.base_m!,
      });
    });

    it('draws the podium itself from the ground', () => {
      expect(verticalExtent({ ...podium, base_m: 3 })).toEqual({
        bottom: 0,
        top: podium.height_m,
        depth: podium.height_m,
      });
    });

    it('treats a missing base as the ground and never starts above the roof', () => {
      const plain = variant.buildings[0]!;
      expect(verticalExtent(plain)).toEqual({
        bottom: 0,
        top: plain.height_m,
        depth: plain.height_m,
      });
      expect(verticalExtent({ ...plain, height_m: 10, base_m: 14 })).toEqual({
        bottom: 10,
        top: 10,
        depth: 0,
      });
    });

    it('counts podiums apart from buildings in the text alternative', () => {
      expect(describeVariant(podiumVariant)).toMatch(
        /^12 blocks with 44 buildings from \d+ to \d+ floors \(some on 1 parking podium\)/,
      );
    });
  });
});
