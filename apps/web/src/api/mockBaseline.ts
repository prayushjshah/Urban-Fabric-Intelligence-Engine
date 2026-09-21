import type {
  BaselineReport,
  DesignIntent,
  DesignMode,
  DesignVariant,
  SiteContext,
} from '@pingala/schema';

/**
 * RFC-0018 Explore mode for the in-browser mock. In Explore mode the statutory code is not
 * applied: the design is measured against it (a baseline with deltas) and never labelled as
 * keeping it. Safety floors and the designer's own limits still bind (they stay violations).
 * Comply mode is today's behaviour and is left untouched.
 */

type Violation = DesignVariant['constraint_report']['violations'][number];
type Unchecked = NonNullable<DesignVariant['constraint_report']['unchecked']>[number];
type BaselineItem = BaselineReport['items'][number];
type Pack = BaselineReport['pack'];

/** Short names the reports use ("DCPR 2034"), as the server's `baseline.label`. */
export const BASELINE_LABELS: Record<Pack, string> = {
  dcpr: 'DCPR 2034',
  udcpr: 'UDCPR 2020',
  gdcr: 'GDCR 2017',
  generic: 'generic limits',
};

const nf = new Intl.NumberFormat('en', { maximumFractionDigits: 1, minimumFractionDigits: 1 });
const r3 = (x: number) => Math.round(x * 1000) / 1000;

const isCode = (v: { source?: string; code_ref?: unknown }) =>
  v.source === 'code' || (v.source === undefined && v.code_ref !== undefined);

/** The mode a new record takes: its intent's, else comply (records made before RFC-0018). */
export const modeOf = (record: { mode?: DesignMode } | null | undefined): DesignMode =>
  record?.mode === 'explore' ? 'explore' : 'comply';

function itemFromViolation(v: Violation): BaselineItem {
  const delta = r3(v.actual - v.limit);
  return {
    constraint_id: v.constraint_id,
    message: v.message,
    actual: v.actual,
    limit: v.limit,
    delta,
    ...(v.limit !== 0 ? { delta_share: r3(delta / v.limit) } : {}),
    ...(v.element_ids ? { element_ids: v.element_ids } : {}),
    ...(v.kind ? { kind: v.kind } : {}),
    ...(v.outcome ? { outcome: v.outcome } : {}),
    ...(v.unit ? { unit: v.unit } : {}),
    ...(v.code_ref ? { code_ref: v.code_ref } : {}),
    ...(v.review_status ? { review_status: v.review_status } : {}),
  };
}

/** The site's code limits the mock can measure on a design (FSI and height). */
function measuredItems(variant: DesignVariant, site: SiteContext, label: string): BaselineItem[] {
  const tallest = Math.max(0, ...variant.buildings.map((b) => b.height_m));
  const items: BaselineItem[] = [];
  for (const c of site.hard_constraints) {
    if (c.provenance.source !== 'code') continue;
    const limit = Number(c.value);
    const actual =
      c.kind === 'fsi_max'
        ? variant.metrics.fsi_achieved
        : c.kind === 'height_max'
          ? tallest
          : null;
    if (actual === null || !(actual > limit)) continue;
    const delta = r3(actual - limit);
    const share = limit !== 0 ? r3(delta / limit) : undefined;
    const clause = c.provenance.code_ref?.clause;
    const where = clause ? `${label} ${clause}` : label;
    const pct = share !== undefined ? ` · +${Math.round(share * 100)}%` : '';
    items.push({
      constraint_id: c.id,
      message:
        c.kind === 'fsi_max'
          ? `FSI ${nf.format(actual)} · ${where} allows ${nf.format(limit)} here${pct}.`
          : `Tallest building ${nf.format(actual)} m · ${where} allows ${nf.format(limit)} m here${pct}.`,
      actual: r3(actual),
      limit,
      delta,
      ...(share !== undefined ? { delta_share: share } : {}),
      kind: c.kind,
      outcome: 'above_max',
      unit: c.kind === 'height_max' ? 'm' : 'ratio',
      ...(c.provenance.code_ref ? { code_ref: c.provenance.code_ref } : {}),
      ...(c.review_status ? { review_status: c.review_status } : {}),
    });
  }
  return items;
}

