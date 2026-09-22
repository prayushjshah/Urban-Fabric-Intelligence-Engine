import type { DesignIntent } from '@pingala/schema';
import type { ValueOp } from '@/api/valuePatch';

/**
 * Review's read values (FSI, tallest, blocks, open space, car access, uses) as plain rows, each
 * editable in place. Formatting and parsing live here so they can be tested without the UI.
 */

type Provenance = DesignIntent['massing']['fsi_target']['provenance'];

export const TYPOLOGY_OPTIONS = [
  { value: 'auto', label: 'Chosen per block (auto)' },
  { value: 'mixed', label: 'Two best-fitting side by side (mixed)' },
  { value: 'closed_perimeter_block', label: 'Closed perimeter blocks' },
  { value: 'open_perimeter_block', label: 'Open perimeter blocks' },
  { value: 'terrace_row', label: 'Terraces' },
  { value: 'semi_detached', label: 'Semi-detached pairs' },
  { value: 'detached_pavilion', label: 'Detached buildings' },
  { value: 'courtyard_house', label: 'Courtyard houses' },
  { value: 'tower_in_park', label: 'Towers in a park' },
  { value: 'slab', label: 'Slabs' },
  { value: 'point_block_on_podium', label: 'Point blocks on podiums' },
  { value: 'informal_organic', label: 'Fine-grain organic fabric' },
] as const;

export const CAR_OPTIONS = [
  { value: 'none', label: 'None' },
  { value: 'limited', label: 'Limited' },
  { value: 'full', label: 'Full' },
] as const;

export const FLOOR_HEIGHT_M = 3.2;

const nf = (min: number, max: number) =>
  new Intl.NumberFormat('en', { minimumFractionDigits: min, maximumFractionDigits: max });
const nf0 = nf(0, 0);

/** FSI with one or two decimals: 7 → "7.0", 2.35 → "2.35". */
export const formatFsi = (v: number) => nf(1, 2).format(v);

/** Floors in a height (about 3.2 m each), at least 1. */
export const floorsOf = (metres: number) => Math.max(1, Math.round(metres / FLOOR_HEIGHT_M));

/** "200 m (about 63 floors)" */
export const formatHeight = (metres: number) => {
  const floors = floorsOf(metres);
  return `${nf0.format(metres)} m (about ${floors} floor${floors === 1 ? '' : 's'})`;
};

/** Share 0.09 → "9%". */
export const formatPct = (share: number) => `${nf0.format(share * 100)}%`;

export const formatM2 = (m2: number) => `${nf0.format(m2)} m²`;

export function typologyLabel(value: string | undefined): string {
  if (value === 'off') return 'Buildings fill their plots';
  return TYPOLOGY_OPTIONS.find((o) => o.value === (value ?? 'auto'))?.label ?? value ?? '';
}

/** "Barcelona — Eixample" → "Eixample, Barcelona" (place first, as people say it). */
export function placeName(name: string): string {
  const match = /^(.+?)\s+[—–-]\s+(.+)$/.exec(name.trim());
  return match ? `${match[2]}, ${match[1]}` : name.trim();
}

/**
 * A quiet provenance hint: "set by you" (edited here or by chat), "from your brief" (read from
 * it), "from <place>" (the strongest precedent), "from data", "from the building rules" or
 * "a typical starting value".
 */
export function provenanceHint(
  provenance: Provenance | undefined,
  precedents: DesignIntent['precedents'] = [],
): string {
  switch (provenance?.source) {
    case 'user':
      // the intent builder writes "The brief ..." on values the brief states (edits.py reads
      // the note the same way: "from brief" vs "set by you")
      return !provenance.user_ref || /^the brief\b/i.test(provenance.note ?? '')
        ? 'from your brief'
        : 'set by you';
    case 'precedent': {
      const top = [...(provenance.precedent_refs ?? [])].sort((a, b) => b.weight - a.weight)[0];
      const name = top && precedents.find((p) => p.sample_id === top.sample_id)?.name;
      return name ? `from ${placeName(name)}` : 'from data';
    }
    case 'data':
      return 'from data';
    case 'code':
      return 'from the building rules';
    case 'default':
      return 'a typical starting value';
    default:
      return '';
  }
}

/**
 * Parse a typed number, clamped to [min, max]. Accepts "7", "7.0", "1,200", "9%", "200 m".
 * Returns null when nothing numeric was typed.
 */
