import { describe, expect, it } from 'vitest';
import { fixtures } from '@/api/fixtures';
import { direction, homePose, HOME_AZIMUTH } from './framing';
import type { Ring } from './geometry';
import { legendOf, scaleFor } from './marks';
import { buildPrisms, paintPrisms } from './massing';
import { stripTriangles } from './roads';
import { placeTrees, pointInRing } from './trees';
import * as THREE from 'three';

const square = (x: number, y: number, s: number): Ring => [
  [x, y],
  [x + s, y],
  [x + s, y + s],
  [x, y + s],
];

/** Triangle normal (scene coords) from a flat position buffer. */
function faceNormal(p: Float32Array, t: number): THREE.Vector3 {
  const v = (i: number) => new THREE.Vector3(p[i * 3], p[i * 3 + 1], p[i * 3 + 2]);
  const a = v(t * 3);
  const b = v(t * 3 + 1);
  const c = v(t * 3 + 2);
  return b.sub(a).cross(c.sub(a)).normalize();
}

describe('merged massing', () => {
  it('extrudes a box with outward walls, an upward roof and edge lines', () => {
    const build = buildPrisms([{ rings: [square(0, 0, 10)], bottom: 0, top: 12 }], {
      occlusion: 0.3,
      occlusionBand: 3,
      edges: true,
    });
    // 4 walls × 2 bands × 2 triangles + 2 roof triangles.
    expect(build.positions.length / 9).toBe(18);
    expect([...build.owner].every((o) => o === 0)).toBe(true);
    expect(Math.min(...build.occlusion)).toBeCloseTo(0.7);
    // Roof outline (4) plus four vertical corners.
    expect(build.edges.length / 6).toBe(8);

    for (let t = 0; t < build.positions.length / 9; t++) {
      const n = faceNormal(build.positions, t);
      const stored = new THREE.Vector3(
        build.normals[t * 9],
        build.normals[t * 9 + 1],
        build.normals[t * 9 + 2],
      );
      // Winding agrees with the stored normal (front faces face out).
      expect(n.dot(stored)).toBeGreaterThan(0.99);
      if (stored.y === 0) {
        // Wall normals point away from the centre (5, -5 in scene x/z).
        const cx = (build.positions[t * 9] ?? 0) - 5;
        const cz = (build.positions[t * 9 + 2] ?? 0) + 5;
        expect(cx * stored.x + cz * stored.z).toBeGreaterThan(0);
      }
    }
  });

  it('keeps courtyards open and works for clockwise input', () => {
    const outer = [...square(0, 0, 30)].reverse() as Ring;
    const hole = square(10, 10, 10);
    const build = buildPrisms([{ rings: [outer, hole], bottom: 0, top: 9 }]);
    let roof = 0;
    for (let t = 0; t < build.positions.length / 9; t++) {
      if (build.normals[t * 9 + 1] !== 1) continue;
      const n = faceNormal(build.positions, t);
      expect(n.y).toBeGreaterThan(0.99);
      const p = build.positions;
      const ax = p[t * 9] ?? 0;
      const az = p[t * 9 + 2] ?? 0;
      const bx = (p[t * 9 + 3] ?? 0) - ax;
      const bz = (p[t * 9 + 5] ?? 0) - az;
      const cx = (p[t * 9 + 6] ?? 0) - ax;
      const cz = (p[t * 9 + 8] ?? 0) - az;
      roof += Math.abs(bx * cz - bz * cx) / 2;
    }
    expect(roof).toBeCloseTo(900 - 100);
  });

  it('paints each owner with its colour times occlusion', () => {
    const build = buildPrisms(
      [
        { rings: [square(0, 0, 10)], bottom: 0, top: 6 },
        { rings: [square(20, 0, 10)], bottom: 0, top: 6 },
      ],
      { occlusion: 0.5, occlusionBand: 2 },
    );
    const red = new THREE.Color(1, 0, 0);
    const blue = new THREE.Color(0, 0, 1);
    const colors = paintPrisms(build, (o) => (o === 0 ? red : blue));
    const last = build.owner.length - 1;
    expect(colors[last * 3 + 2]).toBeGreaterThan(0);
    expect(colors[0]).toBeGreaterThan(0);
    expect(Math.min(...colors.filter((c) => c > 0))).toBeCloseTo(0.5);
  });
});

