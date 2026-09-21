import { describe, expect, it } from 'vitest';
import type { OptionSummary } from '@/api';
import { fixtures } from '@/api/fixtures';
import { beyondBaseline, intensityText, optionName, rulesText, withVariantFacts } from './format';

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

describe('Explore mode / Comply mode labels (RFC-0018)', () => {
  const beyond = summary({
    mode: 'explore',
    fsi_achieved: 3.1,
    fsi_permissible: null,
    baseline: { status: 'exceeds', label: 'DCPR 2034', items: 5, fsi_permissible: 2.4 },
  });
  const within = summary({
    mode: 'explore',
    fsi_achieved: 2.2,
    baseline: { status: 'within', label: 'DCPR 2034', items: 0, fsi_permissible: 2.4 },
  });

  it('never says an Explore option keeps a code it goes beyond', () => {
    expect(rulesText(beyond)).toBe('Beyond DCPR 2034 · 5 rules');
    expect(rulesText({ ...beyond, baseline: { ...beyond.baseline!, items: 1 } })).toBe(
      'Beyond DCPR 2034 · 1 rule',
    );
    expect(rulesText(within)).toBe('Within DCPR 2034');
    expect(rulesText({ ...within, unchecked: 2 })).toBe('Within DCPR 2034 · 2 rules not checked');
    expect(beyondBaseline(beyond)).toBe(true);
    expect(beyondBaseline(within)).toBe(false);
  });

  it('puts a broken safety floor or own limit first in Explore mode too', () => {
    expect(rulesText({ ...beyond, passed: false, violations: 1 })).toBe('Breaks 1 rule');
  });

  it('states the code FSI as a reference, never an allowance, in Explore mode', () => {
    expect(intensityText(beyond)).toBe('FSI 3.1 · DCPR 2034 allows 2.4 · +29%');
    expect(intensityText(within)).toBe('FSI 2.2 · DCPR 2034 allows 2.4');
    // an Explore option on a site with no code: just the number
    expect(intensityText(summary({ mode: 'explore', fsi_permissible: 2.4 }))).toBe('FSI 1.4');
  });

  it('keeps Comply and legacy options (no mode) exactly as before', () => {
    const comply = summary({ mode: 'comply', fsi_permissible: 2.4 });
    expect(intensityText(comply)).toBe('FSI 1.4 of 2.4 allowed');
    expect(rulesText(comply)).toBe('Keeps every rule');
    const legacy = summary({ fsi_permissible: 2.4 });
    expect(intensityText(legacy)).toBe('FSI 1.4 of 2.4 allowed');
    expect(rulesText(legacy)).toBe('Keeps every rule');
    // a baseline on a non-Explore option is ignored
    expect(rulesText({ ...legacy, baseline: beyond.baseline! })).toBe('Keeps every rule');
    expect(optionName(legacy, false)).not.toContain('rule');
  });

  it('names what an Explore option goes beyond in its accessible name', () => {
    expect(optionName(beyond, false)).toContain('Beyond DCPR 2034 · 5 rules');
    expect(optionName(beyond, false)).toContain('FSI 3.1 · DCPR 2034 allows 2.4 · +29%');
    expect(optionName(within, false)).not.toContain('Within');
  });

  it('fills the mode and baseline from the design until the listing has them', () => {
    const variant = fixtures.variants()[0]!;
    variant.mode = 'explore';
    variant.constraint_report.baseline = {
      pack: 'dcpr',
      label: 'DCPR 2034',
      status: 'exceeds',
      fsi_permissible: 2.4,
      items: [
        {
          constraint_id: 'c1',
          message: 'FSI 3.1',
          actual: 3.1,
          limit: 2.4,
          delta: 0.7,
          delta_share: 0.29,
        },
      ],
    };
    const filled = withVariantFacts(summary(), variant);
    expect(filled.mode).toBe('explore');
    expect(filled.baseline).toEqual({
      status: 'exceeds',
      label: 'DCPR 2034',
      items: 1,
      fsi_permissible: 2.4,
    });
    expect(rulesText(filled)).toBe('Beyond DCPR 2034 · 1 rule');
  });
});
