import { describe, expect, it } from 'vitest';
import type { OptionSummary } from '@/api';
import { differenceSummary } from './differences';

const option = (label: string, patch: Partial<OptionSummary> = {}): OptionSummary => ({
  variant_id: label,
  label,
  seed: 1,
  scores: {
    yield: 0.6,
    walkability: 0.9,
    character_match: 0.8,
    daylight_proxy: 0.3,
    overall: 0.7,
  },
  fsi_achieved: 1.4,
  fsi_permissible: 2.4,
  open_space_ratio: 0.26,
  built_area_m2: 100_000,
  passed: true,
  violations: 0,
  ...patch,
});

describe('differenceSummary', () => {
  it('says nothing for a single option', () => {
    expect(differenceSummary([option('A')])).toEqual([]);
  });

  it('names the bigger, greener, more walkable and closer-to-brief option of a pair', () => {
    const a = option('As briefed');
    const b = option('Option 4', {
      fsi_achieved: 1.65,
      built_area_m2: 118_000,
      open_space_ratio: 0.3,
      scores: { ...a.scores, walkability: 0.97, character_match: 0.74 },
    });
    expect(differenceSummary([a, b])).toEqual([
      'Option 4 builds 18% more floor area than As briefed (FSI 1.6 vs 1.4 of 2.4 allowed).',
      'Option 4 keeps more open space (30% of the site vs 26%).',
      'Option 4 has shorter blocks and more junctions, so walks are more direct.',
      'As briefed is closest to the character in your brief.',
    ]);
  });

  it('puts broken rules first and caps the summary at four sentences', () => {
    const lines = differenceSummary([
      option('As briefed'),
      option('Option 2', {
        passed: false,
        violations: 1,
        built_area_m2: 130_000,
        fsi_achieved: 1.8,
        open_space_ratio: 0.2,
        scores: {
          yield: 0.8,
          walkability: 0.8,
          character_match: 0.6,
          daylight_proxy: 0.1,
          overall: 0.9,
        },
      }),
      option('Option 3', { built_area_m2: 90_000, fsi_achieved: 1.2 }),
    ]);
    expect(lines).toHaveLength(4);
    expect(lines[0]).toBe(
      'Option 2 breaks a local rule; the others can be exported as compliant as they are.',
    );
    expect(lines[1]).toContain('Option 2 builds the most floor area');
    expect(lines[1]).toContain('Option 3 the least');
  });

  it('says so when options are nearly the same', () => {
    expect(differenceSummary([option('A'), option('B')])).toEqual([
      'These options score within a few points of each other — choose the one you like the look of.',
    ]);
  });
});
