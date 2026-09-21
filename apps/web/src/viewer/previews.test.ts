import { describe, expect, it } from 'vitest';
import type { DesignVariant } from '@pingala/schema';
import withPreviews from '@fixtures/DesignVariant/valid/with-massing-previews.json';
import { fixtures } from '@/api/fixtures';
import { mockPreviews } from '@/api/mockPreviews';
import { previewCaption, summaryNumbers } from '@/steps/shared/labels';
import { variantForPreview } from './previews';

const fixture = () => structuredClone(withPreviews) as unknown as DesignVariant;
type Previews = NonNullable<DesignVariant['previews']>;

const plateArea = (b: DesignVariant['buildings'][number]) => {
  const ring = b.footprint.coordinates[0];
  let sum = 0;
  for (let i = 0; i < ring.length - 1; i++) {
    const [x1 = 0, y1 = 0] = ring[i] ?? [];
    const [x2 = 0, y2 = 0] = ring[i + 1] ?? [];
    sum += x1 * y2 - x2 * y1;
  }
  return Math.abs(sum) / 2;
};

describe('massing previews (RFC-0018)', () => {
  it('leaves a design without previews untouched', () => {
    const variant = fixtures.variants()[0]!;
    expect(variant.previews).toBeUndefined();
    expect(variantForPreview(variant, 'max_height')).toBe(variant);
    expect(previewCaption(variant, 'max_height', 'metric')).toBe('');
  });

  it('merges preview buildings with the design by id, keeping use and rules', () => {
    const variant = fixture();
    const shown = variantForPreview(variant, 'max_height');
    const previews = variant.previews as Previews;
    expect(shown.buildings.map((b) => b.id)).toEqual(
      previews.max_height.buildings.map((b) => b.id),
    );
    const original = variant.buildings[1]!;
    const merged = shown.buildings.find((b) => b.id === original.id)!;
    const preview = previews.max_height.buildings.find((b) => b.id === original.id)!;
    expect(merged.floors).toBe(preview.floors);
    expect(merged.height_m).toBe(preview.height_m);
    expect(merged.footprint).toEqual(preview.footprint);
    expect(merged.use).toBe(original.use);
    expect(merged.rule_refs).toEqual(original.rule_refs);
    expect(merged.facade).toEqual(original.facade);
    // the design itself is not changed, and the viewer re-bakes its shadows
    expect(variant.buildings[1]).toEqual(original);
    expect(shown.content_hash).not.toBe(variant.content_hash);
    expect(shown.id).toBe(variant.id);
  });

  it('keeps only the buildings the preview lists', () => {
    const variant = fixture();
    const previews = variant.previews as Previews;
    previews.max_footprint.buildings = previews.max_footprint.buildings.slice(0, 3);
    previews.max_footprint.buildings.push({
      ...previews.max_footprint.buildings[0]!,
      id: 'not-in-design',
    });
    const shown = variantForPreview(variant, 'max_footprint');
    expect(shown.buildings.map((b) => b.id)).toEqual(
      variant.buildings.slice(0, 3).map((b) => b.id),
    );
  });

  it('takes a podium and its base from the preview', () => {
    const variant = fixture();
    const previews = variant.previews as Previews;
    const first = previews.max_height.buildings[0]!;
    previews.max_height.buildings[0] = { ...first, structure: 'podium', height_m: 6, floors: 2 };
    previews.max_height.buildings[1] = { ...previews.max_height.buildings[1]!, base_m: 6 };
    const shown = variantForPreview(variant, 'max_height');
    expect(shown.buildings[0]!.structure).toBe('podium');
    expect(shown.buildings[1]!.base_m).toBe(6);
    expect(shown.buildings[2]!.base_m).toBeUndefined();
  });

  it('reads FSI and built area from each preview for the summary', () => {
    const variant = fixture();
    const previews = variant.previews as Previews;
    previews.max_height.metrics = {
      ...previews.max_height.metrics,
      fsi: 1.9,
      built_area_m2: 230_132,
      shortfall_m2: 41_411,
    };
    const numbers = (key: 'as_designed' | 'max_height' | 'max_footprint') =>
      summaryNumbers(variantForPreview(variant, key), 'metric').map((n) => n.value);
    expect(numbers('as_designed')).toEqual(['FSI 2.3', '27.2 ha', '6%']);
    expect(numbers('max_footprint')).toEqual(['FSI 2.3', '27.2 ha', '6%']);
    expect(numbers('max_height')).toEqual(['FSI 1.9', '23 ha', '6%']);
    expect(variantForPreview(variant, 'as_designed').buildings).toBe(variant.buildings);
  });

  it('says floors and coverage per preview', () => {
    const variant = fixture();
    expect(previewCaption(variant, 'as_designed', 'metric')).toBe('2–6 floors · 56% coverage');
    expect(previewCaption(variant, 'max_height', 'metric')).toBe('4–12 floors · 28% coverage');
    expect(previewCaption(variant, 'max_footprint', 'metric')).toBe('1–5 floors · 77% coverage');
  });

  it('names the area a height cap keeps off the site', () => {
    const variant = fixture();
    const previews = variant.previews as Previews;
    previews.max_height.metrics = {
      ...previews.max_height.metrics,
      floors_min: 12,
      floors_max: 12,
      shortfall_m2: 41_411,
    };
    expect(previewCaption(variant, 'max_height', 'metric')).toBe(
      '12 floors · 28% coverage · 41,400 m² not placed (height caps)',
    );
    expect(previewCaption(variant, 'max_height', 'imperial')).toBe(
      '12 floors · 28% coverage · 445,744 sq ft not placed (height caps)',
    );
  });

  it('says once when all three are the same', () => {
    const variant = fixture();
    const previews = variant.previews as Previews;
    const same = { floors_min: 10, floors_max: 10 };
    previews.as_designed = { ...previews.as_designed, ...same };
    previews.max_height.metrics = { ...previews.max_height.metrics, ...same };
    previews.max_footprint.metrics = { ...previews.max_footprint.metrics, ...same };
    for (const key of ['as_designed', 'max_height', 'max_footprint'] as const) {
      expect(previewCaption(variant, key, 'metric')).toBe(
        'Same in all three: every plot is at its height cap',
      );
    }
  });
});

describe('mock massing previews', () => {
  it('keeps the built-up area and gives each preview its massing', () => {
    const variant = fixtures.variants()[0]!;
    const previews = mockPreviews(variant);
    for (const key of ['max_height', 'max_footprint'] as const) {
      const m = previews[key].metrics;
      expect(m.fsi).toBe(variant.metrics.fsi_achieved);
      expect(m.built_area_m2).toBe(variant.metrics.built_area_m2);
      expect(previews[key].buildings.map((b) => b.id)).toEqual(variant.buildings.map((b) => b.id));
    }
    const volume = (v: DesignVariant) =>
      v.buildings.reduce((s, b) => s + plateArea(b) * b.floors, 0);
    const designed = volume(variant);
    const withPreviewData = { ...variant, previews };
    const tall = volume(variantForPreview(withPreviewData, 'max_height'));
    const wide = volume(variantForPreview(withPreviewData, 'max_footprint'));
    expect(tall / designed).toBeCloseTo(1, 2);
    expect(wide / designed).toBeCloseTo(1, 2);
    expect(previews.max_height.metrics.coverage).toBeLessThan(previews.as_designed.coverage);
    expect(previews.max_footprint.metrics.coverage).toBeGreaterThan(previews.as_designed.coverage);
    expect(previews.max_height.metrics.floors_max).toBe((previews.as_designed.floors_max ?? 0) * 2);
  });
});
