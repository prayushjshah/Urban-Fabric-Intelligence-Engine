import * as THREE from 'three';
import { signedArea, ZERO, type Ring } from './geometry';

/**
 * Merged prism geometry for the 3D viewer: every building (or slab) becomes walls plus a roof in
 * ONE non-indexed buffer, so hundreds of buildings cost one draw call. Plan (x east, y north)
 * maps to scene (x, up, -y). No floor faces (never seen; shadows use back faces).
 *
 * Each vertex records its owner (item index) and an occlusion factor: walls darken slightly
 * towards their foot, a cheap baked ambient-occlusion look for a physical-model feel.
 */

export interface PrismItem {
  /** Outer ring first, then holes (courtyards). Local plan metres, no closing vertex. */
  rings: Ring[];
  bottom: number;
  top: number;
}

export interface PrismBuild {
  positions: Float32Array;
  normals: Float32Array;
  /** Item index per vertex. Triangle t belongs to owner[3t]. */
  owner: Uint32Array;
  /** Occlusion factor per vertex (1 = none). */
  occlusion: Float32Array;
  /** Edge line segments (roof outline and wall corners), scene coords, pairs of points. */
  edges: Float32Array;
}

export interface PrismOptions {
  /** Height of the darkened band at the foot of walls, metres. 0 = no band. */
  occlusionBand?: number;
  /** Occlusion at the very foot of the wall (0–1, subtracted). */
  occlusion?: number;
  /** Corners sharper than this (degrees) get a vertical edge line. */
  cornerAngle?: number;
  /** Collect edge lines (skip for context and slabs). */
  edges?: boolean;
}

class Growable {
  private data: Float32Array;
  length = 0;
  constructor(size = 1024) {
    this.data = new Float32Array(size);
  }
  push(...values: number[]) {
    if (this.length + values.length > this.data.length) {
      const next = new Float32Array(Math.max(this.data.length * 2, this.length + values.length));
      next.set(this.data);
      this.data = next;
    }
    for (const v of values) this.data[this.length++] = v;
  }
  result(): Float32Array {
    return this.data.slice(0, this.length);
  }
}

/** Oriented copy: outer ring counter-clockwise, holes clockwise, degenerate points dropped. */
function orient(ring: Ring, ccw: boolean): Ring {
  const clean: Ring = [];
  for (const p of ring) {
    const last = clean[clean.length - 1];
    if (!last || Math.hypot(p[0] - last[0], p[1] - last[1]) > 1e-6) clean.push(p);
  }
  const first = clean[0];
  const last = clean[clean.length - 1];
  if (
    clean.length > 1 &&
    first &&
    last &&
    Math.hypot(first[0] - last[0], first[1] - last[1]) < 1e-6
  )
    clean.pop();
  const isCcw = signedArea(clean) > 0;
  return isCcw === ccw ? clean : clean.reverse();
}

