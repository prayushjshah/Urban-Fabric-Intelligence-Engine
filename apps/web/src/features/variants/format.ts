import type { DesignVariant, OptionBaseline, OptionSummary } from '@/api';
import { variantOptionFacts } from '@/api/variantOption';
import { baselineName, breaksRulesText, isExplore } from '@/features/violations/group';

/** Scores shown on a card: 0–100, rounded (ui-disclosure.md: rounded, labelled numbers). */
export const score = (x: number | null | undefined) => Math.round((x ?? 0) * 100);

export const SUB_SCORES = [
  { key: 'yield', label: 'Yield' },
  { key: 'walkability', label: 'Walkability' },
  { key: 'character_match', label: 'Character' },
] as const;

const nf1 = new Intl.NumberFormat('en', { maximumFractionDigits: 1, minimumFractionDigits: 1 });

/** Explore mode: the option's baseline (the code it is reported against), if any. */
const exploreBaseline = (option: OptionSummary): OptionBaseline | null =>
  isExplore(option) ? (option.baseline ?? null) : null;

/**
 * "FSI 1.4 of 2.4 allowed" (Comply). In Explore mode the code is not applied, so its FSI is a
 * reference, never an allowance of this design: "FSI 3.1 · DCPR 2034 allows 2.4 · +29%".
 */
export function intensityText(option: OptionSummary): string {
  const fsi = `FSI ${nf1.format(option.fsi_achieved)}`;
  if (isExplore(option)) {
    const baseline = exploreBaseline(option);
    const permissible = baseline?.fsi_permissible;
    if (!baseline || !permissible) return fsi;
    const delta = Math.round((option.fsi_achieved / permissible - 1) * 100);
    const share = delta > 0 ? ` · +${delta}%` : '';
    return `${fsi} · ${baselineName(baseline)} allows ${nf1.format(permissible)}${share}`;
  }
  const allowed = option.fsi_permissible ? ` of ${nf1.format(option.fsi_permissible)} allowed` : '';
  return `${fsi}${allowed}`;
}

/** Whether an Explore option goes beyond the code it is reported against. */
export const beyondBaseline = (option: OptionSummary): boolean =>
  exploreBaseline(option)?.status === 'exceeds';

/**
 * The option against the rules in plain words. Breaking a safety floor or the designer's own
 * limit always comes first. An Explore option is never said to keep a code it goes beyond.
 */
export function rulesText(option: OptionSummary): string {
  if (!option.passed) return breaksRulesText(option.violations);
  const baseline = exploreBaseline(option);
  if (baseline) {
    const name = baselineName(baseline);
    if (baseline.status === 'exceeds') {
      const n = baseline.items;
      return `Beyond ${name} · ${n === 1 ? '1 rule' : `${n} rules`}`;
    }
    const unchecked = option.unchecked ?? 0;
    if (unchecked > 0)
      return `Within ${name} · ${unchecked === 1 ? '1 rule' : `${unchecked} rules`} not checked`;
    return `Within ${name}`;
  }
  // RFC-0015: rules that could not be checked are neither kept nor broken
  const unchecked = option.unchecked ?? 0;
  if (unchecked > 0)
    return unchecked === 1 ? '1 rule not checked' : `${unchecked} rules not checked`;
  return 'Keeps every rule';
}

/**
 * Fill facts the options listing left out from the option's own design, once it is loaded:
 * the typed RFC-0008 fields first (`metrics.fsi_permissible`, `scores.open_space`), then the old
 * `block_metrics.option` carrier. What the listing says always wins.
 */
export function withVariantFacts(
  option: OptionSummary,
  variant: DesignVariant | undefined,
): OptionSummary {
  if (!variant) return option;
  const facts = variantOptionFacts(variant);
  const baseline = variant.constraint_report.baseline;
  const mode = option.mode ?? variant.mode;
  return {
    ...option,
    ...(mode ? { mode } : {}),
    ...(option.baseline || !baseline
      ? {}
      : {
          baseline: {
            status: baseline.status,
            ...(baseline.label ? { label: baseline.label } : {}),
            items: baseline.items.length,
            fsi_permissible: baseline.fsi_permissible ?? null,
          },
        }),
    fsi_permissible: option.fsi_permissible ?? facts.fsiPermissible,
    open_space_target: option.open_space_target ?? facts.openSpaceTarget,
    scores: { ...option.scores, open_space: option.scores.open_space ?? facts.openSpaceScore },
  };
}

export function optionName(option: OptionSummary, current: boolean): string {
  const subs = SUB_SCORES.map((s) => `${s.label.toLowerCase()} ${score(option.scores[s.key])}`);
  return [
    option.label,
    current ? 'current design' : null,
    `overall ${score(option.scores.overall)}`,
    ...subs,
    intensityText(option),
    `open space ${score(option.open_space_ratio)}%`,
    !option.passed
      ? rulesText(option).toLowerCase()
      : beyondBaseline(option)
        ? rulesText(option) // keeps the code's name as written ("Beyond DCPR 2034 · 5 rules")
        : null,
  ]
    .filter(Boolean)
    .join(', ');
}
