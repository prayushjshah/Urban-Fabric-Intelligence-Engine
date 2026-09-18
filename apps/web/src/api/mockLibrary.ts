import type { FabricFingerprint, MetricValue } from '@pingala/schema';
import { fixtures } from './fixtures';
import type {
  HeadlineMetric,
  PlanPreview,
  PrecedentDetail,
  PrecedentMatch,
  PrecedentPlace,
  PrecedentSearchOptions,
} from './types';

/**
 * The mock precedent library behind "Explore cities" and precedent search in mock mode: the three
 * schema fixture fingerprints (Siena, Pune, Kyoto — their headlines are what the Review cards show)
 * plus a handful of illustrative places. Values are fixtures, not measurements.
 */

interface MockPlace {
  place: Omit<PrecedentPlace, 'name' | 'measured' | 'bbox_wgs84'>;
  headline: HeadlineMetric[];
  /** Street layout of the generated plan preview. */
  layout: 'grid' | 'organic';
}

const H = (
  analysis_id: string,
  label: string,
  value: number,
  unit: string,
  estimated = false,
): HeadlineMetric => ({ analysis_id, label, value, unit, estimated });

const facts = (density: number, block: number, fsi: number, open: number) => [
  H('form.network.intersection_density', 'Intersections', density, 'per km²'),
  H('form.block.mean_area', 'Typical block', block, 'm²'),
  H('form.fsi', 'Built intensity (FSI)', fsi, '', true),
  H('form.open_space.ratio', 'Open space', open, 'share'),
];

function fromFingerprint(fp: FabricFingerprint): HeadlineMetric[] {
  return fp.headline_metrics.slice(0, 4) as HeadlineMetric[];
}

const [fpSiena, fpPune, fpKyoto] = fixtures.fingerprints() as [
  FabricFingerprint,
  FabricFingerprint,
  FabricFingerprint,
];

