import { describe, expect, it } from 'vitest';
import type { OptionSummary } from '@/api';
import { fixtures } from '@/api/fixtures';
import { intensityText, rulesText, withVariantFacts } from './format';

const summary = (patch: Partial<OptionSummary> = {}): OptionSummary => ({
  variant_id: 'v1',
  label: 'Option 2',
  seed: 1,
  scores: { yield: 0.6, walkability: 0.9, character_match: 0.8, daylight_proxy: 0.3, overall: 0.7 },
  fsi_achieved: 1.4,
  open_space_ratio: 0.26,
  built_area_m2: 100_000,
  passed: true,
  violations: 0,
  ...patch,
});

describe('option facts (RFC-0008)', () => {
  it('fills the permissible FSI and open space score from the typed variant fields', () => {
    const variant = fixtures.variants()[0]!;
    variant.metrics.fsi_permissible = 2.5;
    variant.scores.open_space = 0.62;
    const filled = withVariantFacts(summary(), variant);
    expect(filled.fsi_permissible).toBe(2.5);
    expect(filled.scores.open_space).toBe(0.62);
    expect(intensityText(filled)).toBe('FSI 1.4 of 2.5 allowed');
  });

  it('keeps what the listing says, and the listing alone until the design loads', () => {
    const variant = fixtures.variants()[0]!;
    variant.metrics.fsi_permissible = 9;
    expect(withVariantFacts(summary({ fsi_permissible: 2.4 }), variant).fsi_permissible).toBe(2.4);
    const plain = summary();
    expect(withVariantFacts(plain, undefined)).toBe(plain);
    expect(intensityText(plain)).toBe('FSI 1.4');
  });

  it('counts broken rules in plain words', () => {
    expect(rulesText(summary())).toBe('Keeps every rule');
    expect(rulesText(summary({ passed: false, violations: 1 }))).toBe('Breaks 1 rule');
    expect(rulesText(summary({ passed: false, violations: 2 }))).toBe('Breaks 2 rules');
  });
});
