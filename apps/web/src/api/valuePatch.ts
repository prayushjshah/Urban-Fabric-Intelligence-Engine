import type { DesignIntent } from '@pingala/schema';

/** One JSON-patch replace of a catalogue parameter's value, e.g. `/massing/fsi_target/value`. */
export interface ValueOp {
  op: 'replace';
  path: string;
  value: unknown;
}

type Provenance = DesignIntent['massing']['fsi_target']['provenance'];

/** Plain names of the parameters Review edits in place (used in change summaries). */
export const VALUE_PATH_LABELS: Record<string, string> = {
  '/massing/fsi_target/value': 'built intensity (FSI)',
  '/massing/height_max/value': 'tallest buildings',
  '/blocks/typology/value': 'block type',
  '/blocks/size_max/value': 'typical block size',
  '/blocks/size_min/value': 'typical block size',
  '/open_space/ratio/value': 'open space',
  '/mobility/car_access_level/value': 'car access',
  '/uses/shares/commercial/value': 'commercial share',
  '/uses/shares/civic/value': 'civic share',
};

const USES_SHARE = /^\/uses\/shares\/(commercial|civic)\/value$/;

const isRecord = (v: unknown): v is Record<string, unknown> =>
  typeof v === 'object' && v !== null && !Array.isArray(v);

/**
 * Apply `replace` ops on parameter values (`…/<param>/value`) to an intent in place, giving each
 * changed parameter `provenance`. A parameter missing under an existing parent (an older intent
 * without `blocks.typology`, or a use share not yet set) is created. When a use share changes,
 * residential takes the rest (1 − commercial − civic). Returns the paths that changed.
 */
export function applyValuePatch(
  intent: DesignIntent,
  ops: readonly ValueOp[],
  provenance: Provenance,
): string[] {
  const changed: string[] = [];
  let usesTouched = false;
  for (const op of ops) {
    if (op.op !== 'replace' || !op.path.endsWith('/value')) continue;
    const parts = op.path.split('/').slice(1, -1);
    const leafKey = parts.pop();
    if (!leafKey || parts.length === 0) continue;
    let parent: unknown = intent;
    for (const key of parts) parent = isRecord(parent) ? parent[key] : undefined;
    if (!isRecord(parent)) continue;
    const existing = parent[leafKey];
    const unit = USES_SHARE.test(op.path) ? { unit: 'share' } : {};
    parent[leafKey] = isRecord(existing)
      ? { ...existing, value: op.value, provenance }
      : { value: op.value, ...unit, provenance };
    if (USES_SHARE.test(op.path)) usesTouched = true;
    changed.push(op.path);
  }
  const shares = intent.uses?.shares;
  if (usesTouched && shares) {
    const commercial = shares.commercial?.value ?? 0;
    const civic = shares.civic?.value ?? 0;
    const rest = Math.round(Math.max(0, 1 - commercial - civic) * 1000) / 1000;
    shares.residential = { ...shares.residential, value: rest, unit: 'share', provenance };
  }
  return changed;
}
