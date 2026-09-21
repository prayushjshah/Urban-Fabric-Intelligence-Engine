import type { DesignVariant } from '@pingala/schema';
import { CODE_PACK_SHORT } from '@/journey/siteRules';

/**
 * Broken rules grouped for the designer (RFC-0006). Code rules group by the clause they come from;
 * the designer's own limits and the site's limits get a group each; a violation without the
 * RFC-0006 fields (older variants) falls back to its plain `message` under "Other rules".
 */

export type Violation = DesignVariant['constraint_report']['violations'][number];

export type ViolationGroupKind = 'code' | 'user' | 'site' | 'other';

export interface ViolationItem {
  /** Plain-language sentence from the engine. */
  message: string;
  /** Buildings the rule is broken on (0 = the whole design). */
  buildings: number;
  /** Code rule whose planner review is known and not yet done. */
  unverified: boolean;
  /** Advanced detail: rule id and the numbers, never shown by default. */
  detail: {
    ruleId: string | null;
    /** e.g. "Design 2.4 m, at least 3.6 m". */
    numbers: string;
  };
}

export interface ViolationGroup {
  key: string;
  kind: ViolationGroupKind;
  /** The clause ("Reg. 41(2)(i)(a), Table A") or a plain group name ("Your limits"). */
  title: string;
  /** The code the clause belongs to ("Mumbai DCPR 2034"), for code groups. */
  source: string | null;
  items: ViolationItem[];
}

const GROUP_TITLES: Record<Exclude<ViolationGroupKind, 'code'>, string> = {
  user: 'Your limits',
  site: 'Site limits',
  other: 'Other rules',
};

const ORDER: Record<ViolationGroupKind, number> = { code: 0, user: 1, site: 2, other: 3 };

const nf = new Intl.NumberFormat('en', { maximumFractionDigits: 2 });

function formatValue(value: number, unit: Violation['unit']): string {
  switch (unit) {
    case 'share':
      return `${nf.format(value * 100)}%`;
    case 'm':
      return `${nf.format(value)} m`;
    case 'spaces_per_100m2':
      return `${nf.format(value)} spaces per 100 m²`;
    default:
      return nf.format(value);
  }
}

/** "Design 2.4 m, at least 3.6 m" — the numbers behind a violation, with its unit. */
export function violationNumbers(v: Violation): string {
  const actual = formatValue(v.actual, v.unit);
  const limit = formatValue(v.limit, v.unit);
  switch (v.outcome) {
    case 'above_max':
      return `Design ${actual}, at most ${limit}`;
    case 'below_min':
      return `Design ${actual}, at least ${limit}`;
    case 'no_matching_case':
      return `Design ${actual}; the rule only covers up to ${limit}`;
    default:
      return `Design ${actual}, limit ${limit}`;
  }
}

function kindOf(v: Violation): ViolationGroupKind {
  if (v.source === 'user') return 'user';
  if (v.source === 'site') return 'site';
  // A code rule needs its clause to be grouped; anything else keeps its message only.
  if (v.code_ref?.clause && (v.source === 'code' || v.source === undefined)) return 'code';
  return 'other';
}

function itemOf(v: Violation, kind: ViolationGroupKind): ViolationItem {
  return {
    message: v.message,
    buildings: new Set(v.element_ids ?? []).size,
    unverified: kind === 'code' && v.review_status !== undefined && v.review_status !== 'verified',
    detail: { ruleId: v.code_ref?.rule_id ?? null, numbers: violationNumbers(v) },
  };
}

/** Group violations by clause; code clauses first (in report order), then limits, then the rest. */
export function groupViolations(violations: readonly Violation[]): ViolationGroup[] {
  const groups = new Map<string, ViolationGroup>();
  for (const v of violations) {
    const kind = kindOf(v);
    const ref = kind === 'code' ? v.code_ref : undefined;
    const key = ref ? `code:${ref.pack}:${ref.clause}` : kind;
    let group = groups.get(key);
    if (!group) {
      group = {
        key,
        kind,
        title: ref ? ref.clause : GROUP_TITLES[kind as Exclude<ViolationGroupKind, 'code'>],
        source: ref ? (CODE_PACK_SHORT[ref.pack] ?? ref.pack.toUpperCase()) : null,
        items: [],
      };
      groups.set(key, group);
    }
    group.items.push(itemOf(v, kind));
  }
  return [...groups.values()].sort((a, b) => ORDER[a.kind] - ORDER[b.kind]);
}

export type Unchecked = NonNullable<DesignVariant['constraint_report']['unchecked']>[number];

/** Older variants (UPS < 1.7.0) carried an unchecked rule as a violation with this message. */
const LEGACY_UNCHECKED = /could not be checked because the site's '([a-z_]+)' is not set/;

/**
 * RFC-0015: a rule a missing site input kept from running is neither broken nor met. Splits the
 * report into what the design breaks and what could not be checked (older variants' unchecked
 * rules, reported as violations, are moved to `unchecked`).
 */
export function splitReport(report: DesignVariant['constraint_report']): {
  broken: Violation[];
  unchecked: Unchecked[];
} {
  const unchecked: Unchecked[] = [...(report.unchecked ?? [])];
  const broken: Violation[] = [];
  for (const v of report.violations) {
    const legacy = v.outcome === 'no_matching_case' ? LEGACY_UNCHECKED.exec(v.message) : null;
    if (legacy?.[1]) {
      unchecked.push({
        constraint_id: v.constraint_id,
        message: v.message,
        needs: [legacy[1]],
        ...(v.code_ref ? { code_ref: v.code_ref } : {}),
      });
    } else {
      broken.push(v);
    }
  }
  return { broken, unchecked };
}

/** "1 rule not checked" / "5 rules not checked" (each entry may stand for several rules). */
export function notCheckedText(unchecked: readonly Unchecked[]): string {
  const count = unchecked.reduce((n, u) => n + (u.rule_count ?? 1), 0);
  return count === 1 ? '1 rule not checked' : `${count} rules not checked`;
}

/** "the site's zone" — what the unchecked rules wait for, in plain words. */
export function notCheckedNeeds(unchecked: readonly Unchecked[]): string {
  const needs = [...new Set(unchecked.flatMap((u) => u.needs))].map((n) => n.replaceAll('_', ' '));
  return needs.length ? `the site's ${needs.join(' and ')}` : 'more site details';
}

/** "Breaks 1 rule" / "Breaks 3 rules". */
export const breaksRulesText = (count: number) =>
  count === 1 ? 'Breaks 1 rule' : `Breaks ${count} rules`;

/** "2 buildings" / "1 building"; empty for design-wide rules. */
export const buildingsText = (count: number) =>
  count === 0 ? '' : count === 1 ? '1 building' : `${count} buildings`;