export function parseNumber(text: string, min: number, max: number): number | null {
  const cleaned =
    text
      .replace(/,/g, '')
      .replace(/[^\d.+-]/g, ' ')
      .trim()
      .split(/\s+/)[0] ?? '';
  if (!cleaned) return null;
  const n = Number(cleaned);
  if (!Number.isFinite(n)) return null;
  return Math.min(max, Math.max(min, n));
}

/** Parse a percent ("9", "9%") into a share clamped to [min, max] (shares). */
export function parsePct(text: string, min: number, max: number): number | null {
  const pct = parseNumber(text, min * 100, max * 100);
  return pct == null ? null : Math.round(pct * 10) / 1000;
}

export interface EditField {
  id: string;
  label: string;
  kind: 'number' | 'select';
  /** The field's starting text (number) or value (select). */
  initial: string;
  unit?: string;
  min?: number;
  max?: number;
  step?: number;
  options?: readonly { value: string; label: string }[];
}

export interface ReadRow {
  key: 'fsi' | 'height' | 'blocks' | 'open' | 'car' | 'uses';
  label: string;
  value: string;
  hint: string;
  fields: EditField[];
  /** The patch for the edited fields, or null when nothing valid changed. */
  toPatch: (values: Record<string, string>) => ValueOp[] | null;
}

const op = (path: string, value: unknown): ValueOp => ({ op: 'replace', path, value });

/** Optional fields a newer schema adds (read defensively until the regenerated types land). */
interface NewerFields {
  blocks?: { corner_chamfer_m?: { value?: number } | number };
  network?: { superblock?: { value?: number } | number };
}

const numberOf = (v: { value?: number } | number | undefined) =>
  typeof v === 'number' ? v : v?.value;

const round = (v: number, digits: number) => Math.round(v * 10 ** digits) / 10 ** digits;

