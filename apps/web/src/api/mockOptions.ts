import type { DesignIntent, DesignOption, DesignVariant, SiteContext } from '@pingala/schema';
import { mockPreviews } from './mockPreviews';
import type { OptionSummary, OptionsListing } from './types';
import { variantOptionFacts, type LegacyOptionMeta } from './variantOption';

/**
 * Mock design options (US4) for the in-browser API. The real generator runs a seeded NSGA-II on
 * the own kernel (services/generator/src/pingala_generator/optimiser.py); the mock varies the
 * fixture design per option and scores it with the same rules (scoring/__init__.py), so the
 * gallery and compare views see the same shapes and orderings in both modes.
 */

/** Weights of the overall score (same as the generator's `scoring.WEIGHTS`). */
export const OPTION_WEIGHTS = {
  yield: 0.3,
  character_match: 0.3,
  walkability: 0.25,
  open_space: 0.1,
  daylight_proxy: 0.05,
} as const;

type Building = DesignVariant['buildings'][number];

/**
 * Scale a building's height by `factor` above its podium (RFC-0007): a podium keeps its height and
 * a tower keeps standing on it (`height_m` includes `base_m`; `floors` counts floors above it).
 * `round` rounds the new height in metres.
 */
export function scaleBuilding(
  b: Building,
  factor: number,
  round: (m: number) => number = (m) => Math.round(m * 10) / 10,
): Building {
  if (b.structure === 'podium') return { ...b };
  const base = Math.min(Math.max(0, b.base_m ?? 0), b.height_m);
  const height = round(base + (b.height_m - base) * factor);
  return { ...b, height_m: height, floors: Math.max(1, Math.round((height - base) / 3.2)) };
}

type HardConstraint = SiteContext['hard_constraints'][number];
type Violation = DesignVariant['constraint_report']['violations'][number];

/**
 * Where a violated limit came from (RFC-0006), copied from the hard constraint that won:
 * a code rule (with its clause and review status), the designer's own limit, or the site.
 */
export function violationSource(
  c: HardConstraint,
): Pick<Violation, 'source' | 'code_ref' | 'review_status'> {
  const ref = c.provenance.code_ref;
  if (c.provenance.source === 'code' && ref) {
    return {
      source: 'code',
      code_ref: ref,
      ...(c.review_status ? { review_status: c.review_status } : {}),
    };
  }
  return { source: c.provenance.source === 'user' ? 'user' : 'site' };
}

const clamp = (x: number) => Math.max(0, Math.min(1, x));
const r3 = (x: number) => Math.round(x * 1000) / 1000;

/** Deterministic 0–1 value for (seed, salt). */
function unit(seed: number, salt: number): number {
  let h = (seed * 2654435761 + salt * 40503) >>> 0;
  h ^= h >>> 15;
  h = Math.imul(h, 2246822519) >>> 0;
  h ^= h >>> 13;
  return (h % 10_000) / 10_000;
}

const limit = (
  site: SiteContext | null | undefined,
  kind: string,
  pick: 'min' | 'max',
  withCode = true,
) => {
  const values = (site?.hard_constraints ?? [])
    .filter((c) => c.kind === kind && (withCode || c.provenance.source !== 'code'))
    .map((c) => Number(c.value));
  if (!values.length) return null;
  return pick === 'min' ? Math.min(...values) : Math.max(...values);
};

/**
 * One mock option. Index 0 is the design as briefed; others move height and open space within
 * bounds. `breakRule` makes the option exceed the height limit so the UI's "breaks a rule" path
 * can be exercised (`?mock=option-violation`).
 */