const PLACES: MockPlace[] = [
  {
    place: {
      sample_id: fpSiena.subject_id,
      key: 'siena',
      display_name: fpSiena.name,
      city: 'Siena',
      country: 'IT',
      region: 'europe',
      style_tags: ['medieval', 'organic', 'hill-town'],
      data_status: 'provisional',
      center: [11.3316, 43.3151],
    },
    headline: fromFingerprint(fpSiena),
    layout: 'organic',
  },
  {
    place: {
      sample_id: fpPune.subject_id,
      key: 'pune-kasba',
      display_name: fpPune.name,
      city: 'Pune',
      country: 'IN',
      region: 'south_asia',
      style_tags: ['peth', 'wada', 'organic', 'fine-grain'],
      data_status: 'provisional',
      center: [73.857, 18.519],
    },
    headline: fromFingerprint(fpPune),
    layout: 'organic',
  },
  {
    place: {
      sample_id: fpKyoto.subject_id,
      key: 'kyoto-machiya',
      display_name: fpKyoto.name,
      city: 'Kyoto',
      country: 'JP',
      region: 'east_asia',
      style_tags: ['grid', 'machiya', 'fine-grain'],
      data_status: 'validated',
      center: [135.763, 35.004],
    },
    headline: fromFingerprint(fpKyoto),
    layout: 'grid',
  },
  {
    place: {
      sample_id: '2YX21876KAKYXFQY283RJX14DF',
      key: 'barcelona-eixample',
      display_name: 'Barcelona — Eixample',
      city: 'Barcelona',
      country: 'ES',
      region: 'europe',
      style_tags: ['grid', 'perimeter-block', 'chamfered'],
      data_status: 'validated',
      center: [2.163, 41.39],
    },
    headline: facts(96, 12900, 3.4, 0.08),
    layout: 'grid',
  },
  {
    place: {
      sample_id: '7W8TKYH53WMA0KMGJMF184PWZM',
      key: 'amsterdam-jordaan',
      display_name: 'Amsterdam — Jordaan',
      city: 'Amsterdam',
      country: 'NL',
      region: 'europe',
      style_tags: ['canal', 'narrow-lanes', 'fine-grain'],
      data_status: 'provisional',
      center: [4.88, 52.375],
    },
    headline: facts(238, 3943, 2.2, 0.09),
    layout: 'grid',
  },
  {
    place: {
      sample_id: '1SMV190KKZGH6X3M6DNMAKYFX5',
      key: 'marrakech-medina',
      display_name: 'Marrakech — Medina',
      city: 'Marrakech',
      country: 'MA',
      region: 'africa',
      style_tags: ['medina', 'courtyard', 'organic'],
      data_status: 'provisional',
      center: [-7.989, 31.629],
    },
    headline: facts(310, 1850, 1.6, 0.04),
    layout: 'organic',
  },
  {
    place: {
      sample_id: '3BMG2KHX10X8H16X66HE83KYQ9',
      key: 'ahmedabad-kalupur-pols',
      display_name: 'Ahmedabad — Kalupur pols',
      city: 'Ahmedabad',
      country: 'IN',
      region: 'south_asia',
      style_tags: ['pol', 'courtyard', 'organic'],
      data_status: 'provisional',
      center: [72.6, 23.028],
    },
    headline: facts(342, 2100, 1.9, 0.05),
    layout: 'organic',
  },
  {
    place: {
      sample_id: '4SNGPR0KMPNGG0000000000051',
      key: 'singapore-kampong-glam',
      display_name: 'Singapore — Kampong Glam',
      city: 'Singapore',
      country: 'SG',
      region: 'southeast_asia',
      style_tags: ['shophouse', 'grid', 'mid-rise'],
      data_status: 'provisional',
      center: [103.859, 1.302],
    },
    headline: facts(180, 5200, 2.8, 0.11),
    layout: 'grid',
  },
  {
    place: {
      sample_id: '5NYC0GRNWCH00000000000000V',
      key: 'new-york-greenwich-village',
      display_name: 'New York — Greenwich Village',
      city: 'New York',
      country: 'US',
      region: 'north_america',
      style_tags: ['grid', 'row-house', 'mid-rise'],
      data_status: 'provisional',
      center: [-74.003, 40.734],
    },
    headline: facts(150, 7400, 3.9, 0.07),
    layout: 'grid',
  },
];

const PROVISIONAL_LABEL = ' (provisional data)';

function toPlace({ place }: MockPlace): PrecedentPlace {
  const [lon, lat] = place.center ?? [0, 0];
  return {
    ...place,
    name:
      place.data_status === 'provisional'
        ? place.display_name + PROVISIONAL_LABEL
        : place.display_name,
    measured: true,
    bbox_wgs84: [lon - 0.003, lat - 0.002, lon + 0.003, lat + 0.002],
  };
}

function metricsOf(entry: MockPlace): MetricValue[] {
  return entry.headline.map((m) => ({
    subject_id: entry.place.sample_id,
    analysis_id: m.analysis_id,
    analysis_version: '0.1.0',
    scalar: m.value,
    estimated: m.estimated,
    confidence: 0.9,
  }));
}

function toMatch(
  entry: MockPlace,
  similarity: number,
  text: number | undefined,
  withMetrics: boolean,
): PrecedentMatch {
  const place = toPlace(entry);
  return {
    sample_id: place.sample_id,
    name: place.name,
    similarity,
    key: place.key,
    region: place.region,
    ...(text !== undefined ? { components: { text } } : {}),
    // The mock library mirrors the real one: form measured, feel still a placeholder.
    vector_origins: { form: 'analysed', feel: 'synthetic-seed' },
    headline: {
      metrics: entry.headline as PrecedentMatch['headline']['metrics'],
      analysis_versions: Object.fromEntries(entry.headline.map((m) => [m.analysis_id, '0.1.0'])),
    },
    ...(withMetrics ? { metrics: metricsOf(entry) } : {}),
  };
}