export function buildPrisms(items: readonly PrismItem[], options: PrismOptions = {}): PrismBuild {
  const band = options.occlusionBand ?? 0;
  const depth = options.occlusion ?? 0;
  const cornerCos = Math.cos(((options.cornerAngle ?? 25) * Math.PI) / 180);
  const withEdges = options.edges ?? false;

  const pos = new Growable(items.length * 200);
  const nor = new Growable(items.length * 200);
  const occ = new Growable(items.length * 70);
  const own: number[] = [];
  const edges = new Growable(withEdges ? items.length * 100 : 16);

  const vertex = (
    x: number,
    y: number,
    z: number,
    nx: number,
    ny: number,
    nz: number,
    o: number,
    a: number,
  ) => {
    pos.push(x, y, z);
    nor.push(nx, ny, nz);
    occ.push(a);
    own.push(o);
  };

  items.forEach((item, index) => {
    const [outerRaw, ...holesRaw] = item.rings;
    if (!outerRaw || outerRaw.length < 3) return;
    const bottom = item.bottom;
    const top = Math.max(item.top, bottom + 0.01);
    const height = top - bottom;
    const outer = orient(outerRaw, true);
    const holes = holesRaw.filter((h) => h.length >= 3).map((h) => orient(h, false));
    if (outer.length < 3) return;
    const split = band > 0 ? Math.min(band, height) : 0;
    const footOcc = 1 - depth;

    for (const ring of [outer, ...holes]) {
      const n = ring.length;
      for (let i = 0; i < n; i++) {
        const a = ring[i] ?? ZERO;
        const b = ring[(i + 1) % n] ?? ZERO;
        const dx = b[0] - a[0];
        const dy = b[1] - a[1];
        const len = Math.hypot(dx, dy);
        if (len < 1e-6) continue;
        // Outward normal is to the right of travel for both CCW outers and CW holes.
        const nx = dy / len;
        const nz = dx / len; // scene z = -plan y → -( -dx / len )
        const ax = a[0];
        const az = -a[1];
        const bx = b[0];
        const bz = -b[1];
        const quad = (y0: number, y1: number, o0: number, o1: number) => {
          vertex(ax, y0, az, nx, 0, nz, index, o0);
          vertex(bx, y0, bz, nx, 0, nz, index, o0);
          vertex(bx, y1, bz, nx, 0, nz, index, o1);
          vertex(ax, y0, az, nx, 0, nz, index, o0);
          vertex(bx, y1, bz, nx, 0, nz, index, o1);
          vertex(ax, y1, az, nx, 0, nz, index, o1);
        };
        if (split > 0) {
          quad(bottom, bottom + split, footOcc, 1);
          if (height > split) quad(bottom + split, top, 1, 1);
        } else {
          quad(bottom, top, 1, 1);
        }

        if (withEdges) {
          edges.push(ax, top, az, bx, top, bz);
          // Vertical edge at `a` when the corner turns enough.
          const p = ring[(i - 1 + n) % n] ?? ZERO;
          const px = a[0] - p[0];
          const py = a[1] - p[1];
          const plen = Math.hypot(px, py);
          if (plen > 1e-6 && (px * dx + py * dy) / (plen * len) < cornerCos) {
            edges.push(ax, bottom, az, ax, top, az);
          }
        }
      }
    }

    // Roof.
    const contour = outer.map(([x, y]) => new THREE.Vector2(x, y));
    const holeVecs = holes.map((h) => h.map(([x, y]) => new THREE.Vector2(x, y)));
    const all = [...contour, ...holeVecs.flat()];
    const faces = THREE.ShapeUtils.triangulateShape(contour, holeVecs);
    for (const face of faces) {
      const p0 = all[face[0] ?? -1];
      const p1 = all[face[1] ?? -1];
      const p2 = all[face[2] ?? -1];
      if (!p0 || !p1 || !p2) continue;
      const area = (p1.x - p0.x) * (p2.y - p0.y) - (p2.x - p0.x) * (p1.y - p0.y);
      const [q1, q2] = area >= 0 ? [p1, p2] : [p2, p1];
      vertex(p0.x, top, -p0.y, 0, 1, 0, index, 1);
      vertex(q1.x, top, -q1.y, 0, 1, 0, index, 1);
      vertex(q2.x, top, -q2.y, 0, 1, 0, index, 1);
    }
  });

  return {
    positions: pos.result(),
    normals: nor.result(),
    owner: Uint32Array.from(own),
    occlusion: occ.result(),
    edges: edges.result(),
  };
}

/** Per-vertex colours: each owner's colour times the vertex occlusion. */
export function paintPrisms(
  build: Pick<PrismBuild, 'owner' | 'occlusion'>,
  colorOf: (owner: number) => THREE.Color,
  target?: Float32Array,
): Float32Array {
  const n = build.owner.length;
  const out = target && target.length === n * 3 ? target : new Float32Array(n * 3);
  let lastOwner = -1;
  let c = new THREE.Color();
  for (let i = 0; i < n; i++) {
    const o = build.owner[i] ?? 0;
    if (o !== lastOwner) {
      c = colorOf(o);
      lastOwner = o;
    }
    const a = build.occlusion[i] ?? 1;
    out[i * 3] = c.r * a;
    out[i * 3 + 1] = c.g * a;
    out[i * 3 + 2] = c.b * a;
  }
  return out;
}

/** A BufferGeometry for a prism build (positions, normals, colours). */
export function prismGeometry(build: PrismBuild, colors: Float32Array): THREE.BufferGeometry {
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(build.positions, 3));
  g.setAttribute('normal', new THREE.BufferAttribute(build.normals, 3));
  g.setAttribute('color', new THREE.BufferAttribute(colors, 3));
  g.computeBoundingSphere();
  g.computeBoundingBox();
  return g;
}
