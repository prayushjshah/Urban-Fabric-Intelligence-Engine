import { signedArea, ZERO, type Ring } from './geometry';

/**
 * Deterministic tree placement for the 3D viewer. Variants carry no trees, so the viewer plants
 * street trees along footpaths and trees in open spaces from the variant seed: the same seed and
 * geometry always give the same trees. Existing trees from the site context are kept as they are.
 */

export interface Tree {
  x: number;
  y: number;
  /** Size factor around 1. */
  scale: number;
  /** Colour variation, -1…1. */
  tint: number;
}

export interface TreeStreet {
  id: string;
  line: Ring;
  rowWidth: number;
  footpath: number;
  kind: 'arterial' | 'collector' | 'local' | 'lane' | 'pedestrian';
}

export interface TreeSpace {
  id: string;
  ring: Ring;
  kind: 'plaza' | 'square' | 'pocket' | 'green' | 'water';
}

export interface TreeInput {
  seed: number;
  streets: readonly TreeStreet[];
  spaces: readonly TreeSpace[];
  /** Footprints to keep clear (buildings); canopies may not touch them. */
  obstacles: readonly Ring[];
  /** Carriageways; trunks may not stand in them. */
  roads?: readonly Ring[];
  /** Existing trees (local plan metres). */
  existing?: readonly [number, number][];
  /** Upper bound on planted trees (performance). */
  limit?: number;
}