const tokens = (text: string) =>
  new Set(
    text
      .toLowerCase()
      .replace(/[_-]/g, ' ')
      .split(/[^a-z0-9]+/)
      .filter((t) => t.length > 1),
  );

function placeText(entry: MockPlace): Set<string> {
  const p = entry.place;
  return tokens([p.display_name, p.city, p.country, p.region, ...p.style_tags].join(' '));
}

function passes(entry: MockPlace, filters: PrecedentSearchOptions['filters']): boolean {
  if (filters?.region && entry.place.region !== filters.region) return false;
  if (filters?.style && !entry.place.style_tags.includes(filters.style)) return false;
  return true;
}

/** Deterministic plan preview: a street grid (or a jittered one for organic places). */
export function mockPreview(key: string, layout: 'grid' | 'organic'): PlanPreview {
  let seed = [...key].reduce((h, c) => (h * 31 + c.charCodeAt(0)) >>> 0, 7);
  const rand = () => {
    seed = (seed * 1664525 + 1013904223) >>> 0;
    return seed / 2 ** 32;
  };
  const size = 400;
  const step = layout === 'grid' ? 80 : 60;
  const wobble = layout === 'grid' ? 0 : 14;
  const jitter = () => Math.round((rand() - 0.5) * wobble);
  const streets: [number, number][][] = [];
  for (let x = 0; x <= size; x += step) {
    streets.push([
      [x, 0],
      [x + jitter(), size / 2],
      [x, size],
    ]);
  }
  for (let y = 0; y <= size; y += step) {
    streets.push([
      [0, y],
      [size / 2, y + jitter()],
      [size, y],
    ]);
  }
  const buildings: [number, number][][] = [];
  for (let x = 0; x < size; x += step) {
    for (let y = 0; y < size; y += step) {
      const inset = 8 + Math.round(rand() * 6);
      const half = step / 2;
      for (const [dx, dy] of [
        [0, 0],
        [half, 0],
        [0, half],
        [half, half],
      ] as const) {
        const x0 = x + dx + inset / 2;
        const y0 = y + dy + inset / 2;
        const w = half - inset;
        buildings.push([
          [x0, y0],
          [x0 + w, y0],
          [x0 + w, y0 + w],
          [x0, y0 + w],
          [x0, y0],
        ]);
      }
    }
  }
  return {
    format: 'pingala-plan-preview/0.1',
    crs: 'local',
    origin: [0, 0],
    size_m: [size, size],
    streets,
    buildings,
    truncated: false,
  };
}

export const mockLibrary = {
  places: (): PrecedentPlace[] => PLACES.map(toPlace),

  search(query: string, k: number, options: PrecedentSearchOptions = {}): PrecedentMatch[] {
    const q = tokens(query);
    const withMetrics = options.include?.includes('metrics') ?? false;
    return PLACES.filter((e) => passes(e, options.filters))
      .map((entry, index) => {
        if (q.size === 0) return { entry, index, score: 0, text: undefined };
        const words = placeText(entry);
        const hits = [...q].filter((t) => words.has(t)).length;
        const text = Math.round((hits / q.size) * 1000) / 1000;
        return { entry, index, score: Math.round((0.35 + 0.6 * text) * 1000) / 1000, text };
      })
      .sort((a, b) => b.score - a.score || a.index - b.index)
      .slice(0, k)
      .map(({ entry, score, text }) => toMatch(entry, score, text, withMetrics));
  },

  detail(sampleId: string): PrecedentDetail | undefined {
    const entry = PLACES.find((e) => e.place.sample_id === sampleId);
    if (!entry) return undefined;
    return {
      match: toMatch(entry, 1, undefined, true),
      place: toPlace(entry),
      preview: mockPreview(entry.place.key, entry.layout),
    };
  },
};
