import type { DesignVariant } from '@pingala/schema';
import type { BuildingUse, SceneColors } from './useSceneColors';

/** Helpers for the viewer's map furniture (north arrow, scale bar, colour key). */

const USE_LABEL: Record<BuildingUse, string> = {
  residential: 'Homes',
  mixed: 'Mixed use',
  commercial: 'Shops and offices',
  civic: 'Civic',
  parking: 'Parking',
};
const USE_ORDER: BuildingUse[] = ['residential', 'mixed', 'commercial', 'civic', 'parking'];

export function legendOf(variant: DesignVariant, colors: SceneColors, existing: boolean) {
  const present = new Set<BuildingUse>(
    variant.buildings.map((b) => (b.structure === 'podium' ? 'parking' : b.use)),
  );
  const items: { key: string; label: string; color: string }[] = USE_ORDER.filter((u) =>
    present.has(u),
  ).map((u) => ({
    key: u,
    label: USE_LABEL[u],
    color: colors.use[u],
  }));
  if (existing) items.push({ key: 'existing', label: 'Existing', color: colors.context });
  return items;
}

const METRES = [5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 5000];
const FEET = [20, 50, 100, 200, 250, 500, 1000, 2000, 5000, 10000];
const FOOT = 0.3048;

/** A round scale length that draws between ~48 and ~120 px. */
export function scaleFor(
  metresPerPixel: number,
  units: 'metric' | 'imperial',
): { px: number; text: string } {
  const unit = units === 'imperial' ? FOOT : 1;
  const steps = units === 'imperial' ? FEET : METRES;
  const target = 110 * metresPerPixel;
  let pick = steps[0] ?? 1;
  for (const s of steps) if (s * unit <= target) pick = s;
  const px = Math.round((pick * unit) / metresPerPixel);
  const text =
    units === 'imperial'
      ? `${pick.toLocaleString('en')} ft`
      : pick >= 1000
        ? `${pick / 1000} km`
        : `${pick} m`;
  return { px, text };
}