describe('road surfaces', () => {
  it('builds counter-clockwise (upward) triangles with round joints', () => {
    const tris = stripTriangles([
      {
        line: [
          [0, 0],
          [50, 0],
          [50, 40],
        ],
        width: 8,
      },
    ]);
    // 2 segments × 2 triangles + 3 joints × 12 triangles.
    expect(tris.length / 6).toBe(4 + 36);
    for (let i = 0; i < tris.length; i += 6) {
      const [ax, ay, bx, by, cx, cy] = tris.slice(i, i + 6) as [
        number,
        number,
        number,
        number,
        number,
        number,
      ];
      expect((bx - ax) * (cy - ay) - (cx - ax) * (by - ay)).toBeGreaterThan(0);
    }
  });
});

describe('trees', () => {
  const variant = fixtures.variants()[0]!;
  const origin = { x: 373200, y: 2046150 };
  const local = (ring: readonly (readonly number[])[]): Ring =>
    ring.map((p) => [(p[0] ?? 0) - origin.x, (p[1] ?? 0) - origin.y]);
  const input = (seed: number) => ({
    seed,
    streets: variant.network.edges.map((e) => ({
      id: e.id,
      line: local(e.geometry.coordinates),
      rowWidth: e.row_width_m,
      footpath: e.footpath_m,
      kind: e.class,
    })),
    spaces: variant.open_spaces.map((o) => ({
      id: o.id,
      ring: local(o.geometry.coordinates[0]),
      kind: o.kind,
    })),
    obstacles: variant.buildings.map((b) => local(b.footprint.coordinates[0])),
  });

  it('plants the same trees for the same seed, different ones for another seed', () => {
    const a = placeTrees(input(42));
    const b = placeTrees(input(42));
    const c = placeTrees(input(7));
    expect(a.length).toBeGreaterThan(20);
    expect(b).toEqual(a);
    expect(c).not.toEqual(a);
  });

  it('keeps trunks out of buildings and respects the limit', () => {
    const trees = placeTrees(input(42));
    const footprints = input(42).obstacles;
    for (const t of trees) {
      expect(footprints.some((ring) => pointInRing(t.x, t.y, ring))).toBe(false);
    }
    expect(placeTrees({ ...input(42), limit: 5 })).toHaveLength(5);
  });
});

describe('framing and map furniture', () => {
  const bounds = { minX: -200, minY: -150, maxX: 200, maxY: 150 };

  it('looks at the site centre from the south-west, above the ground', () => {
    const pose = homePose(bounds, 35, 16 / 9);
    // Aimed slightly in front of the centre, towards the camera.
    expect(Math.hypot(pose.target[0], pose.target[2])).toBeLessThan(40);
    expect(pose.target[1]).toBe(0);
    const [x, y, z] = pose.position;
    expect(x).toBeLessThan(0); // west
    expect(z).toBeGreaterThan(0); // south (scene z = -north)
    expect(y).toBeGreaterThan(0);
    const [dx, , dz] = direction(HOME_AZIMUTH, 0);
    expect(Math.atan2(x, z)).toBeCloseTo(Math.atan2(dx, dz));
  });

  it('backs off for tall portrait views so the whole site fits', () => {
    const wide = homePose(bounds, 35, 1.8);
    const tall = homePose(bounds, 35, 0.45);
    const dist = (p: typeof wide) => Math.hypot(...p.position);
    expect(dist(tall)).toBeGreaterThan(dist(wide));
  });

  it('picks a round scale length between ~40 and ~120 px', () => {
    for (const mpp of [0.05, 0.3, 0.9, 2.5, 11]) {
      const m = scaleFor(mpp, 'metric');
      expect(m.px).toBeGreaterThanOrEqual(35);
      expect(m.px).toBeLessThanOrEqual(120);
      expect(m.text).toMatch(/^\d+ (m|km)$/);
      expect(scaleFor(mpp, 'imperial').text).toMatch(/ ft$/);
    }
    expect(scaleFor(0.5, 'metric').text).toBe('50 m');
  });

  it('lists the building uses present, podiums as parking', () => {
    const colors = {
      use: { residential: 'a', mixed: 'b', commercial: 'c', civic: 'd', parking: 'e' },
      context: 'f',
    } as unknown as Parameters<typeof legendOf>[1];
    expect(legendOf(fixtures.variants()[0]!, colors, false).map((l) => l.label)).toEqual([
      'Homes',
      'Mixed use',
    ]);
    expect(legendOf(fixtures.podiumVariant(), colors, true).map((l) => l.label)).toContain(
      'Parking',
    );
    expect(legendOf(fixtures.podiumVariant(), colors, true).at(-1)?.label).toBe('Existing');
  });
});
