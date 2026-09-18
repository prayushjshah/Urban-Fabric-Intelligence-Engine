import type { OptionSummary } from '@/api';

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
  if (option.passed) return 'Keeps every rule';
  return option.violations === 1 ? 'Breaks 1 rule' : `Breaks ${option.violations} rules`;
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
