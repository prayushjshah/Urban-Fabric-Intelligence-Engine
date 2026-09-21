import type { Polygon, Position } from '@pingala/schema';

/** Longitude, latitude (WGS84). */
export type LngLat = [number, number];

/**
 * Site sizes the site service accepts (services/site `problems.MIN_HA` / `MAX_HA`). The picker
 * checks them before sending, so the designer hears about it while drawing, not after.
 */
export const MIN_SITE_HA = 0.5;
export const MAX_SITE_HA = 50;

const EARTH_RADIUS_M = 6_371_008.8;
const rad = (deg: number) => (deg * Math.PI) / 180;

/** Local equirectangular metres around a reference latitude (accurate to well under 1 % at site scale). */
export function toMetres(ring: LngLat[], origin?: LngLat): [number, number][] {
  const ref = origin ?? centroid(ring);
  const kx = EARTH_RADIUS_M * Math.cos(rad(ref[1]));
  return ring.map(([lon, lat]) => [rad(lon - ref[0]) * kx, rad(lat - ref[1]) * EARTH_RADIUS_M]);
}

export function centroid(ring: LngLat[]): LngLat {
  if (!ring.length) return [0, 0];
  const lon = ring.reduce((s, p) => s + p[0], 0) / ring.length;
  const lat = ring.reduce((s, p) => s + p[1], 0) / ring.length;
  return [lon, lat];
}

/** Area of an open ring (first point not repeated), square metres. */
export function areaM2(ring: LngLat[]): number {
  if (ring.length < 3) return 0;
  const pts = toMetres(ring);
  let twice = 0;
  for (let i = 0; i < pts.length; i++) {
    const [x1, y1] = pts[i] as [number, number];
    const [x2, y2] = pts[(i + 1) % pts.length] as [number, number];
    twice += x1 * y2 - x2 * y1;
  }
  return Math.abs(twice) / 2;
}

/** Great-circle distance, metres. */
export function distanceM(a: LngLat, b: LngLat): number {
  const dLat = rad(b[1] - a[1]);
  const dLon = rad(b[0] - a[0]);
  const h =
    Math.sin(dLat / 2) ** 2 + Math.cos(rad(a[1])) * Math.cos(rad(b[1])) * Math.sin(dLon / 2) ** 2;
  return 2 * EARTH_RADIUS_M * Math.asin(Math.min(1, Math.sqrt(h)));
}

/** Perimeter of a ring, metres; `closed` adds the closing edge. */
export function perimeterM(ring: LngLat[], closed = true): number {
  let total = 0;
  const n = ring.length;
  for (let i = 0; i < n - 1; i++) total += distanceM(ring[i] as LngLat, ring[i + 1] as LngLat);
  if (closed && n > 2) total += distanceM(ring[n - 1] as LngLat, ring[0] as LngLat);
  return total;
}

function cross(o: [number, number], a: [number, number], b: [number, number]): number {
  return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
}

function segmentsCross(
  p1: [number, number],
  p2: [number, number],
  q1: [number, number],
  q2: [number, number],
): boolean {
  const d1 = cross(q1, q2, p1);
  const d2 = cross(q1, q2, p2);
  const d3 = cross(p1, p2, q1);
  const d4 = cross(p1, p2, q2);
  if (((d1 > 0 && d2 < 0) || (d1 < 0 && d2 > 0)) && ((d3 > 0 && d4 < 0) || (d3 < 0 && d4 > 0))) {
    return true;
  }
  const onSegment = (a: [number, number], b: [number, number], c: [number, number]) =>
    Math.min(a[0], b[0]) <= c[0] &&
    c[0] <= Math.max(a[0], b[0]) &&
    Math.min(a[1], b[1]) <= c[1] &&
    c[1] <= Math.max(a[1], b[1]);
  return (
    (d1 === 0 && onSegment(q1, q2, p1)) ||
    (d2 === 0 && onSegment(q1, q2, p2)) ||
    (d3 === 0 && onSegment(p1, p2, q1)) ||
    (d4 === 0 && onSegment(p1, p2, q2))
  );
}

