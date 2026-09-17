import type { ItemEvidence, LonLat, QualityFlag, ReviewGeometry, ReviewItem } from '../types';

/**
 * Deterministic review fixtures for the mock validation window: a site plus surroundings with
 * streets, buildings (some heights estimated), land use and plan reservations, and the code and
 * area type, including a few conflicts. Coordinates are WGS84 around each area's centre.
 */

export { LAYER_LABELS, LAYERS } from './layers';

export interface AreaFixture {
  key: string;
  name: string;
  center: LonLat;
  /** Item ids whose flags are kept (others are shown unflagged). `undefined` keeps all. */
  keepFlags?: readonly string[];
  planName: string;
  codeName: string;
}

export const AREA_FIXTURES: Record<string, AreaFixture> = {
  nashik: {
    key: 'nashik',
    name: 'Nashik, Gangapur Road',
    center: [73.765, 20.005],
    planName: 'Nashik Development Plan 2017',
    codeName: 'UDCPR 2020',
  },
  kasba: {
    key: 'kasba',
    name: 'Pune, Kasba Peth ward 12',
    center: [73.8585, 18.5195],
    keepFlags: ['s-n3', 'b-5', 'b-9', 'lu-3'],
    planName: 'Pune Development Plan 2017',
    codeName: 'UDCPR 2020',
  },
  dadar: {
    key: 'dadar',
    name: 'Mumbai, Dadar West block 4',
    center: [72.8405, 19.0195],
    keepFlags: ['s-n3', 'b-2', 'code-2'],
    planName: 'Mumbai Development Plan 2034',
    codeName: 'DCPR 2034',
  },
  khadia: {
    key: 'khadia',
    name: 'Ahmedabad, Khadia pol houses',
    center: [72.5935, 23.0235],
    keepFlags: ['s-e2', 'b-13', 'code-2'],
    planName: 'Ahmedabad Development Plan 2021',
    codeName: 'GDCR 2017',
  },
};

const M_PER_DEG_LAT = 111_320;

function toLonLat(center: LonLat, x: number, y: number): LonLat {
  const mPerDegLon = M_PER_DEG_LAT * Math.cos((center[1] * Math.PI) / 180);
  const lon = center[0] + x / mPerDegLon;
  const lat = center[1] + y / M_PER_DEG_LAT;
  return [Math.round(lon * 1e7) / 1e7, Math.round(lat * 1e7) / 1e7];
}

function rect(center: LonLat, x: number, y: number, w: number, h: number): ReviewGeometry {
  const ring = [
    toLonLat(center, x, y),
    toLonLat(center, x + w, y),
    toLonLat(center, x + w, y + h),
    toLonLat(center, x, y + h),
    toLonLat(center, x, y),
  ];
  return { type: 'Polygon', coordinates: [ring] };
}

function line(center: LonLat, points: [number, number][]): ReviewGeometry {
  return { type: 'LineString', coordinates: points.map(([x, y]) => toLonLat(center, x, y)) };
}

/** Half-size of the area in metres. */
export const AREA_HALF_M = 420;

export function areaBbox(center: LonLat): [number, number, number, number] {
  const [minLon, minLat] = toLonLat(center, -AREA_HALF_M, -AREA_HALF_M);
  const [maxLon, maxLat] = toLonLat(center, AREA_HALF_M, AREA_HALF_M);
  return [minLon, minLat, maxLon, maxLat];
}

export function areaBoundary(center: LonLat): { type: 'Polygon'; coordinates: LonLat[][] } {
  const [minLon, minLat, maxLon, maxLat] = areaBbox(center);
  return {
    type: 'Polygon',
    coordinates: [
      [
        [minLon, minLat],
        [maxLon, minLat],
        [maxLon, maxLat],
        [minLon, maxLat],
        [minLon, minLat],
      ],
    ],
  };
}

