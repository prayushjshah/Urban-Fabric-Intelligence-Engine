import type { SiteJurisdiction } from './types';

/**
 * Mock-mode copy of the site service's statutory coverage registry
 * (services/site/src/pingala_site/jurisdiction.py `COVERAGE` / `resolve`), so a site drawn on the
 * map in mock mode gets the same answer the real service gives. The outlines are the same coarse,
 * hand-traced polygons (lon, lat); keep them in step with the Python module.
 */

type Ring = readonly (readonly [number, number])[];

const GREATER_MUMBAI: Ring = [
  [72.76, 18.88],
  [72.86, 18.88],
  [72.87, 18.96],
  [72.96, 18.99],
  [72.97, 19.04],
  [72.955, 19.08],
  [72.97, 19.15],
  [72.985, 19.175],
  [72.95, 19.2],
  [72.89, 19.28],
  [72.8, 19.28],
  [72.76, 19.2],
];

const GUJARAT: Ring = [
  [68.1, 23.6],
  [68.4, 22.2],
  [70.3, 20.7],
  [72.75, 20.1],
  [73.45, 20.5],
  [73.9, 21.1],
  [74.1, 21.6],
  [74.45, 22.3],
  [74.3, 23.3],
  [73.4, 24.5],
  [71.0, 24.7],
  [68.7, 24.3],
];

const MAHARASHTRA: Ring = [
  [72.65, 19.9],
  [72.75, 20.1],
  [73.45, 20.5],
  [73.9, 21.1],
  [74.1, 21.6],
  [75.0, 21.7],
  [76.0, 21.4],
  [77.4, 21.8],
  [78.4, 21.6],
  [79.3, 21.7],
  [80.5, 21.5],
  [80.9, 20.5],
  [80.5, 19.0],
  [80.0, 18.4],
  [78.3, 19.9],
  [77.5, 18.6],
  [77.6, 17.6],
  [76.4, 17.4],
  [75.6, 16.8],
  [74.4, 16.5],
  [74.2, 15.7],
  [73.7, 15.7],
  [73.3, 16.7],
  [72.9, 18.0],
  [72.7, 19.0],
];

export const NOT_COVERED_MESSAGE =
  "Statutory guidelines for this location aren't in Pingala yet, so designs aren't checked against local rules.";

const COVERAGE = [
  {
    code_pack: 'dcpr',
    title: 'Mumbai DCPR 2034',
    region: 'Greater Mumbai',
    status: 'available',
    ring: GREATER_MUMBAI,
  },
  {
    code_pack: 'udcpr',
    title: 'Maharashtra UDCPR 2020',
    region: 'Maharashtra outside Greater Mumbai',
    status: 'planned',
    ring: MAHARASHTRA,
  },
  { code_pack: 'gdcr', title: 'Gujarat GDCR', region: 'Gujarat', status: 'planned', ring: GUJARAT },
] as const;

function contains(ring: Ring, lon: number, lat: number): boolean {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i] as readonly [number, number];
    const [xj, yj] = ring[j] as readonly [number, number];
    if (yi > lat !== yj > lat && lon < ((xj - xi) * (lat - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

export function resolveCoverage(lon: number, lat: number): SiteJurisdiction {
  for (const entry of COVERAGE) {
    if (!contains(entry.ring, lon, lat)) continue;
    if (entry.status === 'available') {
      return {
        code_pack: entry.code_pack,
        covered: true,
        region: entry.region,
        message: `The site looks to be in ${entry.region}, so ${entry.title} applies.`,
        planned: null,
      };
    }
    return {
      code_pack: 'none',
      covered: false,
      region: entry.region,
      message: NOT_COVERED_MESSAGE,
      planned: {
        code_pack: entry.code_pack,
        title: entry.title,
        region: entry.region,
        status: 'planned',
      },
    };
  }
  return {
    code_pack: 'none',
    covered: false,
    region: null,
    message: NOT_COVERED_MESSAGE,
    planned: null,
  };
}
