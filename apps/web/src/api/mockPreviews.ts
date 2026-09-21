import type { DesignVariant, PreviewBuilding, PreviewMetrics, Polygon } from '@pingala/schema';

/**
 * Massing previews for the mock API (RFC-0018), synthesised from a variant's buildings the way the
 * schema fixture `DesignVariant/valid/with-massing-previews.json` was made: "Max height" doubles
 * the floors on plates scaled by 1/√2 about their centroid; "Max footprint" takes one floor off
 * (at least one) and grows the plate so plate area × floors is kept. Podiums stay as they are.
 * The built-up area is conserved, so FSI and built area are the design's in all three.
 */

type Building = DesignVariant['buildings'][number];

const round3 = (x: number) => Math.round(x * 1000) / 1000;
const round1 = (x: number) => Math.round(x * 10) / 10;

function ringArea(ring: readonly (readonly number[])[]): number {
  let sum = 0;
  for (let i = 0; i < ring.length - 1; i++) {
    const [x1 = 0, y1 = 0] = ring[i] ?? [];
    const [x2 = 0, y2 = 0] = ring[i + 1] ?? [];
    sum += x1 * y2 - x2 * y1;
  }
  return Math.abs(sum) / 2;
}

function scalePolygon(polygon: Polygon, factor: number): Polygon {
  const outer = polygon.coordinates[0] ?? [];
  const pts = outer.slice(0, -1);
  const cx = pts.reduce((s, p) => s + (p[0] ?? 0), 0) / Math.max(1, pts.length);
  const cy = pts.reduce((s, p) => s + (p[1] ?? 0), 0) / Math.max(1, pts.length);
  return {
    type: 'Polygon',
    coordinates: polygon.coordinates.map((ring) =>
      ring.map((p) => [
        round3(cx + ((p[0] ?? 0) - cx) * factor),
        round3(cy + ((p[1] ?? 0) - cy) * factor),
      ]),
    ) as Polygon['coordinates'],
  };
}

/** The same building with `floors` floors above its base (storey height kept). */
function withFloors(b: Building, floors: number, plateScale: number): PreviewBuilding {
  const base = Math.min(Math.max(0, b.base_m ?? 0), b.height_m);
  const storey = b.floors > 0 ? (b.height_m - base) / b.floors : 3.2;
  return {
    id: b.id,
    parcel_id: b.parcel_id,
    footprint: scalePolygon(b.footprint, plateScale),
    height_m: round1(base + storey * floors),
    floors,
    ...(b.base_m !== undefined ? { base_m: b.base_m } : {}),
    ...(b.structure !== undefined ? { structure: b.structure } : {}),
  };
}

function asIs(b: Building): PreviewBuilding {
  return withFloors(b, b.floors, 1);
}

function metricsOf(
  buildings: readonly Pick<PreviewBuilding, 'footprint' | 'height_m' | 'floors' | 'structure'>[],
  variant: DesignVariant,
): PreviewMetrics {
  const fsi = variant.metrics.fsi_achieved;
  const built = variant.metrics.built_area_m2;
  const siteArea = fsi > 0 ? built / fsi : 1;
  const plates = buildings.reduce((s, b) => s + ringArea(b.footprint.coordinates[0] ?? []), 0);
  const towers = buildings.filter((b) => b.structure !== 'podium');
  const floors = towers.map((b) => b.floors);
  const heights = towers.map((b) => b.height_m).sort((a, b) => a - b);
  const [lowest] = heights;
  const highest = heights.at(-1);
  const median = heights[Math.floor(heights.length / 2)];
  return {
    fsi,
    built_area_m2: built,
    goal_built_area_m2: built,
    shortfall_m2: 0,
    buildings: towers.length,
    coverage: round3(Math.min(1, plates / siteArea)),
    spacing_violations: 0,
    ...(lowest !== undefined && highest !== undefined && median !== undefined
      ? {
          height_min_m: lowest,
          height_max_m: highest,
          height_median_m: median,
          floors_min: Math.min(...floors),
          floors_max: Math.max(...floors),
        }
      : {}),
  };
}

export function mockPreviews(variant: DesignVariant): NonNullable<DesignVariant['previews']> {
  const maxHeight = variant.buildings.map((b) =>
    b.structure === 'podium' ? asIs(b) : withFloors(b, b.floors * 2, 1 / Math.SQRT2),
  );
  const maxFootprint = variant.buildings.map((b) => {
    if (b.structure === 'podium') return asIs(b);
    const floors = Math.max(1, b.floors - 1);
    return withFloors(b, floors, Math.sqrt(b.floors / floors));
  });
  return {
    as_designed: metricsOf(variant.buildings.map(asIs), variant),
    max_height: { metrics: metricsOf(maxHeight, variant), buildings: maxHeight },
    max_footprint: { metrics: metricsOf(maxFootprint, variant), buildings: maxFootprint },
  };
}