/**
 * Re-report a design made in Explore mode: code rules move from the violations into the
 * baseline (with their deltas); only safety floors and the designer's own limits decide `passed`.
 */
export function exploreVariant(
  variant: DesignVariant,
  site: SiteContext | null | undefined,
): DesignVariant {
  const report = variant.constraint_report;
  const codeBroken = report.violations.filter(isCode);
  const floors = report.violations.filter((v) => !isCode(v));
  const codeUnchecked: Unchecked[] = (report.unchecked ?? []).filter(isCode);
  const otherUnchecked = (report.unchecked ?? []).filter((u) => !isCode(u));
  const pack = site?.code_pack?.id;
  let baseline: BaselineReport | undefined;
  if (site && pack && pack !== 'generic') {
    const label = BASELINE_LABELS[pack] ?? pack.toUpperCase();
    const items = [...codeBroken.map(itemFromViolation), ...measuredItems(variant, site, label)];
    const fsiRules = site.hard_constraints
      .filter((c) => c.kind === 'fsi_max' && c.provenance.source === 'code')
      .map((c) => Number(c.value));
    baseline = {
      pack,
      label,
      status: items.length ? 'exceeds' : 'within',
      items,
      ...(codeUnchecked.length
        ? {
            unchecked: codeUnchecked.map((u) => {
              const rest = { ...u };
              delete rest.source;
              return rest;
            }),
          }
        : {}),
      ...(fsiRules.length ? { fsi_permissible: Math.min(...fsiRules) } : {}),
    };
  }
  const metrics = { ...variant.metrics };
  delete metrics.fsi_permissible;
  return {
    ...variant,
    mode: 'explore',
    // Explore: the design was not checked against the code's FSI (the baseline carries it)
    metrics,
    constraint_report: {
      passed: floors.length === 0,
      violations: floors,
      ...(otherUnchecked.length ? { unchecked: otherUnchecked } : {}),
      ...(baseline ? { baseline } : {}),
    },
  };
}

/**
 * An intent read in Explore mode: code clashes are reported against the baseline (never "the
 * local rule wins"), and the FSI target says how it was found, with the questions that would
 * sharpen it (RFC-0018 `massing.fsi_basis`).
 */
export function exploreIntent(intent: DesignIntent, site: SiteContext | null | undefined): void {
  intent.mode = 'explore';
  const pack = site?.code_pack?.id;
  const label = pack && pack !== 'generic' ? (BASELINE_LABELS[pack] ?? pack) : null;
  intent.conflicts = intent.conflicts.map((c) =>
    c.kind === 'brief_vs_code' && c.resolution === 'auto_resolved_by_constraint'
      ? {
          ...c,
          resolution: 'reported_as_baseline',
          message: `${c.message.replace(/ Lanes will be [^.]+\.$/, '')} Explore mode: the code is not applied here; the design is reported against it.`,
        }
      : c,
  );
  const target = intent.massing.fsi_target?.value ?? 2.3;
  const fsiRule = site?.hard_constraints.find(
    (c) => c.kind === 'fsi_max' && c.provenance.source === 'code',
  );
  intent.massing.fsi_basis = {
    tier: 'secondary',
    chain: [
      {
        tier: 'primary',
        key: 'brief_amount',
        status: 'no_data',
        note: 'The brief names no floor area, number of homes or FSI.',
        ask: 'Roughly how much floor area, or how many homes, should the site hold?',
      },
      {
        tier: 'secondary',
        key: 'named_character',
        status: 'used',
        value: target,
        unit: 'ratio',
        note: `The places your brief is closest to are built at about FSI ${nf.format(target)}.`,
      },
      {
        tier: 'context',
        key: 'surroundings',
        status: 'no_data',
        note: 'The built intensity around the site is not measured yet.',
        ask: 'Is the neighbourhood around the site mostly low-rise, mid-rise or towers?',
      },
      ...(fsiRule && label
        ? [
            {
              tier: 'statutory' as const,
              key: 'code_fsi',
              status: 'baseline' as const,
              value: Number(fsiRule.value),
              unit: 'ratio',
              note: `${label} allows FSI ${nf.format(Number(fsiRule.value))} here: reported, not applied.`,
            },
          ]
        : []),
    ],
  };
}
