import type { DesignOption, DesignVariant } from '@pingala/schema';

/**
 * Reads how a design option was made (RFC-0008). UPS 1.3.0 carries it in typed fields
 * (`variant.option`, `scores.open_space`, `metrics.fsi_permissible`); for one release the
 * generator also dual-writes the older `metrics.block_metrics.option` carrier. Typed fields win;
 * the carrier is the fallback for variants made before 1.3.0.
 */

/** The pre-1.3.0 carrier in `metrics.block_metrics.option`. */
export interface LegacyOptionMeta {
  method?: string;
  label: string;
  index: number;
  base_seed: number;
  genome: Record<string, number>;
  params: Record<string, number>;
  open_space_score?: number | null;
  open_space_target?: number | null;
  fsi_permissible?: number | null;
  front?: number | null;
  set_id?: string;
  origin?: DesignOption['origin'];
}

export interface VariantOptionFacts {
  option: DesignOption | null;
  openSpaceScore: number | null;
  /** Only in the legacy carrier: the open space share the score is measured against. */
  openSpaceTarget: number | null;
  fsiPermissible: number | null;
}

const num = (x: unknown): number | null => (typeof x === 'number' && Number.isFinite(x) ? x : null);

export function legacyOptionMeta(variant: DesignVariant): LegacyOptionMeta | null {
  const bm = variant.metrics.block_metrics as Record<string, unknown> | undefined;
  const option = bm?.['option'];
  return option && typeof option === 'object' ? (option as LegacyOptionMeta) : null;
}

/** A typed `DesignOption` from the legacy carrier (`front: null` becomes "not ranked"). */
function fromLegacy(meta: LegacyOptionMeta): DesignOption {
  const front = num(meta.front);
  return {
    label: meta.label,
    index: meta.index,
    base_seed: meta.base_seed,
    genome: meta.genome ?? {},
    params: meta.params ?? {},
    ...(meta.set_id ? { set_id: meta.set_id } : {}),
    ...(meta.origin ? { origin: meta.origin } : {}),
    ...(front !== null && front >= 1 ? { front } : {}),
    ...(meta.method ? { method: meta.method } : {}),
  };
}

export function variantOptionFacts(variant: DesignVariant): VariantOptionFacts {
  const legacy = legacyOptionMeta(variant);
  return {
    option: variant.option ?? (legacy ? fromLegacy(legacy) : null),
    openSpaceScore: num(variant.scores.open_space) ?? num(legacy?.open_space_score),
    openSpaceTarget: num(legacy?.open_space_target),
    fsiPermissible: num(variant.metrics.fsi_permissible) ?? num(legacy?.fsi_permissible),
  };
}
