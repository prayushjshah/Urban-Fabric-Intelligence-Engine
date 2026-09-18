import type { DesignVariant, MultiPolygon, Polygon, Position } from '@pingala/schema';

/**
 * Geometry helpers for the 3D viewer. Variant geometry is in projected metres (EPSG:32643);
 * the viewer works in a local frame centred on the site so floats stay precise.
 * Plan (x = east, y = north) → scene (x, up, z = -north).
 */

export interface Origin {
  x: number;
  y: number;
}

export type Ring = [number, number][];

/** Fallback point for out-of-range ring access (never hit for valid rings). */
export const ZERO: [number, number] = [0, 0];

export interface Bounds {
  minX: number;
  minY: number;
  maxX: number;
  maxY: number;
}

export function boundsOf(positions: Iterable<Position>): Bounds {
  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  for (const [x, y] of positions) {
    if (x < minX) minX = x;
    if (y < minY) minY = y;
    if (x > maxX) maxX = x;
    if (y > maxY) maxY = y;
  }
  return { minX, minY, maxX, maxY };
}

function* variantPositions(variant: DesignVariant): Generator<Position> {
  for (const b of variant.blocks) yield* b.geometry.coordinates[0];
  for (const e of variant.network.edges) yield* e.geometry.coordinates;
  for (const b of variant.buildings) yield* b.footprint.coordinates[0];
}

export function originOf(variant: DesignVariant, boundary?: Polygon | MultiPolygon | null): Origin {
  const outer =
    boundary?.type === 'Polygon'
      ? boundary.coordinates[0]
      : boundary?.type === 'MultiPolygon'
        ? boundary.coordinates.flatMap((p) => p[0])
        : null;
  const b = boundsOf(outer ?? variantPositions(variant));
  return { x: (b.minX + b.maxX) / 2, y: (b.minY + b.maxY) / 2 };
}

/** Outer ring translated into the local frame (x east, y north), without the closing vertex. */
export function toLocalRing(ring: readonly Position[], origin: Origin): Ring {
  const out: Ring = ring.map(([x, y]) => [x - origin.x, y - origin.y]);
  const first = out[0];
  const last = out[out.length - 1];
  if (out.length > 1 && first && last && first[0] === last[0] && first[1] === last[1]) out.pop();
  return out;
}

/** Signed area (positive = counter-clockwise). */
export function signedArea(ring: Ring): number {
  let sum = 0;
  for (let i = 0; i < ring.length; i++) {
    const a = ring[i];
    const b = ring[(i + 1) % ring.length];
    if (a && b) sum += a[0] * b[1] - b[0] * a[1];
  }
  return sum / 2;
}

/**
 * A flat ribbon (triangle list, local plan coords) for a road centreline of the given width.
 * Returns positions as [x, y] pairs, 6 vertices per segment.
 */
export function ribbon(line: readonly Position[], width: number, origin: Origin): number[] {
  const half = width / 2;
  const out: number[] = [];
  for (let i = 0; i < line.length - 1; i++) {
    const p = line[i];
    const q = line[i + 1];
    if (!p || !q) continue;
    const ax = p[0] - origin.x;
    const ay = p[1] - origin.y;
    const bx = q[0] - origin.x;
    const by = q[1] - origin.y;
    const len = Math.hypot(bx - ax, by - ay) || 1;
    const nx = (-(by - ay) / len) * half;
    const ny = ((bx - ax) / len) * half;
    out.push(ax + nx, ay + ny, ax - nx, ay - ny, bx + nx, by + ny);
    out.push(bx + nx, by + ny, ax - nx, ay - ny, bx - nx, by - ny);
  }
  return out;
}

type Building = DesignVariant['buildings'][number];

export const isPodium = (b: Building) => b.structure === 'podium';

/**
 * Vertical extent of a building in metres above ground (RFC-0007). `height_m` is always the
 * height above ground and includes any podium the building stands on, so a tower is drawn from
 * `base_m` up to `height_m` and sits on its podium. A podium itself (or a building without a
 * base) starts at the ground. Absent `base_m` = 0, absent `structure` = building.
 */
export function verticalExtent(b: Building): { bottom: number; top: number; depth: number } {
  const top = Math.max(0, b.height_m);
  const bottom = isPodium(b) ? 0 : Math.min(Math.max(0, b.base_m ?? 0), top);
  return { bottom, top, depth: top - bottom };
}

/** Plain-language text alternative for the 3D view. */
export function describeVariant(variant: DesignVariant): string {
  const buildings = variant.buildings.filter((b) => !isPodium(b));
  const podiums = variant.buildings.length - buildings.length;
  const floors = buildings.map((b) => b.floors);
  const min = floors.length ? Math.min(...floors) : 0;
  const max = floors.length ? Math.max(...floors) : 0;
  const plazas = variant.open_spaces.length;
  const onPodiums = podiums
    ? ` (some on ${podiums} parking podium${podiums === 1 ? '' : 's'})`
    : '';
  return (
    `${variant.blocks.length} blocks with ${buildings.length} buildings from ${min} to ${max} floors${onPodiums}, ` +
    `${variant.network.edges.length} streets and ${plazas} open space${plazas === 1 ? '' : 's'}.`
  );
}