export function deriveOption(
  base: DesignVariant,
  intent: DesignIntent,
  site: SiteContext | null | undefined,
  index: number,
  baseSeed: number,
  id: string,
  breakRule = false,
): DesignVariant {
  const seed = baseSeed + index;
  // Hard limits are feasibility filters, as in the kernel: never taller or denser than allowed.
  // RFC-0018 Explore mode: the code is not applied (the design is reported against it later);
  // the designer's own and the site's limits still bind.
  const withCode = intent.mode !== 'explore';
  const permissible = limit(site, 'fsi_max', 'min', withCode);
  const heightCap = limit(site, 'height_max', 'min', withCode);
  const tallestBase = Math.max(1, ...base.buildings.map((b) => b.height_m));
  const cap = Math.min(
    permissible === null ? Infinity : permissible / Math.max(base.metrics.fsi_achieved, 1e-6),
    heightCap === null ? Infinity : heightCap / tallestBase,
  );
  const heightFactor = Math.min(index === 0 ? 1 : 0.8 + 0.45 * unit(seed, 1), cap);
  const openShift = index === 0 ? 0 : (unit(seed, 2) - 0.35) * 0.08;
  const grainShift = index === 0 ? 0 : (unit(seed, 3) - 0.5) * 0.2;

  const buildings = base.buildings.map((b) =>
    scaleBuilding(b, heightFactor, (m) => Math.floor(m * 10) / 10),
  );
  const fsi = Math.floor(base.metrics.fsi_achieved * heightFactor * 1000) / 1000;
  const openRatio = r3(clamp(base.metrics.open_space_ratio + openShift));

  const target = intent.massing.fsi_target?.value ?? 1.5;
  const openTarget = Math.max(
    limit(site, 'open_space_min', 'max') ?? 0,
    intent.open_space.ratio?.value ?? 0.1,
  );
  const meanHeight = buildings.reduce((sum, b) => sum + b.height_m, 0) / (buildings.length || 1);
  const adherence = (actual: number, goal: number) =>
    clamp(1 - Math.abs(actual - goal) / Math.max(goal, 1e-6));

  const parts = {
    yield: clamp(fsi / (permissible ?? target)),
    walkability: clamp(base.scores.walkability + grainShift * 0.5),
    character_match:
      (adherence(fsi, permissible === null ? target : Math.min(target, permissible)) +
        adherence(openRatio, intent.open_space.ratio?.value ?? 0.1) +
        adherence(meanHeight, intent.massing.height_mean?.value ?? 12)) /
      3,
    daylight_proxy: clamp(base.scores.daylight_proxy - (heightFactor - 1) * 0.6),
    open_space: openTarget > 0 ? clamp(openRatio / openTarget) : 1,
  };
  const overall =
    OPTION_WEIGHTS.yield * parts.yield +
    OPTION_WEIGHTS.character_match * parts.character_match +
    OPTION_WEIGHTS.walkability * parts.walkability +
    OPTION_WEIGHTS.open_space * parts.open_space +
    OPTION_WEIGHTS.daylight_proxy * parts.daylight_proxy;

  const tallest = Math.max(0, ...buildings.map((b) => b.height_m));
  const heightRule = site?.hard_constraints.find((c) => c.kind === 'height_max');
  const over = breakRule && heightRule ? Math.max(Number(heightRule.value) + 6, tallest) : null;
  if (over !== null && buildings[0]) {
    buildings[0] = { ...buildings[0], height_m: over, floors: Math.round(over / 3.2) };
  }

  const params: Record<string, number> =
    index === 0
      ? {}
      : {
          '/massing/height_mean': Math.round(meanHeight * 10) / 10,
          '/open_space/ratio': r3(clamp((intent.open_space.ratio?.value ?? 0.1) + openShift)),
        };
  // RFC-0008: the typed `option` (`front` omitted: the mock does not rank fronts) ...
  const option: DesignOption = {
    method: 'mock',
    label: index === 0 ? 'As briefed' : `Option ${index + 1}`,
    index,
    base_seed: baseSeed,
    origin: 'explore',
    genome: index === 0 ? {} : { height: r3(unit(seed, 1)), open_space: r3(unit(seed, 2)) },
    params,
  };
  // ... and, for one release, the old `block_metrics.option` carrier as well (dual write).
  const legacy: LegacyOptionMeta = {
    ...option,
    open_space_score: r3(parts.open_space),
    open_space_target: r3(openTarget),
    fsi_permissible: permissible,
    front: null,
  };

  const derived: DesignVariant = {
    ...base,
    id,
    seed,
    intent_id: intent.id,
    status: 'ready',
    buildings,
    scores: {
      yield: r3(parts.yield),
      walkability: r3(parts.walkability),
      character_match: r3(parts.character_match),
      daylight_proxy: r3(parts.daylight_proxy),
      overall: r3(overall),
      open_space: r3(parts.open_space),
    },
    metrics: {
      ...base.metrics,
      fsi_achieved: fsi,
      built_area_m2: Math.round(base.metrics.built_area_m2 * heightFactor),
      open_space_ratio: openRatio,
      ...(permissible === null ? {} : { fsi_permissible: permissible }),
      block_metrics: {
        ...(base.metrics.block_metrics ?? {}),
        option: legacy,
      } as Record<string, unknown>,
    },
    option,
    constraint_report:
      over !== null && heightRule
        ? {
            passed: false,
            violations: [
              {
                constraint_id: heightRule.id,
                message: `The tallest building (${over.toFixed(1)} m) is above the ${Number(heightRule.value)} m limit.`,
                actual: over,
                limit: Number(heightRule.value),
                element_ids: buildings[0] ? [buildings[0].id] : [],
                kind: 'height_max',
                outcome: 'above_max',
                unit: 'm',
                ...violationSource(heightRule),
              },
            ],
          }
        : { passed: true, violations: [] },
  };
  // RFC-0018: the option's own massing previews (same built-up area as the option)
  return base.previews ? { ...derived, previews: mockPreviews(derived) } : derived;
}

