import type { DesignVariant, OptionSummary } from '@/api';
import { variantOptionFacts } from '@/api/variantOption';
import { breaksRulesText } from '@/features/violations/group';

/** Scores shown on a card: 0–100, rounded (ui-disclosure.md: rounded, labelled numbers). */
export const score = (x: number | null | undefined) => Math.round((x ?? 0) * 100);

export const SUB_SCORES = [
  { key: 'yield', label: 'Yield' },
  { key: 'walkability', label: 'Walkability' },
  { key: 'character_match', label: 'Character' },
] as const;

const nf1 = new Intl.NumberFormat('en', { maximumFractionDigits: 1, minimumFractionDigits: 1 });

export function intensityText(option: OptionSummary): string {
  const allowed = option.fsi_permissible ? ` of ${nf1.format(option.fsi_permissible)} allowed` : '';
  return `FSI ${nf1.format(option.fsi_achieved)}${allowed}`;
}

export function rulesText(option: OptionSummary): string {
  if (!option.passed) return breaksRulesText(option.violations);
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
  return {
    ...option,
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
    option.passed ? null : rulesText(option).toLowerCase(),
  ]
    .filter(Boolean)
    .join(', ');
}
