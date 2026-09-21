import { describe, expect, it } from 'vitest';
import { resolveCoverage } from '@/api/mockCoverage';
import { areaM2, checkRing, perimeterM, selfIntersects, toPolygon, type LngLat } from './geo';

/** A w x h metre rectangle at (lon, lat), counter-clockwise. */
function rect(lon: number, lat: number, w: number, h: number): LngLat[] {
  const dlon = w / (111_320 * Math.cos((lat * Math.PI) / 180));
  const dlat = h / 110_574;
  return [
    [lon, lat],
    [lon + dlon, lat],
    [lon + dlon, lat + dlat],
    [lon, lat + dlat],
  ];
}

describe('site picker geometry', () => {
  it('measures area and perimeter of a drawn site', () => {
    const ring = rect(73.8554, 18.5196, 300, 200);
    expect(areaM2(ring) / 10_000).toBeCloseTo(6, 1);
    expect(perimeterM(ring)).toBeCloseTo(1000, -1);
  });

  it('finds self-intersections (bow tie) but not a plain rectangle', () => {
    const [a, b, c, d] = rect(-0.12, 51.53, 300, 200) as [LngLat, LngLat, LngLat, LngLat];
    expect(selfIntersects([a, b, c, d])).toBe(false);
    expect(selfIntersects([a, c, b, d])).toBe(true);
    expect(checkRing([a, c, b, d]).problem).toMatch(/crosses itself/);
  });

  it('checks the size range with a plain message', () => {
    expect(checkRing(rect(72.8, 19.1, 50, 50))).toMatchObject({ ok: false });
    expect(checkRing(rect(72.8, 19.1, 50, 50)).problem).toMatch(/smaller than 0.5 ha/);
    expect(checkRing(rect(72.8, 19.1, 1000, 1000)).problem).toMatch(/larger than 50 ha/);
    expect(checkRing(rect(72.8, 19.1, 300, 200)).ok).toBe(true);
    expect(checkRing(rect(72.8, 19.1, 300, 200).slice(0, 2)).problem).toMatch(/three corners/);
  });

  it('closes the polygon counter-clockwise in WGS84', () => {
    const ring = rect(72.8, 19.1, 300, 200).reverse();
    const polygon = toPolygon(ring);
    const coords = polygon.coordinates[0]!;
    expect(coords).toHaveLength(5);
    expect(coords[0]).toEqual(coords[4]);
    // Counter-clockwise: positive shoelace sum.
    let twice = 0;
    for (let i = 0; i < 4; i++) {
      twice += coords[i]![0]! * coords[i + 1]![1]! - coords[i + 1]![0]! * coords[i]![1]!;
    }
    expect(twice).toBeGreaterThan(0);
  });
});

describe('mock statutory coverage (mirror of the site service)', () => {
  it.each([
    [72.8479, 19.1136, 'dcpr', null],
    [72.5714, 23.0225, 'none', 'gdcr'],
    [73.8567, 18.5204, 'none', 'udcpr'],
    [-0.1276, 51.5072, 'none', null],
  ])('(%f, %f) -> %s, planned %s', (lon, lat, pack, planned) => {
    const resolved = resolveCoverage(lon, lat);
    expect(resolved.code_pack).toBe(pack);
    expect(resolved.covered).toBe(pack !== 'none');
    expect(resolved.planned?.code_pack ?? null).toBe(planned);
  });
});