/** A small self-drawn "street photo" (no external imagery). */
function photo(caption: string, floors: number, tone: number): { url: string; caption: string } {
  const sky = `hsl(${200 + tone * 7}, 45%, 82%)`;
  const wall = `hsl(${30 + tone * 11}, 30%, ${62 - tone * 3}%)`;
  const storey = Math.max(14, Math.min(34, 150 / Math.max(floors, 1)));
  const rows = Array.from({ length: Math.min(floors, 9) }, (_, i) => {
    const y = 150 - (i + 1) * storey;
    return [20, 70, 120, 170, 220]
      .map(
        (x) =>
          `<rect x="${x + 8}" y="${y + 4}" width="22" height="${storey - 10}" fill="#3b4a55" opacity="0.55"/>`,
      )
      .join('');
  }).join('');
  const top = 150 - Math.min(floors, 9) * storey;
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="280" height="180" viewBox="0 0 280 180"><rect width="280" height="180" fill="${sky}"/><rect x="20" y="${top}" width="240" height="${150 - top}" fill="${wall}"/>${rows}<rect y="150" width="280" height="30" fill="#6b6b6b"/><rect y="163" width="280" height="3" fill="#e8e2c8"/></svg>`;
  return { url: `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`, caption };
}

const OSM = 'OpenStreetMap contributors (ODbL 1.0)';
const OVERTURE = 'Overture Maps Foundation (ODbL 1.0)';
const GHSL = 'GHSL built height, European Commission (CC BY 4.0)';

interface StreetSpec {
  id: string;
  name: string;
  cls: string;
  width: number;
  pts: [number, number][];
  flag?: QualityFlag;
  estimated?: boolean;
  conflict?: { source: string; value: string }[];
  method?: string;
}

interface BuildingSpec {
  id: string;
  x: number;
  y: number;
  w: number;
  h: number;
  floors: number;
  estimated?: boolean;
  flag?: QualityFlag;
  conflict?: { source: string; value: string }[];
}

const STREETS: StreetSpec[] = [
  {
    id: 's-main',
    name: 'Gangapur Road',
    cls: 'Main road',
    width: 24,
    pts: [
      [-420, 0],
      [420, 0],
    ],
  },
  {
    id: 's-n1',
    name: 'Lane 1',
    cls: 'Local street',
    width: 9,
    pts: [
      [-300, -260],
      [-300, 260],
    ],
  },
  {
    id: 's-n2',
    name: 'Lane 2',
    cls: 'Local street',
    width: 12,
    pts: [
      [-150, -260],
      [-150, 260],
    ],
  },
  {
    id: 's-n3',
    name: 'Lane 3',
    cls: 'Collector street',
    width: 6,
    pts: [
      [0, -260],
      [0, 260],
    ],
    flag: {
      kind: 'conflict',
      severity: 'high',
      message: 'Width tag 6 m conflicts with sidewalks 14 m apart.',
    },
    conflict: [
      { source: 'OpenStreetMap width tag', value: '6 m' },
      { source: 'Distance between mapped sidewalks', value: '14 m' },
    ],
  },
  {
    id: 's-n4',
    name: 'Lane 4',
    cls: 'Local street',
    width: 9,
    pts: [
      [150, -260],
      [150, 260],
    ],
  },
  {
    id: 's-n5',
    name: 'Lane 5',
    cls: 'Local street',
    width: 12,
    pts: [
      [300, -260],
      [300, 260],
    ],
  },
  {
    id: 's-e1',
    name: 'Canal Road',
    cls: 'Local street',
    width: 7.5,
    pts: [
      [-420, -190],
      [420, -190],
    ],
  },
  {
    id: 's-e2',
    name: 'Temple Street',
    cls: 'Local street',
    width: 9,
    estimated: true,
    pts: [
      [-420, 190],
      [420, 190],
    ],
    flag: {
      kind: 'estimated',
      severity: 'warn',
      message: 'Width estimated at 9 m from the street class; no width is mapped.',
    },
    method: 'Typical width for a local street in this city, from nearby measured streets.',
  },
  {
    id: 's-l1',
    name: 'Market lane',
    cls: 'Lane',
    width: 42,
    pts: [
      [75, 0],
      [75, 190],
    ],
    flag: {
      kind: 'outlier',
      severity: 'high',
      message: 'Width 42 m is unusual for a lane; nearby lanes are 4 to 6 m.',
    },
    conflict: [{ source: 'Nearby lanes (median)', value: '5 m' }],
  },
];

const BUILDING_FLOORS = [3, 2, 4, 3, 5, 3, 2, 4, 3, 6, 2, 3, 4, 3, 5, 2, 3, 4, 2, 3];

function buildingSpecs(): BuildingSpec[] {
  const specs: BuildingSpec[] = [];
  const columns = [-270, -120, 30, 180];
  const rows = [-150, -80, 40, 110, 230];
  let i = 0;
  for (const y of rows) {
    for (const x of columns) {
      if (specs.length >= 20) break;
      const id = `b-${i + 1}`;
      specs.push({
        id,
        x,
        y,
        w: 26 + ((i * 7) % 12),
        h: 18 + ((i * 5) % 9),
        floors: BUILDING_FLOORS[i] ?? 3,
      });
      i += 1;
    }
  }
  const byId = (id: string) => specs.find((s) => s.id === id);
  const b2 = byId('b-2');
  if (b2) {
    b2.estimated = true;
    b2.flag = {
      kind: 'estimated',
      severity: 'warn',
      message:
        'Height estimated from the footprint and neighbouring buildings; no floors are mapped.',
    };
  }
  const b5 = byId('b-5');
  if (b5) {
    b5.floors = 3;
    b5.flag = {
      kind: 'conflict',
      severity: 'high',
      message: 'Mapped as 3 floors, but built-height data suggests about 7 floors (22 m).',
    };
    b5.conflict = [
      { source: 'OpenStreetMap building:levels', value: '3 floors' },
      { source: 'GHSL built height', value: '22 m (about 7 floors)' },
    ];
  }
  const b9 = byId('b-9');
  if (b9) {
    b9.floors = 30;
    b9.flag = {
      kind: 'outlier',
      severity: 'high',
      message: '30 floors is unusual for this block; neighbours are 2 to 5 floors.',
    };
    b9.conflict = [{ source: 'Neighbouring buildings', value: '2 to 5 floors' }];
  }
  const b13 = byId('b-13');
  if (b13) {
    b13.estimated = true;
    b13.flag = {
      kind: 'estimated',
      severity: 'warn',
      message: 'Height estimated from built-height data; no floors are mapped.',
    };
  }
  return specs;
}

const ZONES = [
  'Residential',
  'Commercial',
  'Mixed use',
  'Public & semi-public',
  'Garden reservation',
  'Industrial',
];

export function generateItems(fixture: AreaFixture): ReviewItem[] {
  const c = fixture.center;
  const keep = fixture.keepFlags ? new Set(fixture.keepFlags) : null;
  const flags = (id: string, flag?: QualityFlag) => (flag && (!keep || keep.has(id)) ? [flag] : []);
  const items: ReviewItem[] = [];

  STREETS.forEach((s, index) => {
    const flagged = flags(s.id, s.flag);
    const estimated = !!s.estimated && flagged.length > 0;
    const evidence: ItemEvidence = {
      sources: [
        {
          source: 'OpenStreetMap',
          value: estimated ? 'No width mapped' : `${s.width} m`,
          licence: OSM,
        },
      ],
      ...(estimated && s.method ? { method: s.method } : {}),
      ...(flagged.length && s.conflict ? { conflicting_values: s.conflict } : {}),
      photos: [photo(`Street photo near ${s.name}`, 3, index % 5)],
    };
    items.push({
      id: s.id,
      layer: 'streets',
      external_ref: `osm:way/${40_120_000 + index * 17}`,
      label: s.name,
      detail: s.cls,
      geometry: line(c, s.pts),
      value: { key: 'width_m', label: 'Width', value: s.width, unit: 'm', estimated },
      flags: flagged,
      evidence,
      resolution: null,
    });
  });

  buildingSpecs().forEach((b, index) => {
    const flagged = flags(b.id, b.flag);
    const estimated = !!b.estimated && flagged.length > 0;
    const heightM = Math.round(b.floors * 3.2);
    items.push({
      id: b.id,
      layer: 'buildings',
      external_ref:
        index % 3 === 0
          ? `overture:building/${9_310 + index}`
          : `osm:way/${51_800_000 + index * 23}`,
      label: `Building ${index + 1}`,
      detail: `About ${heightM} m tall`,
      geometry: rect(c, b.x, b.y, b.w, b.h),
      value: { key: 'floors', label: 'Height', value: b.floors, unit: 'floors', estimated },
      flags: flagged,
      evidence: {
        sources: [
          index % 3 === 0
            ? {
                source: 'Overture Maps buildings',
                value: estimated ? 'No height' : `${b.floors} floors`,
                licence: OVERTURE,
              }
            : {
                source: 'OpenStreetMap',
                value: estimated ? 'No floors mapped' : `${b.floors} floors`,
                licence: OSM,
              },
          { source: 'GHSL built height', value: `${heightM} m`, licence: GHSL },
        ],
        ...(estimated
          ? {
              method:
                'Floors estimated as built height divided by 3.2 m per floor, checked against neighbours.',
            }
          : {}),
        ...(flagged.length && b.conflict ? { conflicting_values: b.conflict } : {}),
        photos: [
          photo(`Street photo facing building ${index + 1}`, Math.min(b.floors, 9), index % 6),
        ],
      },
      resolution: null,
    });
  });

  const plan = `${fixture.planName} (official public document)`;
  const landUse: {
    id: string;
    label: string;
    zone: string;
    x: number;
    y: number;
    w: number;
    h: number;
    flag?: QualityFlag;
  }[] = [
    { id: 'lu-1', label: 'North-west block', zone: 'Residential', x: -420, y: 10, w: 400, h: 170 },
    { id: 'lu-2', label: 'Along Gangapur Road', zone: 'Commercial', x: -20, y: -60, w: 440, h: 55 },
    {
      id: 'lu-3',
      label: 'Open plot east of Lane 3',
      zone: 'Garden reservation',
      x: 10,
      y: 200,
      w: 130,
      h: 120,
      flag: {
        kind: 'conflict',
        severity: 'high',
        message:
          'Mapped as residential in OpenStreetMap, but the development plan reserves it as a garden.',
      },
    },
    {
      id: 'lu-4',
      label: 'School grounds',
      zone: 'Public & semi-public',
      x: -410,
      y: -400,
      w: 240,
      h: 200,
    },
  ];
  landUse.forEach((z, index) => {
    const flagged = flags(z.id, z.flag);
    items.push({
      id: z.id,
      layer: 'land_use',
      external_ref: `plan:${fixture.key}/zone/${index + 1}`,
      label: z.label,
      detail: 'Land use and plan reservation',
      geometry: rect(c, z.x, z.y, z.w, z.h),
      value: {
        key: 'zone',
        label: 'Zone',
        value: z.zone,
        unit: null,
        estimated: false,
        options: ZONES,
      },
      flags: flagged,
      evidence: {
        sources: [
          { source: 'Development plan', value: z.zone, licence: plan },
          {
            source: 'OpenStreetMap land use',
            value: flagged.length ? 'Residential' : z.zone,
            licence: OSM,
          },
        ],
        ...(flagged.length
          ? {
              conflicting_values: [
                { source: 'OpenStreetMap land use', value: 'Residential' },
                { source: 'Development plan', value: z.zone },
              ],
            }
          : {}),
        photos: [],
      },
      resolution: null,
    });
  });

  items.push({
    id: 'code-1',
    layer: 'code',
    external_ref: `code:${fixture.key}/pack`,
    label: 'Building code',
    detail: 'Which rules apply to sites here',
    geometry: areaBoundary(c),
    value: {
      key: 'code_pack',
      label: 'Code',
      value: fixture.codeName,
      unit: null,
      estimated: false,
      options: ['DCPR 2034', 'UDCPR 2020', 'GDCR 2017', 'No local code applied'],
    },
    flags: [],
    evidence: {
      sources: [
        {
          source: 'Municipal boundary',
          value: fixture.codeName,
          licence: 'Official public register',
        },
      ],
      photos: [],
    },
    resolution: null,
  });
  const codeFlag: QualityFlag = {
    kind: 'uncertain_jurisdiction',
    severity: 'warn',
    message:
      'The area is 300 m from the congested-area boundary in the plan; confirm which one applies.',
  };
  const codeFlags = flags('code-2', codeFlag);
  items.push({
    id: 'code-2',
    layer: 'code',
    external_ref: `code:${fixture.key}/area-type`,
    label: 'Area type',
    detail: 'Changes setbacks and permissible FSI',
    geometry: areaBoundary(c),
    value: {
      key: 'area_type',
      label: 'Area type',
      value: 'Non-congested area',
      unit: null,
      estimated: codeFlags.length > 0,
      options: ['Congested area', 'Non-congested area'],
    },
    flags: codeFlags,
    evidence: {
      sources: [{ source: 'Development plan map', value: 'Boundary 300 m away', licence: plan }],
      ...(codeFlags.length
        ? { method: 'Area type taken from the nearest side of the congested-area boundary.' }
        : {}),
      photos: [],
    },
    resolution: null,
  });

  return items;
}

/** Flags first (high before warn), then fixture order. */
export function flaggedFirst(items: ReviewItem[]): ReviewItem[] {
  const rank = (item: ReviewItem) =>
    item.flags.length === 0 ? 2 : item.flags.some((f) => f.severity === 'high') ? 0 : 1;
  return items
    .map((item, index) => ({ item, index }))
    .sort((a, b) => rank(a.item) - rank(b.item) || a.index - b.index)
    .map(({ item }) => item);
}

/** A self-drawn stand-in for 10 m satellite imagery over a bbox (no external tiles). */
export function satellitePlaceholder(seed: string): string | null {
  if (typeof document === 'undefined') return null;
  const canvas = document.createElement('canvas');
  canvas.width = 84;
  canvas.height = 84;
  const ctx = canvas.getContext('2d');
  if (!ctx) return null;
  let h = 0;
  for (const ch of seed) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
  const rand = () => {
    h = (h * 1_664_525 + 1_013_904_223) >>> 0;
    return h / 4_294_967_296;
  };
  // One pixel is roughly 10 m: coarse on purpose.
  for (let y = 0; y < canvas.height; y++) {
    for (let x = 0; x < canvas.width; x++) {
      const green = rand() < 0.18;
      const road = x % 15 === 0 || y === 42;
      const base = road ? 150 : green ? 95 : 120 + rand() * 50;
      const r = road ? base : green ? 70 + rand() * 20 : base;
      const g = road ? base : green ? 110 + rand() * 30 : base - 8;
      const b = road ? base : green ? 60 : base - 20;
      ctx.fillStyle = `rgb(${r | 0},${g | 0},${b | 0})`;
      ctx.fillRect(x, y, 1, 1);
    }
  }
  return canvas.toDataURL('image/png');
}
