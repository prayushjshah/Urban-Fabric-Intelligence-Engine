import type { BriefGap, BriefGapItem, DesignIntent, DesignVariant } from './types';

const STREET_CLAUSE = 'Reg. 19(2), Table No 6; Reg. 19(3)(b)(i)';
const PARKING_CLAUSE = 'Reg. 44(2), Table No 21, Sr. 1(i)';

/**
 * Mock of `GET /variants/{id}/brief-gap` (the intent service's asked-vs-delivered). A brief read as
 * tall (headline height "high"), or `?mock=gap`, gets the tower district of the investor demo:
 * 40-storey towers held to the height DCPR Reg. 19 allows on car-free lanes, parking DCPR still
 * requires, and a central park and trees that were delivered. Numbers come from the design.
 */
export function mockBriefGap(
  intent: DesignIntent,
  variant: DesignVariant,
  force = false,
): BriefGap {
  const base = { intent_id: intent.id, variant_id: variant.id };
  if (!force && intent.headline.height.value !== 'high') {
    return { ...base, headline: null, limited: 0, items: [] };
  }
  const buildings = variant.buildings.filter((b) => b.structure !== 'podium');
  const floors = Math.max(...buildings.map((b) => b.floors));
  const top = Math.max(...buildings.map((b) => b.height_m));
  const height = `${Math.round(top * 10) / 10}`;
  const spaces = variant.metrics.parking_provided.toLocaleString('en-GB');
  const open = Math.round(variant.metrics.open_space_ratio * 100);
  const items: BriefGapItem[] = [
    {
      topic: 'height',
      asked: '40-storey towers',
      delivered: `up to ${floors} floors (${height} m)`,
      status: 'limited',
      text:
        `You asked for 40-storey towers. Here the rules allow about ${floors} floors: DCPR ` +
        'Reg. 19(2), Table No 6 asks for an 18 m access street for that height, and the ' +
        `car-free lanes are 6.6 m wide. So towers stop at ${height} m.`,
      reason: {
        kind: 'road_width_min',
        source: 'code',
        code_ref: {
          pack: 'dcpr',
          clause: STREET_CLAUSE,
          rule_id: 'dcpr.19.table6.min_road_width',
        },
        review_status: 'needs_expert_review',
      },
    },
    {
      topic: 'cars',
      asked: 'No cars',
      delivered: `car-free streets, ${spaces} parking spaces off-street`,
      status: 'limited',
      text:
        `No cars: the streets inside are car-free. DCPR ${PARKING_CLAUSE} still requires ` +
        `parking for the homes, so ${spaces} spaces sit underground and in podiums, none on ` +
        'the streets.',
      reason: {
        kind: 'parking_min',
        source: 'code',
        code_ref: {
          pack: 'dcpr',
          clause: PARKING_CLAUSE,
          rule_id: 'dcpr.44.2.table21.residential_tenements_per_space',
        },
        review_status: 'needs_expert_review',
      },
    },
    open >= 25
      ? {
          topic: 'open_space',
          asked: 'A big central park',
          delivered: `${open}% open space`,
          status: 'met',
          text: `A big central park: ${open}% of the site is open space, with a park at the centre.`,
        }
      : {
          topic: 'open_space',
          asked: 'A big central park',
          delivered: `${open}% open space`,
          status: 'limited',
          text: `A big central park: the site has room for ${open}% open space here.`,
        },
  ];
  const limited = items.filter((i) => i.status === 'limited').length;
  return { ...base, headline: items[0]?.text ?? null, limited, items };
}