/** The rows Review shows, in reading order. Uses is left out on intents without it. */
export function readRows(intent: DesignIntent): ReadRow[] {
  const { massing, blocks, open_space, mobility, precedents } = intent;
  const hint = (p: Provenance | undefined) => provenanceHint(p, precedents);
  const rows: ReadRow[] = [];

  const fsi = massing.fsi_target.value;
  rows.push({
    key: 'fsi',
    label: 'Built intensity (FSI)',
    value: formatFsi(fsi),
    hint: hint(massing.fsi_target.provenance),
    fields: [
      {
        id: 'fsi',
        label: 'Built intensity (FSI)',
        kind: 'number',
        initial: String(round(fsi, 2)),
        min: 0.1,
        max: 10,
        step: 0.1,
      },
    ],
    toPatch: (v) => {
      const next = parseNumber(v.fsi ?? '', 0.1, 10);
      if (next == null) return null;
      const value = round(next, 2);
      return value === round(fsi, 2) ? null : [op('/massing/fsi_target/value', value)];
    },
  });

  const tallest = massing.height_max.value;
  rows.push({
    key: 'height',
    label: 'Tallest buildings',
    value: formatHeight(tallest),
    hint: hint(massing.height_max.provenance),
    fields: [
      {
        id: 'height',
        label: 'Tallest buildings',
        kind: 'number',
        initial: String(round(tallest, 1)),
        unit: 'm',
        min: 3,
        max: 300,
        step: 1,
      },
    ],
    toPatch: (v) => {
      const next = parseNumber(v.height ?? '', 3, 300);
      if (next == null) return null;
      const value = round(next, 1);
      return value === round(tallest, 1) ? null : [op('/massing/height_max/value', value)];
    },
  });

  const typology = blocks.typology?.value ?? 'auto';
  const sizeMin = blocks.size_min.value;
  const sizeMax = blocks.size_max.value;
  const typical = Math.round(sizeMax);
  const newer = intent as unknown as NewerFields;
  const chamfer = numberOf(newer.blocks?.corner_chamfer_m);
  const superblock = numberOf(newer.network?.superblock);
  const blockParts = [
    typologyLabel(typology).replace(/^./, (c) => c.toLowerCase()),
    Math.round(sizeMin) === Math.round(sizeMax)
      ? `about ${formatM2(sizeMax)}`
      : `${nf0.format(sizeMin)}–${formatM2(sizeMax)}`,
  ];
  if (chamfer != null && chamfer > 0)
    blockParts.push(`chamfered corners ~${nf0.format(chamfer)} m`);
  if (superblock != null && superblock >= 2) {
    const n = Math.round(superblock);
    blockParts.push(`superblocks of ${n} × ${n}`);
  }
  rows.push({
    key: 'blocks',
    label: 'Blocks',
    value: blockParts.join(' · '),
    hint: hint(blocks.typology?.provenance ?? blocks.size_max.provenance),
    fields: [
      {
        id: 'typology',
        label: 'Block type',
        kind: 'select',
        initial: typology,
        options:
          typology === 'off'
            ? [{ value: 'off', label: typologyLabel('off') }, ...TYPOLOGY_OPTIONS]
            : TYPOLOGY_OPTIONS,
      },
      {
        id: 'size',
        label: 'Typical block',
        kind: 'number',
        initial: String(typical),
        unit: 'm²',
        min: 200,
        max: 40000,
        step: 100,
      },
    ],
    toPatch: (v) => {
      const ops: ValueOp[] = [];
      if (v.typology && v.typology !== typology) ops.push(op('/blocks/typology/value', v.typology));
      const size = parseNumber(v.size ?? '', 200, 40000);
      if (size != null && Math.round(size) !== typical) {
        const value = Math.round(size);
        ops.push(op('/blocks/size_max/value', value), op('/blocks/size_min/value', value));
      }
      return ops.length ? ops : null;
    },
  });

  const open = open_space.ratio.value;
  rows.push({
    key: 'open',
    label: 'Open space',
    value: formatPct(open),
    hint: hint(open_space.ratio.provenance),
    fields: [
      {
        id: 'open',
        label: 'Open space',
        kind: 'number',
        initial: String(round(open * 100, 1)),
        unit: '%',
        min: 0,
        max: 90,
        step: 1,
      },
    ],
    toPatch: (v) => {
      const next = parsePct(v.open ?? '', 0, 0.9);
      if (next == null) return null;
      return round(next, 3) === round(open, 3) ? null : [op('/open_space/ratio/value', next)];
    },
  });

  const car = mobility.car_access_level.value;
  rows.push({
    key: 'car',
    label: 'Car access',
    value: (CAR_OPTIONS.find((o) => o.value === car)?.label ?? car).toLowerCase(),
    hint: hint(mobility.car_access_level.provenance),
    fields: [
      { id: 'car', label: 'Car access', kind: 'select', initial: car, options: CAR_OPTIONS },
    ],
    toPatch: (v) =>
      v.car && v.car !== car ? [op('/mobility/car_access_level/value', v.car)] : null,
  });

  const shares = intent.uses?.shares;
  if (shares) {
    const commercial = shares.commercial?.value ?? 0;
    const civic = shares.civic?.value ?? 0;
    const homes = Math.max(0, 1 - commercial - civic);
    rows.push({
      key: 'uses',
      label: 'Uses',
      value: `${formatPct(homes)} homes · ${formatPct(commercial)} commercial · ${formatPct(civic)} civic`,
      hint: hint(shares.commercial?.provenance ?? shares.residential.provenance),
      fields: [
        {
          id: 'commercial',
          label: 'Commercial',
          kind: 'number',
          initial: String(round(commercial * 100, 1)),
          unit: '%',
          min: 0,
          max: 100,
          step: 1,
        },
        {
          id: 'civic',
          label: 'Civic',
          kind: 'number',
          initial: String(round(civic * 100, 1)),
          unit: '%',
          min: 0,
          max: 100,
          step: 1,
        },
      ],
      toPatch: (v) => {
        const c = parsePct(v.commercial ?? '', 0, 1);
        const k = parsePct(v.civic ?? '', 0, 1);
        if (c == null || k == null) return null;
        // homes take the rest: keep the two within 100% together
        const nextCivic = Math.min(k, round(1 - c, 3));
        const ops: ValueOp[] = [];
        if (round(c, 3) !== round(commercial, 3)) ops.push(op('/uses/shares/commercial/value', c));
        if (round(nextCivic, 3) !== round(civic, 3)) {
          ops.push(op('/uses/shares/civic/value', nextCivic));
        }
        return ops.length ? ops : null;
      },
    });
  }
  return rows;
}