/** Whether the closed ring's edges cross (or touch) anywhere other than shared corners. */
export function selfIntersects(ring: LngLat[]): boolean {
  const pts = toMetres(ring);
  const n = pts.length;
  if (n < 4) return false;
  for (let i = 0; i < n; i++) {
    const a1 = pts[i] as [number, number];
    const a2 = pts[(i + 1) % n] as [number, number];
    for (let j = i + 1; j < n; j++) {
      // Neighbouring edges share a corner; skip them (including the closing pair).
      if (j === i + 1 || (i === 0 && j === n - 1)) continue;
      const b1 = pts[j] as [number, number];
      const b2 = pts[(j + 1) % n] as [number, number];
      if (segmentsCross(a1, a2, b1, b2)) return true;
    }
  }
  return false;
}

export interface RingCheck {
  ok: boolean;
  areaHa: number;
  perimeterM: number;
  /** Plain-language problem, when not ok. */
  problem?: string;
}

/** Validate a closed, drawn site boundary (open ring: the first point is not repeated). */
export function checkRing(ring: LngLat[]): RingCheck {
  const areaHa = areaM2(ring) / 10_000;
  const perimeter = perimeterM(ring);
  if (ring.length < 3) {
    return { ok: false, areaHa, perimeterM: perimeter, problem: 'Place at least three corners.' };
  }
  if (selfIntersects(ring)) {
    return {
      ok: false,
      areaHa,
      perimeterM: perimeter,
      problem: 'The boundary crosses itself. Drag a corner so the edges don’t cross.',
    };
  }
  if (areaHa < MIN_SITE_HA) {
    return {
      ok: false,
      areaHa,
      perimeterM: perimeter,
      problem: `This site is smaller than ${MIN_SITE_HA} ha. Draw a larger area, at least ${MIN_SITE_HA} ha.`,
    };
  }
  if (areaHa > MAX_SITE_HA) {
    return {
      ok: false,
      areaHa,
      perimeterM: perimeter,
      problem: `This site is larger than ${MAX_SITE_HA} ha. Draw one phase or block of up to ${MAX_SITE_HA} ha.`,
    };
  }
  return { ok: true, areaHa, perimeterM: perimeter };
}

/** The GeoJSON Polygon the site API takes (WGS84, closed, counter-clockwise). */
export function toPolygon(ring: LngLat[]): Polygon {
  const pts = toMetres(ring);
  let twice = 0;
  for (let i = 0; i < pts.length; i++) {
    const [x1, y1] = pts[i] as [number, number];
    const [x2, y2] = pts[(i + 1) % pts.length] as [number, number];
    twice += x1 * y2 - x2 * y1;
  }
  const ordered = twice < 0 ? [...ring].reverse() : ring;
  const round = (v: number) => Math.round(v * 1e7) / 1e7;
  const coords = ordered.map(([lon, lat]) => [round(lon), round(lat)] as Position);
  const first = coords[0] as Position;
  return {
    type: 'Polygon',
    coordinates: [[...coords, first] as unknown as Polygon['coordinates'][0]],
  };
}

/** Whether a polygon's coordinates look like longitude/latitude rather than projected metres. */
export function isLngLatPolygon(polygon: Polygon): boolean {
  const ring = polygon.coordinates[0] ?? [];
  return (
    ring.length > 0 &&
    ring.every((p) => Math.abs(p[0] ?? 999) <= 180 && Math.abs(p[1] ?? 999) <= 90)
  );
}

export function formatHa(ha: number): string {
  return `${ha < 10 ? ha.toFixed(2) : ha.toFixed(1)} ha`;
}

export function formatLength(m: number): string {
  return m >= 1000 ? `${(m / 1000).toFixed(2)} km` : `${Math.round(m)} m`;
}