/**
 * Gallery facts for one option (mirrors the generator's `optimiser.summary`). Reads the typed
 * RFC-0008 fields first and the `block_metrics.option` carrier only as a fallback.
 */
export function optionSummary(variant: DesignVariant): OptionSummary {
  const facts = variantOptionFacts(variant);
  const option = facts.option;
  const baseline = variant.constraint_report.baseline;
  return {
    variant_id: variant.id,
    label: option?.label ?? 'Option',
    index: option?.index ?? 0,
    as_briefed: !option || Object.keys(option.params).length === 0,
    seed: variant.seed,
    scores: { ...variant.scores, open_space: facts.openSpaceScore },
    fsi_achieved: variant.metrics.fsi_achieved,
    fsi_permissible: facts.fsiPermissible,
    open_space_ratio: variant.metrics.open_space_ratio,
    open_space_target: facts.openSpaceTarget,
    built_area_m2: variant.metrics.built_area_m2,
    buildings: variant.buildings.length,
    passed: variant.constraint_report.passed,
    violations: variant.constraint_report.violations.length,
    front: option?.front ?? null,
    changes: Object.entries(option?.params ?? {}).map(([path, value]) => ({ path, value })),
    ...(variant.mode ? { mode: variant.mode } : {}),
    ...(baseline
      ? {
          baseline: {
            status: baseline.status,
            ...(baseline.label ? { label: baseline.label } : {}),
            items: baseline.items.length,
            fsi_permissible: baseline.fsi_permissible ?? null,
          },
        }
      : {}),
  };
}

/** Gallery order: compliant first, fewer violations, higher overall, then seed. */
export function compareOptions(a: OptionSummary, b: OptionSummary): number {
  return (
    Number(!a.passed) - Number(!b.passed) ||
    a.violations - b.violations ||
    b.scores.overall - a.scores.overall ||
    a.seed - b.seed
  );
}

export function listing(
  jobId: string,
  status: OptionsListing['status'],
  requested: number,
  variants: DesignVariant[],
): OptionsListing {
  const options = variants.map(optionSummary).sort(compareOptions);
  return {
    job_id: jobId,
    status,
    phase:
      status === 'succeeded'
        ? 'done'
        : status === 'running' || status === 'queued'
          ? 'exploring'
          : status,
    label:
      status === 'succeeded'
        ? 'Options ready'
        : `Making options: ${options.length} of ${requested} ready`,
    requested,
    ready: options.length,
    options,
  };
}
