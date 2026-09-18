import { describe, expect, it } from 'vitest';
import type { DesignVariant } from '@pingala/schema';
import option7 from '@fixtures/DesignVariant/valid/option-7.json';
import { fixtures } from './fixtures';
import { variantOptionFacts } from './variantOption';

const typed = () => structuredClone(option7) as unknown as DesignVariant;

describe('variantOptionFacts (RFC-0008)', () => {
  it('reads the typed fields', () => {
    const facts = variantOptionFacts(typed());
    expect(facts.option).toMatchObject({ label: 'Option 7', index: 7, base_seed: 42, front: 1 });
    expect(facts.openSpaceScore).toBe(0.62);
  });

  it('prefers the typed fields over the old block_metrics carrier', () => {
    const variant = typed();
    variant.metrics.fsi_permissible = 2.5;
    variant.metrics.block_metrics = {
      option: {
        label: 'Old label',
        index: 3,
        base_seed: 1,
        genome: {},
        params: {},
        open_space_score: 0.1,
        fsi_permissible: 9,
      },
    };
    const facts = variantOptionFacts(variant);
    expect(facts.option?.label).toBe('Option 7');
    expect(facts.openSpaceScore).toBe(0.62);
    expect(facts.fsiPermissible).toBe(2.5);
  });

  it('falls back to the old carrier, dropping an unranked front', () => {
    const variant = fixtures.variants()[0]!;
    variant.metrics.block_metrics = {
      option: {
        method: 'nsga2',
        label: 'Option 4',
        index: 4,
        base_seed: 42,
        genome: { height: 0.3 },
        params: { '/massing/height_mean': 14 },
        open_space_score: 0.8,
        open_space_target: 0.15,
        fsi_permissible: 2.5,
        front: null,
      },
    };
    const facts = variantOptionFacts(variant);
    expect(facts.option).toEqual({
      label: 'Option 4',
      index: 4,
      base_seed: 42,
      genome: { height: 0.3 },
      params: { '/massing/height_mean': 14 },
      method: 'nsga2',
    });
    expect(facts).toMatchObject({
      openSpaceScore: 0.8,
      openSpaceTarget: 0.15,
      fsiPermissible: 2.5,
    });
  });

  it('is empty for a design that is not an option', () => {
    expect(variantOptionFacts(fixtures.variants()[0]!)).toEqual({
      option: null,
      openSpaceScore: null,
      openSpaceTarget: null,
      fsiPermissible: null,
    });
  });
});
