import type { DesignVariant, PreviewMetrics } from '@pingala/schema';

/**
 * Massing previews (RFC-0019, UPS 1.10.0): three massings of the same built-up area. "As designed"
 * is the variant's own buildings; "Max height" puts every building at its height cap on the
 * smallest plate; "Max footprint" fills the buildable area at the lowest heights. A view toggle
 * only: nothing here changes the design.
 */
export type PreviewKey = 'as_designed' | 'max_height' | 'max_footprint';

export const PREVIEW_KEYS: readonly PreviewKey[] = ['as_designed', 'max_height', 'max_footprint'];

type Previews = NonNullable<DesignVariant['previews']>;

/** The totals of one preview (undefined when the design carries no previews). */
export function previewMetrics(
  variant: DesignVariant,
  key: PreviewKey,
): PreviewMetrics | undefined {
  const previews = variant.previews;
  if (!previews) return undefined;
  return key === 'as_designed' ? previews.as_designed : previews[key].metrics;
}

/**
 * The variant as the chosen preview shows it: a shallow copy whose buildings are the preview's
 * (the preview list decides which buildings exist), each merged by id with the design's building
 * so use, typology, facade and rule references stay; FSI and built area come from the preview.
 * `content_hash` gets the preview key so the viewer re-bakes its shadows. Without previews (or
 * for "As designed" with no preview geometry) the design's own buildings are kept.
 */
export function variantForPreview(variant: DesignVariant, key: PreviewKey): DesignVariant {
  const previews: Previews | undefined = variant.previews;
  const metrics = previewMetrics(variant, key);
  if (!previews || !metrics) return variant;
  const withMetrics = {
    ...variant.metrics,
    fsi_achieved: metrics.fsi,
    built_area_m2: metrics.built_area_m2,
  };
  if (key === 'as_designed') return { ...variant, metrics: withMetrics };

  const original = new Map(variant.buildings.map((b) => [b.id, b]));
  const buildings = previews[key].buildings.flatMap((p) => {
    const b = original.get(p.id);
    if (!b) return [];
    const merged: DesignVariant['buildings'][number] = {
      ...b,
      parcel_id: p.parcel_id,
      footprint: p.footprint,
      height_m: p.height_m,
      floors: p.floors,
    };
    // podium and base come from the preview only (a preview may drop or add a base)
    delete merged.base_m;
    delete merged.structure;
    if (p.base_m !== undefined) merged.base_m = p.base_m;
    if (p.structure !== undefined) merged.structure = p.structure;
    return [merged];
  });
  return {
    ...variant,
    buildings,
    metrics: withMetrics,
    content_hash: `${variant.content_hash}:${key}`,
  };
}
