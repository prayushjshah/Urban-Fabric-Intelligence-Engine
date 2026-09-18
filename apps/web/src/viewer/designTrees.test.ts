import { describe, expect, it } from 'vitest';
import { BASE_CANOPY_M, designTrees } from './trees';

const shift = (x: number, y: number) => [x - 1000, y - 2000] as const;

describe('designTrees', () => {
  it('uses the planting the design engine recorded', () => {
    const rules = [
      { id: 'R-OS-PARK' },
      {
        id: 'R-OS-TREES',
        diagram_spec: {
          layer: 'trees',
          columns: ['x', 'y', 'canopy_m'],
          trees: [
            [1010, 2020, 2.7],
            [1030, 2040, 5.4],
          ],
        },
      },
    ];
    const trees = designTrees(rules, 42, shift);
    expect(trees).not.toBeNull();
    expect(trees?.map((t) => [t.x, t.y])).toEqual([
      [10, 20],
      [30, 40],
    ]);
    expect(trees?.[0]?.scale).toBeCloseTo(1);
    expect(trees?.[1]?.scale).toBeCloseTo(5.4 / BASE_CANOPY_M);
  });

  it('is deterministic per seed', () => {
    const rules = [{ id: 'R-OS-TREES', diagram_spec: { layer: 'trees', trees: [[1, 2, 3]] } }];
    expect(designTrees(rules, 7, shift)).toEqual(designTrees(rules, 7, shift));
  });

  it('returns null without planting so the viewer plants its own', () => {
    expect(designTrees(undefined, 1, shift)).toBeNull();
    expect(designTrees([{ id: 'R-OS-PARK' }], 1, shift)).toBeNull();
    expect(
      designTrees([{ id: 'R-OS-TREES', diagram_spec: { layer: 'trees', trees: [] } }], 1, shift),
    ).toBeNull();
  });
});