/** mulberry32 — small, fast, deterministic. */
export function rng(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** Rectangles covering each segment of a centreline at the given width. */
export function segmentRects(line: Ring, width: number): Ring[] {
  const half = width / 2;
  const out: Ring[] = [];
  for (let i = 0; i < line.length - 1; i++) {
    const a = line[i] ?? ZERO;
    const b = line[i + 1] ?? ZERO;
    const len = Math.hypot(b[0] - a[0], b[1] - a[1]);
    if (len < 1e-6) continue;
    const nx = (-(b[1] - a[1]) / len) * half;
    const ny = ((b[0] - a[0]) / len) * half;
    out.push([
      [a[0] + nx, a[1] + ny],
      [a[0] - nx, a[1] - ny],
      [b[0] - nx, b[1] - ny],
      [b[0] + nx, b[1] + ny],
    ]);
  }
  return out;
}

/** Stable 32-bit hash of a seed and a key (FNV-1a over the key, mixed with the seed). */
export function hashSeed(seed: number, key: string): number {
  let h = (0x811c9dc5 ^ Math.floor(Math.abs(seed) % 4294967296)) >>> 0;
  for (let i = 0; i < key.length; i++) {
    h ^= key.charCodeAt(i);
    h = Math.imul(h, 0x01000193) >>> 0;
  }
  return h >>> 0;
}

export function pointInRing(x: number, y: number, ring: Ring): boolean {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i] ?? ZERO;
    const [xj, yj] = ring[j] ?? ZERO;
    if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

/** Uniform grid of ring bounding boxes for quick "is this spot free?" checks. */
class Clearance {
  private cells = new Map<string, number[]>();
  private boxes: [number, number, number, number][] = [];
  constructor(
    private rings: readonly Ring[],
    private cell = 40,
  ) {
    rings.forEach((ring, index) => {
      let minX = Infinity;
      let minY = Infinity;
      let maxX = -Infinity;
      let maxY = -Infinity;
      for (const [x, y] of ring) {
        minX = Math.min(minX, x);
        minY = Math.min(minY, y);
        maxX = Math.max(maxX, x);
        maxY = Math.max(maxY, y);
      }
      this.boxes.push([minX, minY, maxX, maxY]);
      for (let cx = Math.floor(minX / cell); cx <= Math.floor(maxX / cell); cx++) {
        for (let cy = Math.floor(minY / cell); cy <= Math.floor(maxY / cell); cy++) {
          const key = `${cx},${cy}`;
          const list = this.cells.get(key);
          if (list) list.push(index);
          else this.cells.set(key, [index]);
        }
      }
    });
  }
  /** True when a canopy of radius `r` at (x, y) touches no ring. */
  free(x: number, y: number, r: number): boolean {
    const list = this.cells.get(`${Math.floor(x / this.cell)},${Math.floor(y / this.cell)}`);
    if (!list) return true;
    for (const index of list) {
      const box = this.boxes[index];
      const ring = this.rings[index];
      if (!box || !ring) continue;
      if (x < box[0] - r || x > box[2] + r || y < box[1] - r || y > box[3] + r) continue;
      if (pointInRing(x, y, ring)) return false;
      for (let i = 0; i < ring.length; i++) {
        const a = ring[i] ?? ZERO;
        const b = ring[(i + 1) % ring.length] ?? ZERO;
        if (distanceToSegment(x, y, a, b) < r) return false;
      }
    }
    return true;
  }
}

function distanceToSegment(x: number, y: number, a: [number, number], b: [number, number]) {
  const dx = b[0] - a[0];
  const dy = b[1] - a[1];
  const len2 = dx * dx + dy * dy;
  const t = len2 ? Math.max(0, Math.min(1, ((x - a[0]) * dx + (y - a[1]) * dy) / len2)) : 0;
  return Math.hypot(x - (a[0] + t * dx), y - (a[1] + t * dy));
}

const STREET_SPACING: Partial<Record<TreeStreet['kind'], number>> = {
  arterial: 10,
  collector: 11,
  local: 12,
  pedestrian: 9,
};

export function placeTrees(input: TreeInput): Tree[] {
  const limit = input.limit ?? 4000;
  const clear = new Clearance(input.obstacles);
  const roads = new Clearance(input.roads ?? []);
  const out: Tree[] = [];
  const add = (x: number, y: number, rand: () => number, radius = 2.6) => {
    if (out.length >= limit || !clear.free(x, y, radius) || !roads.free(x, y, 0)) return;
    out.push({ x, y, scale: 0.85 + rand() * 0.35, tint: rand() * 2 - 1 });
  };

  for (const [x, y] of input.existing ?? []) {
    if (out.length < limit) out.push({ x, y, scale: 1.1, tint: 0 });
  }

  // Street trees in the footpath, both sides, clear of junctions.
  for (const street of input.streets) {
    const spacing = STREET_SPACING[street.kind];
    if (!spacing) continue;
    const pedestrian = street.kind === 'pedestrian';
    if (!pedestrian && street.footpath < 1.8) continue;
    const rand = rng(hashSeed(input.seed, street.id));
    const offsets = pedestrian ? [0] : [-1, 1];
    const offset = street.rowWidth / 2 - Math.min(street.footpath / 2, 1.6);
    const keepClear = street.rowWidth * 0.6 + 4;
    let travelled = 0;
    let next = keepClear + rand() * spacing * 0.5;
    const total = street.line.reduce((sum, p, i) => {
      const q = street.line[i + 1];
      return q ? sum + Math.hypot(q[0] - p[0], q[1] - p[1]) : sum;
    }, 0);
    for (let i = 0; i < street.line.length - 1; i++) {
      const a = street.line[i] ?? ZERO;
      const b = street.line[i + 1] ?? ZERO;
      const len = Math.hypot(b[0] - a[0], b[1] - a[1]);
      if (len < 1e-6) continue;
      const ux = (b[0] - a[0]) / len;
      const uy = (b[1] - a[1]) / len;
      while (next <= travelled + len) {
        if (next > total - keepClear) break;
        const t = next - travelled;
        const cx = a[0] + ux * t;
        const cy = a[1] + uy * t;
        for (const side of offsets) {
          const jitter = (rand() - 0.5) * 0.6;
          add(cx - uy * (offset + jitter) * side, cy + ux * (offset + jitter) * side, rand, 1.8);
        }
        next += spacing * (0.9 + rand() * 0.2);
      }
      travelled += len;
    }
  }

  // Open spaces: a ring of trees just inside the edge; greens also get a loose grove.
  for (const space of input.spaces) {
    if (space.kind === 'water') continue; // no trees in a pond or a river
    const rand = rng(hashSeed(input.seed, space.id));
    const ring = signedArea(space.ring) >= 0 ? space.ring : [...space.ring].reverse();
    const inset = 3.5;
    for (let i = 0; i < ring.length; i++) {
      const a = ring[i] ?? ZERO;
      const b = ring[(i + 1) % ring.length] ?? ZERO;
      const len = Math.hypot(b[0] - a[0], b[1] - a[1]);
      if (len < 8) continue;
      const ux = (b[0] - a[0]) / len;
      const uy = (b[1] - a[1]) / len;
      const n = Math.max(1, Math.floor((len - 2 * inset) / 10));
      for (let k = 0; k <= n; k++) {
        const t = inset + ((len - 2 * inset) * k) / n;
        // Inward = left of travel on a counter-clockwise ring.
        const x = a[0] + ux * t - uy * inset;
        const y = a[1] + uy * t + ux * inset;
        if (pointInRing(x, y, ring)) add(x, y, rand);
      }
    }
    if (space.kind === 'green' || space.kind === 'pocket') {
      let minX = Infinity;
      let minY = Infinity;
      let maxX = -Infinity;
      let maxY = -Infinity;
      for (const [x, y] of ring) {
        minX = Math.min(minX, x);
        minY = Math.min(minY, y);
        maxX = Math.max(maxX, x);
        maxY = Math.max(maxY, y);
      }
      const step = 13;
      for (let x = minX + inset * 3; x < maxX - inset * 2; x += step) {
        for (let y = minY + inset * 3; y < maxY - inset * 2; y += step) {
          if (rand() < 0.35) continue;
          const px = x + (rand() - 0.5) * step * 0.6;
          const py = y + (rand() - 0.5) * step * 0.6;
          if (pointInRing(px, py, ring)) add(px, py, rand);
        }
      }
    }
  }
  return out;
}

/** Canopy radius (m) that a tree of `scale` 1 is drawn with in the scene. */
export const BASE_CANOPY_M = 2.7;

interface TreeGuideline {
  id: string;
  diagram_spec?: object;
}

/**
 * Trees planted by the design engine (kernel stage 7), when the variant carries them. UPS has no
 * tree layer yet, so positions travel with the `R-OS-TREES` guideline as `[x, y, canopy_m]` in the
 * site's projected metres; `project` turns them into local plan metres. Returns `null` when the
 * design has no planting, so the viewer falls back to its own seeded placement.
 */
export function designTrees(
  rules: readonly TreeGuideline[] | undefined,
  seed: number,
  project: (x: number, y: number) => readonly [number, number],
): Tree[] | null {
  const rule = rules?.find((r) => r.id === 'R-OS-TREES');
  const spec = rule?.diagram_spec as { layer?: unknown; trees?: unknown } | undefined;
  if (spec?.layer !== 'trees' || !Array.isArray(spec.trees) || !spec.trees.length) return null;
  const rand = rng(hashSeed(seed, 'R-OS-TREES'));
  const out: Tree[] = [];
  for (const row of spec.trees) {
    if (!Array.isArray(row) || row.length < 2) continue;
    const [x, y, canopy] = row as number[];
    if (!Number.isFinite(x) || !Number.isFinite(y)) continue;
    const [lx, ly] = project(x as number, y as number);
    const radius =
      Number.isFinite(canopy) && (canopy as number) > 0 ? (canopy as number) : BASE_CANOPY_M;
    out.push({ x: lx, y: ly, scale: radius / BASE_CANOPY_M, tint: rand() * 2 - 1 });
  }
  return out.length ? out : null;
}
