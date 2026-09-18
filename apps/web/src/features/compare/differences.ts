import type { OptionSummary } from '@/api';

/**
 * A short, plain-language difference summary for 2–3 design options (US4 compare view).
 * At most four sentences; only differences big enough to notice are mentioned.
 */

const pct = (x: number) => `${Math.round(x * 100)}%`;
const fsi = (x: number) => `FSI ${x.toFixed(1)}`;

const THRESHOLDS = {
  floorArea: 0.03, // 3% more floor area
  openSpace: 0.01, // one percentage point of the site
  walkability: 0.05,
  character: 0.03,
};

function extremes(
  options: [OptionSummary, ...OptionSummary[]],
  value: (o: OptionSummary) => number,
) {
  let high = options[0];
  let low = options[0];
  for (const o of options) {
    if (value(o) > value(high)) high = o;
    if (value(o) < value(low)) low = o;
  }
  return { high, low };
}

export function differenceSummary(all: OptionSummary[]): string[] {
  const [first, ...rest] = all;
  if (!first || rest.length === 0) return [];
  const options: [OptionSummary, ...OptionSummary[]] = [first, ...rest];
  const pair = options.length === 2;
  const lines: string[] = [];

  const broken = options.filter((o) => !o.passed);
  if (broken.length) {
    const names = broken.map((o) => o.label).join(' and ');
    const rules = broken.reduce((n, o) => n + o.violations, 0);
    lines.push(
      `${names} ${broken.length > 1 ? 'break' : 'breaks'} ${rules === 1 ? 'a local rule' : `${rules} local rules`}; ${
        broken.length === options.length ? 'none of these' : 'the others'
      } can be exported as compliant${broken.length === options.length ? '' : ' as they are'}.`,
    );
  }

  const area = extremes(options, (o) => o.built_area_m2);
  const more =
    area.low.built_area_m2 > 0 ? area.high.built_area_m2 / area.low.built_area_m2 - 1 : 0;
  if (more >= THRESHOLDS.floorArea) {
    const allowed = area.high.fsi_permissible
      ? ` of ${area.high.fsi_permissible.toFixed(1)} allowed`
      : '';
    lines.push(
      pair
        ? `${area.high.label} builds ${pct(more)} more floor area than ${area.low.label} (${fsi(area.high.fsi_achieved)} vs ${area.low.fsi_achieved.toFixed(1)}${allowed}).`
        : `${area.high.label} builds the most floor area (${fsi(area.high.fsi_achieved)}${allowed}); ${area.low.label} the least (${fsi(area.low.fsi_achieved)}).`,
    );
  }

  const open = extremes(options, (o) => o.open_space_ratio);
  if (open.high.open_space_ratio - open.low.open_space_ratio >= THRESHOLDS.openSpace) {
    lines.push(
      pair
        ? `${open.high.label} keeps more open space (${pct(open.high.open_space_ratio)} of the site vs ${pct(open.low.open_space_ratio)}).`
        : `${open.high.label} keeps the most open space (${pct(open.high.open_space_ratio)} of the site).`,
    );
  }

  const walk = extremes(options, (o) => o.scores.walkability);
  if (walk.high.scores.walkability - walk.low.scores.walkability >= THRESHOLDS.walkability) {
    lines.push(
      `${walk.high.label} has shorter blocks and more junctions, so walks are more direct.`,
    );
  }

  const character = extremes(options, (o) => o.scores.character_match);
  if (
    character.high.scores.character_match - character.low.scores.character_match >=
    THRESHOLDS.character
  ) {
    lines.push(`${character.high.label} is closest to the character in your brief.`);
  }

  if (!lines.length) {
    lines.push(
      'These options score within a few points of each other — choose the one you like the look of.',
    );
  }
  return lines.slice(0, 4);
}
