import { resolveCoverage } from './mockCoverage';
import type { CodeCheck, CodeInputSpec, CodePack, SiteSuggestions } from './types';

/**
 * Sample building-rule data for mock mode, in the shapes the real site processor returns
 * (`GET /codepacks`, `/sites/{id}/suggestions`, `/sites/{id}/code-check`). Values mirror the
 * DCPR 2034 pack in libs/codepacks/rules/dcpr for the fictitious Mumbai demo site.
 */

const DCPR_INPUTS: CodeInputSpec[] = [
  {
    name: 'area_type',
    description: 'Where the plot is in Greater Mumbai (Table 12 area classes)',
    enum: ['island_city', 'suburbs', 'barc_m_ward', 'akse_marve_erangal_crz'],
    labels: {
      island_city: 'Island City',
      suburbs: 'Suburbs and Extended Suburbs',
      barc_m_ward: 'Area earmarked for BARC in M Ward',
      akse_marve_erangal_crz:
        'Akse, Marve and CRZ-affected Erangal (P/North Ward), excluding gaothan',
    },
  },
  {
    name: 'zone',
    description: 'Land-use zone on the Proposed Land-use Plan (Reg. 34, Table A)',
    enum: [
      'residential',
      'commercial',
      'industrial',
      'sdz',
      'poz',
      'pwfdz',
      'natural_area',
      'green',
      'ndz',
    ],
  },
  {
    name: 'road_width_m',
    description: 'Width of the widest existing/proposed public road the plot abuts, in metres',
    type: 'number',
    derived_from_site: 'Taken from the widest adjacent road you added.',
  },
  {
    name: 'plot_area_m2',
    description: 'Gross plot area in square metres',
    type: 'number',
    derived_from_site: 'Measured from the confirmed site boundary.',
  },
  {
    name: 'building_height_m',
    description: 'Proposed building height in metres (for access and open-space rules)',
    type: 'number',
  },
  {
    name: 'building_type',
    description: 'Building category for access rules',
    enum: ['ordinary', 'high_rise', 'special_assembly'],
  },
  {
    name: 'use',
    description: 'Principal occupancy',
    enum: [
      'residential',
      'commercial',
      'mixed',
      'industrial',
      'educational',
      'medical',
      'assembly',
      'mercantile',
      'other',
    ],
  },
  {
    name: 'plot_width_m',
    description: 'Average plot width (frontage direction), in metres',
    type: 'number',
  },
];

const DISCLAIMER =
  "Machine-encoded from a compiled, non-authoritative text. Always verify against the official Maharashtra Government Gazette notifications. Rules not marked 'verified' need planner review.";

const DCPR_TITLE =
  'Development Control & Promotion Regulations for Greater Mumbai, 2034 (DCPR 2034)';
const GENERIC_TITLE = 'Generic limits (no local code applied)';

export const MOCK_CODE_PACKS: CodePack[] = [
  {
    id: 'dcpr',
    title: DCPR_TITLE,
    version: '2034.2026-05',
    jurisdiction: 'Greater Mumbai',
    inputs: DCPR_INPUTS,
    disclaimer: DISCLAIMER,
  },
  {
    id: 'generic',
    title: GENERIC_TITLE,
    version: '1.0.0',
    jurisdiction: 'Anywhere without a supported local code',
    inputs: [],
  },
];

/**
 * Suggestions for a mock site. Fixture sites are in Mumbai (DCPR); a site drawn on the map
 * (`location`, lon/lat) gets the statutory coverage the site service would resolve there.
 */
/** W2a (RFC-0015): the zone the site service suggests from the land use mapped around it. */
export const MOCK_ZONE_SUGGESTION = {
  value: 'residential',
  label: 'Residential',
  reason:
    'Residential: the land use mapped within 300 m of the site is Residential 81%, Commercial 19% (OpenStreetMap via the Data Hub). Mapped land use stands in for the Development Plan zone; change it here if the plan says otherwise.',
  source: 'data' as const,
};

