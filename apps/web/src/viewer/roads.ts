import * as THREE from 'three';
import { ZERO, type Ring } from './geometry';

/**
 * Flat road surfaces with real width: a ribbon per segment plus a round joint at every vertex,
 * so bends and junctions close without gaps. One triangle list per surface (paving, asphalt).
 */

export interface Strip {
  /** Centreline in local plan metres. */
  line: Ring;
  width: number;
}

const JOINT_SEGMENTS = 12;

/** Triangles (plan x, y pairs, counter-clockwise) covering all strips. */
export function stripTriangles(strips: readonly Strip[]): number[] {
  const out: number[] = [];
  for (const { line, width } of strips) {
    const half = width / 2;
    if (!(half > 0) || line.length < 2) continue;
    for (let i = 0; i < line.length - 1; i++) {
      const a = line[i] ?? ZERO;
      const b = line[i + 1] ?? ZERO;
      const len = Math.hypot(b[0] - a[0], b[1] - a[1]);
      if (len < 1e-6) continue;
      const nx = (-(b[1] - a[1]) / len) * half;
      const ny = ((b[0] - a[0]) / len) * half;
      out.push(a[0] + nx, a[1] + ny, a[0] - nx, a[1] - ny, b[0] + nx, b[1] + ny);
      out.push(b[0] + nx, b[1] + ny, a[0] - nx, a[1] - ny, b[0] - nx, b[1] - ny);
    }
    // Round joints at interior vertices and caps at the ends (ends meet other streets).
    for (const [cx, cy] of line) {
      for (let k = 0; k < JOINT_SEGMENTS; k++) {
        const t0 = (k / JOINT_SEGMENTS) * Math.PI * 2;
        const t1 = ((k + 1) / JOINT_SEGMENTS) * Math.PI * 2;
        out.push(
          cx,
          cy,
          cx + Math.cos(t0) * half,
          cy + Math.sin(t0) * half,
          cx + Math.cos(t1) * half,
          cy + Math.sin(t1) * half,
        );
      }
    }
  }
  return out;
}

/** A flat, upward-facing surface at height `y` from plan triangles. */
export function flatGeometry(triangles: readonly number[], y: number): THREE.BufferGeometry {
  const count = triangles.length / 2;
  const positions = new Float32Array(count * 3);
  const normals = new Float32Array(count * 3);
  for (let i = 0; i < count; i++) {
    positions[i * 3] = triangles[i * 2] ?? 0;
    positions[i * 3 + 1] = y;
    positions[i * 3 + 2] = -(triangles[i * 2 + 1] ?? 0);
    normals[i * 3 + 1] = 1;
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(positions, 3));
  g.setAttribute('normal', new THREE.BufferAttribute(normals, 3));
  g.computeBoundingSphere();
  return g;
}