export function mockSuggestions(siteId: string, location?: [number, number]): SiteSuggestions {
  const jurisdiction = resolveCoverage(...(location ?? [72.840102, 19.119874]));
  if (!jurisdiction.covered && location) {
    return {
      site_id: siteId,
      location: {
        lon: Math.round(location[0] * 1e6) / 1e6,
        lat: Math.round(location[1] * 1e6) / 1e6,
        basis: 'geographic',
      },
      needs_map_pin: false,
      code_pack: {
        id: 'generic',
        title: GENERIC_TITLE,
        available: true,
        reason: jurisdiction.message,
      },
      inputs: {},
      reading_notes: [],
      message: jurisdiction.message,
      jurisdiction,
    };
  }
  const base = dcprSuggestions(siteId);
  return location
    ? {
        ...base,
        location: {
          lon: Math.round(location[0] * 1e6) / 1e6,
          lat: Math.round(location[1] * 1e6) / 1e6,
          basis: 'geographic',
        },
        jurisdiction,
      }
    : { ...base, jurisdiction };
}

function dcprSuggestions(siteId: string): SiteSuggestions {
  return {
    site_id: siteId,
    location: { lon: 72.840102, lat: 19.119874, basis: 'geographic' },
    needs_map_pin: false,
    code_pack: {
      id: 'dcpr',
      title: DCPR_TITLE,
      available: true,
      reason: 'The site looks to be in Greater Mumbai, so DCPR 2034 applies.',
    },
    inputs: {
      area_type: {
        value: 'suburbs',
        label: 'Suburbs and Extended Suburbs',
        reason: 'North or east of Mahim Creek and Sion, so it looks like the Suburbs.',
      },
      zone: MOCK_ZONE_SUGGESTION,
    },
    reading_notes: [],
    message: 'The site looks to be in Greater Mumbai, so DCPR 2034 applies.',
  };
}

const ADVISORIES: CodeCheck['advisories'] = [
  {
    rule_id: 'dcpr.14.a.amenity_area',
    clause: 'Reg. 14(A)(i)-(ii)',
    kind: 'advisory',
    value: 11077,
    unit: 'm2',
    message:
      "About 11077 sq m of land (fronting a public road or with its own right of way) must be handed over to MCGM as amenity space, in addition to the plot's recreational open space.",
  },
  {
    rule_id: 'dcpr.27.1b.los_min_area',
    clause: 'Reg. 27(1)(b)',
    kind: 'advisory',
    value: 125,
    unit: 'm2',
    message: 'Each recreational open space must be at least 125 sq m.',
  },
];

export function mockCodeCheck(
  siteId: string,
  pack: string,
  given: Record<string, unknown>,
  applied: boolean,
  roadWidth: number | null,
): CodeCheck {
  if (pack !== 'dcpr') {
    return {
      site_id: siteId,
      pack: 'generic',
      title: GENERIC_TITLE,
      version: '1.0.0',
      applied,
      complete: true,
      inputs_used: {},
      derived_inputs: {},
      missing_inputs: [],
      advisories: [],
      needs_review: [],
      unmatched: [],
      notice:
        'No local code applied. Only the limits you enter (FSI, height, coverage, setbacks, parking) are applied.',
    };
  }
  const inputs: Record<string, unknown> = { ...given, plot_area_m2: 115770 };
  const derived: Record<string, string> = {
    plot_area_m2: 'Measured from the confirmed site boundary.',
  };
  if (inputs.road_width_m === undefined && roadWidth !== null) {
    inputs.road_width_m = roadWidth;
    derived.road_width_m = 'Taken from the widest adjacent road you added.';
  }
  const missing = DCPR_INPUTS.filter((spec) => inputs[spec.name] === undefined).map((spec) => ({
    ...spec,
    rule_ids: [`dcpr.sample.${spec.name}`],
  }));
  return {
    site_id: siteId,
    pack: 'dcpr',
    title: DCPR_TITLE,
    version: '2034.2026-05',
    applied,
    complete: missing.length === 0,
    inputs_used: inputs,
    derived_inputs: derived,
    missing_inputs: missing,
    unchecked_limits: [
      ...(inputs.zone === undefined
        ? [
            {
              rule_id: 'dcpr.30.table12.permissible_fsi',
              clause: 'Reg. 30(A), Table 12, column 7',
              kind: 'fsi_max',
              needs: ['zone'],
              waiting_for: 'site' as const,
            },
          ]
        : []),
    ],
    advisories: ADVISORIES,
    needs_review: ['dcpr.14.a.amenity_area'],
    unmatched: [],
    notice: DISCLAIMER,
  };
}
